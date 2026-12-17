# -*- coding: utf-8 -*-
"""
M5.8.2 — Summoner's Rift 原创程序化地形白模
在 GUI Blender 会话里由 blender_rt_do(file=...) 执行。
所有参数为 ESTIMATED，来源 M5.8.2/MAP_PARAMETER_REGISTRY.json。
坐标：蓝图 (0..1024) -> 世界 (bx-512, bz-512) -> Blender (x, -z, y)。
命名：SR_{REGION}_{OBJECT}_{INDEX}，Collection SUMMONERS_RIFT/00..11。
"""
import bpy
import math
import os
import random
from mathutils import Vector

ROOT = r"D:\AIHarness\NebulaCity"
BLEND_PATH = os.path.join(ROOT, "assets", "blender", "SUMMONERS_RIFT_BLOCKOUT.blend")
GLB_DIR = os.path.join(ROOT, "assets", "blender", "export")
GLB_PATH = os.path.join(GLB_DIR, "summoners_rift_blockout.glb")
os.makedirs(GLB_DIR, exist_ok=True)

SEED = 20261217
random.seed(SEED)
WORLD_HALF = 512.0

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
    "BLUETOP": (-312.0, 88.0),
    "BLUEBOT": (88.0, -312.0),
    "RED_TOP": (-112.0, 338.0),
    "RED_BOT": (338.0, -112.0),
}

LANE_WIDTH = {"TOP": 44.0, "MID": 48.0, "BOT": 44.0}


def bp2world(bx, bz):
    return (bx - WORLD_HALF, bz - WORLD_HALF)


def world2blender(x, z, y=0.0):
    return (x, -z, y)


def place(bx, bz, y=0.0):
    x, z = bp2world(bx, bz)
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
    """统一高度场：基础起伏 + 边界崖 + 河道下凹 + 三路压平 + 基地台地 + 坑体。"""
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


# ---- 场景清理 ----
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)
for c in list(bpy.data.collections):
    if c.name != bpy.context.scene.collection.name:
        try:
            bpy.data.collections.remove(c)
        except Exception:
            pass
# 清理上一轮遗留的孤立数据块（mesh/lamp/camera），避免 .001 命名膨胀
for m in list(bpy.data.meshes):
    if m.users == 0:
        bpy.data.meshes.remove(m)
for cd in list(bpy.data.cameras):
    if cd.users == 0:
        bpy.data.cameras.remove(cd)
for mat in list(bpy.data.materials):
    if mat.users == 0 and mat.name.startswith("MAT_"):
        bpy.data.materials.remove(mat)

scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0

# ---- Collection 结构 ----
COLL_NAMES = [
    "00_ROOT", "01_TERRAIN", "02_LANES", "03_RIVER", "04_JUNGLE",
    "05_BLUE_BASE", "06_RED_BASE", "07_DRAGON_PIT", "08_BARON_PIT",
    "09_WALLS", "10_BLOCKOUT_ASSETS", "11_CAMERAS",
]
root = bpy.data.collections.new("SUMMONERS_RIFT")
scene.collection.children.link(root)
COLLS = {}
for name in COLL_NAMES:
    c = bpy.data.collections.new(name)
    root.children.link(c)
    COLLS[name] = c


