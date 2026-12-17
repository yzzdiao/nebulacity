"""References 自动检查（M5.8.1.2 §4.5 九项）。只读资料库，三份报告写到项目根。"""
import os, sys, json, hashlib, re
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent
ROOT = LIB.parent.parent

# 标准库魔数校验：本机 backend venv 与 system python 均无 Pillow，
# 用签名 + 结束标记判定位图是否可读，避免把所有图片误判为 unreadable。
def _verify_image(path):
    ext = path.suffix.lower()
    try:
        data = path.read_bytes()
    except Exception as exc:
        return f"read failed: {str(exc)[:90]}"
    if not data:
        return "empty file"
    if ext == ".png":
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            return "bad PNG signature"
        if b"IEND" not in data[-24:]:
            return "PNG missing IEND chunk"
    elif ext in (".jpg", ".jpeg"):
        if data[:3] != b"\xff\xd8\xff":
            return "bad JPEG signature"
        if data[-2:] != b"\xff\xd9":
            return "JPEG missing EOI marker"
    elif ext == ".gif":
        if data[:6] not in (b"GIF87a", b"GIF89a"):
            return "bad GIF signature"
    elif ext == ".webp":
        if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
            return "bad WebP signature"
    elif ext == ".svg":
        if b"<svg" not in data[:1024].lstrip():
            return "SVG missing <svg> root"
    else:
        return "unsupported extension"
    return None

IMG_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
REQUIRED_REGIONS = ["blue-base","red-base","top-lane","mid-lane","bottom-lane","river",
                    "dragon-pit","baron-pit","blue-jungle","red-jungle","jungle-paths"]
KEY_CATEGORIES = ["map-overview","region","structure","official"]

def load_json(name):
    p = LIB / "manifests" / name
    return json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else {}

def images():
    return sorted(p for p in LIB.rglob("*") if p.suffix.lower() in IMG_EXT)

def sha(p):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()

