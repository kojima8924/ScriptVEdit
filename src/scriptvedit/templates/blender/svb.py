# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ScriptVEdit contributors
#
# この Blender 内部モジュールに限り GNU GPL version 3 またはそれ以降で配布する。
# 無保証。ライセンス全文: data/licenses/GPL-3.0.txt
# ホスト側 blender.py と既存 ScriptVEdit コアは MIT のまま（純粋な計算の svb_geo.py も MIT）。
"""blender() の script から使う道具（Blender の中だけで import する。bpy を使う）。

    import svb

    def build(scene, args, data):
        svb.use_view(args["view"])                      # 基準の視点（geo の関数の前に必須）
        svb.terrain(data[0], args["view"], image=data[1])
        svb.camera_top(args["view"], frame=1)
        svb.sun()
        svb.track("peak", (35.36, 138.73))

単位は 1 = 1km。x は東、y は北、z は上。座標は「基準の視点の中心で縮尺を合わせた Web メルカトル」
（式は svb_geo.py の docstring）。z = 標高 m ÷ 1000 × z_scale。

追従の点（track）はドライバがコマごとに出力の px へ写し、track.json に書く。

発光する面（Emission の材質）は、材質の emission_sampling が既定（AUTO。面を光源として標本を取る）の
ままだと、同じ機械・同じ設定でもプロセスごとに画素が最大で百階調を超えて揺れる（5.3.1・CPU の Cycles の
実測 18〜136 階調。-t 1 なら一致する）。中断から再開したコマと通しのコマを画素まで揃えたいときは、発光の材質の
mat.cycles.emission_sampling = "NONE" にする（周りを照らす光は無くなり、面そのものは光って写る）。
"""
import math
import os

import bpy

import svb_geo

_FN_TERRAIN = "svb.terrain"
_DEFAULT_GROUND = (0.32, 0.40, 0.28, 1.0)   # image の無い地形の灰緑
_VERTEX_LIMIT = 1_000_000
_CAMERA_NAME = "svb_camera_top"
_SENSOR_WIDTH = 36.0                          # camera_top のセンサー幅（mm。Blender の既定）
_LENS_MIN = 1.0                               # Blender の Camera.lens の下限（mm）

_state = {"geo": None, "size": None, "terrain": None, "tracks": {}}


def _begin(size):
    """ドライバが build の前に呼ぶ（出力の寸法を控え、前の状態を消す）"""
    _state["geo"] = None
    _state["size"] = (int(size[0]), int(size[1]))
    _state["terrain"] = None
    _state["tracks"] = {}


def _tracks():
    """ドライバが読む: 名前 → ((x, y, z), occlude)（呼んだ順）"""
    return dict(_state["tracks"])


def _size():
    if _state["size"] is not None:
        return _state["size"]
    r = bpy.context.scene.render
    return (r.resolution_x, r.resolution_y)


def _geo(fn):
    g = _state["geo"]
    if g is None:
        raise RuntimeError(f"{fn}: 先に svb.use_view(view) で基準の視点を決めてください"
                           f"（座標は基準の視点の中心で縮尺を合わせたメルカトル）")
    return g


def use_view(view, *, z_scale=1.0):
    """基準の視点を決める（geo の関数の前に必須）。

    view は geomap と同じ (南, 西, 北, 東) か ((緯度, 経度), 幅km)。中心・幅は geomap と同じ式
    （(南, 西, 北, 東) は出力の縦横比で4隅がちょうど収まる幅）。幅 1500km を超える視点は ValueError
    （geomap が正射を混ぜ始める幅）。z_scale は標高の倍率（1 で実際の高さ）。
    """
    W, H = _size()
    _state["geo"] = svb_geo.Geo(view, W, H, z_scale=z_scale)
    return _state["geo"]


def xyz(lat, lon, elev_m=0.0):
    """(緯度, 経度, 標高 m) → Blender の座標 (x, y, z)"""
    return _geo("svb.xyz").xyz(lat, lon, elev_m)


# --- 地形 ---

def _read_pixels(np, img):
    """画像の画素 (h, w, 4) の float32（行は北が 0 に並べ直す）"""
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape(h, w, 4)[::-1]


def _load_image(path, fn, non_color):
    p = os.path.abspath(str(path))
    if not os.path.isfile(p):
        raise FileNotFoundError(f"{fn}: 画像がありません: {p}")
    img = bpy.data.images.load(p, check_existing=False)
    if non_color:
        img.colorspace_settings.name = "Non-Color"
        img.alpha_mode = "CHANNEL_PACKED"
    return img


