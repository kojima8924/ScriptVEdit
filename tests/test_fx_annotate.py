# -*- coding: utf-8 -*-
"""annotate()（画像の矩形に時刻つきの囲み・下線・照らし・寄り・札・隠す）のテスト。

固定すること:
  - 座標: 元の画像の px の矩形が、切り出しと枠への収め方どおりにキャンバスへ写る
    （figure.rect・figure.area）。縦横比の違う切り出しは枠の中央に置く
  - 囲み: rect の外側（pad px あけた所）にだけ描かれ、矩形の中の画素は変わらない。dur で現れる
  - 下線: 左端は動かず、右端が左から右へ伸びる（減速して止まる）
  - 照らし（focus）: 見えている範囲のうち穴の外だけが (1 − dim) 倍に暗くなり、穴の中と余白は
    変わらない。穴は次の focus の矩形へ移り、focus(None) で元の絵に戻る
  - 寄り: 寄り終えたコマは、最初からその切り出しで描いたコマとほぼ同じ。印は画像の座標に
    ついていき、矩形が見えている範囲の外へ出た印は描かない
  - 取り込み: 切り出しの全部を覆う範囲だけを持ち、倍率が小さいときは 2^-n へ縮める
  - 止まっている区間は前のコマを使い回す
  - 決定性（同じ指定なら同じ画素・同じ鍵）。画像の中身で鍵が変わり、パスでは変わらない。
    効かない値（frame の無い frame_width・focus / zoom を積む順）は鍵に入らない
  - 範囲外・形の違い（(x, y, w, h) との取り違え）・重なりの ValueError
  - 実レンダ（ffmpeg）の生成物のコマが draw_frame と画素で一致する
  - 金型 12 枚（tests/golden/annotate/。描き方を変えたら _ANNOTATE_VER を上げる。札の 2 枚は
    同梱の自作フォント svtm_block.ttf で描く）
  - doc M2: focus の形（rect・ellipse・band）と縁（feather）。穴の中は focus なしと同じ画素（移りの
    途中も）、feather の半分の距離で暗さが dim の半分、楕円の縁が真の楕円から 1px 以内で外へ単調。
    hide（矩形の外は不変・中の 1px の市松が消える・寄っても同じ範囲が隠れる）。鍵とエラー
  - doc M3: focus の blur（ピント送り）。blur つきでもどの形でも穴の中は focus なしと同じ画素、余白の α は
    0 のまま、枠線の芯は blur なしと同じ、w に合わせて3段のぼかしが単調に強まる、順に描いたコマと単独で
    描いたコマが同じ（寄り・移り・戻しの途中も）、鍵（blur=0 の明示で同じ）、エラー、cold / warm の dry_run
  - doc M1: dur=0 のカット（5つのメソッド）・zoom(land=)・名前つきの矩形（rects=・figure.rect・
    figure.rects）・underline の矩形の並び・札（label: キャンバスに収まる・寄りの間の相対位置・
    字と part の申告・順に描いたコマと単独で描いたコマの一致・鍵・置けないときの警告）

見本の画像はテストの中で Pillow の図形だけで描く「文章ページ風」の絵（フォントに依らない）。
"""
import os
import re
import shutil
import subprocess

import pytest

np = pytest.importorskip("numpy", reason="numpy が無い環境")
pytest.importorskip("cv2", reason="numpy・opencv が無い環境")
pytest.importorskip("PIL", reason="Pillow が無い環境")
from PIL import Image, ImageDraw  # noqa: E402

import scriptvedit as sv  # noqa: E402
from scriptvedit import framekit as fk  # noqa: E402
from scriptvedit import fx_annotate as A  # noqa: E402
from scriptvedit.context import _exec_stack, activate, current_project  # noqa: E402

from framekit_golden import assert_golden  # noqa: E402

_HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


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


def _dry(w=640, h=360, fps=30):
    """dry_run の Project（build しても動画を作らない。draw_frame でコマを描ける）"""
    p = sv.Project()
    p.configure(width=w, height=h, fps=fps)
    p._dry_run = True
    return p


def _page(path="page.png", w=640, h=480, seed=0):
    """文章ページ風の画像: 紺の帯（見出し）と、灰色の「文字の行」の棒・枠（図形だけ）"""
    im = Image.new("RGB", (w, h), (248, 248, 244))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, w - 1, 39), fill=(36, 58, 108))
    d.rectangle((32, 60, 300, 84), fill=(30, 30, 30))                # 見出しの行
    rng = np.random.default_rng(seed)
    for i in range(9):
        y = 110 + i * 30
        x1 = 600 - int(rng.integers(0, 160))
        d.rectangle((32, y, x1, y + 14), fill=(110, 110, 116))       # 本文の行
    d.rectangle((32, 400, 360, 460), outline=(170, 170, 170), width=2)
    d.rectangle((48, 418, 220, 440), fill=(40, 110, 70))             # コードの行（印の赤と区別する）
    im.save(path)
    return os.path.abspath(path)


def _red(img):
    """赤い画素（印）の判定（RGBA の uint8）"""
    r, g, b, a = (img[..., k].astype(int) for k in range(4))
    return (a > 40) & (r > g + 80) & (r > b + 80)


def _count_frames(o):
    """build の draw が受ける最後のコマ番号 + 1（範囲外の ValueError から求める）"""
    lo, hi = 1, 1
    while True:
        try:
            fk.draw_frame(o, hi)
        except ValueError:
            break
        lo, hi = hi, hi * 2
    while hi - lo > 1:
        mid = (lo + hi) // 2
        try:
            fk.draw_frame(o, mid)
            lo = mid
        except ValueError:
            hi = mid
    return lo + 1


# --- 座標 ---------------------------------------------------------------------------------

def test_rect_and_area_map_source_pixels_to_canvas():
    _dry()
    src = _page()
    a = A.annotate(src, size=(320, 240), margin=10)            # 640x480 → 倍率 0.5
    o = a.build()
    assert o.figure.size == (340, 260)
    assert o.figure.area(0) == (10, 10, 330, 250)
    assert o.figure.rect((100, 100, 200, 140), 0) == (60, 60, 110, 80)
    # 縦横比の違う切り出し（正方形）は枠の中央に置く
    b = A.annotate(src, size=(320, 240), margin=10, crop=(0, 0, 480, 480)).build()
    assert b.figure.area(0) == (50, 10, 290, 250)
    assert b.figure.rect((0, 0, 480, 480), 0) == (50, 10, 290, 250)


def test_box_draws_only_outside_the_rect_and_fades_in():
    _dry()
    src = _page()
    a = A.annotate(src, size=(320, 240), margin=12)
    a.box((100, 100, 300, 150), at=0.2, width=4, pad=6, dur=0.2)
    o = a.build(duration=0.6)
    base = fk.draw_frame(o, 0)
    end = fk.draw_frame(o, 17)
    x0, y0, x1, y1 = o.figure.rect((100, 100, 300, 150), 0)     # (62, 62, 162, 87)
    diff = np.any(base != end, axis=2)
    ys, xs = np.nonzero(diff)
    e = 6 + 4                                                    # pad + width
    assert xs.min() >= x0 - e - 1 and xs.max() <= x1 + e
    assert ys.min() >= y0 - e - 1 and ys.max() <= y1 + e
    # 矩形の中（pad の内側）は1画素も変わらない
    assert not diff[int(y0) - 3:int(y1) + 3, int(x0) - 3:int(x1) + 3].any()
    assert _red(end).sum() > 200
    # dur の途中は薄い（不透明度が増えていく）
    mid = fk.draw_frame(o, 9)                                    # 0.3 秒 = 半分
    ring = _red(end)
    assert 0 < np.abs(mid[ring].astype(int) - base[ring].astype(int)).mean() \
        < np.abs(end[ring].astype(int) - base[ring].astype(int)).mean()


def test_underline_grows_from_left_and_decelerates():
    _dry(fps=30)
    src = _page()
    a = A.annotate(src, size=(640, 480), margin=12)
    r = (32, 110, 500, 124)
    a.underline(r, at=0.0, dur=1.0, width=4, gap=4)
    o = a.build()
    x0, _y0, x1, y1 = o.figure.rect(r, 0)
    rights, lefts = [], []
    for i in (3, 6, 15, 24, 30):
        red = _red(fk.draw_frame(o, i))
        ys, xs = np.nonzero(red)
        assert ys.min() >= y1 + 4 - 1 and ys.max() <= y1 + 4 + 4 + 1   # gap の下に幅 4
        rights.append(xs.max())
        lefts.append(xs.min())
    assert max(lefts) - min(lefts) <= 1                               # 左端は動かない
    assert all(b > c for b, c in zip(rights[1:], rights[:-1]))        # 右へ伸びる
    assert abs(rights[-1] - (x1 + 2)) <= 1                            # 引き終わり（丸い端）
    # 減速: 前半の 0.5 秒で全長の 8 割以上を引く（ease_out_cubic で 0.875）
    assert rights[2] - x0 > 0.8 * (x1 - x0)


