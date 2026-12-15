# -*- coding: utf-8 -*-
"""画像（スクリーンショット）の中の矩形に印を足す: annotate()

画像を枠の中に収めて出し、時刻つきの印（囲み・下線・まわりを暗くする照らし）と寄り（切り出しの
矩形から矩形へ）を積んで、build() で1本の透過動画 Object にする（framekit.build。
frames() と同じ qtrle・alpha つきの .mov）。

    a = annotate("shots/page.png", size=(1600, 900), crop=(0, 120, 1920, 1200))
    a.underline((212, 388, 1180, 426), at=1.2)      # 引用の一文に 1.2 秒で下線（左から引く）
    a.box((640, 520, 812, 560), at=2.0)             # 2.0 秒で別の語を赤で囲む
    a.focus((600, 500, 1300, 580), at=2.0)          # 同じ時刻にまわりを暗くする
    a.zoom((500, 380, 1400, 886), at=3.0, dur=1.2)  # 3.0 秒から寄る（印もいっしょに動く）
    a.build().time(6) <= move(x=0.5, y=0.5, anchor="center")

    b = annotate("shots/doc.png", rects={"quote": (212, 380, 1180, 470),
                                         "name": (40, 90, 300, 150)}, hide=["name"])  # 氏名を隠す
    b.focus("quote", at=1.0, shape="band", feather=40)   # 行の帯の外を暗く（縁はなめらか）
    b.label("quote", "2019年の声明", at=1.2)         # 引用の上に札（板つきの字）
    b.zoom("quote", land=4.0, dur=2.5)              # 4.0 秒に寄り終える（1.5 秒から寄る）

矩形はどれも **元の画像の画素座標** (x0, y0, x1, y1)（左上と右下。画像を開いて読んだ値を
そのまま書ける）か、annotate(rects=) の辞書の名前。ken_burns の (x, y, w, h) とは形が違う
（x1 ≤ x0 などは ValueError で案内する）。知らない名前は近い名前つきの ValueError。
線の太さ・囲みのあき・角の丸みは **画面の px**（寄っても太さは変わらない）。

絵の作り
--------
- キャンバス = size（画像を収める枠）の上下左右に margin（既定 24px）の透明な余白を足したもの。
  画像は切り出し（crop）の縦横比を保って枠に収め、枠の中央に置く（拡大もする）。印は余白へ
  はみ出せる。move(anchor="center") で置けば枠が画面の中央に来る。
- 囲み（box）: 矩形の外側に pad px あけた角丸の枠。dur 秒で現れる（不透明度）。
- 下線（underline）: 矩形の下端から gap px 下に、左から右へ dur 秒で引く線（丸い端）。
- 照らし（focus）: 画像の見えている範囲のうち、穴（矩形を pad px 広げた形）の外を黒で暗くする。
  穴の形は shape で 'rect'（矩形）・'ellipse'（矩形に内接する楕円）・'band'（左右を見えている
  範囲の外まで延ばした行の帯）。中では2つの数で持つ: ρ = 角を楕円の弧（半径 ρ·w/2, ρ·h/2）で
  丸める率、e = 左右の端を見えている範囲の外まで延ばす率（rect = (0, 0)、ellipse = (1, 0)、
  band = (0, 1)）。重み（穴の中 0、外 1）は縁から外への距離 d で、feather > 0 は
  smoothstep(d / feather)、feather=0 は画素の被覆率（d は辺では正確、楕円の角では放射方向の近似）。
  blur > 0 なら、暗くする前に、ぼかした絵（σ = blur×1/3・2/3・1 の3段）を重み w で混ぜる
  （w = 0 は元の絵、1/3 ごとに次の段、1 で σ = blur。穴の中は変えない）。ぼかしは画像だけで、
  見えている範囲の外 3σ まで画像を写してからぼかし、見えている範囲で切って枠を描く（紙の端が
  余白へにじまず、枠はぼけない）。紙の輪郭はぼかさない（縁の画素の α はぼかさない絵と同じ）。dim=0 で blur > 0 は「ぼかすだけ」（ピント送り）。
  focus を重ねると穴の矩形・pad・ρ・e・feather・暗さ・blur が dur 秒で次の focus へ移る。
  focus(None, at=) で明るさ（とぼかし）を戻す。印は暗くする層の上に描く（印は暗くならない）。
- 隠す（annotate(hide=)）: 矩形（か名前）の中を、元の画像の px で 14px の升目の平均（モザイク）→
  σ 14/3 px のぼかし、にした絵へ置き換える。画像の取り込みの最初（縮める前）に、どの矩形も元の
  画像から作って貼るので、寄っても同じ範囲が隠れ、積む順に依らない。時刻は持たない。
- 寄り（zoom）: いまの切り出しから rect へ dur 秒で切り出しを動かす（寄る・引く・横へ動く）。
  印と暗くする穴は画像の座標についていく。矩形が見えている範囲の外へ出た印は描かない
  （掛かっている印は、見えている範囲を margin だけ広げた所で切る）。
- 札（label）: 矩形の辺の外（inside=True は内）に gap px 離して置く板つきの字（framekit.plate）。
  大きさは一定で、位置だけ矩形を追う（寄りの間も消さない）。look='stripe' は板の外へ黄と黒の
  45° の縞を張り出す。置く側は build のときに1回だけ決める（出ている間の全コマでキャンバスに
  収まる最初の候補: 指定の側 → 同じ側の内外の逆 → 反対の側の外。無ければ警告してキャンバスの
  内へ寄せる）。切り出しが止まっているコマは整数の位置に置く。札は印の上に描く。
- until: 囲み・下線・札を消す秒（_OUT_DUR 秒で薄れる）。None なら最後まで残る。
- dur=0 はカット: at 以降の最初のコマから終わった状態（box・underline・focus・zoom・label 共通）。
- 画像の取り込み: 切り出しの全部を覆う範囲だけを切り出してから（縦長のページでも重くならない）、
  一番寄ったときの倍率が 1 未満なら 2 のべき乗の分の 1 へ面積平均で縮める（倍率がちょうど
  2^-n なので位置がずれない）。描く変換は framekit.blit（端数位置・縮小は INTER_AREA → 双線形）。
- 何も変わらないコマ（印が出そろって止まっている区間）は前のコマを使い回す
  （qtrle も同じ画素を飛ばすので、長く出しても軽い）。

既存の部品との違い: ken_burns は動画全体の切り出しを整数の画素で動かす Effect で、
印を画像の座標へついていかせられない。spotlight は diagram（SVG）の円の暗幕、mask は
画像のアルファで切り抜く Effect。annotate は「1枚の画像の上に、元の画素座標で印を時刻つきで
足す」ことだけを受け持つ（札は label・隠すのは hide。矢印は持たない）。

重さ（実測。Windows・Python 3.10・numpy 2.0・opencv 4.13。size=(1600, 900)・1920x1080 の画像）:
1コマの描画の中央値で、止まっている区間は前のコマの使い回しでほぼ 0、下線が伸びるコマは約 35ms、
暗くするのが現れるコマは約 65ms、寄っている間は約 150ms（大半は framekit.blit）。1 秒の寄りで
生成に約 5 秒かかる（初回だけ。2 回目からはキャッシュ）。focus の blur（σ=10・帯・feather 120）を
掛けて寄るコマは約 180〜300ms（素材による。ぼかしの3段を毎コマ描き直す。寄らなければ段は使い回す
ので約 60ms）。
"""

import math
import os
from fractions import Fraction
from types import SimpleNamespace

import scriptvedit.framekit as fk
from scriptvedit.assets import asset
from scriptvedit.context import current_project
from scriptvedit.state import _suggest_hint
from scriptvedit.stillseq import _fps_fraction, _resolve_fps
from scriptvedit.validate import _require_choice, _require_number, _require_span
from scriptvedit.warn import _warn


# --- 定数 ---

# 描画の版。描き方（画像の取り込み・印の形・暗くする合成・寄りの補間）を変えたら上げる（鍵に入る）
_ANNOTATE_VER = "1"

_SIZE_MIN, _SIZE_MAX = 16, 4096    # size の一辺（px）。キャンバスは margin の分だけ大きい
_MARGIN = 24                       # 枠の外の透明な余白（印がはみ出せる幅）
_OUT_DUR = 0.25                    # until の後に消えるまでの秒
_FOCUS_DIM = 0.6                   # focus の既定の暗さ（黒の不透明度）
_BLUR_MAX = 200                    # focus の blur（σ。キャンバスの px）の上限
_BLUR_LEVELS = 3                   # ぼかしの段の数（σ × 1/3・2/3・1）
# focus の形 → (ρ, e)。ρ = 角を楕円の弧で丸める率、e = 左右の端を見えている範囲の外まで延ばす率
_FOCUS_SHAPES = {"rect": (0.0, 0.0), "ellipse": (1.0, 0.0), "band": (0.0, 1.0)}
_HIDE_CELL = 14                    # hide の升目（元の画像の px）。ぼかしの σ は _HIDE_CELL / 3
_RECT_TOL = 0.5                    # 画像の外へはみ出してよい量（px。端の読み取りの誤差）
_CUT_EPS = 1e-9                    # dur=0 のカット: at のコマ（浮動小数の誤差の分だけ手前も含む）

# 札（label）
_LABEL_SIDES = ("top", "bottom", "left", "right")
_LABEL_ALIGNS = ("start", "center", "end")
_LABEL_LOOKS = ("plate", "stripe")
_OPPOSITE = {"top": "bottom", "bottom": "top", "left": "right", "right": "left"}
_STRIPE_OUT = 0.35                 # stripe の縞が板の外へ張り出す幅（size の倍）
_STRIPE_LINE = 0.3                 # 縞の線の幅（size の倍）
_STRIPE_SPACING = 0.6              # 縞の間隔（size の倍）
_STRIPE_YELLOW = (0xF2, 0xC2, 0x00, 255)
_STRIPE_BLACK = (0, 0, 0, 255)


# --- 値の検証 ---

def _num(fn, name, value, lo=None, hi=None):
    return float(_require_number(fn, name, value, lo, hi))


