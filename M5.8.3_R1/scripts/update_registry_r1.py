# -*- coding: utf-8 -*-
"""M5.8.3-R1：按高清参考图逐参数重评 MAP_PARAMETER_REGISTRY.json（不回改数值，记录 R1 证据与结论）"""
import json, os

ROOT = r"D:\AIHarness\NebulaCity"
path = os.path.join(ROOT, "M5.8.2", "MAP_PARAMETER_REGISTRY.json")
reg = json.load(open(path, encoding="utf-8"))

R1 = {
  "map_extent": dict(refs=["R1-REF-001","R1-REF-018"], note="无官方世界尺寸/正交全图；off17 仅概念示意、总览图 VERSION_UNVERIFIED；1024 保持工程契约值，不得升 VERIFIED。"),
  "world_scale": dict(refs=["R1-REF-018"], note="工程契约值（1 BU = 1 world unit），与参考图尺寸无对应关系，维持 ESTIMATED。"),
  "base_blue_x": dict(refs=["R1-REF-001","R1-REF-014","R1-REF-018"], note="G-01：现有 (-384,-384) 在标准俯视(+X右 / -Z上，即屏幕 y 向下) 中位于左上(西北)，而官方示意/插画蓝方在左下(西南)；备注『蓝方在西南』与现有渲染不符。x 侧一致(−)，z 符号与官方标准俯视相反；数值暂不改，待 M5.8.4 统一坐标系方案（建议 Z 翻转）。"),
  "base_blue_z": dict(refs=["R1-REF-001","R1-REF-014","R1-REF-018"], note="同 base_blue_x：现状 -384 使蓝方在标准俯视位于上方(北)；官方为下方(南)。G-01 待修，本轮不改数值。"),
  "base_red_x": dict(refs=["R1-REF-001","R1-REF-014","R1-REF-018"], note="x 侧 +384 位于右侧一致；z 见 base_red_z。"),
  "base_red_z": dict(refs=["R1-REF-001","R1-REF-014","R1-REF-018"], note="G-01：现状 +384 使红方在标准俯视位于右下(东南)，官方为右上(东北)；与官方呈垂直镜像，待 M5.8.4 统一。"),
  "base_radius": dict(refs=["R1-REF-001","R1-REF-017","R1-REF-018"], note="G-07 偏小风险：现状 r=90 → 直径 180/1024≈17.6%；总览图插画目测蓝方基地约占画面宽 25%（仅定性，插画版本未验证）。官方无精确数值，维持 ESTIMATED，建议 M5.8.4 重定基地轮廓与尺寸。"),
  "lane_top_width": dict(refs=["R1-REF-010","R1-REF-006","R1-REF-018"], note="G-04：官方三路宽窄有变化（基地出口/河道口/转角收放）+ 土/石过渡，并非等宽；现状 44 为工程等宽带，维持 ESTIMATED。"),
  "lane_mid_width": dict(refs=["R1-REF-006","R1-REF-007","R1-REF-018"], note="同上：中路河道段为石台/土石混合且宽窄不均；48 为工程近似，维持 ESTIMATED。"),
  "lane_bot_width": dict(refs=["R1-REF-010","R1-REF-011","R1-REF-018"], note="同上：下路随地形弯曲、宽窄变化，44 维持 ESTIMATED。"),
  "river_width_upper": dict(refs=["R1-REF-003","R1-REF-018"], note="G-05：官方上半河道在男爵坑处扩宽成湾，其余段较窄且自然弯曲；资料不足以量化。另：现有 sr_layout 地形实现用 rw=72（半宽）→ 全宽约 144，超出本注册表区间 [30,50]，实现与注册表不一致，M5.8.4 需统一。数值维持 ESTIMATED。"),
  "river_width_lower": dict(refs=["R1-REF-010","R1-REF-013","R1-REF-018"], note="同上：官方下半河道在龙坑处为宽阔水湾；现状渲染全宽约 144（rw=72 半宽）落在 [50,90] 上限之外，需校准。维持 ESTIMATED。"),
  "river_water_y": dict(refs=["R1-REF-001","R1-REF-018"], note="俯视参考无法测定高度（无侧视/官方数值），工程约定值维持 ESTIMATED。"),
  "river_bed_y": dict(refs=["R1-REF-001","R1-REF-018"], note="同上，俯视图不能测深度；维持 ESTIMATED。"),
  "mid_bridge_deck_y": dict(refs=["R1-REF-006","R1-REF-007"], note="官方俯视图仅见中路跨河处为石质桥/石台，高度不可测；工程约定值维持 ESTIMATED。"),
  "base_platform_y": dict(refs=["R1-REF-017","R1-REF-018"], note="官方基地为高出周围的石台，但高差无量化依据；维持 ESTIMATED。"),
  "wall_top_y_min": dict(refs=["R1-REF-013","R1-REF-016","R1-REF-018"], note="官方岩壁为高耸层状陡壁（目视明显高于现状 6–12 的崖壁块），但图像无比例尺/透视畸变，不能给出世界高度；维持 ESTIMATED，G-09 记录视觉高度不足。"),
  "wall_top_y_max": dict(refs=["R1-REF-003","R1-REF-013","R1-REF-016"], note="同上：官方坑壁/野区崖壁远高于我方低矮石墙；数值无可靠测量依据，维持 ESTIMATED。"),
  "height_range_min": dict(refs=["R1-REF-012","R1-REF-013"], note="工程高度场约定；俯视图像无法验证；维持 ESTIMATED。"),
  "height_range_max": dict(refs=["R1-REF-001","R1-REF-013"], note="工程高度场约定；维持 ESTIMATED。"),
  "dragon_pit_x": dict(refs=["R1-REF-013","R1-REF-010","R1-REF-018"], note="G-01：现状 (128,-132) 在原始俯视位于右上(东北)，官方龙坑位于右下(东南)；翻转对齐后位置同侧。坐标暂不改，待 M5.8.4 坐标系统一；维持 ESTIMATED。"),
  "dragon_pit_z": dict(refs=["R1-REF-013","R1-REF-010","R1-REF-018"], note="同 dragon_pit_x（G-01 垂直镜像问题）。"),
  "dragon_pit_radius": dict(refs=["R1-REF-012","R1-REF-001"], note="G-06：官方龙坑为近封闭圆形石壁坑（窄口朝河），视觉尺度占局部画面较大；总览图目测坑体直径约占地图宽 10–12%（插画，未验证），现状环半径 45 → 直径 90/1024≈8.8%（坑底 38→7.4%）偏小；无官方数值/正交全图，维持 ESTIMATED。"),
  "dragon_pit_floor_y": dict(refs=["R1-REF-012"], note="官方龙坑坑底为深青水体+螺旋石纹，高度不可测；维持 ESTIMATED。"),
  "baron_pit_x": dict(refs=["R1-REF-013","R1-REF-003","R1-REF-018"], note="G-01：现状 (-132,128) 在原始俯视位于左下(西南)，官方男爵坑位于左上(西北)；翻转对齐后同侧。坐标暂不改，待 M5.8.4；维持 ESTIMATED。"),
  "baron_pit_z": dict(refs=["R1-REF-013","R1-REF-003","R1-REF-018"], note="同 baron_pit_x（G-01）。"),
  "baron_pit_radius": dict(refs=["R1-REF-003","R1-REF-001"], note="G-06：官方男爵坑为近封闭圆形石壁坑（紫晶/紫色裂隙），总览图目测直径约地图宽 10–12%（插画，未验证），现状环直径 90/1024≈8.8% 偏小；维持 ESTIMATED。"),
  "baron_pit_floor_y": dict(refs=["R1-REF-003"], note="官方男爵坑底为深蓝青水体/地面+紫色符文，高差不可测；维持 ESTIMATED。"),
  "turrets_per_side": dict(refs=["R1-REF-023","R1-REF-006","R1-REF-010"], note="官方实机图可确认存在石雕像式防御塔（off23）及中路/下路红蓝图示塔位，但没有带版本确认的完整全图可逐座计数 11×2；不符合升级条件，维持 ESTIMATED。"),
  "inhibitors_per_side": dict(refs=["R1-REF-018","R1-REF-001"], note="总览图/概念图可见基地内建筑群但不可可靠计数 3 座；无当前版本官方数值资料，维持 ESTIMATED。"),
  "nexus_per_side": dict(refs=["R1-REF-001","R1-REF-018"], note="基地中心可见单一大型水晶（插画/概念图），无官方实机全图确认；维持 ESTIMATED。"),
  "grass_cluster_density": dict(refs=["R1-REF-003","R1-REF-006","R1-REF-010","R1-REF-013"], note="G-10：官方为长条连续高草带（河岸、三角草、中草外推、营地周边），我方现状 30 个椭圆草丛区/2,384 片草叶偏小且离散；但仍缺少官方分布图/数量依据，维持 UNKNOWN。"),
  "winter_map_end_date": dict(refs=[], note="官方 2024 dev 地图改动文章不涉及 WINTER_2026 季节变体结束日期；维持 UNKNOWN。"),
}

