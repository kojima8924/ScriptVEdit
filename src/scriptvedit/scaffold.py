# -*- coding: utf-8 -*-
"""`scriptvedit new <path>` — 動画プロジェクトの雛形生成

生成物はそのまま `python main.py` でレンダできる（minimal は素材ゼロ・追加依存ゼロ。
explainer テンプレートの formula() だけは Playwright + Chromium が必要:
`pip install "scriptvedit[web]" && playwright install chromium`。region3d テンプレートの
blender() は Blender の実行ファイルが要る（環境変数 SCRIPTVEDIT_BLENDER か PATH の blender。
dry_run は Blender なしで通る）。

  <path>/
    main.py            構成定義（configure / layer / render）
    layers/            1ファイル = 1レイヤー
    assets/            素材（images/ audio/ …。_imported/ は共有ライブラリの自動コピー先）
    plugins/           カスタムエフェクト（@effect_plugin、自動読込）
    output/            出力
    README.md / .gitignore
"""
import os

_MAIN_PY = '''# -*- coding: utf-8 -*-
"""{name} — 構成定義（レイヤーの読み込み順と出力設定だけを書く）

    python main.py            # output/{name}.mp4 を生成
    python main.py out.mp4    # 出力先を指定
"""
import os
import sys

from scriptvedit import *

if __name__ == "__main__":
    # cwd 非依存にする（どこから起動しても assets/ と layers/ を正しく解決する）
    os.chdir(os.path.dirname(os.path.abspath(__file__)))

    p = Project()
    p.configure(width={width}, height={height}, fps={fps}, background_color="{bg}")

{layers}
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join("output", "{name}.mp4")
    p.render(out)
'''

_INTRO_PY = '''from scriptvedit import *
# 1ファイル = 1レイヤー。先頭は必ず `from scriptvedit import *`。
# ここで作った Object は Project へ自動登録される。
#
# 文字には必ず border（縁取り）・shadow（影）・box（下地）のどれかを付ける。
# 無いと背景に溶けて読めず、p.audit() が text-no-decoration の warning を出す。

title = text("{name}", x=0.5, y=0.45, size={title_size}, color="white",
             border={big_border}, border_color="black")
title.time(3) <= fade(lambda u: clip(u * 3, 0, 1) * clip((1 - u) * 3, 0, 1))

sub = text("scriptvedit で作った動画", x=0.5, y=0.6, size={sub_size}, color="#9fd0ff",
           border={small_border}, border_color="black")
sub.time(3) <= fade(lambda u: clip(u * 2 - 0.4, 0, 1))
'''

_EXPLAINER_INTRO_PY = '''from scriptvedit import *
# タイトル（解説動画のオープニング）
#
# 文字には必ず border（縁取り）・shadow（影）・box（下地）のどれかを付ける。
# 無いと背景に溶けて読めず、p.audit() が text-no-decoration の warning を出す。

title = text("{name}", x=0.5, y=0.42, size={title_size}, color="white",
             border={big_border}, border_color="black")
title.time(3) <= fade(lambda u: clip(u * 3, 0, 1) * clip((1 - u) * 3, 0, 1))

# 名札 tag("intro") で "intro.start" / "intro.end" のアンカーが張られる。
# **タイムラインのカーソルはレイヤーが変わると 0 秒に戻る**ので、後続レイヤー
# （body.py）はこのアンカーを使って「イントロの後ろ」へ自分を置く。
sub = text("3分でわかる解説", x=0.5, y=0.58, size={sub_size}, color="#9fd0ff",
           border={small_border}, border_color="black")
sub.tag("intro").time(3) <= fade(lambda u: clip(u * 2 - 0.4, 0, 1))
'''

