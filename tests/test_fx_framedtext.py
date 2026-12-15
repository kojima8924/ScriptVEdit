# -*- coding: utf-8 -*-
"""framed_text（枠つきの字: 線が先に引かれ、字が後から現れる）の回帰テスト。

src/scriptvedit/fx_framedtext.py。確かめること:

  (a) 寸法: キャンバス = 字の Sprite + 2×gap + 2×line_width（lines に依らない）・figure の情報
  (b) 時刻: t = draw/2 で線の長さが全長の 0.875（±1px）・字は α 0。コマ数は draw + fade 以降の
      最初のコマまで。draw=0, fade=0 は1コマで完成形と同じ画素。draw=0 だけ・fade=0 だけも通る
  (c) 完成形: 字の箱の切り出しが fk.label の Sprite と一致し、枠は fk.rect(width=) と一致
      （'box'）。'tb' は上下の帯だけ、'b' は下の帯だけ
  (d) 決定性: 同じ入力なら鍵と画素が同じ・順に描いたコマと単独のコマが画素まで同じ・
      動かないコマは前のコマを返す
  (e) 鍵: lines・line_width・線の色・gap・draw・fade・字で変わる。line_color=None と字と同じ色の
      明示は同じ鍵
  (f) 文字の申告（p.audit()）・part 'text' が1件・describe の choices・framekit の私有関数を呼ばない
  (g) 金型4枚（tests/golden/framedtext/。版 _FRAMED_TEXT_VER と突き合わせる。字は同梱の自作フォント
      svtm_block.ttf の ASCII なので環境に依らない）
  (h) 実レンダ（ffmpeg を通した出力のコマが draw_frame と一致する）

numpy・opencv-python・Pillow が無い環境では skip する（理由に語を入れる）。
字は同梱の自作フォント（tests/golden/textmove/svtm_block.ttf）で描く。
エラーケースは tests/test_errors.py の check_framed_text_argument_errors。
"""
import math
import os
import re
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

import pytest

import scriptvedit as sv
from scriptvedit.context import _exec_stack, activate, current_project

from framekit_golden import assert_golden

np = pytest.importorskip("numpy", reason="numpy が無い環境")
pytest.importorskip("cv2", reason="opencv-python（numpy と一緒に入る図の依存）が無い環境")
pytest.importorskip("PIL", reason="Pillow が無い環境")

from scriptvedit import framekit as fk  # noqa: E402
from scriptvedit import fx_framedtext as F  # noqa: E402
from scriptvedit.fx_framedtext import _FRAMED_TEXT_VER, framed_text  # noqa: E402

_BLOCK = str(Path(__file__).parent / "golden" / "textmove" / "svtm_block.ttf")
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
    """dry_run の Project（build は生成しない。fk.draw_frame でコマを直接描く）"""
    p = sv.Project()
    p.configure(width=w, height=h, fps=fps)
    p._dry_run = True
    return p


def _ft(content="NEVER AGAIN", **kw):
    kw.setdefault("font", _BLOCK)
    kw.setdefault("size", 40)
    return framed_text(content, **kw)


def _n(obj):
    return int(round(obj.figure.duration * 30))


def _fr(obj, i):
    """i 番目のコマ（偶数へ切り上げた透明の余りを除き、figure.size の寸法にする）"""
    W, H = obj.figure.size
    return fk.draw_frame(obj, i)[:H, :W]


def _last(obj):
    return _fr(obj, _n(obj) - 1)


def _label(content="NEVER AGAIN", **kw):
    kw.setdefault("font", _BLOCK)
    kw.setdefault("size", 40)
    return fk.label("test", content, **kw)


def _rect_frame(W, H, lw, rgba):
    """fk.rect(width=) で描いた枠（外周の内側 lw の帯）の uint8"""
    dst = fk.canvas(W, H)
    hw = lw / 2.0
    fk.rect(dst, (hw, hw, W - hw, H - hw), rgba, width=lw)
    return fk.to_rgba8(dst)


# --- (a) 寸法 -------------------------------------------------------------------------

@pytest.mark.parametrize("lines", ["box", "tb", "b"])
def test_canvas_is_sprite_plus_gap_and_line(lines):
    _dry()
    sp = _label()
    o = _ft(lines=lines, gap=(30, 12), line_width=5)
    W, H = sp.w + 2 * 30 + 2 * 5, sp.h + 2 * 12 + 2 * 5
    assert o.figure.size == (W, H)
    assert o.figure.box == (0, 0, W, H)
    assert o.figure.text_box == (35, 17, 35 + sp.w, 17 + sp.h)
    assert o.figure.duration == pytest.approx(_n(o) / 30)


def test_gap_accepts_one_integer():
    _dry()
    sp = _label()
    o = _ft(gap=10, line_width=2)
    assert o.figure.size == (sp.w + 24, sp.h + 24)


