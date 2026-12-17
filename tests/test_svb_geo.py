# -*- coding: utf-8 -*-
"""svb_geo（blender() の script の道具 svb の純粋な計算。Blender なし）の回帰テスト（map M4）。

src/scriptvedit/templates/blender/svb_geo.py は Blender の中で svb.py が import する（scriptvedit 本体を
import しない）ので、ファイルの場所から読む。確かめること:
  (a) 視点の解釈: (南, 西, 北, 東) と ((緯度, 経度), 幅km) の中心と幅が fx_geomap と同じ（横長・縦長）
  (b) km の座標: 基準の視点の中心で縮尺を合わせたメルカトル。camera_top の箱で写した z = 0 の点が
      geomap の figure.xy と同じ px（基準の視点と撮る視点が違うときも）
  (c) DEM の符号化（国土地理院の標高 PNG）: 正・負・欠け、encode と decode の往復
  (d) ラスタの範囲・画素の中心・間引き
  (e) 幅 1500km を超える視点・誤った視点は ValueError
fx_geomap と比べる試験は figures の依存（numpy・Pillow）が無ければ skip する。
"""
import importlib.util
import math
from pathlib import Path

import pytest

_PATH = (Path(__file__).resolve().parent.parent / "src" / "scriptvedit" / "templates" / "blender"
         / "svb_geo.py")
_spec = importlib.util.spec_from_file_location("svb_geo", _PATH)
svb_geo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(svb_geo)

_VIEWS = [
    (35.0, 138.0, 35.4, 138.6),            # 横に長い範囲
    (34.0, 135.5, 36.5, 136.0),            # 縦に長い範囲
    (-10.0, 175.0, -5.0, -177.0),          # 日付変更線をまたぐ（西 > 東）
    ((35.2, 138.3), 55.0),
    ((-33.9, 151.2), 400.0),
    ((60.0, -150.0), 1500.0),              # 上限ちょうど
]
_SIZES = [(320, 180), (180, 320), (1920, 1080)]


def _geomap_view():
    """fx_geomap の視点の解釈と投影（figure.xy が使う関数）。figures の依存が無ければ skip"""
    pytest.importorskip("numpy", reason="numpy が無い環境")
    pytest.importorskip("PIL", reason="Pillow が無い環境")
    from scriptvedit.fx_geomap import _Proj, _resolve_view
    return _Proj, _resolve_view


# --- (a) 視点の解釈 -------------------------------------------------------------------

@pytest.mark.parametrize("view", _VIEWS)
@pytest.mark.parametrize("size", _SIZES)
def test_resolve_view_matches_geomap(view, size):
    _Proj, _resolve_view = _geomap_view()
    W, H = size
    (lat0, lon0), R = _resolve_view("t", view, W, H)
    c, km = svb_geo.resolve_view("t", view, W, H)
    assert c[0] == pytest.approx(lat0, abs=1e-12)
    assert c[1] == pytest.approx(lon0, abs=1e-12)
    assert km == pytest.approx(W / R * 6371.0, rel=1e-12)


def test_bbox_fits_by_aspect():
    """(南, 西, 北, 東) は出力の縦横比で4隅がちょうど収まる（横長は上下、縦長は左右がちょうど）"""
    view = (35.0, 138.0, 35.4, 138.6)
    for W, H in _SIZES:
        g = svb_geo.Geo(view, W, H)
        pts = [g.screen_xy(view, la, lo) for la in (35.0, 35.4) for lo in (138.0, 138.6)]
        xs, ys = zip(*pts)
        assert min(xs) >= -1e-6 and max(xs) <= W + 1e-6
        assert min(ys) >= -1e-6 and max(ys) <= H + 1e-6
        touch_y = min(ys) == pytest.approx(0, abs=1e-6) and max(ys) == pytest.approx(H, abs=1e-6)
        touch_x = min(xs) == pytest.approx(0, abs=1e-6) and max(xs) == pytest.approx(W, abs=1e-6)
        assert touch_x or touch_y


# --- (b) km の座標と画面 ----------------------------------------------------------------

def test_xy_is_scaled_mercator():
    g = svb_geo.Geo(((35.0, 135.0), 100.0), 320, 180)
    assert g.xy(35.0, 135.0) == (0.0, 0.0)
    # 中心の緯度では経度・緯度の小さな差が km に一致する
    c = 6371.0 * math.cos(math.radians(35.0))
    x, y = g.xy(35.0, 135.01)
    assert x == pytest.approx(c * math.radians(0.01), rel=1e-12)
    x, y = g.xy(35.001, 135.0)
    assert y == pytest.approx(6371.0 * math.radians(0.001), rel=1e-3)
    # 東は +x、北は +y、標高は km × z_scale
    assert g.xy(35.0, 135.5)[0] > 0 and g.xy(35.5, 135.0)[1] > 0
    g2 = svb_geo.Geo(((35.0, 135.0), 100.0), 320, 180, z_scale=2.0)
    assert g2.xyz(35.0, 135.0, 1500.0) == (0.0, 0.0, 3.0)
    # 逆
    la, lo = g.latlon(*g.xy(35.3, 135.4))
    assert (la, lo) == (pytest.approx(35.3, abs=1e-9), pytest.approx(135.4, abs=1e-9))


