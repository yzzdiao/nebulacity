# -*- coding: utf-8 -*-
"""
M5.8.3 — Summoner's Rift Environment & Landmark Construction（程序化构建脚本）

运行方式（Blender 5.x 后台）：
  blender --background --python assets/blender/m5_8_3_environment.py

输入：
  - assets/blender/sr_layout.py            地图基准参数（与 M5.8.2 一致）
  - apps/web/src/scene/rift/environment.config.json   环境分布唯一配置源（森林/草丛/岩石/岩壁/墙体/坑）

输出：
  - assets/blender/SUMMONERS_RIFT_ENVIRONMENT.blend
  - assets/blender/export/summoners_rift_environment.glb
  - assets/blender/export/m5_8_3_stats.json

全原创程序化几何 + PBR 材质参数（无外部贴图/模型，不复制 Riot 资源）。
坐标：配置为世界 XZ（蓝图-512）；Builder 内部用 (x, up=y, z) 世界式局部坐标，写出时转 Blender Z-up (x, -z, y)。
"""
import bpy
import bmesh
import json
import math
import os
import random
import sys
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import sr_layout as L  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(SCRIPT_DIR))
CONFIG_PATH = os.path.join(ROOT, "apps", "web", "src", "scene", "rift", "environment.config.json")
BLEND_PATH = os.path.join(ROOT, "assets", "blender", "SUMMONERS_RIFT_ENVIRONMENT.blend")
EXPORT_DIR = os.path.join(ROOT, "assets", "blender", "export")
GLB_PATH = os.path.join(EXPORT_DIR, "summoners_rift_environment.glb")
STATS_PATH = os.path.join(EXPORT_DIR, "m5_8_3_stats.json")
os.makedirs(EXPORT_DIR, exist_ok=True)

T0 = time.time()
with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
    CFG = json.load(fh)

# ---------------------------------------------------------------------------
# 地图常量（世界坐标）
# ---------------------------------------------------------------------------
BLUE_W = L.bp2world(*L.BLUE_BASE)     # (-384, -384)
RED_W = L.bp2world(*L.RED_BASE)       # (384, 384)
DRAGON_W = L.bp2world(*L.DRAGON_PIT)  # (128, -132)
BARON_W = L.bp2world(*L.BARON_PIT)    # (-132, 128)
CAMP_W = list(L.JUNGLES.values())
W_RIVER_PTS = [L.bp2world(x, z) for (x, z) in L.RIVER]
W_LANE_HALF = {"TOP": 22.0, "MID": 24.0, "BOT": 22.0}


def ground_w(x, z):
    return L.ground_height_world(x, z)


def lane_clear_w(x, z):
    """到任一兵线边缘的最小距离（负值表示压在路面上）。"""
    bx, bz = L.world2bp(x, z)
    return min(L.dist_to_polyline(bx, bz, L.LANES[k]) - L.LANE_WIDTH[k] * 0.5 for k in L.LANES)


def river_dist_w(x, z):
    bx, bz = L.world2bp(x, z)
    return L.dist_to_polyline(bx, bz, L.RIVER)


def base_clear_w(x, z):
    """到基地台地边缘（r=90）的距离。"""
    return min(math.hypot(x - b[0], z - b[1]) for b in (BLUE_W, RED_W)) - 90.0


def pit_clear_w(x, z):
    """到坑体边缘（r=48）的距离。"""
    return min(math.hypot(x - p[0], z - p[1]) for p in (DRAGON_W, BARON_W)) - 48.0


def camp_dist_w(x, z):
    return min(math.hypot(x - c[0], z - c[1]) for c in CAMP_W)


# ---------------------------------------------------------------------------
# 场景清理 & Collection 结构
# ---------------------------------------------------------------------------
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)
for c in list(bpy.data.collections):
    try:
        bpy.data.collections.remove(c)
    except Exception:
        pass
for m in list(bpy.data.meshes):
    if m.users == 0:
        bpy.data.meshes.remove(m)
for cd in list(bpy.data.cameras):
    if cd.users == 0:
        bpy.data.cameras.remove(cd)
for ld in list(bpy.data.lights):
    if ld.users == 0:
        bpy.data.lights.remove(ld)
for mat in list(bpy.data.materials):
    if mat.users == 0:
        bpy.data.materials.remove(mat)

scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0

COLL_NAMES = [
    "00_ROOT", "01_TERRAIN", "02_LANES", "03_RIVER", "04_FOREST", "05_BRUSH",
    "06_ROCKS", "07_CLIFFS", "08_WALLS", "09_TURRETS", "10_BLUE_BASE",
    "11_RED_BASE", "12_DRAGON_PIT", "13_BARON_PIT", "14_LANDMARKS",
    "15_MATERIALS", "16_CAMERAS",
]
root_coll = bpy.data.collections.new("SUMMONERS_RIFT")
scene.collection.children.link(root_coll)
COLLS = {}
for _n in COLL_NAMES:
    _c = bpy.data.collections.new(_n)
    root_coll.children.link(_c)
    COLLS[_n] = _c


# ---------------------------------------------------------------------------
# 材质（PBR 参数；无外部贴图；工作台渲染用 diffuse_color）
# ---------------------------------------------------------------------------
def make_mat(name, rgb, rough=0.85, metallic=0.0, emission=None, emission_strength=0.0, double_sided=False):
    m = bpy.data.materials.new(name)
    m.diffuse_color = (rgb[0], rgb[1], rgb[2], 1.0)
    m.use_nodes = True
    m.use_backface_culling = not double_sided
    bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
        bsdf.inputs["Roughness"].default_value = rough
        bsdf.inputs["Metallic"].default_value = metallic
        if emission is not None:
            ec = bsdf.inputs.get("Emission Color") or bsdf.inputs.get("Emission")
            if ec is not None:
                ec.default_value = (emission[0], emission[1], emission[2], 1.0)
            es = bsdf.inputs.get("Emission Strength")
            if es is not None:
                es.default_value = emission_strength
    return m


MAT_DEFS = {
    # 任务书 §8 九类基础材质
    "GRASS":        ("MAT_ENV_GRASS",         (0.20, 0.36, 0.16), 0.92, 0.0, None, 0.0, False),
    "FOREST_FLOOR": ("MAT_ENV_FOREST_FLOOR",  (0.11, 0.21, 0.11), 0.95, 0.0, None, 0.0, False),
    "ROCK":         ("MAT_ENV_ROCK",          (0.38, 0.36, 0.33), 0.90, 0.0, None, 0.0, False),
    "ROCK_B":       ("MAT_ENV_ROCK_B",        (0.30, 0.29, 0.27), 0.92, 0.0, None, 0.0, False),
    "CLIFF":        ("MAT_ENV_CLIFF",         (0.33, 0.29, 0.25), 0.93, 0.0, None, 0.0, False),
    "CLIFF_DARK":   ("MAT_ENV_CLIFF_DARK",    (0.24, 0.22, 0.20), 0.95, 0.0, None, 0.0, False),
    "DIRT":         ("MAT_ENV_DIRT",          (0.44, 0.35, 0.24), 0.94, 0.0, None, 0.0, False),
    "STONE":        ("MAT_ENV_STONE",         (0.52, 0.50, 0.46), 0.80, 0.0, None, 0.0, False),
    "RIVERBANK":    ("MAT_ENV_RIVERBANK",     (0.26, 0.29, 0.26), 0.90, 0.0, None, 0.0, False),
    "STRUCTURE":    ("MAT_ENV_STRUCTURE",     (0.60, 0.57, 0.52), 0.72, 0.05, None, 0.0, False),
    "BRUSH":        ("MAT_ENV_BRUSH",         (0.17, 0.44, 0.17), 0.80, 0.0, None, 0.0, True),
    "BRUSH_DARK":   ("MAT_ENV_BRUSH_DARK",    (0.10, 0.27, 0.12), 0.85, 0.0, None, 0.0, True),
    # 植被 / 阵营 / 水体 / 坑
    "BARK":         ("MAT_ENV_BARK",          (0.24, 0.17, 0.12), 0.90, 0.0, None, 0.0, False),
    "LEAF_DARK":    ("MAT_ENV_LEAF_DARK",     (0.10, 0.25, 0.11), 0.85, 0.0, None, 0.0, False),
    "LEAF_MID":     ("MAT_ENV_LEAF_MID",      (0.16, 0.35, 0.15), 0.85, 0.0, None, 0.0, False),
    "LEAF_LIGHT":   ("MAT_ENV_LEAF_LIGHT",    (0.25, 0.46, 0.20), 0.82, 0.0, None, 0.0, False),
    "LEAF_PINE":    ("MAT_ENV_LEAF_PINE",     (0.08, 0.24, 0.15), 0.86, 0.0, None, 0.0, False),
    "LEAF_PINE_LIGHT": ("MAT_ENV_LEAF_PINE_LIGHT", (0.13, 0.33, 0.20), 0.84, 0.0, None, 0.0, False),
    "FACTION_BLUE": ("MAT_ENV_FACTION_BLUE",  (0.14, 0.32, 0.62), 0.55, 0.15, None, 0.0, False),
    "FACTION_RED":  ("MAT_ENV_FACTION_RED",   (0.62, 0.17, 0.15), 0.55, 0.15, None, 0.0, False),
    "GLOW_BLUE":    ("MAT_ENV_GLOW_BLUE",     (0.22, 0.56, 0.95), 0.30, 0.0, (0.15, 0.45, 1.0), 2.5, False),
    "GLOW_RED":     ("MAT_ENV_GLOW_RED",      (0.95, 0.35, 0.22), 0.30, 0.0, (1.0, 0.28, 0.12), 2.5, False),
    "GLOW_PIT":     ("MAT_ENV_GLOW_PIT",      (0.55, 0.30, 0.85), 0.35, 0.0, (0.45, 0.20, 0.90), 1.8, False),
    "WATER":        ("MAT_ENV_WATER",         (0.12, 0.34, 0.56), 0.12, 0.05, None, 0.0, False),
    "PIT_FLOOR":    ("MAT_ENV_PIT_FLOOR",     (0.14, 0.13, 0.12), 0.95, 0.0, None, 0.0, False),
}
MATS = {k: make_mat(*v) for k, v in MAT_DEFS.items()}


