# -*- coding: utf-8 -*-
"""場面のカメラ scene M3 のテスト（sc.screen(obj, on=…, anchor=…)・camera-upscale・ken_burns を消した）。

- screen(on=) の基準点が実レンダの画素で ±0.5px（world＝画面・2倍の world の止め・動く寄りの途中のコマ）。
  出た後は付いて行かない（同じ位置のまま）。奇数の位置は透明な 1px を足して偶数の位置へ重ねる
- on を使わない Project のコマンドは変わらない（スナップショットが見張る）。cold / warm の dry_run が同じ
- camera-upscale が 1.5 倍の前後で出る / 出ない（メンバー自身の定数の scale を掛ける。見えていない間の寄りは数えない）
- dur=0 のカットの直後に同じコマから動き出せる（ken_burns の置き換えの形）
- ken_burns を呼ぶと sc.zoom を案内する NameError
"""
import pytest

from scriptvedit.camera import Camera

from test_camera import (  # noqa: F401  （fixture の work・_restore_project_globals を使う）
    _alpha_centroid, _png_frames, _project, _restore_project_globals, work)


W, H = 320, 180


@pytest.fixture
def ghost(work):
    """形だけのメンバー（200x120 の透明な絵）と、その (50, 30) に 4x4 の白い点を持つ絵"""
    from PIL import Image, ImageDraw
    Image.new("RGBA", (200, 120), (0, 0, 0, 0)).save("ghost.png")
    dot = Image.new("RGBA", (200, 120), (0, 0, 0, 0))
    ImageDraw.Draw(dot).rectangle((48, 28, 51, 31), fill=(255, 255, 255, 255))
    dot.save("dot.png")
    return work


# --- Camera の数値 -----------------------------------------------------------------

def test_max_zoom_between_reads_move_ends():
    cam = Camera((640, 360), (320, 180), 10)
    cam.add_move(10, 20, (160, 90, 480, 270), None, 0)   # 0.5 → 1.0 倍
    cam.add_move(30, 40, (240, 135, 400, 225), None, 0)  # → 2.0 倍
    assert cam.zoom_at(0) == 0.5 and cam.zoom_at(20) == 1.0 and cam.zoom_at(40) == 2.0
    assert cam.max_zoom_between(0, 9) == 0.5
    assert cam.max_zoom_between(0, 25) == 1.0
    assert abs(cam.max_zoom_between(0, 35) - cam.zoom_at(35)) < 1e-12
    assert cam.max_zoom_between(15, None) == 2.0


# --- screen(on=) のコマンド ----------------------------------------------------------

def test_screen_on_places_constant_overlay_and_pads_odd_axes(ghost):
    """world＝画面の点 (101, 57) へ 20x20 の中心: 左上は (91, 47)。奇数の軸は 1px 足して偶数へ"""
    p = _project("with scene('s', 1) as sc:\n"
                 "    m = Object('mark.png').show(1)\n"
                 "    sc.screen(m, on=(101, 57))\n")
    main = " ".join(p.render("out.mp4", dry_run=True)["main"])
    assert "format=rgba,pad=iw+1:ih+1:1:1:color=black@0" in main
    assert "overlay=90:46:" in main
    assert "scw" not in main  # カメラの無い場面は world の枝を作らない
    obj = next(o for o in p.objects if getattr(o, "source", "") == "mark.png")
    assert obj._screen_xy == (91, 47)


@pytest.mark.parametrize("anchor, xy", [("topleft", (101, 57)), ("right", (81, 47)),
                                        ("bottom", (91, 37)), ("left", (101, 47))])
def test_screen_on_anchor_vocabulary(ghost, anchor, xy):
    p = _project("with scene('s', 1) as sc:\n"
                 "    m = Object('mark.png').show(1)\n"
                 f"    sc.screen(m, on=(101, 57), anchor={anchor!r})\n")
    p.render("out.mp4", dry_run=True)
    obj = next(o for o in p.objects if getattr(o, "source", "") == "mark.png")
    assert obj._screen_xy == xy


