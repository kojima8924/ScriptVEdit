# -*- coding: utf-8 -*-
"""枠つきの字（線が先に引かれ、字が後から現れる）: framed_text()

字（text_image と同じ描き方の Sprite。framekit.label）のまわりに細い線の枠を引き、
線が引き終わってから字をフェードで出す。決め言葉の囲み・西暦の札（下線）・判（最初から
出ている太い枠）を1つの図で書く。戻り値は透過の動画 Object（framekit.build。frames() と
同じ qtrle・alpha つきの .mov。time() で尺より長く出すと最後のコマが残る）。

    kp = framed_text("止められたはずだった", size=84)               # 決め言葉（細線の長方形）
    yr = framed_text("1956", lines="b", size=96)                    # 西暦の札（下線）
    stamp = framed_text("FAKE", size=120, color="#e0241b", line_width=10, draw=0, fade=0)
    stamp <= rotate(deg=-12, expand=True)                           # 判（最初から出ている）

寸法
----
- キャンバス = 字の Sprite の寸法 + 2×gap + 2×line_width（lines に依らず同じ）。
- 線の帯はキャンバスの外周の内側 line_width（整数の画素。角は直角）。字の箱（figure.text_box）は
  帯の内側に gap だけ空けた所で、帯とは重ならない。

時刻（図の先頭からの秒）
------------------------
- 線の長さ = 全長 × ease_out_cubic(t / draw)。字の不透明度 = clamp((t − draw) / fade)。
- draw=0 は線が最初から全部、fade=0 は t ≥ draw で字が不透明。両方 0 は1コマの図
  （time(d) で出す長さだけ保持される）。
- コマ数は「draw + fade 以降の最初のコマ」まで（annotate.build と同じ式）。

線の形（lines）
---------------
- 'box'（既定）: 長方形。左上から上辺 → 右辺、右下から下辺 → 左辺へ、周を半分ずつ同時に引く。
- 'tb': 上下の2本。上は左から、下は右から。
- 'b': 下線だけ。左から。
線は「線の中心の道筋」を framekit.cut_path で切り、各線分を幅 line_width の塗りの矩形
（framekit.rect。角の側の端は line_width/2 延ばし、伸びる先は延ばさない）として不透明の色で
1枚の層に描き、層を線の色の α で重ねる（半透明の色でも角が二重に濃くならない）。引き終えた
枠は framekit.rect(width=line_width) の枠と同じ画素。

消すのは Object への fade()。出口の動き・角丸・角度は持たない（傾けるのは rotate）。
"""

import math
from fractions import Fraction
from types import SimpleNamespace

import scriptvedit.framekit as fk
from scriptvedit.stillseq import _fps_fraction, _resolve_fps
from scriptvedit.validate import _require_choice


# --- 定数 ---

# 描画の版。描き方（線の道筋・伸び方・字の出方・寸法の決め方）を変えたら上げる（鍵に入る）
_FRAMED_TEXT_VER = "1"

_LINES = ("box", "tb", "b")
_LINE_WIDTH_MAX = 64
_GAP_MAX = 2000
_CANVAS_MAX = 8192     # キャンバスの一辺の上限（text_image と同じ）
_DONE_EPS = 1e-9       # draw・draw + fade に届いたとみなす秒の誤差（コマの秒は float）


# --- 値の検証 ---

def _gap(fn, gap):
    """gap（整数か (横, 縦) の整数）を (gx, gy) にする"""
    vals = gap if isinstance(gap, (tuple, list)) else (gap, gap)
    if len(vals) != 2:
        raise ValueError(f"{fn}: gap は整数か (横, 縦) の整数 px で指定してください: {gap!r}")
    out = []
    for v in vals:
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= _GAP_MAX:
            raise ValueError(
                f"{fn}: gap は 0〜{_GAP_MAX} の整数か (横, 縦) の整数 px で指定してください: {gap!r}")
        out.append(int(v))
    return tuple(out)


def _ease_out_cubic(u):
    u = fk.clamp01(u)
    return 1.0 - (1.0 - u) ** 3


def _progress(spec, t):
    """t 秒の (線の進み具合 0..1, 字の不透明度 0..1)

    draw + fade に（丸めの誤差 1e-9 秒の内で）届いたコマは完成形 (1, 1) にそろえる。
    コマの秒は i / fps の float なので、(t − draw) / fade が 0.9999999999999999 に
    なる組（24fps・draw=0.08・fade=0.17 など）でも最後のコマを完成形にするため。
    """
    draw, fade = spec["draw"], spec["fade"]
    if t >= draw + fade - _DONE_EPS:
        return 1.0, 1.0
    e = 1.0 if t >= draw - _DONE_EPS else _ease_out_cubic(t / draw)
    if fade <= 0.0:
        op = 0.0
    else:
        op = fk.clamp01((t - draw) / fade)
    return e, op