def link_mesh(name, verts, faces, coll, material):
    mesh = bpy.data.meshes.new(name + "_mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    COLLS[coll].objects.link(obj)
    if material:
        obj.data.materials.append(material)
    return obj


def make_mat(name, rgba):
    m = bpy.data.materials.new(name)
    m.diffuse_color = rgba
    m.use_nodes = True
    bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf:
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Roughness"].default_value = 0.85
    return m


MATS = {
    "ground": make_mat("MAT_TERRAIN_GROUND", (0.32, 0.40, 0.30, 1)),
    "road": make_mat("MAT_ROAD", (0.62, 0.52, 0.36, 1)),
    "water": make_mat("MAT_RIVER_WATER", (0.20, 0.42, 0.66, 1)),
    "bed": make_mat("MAT_RIVER_BED", (0.15, 0.24, 0.34, 1)),
    "cliff": make_mat("MAT_CLIFF", (0.44, 0.38, 0.32, 1)),
    "wall": make_mat("MAT_WALL", (0.28, 0.28, 0.31, 1)),
    "blue": make_mat("MAT_BLUE_BASE", (0.22, 0.38, 0.66, 1)),
    "red": make_mat("MAT_RED_BASE", (0.68, 0.26, 0.24, 1)),
    "block": make_mat("MAT_BLOCKOUT", (0.72, 0.72, 0.74, 1)),
    "grass": make_mat("MAT_GRASS", (0.30, 0.52, 0.26, 1)),
    "rock": make_mat("MAT_ROCK", (0.42, 0.40, 0.38, 1)),
    "pit": make_mat("MAT_PIT", (0.36, 0.30, 0.22, 1)),
}

report = {"objects": 0, "faces": 0, "by_collection": {}}

# ---- 01_TERRAIN：连续高度场基底 ----
N = 96
verts = []
faces = []
for j in range(N + 1):
    for i in range(N + 1):
        bx = i / float(N) * 1024.0
        bz = j / float(N) * 1024.0
        h = ground_height(bx, bz)
        verts.append(place(bx, bz, h))
for j in range(N):
    for i in range(N):
        a = j * (N + 1) + i
        d = a + (N + 1)
        c = d + 1
        b = a + 1
        faces.append((a, d, c, b))  # 法线 +Z
terrain = link_mesh("SR_TERRAIN_BASE_001", verts, faces, "01_TERRAIN", MATS["ground"])

# 边界崖墙（沿方形地图四边，独立 mesh）
bv = []
bf = []
edge_pts = []
for k in range(33):
    edge_pts.append((1024.0 * k / 32.0, 0.0))
for k in range(33):
    edge_pts.append((1024.0, 1024.0 * k / 32.0))
for k in range(33):
    edge_pts.append((1024.0 - 1024.0 * k / 32.0, 1024.0))
for k in range(33):
    edge_pts.append((0.0, 1024.0 - 1024.0 * k / 32.0))
for k, (bx, bz) in enumerate(edge_pts):
    bv.append(place(bx, bz, 2.0))
    bv.append(place(bx, bz, 26.0))
for k in range(len(edge_pts) - 1):
    a = 2 * k
    bf.append((a, a + 2, a + 3, a + 1))
link_mesh("SR_TERRAIN_BOUNDARY_001", bv, bf, "01_TERRAIN", MATS["cliff"])


# ---- 02_LANES：三路带状路面 ----
def ribbon(points, width, coll, name, mat, y_fn):
    path = resample_polyline(points, 18)
    v = []
    for k, (bx, bz) in enumerate(path):
        prev = path[max(0, k - 1)]
        nxt = path[min(len(path) - 1, k + 1)]
        tx, tz = nxt[0] - prev[0], nxt[1] - prev[1]
        L = math.hypot(tx, tz) or 1.0
        nx, nz = -tz / L, tx / L
        for s in (-1, 1):
            px, pz = bx + s * nx * width / 2.0, bz + s * nz * width / 2.0
            v.append(place(px, pz, y_fn(px, pz)))
    f = []
    for k in range(len(path) - 1):
        a = 2 * k
        f.append((a, a + 1, a + 3, a + 2))
    return link_mesh(name, v, f, coll, mat)


def lane_y(lane):
    def fn(bx, bz):
        if lane == "MID" and dist_to_polyline(bx, bz, RIVER) < 42.0:
            return 8.2  # 桥面
        return ground_height(bx, bz) + 0.6
    return fn


for lname in ("TOP", "MID", "BOT"):
    ribbon(LANES[lname], LANE_WIDTH[lname], "02_LANES",
           "SR_%s_LANE_PATH_001" % lname, MATS["road"], lane_y(lname))

# ---- 03_RIVER：河床 + 水面 ----
def river_width(bx, bz):
    # 下半段（靠近龙坑）更宽
    if bx + bz < 1024.0:
        return 90.0
    return 60.0


def bed_y(bx, bz):
    return ground_height(bx, bz) + 0.3


def water_y(bx, bz):
    return -20.0


ribbon(RIVER, 70.0, "03_RIVER", "SR_RIVER_BED_001", MATS["bed"], bed_y)
ribbon(RIVER, 58.0, "03_RIVER", "SR_RIVER_WATER_001", MATS["water"], water_y)

# ---- 07/08：龙坑男爵坑（独立坑体）----
def make_pit(center, name, coll, mat):
    cx, cz = center
    seg = 32
    v = [place(cx, cz, -12.0)]
    for r, y in ((24.0, -12.0), (48.0, -6.0)):
        for i in range(seg):
            ang = 2 * math.pi * i / seg
            px, pz = cx + r * math.cos(ang), cz + r * math.sin(ang)
            v.append(place(px, pz, y))
    f = []
    for i in range(seg):
        n = (i + 1) % seg
        f.append((0, 1 + n, 1 + i))
    for i in range(seg):
        n = (i + 1) % seg
        f.append((1 + i, 1 + n, 1 + seg + n, 1 + seg + i))
    return link_mesh(name, v, f, coll, mat)


make_pit(DRAGON_PIT, "SR_DRAGON_PIT_BODY_001", "07_DRAGON_PIT", MATS["pit"])
make_pit(BARON_PIT, "SR_BARON_PIT_BODY_001", "08_BARON_PIT", MATS["pit"])

# ---- 05/06：基地台地 + 占位 ----
def add_box(name, bx, bz, y, sx, sy, sz, coll, mat, rot=0.0):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=place(bx, bz, y))
    o = bpy.context.object
    o.name = name
    o.scale = (sx, sz, sy)  # Blender Y 对应世界 -Z；scale 用 (world_x, world_z, world_y)
    o.rotation_euler.z = rot
    for c in list(o.users_collection):
        c.objects.unlink(o)
    COLLS[coll].objects.link(o)
    o.data.materials.append(mat)
    return o