_EXPLAINER_BODY_PY = '''from scriptvedit import *
# 本編: 数式（formula）+ 字幕（text）。formula は KaTeX 同梱でオフライン動作する。
# （formula には playwright が必要: pip install "scriptvedit[web]" && playwright install chromium）
#
# **レイヤーが変わるとタイムラインのカーソルは 0 秒に戻る。**
# この1行が無いと本編が 0 秒から始まり、intro レイヤーのタイトルと
# 同じ時刻・同じ位置に重なって表示される。intro.py が張ったアンカー
# "intro.end" までカーソルを進めてから本編を置く。
pause.until("intro.end")

eq = formula(r"P(A \\cup B) = P(A) + P(B) - P(A \\cap B)", size={eq_size}, color="white")
eq.time(4) <= fade(lambda u: clip(u * 4, 0, 1)) & move(x=0.5, y=0.4, anchor="center")

# こちらにも "body.end" のアンカーを張る（bgm.py が尺合わせに使う）
cap = text("包除原理: 重なりを引く", x=0.5, y=0.75, size={cap_size}, color="#ffd166",
           border={big_border}, border_color="black")
cap.tag("body").time(4) <= fade(lambda u: clip(u * 4, 0, 1) * clip((1 - u) * 4, 0, 1))
'''

_EXPLAINER_BGM_PY = '''from scriptvedit import *
# BGM レイヤー。assets/audio/bgm.mp3 を置くと自動で乗る（無ければ無音のまま）。
# 環境変数 SCRIPTVEDIT_ASSETS（共有素材ライブラリ）にあれば、asset() が
# assets/_imported/ へ取り込んでそのパスを返す。
# ※ 取り込みが走るのは must_exist=True（既定）のときだけなので、
#    「無ければ無音」は must_exist=False ではなく例外で判定する。

try:
    bgm_path = asset("audio/bgm.mp3")
except FileNotFoundError:
    bgm_path = None  # プロジェクトにも共有ライブラリにも無い → BGM 無しでレンダする

if bgm_path:
    bgm = Object(bgm_path)
    # avolume は定数なら固定音量、式ならフェード（音量とフェードは同じ1段）
    # until("body.end") で本編の終わりまで鳴らす（ここでもカーソルは 0 秒から）
    bgm.until("body.end") <= loop() & avolume(lambda u: 0.5 * clip(u * 8, 0, 1))
'''

_README = '''# {name}

scriptvedit（Python DSL → FFmpeg）で作る動画プロジェクト。

## レンダ

```bash
cd {name}
python main.py                 # output/{name}.mp4
python main.py out.mp4         # 出力先を指定
python -m scriptvedit watch main.py   # 変更を監視して自動再レンダ
```

## 依存

- コアは Python 標準ライブラリ + FFmpeg のみ（minimal テンプレートは追加依存ゼロ）。
- `formula()`（explainer テンプレートの数式レンダ）は Playwright と Chromium が必要:

```bash
pip install "scriptvedit[web]"
playwright install chromium
```

## 構成

```
main.py      構成定義（画面設定・レイヤー順・出力）
layers/      1ファイル = 1レイヤー（priority の数字が小さいほど奥）
assets/      素材（images/ audio/ …）
plugins/     カスタムエフェクト（@effect_plugin。自動読込）
output/      出力（git 管理外）
```

## 素材の置き方

`assets/` 配下に置き、レイヤーからは `asset("images/logo.png")` で参照する
（cwd 非依存の絶対パスになる）。

共有素材ライブラリを使う場合は環境変数 `SCRIPTVEDIT_ASSETS` に探索パスを設定する
（複数可・`;` 区切り）:

```
set SCRIPTVEDIT_ASSETS=C:\\path\\to\\shared\\_media
```

`asset("bgm/xxx.mp3")` の解決順は

1. `assets/bgm/xxx.mp3`（手で置いた素材が最優先）
2. `assets/_imported/bgm/xxx.mp3`（過去に共有ライブラリから自動コピーしたもの）
3. `SCRIPTVEDIT_ASSETS` の各パス → 見つかれば **2 の場所へコピー**してそのパスを返す

コピーが残るのでプロジェクトは自己完結する（共有ライブラリが無い環境でもレンダできる）。
キャッシュ鍵は内容ハッシュなので、コピーでパスが変わっても再レンダは起きない。

## カスタムエフェクト

`plugins/*.py` に `@effect_plugin` で書くと自動読込され、レイヤーで使える。
雛形は `python -m scriptvedit describe --format md` の「プラグイン」節にある。
'''