# --- 線の道筋 ---

def _paths(lines, W, H, lw):
    """線の中心の道筋の並び [(点の並び, 角の印の並び)]（キャンバスの連続座標）。

    角の印が True の頂点は直角の角で、そこに着く・そこから出る線分を line_width/2 延ばす
    （延ばした分が角の正方形を埋める）。'tb'・'b' の線はキャンバスの左右の端から端まで。
    """
    hw = lw / 2.0
    top, bot = hw, H - hw
    if lines == "box":
        lft, rgt = hw, W - hw
        return [([(lft, top), (rgt, top), (rgt, bot)], [True, True, True]),
                ([(rgt, bot), (lft, bot), (lft, top)], [True, True, True])]
    if lines == "tb":
        return [([(0.0, top), (float(W), top)], [False, False]),
                ([(float(W), bot), (0.0, bot)], [False, False])]
    return [([(0.0, bot), (float(W), bot)], [False, False])]


def _path_len(pts):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))


def _segment_boxes(pts, corners, length, hw):
    """道筋を始点から length で切り、線分ごとの塗りの矩形 (x0, y0, x1, y1) を返す。

    線分は軸に平行。始点が角なら hw 延ばし、終点は「切った点が元の頂点に着いていて、
    そこが角」のときだけ延ばす（伸びる先は延ばさない）。長さ 0 の線分は描かない。
    """
    if length <= 0.0:
        return []
    cut = fk.cut_path(pts, length)
    m = len(cut) - 1
    boxes = []
    for k in range(m):
        a, b = cut[k], cut[k + 1]
        seg = math.hypot(b[0] - a[0], b[1] - a[1])
        if seg <= 0.0:
            continue
        ext0 = hw if corners[k] else 0.0
        if k + 1 < m:
            ext1 = hw if corners[k + 1] else 0.0
        else:
            p = pts[k + 1]
            reached = abs(b[0] - p[0]) < 1e-9 and abs(b[1] - p[1]) < 1e-9
            ext1 = hw if (reached and corners[k + 1]) else 0.0
        if abs(b[1] - a[1]) < 1e-12:            # 横の線分
            sgn = 1.0 if b[0] > a[0] else -1.0
            xa, xb = a[0] - sgn * ext0, b[0] + sgn * ext1
            boxes.append((min(xa, xb), a[1] - hw, max(xa, xb), a[1] + hw))
        else:                                   # 縦の線分
            sgn = 1.0 if b[1] > a[1] else -1.0
            ya, yb = a[1] - sgn * ext0, b[1] + sgn * ext1
            boxes.append((a[0] - hw, min(ya, yb), a[0] + hw, max(ya, yb)))
    return boxes


# --- 描画 ---

class _Renderer:
    """コマを描く（fk.renderer_draw が持つ）。動かないコマは前のコマを返す。"""

    def __init__(self, spec, sprite):
        self.np = fk.need("framed_text").np
        self.spec = spec
        self.sprite = sprite
        self.last_sig = None
        self.last = None

    def _lines(self, e):
        """進み具合 e の線の層（uint8 のストレートアルファ）"""
        np = self.np
        spec = self.spec
        W, H = spec["size"]
        lw = spec["line_width"]
        r, g, b, a = spec["line_rgba"]
        layer = fk.canvas(W, H)
        for pts, corners in spec["paths"]:
            for box in _segment_boxes(pts, corners, _path_len(pts) * e, lw / 2.0):
                fk.rect(layer, box, (r, g, b, 255))
        if a < 255:
            layer *= np.float32(a / 255.0)
        return fk.to_rgba8(layer)

    def frame(self, t):
        np = self.np
        e, op = _progress(self.spec, t)
        sig = (e, op)
        if sig == self.last_sig:
            return self.last
        out = self._lines(e) if e > 0.0 else np.zeros(
            (self.spec["size"][1], self.spec["size"][0], 4), np.uint8)
        if op > 0.0:
            x0, y0, x1, y1 = self.spec["text_box"]
            rgba = self.sprite.rgba
            if op >= 1.0:
                out[y0:y1, x0:x1] = rgba
            else:
                part = rgba.copy()
                alpha = np.rint(rgba[..., 3].astype(np.float32) * np.float32(op)).astype(np.uint8)
                part[..., 3] = alpha
                part[alpha == 0] = 0
                out[y0:y1, x0:x1] = part
        out.flags.writeable = False
        self.last_sig, self.last = sig, out
        return out


# --- 公開の入口 ---