def test_focus_darkens_outside_hole_only():
    _dry()
    src = _page()
    hole = (32, 110, 400, 124)
    a = A.annotate(src, size=(320, 240), margin=12)
    a.focus(hole, at=0.0, dur=0.1, dim=0.5, pad=4)
    o = a.build(duration=0.3)
    plain = A.annotate(src, size=(320, 240), margin=12).build(duration=0.3)
    d = fk.draw_frame(o, 8).astype(float)
    p = fk.draw_frame(plain, 8).astype(float)
    hx0, hy0, hx1, hy1 = o.figure.rect(hole, 0)
    inner = (slice(int(hy0 - 4) + 1, int(hy1 + 4) - 1), slice(int(hx0 - 4) + 1, int(hx1 + 4) - 1))
    assert np.array_equal(d[inner], p[inner])                         # 穴の中は変わらない
    # 穴の外（見えている範囲）は半分の明るさ
    out = (slice(150, 240), slice(20, 320))
    ratio = d[out][..., :3].sum() / p[out][..., :3].sum()
    assert abs(ratio - 0.5) < 0.01
    # 余白は透明のまま
    assert d[:12, :, 3].max() == 0 and d[:, :12, 3].max() == 0


def test_focus_moves_to_next_rect_and_none_restores():
    _dry()
    src = _page()
    a = A.annotate(src, size=(320, 240), margin=12)
    a.focus((32, 110, 400, 124), at=0.0, dur=0.2)
    a.focus((32, 170, 400, 184), at=0.4, dur=0.2)
    a.focus(None, at=0.8, dur=0.2)
    o = a.build()
    plain = A.annotate(src, size=(320, 240), margin=12).build(duration=1.0)
    r2 = o.figure.rect((32, 170, 400, 184), 0)
    r1 = o.figure.rect((32, 110, 400, 124), 0)
    f_first = fk.draw_frame(o, 9).astype(float)                      # 0.3 秒: 1つ目の穴
    f_second = fk.draw_frame(o, 21).astype(float)                    # 0.7 秒: 2つ目の穴
    p = fk.draw_frame(plain, 21).astype(float)
    row1 = int((r1[1] + r1[3]) / 2)
    row2 = int((r2[1] + r2[3]) / 2)
    cx = int((r1[0] + r1[2]) / 2)
    assert np.array_equal(f_first[row1, cx], p[row1, cx])
    assert f_first[row2, cx, :3].sum() < p[row2, cx, :3].sum()
    assert np.array_equal(f_second[row2, cx], p[row2, cx])
    assert f_second[row1, cx, :3].sum() < p[row1, cx, :3].sum()
    assert np.array_equal(fk.draw_frame(o, _count_frames(o) - 1), fk.draw_frame(plain, 29))


# --- 寄り ---------------------------------------------------------------------------------

def test_zoom_end_matches_static_crop_and_marks_follow():
    _dry()
    src = _page()
    c1 = (32, 100, 352, 340)                                       # 320x240 → 倍率 1.25
    a = A.annotate(src, size=(400, 300), margin=12)
    a.box((40, 106, 200, 128), at=0.0, dur=0.1)
    a.zoom(c1, at=0.2, dur=0.5)
    o = a.build(duration=1.0)
    s = A.annotate(src, size=(400, 300), margin=12, crop=c1)
    s.box((40, 106, 200, 128), at=0.0, dur=0.1)
    st = s.build(duration=1.0)
    assert o.figure.rect((40, 106, 200, 128), 0.9) == st.figure.rect((40, 106, 200, 128), 0.9)
    z = fk.draw_frame(o, 29).astype(int)
    q = fk.draw_frame(st, 29).astype(int)
    assert np.abs(z - q).mean() < 0.05 and np.abs(z - q).max() <= 3
    # 途中は寄る前と後の間の倍率
    k_mid = (o.figure.area(0.45)[2] - o.figure.area(0.45)[0])
    assert o.figure.area(0.0)[2] - o.figure.area(0.0)[0] <= k_mid


def test_marks_outside_view_are_not_drawn():
    _dry()
    src = _page()
    a = A.annotate(src, size=(320, 240), margin=24)
    a.box((48, 418, 220, 440), at=0.0, dur=0.1)                     # コードの行（下の方）
    a.zoom((32, 40, 352, 280), at=0.2, dur=0.2)                     # 上の方へ寄る
    o = a.build(duration=0.6)
    assert _red(fk.draw_frame(o, 5)).sum() > 100                   # 寄る前は見えている
    after = fk.draw_frame(o, 17)
    # 見えている範囲の外の印は余白にも描かない（コードの行の赤だけが残らない）
    assert _red(after).sum() == 0


# --- 取り込み ---------------------------------------------------------------------------

def test_source_keeps_only_crop_region_and_shrinks_by_power_of_two(tmp_path):
    _dry()
    tall = Image.new("RGB", (400, 8000), (240, 240, 240))
    tall.save("tall.png")
    a = A.annotate("tall.png", size=(400, 300), crop=(0, 4000, 400, 4300))
    o = a.build()
    r = A._Renderer(os.path.abspath("tall.png"), a._spec(), o.figure.size)
    assert r.f == 1.0 and r.src.shape[0] <= 300 + 4 and r.src.shape[1] == 400
    # 一番寄っても 0.3 倍 → 1/2 に縮めて持つ（残りの 0.6 倍は blit が縮める）
    big = Image.new("RGB", (2000, 1500), (240, 240, 240))
    big.save("big.png")
    b = A.annotate("big.png", size=(600, 450))
    r = A._Renderer(os.path.abspath("big.png"), b._spec(), (648, 498))
    assert r.f == 0.5 and r.src.shape[:2] == (750, 1000)


def test_static_frames_reuse_previous_frame():
    _dry()
    a = A.annotate(_page(), size=(320, 240))
    a.box((100, 100, 300, 150), at=0.0, dur=0.1)
    r = A._Renderer(os.path.abspath("page.png"), a._spec(), (368, 288))
    f1 = r.frame(0.5)
    assert r.frame(0.6) is f1                                      # 何も変わらない
    assert r.frame(0.05) is not f1                                 # 現れている途中


# --- 鍵・決定性 ---------------------------------------------------------------------------

def _scene(a):
    a.underline((32, 110, 400, 124), at=0.1)
    a.box((32, 140, 300, 154), at=0.3)
    a.focus((32, 140, 300, 154), at=0.3)
    a.zoom((0, 80, 480, 440), at=0.5, dur=0.4)
    return a


def test_determinism_same_pixels_and_same_key(tmp_path):
    _dry()
    src = _page()
    o1 = _scene(A.annotate(src, size=(320, 240))).build()
    o2 = _scene(A.annotate(src, size=(320, 240))).build()
    assert o1.source == o2.source
    for i in (0, 10, 20, 26):
        assert np.array_equal(fk.draw_frame(o1, i), fk.draw_frame(o2, i))
    # 同じ中身の別のパス → 同じ鍵。中身が違えば違う鍵
    os.makedirs("other", exist_ok=True)
    shutil.copyfile(src, os.path.join("other", "copy.png"))
    o3 = _scene(A.annotate(os.path.join("other", "copy.png"), size=(320, 240))).build()
    assert o3.source == o1.source
    _page("page2.png", seed=1)
    o4 = _scene(A.annotate("page2.png", size=(320, 240))).build()
    assert o4.source != o1.source
    # 効かない値は鍵に入らない: frame が無いときの frame_width・focus / zoom を積む順・until=None
    o5 = _scene(A.annotate(src, size=(320, 240), frame_width=7)).build()
    assert o5.source == o1.source
    b = A.annotate(src, size=(320, 240))
    b.zoom((0, 80, 480, 440), at=0.5, dur=0.4)
    b.focus((32, 140, 300, 154), at=0.3)
    b.underline((32, 110, 400, 124), at=0.1, until=None)
    b.box((32, 140, 300, 154), at=0.3)
    assert b.build().source == o1.source
    # 効く値は入る
    assert _scene(A.annotate(src, size=(320, 240), frame="line")).build().source != o1.source
    assert _scene(A.annotate(src, size=(320, 242))).build().source != o1.source
    c = _scene(A.annotate(src, size=(320, 240)))
    c.box((32, 200, 300, 214), at=0.6)
    assert c.build().source != o1.source


def test_size_defaults_to_project_and_needs_project():
    with pytest.raises(ValueError, match="Project"):
        A.annotate(_page())
    _dry(w=640, h=360)
    o = A.annotate("page.png").build()
    assert o.figure.size == (640 + 48, 360 + 48)