def _rect(fn, name, value, img_size):
    """(x0, y0, x1, y1)（元の画像の px）を検証して float の tuple にする"""
    if (isinstance(value, (str, bytes)) or not hasattr(value, "__len__") or len(value) != 4
            or any(isinstance(v, (tuple, list)) for v in value)):
        raise ValueError(
            f"{fn}: {name} は元の画像の px の (x0, y0, x1, y1)（左上と右下）で指定してください: "
            f"{value!r}")
    x0, y0, x1, y1 = (_num(fn, f"{name}[{i}]", v) for i, v in enumerate(value))
    if x1 <= x0 or y1 <= y0:
        raise ValueError(
            f"{fn}: {name} の右下 (x1, y1) は左上 (x0, y0) より右下にしてください: {value!r}"
            f"（形は (x0, y0, x1, y1)。ken_burns の (x, y, w, h) とは違う）")
    w, h = img_size
    if x0 < -_RECT_TOL or y0 < -_RECT_TOL or x1 > w + _RECT_TOL or y1 > h + _RECT_TOL:
        raise ValueError(
            f"{fn}: {name} {value!r} が画像（{w}x{h}）の外に出ています")
    return (x0, y0, x1, y1)


def _is_rect_seq(value):
    """矩形（か名前）の並びか（underline が受ける。4つの数の組は1つの矩形）"""
    return (isinstance(value, (list, tuple)) and len(value) > 0
            and all(isinstance(v, (str, list, tuple)) for v in value))


def _rects_arg(fn, rects, img_size):
    """annotate(rects=) を検証して {名前: (x0, y0, x1, y1)} にする（並びは書いた順）"""
    if rects is None:
        return {}
    if not isinstance(rects, dict):
        raise TypeError(
            f"{fn}: rects は {{名前: (x0, y0, x1, y1)}} の辞書で指定してください: {rects!r}")
    out = {}
    for name, r in rects.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"{fn}: rects の名前は空でない文字列にしてください: {name!r}")
        out[name] = _rect(fn, f"rects[{name!r}]", r, img_size)
    return out


def _hide_arg(fn, hide, named, img_size):
    """annotate(hide=) を検証して [(x0, y0, x1, y1), …] にする（名前は rects= から解く）"""
    if hide is None:
        return []
    if isinstance(hide, (str, bytes)) or not isinstance(hide, (list, tuple)):
        raise TypeError(
            f"{fn}: hide は矩形（か rects の名前）の並びで指定してください: {hide!r}")
    if len(hide) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                              for v in hide):
        raise ValueError(
            f"{fn}: hide は矩形の並びです。1つでも [(x0, y0, x1, y1)] のように並びで包んでください")
    out = []
    for i, r in enumerate(hide):
        if isinstance(r, str):
            if r not in named:
                have = ", ".join(repr(k) for k in named) or "（rects= が無い）"
                raise ValueError(
                    f"{fn}: hide[{i}] の名前 {r!r} は rects にありません（ある名前: {have}）"
                    f"{_suggest_hint(r, list(named))}")
            out.append(tuple(named[r]))
        else:
            out.append(_rect(fn, f"hide[{i}]", r, img_size))
    return out


def _resolve_image(fn, image):
    """画像のパスを検証し、(パス, (幅, 高さ)) を返す。見つからなければ asset() で探す"""
    if not isinstance(image, (str, os.PathLike)):
        raise TypeError(f"{fn}: image は画像ファイルのパスで指定してください: {image!r}")
    path = os.fspath(image)
    if not os.path.isfile(path):
        path = asset(path)
    Image = fk.need(fn).Image
    try:
        with Image.open(path) as im:          # ヘッダだけ読む
            w, h = im.size
    except OSError:
        raise ValueError(f"{fn}: 画像として読めません: {path}") from None
    return path, (int(w), int(h))


# --- 時刻と配置（標準ライブラリだけ。build / figure / 描画で共通）---

def _ease_out_cubic(u):
    """下線を引く速さの変化（終わりで減速）"""
    u = min(1.0, max(0.0, u))
    return 1.0 - (1.0 - u) ** 3


def _smooth(u):
    u = min(1.0, max(0.0, u))
    return u * u * (3.0 - 2.0 * u)


def _lerp_rect(a, b, p):
    return tuple(x + (y - x) * p for x, y in zip(a, b))


def _started(t, t0, dur):
    """t 秒に出来事（t0 秒から dur 秒）が始まっているか。

    dur > 0 は t0 より後（t0 ちょうどのコマは前の状態）。dur=0 のカットは t0 のコマから
    （t0 以降の最初のコマが終わった状態）。
    """
    if dur > 0:
        return t > t0
    return t >= t0 - _CUT_EPS


def _progress(t, t0, dur):
    """t 秒の進み具合（dur > 0 は (t − t0) / dur。上は切らない）。dur=0 は始まっていれば 1"""
    if dur > 0:
        return (t - t0) / dur
    return 1.0 if t >= t0 - _CUT_EPS else 0.0


def _crop_at(spec, t):
    """t 秒の切り出し（元の画像の px）"""
    crop = spec["crop"]
    for z in spec["zooms"]:
        if not _started(t, z["t"], z["dur"]):
            break
        p = _progress(t, z["t"], z["dur"])
        if p < 1.0 - 1e-9:          # 終わりの秒ちょうどのコマ（浮動小数の誤差）は寄り終えた絵
            return _lerp_rect(crop, z["rect"], z["_f"](p))
        crop = z["rect"]
    return crop


def _crop_moving(spec, t):
    """t 秒に切り出しが動いている途中か（寄りの区間の中。dur=0 のカットは動かない）"""
    for z in spec["zooms"]:
        if z["dur"] > 0 and _started(t, z["t"], z["dur"]) \
                and _progress(t, z["t"], z["dur"]) < 1.0 - 1e-9:
            return True
    return False


def _fit(spec, crop):
    """crop を枠に収めたときの (倍率 k, 左上 ox, oy, 幅 dw, 高さ dh)（キャンバスの px）"""
    W, H = spec["size"]
    m = spec["margin"]
    cw, ch = crop[2] - crop[0], crop[3] - crop[1]
    k = min(W / cw, H / ch)
    dw, dh = cw * k, ch * k
    return k, m + (W - dw) / 2.0, m + (H - dh) / 2.0, dw, dh


def _to_canvas(spec, crop, rect):
    """元の画像の矩形 → キャンバスの矩形（切り出し crop のとき）"""
    k, ox, oy, _dw, _dh = _fit(spec, crop)
    return (ox + (rect[0] - crop[0]) * k, oy + (rect[1] - crop[1]) * k,
            ox + (rect[2] - crop[0]) * k, oy + (rect[3] - crop[1]) * k)


def _mark_state(ev, t):
    """印・札の (不透明度, 進み具合)。不透明度 0 は描かない"""
    if not _started(t, ev["t"], ev["dur"]):
        return 0.0, 0.0
    u = _progress(t, ev["t"], ev["dur"])
    if ev["kind"] in ("box", "label"):
        alpha, prog = min(1.0, u), 1.0
    else:
        alpha, prog = (1.0 if u > 0 else 0.0), _ease_out_cubic(u)
    if ev["until"] is not None and t > ev["until"]:
        alpha *= max(0.0, 1.0 - (t - ev["until"]) / _OUT_DUR)
    return alpha, prog


def _focus_at(spec, t):
    """t 秒の照らし: (穴の矩形（元の画像の px）or None, 穴の広げ幅 px, 暗さ 0..1, ρ, e, feather,
    blur)。

    照らしていない所から: 穴は次の focus の形のまま暗さと blur（効き目）だけが増える。照らして
    いる所から別の focus へ: 穴の矩形・広げ幅・暗さ・ρ・e・feather・blur がなめらかに移る。
    focus(None) へ: 穴はそのまま暗さと blur だけが減る。
    """
    rect, pad, amount = None, 0.0, 0.0
    rho, e, feather, blur = 0.0, 0.0, 0.0, 0.0
    for d in spec["dims"]:
        if not _started(t, d["t"], d["dur"]):
            break
        p = _smooth(_progress(t, d["t"], d["dur"]))
        if d["rect"] is None:
            if rect is not None:
                amount *= 1.0 - p
                blur *= 1.0 - p
                if p >= 1.0:
                    rect, pad, amount = None, 0.0, 0.0
                    rho, e, feather, blur = 0.0, 0.0, 0.0, 0.0
        elif rect is None:
            rect, pad, amount = tuple(d["rect"]), d["pad"], d["amount"] * p
            rho, e, feather = d["rho"], d["e"], d["feather"]
            blur = d["blur"] * p
        else:
            rect = _lerp_rect(rect, d["rect"], p)
            pad += (d["pad"] - pad) * p
            amount += (d["amount"] - amount) * p
            rho += (d["rho"] - rho) * p
            e += (d["e"] - e) * p
            feather += (d["feather"] - feather) * p
            blur += (d["blur"] - blur) * p
        if p < 1.0:
            break
    return rect, pad, amount, rho, e, feather, blur


def _focus_hole(hole, view, e, feather):
    """穴の矩形（キャンバスの px。pad 込み）を e の率だけ左右へ延ばす（見えている範囲 view の
    外 feather + 2 px まで延ばしきると、左右の縁は見えている範囲に掛からない）"""
    x0, y0, x1, y1 = hole
    if e > 0:
        lo = min(x0, view[0]) - feather - 2.0
        hi = max(x1, view[2]) + feather + 2.0
        x0 += (lo - x0) * e
        x1 += (hi - x1) * e
    return (x0, y0, x1, y1)