_GITIGNORE = '''output/
__cache__/
assets/_imported/
__pycache__/
*.pyc
'''

_PLUGINS_README = '''# plugins/

このディレクトリの `*.py` は自動読込され、レイヤーから `from scriptvedit import *`
だけで使えるようになる（コアを編集せずにエフェクトを足す場所）。

```python
# plugins/my_glow.py
from scriptvedit import effect_plugin

@effect_plugin("my_glow", bakeable=True, category="視覚効果",
               params={"radius": {"type": "number", "default": 10, "min": 0, "max": 200}})
def build_my_glow(params, ctx):
    """自作グロー（この1行目が describe の要約になる）"""
    return [f"gblur=sigma={params['radius']}"]
```

→ レイヤーで `obj <= my_glow(radius=20)`
'''

TEMPLATES = ("minimal", "explainer", "region3d")

# --- region3d: Blender で描く立体の地形（blender() と svb） ---

_REGION3D_SCRIPT_PY = """# -*- coding: utf-8 -*-
\"\"\"Blender の中で動く script（blender() が別プロセスの Blender で実行する。普通の Python では動かない）。

build(scene, args, data) でシーンを組む。data[0] は標高の PNG（国土地理院の符号化）、data[1] は地面の
色の絵（どちらも assets/geo/ の自作の起伏）。import svb で地形・真上のカメラ・太陽・追従の点が使える
（svb は blender() のドライバが用意する）。座標は 1 = 1km、x は東・y は北・z は上。
ドライバが build の後で寸法・fps・コマ数・samples・seed・色の設定を上書きする。
\"\"\"
import math

from mathutils import Vector

import svb


def _orbit(dist, elevation, azimuth):
    \"\"\"原点を見下ろす点（elevation は仰角の度、azimuth は北から時計回りの度）\"\"\"
    el, az = math.radians(elevation), math.radians(azimuth)
    return Vector((math.sin(az) * math.cos(el), math.cos(az) * math.cos(el), math.sin(el))) * dist


def _sky(scene, color):
    world = scene.world
    tree = getattr(world, "node_tree", None) if world is not None else None
    node = tree.nodes.get("Background") if tree is not None else None
    if node is not None:
        node.inputs["Color"].default_value = color
        node.inputs["Strength"].default_value = 0.5
    elif world is not None:
        world.color = color[:3]


def build(scene, args, data):
    center = tuple(args["center"])
    view = (center, args["width_km"])
    svb.use_view(view, z_scale=args["z_scale"])          # 基準の視点（geomap と同じ書き方）
    svb.terrain(data[0], (center, args["dem_km"]), image=data[1])
    svb.sun(azimuth=300, elevation=35, strength=3.0)
    _sky(scene, (0.55, 0.68, 0.85, 1.0))

    # 1コマ目は真上から（geomap(view) の最初のコマと同じ画）。そこから南へ倒しつつ東へ回り込む
    cam = svb.camera_top(view, frame=1)
    dist = cam.location.z
    lat, lon = args["summit"]
    peak = Vector(svb.xyz(lat, lon, 0.0))
    last = scene.frame_end
    prev = cam.rotation_euler.copy()
    for k in range(1, 9):
        t = k / 8
        e = t * t * (3 - 2 * t)
        frame = 1 + round(t * (last - 1))
        if frame <= 1:
            continue
        target = peak * e                                 # 見る所: 視点の中心 → 山頂の麓
        cam.location = target + _orbit(dist * (1 - 0.25 * e), 90 - 50 * e, 180 + 60 * e)
        rot = (target - cam.location).to_track_quat("-Z", "Y").to_euler("XYZ", prev)
        cam.rotation_euler = rot
        prev = rot.copy()
        cam.keyframe_insert("location", frame=frame)
        cam.keyframe_insert("rotation_euler", frame=frame)

    # 追従の点（track.json に出力の px と見えるか（vis）が入る）
    svb.track("summit", (lat, lon, svb.terrain_height(lat, lon) + 50), occlude=True)
    svb.track("center", center)
"""