def test_range_errors():
    _dry()
    src = _page()
    for kw, msg in (({"size": (8, 100)}, "size"), ({"size": 300}, "size"),
                    ({"margin": -1}, "margin"), ({"crop": (0, 0, 700, 100)}, "外"),
                    ({"crop": (100, 100, 50, 50)}, "x, y, w, h"),
                    ({"frame": "nocolor"}, "色"), ({"colors": {"nope": "#fff"}}, "nope")):
        with pytest.raises(ValueError, match=msg):
            A.annotate(src, **({"size": (320, 240)} | kw))
    with pytest.raises(TypeError, match="パス"):
        A.annotate(123, size=(320, 240))
    with pytest.raises(FileNotFoundError):
        A.annotate("no_such_shot.png", size=(320, 240))
    a = A.annotate(src, size=(320, 240))
    with pytest.raises(ValueError, match="x, y, w, h"):
        a.box((300, 100, 120, 40))                    # (x, y, w, h) の取り違え
    with pytest.raises(ValueError, match="外"):
        a.underline((0, 0, 641, 10))
    with pytest.raises(ValueError, match="until"):
        a.box((0, 0, 10, 10), at=1.0, until=0.5)
    with pytest.raises(ValueError, match="dur"):
        a.underline((0, 0, 10, 10), dur=-1)            # dur=0 はカット（負は誤り）
    with pytest.raises(ValueError, match="dim"):
        a.focus((0, 0, 10, 10), dim=0)
    with pytest.raises(ValueError, match="easing"):
        a.zoom((0, 0, 100, 100), easing="bouncy")
    a.focus((0, 0, 10, 10), at=1.0, dur=0.5)
    with pytest.raises(ValueError, match="重なって"):
        a.focus((0, 0, 20, 20), at=1.2)
    a.zoom((0, 0, 100, 100), at=1.0, dur=1.0)
    with pytest.raises(ValueError, match="重なって"):
        a.zoom((0, 0, 200, 200), at=1.5)
    with pytest.raises(ValueError, match="width"):
        a.box((0, 0, 10, 10), width=0)


def test_does_not_depend_on_framekit_internals():
    with open(A.__file__, encoding="utf-8") as f:
        src = f.read()
    assert not re.findall(r"\bfk\._\w+", src)
    assert not re.findall(r"framekit\._\w+", src)


# --- doc M1: dur=0・land・名前つきの矩形・underline の並び・札 ------------------------------

_FONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "textmove",
                     "svtm_block.ttf")
_Q = (32, 170, 520, 214)                       # 引用の2行
_R = {"quote": _Q, "code": (48, 418, 220, 440), "head": (32, 60, 300, 84)}


def _same_frames(o1, o2, idx):
    return all(np.array_equal(fk.draw_frame(o1, i), fk.draw_frame(o2, i)) for i in idx)


_CUT_CALLS = {
    "box": lambda a, at: a.box((100, 100, 300, 150), at=at, dur=0),
    "underline": lambda a, at: a.underline((32, 110, 400, 124), at=at, dur=0),
    "focus": lambda a, at: a.focus((32, 110, 400, 124), at=at, dur=0),
    "zoom": lambda a, at: a.zoom((32, 100, 352, 340), at=at, dur=0),
    "label": lambda a, at: a.label((32, 110, 400, 124), "Cut", at=at, dur=0, font=_FONT, size=20),
}


@pytest.mark.parametrize("name", sorted(_CUT_CALLS))
def test_dur_zero_is_a_cut_at_the_frame_of_at(name):
    """dur=0: at のコマ（0.5 秒 = 15 コマ目）から終わった状態、1つ前のコマは前の状態"""
    _dry(fps=30)
    src = _page()
    a = A.annotate(src, size=(320, 240), margin=12)
    _CUT_CALLS[name](a, 0.5)
    o = a.build(duration=1.0)
    done = A.annotate(src, size=(320, 240), margin=12)
    _CUT_CALLS[name](done, 0.0)                     # 最初から終わった状態
    od = done.build(duration=1.0)
    before = A.annotate(src, size=(320, 240), margin=12)
    if name == "zoom":                              # 寄る前は同じ取り込みの最初の切り出し
        before.zoom((32, 100, 352, 340), at=5.0, dur=0)
    ob = before.build(duration=1.0)
    assert _same_frames(o, od, (15, 16, 29))
    assert _same_frames(o, ob, (0, 14))
    assert not np.array_equal(fk.draw_frame(o, 14), fk.draw_frame(o, 15))


def test_zoom_land_is_resolved_to_start():
    _dry(fps=30)
    src = _page()
    c = (32, 100, 352, 340)

    def make(**kw):
        a = A.annotate(src, size=(320, 240))
        a.zoom(c, **kw)
        return a.build(duration=4.0)
    o_land = make(land=3, dur=1)
    o_at = make(at=2, dur=1)
    assert o_land.source == o_at.source
    assert make(at=2, land=3).source == o_at.source          # 両方なら dur = land − at
    assert make(at=2.0, land=3.0, dur=1.0).source == o_at.source
    # land と at の書き方で画素まで同じ。land（3 秒 = 90 コマ目）以降は同じ絵で、直前は違う
    assert _same_frames(o_land, o_at, (60, 75, 89, 90, 119))
    f90 = fk.draw_frame(o_land, 90)
    assert all(np.array_equal(fk.draw_frame(o_land, i), f90) for i in (91, 105, 119))
    assert not np.array_equal(fk.draw_frame(o_land, 89), f90)
    a = A.annotate(src, size=(320, 240))
    with pytest.raises(ValueError, match="land"):
        a.zoom(c, land=0.5, dur=1)                           # 始まりが 0 秒より前
    with pytest.raises(ValueError, match="食い違"):
        a.zoom(c, at=2, land=3, dur=2)
    with pytest.raises(ValueError, match="land"):
        a.zoom(c, at=3, land=2)


def test_named_rects_resolve_to_numbers():
    _dry()
    src = _page()
    a = A.annotate(src, size=(320, 240), rects=_R)
    a.box("quote", at=0.2).underline("head", at=0.1).focus("quote", at=0.2).zoom("code", at=0.5)
    o = a.build()
    b = A.annotate(src, size=(320, 240))
    b.box(_Q, at=0.2).underline(_R["head"], at=0.1).focus(_Q, at=0.2).zoom(_R["code"], at=0.5)
    assert b.build().source == o.source                      # 名前は解いた数値で鍵に入る
    assert o.figure.rects == {k: tuple(float(v) for v in r) for k, r in _R.items()}
    for t in (0, 0.7, 2.0):
        assert o.figure.rect("quote", t) == o.figure.rect(_Q, t)
    c = A.annotate(src, size=(320, 240), rects=_R, crop="quote")
    assert c.build().figure.area(0) == A.annotate(src, size=(320, 240), crop=_Q).build().figure.area(0)
    with pytest.raises(ValueError, match="もしかして: quote"):
        a.box("qoute")
    with pytest.raises(ValueError, match="rects"):
        A.annotate(src, size=(320, 240)).box("quote")
    with pytest.raises(ValueError, match="もしかして"):
        o.figure.rect("haed", 0)
    with pytest.raises(TypeError, match="rects"):
        A.annotate(src, size=(320, 240), rects=[_Q])
    with pytest.raises(ValueError, match="外"):
        A.annotate(src, size=(320, 240), rects={"big": (0, 0, 700, 10)})


def test_underline_sequence_expands_to_lines():
    """矩形の並びは1行ずつの下線: 行 i は dur × 幅 i ÷ 幅の合計で、前の行の終わりに始まる"""
    _dry()
    src = _page()
    r1, r2 = (100, 110, 200, 124), (100, 140, 400, 154)      # 幅 100 と 300
    a = A.annotate(src, size=(320, 240), rects={"l2": r2})
    a.underline([r1, "l2"], at=0.2, dur=0.4, until=2.0)
    b = A.annotate(src, size=(320, 240))
    b.underline(r1, at=0.2, dur=0.1, until=2.0)
    b.underline(r2, at=0.2 + 0.1, dur=0.4 * 300 / 400, until=2.0)
    assert [m["t"] for m in a._marks] == [0.2, 0.2 + 0.1]
    assert a.build().source == b.build().source
    # 1つだけの並びは1本の下線と同じ
    c = A.annotate(src, size=(320, 240))
    c.underline([r1], at=0.2, dur=0.4)
    d = A.annotate(src, size=(320, 240))
    d.underline(r1, at=0.2, dur=0.4)
    assert c.build().source == d.build().source
    with pytest.raises(ValueError, match="until"):            # 2行目の at（0.3）より前の until
        A.annotate(src, size=(320, 240)).underline([r1, r2], at=0.2, dur=0.4, until=0.25)


def _label_fig(src, **kw):
    a = A.annotate(src, size=(320, 240), margin=12, rects=_R)
    a.label("quote", "Quote", at=0.2, font=_FONT, size=20, **kw)
    a.label(None, "Source", look="stripe", inside=True, align="end", side="bottom",
            at=0.0, font=_FONT, size=16)
    a.zoom("quote", land=1.5, dur=0.8)
    return a