def _focus_weight(np, X, Y, hole, rho, feather):
    """画素の中心 (X[j], Y[i]) の照らしの重み w（穴の中 0、外 1）。(len(Y), len(X)) の float32。

    穴 = 矩形 hole の角を楕円の弧（半径 ρ·w/2, ρ·h/2）で丸めた形。縁からの符号つきの距離は、
    辺では正確（辺に垂直な距離）、角では楕円の中心からの放射方向の近似（ρ=0 の角は角の点からの
    距離で正確）。feather > 0 は smoothstep(d / feather)（d は外への距離。穴の中は 0）、
    feather=0 は clip(d + 0.5, 0, 1)（画素の被覆率の近似。縁は真の形から 0.5px 以内）。
    """
    x0, y0, x1, y1 = hole
    rx, ry = rho * (x1 - x0) / 2.0, rho * (y1 - y0) / 2.0
    Xr, Yc = X[None, :], Y[:, None]
    signed = np.maximum(np.maximum(x0 - Xr, Xr - x1), np.maximum(y0 - Yc, Yc - y1))
    ux = np.maximum(x0 + rx - Xr, Xr - (x1 - rx))      # 角の弧の中心より外か（横）
    uy = np.maximum(y0 + ry - Yc, Yc - (y1 - ry))      # （縦）
    corner = (ux > 0) & (uy > 0)
    if corner.any():
        cux = np.broadcast_to(ux, signed.shape)[corner]
        cuy = np.broadcast_to(uy, signed.shape)[corner]
        dist = np.hypot(cux, cuy)
        if rx > 0 and ry > 0:
            r = np.hypot(cux / rx, cuy / ry)               # 1 が楕円の弧の上
            signed[corner] = dist * (1.0 - 1.0 / r)
        else:
            signed[corner] = dist
    if feather > 0:
        u = np.clip(signed / feather, 0.0, 1.0)
        w = u * u * (3.0 - 2.0 * u)
    else:
        w = np.clip(signed + 0.5, 0.0, 1.0)
    return w.astype(np.float32)


def _mark_end(ev):
    return ev["until"] + _OUT_DUR if ev["until"] is not None else ev["t"] + ev["dur"]


# --- 札の置き方（標準ライブラリだけ。build での側の決定・描画・申告で共通）---

def _canvas_size(spec):
    W, H = spec["size"]
    m = spec["margin"]
    return W + 2 * m, H + 2 * m


def _label_target(spec, lab, crop):
    """札が添う矩形（キャンバスの px）と、それが見えている範囲に掛かるか"""
    _k, ox, oy, dw, dh = _fit(spec, crop)
    if lab["rect"] is None:                  # 見えている範囲
        return (ox, oy, ox + dw, oy + dh), True
    x0, y0, x1, y1 = _to_canvas(spec, crop, lab["rect"])
    seen = not (x1 <= ox or x0 >= ox + dw or y1 <= oy or y0 >= oy + dh)
    return (x0, y0, x1, y1), seen


def _label_xy(lab, target, side, inside):
    """矩形 target の辺 side に、align・gap どおりに置いたときの札の左上（端数のまま）"""
    x0, y0, x1, y1 = target
    bw, bh, g = lab["w"], lab["h"], lab["gap"]
    align = lab["align"]
    if side in ("top", "bottom"):
        if side == "top":
            y = y0 + g if inside else y0 - g - bh
        else:
            y = y1 - g - bh if inside else y1 + g
        lo, hi, n = x0, x1, bw
    else:
        if side == "left":
            x = x0 + g if inside else x0 - g - bw
        else:
            x = x1 - g - bw if inside else x1 + g
        lo, hi, n = y0, y1, bh
    if align == "start":
        v = lo + g if inside else lo
    elif align == "end":
        v = hi - g - n if inside else hi - n
    else:
        v = (lo + hi - n) / 2.0
    if side in ("top", "bottom"):
        return v, y
    return x, v


def _label_candidates(lab):
    """置く側の候補: 指定の側（指定の内外）→ 同じ側の内外の逆 → 反対の側の外"""
    side, inside = lab["side"], lab["inside"]
    out = [(side, inside), (side, not inside), (_OPPOSITE[side], False)]
    seen = []
    for c in out:
        if c not in seen:
            seen.append(c)
    return seen


def _label_pos(spec, lab, t, place=None):
    """t 秒の札の左上 (x, y) と、描くか（矩形が見えている範囲に掛かるか）。

    place: (側, 内か, キャンバスの内へ寄せるか)。None は build で決めた lab["_place"]
    （まだ無ければ最初の候補）。切り出しが止まっているコマは整数の位置にする。
    """
    if place is None:
        place = lab.get("_place") or (lab["side"], lab["inside"], False)
    side, inside, clamp = place
    crop = _crop_at(spec, t)
    target, seen = _label_target(spec, lab, crop)
    x, y = _label_xy(lab, target, side, inside)
    if clamp:
        CW, CH = _canvas_size(spec)
        x = min(max(x, 0.0), max(0.0, CW - lab["w"]))
        y = min(max(y, 0.0), max(0.0, CH - lab["h"]))
    if not _crop_moving(spec, t):
        x, y = float(math.floor(x + 0.5)), float(math.floor(y + 0.5))
    return x, y, seen


def _label_window(lab, end):
    """札の出ている区間 [始まり, 終わり)（終わりは消え終わる秒か図の終わり）"""
    stop = lab["until"] + _OUT_DUR if lab["until"] is not None else end
    return lab["t"], max(stop, lab["t"])


def _label_check_frames(spec, lab, fps_frac, n_frames):
    """札の置き方を確かめるコマの番号（出ている間で、切り出しの違うコマを漏らさない最小の組:
    出始めのコマ・寄りの区間の中の全部のコマ・寄り終えた直後のコマ）"""
    end = float(Fraction(n_frames) / fps_frac)
    w0, w1 = _label_window(lab, end)

    def frame_of(sec):
        return int(math.floor(Fraction(repr(float(sec))) * fps_frac))

    idx = set()
    lo = max(0, frame_of(w0) - 1)
    hi = min(n_frames - 1, frame_of(w1) + 1)
    idx.update(range(lo, min(hi, lo + 3) + 1))
    for z in spec["zooms"]:
        a = max(lo, frame_of(z["t"]) - 1)
        b = min(hi, frame_of(z["t"] + z["dur"]) + 2)
        idx.update(range(a, b + 1))
    out = []
    for i in sorted(idx):
        t = float(Fraction(i) / fps_frac)
        if t >= w1 or _mark_state(lab, t)[0] <= 0.0:
            continue
        out.append((i, t))
    return out


def _label_fits(spec, lab, frames, place):
    CW, CH = _canvas_size(spec)
    for _i, t in frames:
        x, y, seen = _label_pos(spec, lab, t, place)
        if not seen:
            continue
        if x < -1e-6 or y < -1e-6 or x + lab["w"] > CW + 1e-6 or y + lab["h"] > CH + 1e-6:
            return False
    return True


def _label_side(spec, lab, fps_frac, n_frames):
    """置く側を決める（build で1回）。(側, 内か, 内へ寄せるか, 収まったか) を返す"""
    frames = _label_check_frames(spec, lab, fps_frac, n_frames)
    cands = _label_candidates(lab)
    for side, inside in cands:
        if _label_fits(spec, lab, frames, (side, inside, False)):
            return (side, inside, False), True
    side, inside = cands[0]
    return (side, inside, True), False


def _label_moves(spec, lab, end):
    """札の出ている間に切り出しが動くか（寄りの区間・カットが出ている区間に掛かる）"""
    w0, w1 = _label_window(lab, end)
    for z in spec["zooms"]:
        if z["dur"] > 0:
            if z["t"] < w1 and z["t"] + z["dur"] > w0:
                return True
        elif w0 < z["t"] < w1:
            return True
    return False


def _overlaps(a, da, b, db):
    """区間 [a, a+da) と [b, b+db) が重なるか。dur=0 のカットは点で、同じ秒の点どうし・
    区間の始まりや中の点も重なりとみなす（どちらを先に効かせるかが決まらない）"""
    if a == b:
        return True
    return a < b + db and b < a + da


# --- 組み立て役 ---