def test_screen_on_cold_warm_dry_run_same(ghost):
    """dry_run は cold / warm で同じ（scale を焼いた物を on で付けても、位置は焼く前の寸法から）"""
    body = ("with scene('s', 2, size=(640, 360)) as sc:\n"
            "    g = Object('ghost.png').show(2) <= move(x=100/640, y=60/360, anchor='topleft')\n"
            "    sc.zoom((100, 60, 420, 240), 0.2, dur=1)\n"
            "    m = Object('mark.png').show(1) <= scale(0.5)\n"
            "    m @ 0.5\n"
            "    sc.screen(m, on=(g, (50, 30)), anchor='bottom')\n")
    cold = _project(body).render("out.mp4", dry_run=True)
    _project(body, name="real.py").render("real.mp4")
    warm = _project(body, name="layer.py").render("out.mp4", dry_run=True)
    assert cold == warm


# --- screen(on=) の画素 ---------------------------------------------------------------

def _pin_body(world, zoom, at, member="ghost.png", pin=True):
    """メンバー（左上を world の (100, 60) に置く）と、at 秒に出てメンバーの (50, 30) に付く印"""
    ww, wh = world or (W, H)
    size = f", size={world!r}" if world else ""
    body = (f"with scene('s', 2{size}) as sc:\n"
            f"    g = Object('{member}').show(2) <= move(x=100/{ww}, y=60/{wh}, anchor='topleft')\n"
            + zoom)
    if pin:
        body += (f"    m = Object('mark.png').show(2 - {at})\n"
                 f"    m @ {at}\n"
                 "    sc.screen(m, on=(g, (50, 30)))\n")
    return body


@pytest.mark.parametrize("world, zoom, at, k", [
    (None, "", 0, 0),                                                    # world＝画面
    ((640, 360), "    sc.zoom((101, 57, 421, 237), 0, dur=0)\n", 0, 0),   # 2倍の world の 2倍寄りの止め
    ((640, 360), "    sc.zoom((120, 70, 440, 250), 0.1, dur=1)\n", 0.5, 5),  # 動く寄りの途中のコマ
])
def test_screen_on_point_within_half_pixel(ghost, world, zoom, at, k):
    """メンバーの点 (50, 30)（world の (150, 90)）へ付けた印の中心が、出たコマの point_to_screen ±0.5px。
    出た後のコマも同じ位置（付いて行かない）。同じ点に描いたメンバーの印も同じコマで ±0.1px"""
    p = _project(_pin_body(world, zoom, at))
    p.render("pin.png")
    # カメラの無い場面は world＝画面の恒等のカメラで写す
    cam = p._scenes[0]._cam or Camera((W, H), (W, H), 10)
    ex, ey = cam.point_to_screen(150, 90, k)
    frames = _png_frames("pin")
    cx, cy = _alpha_centroid(frames[k])
    assert abs(cx - ex) <= 0.5 and abs(cy - ey) <= 0.5, ((cx, cy), (ex, ey))
    assert _alpha_centroid(frames[-1]) == (cx, cy)
    # 同じ点に描いたメンバーの印（dot.png の (50, 30) の 4x4）が同じコマで同じ所に映る
    _project(_pin_body(world, zoom, at, member="dot.png", pin=False), name="dot.py").render("dot.png")
    dx, dy = _alpha_centroid(_png_frames("dot")[k])
    assert abs(dx - ex) <= 0.15 and abs(dy - ey) <= 0.15, ((dx, dy), (ex, ey))


def test_screen_on_world_point_odd_position_pixels(ghost):
    """world＝画面の奇数の点に topleft で付けた印は、ちょうどその画素から（1px 足した分で動かない）"""
    p = _project("with scene('s', 1) as sc:\n"
                 "    m = Object('mark.png').show(1)\n"
                 "    sc.screen(m, on=(101, 57), anchor='topleft')\n")
    p.render("odd.png")
    cx, cy = _alpha_centroid(_png_frames("odd")[0])
    assert (cx, cy) == (111.0, 67.0)


# --- camera-upscale -------------------------------------------------------------------

def _upscale_codes(body):
    p = _project(body)
    p.render("out.mp4", dry_run=True)
    import scriptvedit.audit as A
    return [f for f in A.audit_project(p) if f["code"] == "camera-upscale"]