for p in reg["parameters"]:
    pid = p["parameter_id"]
    if pid in R1:
        p["r1_confidence"] = p["confidence"]
        p["r1_confidence_changed"] = False
        p["r1_evidence_refs"] = R1[pid]["refs"]
        p["r1_note"] = R1[pid]["note"]

reg["parameters"].append({
    "parameter_id": "map_standard_orientation",
    "parameter_name": "标准俯视方位（官方 2024 基础地图）",
    "value": {
        "blue_base": "bottom_left",
        "red_base": "top_right",
        "river": "top_left_to_bottom_right",
        "baron_pit": "upper_left_river_bay",
        "dragon_pit": "lower_right_river_bay"
    },
    "unit": "enum",
    "confidence": "ESTIMATED",
    "source_reference_ids": ["R1-REF-001", "R1-REF-014", "R1-REF-018"],
    "estimation_method": "官方 dev 文章概念/示意俯视图（off13/off17）与官方实机局部图上下文（off03/off09/off12）交叉核对；总览图插画（VERSION_UNVERIFIED）同向佐证",
    "remarks": "全部参考图一致指向标准俯视蓝左下/红右上、河道左上→右下、男爵坑左上/龙坑右下。因示意图非最终实机、总览图未验证，按规则只能 ESTIMATED。现有 M5.8.3 模型原始俯视呈垂直镜像（G-01 CRITICAL），且注册表旧备注将蓝方 (-384,-384) 误称『西南』；M5.8.4 必须首先统一坐标系。",
    "r1_confidence": "ESTIMATED",
    "r1_confidence_changed": False,
    "r1_evidence_refs": ["R1-REF-001", "R1-REF-014", "R1-REF-018", "R1-REF-003", "R1-REF-010", "R1-REF-013"],
    "r1_note": "本轮新增参数，用于锁定 G-01 修复目标；待负责人确认坐标系约定。"
})

