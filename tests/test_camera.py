# -*- coding: utf-8 -*-
"""カメラつきの場面（scene の size・zoom・screen。scene M1）のテスト。

- camera.Camera の数値（範囲・補間・写す・フィルタの形）
- コマンド: カメラの無い場面は今までと同じグラフ・固定の物の重なり順・並列チャンクの枝
- dry_run: cold / warm で同じ・text_image を的にした main が dry_run と実レンダで同じ・
  world ≠ 画面で blur_background_fill を焼いたメンバーの鍵が分かれる
- 実レンダ（PNG 連番 / mp4）: ①world＝画面の全体の止めが場面なしと各チャンネル差 2 以内
  ②2倍の world の2倍寄りで印の重心 ±0.1px ③land 以降は同じ絵・直前は違う
  ④字幕と screen の物はカメラの有無で同じ画素 ⑤perspective の enable の有無で全コマ一致
  ⑥白地に白い物の縁が 250 以上 ⑦部分レンダ＝全編の同じコマ ⑧並列＝1本レンダ
- scene M2 の見本: 語の 0.7 秒前に寄り終える（実エンジンの VOICEVOX か __cache__/tts の控え）
"""
import glob
import os
import shutil
import subprocess

import pytest

from scriptvedit import Project
from scriptvedit import camera as camera_mod
from scriptvedit.camera import Camera
from scriptvedit.context import _exec_stack, activate, current_project


W, H, FPS = 320, 180, 10
WORLD2 = (640, 360)


@pytest.fixture(autouse=True)
def _restore_project_globals():
    old_current = current_project()
    old_stack = list(_exec_stack)
    activate(None)
    _exec_stack[:] = []
    try:
        yield
    finally:
        activate(old_current)
        _exec_stack[:] = old_stack


def _need_ffmpeg():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg / ffprobe が無い環境")


@pytest.fixture
def work(tmp_path, monkeypatch):
    """素材・生成物・レイヤーをテスト専用ディレクトリへ閉じ込める（__cache__ も tmp の下）"""
    _need_ffmpeg()
    image = pytest.importorskip("PIL.Image", reason="Pillow が無い環境")
    draw = pytest.importorskip("PIL.ImageDraw", reason="Pillow が無い環境")
    monkeypatch.chdir(tmp_path)
    # 印: 20x20 の不透明な白い正方形
    image.new("RGBA", (20, 20), (255, 255, 255, 255)).save("mark.png")
    # 色の帯（左右で色が違う）
    big = image.new("RGBA", (200, 120), (40, 90, 200, 255))
    draw.Draw(big).rectangle((100, 0, 199, 119), fill=(220, 120, 30, 255))
    big.save("big.png")
    # 縁がにじんだ白い円（4倍で描いて縮める）
    disc = image.new("RGBA", (240, 240), (255, 255, 255, 0))
    draw.Draw(disc).ellipse((8, 8, 231, 231), fill=(255, 255, 255, 255))
    disc.resize((60, 60), image.LANCZOS).save("disc.png")
    # α を持つ下地（連番 PNG の透明な背景）への overlay は、FFmpeg 8 のスライスの並列で
    # 色差の境目の画素が 1〜2 階調揺れる（同じ入力のコマが別の値になる。カメラに依らない）。
    # 画素を厳密に比べるため、テストの ffmpeg はフィルタを1スレッドで走らせる
    import scriptvedit.parallel as parallel_mod
    import scriptvedit.project as project_mod
    for mod in (project_mod, parallel_mod):
        orig = mod._run_ffmpeg

        def run(cmd, *a, _orig=orig, **k):
            cmd = list(cmd)
            cmd[1:1] = ["-filter_complex_threads", "1"]
            return _orig(cmd, *a, **k)
        monkeypatch.setattr(mod, "_run_ffmpeg", run)
    return tmp_path


def _project(body, *, name="layer.py", bg="black", duration=None, fps=FPS, size=(W, H)):
    path = os.path.abspath(name)
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("from scriptvedit import *\n" + body)
    p = Project()
    cfg = dict(width=size[0], height=size[1], fps=fps, background_color=bg)
    if duration is not None:
        cfg["duration"] = duration
    p.configure(**cfg)
    p.layer(path)
    return p


def _png_frames(prefix):
    """連番 PNG（prefix_%05d.png）を RGBA のバイト列の list で返す"""
    from PIL import Image
    files = sorted(glob.glob(f"{prefix}_*.png"))
    assert files, f"連番 PNG がありません: {prefix}"
    return [Image.open(f).convert("RGBA").tobytes() for f in files]