def add_cyl(name, bx, bz, y, radius, depth, coll, mat, vertices=10):
    bpy.ops.mesh.primitive_cylinder_add(vertices=vertices, radius=radius, depth=depth, location=place(bx, bz, y))
    o = bpy.context.object
    o.name = name
    for c in list(o.users_collection):
        c.objects.unlink(o)
    COLLS[coll].objects.link(o)
    o.data.materials.append(mat)
    return o


for side, base, coll, mat in (("BLUE", BLUE_BASE, "05_BLUE_BASE", MATS["blue"]),
                               ("RED", RED_BASE, "06_RED_BASE", MATS["red"])):
    bx, bz = base
    add_cyl("SR_%s_BASE_PLATFORM_001" % side, bx, bz, 7.0, 90.0, 2.0, coll, mat, 16)
    add_cyl("SR_%s_BASE_NEXUS_001" % side, bx, bz, 16.0, 16.0, 16.0, coll, MATS["block"], 8)
    for k, ang in enumerate((0.0, 2.094, 4.189)):
        ix, iz = bx + 52 * math.cos(ang), bz + 52 * math.sin(ang)
        add_box("SR_%s_BASE_INHIBITOR_%03d" % (side, k + 1), ix, iz, 11.0, 12, 10, 12, coll, MATS["block"])

# ---- 10_BLOCKOUT_ASSETS：防御塔占位（每队 11）----
def lerp_point(path, t):
    segs = len(path) - 1
    ft = min(t * segs, segs - 1e-6)
    idx = int(ft)
    lt = ft - idx
    ax, az = path[idx]
    bx, bz = path[idx + 1]
    return (ax + (bx - ax) * lt, az + (bz - az) * lt)


tower_idx = {"BLUE": 0, "RED": 0}

