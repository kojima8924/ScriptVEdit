# -*- coding: utf-8 -*-
"""geomap（地図。平面）の回帰テスト（map M1・M2）。

src/scriptvedit/fx_geomap.py。確かめること:

  (a) 投影: (南, 西, 北, 東) の範囲が画面に収まり真ん中に来る・((中心), 幅km) の幅・figure の情報
  (b) 塗りの被覆率（_fill_cov）が多角形の面積に正確（端数の角・穴・窓の左の外）
  (c) 経路: trace の先端が大円の道のりの割合の点の ±0.5px・fade は丸ごと・矢じり
  (d) 地域: 塗りが前の色から変わる・color=None で消える・同じ名前の塗り替え
  (e) 札: 経路と凡例を避ける・キャンバスに収まる・part と文字の申告・凡例の行
  (f) 決定性: 同じ入力なら鍵と画素が同じ・順に描いたコマと単独のコマが画素まで同じ・
      動かないコマは前のコマを返す・dry_run は描画役を作らない
  (g) 鍵: 色・shapes の中身・下地で変わる。配置の結果は入らない
  (h) 同梱の陸と国境: NOTICE.md の SHA-256・作り直しのスクリプトの読みと一致・package-data
  (i) 重さ: 1920×1080・同梱の下地・県境（合成の 47 区画）つきの1コマを測る（目標 150ms）
  (j) 金型（tests/golden/geomap/。字は同梱の自作フォント svtm_block.ttf）
  (k) 実レンダ（ffmpeg を通した出力のコマが draw_frame と一致する）
  (l) 正射の混ぜ（M2）: 重みの値・幅 4000km 以上は正射で globe.figure.frame の枠と同じ位置・
      幅を変えて画素が跳ばない・裏側の点・(南, 西, 北, 東) の範囲が混ぜた投影でも収まる
  (m) zoom（M2）: at / land / dur の解き方・view_at・land のコマ以降は寄った先の地図と同じ絵・
      縮尺だけの寄りで中心が動かない・動く間の札・止まった視点ごとの札の置き場所・
      zoom 中も順に描いたコマ＝単独のコマ・鍵・1080p の zoom 中の1コマの重さ（目標 150ms）
  (n) 凡例の板が出ている行に合わせて伸びる（行は現れる順）

numpy・opencv-python・Pillow が無い環境では skip する（理由に語を入れる）。
エラーケースは tests/test_errors.py の check_geomap_*。fetch naturalearth は tests/test_geofetch.py。
"""
import hashlib
import importlib.util
import json
import math
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

import scriptvedit as sv
from scriptvedit.context import _exec_stack, activate, current_project

from framekit_golden import assert_golden

np = pytest.importorskip("numpy", reason="numpy が無い環境")
pytest.importorskip("cv2", reason="opencv-python（numpy と一緒に入る図の依存）が無い環境")
pytest.importorskip("PIL", reason="Pillow が無い環境")

from scriptvedit import framekit as fk  # noqa: E402
from scriptvedit import fx_geomap as G  # noqa: E402
from scriptvedit.fx_geomap import _GEOMAP_VER, geomap  # noqa: E402

_ROOT = Path(__file__).resolve().parent.parent
_BLOCK = str(Path(__file__).parent / "golden" / "textmove" / "svtm_block.ttf")
_HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
_CLEAR = {"panel": (0, 0, 0, 0)}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """各テストを tmp_path で動かす（__cache__ をテストごとに空から始める）"""
    old_current = current_project()
    old_stack = list(_exec_stack)
    activate(None)
    _exec_stack[:] = []
    monkeypatch.chdir(tmp_path)
    try:
        yield
    finally:
        activate(old_current)
        _exec_stack[:] = old_stack


def _dry(w=320, h=180, fps=30):
    p = sv.Project()
    p.configure(width=w, height=h, fps=fps)
    p._dry_run = True
    return p


def _box(s, w, n, e):
    """(南, 西, 北, 東) の矩形の環（GeoJSON の (経度, 緯度)・反時計回り）"""
    return [[w, s], [e, s], [e, n], [w, n], [w, s]]


def _geojson(path, feats):
    doc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": props, "geometry": geom} for props, geom in feats]}
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f)
    return str(path)


def _shapes_file(tmp_path, name="shapes.geojson"):
    """合成の区画: A（矩形）・B（穴あき）・C（2つの島）"""
    return _geojson(tmp_path / name, [
        ({"code": "A", "n": 1}, {"type": "Polygon", "coordinates": [_box(34, 134, 36, 136)]}),
        ({"code": "B", "n": 2}, {"type": "Polygon", "coordinates": [
            _box(34, 136, 36, 138), _box(34.5, 136.5, 35.5, 137.5)[::-1]]}),
        ({"code": "C", "n": 3}, {"type": "MultiPolygon", "coordinates": [
            [_box(32, 132, 33, 133)], [_box(32, 134, 33, 135)]]}),
    ])


def _frames(obj):
    """build のコマ数（draw_frame の範囲外で ValueError になる所を探す）"""
    lo, hi = 1, 4096
    while lo < hi:
        mid = (lo + hi + 1) // 2
        try:
            fk.draw_frame(obj, mid - 1)
            lo = mid
        except ValueError:
            hi = mid - 1
    return lo


def _fr(obj, i):
    W, H = obj.figure.size
    return fk.draw_frame(obj, i)[:H, :W]


# --- (a) 投影 -------------------------------------------------------------------------

def test_bbox_view_fits_and_centers():
    """幅 1500km 以下（メルカトルだけ）の範囲は、4隅がちょうど収まり真ん中に寄る"""
    _dry(640, 360)
    m = geomap((33, 133, 37, 139), basemap=False)
    o = m.build()
    (lat0, lon0), km = o.figure.view
    assert km < 1500
    assert lon0 == pytest.approx(136.0)
    W, H = o.figure.size
    assert (W, H) == (640, 360)
    xs, ys = zip(*(o.figure.xy(c) for c in ((33, 133), (37, 139), (33, 139), (37, 133))))
    # 範囲の4隅が画面に収まり、縦（高さが詰まる）は上下ちょうど、横は真ん中に寄る
    assert min(ys) == pytest.approx(0, abs=1e-6) and max(ys) == pytest.approx(H, abs=1e-6)
    assert min(xs) >= -1e-6 and max(xs) <= W + 1e-6
    assert (min(xs) + max(xs)) / 2 == pytest.approx(W / 2)
    assert o.figure.xy((lat0, lon0)) == pytest.approx((W / 2, H / 2))
    # 幅 km = 画面の幅 px ÷ 地球の半径 px × 6371
    R = G._Proj((lat0, lon0), W / (km / 6371.0), W, H).R
    assert km == pytest.approx(W / R * 6371.0)
    assert o.figure.view_at(3.0) == o.figure.view


