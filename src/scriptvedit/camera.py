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

傾き（tilt。scene M6）: 状態に yaw・pitch（度）を足して (cx, cy, vw, yaw, pitch) で持つ。向きは
CSS の rotateY / rotateX と同じ（yaw > 0 で右の辺、pitch > 0 で上の辺が奥へ）。軸は見る範囲の中心
（的の中心）を通り、中心は画面の中心に映る。vw は中心の奥行きで画面の幅に映る world の幅。
画角は横 30° で固定（焦点距離 _FOCAL = 1/(2·tan 15°)。画面の幅を 1 とした単位）。
e1 = (cy, 0, sy)・e2 = (sy·sp, cp, −cy·sp)・n = (−sy·cp, sp, cy·cp)（cy・sy・cp・sp は yaw・pitch の
cos・sin）で、world の点 (X, Y) は P = ((X−cx)·e1 + (Y−cy)·e2)/vw + (0, 0, F) に置かれ、画面の
(W/2 + W·F·P_x/P_z, H/2 + W·F·P_y/P_z) に映る。画面の点から world へは光線と面の交点
（奥行きの倍率 t = F·n_z/(n·(σu, σv, F))）。傾きの無い状態は M1 と同じ計算（同じ浮動小数）を通す。
動く間の yaw・pitch は進行度に線形。上限は |yaw|・|pitch| ≤ 45° と、画面の4隅の奥行きが中心の
3 倍以下（_require_tilt と Camera.check_depth）。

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

# 傾き（scene M6）: 画角は横 30° で固定（焦点距離は画面の幅を 1 とした単位）。角度の上限と、
# 画面の4隅の奥行きが中心の何倍までか
_FOCAL = 1.0 / (2.0 * _math.tan(_math.radians(15.0)))
_TILT_MAX = 45.0
_DEPTH_MAX = 3.0

# 傾きが動く間の奥行きの検査で進行度を刻む数（角度は進行度に線形）
_DEPTH_STEPS = 64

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


def _require_tilt(fn, tilt):
    """zoom(tilt=) の検証。None（前の値のまま）か (yaw, pitch)（度。|値| ≤ 45）を float の tuple で返す"""
    if tilt is None:
        return None
    if not isinstance(tilt, (tuple, list)) or len(tilt) != 2 or any(
            isinstance(v, bool) or not isinstance(v, (int, float)) for v in tilt):
        raise TypeError(
            f"{fn}: tilt は (yaw, pitch) の2つの数（度）か None で指定してください: {tilt!r}")
    for name, v in zip(("yaw", "pitch"), tilt):
        _require_number(fn, f"tilt の {name}", v)
        if abs(v) > _TILT_MAX:
            raise ValueError(
                f"{fn}: tilt の {name} {v!r} 度は上限 ±{_TILT_MAX:g} 度を超えています"
                f"（実用は 30 度まで）")
    return (float(tilt[0]), float(tilt[1]))


def _basis(yaw, pitch):
    """傾き（度）の面の向き: (e1, e2, n)（world の x・y の向きと面の法線。カメラは +z を見る）"""
    y, p = _math.radians(yaw), _math.radians(pitch)
    cy, sy, cp, sp = _math.cos(y), _math.sin(y), _math.cos(p), _math.sin(p)
    return (cy, 0.0, sy), (sy * sp, cp, -cy * sp), (-sy * cp, sp, cy * cp)


def _depth(yaw, pitch, su, sv):
    """画面の点 (σu, σv)（中心が 0。画面の幅を 1 とした単位）の奥行きの倍率 t（中心は 1）。

    面がその点の光線の後ろ（交わらない）なら inf。
    """
    _, _, n = _basis(yaw, pitch)
    den = n[0] * su + n[1] * sv + n[2] * _FOCAL
    if den <= 0:
        return _math.inf
    return _FOCAL * n[2] / den