def test_label_stays_inside_canvas_and_follows_zoom():
    _dry(fps=30)
    a = _label_fig(_page())
    o = a.build(duration=2.0)
    sp = a._spec()
    A.Annotate._place_labels(a, sp, A._fps_fraction(30), 60)
    CW, CH = o.figure.size
    offs = []
    for i in range(60):
        t = i / 30
        for lab in sp["labels"]:
            if A._mark_state(lab, t)[0] <= 0:
                continue
            x, y, seen = A._label_pos(sp, lab, t)
            assert seen
            assert 0 <= x and 0 <= y and x + lab["w"] <= CW and y + lab["h"] <= CH, (i, lab["text"])
            moving = A._crop_moving(sp, t)
            if not moving:
                assert x == int(x) and y == int(y)             # 止まっているコマは整数の位置
            if lab["text"] == "Quote":
                r = o.figure.rect("quote", t)
                if moving:
                    offs.append((x - r[0], y - r[1]))
    assert len(offs) > 10
    assert max(abs(dx - offs[0][0]) for dx, _ in offs) < 1e-6
    assert max(abs(dy - offs[0][1]) for _, dy in offs) < 1e-6
    # 札の板の画素が、置いた箱の中にある（寄り終えた 1.6 秒のコマ）
    lab = sp["labels"][0]
    x, y, _seen = A._label_pos(sp, lab, 48 / 30)
    img = fk.draw_frame(o, 48).astype(int)
    plain = A.annotate(_page(), size=(320, 240), margin=12, rects=_R)
    plain.label(None, "Source", look="stripe", inside=True, align="end", side="bottom",
                at=0.0, font=_FONT, size=16)
    plain.zoom("quote", land=1.5, dur=0.8)
    diff = np.any(img != fk.draw_frame(plain.build(duration=2.0), 48), axis=2)
    ys, xs = np.nonzero(diff)
    assert xs.min() >= x - 1 and xs.max() <= x + lab["w"] + 1
    assert ys.min() >= y - 1 and ys.max() <= y + lab["h"] + 1


def test_label_is_not_drawn_while_its_rect_is_out_of_view():
    _dry(fps=30)
    src = _page()
    a = A.annotate(src, size=(320, 240), margin=24)
    a.label((48, 418, 220, 440), "Code", at=0.0, dur=0, font=_FONT, size=16)
    a.zoom((32, 40, 352, 280), at=0.2, dur=0.2)              # 上の方へ寄る（コードの行は外）
    o = a.build(duration=0.6)
    b = A.annotate(src, size=(320, 240), margin=24)
    b.zoom((32, 40, 352, 280), at=0.2, dur=0.2)
    ob = b.build(duration=0.6)
    assert not np.array_equal(fk.draw_frame(o, 3), fk.draw_frame(ob, 3))   # 寄る前は出ている
    assert np.array_equal(fk.draw_frame(o, 17), fk.draw_frame(ob, 17))     # 外へ出たら描かない


def test_label_reports_text_and_parts():
    _dry(fps=30)
    a = A.annotate(_page(), size=(320, 240), margin=12, rects=_R)
    a.label("head", "Still", at=0.2, dur=0.3, until=1.5, font=_FONT, size=20)
    a.zoom("quote", at=2.0, dur=0.5)                         # 札が消えた後に寄る
    a.label("quote", "Moving", at=1.0, font=_FONT, size=20)  # 出ている間に寄る
    o = a.build()
    assert o._text_image is not None
    assert "Still" in o._text_image["content"] and "Moving" in o._text_image["content"]
    assert o._text_image["background"] is True and o._text_image["size"] == 20
    parts = {p["name"]: p for p in o._parts}
    assert set(parts) == {"label1", "label2"}
    p1, p2 = parts["label1"], parts["label2"]
    assert p1["text"] == "Still" and p1["at"] == pytest.approx(0.5) and p1["until"] == 1.5
    assert p1["size"] == 20 and p1["spoken"] is False
    sp = a._spec()
    A.Annotate._place_labels(a, sp, A._fps_fraction(30), 76)
    x, y, _seen = A._label_pos(sp, sp["labels"][0], 0.5)
    assert p1["rect"] == (x, y, x + sp["labels"][0]["w"], y + sp["labels"][0]["h"])
    assert p2["rect"] is None and p2["at"] == pytest.approx(1.25) and p2["until"] is None
    # 札が無い図は申告しない（今までと同じ）
    b = A.annotate(_page(), size=(320, 240))
    b.box((32, 110, 400, 124))
    ob = b.build()
    assert ob._text_image is None and ob._parts == []


def test_label_never_drawn_is_not_reported():
    """描かれない札（矩形が見えている範囲の外・出始めが図の尺以降）は part・字を申告しない"""
    _dry(fps=30)
    src = _page()
    a = A.annotate(src, size=(320, 240), margin=24)
    a.zoom((32, 40, 352, 280), at=0.0, dur=0)                # 上の方へ寄る（コードの行は外）
    a.label((48, 418, 220, 440), "Code", at=0.2, dur=0, font=_FONT, size=16)
    o = a.build(duration=0.6)
    assert o._parts == [] and o._text_image is None
    b = A.annotate(src, size=(320, 240), margin=24, rects=_R)
    b.label("head", "Late", at=5.0, font=_FONT, size=16)
    b.label("quote", "Here", at=0.0, font=_FONT, size=16)
    with pytest.warns(UserWarning, match="一度も出ない"):
        ob = b.build(duration=1.0)
    assert [q["name"] for q in ob._parts] == ["label2"]
    assert "Late" not in ob._text_image["content"] and "Here" in ob._text_image["content"]
    # 申告は鍵に入らない（描かれない札も字は鍵に入る）
    c = A.annotate(src, size=(320, 240), margin=24, rects=_R)
    c.label("quote", "Here", at=0.0, font=_FONT, size=16)
    assert c.build(duration=1.0).source != ob.source


def test_sequential_and_fresh_frames_match_with_labels():
    """順に描いたコマと、そのコマだけを新しい描画役で描いたコマが画素まで同じ（札を含む）"""
    _dry(fps=30)
    a = _label_fig(_page())
    a.box("code", at=0.1, dur=0.2)
    a.underline(["head", "quote"], at=0.3, dur=0.5)
    o = a.build(duration=2.0)
    seq = [fk.draw_frame(o, i).copy() for i in range(60)]
    for i in (0, 7, 20, 33, 45, 59):
        fresh = a.build(duration=2.0)                        # 新しい描画役
        assert np.array_equal(fk.draw_frame(fresh, i), seq[i]), i


def test_label_keys():
    _dry()
    src = _page()
    base = _label_fig(src).build().source
    assert _label_fig(src).build().source == base            # 決定性
    # 名前と数値で同じ
    a = A.annotate(src, size=(320, 240), margin=12)
    a.label(_Q, "Quote", at=0.2, font=_FONT, size=20)
    a.label(None, "Source", look="stripe", inside=True, align="end", side="bottom",
            at=0.0, font=_FONT, size=16)
    a.zoom(_Q, land=1.5, dur=0.8)
    assert a.build().source == base
    # 積む順（札と寄りの順）と、既定値の明示で同じ
    b = A.annotate(src, size=(320, 240), margin=12, rects=_R)
    b.zoom("quote", at=0.7, dur=0.8)
    b.label("quote", "Quote", 0.2, side="top", align="start", inside=False, look="plate",
            gap=8, dur=0.25, until=None, font=_FONT, size=20)
    b.label(None, "Source", look="stripe", inside=True, align="end", side="bottom",
            at=0.0, font=_FONT, size=16)
    assert b.build().source == base
    # 字・置き方を変えると変わる
    assert _label_fig(src, side="bottom").build().source != base
    c = A.annotate(src, size=(320, 240), margin=12, rects=_R)
    c.label("quote", "Quot3", at=0.2, font=_FONT, size=20)
    c.label(None, "Source", look="stripe", inside=True, align="end", side="bottom",
            at=0.0, font=_FONT, size=16)
    c.zoom("quote", land=1.5, dur=0.8)
    assert c.build().source != base
    # 札の無い図の鍵は札を入れる前と同じ形（labels のキーが無い）
    d = A.annotate(src, size=(320, 240))
    d.box(_Q)
    assert "labels" not in d._params(d._spec())


def test_label_that_cannot_fit_warns_and_is_pulled_inside():
    _dry(fps=30)
    a = A.annotate(_page(), size=(160, 120), margin=0)
    a.label((32, 110, 400, 124), "A very long label that cannot fit", at=0.0, font=_FONT, size=24)
    with pytest.warns(UserWarning, match="収まらない"):
        o = a.build(duration=0.5)
    sp = a._spec()
    with pytest.warns(UserWarning):
        A.Annotate._place_labels(a, sp, A._fps_fraction(30), 15)
    lab = sp["labels"][0]
    assert lab["_place"][2] is True
    x, y, _seen = A._label_pos(sp, lab, 0.2)
    assert x == 0 and 0 <= y
    del o


def test_label_overlap_warns():
    _dry(fps=30)
    a = A.annotate(_page(), size=(320, 240), margin=12)
    a.label((32, 170, 400, 184), "One", at=0.0, font=_FONT, size=20)
    a.label((32, 170, 400, 184), "Two", at=0.1, font=_FONT, size=20)
    with pytest.warns(UserWarning, match="重なって"):
        a.build(duration=0.5)