class Annotate:
    """annotate() が返す組み立て役。印と寄りを積んで build() で動画 Object にする。

    時刻 at はすべて build() で作る動画の先頭を 0 とした秒。メソッドは自分を返す。
    矩形は元の画像の px の (x0, y0, x1, y1) か、annotate(rects=) の辞書の名前。
    """

    def __init__(self, path, img_size, size, margin, crop, frame, frame_width, palette,
                 rects=None, hide=()):
        self._path = path
        self._rects = dict(rects or {})
        self._hide = [tuple(r) for r in hide]
        self._img = img_size
        self._size = size
        self._margin = margin
        self._crop = crop
        self._frame = frame
        self._frame_width = frame_width
        self._palette = palette
        self._marks = []
        self._dims = []
        self._zooms = []
        self._labels = []

    def __repr__(self):
        return (f"Annotate({os.path.basename(self._path)}, {self._size[0]}x{self._size[1]}, "
                f"印={len(self._marks)}, focus={len(self._dims)}, zoom={len(self._zooms)}, "
                f"札={len(self._labels)}, hide={len(self._hide)})")

    def _resolve_rect(self, fn, name, value):
        """矩形の引数（4つの数か rects= の名前）を元の画像の px の tuple にする"""
        if isinstance(value, str):
            if value in self._rects:
                return self._rects[value]
            have = ", ".join(repr(k) for k in self._rects) or "（rects= が無い）"
            raise ValueError(
                f"{fn}: {name} の名前 {value!r} は annotate(rects=) にありません"
                f"（ある名前: {have}）{_suggest_hint(value, list(self._rects))}")
        return _rect(fn, name, value, self._img)

    # -- 印 --

    def _until(self, fn, at, until):
        if until is None:
            return None
        until = fk.sec(fn, "until", until)
        if until <= at:
            raise ValueError(f"{fn}: until（{until:g}）は at（{at:g}）より後にしてください")
        return until

    def box(self, rect, at=0, *, color="accent", width=5, pad=8, radius=6, dur=0.25, until=None):
        """rect を外側から囲む枠を、at 秒から dur 秒で現す。

        rect: 囲む矩形（元の画像の px の (x0, y0, x1, y1) か rects= の名前）。
        color: 枠の色（図の色の名前 accent / fg / muted …・'#e0241b'・(r, g, b[, a])）。
        width: 線の太さ px。pad: 矩形と枠の内側のあき px。radius: 角の丸み px（線の中心で）。
        dur: 現れるのにかける秒（不透明度 0 → 1。0 は at のコマから出ている）。
        until: 消す秒（None は最後まで）。字間の狭い所を囲むときは pad を小さく（隣の字に線が掛かるなら underline にする）。
        """
        fn = "annotate.box"
        r = self._resolve_rect(fn, "rect", rect)
        at = fk.sec(fn, "at", at)
        self._marks.append({
            "kind": "box", "rect": list(r), "t": at, "color": list(fk.color(fn, color, self._palette)),
            "width": _num(fn, "width", width, 0.5, 64), "pad": _num(fn, "pad", pad, 0, 200),
            "radius": _num(fn, "radius", radius, 0, 200), "dur": fk.dur(fn, "dur", dur, zero=True),
            "until": self._until(fn, at, until)})
        return self

    def underline(self, rect, at=0, *, color="accent", width=5, gap=6, dur=0.4, until=None):
        """rect の下に、at 秒から dur 秒で左から右へ線を引く。

        rect: 下線を引く矩形（元の画像の px の (x0, y0, x1, y1)。文字の行の上下を含める）か
          rects= の名前。矩形（か名前）の並び [r1, r2, …] は1行ずつの下線へ展開する: 行 i は
          dur × 幅 i ÷ 幅の合計 の秒で、前の行の終わりに始まる（1行ずつ積んだのと同じ）。
        color: 線の色。width: 線の太さ px（端は丸い）。gap: 矩形の下端と線のあき px。
        dur: 引き終わるまでの秒（終わりで減速する。0 は at のコマから引き終わっている）。
        until: 消す秒（None は最後まで。並びのときは全部の行に同じ until）。
        """
        fn = "annotate.underline"
        if _is_rect_seq(rect):
            rs = [self._resolve_rect(fn, f"rect[{i}]", r) for i, r in enumerate(rect)]
        else:
            rs = [self._resolve_rect(fn, "rect", rect)]
        at = fk.sec(fn, "at", at)
        dur = fk.dur(fn, "dur", dur, zero=True)
        col = list(fk.color(fn, color, self._palette))
        width = _num(fn, "width", width, 0.5, 64)
        gap = _num(fn, "gap", gap, 0, 200)
        if len(rs) == 1:
            plan = [(rs[0], at, dur)]
        else:
            total = sum(r[2] - r[0] for r in rs)
            plan, t = [], at
            for r in rs:
                d = dur * (r[2] - r[0]) / total
                plan.append((r, t, d))
                t = t + d
        rows = [{"kind": "underline", "rect": list(r), "t": t, "color": list(col),
                 "width": width, "gap": gap, "dur": d, "until": self._until(fn, t, until)}
                for r, t, d in plan]
        self._marks.extend(rows)
        return self

    def focus(self, rect, at=0, *, dim=_FOCUS_DIM, blur=0, shape="rect", feather=0, pad=8,
              dur=0.3):
        """rect の外を at 秒から dur 秒で暗くする・ぼかす（照らし）。None で元に戻す。

        rect: 明るいまま残す矩形（元の画像の px の (x0, y0, x1, y1) か rects= の名前）か None。
          すでに照らしているときは、穴の矩形・pad・形・feather・暗さ・blur が dur 秒で次の
          focus へ移る。
        dim: 暗さ（黒の不透明度。0〜1）。
        blur: 穴の外をぼかす強さ（ガウスの σ px。0〜200。0 はぼかさない）。重み w（穴の中 0、
          外 1）で、ぼかした絵（σ × 1/3・2/3・1 の3段）を混ぜてから黒を dim·w で重ねる。
          dim=0 で blur > 0 は暗くせずにぼかすだけ（ピント送り）。dim と blur の両方が 0 は ValueError。
        shape: 穴の形 'rect'（矩形）・'ellipse'（pad 込みの矩形に内接する楕円）・'band'（左右を
          見えている範囲の外まで延ばした帯。行だけ残して暗くする）。
        feather: 縁のぼかしの幅 px（0 は鋭い縁。> 0 は穴の縁から外へ feather px で
          smoothstep により暗さが dim に達する）。
        pad: 穴を矩形より広げる px（囲みの枠が穴に入る）。feather・blur・pad はキャンバスの px
          （図の中の寄りで変わらない）。
        dur: 移るのにかける秒（0 は at のコマから移り終えている）。
        暗くするのは画像の見えている範囲だけ（余白は透明のまま）。focus は区間を重ねずに順に積む。
        """
        fn = "annotate.focus"
        r = None if rect is None else self._resolve_rect(fn, "rect", rect)
        at = fk.sec(fn, "at", at)
        dur = fk.dur(fn, "dur", dur, zero=True)
        dim = _num(fn, "dim", dim, 0, 1)
        blur = _num(fn, "blur", blur, 0, _BLUR_MAX)
        if dim <= 0 and blur <= 0:
            raise ValueError(
                f"{fn}: dim と blur のどちらかは 0 より大きくしてください"
                f"（暗くするなら dim、ぼかすなら blur。戻すときは focus(None)）")
        _require_choice(fn, "shape", shape, tuple(_FOCUS_SHAPES))
        feather = _num(fn, "feather", feather, 0, 2000)
        pad = _num(fn, "pad", pad, 0, 200)
        for d in self._dims:
            if _overlaps(at, dur, d["t"], d["dur"]):
                raise ValueError(
                    f"{fn}: {at:g}〜{at + dur:g} 秒が、先に積んだ focus（{d['t']:g}〜"
                    f"{d['t'] + d['dur']:g} 秒）と重なっています。focus は1つずつ順に積んでください")
        if r is None:
            self._dims.append({"rect": None, "t": at, "dur": dur, "amount": None, "pad": None})
        else:
            rho, e = _FOCUS_SHAPES[shape]
            self._dims.append({"rect": list(r), "t": at, "dur": dur, "amount": dim, "pad": pad,
                               "rho": rho, "e": e, "feather": feather, "blur": blur})
        return self

    def zoom(self, rect, at=None, *, land=None, dur=1.0, easing="ease_in_out_cubic"):
        """at 秒から dur 秒で、切り出しを rect へ動かす（寄る・引く・横へ動く）。

        rect: 次に見せる範囲（元の画像の px の (x0, y0, x1, y1) か rects= の名前。縦横比を
          保って枠に収める）。
        at / land: 寄り始める秒 / 寄り終える秒（片方でよい。validate._require_span）。
          land だけ → at = land − dur（負は ValueError）。両方 → dur = land − at（dur を
          1.0 以外にして食い違えば ValueError）。どちらも無ければ at=0。
        dur: 寄るのにかける秒（0 は at のコマで切り替わるカット）。
        easing: 動きの速さの変化（イージングの名前・関数・Expr。None は等速）。
        印と暗くする穴は画像の座標についていく。zoom は区間が重ならないように順に積む。
        """
        fn = "annotate.zoom"
        r = self._resolve_rect(fn, "rect", rect)
        if at is None and land is None:
            at = 0
        # at と land の両方を書いたときは、既定の dur（1.0）を「書いていない」として扱う
        span_dur = dur
        if (at is not None and land is not None and not isinstance(dur, bool)
                and isinstance(dur, (int, float)) and dur == 1.0):
            span_dur = None
        at, dur = _require_span(fn, at, land, span_dur, 1.0)
        at = fk.sec(fn, "at", at)
        dur = fk.dur(fn, "dur", dur, zero=True)
        f, key = fk.easing(fn, easing)
        for z in self._zooms:
            if _overlaps(at, dur, z["t"], z["dur"]):
                raise ValueError(
                    f"{fn}: {at:g}〜{at + dur:g} 秒が、先に積んだ zoom（{z['t']:g}〜"
                    f"{z['t'] + z['dur']:g} 秒）と重なっています。zoom は1つずつ順に積んでください")
        self._zooms.append({"rect": list(r), "t": at, "dur": dur, "easing": key, "_f": f})
        return self

    # -- 札 --

    def label(self, rect, text, at=0, *, side="top", align="start", inside=False, look="plate",
              size=36, gap=8, dur=0.25, until=None, **fmt):
        """rect の辺に、at 秒から dur 秒で板つきの字の札を現す（framekit.plate）。

        rect: 札を添える矩形（元の画像の px の (x0, y0, x1, y1) か rects= の名前）。
          None は画像の見えている範囲（出典・注記の札）。
        text: 札の字（空でない文字列。改行で複数行）。
        side: 添える辺 'top' / 'bottom' / 'left' / 'right'。align: 辺に沿った位置
          'start'（上・左の端）/ 'center' / 'end'。inside: True は矩形の縁から内へ置く。
          矩形の縁から gap px 離す（inside=True で align が端なら、辺に沿っても gap px 離す）。
        look: 'plate'（暗い板に白い字。fill= で板の色）か 'stripe'（板の外へ 0.35×size 張り出した
          黄と黒の 45° の縞。線 0.3×size・間隔 0.6×size）。
        size: 字の大きさ px（画面の px。寄っても変わらない）。gap: 矩形と札のあき px。
        dur: 現れるのにかける秒（不透明度。0 は at のコマから出ている）。until: 消す秒（None は最後まで）。
        fmt: framekit.plate の書式（fill・font・font_index・weight・color・border など）。
        置く側は build のときに1回だけ決める: 出ている間の全コマでキャンバスに収まる最初の候補
        （指定の側 → 同じ側の内外の逆 → 反対の側の外）。どれも収まらなければ警告して、
        キャンバスの内へ寄せる。札どうしが重なるときも警告する。大きさは一定で位置だけ矩形を
        追い（図の中の寄りの間も消さない）、矩形が見えている範囲に掛からないコマは描かない。
        p.audit() へ字を申告し（framekit.text_meta）、札ごとに obj.part('label1'…) を申告する。
        """
        fn = "annotate.label"
        r = None if rect is None else self._resolve_rect(fn, "rect", rect)
        if not isinstance(text, str):
            raise TypeError(f"{fn}: text は文字列で指定してください: {text!r}")
        if not text.strip():
            raise ValueError(f"{fn}: text は空でない文字列にしてください: {text!r}")
        at = fk.sec(fn, "at", at)
        _require_choice(fn, "side", side, _LABEL_SIDES)
        _require_choice(fn, "align", align, _LABEL_ALIGNS)
        _require_choice(fn, "look", look, _LABEL_LOOKS)
        if not isinstance(inside, bool):
            raise TypeError(f"{fn}: inside は True / False で指定してください: {inside!r}")
        size = _num(fn, "size", size, 4, 400)
        gap = _num(fn, "gap", gap, 0, 400)
        dur = fk.dur(fn, "dur", dur, zero=True)
        until = self._until(fn, at, until)
        sp = fk.plate(fn, text, size=size, **fmt)
        e = int(round(size * _STRIPE_OUT)) if look == "stripe" else 0
        self._labels.append({
            "kind": "label", "rect": None if r is None else list(r), "text": text, "t": at,
            "dur": dur, "until": until, "side": side, "align": align, "inside": inside,
            "look": look, "size": size, "gap": gap,
            "w": sp.w + 2 * e, "h": sp.h + 2 * e, "e": e, "_sp": sp})
        return self

    # -- 組み立て --

    def _spec(self):
        zooms = sorted(self._zooms, key=lambda z: z["t"])
        dims = sorted(self._dims, key=lambda d: d["t"])
        return {
            "size": self._size, "margin": self._margin, "crop": self._crop,
            "zooms": zooms,
            "dims": dims, "marks": list(self._marks),
            "labels": [dict(lab) for lab in self._labels],
            "frame": self._frame, "frame_width": self._frame_width,
            "hide": sorted(set(self._hide)),   # 同じ矩形を2回書いても同じ絵なので、鍵も1つに
        }

    def _params(self, spec):
        """鍵に入れる値（絵に効くものだけ。同一出力なら同一鍵）。

        札（labels）は札があるときだけ入れる（札の無い図の鍵は札を入れる前と同じ）。札は字と
        書式を入れず Sprite.sig（描いた絵の署名）と置き方を入れる（既定値を書いても同じ鍵）。
        build で決めた側と part は入れない（決め方を変えたら _ANNOTATE_VER を上げる）。
        focus の鍵の中の名前は dim の頃のまま（dims・amount）。形と縁とぼかし（rho・e・feather・
        blur）は既定の 0 と違うときだけ入れ（矩形・鋭い縁の focus の鍵は dim の頃と同じ）、hide は
        並べ替えて、あるときだけ入れる。
        """
        params = {
            "size": list(spec["size"]), "margin": spec["margin"], "crop": list(spec["crop"]),
            "frame": None if spec["frame"] is None else list(spec["frame"]),
            "frame_width": spec["frame_width"] if spec["frame"] is not None else None,
            "marks": spec["marks"],
            "dims": [{k: v for k, v in d.items()
                      if k not in ("rho", "e", "feather", "blur") or v != 0}
                     for d in spec["dims"]],
            "zooms": [{k: v for k, v in z.items() if k != "_f"} for z in spec["zooms"]],
        }
        if spec["labels"]:
            params["labels"] = [
                {"sig": lab["_sp"].sig, "rect": lab["rect"], "t": lab["t"], "dur": lab["dur"],
                 "until": lab["until"], "side": lab["side"], "align": lab["align"],
                 "inside": lab["inside"], "look": lab["look"], "gap": lab["gap"],
                 "size": lab["size"]}
                for lab in spec["labels"]]
        if spec["hide"]:
            params["hide"] = [list(r) for r in spec["hide"]]
        return params

    def _end_time(self, spec):
        ends = [_mark_end(m) for m in spec["marks"]]
        ends += [d["t"] + d["dur"] for d in spec["dims"]]
        ends += [z["t"] + z["dur"] for z in spec["zooms"]]
        ends += [_mark_end(lab) for lab in spec["labels"]]
        return max(ends, default=0.0)

    def _place_labels(self, spec, fps_frac, n_frames):
        """札の置く側を決め（lab["_place"]）、警告と part の申告の並びを返す"""
        if not spec["labels"]:
            return []
        proj = current_project()
        end = float(Fraction(n_frames) / fps_frac)
        checks = []
        for i, lab in enumerate(spec["labels"]):
            place, ok = _label_side(spec, lab, fps_frac, n_frames)
            lab["_place"] = place
            if not ok:
                _warn(proj, f"annotate.label: 札 {i + 1}（{lab['text']!r}）はどの側に置いても"
                            f"キャンバス（{_canvas_size(spec)[0]}x{_canvas_size(spec)[1]}）に"
                            f"収まらないので、キャンバスの内へ寄せます（margin を広げるか size を"
                            f"下げてください）")
            checks.append(dict(_label_check_frames(spec, lab, fps_frac, n_frames)))
        # 札どうしの重なり（両方が出ていて描くコマ）
        warned = set()
        for i in range(len(spec["labels"])):
            for j in range(i + 1, len(spec["labels"])):
                a, b = spec["labels"][i], spec["labels"][j]
                for k in sorted(set(checks[i]) | set(checks[j])):
                    t = float(Fraction(k) / fps_frac)
                    if _mark_state(a, t)[0] <= 0.0 or _mark_state(b, t)[0] <= 0.0:
                        continue
                    ax, ay, sa = _label_pos(spec, a, t)
                    bx, by, sb = _label_pos(spec, b, t)
                    if not (sa and sb):
                        continue
                    if ax < bx + b["w"] and bx < ax + a["w"] and ay < by + b["h"] and by < ay + a["h"]:
                        if (i, j) not in warned:
                            warned.add((i, j))
                            _warn(proj, f"annotate.label: 札 {i + 1}（{a['text']!r}）と札 {j + 1}"
                                        f"（{b['text']!r}）が {t:g} 秒に重なっています"
                                        f"（side・align・at をずらしてください）")
                        break
        # 申告は描かれる札だけ（描くコマ＝出ていて、矩形が見えている範囲に掛かるコマが1つはある）。
        # 描かれない札を申告すると、点検・時刻表に映っていない字が載る
        parts = []
        for i, lab in enumerate(spec["labels"]):
            lab["_drawn"] = any(_label_pos(spec, lab, t)[2] for t in checks[i].values())
            if not checks[i]:
                _warn(proj, f"annotate.label: 札 {i + 1}（{lab['text']!r}）は図の尺"
                            f"（{end:g} 秒）の中で一度も出ないので描かれません"
                            f"（at を前へずらすか build(duration=) を延ばしてください）")
            if not lab["_drawn"]:
                continue
            rect = None
            if not _label_moves(spec, lab, end):
                w0, _w1 = _label_window(lab, end)
                x, y, _seen = _label_pos(spec, lab, w0 + max(lab["dur"], 0.0))
                rect = (x, y, x + lab["w"], y + lab["h"])
            at = lab["t"] + lab["dur"]
            if lab["until"] is not None and lab["until"] <= at:
                at = lab["t"]
            parts.append(dict(name=f"label{i + 1}", rect=rect, at=at, until=lab["until"],
                              text=lab["text"], size=lab["size"], spoken=False))
        return parts

    def build(self, duration=None):
        """印と寄りを積んだ画像を、1本の透過動画 Object にする（framekit.build）。

        duration: 秒。省略時は最後の印・寄りが終わった絵のコマまで（何も無ければ1コマ）。
          コマ i は i/fps 秒の絵なので、終わりの秒以降のコマを1枚含める（含めないと、
          time() で長く出したときに残る最後のコマが、下線の引き終わる手前の絵になる）。
          time() でそれより長く表示すると最後のコマが残る。
        戻り値の Object の obj.figure に次が付く:
          figure.size        … キャンバスの (幅, 高さ)（size の上下左右に margin を足したもの）
          figure.margin      … 余白 px
          figure.area(t)     … t 秒に画像が見えている範囲 (x0, y0, x1, y1)（キャンバスの px）
          figure.rect(r, t)  … 元の画像の矩形 r（4つの数か rects= の名前）が t 秒にキャンバスの
                               どこに来るか
          figure.rects       … rects= の {名前: (x0, y0, x1, y1)}（元の画像の px）
        札（label）があれば、置く側をここで決め、字を p.audit() へ申告し（obj._text_image）、
        札ごとに obj.part('label1'…) を申告する（at は現れ終わる秒。出ている間に切り出しが
        動かない札は rect にキャンバスの px の箱、動く札は rect=None。一度も描かれない札は
        申告しない。出始めが図の尺以降なら警告する）。
        """
        fn = "annotate.build"
        spec = self._spec()
        fps_frac = _fps_fraction(_resolve_fps(fn, None))
        if duration is None:
            # 終わりの秒以降の最初のコマ（10 進で正確に読んで切り上げ）までを描く
            end = Fraction(repr(self._end_time(spec))) * fps_frac
            n_frames = math.ceil(end) + 1 if end > 0 else 1
        else:
            n_frames = fk.n_frames_for(fk.dur(fn, "duration", duration), fps_frac)
        W, H = spec["size"]
        m = spec["margin"]
        CW, CH = W + 2 * m, H + 2 * m
        parts = self._place_labels(spec, fps_frac, n_frames)
        sprites = [lab["_sp"] for lab in spec["labels"]]
        shown = [lab["_sp"] for lab in spec["labels"] if lab.get("_drawn")]
        text = fk.text_meta(shown, width=CW, height=CH) if shown else None
        # 最後のコマの後は画像と全面配列を手放す（再描画時には作り直す）
        draw = fk.renderer_draw(lambda: _Renderer(self._path, spec, (CW, CH)), n_frames, fps_frac)

        def area(t):
            _k, ox, oy, dw, dh = _fit(spec, _crop_at(spec, float(t)))
            return (ox, oy, ox + dw, oy + dh)

        def rect(r, t):
            return _to_canvas(spec, _crop_at(spec, float(t)),
                              self._resolve_rect("figure.rect", "r", r))

        info = SimpleNamespace(size=(CW, CH), margin=m, area=area, rect=rect,
                               rects=dict(self._rects), image_size=tuple(self._img))
        return fk.build(fn, kind="annotate", ver=_ANNOTATE_VER, params=self._params(spec),
                        draw=draw, n_frames=n_frames, size=(CW, CH), files=[self._path],
                        fonts=sprites, text=text, info=info, parts=parts or None)