class _Terrain:
    """間引いた格子の標高（m）と範囲。terrain_height が双一次で引く"""

    def __init__(self, extent, wi, hi, cols, rows, elev):
        self.extent = extent
        self.wi, self.hi = wi, hi
        self.cols, self.rows = cols, rows      # 間引いた格子の画素の添字（列・行）
        self.elev = elev                       # (len(rows), len(cols)) の m（欠けは 0）

    def height(self, lat, lon):
        lw, le, mn, ms = self.extent
        lc = (lw + le) / 2.0
        lon = lc + svb_geo.wrap(lon - lc)
        fx = (lon - lw) / (le - lw) * self.wi - 0.5
        fy = (mn - svb_geo.merc(lat)) / (mn - ms) * self.hi - 0.5
        return _bilinear(self.cols, self.rows, self.elev, fx, fy)


def _axis_pos(idx, f):
    """間引いた添字の列 idx の上で、画素の位置 f の左の添字と重み"""
    if f <= idx[0]:
        return 0, 0.0
    if f >= idx[-1]:
        return len(idx) - 2, 1.0
    lo, hi = 0, len(idx) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if idx[mid] <= f:
            lo = mid
        else:
            hi = mid
    return lo, (f - idx[lo]) / (idx[lo + 1] - idx[lo])


def _bilinear(cols, rows, elev, fx, fy):
    if len(cols) == 1 and len(rows) == 1:
        return float(elev[0][0])
    cj, tx = _axis_pos(cols, fx) if len(cols) > 1 else (0, 0.0)
    ri, ty = _axis_pos(rows, fy) if len(rows) > 1 else (0, 0.0)
    cj1 = min(cj + 1, len(cols) - 1)
    ri1 = min(ri + 1, len(rows) - 1)
    a = elev[ri][cj] * (1 - tx) + elev[ri][cj1] * tx
    b = elev[ri1][cj] * (1 - tx) + elev[ri1][cj1] * tx
    return float(a * (1 - ty) + b * ty)


def terrain(dem, view, image=None, *, image_view=None, step=None, name="terrain"):
    """国土地理院の標高 PNG（v = R·65536 + G·256 + B。0.01 m 単位。2^23 は欠けで 0 m）の地形の面。

    dem の行は Web メルカトルで等間隔（タイルと同じ。北が 0 行）、列は経度で等間隔で、view の範囲を覆う。
    画素の中心に頂点を置いた格子の面（step で間引く。既定は頂点がおよそ 100 万以下になる最小の整数。
    範囲の端の画素はいつも入れる）。image は同じ形の絵で image_view（既定は view）の範囲を覆う
    （UV はメルカトルで線形）。DEM は Non-Color で読んでから復号する（色の変換で値が変わらないように）。
    材質は image があれば Principled BSDF の Base Color、無ければ灰緑の単色。戻り値は Blender の Object。
    """
    try:
        import numpy as np
    except ImportError as exc:  # 配布版の Linux の Blender は OS の Python を使い、numpy が入っていないことがある
        raise RuntimeError(f"{_FN_TERRAIN}: Blender の Python に numpy がありません（公式の Blender は同梱。"
                           "OS のパッケージの Blender なら python3-numpy などを入れてください）") from exc
    geo = _geo(_FN_TERRAIN)
    img = _load_image(dem, _FN_TERRAIN, True)
    wi, hi = img.size
    if wi < 1 or hi < 1:
        raise ValueError(f"{_FN_TERRAIN}: DEM の画像が空です: {dem}")
    px = _read_pixels(np, img)
    bpy.data.images.remove(img)
    rgb = np.rint(px[:, :, :3] * 255.0).astype(np.int64)
    v = (rgb[:, :, 0] << 16) | (rgb[:, :, 1] << 8) | rgb[:, :, 2]
    nodata = v == svb_geo.GSI_NODATA
    v = np.where(v > svb_geo.GSI_NODATA, v - (1 << 24), v)
    elev_full = np.where(nodata, 0, v).astype(np.float64) * 0.01

    if step is None:
        step = svb_geo.default_step(wi, hi, _VERTEX_LIMIT)
    elif isinstance(step, bool) or not isinstance(step, int) or step < 1:
        raise ValueError(f"{_FN_TERRAIN}: step は 1 以上の整数で指定してください: {step!r}")
    cols = svb_geo.grid_indices(wi, step)
    rows = svb_geo.grid_indices(hi, step)
    ext = svb_geo.raster_extent(_FN_TERRAIN, view, wi, hi)
    elev = elev_full[np.ix_(rows, cols)]

    lon = np.array([svb_geo.pixel_center_lon(ext, wi, j) for j in cols])
    m = np.array([svb_geo.pixel_center_m(ext, hi, i) for i in rows])
    dl = (lon - geo.lon0 + 180.0) % 360.0 - 180.0
    xs = geo.c * np.radians(dl)
    ys = geo.c * (m - geo.m0)        # 行の M は ±85° の内（範囲の検証済み）
    nx, ny = len(cols), len(rows)
    co = np.empty((ny, nx, 3), dtype=np.float32)
    co[:, :, 0] = xs[None, :]
    co[:, :, 1] = ys[:, None]
    co[:, :, 2] = elev / 1000.0 * geo.z_scale

    # 面（四角形。行の i と i+1、列の j と j+1）
    vid = np.arange(nx * ny, dtype=np.int32).reshape(ny, nx)
    a = vid[:-1, :-1]
    b = vid[1:, :-1]
    c = vid[1:, 1:]
    d = vid[:-1, 1:]
    quads = np.stack([a, b, c, d], axis=-1).reshape(-1, 4)   # 上から見て反時計回り（法線が上）
    nf = quads.shape[0]

    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(nx * ny)
    mesh.loops.add(nf * 4)
    mesh.polygons.add(nf)
    mesh.vertices.foreach_set("co", co.reshape(-1))
    mesh.polygons.foreach_set("loop_start", np.arange(0, nf * 4, 4, dtype=np.int32))
    mesh.polygons.foreach_set("vertices", quads.reshape(-1).astype(np.int32))
    mesh.update(calc_edges=True)
    mesh.polygons.foreach_set("use_smooth", np.ones(nf, dtype=bool))

    mat, bsdf = _principled(name)
    if image is not None:
        iv = view if image_view is None else image_view
        tex_img = _load_image(image, _FN_TERRAIN, False)
        tw, th = tex_img.size
        iext = svb_geo.raster_extent(_FN_TERRAIN, iv, tw, th)
        u_v = (lon - iext[0] + 180.0) % 360.0 - 180.0 + iext[0]
        u = (u_v - iext[0]) / (iext[1] - iext[0])
        vv = (m - iext[3]) / (iext[2] - iext[3])
        uv = np.empty((ny, nx, 2), dtype=np.float32)
        uv[:, :, 0] = u[None, :]
        uv[:, :, 1] = vv[:, None]
        uv = uv.reshape(-1, 2)
        layer = mesh.uv_layers.new(name="UVMap")
        layer.data.foreach_set("uv", uv[quads.reshape(-1)].reshape(-1))
        tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
        tex.image = tex_img
        tex.extension = "EXTEND"
        mat.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    else:
        bsdf.inputs["Base Color"].default_value = _DEFAULT_GROUND
    _set_input(bsdf, "Roughness", 0.9)
    mesh.materials.append(mat)

    ob = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(ob)
    _state["terrain"] = _Terrain(ext, wi, hi, cols, rows, elev)
    return ob