def test_center_width_view_and_scale_at_center():
    _dry(400, 200)
    o = geomap(((35.0, 135.0), 2000), basemap=False).build()
    assert o.figure.view == ((35.0, 135.0), 2000.0)
    # 中心で縮尺が合う: 中心から北へ 0.01 度（弧 0.01°）は R × 0.01° px
    R = 400 / (2000 / 6371.0)
    x0, y0 = o.figure.xy((35.0, 135.0))
    x1, y1 = o.figure.xy((35.01, 135.0))
    assert (y0 - y1) == pytest.approx(R * math.radians(0.01), rel=1e-3)
    x2, _ = o.figure.xy((35.0, 135.01))
    assert (x2 - x0) == pytest.approx(R * math.radians(0.01) * math.cos(math.radians(35)), rel=1e-6)


def test_antimeridian_bbox():
    _dry(400, 200)
    o = geomap((-20, 170, 0, -170), basemap=False).build()
    (lat0, lon0), _km = o.figure.view
    assert abs(lon0) == pytest.approx(180.0)
    xa, _ = o.figure.xy((-10, 175))
    xb, _ = o.figure.xy((-10, -175))
    assert xa < xb                              # 日付変更線の東が右に続く


# --- (b) 塗りの被覆率 ------------------------------------------------------------------

def test_fill_cov_is_exact_area():
    ring = np.array([[2.25, 1.5], [9.75, 1.5], [9.75, 6.25], [2.25, 6.25]])
    cov = G._fill_cov(np, [ring], 0, 0, 12, 8)
    assert cov.sum() == pytest.approx(7.5 * 4.75, abs=1e-4)
    assert cov[1, 2] == pytest.approx(0.75 * 0.5)
    assert cov[3, 5] == pytest.approx(1.0)
    # 穴（逆向き）で抜け、窓の左の外にはみ出した部分も正しく数える
    hole = np.array([[4, 3], [4, 5], [7, 5], [7, 3]], np.float64)
    cov2 = G._fill_cov(np, [ring, hole], 0, 0, 12, 8)
    assert cov2.sum() == pytest.approx(7.5 * 4.75 - 6, abs=1e-4)
    wide = np.array([[-50.0, 1.0], [5.5, 1.0], [5.5, 3.0], [-50.0, 3.0]])
    cov3 = G._fill_cov(np, [wide], 0, 0, 8, 4)
    assert cov3.sum() == pytest.approx(5.5 * 2, abs=1e-4)
    # 斜めの辺: 三角形の面積
    tri = np.array([[0.3, 0.2], [7.7, 0.9], [3.1, 6.6]])
    area = abs(0.5 * ((7.7 - 0.3) * (6.6 - 0.2) - (3.1 - 0.3) * (0.9 - 0.2)))
    assert G._fill_cov(np, [tri], 0, 0, 9, 8).sum() == pytest.approx(area, abs=1e-4)


# --- (c) 経路 -------------------------------------------------------------------------

def _edge_x(row):
    """行の α が 0.5 を切る x（右の端。線形の補間）"""
    a = row.astype(np.float64) / 255.0
    k = int(np.flatnonzero(a >= 0.5).max())
    return k + 0.5 + (a[k] - 0.5) / max(1e-9, a[k] - a[k + 1])


@pytest.mark.parametrize("i", [9, 15, 22])
def test_trace_tip_within_half_pixel(i):
    """赤道の経路（メルカトルで水平）: 先端は道のりの割合 e の点（±0.5px）"""
    _dry(320, 180)
    m = geomap(((0.0, 0.0), 4000), basemap=False, colors=_CLEAR)
    m.route([(0.0, -15.0), (0.0, 15.0)], at=0, dur=1.0, color="fg", width=4)
    o = m.build()
    e = fk.ease_io(i / 30.0)
    tip_x, tip_y = o.figure.xy((0.0, -15.0 + 30.0 * e))
    assert tip_y == pytest.approx(90.0)
    img = _fr(o, i)
    edge = _edge_x(img[89, :, 3])               # 画素の中心は線の中心から 0.5px（丸い端は √(2²−0.5²)）
    assert edge == pytest.approx(tip_x + math.sqrt(4 - 0.25), abs=0.5)


def test_route_point_on_great_circle():
    proj = G._Proj((40.0, 140.0), 3000.0, 640, 360)
    pts = [(35.68, 139.77), (43.06, 141.35), (34.69, 135.5)]
    xy, frac, total = G._route_geom(np, proj, pts)
    assert frac[0] == 0 and frac[-1] == pytest.approx(1.0)
    for e in (0.2, 0.5, 0.9):
        lat, lon = G._route_point(np, proj, pts, e)
        x, y = proj.xy(lat, lon)
        k = int(np.searchsorted(frac, e))
        # 折れ線の上（細かく切ってあるので弦とのずれは 0.5px 未満）
        a, b = xy[k - 1], xy[k]
        t = (e - frac[k - 1]) / (frac[k] - frac[k - 1])
        q = a + (b - a) * t
        assert math.hypot(q[0] - x, q[1] - y) < 0.5


def test_fade_route_appears_whole_and_head_is_drawn():
    _dry(320, 180)
    m = geomap(((0.0, 0.0), 4000), basemap=False, colors=_CLEAR)
    m.route([(0.0, -15.0), (0.0, 15.0)], at=0, dur=1.0, draw="fade", color="fg", width=4)
    o = m.build()
    half = _fr(o, 15)[..., 3]
    full = _fr(o, 30)[..., 3]
    assert (full > 4).sum() == pytest.approx((half > 2).sum(), abs=4)
    assert half.max() == pytest.approx(128, abs=2) and full.max() == 255
    m2 = geomap(((0.0, 0.0), 4000), basemap=False, colors=_CLEAR)
    m2.route([(0.0, -15.0), (0.0, 15.0)], at=0, dur=1.0, color="fg", width=4, head=16)
    img = _fr(m2.build(), 30)[..., 3]
    x1, _ = m2.build().figure.xy((0.0, 15.0))
    col = img[:, int(x1) - 12]
    assert (col > 128).sum() > 8                # 矢じりは線より太い


