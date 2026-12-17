# M5.8.3-R1 — 生成官方参考 vs 现有 M5.8.3 模型的真实对照图（System.Drawing）
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$root = 'D:\AIHarness\NebulaCity'
$outDir = Join-Path $root 'M5.8.3_R1\comparisons'
$refDir = Join-Path $root 'tasks\_official_stage'
$shotDir = Join-Path $root 'assets\blender\screenshots_m583'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

function New-Bitmap([int]$w, [int]$h, [string]$bg = '#10151f') {
  $bmp = New-Object System.Drawing.Bitmap($w, $h)
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $g.Clear([System.Drawing.ColorTranslator]::FromHtml($bg))
  $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
  $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
  $g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAlias
  return @{ bmp = $bmp; g = $g }
}

function Draw-Text($g, [string]$text, [single]$x, [single]$y, [int]$size = 20, [string]$color = '#e8eefc', [string]$style = 'Regular') {
  $font = New-Object System.Drawing.Font('Microsoft YaHei', $size, [System.Drawing.FontStyle]::$style, [System.Drawing.GraphicsUnit]::Pixel)
  $brush = New-Object System.Drawing.SolidBrush([System.Drawing.ColorTranslator]::FromHtml($color))
  $g.DrawString($text, $font, $brush, $x, $y)
  $font.Dispose(); $brush.Dispose()
}

function Draw-ImageFit($g, $img, [single]$x, [single]$y, [single]$w, [single]$h) {
  $s = [Math]::Min($w / $img.Width, $h / $img.Height)
  $dw = [single]($img.Width * $s); $dh = [single]($img.Height * $s)
  $dx = [single]($x + ($w - $dw) / 2); $dy = [single]($y + ($h - $dh) / 2)
  $g.DrawImage($img, $dx, $dy, $dw, $dh)
  return @($dx, $dy, $dw, $dh)
}

function Draw-Circle($g, [single]$cx, [single]$cy, [single]$r, [string]$color, [string]$label = '') {
  $pen = New-Object System.Drawing.Pen([System.Drawing.ColorTranslator]::FromHtml($color), 6)
  $g.DrawEllipse($pen, $cx - $r, $cy - $r, 2 * $r, 2 * $r)
  $pen.Dispose()
  if ($label -ne '') {
    $font = New-Object System.Drawing.Font('Microsoft YaHei', 20, [System.Drawing.FontStyle]::Bold, [System.Drawing.GraphicsUnit]::Pixel)
    $br = New-Object System.Drawing.SolidBrush([System.Drawing.ColorTranslator]::FromHtml($color))
    $g.FillEllipse($br, $cx - 18, $cy - 18, 36, 36)
    $tb = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::Black)
    $g.DrawString($label, $font, $tb, $cx - 8, $cy - 13)
    $font.Dispose(); $br.Dispose(); $tb.Dispose()
  }
}

function Draw-CropFitted($g, $img, [int]$sx, [int]$sy, [int]$sw, [int]$sh, [single]$x, [single]$y, [single]$w, [single]$h) {
  $rect = New-Object System.Drawing.Rectangle($sx, $sy, $sw, $sh)
  $crop = $img.Clone($rect, $img.PixelFormat)
  $res = Draw-ImageFit $g $crop $x $y $w $h
  $crop.Dispose()
  return $res
}

# ---- 1) 我方俯视正交渲染垂直翻转（对齐官方标准朝向：蓝左下 / 红右上）----
$rawBmp = [System.Drawing.Bitmap]::FromFile((Join-Path $outDir 'model_top_ortho_raw.png'))
$alignedBmp = New-Object System.Drawing.Bitmap($rawBmp)
$rawBmp.Dispose()
$alignedBmp.RotateFlip([System.Drawing.RotateFlipType]::RotateNoneFlipY)
$alignedPath = Join-Path $outDir 'model_top_ortho_aligned.png'
$alignedBmp.Save($alignedPath, [System.Drawing.Imaging.ImageFormat]::Png)
$alignedBmp.Dispose()
$modelTop = [System.Drawing.Image]::FromFile($alignedPath)

