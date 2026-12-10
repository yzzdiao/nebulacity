"""M5.3 LayoutGenerationService —— 编排层（Controller/Service/Repository 分层）。

职责边界（M-Efficiency「业务逻辑不堆进 Orchestrator」）：
- 本类只做「取草稿 → 调 engine → 写 store → 组响应」，几何算法一行不写；
- 事务边界在 store 的每个方法里，本类不开事务；
- 上游只读：planning_store 只读草稿，graph_store 只读版本，绝不写知识层/规划层。

**增量语义**：`previous_layout_id` 传入时，engine 仍做确定性全量重算（ID 语义派生、
坐标由相同算法得出），所以未变对象逐字相同；`diff` 报告真正变化的对象。这是
M5.1/M5.2 一贯的「确定性重算 = 增量稳定」策略——不是「只重算一栋楼」的局部算法。
"""
from __future__ import annotations

import hashlib
import logging
from typing import Protocol

from app.layout.dto import (
    GenerateLayoutRequest,
    GenerateLayoutResponse,
    LayoutDetail,
    LayoutDiffDTO,
    LayoutStatusResponse,
    LayoutSummary,
    LayoutVerifyResponse,
)
from app.layout.engine import LayoutGenerationEngine, LayoutInput
from app.layout.exceptions import (
    LayoutNotFoundError,
    LayoutStateError,
    LayoutValidationError,
)
from app.layout.schemas import SpatialLayoutResult
from app.layout.store import LayoutRunRecord, LayoutStore
from app.world_planning.exceptions import PlanningNotFoundError
from app.world_planning.schemas import ValidationReport

logger = logging.getLogger(__name__)


class GraphVersionSource(Protocol):
    """只读图谱版本面——仅用于 stale 判断。不写、不读草稿。"""

    def list_versions(self, graph_id: str, *, owner: str) -> list[object]: ...