def test_route_head_and_fade_do_not_double_alpha():
    """軸と矢じりの重なる所の α が二重にならない（fade の途中・半透明の色）"""
    _dry(320, 180)
    m = geomap(((0.0, 0.0), 4000), basemap=False, colors=_CLEAR)
    m.route([(0.0, -15.0), (0.0, 15.0)], at=0, dur=1.0, draw="fade", color="fg", width=4, head=16)
    o = m.build()
    assert _fr(o, 15)[..., 3].max() == pytest.approx(128, abs=2)
    assert _fr(o, 30)[..., 3].max() == 255
    m2 = geomap(((0.0, 0.0), 4000), basemap=False, colors=_CLEAR)
    m2.route([(0.0, -15.0), (0.0, 15.0)], at=0, dur=0.5, color=(255, 255, 255, 128), width=4,
             head=16)
    assert _fr(m2.build(), 15)[..., 3].max() == pytest.approx(128, abs=2)


def test_key_ignores_unused_legend_text_and_shapes(tmp_path):
    """legend() の無い地図の legend= の字と、描かない shapes は鍵に入らない（同一出力なら同一鍵）"""
    _dry(320, 180)
    shp = _shapes_file(tmp_path)
    other = _geojson(tmp_path / "other.geojson", [
        ({"code": "Z"}, {"type": "Polygon", "coordinates": [_box(30, 130, 31, 131)]})])

    def mk(legend, extra):
        m = geomap(((35.0, 136.0), 900), basemap=False)
        if extra:
            m.shapes(other, key="code", borders=False)
        m.shapes(shp, key="code")
        m.region("A", color="accent", legend=legend)
        m.route([(34.5, 133.0), (35.5, 138.5)], legend=legend)
        return m.build().source
    assert mk(None, False) == mk("R", False) == mk("R", True) is not None
    # 凡例を出す地図では字が鍵に入る
    m1 = geomap(((35.0, 136.0), 900), basemap=False).route([(34.5, 133.0), (35.5, 138.5)],
                                                            legend="R").legend()
    m2 = geomap(((35.0, 136.0), 900), basemap=False).route([(34.5, 133.0), (35.5, 138.5)],
                                                            legend="S").legend()
    assert m1.build().source != m2.build().source


def test_label_after_duration_is_not_declared(tmp_path):
    """図の尺の中で一度も出ない札は part に申告せず、警告する（annotate と同じ）"""
    _dry(320, 180)
    m = geomap(((35.0, 136.0), 900), basemap=False, font=_BLOCK, label_size=14)
    m.label((35.0, 136.0), "A", at=0.2)
    m.label((35.5, 137.0), "B", at=5)
    with pytest.warns(UserWarning, match="一度も出ない"):
        o = m.build(duration=1)
    assert [p["name"] for p in o._parts] == ["label1"]


# --- (d) 地域 -------------------------------------------------------------------------

def test_region_fades_in_changes_color_and_clears(tmp_path):
    _dry(320, 180)
    shp = _shapes_file(tmp_path)
    m = geomap(((35.0, 136.0), 900), basemap=False, colors=_CLEAR)
    m.shapes(shp, key="code", borders=False)
    m.region("A", at=0, color=(255, 0, 0), dur=1.0)
    m.region("A", at=2, color=(0, 0, 255), dur=0)
    m.region("A", at=3, color=None, dur=1.0)
    o = m.build()
    x, y = (int(v) for v in o.figure.xy((35.0, 135.0)))
    assert _fr(o, 0)[y, x, 3] == 0
    mid = _fr(o, 15)[y, x]
    assert mid[3] == pytest.approx(128, abs=2) and mid[0] == 255
    assert tuple(_fr(o, 45)[y, x]) == (255, 0, 0, 255)
    assert tuple(_fr(o, 60)[y, x]) == (0, 0, 255, 255)
    assert _fr(o, 105)[y, x, 3] == pytest.approx(128, abs=2)
    assert _fr(o, 120)[y, x, 3] == 0
    # 穴あきの B は穴が抜け、C の2つの島はどちらも塗る
    m2 = geomap(((34.5, 135.0), 1200), basemap=False, colors=_CLEAR)
    m2.shapes(shp, key="code", borders=False)
    m2.region("B", color="fg", dur=0).region("C", color="fg", dur=0)
    o2 = m2.build()
    img = _fr(o2, 0)
    hx, hy = (int(v) for v in o2.figure.xy((35.0, 137.0)))
    bx, by = (int(v) for v in o2.figure.xy((35.75, 137.0)))
    assert img[hy, hx, 3] == 0 and img[by, bx, 3] == 255
    for c in ((32.5, 132.5), (32.5, 134.5)):
        cx, cy = (int(v) for v in o2.figure.xy(c))
        assert img[cy, cx, 3] == 255


def test_shapes_borders_and_basemap_layers(tmp_path):
    _dry(320, 180)
    shp = _shapes_file(tmp_path)
    m = geomap(((35.0, 136.0), 900), basemap=False, colors=_CLEAR)
    m.shapes(shp, key="code")
    img = _fr(m.build(), 0)
    x, _y = m.build().figure.xy((35.0, 136.0))     # A と B の境
    assert img[:, int(x), 3].max() > 0             # 境界の線
    # 下地: 同梱の陸（東京は陸・太平洋は海）
    _dry(320, 180)
    o = geomap(((35.0, 138.0), 1500)).build()
    img = _fr(o, 0)
    pal = fk.palette("t")
    land = np.array(pal["dim"][:3])
    sea = np.array(pal["panel"][:3])
    tx, ty = (int(v) for v in o.figure.xy((36.2, 138.5)))
    px, py = (int(v) for v in o.figure.xy((33.5, 140.0)))
    assert np.abs(img[ty, tx, :3].astype(int) - land).max() <= 2
    assert np.abs(img[py, px, :3].astype(int) - sea).max() <= 2
    assert img[..., 3].min() == 255                 # 海は panel で全面