# --- 描画 ---

def _axis_cov(np, lo, hi, n):
    """画素 0..n-1 が区間 [lo, hi) に占める割合（連続座標）"""
    idx = np.arange(n, dtype=np.float64)
    return np.clip(np.minimum(idx + 1.0, hi) - np.maximum(idx, lo), 0.0, 1.0).astype(np.float32)


def _full_span(x, n, s):
    """幅 n px の絵を左端 x・倍率 s で写したとき、画像が丸ごと掛かる画素の範囲 [lo, hi)。

    warp_patch と同じ写し方（縮めるときは INTER_AREA で整数の寸法 m へ縮めてから INTER_LINEAR）で、
    画素の中心の標本が絵の外（透明）を混ぜない画素だけ。縮めた絵の1画素は画面の e = n·s/m px。
    画素 d の中心 d + 0.5 が x + 0.5·e 以上、x + (m − 0.5)·e 以下なら外を混ぜない。
    """
    m = max(1, int(round(n * s))) if s < 1.0 else n
    e = n * s / m
    lo = int(math.ceil(x + 0.5 * e - 0.5 - 1e-9))
    hi = int(math.floor(x + (m - 0.5) * e - 0.5 + 1e-9)) + 1
    return lo, hi


def _hide_patch(np, cv2, im, rect):
    """隠す矩形の絵: (左上 x, 左上 y, 事前乗算の float32 の配列)（元の画像の px）。

    矩形に掛かる画素の範囲を元の画像から取り、矩形の左上の画素から数えた _HIDE_CELL px の
    升目ごとの平均（端の升目は中にある画素だけの平均）にしてから、σ = _HIDE_CELL / 3 で
    ぼかす（範囲の外の画素は混ぜない。端は複製）。
    """
    iw, ih = im.size
    x0, y0 = max(0, int(math.floor(rect[0]))), max(0, int(math.floor(rect[1])))
    x1, y1 = min(iw, int(math.ceil(rect[2]))), min(ih, int(math.ceil(rect[3])))
    a = np.asarray(im.crop((x0, y0, x1, y1)).convert("RGBA"), dtype=np.uint8)
    a = a.astype(np.float64) * (1.0 / 255.0)
    a[..., :3] *= a[..., 3:4]
    h, w = a.shape[:2]
    ys, xs = np.arange(0, h, _HIDE_CELL), np.arange(0, w, _HIDE_CELL)
    sums = np.add.reduceat(np.add.reduceat(a, ys, axis=0), xs, axis=1)
    ny = np.diff(np.append(ys, h))
    nx = np.diff(np.append(xs, w))
    mean = sums / (ny[:, None] * nx[None, :])[..., None]
    mosaic = np.repeat(np.repeat(mean, ny, axis=0), nx, axis=1).astype(np.float32)
    out = cv2.GaussianBlur(mosaic, (0, 0), _HIDE_CELL / 3.0, borderType=cv2.BORDER_REPLICATE)
    out[..., :3] = np.minimum(out[..., :3], out[..., 3:4])   # 事前乗算の色は α を超えない
    out.flags.writeable = False
    return x0, y0, out