@pytest.mark.parametrize("width, scale, expect", [
    (320 / 1.4, None, False),   # 1.4 倍: 出ない
    (320 / 1.5, None, False),   # 1.5 倍ちょうど: 出ない（超えたら出る）
    (320 / 1.6, None, True),    # 1.6 倍: 出る
    (160, 0.5, False),          # 2 倍 × scale 0.5 = 1 倍: 出ない
    (320 / 1.2, 1.5, True),     # 1.2 倍 × scale 1.5 = 1.8 倍: 出る
])
def test_camera_upscale_threshold(work, width, scale, expect):
    eff = f" <= scale({scale})" if scale else ""
    found = _upscale_codes(
        "with scene('s', 2, size=(640, 360)) as sc:\n"
        f"    g = Object('big.png').show(2){eff}\n"
        f"    sc.zoom((100, 60, {100 + width!r}, 70), 0.5, dur=0.5)\n")
    assert bool(found) == expect, found
    if found:
        f = found[0]
        assert f["severity"] == "warning" and f["data"]["scene"] == "s"
        assert f["data"]["ratio"] > 1.5 and "ref" in f and "start" in f


def test_camera_upscale_names_source_before_checkpoint(work):
    """scale を焼いたメンバーでも、文の物の名前は __cache__ の生成物ではなく焼く前の素材名"""
    found = _upscale_codes(
        "with scene('s', 2, size=(640, 360)) as sc:\n"
        "    g = Object('big.png').show(2) <= scale(1.5)\n"
        f"    sc.zoom((100, 60, {100 + 320 / 1.2!r}, 70), 0.5, dur=0.5)\n")
    assert found and found[0]["message"].startswith("big.png: "), found


def test_structure_signature_includes_screen_on_without_camera(ghost):
    """カメラの無い場面でも screen(on=) の on・anchor を Plan / Render の構造の比較に入れる"""
    def sig(on):
        p = _project("with scene('s', 1) as sc:\n"
                     "    m = Object('mark.png').show(1)\n"
                     f"    sc.screen(m, on={on!r}, anchor='topleft')\n", name=f"sig{on[0]}.py")
        p.render("out.mp4", dry_run=True)
        (items,) = p._layer_structure_signature().values()
        return [it[-1] for it in items if it[-1] is not None]
    a, b = sig((10, 20)), sig((11, 20))
    assert a and b and a != b


def test_camera_upscale_ignores_zoom_outside_member_window(work):
    """メンバーが消えた後の寄りは数えない。world＝画面のカメラが寄らない場面は出ない"""
    assert not _upscale_codes(
        "with scene('s', 3, size=(640, 360)) as sc:\n"
        "    g = Object('big.png').show(1)\n"
        "    sc.zoom((100, 60, 200, 70), 2, dur=0.5)\n")
    assert not _upscale_codes(
        "with scene('s', 2) as sc:\n"
        "    g = Object('big.png').show(2) <= scale(3)\n"
        "    sc.zoom(None, 0.5, dur=0.5)\n")


# --- ken_burns の置き換え ----------------------------------------------------------------

def test_cut_then_move_from_same_frame(work):
    """dur=0 のカットの直後に同じコマから動き出せる（ken_burns の置き換え）。カットどうしは止める"""
    p = _project("with scene('s', 2) as sc:\n"
                 "    img = Object('big.png').show(2)\n"
                 "    sc.zoom((img, (0, 0, 200, 120)), dur=0)\n"
                 "    sc.zoom((img, (50, 30, 150, 90)), at=0, dur=2, easing='ease_in_out_quad')\n")
    p.render("out.mp4", dry_run=True)
    cam = p._scenes[0]._cam
    assert cam.moves() == [[0, 0], [0, 20]]
    assert cam.view_at(0) == cam.view_of((60, 30, 260, 150))
    p = _project("with scene('s', 2) as sc:\n"
                 "    img = Object('big.png').show(2)\n"
                 "    sc.zoom(None, dur=0)\n"
                 "    sc.zoom((0, 0, 100, 60), at=0, dur=0)\n", name="cuts.py")
    with pytest.raises(ValueError, match="重なっています"):
        p.render("out.mp4", dry_run=True)


def test_ken_burns_is_gone_and_points_to_camera(work):
    import scriptvedit as sv
    assert not hasattr(sv, "ken_burns") and "ken_burns" not in sv.__all__
    p = _project("img = Object('big.png').time(3) <= ken_burns((0, 0, 80, 45), (20, 15, 40, 22))\n")
    with pytest.raises(NameError, match="sc.zoom") as e:
        p.render("out.mp4", dry_run=True)
    assert "ken_burns" in str(e.value) and e.value.name == "ken_burns"