# --- (e) 札・凡例 ----------------------------------------------------------------------

def test_labels_avoid_routes_and_stay_inside(tmp_path):
    _dry(640, 360)
    m = geomap(((35.0, 137.0), 1500), basemap=False, font=_BLOCK, label_size=20)
    m.route([(35.0, 133.0), (35.0, 141.0)], at=0, dur=0.5)       # 横の線
    m.label((35.0, 137.0), "MID", at=0.5)
    m.label((35.0, 138.0), "EAST", at=0.6, until=2.0)
    m.route([(33.0, 136.0), (37.0, 136.0)], at=0, dur=0.5, legend="NS", color="fg")
    m.legend("tl", at=0)
    o = m.build()
    labs = o.figure.labels
    assert [d["text"] for d in labs] == ["MID", "EAST"]
    lg = o.figure.legend_box
    for d in labs:
        x0, y0, x1, y1 = d["box"]
        assert 8 <= x0 and 8 <= y0 and x1 <= 632 and y1 <= 352
        assert not (x0 < lg[2] and lg[0] < x1 and y0 < lg[3] and lg[1] < y1)
        _px, py = d["point"]
        assert not (y0 < py < y1) or d["side"] in ("right", "left")   # 横の経路を横切らない
    # part（rect は板の箱・at は現れ終わる秒・until）と文字の申告
    parts = {p["name"]: p for p in o._parts}
    assert set(parts) == {"label1", "label2", "legend"}
    assert parts["label1"]["rect"] == tuple(float(v) for v in labs[0]["box"])
    assert parts["label1"]["at"] == pytest.approx(0.75)
    assert parts["label2"]["until"] == pytest.approx(2.0)
    assert parts["legend"]["text"] == "NS"
    assert o._text_image["content"].startswith("geomap")


def test_legend_rows_dedupe_and_order(tmp_path):
    _dry(320, 180)
    shp = _shapes_file(tmp_path)
    m = geomap(((35.0, 136.0), 900), basemap=False, font=_BLOCK, label_size=16)
    m.shapes(shp, key="code")
    m.region("A", at=1, color="accent", legend="RED")
    m.region("B", at=0.5, color="accent", legend="RED")
    m.route([(34.0, 134.0), (36.0, 138.0)], at=2, legend="WAY")
    m.region("C", at=0, color="fg", legend="WHITE")
    m.legend("br", at=0)
    rows = m._legend_rows()
    # 行は現れる秒の順（同じ秒は呼んだ順）。同じ種類・字・色は1行（早い方の秒）
    assert [r["text"] for r in rows] == ["WHITE", "RED", "WAY"]
    assert rows[1]["t"] == 0.5
    with pytest.raises(ValueError, match="legend"):
        geomap(((35.0, 136.0), 900), basemap=False).legend().build()


# --- (f) 決定性 -----------------------------------------------------------------------

def _scene(tmp_path, **kw):
    shp = _shapes_file(tmp_path)
    m = geomap(((35.0, 136.0), 1200), font=_BLOCK, label_size=16, **kw)
    m.shapes(shp, key="code")
    m.region("A", at=0.2, color="accent", legend="A")
    m.region("B", at=0.4, color="#2f7de1", dur=0.3)
    m.route([(34.5, 133.0), (35.5, 138.5)], at=0.3, dur=0.6, head=10, legend="R")
    m.label((35.5, 138.5), "END", at=0.8)
    m.legend("bl", at=0.1)
    return m.build()


def test_sequential_and_fresh_frames_match(tmp_path):
    _dry(320, 180)
    o = _scene(tmp_path)
    n = _frames(o)
    seq = [_fr(o, i) for i in range(n)]
    for i in (0, 7, 12, 20, n - 1):
        fresh = _scene(tmp_path)
        assert np.array_equal(_fr(fresh, i), seq[i]), i
    o2 = _scene(tmp_path)
    assert o2.source == o.source


def test_still_frames_are_reused_and_dry_run_does_not_draw(tmp_path, monkeypatch):
    _dry(320, 180)
    o = _scene(tmp_path)
    n = _frames(o)
    a = fk.draw_frame(o, n - 1)
    assert fk.draw_frame(o, n - 1) is not None
    made = []
    real = G._Renderer

    def spy(*a, **k):
        made.append(1)
        return real(*a, **k)
    monkeypatch.setattr(G, "_Renderer", spy)
    _dry(320, 180)
    _scene(tmp_path)                 # dry_run の build は描画役を作らない
    assert not made
    r = real({"W": 64, "H": 32, "view0": ((35.0, 136.0), 3000.0), "zooms": [],
              "pal": fk.palette("t"), "basemap": (None, None, None), "shapes": [], "events": [],
              "placed": [{}], "legend": None, "legend_t": None, "legend_rows": []}, {}, [])
    f1 = r.frame(0.1)
    assert r.frame(0.5) is f1
    assert a.shape[2] == 4


# --- (g) 鍵 ---------------------------------------------------------------------------

def test_key_changes_with_content(tmp_path):
    _dry(320, 180)
    base = _scene(tmp_path).source
    m = geomap(((35.0, 136.0), 1200), font=_BLOCK, label_size=16, basemap=False)
    assert m.build().source != geomap(((35.0, 136.0), 1200), basemap=True).build().source
    # shapes の中身を変えると鍵が変わる（パスは同じ）
    shp = _shapes_file(tmp_path)
    with open(shp, "a", encoding="utf-8") as f:
        f.write("\n")
    other = _geojson(tmp_path / "shapes.geojson", [
        ({"code": "A"}, {"type": "Polygon", "coordinates": [_box(34, 134, 36, 135)]}),
        ({"code": "B"}, {"type": "Polygon", "coordinates": [_box(34, 136, 36, 138)]}),
        ({"code": "C"}, {"type": "Polygon", "coordinates": [_box(32, 132, 33, 133)]})])
    m2 = geomap(((35.0, 136.0), 1200), font=_BLOCK, label_size=16)
    m2.shapes(other, key="code")
    m2.region("A", at=0.2, color="accent", legend="A")
    m2.region("B", at=0.4, color="#2f7de1", dur=0.3)
    m2.route([(34.5, 133.0), (35.5, 138.5)], at=0.3, dur=0.6, head=10, legend="R")
    m2.label((35.5, 138.5), "END", at=0.8)
    m2.legend("bl", at=0.1)
    assert m2.build().source != base