# ---------------------------------------------------------------------------
# 坐标/几何工具
# ---------------------------------------------------------------------------
ICO_CACHE = {}


def ico_unit(subdiv):
    if subdiv in ICO_CACHE:
        return ICO_CACHE[subdiv]
    bm = bmesh.new()
    try:
        bmesh.ops.create_icosphere(bm, subdivisions=subdiv, radius=1.0)
    except TypeError:
        bmesh.ops.create_icosphere(bm, subdivisions=subdiv, diameter=1.0)
    bm.verts.ensure_lookup_table()
    verts = [(v.co.x, v.co.y, v.co.z) for v in bm.verts]
    faces = [tuple(v.index for v in f.verts) for f in bm.faces]
    bm.free()
    ICO_CACHE[subdiv] = (verts, faces)
    return verts, faces


class MB:
    """Mesh builder：局部坐标 (x, y=上, z)，写出时转 Blender (x, -z, y)。"""

    def __init__(self):
        self.verts = []
        self.faces = []
        self.fmat = []

    def add(self, verts, faces, mat, yaw_deg=0.0, offset=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0)):
        a = math.radians(yaw_deg)
        ca, sa = math.cos(a), math.sin(a)
        sx, sy, sz = scale
        ox, oy, oz = offset
        base = len(self.verts)
        for (x, y, z) in verts:
            x *= sx
            y *= sy
            z *= sz
            xr = x * ca - z * sa
            zr = x * sa + z * ca
            self.verts.append((xr + ox, y + oy, zr + oz))
        for f in faces:
            self.faces.append(tuple(base + i for i in f))
            self.fmat.append(mat)

    def add_cyl(self, y0, y1, r0, r1, seg, mat, center=(0.0, 0.0), phase_deg=0.0, jitter=0.0, seed=0, scale_z=1.0):
        rng = random.Random(seed)
        verts = []
        for i in range(seg):
            ang = math.radians(phase_deg) + 2.0 * math.pi * i / seg
            f = 1.0 + jitter * (rng.random() * 2.0 - 1.0) if jitter else 1.0
            verts.append((center[0] + math.cos(ang) * r0 * f, y0, center[1] + math.sin(ang) * r0 * f * scale_z))
        faces = []
        if r1 <= 1e-4:
            apex = len(verts)
            verts.append((center[0], y1, center[1]))
            for i in range(seg):
                faces.append((i, (i + 1) % seg, apex))
            faces.append(tuple(reversed(range(seg))))
        else:
            for i in range(seg):
                ang = math.radians(phase_deg) + 2.0 * math.pi * i / seg
                f = 1.0 + jitter * (rng.random() * 2.0 - 1.0) if jitter else 1.0
                verts.append((center[0] + math.cos(ang) * r1 * f, y1, center[1] + math.sin(ang) * r1 * f * scale_z))
            for i in range(seg):
                n = (i + 1) % seg
                faces.append((i, n, seg + n, seg + i))
            faces.append(tuple(range(seg, 2 * seg)))
            faces.append(tuple(reversed(range(seg))))
        self.add(verts, faces, mat)

    def add_blob(self, center, radii, mat, subdiv=1, jitter=0.14, seed=0, yaw_deg=0.0):
        uverts, ufaces = ico_unit(subdiv)
        rng = random.Random(seed)
        verts = []
        rx, ry, rz = radii
        for (x, y, z) in uverts:
            f = 1.0 + jitter * (rng.random() * 2.0 - 1.0)
            verts.append((x * rx * f, y * ry * f, z * rz * f))
        self.add(verts, ufaces, mat, yaw_deg=yaw_deg, offset=center)

    def add_octa(self, center, r, h, mat, seg=4, phase_deg=45.0):
        verts = [(0.0, -h * 0.5, 0.0), (0.0, h * 0.5, 0.0)]
        for i in range(seg):
            ang = math.radians(phase_deg) + 2.0 * math.pi * i / seg
            verts.append((math.cos(ang) * r, 0.0, math.sin(ang) * r))
        faces = []
        for i in range(seg):
            n = (i + 1) % seg
            faces.append((0, 2 + n, 2 + i))
            faces.append((1, 2 + i, 2 + n))
        self.add(verts, faces, mat, offset=center)

    def add_box(self, sx, sy, sz, center, mat, yaw_deg=0.0):
        hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
        verts = [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, -hy, hz), (-hx, -hy, hz),
                 (-hx, hy, -hz), (hx, hy, -hz), (hx, hy, hz), (-hx, hy, hz)]
        faces = [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
        self.add(verts, faces, mat, yaw_deg=yaw_deg, offset=center)

    def add_tier(self, y0, y1, rx0, rz0, rx1, rz1, seg, mat, seed=0, center=(0.0, 0.0), top_off=(0.0, 0.0),
                 jitter=0.12, ang_jitter=0.4):
        rng = random.Random(seed)
        verts = []
        for (y, rx, rz, ox, oz) in ((y0, rx0, rz0, center[0], center[1]),
                                    (y1, rx1, rz1, center[0] + top_off[0], center[1] + top_off[1])):
            for i in range(seg):
                ang = 2.0 * math.pi * i / seg + rng.uniform(-ang_jitter, ang_jitter) / seg
                f = 1.0 + jitter * (rng.random() * 2.0 - 1.0)
                verts.append((ox + math.cos(ang) * rx * f, y, oz + math.sin(ang) * rz * f))
        faces = []
        for i in range(seg):
            n = (i + 1) % seg
            faces.append((i, n, seg + n, seg + i))
        faces.append(tuple(range(seg, 2 * seg)))
        faces.append(tuple(reversed(range(seg))))
        self.add(verts, faces, mat)

    def add_blade(self, base, height, width, edge_ang, lean_x, lean_z, mat):
        bx, by, bz = base
        ex, ez = math.cos(edge_ang), math.sin(edge_ang)
        mx, my, mz = bx + lean_x * 0.55, by + height * 0.58, bz + lean_z * 0.55
        tx, ty, tz = bx + lean_x, by + height, bz + lean_z
        w0, w1 = width * 0.5, width * 0.31
        verts = [
            (bx - ex * w0, by, bz - ez * w0), (bx + ex * w0, by, bz + ez * w0),
            (mx - ex * w1, my, mz - ez * w1), (mx + ex * w1, my, mz + ez * w1),
            (tx, ty, tz),
        ]
        faces = [(0, 1, 3, 2), (2, 3, 4)]
        self.add(verts, faces, mat)

    def finalize(self, name, coll, origin_world=None, origin_y=0.0, closed=True, custom=None):
        mat_keys = []
        for k in self.fmat:
            if k not in mat_keys:
                mat_keys.append(k)
        verts_b = [(vx, -vz, vy) for (vx, vy, vz) in self.verts]
        mesh = bpy.data.meshes.new(name + "_mesh")
        mesh.from_pydata(verts_b, [], self.faces)
        for k in mat_keys:
            mesh.materials.append(MATS[k])
        idx_map = {k: i for i, k in enumerate(mat_keys)}
        for i, poly in enumerate(mesh.polygons):
            poly.material_index = idx_map[self.fmat[i]]
            poly.use_smooth = False
        mesh.update()
        if closed:
            bm = bmesh.new()
            bm.from_mesh(mesh)
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
            bm.to_mesh(mesh)
            bm.free()
        obj = bpy.data.objects.new(name, mesh)
        COLLS[coll].objects.link(obj)
        if origin_world is not None:
            obj.location = (origin_world[0], -origin_world[1], origin_y)
        if custom:
            for ck, cv in custom.items():
                obj[ck] = cv
        return obj


PLACEMENTS = []
STATS = {
    "trees": {"total": 0, "by_variant": {}, "by_region": {}},
    "brushes": {"regions": 0, "blades": 0, "by_variant": {}},
    "rocks": {"total": 0, "by_region": {}},
    "cliffs": 0, "walls": 0, "roadstones": 0, "towers": 0, "baseWalls": 0, "gates": 0,
    "obelisks": 0, "pitRocks": 0,
}
WARNINGS = []
BRUSH_EXCLUDE = []   # (x, z, rx, rz, rot_rad)
TREE_POINTS = []
ROCK_POINTS = []
CLIFF_POINTS = []    # (x, z, radius)
WALL_SEGS = []       # (x, z, half_len, dir_x, dir_z, half_thick)


def record(name, coll, kind, region, variant, x, z, base_y, scale=1.0, rotation=0.0):
    PLACEMENTS.append({
        "name": name, "collection": coll, "kind": kind, "region": region, "variant": variant,
        "position": [round(x, 2), round(z, 2)], "baseY": round(base_y, 2),
        "scale": round(scale, 3), "rotationDeg": round(rotation % 360.0, 1),
    })


# ---------------------------------------------------------------------------
# 1) 01_TERRAIN：连续高度场（M5.8.2 同款 96×96）+ 分面多材质
# ---------------------------------------------------------------------------
def build_terrain():
    N = 128
    verts = []
    faces = []
    for j in range(N + 1):
        for i in range(N + 1):
            bx = i / float(N) * 1024.0
            bz = j / float(N) * 1024.0
            h = L.ground_height(bx, bz)
            verts.append(L.place(bx, bz, h))
    fmats = []
    jungle_bp = [(c[0] + 512.0, c[1] + 512.0) for c in CAMP_W]
    for j in range(N):
        for i in range(N):
            a = j * (N + 1) + i
            d = a + (N + 1)
            c = d + 1
            b = a + 1
            faces.append((a, d, c, b))
            bx = (i + 0.5) / float(N) * 1024.0
            bz = (j + 0.5) / float(N) * 1024.0
            edge = min(bx, bz, 1024.0 - bx, 1024.0 - bz)
            dr = L.dist_to_polyline(bx, bz, L.RIVER)
            if edge < 44.0:
                fmats.append("ROCK")
            elif dr < 86.0:
                fmats.append("RIVERBANK")
            elif any(math.hypot(bx - c[0], bz - c[1]) < 152.0 for c in jungle_bp):
                fmats.append("FOREST_FLOOR")
            else:
                fmats.append("GRASS")
    mat_keys = ["GRASS", "FOREST_FLOOR", "RIVERBANK", "ROCK"]
    mesh = bpy.data.meshes.new("SR_TERRAIN_BASE_001_mesh")
    mesh.from_pydata(verts, [], faces)
    for k in mat_keys:
        mesh.materials.append(MATS[k])
    for i, poly in enumerate(mesh.polygons):
        poly.material_index = mat_keys.index(fmats[i])
        poly.use_smooth = False
    mesh.update()
    obj = bpy.data.objects.new("SR_TERRAIN_BASE_001", mesh)
    COLLS["01_TERRAIN"].objects.link(obj)
    record("SR_TERRAIN_BASE_001", "01_TERRAIN", "terrain", "MAP", "multi-material", 0, 0, 0)
    return obj


def make_ribbon(name, coll, points_bp, width, y_fn, mat_key, per_seg=18):
    path = L.resample_polyline(points_bp, per_seg)
    mb = MB()
    for k, (bx, bz) in enumerate(path):
        prev = path[max(0, k - 1)]
        nxt = path[min(len(path) - 1, k + 1)]
        tx, tz = nxt[0] - prev[0], nxt[1] - prev[1]
        ln = math.hypot(tx, tz) or 1.0
        nx, nz = -tz / ln, tx / ln
        for s in (-1, 1):
            px, pz = bx + s * nx * width / 2.0, bz + s * nz * width / 2.0
            wx, wz = L.bp2world(px, pz)
            mb.verts.append((wx, y_fn(px, pz), wz))
    for k in range(len(path) - 1):
        a = 2 * k
        mb.faces.append((a, a + 1, a + 3, a + 2))
        mb.fmat.append(mat_key)
    return mb.finalize(name, coll, origin_world=None, closed=False)


# ---------------------------------------------------------------------------
# 2) 02_LANES / 03_RIVER
# ---------------------------------------------------------------------------
def lane_y_fn(lane):
    def fn(bx, bz):
        if lane == "MID" and L.dist_to_polyline(bx, bz, L.RIVER) < 42.0:
            return 8.2
        return L.ground_height(bx, bz) + 0.65
    return fn


def build_lanes_river():
    for lname in ("TOP", "MID", "BOT"):
        make_ribbon("SR_%s_LANE_PATH_001" % lname, "02_LANES", L.LANES[lname],
                    L.LANE_WIDTH[lname], lane_y_fn(lname), "DIRT")
        record("SR_%s_LANE_PATH_001" % lname, "02_LANES", "lane", lname, "DIRT", 0, 0, 0)
    make_ribbon("SR_RIVER_BED_001", "03_RIVER", L.RIVER, 70.0,
                lambda bx, bz: L.ground_height(bx, bz) + 0.3, "RIVERBANK")
    make_ribbon("SR_RIVER_WATER_001", "03_RIVER", L.RIVER, 58.0, lambda bx, bz: -20.0, "WATER")
    record("SR_RIVER_BED_001 / SR_RIVER_WATER_001", "03_RIVER", "river", "RIVER", "RIVERBANK+WATER", 0, 0, -20)


# ---------------------------------------------------------------------------
# 3) 建筑：基地 / 防御塔 / 地标
# ---------------------------------------------------------------------------
def build_base(side, center, coll, faction_key, glow_key):
    cx, cz = center
    # 台地：r=90，y=5..8
    mb = MB()
    mb.add_cyl(5.0, 8.0, 90.0, 88.0, 24, "STRUCTURE", jitter=0.01, seed=11)
    mb.finalize("SR_%s_BASE_PLATFORM_001" % side, coll, origin_world=(cx, cz), origin_y=0.0)
    record("SR_%s_BASE_PLATFORM_001" % side, coll, "base", side, "platform", cx, cz, 5.0)

    # 地面铺装
    mb = MB()
    mb.add_cyl(8.0, 8.35, 84.0, 83.0, 20, "STONE", jitter=0.005, seed=12)
    mb.finalize("SR_%s_BASE_FLOOR_001" % side, coll, origin_world=(cx, cz), origin_y=0.0)
    record("SR_%s_BASE_FLOOR_001" % side, coll, "base", side, "floor", cx, cz, 8.0)

    # Nexus：阶梯基座 + 八棱塔柱 + 悬浮晶体 + 4 阵营小尖塔
    mb = MB()
    mb.add_cyl(0.0, 2.6, 21.0, 19.0, 8, "STRUCTURE", phase_deg=22.5)
    mb.add_cyl(2.6, 3.2, 18.0, 16.0, 8, "STONE", phase_deg=22.5)
    mb.add_cyl(3.2, 13.5, 9.2, 5.2, 8, "STONE", phase_deg=22.5)
    mb.add_cyl(13.5, 14.8, 6.4, 6.4, 8, "STRUCTURE", phase_deg=22.5)
    for k in range(4):
        ang = math.radians(45 + 90 * k)
        px, pz = 14.5 * math.cos(ang), 14.5 * math.sin(ang)
        mb.add_cyl(3.2, 10.8, 1.9, 1.1, 6, faction_key, center=(px, pz))
        mb.add_blob((px, 12.0, pz), (1.5, 1.5, 1.5), glow_key, subdiv=0, jitter=0.05, seed=60 + k)
    # 悬浮核心晶体
    mb.add_octa((0.0, 20.5, 0.0), 6.2, 15.0, glow_key, seg=4)
    mb.add_octa((0.0, 20.5, 0.0), 8.2, 2.2, faction_key, seg=4)
    mb.finalize("SR_%s_BASE_NEXUS_001" % side, coll, origin_world=(cx, cz), origin_y=8.0)
    record("SR_%s_BASE_NEXUS_001" % side, coll, "landmark", side, "nexus", cx, cz, 8.0)

    # Inhibitor ×3
    for k, ang in enumerate((0.0, 2.094, 4.189)):
        ix, iz = cx + 52.0 * math.cos(ang), cz + 52.0 * math.sin(ang)
        mb = MB()
        mb.add_cyl(-0.3, 2.0, 8.0, 7.2, 8, "STRUCTURE", phase_deg=22.5)
        mb.add_cyl(2.0, 8.8, 3.6, 2.3, 8, "STONE", phase_deg=22.5)
        mb.add_cyl(8.8, 9.6, 3.0, 3.0, 8, faction_key, phase_deg=22.5)
        mb.add_octa((0.0, 13.4, 0.0), 3.4, 8.0, glow_key, seg=4)
        mb.finalize("SR_%s_BASE_INHIBITOR_%03d" % (side, k + 1), coll,
                    origin_world=(ix, iz), origin_y=8.0)
        record("SR_%s_BASE_INHIBITOR_%03d" % (side, k + 1), coll, "landmark", side, "inhibitor", ix, iz, 8.0)

    # 阵营识别方尖碑 ×4（14_LANDMARKS，r=66，避开三路出口走廊与防御塔）
    angles = (130, 180, 245, 305) if side == "BLUE" else (15, 65, 115, 320)
    for k, adeg in enumerate(angles):
        a = math.radians(adeg)
        ox, oz = cx + 66.0 * math.cos(a), cz + 66.0 * math.sin(a)
        mb = MB()
        mb.add_cyl(-0.3, 1.2, 3.4, 3.0, 6, "STRUCTURE", phase_deg=30)
        mb.add_cyl(1.2, 10.8, 2.2, 1.2, 6, "STONE", phase_deg=30)
        mb.add_cyl(6.8, 7.6, 2.0, 2.0, 6, faction_key, phase_deg=30)
        mb.add_octa((0.0, 12.4, 0.0), 1.35, 3.0, glow_key, seg=4)
        mb.finalize("SR_%s_LANDMARK_OBELISK_%03d" % (side, k + 1), "14_LANDMARKS",
                    origin_world=(ox, oz), origin_y=8.0)
        record("SR_%s_LANDMARK_OBELISK_%03d" % (side, k + 1), "14_LANDMARKS", "landmark", side, "obelisk", ox, oz, 8.0)
        STATS["obelisks"] += 1


def build_towers():
    """22 座防御塔：塔位与名称严格继承 sr_layout.tower_slots()（= M5.8.2，ESTIMATED）。"""
    for slot in L.tower_slots():
        team = slot["team"]
        fac = "FACTION_BLUE" if team == "BLUE" else "FACTION_RED"
        glow = "GLOW_BLUE" if team == "BLUE" else "GLOW_RED"
        bx, bz = slot["bp"]
        x, z = L.bp2world(bx, bz)
        base_y = 8.0 if slot["base_tower"] else L.ground_height(bx, bz)
        mb = MB()
        # 塔基（八边形两步台阶，下沉 1.2 m 与地面衔接）
        mb.add_cyl(-1.2, 1.2, 7.2, 6.6, 8, "STRUCTURE", phase_deg=22.5)
        mb.add_cyl(1.2, 2.6, 5.8, 5.2, 8, "STRUCTURE", phase_deg=22.5)
        mb.add_cyl(2.6, 3.5, 5.6, 5.5, 8, fac, phase_deg=22.5)
        # 四向扶壁
        for k in range(4):
            a = math.radians(45 + 90 * k)
            px, pz = 4.6 * math.cos(a), 4.6 * math.sin(a)
            mb.add_box(2.2, 4.6, 2.4, (px, 4.4, pz), "STONE", yaw_deg=45 + 90 * k)
        # 塔身
        mb.add_cyl(2.6, 15.6, 3.7, 2.6, 8, "STONE", phase_deg=22.5)
        mb.add_cyl(9.0, 10.4, 3.3, 3.3, 8, "STRUCTURE", phase_deg=22.5)
        # 塔肩与塔顶
        mb.add_cyl(15.6, 17.8, 3.5, 4.0, 8, "STRUCTURE", phase_deg=22.5)
        mb.add_cyl(17.8, 21.4, 3.0, 1.7, 8, "STRUCTURE", phase_deg=22.5)
        mb.add_cyl(21.4, 22.4, 2.2, 2.0, 8, fac, phase_deg=22.5)
        # 四角垛口
        for k in range(4):
            a = math.radians(45 + 90 * k)
            mb.add_box(1.1, 1.8, 1.1, (3.2 * math.cos(a), 18.6, 3.2 * math.sin(a)), "STRUCTURE", yaw_deg=45 + 90 * k)
        # 阵营核心晶体
        mb.add_octa((0.0, 19.8, 0.0), 1.6, 6.2, glow, seg=4)
        mb.finalize(slot["name"], "09_TURRETS", origin_world=(x, z), origin_y=base_y,
                    custom={"tower_side": team, "tower_lane": slot["lane"], "tower_tier": slot["tier"],
                            "tower_position_confidence": "ESTIMATED"})
        record(slot["name"], "09_TURRETS", "turret", team, "%s_%s" % (slot["lane"], slot["tier"]), x, z, base_y)
        STATS["towers"] += 1


# ---------------------------------------------------------------------------
# 4) 岩壁 / 悬崖模块
# ---------------------------------------------------------------------------
def build_cliff_module(cfg):
    region = cfg["region"]
    x, z = cfg["position"]
    rot = cfg["rotationDeg"]
    H = float(cfg["height"])
    sc = float(cfg["scale"])
    variant = cfg["variant"]
    seed = int(cfg["seed"])
    rng = random.Random(seed)
    Llen = (27.0 if variant == "LARGE" else 18.0) * sc
    W = Llen * (0.56 + 0.06 * rng.random())
    mb = MB()
    # 三层退台 + 自然断面
    mb.add_tier(-3.0, H * 0.42, Llen * 0.50, W * 0.50, Llen * 0.45, W * 0.43, 10, "CLIFF",
                seed=seed + 1, top_off=(rng.uniform(-1, 1), rng.uniform(-1, 1)), jitter=0.14)
    mb.add_tier(H * 0.34, H * 0.72, Llen * 0.40, W * 0.40, Llen * 0.32, W * 0.31, 9, "ROCK",
                seed=seed + 2, center=(rng.uniform(-1.2, 1.2), rng.uniform(-1.0, 1.0)),
                top_off=(rng.uniform(-1, 1), rng.uniform(-1, 1)), jitter=0.16)
    mb.add_tier(H * 0.64, H * 1.0, Llen * 0.27, W * 0.27, Llen * 0.15, W * 0.15, 8, "CLIFF",
                seed=seed + 3, center=(rng.uniform(-1.5, 1.5), rng.uniform(-1.2, 1.2)),
                top_off=(rng.uniform(-0.8, 0.8), rng.uniform(-0.8, 0.8)), jitter=0.18)
    # 顶部碎岩
    for k in range(2):
        mb.add_blob((rng.uniform(-Llen * 0.08, Llen * 0.08), H + rng.uniform(0.2, 0.9), rng.uniform(-W * 0.08, W * 0.08)),
                    (Llen * rng.uniform(0.07, 0.11), rng.uniform(1.2, 2.4), W * rng.uniform(0.09, 0.14)),
                    "CLIFF_DARK" if k == 0 else "ROCK", subdiv=0, jitter=0.2, seed=seed + 10 + k)
    # 底部地形过渡岩石
    for k in range(3):
        side = -1 if k % 2 == 0 else 1
        px = rng.uniform(-Llen * 0.25, Llen * 0.25)
        pz = side * (W * 0.5 + rng.uniform(0.6, 2.6))
        mb.add_blob((px, 0.5, pz), (rng.uniform(1.8, 3.2), rng.uniform(1.2, 2.1), rng.uniform(1.6, 2.6)),
                    "CLIFF_DARK" if k == 2 else "ROCK_B", subdiv=0, jitter=0.22, seed=seed + 20 + k)
    gy = ground_w(x, z) - 0.6
    name = "SR_%s_CLIFF_WALL_%03d" % (region, 1 + sum(1 for c in PLACEMENTS if c["kind"] == "cliff" and c["region"] == region))
    mb.finalize(name, "07_CLIFFS", origin_world=(x, z), origin_y=gy, custom={"cliff_region": region, "cliff_variant": variant})
    record(name, "07_CLIFFS", "cliff", region, variant, x, z, gy, scale=sc, rotation=rot)
    CLIFF_POINTS.append((x, z, Llen * 0.5 + 4.0))
    STATS["cliffs"] += 1


# ---------------------------------------------------------------------------
# 5) 墙体 / 道路边界石
# ---------------------------------------------------------------------------
def build_wall_mesh(mb, Llen, H, thick, variant, seed):
    rng = random.Random(seed)
    if variant == "ROADSTONE":
        mb.add_tier(-0.2, H * 0.55, Llen * 0.5, thick * 0.5, Llen * 0.46, thick * 0.42, 8, "CLIFF_DARK",
                    seed=seed + 1, jitter=0.08, ang_jitter=0.15)
        mb.add_tier(H * 0.5, H, Llen * 0.40, thick * 0.36, Llen * 0.30, thick * 0.26, 8, "STONE",
                    seed=seed + 2, jitter=0.08, ang_jitter=0.15)
        return
    # 分段砌块墙：3 段主体 + 顶部压顶石
    n = 3
    seg_len = Llen / n
    for k in range(n):
        cx = -Llen * 0.5 + (k + 0.5) * seg_len
        h = H * rng.uniform(0.88, 1.0)
        off = rng.uniform(-0.5, 0.5)
        mb.add_tier(0.0, h, seg_len * 0.52, thick * 0.5, seg_len * 0.44, thick * 0.40, 8,
                    "ROCK_B" if k % 2 == 0 else "CLIFF", center=(cx, off),
                    seed=seed + 10 + k, top_off=(rng.uniform(-0.6, 0.6), rng.uniform(-0.8, 0.8)),
                    jitter=0.10, ang_jitter=0.25)
        # 压顶石
        mb.add_box(seg_len * rng.uniform(0.5, 0.66), rng.uniform(0.7, 1.1), thick * rng.uniform(0.62, 0.78),
                   (cx + rng.uniform(-0.8, 0.8), h + 0.4, off + rng.uniform(-0.4, 0.4)), "STONE",
                   yaw_deg=rng.uniform(-8, 8))
    # 端部断石
    for s in (-1, 1):
        mb.add_blob((s * (Llen * 0.5 + 1.2), H * 0.25, rng.uniform(-1.5, 1.5)),
                    (rng.uniform(2.0, 3.0), rng.uniform(2.2, 3.4), rng.uniform(1.8, 2.6)), "CLIFF",
                    subdiv=0, jitter=0.2, seed=seed + 30 + s)


def build_wall(cfg, idx_by_region):
    region = cfg["region"]
    x, z = cfg["position"]
    rot = float(cfg["rotationDeg"])
    Llen = float(cfg["length"])
    H = float(cfg["height"])
    variant = cfg.get("variant", "JUNGLE")
    seed = int(cfg["seed"])
    thick = {"ROADSTONE": 1.8, "RIVER": 3.4, "JUNGLE": 4.4}.get(variant, 4.2)
    a = math.radians(rot)
    dx, dz = math.cos(a), math.sin(a)
    samples = [(-0.5, 0.0), (-0.25, 0.0), (0.0, 0.0), (0.25, 0.0), (0.5, 0.0)]
    gs = [ground_w(x + dx * Llen * s, z + dz * Llen * s) for (s, _) in samples]
    gmin, gmax = min(gs), max(gs)
    sink = 0.55 if variant == "ROADSTONE" else 1.5
    base_y = gmin - sink
    total_h = (gmax + H) - base_y
    mb = MB()
    build_wall_mesh(mb, Llen, total_h, thick, variant, seed)
    region_key = region
    idx_by_region[region_key] = idx_by_region.get(region_key, 0) + 1
    cat = "ROADSTONE" if variant == "ROADSTONE" else "WALL"
    name = "SR_%s_%s_%03d" % (region, cat, idx_by_region[region_key])
    mb.finalize(name, "08_WALLS", origin_world=(x, z), origin_y=base_y, custom={"wall_variant": variant})
    record(name, "08_WALLS", "roadstone" if variant == "ROADSTONE" else "wall", region, variant, x, z, base_y, rotation=rot)
    if variant != "ROADSTONE":
        WALL_SEGS.append((x, z, Llen * 0.5 + 1.0, dx, dz, thick * 0.5))
        STATS["walls"] += 1
    else:
        STATS["roadstones"] += 1


def build_base_walls():
    bw = CFG["baseWalls"]
    radius = float(bw["radius"])
    step = float(bw["stepDeg"])
    gap = float(bw["gapHalfDeg"])
    for side, center, exits, coll, fac, glow in (
        ("BLUE", BLUE_W, bw["blueExitAnglesDeg"], "10_BLUE_BASE", "FACTION_BLUE", "GLOW_BLUE"),
        ("RED", RED_W, bw["redExitAnglesDeg"], "11_RED_BASE", "FACTION_RED", "GLOW_RED"),
    ):
        wall_i = 0
        gate_i = 0
        ang = 0.0
        while ang < 360.0 - 1e-6:
            dmin = min(abs(((ang - e + 180.0) % 360.0) - 180.0) for e in exits)
            if dmin >= gap:
                a = math.radians(ang)
                wx, wz = center[0] + radius * math.cos(a), center[1] + radius * math.sin(a)
                wall_i += 1
                name = "SR_%s_BASE_WALL_%03d" % (side, wall_i)
                mb = MB()
                build_wall_mesh(mb, float(bw["length"]), float(bw["height"]), float(bw["thickness"]), "BASE", seed=2000 + wall_i + (100 if side == "RED" else 0))
                mb.finalize(name, "08_WALLS", origin_world=(wx, wz), origin_y=7.4, custom={"wall_variant": "BASE"})
                record(name, "08_WALLS", "wall", "%s_BASE" % side, "BASE_WALL", wx, wz, 7.4, rotation=ang + 90.0)
                WALL_SEGS.append((wx, wz, float(bw["length"]) * 0.5, math.cos(a + math.radians(90)), math.sin(a + math.radians(90)), float(bw["thickness"]) * 0.5 + 1.2))
                STATS["baseWalls"] += 1
            ang += step
        for e in exits:
            for s in (-1, 1):
                ang2 = e + s * (gap + 2.0)
                a = math.radians(ang2)
                wx, wz = center[0] + radius * math.cos(a), center[1] + radius * math.sin(a)
                gate_i += 1
                name = "SR_%s_BASE_GATE_%03d" % (side, gate_i)
                mb = MB()
                mb.add_cyl(-0.4, 1.4, 3.0, 2.6, 6, "STRUCTURE", phase_deg=30)
                mb.add_cyl(1.4, 9.6, 2.4, 1.9, 6, "STONE", phase_deg=30)
                mb.add_cyl(5.6, 6.4, 2.3, 2.3, 6, fac, phase_deg=30)
                mb.add_cyl(9.6, 10.6, 2.6, 2.2, 6, "STRUCTURE", phase_deg=30)
                mb.add_octa((0.0, 11.8, 0.0), 1.25, 3.0, glow, seg=4)
                mb.finalize(name, "08_WALLS", origin_world=(wx, wz), origin_y=7.4)
                record(name, "08_WALLS", "gate", "%s_BASE" % side, "GATE", wx, wz, 7.4, rotation=ang2 + 90.0)
                STATS["gates"] += 1


# ---------------------------------------------------------------------------
# 6) 草丛（配置驱动：brushRegions）
# ---------------------------------------------------------------------------
BRUSH_BASE_H = {"SMALL": 2.8, "STANDARD": 3.6, "LARGE": 4.7, "DENSE": 4.5, "RIVER": 4.0,
                "JUNGLE": 4.2, "LANE_EDGE": 3.2, "SLOPE": 3.5}


def build_brushes():
    counters = {}
    for reg in CFG["brushRegions"]:
        rid = reg["regionId"]
        variant = reg["assetVariant"]
        px, pz = reg["position"]
        rot = float(reg["rotation"])
        rx = float(reg["radius"][0]) * float(reg["scale"][0])
        rz = float(reg["radius"][1]) * float(reg["scale"][1])
        density = float(reg["density"])
        max_b = int(reg["maxBlades"])
        seed = int(reg["seed"])
        rng = random.Random(seed)
        area = math.pi * rx * rz
        n_blades = max(24, min(max_b, int(round(area * density))))
        base_h = BRUSH_BASE_H.get(variant, 3.0)
        gy = ground_w(px, pz)
        origin_y = gy - 0.15
        rot_rad = math.radians(rot)
        cr, sr = math.cos(rot_rad), math.sin(rot_rad)
        mb = MB()
        # 体积核心（低矮深色草丛体）
        mb.add_blob((0.0, 0.35, 0.0), (rx * 0.62, 0.55 + 0.12 * base_h, rz * 0.62), "BRUSH_DARK",
                    subdiv=1, jitter=0.16, seed=seed + 7, yaw_deg=rot)
        blades = 0
        for b in range(n_blades):
            # 单位圆盘均匀采样
            u = rng.uniform(-1.0, 1.0)
            v = rng.uniform(-1.0, 1.0)
            if u * u + v * v > 1.0:
                continue
            rr = math.hypot(u, v)
            lx, lz = u * rx, v * rz
            wx = px + lx * cr - lz * sr
            wz = pz + lx * sr + lz * cr
            dy = ground_w(wx, wz) - origin_y
            h = base_h * (0.60 + 0.40 * (1.0 - rr * 0.75)) * rng.uniform(0.75, 1.32)
            w = rng.uniform(0.58, 1.05) * (0.85 + 0.25 * min(1.6, base_h / 3.6))
            yaw_a = math.radians(rng.uniform(0, 180))
            lean_ang = math.atan2(v, u) + rng.uniform(-0.8, 0.8) if rr > 0.05 else rng.uniform(0, 6.283)
            lean_len = h * rng.uniform(0.08, 0.34) * (0.55 + 0.9 * rr)
            lx_off, lz_off = math.cos(lean_ang) * lean_len, math.sin(lean_ang) * lean_len
            # 转到对象局部（反旋转）
            lox = lx_off * cr + lz_off * sr
            loz = -lx_off * sr + lz_off * cr
            mat = "BRUSH" if rng.random() < 0.74 else "BRUSH_DARK"
            base = (lx, dy - 0.12, lz)
            mb.add_blade(base, h, w, yaw_a, lox, loz, mat)
            mb.add_blade(base, h * rng.uniform(0.82, 1.0), w * 0.9, yaw_a + math.pi * 0.5, lox, loz, mat)
            blades += 1
        counters[rid] = counters.get(rid, 0) + 1
        name = "SR_%s_BRUSH_%03d" % (rid, counters[rid])
        mb.finalize(name, "05_BRUSH", origin_world=(px, pz), origin_y=origin_y, closed=False,
                    custom={"brush_variant": variant, "brush_region": rid})
        record(name, "05_BRUSH", "brush", rid, variant, px, pz, origin_y, scale=float(reg["scale"][0]), rotation=rot)
        BRUSH_EXCLUDE.append((px, pz, rx, rz, rot_rad))
        STATS["brushes"]["regions"] += 1
        STATS["brushes"]["blades"] += blades
        STATS["brushes"]["by_variant"][variant] = STATS["brushes"]["by_variant"].get(variant, 0) + 1
        # 校验：不压道路；非河道草丛不侵入河道中心线 30m 内
        lc = lane_clear_w(px, pz)
        rd = river_dist_w(px, pz)
        if lc < 2.0:
            WARNINGS.append("brush %s lane clearance %.1f" % (name, lc))
        if rid not in ("RIVER", "DRAGON_PIT", "BARON_PIT") and rd < 30.0:
            WARNINGS.append("brush %s river distance %.1f" % (name, rd))


# ---------------------------------------------------------------------------
# 7) 采样与排除工具（森林 / 岩石共用）
# ---------------------------------------------------------------------------
def sample_boundary(rng, boundary):
    t = boundary["type"]
    if t == "circle":
        cx, cz = boundary["center"]
        rad = boundary["radius"]
        a = rng.uniform(0, 2 * math.pi)
        r = rad * math.sqrt(rng.random())
        return cx + math.cos(a) * r, cz + math.sin(a) * r
    if t == "ring":
        cx, cz = boundary["center"]
        r0, r1 = boundary["radiusRange"]
        a = rng.uniform(0, 2 * math.pi)
        r = math.sqrt(rng.uniform(r0 * r0, r1 * r1))
        return cx + math.cos(a) * r, cz + math.sin(a) * r
    if t == "polyline_band":
        pts = boundary["path"]
        lens = [math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1)]
        total = sum(lens)
        tr = boundary["tRange"]
        target = rng.uniform(tr[0], tr[1]) * total
        acc = 0.0
        px = pz = 0.0
        nx = nz = 0.0
        for i, ln in enumerate(lens):
            if target <= acc + ln or i == len(lens) - 1:
                lt = max(0.0, min(1.0, (target - acc) / (ln or 1.0)))
                ax, az = pts[i]
                bx, bz = pts[i + 1]
                px, pz = ax + (bx - ax) * lt, az + (bz - az) * lt
                nx, nz = -(bz - az) / (ln or 1.0), (bx - ax) / (ln or 1.0)
                break
            acc += ln
        off = rng.uniform(*boundary["offsetRange"]) * (1.0 if rng.random() < 0.5 else -1.0)
        return px + nx * off, pz + nz * off
    raise ValueError("unknown boundary type %r" % t)