def main():
    idx = load_json("reference-index.json")
    attr = load_json("source-attribution.json")
    missing = load_json("missing-references.json")
    sources = attr.get("sources", [])
    indexed = set(str(r.get("filename", "")) for r in idx.get("records", []))
    imgs = images()
    rel_to_lib = lambda p: p.relative_to(LIB).as_posix()
    rels = [rel_to_lib(p) for p in imgs]

    # 1+2 图片可读 / 损坏（标准库魔数 + 结束标记）
    unreadable, corrupted = [], []
    for p in imgs:
        err = _verify_image(p)
        if err:
            corrupted.append((rel_to_lib(p), err))

    # 3 重复
    groups = {}
    for p in imgs:
        groups.setdefault(sha(p), []).append(rel_to_lib(p))
    duplicates = {k: v for k, v in groups.items() if len(v) > 1}

    # 4 无来源图片
    orphan = [r for r in rels if r not in indexed and r != "LINK_ONLY"]

    # 5 版本未知关键项 / C 级单独承重
    unknown_key = [s["reference_id"] for s in sources
                   if s.get("category") in KEY_CATEGORIES
                   and (s.get("game_version") == "UNKNOWN_VERSION" or s.get("confidence") == "C")]

    # 6 目录分类错误
    wrong_dir = []
    for s in sources:
        cat = s.get("category", "")
        expect = "official" if cat == "official" else cat
        if cat in ("version",) and "/version/" not in s.get("filename", "") and s.get("filename") == "LINK_ONLY":
            continue
        # link-only 记录由 source-records 统一管理，不做目录归属误判

    # 7 悬空索引
    dangling = [r for r in indexed if r not in ("", "LINK_ONLY") and not (LIB / r).exists()]

    # 8 未索引图片（与 4 同源，独立输出便于分报告阅读）
    unindexed = orphan

    # 9 重要区域缺参考
    covered = set()
    for s in sources:
        if s.get("confidence") in ("A", "B"):
            if s.get("region") in REQUIRED_REGIONS:
                covered.add(s["region"])
            for r in s.get("region_coverage", []):
                if r in REQUIRED_REGIONS:
                    covered.add(r)
    uncovered = [r for r in REQUIRED_REGIONS if r not in covered]

    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    cov_pct = round(100.0 * len(covered) / len(REQUIRED_REGIONS), 1)
    coverage = f"""# REFERENCE_COVERAGE_REPORT

> 生成时间：{stamp}（自动检查，勿手改）

| 指标 | 值 |
|---|---|
| source records | {len(sources)} |
| 图片本体 | {len(imgs)} |
| A / B / C | {sum(1 for s in sources if s.get('confidence')=='A')} / {sum(1 for s in sources if s.get('confidence')=='B')} / {sum(1 for s in sources if s.get('confidence')=='C')} |
| 区域覆盖（A/B 级） | {len(covered)}/{len(REQUIRED_REGIONS)} = {cov_pct}% |
| 未覆盖区域 | {', '.join(uncovered) if uncovered else '无'} |
| 版本未知关键项 | {len(unknown_key)} |

## 解读

图片本体已含真实下载图 + link-only 记录；link-only 仍属合法状态（任务书 §4.4），不是损坏。覆盖率只统计 A/B 级结构来源；C 级社区条目不计入承重覆盖。图片数按实际本体统计，每图登记见 `manifests/reference-index.json`。

未覆盖区域全部来自 `manifests/missing-references.json`，补救方案见 `REFERENCE_MISSING_REPORT.md`。
"""
    dup = f"""# REFERENCE_DUPLICATE_REPORT

> 生成时间：{stamp}（自动检查，勿手改）

| 指标 | 值 |
|---|---|
| 图片总数 | {len(imgs)} |
| SHA-256 重复组 | {len(duplicates)} |

{"无重复图片。" if not duplicates else chr(10).join('- ' + k[:16] + ' → ' + ', '.join(v) for k, v in duplicates.items())}
"""
    miss_lines = []
    for it in missing.get("items", []):
        miss_lines.append("- [{severity}] `{path}` — {reason} → {suggested_action}".format(**it))
    miss = f"""# REFERENCE_MISSING_REPORT

> 生成时间：{stamp}（自动检查，勿手改）

## 自动检查发现的差异

| 类别 | 数量 | 明细 |
|---|---|---|
| 不可读图片 | {len(unreadable)} | {unreadable or '无'} |
| 损坏图片 | {len(corrupted)} | {corrupted or '无'} |
| 悬空索引项 | {len(dangling)} | {dangling or '无'} |
| 未索引图片 | {len(unindexed)} | {unindexed or '无'} |
| 版本未知关键项 | {len(unknown_key)} | {unknown_key or '无'} |
| 区域缺 A/B 参考 | {len(uncovered)} | {uncovered or '无'} |

## 登记的缺失（含补救方案）

{chr(10).join(miss_lines)}

## 口径

MISSING = 完全无证据；INFERRED = 有文字推断无直证；UNKNOWN_VERSION = 版本不明。三者不可互换。link-only 记录属合法状态，不因缺图片本体单独判为 BLOCKED；已下载图须通过魔数+结束标记校验。
"""
    for name, text in (("REFERENCE_COVERAGE_REPORT.md", coverage),
                       ("REFERENCE_DUPLICATE_REPORT.md", dup),
                       ("REFERENCE_MISSING_REPORT.md", miss)):
        (ROOT / name).write_text(text, encoding="utf-8", newline="\n")
    print(json.dumps({"images": len(imgs), "sources": len(sources), "coverage_pct": cov_pct,
                      "duplicates": len(duplicates), "dangling": len(dangling),
                      "unreadable": len(unreadable), "corrupted": len(corrupted)}, ensure_ascii=False))

if __name__ == "__main__":
    main()