def _plane_coef(yaw, pitch, su, sv):
    """画面の点 (σu, σv) に映る world の点の、中心からの差 ÷ vw（(A_x, A_y)）。

    X = cx + vw·A_x、Y = cy + vw·A_y。傾きが無ければ (σu, σv) そのもの（M1 と同じ数）。
    """
    if yaw == 0 and pitch == 0:
        return su, sv
    e1, e2, n = _basis(yaw, pitch)
    t = _FOCAL * n[2] / (n[0] * su + n[1] * sv + n[2] * _FOCAL)
    q = (t * su, t * sv, (t - 1.0) * _FOCAL)
    return (q[0] * e1[0] + q[1] * e1[1] + q[2] * e1[2],
            q[0] * e2[0] + q[1] * e2[1] + q[2] * e2[2])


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

    add_move(k0, k1, rect, easing, margin, tilt) を時刻の順に呼ぶ（重なりは呼ぶ側が検査する）。
    k は場面の頭のコマからのコマ数。rect は world の矩形 (x0, y0, x1, y1)。tilt は (yaw, pitch)
    （度。None は前の動きの値のまま。最初は (0, 0)）。
    """

    def __init__(self, world, screen, fps):
        self.world = (int(world[0]), int(world[1]))
        self.screen = (int(screen[0]), int(screen[1]))
        self.fps = fps
        self._moves = []
        self._init = self._state_of(
            (0.0, 0.0, float(self.world[0]), float(self.world[1])), 0.0, 0.0, 0.0)

    # --- 状態 ---------------------------------------------------------------

    def _state_of(self, rect, margin, yaw, pitch):
        """矩形（と余白）を傾き (yaw, pitch) で映す状態 (cx, cy, vw, yaw, pitch)。

        中心は矩形の中心。vw は「矩形の4隅を写した点が全部画面に入る最小」（傾きが無ければ
        画面の縦横比で矩形を含む最小）。
        """
        x0, y0, x1, y1 = rect
        x0, y0, x1, y1 = x0 - margin, y0 - margin, x1 + margin, y1 + margin
        W, H = self.screen
        if yaw == 0 and pitch == 0:
            vw = max(x1 - x0, (y1 - y0) * W / H)
        else:
            # 隅の中心からの差 p = a·e1 + b·e2 が画面に入る: w ≥ 2|p_x| − p_z/F、w ≥ 2·(W/H)·|p_y| − p_z/F
            e1, e2, _ = _basis(yaw, pitch)
            hw, hh = (x1 - x0) / 2.0, (y1 - y0) / 2.0
            vw = 0.0
            for a in (-hw, hw):
                for b in (-hh, hh):
                    px = a * e1[0] + b * e2[0]
                    py = a * e1[1] + b * e2[1]
                    pz = a * e1[2] + b * e2[2]
                    vw = max(vw, 2.0 * abs(px) - pz / _FOCAL,
                             2.0 * W / H * abs(py) - pz / _FOCAL)
        return ((x0 + x1) / 2.0, (y0 + y1) / 2.0, vw, float(yaw), float(pitch))

    def view_of(self, rect, margin=0.0, tilt=(0.0, 0.0)):
        """矩形（と余白）を映す範囲 (cx, cy, vw)（傾き tilt で。既定は正面）"""
        return self._state_of(rect, margin, tilt[0], tilt[1])[:3]

    def _last_state(self):
        return self._moves[-1].b if self._moves else self._init

    def add_move(self, k0, k1, rect, easing=None, margin=0.0, tilt=None):
        """動きを足す（k0 ≤ k1 の整数。前の動きより後ろ）。着地の範囲 (cx, cy, vw) を返す。

        tilt: 着地の傾き (yaw, pitch)（度）。None は前の動きの着地の傾きのまま。
        """
        last = self._last_state()
        yaw, pitch = (last[3], last[4]) if tilt is None else tilt
        b = self._state_of(rect, margin, yaw, pitch)
        self._moves.append(_Move(int(k0), int(k1), last, b, easing))
        return b[:3]

    def _blend(self, m, e):
        """動き m の進行度 e（0..1）の状態（傾きは e に線形）"""
        (ca_x, ca_y, wa, ya, pa), (cb_x, cb_y, wb, yb, pb) = m.a, m.b
        yaw = ya + (yb - ya) * e
        pitch = pa + (pb - pa) * e
        if abs(wb - wa) <= _PAN_REL_TOL * max(wa, wb):
            return (ca_x + (cb_x - ca_x) * e, ca_y + (cb_y - ca_y) * e, wa, yaw, pitch)
        w = wa * (wb / wa) ** e
        s = (w - wa) / (wb - wa)
        return (ca_x + (cb_x - ca_x) * s, ca_y + (cb_y - ca_y) * s, w, yaw, pitch)

    def _progress(self, m, k):
        """動き m のコマ k の進行度（イージング後）"""
        if m.k1 <= m.k0:
            return 1.0
        p = min(1.0, max(0.0, (k - m.k0) / float(m.k1 - m.k0)))
        if m.easing is None:
            return p
        dur = (m.k1 - m.k0) / float(self.fps)
        return float(m.easing.eval_at(_UValue(p, dur)))

    def _state_at(self, k):
        state = self._init
        for m in self._moves:
            if k < m.k0:
                break
            state = self._blend(m, self._progress(m, k))
        return state

    def view_at(self, k):
        """場面の頭からのコマ k の範囲 (cx, cy, vw)（vw は中心の奥行きで画面の幅に映る world の幅）"""
        return self._state_at(k)[:3]

    def tilt_at(self, k):
        """場面の頭からのコマ k の傾き (yaw, pitch)（度）"""
        return self._state_at(k)[3:]

    # --- 写す ---------------------------------------------------------------

    def point_to_screen(self, x, y, k):
        """world の点 (x, y) がコマ k に映る画面の点（連続座標。傾いていれば射影変換）"""
        cx, cy, vw, yaw, pitch = self._state_at(k)
        W, H = self.screen
        if yaw == 0 and pitch == 0:
            vh = vw * H / W
            return ((x - (cx - vw / 2.0)) * W / vw, (y - (cy - vh / 2.0)) * H / vh)
        e1, e2, _ = _basis(yaw, pitch)
        a, b = (x - cx) / vw, (y - cy) / vw
        px = a * e1[0] + b * e2[0]
        py = a * e1[1] + b * e2[1]
        pz = a * e1[2] + b * e2[2] + _FOCAL
        if pz <= 0:
            raise ValueError(
                f"world の点 ({x:g}, {y:g}) はコマ {k} のカメラ（傾き ({yaw:g}, {pitch:g})）の"
                f"後ろにあり、画面へ写せません")
        return (W / 2.0 + W * _FOCAL * px / pz, H / 2.0 + W * _FOCAL * py / pz)

    def rect_to_screen(self, rect, k):
        """world の矩形がコマ k に映る画面の矩形（傾いていれば4隅を写した点の外接矩形）"""
        yaw, pitch = self.tilt_at(k)
        if yaw == 0 and pitch == 0:
            x0, y0 = self.point_to_screen(rect[0], rect[1], k)
            x1, y1 = self.point_to_screen(rect[2], rect[3], k)
            return (x0, y0, x1, y1)
        pts = [self.point_to_screen(x, y, k) for x in (rect[0], rect[2]) for y in (rect[1], rect[3])]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))

    def moves(self):
        """動きの区間 [[k0, k1], …]（場面の頭からのコマ。カットは k0 == k1）"""
        return [[m.k0, m.k1] for m in self._moves]

    def _states(self):
        return [self._init] + [m.b for m in self._moves]

    def _screen_corners(self):
        """画面の4隅の (σu, σv)（中心が 0。画面の幅を 1 とした単位）"""
        W, H = self.screen
        r = 0.5 * H / W
        return [(-0.5, -r), (0.5, -r), (-0.5, r), (0.5, r)]

    def _zoom_of(self, state):
        """状態の倍率（world 1px が画面の何 px か）。傾いていれば画面の4隅のうち最も大きい所
        （手前の隅）の倍率（world → 画面の写像のヤコビアンの大きい方の特異値）"""
        cx, cy, vw, yaw, pitch = state
        W = self.screen[0]
        if yaw == 0 and pitch == 0:
            return W / vw
        e1, e2, _ = _basis(yaw, pitch)
        best = 0.0
        for su, sv in self._screen_corners():
            a, b = _plane_coef(yaw, pitch, su, sv)
            px = a * e1[0] + b * e2[0]
            py = a * e1[1] + b * e2[1]
            pz = a * e1[2] + b * e2[2] + _FOCAL
            g = W * _FOCAL / (vw * pz * pz)
            j11 = g * (e1[0] * pz - px * e1[2])
            j21 = g * (e1[1] * pz - py * e1[2])
            j12 = g * (e2[0] * pz - px * e2[2])
            j22 = g * (e2[1] * pz - py * e2[2])
            tr = j11 * j11 + j12 * j12 + j21 * j21 + j22 * j22
            det = j11 * j22 - j12 * j21
            lam = (tr + _math.sqrt(max(tr * tr - 4.0 * det * det, 0.0))) / 2.0
            best = max(best, _math.sqrt(lam))
        return best

    def min_zoom(self):
        """倍率（world 1px が画面の何 px か）の最小"""
        return min(self._zoom_of(s) for s in self._states())

    def max_zoom(self):
        """倍率の最大"""
        return max(self._zoom_of(s) for s in self._states())

    def zoom_at(self, k):
        """コマ k の倍率（world 1px が画面の何 px か。傾いていれば手前の隅の倍率）"""
        return self._zoom_of(self._state_at(k))

    def max_zoom_between(self, ka, kb=None):
        """コマ ka〜kb（両端を含む。kb=None は終わりなし）の倍率の最大。

        動く間の幅は進行度の単調な関数（等比・流しは一定）で、イージングの値が [0, 1] を出ない限り
        倍率は動きの両端の間にある。区間の端と、区間に入る動きの端（とその前後の止め）だけを見る。
        傾きが変わる動きは手前の隅の倍率が両端の間に収まるとは限らないので、区間に入るコマを全部見る。
        はみ出すイージング（ease_out_back など）の行き過ぎは数えない。
        """
        ks = {ka} if kb is None else {ka, kb}
        for m in self._moves:
            for k in (m.k0, m.k1):
                if k >= ka and (kb is None or k <= kb):
                    ks.add(k)
            if m.a[3:] != m.b[3:]:
                lo = max(m.k0, ka)
                hi = m.k1 if kb is None else min(m.k1, kb)
                ks.update(range(lo, hi + 1))
        return max(self.zoom_at(k) for k in ks)

    def _depth_max(self, yaw, pitch):
        """傾き (yaw, pitch) で画面の4隅の奥行きが中心の何倍か（最大。面が届かなければ inf）"""
        return max(_depth(yaw, pitch, su, sv) for su, sv in self._screen_corners())

    def check_depth(self, fn):
        """どの止め・動く間も画面の4隅の奥行きが中心の 3 倍以下か（超えれば ValueError）。

        動く間の傾きは進行度に線形なので、傾きが変わる動きは進行度を _DEPTH_STEPS に刻んで見る。
        """
        for m in self._moves:
            (ya, pa), (yb, pb) = m.a[3:], m.b[3:]
            steps = [1.0] if (ya, pa) == (yb, pb) else [
                i / float(_DEPTH_STEPS) for i in range(_DEPTH_STEPS + 1)]
            for e in steps:
                yaw, pitch = ya + (yb - ya) * e, pa + (pb - pa) * e
                if yaw == 0 and pitch == 0:
                    continue
                d = self._depth_max(yaw, pitch)
                if d > _DEPTH_MAX + 1e-9:
                    what = ("面が画面の隅まで届きません" if d == _math.inf
                            else f"画面の隅の奥行きが中心の {d:.2f} 倍になります")
                    raise ValueError(
                        f"{fn}: 傾き (yaw, pitch) = ({yaw:g}, {pitch:g}) 度で{what}"
                        f"（上限は {_DEPTH_MAX:g} 倍。画面が縦長だと浅い角度でも超えます）。"
                        f"傾きを浅くしてください")

    # --- フィルタ -------------------------------------------------------------

    def _inside(self, state):
        cx, cy, vw = state[:3]
        W, H = self.screen
        vh = vw * H / W
        Ww, Hw = self.world
        return (cx - vw / 2.0 >= -_INSIDE_TOL and cy - vh / 2.0 >= -_INSIDE_TOL
                and cx + vw / 2.0 <= Ww + _INSIDE_TOL and cy + vh / 2.0 <= Hw + _INSIDE_TOL)

    def _tilted(self):
        return any(s[3] or s[4] for s in self._states())

    def _needs_pad(self):
        # 傾けば見る範囲は台形になり world を出うるので必ず足す。傾きが無ければ、動く間の範囲は
        # 両端の範囲の辺の間を動く（幅と中心が同じ進行度の関数）ので、止めの状態がどれも world の
        # 中なら動く間も中
        if self._tilted():
            return True
        return not all(self._inside(s) for s in self._states())

    def _coefs(self, pad):
        """8つの隅の (軸, σu, σv, b): 出力の隅の添字 + 0.5 − pad を画面の (σu, σv)（中心が 0。
        画面の幅を 1 とした単位）にした値と、添字へ戻す足し算 b。値 = c軸 + vw·A軸(σu, σv) + b"""
        Ww, Hw = self.world
        W, H = self.screen
        rho = H / float(W)
        wp, hp = Ww + 2 * pad, Hw + 2 * pad
        b = -0.5 + pad
        ax = [(i + 0.5 - pad) / Ww - 0.5 for i in (0, wp)]
        ay = [((j + 0.5 - pad) / Hw - 0.5) * rho for j in (0, hp)]
        # x0,y0 → (0,0)、x1,y1 → (w,0)、x2,y2 → (0,h)、x3,y3 → (w,h)
        return [("x", ax[0], ay[0], b), ("y", ax[0], ay[0], b),
                ("x", ax[1], ay[0], b), ("y", ax[1], ay[0], b),
                ("x", ax[0], ay[1], b), ("y", ax[0], ay[1], b),
                ("x", ax[1], ay[1], b), ("y", ax[1], ay[1], b)]

    @staticmethod
    def _corner(state, axis, su, sv, b):
        cx, cy, vw, yaw, pitch = state
        ax, ay = _plane_coef(yaw, pitch, su, sv)
        return (cx if axis == "x" else cy) + vw * (ax if axis == "x" else ay) + b

    def _static_values(self, state, pad):
        return [_fnum(self._corner(state, *c)) for c in self._coefs(pad)]

    def _identity_values(self, pad):
        Ww, Hw = self.world
        wp, hp = Ww + 2 * pad, Hw + 2 * pad
        return [_fnum(v) for v in (0, 0, wp, 0, 0, hp, wp, hp)]

    def _move_expr(self, m, kexpr, axis, su, sv, b):
        """動き m の間の隅の式（進行度は st(0) に置き、イージングは ld(0) で読む）"""
        if m.k1 <= m.k0:
            return _fnum(self._corner(m.b, axis, su, sv, b))
        if m.a[3:] != m.b[3:]:
            return self._tilt_move_expr(m, kexpr, axis, su, sv, b)
        dk = m.k1 - m.k0
        p = f"clip(({kexpr}-{m.k0})/{dk},0,1)"
        if m.easing is None:
            ev, head = p, None
        else:
            dur = dk / float(self.fps)
            ev = m.easing.to_ffmpeg(_UStr("ld(0)", dur))
            head = f"st(0,{p})"
        (ca_x, ca_y, wa, ya, pa), (cb_x, cb_y, wb, _, _) = m.a, m.b
        ca, cb = (ca_x, cb_x) if axis == "x" else (ca_y, cb_y)
        # 傾きが動かない間は隅が幅の1次式（傾きが無ければ A = σu / σv で M1 と同じ数）
        cx_, cy_ = _plane_coef(ya, pa, su, sv)
        a = cx_ if axis == "x" else cy_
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

    def _tilt_move_expr(self, m, kexpr, axis, su, sv, b):
        """傾きが変わる動きの隅の式。st / ld で 進行度 → 幅・角度 → 奥行きの倍率 t → 隅 の順に置く
        （先に評価させる値は if の条件に置く入れ子。CLAUDE.md §4.13）。

        ld(0) 進行度・ld(1) イージング後・ld(2) 幅・ld(3) yaw・ld(4) pitch（ラジアン）・ld(5) t。
        """
        dk = m.k1 - m.k0
        p = f"clip(({kexpr}-{m.k0})/{dk},0,1)"
        if m.easing is None:
            ev = "ld(0)"
        else:
            ev = m.easing.to_ffmpeg(_UStr("ld(0)", dk / float(self.fps)))
        (ca_x, ca_y, wa, ya, pa), (cb_x, cb_y, wb, yb, pb) = m.a, m.b
        ca, cb = (ca_x, cb_x) if axis == "x" else (ca_y, cb_y)
        if abs(wb - wa) <= _PAN_REL_TOL * max(wa, wb):
            wexpr = _fnum(wa, 6)
            cexpr = f"{_fnum(ca + b, 6)}+{_fnum(cb - ca, 6)}*ld(1)"
        else:
            s = (cb - ca) / (wb - wa)
            wexpr = f"{_fnum(wa, 6)}*pow({wb / wa!r},ld(1))"
            cexpr = f"{_fnum(ca - s * wa + b, 6)}+{_fnum(s, 9)}*ld(2)"
        yr, pr = _math.radians(ya), _math.radians(pa)
        yexpr = f"{_fnum(yr, 6)}+{_fnum(_math.radians(yb) - yr, 6)}*ld(1)"
        pexpr = f"{_fnum(pr, 6)}+{_fnum(_math.radians(pb) - pr, 6)}*ld(1)"
        f_, u_, v_ = _fnum(_FOCAL, 9), _fnum(su, 9), _fnum(sv, 9)
        cc = "cos(ld(3))*cos(ld(4))"
        texpr = (f"{f_}*{cc}/({_fnum(-su, 9)}*sin(ld(3))*cos(ld(4))"
                 f"+{v_}*sin(ld(4))+{f_}*{cc})")
        if axis == "x":
            coef = f"ld(5)*{u_}*cos(ld(3))+(ld(5)-1)*{f_}*sin(ld(3))"
        else:
            coef = (f"ld(5)*{u_}*sin(ld(3))*sin(ld(4))+ld(5)*{v_}*cos(ld(4))"
                    f"-(ld(5)-1)*{f_}*cos(ld(3))*sin(ld(4))")
        body = f"{cexpr}+ld(2)*({coef})"
        return (f"if(gte(st(0,{p}),0),if(isnan(st(1,{ev})),0,"
                f"if(isnan(st(2,{wexpr})+st(3,{yexpr})+st(4,{pexpr})),0,"
                f"if(isnan(st(5,{texpr})),0,{body}))),0)")

    def _corner_expr(self, kexpr, axis, su, sv, b, window=None):
        """隅の式。window=(ka, kb)（場面の頭からのコマ。枝が映すコマの範囲）を渡すと、その範囲で
        選ばれない枝を省く（範囲のコマの値は省かない式と同じ浮動小数の計算）: ka 以前に始まった
        動きは最後の1つだけ（ka 以降のコマはいつもその動きか後の動きを選ぶ）、kb より後に始まる
        動きは無し。段階的な書き出しの区間の鍵が、区間に映らない動きの書き方で変わらないように
        （scene M4）"""
        moves = self._moves
        expr = _fnum(self._corner(self._init, axis, su, sv, b))
        if window is not None:
            ka, kb = window
            moves = [m for m in moves if m.k0 <= kb]
            started = [i for i, m in enumerate(moves) if m.k0 <= ka]
            if started:
                i = started[-1]
                expr = self._move_expr(moves[i], kexpr, axis, su, sv, b)
                moves = moves[i + 1:]
        for m in moves:
            expr = f"if(gte({kexpr},{m.k0}),{self._move_expr(m, kexpr, axis, su, sv, b)},{expr})"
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

    def filters(self, F, window=None):
        """メンバーを重ねた world（gbrap・まっすぐなα）を画面の絵にするフィルタの列。

        F: 枝の最初のコマ − 場面の頭のコマ（perspective の in は枝の頭で 1）。
        window: 枝が映すコマの範囲 (ka, kb)（場面の頭からのコマ）。渡すと隅の式と enable を
          その範囲で選ばれる部分だけにする（範囲のコマの絵は同じ。段階的な書き出しの区間だけが
          使う。pad・perspective の有無はカメラ全体で決める）。None は全部（今までと同じ文字列）。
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
            opts = [f"{n}='{self._corner_expr(kexpr, *c, window=window)}'"
                    for n, c in zip(names, self._coefs(pad))]
            p = f"perspective={':'.join(opts)}:sense=source:interpolation=cubic:eval=frame"
            runs = self._identity_runs(pad) if _ENABLE_CUT else []
            if window is not None:
                # 恒等の区間を範囲 [ka, kb] へ切る（範囲の外の n の真偽は使われない）
                ka, kb = window
                clipped = []
                for a, b2 in runs:
                    lo = max(a, ka)
                    hi = kb + 1 if b2 is None else min(b2, kb + 1)
                    if lo < hi:
                        clipped.append((lo, hi))
                runs = clipped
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
