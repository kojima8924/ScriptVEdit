# -*- coding: utf-8 -*-
"""場面のカメラの傾き（sc.zoom(tilt=(yaw, pitch))。scene M6）のテスト。

area_scene.md §7 の M6 の受け入れ条件:
①tilt が (0, 0) だけなら M1 とバイト一致 ②(25,0)・(0,30)・(−20,15)・(45,±45) の止めで印3つの重心が
point_to_screen ±0.1px（world＝画面と2倍）③的の4隅が画面の中で1つは辺から 0.5px 以内、的の中心は画面の
中心 ±0.1px ④(0,0) → (30,20) を30コマで動かし7コマで ±0.1px、着地の後は同じ絵 ⑤world いっぱいの白で
外は α=0、縁から 3px 内側は α=255・RGB 250 以上 ⑥screen(on=) の札が傾いた面の点 ±0.5px、固定の物は
傾きの有無で同じ画素 ⑦rect_to_screen が外接矩形 ⑧45° 超・奥行き3倍超は ValueError（tests/test_errors.py の
check_camera_tilt_*）⑨並列・部分レンダ・cold / warm が一致 ⑩camera-upscale が手前の隅で決まる。
画素は -filter_complex_threads 1 で書き出す（test_camera.py の work。CLAUDE.md §4.14）。
"""
import math

import pytest

from scriptvedit import camera as camera_mod
from scriptvedit.camera import Camera

from test_camera import (  # noqa: F401  （fixture の work・_restore_project_globals を使う）
    _alpha_centroid, _mp4_frames, _png_frames, _project, _restore_project_globals, work)


W, H = 320, 180
TILTS = [(25, 0), (0, 30), (-20, 15), (45, 45), (45, -45)]


@pytest.fixture
def dots(work):
    """印: 8x8 の不透明な白い正方形（world＝画面）と 16x16（2倍の world）、world いっぱいの白"""
    from PIL import Image
    Image.new("RGBA", (8, 8), (255, 255, 255, 255)).save("dot8.png")
    Image.new("RGBA", (16, 16), (255, 255, 255, 255)).save("dot16.png")
    Image.new("RGBA", (W, H), (255, 255, 255, 255)).save("white.png")
    Image.new("RGBA", (2 * W, 2 * H), (255, 255, 255, 255)).save("white2.png")
    Image.new("RGBA", (200, 120), (0, 0, 0, 0)).save("ghost.png")
    return work


def _centroid_near(rgba, ex, ey, r=14, size=(W, H)):
    """(ex, ey) のまわり r px の α の重心（ほかの印を拾わない）"""
    w, h = size
    sx = sy = s = 0.0
    for y in range(max(0, int(ey) - r), min(h, int(ey) + r + 1)):
        for x in range(max(0, int(ex) - r), min(w, int(ex) + r + 1)):
            a = rgba[(y * w + x) * 4 + 3]
            if a:
                sx += a * (x + 0.5)
                sy += a * (y + 0.5)
                s += a
    assert s > 0, f"印が映っていません: ({ex:.2f}, {ey:.2f})"
    return sx / s, sy / s


def _marks_body(world, pts, dot, zoom_lines, dur=1):
    """world の点 pts に印（中心）を置き、zoom_lines を足した場面のレイヤー本文"""
    half = 4 if dot == "dot8.png" else 8
    body = f"with scene('s', {dur}, size={world!r}) as sc:\n"
    for x, y in pts:
        body += (f"    Object('{dot}').show({dur}) <= move(x={x - half}/{world[0]}, "
                 f"y={y - half}/{world[1]}, anchor='topleft')\n")
    return body + zoom_lines


# --- 数値（camera.Camera）------------------------------------------------------------

def test_tilt_zero_camera_is_m1():
    """① tilt=(0, 0)・None は傾きの無いカメラと同じ状態・同じフィルタ（同じ浮動小数）"""
    def cam(tilt):
        c = Camera((640, 360), (320, 180), 10)
        kw = {} if tilt == "none" else {"tilt": tilt}
        c.add_move(5, 15, (100, 60, 420, 240), camera_mod._resolve_easing("f", "ease_in_out_cubic"),
                   3.0, **kw)
        c.add_move(20, 30, (300, 0, 620, 180), None, 0.0, **kw)
        return c
    base = cam("none")
    for t in ((0, 0), None, (0.0, -0.0)):
        c = cam(t)
        assert c.filters(3) == base.filters(3)
        assert [c.view_at(k) for k in range(35)] == [base.view_at(k) for k in range(35)]
        assert c.point_to_screen(333.3, 99.9, 12) == base.point_to_screen(333.3, 99.9, 12)