def test_label_errors():
    _dry()
    a = A.annotate(_page(), size=(320, 240), rects=_R)
    with pytest.raises(ValueError, match="もしかして: quote"):
        a.label("qoute", "x", font=_FONT)
    with pytest.raises(ValueError, match="空でない"):
        a.label("quote", "  ", font=_FONT)
    with pytest.raises(TypeError, match="文字列"):
        a.label("quote", 12, font=_FONT)
    for kw, msg in (({"side": "topp"}, "side"), ({"align": "middle"}, "align"),
                    ({"look": "tape"}, "look"), ({"size": 0}, "size"), ({"gap": -1}, "gap"),
                    ({"dur": -1}, "dur"), ({"at": 1.0, "until": 0.5}, "until")):
        with pytest.raises(ValueError, match=msg):
            a.label("quote", "x", font=_FONT, **kw)
    with pytest.raises(TypeError, match="inside"):
        a.label("quote", "x", inside=1, font=_FONT)
    with pytest.raises(TypeError):
        a.label("quote", "x", background="red", font=_FONT)   # 板は plate が決める
    with pytest.raises(TypeError, match="'t'"):
        a.label("quote", "x", t=0.5)
    # 重なった点（dur=0 のカットを同じ秒に2つ・区間の始まりに点）は zoom / focus で ValueError
    a.zoom("quote", at=1.0, dur=0)
    with pytest.raises(ValueError, match="重なって"):
        a.zoom("code", at=1.0, dur=0)
    a.focus("quote", at=2.0, dur=0.5)
    with pytest.raises(ValueError, match="重なって"):
        a.focus("code", at=2.0, dur=0)


def test_dry_run_cold_and_warm_give_same_source(tmp_path):
    if not _HAS_FFMPEG:
        pytest.skip("ffmpeg / ffprobe が無い環境")
    src = _page()
    _dry(w=320, h=180)
    cold = _label_fig(src).build(duration=0.5).source
    assert not os.path.exists(cold)
    p = sv.Project()
    p.configure(width=320, height=180, fps=30)
    made = _label_fig(src).build(duration=0.5)                # 実際に作る
    assert made.source == cold and os.path.getsize(made.source) > 0
    _dry(w=320, h=180)
    assert _label_fig(src).build(duration=0.5).source == cold
    del p


# --- doc M2: focus の形と縁・hide ---------------------------------------------------------

def _white(path="white.png", w=320, h=240):
    Image.new("RGB", (w, h), (255, 255, 255)).save(path)
    return os.path.abspath(path)


def _darkness(img):
    """白い画像を暗くした割合（0 = そのまま、1 = 黒）。RGBA の uint8 → float"""
    return 1.0 - img[..., :3].astype(float).mean(axis=-1) / 255.0


def _inside_true_shape(hole, rho, X, Y):
    """点 (X, Y) が、矩形 hole の角を楕円の弧（半径 ρ·w/2, ρ·h/2）で丸めた真の形の中か"""
    x0, y0, x1, y1 = hole
    rx, ry = rho * (x1 - x0) / 2.0, rho * (y1 - y0) / 2.0
    inside = (X >= x0) & (X <= x1) & (Y >= y0) & (Y <= y1)
    if rx > 0 and ry > 0:
        ux = np.maximum(x0 + rx - X, X - (x1 - rx))
        uy = np.maximum(y0 + ry - Y, Y - (y1 - ry))
        corner = (ux > 0) & (uy > 0)
        inside &= ~corner | ((ux / rx) ** 2 + (uy / ry) ** 2 <= 1.0)
    return inside


def _hole_pixels(a, o, t):
    """t 秒の穴の中に、1px の余白を持って収まる画素の印（キャンバスの大きさの bool）"""
    rect, pad, amount, rho, e, feather, _blur = A._focus_at(a._spec(), t)
    hx0, hy0, hx1, hy1 = o.figure.rect(rect, t)
    hole = A._focus_hole((hx0 - pad, hy0 - pad, hx1 + pad, hy1 + pad), o.figure.area(t),
                         e, feather)
    CW, CH = o.figure.size
    jj, ii = np.meshgrid(np.arange(CW, dtype=float), np.arange(CH, dtype=float))
    ok = np.ones((CH, CW), bool)
    for dx in (-0.5, 1.5):                              # 画素の正方形を 0.5px 広げた4隅
        for dy in (-0.5, 1.5):
            ok &= _inside_true_shape(hole, rho, jj + dx, ii + dy)
    return ok


@pytest.mark.parametrize("shape", ["rect", "ellipse", "band"])
@pytest.mark.parametrize("feather", [0, 24])
def test_focus_keeps_pixels_inside_the_hole(shape, feather):
    """どの形でも、穴の中の画素は focus なしと同じ（現れる途中・次の focus へ移る途中も）"""
    _dry(fps=30)
    src = _page()
    a = A.annotate(src, size=(320, 240), margin=12)
    a.focus((32, 110, 400, 160), at=0.0, dur=0.2, shape=shape, feather=feather)
    a.focus((48, 260, 520, 330), at=0.4, dur=0.4, shape=shape, feather=feather, pad=12)
    a.focus((40, 200, 360, 240), at=0.9, dur=0.3, shape="ellipse", dim=0.8)  # 形も移る
    o = a.build(duration=1.4)
    plain = A.annotate(src, size=(320, 240), margin=12).build(duration=1.4)
    for i in (3, 9, 15, 18, 21, 24, 30, 33, 40):
        t = i / 30
        ok = _hole_pixels(a, o, t)
        assert ok.sum() > 200, i
        d, p = fk.draw_frame(o, i), fk.draw_frame(plain, i)
        assert np.array_equal(d[ok], p[ok]), i
        assert (_darkness(d)[~ok & (d[..., 3] == 255)] >= -1e-9).all()


@pytest.mark.parametrize("shape", ["rect", "band"])
def test_focus_feather_reaches_half_at_half_width(shape):
    """rect と band: 縁から外へ d = feather/2 の画素の暗さが dim/2（±2/255）、d ≥ feather で dim"""
    _dry(fps=30)
    F, dim = 20.0, 0.6
    a = A.annotate(_white(), size=(320, 240), margin=0)   # 倍率 1（キャンバスの px = 画像の px）
    a.focus((100.5, 100.5, 200, 140), at=0, dur=0, shape=shape, feather=F, dim=dim, pad=0)
    o = a.build(duration=0.1)
    dk = _darkness(fk.draw_frame(o, 0))
    tol = 2 / 255
    # 上の辺（どちらの形も辺）: 行 90 の中心 90.5 は d = 10 = F/2
    assert abs(dk[90, 150] - dim / 2) <= tol
    assert abs(dk[80, 150] - dim) <= tol and abs(dk[40, 150] - dim) <= tol
    assert dk[101:140, 101:200].max() == 0                 # 穴の中
    for j in range(80, 101):                              # 外へ単調
        assert dk[j - 1, 150] >= dk[j, 150] - 1e-9
    if shape == "rect":                                   # 左の辺も同じ
        assert abs(dk[120, 90] - dim / 2) <= tol
        assert abs(dk[120, 80] - dim) <= tol
    else:                                                 # 帯: 左右は見えている範囲の外まで延びる
        assert dk[101:140, :].max() == 0
        assert abs(dk[90, 5] - dim / 2) <= tol


def test_focus_ellipse_edge_follows_true_ellipse():
    """ellipse（feather=0）: 暗さが dim/2 を越える所が真の楕円から 1px 以内で、外へ単調に増える"""
    _dry(fps=30)
    dim = 0.6
    a = A.annotate(_white(), size=(320, 240), margin=0)
    a.focus((60, 60, 260, 180), at=0, dur=0, shape="ellipse", dim=dim, pad=0)
    o = a.build(duration=0.1)
    dk = _darkness(fk.draw_frame(o, 0))
    cx, cy, ax, by = 160.0, 120.0, 100.0, 60.0
    for i in range(cy.__int__() - 56, int(cy) + 56):      # 行ごと（中心から左右へ）
        yc = i + 0.5
        xe = ax * np.sqrt(1.0 - ((yc - cy) / by) ** 2)
        right = dk[i, 160:]
        left = dk[i, :160][::-1]
        for side, row, edge in (("右", right, cx + xe), ("左", left, cx - xe)):
            assert (np.diff(row) >= -1e-9).all(), (i, side)
            j = int(np.argmax(row >= dim / 2))
            pos = (160 + j + 0.5) if side == "右" else (159 - j + 0.5)
            assert abs(pos - edge) <= 1.0, (i, side, pos, edge)
    for j in range(int(cx) - 96, int(cx) + 96):           # 列ごと（中心から上下へ）
        xc = j + 0.5
        ye = by * np.sqrt(1.0 - ((xc - cx) / ax) ** 2)
        down = dk[120:, j]
        k = int(np.argmax(down >= dim / 2))
        assert (np.diff(down) >= -1e-9).all(), j
        assert abs(120 + k + 0.5 - (cy + ye)) <= 1.0, (j, k)


def _checker(path="checker.png", w=320, h=240, box=(60, 60, 300, 200)):
    """灰色の地に、box の中だけ 1px の白黒の市松を描いた画像"""
    arr = np.full((h, w, 3), 200, np.uint8)
    yy, xx = np.mgrid[box[1]:box[3], box[0]:box[2]]
    arr[box[1]:box[3], box[0]:box[2]] = np.where(((yy + xx) % 2 == 0)[..., None], 255, 0)
    Image.fromarray(arr).save(path)
    return os.path.abspath(path)


_HIDE = (100, 100, 240, 180)


