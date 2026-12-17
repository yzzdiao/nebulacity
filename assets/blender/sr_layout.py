# -*- coding: utf-8 -*-
"""
NebulaCity — Summoner's Rift 地图基准布局（M5.8.2 提取，M5.8.3 复用）。

这是 Blender 程序化脚本共享的「地图参数唯一来源」：
- 三路 / 河道 / 四野区 / 双基地 / 龙坑男爵坑的关键控制点
- 坐标换算：蓝图 (bx,bz) ∈ [0,1024] -> 世界 (x,z)=(bx-512,bz-512) -> Blender (x,-z,y)（Z-up）
- 高度场 ground_height(bx,bz) 与 M5.8.2 逐字一致（不得改动，否则会破坏已有地形基准）
- 塔位规则 tower_slots() 与 M5.8.2 逐字一致（22 塔，ESTIMATED）

所有数值均为 ESTIMATED（见 M5.8.2/MAP_PARAMETER_REGISTRY.json），不得宣称官方精确坐标。
"""
import math

WORLD_HALF = 512.0
SEED = 20261217

# ---- 关键控制点（蓝图坐标，ESTIMATED）----
BLUE_BASE = (128.0, 128.0)
RED_BASE = (896.0, 896.0)
DRAGON_PIT = (640.0, 380.0)
BARON_PIT = (380.0, 640.0)

LANES = {
    "TOP": [(128, 128), (128, 700), (220, 880), (896, 896)],
    "MID": [(128, 128), (320, 320), (512, 512), (704, 704), (896, 896)],
    "BOT": [(128, 128), (700, 128), (880, 220), (896, 896)],
}
RIVER = [(150, 900), (320, 700), (512, 512), (700, 320), (900, 150)]
JUNGLES = {
    "BLUETOP": (-312.0, 88.0),   # 世界坐标
    "BLUEBOT": (88.0, -312.0),
    "RED_TOP": (-112.0, 338.0),
    "RED_BOT": (338.0, -112.0),
}
LANE_WIDTH = {"TOP": 44.0, "MID": 48.0, "BOT": 44.0}


def bp2world(bx, bz):
    return (bx - WORLD_HALF, bz - WORLD_HALF)


def world2bp(x, z):
    return (x + WORLD_HALF, z + WORLD_HALF)


def world2blender(x, z, y=0.0):
    return (x, -z, y)


def place(bx, bz, y=0.0):
    """蓝图坐标 -> Blender 坐标（Z-up）。"""
    x, z = bp2world(bx, bz)
    return world2blender(x, z, y)


def place_world(x, z, y=0.0):
    """世界坐标（Three.js 的 X/Z 平面）-> Blender 坐标（Z-up）。"""
    return world2blender(x, z, y)


def dist_to_polyline(px, pz, points):
    best = float("inf")
    for i in range(len(points) - 1):
        ax, az = points[i]
        bx, bz = points[i + 1]
        dx, dz = bx - ax, bz - az
        l2 = dx * dx + dz * dz
        if l2 == 0:
            continue
        t = max(0.0, min(1.0, ((px - ax) * dx + (pz - az) * dz) / l2))
        cx, cz = ax + t * dx, az + t * dz
        d = math.hypot(px - cx, pz - cz)
        if d < best:
            best = d
    return best


def ground_height(bx, bz):
    """统一高度场：基础起伏 + 边界崖 + 河道下凹 + 三路压平 + 基地台地 + 坑体。
    与 M5.8.2 m5_8_2_blockout.py 完全一致（M5.8.3 不得修改）。"""
    h = 2.0 * math.sin(bx * 0.012) * math.cos(bz * 0.011) + 1.2 * math.sin(bx * 0.027 + bz * 0.019)
    edge = min(bx, bz, 1024.0 - bx, 1024.0 - bz)
    if edge < 60.0:
        h += (60.0 - edge) / 60.0 * 22.0
    dr = dist_to_polyline(bx, bz, RIVER)
    rw = 72.0
    if dr < rw:
        t = 1.0 - dr / rw
        h = h * (1 - t) + (-24.0) * t
    for lane in LANES.values():
        dl = dist_to_polyline(bx, bz, lane)
        if dl < 30.0:
            t = 1.0 - dl / 30.0
            h = h * (1 - t) + 0.0 * t
    for base in (BLUE_BASE, RED_BASE):
        db = math.hypot(bx - base[0], bz - base[1])
        if db < 90.0:
            t = 1.0 - db / 90.0
            h = h * (1 - t) + 6.0 * t
    for pit in (DRAGON_PIT, BARON_PIT):
        dp = math.hypot(bx - pit[0], bz - pit[1])
        if dp < 48.0:
            t = 1.0 - dp / 48.0
            h = h * (1 - t) + (-12.0) * t
    return h