def dist_point_segment(px, pz, x, z, dx, dz, half_len):
    """点到墙线段的距离（含半长）。dx,dz 为单位方向。"""
    rx, rz = px - x, pz - z
    proj = max(-half_len, min(half_len, rx * dx + rz * dz))
    return math.hypot(px - (x + dx * proj), pz - (z + dz * proj))


def in_brush_footprint(x, z, margin=0.0):
    for (bx, bz, rx, rz, rot) in BRUSH_EXCLUDE:
        c, s = math.cos(rot), math.sin(rot)
        dx, dz = x - bx, z - bz
        lx = dx * c + dz * s
        lz = -dx * s + dz * c
        if ((lx / (rx + margin)) ** 2 + (lz / (rz + margin)) ** 2) < 1.0:
            return True
    return False


def valid_bounds(x, z, margin):
    return abs(x) <= 512.0 - margin and abs(z) <= 512.0 - margin


# ---------------------------------------------------------------------------
# 8) 森林
# ---------------------------------------------------------------------------
def build_tree_mesh(mb, variant, scale, rng, seed):
    if variant == "BROADLEAF":
        trunk_h = 9.6 * scale * rng.uniform(0.92, 1.08)
        r0 = 1.05 * scale * rng.uniform(0.9, 1.12)
        mb.add_cyl(-1.4, 1.8 * scale, r0 * 1.65, r0 * 1.05, 7, "BARK", phase_deg=rng.uniform(0, 360))
        mb.add_cyl(1.6 * scale, trunk_h, r0, r0 * 0.55, 7, "BARK", phase_deg=rng.uniform(0, 360), jitter=0.06, seed=seed + 1)
        # 下层 3 blob（深）
        for k in range(3):
            a = math.radians(120 * k + rng.uniform(-18, 18))
            rad = 3.1 * scale * rng.uniform(0.88, 1.12)
            mb.add_blob((math.cos(a) * rad, trunk_h + 1.6 * scale + rng.uniform(-0.4, 0.4) * scale,
                         math.sin(a) * rad),
                        (3.7 * scale * rng.uniform(0.88, 1.12), 2.5 * scale * rng.uniform(0.9, 1.1),
                         3.7 * scale * rng.uniform(0.88, 1.12)),
                        "LEAF_DARK", subdiv=1, jitter=0.16, seed=seed + 10 + k)
        # 中层 3 blob（中）
        for k in range(3):
            a = math.radians(60 + 120 * k + rng.uniform(-18, 18))
            rad = 2.5 * scale * rng.uniform(0.86, 1.1)
            mb.add_blob((math.cos(a) * rad, trunk_h + 4.6 * scale + rng.uniform(-0.5, 0.5) * scale,
                         math.sin(a) * rad),
                        (3.5 * scale * rng.uniform(0.86, 1.14), 2.7 * scale, 3.5 * scale * rng.uniform(0.86, 1.14)),
                        "LEAF_MID", subdiv=1, jitter=0.17, seed=seed + 20 + k)
        # 顶层 2 blob（亮）
        for k in range(2):
            mb.add_blob((rng.uniform(-0.9, 0.9) * scale, trunk_h + (7.2 + 0.9 * k) * scale,
                         rng.uniform(-0.9, 0.9) * scale),
                        ((3.0 - 0.5 * k) * scale, (2.5 - 0.2 * k) * scale, (3.0 - 0.5 * k) * scale),
                        "LEAF_LIGHT", subdiv=1, jitter=0.17, seed=seed + 30 + k)
    elif variant == "CONIFER":
        trunk_h = 8.2 * scale * rng.uniform(0.9, 1.08)
        r0 = 0.95 * scale
        mb.add_cyl(-1.4, 1.6 * scale, r0 * 1.5, r0, 7, "BARK", phase_deg=rng.uniform(0, 360))
        mb.add_cyl(1.4 * scale, trunk_h + 2.0 * scale, r0, r0 * 0.5, 7, "BARK", phase_deg=rng.uniform(0, 360))
        tiers = [(4.6, 5.4, 5.2), (8.2, 4.8, 4.3), (11.5, 4.2, 3.3), (14.2, 3.9, 2.3)]
        for k, (y0, h, rad) in enumerate(tiers):
            mat = "LEAF_PINE" if k < 2 else "LEAF_PINE_LIGHT"
            mb.add_cyl(y0 * scale, (y0 + h * 0.96) * scale, rad * scale * rng.uniform(0.9, 1.1), 0.0, 9, mat,
                       center=(rng.uniform(-0.35, 0.35) * scale, rng.uniform(-0.35, 0.35) * scale),
                       phase_deg=rng.uniform(0, 360), jitter=0.10, seed=seed + 40 + k)
    else:  # TALL
        trunk_h = 14.8 * scale * rng.uniform(0.92, 1.06)
        r0 = 0.95 * scale
        mb.add_cyl(-1.4, 2.0 * scale, r0 * 1.6, r0 * 1.05, 7, "BARK", phase_deg=rng.uniform(0, 360))
        mb.add_cyl(1.8 * scale, trunk_h, r0, r0 * 0.5, 7, "BARK", phase_deg=rng.uniform(0, 360), jitter=0.05, seed=seed + 2)
        layers = [(10.6, 3.4, 2.1, "LEAF_MID"), (14.0, 4.0, 2.3, "LEAF_LIGHT"),
                  (17.4, 3.4, 2.2, "LEAF_MID"), (20.6, 2.5, 2.0, "LEAF_LIGHT")]
        for k, (yy, rx, ry, mat) in enumerate(layers):
            mb.add_blob((rng.uniform(-0.5, 0.5) * scale, yy * scale, rng.uniform(-0.5, 0.5) * scale),
                        (rx * scale * rng.uniform(0.88, 1.12), ry * scale, rx * scale * rng.uniform(0.88, 1.12)),
                        mat, subdiv=1, jitter=0.16, seed=seed + 50 + k)
        # 侧枝小冠
        for k in range(2):
            a = rng.uniform(0, 2 * math.pi)
            mb.add_blob((math.cos(a) * 3.6 * scale, (12.6 + 4.2 * k) * scale, math.sin(a) * 3.6 * scale),
                        (2.3 * scale, 1.6 * scale, 2.3 * scale), "LEAF_MID", subdiv=1, jitter=0.16, seed=seed + 60 + k)