def test_hide_blurs_only_inside_the_rect():
    """hide: 矩形の外は不変、中の 1px の市松が消える"""
    _dry(fps=30)
    src = _checker()
    o = A.annotate(src, size=(320, 240), margin=0, hide=[_HIDE]).build(duration=0.1)
    p = A.annotate(src, size=(320, 240), margin=0).build(duration=0.1)
    h, q = fk.draw_frame(o, 0).astype(int), fk.draw_frame(p, 0).astype(int)
    x0, y0, x1, y1 = _HIDE
    out = np.ones(h.shape[:2], bool)
    out[y0:y1, x0:x1] = False
    assert np.array_equal(h[out], q[out])                   # 矩形の外は1画素も変わらない
    inner = h[y0:y1, x0:x1, :3]
    assert q[y0:y1, x0:x1, :3].std() > 100                  # 元は市松
    assert inner.std() < 2.0                                # 平均とぼかしで一様な灰に
    assert abs(inner.mean() - 127.5) < 2.0


def test_hide_stays_on_the_same_area_when_zoomed_and_shrunk():
    """寄っても（縮めて取り込んでも）同じ範囲が隠れる。名前でも数値でも、積む順でも同じ"""
    _dry(fps=30)
    src = _checker()
    R = {"name": _HIDE}
    a = A.annotate(src, size=(320, 240), margin=0, rects=R, hide=["name"])
    a.zoom((80, 80, 260, 200), at=0.0, dur=0.3)
    o = a.build()
    n = _count_frames(o)
    for i in (5, n - 1):
        t = i / 30
        f = fk.draw_frame(o, i).astype(int)
        x0, y0, x1, y1 = o.figure.rect(_HIDE, t)
        inner = f[int(y0) + 3:int(y1) - 3, int(x0) + 3:int(x1) - 3, :3]
        assert inner.std() < 3.0, i
        cx0, cy0, cx1, cy1 = o.figure.rect((82, 82, 98, 98), t)    # 隠していない市松
        bare = f[int(cy0) + 2:int(cy1) - 2, int(cx0) + 2:int(cx1) - 2, :3]
        assert bare.size > 0, i
        assert bare.std() > 40, i
    # 縮めて取り込む（倍率 1/4）: 隠した所は一様、隠さない市松は平均の灰（縮めた絵どうしで比べる）
    small = A.annotate(src, size=(80, 60), margin=0, hide=[_HIDE]).build(duration=0.1)
    f = fk.draw_frame(small, 0).astype(int)
    assert f[26:44, 26:59, :3].std() < 3.0
    # 鍵: 名前と数値・hide の並びの順で同じ。hide の有無・範囲で変わる
    b = A.annotate(src, size=(320, 240), margin=0, hide=[_HIDE])
    b.zoom((80, 80, 260, 200), at=0.0, dur=0.3)
    assert b.build().source == o.source
    r2 = (180, 140, 280, 190)
    o1 = A.annotate(src, size=(320, 240), hide=[_HIDE, r2]).build(duration=0.1)
    o2 = A.annotate(src, size=(320, 240), hide=[r2, _HIDE]).build(duration=0.1)
    assert o1.source == o2.source
    assert np.array_equal(fk.draw_frame(o1, 0), fk.draw_frame(o2, 0))   # 重なっても順に依らない
    # 同じ矩形を2回書いても同じ絵なので同じ鍵（数値と名前・int と float の書き分けも）
    o3 = A.annotate(src, size=(320, 240), hide=[r2, _HIDE, r2]).build(duration=0.1)
    assert o3.source == o1.source
    o4 = A.annotate(src, size=(320, 240), rects={"n": r2},
                    hide=["n", tuple(float(v) for v in r2), _HIDE]).build(duration=0.1)
    assert o4.source == o1.source
    o0 = A.annotate(src, size=(320, 240)).build(duration=0.1)
    assert o0.source != o1.source
    assert A.annotate(src, size=(320, 240), hide=[]).build(duration=0.1).source == o0.source
    assert A.annotate(src, size=(320, 240), hide=[r2]).build(duration=0.1).source != o1.source


def test_focus_keys():
    """鍵: 既定値の明示・名前と数値で同じ。形・feather は既定と違うときだけ鍵に入る"""
    _dry()
    src = _page()

    def make(**kw):
        a = A.annotate(src, size=(320, 240), rects=_R)
        a.focus(kw.pop("rect", _Q), at=0.2, **kw)
        return a
    base = make()
    assert make(rect="quote").build().source == base.build().source
    assert make(shape="rect", feather=0, dim=0.6, pad=8, dur=0.3).build().source == \
        base.build().source
    # 矩形・鋭い縁の focus の鍵は dim の頃と同じキー（rect・t・dur・amount・pad）
    (d,) = base._params(base._spec())["dims"]
    assert sorted(d) == ["amount", "dur", "pad", "rect", "t"]
    assert "hide" not in base._params(base._spec())
    keys = {base.build().source}
    for kw in ({"shape": "ellipse"}, {"shape": "band"}, {"feather": 10}, {"dim": 0.5}):
        o = make(**kw).build()
        assert o.source not in keys, kw
        keys.add(o.source)
    (d,) = make(shape="ellipse", feather=10)._params(base._spec() | {"dims": make(
        shape="ellipse", feather=10)._spec()["dims"]})["dims"]
    assert d["rho"] == 1.0 and d["feather"] == 10.0 and "e" not in d
    # 積む順は鍵に入らない
    a1 = A.annotate(src, size=(320, 240))
    a1.focus(_Q, at=0.2, shape="band").focus(None, at=1.0)
    a2 = A.annotate(src, size=(320, 240))
    a2.focus(None, at=1.0).focus(_Q, at=0.2, shape="band")
    assert a1.build().source == a2.build().source


def test_focus_and_hide_errors():
    _dry()
    src = _page()
    a = A.annotate(src, size=(320, 240), rects=_R)
    with pytest.raises(ValueError, match="shape"):
        a.focus("quote", shape="circle")
    with pytest.raises(ValueError, match="dim"):
        a.focus("quote", dim=0)
    with pytest.raises(ValueError, match="feather"):
        a.focus("quote", feather=-1)
    a.focus("quote", at=1.0, dur=0.5)
    with pytest.raises(ValueError, match="重なって"):
        a.focus("code", at=1.2, shape="ellipse")
    with pytest.raises(AttributeError):
        a.dim("quote", at=3.0)                              # 古い名前（互換は作らない）
    with pytest.raises(TypeError, match="amount"):
        a.focus("quote", at=3.0, amount=0.5)                # 古い引数の名前
    for hide, err, msg in (([(0, 0, 700, 10)], ValueError, "外"),
                           ([(300, 100, 120, 40)], ValueError, "x, y, w, h"),
                           (["nope"], ValueError, "rects"),
                           ((10, 10, 50, 50), ValueError, "並び"),
                           ("quote", TypeError, "並び")):
        with pytest.raises(err, match=msg):
            A.annotate(src, size=(320, 240), rects=_R, hide=hide)


def test_sequential_and_fresh_frames_match_with_focus_and_hide():
    """順に描いたコマと、そのコマだけを新しい描画役で描いたコマが画素まで同じ（focus・hide）"""
    _dry(fps=30)
    src = _page()

    def make():
        a = A.annotate(src, size=(320, 240), margin=12, rects=_R, hide=["code"])
        a.focus("head", at=0.0, dur=0.3, shape="band", feather=16)
        a.focus("quote", at=0.5, dur=0.4, shape="ellipse", feather=8)
        a.focus(None, at=1.4, dur=0.3)
        a.zoom("quote", at=0.6, dur=0.6)
        return a.build(duration=2.0)
    o = make()
    seq = [fk.draw_frame(o, i).copy() for i in range(60)]
    for i in (0, 5, 17, 24, 33, 45, 59):
        assert np.array_equal(fk.draw_frame(make(), i), seq[i]), i


# --- doc M3: focus の blur（ピント送り）--------------------------------------------------------

@pytest.mark.parametrize("shape", ["rect", "ellipse", "band"])
@pytest.mark.parametrize("feather", [0, 24])
@pytest.mark.parametrize("dim", [0.0, 0.5])
def test_focus_blur_keeps_pixels_inside_the_hole(shape, feather, dim):
    """blur つきでも、どの形でも穴の中の画素は focus なしと同じ（現れる・移る・寄る途中も）"""
    _dry(fps=30)
    src = _page()
    a = A.annotate(src, size=(320, 240), margin=12)
    a.focus((32, 110, 400, 160), at=0.0, dur=0.2, shape=shape, feather=feather, dim=dim, blur=6)
    a.focus((48, 260, 520, 330), at=0.4, dur=0.4, shape=shape, feather=feather, pad=12,
            dim=dim, blur=9)
    a.focus((40, 200, 360, 240), at=0.9, dur=0.3, shape="ellipse", dim=0.8, blur=3)
    a.zoom((20, 180, 560, 380), at=0.5, dur=0.5)
    o = a.build(duration=1.4)
    plain = A.annotate(src, size=(320, 240), margin=12)
    plain.zoom((20, 180, 560, 380), at=0.5, dur=0.5)
    plain = plain.build(duration=1.4)
    for i in (3, 9, 15, 18, 21, 24, 30, 33, 40):
        t = i / 30
        ok = _hole_pixels(a, o, t)
        assert ok.sum() > 200, i
        d, p = fk.draw_frame(o, i), fk.draw_frame(plain, i)
        assert np.array_equal(d[ok], p[ok]), i