def framed_text(content, *, lines="box", line_width=3, line_color=None, gap=(48, 20),
                draw=0.35, fade=0.2, **fmt):
    """枠つきの字: 線が先に引かれ、引き終わってから字がフェードで現れる透過の動画 Object を返す。

    content: 文字（text_image と同じ。区間の並びや markup も可）。
    lines: 線の形。'box'（既定。長方形。左上から上辺 → 右辺、右下から下辺 → 左辺へ周を半分ずつ）・
      'tb'（上下の2本。上は左から、下は右から）・'b'（下線だけ。左から）。
    line_width: 線の太さ（1〜64 の整数 px）。線の帯はキャンバスの外周の内側（角は直角）。
    line_color: 線の色（色の表記・(r, g, b[, a])・framekit のパレットの名前）。None は字の色（color）。
    gap: 字と線の間のあき px（整数か (横, 縦)）。
    draw: 線を引く秒（0 は最初から全部）。線の長さ = 全長 × ease_out_cubic(t / draw)。
    fade: 線を引き終えてから字が現れる秒（0 は draw の秒で一度に）。
    fmt: 字の書式（text_image と同じ: size・font・weight・color・border・shadow・markup など）。

    キャンバス = 字の寸法 + 2×gap + 2×line_width。コマ数は draw + fade 以降の最初のコマまで
    （draw=0, fade=0 は1コマ）。time(d) で長く出すと最後のコマが残る。消すのは fade()。
    戻り値の Object の obj.figure に box（線の外周 (x0, y0, x1, y1)）・text_box（字の箱）・
    size・duration（描いたコマの秒）が付く。字を p.audit() へ申告し、part 'text'
    （rect は字の箱、at は字が現れ終わる秒）を付ける。

    鍵（framekit.build）: 字の絵の署名（Sprite）とフォント・lines・line_width・解いた線の色・
    gap・draw・fade・キャンバスの寸法・描画の版 _FRAMED_TEXT_VER。
    """
    fn = "framed_text"
    _require_choice(fn, "lines", lines, _LINES)
    if (isinstance(line_width, bool) or not isinstance(line_width, int)
            or not 1 <= line_width <= _LINE_WIDTH_MAX):
        raise ValueError(
            f"{fn}: line_width は 1〜{_LINE_WIDTH_MAX} の整数 px で指定してください: {line_width!r}")
    gx, gy = _gap(fn, gap)
    draw = fk.dur(fn, "draw", draw, zero=True)
    fade = fk.dur(fn, "fade", fade, zero=True)
    pal = fk.palette(fn)
    # 線の色の誤りは字を描く前に止める（None は字の色。字の色の誤りは label が止める）
    if line_color is not None:
        line_rgba = tuple(int(v) for v in fk.color(fn, line_color, pal))
    sprite = fk.label(fn, content, **fmt)
    if line_color is None:
        line_rgba = tuple(int(v) for v in fk.color(fn, sprite.meta["color"], pal))
    lw = line_width
    W = sprite.w + 2 * gx + 2 * lw
    H = sprite.h + 2 * gy + 2 * lw
    if W > _CANVAS_MAX or H > _CANVAS_MAX:
        raise ValueError(
            f"{fn}: キャンバス {W}x{H}px が上限 {_CANVAS_MAX}px を超えます"
            f"（size・gap・line_width を下げてください）")
    tx, ty = lw + gx, lw + gy
    text_box = (tx, ty, tx + sprite.w, ty + sprite.h)
    spec = {"size": (W, H), "line_width": lw, "line_rgba": line_rgba,
            "paths": _paths(lines, W, H, lw), "text_box": text_box,
            "draw": draw, "fade": fade}

    fps = _resolve_fps(fn, None)
    fps_frac = _fps_fraction(fps)
    # draw + fade 以降の最初のコマ（10 進で正確に読んで切り上げ）までを描く
    end = Fraction(repr(draw + fade)) * fps_frac
    n_frames = math.ceil(end) + 1 if end > 0 else 1
    draw_fn = fk.renderer_draw(lambda: _Renderer(spec, sprite), n_frames, fps_frac)
    params = {"lines": lines, "line_width": lw, "line_color": list(line_rgba),
              "gap": [gx, gy], "draw": draw, "fade": fade}
    info = SimpleNamespace(box=(0, 0, W, H), text_box=text_box, size=(W, H),
                           duration=float(Fraction(n_frames) / fps_frac))
    text = fk.text_meta([sprite], width=W, height=H)
    parts = [dict(name="text", rect=text_box, at=draw + fade,
                  text=sprite.meta["content"], size=sprite.meta["size"])]
    return fk.build(fn, kind="framed_text", ver=_FRAMED_TEXT_VER, params=params,
                    draw=draw_fn, n_frames=n_frames, size=(W, H), fps=fps,
                    fonts=[sprite], text=text, info=info, parts=parts)