# ============ A. 全图对照 ============
$c = New-Bitmap 2600 1270
$g = $c.g; $bmp = $c.bmp
Draw-Text $g 'M5.8.3-R1 官方参考 vs 现有模型 · 全图俯视对照（右图已垂直翻转，对齐官方标准朝向：蓝基地左下 / 红基地右上）' 30 22 28 '#ffffff' 'Bold'
Draw-Text $g '官方公共 dev 文章总览插画 1600×900（VERSION_UNVERIFIED，仅用于布局/风格参考，非测量依据）' 30 66 20 '#ffd166'
Draw-Text $g 'M5.8.3 现有模型俯视正交渲染（1024×1024，Workbench，已翻转对齐）' 1680 66 20 '#7fd8ff'

$official = [System.Drawing.Image]::FromFile((Join-Path $refDir '总览图.jpg'))
$r1 = Draw-ImageFit $g $official 30 100 1600 900
$r2 = Draw-ImageFit $g $modelTop 1680 110 860 860

# 标注（左：官方图原始像素坐标；右：对齐图 1024 像素坐标 * scale + offset）
# Blue base
Draw-Circle $g 300 815 118 '#33d6ff' '1'
Draw-Circle $g (1680 + 128 * 860 / 1024) (110 + 896 * 860 / 1024) 78 '#33d6ff' '1'
# Red base
Draw-Circle $g 1255 95 105 '#ff4d6d' '2'
Draw-Circle $g (1680 + 896 * 860 / 1024) (110 + 128 * 860 / 1024) 70 '#ff4d6d' '2'
# Baron pit (upper-left)
Draw-Circle $g 590 228 82 '#ffd166' '3'
Draw-Circle $g (1680 + 380 * 860 / 1024) (110 + 384 * 860 / 1024) 52 '#ffd166' '3'
# Dragon pit (lower-right)
Draw-Circle $g 1002 660 86 '#5eff9b' '4'
Draw-Circle $g (1680 + 640 * 860 / 1024) (110 + 644 * 860 / 1024) 52 '#5eff9b' '4'

# 右侧标注编号（差异区域）
Draw-Circle $g 2210 430 30 '#ff9f43' '5'
Draw-Circle $g 1775 255 30 '#c084fc' '6'

$lines = @(
  '1 基地位置/形态：官方蓝基地为左下角扇形石铺+环墙+雕像群，占画面约 25%；我方为完整圆形小平台（直径 180/1024≈17.6%），与官方方位呈垂直镜像（原始渲染蓝左上/红右下，未翻转前不一致）。',
  '2 红基地同理；官方基地带台阶、径向铺石、火盆/雕像，我方仅圆台 + 12 根门柱 + 方尖碑。',
  '3/4 两坑：官方男爵坑在左上、龙坑在右下，均为近封闭圆形石壁坑（窄口朝河、坑底石纹/水体）；我方对应坑位一致（翻转后），但为 12 块散石 C 形环（72° 开口）+ 平铺八角符文台，两坑同色同款。',
  '5 河道与三路：官方为有机曲线、宽窄变化的土/石混合路面，过河处有石砖桥与岩壁收口；我方为等宽直带（44/48）与笔直对角河道，缺少石砖铺装过渡。',
  '6 森林/岩壁/野区：官方非路径区几乎连续覆盖深绿树冠+岩壁+营地凹槽+长条草丛；我方树木 138 棵稀疏点缀，大片浅绿草地裸露，野区墙仅 8 段直线墙。'
)
$yy = 1015
foreach ($ln in $lines) { Draw-Text $g $ln 30 $yy 20 '#dfe7f5'; $yy += 44 }
$bmp.Save((Join-Path $outDir 'M5.8.3_R1_comparison_overview.png'), [System.Drawing.Imaging.ImageFormat]::Png)
$small = New-Object System.Drawing.Bitmap($bmp, 1560, 762)
$small.Save((Join-Path $outDir 'M5.8.3_R1_comparison_overview_preview.jpg'), [System.Drawing.Imaging.ImageFormat]::Jpeg)
$small.Dispose()
$g.Dispose(); $bmp.Dispose(); $official.Dispose()