_REGION3D_LAYER_PY = """from scriptvedit import *
# Blender で描く立体の地形（自作の起伏の上を、真上から斜めへカメラが回り込む）。
#
# 描くには Blender（5.x）の実行ファイルが要る: 環境変数 SCRIPTVEDIT_BLENDER にパスを書くか、
# blender を PATH に入れる。無ければ実レンダは RuntimeError（dry_run は Blender なしで通る）。
# 描いた動画と点の画面座標（track.json）は __cache__/artifacts/blender/ に残り、script・素材・
# args・尺・寸法・fps・samples・seed・alpha・Blender の版（X.Y）を変えない限り描き直さない
# （修正版 X.Y.Z の違いでは描き直さない）。中断しても次回は描き終えたコマから続ける。
# samples を下げると速く・粗くなる（1280x720・16 samples で 1 コマ数秒）。

shot = blender(here("../blender/region.py"), duration=4,
               args={"center": [@CENTER_LAT@, @CENTER_LON@], "width_km": @WIDTH_KM@,
                     "dem_km": @DEM_KM@, "z_scale": 3.0,
                     "summit": [@SUMMIT_LAT@, @SUMMIT_LON@]},
               data=[asset("geo/dem.png"), asset("geo/ground.png")],
               samples=16)
"""

_REGION3D_README = """
## region3d（Blender の立体の地形）

- `blender/region.py` … Blender の中で動く script（`build(scene, args, data)`。`import svb`）。
- `layers/shot.py` … `blender(...)` で描いた動画を置くレイヤー。
- `assets/geo/dem.png` … 自作の起伏の標高 PNG（国土地理院の符号化。0.01 m 単位）。
  `assets/geo/ground.png` … 同じ範囲の地面の色の絵。

描くには Blender（5.x）が要る（環境変数 `SCRIPTVEDIT_BLENDER` か PATH の `blender`）。
`p.render(out, dry_run=True)` は Blender なしで通る。
"""

# 自作の起伏: (東 km, 北 km, 高さ m, 広がり km) のガウスの山の和（＋なだらかなうねり）
_REGION3D_HILLS = ((3.0, 4.0, 1500.0, 2.4), (-7.0, -3.0, 900.0, 3.0), (9.0, -6.0, 750.0, 2.5),
                   (-4.0, 8.0, 650.0, 3.5), (-11.0, 6.0, 500.0, 2.5), (6.0, 10.0, 550.0, 3.0),
                   (12.0, 3.0, 450.0, 2.0), (-2.0, -10.0, 600.0, 3.5))
_REGION3D_CENTER = (35.0, 138.0)
_REGION3D_WIDTH_KM = 30
_REGION3D_DEM_KM = 90
_REGION3D_DEM_PX = 300
_REGION3D_GROUND_PX = 900