def weighted_choice(rng, weights):
    r = rng.random()
    acc = 0.0
    for k, w in weights.items():
        acc += w
        if r <= acc:
            return k
    return list(weights.keys())[-1]


def valid_tree_point(x, z, clr, spacing_pts):
    if not valid_bounds(x, z, clr.get("bounds", 28)):
        return False
    if lane_clear_w(x, z) < clr.get("lane", 30):
        return False
    if river_dist_w(x, z) < clr.get("river", 54):
        return False
    if base_clear_w(x, z) < clr.get("base", 18):
        return False
    if pit_clear_w(x, z) < clr.get("pit", 16):
        return False
    if camp_dist_w(x, z) < clr.get("camp", 24):
        return False
    if in_brush_footprint(x, z, margin=4.0):
        return False
    for (cx, cz, rad) in CLIFF_POINTS:
        if math.hypot(x - cx, z - cz) < rad + 2.0:
            return False
    for (wx, wz, half_len, dx, dz, half_thick) in WALL_SEGS:
        if dist_point_segment(x, z, wx, wz, dx, dz, half_len) < half_thick + 12.0:
            return False
    for (px, pz) in spacing_pts:
        if (x - px) ** 2 + (z - pz) ** 2 < TREE_MIN_SPACING * TREE_MIN_SPACING:
            return False
    return True