# --- (b) 時刻 -------------------------------------------------------------------------

def test_half_draw_line_is_0875_and_text_is_hidden():
    """t = draw/2 で線の長さが全長の 0.875（±1px）・字は α 0（'b' は左から伸びる1本）"""
    _dry()
    o = _ft(lines="b", draw=0.4, fade=0.2, line_width=4)
    W, H = o.figure.size
    img = _fr(o, 6)                       # 6/30 = 0.2 秒 = draw/2
    band = img[H - 4:H]
    cov = band[..., 3].astype(np.float64).sum() / (255.0 * 4)
    assert cov == pytest.approx(0.875 * W, abs=1.0)
    x0, y0, x1, y1 = o.figure.text_box
    assert img[y0:y1, x0:x1, 3].max() == 0
    assert img[:H - 4, :, 3].max() == 0          # 下の帯の外には何も無い


def test_half_draw_box_total_length_is_0875():
    """'box' は周を半分ずつ同時に引く: 描いた α の総量 ≒ 0.875 × 周（中心線）× 太さ + 角の延ばし"""
    _dry()
    lw = 4
    o = _ft(draw=0.4, fade=0.2, line_width=lw)
    W, H = o.figure.size
    img = _fr(o, 6)
    total = img[..., 3].astype(np.float64).sum() / 255.0
    per = 2 * (W - lw) + 2 * (H - lw)
    # 引き終えた角は延ばした分が角の正方形を埋める。始点の2つの角の半分（hw×lw）ずつと、
    # 通り過ぎた角（右上・左下）の正方形が足される
    assert total / lw == pytest.approx(0.875 * per + lw, abs=2.0)


def test_frame_count_reaches_draw_plus_fade():
    _dry()
    o = _ft(draw=0.35, fade=0.2)
    assert _n(o) == math.ceil(0.55 * 30) + 1      # 0.55 秒以降の最初のコマまで
    o2 = _ft(draw=0.5, fade=0.5)                   # ちょうどコマに乗る秒も、その秒のコマを含める
    assert _n(o2) == 31


def test_text_fades_in_after_the_line():
    _dry()
    o = _ft(draw=0.2, fade=0.4)
    x0, y0, x1, y1 = o.figure.text_box
    sp = _label()
    a_mid = _fr(o, 12)[y0:y1, x0:x1, 3]     # 0.4 秒 = 字の不透明度 0.5
    want = np.rint(sp.rgba[..., 3].astype(np.float32) * np.float32(0.5))
    assert np.array_equal(a_mid, want.astype(np.uint8))
    first = _fr(o, 0)
    assert first[..., 3].max() == 0                    # 0 秒は線も字も無い


def test_draw0_fade0_is_one_frame_and_the_finished_picture():
    _dry()
    one = _ft(draw=0, fade=0)
    assert _n(one) == 1
    full = _ft()
    assert np.array_equal(_fr(one, 0), _last(full))


def test_draw0_only_and_fade0_only():
    _dry()
    a = _ft(draw=0, fade=0.3)
    W, H = a.figure.size
    first = _fr(a, 0)
    assert np.array_equal(first, _rect_frame(W, H, 3, (255, 255, 255, 255)))   # 線は最初から全部
    assert np.array_equal(_last(a), _last(_ft()))
    b = _ft(draw=0.3, fade=0)
    x0, y0, x1, y1 = b.figure.text_box
    assert _n(b) == 10
    assert _fr(b, 8)[y0:y1, x0:x1, 3].max() == 0
    assert np.array_equal(_last(b)[y0:y1, x0:x1], _label().rgba)    # draw の秒で一度に


# --- (c) 完成形 -----------------------------------------------------------------------

@pytest.mark.parametrize("lw,color", [(3, (255, 255, 255, 255)), (10, (0xE0, 0x24, 0x1B, 255)),
                                      (1, (40, 200, 120, 255))])
def test_finished_box_matches_label_and_rect(lw, color):
    _dry()
    o = _ft(line_width=lw, color=color)
    W, H = o.figure.size
    img = _last(o)
    x0, y0, x1, y1 = o.figure.text_box
    assert np.array_equal(img[y0:y1, x0:x1], _label(color=color).rgba)
    frame = img.copy()
    frame[y0:y1, x0:x1] = 0
    assert np.array_equal(frame, _rect_frame(W, H, lw, color))


def test_finished_frame_with_translucent_line_color():
    """半透明の線の色でも角が二重に濃くならない（1枚の層を線の α で重ねる）"""
    _dry()
    o = _ft(line_width=6, line_color=(255, 255, 255, 128))
    W, H = o.figure.size
    img = _last(o)
    x0, y0, x1, y1 = o.figure.text_box
    frame = img.copy()
    frame[y0:y1, x0:x1] = 0
    want = _rect_frame(W, H, 6, (255, 255, 255, 128))
    assert np.array_equal(frame, want)