def _principled(name):
    """Principled BSDF を出力へつないだ材質（版で既定のノードの有無が違うので、無ければ作る）"""
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:
        mat.use_nodes = True
    nodes = mat.node_tree.nodes
    bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
    out = next((n for n in nodes if n.type == "OUTPUT_MATERIAL"), None)
    if bsdf is None:
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    if out is None:
        out = nodes.new("ShaderNodeOutputMaterial")
    if not out.inputs["Surface"].is_linked:
        mat.node_tree.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat, bsdf


def _set_input(node, key, value):
    if key in node.inputs:
        node.inputs[key].default_value = value


def terrain_height(lat, lon):
    """最後の terrain() の面の標高 m（間引いた格子の双一次。範囲の外は端の値。terrain が無ければ 0）"""
    t = _state["terrain"]
    if t is None:
        return 0.0
    return t.height(float(lat), float(lon))


# --- カメラ・光 ---

def camera_top(view, frame=1, *, height_km=None):
    """真下を向く透視のカメラ（sensor_fit HORIZONTAL）。frame に位置・向き・lens のキーを打つ。

    高さ H（既定 地面の見える幅 × 2）、地面（z = 0）での見える幅が view の幅（km。中心の緯度での幅を
    基準の視点の単位に直した値）にちょうどなる lens（センサー幅 36mm。lens が Blender の下限 1mm を
    下回る低いカメラは lens を 1mm にしてセンサー幅を広げる）。clip_start = H/1000、clip_end = H×4 以上。
    z = 0 の点は geomap(view) の figure.xy と同じ画素に来る（透視でも z = 0 の面の写像は相似なので厳密）。
    高い所（z > 0）は画面の中心から外へずれる（カメラに近いほど大きく写る）。
    同じカメラに別の frame で呼ぶとキーが増え、カメラが動く（キーの間は Blender の既定の補間）。
    """
    fn = "svb.camera_top"
    geo = _geo(fn)
    if isinstance(frame, bool) or not isinstance(frame, int):
        raise ValueError(f"{fn}: frame は整数で指定してください: {frame!r}")
    cx, cy, width = geo.view_box(view, fn)
    if height_km is None:
        H = width * 2.0
    else:
        H = svb_geo._num(fn, "height_km", height_km, None, None)
        if H <= 0:
            raise ValueError(f"{fn}: height_km は 0 より大きくしてください: {height_km!r}")
    ob = bpy.data.objects.get(_CAMERA_NAME)
    if ob is None or ob.type != "CAMERA":
        cam = bpy.data.cameras.new(_CAMERA_NAME)
        ob = bpy.data.objects.new(_CAMERA_NAME, cam)
        bpy.context.scene.collection.objects.link(ob)
        cam.clip_start = H / 1000.0
        cam.clip_end = H * 4.0
    cam = ob.data
    cam.type = "PERSP"
    cam.sensor_fit = "HORIZONTAL"
    cam.shift_x = cam.shift_y = 0.0
    cam.clip_start = min(cam.clip_start, H / 1000.0)
    cam.clip_end = max(cam.clip_end, H * 4.0)
    # lens = H × センサー幅 ÷ 見える幅。Blender の lens の下限は 1mm（下回ると黙って切り詰める）なので、
    # 1mm 未満になる低いカメラは lens を 1mm に止めてセンサー幅を広げる（見える幅は同じ）
    lens = H * _SENSOR_WIDTH / width
    sensor = _SENSOR_WIDTH
    if lens < _LENS_MIN:
        lens = _LENS_MIN
        sensor = width * _LENS_MIN / H
    cam.sensor_width = sensor
    cam.lens = lens
    ob.location = (cx, cy, H)
    ob.rotation_mode = "XYZ"
    ob.rotation_euler = (0.0, 0.0, 0.0)
    ob.keyframe_insert("location", frame=frame)
    ob.keyframe_insert("rotation_euler", frame=frame)
    cam.keyframe_insert("lens", frame=frame)
    cam.keyframe_insert("sensor_width", frame=frame)
    bpy.context.scene.camera = ob
    return ob