TREE_MIN_SPACING = 0.0


def build_forest():
    global TREE_MIN_SPACING
    fcfg = CFG["forest"]
    counters = {}
    total_attempts = 0
    for reg in fcfg["regions"]:
        rid = reg["id"]
        rng = random.Random(int(fcfg["randomSeed"]) + int(reg["seed"]))
        spacing = reg["maxSpacing"] - reg["density"] * (reg["maxSpacing"] - reg["minSpacing"])
        TREE_MIN_SPACING = spacing
        accepted = []
        attempts = 0
        max_attempts = int(fcfg["maxPlacementAttempts"])
        while len(accepted) < int(reg["maxCount"]) and attempts < max_attempts:
            attempts += 1
            total_attempts += 1
            x, z = sample_boundary(rng, reg["regionBoundary"])
            if not valid_tree_point(x, z, reg["clearance"], accepted):
                continue
            accepted.append((x, z))
        if len(accepted) < int(reg["maxCount"]):
            WARNINGS.append("forest region %s placed %d/%d (spacing=%.1f, attempts=%d)" % (
                rid, len(accepted), int(reg["maxCount"]), spacing, attempts))
        for (x, z) in accepted:
            variant = weighted_choice(rng, reg["treeTypes"])
            sc = rng.uniform(*reg["scaleRange"])
            rot = rng.uniform(*reg["rotationRange"])
            seed = rng.randint(1, 1_000_000)
            mb = MB()
            build_tree_mesh(mb, variant, sc, rng, seed)
            counters[rid] = counters.get(rid, 0) + 1
            name = "SR_%s_TREE_%03d" % (rid, counters[rid])
            gy = ground_w(x, z) - 0.5
            mb.finalize(name, "04_FOREST", origin_world=(x, z), origin_y=gy,
                        custom={"tree_variant": variant, "tree_region": rid, "forest_seed": int(fcfg["randomSeed"])})
            record(name, "04_FOREST", "tree", rid, variant, x, z, gy, scale=sc, rotation=rot)
            TREE_POINTS.append((x, z))
            STATS["trees"]["total"] += 1
            STATS["trees"]["by_variant"][variant] = STATS["trees"]["by_variant"].get(variant, 0) + 1
            STATS["trees"]["by_region"][rid] = STATS["trees"]["by_region"].get(rid, 0) + 1
    STATS["trees"]["placementAttempts"] = total_attempts