def test_lines_tb_and_b_draw_only_their_bands():
    _dry()
    lw = 4
    tb = _last(_ft(lines="tb", line_width=lw))
    b = _last(_ft(lines="b", line_width=lw))
    o = _ft(lines="tb", line_width=lw)
    W, H = o.figure.size
    x0, y0, x1, y1 = o.figure.text_box
    for img, bands in ((tb, [(0, lw), (H - lw, H)]), (b, [(H - lw, H)])):
        alpha = img[..., 3].copy()
        alpha[y0:y1, x0:x1] = 0
        for r0, r1 in bands:
            assert (alpha[r0:r1] == 255).all()
            alpha[r0:r1] = 0
        assert alpha.max() == 0                        # 左右の辺は無い


def test_tb_draws_top_from_left_and_bottom_from_right():
    _dry()
    o = _ft(lines="tb", draw=0.4, line_width=4)
    W, H = o.figure.size
    img = _fr(o, 3)
    top, bot = img[0:4, :, 3], img[H - 4:H, :, 3]
    assert top[:, 0].max() == 255 and top[:, -1].max() == 0
    assert bot[:, -1].max() == 255 and bot[:, 0].max() == 0


def test_box_draws_from_top_left_and_bottom_right():
    _dry()
    o = _ft(draw=0.4, line_width=4)
    W, H = o.figure.size
    img = _fr(o, 2)
    a = img[..., 3]
    assert a[0:4, 0:4].min() == 255 and a[H - 4:H, W - 4:W].min() == 255
    assert a[0:4, W - 4:W].max() == 0 and a[H - 4:H, 0:4].max() == 0


# --- (d) 決定性 -----------------------------------------------------------------------

def test_sequential_and_fresh_frames_match_and_still_frames_are_reused():
    _dry()
    o = _ft(draw=0.3, fade=0.3)
    seq = [_fr(o, i) for i in range(_n(o))]
    for i in (0, 4, 9, 13, _n(o) - 1):
        fresh = _ft(draw=0.3, fade=0.3)
        assert np.array_equal(_fr(fresh, i), seq[i])
    sp = _label("A", size=8)
    W, H = sp.w + 8, sp.h + 8
    r = F._Renderer({"size": (W, H), "line_width": 2, "line_rgba": (255, 255, 255, 255),
                     "paths": F._paths("box", W, H, 2), "text_box": (4, 4, 4 + sp.w, 4 + sp.h),
                     "draw": 0.1, "fade": 0.1}, sp)
    f1 = r.frame(0.5)
    assert r.frame(0.6) is f1                          # 動かないコマは前のコマ
    assert r.frame(0.05) is not f1


def test_same_input_same_key_and_pixels():
    _dry()
    o1, o2 = _ft(), _ft()
    assert o1.source == o2.source
    assert np.array_equal(_last(o1), _last(o2))


# --- (e) 鍵 ---------------------------------------------------------------------------

def test_key_changes_with_what_changes_the_picture():
    _dry()
    base = _ft().source
    for kw in (dict(lines="tb"), dict(line_width=4), dict(line_color="accent"),
               dict(gap=(40, 20)), dict(draw=0.3), dict(fade=0.1), dict(size=44),
               dict(color="#e0241b")):
        assert _ft(**kw).source != base, kw
    assert _ft("NEVER AGAIN!").source != base
    # line_color は解いた色を入れる: None（字の色）と同じ色の明示・別の表記は同じ鍵
    assert _ft(line_color="white").source == base
    assert _ft(line_color=(255, 255, 255)).source == base
    assert _ft(color="#e0241b", line_color="accent").source == _ft(color="#e0241b").source


def test_key_has_no_raw_paths(tmp_path):
    """フォントの置き場所だけを変えても鍵が同じ（生のパスが鍵の素に入らない）"""
    _dry()
    other = tmp_path / "elsewhere" / "copied_font.ttf"
    other.parent.mkdir()
    shutil.copyfile(_BLOCK, other)
    assert _ft(font=str(other)).source == _ft().source


def test_default_line_color_follows_label_default_color():
    """line_color=None・color 省略の線の色は fk.label の既定の字の色（二重に持たない）"""
    _dry()
    assert _ft().source == _ft(line_color=_label().meta["color"]).source
    assert _label().meta["color"] == fk._LABEL_DEFAULTS["color"]  # 既定どうしの突き合わせ


@pytest.mark.parametrize("fps,draw,fade", [(24, 0.08, 0.17), (30, 0.1, 0.2), (60, 0.35, 0.2),
                                           (25, 0.0, 0.12)])