def ground_height_world(x, z):
    bx, bz = world2bp(x, z)
    return ground_height(bx, bz)


def resample_polyline(points, per_seg):
    out = []
    for i in range(len(points) - 1):
        ax, az = points[i]
        bx, bz = points[i + 1]
        for k in range(per_seg):
            t = k / float(per_seg)
            out.append((ax + (bx - ax) * t, az + (bz - az) * t))
    out.append(points[-1])
    return out


def lerp_point(path, t):
    """沿折线按全局参数 t∈[0,1] 取点（与 M5.8.2 塔位算法一致）。"""
    segs = len(path) - 1
    ft = min(t * segs, segs - 1e-6)
    idx = int(ft)
    lt = ft - idx
    ax, az = path[idx]
    bx, bz = path[idx + 1]
    return (ax + (bx - ax) * lt, az + (bz - az) * lt)


def tower_slots():
    """22 座防御塔的蓝图坐标与名称（与 M5.8.2 完全一致，ESTIMATED）。"""
    slots = []
    idx = {"BLUE": 0, "RED": 0}
    for team, lane_name, tvals, tiers in (
        ("BLUE", "TOP", [0.42, 0.32, 0.22], ["OUTER", "INNER", "INHIBITOR"]),
        ("BLUE", "MID", [0.42, 0.32, 0.22], ["OUTER", "INNER", "INHIBITOR"]),
        ("BLUE", "BOT", [0.42, 0.32, 0.22], ["OUTER", "INNER", "INHIBITOR"]),
        ("RED", "TOP", [0.58, 0.68, 0.78], ["OUTER", "INNER", "INHIBITOR"]),
        ("RED", "MID", [0.58, 0.68, 0.78], ["OUTER", "INNER", "INHIBITOR"]),
        ("RED", "BOT", [0.58, 0.68, 0.78], ["OUTER", "INNER", "INHIBITOR"]),
    ):
        for tv, tier in zip(tvals, tiers):
            bx, bz = lerp_point(LANES[lane_name], tv)
            idx[team] += 1
            slots.append({
                "name": "SR_TOWER_%s_%s_%s_%03d" % (team, lane_name, tier, idx[team]),
                "team": team, "lane": lane_name, "tier": tier, "index": idx[team],
                "bp": (bx, bz), "y": ground_height(bx, bz), "base_tower": False,
            })
    for team, base in (("BLUE", BLUE_BASE), ("RED", RED_BASE)):
        for k, ang in enumerate((0.6, 2.4)):
            bx, bz = base[0] + 38 * math.cos(ang), base[1] + 38 * math.sin(ang)
            idx[team] += 1
            slots.append({
                "name": "SR_TOWER_%s_BASE_BASE_%03d" % (team, idx[team]),
                "team": team, "lane": "BASE", "tier": "BASE", "index": idx[team],
                "bp": (bx, bz), "y": 12.0, "base_tower": True,
            })
    return slots


def nearest_point_on_polyline(px, pz, points):
    """返回 (最近点 x, z, 距离, 弧长参数 t∈[0,1])。"""
    best = (None, None, float("inf"), 0.0)
    total = 0.0
    seg_lens = [math.hypot(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1])
                for i in range(len(points) - 1)]
    total = sum(seg_lens) or 1.0
    acc = 0.0
    for i in range(len(points) - 1):
        ax, az = points[i]
        bx, bz = points[i + 1]
        dx, dz = bx - ax, bz - az
        l2 = dx * dx + dz * dz
        t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (pz - az) * dz) / l2))
        cx, cz = ax + t * dx, az + t * dz
        d = math.hypot(px - cx, pz - cz)
        if d < best[2]:
            best = (cx, cz, d, (acc + t * seg_lens[i]) / total)
        acc += seg_lens[i]
    return best