# ---------------------------------------------------------------------------
# 9) 岩石散布
# ---------------------------------------------------------------------------
def build_rock_object(x, z, region, variant, sc, rot, seed, idx):
    rng = random.Random(seed)
    mb = MB()
    mat_main = rng.choice(["ROCK", "ROCK_B", "CLIFF"])
    mat_alt = rng.choice(["ROCK", "ROCK_B"])
    if variant == "BOULDER":
        rx, ry, rz = 4.2 * sc * rng.uniform(0.85, 1.15), 3.3 * sc * rng.uniform(0.85, 1.15), 3.8 * sc * rng.uniform(0.85, 1.15)
        mb.add_blob((0.0, ry * 0.62, 0.0), (rx, ry, rz), mat_main, subdiv=1, jitter=0.20, seed=seed + 1, yaw_deg=rot)
        if rng.random() < 0.7:
            mb.add_blob((rx * 0.72, ry * 0.2, rz * 0.35), (rx * 0.42, ry * 0.45, rz * 0.4), mat_alt,
                        subdiv=0, jitter=0.22, seed=seed + 2, yaw_deg=rot + 30)
    elif variant == "SLAB":
        rx, ry, rz = 5.2 * sc * rng.uniform(0.85, 1.15), 1.55 * sc * rng.uniform(0.85, 1.15), 3.5 * sc * rng.uniform(0.85, 1.15)
        mb.add_blob((0.0, ry * 0.68, 0.0), (rx, ry, rz), mat_main, subdiv=1, jitter=0.16, seed=seed + 1, yaw_deg=rot)
        mb.add_blob((-rx * 0.35, ry * 1.05, rz * 0.25), (rx * 0.5, ry * 0.6, rz * 0.55), mat_alt,
                    subdiv=0, jitter=0.18, seed=seed + 2, yaw_deg=rot + 15)
    elif variant == "RIVER_ROCK":
        rx, ry, rz = 3.9 * sc * rng.uniform(0.85, 1.15), 2.5 * sc * rng.uniform(0.85, 1.15), 3.1 * sc * rng.uniform(0.85, 1.15)
        mb.add_blob((0.0, ry * 0.55, 0.0), (rx, ry, rz), "CLIFF_DARK" if rng.random() < 0.5 else "ROCK_B",
                    subdiv=1, jitter=0.20, seed=seed + 1, yaw_deg=rot)
        mb.add_blob((rx * 0.7, ry * 0.22, -rz * 0.3), (rx * 0.4, ry * 0.4, rz * 0.42), "ROCK",
                    subdiv=0, jitter=0.2, seed=seed + 2, yaw_deg=rot + 20)
    else:  # FRAGMENT
        rx, ry, rz = 2.1 * sc * rng.uniform(0.8, 1.2), 1.3 * sc * rng.uniform(0.8, 1.2), 1.8 * sc * rng.uniform(0.8, 1.2)
        mb.add_blob((0.0, ry * 0.55, 0.0), (rx, ry, rz), mat_main, subdiv=0, jitter=0.22, seed=seed + 1, yaw_deg=rot)
        if rng.random() < 0.5:
            mb.add_blob((rx * 0.85, ry * 0.25, rz * 0.4), (rx * 0.45, ry * 0.5, rz * 0.45), mat_alt,
                        subdiv=0, jitter=0.2, seed=seed + 2, yaw_deg=rot)
    gy = ground_w(x, z) - 0.25
    name = "SR_%s_ROCK_%03d" % (region, idx)
    mb.finalize(name, "06_ROCKS", origin_world=(x, z), origin_y=gy, custom={"rock_variant": variant, "rock_region": region})
    record(name, "06_ROCKS", "rock", region, variant, x, z, gy, scale=sc, rotation=rot)