reg["schema_version"] = "m5.8.3-r1-parameter-registry-v2"
reg["r1_reassessment"] = {
    "assessed_on": "2026-12-17",
    "task_file": "M5.8.3.1.md",
    "evidence_library": [
        "tasks/_official_stage（29 张，已逐张打开；详见 M5.8.3_R1_OFFICIAL_REFERENCE_MANIFEST.json）",
        "M5.8.3_R1_REFERENCE_ANALYSIS.md",
        "M5.8.3_R1_VISUAL_GAP_AUDIT.md",
        "M5.8.3_R1/comparisons/*（同视角对照图）"
    ],
    "summary": {
        "parameters_before": 33,
        "estimated_before": 31,
        "unknown_before": 2,
        "upgraded_to_verified": 0,
        "downgraded": 0,
        "new_parameters": 1,
        "parameters_after": 34,
        "parameters_after_estimated": 32,
        "parameters_after_unknown": 2
    },
    "key_findings": [
        "库内没有『已确认当前版本的高清全图实机/正交地图』：总览图.jpg 无来源(VERSION_UNVERIFIED)，off13/14/17 是官方概念示意(非最终实机)，off02–12 是 2024 dev 文章实机局部俯视，off23 是局内截图但 patch 未标注。",
        "因此没有任何参数满足升级 VERIFIED 的测量依据；全部原 ESTIMATED/UNKNOWN 保持不变，仅在每条参数补充 R1 证据与缺口说明。",
        "G-01 CRITICAL：官方标准俯视蓝左下/红右上、河道左上→右下、男爵坑左上/龙坑右下；现有模型原始俯视蓝左上/红右下、河道左下→右上、龙坑右上/男爵坑左下（垂直镜像）。且 base_blue 旧备注『西南』与渲染不符。",
        "G-04/05/06/07：三路等宽直线带 vs 官方有机曲线/宽窄变化；河道渲染宽约 144（rw=72 半宽）与注册表区间不一致；双坑 8.8% 与基地 17.6% 目测小于官方插画示意，且两坑造型同款缺区分。"
    ]
}
reg["r1_evidence_files"] = [
    "M5.8.3_R1/M5.8.3_R1_OFFICIAL_REFERENCE_INDEX.md",
    "M5.8.3_R1/M5.8.3_R1_OFFICIAL_REFERENCE_MANIFEST.json",
    "M5.8.3_R1/M5.8.3_R1_REFERENCE_ANALYSIS.md",
    "M5.8.3_R1/M5.8.3_R1_VISUAL_GAP_AUDIT.md",
    "M5.8.3_R1/M5.8.3_R1_MAP_PARAMETER_REASSESSMENT.md",
    "M5.8.3_R1/comparisons/M5.8.3_R1_comparison_overview.png",
    "M5.8.3_R1/comparisons/M5.8.3_R1_comparison_pits.png",
    "M5.8.3_R1/comparisons/M5.8.3_R1_comparison_lane_turret_base.png",
    "M5.8.3_R1/comparisons/M5.8.3_R1_comparison_forest_brush_cliff.png"
]

with open(path, "w", encoding="utf-8") as f:
    json.dump(reg, f, ensure_ascii=False, indent=2)
print("UPDATED", path, "params:", len(reg["parameters"]))