def test_last_frame_is_finished_on_grid_boundaries(fps, draw, fade):
    """draw + fade がコマの格子に乗る組（float で (t − draw) / fade が 1 に届かない組を含む）でも、
    最後のコマの字は Sprite と、枠は fk.rect(width=) と画素まで一致する"""
    _dry(fps=fps)
    e, op = F._progress({"draw": draw, "fade": fade}, float(Fraction(repr(draw + fade))))
    assert (e, op) == (1.0, 1.0)
    color = (40, 200, 120, 255)
    o = _ft(draw=draw, fade=fade, line_width=3, color=color)
    W, H = o.figure.size
    n = int(round(o.figure.duration * fps))
    img = _fr(o, n - 1)
    x0, y0, x1, y1 = o.figure.text_box
    assert np.array_equal(img[y0:y1, x0:x1], _label(color=color).rgba)
    frame = img.copy()
    frame[y0:y1, x0:x1] = 0
    assert np.array_equal(frame, _rect_frame(W, H, 3, color))


# --- (f) 申告・describe ---------------------------------------------------------------

def test_text_meta_and_one_part():
    _dry()
    o = _ft(draw=0.3, fade=0.2)
    tm = o._text_image
    assert tm["content"].startswith("framed_text")
    assert tm["size"] == 40
    parts = o._parts
    assert len(parts) == 1
    p = parts[0]
    assert p["name"] == "text" and p["text"] == "NEVER AGAIN" and p["size"] == 40
    assert p["rect"] == tuple(float(v) for v in o.figure.text_box)
    assert p["at"] == pytest.approx(0.5)


def test_parts_do_not_change_the_key():
    _dry()
    o = _ft()
    assert o.source == _ft().source            # part は鍵に入らない（2回作っても同じ）


def test_describe_lists_framed_text_and_choices_match():
    entry = sv.describe(name="framed_text")["factories"][0]
    assert entry["name"] == "framed_text"
    assert entry["params"]["lines"]["choices"] == list(F._LINES)
    assert entry["params"]["lines"]["default"] == "box"
    for k in ("size", "color", "font", "border"):          # 字の書式は text_image と同じ
        assert k in entry["params"]
    assert sv.framed_text is framed_text


def test_does_not_depend_on_framekit_internals():
    with open(F.__file__, encoding="utf-8") as f:
        src = f.read()
    assert not re.findall(r"\bfk\._\w+", src)
    assert not re.findall(r"framekit\._\w+", src)


# --- (g) 金型 -------------------------------------------------------------------------

def _golden_box_draw():
    _dry()
    o = framed_text("STOP IT", font=_BLOCK, size=32, draw=0.4, fade=0.2)
    return o, 5                                    # 線が右辺・左辺を引いている途中


def _golden_tb_fade():
    _dry()
    o = framed_text("NEVER AGAIN", font=_BLOCK, size=28, lines="tb", gap=(24, 10),
                    draw=0.3, fade=0.4)
    return o, 15                                   # 字が半分現れたところ


def _golden_b_year():
    _dry()
    o = framed_text("1956", font=_BLOCK, size=48, lines="b", gap=(12, 6), line_width=4,
                    color="#e0241b", line_color="fg")
    return o, None                                 # 完成形（西暦の札）


def _golden_stamp():
    _dry()
    o = framed_text("FAKE", font=_BLOCK, size=48, color="#e0241b", line_width=8,
                    gap=(20, 10), draw=0, fade=0)
    return o, 0                                    # 判（1コマ）


@pytest.mark.parametrize("name,make", [("box_draw", _golden_box_draw), ("tb_fade", _golden_tb_fade),
                                       ("b_year", _golden_b_year), ("stamp", _golden_stamp)])
def test_golden(request, name, make):
    obj, i = make()
    img = _last(obj) if i is None else _fr(obj, i)
    ffp = fk.font_ref("test", _BLOCK).ffp
    assert_golden(request, "framedtext", name, img, ver=_FRAMED_TEXT_VER, font_ffp=ffp)


# --- (h) 実レンダ ---------------------------------------------------------------------

def test_real_render_frames_match_draw_frame():
    if not _HAS_FFMPEG:
        pytest.skip("ffmpeg / ffprobe が無い環境")
    p = sv.Project()
    p.configure(width=320, height=180, fps=30)
    obj = _ft(size=24, draw=0.2, fade=0.1)          # Project が dry_run でないので実際に作る
    assert os.path.getsize(obj.source) > 0
    W, H = obj.figure.size
    Wp, Hp = W + W % 2, H + H % 2
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", obj.source,
         "-f", "rawvideo", "-pix_fmt", "rgba", "-"], capture_output=True, check=True).stdout
    frames = np.frombuffer(out, np.uint8).reshape(-1, Hp, Wp, 4)
    assert len(frames) == _n(obj)
    for i in (0, 3, len(frames) - 1):
        want = fk.draw_frame(obj, i)
        assert np.array_equal(frames[i], want)