def build_rocks():
    rcfg = CFG["rocks"]
    ex = rcfg["exclusionZones"]
    counters = {}
    base_seed = int(rcfg["randomSeed"])
    for reg in rcfg["regions"]:
        rid = reg["id"]
        rng = random.Random(base_seed + int(reg["seed"]))
        accepted = []
        attempts = 0
        max_attempts = int(rcfg["maxPlacementAttempts"])
        spacing = float(reg["minSpacing"])
        while len(accepted) < int(reg["count"]) and attempts < max_attempts:
            attempts += 1
            x, z = sample_boundary(rng, reg["regionBoundary"])
            if not valid_bounds(x, z, ex.get("bounds", 26)):
                continue
            if lane_clear_w(x, z) < float(reg["laneClearance"]):
                continue
            if river_dist_w(x, z) < float(reg["riverClearance"]):
                continue
            if pit_clear_w(x, z) < float(reg["pitClearance"]):
                continue
            if base_clear_w(x, z) < ex.get("bases", 8):
                continue
            if camp_dist_w(x, z) < ex.get("camps", 22):
                continue
            if in_brush_footprint(x, z, margin=1.5):
                continue
            if any(math.hypot(x - cx, z - cz) < rad + ex.get("cliffs", 14) for (cx, cz, rad) in CLIFF_POINTS):
                continue
            if any(dist_point_segment(x, z, wx, wz, dx, dz, hl) < ht + ex.get("walls", 12)
                   for (wx, wz, hl, dx, dz, ht) in WALL_SEGS):
                continue
            if any((x - tx) ** 2 + (z - tz) ** 2 < ex.get("trees", 7) ** 2 for (tx, tz) in TREE_POINTS):
                continue
            if any((x - px) ** 2 + (z - pz) ** 2 < spacing * spacing for (px, pz) in accepted):
                continue
            accepted.append((x, z))
        if len(accepted) < int(reg["count"]):
            WARNINGS.append("rocks region %s placed %d/%d (attempts=%d)" % (rid, len(accepted), int(reg["count"]), attempts))
        for (x, z) in accepted:
            variant = weighted_choice(rng, reg["variants"])
            sc = rng.uniform(*reg["scaleRange"])
            rot = rng.uniform(*reg["rotationRange"])
            seed = rng.randint(1, 1_000_000)
            counters[rid] = counters.get(rid, 0) + 1
            build_rock_object(x, z, rid, variant, sc, rot, seed, counters[rid])
            ROCK_POINTS.append((x, z))
            STATS["rocks"]["total"] += 1
            STATS["rocks"]["by_region"][rid] = STATS["rocks"]["by_region"].get(rid, 0) + 1


# ---------------------------------------------------------------------------
# 10) 龙坑 / 男爵坑
# ---------------------------------------------------------------------------
def build_pit(which, coll):
    cfg = CFG["pits"][which]
    cx, cz = cfg["center"]
    floor_r = float(cfg["floorRadius"])
    floor_y = float(cfg["floorY"])
    ring_r = float(cfg["ringRadius"])
    count = int(cfg["ringCount"])
    ent = float(cfg["entranceAngleDeg"])
    gap = float(cfg["gapHalfDeg"])
    rsc = float(cfg["rockScale"])
    seed0 = int(cfg["seed"])
    upper = which.upper()  # DRAGON / BARON

    # 坑底（薄圆柱闭合体）
    mb = MB()
    mb.add_cyl(-0.8, 0.0, floor_r, floor_r * 0.97, 28, "PIT_FLOOR", jitter=0.02, seed=seed0)
    mb.finalize("SR_%s_PIT_FLOOR_001" % upper, coll, origin_world=(cx, cz), origin_y=floor_y)
    record("SR_%s_PIT_FLOOR_001" % upper, coll, "pit", upper, "floor", cx, cz, floor_y)

    # 坑心符文石台（视觉地标）
    mb = MB()
    mb.add_cyl(0.0, 0.32, 12.5, 12.0, 8, "GLOW_PIT", phase_deg=22.5)
    mb.add_cyl(0.32, 0.5, 6.0, 5.4, 8, "STONE", phase_deg=22.5)
    mb.finalize("SR_%s_PIT_RUNE_001" % upper, coll, origin_world=(cx, cz), origin_y=floor_y)
    record("SR_%s_PIT_RUNE_001" % upper, coll, "pit", upper, "rune", cx, cz, floor_y)

    # 环坑岩壁（C 形包围，入口朝向河道/地图中心方向）
    rng = random.Random(seed0 + 5)
    arc = 360.0 - 2.0 * gap
    for i in range(count):
        ang_deg = ent + gap + (i + 0.5) * arc / count + rng.uniform(-4.0, 4.0)
        a = math.radians(ang_deg)
        rr = ring_r * rng.uniform(0.94, 1.08)
        px, pz = cx + rr * math.cos(a), cz + rr * math.sin(a)
        f = rng.uniform(0.86, 1.14)
        rx, ry, rz = 10.6 * rsc * f, 10.0 * rsc * f, 8.4 * rsc * f
        mb = MB()
        mat = "CLIFF" if i % 4 != 3 else "ROCK_B"
        mb.add_blob((0.0, 4.0 * rsc + ry * 0.28, 0.0), (rx, ry, rz), mat, subdiv=1, jitter=0.18,
                    seed=seed0 + 100 + i, yaw_deg=ang_deg + 90.0 + rng.uniform(-12, 12))
        mb.add_blob((rng.uniform(-3, 3), 4.0 + ry * 1.05, rng.uniform(-2, 2)),
                    (rx * 0.55, ry * 0.35, rz * 0.6), "CLIFF_DARK", subdiv=0, jitter=0.2, seed=seed0 + 200 + i)
        name = "SR_%s_PIT_ROCK_%03d" % (upper, i + 1)
        mb.finalize(name, coll, origin_world=(px, pz), origin_y=floor_y, custom={"pit": upper})
        record(name, coll, "pit_rock", upper, "ring", px, pz, floor_y, scale=rsc, rotation=ang_deg + 90.0)
        STATS["pitRocks"] += 1
    # 记录为排除区，避免树木压到坑沿
    CLIFF_POINTS.append((cx, cz, 58.0))


