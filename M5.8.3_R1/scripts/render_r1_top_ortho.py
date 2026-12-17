# M5.8.3-R1 — 临时俯视正交渲染（仅读取现有 .blend，不修改/不保存工程与 GLB）
import bpy, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, "M5.8.3_R1", "comparisons", "model_top_ortho_raw.png")
scene = bpy.context.scene
scene.render.engine = "BLENDER_WORKBENCH"
scene.render.resolution_x = 1024
scene.render.resolution_y = 1024
scene.render.resolution_percentage = 100
scene.render.film_transparent = False
scene.render.image_settings.file_format = "PNG"
shade = scene.display.shading
shade.light = "STUDIO"
shade.color_type = "MATERIAL"
shade.show_shadows = True
shade.show_cavity = True
shade.show_object_outline = False
shade.background_type = "WORLD"
scene.world.color = (0.04, 0.05, 0.08)
scene.display.render_aa = "8"
cam_data = bpy.data.cameras.new("R1_TOP_CAM")
cam_data.type = "ORTHO"
cam_data.ortho_scale = 1080.0
cam_data.clip_start = 1.0
cam_data.clip_end = 6000.0
cam = bpy.data.objects.new("R1_TOP_CAM", cam_data)
scene.collection.objects.link(cam)
cam.location = (0.0, 0.0, 2500.0)
cam.rotation_euler = (0.0, 0.0, 0.0)
scene.camera = cam
scene.render.filepath = OUT
bpy.ops.render.render(write_still=True)
print("R1_TOP_OK", OUT, os.path.getsize(OUT) if os.path.exists(OUT) else -1)