def test_key_ignores_path_and_same_color_spelling(tmp_path):
    _dry(320, 180)
    a = _shapes_file(tmp_path, "a.geojson")
    sub = tmp_path / "sub"
    sub.mkdir()
    b = _shapes_file(sub, "b.geojson")
    m1 = geomap(((35.0, 136.0), 900), basemap=False).shapes(a, key="code")
    m1.region("A", color="accent")
    m2 = geomap(((35.0, 136.0), 900), basemap=False).shapes(b, key="code")
    m2.region("A", color=tuple(fk.palette("t")["accent"]))
    assert m1.build().source == m2.build().source


# --- (h) 同梱の陸と国境 -----------------------------------------------------------------

def _load_make_geo_data():
    path = _ROOT / "scripts" / "make_geo_data.py"
    spec = importlib.util.spec_from_file_location("make_geo_data", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_bundled_geo_data_notice_and_reader():
    mgd = _load_make_geo_data()
    with open(G._BASEMAP, "rb") as f:
        blob = f.read()
    header, body = mgd.decode(blob)
    assert header["format"] == 1 and header["quantum"] == mgd.QUANTUM
    assert header["source_sha256"] == {"land": mgd.LAND_SHA256, "borders": mgd.BORDERS_SHA256}
    assert "Made with Natural Earth." in header["license"]
    assert 200_000 < len(blob) < 2_000_000
    assert os.path.normcase(mgd.BUNDLED) == os.path.normcase(G._BASEMAP)
    data = G._read_svgeo(G._BASEMAP)
    land = {ly["name"]: ly for ly in header["layers"]}
    assert len(data["land"]) == land["land"]["rings"]
    assert len(data["borders"]) == land["borders"]["rings"]
    assert sum(len(r) for r in data["land"]) == land["land"]["points"]
    # 東京は陸の環のどれかの内側（外側は反時計回りにそろえてある）
    lon, lat = 139.7, 35.7
    inside = 0
    for r in data["land"]:
        if not (r[:, 0].min() <= lon <= r[:, 0].max() and r[:, 1].min() <= lat <= r[:, 1].max()):
            continue
        x, y = r[:, 0], r[:, 1]
        x2, y2 = np.roll(x, -1), np.roll(y, -1)
        cross = (y > lat) != (y2 > lat)
        xc = x[cross] + (lat - y[cross]) * (x2[cross] - x[cross]) / (y2[cross] - y[cross])
        if (xc > lon).sum() % 2:
            inside += 1 if G._area(np, r) > 0 else -1
    assert inside == 1
    notice = os.path.join(os.path.dirname(G._BASEMAP), "NOTICE.md")
    with open(notice, encoding="utf-8") as f:
        text = f.read()
    assert hashlib.sha256(blob).hexdigest() in text          # 作り直したら NOTICE も直す
    assert mgd.LAND_SHA256 in text and mgd.BORDERS_SHA256 in text
    assert "1:50m" in text and "make_geo_data.py" in text
    with open(_ROOT / "pyproject.toml", encoding="utf-8") as f:
        assert '"data/*.svgeo"' in f.read()


# --- (i) 重さ -------------------------------------------------------------------------

def _prefectures(tmp_path):
    """47 区画（日本のあたりの合成の格子。県境の線の量の目安）"""
    feats = []
    k = 0
    for i in range(8):
        for j in range(6):
            if k >= 47:
                break
            s, w = 31.0 + i * 1.6, 130.0 + j * 2.2
            pts = []
            for t in range(40):                         # でこぼこの縁（40 点）
                a = 2 * math.pi * t / 40
                pts.append([w + 1.1 + 1.05 * math.cos(a) + 0.05 * math.sin(7 * a),
                            s + 0.8 + 0.78 * math.sin(a) + 0.04 * math.cos(5 * a)])
            pts.append(pts[0])
            feats.append(({"code": f"P{k:02d}"}, {"type": "Polygon", "coordinates": [pts]}))
            k += 1
    return _geojson(tmp_path / "pref.geojson", feats)


# 計時の上限。目標（150ms）はコアの多い機械での値で、thread を並べられない機械では数倍になる。
# 手元は 0.6 秒、CI（環境変数 CI がある。コアの少ないことが多い）は落ちないよう 3 秒にして、値は print で見る
_TIME_LIMIT = 3.0 if os.environ.get("CI") else 0.6


def test_frame_time_1080p_with_prefecture_borders(tmp_path):
    """1920×1080・同梱の陸と国境・47 区画の境界と塗りの1コマを測る（目標 150ms。報告用に出す）"""
    _dry(1920, 1080)
    shp = _prefectures(tmp_path)
    m = geomap((30, 126, 46, 146), font=_BLOCK, label_size=24)
    m.shapes(shp, key="code")
    for k in range(10):
        m.region(f"P{k:02d}", at=0.1 * k, color="accent", dur=0.5)
    m.route([(34.7, 135.5), (35.7, 139.7)], at=0.2, dur=1.0, head=14)
    m.label((35.7, 139.7), "EDO", at=0.5)
    o = m.build()
    t0 = time.perf_counter()
    fk.draw_frame(o, 0)
    first = time.perf_counter() - t0
    times = []
    for i in range(10, 30, 2):                    # 塗りと経路が動くコマ
        t0 = time.perf_counter()
        fk.draw_frame(o, i)
        times.append(time.perf_counter() - t0)
    med = sorted(times)[len(times) // 2]
    print(f"\ngeomap 1080p: 最初のコマ {first * 1000:.0f}ms（下地と境界の層を作る）、"
          f"動くコマの中央値 {med * 1000:.0f}ms")
    assert med < _TIME_LIMIT                      # 目標は 150ms（遅い機械でも落ちない上限）


# --- (j) 金型 -------------------------------------------------------------------------

def _golden_scene(tmp_path):
    _dry(320, 180)
    shp = _shapes_file(tmp_path)
    m = geomap(((35.0, 136.0), 1100), font=_BLOCK, label_size=14)
    m.shapes(shp, key="code")
    m.region("A", at=0.0, color="accent", dur=0.4, legend="AREA")
    m.region("B", at=0.3, color="#2f7de1", dur=0.4)
    m.route([(32.5, 132.5), (35.0, 137.5)], at=0.2, dur=1.0, head=10, legend="ROUTE", color="fg")
    m.label((35.0, 137.5), "GOAL", at=0.9)
    m.label((32.5, 132.5), "START", at=0.4)
    m.legend("tr", at=0.0)
    return m.build()


@pytest.mark.parametrize("name,i", [("mid", 12), ("final", None)])
def test_golden(request, tmp_path, name, i):
    o = _golden_scene(tmp_path)
    if i is None:
        i = _frames(o) - 1
    ffp = fk.font_ref("test", _BLOCK).ffp
    assert_golden(request, "geomap", name, _fr(o, i), ver=_GEOMAP_VER, font_ffp=ffp)


def _golden_zoom_scene(tmp_path):
    _dry(320, 180)
    shp = _shapes_file(tmp_path)
    m = geomap(((34.5, 135.5), 2600), font=_BLOCK, label_size=14)
    m.shapes(shp, key="code")
    m.region("A", at=0.0, color="accent", dur=0, legend="AREA")
    m.region("C", at=0.0, color="#2f7de1", dur=0)
    m.label((35.0, 135.0), "A", at=0)
    m.zoom((33.6, 133.5, 36.2, 137.5), at=0.2, dur=0.8)
    m.legend("bl", at=0.0)
    return m.build()


@pytest.mark.parametrize("name,i", [("zoom_start", 0), ("zoom_mid", 18), ("zoom_land", None)])
def test_golden_zoom(request, tmp_path, name, i):
    """正射の混ざる幅から寄る（最初のコマ・動く途中・着いた後で札が出たコマ）"""
    o = _golden_zoom_scene(tmp_path)
    if i is None:
        i = _frames(o) - 1
    ffp = fk.font_ref("test", _BLOCK).ffp
    assert_golden(request, "geomap", name, _fr(o, i), ver=_GEOMAP_VER, font_ffp=ffp)


def test_golden_basemap(request):
    """同梱の陸と国境（日本と朝鮮半島のあたり。字なし）"""
    _dry(320, 180)
    o = geomap((30, 124, 46, 146)).build()
    assert_golden(request, "geomap", "basemap", _fr(o, 0), ver=_GEOMAP_VER)


# --- (k) 実レンダ ---------------------------------------------------------------------

def test_real_render_frames_match_draw_frame(tmp_path):
    if not _HAS_FFMPEG:
        pytest.skip("ffmpeg / ffprobe が無い環境")
    p = sv.Project()
    p.configure(width=160, height=90, fps=30)
    m = geomap(((35.0, 136.0), 1100), basemap=False)
    m.shapes(_shapes_file(tmp_path), key="code")
    m.region("A", at=0, color="accent", dur=0.2)
    m.route([(32.5, 132.5), (35.0, 137.5)], at=0.1, dur=0.2)
    obj = m.build()
    assert os.path.getsize(obj.source) > 0
    W, H = obj.figure.size
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", obj.source,
         "-f", "rawvideo", "-pix_fmt", "rgba", "-"], capture_output=True, check=True).stdout
    frames = np.frombuffer(out, np.uint8).reshape(-1, H, W, 4)
    assert len(frames) == _frames(obj)
    for i in (0, 4, len(frames) - 1):
        assert np.array_equal(frames[i], fk.draw_frame(obj, i))