# ============ B. 两坑同视角俯视对照（2x2） ============
$c = New-Bitmap 1900 1180
$g = $c.g; $bmp = $c.bmp
Draw-Text $g 'M5.8.3-R1 对照 · 双坑同视角俯视裁剪（左：2024 官方 dev 实机俯视；右：我方模型正交俯视，已翻转对齐）' 24 18 26 '#ffffff' 'Bold'
Draw-Text $g '官方·男爵坑侧（off03，844×747 裁剪，紫色虚空风格）' 30 68 20 '#ffd166'
Draw-Text $g '我方·男爵坑（1024 俯视裁剪 360→600）' 960 68 20 '#7fd8ff'
Draw-Text $g '官方·龙坑侧（off12，907×711 裁剪，青绿水体+石纹坑底）' 30 588 20 '#ffd166'
Draw-Text $g '我方·龙坑（同尺寸裁剪）' 960 588 20 '#7fd8ff'

$off03 = [System.Drawing.Image]::FromFile((Join-Path $refDir 'off03_41c72aa5ccbee276c4c55aaf506f018c9bac7d10-844x747.png'))
Draw-CropFitted $g $off03 240 90 600 600 30 100 880 470 | Out-Null
$off12 = [System.Drawing.Image]::FromFile((Join-Path $refDir 'off12_55035e20689853d0b8b90a8c84e2f968512b99ea-907x711.png'))
Draw-CropFitted $g $off12 50 151 560 560 30 620 880 470 | Out-Null
Draw-CropFitted $g $modelTop 200 204 360 360 960 100 880 470 | Out-Null
Draw-CropFitted $g $modelTop 460 464 360 360 960 620 880 470 | Out-Null