def _view_px(o, t):
    """t 秒に見えている範囲に掛かる画素の印（キャンバスの大きさの bool）"""
    x0, y0, x1, y1 = o.figure.area(t)
    CW, CH = o.figure.size
    m = np.zeros((CH, CW), bool)
    m[int(np.floor(y0)):int(np.ceil(y1)), int(np.floor(x0)):int(np.ceil(x1))] = True
    return m


def _frame_core(area, width, size):
    """画像の枠だけを描いたとき α が 1 になる画素（枠線の芯）の印"""
    x0, y0, x1, y1 = area
    hw = width / 2.0
    c = fk.canvas(*size)
    fk.rect(c, (x0 - hw, y0 - hw, x1 + hw, y1 + hw), (255, 255, 255, 255), width=width)
    return c[..., 3] >= 1.0


@pytest.mark.parametrize("zoom", [False, True])
def test_focus_blur_keeps_margin_clear_and_frame_sharp(zoom):
    """blur つき: 余白の α は 0 のまま（紙の端がにじまない）、枠線は blur なしと同じ画素。
    穴の外は実際にぼける（1px の市松が一様な灰になる）"""
    _dry(fps=30)
    src = _checker(box=(0, 0, 320, 240))
    hole = (120, 90, 200, 150)

    def make(blur, frame=None):
        a = A.annotate(src, size=(320, 240), margin=16, frame=frame, frame_width=3)
        a.focus(hole, at=0, dur=0, dim=0.4, blur=blur, pad=0)
        if zoom:
            a.zoom((10.5, 20.25, 300, 230), at=0.0, dur=0.5)
        return a.build(duration=0.6)

    o, of, on = make(8), make(8, frame="line"), make(0, frame="line")
    for i in (0, 7, 17):
        t = i / 30
        f = fk.draw_frame(o, i)
        view = _view_px(o, t)
        assert (f[~view][..., 3] == 0).all(), i               # 余白は透明のまま
        hx0, hy0, hx1, hy1 = o.figure.rect(hole, t)
        ax0, ay0, ax1, _ay1 = o.figure.area(t)
        far = f[int(ay0) + 30:int(hy0) - 30, int(ax0) + 30:int(ax1) - 30, :3].astype(float)
        assert far.size > 0 and far.std() < 4.0, (i, far.std())
        sharp = fk.draw_frame(on, i)[int(ay0) + 30:int(hy0) - 30, int(ax0) + 30:int(ax1) - 30]
        assert sharp[..., :3].astype(float).std() > 15, i     # blur なしは市松の模様が残る
        fb, fn = fk.draw_frame(of, i), fk.draw_frame(on, i)
        core = _frame_core(o.figure.area(t), 3, o.figure.size)
        assert core.sum() > 500, i
        assert np.array_equal(fb[core], fn[core]), i            # 枠線はぼけない
        assert np.array_equal(fb[~view], fn[~view]), i          # 枠の外側の半分と余白


def test_focus_blur_mixes_three_levels_by_weight():
    """w = 1 の所は σ = blur のぼかし、w が 0 → 1 の縁ではぼけ方が単調に強まる（3段の補間）。
    dim=0 は暗くせずにぼかすだけ（明るさの平均は変わらない）"""
    _dry(fps=30)
    src = _checker(box=(0, 0, 320, 240))
    a = A.annotate(src, size=(320, 240), margin=0)          # 倍率 1
    a.focus((100, 100, 220, 140), at=0, dur=0, dim=0, blur=6, shape="band", feather=30, pad=0)
    f = fk.draw_frame(a.build(duration=0.1), 0)[..., :3].astype(float).mean(axis=-1)
    plain = fk.draw_frame(A.annotate(src, size=(320, 240), margin=0).build(duration=0.1), 0)
    # 行ごとの市松の振れ幅（列の隣どうしの差の平均）: 穴の中は元のまま、外へ単調に減る
    amp = np.abs(np.diff(f[:, 20:300], axis=1)).mean(axis=1)
    p_amp = np.abs(np.diff(plain[..., :3].astype(float).mean(axis=-1)[:, 20:300], axis=1)).mean(
        axis=1)
    assert np.array_equal(amp[100:140], p_amp[100:140])
    up = amp[69:100][::-1]                                  # 穴の上の縁から外へ
    assert (np.diff(up) <= 1.0).all()                       # 丸めの揺れの分だけ許す
    assert amp[20:60].max() < 2.0 and amp[120] > 200
    assert abs(f[20:60, 20:300].mean() - 127.5) < 2.0       # 暗くしない



@pytest.mark.parametrize("frame", [None, "line"])
@pytest.mark.parametrize("img", [(333, 251), (251, 333), (641, 479)])
def test_focus_blur_alpha_at_fractional_view_edge(frame, img):
    """見えている範囲の縁が画素の途中にある（全面の切り出しで縦横比が違う画像）: blur つきでも
    範囲の内側の α は blur なしと同じ（縁の半透明の画素を複製してぼかさない。紙の縁が薄くならない）。
    寄りの途中（縁が画素の途中を動く）も見る"""
    _dry(fps=30)
    w, h = img
    src = _white(f"white_{w}x{h}.png", w, h)

    def make(blur):
        a = A.annotate(src, size=(320, 240), margin=0, frame=frame, frame_width=3)
        a.focus((w * 0.4, h * 0.4, w * 0.6, h * 0.6), at=0, dur=0, dim=0.3, blur=blur, pad=0)
        a.zoom((w * 0.1 + 0.37, h * 0.1 + 0.21, w * 0.83, h * 0.9), at=0.2, dur=0.4)
        return a.build(duration=0.7)

    ob, on = make(8), make(0)
    for i in (0, 9, 20):
        fb, fn = fk.draw_frame(ob, i), fk.draw_frame(on, i)
        x0, y0, x1, y1 = ob.figure.area(i / 30)
        if i == 0:
            assert (x0 % 1 or y0 % 1 or x1 % 1 or y1 % 1), (i, x0, y0, x1, y1)
        da = np.abs(fb[..., 3].astype(int) - fn[..., 3].astype(int))
        assert da.max() <= 1, (i, int(da.max()), int((da > 1).sum()))

def test_fk_blur_used_for_the_layer_matches_direct_blur():
    """w = 1 の所の画素は、画像を写して fk.blur(σ) した絵と同じ（端は複製で薄くならない）"""
    _dry(fps=30)
    src = _page()
    a = A.annotate(src, size=(320, 240), margin=0)
    a.focus((200, 200, 220, 210), at=0, dur=0, dim=0, blur=4, pad=0)
    f = fk.draw_frame(a.build(duration=0.1), 0)
    p = fk.draw_frame(A.annotate(src, size=(320, 240), margin=0).build(duration=0.1), 0)
    want = fk.to_rgba8(fk.blur(p, 4))
    near = np.zeros(f.shape[:2], bool)
    near[60:180, 80:200] = True                             # 穴（倍率 0.5 で 100..110, 100..105）の
    far = ~near                                             # まわりを除く
    diff = np.abs(f.astype(int) - want.astype(int))[far]
    assert diff.max() <= 3
    assert (f[..., 3] == 255).all()                          # 紙の端も不透明のまま


def test_focus_blur_pull_moves_sharpness_and_sequential_matches_fresh():
    """ピント送り（dim=0・blur の focus から focus へ）: 順に描いたコマと単独で描いたコマが
    画素まで同じ（ぼかし・寄り・現れる途中・戻す途中を含む）"""
    _dry(fps=30)
    src = _page()

    def make():
        a = A.annotate(src, size=(320, 240), margin=12, rects=_R, frame="line", frame_width=2)
        a.focus("head", at=0.0, dur=0.3, dim=0, blur=8, shape="band", feather=40)
        a.focus("quote", at=0.5, dur=0.5, dim=0, blur=8, shape="band", feather=40)
        a.focus("code", at=1.2, dur=0.3, dim=0.4, blur=4, shape="ellipse")
        a.focus(None, at=1.7, dur=0.2)
        a.zoom("quote", at=0.6, dur=0.6)
        return a.build(duration=2.1)
    o = make()
    seq = [fk.draw_frame(o, i).copy() for i in range(63)]
    for i in (0, 4, 9, 15, 22, 29, 33, 40, 47, 53, 58, 62):
        assert np.array_equal(fk.draw_frame(make(), i), seq[i]), i
    back = A.annotate(src, size=(320, 240), margin=12, frame="line", frame_width=2)
    back.zoom(_Q, at=0.6, dur=0.6)
    assert np.array_equal(seq[62], fk.draw_frame(back.build(duration=2.1), 62))   # 戻すと元の絵