def _png_rgb(path, width, height, rows):
    """8bit RGB の PNG を書く（標準ライブラリだけ。rows は行ごとの bytes）。"""
    import struct
    import zlib

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    raw = b"".join(b"\0" + row for row in rows)
    data = (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def _region3d_grid(n, res):
    """n×n の画素の中心の標高 m（行は北から。山は x・y に分けた指数の積、うねりも分けて足す）"""
    import math as _math
    xs = [(j + 0.5 - n / 2) * res for j in range(n)]
    ys = [(n / 2 - i - 0.5) * res for i in range(n)]
    gx = [[h * _math.exp(-(x - cx) ** 2 / (2 * s * s)) for x in xs] for cx, _cy, h, s in _REGION3D_HILLS]
    gy = [[_math.exp(-(y - cy) ** 2 / (2 * s * s)) for y in ys] for _cx, cy, _h, s in _REGION3D_HILLS]
    # うねり 30·(sin(0.45x+0.3)·cos(0.35y) + 0.5·sin(0.8x−0.6y)) + 45（0 未満は 0）
    sa = [_math.sin(0.45 * x + 0.3) for x in xs]
    s8, c8 = [_math.sin(0.8 * x) for x in xs], [_math.cos(0.8 * x) for x in xs]
    rows = []
    for i, y in enumerate(ys):
        cb, c6, s6 = _math.cos(0.35 * y), _math.cos(0.6 * y), _math.sin(0.6 * y)
        wy = [g[i] for g in gy]
        row = []
        for j in range(n):
            hill = 0.0
            for k, w in enumerate(wy):
                hill += gx[k][j] * w
            rolling = 30.0 * (sa[j] * cb + 0.5 * (s8[j] * c6 - c8[j] * s6)) + 45.0
            row.append(hill + max(0.0, rolling))
        rows.append(row)
    return rows


def _region3d_noise(n, res, cell, seed):
    """n×n の画素の値のノイズ（-1〜1。格子 cell km の整数のハッシュを双一次で補間。決定的）"""
    import math as _math

    def h(a, b):
        v = (a * 374761393 + b * 668265263 + seed * 2246822519) & 0xFFFFFFFF
        v = ((v ^ (v >> 13)) * 1274126177) & 0xFFFFFFFF
        return ((v ^ (v >> 16)) & 0xFFFF) / 32767.5 - 1.0

    def axis(values):
        out = []
        for v in values:
            f = v / cell
            k = _math.floor(f)
            t = f - k
            out.append((k, t * t * (3 - 2 * t)))
        return out

    ax = axis([(j + 0.5 - n / 2) * res for j in range(n)])
    ay = axis([(n / 2 - i - 0.5) * res for i in range(n)])
    lattice = {}

    def lat(a, b):
        key = (a, b)
        if key not in lattice:
            lattice[key] = h(a, b)
        return lattice[key]

    rows = []
    for iy, ty in ay:
        row = []
        for ix, tx in ax:
            top = lat(ix, iy) * (1 - tx) + lat(ix + 1, iy) * tx
            bot = lat(ix, iy + 1) * (1 - tx) + lat(ix + 1, iy + 1) * tx
            row.append(top * (1 - ty) + bot * ty)
        rows.append(row)
    return rows


def _region3d_assets(root):
    """自作の起伏の標高 PNG と地面の色の絵を assets/geo/ に書く（決定的。標準ライブラリだけ）。

    どちらも ((中心), 幅km) の同じ範囲を覆い、行は Web メルカトルで等間隔・列は経度で等間隔
    （svb.terrain の約束）。中心の緯度で縮尺を合わせたメルカトルでは、この格子は km で等間隔になる。
    標高は _REGION3D_DEM_PX、色は細かい模様を入れるため _REGION3D_GROUND_PX の画素。
    """
    n = _REGION3D_DEM_PX
    rows = []
    for line in _region3d_grid(n, _REGION3D_DEM_KM / n):
        row = bytearray()
        for e in line:
            v = int(round(e * 100.0))
            row += bytes(((v >> 16) & 255, (v >> 8) & 255, v & 255))
        rows.append(bytes(row))
    _png_rgb(os.path.join(root, "assets", "geo", "dem.png"), n, n, rows)

    g = _REGION3D_GROUND_PX
    res = _REGION3D_DEM_KM / g
    elev = _region3d_grid(g, res)
    coarse = _region3d_noise(g, res, 0.9, 1)
    fine = _region3d_noise(g, res, 0.3, 2)
    stops = ((0.0, (78, 118, 62)), (300.0, (106, 136, 76)), (700.0, (136, 128, 86)),
             (1100.0, (116, 98, 80)), (1380.0, (150, 140, 130)), (1500.0, (238, 238, 238)))
    lut = []                     # 標高 1 m ごとの色（段の間は線形）
    for m in range(int(stops[-1][0]) + 1):
        for (h0, c0), (h1, c1) in zip(stops, stops[1:]):
            if m <= h1:
                t = (m - h0) / (h1 - h0)
                lut.append(tuple(a + (b - a) * t for a, b in zip(c0, c1)))
                break
    top = len(lut) - 1
    k = 1.5 * 0.7071 / (2000 * res)
    rows = []
    for i in range(g):
        up, here_, down = elev[max(i - 1, 0)], elev[i], elev[min(i + 1, g - 1)]
        cn, fn_ = coarse[i], fine[i]
        row = bytearray()
        for j in range(g):
            r, gg, b = lut[min(top, max(0, int(here_[j])))]
            # 斜面の陰影（北西からの光）と、畑・林のような細かいまだら
            shade = 1.0 + k * (here_[max(j - 1, 0)] - here_[min(j + 1, g - 1)] + up[j] - down[j])
            shade *= 1.0 + 0.10 * cn[j] + 0.06 * fn_[j]
            shade = 0.6 if shade < 0.6 else (1.25 if shade > 1.25 else shade)
            row += bytes((min(255, int(r * shade + 0.5)), min(255, int(gg * shade + 0.5)),
                          min(255, int(b * shade + 0.5))))
        rows.append(bytes(row))
    _png_rgb(os.path.join(root, "assets", "geo", "ground.png"), g, g, rows)


def _region3d_layer():
    import math as _math
    lat0, lon0 = _REGION3D_CENTER
    peak = max(_REGION3D_HILLS, key=lambda hill: hill[2])
    c = 6371.0 * _math.cos(_math.radians(lat0))
    m0 = _math.log(_math.tan(_math.pi / 4 + _math.radians(lat0) / 2))
    lat = _math.degrees(_math.atan(_math.sinh(m0 + peak[1] / c)))
    lon = lon0 + _math.degrees(peak[0] / c)
    return (_REGION3D_LAYER_PY.replace("@CENTER_LAT@", repr(lat0))
            .replace("@CENTER_LON@", repr(lon0))
            .replace("@WIDTH_KM@", str(_REGION3D_WIDTH_KM))
            .replace("@DEM_KM@", str(_REGION3D_DEM_KM))
            .replace("@SUMMIT_LAT@", f"{lat:.6f}").replace("@SUMMIT_LON@", f"{lon:.6f}"))


# 雛形の文字サイズ・縁取りを決めた基準解像度（この比率で実解像度へ合わせる）
_BASE_WIDTH, _BASE_HEIGHT = 1280, 720


def _text_metrics(width, height, texts=None):
    """雛形の文字サイズ・縁取り太さを出力解像度に合わせて決める。

    雛形は「生成直後に `p.audit()` の warning がゼロ」を満たす必要があるが、
    audit の2つのルールは**別々の軸**を見るので、単純な1つの比率では両立しない:

    - `text-too-small` … 下限は **高さ基準**（`_TEXT_MIN_PX_1080 * height/1080`）
    - `text-overflow`  … 上限は **幅基準**（推定描画幅が safe area を超えないこと）

    短辺比率だけで縮めていた頃は、16:9 より縦長（ショート/リール/正方形）で
    「下限は伸びるのに文字は縮む」ので必ず衝突した
    （実測: `--width 1080 --height 1920` の雛形が text-too-small で warning）。

    そこで基準比率で出した値を **audit の下限へ引き上げ、上限へ引き下げる**。
    上限の計算には audit 自身の推定器を使うので、閾値が変わっても勝手に追従する。
    下限が上限を上回る（文字列が長すぎて読めるサイズでは収まらない）ときは
    **上限を優先**する — はみ出して読めないより小さい方がまだ読める。
    """
    import math as _math

    from scriptvedit.audit import (
        _OVERFLOW_TOLERANCE, _SAFE_AREA_RATIO, _TEXT_MIN_PX_1080,
        _estimated_text_width)

    scale = min(width / float(_BASE_WIDTH), height / float(_BASE_HEIGHT))
    # audit の判定は `size < min_px` / `est > safe_w` の厳密比較なので、
    # 下限は切り上げ・上限は切り捨てにしないと 1px 差で warning になる。
    lo_bound = _math.ceil(_TEXT_MIN_PX_1080 * (height / 1080.0))
    safe_w = width * _SAFE_AREA_RATIO * _OVERFLOW_TOLERANCE
    texts = texts or {}

    def px(base, lo, key=None):
        low = max(lo, lo_bound)
        high = None
        content = texts.get(key)
        if content:
            # size=100 での推定幅から、safe area に収まる最大 size を逆算する
            est100 = _estimated_text_width(content, 100.0)
            if est100 > 0:
                high = int(safe_w / est100 * 100.0)
        size = max(low, int(round(base * scale)))
        if high is not None:
            # 下限が上限を上回る（文字列が長すぎる）ときは上限を優先する
            size = min(size, high)
        # lo は「潰れて読めない/ffmpeg が受け付けない」を避けるための絶対下限
        return max(lo, size)

    return {
        "title_size": px(72, 12, "title"), "sub_size": px(32, 8, "sub"),
        "eq_size": px(56, 10, "eq"), "cap_size": px(36, 8, "cap"),
        "big_border": max(1, int(round(3 * scale))),
        "small_border": max(1, int(round(2 * scale))),
    }


def _write(path, content, backups=None):
    """雛形ファイルを書き出す。既存ファイルは .bak へ退避してから上書きする。

    force=True での再生成時にユーザーの編集済みファイルを黙って消さないための保護。
    内容が同一なら何もしない。退避したパスは backups リストへ追記する。
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8", newline="") as f:
                old = f.read()
        except (OSError, UnicodeDecodeError):
            old = None
        if old is not None and old.replace("\r\n", "\n") == content:
            return  # 同一内容 → 触らない（.bak も作らない）
        bak = path + ".bak"
        os.replace(path, bak)  # 既存を退避（前回の .bak は上書き）
        if backups is not None:
            backups.append(bak)
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(content)


def new_project(path, *, template="minimal", force=False, width=1280, height=720,
                fps=30, quiet=False):
    """動画プロジェクトの雛形を生成し、生成したディレクトリの絶対パスを返す。

    path: 生成先ディレクトリ（既存で空でなければエラー。force=True で許可）
    template: "minimal" / "explainer"（数式・字幕・BGM 入り）/ "region3d"（Blender の立体の地形。
      自作の起伏の標高 PNG と地面の絵を assets/geo/ に書く。描くには Blender が要る）
    """
    if template not in TEMPLATES:
        raise ValueError(
            f"scriptvedit new: 未知のテンプレート {template!r}"
            f"（使えるのは {', '.join(TEMPLATES)}）")
    # width/height/fps: 正の整数（0や負で生成した main.py はレンダ時に FFmpeg が失敗する）
    for key, v in (("width", width), ("height", height), ("fps", fps)):
        if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
            raise ValueError(
                f"scriptvedit new: --{key} は正の整数で指定してください: {v!r}")
    root = os.path.abspath(path)
    if os.path.exists(root) and not os.path.isdir(root):
        raise ValueError(f"scriptvedit new: ディレクトリではありません: {root}")
    if os.path.isdir(root) and os.listdir(root) and not force:
        raise ValueError(
            f"scriptvedit new: 生成先が空ではありません: {root}\n"
            "上書き事故を防ぐため中断しました。--force で強制生成できます。")
    name = os.path.basename(root.rstrip("\\/")) or "project"

    # 実際に雛形へ埋め込む文字列を渡す（幅の上限は文字列長で決まるため）。
    # 文言を変えたらここも合わせること。
    metrics = _text_metrics(width, height, texts={
        "title": name,
        "sub": ("3分でわかる解説" if template == "explainer"
                else "scriptvedit で作った動画"),
        "cap": "包除原理: 重なりを引く",
    })

    if template == "explainer":
        layer_files = {
            "intro.py": _EXPLAINER_INTRO_PY.format(name=name, **metrics),
            "body.py": _EXPLAINER_BODY_PY.format(**metrics),
            "bgm.py": _EXPLAINER_BGM_PY,
        }
        layers_src = (
            '    p.layer(os.path.join("layers", "intro.py"), priority=1)\n'
            '    p.layer(os.path.join("layers", "body.py"), priority=2)\n'
            '    p.layer(os.path.join("layers", "bgm.py"), priority=0)  # 数字が小さいほど奥\n'
            "\n")
        bg = "#0d1b2a"
    elif template == "region3d":
        layer_files = {"shot.py": _region3d_layer()}
        layers_src = (
            '    p.layer(os.path.join("layers", "shot.py"), priority=1)  # 数字が小さいほど奥\n'
            "\n")
        bg = "black"
    else:
        layer_files = {"intro.py": _INTRO_PY.format(name=name, **metrics)}
        layers_src = (
            '    p.layer(os.path.join("layers", "intro.py"), priority=1)  # 数字が小さいほど奥\n'
            "\n")
        bg = "black"

    backups = []
    _write(os.path.join(root, "main.py"),
           _MAIN_PY.format(name=name, width=width, height=height, fps=fps,
                           bg=bg, layers=layers_src), backups)
    for fname, src in layer_files.items():
        _write(os.path.join(root, "layers", fname), src, backups)
    readme = _README.format(name=name)
    if template == "region3d":
        readme += _REGION3D_README
        _write(os.path.join(root, "blender", "region.py"), _REGION3D_SCRIPT_PY, backups)
        _region3d_assets(root)
    _write(os.path.join(root, "README.md"), readme, backups)
    _write(os.path.join(root, ".gitignore"), _GITIGNORE, backups)
    _write(os.path.join(root, "plugins", "README.md"), _PLUGINS_README, backups)
    for d in (os.path.join("assets", "images"), os.path.join("assets", "audio"),
              "output"):
        full = os.path.join(root, d)
        os.makedirs(full, exist_ok=True)
        gk = os.path.join(full, ".gitkeep")
        if not os.path.exists(gk):
            with open(gk, "w", encoding="utf-8") as f:
                f.write("")

    if backups and not quiet:
        print("既存ファイルを .bak に退避してから上書きしました:")
        for bak in backups:
            print(f"  {bak}")
    if not quiet:
        print(f"プロジェクトを作成しました: {root} (template={template})")
        print("次にやること:")
        print(f"  cd {root}")
        print("  python main.py                      # output/ にレンダ")
        print("  python -m scriptvedit watch main.py # 変更を監視して自動再レンダ")
        if template == "explainer":
            print('  ※ formula() には playwright が必要: '
                  'pip install "scriptvedit[web]" && playwright install chromium')
            print("  ※ assets/audio/bgm.mp3 を置くと BGM が乗ります")
        if template == "region3d":
            print("  ※ blender() には Blender が必要: 環境変数 SCRIPTVEDIT_BLENDER に実行ファイルの"
                  "パスを書くか、blender を PATH に入れてください")
    return root