def _checksum_of_content(content: object) -> str:
    """草稿内容指纹。用 `json.dumps(..., sort_keys=True)` 规范化字段顺序。

    不用 `model_dump_json(sort_keys=True)`：pydantic 2.13 的 `model_dump_json`
    不接受 `sort_keys`（实测 `TypeError: unexpected keyword argument`）。
    `model_dump(mode="json")` 先把 Enum/嵌套模型变成纯 JSON 值，再由标准库排序。
    """
    import json

    data = content.model_dump(mode="json", by_alias=False)  # type: ignore[attr-defined]
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _summary(
    record: LayoutRunRecord, *, result: SpatialLayoutResult
) -> LayoutSummary:
    # 对外身份用 store 的 slug（`lay-<hash>` 由 owner+draft_id+config 派生），
    # **不是** `result.layout_id`（引擎按几何内容算的另一套哈希）。
    # 两者混用会让 `GET /layouts/{id}` 拿着响应里的 id 查不到库 —— 实测
    # `LayoutNotFoundError: layout lay-1a7fc17479f9 not found` 就是这个原因。
    # 版本号同理：引擎每次从 1 起算，真实版本在 store 的 latest_version。
    return LayoutSummary(
        layout_id=record.slug,
        world_id=result.world_id,
        graph_id=result.graph_id,
        graph_version=result.graph_version,
        layout_version=record.latest_version,
        algorithm_version=result.metadata.algorithm_version,
        config_signature=result.metadata.config_signature,
        input_fingerprint=result.metadata.input_fingerprint,
        checksum=result.compute_checksum(),
        status=record.status,
        district_count=len(result.districts),
        building_count=len(result.buildings),
        route_count=len(result.routes),
        collision_count=result.collisions.unresolved_count,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


class LayoutService:
    def __init__(
        self,
        *,
        store: LayoutStore,
        planning_store: object,
        graph_store: GraphVersionSource | None = None,
        engine: LayoutGenerationEngine | None = None,
    ) -> None:
        self.store = store
        self.planning_store = planning_store
        self.graph_store = graph_store
        self.engine = engine or LayoutGenerationEngine()

    # ------------------------------------------------------------- 生成
    def generate(self, *, owner: str, request: GenerateLayoutRequest) -> GenerateLayoutResponse:
        draft = self.planning_store.get(request.draft_id, owner=owner)  # type: ignore[attr-defined]
        if draft.content is None:
            raise LayoutStateError(
                f"draft {request.draft_id} has no content; generate the planning draft first"
            )

        world_id = request.world_id or draft.world_id
        draft_checksum = _checksum_of_content(draft.content)

        previous: SpatialLayoutResult | None = None
        if request.previous_layout_id:
            previous = self._load_result(request.previous_layout_id, owner=owner)

        data = LayoutInput(
            world_id=world_id,
            graph_id=draft.graph_id,
            graph_version=draft.graph_version,
            draft=draft.content,
            draft_checksum=draft_checksum,
        )
        result, validation = self.engine.generate(data, previous=previous)
        config_sig = result.metadata.config_signature
        input_fp = result.metadata.input_fingerprint

        record, reused = self.store.ensure_run(
            owner=owner,
            draft_id=request.draft_id,
            world_id=world_id,
            graph_id=draft.graph_id,
            graph_version=draft.graph_version,
            config_signature=config_sig,
            input_fingerprint=input_fp,
            config=request.config.model_dump(mode="json"),
            idempotency_key=request.idempotency_key,
        )

        checksum = result.compute_checksum()
        # 幂等：同指纹同配置且不强制重生成时，已有同 checksum 版本就直接返回。
        if (
            not request.regenerate
            and record.latest_version > 0
            and record.versions
            and record.versions[-1].checksum == checksum
        ):
            return GenerateLayoutResponse(
                layout=_summary(record, result=result),
                detail=self._detail(record, result=result, validation=validation),
                reused=True,
                stored=False,
            )

        stored_record = self.store.save_result(
            record.slug,
            owner=owner,
            result=result,
            validation=validation,
            reason="regenerated" if request.regenerate else "generated",
        )
        diff = self.engine.diff(previous, result)
        detail = self._detail(stored_record, result=result, validation=validation, diff=diff)
        return GenerateLayoutResponse(
            layout=_summary(stored_record, result=result),
            detail=detail,
            reused=reused,
            stored=True,
        )

    # ------------------------------------------------------------- 查询
    def _load_result(self, slug: str, *, owner: str) -> SpatialLayoutResult:
        record = self.store.get(slug, owner=owner)
        if record.layout is None:
            raise LayoutNotFoundError(f"layout {slug} has no result snapshot")
        return SpatialLayoutResult.model_validate(record.layout)

    @staticmethod
    def _parse_validation(record: LayoutRunRecord) -> ValidationReport:
        if record.validation is None:
            return ValidationReport(valid=False, errors=[])
        return ValidationReport.model_validate(record.validation)

    @staticmethod
    def _detail(
        record: LayoutRunRecord,
        *,
        result: SpatialLayoutResult,
        validation: ValidationReport,
        diff: dict | None = None,
    ) -> LayoutDetail:
        return LayoutDetail(
            summary=_summary(record, result=result),
            layout=result,
            validation=validation,
            diff=LayoutDiffDTO.model_validate(diff or {}),
        )

    def get(self, slug: str, *, owner: str) -> LayoutDetail:
        record = self.store.get(slug, owner=owner)
        result = self._load_result(slug, owner=owner)
        return self._detail(
            record,
            result=result,
            validation=self._parse_validation(record),
        )

    def list_layouts(self, *, owner: str, limit: int = 50, offset: int = 0):
        from app.layout.dto import LayoutSummary as _S

        records = self.store.list_for_owner(owner=owner, limit=limit, offset=offset)
        out: list[_S] = []
        for record in records:
            if record.layout is None:
                continue
            result = SpatialLayoutResult.model_validate(record.layout)
            out.append(_summary(record, result=result))
        return out

    def get_quality(self, slug: str, *, owner: str) -> dict:
        record = self.store.get(slug, owner=owner)
        return dict(record.quality)

    def versions(self, slug: str, *, owner: str) -> list[dict]:
        return [
            {
                "version": v.version,
                "layoutId": v.layout_id,
                "checksum": v.checksum,
                "reason": v.reason,
                "inputFingerprint": v.input_fingerprint,
                "configSignature": v.config_signature,
                "algorithmVersion": v.algorithm_version,
                "createdAt": v.created_at,
            }
            for v in self.store.list_versions(slug, owner=owner)
        ]

    def verify(self, slug: str, *, owner: str) -> LayoutVerifyResponse:
        record = self.store.get(slug, owner=owner)
        result = self._load_result(slug, owner=owner)
        current = record.versions[-1].checksum if record.versions else ""
        issues: list[str] = []
        valid = True
        if result.compute_checksum() != current:
            issues.append("checksum mismatch between stored record and result snapshot")
            valid = False
        report = self._parse_validation(record)
        for issue in report.errors:
            issues.append(f"{issue.code}: {issue.message}")
        return LayoutVerifyResponse(
            layout_id=record.slug,
            valid=valid and report.valid,
            checksum_match=result.compute_checksum() == current,
            issues=issues,
            counts={
                "districts": len(result.districts),
                "buildings": len(result.buildings),
                "routes": len(result.routes),
                "versions": record.latest_version,
            },
        )

    def status(self, slug: str, *, owner: str) -> LayoutStatusResponse:
        record = self.store.get(slug, owner=owner)
        latest_graph = record.graph_version
        if self.graph_store is not None and record.graph_id:
            try:
                versions = self.graph_store.list_versions(record.graph_id, owner=owner)
                latest_graph = max(
                    (getattr(v, "version_no", 0) for v in versions), default=0
                )
            except Exception as exc:  # noqa: BLE001 - stale 判断失败不阻断查询
                logger.warning("cannot read graph versions for stale check: %s", exc)
        stale = record.graph_version < latest_graph
        if stale and record.status == "ready":
            self.store.mark_stale(slug, owner=owner, reason="graph version advanced")
        next_actions: list[str] = []
        if stale:
            next_actions.append("regenerate layout against the latest graph version")
        if record.status == "failed":
            next_actions.append("inspect errorCode and regenerate with a valid draft")
        return LayoutStatusResponse(
            layout_id=record.slug,
            status=record.status,
            layout_version=record.latest_version,
            latest_version=record.latest_version,
            stale=stale,
            graph_version=record.graph_version,
            latest_graph_version=latest_graph,
            next_actions=next_actions,
        )

    def partial_update(
        self, slug: str, *, owner: str, config: object
    ) -> GenerateLayoutResponse:
        """局部更新：换配置重算（稳定 ID 让未变对象保持原位）。"""
        record = self.store.get(slug, owner=owner)
        return self.generate(
            owner=owner,
            request=GenerateLayoutRequest(
                draft_id=record.draft_id,
                world_id=record.world_id,
                config=config,  # type: ignore[arg-type]
                previous_layout_id=slug,
                regenerate=True,
            ),
        )


__all__ = ["GraphVersionSource", "LayoutService"]