def test_describe_lists_geomap():
    entry = sv.describe(name="geomap")["factories"][0]
    assert entry["name"] == "geomap"
    names = {m["name"] for m in entry["methods"]}
    assert {"shapes", "region", "route", "label", "legend", "build"} <= names
    assert entry["params"]["view"]["required"] is True


# --- (l) 正射の混ぜ（M2）---------------------------------------------------------------

def test_blend_weight():
    assert G._blend_w(1000) == 0.0 and G._blend_w(1500) == 0.0
    assert G._blend_w(4000) == 1.0 and G._blend_w(8000) == 1.0
    mid = math.sqrt(1500 * 4000)                  # ln の真ん中
    assert G._blend_w(mid) == pytest.approx(0.5)
    ws = [G._blend_w(k) for k in np.linspace(1400, 4100, 200)]
    assert all(b >= a for a, b in zip(ws, ws[1:]))
    # 両端で傾きが 0（smoothstep）
    assert G._blend_w(1500 * 1.001) < 1e-5 and 1 - G._blend_w(4000 / 1.001) < 1e-5


def test_wide_view_matches_globe_frame():
    """幅 6000km の地図（正射だけ）の点は、globe.figure.frame(6000) の枠へ寄せた画と同じ位置（2px 以内。
    式が同じなので実際は丸めの誤差だけ）"""
    _dry(1280, 720)
    P = (36.2, 138.3)
    earth = sv.globe(size=1000, view=P).build()
    x0, y0, x1, y1 = earth.figure.frame(6000)
    assert (x1 - x0) / (y1 - y0) == pytest.approx(16 / 9)
    assert ((x0 + x1) / 2, (y0 + y1) / 2) == pytest.approx(earth.figure.center)
    assert x1 - x0 == pytest.approx(earth.figure.radius * 6000 / 6371)
    o = geomap((P, 6000), basemap=False).build()
    W, H = o.figure.size
    for c in ((35.68, 139.77), (43.06, 141.35), (33.59, 130.4), (26.2, 127.7), (39.0, 125.7),
              (47.0, 142.0), (24.0, 121.0)):
        gx, gy = earth.figure.xy(c)
        sx, sy = (gx - x0) / (x1 - x0) * W, (gy - y0) / (y1 - y0) * H
        mx, my = o.figure.xy(c)
        assert math.hypot(sx - mx, sy - my) < 2.0
        assert math.hypot(sx - mx, sy - my) < 1e-6
    # 裏側の点は globe と同じく None
    assert o.figure.xy((-36.2, 138.3 - 180)) is None


