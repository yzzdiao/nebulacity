# -*- coding: utf-8 -*-
"""M5.8.3 — 14 视角真实截图（Workbench 引擎，颜色按材质；后台模式运行）"""
import bpy
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, "assets", "blender", "screenshots_m583")
os.makedirs(OUT, exist_ok=True)

scene = bpy.context.scene
scene.render.engine = "BLENDER_WORKBENCH"
scene.render.resolution_x = 1280
scene.render.resolution_y = 720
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

CAM_MAP = [
    ("01_overview_top.png", "SR_CAM_OVERVIEW_TOP"),
    ("02_overview_iso.png", "SR_CAM_OVERVIEW_ISO"),
    ("03_blue_forest.png", "SR_CAM_BLUE_FOREST"),
    ("04_blue_forest_b.png", "SR_CAM_BLUE_FOREST_B"),
    ("05_red_forest.png", "SR_CAM_RED_FOREST"),
    ("06_river_brush_cliff.png", "SR_CAM_RIVER_BRUSH"),
    ("07_river_forest_border.png", "SR_CAM_RIVER_FOREST"),
    ("08_top_cliff.png", "SR_CAM_TOP_CLIFF"),
    ("09_bot_cliff.png", "SR_CAM_BOT_CLIFF"),
    ("10_dragon_pit.png", "SR_CAM_DRAGON_PIT"),
    ("11_baron_pit.png", "SR_CAM_BARON_PIT"),
    ("12_turret_closeup.png", "SR_CAM_TURRET"),
    ("13_blue_base.png", "SR_CAM_BLUE_BASE"),
    ("14_red_base.png", "SR_CAM_RED_BASE"),
]

results = []
for fname, cam_name in CAM_MAP:
    cam = bpy.data.objects.get(cam_name)
    if cam is None:
        results.append((fname, "MISSING_CAMERA"))
        continue
    scene.camera = cam
    path = os.path.join(OUT, fname)
    scene.render.filepath = path
    try:
        bpy.ops.render.render(write_still=True)
        results.append((fname, os.path.getsize(path) if os.path.exists(path) else -1))
    except Exception as exc:
        results.append((fname, "ERROR:" + str(exc)))

print("M583_RENDER " + repr(results))