def test_target_fits_screen_and_center_is_screen_center():
    """③ 的の4隅を写した点が全部画面に入り、1つは辺から 0.5px 以内。的の中心は画面の中心 ±0.1px。
    ⑦ rect_to_screen は4隅を写した点の外接矩形"""
    for world, screen in (((640, 360), (320, 180)), ((320, 180), (320, 180)), ((1920, 1080), (1280, 720))):
        sx = world[0] / 640
        for tilt in TILTS + [(-35, -10), (10, 44)]:
            for rect in ((100 * sx, 60 * sx, 420 * sx, 240 * sx), (50 * sx, 150 * sx, 90 * sx, 330 * sx)):
                cam = Camera(world, screen, 10)
                cam.add_move(0, 0, rect, None, 0.0, tilt)
                corners = [cam.point_to_screen(x, y, 0) for x in (rect[0], rect[2])
                           for y in (rect[1], rect[3])]
                Ws, Hs = screen
                for u, v in corners:
                    assert -1e-6 <= u <= Ws + 1e-6 and -1e-6 <= v <= Hs + 1e-6, (tilt, rect, (u, v))
                gap = min(min(u, Ws - u, v, Hs - v) for u, v in corners)
                assert gap <= 0.5, (tilt, rect, gap)
                cx, cy = cam.point_to_screen((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2, 0)
                assert abs(cx - Ws / 2) <= 0.1 and abs(cy - Hs / 2) <= 0.1
                xs, ys = [p[0] for p in corners], [p[1] for p in corners]
                assert cam.rect_to_screen(rect, 0) == (min(xs), min(ys), max(xs), max(ys))


def test_perspective_corners_match_point_to_screen():
    """perspective に書く4隅（出力の隅の添字 → world の添字）を point_to_screen で戻すと画面の隅"""
    cam = Camera((640, 360), (320, 180), 10)
    cam.add_move(0, 0, (100, 60, 420, 240), None, 0.0, (-20, 15))
    state = cam._moves[0].b
    pad = camera_mod._PAD
    coefs = cam._coefs(pad)
    for i in range(0, 8, 2):
        (_, su, sv, b), (_, _, _, _) = coefs[i], coefs[i + 1]
        x = cam._corner(state, "x", su, sv, b) - b
        y = cam._corner(state, "y", su, sv, b) - b
        u, v = cam.point_to_screen(x, y, 0)
        assert abs(u - (su + 0.5) * W) < 1e-9 and abs(v - (sv * W / H + 0.5) * H) < 1e-9


def test_tilt_interpolates_linearly_and_none_keeps_previous():
    cam = Camera((640, 360), (320, 180), 10)
    cam.add_move(0, 30, (100, 60, 420, 240), None, 0.0, (30, 20))
    assert cam.tilt_at(0) == (0.0, 0.0) and cam.tilt_at(30) == (30.0, 20.0)
    assert cam.tilt_at(15) == (15.0, 10.0)
    cam.add_move(40, 50, (200, 60, 520, 240), None, 0.0)   # None: 前の傾きのまま
    assert cam.tilt_at(45) == (30.0, 20.0)
    cam.add_move(60, 60, (200, 60, 520, 240), None, 0.0, (0, 0))
    assert cam.tilt_at(60) == (0.0, 0.0)
    assert cam.moves() == [[0, 30], [40, 50], [60, 60]]
    # 傾けば pad と crop が必ず付く（見る範囲が world の中でも）
    f = cam.filters(0)
    assert f[0].startswith("pad=644:364:2:2") and "crop=640:360:2:2" in f
    # 角度が動く間の式は st / ld（ラジアン6桁）。角度が動かない間は幅の1次式（三角関数を書かない）
    p = next(x for x in f if x.startswith("perspective="))
    assert "st(3,0+0.523599*ld(1))" in p and "isnan(st(5," in p


def test_zoom_at_is_near_corner_jacobian():
    """⑩ の数: 傾いたカメラの倍率は手前の隅の倍率（world → 画面の写像の大きい方の特異値）。
    画面の4隅の world の点で、point_to_screen の差分から求めた値と一致する"""
    cam = Camera((640, 360), (320, 180), 10)
    cam.add_move(0, 0, (100, 60, 100 + 320 / 1.4, 70), None, 0.0, (30, 0))
    cx, cy, vw = cam.view_at(0)
    assert abs(320 / vw - 1.4) < 1e-9                  # 中心の倍率は傾きなしと同じ 1.4
    best = 0.0
    for su, sv in cam._screen_corners():
        ax, ay = camera_mod._plane_coef(30.0, 0.0, su, sv)
        x, y = cx + vw * ax, cy + vw * ay
        eps = 1e-4
        p0 = cam.point_to_screen(x, y, 0)
        px = cam.point_to_screen(x + eps, y, 0)
        py = cam.point_to_screen(x, y + eps, 0)
        j = [[(px[0] - p0[0]) / eps, (py[0] - p0[0]) / eps], [(px[1] - p0[1]) / eps, (py[1] - p0[1]) / eps]]
        tr = sum(v * v for row in j for v in row)
        det = j[0][0] * j[1][1] - j[0][1] * j[1][0]
        best = max(best, math.sqrt((tr + math.sqrt(tr * tr - 4 * det * det)) / 2))
    assert abs(cam.zoom_at(0) - best) < 1e-4 and cam.zoom_at(0) > 1.6


def test_depth_limit():
    """⑧ の数: 16:9 では (45, 45) でも 3 倍以下。縦長の画面の (45, 45) は超える"""
    wide = Camera((320, 180), (320, 180), 10)
    wide.add_move(0, 0, (0, 0, 320, 180), None, 0.0, (45, 45))
    wide.check_depth("s")
    tall = Camera((180, 320), (180, 320), 10)
    tall.add_move(0, 10, (0, 0, 180, 320), None, 0.0, (45, 45))
    with pytest.raises(ValueError, match="奥行き"):
        tall.check_depth("s")



def test_depth_limit_checks_inside_of_move(monkeypatch):
    """⑧ の刻み: 両端の傾きは 3 倍以下で、動く間の途中だけが超える動きも ValueError
    （_depth_max を差し替えて途中の角度だけを超えさせる）"""
    cam = Camera((320, 180), (320, 180), 10)
    cam.add_move(0, 0, (0, 0, 320, 180), None, 0.0, (0, 0))
    cam.add_move(0, 10, (0, 0, 320, 180), None, 0.0, (30, 0))
    cam.check_depth("s")
    seen = []

    def fake(self, yaw, pitch):
        seen.append(yaw)
        return 5.0 if 10 < yaw < 20 else 1.0
    monkeypatch.setattr(Camera, "_depth_max", fake)
    with pytest.raises(ValueError, match="奥行き"):
        cam.check_depth("s")
    assert any(10 < y < 20 for y in seen)


# --- コマンド -------------------------------------------------------------------------

def test_tilt_zero_project_is_byte_identical(dots):
    """① tilt=(0, 0)・None だけの Project は M1 と同じコマンド（dry_run の main と cache）"""
    body = ("with scene('s', 3, size=(640, 360)) as sc:\n"
            "    a = Object('big.png').show(3) <= (move(x=0.4, y=0.5) & fade(lambda u: u))\n"
            "    m = Object('mark.png').show(1)\n"
            "    m @ 1\n"
            "    sc.screen(m, on=(a, (50, 30)))\n"
            "    sc.zoom(a, 0.5, dur=1{t})\n"
            "    sc.zoom(None, land=2.8, dur=0.5{t})\n")
    outs = []
    for i, t in enumerate(("", ", tilt=(0, 0)", ", tilt=None")):
        outs.append(_project(body.format(t=t), name=f"z{i}.py").render("out.mp4", dry_run=True))
    assert outs[0] == outs[1] == outs[2]


# --- 実レンダ（画素）-------------------------------------------------------------------

@pytest.mark.parametrize("world", [(W, H), (2 * W, 2 * H)])
@pytest.mark.parametrize("tilt", TILTS)
def test_static_tilt_mark_centroids(dots, world, tilt):
    """② 傾けた止めで印3つの重心が point_to_screen ±0.1px（world＝画面と2倍）"""
    s = world[0] / W
    pts = [(100 * s, 60 * s), (200 * s, 70 * s), (150 * s, 120 * s)]
    dot = "dot8.png" if s == 1 else "dot16.png"
    p = _project(_marks_body(world, pts, dot,
                             f"    sc.zoom(({40 * s}, {30 * s}, {280 * s}, {150 * s}), 0, dur=0, "
                             f"tilt={tilt!r})\n"))
    p.render("out.png")
    cam = p._scenes[0]._cam
    fr = _png_frames("out")[3]
    for x, y in pts:
        ex, ey = cam.point_to_screen(x, y, 3)
        cx, cy = _centroid_near(fr, ex, ey)
        assert abs(cx - ex) <= 0.1 and abs(cy - ey) <= 0.1, (tilt, (x, y), (cx, cy), (ex, ey))


def test_moving_tilt_mark_centroids_and_landing_holds(dots):
    """④ (0, 0) → (30, 20) を 30 コマで動かし、7 コマ目で印の重心が ±0.1px。着地の後は同じ絵"""
    pts = [(260, 150), (380, 170), (320, 230)]
    p = _project(_marks_body((640, 360), pts, "dot16.png",
                             "    sc.zoom((160, 90, 480, 270), 0.5, dur=3, tilt=(30, 20))\n", dur=4))
    p.render("out.png")
    cam = p._scenes[0]._cam
    assert cam.moves() == [[5, 35]]
    f = _png_frames("out")
    # 動きの中のコマを 7 つ以上（5 コマおき）と着地のコマで見る
    for k in (*range(5, 36, 5), 12, 33):
        for x, y in pts:
            ex, ey = cam.point_to_screen(x, y, k)
            cx, cy = _centroid_near(f[k], ex, ey)
            assert abs(cx - ex) <= 0.1 and abs(cy - ey) <= 0.1, (k, (x, y), (cx, cy), (ex, ey))
    assert all(f[k] == f[35] for k in range(35, 40))
    assert f[34] != f[35]


@pytest.mark.parametrize("world, img", [((W, H), "white.png"), ((2 * W, 2 * H), "white2.png")])
def test_white_world_alpha_outside_and_inside(dots, world, img):
    """⑤ world いっぱいの白: 写した world の外（縁から 2px より外）は α=0、縁から 3px 内側は α=255・RGB 250 以上"""
    p = _project(f"with scene('s', 1, size={world!r}) as sc:\n"
                 f"    Object('{img}').show(1)\n"
                 "    sc.zoom(None, 0, dur=0, tilt=(30, 20))\n")
    p.render("out.png")
    cam = p._scenes[0]._cam
    quad = [cam.point_to_screen(x, y, 0) for x, y in
            ((0, 0), (world[0], 0), (world[0], world[1]), (0, world[1]))]

    def signed(px, py):
        # 凸な四角形の辺までの符号つき距離（内側が正）。向きは面積の符号でそろえる
        area = sum(quad[i][0] * quad[i - 1][1] - quad[i - 1][0] * quad[i][1] for i in range(4))
        d = math.inf
        for i in range(4):
            (x0, y0), (x1, y1) = quad[i], quad[(i + 1) % 4]
            ex, ey = x1 - x0, y1 - y0
            c = ((px - x0) * ey - (py - y0) * ex) / math.hypot(ex, ey)
            d = min(d, c if area > 0 else -c)
        return d
    fr = _png_frames("out")[0]
    n_in = n_out = 0
    for y in range(H):
        for x in range(W):
            d = signed(x + 0.5, y + 0.5)
            r, g, b, a = fr[(y * W + x) * 4:(y * W + x) * 4 + 4]
            if d < -2:
                assert a == 0, ((x, y), d, a)
                n_out += 1
            elif d > 3:
                assert a == 255 and min(r, g, b) >= 250, ((x, y), d, (r, g, b, a))
                n_in += 1
    assert n_in > 1000 and n_out > 1000


def test_screen_on_tilted_plane_and_fixed_same(dots):
    """⑥ screen(on=) の札が傾いた面の点 ±0.5px。固定の物は傾きの有無で同じ画素"""
    pin = ("    lab = Object('mark.png').show(1)\n"
           "    lab @ 1\n"
           "    sc.screen(lab, on=(g, (150, 40)))\n")
    p = _project("with scene('s', 2, size=(640, 360)) as sc:\n"
                 "    g = Object('ghost.png').show(2) <= move(x=0.4, y=0.45)\n" + pin
                 + "    sc.zoom((g, (0, 0, 200, 120)), 0.2, dur=0.5, tilt=(-25, 15))\n")
    p.render("pin.png")
    cam, head = p._scenes[0]._cam, p._scenes[0]._head_frame
    from scriptvedit.filters.video import _member_box
    g = next(o for o in p.objects if getattr(o, "source", "") == "ghost.png")
    box, scale, _ = _member_box(g, (640, 360))
    ex, ey = cam.point_to_screen(box[0] + 150 * scale[0], box[1] + 40 * scale[1], 10 - head)
    cx, cy = _alpha_centroid(_png_frames("pin")[12])
    assert abs(cx - ex) <= 0.5 and abs(cy - ey) <= 0.5, ((cx, cy), (ex, ey))
    # 固定の物（screen した印・字幕）は傾きの有無で同じ画素（メンバーは透明な形だけ）
    try:
        from scriptvedit.text import _resolve_font
        _resolve_font(None)
        cap = ("    t = text('字幕', x=0.5, y=0.8, size=24, color='white')\n"
               "    t.time(2)\n")
    except FileNotFoundError:
        cap = ""   # 日本語フォントが無い環境では字幕を除いて比べる
    fixed = ("    s = Object('mark.png').show(2) <= move(x=0.2, y=0.3)\n" + cap)
    for i, tilt in enumerate(((0, 0), (35, -20))):
        _project("with scene('s', 2, size=(640, 360)) as sc:\n"
                 "    g = Object('ghost.png').show(2) <= move(x=0.5, y=0.5)\n"
                 + fixed + f"    sc.screen(s)\n    sc.zoom(g, 0.2, dur=1, tilt={tilt!r})\n",
                 name=f"fx{i}.py").render(f"fx{i}.png")
    assert _png_frames("fx0") == _png_frames("fx1")


_MOVE_BODY = ("with scene('s', 3, size=(640, 360)) as sc:\n"
              "    Object('big.png').show(3) <= move(x=0.4, y=0.5)\n"
              "    Object('disc.png').show(3) <= move(x=0.7, y=0.3)\n"
              "    sc.zoom((100, 60, 420, 240), 0.3, dur=1.2, tilt=(-20, 12))\n"
              "    sc.zoom((200, 60, 520, 240), 1.6, dur=0.6)\n"
              "    sc.zoom(None, land=2.8, dur=0.5, tilt=(0, 0))\n")


def test_partial_render_and_cold_warm(dots):
    """⑨ 部分レンダ＝全編の同じコマ。cold / warm の dry_run が同じ"""
    p = _project(_MOVE_BODY)
    cold = p.render("full.png", dry_run=True)
    p.render("full.png")
    warm = p.render("full.png", dry_run=True)
    assert cold == warm
    _project(_MOVE_BODY, name="part.py").render("part.png", start=0.5, end=2.0)
    full, part = _png_frames("full"), _png_frames("part")
    assert len(part) == 15
    assert part == full[5:20]


def test_parallel_matches_single(dots):
    """⑨ 並列レンダ＝1本レンダ（既存の画素テストと同じ許し方: 可逆で書き出して各チャンネル差 2 以内）"""
    for name, out, kw in (("layer.py", "single.mp4", {}), ("par.py", "par.mp4", {"parallel": 2})):
        p = _project(_MOVE_BODY, name=name)
        p._encoder_args = ["-preset", "ultrafast", "-qp", "0"]
        p.render(out, **kw)
    a, b = _mp4_frames("single.mp4"), _mp4_frames("par.mp4")
    assert len(a) == len(b) == 30
    assert max(max(abs(x - y) for x, y in zip(fa, fb)) for fa, fb in zip(a, b)) <= 2


def test_camera_upscale_decided_by_near_corner(work):
    """⑩ 中心の倍率が 1.4 倍の寄りでも、傾けば手前の隅（約 1.68 倍）で camera-upscale が出る"""
    import scriptvedit.audit as A

    def found(tilt):
        p = _project("with scene('s', 2, size=(640, 360)) as sc:\n"
                     "    g = Object('big.png').show(2)\n"
                     f"    sc.zoom((100, 60, {100 + 320 / 1.4!r}, 70), 0.5, dur=0.5, tilt={tilt!r})\n",
                     name=f"up{abs(hash(tilt))}.py")
        p.render("out.mp4", dry_run=True)
        return p, [f for f in A.audit_project(p) if f["code"] == "camera-upscale"]
    _, none = found((0, 0))
    assert not none
    p, hit = found((30, 0))
    assert hit and abs(hit[0]["data"]["zoom"] - round(p._scenes[0]._cam.zoom_at(10), 4)) < 1e-9
    assert hit[0]["data"]["zoom"] > 1.6