def test_xy_wraps_longitude():
    g = svb_geo.Geo(((0.0, 179.0), 300.0), 320, 180)
    xa, _ = g.xy(0.0, -179.0)
    xb, _ = g.xy(0.0, 181.0 - 360.0)
    assert xa == xb == pytest.approx(6371.0 * math.radians(2.0))


@pytest.mark.parametrize("base", [(35.0, 138.0, 35.4, 138.6), ((36.0, 137.5), 300.0)])
@pytest.mark.parametrize("view", [(35.0, 138.0, 35.4, 138.6), ((35.25, 138.35), 40.0),
                                  ((34.5, 139.0), 200.0)])
@pytest.mark.parametrize("size", [(320, 180), (180, 320)])
def test_camera_top_box_matches_figure_xy(base, view, size):
    """camera_top の箱（中心と地面の見える幅）で z = 0 の点を写すと geomap の figure.xy と同じ px"""
    _Proj, _resolve_view = _geomap_view()
    W, H = size
    g = svb_geo.Geo(base, W, H)
    cx, cy, width = g.view_box(view)
    c, R = _resolve_view("t", view, W, H)
    pr = _Proj(c, R, W, H)
    for lat, lon in ((35.05, 138.05), (35.35, 138.55), (35.2, 138.3), (34.0, 140.0)):
        x, y = g.xy(lat, lon)
        # 真下を向く透視のカメラ: z = 0 の面は相似に写る（幅 width が W px）
        px = W / 2 + (x - cx) * W / width
        py = H / 2 - (y - cy) * W / width
        gx, gy = pr.xy_vis(lat, lon)
        assert px == pytest.approx(gx, abs=1e-6)
        assert py == pytest.approx(gy, abs=1e-6)
        sx, sy = g.screen_xy(view, lat, lon)
        assert (sx, sy) == (pytest.approx(gx, abs=1e-9), pytest.approx(gy, abs=1e-9))


def test_figure_xy_of_built_geomap():
    """geomap(view).build() の figure.xy と screen_xy が一致する（Project の寸法で）"""
    pytest.importorskip("numpy", reason="numpy が無い環境")
    pytest.importorskip("cv2", reason="opencv-python（numpy と一緒に入る図の依存）が無い環境")
    pytest.importorskip("PIL", reason="Pillow が無い環境")
    import scriptvedit as sv
    from scriptvedit.context import activate, current_project
    from scriptvedit.fx_geomap import geomap
    old = current_project()
    try:
        p = sv.Project()
        p.configure(width=320, height=180, fps=30)
        p._dry_run = True
        view = (35.0, 138.0, 35.4, 138.6)
        o = geomap(view, basemap=False).build()
        g = svb_geo.Geo(view, 320, 180)
        (lat0, lon0), km = o.figure.view
        assert (lat0, lon0) == (pytest.approx(g.lat0, abs=1e-12), pytest.approx(g.lon0, abs=1e-12))
        assert km == pytest.approx(g.km, rel=1e-12)
        for c in ((35.05, 138.05), (35.2, 138.3), (35.39, 138.58)):
            gx, gy = o.figure.xy(c)
            sx, sy = g.screen_xy(view, *c)
            assert (sx, sy) == (pytest.approx(gx, abs=1e-9), pytest.approx(gy, abs=1e-9))
    finally:
        activate(old)


# --- (c) DEM の符号化 ------------------------------------------------------------------

def test_decode_gsi():
    assert svb_geo.decode_gsi(0, 0, 0) == 0.0
    assert svb_geo.decode_gsi(0, 0, 1) == pytest.approx(0.01)
    assert svb_geo.decode_gsi(0, 0x0e, 0xa6) == pytest.approx(37.5)        # 3750 × 0.01
    assert svb_geo.decode_gsi(0x7f, 0xff, 0xff) == pytest.approx((2 ** 23 - 1) * 0.01)
    assert svb_geo.decode_gsi(0x80, 0, 0) is None                            # 欠け
    assert svb_geo.decode_gsi(0xff, 0xff, 0xff) == pytest.approx(-0.01)
    assert svb_geo.decode_gsi(0xff, 0xfe, 0x0c) == pytest.approx(-5.0)       # 2^24 − 500
    assert svb_geo.decode_gsi(0x80, 0, 1) == pytest.approx(-(2 ** 23 - 1) * 0.01)