Draw-Circle $g 530 350 120 '#ffd166' 'A'
Draw-Circle $g 1400 335 80 '#7fd8ff' 'A'
Draw-Circle $g 470 890 130 '#5eff9b' 'B'
Draw-Circle $g 1400 855 80 '#5eff9b' 'B'
Draw-Text $g 'A 坑壁/开口：官方为高耸多段灰岩陡壁（带苔藓、松树、藤蔓/水瀑），坑口窄且朝河道；我方为低矮 ico 散石环，开口 72° 偏宽，无植被覆盖。' 30 1098 19 '#dfe7f5'
Draw-Text $g 'B 坑底/色彩：官方男爵紫、龙青绿，坑底有石砖螺旋纹/水面；我方两坑统一深灰底 + 同一紫色八角符文台。' 30 1132 19 '#dfe7f5'
$bmp.Save((Join-Path $outDir 'M5.8.3_R1_comparison_pits.png'), [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose(); $bmp.Dispose(); $off03.Dispose(); $off12.Dispose()

# ============ C. 中路/防御塔/基地 内容对照（3x2） ============
$c = New-Bitmap 1300 1490
$g = $c.g; $bmp = $c.bmp
Draw-Text $g 'M5.8.3-R1 对照 · 中路渡河 / 防御塔 / 蓝色基地（左：官方；右：我方）' 24 18 26 '#ffffff' 'Bold'
$rows = @(
  @{ y = 70; l1 = '官方·中路渡河（off05，985×821，实机俯视）'; l2 = '我方·中路渡河（俯视正交裁剪 420→560，翻转对齐）'; kind = 'mid' },
  @{ y = 520; l1 = '官方·防御塔与兵线（off23，1920×1080 实机截图裁剪）'; l2 = '我方·防御塔近景（12_turret_closeup，Workbench）'; kind = 'turret' },
  @{ y = 970; l1 = '官方·蓝色方基地概念原画（off01，1280×720，风格参考）'; l2 = '我方·蓝色基地（13_blue_base，Workbench）'; kind = 'base' }
)
$off05 = [System.Drawing.Image]::FromFile((Join-Path $refDir 'off05_e11041fe75c619415244f00a85b4b7c8e9cc7d16-985x821.png'))
$off23 = [System.Drawing.Image]::FromFile((Join-Path $refDir 'off23_20bef0f84cc1b8bba758e86ff057590a82c2914b-1920x1080.jpg'))
$off01 = [System.Drawing.Image]::FromFile((Join-Path $refDir 'off01_89a02acb4e25a0083d9072ca226c25eac75da6bd-1280x720.jpg'))
$shot = [System.Drawing.Image]::FromFile((Join-Path $shotDir '12_turret_closeup.png'))
$shotBase = [System.Drawing.Image]::FromFile((Join-Path $shotDir '13_blue_base.png'))

foreach ($r in $rows) {
  $y = $r.y
  Draw-Text $g $r.l1 30 ($y) 18 '#ffd166'
  Draw-Text $g $r.l2 670 ($y) 18 '#7fd8ff'
  if ($r.kind -eq 'mid') {
    Draw-ImageFit $g $off05 30 ($y + 28) 600 400 | Out-Null
    Draw-CropFitted $g $modelTop 302 302 420 420 670 ($y + 28) 600 400 | Out-Null
  } elseif ($r.kind -eq 'turret') {
    Draw-CropFitted $g $off23 0 320 700 560 30 ($y + 28) 600 400 | Out-Null
    Draw-ImageFit $g $shot 670 ($y + 28) 600 400 | Out-Null
  } else {
    Draw-ImageFit $g $off01 30 ($y + 28) 600 400 | Out-Null
    Draw-ImageFit $g $shotBase 670 ($y + 28) 600 400 | Out-Null
  }
}
Draw-Text $g '中路：官方有岩壁口、长条河道草与石砖铺装；我方为等宽直带 + 灰色矩形桥，缺石砖与岸边围合。' 24 1385 18 '#dfe7f5'
Draw-Text $g '防御塔：官方为石雕像+金饰+发光晶体+多层基座；我方为简化圆柱塔+垛口+悬浮晶体，轮廓偏细。' 24 1428 18 '#dfe7f5'
$bmp.Save((Join-Path $outDir 'M5.8.3_R1_comparison_lane_turret_base.png'), [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose(); $bmp.Dispose(); $off05.Dispose(); $off23.Dispose(); $off01.Dispose(); $shot.Dispose(); $shotBase.Dispose()

# ============ D. 野区/植被/草丛/岩壁 内容对照（2x2） ============
$c = New-Bitmap 1300 1090
$g = $c.g; $bmp = $c.bmp
Draw-Text $g 'M5.8.3-R1 对照 · 下路河道/野区植被（左：2024 官方 dev 实机俯视；右：我方 M5.8.3 截图）' 24 18 26 '#ffffff' 'Bold'
Draw-Text $g '官方·下路河道（off09，922×721：连续岩壁、两岸长条草丛、水岸过渡）' 30 68 18 '#ffd166'
Draw-Text $g '我方·河道岩壁与草丛（06_river_brush_cliff）' 670 68 18 '#7fd8ff'
Draw-Text $g '官方·野区岩壁/松林/草丛（off15，635×334，开发中示意）' 30 568 18 '#ffd166'
Draw-Text $g '我方·蓝方野区林团（03_blue_forest）' 670 568 18 '#7fd8ff'
$off09 = [System.Drawing.Image]::FromFile((Join-Path $refDir 'off09_1093832a1f8e729e4dec9d07cb8d5aa5f10f9ea3-922x721.png'))
$off15 = [System.Drawing.Image]::FromFile((Join-Path $refDir 'off15_77e6674bddf573c75aec8de5c98a119a07a2b60a-635x334.png'))
$s06 = [System.Drawing.Image]::FromFile((Join-Path $shotDir '06_river_brush_cliff.png'))
$s03 = [System.Drawing.Image]::FromFile((Join-Path $shotDir '03_blue_forest.png'))
Draw-ImageFit $g $off09 30 98 600 420 | Out-Null
Draw-ImageFit $g $s06 670 98 600 420 | Out-Null
Draw-ImageFit $g $off15 30 598 600 360 | Out-Null
Draw-ImageFit $g $s03 670 598 600 420 | Out-Null
Draw-Text $g '差异：官方河岸为长条连续高草带 + 层状岩壁（苔藓/藤蔓/树木）；我方草丛为小簇椭圆、岩壁低矮分散、地表纯色。' 24 1032 18 '#dfe7f5'
$bmp.Save((Join-Path $outDir 'M5.8.3_R1_comparison_forest_brush_cliff.png'), [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose(); $bmp.Dispose(); $off09.Dispose(); $off15.Dispose(); $s06.Dispose(); $s03.Dispose()
$modelTop.Dispose()
'aligned + 4 comparison sheets written'
Get-ChildItem $outDir | Select-Object Name,Length | Format-Table -AutoSize