# 语义：沿路径从蓝方基地(0)→红方基地(1)。
# 蓝方：OUTER 最靠近河道(0.42)，INNER 0.32，INHIBITOR 靠基地 0.22；
# 红方：OUTER 最靠近河道(0.58)，INNER 0.68，INHIBITOR 靠红方基地 0.78。
# 全部 ESTIMATED 比例插值，非官方塔位。
for team, lane_name, path, tvals, tiers in (
    ("BLUE", "TOP", LANES["TOP"], [0.42, 0.32, 0.22], ["OUTER", "INNER", "INHIBITOR"]),
    ("BLUE", "MID", LANES["MID"], [0.42, 0.32, 0.22], ["OUTER", "INNER", "INHIBITOR"]),
    ("BLUE", "BOT", LANES["BOT"], [0.42, 0.32, 0.22], ["OUTER", "INNER", "INHIBITOR"]),
    ("RED", "TOP", LANES["TOP"], [0.58, 0.68, 0.78], ["OUTER", "INNER", "INHIBITOR"]),
    ("RED", "MID", LANES["MID"], [0.58, 0.68, 0.78], ["OUTER", "INNER", "INHIBITOR"]),
    ("RED", "BOT", LANES["BOT"], [0.58, 0.68, 0.78], ["OUTER", "INNER", "INHIBITOR"]),
):
    for tv, tier in zip(tvals, tiers):
        bx, bz = lerp_point(path, tv)
        # 略偏到路侧
        nx = bz - (path[0][1])
        y = ground_height(bx, bz)
        tower_idx[team] += 1
        add_cyl("SR_TOWER_%s_%s_%s_%03d" % (team, lane_name, tier, tower_idx[team]),
                bx, bz, y + 9.0, 3.2, 18.0, "10_BLOCKOUT_ASSETS", MATS["block"], 8)
for team, base in (("BLUE", BLUE_BASE), ("RED", RED_BASE)):
    for k, ang in enumerate((0.6, 2.4)):
        bx, bz = base[0] + 38 * math.cos(ang), base[1] + 38 * math.sin(ang)
        tower_idx[team] += 1
        add_cyl("SR_TOWER_%s_BASE_BASE_%03d" % (team, tower_idx[team]),
                bx, bz, 12.0, 3.2, 16.0, "10_BLOCKOUT_ASSETS", MATS["block"], 8)

# ---- 04_JUNGLE：营地占位 + 草丛 + 岩石（固定种子）----
for jg, ( wx, wz) in JUNGLES.items():
    bx, bz = wx + WORLD_HALF, wz + WORLD_HALF
    add_cyl("SR_%s_JG_CAMP_001" % jg, bx, bz, ground_height(bx, bz) + 4.0, 10.0, 8.0, "04_JUNGLE", MATS["block"], 8)
    for k in range(5):
        gx = bx + random.uniform(-110, 110)
        gz = bz + random.uniform(-110, 110)
        gx = max(20, min(1004, gx)); gz = max(20, min(1004, gz))
        bpy.ops.mesh.primitive_cone_add(vertices=5, radius1=3.0, radius2=0.0, depth=5.0,
                                        location=place(gx, gz, ground_height(gx, gz) + 2.5))
        o = bpy.context.object
        o.name = "SR_%s_JG_GRASS_%03d" % (jg, k + 1)
        for c in list(o.users_collection):
            c.objects.unlink(o)
        COLLS["04_JUNGLE"].objects.link(o)
        o.data.materials.append(MATS["grass"])
    for k in range(4):
        rx = bx + random.uniform(-90, 90)
        rz = bz + random.uniform(-90, 90)
        rx = max(20, min(1004, rx)); rz = max(20, min(1004, rz))
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=0, radius=6.0,
                                              location=place(rx, rz, ground_height(rx, rz) + 3.0))
        o = bpy.context.object
        o.name = "SR_%s_JG_ROCK_%03d" % (jg, k + 1)
        for c in list(o.users_collection):
            c.objects.unlink(o)
        COLLS["04_JUNGLE"].objects.link(o)
        o.data.materials.append(MATS["rock"])

# ---- 09_WALLS：野区/兵线之间墙体占位 ----
for k, (wx, wz) in enumerate([(240, 560), (300, 640), (560, 240), (640, 300),
                               (760, 440), (440, 760), (360, 460), (660, 560)]):
    h = ground_height(wx, wz)
    add_box("SR_WALL_SEGMENT_%03d" % (k + 1), wx, wz, h + 5.0, 40.0, 10.0, 6.0,
            "09_WALLS", MATS["wall"], rot=math.radians(45 * (k % 2)))