def test_bbox_view_fits_with_blend():
    """正射の混ざる幅の (南, 西, 北, 東) も、縁が画面に収まる最大の縮尺（縁のどこかが画面の端に付く）"""
    _dry(640, 360)
    o = geomap((30, 128, 46, 146), basemap=False).build()
    (lat0, lon0), km = o.figure.view
    assert km > 1500 and lon0 == pytest.approx(137.0)
    W, H = o.figure.size
    pts = [(lat, lon) for lat in np.linspace(30, 46, 33) for lon in (128, 146)]
    pts += [(lat, lon) for lat in (30, 46) for lon in np.linspace(128, 146, 33)]
    xy = np.array([o.figure.xy(c) for c in pts])
    assert xy[:, 0].min() >= -1e-6 and xy[:, 0].max() <= W + 1e-6
    assert xy[:, 1].min() >= -1e-6 and xy[:, 1].max() <= H + 1e-6
    gap = min(xy[:, 0].min(), W - xy[:, 0].max(), xy[:, 1].min(), H - xy[:, 1].max())
    assert gap == pytest.approx(0.0, abs=1e-4)


@pytest.mark.parametrize("km", [1500.0, 4000.0, 2400.0])
def test_blend_has_no_jump_across_widths(km):
    """混ぜの境目（1500km・4000km）とその間で、幅をごくわずかに変えても画素が跳ばない"""
    _dry(320, 180)
    a = _fr(geomap(((36.0, 137.0), km * (1 - 1e-7))).build(), 0).astype(int)
    b = _fr(geomap(((36.0, 137.0), km * (1 + 1e-7))).build(), 0).astype(int)
    assert np.abs(a - b).max() <= 2


def test_far_side_label_is_hidden(tmp_path):
    """幅の広い（正射の混ざる）地図で裏側・キャンバスの外の点の札は出さない（警告）"""
    _dry(320, 180)
    m = geomap(((35.0, 136.0), 6000), basemap=False, font=_BLOCK, label_size=14)
    m.label((35.0, 136.0), "IN", at=0)
    m.label((-35.0, -44.0), "BACK", at=0)
    with pytest.warns(UserWarning, match="キャンバスの外"):
        o = m.build()
    labs = o.figure.labels
    assert labs[0]["box"] is not None and labs[1]["box"] is None and labs[1]["views"] == [None]
    assert [p["name"] for p in o._parts] == ["label1"]


# --- (m) zoom（M2）---------------------------------------------------------------------

def test_zoom_span_at_land_dur():
    _dry(320, 180)
    E = (34.0, 134.0, 36.0, 136.0)

    def span(**kw):
        m = geomap(((35.0, 135.0), 1000), basemap=False).zoom(E, **kw)
        z = m._zooms[0]
        return z["t"], z["dur"]
    assert span(at=1.0) == (1.0, 1.0)
    assert span(land=3.0) == (2.0, 1.0)
    assert span(land=3.0, dur=0.5) == (2.5, 0.5)
    assert span(at=1.0, land=3.0) == (1.0, 2.0)
    assert span(at=1.0, land=3.0, dur=2.0) == (1.0, 2.0)
    assert span() == (0.0, 1.0)
    assert span(at=2.0, dur=0) == (2.0, 0.0)


def test_zoom_view_at_and_land_matches_target_map(tmp_path):
    """view_at は動く前・途中・着いた後。land のコマ以降は、寄った先を view にした地図と同じ絵"""
    _dry(320, 180)
    shp = _shapes_file(tmp_path)
    E = (33.6, 133.5, 36.2, 137.5)

    def mk(view, zoom):
        m = geomap(view)
        m.shapes(shp, key="code")
        m.region("A", at=0, color="accent", dur=0)
        if zoom:
            m.zoom(E, land=1.0, dur=0.5)
        return m.build(duration=1.5)
    o = mk(((34.5, 135.5), 2600), True)
    t_ = mk(E, False)
    assert o.figure.view == ((34.5, 135.5), pytest.approx(2600.0))
    assert o.figure.view_at(0.5) == o.figure.view
    (c, km) = o.figure.view_at(0.75)
    assert t_.figure.view[1] < km < 2600
    (c1, km1), (ct, kmt) = o.figure.view_at(1.0), t_.figure.view
    assert c1 == pytest.approx(ct) and km1 == pytest.approx(kmt)
    assert o.figure.view_at(1.4) == o.figure.view_at(1.0)
    assert o.figure.xy((35.0, 135.0), t=1.2) == pytest.approx(t_.figure.xy((35.0, 135.0)))
    for i in (30, 31, 44):
        assert np.array_equal(_fr(o, i), _fr(t_, i)), i
    assert not np.array_equal(_fr(o, 25), _fr(t_, 25))


def test_zoom_scale_only_keeps_center():
    """縮尺だけが変わる寄りは中心が動かず、縮尺は等比。幅が同じ流しは等速"""
    _dry(320, 180)
    o = geomap(((35.0, 135.0), 2000), basemap=False).zoom(((35.0, 135.0), 300), at=0, dur=1,
                                                         easing=None).build()
    for t in (0.25, 0.5, 0.75):
        (c, km) = o.figure.view_at(t)
        assert c == pytest.approx((35.0, 135.0))
        assert math.log(km) == pytest.approx(math.log(2000) + (math.log(300) - math.log(2000)) * t)
    o2 = geomap(((35.0, 135.0), 1000), basemap=False).zoom(((35.0, 137.0), 1000), at=0, dur=1,
                                                          easing=None).build()
    assert o2.figure.view_at(0.5)[0][1] == pytest.approx(136.0)


def _zoom_scene(tmp_path, **kw):
    shp = _shapes_file(tmp_path)
    m = geomap(((34.5, 135.5), 2600), font=_BLOCK, label_size=16, **kw)
    m.shapes(shp, key="code")
    m.region("A", at=0.1, color="accent", legend="A")
    m.region("B", at=0.2, color="#2f7de1", dur=0.3)
    m.route([(32.5, 132.5), (35.0, 137.5)], at=0.1, dur=0.6, head=10, legend="R")
    m.label((35.0, 137.5), "END", at=0.0)
    m.label((32.5, 132.5), "FAR", at=0.0)
    m.zoom((34.2, 135.8, 35.8, 138.2), at=0.3, dur=0.6)
    m.region("C", at=0.5, color="fg", dur=0.4)
    m.legend("br", at=0.0)
    return m.build()