def test_focus_blur_keys():
    """鍵: blur の既定（0）の明示は同じ鍵で、鍵に blur のキーを作らない。blur を変えると変わる"""
    _dry()
    src = _page()

    def make(**kw):
        a = A.annotate(src, size=(320, 240), rects=_R)
        a.focus("quote", at=0.2, **kw)
        return a
    base = make()
    assert make(blur=0).build().source == base.build().source
    assert make(blur=0.0, dim=0.6).build().source == base.build().source
    (d,) = make(blur=0)._params(make(blur=0)._spec())["dims"]
    assert "blur" not in d
    b6 = make(blur=6)
    (d,) = b6._params(b6._spec())["dims"]
    assert d["blur"] == 6.0
    keys = {base.build().source, b6.build().source, make(blur=7).build().source,
            make(blur=6, dim=0).build().source}
    assert len(keys) == 4
    assert make(blur=6).build().source == b6.build().source


def test_focus_blur_errors():
    _dry()
    a = A.annotate(_page(), size=(320, 240), rects=_R)
    with pytest.raises(ValueError, match="dim と blur"):
        a.focus("quote", dim=0, blur=0)
    with pytest.raises(ValueError, match="blur"):
        a.focus("quote", blur=-1)
    with pytest.raises(ValueError, match="blur"):
        a.focus("quote", blur=201)
    with pytest.raises(ValueError, match="blur"):
        a.focus("quote", blur=float("nan"))
    a.focus("quote", dim=0, blur=4)                         # dim=0 で blur > 0 は通す


def test_dry_run_cold_and_warm_give_same_source_with_blur(tmp_path):
    if not _HAS_FFMPEG:
        pytest.skip("ffmpeg / ffprobe が無い環境")
    src = _page()

    def fig():
        a = A.annotate(src, size=(160, 120), margin=8, rects=_R)
        a.focus("head", at=0.0, dur=0, dim=0, blur=6, shape="band", feather=20)
        a.focus("quote", at=0.1, dur=0.2, dim=0, blur=6, shape="band", feather=20)
        return a
    _dry(w=160, h=120)
    cold = fig().build(duration=0.4).source
    assert not os.path.exists(cold)
    p = sv.Project()
    p.configure(width=160, height=120, fps=30)
    made = fig().build(duration=0.4)                        # 実際に作る
    assert made.source == cold and os.path.getsize(made.source) > 0
    _dry(w=160, h=120)
    assert fig().build(duration=0.4).source == cold
    del p


# --- 実レンダ -----------------------------------------------------------------------------

def test_real_render_frames_match_draw_frame(tmp_path):
    if not _HAS_FFMPEG:
        pytest.skip("ffmpeg / ffprobe が無い環境")
    p = sv.Project()
    p.configure(width=320, height=180, fps=30)
    a = A.annotate(_page(), size=(240, 180), margin=8)
    a.underline((32, 110, 400, 124), at=0.0, dur=0.2)
    a.box((32, 140, 300, 154), at=0.1, dur=0.1)
    a.focus((32, 140, 300, 154), at=0.1, dur=0.1)
    obj = a.build(duration=0.4)                # Project が dry_run でないので実際に作る
    assert os.path.getsize(obj.source) > 0
    raw = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", obj.source,
         "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
        check=True, capture_output=True, timeout=120).stdout
    w, h = obj.figure.size
    frames = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 4)
    assert len(frames) == 12
    for i in (0, 4, 11):
        assert np.array_equal(frames[i], fk.draw_frame(obj, i)), i
    assert _red(frames[11]).sum() > 100
    del p


# --- 金型 -------------------------------------------------------------------------------

def _gold():
    _dry()
    return A.annotate(_page(), size=(320, 180), margin=12, frame="line", frame_width=2)


def test_golden_marks(request):
    a = _gold()
    a.underline((32, 110, 400, 124), at=0.0, dur=0.3, width=3, gap=2)
    a.box((32, 170, 300, 184), at=0.2, width=3, pad=3)
    a.focus((32, 106, 420, 188), at=0.2, pad=3)
    assert_golden(request, "annotate", "marks", fk.draw_frame(a.build(duration=0.8), 23),
                  ver=A._ANNOTATE_VER)


def test_golden_underline_mid(request):
    a = _gold()
    a.underline((32, 110, 400, 124), at=0.0, dur=0.6)
    assert_golden(request, "annotate", "underline_mid", fk.draw_frame(a.build(), 6),
                  ver=A._ANNOTATE_VER)


def test_golden_zoom_mid(request):
    a = _gold()
    a.box((48, 418, 220, 440), at=0.0, dur=0.1)
    a.focus((48, 418, 220, 440), at=0.0, dur=0.1)
    a.zoom((20, 380, 380, 470), at=0.2, dur=0.6)
    assert_golden(request, "annotate", "zoom_mid", fk.draw_frame(a.build(), 15),
                  ver=A._ANNOTATE_VER)


def test_golden_zoom_end_letterbox(request):
    """寄った先の縦横比が枠と違う（左右に余る）。印は寄った先の座標で描く"""
    a = _gold()
    a.zoom((24, 96, 264, 256), at=0.0, dur=0.3)
    a.box((32, 110, 200, 124), at=0.3, pad=3, width=3)
    assert_golden(request, "annotate", "zoom_end", fk.draw_frame(a.build(), 17),
                  ver=A._ANNOTATE_VER)


def test_golden_label_plate(request):
    """札（plate）: 引用の上に板つきの字、寄りの途中（端数の位置）"""
    a = _gold()
    a.box((32, 170, 300, 184), at=0.0, dur=0, width=3, pad=3)
    a.label((32, 170, 300, 184), "Quote 2019", at=0.0, dur=0, font=_FONT, size=18)
    a.zoom((20, 100, 420, 300), at=0.2, dur=0.6)
    o = a.build()
    assert_golden(request, "annotate", "label_plate", fk.draw_frame(o, 15),
                  ver=A._ANNOTATE_VER, font_ffp=a._labels[0]["_sp"].fonts[0].ffp)


def test_golden_label_stripe(request):
    """札（stripe）: 見えている範囲の内の右上に黄と黒の縞の札"""
    a = _gold()
    a.label(None, "Sample", look="stripe", inside=True, align="end", at=0.0, dur=0,
            font=_FONT, size=16)
    o = a.build()
    assert_golden(request, "annotate", "label_stripe", fk.draw_frame(o, 0),
                  ver=A._ANNOTATE_VER, font_ffp=a._labels[0]["_sp"].fonts[0].ffp)


def test_golden_focus_ellipse(request):
    """focus（楕円・鋭い縁）: 囲みの語のまわりだけを楕円に残す"""
    a = _gold()
    a.focus((32, 168, 300, 186), at=0.0, dur=0, shape="ellipse", pad=10)
    assert_golden(request, "annotate", "focus_ellipse", fk.draw_frame(a.build(duration=0.1), 0),
                  ver=A._ANNOTATE_VER)


def test_golden_focus_band_feather(request):
    """focus（帯・縁のぼかし）: 行だけを残して上下をなめらかに暗く"""
    a = _gold()
    a.focus((32, 108, 400, 126), at=0.0, dur=0, shape="band", feather=24, pad=4, dim=0.7)
    assert_golden(request, "annotate", "focus_band", fk.draw_frame(a.build(duration=0.1), 0),
                  ver=A._ANNOTATE_VER)


def test_golden_focus_rect_feather_mid(request):
    """focus（矩形・縁のぼかし）が楕円へ移る途中"""
    a = _gold()
    a.focus((32, 106, 420, 188), at=0.0, dur=0, feather=12)
    a.focus((48, 418, 220, 440), at=0.2, dur=0.4, shape="ellipse", feather=30)
    assert_golden(request, "annotate", "focus_mid", fk.draw_frame(a.build(), 12),
                  ver=A._ANNOTATE_VER)


def test_golden_hide(request):
    """hide: 見出しの左と本文の右を隠し（升目の平均 → ぼかし）、寄った途中"""
    _dry()
    a = A.annotate(_page(), size=(320, 180), margin=12, frame="line", frame_width=2,
                   hide=[(20, 50, 200, 100), (180, 130, 460, 200)])
    a.zoom((20, 40, 440, 200), at=0.0, dur=0.4)
    assert_golden(request, "annotate", "hide", fk.draw_frame(a.build(), 6),
                  ver=A._ANNOTATE_VER)


def test_golden_focus_blur_band(request):
    """focus（帯・縁のぼかし・blur）: 行だけを残して、外をぼかしてから暗く"""
    a = _gold()
    a.focus((32, 108, 400, 126), at=0.0, dur=0, shape="band", feather=24, pad=4, dim=0.35,
            blur=4)
    assert_golden(request, "annotate", "focus_blur_band",
                  fk.draw_frame(a.build(duration=0.1), 0), ver=A._ANNOTATE_VER)


def test_golden_focus_pull(request):
    """ピント送り（dim=0・blur）: 見出しの帯から本文の行の帯へ移る途中、寄りの途中"""
    a = _gold()
    a.focus((32, 60, 300, 84), at=0.0, dur=0, dim=0, blur=5, shape="band", feather=30)
    a.focus((32, 170, 520, 214), at=0.2, dur=0.6, dim=0, blur=5, shape="band", feather=30)
    a.zoom((20, 40, 560, 340), at=0.2, dur=0.6)
    assert_golden(request, "annotate", "focus_pull", fk.draw_frame(a.build(), 12),
                  ver=A._ANNOTATE_VER)
