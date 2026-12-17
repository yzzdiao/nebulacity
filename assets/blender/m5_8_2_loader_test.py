"""M5.8.2 §3.3 — 独立最小测试资产 nebula_m5_8_2_loader_test.glb。

内容：一个地面、一个立方体、一个简单起伏地形、至少两种材质。
用途：只验证 Blender → GLB → GLTFLoader 的加载链路，不进入地图资产包。
"""
import bpy
import bmesh
import math
import os

OUT = r"D:\AIHarness\NebulaCity\assets\blender\export\nebula_m5_8_2_loader_test.glb"

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 1.0


def make_material(name, rgba, rough=0.85):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = next((n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf:
        bsdf.inputs['Base Color'].default_value = rgba
        bsdf.inputs['Roughness'].default_value = rough
    m.diffuse_color = rgba
    return m


mat_ground = make_material('MAT_LOADER_GROUND', (0.30, 0.52, 0.26, 1.0))
mat_cube = make_material('MAT_LOADER_CUBE', (0.22, 0.38, 0.66, 1.0))
mat_terrain = make_material('MAT_LOADER_TERRAIN', (0.62, 0.52, 0.36, 1.0))


def link(obj):
    scene.collection.objects.link(obj)
    return obj


# 1) 地面：40×40 平面
bpy.ops.mesh.primitive_plane_add(size=40, location=(0, 0, 0))
ground = bpy.context.object
ground.name = 'NC_LOADER_GROUND'
ground.data.materials.append(mat_ground)

# 2) 立方体 4×4×4，放在地面一侧
bpy.ops.mesh.primitive_cube_add(size=4, location=(10, -10, 2))
cube = bpy.context.object
cube.name = 'NC_LOADER_CUBE'
cube.data.materials.append(mat_cube)

# 3) 简单起伏地形：8×8 网格，z = 0.6*sin(x)*cos(y)
mesh = bpy.data.meshes.new('NC_LOADER_TERRAIN')
obj = bpy.data.objects.new('NC_LOADER_TERRAIN', mesh)
link(obj)
bm = bmesh.new()
steps = 8
span = 16.0
ox, oy = -14.0, 6.0
verts = []
for iy in range(steps + 1):
    for ix in range(steps + 1):
        x = ox + span * ix / steps
        y = oy + span * iy / steps
        z = 0.6 * math.sin(ix * 0.7) * math.cos(iy * 0.5)
        verts.append(bm.verts.new((x, y, z)))
for iy in range(steps):
    for ix in range(steps):
        a = verts[iy * (steps + 1) + ix]
        b = verts[iy * (steps + 1) + ix + 1]
        c = verts[(iy + 1) * (steps + 1) + ix + 1]
        d = verts[(iy + 1) * (steps + 1) + ix]
        bm.faces.new((a, b, c, d))
bm.to_mesh(mesh)
bm.free()
obj.data.materials.append(mat_terrain)

# 相机与灯光（便于可选渲染）
cam_data = bpy.data.cameras.new('NC_LOADER_CAM')
cam = bpy.data.objects.new('NC_LOADER_CAM', cam_data)
cam.location = (26, -26, 22)
cam.rotation_euler = (math.radians(55), 0, math.radians(45))
link(cam)
scene.camera = cam

light_data = bpy.data.lights.new('NC_LOADER_SUN', type='SUN')
light_data.energy = 3.0
light = bpy.data.objects.new('NC_LOADER_SUN', light_data)
light.rotation_euler = (math.radians(50), 0, math.radians(30))
link(light)

os.makedirs(os.path.dirname(OUT), exist_ok=True)
bpy.ops.export_scene.gltf(
    filepath=OUT,
    export_format='GLB',
    export_apply=True,
    export_yup=True,
)

print("LOADER_TEST_GLB_OK", os.path.getsize(OUT), "bytes")