def test_zoom_sequential_and_fresh_frames_match(tmp_path):
    """zoom 中も、順に描いたコマとそのコマだけを描いたコマが画素まで同じ（塗りの描き直しの窓も）"""
    _dry(320, 180)
    o = _zoom_scene(tmp_path)
    n = _frames(o)
    seq = [_fr(o, i).copy() for i in range(n)]
    for i in (0, 4, 9, 12, 15, 20, 26, 27, n - 1):
        fresh = _zoom_scene(tmp_path)
        assert np.array_equal(_fr(fresh, i), seq[i]), i
    # 透明な海でも同じ
    o2 = _zoom_scene(tmp_path, colors=_CLEAR)
    seq2 = [_fr(o2, i).copy() for i in range(n)]
    for i in (5, 14, 22, n - 1):
        assert np.array_equal(_fr(_zoom_scene(tmp_path, colors=_CLEAR), i), seq2[i]), i


def test_zoom_labels_hide_while_moving_and_replace(tmp_path):
    """動く間は札が点について動きながら消え、着いてから現れる。置き場所は止まった視点ごと"""
    _dry(320, 180)
    o = _zoom_scene(tmp_path)
    labs = o.figure.labels
    assert [d["text"] for d in labs] == ["END", "FAR"]
    assert len(labs[0]["views"]) == 2
    assert labs[0]["views"][0] is not None and labs[0]["views"][1] is not None
    assert labs[1]["views"][1] is None                 # 寄った先ではキャンバスの外
    assert G._zoom_label_alpha(o_zooms := [{"t": 0.3, "dur": 0.6}], 0.2) == 1.0
    assert G._zoom_label_alpha(o_zooms, 0.3 + 0.125) == pytest.approx(0.5)
    assert G._zoom_label_alpha(o_zooms, 0.6) == 0.0
    assert G._zoom_label_alpha(o_zooms, 0.9) == 0.0
    assert G._zoom_label_alpha(o_zooms, 0.9 + 0.125) == pytest.approx(0.5)
    assert G._zoom_label_alpha(o_zooms, 1.2) == 1.0
    # zoom のある地図の札の part は rect を持たない（T4）
    parts = {p["name"]: p for p in o._parts}
    assert parts["label1"].get("rect") is None and parts["legend"]["rect"] is not None


def test_zoom_key():
    _dry(320, 180)

    def src(*zooms):
        m = geomap(((35.0, 135.0), 2000), basemap=False)
        for z in zooms:
            m.zoom(**z)
        return m.build().source
    E = (34.0, 134.0, 36.0, 136.0)
    base = src()
    a = src(dict(view=E, at=1.0))
    assert a != base
    assert src(dict(view=E, land=2.0)) == a                         # 同じ区間の別の書き方
    assert src(dict(view=E, at=1.0, easing="ease_in_out_cubic")) == a
    assert src(dict(view=E, at=1.0, easing=None)) != a
    assert src(dict(view=E, at=1.5)) != a
    # 積む順に依らない（時刻の順で鍵に入る）
    z1, z2 = dict(view=E, at=1.0), dict(view=((35.0, 135.0), 500), at=3.0)
    assert src(z1, z2) == src(z2, z1)


def test_zoom_frame_time_1080p_with_prefecture_borders(tmp_path):
    """1920×1080・同梱の陸と国境・47 区画の境界と塗りで、zoom 中の1コマを測る（目標 150ms。
    報告用に出す）"""
    _dry(1920, 1080)
    shp = _prefectures(tmp_path)
    m = geomap((30, 126, 46, 146), font=_BLOCK, label_size=24)
    m.shapes(shp, key="code")
    for k in range(14):
        m.region(f"P{k:02d}", at=0.05 * k, color="accent" if k % 2 else "#2f7de1", dur=0.3)
    m.route([(34.7, 135.5), (35.7, 139.7)], at=0.2, dur=0.6, head=14)
    m.label((35.7, 139.7), "EDO", at=0.5)
    m.legend("br", at=0)
    m.route([(33.0, 131.0), (34.0, 133.0)], legend="R", at=0)
    m.zoom((33.0, 130.0, 37.0, 136.0), at=1.0, dur=2.0)
    o = m.build()
    fk.draw_frame(o, 0)
    times = []
    for i in range(32, 90, 4):                    # 視点が毎コマ動く
        t0 = time.perf_counter()
        fk.draw_frame(o, i)
        times.append(time.perf_counter() - t0)
    med = sorted(times)[len(times) // 2]
    print(f"\ngeomap 1080p zoom 中: 中央値 {med * 1000:.0f}ms・最大 {max(times) * 1000:.0f}ms")
    assert med < _TIME_LIMIT                      # 目標は 150ms（遅い機械でも落ちない上限）


# --- (n) 凡例の板の高さ（M2）------------------------------------------------------------

def _board_rows(img, box):
    """凡例の板の左の縁の内側（x0 + 4）の列で、板の色の α のある行の範囲"""
    col = img[:, int(box[0]) + 4, 3]
    ys = np.flatnonzero(col > 0)
    return int(ys.min()), int(ys.max())


@pytest.mark.parametrize("corner", ["tl", "br"])
def test_legend_board_grows_with_rows(tmp_path, corner):
    _dry(320, 180)
    m = geomap(((35.0, 136.0), 900), basemap=False, colors=_CLEAR, font=_BLOCK, label_size=16)
    m.route([(34.0, 134.0), (34.2, 134.5)], at=0.0, legend="ONE", color="fg")
    m.route([(34.0, 135.0), (34.2, 135.5)], at=1.0, legend="TWO", color="accent")
    m.route([(34.0, 136.0), (34.2, 136.5)], at=2.0, legend="THREE", color="line")
    m.legend(corner, at=0)
    o = m.build()
    box = o.figure.legend_box
    one = _board_rows(_fr(o, 20), box)              # 1行だけ
    two = _board_rows(_fr(o, 50), box)              # 2行
    full = _board_rows(_fr(o, _frames(o) - 1), box)
    assert full == (int(box[1]), int(math.ceil(box[3])) - 1)
    h1, h2, h3 = (b - a for a, b in (one, two, full))
    assert h1 < h2 < h3
    assert h2 - h1 == pytest.approx(h3 - h2, abs=1)  # 行の高さずつ伸びる
    if corner == "tl":
        assert one[0] == two[0] == full[0]          # 上の縁は動かず、下へ伸びる
    else:
        assert one[1] == two[1] == full[1]          # 下の縁は隅に付いたまま、上へ伸びる