def sun(azimuth=315, elevation=45, strength=3.0):
    """太陽の光。azimuth は北から時計回りの度（光が来る方位。既定 315 = 北西）、elevation は高度の度"""
    fn = "svb.sun"
    az = math.radians(svb_geo._num(fn, "azimuth", azimuth))
    el = math.radians(svb_geo._num(fn, "elevation", elevation, -90, 90))
    strength = svb_geo._num(fn, "strength", strength, 0.0, None)
    from mathutils import Vector
    to_sun = Vector((math.sin(az) * math.cos(el), math.cos(az) * math.cos(el), math.sin(el)))
    light = bpy.data.lights.new("svb_sun", type="SUN")
    light.energy = strength
    ob = bpy.data.objects.new("svb_sun", light)
    # 太陽の光は物体の -Z の向きへ進む
    ob.rotation_mode = "XYZ"
    ob.rotation_euler = (-to_sun).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(ob)
    return ob


# --- 追従の点 ---

def track(name, coord, occlude=False):
    """追従の点。ドライバがコマごとに出力の px（連続座標）と vis（見えるか）を track.json に書く。

    coord は (緯度, 経度, 標高 m) か (緯度, 経度)（後者は terrain があればその面の標高、無ければ 0 m）。
    vis はカメラの後ろ・枠の外で 0。occlude=True の点はさらに、カメラから点の中心までの間に物があれば 0
    （点に置いた印の物も遮るので、印を置く点では occlude を使わないか、印を点より下に置く）。
    遮る物は描画で写る物（hide_render でなく、visible_camera が真の物）で、形はモディファイアの描画の
    設定（show_render・render_levels）で評価する（ドライバがビューポートだけの設定を描画の値へ揃える）。
    ジオメトリノードの「ビューポートか」のようにビューポートと描画で形を変える仕掛けは揃わない。
    """
    fn = "svb.track"
    geo = _geo(fn)
    if not isinstance(name, str) or not name:
        raise ValueError(f"{fn}: name は空でない文字列で指定してください: {name!r}")
    if name in _state["tracks"]:
        raise ValueError(f"{fn}: 点の名前 {name!r} が重なっています")
    if not isinstance(coord, (tuple, list)) or len(coord) not in (2, 3):
        raise ValueError(f"{fn}: coord は (緯度, 経度) か (緯度, 経度, 標高 m) で指定してください: "
                         f"{coord!r}")
    lat, lon = svb_geo.coord(fn, "coord", coord[:2])
    if len(coord) == 3:
        elev = svb_geo._num(fn, "coord の標高", coord[2])
    else:
        elev = terrain_height(lat, lon)
    if not isinstance(occlude, bool):
        raise ValueError(f"{fn}: occlude は True / False で指定してください: {occlude!r}")
    _state["tracks"][name] = (geo.xyz(lat, lon, elev), occlude)
    return geo.xyz(lat, lon, elev)