# ---------------------------------------------------------------------------
# 11) 灯光 & 相机
# ---------------------------------------------------------------------------
def build_lighting():
    sun_data = bpy.data.lights.new("SR_LIGHT_SUN", type="SUN")
    sun_data.energy = 3.2
    sun_data.color = (1.0, 0.94, 0.82)
    sun_data.angle = math.radians(2.5)
    sun = bpy.data.objects.new("SR_LIGHT_SUN", sun_data)
    COLLS["15_MATERIALS"].objects.link(sun)
    sun.rotation_euler = (math.radians(52.0), 0.0, math.radians(35.0))
    fill_data = bpy.data.lights.new("SR_LIGHT_FILL", type="SUN")
    fill_data.energy = 0.8
    fill_data.color = (0.62, 0.74, 1.0)
    fill = bpy.data.objects.new("SR_LIGHT_FILL", fill_data)
    COLLS["15_MATERIALS"].objects.link(fill)
    fill.rotation_euler = (math.radians(-35.0), 0.0, math.radians(-140.0))
    world = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = False
    world.color = (0.045, 0.060, 0.085)
    try:
        scene.view_settings.view_transform = "AgX"
    except Exception:
        pass
    try:
        scene.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        pass
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0
    scene.render.engine = "BLENDER_WORKBENCH"
    return {"sun_energy": 3.2, "sun_color": [1.0, 0.94, 0.82], "fill_energy": 0.8,
            "fill_color": [0.62, 0.74, 1.0], "world_color": [0.045, 0.060, 0.085],
            "view_transform": getattr(scene.view_settings, "view_transform", "UNKNOWN"),
            "look": getattr(scene.view_settings, "look", "UNKNOWN"), "exposure": 0.0}


# 相机定义：Blender 坐标 (x, -z, y)；target 同样。
CAM_VIEWS = [
    ("SR_CAM_OVERVIEW_TOP", (0.0, 0.0, 950.0), (0.0, 0.0, 0.0), 50.0, True, 1120.0),
    ("SR_CAM_OVERVIEW_ISO", (0.0, -1150.0, 900.0), (0.0, 0.0, 0.0), 30.0, False, 0.0),
    ("SR_CAM_BLUE_FOREST", (-180.0, 20.0, 120.0), (-312.0, -88.0, 8.0), 30.0, False, 0.0),
    ("SR_CAM_BLUE_FOREST_B", (240.0, 220.0, 125.0), (88.0, 312.0, 8.0), 30.0, False, 0.0),
    ("SR_CAM_RED_FOREST", (20.0, -225.0, 125.0), (-112.0, -338.0, 8.0), 30.0, False, 0.0),
    ("SR_CAM_RIVER_BRUSH", (-120.0, -195.0, 130.0), (-267.0, -332.0, -6.0), 30.0, False, 0.0),
    ("SR_CAM_RIVER_FOREST", (-75.0, -120.0, 140.0), (-240.0, -255.0, 2.0), 28.0, False, 0.0),
    ("SR_CAM_TOP_CLIFF", (-280.0, 30.0, 130.0), (-452.0, -10.0, 8.0), 30.0, False, 0.0),
    ("SR_CAM_BOT_CLIFF", (75.0, 300.0, 125.0), (0.0, 452.0, 8.0), 30.0, False, 0.0),
    ("SR_CAM_DRAGON_PIT", (328.0, 332.0, 180.0), (128.0, 132.0, -12.0), 32.0, False, 0.0),
    ("SR_CAM_BARON_PIT", (-332.0, -328.0, 180.0), (-132.0, -128.0, -12.0), 32.0, False, 0.0),
    ("SR_CAM_TURRET", (8.0, 6.0, 30.0), (-61.4, 61.4, 14.0), 32.0, False, 0.0),
    ("SR_CAM_BLUE_BASE", (-545.0, 540.0, 175.0), (-384.0, 384.0, 14.0), 30.0, False, 0.0),
    ("SR_CAM_RED_BASE", (545.0, -540.0, 175.0), (384.0, -384.0, 14.0), 30.0, False, 0.0),
]


def build_cameras():
    from mathutils import Vector
    n = 0
    for name, pos, target, lens, is_ortho, ortho_scale in CAM_VIEWS:
        cam_data = bpy.data.cameras.new(name)
        cam = bpy.data.objects.new(name, cam_data)
        COLLS["16_CAMERAS"].objects.link(cam)
        cam.location = pos
        direction = Vector(target) - cam.location
        cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        cam_data.lens = lens
        cam_data.clip_start = 0.5
        cam_data.clip_end = 9000.0
        if is_ortho:
            cam_data.type = "ORTHO"
            cam_data.ortho_scale = ortho_scale
        n += 1
    return n


# ---------------------------------------------------------------------------
# 主流程（按批次顺序）
# ---------------------------------------------------------------------------
print("[M5.8.3] building terrain/lanes/river ...")
terrain = build_terrain()
build_lanes_river()

print("[M5.8.3] building bases / towers ...")
build_base("BLUE", BLUE_W, "10_BLUE_BASE", "FACTION_BLUE", "GLOW_BLUE")
build_base("RED", RED_W, "11_RED_BASE", "FACTION_RED", "GLOW_RED")
build_towers()

print("[M5.8.3] building cliffs ...")
for _c in CFG["cliffs"]:
    build_cliff_module(_c)

print("[M5.8.3] building walls / base walls / roadstones ...")
_wall_idx = {}
for _w in CFG["walls"]:
    build_wall(_w, _wall_idx)
build_base_walls()

print("[M5.8.3] building brush regions ...")
build_brushes()

print("[M5.8.3] building pits ...")
build_pit("dragon", "12_DRAGON_PIT")
build_pit("baron", "13_BARON_PIT")

print("[M5.8.3] scattering forest ...")
build_forest()

print("[M5.8.3] scattering rocks ...")
build_rocks()

print("[M5.8.3] lighting & cameras ...")
lighting_info = build_lighting()
n_cams = build_cameras()

# ---------------------------------------------------------------------------
# 统计
# ---------------------------------------------------------------------------
bpy.context.view_layer.update()
by_collection = {}
total_mesh_objs = 0
total_faces = 0
total_tris = 0
total_verts = 0
used_mats = set()
bx_min = [1e9, 1e9, 1e9]
bx_max = [-1e9, -1e9, -1e9]
for c in root_coll.children:
    cnt = 0
    faces_c = 0
    tris_c = 0
    for o in c.objects:
        if o.type == "MESH":
            cnt += 1
            total_mesh_objs += 1
            vcount = len(o.data.vertices)
            total_verts += vcount
            fcount = len(o.data.polygons)
            faces_c += fcount
            total_faces += fcount
            t = sum(max(1, len(p.vertices) - 2) for p in o.data.polygons)
            tris_c += t
            total_tris += t
            for m in o.data.materials:
                if m is not None:
                    used_mats.add(m.name)
            for corner in o.bound_box:
                wx = o.location.x + corner[0]
                wy = o.location.y + corner[1]
                wz = o.location.z + corner[2]
                # Blender -> world: x, -y, z
                w = (wx, -wy, wz)
                for i in range(3):
                    bx_min[i] = min(bx_min[i], w[i])
                    bx_max[i] = max(bx_max[i], w[i])
    by_collection[c.name] = {"objects": len(c.objects), "meshObjects": cnt, "faces": faces_c, "tris": tris_c}

unprefixed = []
for o in root_coll.all_objects:
    if o.type == "MESH" and not o.name.startswith("SR_"):
        unprefixed.append(o.name)

print("[M5.8.3] saving .blend ...")
bpy.ops.wm.save_as_mainfile(filepath=BLEND_PATH)

print("[M5.8.3] exporting GLB ...")
bpy.ops.object.select_all(action="DESELECT")
for o in root_coll.all_objects:
    if o.type == "MESH":
        o.select_set(True)
bpy.context.view_layer.objects.active = terrain
bpy.ops.export_scene.gltf(filepath=GLB_PATH, export_format="GLB", export_yup=True,
                          export_apply=True, use_selection=True)

glb_bytes = os.path.getsize(GLB_PATH) if os.path.exists(GLB_PATH) else -1
glb_magic = open(GLB_PATH, "rb").read(4) if glb_bytes > 0 else None
if glb_magic:
    glb_magic = glb_magic.decode("ascii", "replace")

stats = {
    "stage": "M5.8.3",
    "generatedAtUtcEpoch": int(time.time()),
    "buildSeconds": round(time.time() - T0, 2),
    "configPath": "apps/web/src/scene/rift/environment.config.json",
    "configVersion": CFG["version"],
    "confidence": CFG["confidence"],
    "blender": {
        "blend": os.path.relpath(BLEND_PATH, ROOT).replace("\\", "/"),
        "blendBytes": os.path.getsize(BLEND_PATH) if os.path.exists(BLEND_PATH) else -1,
        "glb": os.path.relpath(GLB_PATH, ROOT).replace("\\", "/"),
        "glbBytes": glb_bytes,
        "glbMagic": glb_magic,
        "meshObjects": total_mesh_objs,
        "totalObjects": len(root_coll.all_objects),
        "faces": total_faces,
        "triangles": total_tris,
        "vertices": total_verts,
        "materialLibraryCount": len(MAT_DEFS),
        "materialsUsedCount": len(used_mats),
        "materialsUsed": sorted(used_mats),
        "textures": 0,
        "cameras": n_cams,
        "lights": 2,
        "byCollection": by_collection,
        "boundsBlenderXYZEuler": {"min": [round(v, 2) for v in bx_min], "max": [round(v, 2) for v in bx_max]},
        "unprefixedMeshObjects": unprefixed,
    },
    "lighting": lighting_info,
    "content": STATS,
    "warnings": WARNINGS,
    "placements": PLACEMENTS,
}
with open(STATS_PATH, "w", encoding="utf-8") as fh:
    json.dump(stats, fh, ensure_ascii=False, indent=1)

summary = {
    "blend_bytes": stats["blender"]["blendBytes"],
    "glb_bytes": glb_bytes,
    "glb_magic": glb_magic,
    "meshObjects": total_mesh_objs,
    "faces": total_faces,
    "triangles": total_tris,
    "vertices": total_verts,
    "materialsUsed": len(used_mats),
    "cameras": n_cams,
    "content": STATS,
    "warnings": WARNINGS,
    "buildSeconds": stats["buildSeconds"],
}
print("M583_ENV_OK " + json.dumps(summary, ensure_ascii=False))