def _mp4_frames(path, size=(W, H)):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        check=True, capture_output=True, timeout=120).stdout
    n = size[0] * size[1] * 3
    return [raw[i:i + n] for i in range(0, len(raw), n)]


def _alpha_centroid(rgba, size=(W, H)):
    w = size[0]
    sx = sy = s = 0.0
    for i in range(3, len(rgba), 4):
        a = rgba[i]
        if a:
            px = (i // 4) % w
            py = (i // 4) // w
            sx += a * (px + 0.5)
            sy += a * (py + 0.5)
            s += a
    assert s > 0, "印が映っていません"
    return sx / s, sy / s


def _max_rgba_diff(a, b):
    """α を掛けた RGB と α の各チャンネルの差の最大（見える色で比べる。α の小さい縁の画素は
    まっすぐな色が丸めで大きく揺れるので、α を掛けてから比べる）"""
    m = 0
    for i in range(0, len(a), 4):
        aa, ab = a[i + 3], b[i + 3]
        m = max(m, abs(aa - ab))
        for k in range(3):
            d = abs(round(a[i + k] * aa / 255) - round(b[i + k] * ab / 255))
            if d > m:
                m = d
    return m


# --- camera.Camera の数値 -------------------------------------------------------

def test_camera_view_and_interpolation():
    cam = Camera((640, 360), (320, 180), 10)
    # 最初の画は world 全体
    assert cam.view_at(0) == (320.0, 180.0, 640.0)
    # 縦長の矩形は高さで決まる（画面の縦横比で含む最小）
    assert cam.view_of((0, 0, 100, 180)) == (50.0, 90.0, 320.0)
    cam.add_move(10, 20, (160, 90, 480, 270), None, 0)
    assert cam.view_at(9) == (320.0, 180.0, 640.0)
    assert cam.view_at(20) == (320.0, 180.0, 320.0)
    assert cam.view_at(99) == (320.0, 180.0, 320.0)
    # 幅は等比（線形の進行度 0.5 で幾何平均）
    assert abs(cam.view_at(15)[2] - (640 * 320) ** 0.5) < 1e-9
    # 流し（幅が同じ）は中心が線形
    cam.add_move(30, 40, (320, 90, 640, 270), None, 0)
    cx, cy, vw = cam.view_at(35)
    assert (cx, cy, vw) == (400.0, 180.0, 320.0)
    assert cam.moves() == [[10, 20], [30, 40]]
    assert cam.min_zoom() == 0.5 and cam.max_zoom() == 1.0
    # world の点 → 画面
    assert cam.point_to_screen(320, 180, 20) == (160.0, 90.0)
    assert cam.rect_to_screen((160, 90, 480, 270), 20) == (0.0, 0.0, 320.0, 180.0)


def test_camera_filters_shape():
    # world＝画面・動き無し: フィルタ無し（カメラの絵が要らない）
    assert Camera((320, 180), (320, 180), 10).filters(0) == []
    # world が画面の2倍・動き無し: 縮めるだけ（premultiply で挟む。perspective は要らない）
    assert Camera((640, 360), (320, 180), 10).filters(0) == [
        "premultiply=inplace=1", "scale=320:180", "unpremultiply=inplace=1"]
    # 縦横比の違う world: 全体を映すと world を出るので pad・crop・perspective
    f = Camera((640, 180), (320, 180), 10).filters(0)
    assert f[0] == "pad=644:184:2:2:color=black@0" and f[-2:] == [
        "scale=320:180", "unpremultiply=inplace=1"]
    assert f[2].startswith("perspective=") and "crop=640:180:2:2" in f
    # 恒等の止め（world 全体）は enable で切る。in は枝の頭で 1、n は 0
    cam = Camera((640, 360), (320, 180), 10)
    cam.add_move(10, 20, (160, 90, 480, 270), None, 0)
    p = cam.filters(3)[1]
    assert "eval=frame" in p and "sense=source" in p and "interpolation=cubic" in p
    assert "(in+2)" in p and p.endswith(":enable='gte(n,7)'")
    camera_mod._ENABLE_CUT = False
    try:
        assert "enable=" not in cam.filters(3)[1]
    finally:
        camera_mod._ENABLE_CUT = True


# --- コマンド -------------------------------------------------------------------

def _dry_main(p, out="out.mp4", **kw):
    return " ".join(p.render(out, dry_run=True, **kw)["main"])


def test_scene_without_camera_is_unchanged(work):
    """size も zoom も無い scene は今までと同じグラフ（world の枝を作らない）"""
    p = _project("with scene('s', 2):\n"
                 "    Object('big.png').show(2) <= move(x=0.4, y=0.5)\n")
    main = _dry_main(p)
    assert "scw" not in main and "perspective" not in main and "format=gbrp" not in main
    assert p._cam_roles == {}


def test_fixed_objects_go_above_scene_image(work):
    """固定の物（screen・drawtext）は場面の画の上に作った順。メンバーは format=gbrp で world へ"""
    p = _project("with scene('s', 2, size=(640, 360)) as sc:\n"
                 "    a = Object('big.png').show(2)\n"
                 "    s = Object('mark.png').show(2) <= move(x=0.1, y=0.1)\n"
                 "    sc.screen(s)\n"
                 "    b = Object('disc.png').show(2) <= move(x=0.8, y=0.8)\n"
                 "    sc.zoom((0, 0, 320, 180), 0.5, dur=1)\n")
    main = _dry_main(p)
    # 入力: 1=big 2=mark（固定） 3=disc。場面の画は一番上のメンバー（3）の位置で1枚、固定の物はその上
    assert main.index("[scw3]") < main.index("[v1]") < main.index("[v3]") < main.index("[scv3]")
    assert main.index("[scv3]") < main.index("[v2]")
    assert "[scv3][obj2]overlay" in main
    assert "[scw3][obj1]overlay=" in main and ":format=gbrp:" in main.split("[v1]")[0]
    roles = {o.source: r for o, r in ((o, p._cam_roles.get(id(o))) for o in p.objects
                                      if hasattr(o, "source"))}
    assert roles["mark.png"][1] == "fixed" and roles["disc.png"][1] == "member"


def test_parallel_chunk_has_scene_branch(work):
    """並列チャンクの枝は最初のコマ K（チャンクの頭との大きい方）から。F = K − 場面の頭"""
    from scriptvedit.parallel import _build_chunk_ffmpeg_cmd
    p = _project("with scene('s', 3, size=(640, 360)) as sc:\n"
                 "    a = Object('big.png').show(3)\n"
                 "    sc.zoom((0, 0, 320, 180), 1, dur=1)\n")
    p.render("out.mp4", dry_run=True)
    cmd = " ".join(_build_chunk_ffmpeg_cmd(p, "c.mp4", 15, 30, 1))
    assert "setpts=PTS+15[scw1]" in cmd
    # 場面の頭は 0 コマ: in−1+F = in−1+15
    assert "(in+14)" in cmd
    # 恒等の止め（場面の頭からのコマ 10 より前）は n で切る: n = k − F
    assert ":enable='gte(n,-5)'" in cmd


# --- 鍵・dry_run ----------------------------------------------------------------

def test_blur_background_fill_key_follows_world(work):
    """world ≠ 画面で blur_background_fill を焼いたメンバーの鍵が分かれる（world＝画面は同じ鍵）。

    blur_background_fill は compute(duration=) で焼く（チェックポイントの対象外の Effect）。
    チェックポイント（fade）の鍵の pctx も同じく重ねる先の寸法になる。
    """
    def keys(size):
        sz = f", size={size}" if size else ""
        p = _project(f"with scene('s', 2{sz}):\n"
                     "    o = Object('big.png') <= blur_background_fill(blur=8)\n"
                     "    o.compute(duration=2)\n"
                     "    o.show(2)\n"
                     "    Object('disc.png').show(2) <= fade(lambda u: u)\n")
        res = p.render("out.mp4", dry_run=True)
        comp = {k: v for k, v in res["cache"].items() if "compute" in k}
        cps = {k: v for k, v in res["cache"].items() if "checkpoint" in k}
        assert comp and cps
        return comp, cps
    plain = keys(None)
    same = keys((W, H))
    wide = keys(WORLD2)
    for a, b, c in zip(plain, same, wide):
        assert set(a) == set(b)
        assert not (set(a) & set(c))
    assert any("scale=640:360" in " ".join(c) for c in wide[0].values())
    assert any("scale=320:180" in " ".join(c) for c in plain[0].values())


def test_member_rect_target_rejects_resizing_effects(work):
    """メンバーの中の矩形の的は、scale 以外で寸法を変える Effect（outline など）があれば止める。

    outline は箱を縁の分だけ広げるので、矩形を箱の倍率で写すと拡大されたうえに縁の分ずれる
    （100x60 の的 (0,0,100,60) の見る幅が 106.67 → 142.22 になった）。メンバーそのものの的は
    縁を含んだ箱で写すだけなので受ける。
    """
    from PIL import Image
    Image.new("RGBA", (100, 60), (255, 255, 255, 255)).save("card.png")

    def view_width(effects, target):
        p = _project("with scene('s', 2, size=(640, 360)) as sc:\n"
                     f"    c = Object('card.png').show(2) <= {effects}\n"
                     f"    sc.zoom({target}, 0, dur=0)\n")
        p.render("out.mp4", dry_run=True)
        return p._scenes[0]._cam.view_at(5)[2]

    plain = view_width("move(x=0.5, y=0.5)", "(c, (0, 0, 100, 60))")
    assert abs(plain - 320 / 3) < 1e-6
    # scale だけならメンバーの画素の倍率で写す（2倍の矩形 = 見る幅も2倍）
    scaled = view_width("(move(x=0.5, y=0.5) & scale(2))", "(c, (0, 0, 100, 60))")
    assert abs(scaled - 2 * 320 / 3) < 1e-6
    with pytest.raises(ValueError, match="outline"):
        view_width("(move(x=0.5, y=0.5) & outline(width=10))", "(c, (0, 0, 100, 60))")
    # メンバーそのものの的は受ける（縁を含んだ箱）
    edged = view_width("(move(x=0.5, y=0.5) & outline(width=10))", "c")
    assert edged > plain
    # scale と縁を一緒に持つメンバーも縁を含んだ箱（scale の有無で箱の決め方を変えない）
    scaled_only = view_width("(move(x=0.5, y=0.5) & scale(2))", "c")
    scaled_edged = view_width("(move(x=0.5, y=0.5) & scale(2) & outline(width=10))", "c")
    assert scaled_edged > scaled_only


def test_cold_warm_dry_run_and_text_image_target(work, monkeypatch):
    """cold / warm の dry_run が同じ。text_image を的にした main が dry_run と実レンダで同じ"""
    try:
        from scriptvedit.text import _resolve_font
        _resolve_font(None)
    except FileNotFoundError as e:
        pytest.skip(f"日本語フォントが無い環境: {str(e).splitlines()[0]}")
    body = ("with scene('s', 2, size=(640, 360)) as sc:\n"
            "    Object('big.png').show(2) <= (move(x=0.3, y=0.4) & fade(lambda u: u))\n"
            "    lab = text_image('札', size=40).show(2) <= move(x=0.7, y=0.6)\n"
            "    cap = text('字幕', x=0.5, y=0.9, size=20, color='white')\n"
            "    cap.time(2)\n"
            "    sc.zoom(lab, 0.5, dur=1, margin=10)\n")
    p = _project(body)
    cold = p.render("out.mp4", dry_run=True)
    from scriptvedit import project as project_mod
    seen = []
    orig = project_mod.Project._run_main_ffmpeg

    def capture(self, cmd, output_path, timeout):
        seen.append(list(cmd))
        return orig(self, cmd, output_path, timeout)
    monkeypatch.setattr(project_mod.Project, "_run_main_ffmpeg", capture)
    p.render("out.mp4")
    warm = p.render("out.mp4", dry_run=True)
    assert cold == warm
    from scriptvedit.ffmpeg import _normalize_ffmpeg_cmd
    assert _normalize_ffmpeg_cmd(seen[0])[:-1] == cold["main"][:-1]
    assert "perspective=" in " ".join(cold["main"])


# --- 実レンダ（画素）-------------------------------------------------------------

def test_world_equals_screen_static_matches_no_scene(work):
    """① world＝画面の全体の止めは、場面なしと各チャンネル差 2 以内。

    メンバーどうしは重ねない（world の中は RGB で重ねてから色差を間引くので、重なった縁の
    2x2 の色差は、場面なし（重ねるたびに yuv420 へ間引く）と 3 階調ほど違いうる）。
    """
    obj = ("    Object('big.png').show(2) <= move(x=0.4, y=0.5)\n"
           "    Object('disc.png').show(2) <= move(x=0.85, y=0.25)\n")
    _project("with scene('s', 2, size=(320, 180)) as sc:\n" + obj
             + "    sc.zoom(None, 0, dur=0)\n").render("cam.png")
    _project("with scene('s', 2):\n" + obj, name="plain.py").render("plain.png")
    a, b = _png_frames("cam"), _png_frames("plain")
    assert len(a) == len(b) == 20
    assert max(_max_rgba_diff(x, y) for x, y in zip(a, b)) <= 2


@pytest.mark.parametrize("rect", [(160, 90, 480, 270), (150.5, 85.25, 470.5, 265.25)])
def test_zoom_2x_mark_centroid(work, rect):
    """② 2倍の world の2倍寄りで印の重心が point_to_screen ±0.1px"""
    p = _project("with scene('s', 1, size=(640, 360)) as sc:\n"
                 "    Object('mark.png').show(1) <= move(x=300/640, y=160/360, anchor='topleft')\n"
                 f"    sc.zoom({rect!r}, 0, dur=0)\n")
    p.render("out.png")
    cam = p._scenes[0]._cam
    ex, ey = cam.point_to_screen(310, 170, 5)
    cx, cy = _alpha_centroid(_png_frames("out")[5])
    assert abs(cx - ex) <= 0.1 and abs(cy - ey) <= 0.1, ((cx, cy), (ex, ey))


def test_land_frames_hold(work):
    """③ land 以降は同じ絵・直前は違う"""
    p = _project("with scene('s', 2, size=(640, 360)) as sc:\n"
                 "    Object('big.png').show(2) <= move(x=0.5, y=0.5)\n"
                 "    sc.zoom((200, 120, 440, 255), land=1.5, dur=1)\n")
    p.render("out.png")
    f = _png_frames("out")
    assert p._scenes[0]._cam.moves() == [[5, 15]]
    assert all(f[k] == f[15] for k in range(15, 20))
    assert f[14] != f[15]
    assert f[0] == f[4] and f[4] != f[6]


def test_fixed_objects_same_pixels_with_and_without_camera(work):
    """④ 字幕と screen の物はカメラの有無で同じ画素（メンバーは画面の外へ寄せる）"""
    try:
        from scriptvedit.text import _resolve_font
        _resolve_font(None)
    except FileNotFoundError as e:
        pytest.skip(f"日本語フォントが無い環境: {str(e).splitlines()[0]}")
    fixed = ("    s = Object('mark.png').show(2) <= move(x=0.2, y=0.3)\n"
             "    t = text('字幕', x=0.5, y=0.8, size=24, color='white')\n"
             "    t.time(2)\n")
    _project("with scene('s', 2, size=(640, 360)) as sc:\n"
             "    Object('big.png').show(2) <= move(x=0.9, y=0.9)\n"
             + fixed + "    sc.screen(s)\n    sc.zoom((0, 0, 320, 180), 0, dur=0)\n"
             ).render("cam.png")
    _project("with scene('s', 2):\n" + fixed, name="plain.py").render("plain.png")
    assert _png_frames("cam") == _png_frames("plain")


def test_enable_cut_does_not_change_frames(work, monkeypatch):
    """⑤ perspective の enable の有無（恒等の止めを切るか）で全コマ一致"""
    body = ("with scene('s', 2, size=(640, 360)) as sc:\n"
            "    Object('big.png').show(2) <= move(x=0.4, y=0.5)\n"
            "    sc.zoom((100, 60, 420, 240), 0.5, dur=0.5)\n"
            "    sc.zoom(None, 1.2, dur=0.3)\n")
    _project(body).render("cut.png")
    monkeypatch.setattr(camera_mod, "_ENABLE_CUT", False)
    _project(body, name="nocut.py").render("nocut.png")
    assert _png_frames("cut") == _png_frames("nocut")


def test_white_on_white_edges(work):
    """⑥ 白地に白い物（縁がにじむ）の縁が 250 以上（world の外も透明）"""
    p = _project("with scene('s', 2, size=(640, 360)) as sc:\n"
                 "    Object('disc.png').show(2) <= move(x=0.37, y=0.41)\n"
                 "    sc.zoom((200, 110, 271, 170), 0.2, dur=1.3, margin=3)\n"
                 "    sc.zoom(None, 1.6, dur=0.3, margin=50)\n", bg="white")
    p.render("out.mp4")
    for fr in _mp4_frames("out.mp4"):
        assert min(fr) >= 250


def test_partial_render_matches_full(work):
    """⑦ 部分レンダ＝全編の同じコマ"""
    body = ("with scene('s', 2, size=(640, 360)) as sc:\n"
            "    Object('big.png').show(2) <= move(x=0.4, y=0.5)\n"
            "    sc.zoom((100, 60, 420, 240), 0.3, dur=1)\n")
    _project(body).render("full.png")
    _project(body, name="part.py").render("part.png", start=0.5, end=1.5)
    full, part = _png_frames("full"), _png_frames("part")
    assert len(part) == 10
    assert part == full[5:15]


def test_parallel_matches_single(work):
    """⑧ 並列レンダ＝1本レンダ（既存の画素テストと同じ許し方: 各チャンネル差 2 以内）"""
    body = ("with scene('s', 3, size=(640, 360)) as sc:\n"
            "    Object('big.png').show(3) <= move(x=0.4, y=0.5)\n"
            "    Object('disc.png').show(3) <= move(x=0.7, y=0.3)\n"
            "    sc.zoom((100, 60, 420, 240), 0.5, dur=1.5)\n"
            "    sc.zoom(None, land=2.8, dur=0.5)\n")
    # 符号化の差（チャンクごとの x264 の判断）を除くため、可逆（qp 0）で書き出して比べる
    for name, out, kw in (("layer.py", "single.mp4", {}), ("par.py", "par.mp4", {"parallel": 2})):
        p = _project(body, name=name)
        p._encoder_args = ["-preset", "ultrafast", "-qp", "0"]
        p.render(out, **kw)
    a, b = _mp4_frames("single.mp4"), _mp4_frames("par.mp4")
    assert len(a) == len(b) == 30
    assert max(max(abs(x - y) for x, y in zip(fa, fb)) for fa, fb in zip(a, b)) <= 2


# --- scene M2: 動きの Cue と語への着地（実エンジンの見本）---------------------------

def _word_sample_layer(tmp_path, text, tag):
    """語の 0.7 秒前に寄り終え、寄り終えた所に札を出す見本（語りは VOICEVOX）"""
    path = tmp_path / f"word_{tag}.py"
    badge = os.path.abspath("assets/images/shape_badge.png").replace("\\", "/")
    dots = os.path.abspath("assets/images/shape_dots.png").replace("\\", "/")
    path.write_text(
        "from scriptvedit import *\n"
        "with scene('資料', 6, size=(640, 360)) as sc:\n"
        f"    paper = Object({badge!r}).show(6) @ 0 <= move(x=0.7, y=0.6)\n"
        "    pause.time(1.5)\n"
        f"    say = narrate({text!r}, backend='voicevox', subtitle=False)\n"
        "    mv = sc.zoom(paper, land=say.at('十二倍') - 0.7, dur=0.8, margin=20)\n"
        f"    lab = Object({dots!r}).show(1.5) @ mv.end\n",
        encoding="utf-8")
    return str(path)


def test_zoom_lands_before_word_with_voicevox(tmp_path):
    """見本: 語の 0.7 秒前に寄り終える。文を変えると着地のコマと @ mv.end の札が同じだけ動く。

    VOICEVOX（127.0.0.1:50021）で合成する。エンジンが止まっていても、__cache__/tts に
    wav と marks.json の控えがあれば通る（無ければ skip）。
    """
    _need_ffmpeg()
    from scriptvedit import tts as svtts
    got = []
    for tag, text in (("1", "売上は十二倍になった。"), ("2", "去年の売上は、十二倍になった。")):
        p = Project()
        p.configure(width=W, height=H, fps=30, background_color="black")
        p.layer(_word_sample_layer(tmp_path, text, tag))
        try:
            out = p.render(str(tmp_path / f"o{tag}.mp4"), dry_run=True)
        except ConnectionError:
            pytest.skip("VOICEVOX が無い環境（エンジンにも控え（__cache__/tts）にも届かない）")
        word = svtts.tts_marks(text, backend="voicevox").time_of("十二倍")
        sc = next(s for s in p._scenes if s.name == "資料")
        (z,) = sc._zooms
        lab = next(o for o in p.objects
                   if str(getattr(o, "source", "")).replace("\\", "/").endswith("shape_dots.png"))
        assert lab.start_time == pytest.approx(1.5 + word - 0.7, abs=1e-9)
        # 着地のコマ（場面は 0 秒から）＝ 札の最初のコマ（enable と同じ丸め）
        from scriptvedit.filters.video import _tpad_first_frame
        assert sc._head_frame + z.k1 == _tpad_first_frame(lab.start_time, 30)
        assert z.k1 - z.k0 == 24
        assert "perspective=" in " ".join(out["main"])
        got.append((word, z.k1, _tpad_first_frame(lab.start_time, 30)))
    assert got[1][0] > got[0][0]
    assert got[1][1] - got[0][1] == got[1][2] - got[0][2] > 0