# ---- 11_CAMERAS：9 个验收视角 ----
# Blender 坐标 = (world_x, -world_z, world_y)：x 东，-y 北，z 上。
# 蓝基地世界(-384,-384) → Blender(-384,384)；红基地 → (384,-384)；龙坑 → (128,132)；男爵 → (-132,-128)。
# ortho=True 的视角用正交相机（俯视），其余用透视并逐机位设焦距。
CAM_VIEWS = [
    ("SR_CAM_OVERVIEW_TOP", (0.0, 0.0, 950.0), (0.0, 0.0, 0.0), 50.0, True, 1120.0),
    ("SR_CAM_OVERVIEW_ISO", (0.0, -1500.0, 1200.0), (0.0, 0.0, 0.0), 26.0, False, 0.0),
    ("SR_CAM_BLUE_BASE", (-564.0, 564.0, 190.0), (-384.0, 384.0, 6.0), 32.0, False, 0.0),
    ("SR_CAM_RED_BASE", (564.0, -564.0, 190.0), (384.0, -384.0, 6.0), 32.0, False, 0.0),
    ("SR_CAM_MID_LANE", (250.0, 250.0, 230.0), (0.0, 0.0, 6.0), 32.0, False, 0.0),
    ("SR_CAM_RIVER", (260.0, -260.0, 200.0), (0.0, 0.0, -18.0), 32.0, False, 0.0),
    ("SR_CAM_DRAGON_PIT", (328.0, 332.0, 180.0), (128.0, 132.0, -12.0), 32.0, False, 0.0),
    ("SR_CAM_BARON_PIT", (-332.0, -328.0, 180.0), (-132.0, -128.0, -12.0), 32.0, False, 0.0),
    ("SR_CAM_JUNGLE", (-152.0, 72.0, 200.0), (-312.0, -88.0, 0.0), 32.0, False, 0.0),
]
cams = []
for name, pos, target, lens, is_ortho, ortho_scale in CAM_VIEWS:
    cam_data = bpy.data.cameras.new(name)
    cam = bpy.data.objects.new(name, cam_data)
    COLLS["11_CAMERAS"].objects.link(cam)
    cam.location = pos
    direction = Vector(target) - cam.location
    cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    cam_data.lens = lens
    cam_data.clip_start = 1.0
    cam_data.clip_end = 8000.0
    if is_ortho:
        cam_data.type = "ORTHO"
        cam_data.ortho_scale = ortho_scale
    cams.append(cam)

# ---- 统计 ----
for c in root.children:
    cnt = 0
    faces_cnt = 0
    for o in c.objects:
        cnt += 1
        if o.type == "MESH":
            faces_cnt += len(o.data.polygons)
    report["by_collection"][c.name] = {"objects": cnt, "faces": faces_cnt}
    report["objects"] += cnt
    report["faces"] += faces_cnt

# ---- 保存 + 导出 ----
bpy.ops.wm.save_as_mainfile(filepath=BLEND_PATH)
bpy.ops.object.select_all(action="DESELECT")
for o in root.all_objects:
    if o.type == "MESH":
        o.select_set(True)
bpy.context.view_layer.objects.active = terrain
bpy.ops.export_scene.gltf(filepath=GLB_PATH, export_format="GLB", export_yup=True,
                          export_apply=True, use_selection=True)

glb_size = os.path.getsize(GLB_PATH) if os.path.exists(GLB_PATH) else -1
print("M582_BLOCKOUT_OK " + repr({
    "blend": BLEND_PATH,
    "blend_bytes": os.path.getsize(BLEND_PATH),
    "glb": GLB_PATH,
    "glb_bytes": glb_size,
    "glb_magic": open(GLB_PATH, "rb").read(4) if glb_size > 0 else None,
    "materials": len(MATS),
    "cameras": len(cams),
    "report": report,
}))
