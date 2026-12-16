# -*- coding: utf-8 -*-
"""場面のカメラ（scene の world・zoom）の計算とフィルタ文字列。

場面のメンバーを本レンダのグラフの中で透明な world へ重ね、perspective（eval=frame）の
4隅で見る範囲を切り出して画面へ重ねる（中間ファイルは作らない）。ここは数値だけを扱う:
Project・Object を持たず、時刻はすべて「場面の頭のコマからのコマ数」（整数）で受け取る
（秒を解くのは timeline.py の _resolve_camera_scenes。T28）。

状態は (cx, cy, vw)（見る範囲の中心と幅。world の px）。高さは vw × H / W（画面の縦横比）。
動き（move）は [k0, k1] のコマで、状態 A → B を進行度 e（イージング後）で補間する:
幅は等比（vw = wA·(wB/wA)^e）、中心は幅の変化に比例（c = cA + (cB−cA)·(vw−wA)/(wB−wA)）。
幅が同じ（流し）なら中心は e に線形。最初の画は world 全体（画面の縦横比でそれを含む最小）。

フィルタ（filters()）: pad（見る範囲が world を出るときだけ）→ premultiply → perspective
（sense=source・cubic・eval=frame。止めの恒等は enable で切る）→ crop → scale（world ≠ 画面の
ときだけ）→ unpremultiply。perspective に t は無いので、時刻は入力のコマ番号 in（1 始まり。
enable の間も進む）から「場面の頭からのコマ数 in−1+F」で求める（F は枝の最初のコマ − 場面の
頭のコマ）。添字は連続座標 − 0.5（画素 i の中心が i + 0.5）。

import は expr・state・validate だけ（Project を持たない。SCC の外）。
"""

import math as _math

from scriptvedit.expr import Expr, _UStr, _UValue, _resolve_param
from scriptvedit.state import _NAMED_EASINGS, _suggest_hint
from scriptvedit.validate import _require_number

# world の上限（各辺・画素数）
_WORLD_MAX_SIDE = 8192
_WORLD_MAX_PIXELS = 20_000_000

# 1場面の zoom の上限
_MAX_MOVES = 32

# 見る範囲が world を出るときに足す透明な縁（perspective は範囲の外を縁の画素の複製で
# 埋めるので、透明な 2px を足しておくと外は全部透明になる）
_PAD = 2

# 同じ幅とみなす幅の差（相対）。これより近い幅の動きは流し（中心を e に線形）として書く
_PAN_REL_TOL = 1e-9

# 見る範囲が world の中かを比べる幅（px）
_INSIDE_TOL = 1e-6

# perspective の enable を切る（恒等の止めを perspective に通さない）か。
# テスト（enable の有無で全コマ一致）だけが False にする
_ENABLE_CUT = True


def _fnum(v, nd=3):
    """フィルタに書く数（小数 nd 桁へ丸め、末尾の 0 を落とす。-0 は 0）"""
    r = round(float(v), nd)
    if r == 0:
        return "0"
    if r == int(r) and abs(r) < 1e15:
        return str(int(r))
    return f"{r:.{nd}f}".rstrip("0").rstrip(".")


def _resolve_easing(fn, easing):
    """zoom の easing（None・名前・関数・Expr）を u の Expr にする。None は線形（None を返す）"""
    if easing is None:
        return None
    if isinstance(easing, str):
        if easing not in _NAMED_EASINGS:
            raise ValueError(
                f"{fn}: easing '{easing}' は知らないイージングの名前です"
                f"（使える名前: {', '.join(sorted(_NAMED_EASINGS))}。線形は None）"
                f"{_suggest_hint(easing, _NAMED_EASINGS)}")
        return _resolve_param(_NAMED_EASINGS[easing])
    if isinstance(easing, bool) or isinstance(easing, (int, float)):
        raise TypeError(
            f"{fn}: easing は None・イージングの名前・u を受け取る関数・Expr のどれかです: {easing!r}")
    if isinstance(easing, Expr) or callable(easing):
        return _resolve_param(easing)
    raise TypeError(
        f"{fn}: easing は None・イージングの名前・u を受け取る関数・Expr のどれかです: {easing!r}")


def _require_world(fn, size):
    """scene(size=) の検証。(幅, 高さ) の正の整数（各辺 8192・2000万画素まで）を tuple で返す"""
    if not isinstance(size, (tuple, list)) or len(size) != 2:
        raise TypeError(f"{fn}: size は (幅, 高さ) の組で指定してください: {size!r}")
    w, h = size
    for name, v in (("幅", w), ("高さ", h)):
        if isinstance(v, bool) or not isinstance(v, int):
            raise TypeError(f"{fn}: size の{name}は整数（px）で指定してください: {v!r}")
        if v < 1:
            raise ValueError(f"{fn}: size の{name}は 1 以上にしてください: {v!r}")
        if v > _WORLD_MAX_SIDE:
            raise ValueError(
                f"{fn}: size の{name} {v} は上限 {_WORLD_MAX_SIDE} を超えています")
    if w * h > _WORLD_MAX_PIXELS:
        raise ValueError(
            f"{fn}: size {w}x{h}（{w * h} 画素）は上限 {_WORLD_MAX_PIXELS} 画素を超えています")
    return (w, h)


