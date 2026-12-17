"""M5.8.1 Task A 最小验收场景（独立 Collection，不改正式场景）。

用法：blender_rt_do(file="D:/AIHarness/NebulaCity/assets/blender/m5_8_1_acceptance_scene.py")
全部对象前缀 NC_M581_，集合 NEBULA_M5_8_1_ACCEPTANCE。
"""
import bpy
import json
import math
import os
from mathutils import Vector

ROOT = r"D:\AIHarness\NebulaCity\assets\blender"
OUT_DIR = os.path.join(ROOT, "acceptance")
os.makedirs(OUT_DIR, exist_ok=True)
COLL_NAME = "NEBULA_M5_8_1_ACCEPTANCE"
PREFIX = "NC_M581_"
BLEND_PATH = os.path.join(ROOT, "NEBULA_M5_8_1_ACCEPTANCE.blend")
GLB_PATH = os.path.join(OUT_DIR, "nc_m581_acceptance.glb")
RENDER_PATH = os.path.join(OUT_DIR, "nc_m581_acceptance_render.png")

# 0) 幂等：移除既有验收集合（仅本集合，不碰默认 Cube/Light/Camera）
old = bpy.data.collections.get(COLL_NAME)
if old:
    for ob in list(old.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    bpy.data.collections.remove(old)
coll = bpy.data.collections.new(COLL_NAME)
bpy.context.scene.collection.children.link(coll)

sc = bpy.context.scene
sc.unit_settings.system = 'METRIC'
sc.unit_settings.scale_length = 1.0

# 1) 材质（≥2 种）
def mat(name, color, metallic=0.0, rough=0.8, emission=None):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.diffuse_color = (*color, 1.0)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get('Principled BSDF')
    if bsdf:
        bsdf.inputs['Base Color'].default_value = (*color, 1.0)
        bsdf.inputs['Metallic'].default_value = metallic
        bsdf.inputs['Roughness'].default_value = rough
        if emission:
            bsdf.inputs['Emission Color'].default_value = (*emission, 1.0)
            bsdf.inputs['Emission Strength'].default_value = 2.0
    return m

m_ground = mat(PREFIX + 'MAT_GROUND', (0.10, 0.15, 0.25), 0.0, 0.9)
m_terrain = mat(PREFIX + 'MAT_TERRAIN', (0.16, 0.24, 0.20), 0.0, 0.85)
m_water = mat(PREFIX + 'MAT_WATER', (0.05, 0.25, 0.45), 0.1, 0.25, (0.02, 0.10, 0.25))
m_build = mat(PREFIX + 'MAT_BUILDING', (0.22, 0.30, 0.45), 0.65, 0.35, (0.06, 0.18, 0.35))

# 2) 网格构造函数（bpy.data 直接构造，headless/GUI 都稳）
def mesh_obj(name, verts, faces, material):
    me = bpy.data.meshes.new(name + '_mesh')
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    ob.data.materials.append(material)
    return ob

# 基础地面：200x200 平面
ground = mesh_obj(PREFIX + 'ground',
                  [(-100, -100, 0), (100, -100, 0), (100, 100, 0), (-100, 100, 0)],
                  [(0, 1, 2, 3)], m_ground)

# 有高低变化的地形：12x12 起伏高度场（z 0..6）
n = 12
verts = []
for j in range(n):
    for i in range(n):
        x = -60 + i * 10
        y = -60 + j * 10
        z = 3.0 + 2.5 * math.sin(i * 0.6) * math.cos(j * 0.5) + 0.5 * i
        verts.append((x, y, z))
faces = []
for j in range(n - 1):
    for i in range(n - 1):
        a = j * n + i
        faces.append((a, a + 1, a + n + 1, a + n))
terrain = mesh_obj(PREFIX + 'terrain', verts, faces, m_terrain)

# 简单河道：沿对角线的凹陷带（z=-1.2）
river = mesh_obj(PREFIX + 'river',
                 [(-90, 8, -1.2), (90, 8, -1.2), (90, 20, -1.2), (-90, 20, -1.2)],
                 [(0, 1, 2, 3)], m_water)

# 基础建筑：带屋顶的塔楼（box + 缩小顶盖）
def box_verts(cx, cy, z0, sx, sy, sz):
    x0, x1 = cx - sx / 2, cx + sx / 2
    y0, y1 = cy - sy / 2, cy + sy / 2
    z1 = z0 + sz
    return [(x0,y0,z0),(x1,y0,z0),(x1,y1,z0),(x0,y1,z0),
            (x0,y0,z1),(x1,y0,z1),(x1,y1,z1),(x0,y1,z1)]

BOX_FACES = [(0,1,2,3),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]
building = mesh_obj(PREFIX + 'building', box_verts(45, 45, 0, 20, 20, 40), BOX_FACES, m_build)

# 3) 修改变换（验证可写 location/rotation/scale）
building.location = (45.0, 45.0, 0.0)
building.rotation_euler.z = math.radians(15.0)
building.scale = (1.0, 1.0, 1.0)
river.location.z = 0.0

# 4) 摄像机 + 灯光（落在验收集合内）
cam_data = bpy.data.cameras.new(PREFIX + 'CAM')
cam = bpy.data.objects.new(PREFIX + 'CAM', cam_data)
coll.objects.link(cam)
cam.location = (170.0, -190.0, 140.0)
direction = Vector((0, 0, 3)) - cam.location
cam.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
cam_data.lens = 45.0
sc.camera = cam

sun_data = bpy.data.lights.new(PREFIX + 'SUN', type='SUN')
sun = bpy.data.objects.new(PREFIX + 'SUN', sun_data)
coll.objects.link(sun)
sun.location = (120.0, -80.0, 220.0)
sun.rotation_euler = (Vector((0, 0, 0)) - sun.location).to_track_quat('-Z', 'Y').to_euler()
sun_data.energy = 3.0

# 5) 保存 .blend、导出 GLB、渲染（Cycles CPU 避开本机 EEVEE 崩溃）
bpy.ops.wm.save_as_mainfile(filepath=BLEND_PATH)
bpy.ops.export_scene.gltf(filepath=GLB_PATH, export_format='GLB', use_selection=False,
                          export_apply=True, export_yup=True, export_materials='EXPORT',
                          export_image_format='AUTO')
sc.render.engine = 'CYCLES'
sc.cycles.device = 'CPU'
sc.cycles.samples = 8
sc.render.resolution_x = 640
sc.render.resolution_y = 360
sc.render.resolution_percentage = 100
sc.render.filepath = RENDER_PATH
sc.render.image_settings.file_format = 'PNG'
bpy.ops.render.render(write_still=True)

receipt = {
    "collection": COLL_NAME,
    "objects": [{"name": o.name, "type": o.type,
                 "location": [round(v, 3) for v in o.location],
                 "rotation_z": round(o.rotation_euler.z, 4),
                 "faces": len(o.data.polygons) if o.type == 'MESH' else None}
                for o in coll.objects],
    "materials": [m.name for m in bpy.data.materials if m.name.startswith(PREFIX)],
    "blend": {"path": BLEND_PATH, "bytes": os.path.getsize(BLEND_PATH)},
    "glb": {"path": GLB_PATH, "bytes": os.path.getsize(GLB_PATH),
            "magic": open(GLB_PATH, 'rb').read(4).decode('ascii', 'replace')},
    "render": {"path": RENDER_PATH, "bytes": os.path.getsize(RENDER_PATH),
               "engine": sc.render.engine, "samples": sc.cycles.samples},
}
print("M581_ACCEPTANCE " + json.dumps(receipt, ensure_ascii=False))