class _Renderer:
    """画像の取り込み・動かない層・前のコマを持つ描画役（build の draw の中で作る）"""

    def __init__(self, path, spec, canvas_size):
        self.spec = spec
        self.CW, self.CH = canvas_size
        deps = fk.need("annotate")
        self.np, self.cv2, Image = deps.np, deps.cv2, deps.Image
        np, cv2 = self.np, self.cv2
        crops = [spec["crop"]] + [z["rect"] for z in spec["zooms"]]
        k_max = max(_fit(spec, c)[0] for c in crops)
        # 一番寄ったときでも 1 未満の倍率なら、2^-n（≥ k_max）へ面積平均で縮めておく
        n = 0 if k_max >= 1.0 else int(math.floor(math.log2(1.0 / k_max) + 1e-9))
        step = 1 << n
        with Image.open(path) as im:
            iw, ih = im.size
            # 切り出しの全部を覆う範囲（端の補間のため 2px 広げる）。原点は 2^n の倍数にそろえる
            x0 = max(0, int(math.floor(min(c[0] for c in crops))) - 2)
            y0 = max(0, int(math.floor(min(c[1] for c in crops))) - 2)
            x0, y0 = x0 - x0 % step, y0 - y0 % step
            x1 = min(iw, int(math.ceil(max(c[2] for c in crops))) + 2)
            y1 = min(ih, int(math.ceil(max(c[3] for c in crops))) + 2)
            rgba = np.asarray(im.crop((x0, y0, x1, y1)).convert("RGBA"), dtype=np.uint8)
            # 隠す矩形は、どれも元の画像から作る（貼る順に依らない。並びは _spec で並べ替え済み）
            patches = [_hide_patch(np, cv2, im, r) for r in spec.get("hide", ())]
        ph, pw = (-rgba.shape[0]) % step, (-rgba.shape[1]) % step
        if not patches:
            if ph or pw:      # 2^n の倍数へ、端の画素を複製して広げる（縮めた端が透けない）
                rgba = cv2.copyMakeBorder(rgba, 0, ph, 0, pw, cv2.BORDER_REPLICATE)
            src = rgba.astype(np.float32) * np.float32(1.0 / 255.0)
            src[..., :3] *= src[..., 3:4]
        else:
            # 隠した絵を、縮める前・端を広げる前に貼る（広げた端も隠した画素の複製になる）
            src = rgba.astype(np.float32) * np.float32(1.0 / 255.0)
            src[..., :3] *= src[..., 3:4]
            for px, py, patch in patches:
                ax, ay = px - x0, py - y0
                bx0, by0 = max(0, ax), max(0, ay)
                bx1 = min(src.shape[1], ax + patch.shape[1])
                by1 = min(src.shape[0], ay + patch.shape[0])
                if bx0 < bx1 and by0 < by1:
                    src[by0:by1, bx0:bx1] = patch[by0 - ay:by1 - ay, bx0 - ax:bx1 - ax]
            if ph or pw:
                src = cv2.copyMakeBorder(src, 0, ph, 0, pw, cv2.BORDER_REPLICATE)
        if step > 1:
            src = cv2.resize(src, (src.shape[1] // step, src.shape[0] // step),
                             interpolation=cv2.INTER_AREA)
        src.flags.writeable = False
        self.src, self.origin, self.f = src, (x0, y0), 1.0 / step
        self.frame_rgba = None if spec["frame"] is None else tuple(spec["frame"])
        self.label_imgs = [self._label_image(lab) for lab in spec.get("labels", ())]
        self.base = fk.layer_cache()
        # ぼかしの段（σ × 1/3・2/3・1）ごとの層（(切り出し, σ, 段) で描き直す）と、ぼかす前の写し
        self.blurred = [fk.layer_cache() for _ in range(_BLUR_LEVELS)]
        self.blur_src = (None, None)
        self.last_sig = None
        self.last = None

    def _label_image(self, lab):
        """札の絵（plate は Sprite のまま、stripe は縞の帯の上に板を置いた事前乗算の配列）"""
        sp = lab["_sp"]
        if lab["look"] != "stripe":
            return sp
        e, size = lab["e"], lab["size"]
        img = fk.canvas(lab["w"], lab["h"])
        box = (0.0, 0.0, float(lab["w"]), float(lab["h"]))
        fk.rect(img, box, _STRIPE_YELLOW)
        fk.hatch(img, box, _STRIPE_BLACK, spacing=size * _STRIPE_SPACING, angle=45,
                 width=size * _STRIPE_LINE)
        fk.blit(img, sp, e, e)
        img.flags.writeable = False
        return img

    def _frame_line(self, dst, crop):
        """画像のまわりの細い枠（_base とぼかしの層で同じ線を描く）"""
        if self.frame_rgba is not None:
            _k, ox, oy, dw, dh = _fit(self.spec, crop)
            hw = self.spec["frame_width"] / 2.0
            fk.rect(dst, (ox - hw, oy - hw, ox + dw + hw, oy + dh + hw), self.frame_rgba,
                    width=self.spec["frame_width"])

    def _base(self, crop):
        """画像（と枠）だけの層。切り出しが変わったときだけ描き直す"""
        def paint():
            spec = self.spec
            dst = fk.canvas(self.CW, self.CH)
            k, ox, oy, dw, dh = _fit(spec, crop)
            rx, ry = self.origin
            # 縮めた絵の画素 s' は元の画像の rx + s'/f にあたる → 画面では k/f 倍で置く
            fk.blit(dst, self.src, ox + (rx - crop[0]) * k, oy + (ry - crop[1]) * k,
                    scale=k / self.f, pivot=(0.0, 0.0), clip=(ox, oy, ox + dw, oy + dh))
            self._frame_line(dst, crop)
            return dst
        return self.base(tuple(round(v, 6) for v in crop), paint)

    def _view_box(self, crop):
        """見えている範囲 (x0, y0, x1, y1)（連続座標）と、それに掛かる画素の範囲（キャンバスの内）"""
        _k, ox, oy, dw, dh = _fit(self.spec, crop)
        ix0, iy0 = max(0, int(math.floor(ox))), max(0, int(math.floor(oy)))
        ix1, iy1 = min(self.CW, int(math.ceil(ox + dw))), min(self.CH, int(math.ceil(oy + dh)))
        return (ox, oy, ox + dw, oy + dh), (ix0, iy0, ix1, iy1)

    def _blur_source(self, crop, reach):
        """ぼかす前の画像の写し: (左上 x, 左上 y, 事前乗算の配列)（キャンバスの px）。

        見えている範囲の画素の外 reach px までを写す。写すのは画像が丸ごと掛かる画素だけ
        （_full_span。縁の画素は画像が一部しか掛からず半透明なので、そのまま fk.blur の端の
        複製に渡すと、紙の縁から内側へ約 3σ の幅で α が下がる）で、_base と同じ変換で切らずに
        写す。見えている範囲の画素に足りない所は、写した端の画素を複製して埋める（その外は
        fk.blur が端を複製する）。(切り出し, reach) ごとに1つ持つ（ぼかしの3段で使い回す）。
        """
        np = self.np
        key = (tuple(round(v, 6) for v in crop), reach)
        if self.blur_src[0] == key:
            return self.blur_src[1]
        k, ox, oy, _dw, _dh = _fit(self.spec, crop)
        _view, (ix0, iy0, ix1, iy1) = self._view_box(crop)
        rx, ry = self.origin
        x, y = ox + (rx - crop[0]) * k, oy + (ry - crop[1]) * k
        s = k / self.f
        sh, sw = self.src.shape[:2]
        fx0, fx1 = _full_span(x, sw, s)
        fy0, fy1 = _full_span(y, sh, s)
        bx0, bx1 = max(ix0 - reach, fx0), min(ix1 + reach, fx1)
        by0, by1 = max(iy0 - reach, fy0), min(iy1 + reach, fy1)
        if bx1 <= bx0 or by1 <= by0:          # 丸ごと掛かる画素が無い（ごく小さい絵）
            bx0, by0, bx1, by1 = ix0, iy0, ix1, iy1
        px, py, patch = fk.warp_patch(self.src, x, y, scale=s, pivot=(0.0, 0.0),
                                      box=(bx0, by0, bx1, by1))
        pl, pt = max(0, px - ix0), max(0, py - iy0)
        pr = max(0, ix1 - (px + patch.shape[1]))
        pb = max(0, iy1 - (py + patch.shape[0]))
        if pl or pt or pr or pb:
            patch = np.pad(patch, ((pt, pb), (pl, pr), (0, 0)), mode="edge")
            px, py = px - pl, py - pt
        out = (px, py, patch)
        self.blur_src = (key, out)
        return out

    def _edge_alpha(self, lay, crop):
        """ぼかしの層 lay（見えている範囲の画素）のうち、画像が丸ごと掛からない画素（紙の縁の
        帯。_full_span の外）の α を、ぼかさない画像の α に戻す（色は事前乗算のまま同じ比で）。

        紙の輪郭はぼかさない: ぼかしの写しは丸ごと掛かる画素の複製で縁を埋めるので、帯の画素は
        α が 1 に近い。_base の縁は画像が一部しか掛からず半透明なので、そのままだと縁の α が
        blur なしと食い違う。帯は縁から e/2 + 1 px 以内（e は画面での画像の1画素）。
        """
        np = self.np
        k, ox, oy, _dw, _dh = _fit(self.spec, crop)
        _view, (ix0, iy0, ix1, iy1) = self._view_box(crop)
        rx, ry = self.origin
        x, y = ox + (rx - crop[0]) * k, oy + (ry - crop[1]) * k
        s = k / self.f
        sh, sw = self.src.shape[:2]
        fx0, fx1 = _full_span(x, sw, s)
        fy0, fy1 = _full_span(y, sh, s)
        fx0, fx1 = min(max(fx0, ix0), ix1), max(min(fx1, ix1), ix0)
        fy0, fy1 = min(max(fy0, iy0), iy1), max(min(fy1, iy1), iy0)
        if fx1 <= fx0 or fy1 <= fy0:
            fx0 = fx1 = ix0
            fy0 = fy1 = iy0
        strips = [(ix0, iy0, ix1, fy0), (ix0, max(fy0, fy1), ix1, iy1),
                  (ix0, fy0, fx0, fy1), (max(fx0, fx1), fy0, ix1, fy1)]
        for sx0, sy0, sx1, sy1 in strips:
            if sx1 <= sx0 or sy1 <= sy0:
                continue
            _px, _py, img = fk.warp_patch(self.src, x, y, scale=s, pivot=(0.0, 0.0),
                                          box=(sx0, sy0, sx1, sy1))
            part = lay[sy0 - iy0:sy1 - iy0, sx0 - ix0:sx1 - ix0]
            la = part[..., 3]
            ratio = np.where(la > 1e-6, img[..., 3] / np.maximum(la, 1e-6), 0.0)
            part *= ratio[..., None].astype(np.float32)

    def _blurred(self, crop, sigma, level):
        """ぼかしの段 level（1..3。σ × level/3）の層（見えている範囲の画素の大きさ）。

        画像をぼかして見えている範囲で切り、枠を描く（枠はぼけない。_base と同じ線の、
        見えている範囲の画素の中にある部分）。(切り出し, σ, 段) が変わったときだけ描き直す
        （fk.layer_cache）。
        """
        sigma = round(sigma, 6)            # 鍵と同じ値で描く（順に描いても単独で描いても同じ画素）
        key = (tuple(round(v, 6) for v in crop), sigma, level)

        def paint():
            np = self.np
            reach = int(math.ceil(3.0 * sigma))
            px, py, patch = self._blur_source(crop, reach)
            b = fk.blur(patch, sigma * level / _BLUR_LEVELS)
            (ax0, ay0, ax1, ay1), (ix0, iy0, ix1, iy1) = self._view_box(crop)
            lay = b[iy0 - py:iy1 - py, ix0 - px:ix1 - px]
            self._edge_alpha(lay, crop)
            # 見えている範囲の被覆率で切る（1 未満は縁の行・列だけなので、そこだけ掛ける）
            cy = _axis_cov(np, ay0 - iy0, ay1 - iy0, iy1 - iy0)
            cx = _axis_cov(np, ax0 - ix0, ax1 - ix0, ix1 - ix0)
            for i in np.flatnonzero(cy < 1.0):
                lay[i] *= cy[i]
            for j in np.flatnonzero(cx < 1.0):
                lay[:, j] *= cx[j]
            if self.frame_rgba is not None:
                _k, ox, oy, dw, dh = _fit(self.spec, crop)
                hw = self.spec["frame_width"] / 2.0
                fk.rect(lay, (ox - hw - ix0, oy - hw - iy0, ox + dw + hw - ix0,
                              oy + dh + hw - iy0), self.frame_rgba,
                        width=self.spec["frame_width"])
            lay.flags.writeable = False
            return lay
        return self.blurred[level - 1](key, paint)

    def _blur_mix(self, dst, crop, sigma, view_px, wbox):
        """dst の見えている範囲の画素 view_px へ、重み w（穴の中 0、外 1）でぼかしの段を混ぜる。

        w ∈ [(n−1)/3, n/3] は段 n−1 と段 n の間の線形の補間（段 0 は元の絵）。w = 0 の画素は
        変えない（base + 0·(段 − base)）。wbox: (x0, y0, x1, y1, 重み)（キャンバスの px の箱と、
        その中の w）か None。箱の外は w = 1 なので、いちばん強い段をそのまま写す（補間は
        穴のまわりの箱の中だけ）。
        """
        np = self.np
        ix0, iy0, ix1, iy1 = view_px
        part = dst[iy0:iy1, ix0:ix1]
        top = self._blurred(crop, sigma, _BLUR_LEVELS)
        if wbox is None:
            part[...] = top
            return
        bx0, by0, bx1, by1, wgt = wbox
        bx0, by0, bx1, by1 = bx0 - ix0, by0 - iy0, bx1 - ix0, by1 - iy0
        part[:by0] = top[:by0]
        part[by1:] = top[by1:]
        part[by0:by1, :bx0] = top[by0:by1, :bx0]
        part[by0:by1, bx1:] = top[by0:by1, bx1:]
        sub = part[by0:by1, bx0:bx1]
        t = wgt * np.float32(_BLUR_LEVELS)
        for level in range(1, _BLUR_LEVELS + 1):
            f = np.clip(t - np.float32(level - 1), 0.0, 1.0)
            if not f.any():
                break
            lay = self._blurred(crop, sigma, level)[by0:by1, bx0:bx1]
            sub += f[..., None] * (lay - sub)

    def _focus_layer(self, dst, crop, hole, amount, rho, e, feather, blur=0.0):
        """見えている範囲のうち、穴の外をぼかし（blur > 0）、黒で暗くする（amount > 0）。

        ρ = feather = 0（矩形・帯の鋭い縁）は被覆率を「範囲 − 穴∩範囲」で正確に出す（dim の頃と
        同じ画素）。それ以外は画素の中心の重み（_focus_weight）を範囲の被覆率に掛ける。重みが
        1 未満になりうるのは穴を feather（0 なら 1px）+ 1px 広げた箱の中だけなので、そこだけ計算する。
        ぼかしの重み w は範囲の被覆率を掛けない値（_base もぼかしの層も見えている範囲で切ってある）。
        鋭い縁では 1 − 穴の被覆率、それ以外は _focus_weight（箱の外は 1）。
        """
        np = self.np
        (ax0, ay0, ax1, ay1), (ix0, iy0, ix1, iy1) = self._view_box(crop)
        if ix0 >= ix1 or iy0 >= iy1:
            return
        hole = _focus_hole(hole, (ax0, ay0, ax1, ay1), e, feather)
        cx = _axis_cov(np, ax0 - ix0, ax1 - ix0, ix1 - ix0)
        cy = _axis_cov(np, ay0 - iy0, ay1 - iy0, iy1 - iy0)
        a = np.outer(cy, cx)                       # 範囲の被覆率
        if rho > 0 or feather > 0:
            reach = (feather if feather > 0 else 1.0) + 1.0
            bx0 = max(ix0, int(math.floor(hole[0] - reach)))
            by0 = max(iy0, int(math.floor(hole[1] - reach)))
            bx1 = min(ix1, int(math.ceil(hole[2] + reach)))
            by1 = min(iy1, int(math.ceil(hole[3] + reach)))
            wgt = None
            if bx0 < bx1 and by0 < by1:
                X = np.arange(bx0, bx1, dtype=np.float64) + 0.5
                Y = np.arange(by0, by1, dtype=np.float64) + 0.5
                wgt = _focus_weight(np, X, Y, hole, rho, feather)
                a[by0 - iy0:by1 - iy0, bx0 - ix0:bx1 - ix0] *= wgt
            if blur > 0:
                self._blur_mix(dst, crop, blur, (ix0, iy0, ix1, iy1),
                               None if wgt is None else (bx0, by0, bx1, by1, wgt))
            if amount <= 0:
                return
            a *= np.float32(amount)
            part = dst[iy0:iy1, ix0:ix1]
            part *= (np.float32(1.0) - a)[..., None]
            part[..., 3] += a
            return
        if blur > 0:
            # 鋭い縁: w = 1 − 穴の被覆率（1 未満は穴に掛かる画素の箱の中だけ）
            bx0, by0 = max(ix0, int(math.floor(hole[0]))), max(iy0, int(math.floor(hole[1])))
            bx1, by1 = min(ix1, int(math.ceil(hole[2]))), min(iy1, int(math.ceil(hole[3])))
            wbox = None
            if bx0 < bx1 and by0 < by1:
                wbox = (bx0, by0, bx1, by1, np.float32(1.0) - np.outer(
                    _axis_cov(np, hole[1] - by0, hole[3] - by0, by1 - by0),
                    _axis_cov(np, hole[0] - bx0, hole[2] - bx0, bx1 - bx0)))
            self._blur_mix(dst, crop, blur, (ix0, iy0, ix1, iy1), wbox)
        if amount <= 0:
            return
        hx0, hy0 = max(hole[0], ax0), max(hole[1], ay0)
        hx1, hy1 = min(hole[2], ax1), min(hole[3], ay1)
        if hx0 < hx1 and hy0 < hy1:                # 穴∩範囲 ⊂ 範囲なので差は 0 以上
            a -= np.outer(_axis_cov(np, hy0 - iy0, hy1 - iy0, iy1 - iy0),
                          _axis_cov(np, hx0 - ix0, hx1 - ix0, ix1 - ix0))
            np.maximum(a, 0.0, out=a)
        a *= np.float32(amount)                    # 黒の不透明度（事前乗算の over）
        part = dst[iy0:iy1, ix0:ix1]
        part *= (np.float32(1.0) - a)[..., None]
        part[..., 3] += a

    def _marks(self, dst, crop, states):
        """囲みと下線。矩形が見えている範囲に掛からない印は描かず、掛かる印も
        見えている範囲を margin だけ広げた所で切る（寄った先の外の印が余白に浮かない）"""
        np = self.np
        spec = self.spec
        _k, ox, oy, dw, dh = _fit(spec, crop)
        m = spec["margin"]
        # 描いてよい範囲: 見えている範囲を margin だけ広げたもの（キャンバスの内側）
        lim = (max(0.0, ox - m), max(0.0, oy - m), min(float(self.CW), ox + dw + m),
               min(float(self.CH), oy + dh + m))
        todo = []
        for ev, (alpha, prog) in zip(spec["marks"], states):
            if alpha <= 0.0 or prog <= 0.0:
                continue
            x0, y0, x1, y1 = _to_canvas(spec, crop, ev["rect"])
            if x1 <= ox or x0 >= ox + dw or y1 <= oy or y0 >= oy + dh:
                continue
            col = list(ev["color"])
            col[3] = col[3] * alpha
            w = ev["width"]
            if ev["kind"] == "box":
                e = ev["pad"] + w / 2.0
                box = (x0 - e, y0 - e, x1 + e, y1 + e)
                ext = (box[0] - w, box[1] - w, box[2] + w, box[3] + w)
                todo.append((ext, "box", box, col, ev))
            else:
                y = y1 + ev["gap"] + w / 2.0
                xe = x0 + (x1 - x0) * prog
                if xe - x0 < 1e-3:
                    continue
                ext = (x0 - w, y - w, xe + w, y + w)
                todo.append((ext, "line", ((x0, y), (xe, y)), col, ev))
        if not todo:
            return dst
        inside = all(e[0] >= lim[0] and e[1] >= lim[1] and e[2] <= lim[2] and e[3] <= lim[3]
                     for e, *_r in todo)
        layer = dst if inside else fk.canvas(self.CW, self.CH)
        for _ext, kind, geo, col, ev in todo:
            if kind == "box":
                fk.rect(layer, geo, col, width=ev["width"], radius=ev["radius"])
            else:
                fk.polyline(layer, list(geo), col, ev["width"], cap="round")
        if not inside:
            # 印の外接矩形の中だけを切って重ねる（全面を掛け算しない）
            bx0 = max(0, int(math.floor(min(e[0] for e, *_r in todo))) - 1)
            by0 = max(0, int(math.floor(min(e[1] for e, *_r in todo))) - 1)
            bx1 = min(self.CW, int(math.ceil(max(e[2] for e, *_r in todo))) + 1)
            by1 = min(self.CH, int(math.ceil(max(e[3] for e, *_r in todo))) + 1)
            if bx0 < bx1 and by0 < by1:
                sub = layer[by0:by1, bx0:bx1]
                sub *= np.outer(_axis_cov(np, lim[1] - by0, lim[3] - by0, by1 - by0),
                                _axis_cov(np, lim[0] - bx0, lim[2] - bx0, bx1 - bx0))[..., None]
                fk.over(dst, sub, bx0, by0)
        return dst

    def frame(self, t):
        spec = self.spec
        crop = _crop_at(spec, t)
        hole, pad, amount, rho, e, feather, blur = _focus_at(spec, t)
        states = [_mark_state(ev, t) for ev in spec["marks"]]
        labs = []
        for lab in spec.get("labels", ()):
            alpha = _mark_state(lab, t)[0]
            x, y, seen = _label_pos(spec, lab, t)
            labs.append((round(alpha, 6), round(x, 6), round(y, 6)) if alpha > 0 and seen
                        else None)
        sig = (tuple(round(v, 6) for v in crop),
               None if hole is None else tuple(round(v, 6)
                                               for v in hole + (pad, rho, e, feather, blur)),
               round(amount, 6), tuple((round(a, 6), round(p, 6)) for a, p in states),
               tuple(labs))
        if sig == self.last_sig:
            return self.last
        dst = self._base(crop).copy()
        if hole is not None and (amount > 0 or blur > 0):
            hx0, hy0, hx1, hy1 = _to_canvas(spec, crop, hole)
            self._focus_layer(dst, crop, (hx0 - pad, hy0 - pad, hx1 + pad, hy1 + pad), amount,
                              rho, e, feather, blur)
        self._marks(dst, crop, states)
        for img, st in zip(self.label_imgs, labs):
            if st is not None:
                a, x, y = st
                fk.blit(dst, img, x, y, alpha=a)
        out = fk.to_rgba8(dst)
        out.flags.writeable = False
        self.last_sig, self.last = sig, out
        return out


# --- 公開の入口 ---

def annotate(image, *, size=None, crop=None, margin=_MARGIN, frame=None, frame_width=3,
             colors=None, rects=None, hide=None):
    """画像（スクリーンショット）に、時刻つきの囲み・下線・照らし・寄り・札を足す組み立て役を返す。

    image: 画像ファイルのパス（PNG / JPEG。見つからなければ asset() で探す）。
    size: 画像を収める枠 (幅, 高さ) px。None は Project の画面の大きさ。16〜4096。
      キャンバスはその上下左右に margin を足した大きさ（背景は透明）。
    crop: 最初に見せる範囲（元の画像の px の (x0, y0, x1, y1) か rects の名前）。None は画像の全体。
      縦横比を保って枠に収め、枠の中央に置く（拡大もする）。
    margin: 枠の外の透明な余白 px（囲みの枠・下線・frame がはみ出せる幅。0〜400）。
    frame: 画像のまわりの細い枠の色（None は描かない）。
    frame_width: 画像のまわりの枠の太さ px（frame を描くときだけ効く）。
    colors: 色の名前の差し替え（framekit の図の色 fg / accent / muted / line / dim / panel）。
      印の色の既定は accent（赤 #e0241b）。
    rects: 名前つきの矩形 {名前: (x0, y0, x1, y1)}（元の画像の px）。どのメソッドの rect・
      crop・figure.rect にも名前で渡せる（知らない名前は近い名前つきの ValueError）。
      鍵には解いた数値だけが入る（名前で書いても数値で書いても同じ鍵）。
    hide: 隠す矩形（か rects の名前）の並び。矩形の中を、元の画像の px で 14px の升目の平均 →
      σ 14/3 px のぼかし、にする（氏名などを隠す）。時刻は無く、寄っても同じ範囲が隠れる。
      画像の外に出る矩形は ValueError。鍵には並べ替えた数値が入る（書く順に依らない）。

    印と寄りと札（時刻 at は動画の先頭からの秒。矩形は元の画像の px の (x0, y0, x1, y1) か
    rects の名前。dur=0 は at のコマから終わった状態。メソッドは自分を返すので続けて書ける）:
      a.box(rect, at=0, color="accent", width=5, pad=8, radius=6, dur=0.25, until=None)
      a.underline(rect, at=0, color="accent", width=5, gap=6, dur=0.4, until=None)
                                                        rect は矩形の並びも受ける（1行ずつに展開）
      a.focus(rect, at=0, dim=0.6, blur=0, shape="rect", feather=0, pad=8, dur=0.3)
                                                        rect=None で明るさを戻す。shape は
                                                        'rect' / 'ellipse' / 'band'。blur は
                                                        穴の外をぼかす σ px（dim=0 でピント送り）
      a.zoom(rect, at=None, land=None, dur=1.0, easing="ease_in_out_cubic")  land は寄り終える秒
      a.label(rect, text, at=0, side="top", align="start", inside=False, look="plate", size=36,
              gap=8, dur=0.25, until=None, **fmt)       rect=None は見えている範囲
      obj = a.build(duration=None)   → obj.figure.area(t)・obj.figure.rect(r, t)・obj.figure.rects

    鍵（framekit.build）: 画像の内容指紋（パスは入らない）・枠の寸法・余白・切り出し・
    frame（描くときだけ太さも）・印と照らしと寄りの並び・hide（あるときだけ）・札（あるときだけ。
    字の絵の署名 Sprite.sig と置き方）・描画の版 _ANNOTATE_VER。
    """
    fn = "annotate"
    path, img_size = _resolve_image(fn, image)
    if size is None:
        proj = current_project()
        if proj is None:
            raise ValueError(f"{fn}: size を省くときは Project を先に作ってください（size=(幅, 高さ)）")
        size = (int(proj.width), int(proj.height))
    if (not isinstance(size, (tuple, list)) or len(size) != 2
            or any(isinstance(v, bool) or not isinstance(v, int) for v in size)):
        raise ValueError(f"{fn}: size は (幅, 高さ) の整数で指定してください: {size!r}")
    W, H = int(size[0]), int(size[1])
    for name, v in (("幅", W), ("高さ", H)):
        if not _SIZE_MIN <= v <= _SIZE_MAX:
            raise ValueError(f"{fn}: size の{name}は {_SIZE_MIN}〜{_SIZE_MAX} px にしてください: {v}")
    if isinstance(margin, bool) or not isinstance(margin, int) or not 0 <= margin <= 400:
        raise ValueError(f"{fn}: margin は 0〜400 の整数 px で指定してください: {margin!r}")
    named = _rects_arg(fn, rects, img_size)
    if crop is None:
        crop = (0.0, 0.0, float(img_size[0]), float(img_size[1]))
    elif isinstance(crop, str):
        if crop not in named:
            have = ", ".join(repr(k) for k in named) or "（rects= が無い）"
            raise ValueError(
                f"{fn}: crop の名前 {crop!r} は rects にありません（ある名前: {have}）"
                f"{_suggest_hint(crop, list(named))}")
        crop = named[crop]
    else:
        crop = _rect(fn, "crop", crop, img_size)
    pal = fk.palette(fn, colors)
    frame_rgba = None if frame is None else fk.color(fn, frame, pal)
    frame_width = _num(fn, "frame_width", frame_width, 0.5, 64)
    hides = _hide_arg(fn, hide, named, img_size)
    return Annotate(path, img_size, (W, H), margin, crop, frame_rgba, frame_width, pal, named,
                    hides)