def _require_rect(fn, name, rect):
    """矩形 (x0, y0, x1, y1)（有限の数・x1 > x0・y1 > y0）を float の tuple で返す"""
    if not isinstance(rect, (tuple, list)) or len(rect) != 4:
        raise TypeError(f"{fn}: {name} は (x0, y0, x1, y1) の4つの数で指定してください: {rect!r}")
    vals = []
    for i, v in enumerate(rect):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise TypeError(f"{fn}: {name} の値は数で指定してください: {rect!r}")
        _require_number(fn, name, v)
        vals.append(float(v))
    x0, y0, x1, y1 = vals
    if x1 <= x0 or y1 <= y0:
        raise ValueError(
            f"{fn}: {name} は (x0, y0, x1, y1) で、x1 > x0・y1 > y0 にしてください: {rect!r}"
            f"（(x, y, 幅, 高さ) ではありません）")
    return (x0, y0, x1, y1)


class _Move:
    """1つの動き（コマ k0 → k1 で状態 a → b）。k0 == k1 はカット"""
    __slots__ = ("k0", "k1", "a", "b", "easing")

    def __init__(self, k0, k1, a, b, easing):
        self.k0 = k0
        self.k1 = k1
        self.a = a
        self.b = b
        self.easing = easing


class Camera:
    """場面のカメラ（world の寸法・画面の寸法・fps と、コマで書いた動きの列）。

    add_move(k0, k1, rect, easing, margin) を時刻の順に呼ぶ（重なりは呼ぶ側が検査する）。
    k は場面の頭のコマからのコマ数。rect は world の矩形 (x0, y0, x1, y1)。
    """

    def __init__(self, world, screen, fps):
        self.world = (int(world[0]), int(world[1]))
        self.screen = (int(screen[0]), int(screen[1]))
        self.fps = fps
        self._moves = []
        self._init = self.view_of((0.0, 0.0, float(self.world[0]), float(self.world[1])))

    # --- 状態 ---------------------------------------------------------------

    def view_of(self, rect, margin=0.0):
        """矩形（と余白）を画面の縦横比で含む最小の範囲の状態 (cx, cy, vw)"""
        x0, y0, x1, y1 = rect
        x0, y0, x1, y1 = x0 - margin, y0 - margin, x1 + margin, y1 + margin
        W, H = self.screen
        vw = max(x1 - x0, (y1 - y0) * W / H)
        return ((x0 + x1) / 2.0, (y0 + y1) / 2.0, vw)

    def _last_state(self):
        return self._moves[-1].b if self._moves else self._init

    def add_move(self, k0, k1, rect, easing=None, margin=0.0):
        """動きを足す（k0 ≤ k1 の整数。前の動きより後ろ）。着地の状態を返す"""
        b = self.view_of(rect, margin)
        self._moves.append(_Move(int(k0), int(k1), self._last_state(), b, easing))
        return b

    def _blend(self, m, e):
        """動き m の進行度 e（0..1）の状態"""
        (ca_x, ca_y, wa), (cb_x, cb_y, wb) = m.a, m.b
        if abs(wb - wa) <= _PAN_REL_TOL * max(wa, wb):
            return (ca_x + (cb_x - ca_x) * e, ca_y + (cb_y - ca_y) * e, wa)
        w = wa * (wb / wa) ** e
        s = (w - wa) / (wb - wa)
        return (ca_x + (cb_x - ca_x) * s, ca_y + (cb_y - ca_y) * s, w)

    def _progress(self, m, k):
        """動き m のコマ k の進行度（イージング後）"""
        if m.k1 <= m.k0:
            return 1.0
        p = min(1.0, max(0.0, (k - m.k0) / float(m.k1 - m.k0)))
        if m.easing is None:
            return p
        dur = (m.k1 - m.k0) / float(self.fps)
        return float(m.easing.eval_at(_UValue(p, dur)))

    def view_at(self, k):
        """場面の頭からのコマ k の状態 (cx, cy, vw)"""
        state = self._init
        for m in self._moves:
            if k < m.k0:
                break
            state = self._blend(m, self._progress(m, k))
        return state

    # --- 写す ---------------------------------------------------------------

    def point_to_screen(self, x, y, k):
        """world の点 (x, y) がコマ k に映る画面の点（連続座標）"""
        cx, cy, vw = self.view_at(k)
        W, H = self.screen
        vh = vw * H / W
        return ((x - (cx - vw / 2.0)) * W / vw, (y - (cy - vh / 2.0)) * H / vh)

    def rect_to_screen(self, rect, k):
        """world の矩形がコマ k に映る画面の矩形（傾きの無い M1 では写した矩形そのもの）"""
        x0, y0 = self.point_to_screen(rect[0], rect[1], k)
        x1, y1 = self.point_to_screen(rect[2], rect[3], k)
        return (x0, y0, x1, y1)

    def moves(self):
        """動きの区間 [[k0, k1], …]（場面の頭からのコマ。カットは k0 == k1）"""
        return [[m.k0, m.k1] for m in self._moves]

    def _states(self):
        return [self._init] + [m.b for m in self._moves]

    def min_zoom(self):
        """倍率（world 1px が画面の何 px か）の最小"""
        return min(self.screen[0] / s[2] for s in self._states())

    def max_zoom(self):
        """倍率の最大"""
        return max(self.screen[0] / s[2] for s in self._states())

    def zoom_at(self, k):
        """コマ k の倍率（world 1px が画面の何 px か。傾きの入る段では手前の隅の倍率にする）"""
        return self.screen[0] / self.view_at(k)[2]

    def max_zoom_between(self, ka, kb=None):
        """コマ ka〜kb（両端を含む。kb=None は終わりなし）の倍率の最大。

        動く間の幅は進行度の単調な関数（等比・流しは一定）で、イージングの値が [0, 1] を出ない限り
        倍率は動きの両端の間にある。区間の端と、区間に入る動きの端（とその前後の止め）だけを見る。
        はみ出すイージング（ease_out_back など）の行き過ぎは数えない。
        """
        ks = {ka} if kb is None else {ka, kb}
        for m in self._moves:
            for k in (m.k0, m.k1):
                if k >= ka and (kb is None or k <= kb):
                    ks.add(k)
        return max(self.zoom_at(k) for k in ks)

    # --- フィルタ -------------------------------------------------------------

    def _inside(self, state):
        cx, cy, vw = state
        W, H = self.screen
        vh = vw * H / W
        Ww, Hw = self.world
        return (cx - vw / 2.0 >= -_INSIDE_TOL and cy - vh / 2.0 >= -_INSIDE_TOL
                and cx + vw / 2.0 <= Ww + _INSIDE_TOL and cy + vh / 2.0 <= Hw + _INSIDE_TOL)

    def _needs_pad(self):
        # 動く間の範囲は、両端の範囲の辺の間を動く（幅と中心が同じ進行度の関数）ので、
        # 止めの状態がどれも world の中なら動く間も中
        return not all(self._inside(s) for s in self._states())

    def _coefs(self, pad):
        """8つの隅の (軸, a, b): 値 = c軸 + vw·a + b（y は vw·H/W を掛ける分を a に含める）"""
        Ww, Hw = self.world
        W, H = self.screen
        rho = H / float(W)
        wp, hp = Ww + 2 * pad, Hw + 2 * pad
        b = -0.5 + pad
        ax = [(i + 0.5 - pad) / Ww - 0.5 for i in (0, wp)]
        ay = [((j + 0.5 - pad) / Hw - 0.5) * rho for j in (0, hp)]
        # x0,y0 → (0,0)、x1,y1 → (w,0)、x2,y2 → (0,h)、x3,y3 → (w,h)
        return [("x", ax[0], b), ("y", ay[0], b), ("x", ax[1], b), ("y", ay[0], b),
                ("x", ax[0], b), ("y", ay[1], b), ("x", ax[1], b), ("y", ay[1], b)]

    @staticmethod
    def _corner(state, axis, a, b):
        cx, cy, vw = state
        return (cx if axis == "x" else cy) + vw * a + b

    def _static_values(self, state, pad):
        return [_fnum(self._corner(state, ax, a, b)) for ax, a, b in self._coefs(pad)]

    def _identity_values(self, pad):
        Ww, Hw = self.world
        wp, hp = Ww + 2 * pad, Hw + 2 * pad
        return [_fnum(v) for v in (0, 0, wp, 0, 0, hp, wp, hp)]

    def _move_expr(self, m, kexpr, axis, a, b):
        """動き m の間の隅の式（進行度は st(0) に置き、イージングは ld(0) で読む）"""
        if m.k1 <= m.k0:
            return _fnum(self._corner(m.b, axis, a, b))
        dk = m.k1 - m.k0
        p = f"clip(({kexpr}-{m.k0})/{dk},0,1)"
        if m.easing is None:
            ev, head = p, None
        else:
            dur = dk / float(self.fps)
            ev = m.easing.to_ffmpeg(_UStr("ld(0)", dur))
            head = f"st(0,{p})"
        (ca_x, ca_y, wa), (cb_x, cb_y, wb) = m.a, m.b
        ca, cb = (ca_x, cb_x) if axis == "x" else (ca_y, cb_y)
        if abs(wb - wa) <= _PAN_REL_TOL * max(wa, wb):
            c0 = ca + wa * a + b
            d = cb - ca
            body = f"{_fnum(c0, 6)}+{_fnum(d, 6)}*({ev})" if d else _fnum(c0, 6)
        else:
            s = (cb - ca) / (wb - wa)
            c0 = ca - s * wa + b
            d = wa * (s + a)
            r = wb / wa
            body = f"{_fnum(c0, 6)}+{_fnum(d, 6)}*pow({r!r},{ev})"
        if head is None or ev == p:
            return body
        # 進行度を先に評価させる（CLAUDE.md §4.13 の「if の条件に置く」形。進行度は 0 以上）
        return f"if(gte({head},0),{body},0)"

    def _corner_expr(self, kexpr, axis, a, b):
        expr = _fnum(self._corner(self._init, axis, a, b))
        for m in self._moves:
            expr = f"if(gte({kexpr},{m.k0}),{self._move_expr(m, kexpr, axis, a, b)},{expr})"
        return expr

    def _identity_runs(self, pad):
        """恒等（world 全体を正面から・縦横比が同じ）の止めのコマの区間 [a, b)（b は None で終わりなし）"""
        ident = self._identity_values(pad)
        runs = []
        bounds = [(-_math.inf, self._init)] + [(m.k0 if m.k1 <= m.k0 else m.k1, m.b)
                                               for m in self._moves]
        starts = [m.k0 for m in self._moves] + [None]
        for (a, state), nxt in zip(bounds, starts):
            if self._static_values(state, pad) != ident:
                continue
            if nxt is not None and a >= nxt:
                continue
            runs.append((a, nxt))
        return runs

    def is_identity(self):
        """どのコマも world 全体を正面から映し、world が画面と同じ寸法か（カメラの絵が要らない）"""
        return self.world == self.screen and not self._perspective_needed(0)

    def _perspective_needed(self, pad):
        ident = self._identity_values(pad)
        return any(self._static_values(s, pad) != ident for s in self._states())

    def filters(self, F):
        """メンバーを重ねた world（gbrap・まっすぐなα）を画面の絵にするフィルタの列。

        F: 枝の最初のコマ − 場面の頭のコマ（perspective の in は枝の頭で 1）。
        """
        Ww, Hw = self.world
        W, H = self.screen
        pad = _PAD if self._needs_pad() else 0
        persp = self._perspective_needed(pad)
        scale = (Ww, Hw) != (W, H)
        out = []
        if pad:
            out.append(f"pad={Ww + 2 * pad}:{Hw + 2 * pad}:{pad}:{pad}:color=black@0")
        if persp or scale:
            out.append("premultiply=inplace=1")
        if persp:
            kexpr = "in" if F == 1 else f"(in{F - 1:+d})"
            names = ("x0", "y0", "x1", "y1", "x2", "y2", "x3", "y3")
            opts = [f"{n}='{self._corner_expr(kexpr, ax, a, b)}'"
                    for n, (ax, a, b) in zip(names, self._coefs(pad))]
            p = f"perspective={':'.join(opts)}:sense=source:interpolation=cubic:eval=frame"
            runs = self._identity_runs(pad) if _ENABLE_CUT else []
            if runs:
                p += f":enable='{self._enable_expr(runs, F)}'"
            out.append(p)
        if pad:
            out.append(f"crop={Ww}:{Hw}:{pad}:{pad}")
        if scale:
            out.append(f"scale={W}:{H}")
        if persp or scale:
            out.append("unpremultiply=inplace=1")
        return out

    @staticmethod
    def _enable_expr(runs, F):
        """恒等の区間 runs（場面の頭からのコマ）の外で真になる式（n は枝の頭で 0）"""
        conds = []
        prev = -_math.inf
        for a, b in runs:
            if a > prev:
                conds.append((prev, a))
            prev = _math.inf if b is None else b
        if prev != _math.inf:
            conds.append((prev, _math.inf))
        terms = []
        for a, b in conds:
            lo = None if a == -_math.inf else a - F
            hi = None if b == _math.inf else b - 1 - F
            if lo is None and hi is None:
                terms.append("1")
            elif lo is None:
                terms.append(f"lte(n,{hi})")
            elif hi is None:
                terms.append(f"gte(n,{lo})")
            else:
                terms.append(f"between(n,{lo},{hi})")
        return "+".join(terms) if terms else "0"