@pytest.mark.parametrize("m", [0.0, 0.01, 3776.24, -50.0, -0.01, 12.345, None])
def test_encode_decode_roundtrip(m):
    rgb = svb_geo.encode_gsi(m)
    assert all(0 <= v <= 255 for v in rgb)
    back = svb_geo.decode_gsi(*rgb)
    if m is None:
        assert back is None
    else:
        assert back == pytest.approx(round(m * 100) / 100, abs=1e-9)


def test_encode_out_of_range():
    with pytest.raises(ValueError):
        svb_geo.encode_gsi(2 ** 23 * 0.01)


# --- (d) ラスタの範囲・画素の中心・間引き -------------------------------------------------

def test_raster_extent_bbox_and_pixel_centers():
    ext = svb_geo.raster_extent("t", (35.0, 138.0, 35.4, 138.6), 120, 100)
    assert ext[:2] == (138.0, 138.6)
    assert ext[2] == pytest.approx(svb_geo.merc(35.4)) and ext[3] == pytest.approx(svb_geo.merc(35.0))
    assert svb_geo.pixel_center_lon(ext, 120, 0) == pytest.approx(138.0 + 0.6 / 240)
    assert svb_geo.pixel_center_lon(ext, 120, 119) == pytest.approx(138.6 - 0.6 / 240)
    # 行は北が 0 で、メルカトルで等間隔
    m0 = svb_geo.pixel_center_m(ext, 100, 0)
    m1 = svb_geo.pixel_center_m(ext, 100, 1)
    m99 = svb_geo.pixel_center_m(ext, 100, 99)
    assert m0 > m1 > m99
    assert m0 - m1 == pytest.approx((ext[2] - ext[3]) / 100)


def test_raster_extent_center_form():
    """((中心), 幅km) は幅km を絵の横幅にし、縦は絵の縦横比（メルカトルの正方形の画素）"""
    ext = svb_geo.raster_extent("t", ((35.0, 135.0), 100.0), 200, 100)
    lw, le, mn, ms = ext
    assert (lw + le) / 2 == pytest.approx(135.0)
    assert (mn + ms) / 2 == pytest.approx(svb_geo.merc(35.0))
    dlam = math.radians(le - lw)
    assert 6371.0 * math.cos(math.radians(35.0)) * dlam == pytest.approx(100.0)
    assert (mn - ms) == pytest.approx(dlam / 2)


def test_grid_indices_and_default_step():
    assert svb_geo.grid_indices(10, 1) == list(range(10))
    assert svb_geo.grid_indices(10, 3) == [0, 3, 6, 9]
    assert svb_geo.grid_indices(10, 4) == [0, 4, 8, 9]
    assert svb_geo.grid_indices(1, 5) == [0]
    assert svb_geo.default_step(1000, 1000) == 1
    assert svb_geo.default_step(1001, 1000) == 2
    s = svb_geo.default_step(4000, 3000)
    n = len(svb_geo.grid_indices(4000, s)) * len(svb_geo.grid_indices(3000, s))
    assert n <= 1_000_000
    n1 = len(svb_geo.grid_indices(4000, s - 1)) * len(svb_geo.grid_indices(3000, s - 1))
    assert n1 > 1_000_000


# --- (e) エラー -------------------------------------------------------------------------

@pytest.mark.parametrize("view", [
    ((35.0, 135.0), 1500.0001),
    ((35.0, 135.0), 3000),
    (20.0, 120.0, 45.0, 150.0),          # 2000km を超える範囲
])
def test_wide_view_is_error(view):
    with pytest.raises(ValueError, match="1500km"):
        svb_geo.resolve_view("svb.use_view", view, 320, 180)
    with pytest.raises(ValueError, match="1500km"):
        svb_geo.Geo(view, 320, 180)


@pytest.mark.parametrize("view", [
    (35.0, 138.0, 34.0, 139.0),          # 南 > 北
    (35.0, 138.0, 36.0, 138.0),          # 西 = 東
    (35.0, 138.0, 36.0),                 # 数が足りない
    ((86.0, 0.0), 100.0),                # 中心の緯度が ±85° の外
    ((35.0, 135.0), 0.5),                # 幅が 1km 未満
    ((35.0, True), 100.0),               # bool は数として受けない
    ((35.0, 135.0), float("nan")),
])
def test_bad_view_is_error(view):
    with pytest.raises(ValueError):
        svb_geo.resolve_view("svb.use_view", view, 320, 180)


def test_svb_geo_has_no_bpy_and_no_scriptvedit():
    """svb_geo は Blender の外でも読める（bpy・scriptvedit を import しない）"""
    src = _PATH.read_text(encoding="utf-8")
    assert "import bpy" not in src
    assert "scriptvedit" not in src.split('"""', 2)[2]
