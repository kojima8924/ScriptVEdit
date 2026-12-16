# -*- coding: utf-8 -*-
"""地図（平面）: geomap()

範囲を切った地域の地図に、地域の塗り（region）・経路（route）・札（label）・凡例（legend）・
視点の寄り（zoom）を図の頭からの秒で出し入れし、build() で1本の動画にする（framekit.build。
frames() と同じ qtrle・alpha つきの .mov。time() で尺より長く出すと最後のコマが残る）。

    m = geomap(view=(30, 128, 46, 146))                     # (南, 西, 北, 東) か ((緯度, 経度), 幅km)
    m.shapes(asset("geo/admin1.geojson"), key="iso_3166_2")  # 県の形（fetch naturalearth で取る）
    m.region("JP-28", at=1.0, color="accent", legend="領地")
    m.route([(34.7, 135.5), (35.7, 139.7)], at=2.0, dur=2.0, head=14, legend="道のり")
    m.label((35.7, 139.7), "江戸", at=4.0)
    m.legend("br", at=1.0)
    m.zoom((34.8, 138.5, 36.6, 140.9), land=6.0, dur=1.5)    # 関東へ寄る
    obj = m.build()
    obj.figure.xy((35.7, 139.7), t=0)                       # キャンバスの px

座標はすべて (緯度, 経度) の度（北緯・東経が正）。GeoJSON の中だけは GeoJSON の約束どおり
(経度, 緯度)。

投影
----
中心で縮尺を合わせた Web メルカトル（緯度 ±85° で切る）と、中心の正射（ortho）を、画面の幅で
混ぜる: w = smoothstep(ln(幅/1500) / ln(4000/1500))（幅 1500km 以下は w = 0 のメルカトルだけ、
4000km 以上は w = 1 の正射だけ。幅は 8000km まで）。点は (1 − w)·メルカトル + w·正射。
- メルカトル: x = W/2 + k·(λ − λ0)、y = H/2 − k·(M(φ) − M(φ0))、M(φ) = ln tan(π/4 + φ/2)、
  k = R·cos φ0。
- 正射: x = W/2 + R·cos φ·sin(λ − λ0)、y = H/2 − R·(cos φ0·sin φ − sin φ0·cos φ·cos(λ − λ0))。
  globe（ortho）と同じ式なので、幅 4000km 以上の地図は同じ R の globe と同じ画素に点が来る
  （globe.figure.frame(幅km) の枠へカメラで寄せた画と、geomap(view=(中心, 幅km)) の最初のコマが合う）。
どちらも中心で 1 ラジアンの弧が R px（R は「地球の半径の px」）で、幅 km = 画面の幅 px ÷ R × 6371。
w > 0 のときは、中心から 90° より遠い（裏側の）点を地平線の上の同じ方位の点へ寄せてから写す
（多角形は地平線で切った形になる）。
- view=(南, 西, 北, 東): 中心の経度は西と東の真ん中（西 > 東 は日付変更線をまたぐ）、中心の緯度は
  M(南) と M(北) の真ん中。範囲の縁が画面に収まる最大の縮尺にする（w = 0 なら縦横の余りは
  真ん中に寄る。w > 0 は縁の 32 等分の点が収まる縮尺を二分法で求める）。
- view=((緯度, 経度), 幅km): その点が真ん中、画面の幅が 幅km。

下地（basemap）
---------------
True（既定）は同梱の陸と国境（Natural Earth 1:50m。パブリックドメイン。data/NOTICE.md）、
GeoJSON のパスはその多角形を陸として塗る（国境は無し）、False は下地なし（海の色だけ）。
海は図の色 panel（キャンバス全面。透明にしたければ colors={"panel": (0, 0, 0, 0)}）、陸は dim、
海岸線と国境は line の細い線（国境の「係争中・未確定・管理ライン」の種類は破線）。

絵の重なり（下から）: 下地（海・陸・海岸線・国境）→ 地域の塗り → shapes の境界 → 経路 → 点 → 札 → 凡例。
線の太さ・字の大きさは画面の px で一定（キャンバスの寸法や zoom では変えない）。

形の扱い（中の作り）
--------------------
- 読み込みは fk.memo（同梱のデータは内容の SHA-256、GeoJSON も同じ）。経度・緯度の 1° より長い辺は
  経度・緯度の一次補間で切っておく（混ぜた投影で長い辺が曲がる）。投影・切り取り・単純化は
  描画役が視点ごとに1回だけ行う（dry_run では draw を呼ばないので、重い処理は走らない）。
- 視点ごとの手順（全部の環をまとめて numpy で）: 投影 → 画面に掛からない環を除く → 多角形は画面の
  外 16px の箱へ寄せる（箱の外の部分を箱の縁へ写す。箱の中の被覆率は変わらない）・線は画面
  （＋8px）に掛かる線分のひと続きに切る → Douglas–Peucker。
- 単純化の許容は「縮尺の段（√2 倍ごと）で 0.5px」: R を √2 の累乗へ切り上げた R' で 0.5px、
  いまの縮尺では 0.5·R/R' ≦ 0.5px。
- 塗り（陸・地域）は画素の正方形が多角形に入る面積（箱フィルタの被覆率）を、辺を画素の格子で
  切った小片の符号つき面積の累積で正確に求める（_fill_cov。外側と穴は向きを揃えて巻き数の和で決める）。
- 線（海岸線・国境・境界）は _stroke_into: 全部の線分を 4px 以下の小片に切り、小片の近くの画素の
  被覆率（帯の両縁の箱フィルタの面積。framekit の線と同じ考え方）をまとめて求め、最大で1枚の
  被覆率の層に集めてから、色の α を掛けて1回だけ重ねる（重なった線が二重に濃くならない）。
- 下地・境界の層は視点ごとに1回、地域の塗りは塗りの状態が変わった地域の箱だけ描き直す
  （箱の中は全部の地域を下地から重ね直すので、全面を描き直したのと同じ画素）。何も変わらない
  コマは前のコマを返す。順に描いたコマと単独で描いたコマは画素まで同じ（層は状態だけで決まる）。

時刻（図の頭からの秒。T1・T2・T19: アンカー名・Cue は受けない。語へは Cue − Cue）
--------------------------------------------------------------------------------
- region(name, at, color=, dur=0.5): at〜at+dur で前の色から color へ（事前乗算の線形の補間）。
  color=None は消す。同じ名前を後で呼ぶと塗り替え（at の順。同じ at は呼んだ順）。
- route(pts, at, dur=1.0, draw="trace"): trace は大円の道のり（km）に比例して先が進む
  （ease_in_out_cubic）。fade は丸ごと dur 秒で現れる。head=矢じりの大きさ px。
- label(coord, text, at, until=None): 0.25 秒で現れ、until から 0.25 秒で消える。
- legend(corner, at): 板が 0.3 秒で現れ、各行は legend= を付けた要素が出る秒（と at の遅い方）から
  0.3 秒で現れる。行は現れる秒の順（同じ秒は呼んだ順。同じ種類・字・色は1行）。板の高さは
  出ている行に合わせて伸びる（上の隅は上の縁が動かず下へ、下の隅は下の縁が隅に付いたまま上へ）。
- zoom(view, at=None, land=, dur=1.0, easing=): 視点を view へ動かす（at と land は片方でよい。
  validate._require_span）。縮尺は等比（R の対数で補間）、中心は 1/R の変化に比例して動く
  （メルカトルの (M(φ), λ) で補間。縮尺だけが変わる寄りでは、寄る先の点が画面で止まる）。
  land のコマ以降は寄った先の視点そのもの（同じ絵）。dur=0 は at のコマから切り替わるカット。
  線・字の大きさは画面で一定。動く間、札は点について動きながら min(0.25, dur) 秒で消え、
  着いてから 0.25 秒で現れる（置き場所は止まっている視点ごとに決める）。

札の置き場所は build のとき、止まっている視点ごとに framekit.place_callouts で決める（点・引き出し線・
板つきの字 fk.plate。経路と凡例を避け、先に呼んだ札が優先。キャンバスの内側 8px に収める）。
点がキャンバスの外（w > 0 では裏側も）にある視点では、その札を出さない。

重さ（1920×1080・同梱の陸と国境・実物の県境つき。実測は tests/test_fx_geomap.py の計時）:
zoom で視点が動くコマは、投影から層を作り直して1コマ 100〜150ms 前後（コアの多い機械。線と塗りを
thread で並べるので、コアの少ない機械では 200ms 前後）。止まった視点の最初のコマも
同じ。塗りだけが変わるコマは変わった地域の箱だけを描き直す。何も変わらないコマは前のコマを返す。

鍵（framekit.build）: 寸法・投影（中心と R）・下地（同梱のデータ・GeoJSON の内容指紋は files=）・
shapes（内容の SHA-256 の先頭 16 桁・key・borders）・出来事（呼んだ順。色は解いた RGBA）・
zoom（時刻の順。中心と R・at・dur・イージングの式。あるときだけ）・使う図の色・札の大きさ・
字の絵の署名（fonts=）・描画の版 _GEOMAP_VER。配置・単純化・投影の混ぜ方は鍵に入らないので、
変えたら版を上げる。

numpy・opencv-python・Pillow（framekit と同じ。extra は figures）は optional 依存で、
関数の中で遅延 import する。
"""

import hashlib
import json
import math
import os
import zlib
from fractions import Fraction
from types import SimpleNamespace

import scriptvedit.framekit as fk
from scriptvedit.context import current_project
from scriptvedit.state import _suggest_hint
from scriptvedit.stillseq import _fps_fraction, _resolve_fps, _resolve_size
from scriptvedit.validate import _require_choice, _require_number, _require_span
from scriptvedit.warn import _warn


# --- 定数 ---

# 描画の版。描き方（投影・単純化・塗り・線・札の置き方・凡例）を変えたら上げる（鍵に入る）
# 3: 幅の広い所の正射の混ぜ・zoom・線の描き方（_stroke_into）・画面の外の切り取り・凡例の板の高さ・
#    同じ塗りの地域の合併と、塗りの和を over で重ねる重ね方・不透明の地図の 8bit への変換
_GEOMAP_VER = "3"

# 同梱の陸と国境（basemap=True）: Natural Earth 1:50m（パブリックドメイン。出典と利用条件は
# data/NOTICE.md と .svgeo のヘッダ。作り直しは scripts/make_geo_data.py）
_BASEMAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data",
                        "ne_50m_land_borders.svgeo")
_SVGEO_MAGIC = b"SVGEO1\n"

_EARTH_KM = 6371.0
_WIDTH_MAX_KM = 8000.0
_WIDTH_MIN_KM = 1.0
_BLEND_KM = (1500.0, 4000.0)  # 正射を混ぜ始める幅・正射だけになる幅
_LAT_MAX = 85.0
_SIZE_MAX = 8192
_CORNERS = ("tl", "tr", "bl", "br")
_DRAWS = ("trace", "fade")
_SIMPLIFY_PX = 0.5
_DENSIFY_DEG = 1.0          # 経度・緯度でこれより長い辺は切っておく（混ぜた投影で曲がる）
_CLIP_MARGIN = 8.0          # 線を画面の外で切るときの余白 px
_CLAMP_MARGIN = 16.0        # 多角形を寄せる箱の、画面の外の余白 px（線の余白より外）
_STROKE_PIECE = 4.0         # 線を描くときの小片の長さ px
_FIT_STEPS = 32             # view=(南, 西, 北, 東) の縁を収めるときの、1辺の分け方
_LABEL_FADE = 0.25
_LEGEND_FADE = 0.3
_LABEL_BOUNDS = 8           # 札を収めるキャンバスの内側の余白 px
_LABEL_GAP = 14
_LEGEND_MARGIN = 24
_LEGEND_PAD = 12
_ROUTE_SAMPLE_PX = 4.0      # 大円を折れ線にするときの画面上の点の間隔の目安 px
_DONE_EPS = 1e-9

# 線の見た目（画面の px）
_COAST_W, _COAST_A = 1.0, 0.55
_BORDER_W, _BORDER_A = 1.2, 0.8
_SHAPE_W, _SHAPE_A = 1.0, 0.5
_BORDER_DASH = (4.0, 3.0)
_POINT_R = 5.0
_LEADER_W = 1.5


# --- 値の検証 ---

def _coord(fn, name, value):
    """(緯度, 経度) を検証して (緯度, 経度)（経度は -180〜180）にする"""
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError(f"{fn}: {name} は (緯度, 経度) の度で指定してください: {value!r}")
    lat = float(_require_number(fn, f"{name} の緯度", value[0], -90, 90))
    lon = float(_require_number(fn, f"{name} の経度", value[1], -360, 360))
    lon = (lon + 180.0) % 360.0 - 180.0
    return (lat, lon)


def _text(fn, name, text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"{fn}: {name} は空でない文字列で指定してください: {text!r}")
    if "\n" in text:
        raise ValueError(f"{fn}: {name} は1行にしてください（改行は使えません）")
    return text


def _merc(lat):
    """M(φ) = ln tan(π/4 + φ/2)（φ は度。±85° で切る）"""
    phi = math.radians(max(-_LAT_MAX, min(_LAT_MAX, lat)))
    return math.log(math.tan(math.pi / 4 + phi / 2))


def _inv_merc(m):
    return math.degrees(math.atan(math.sinh(m)))


def _wrap(lon):
    return (lon + 180.0) % 360.0 - 180.0


def _blend_w(km):
    """正射を混ぜる重み w（幅 km の smoothstep。1500km 以下は 0、4000km 以上は 1）"""
    lo, hi = _BLEND_KM
    x = math.log(km / lo) / math.log(hi / lo)
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    return x * x * (3.0 - 2.0 * x)


def _check_width(fn, km, what):
    if km > _WIDTH_MAX_KM:
        raise ValueError(f"{fn}: {what}（画面の幅が {km:.0f}km。{_WIDTH_MAX_KM:g}km まで。"
                         f"もっと広い所は globe で描いてください）")


def _fit_R(center, s, w, n, e, W, H, R0):
    """範囲 (南, 西, 北, 東)（e > w に広げた経度）の縁が画面に収まる最大の R（混ぜた投影。二分法）"""
    pts = []
    for k in range(_FIT_STEPS + 1):
        lon = w + (e - w) * k / _FIT_STEPS
        lat = s + (n - s) * k / _FIT_STEPS
        pts.extend([(s, lon), (n, lon), (lat, w), (lat, e)])
    tol = 1e-9

    def ok(R):
        pr = _Proj(center, R, W, H)
        for lat, lon in pts:
            q = pr.xy_vis(lat, lon)
            if q is None or not (-tol <= q[0] <= W + tol and -tol <= q[1] <= H + tol):
                return False
        return True
    lo, hi = R0, R0
    while not ok(lo):
        lo *= 0.5
        if lo < 1e-6:
            raise ValueError("geomap: view の範囲を画面に収められません（範囲を狭めてください）")
    while ok(hi):
        hi *= 2.0
    for _k in range(80):
        mid = math.sqrt(lo * hi)
        if mid <= lo or mid >= hi:
            break
        if ok(mid):
            lo = mid
        else:
            hi = mid
    return lo


def _resolve_view(fn, view, W, H):
    """view を ((中心の緯度, 経度), R) にする（R は地球の半径の px）"""
    if (isinstance(view, (tuple, list)) and len(view) == 2
            and isinstance(view[0], (tuple, list))):
        c = _coord(fn, "view の中心", view[0])
        if abs(c[0]) > _LAT_MAX:
            raise ValueError(f"{fn}: view の中心の緯度は ±{_LAT_MAX:g}° の内にしてください: {view!r}")
        km = float(_require_number(fn, "view の幅km", view[1], _WIDTH_MIN_KM, None))
        if km > _WIDTH_MAX_KM:
            raise ValueError(f"{fn}: view の幅 {km:g}km が上限 {_WIDTH_MAX_KM:g}km を超えます"
                             f"（もっと広い所は globe で描いてください）")
        return c, W / (km / _EARTH_KM)
    if not isinstance(view, (tuple, list)) or len(view) != 4:
        raise ValueError(f"{fn}: view は (南, 西, 北, 東) か ((緯度, 経度), 幅km) で指定してください: "
                         f"{view!r}")
    s = float(_require_number(fn, "view の南", view[0], -_LAT_MAX, _LAT_MAX))
    w = float(_require_number(fn, "view の西", view[1], -180, 180))
    n = float(_require_number(fn, "view の北", view[2], -_LAT_MAX, _LAT_MAX))
    e = float(_require_number(fn, "view の東", view[3], -180, 180))
    if not s < n:
        raise ValueError(f"{fn}: view の南（{s:g}）は北（{n:g}）より小さくしてください")
    if w == e:
        raise ValueError(f"{fn}: view の西と東が同じです（西 > 東 は日付変更線をまたぐ範囲）")
    if e < w:
        e += 360.0
    lon0 = _wrap((w + e) / 2.0)
    m_s, m_n = _merc(s), _merc(n)
    m0 = (m_s + m_n) / 2.0
    lat0 = _inv_merc(m0)
    k = min(W / math.radians(e - w), H / (m_n - m_s))
    R = k / math.cos(math.radians(lat0))
    km = W / R * _EARTH_KM
    _check_width(fn, km, "view の範囲が広すぎます")
    if _blend_w(km) > 0.0:
        # 正射を混ぜる幅では、メルカトルで決めた縮尺だと縁が画面の外へ出る（か余る）
        R = _fit_R((lat0, lon0), s, w, n, e, W, H, R)
        _check_width(fn, W / R * _EARTH_KM, "view の範囲が広すぎます")
    return (lat0, lon0), R


# --- 投影 ---

class _Proj:
    """中心で縮尺を合わせた Web メルカトル（緯度 ±85° で切る）と中心の正射を、幅で混ぜた投影。

    w = _blend_w(幅km)。w = 0 はメルカトルだけで、経度 360° ずらした写しも描く（lon_period）。
    w > 0 は中心から 90° より遠い点を地平線の上の同じ方位の点へ寄せてから写す（_retract）。
    """

    def __init__(self, center, R, W, H):
        self.lat0, self.lon0 = center
        self.R = R
        self.W, self.H = W, H
        self.k = R * math.cos(math.radians(self.lat0))
        self.m0 = _merc(self.lat0)
        self.km = W / R * _EARTH_KM
        self.w = _blend_w(self.km)
        p0, l0 = math.radians(self.lat0), math.radians(self.lon0)
        self.s0, self.c0 = math.sin(p0), math.cos(p0)
        self.sl0, self.cl0 = math.sin(l0), math.cos(l0)

    def _one(self, lat, dl):
        mx = self.k * math.radians(dl)
        my = self.k * (_merc(lat) - self.m0)
        if self.w == 0.0:
            return (self.W / 2.0 + mx, self.H / 2.0 - my)
        phi, lam = math.radians(lat), math.radians(dl)
        cp = math.cos(phi)
        ox = self.R * cp * math.sin(lam)
        oy = self.R * (self.c0 * math.sin(phi) - self.s0 * cp * math.cos(lam))
        w = self.w
        return (self.W / 2.0 + (1.0 - w) * mx + w * ox, self.H / 2.0 - ((1.0 - w) * my + w * oy))

    def far(self, lat, lon):
        """w > 0 で中心から 90° より遠い（裏側の）点か"""
        if self.w == 0.0:
            return False
        phi, dl = math.radians(lat), math.radians(lon - self.lon0)
        return self.s0 * math.sin(phi) + self.c0 * math.cos(phi) * math.cos(dl) < 0.0

    def xy(self, lat, lon):
        """1点 (緯度, 経度) → (x, y)（経度は中心から ±180° に折り返す。裏側の点は地平線へ寄せる）"""
        if self.far(lat, lon):
            lat, lon = self._retract_one(lat, lon)
        return self._one(lat, _wrap(lon - self.lon0))

    def xy_vis(self, lat, lon):
        """xy と同じ。ただし裏側の点は None"""
        if self.far(lat, lon):
            return None
        return self._one(lat, _wrap(lon - self.lon0))

    def _center_unit(self):
        return (self.c0 * self.cl0, self.c0 * self.sl0, self.s0)

    def _retract_one(self, lat, lon):
        phi, lam = math.radians(lat), math.radians(lon)
        p = (math.cos(phi) * math.cos(lam), math.cos(phi) * math.sin(lam), math.sin(phi))
        c = self._center_unit()
        d = p[0] * c[0] + p[1] * c[1] + p[2] * c[2]
        q = (p[0] - d * c[0], p[1] - d * c[1], p[2] - d * c[2])
        n = math.sqrt(q[0] ** 2 + q[1] ** 2 + q[2] ** 2)
        if n < 1e-12:
            q, n = (-self.s0 * self.cl0, -self.s0 * self.sl0, self.c0), 1.0
        return (math.degrees(math.asin(max(-1.0, min(1.0, q[2] / n)))),
                math.degrees(math.atan2(q[1], q[0])))

    def _retract(self, np, lat, lon):
        """裏側の点（中心から 90° より遠い）を、地平線の上の同じ方位の点へ寄せる"""
        phi, lam = np.radians(lat), np.radians(lon)
        cp = np.cos(phi)
        x, y, z = cp * np.cos(lam), cp * np.sin(lam), np.sin(phi)
        c = self._center_unit()
        d = x * c[0] + y * c[1] + z * c[2]
        m = d < 0.0
        if not m.any():
            return lat, lon
        dm = d[m]
        qx, qy, qz = x[m] - dm * c[0], y[m] - dm * c[1], z[m] - dm * c[2]
        n = np.sqrt(qx * qx + qy * qy + qz * qz)
        tiny = n < 1e-12
        if tiny.any():
            qx = np.where(tiny, -self.s0 * self.cl0, qx)
            qy = np.where(tiny, -self.s0 * self.sl0, qy)
            qz = np.where(tiny, self.c0, qz)
            n = np.where(tiny, 1.0, n)
        lat = lat.copy()
        lon = lon.copy()
        lat[m] = np.degrees(np.arcsin(np.clip(qz / n, -1.0, 1.0)))
        lon[m] = np.degrees(np.arctan2(qy, qx))
        return lat, lon

    def arr(self, np, lonlat, unwrap=True, starts=None):
        """(n, 2) の (経度, 緯度) → (n, 2) の (x, y)。

        unwrap=True は折れ線（starts を渡せば、その位置から始まる折れ線の並び）ごとに、最初の点
        だけ中心から ±180° に折り返し、その後は前の点から続ける（環・線が日付変更線で千切れない）。
        """
        lon = lonlat[:, 0]
        lat = lonlat[:, 1]
        if self.w > 0.0 and len(lon):
            lat, lon = self._retract(np, lat, lon)
        dl = lon - self.lon0
        if unwrap and len(dl):
            if starts is None:
                starts = np.zeros(1, np.int64)
            d = np.empty_like(dl)
            d[0] = 0.0
            d[1:] = (np.diff(dl) + 180.0) % 360.0 - 180.0
            d[starts] = (dl[starts] + 180.0) % 360.0 - 180.0
            cs = np.cumsum(d)
            if len(starts) > 1:
                lens = np.diff(np.append(starts, len(dl)))
                cs = cs - np.repeat(cs[starts] - d[starts], lens)
            dl = cs
        else:
            dl = (dl + 180.0) % 360.0 - 180.0
        latc = np.clip(lat, -_LAT_MAX, _LAT_MAX)
        lam = np.radians(dl)
        mx = self.k * lam
        my = self.k * (np.log(np.tan(np.pi / 4 + np.radians(latc) / 2)) - self.m0)
        if self.w == 0.0:
            return np.stack([self.W / 2.0 + mx, self.H / 2.0 - my], axis=1)
        phi = np.radians(lat)
        cp = np.cos(phi)
        ox = self.R * cp * np.sin(lam)
        oy = self.R * (self.c0 * np.sin(phi) - self.s0 * cp * np.cos(lam))
        w = self.w
        return np.stack([self.W / 2.0 + (1.0 - w) * mx + w * ox,
                         self.H / 2.0 - ((1.0 - w) * my + w * oy)], axis=1)

    @property
    def lon_period(self):
        """経度 360° の画面の幅 px（写しを描くのは w = 0 のときだけ。w > 0 は None）"""
        return self.k * 2.0 * math.pi if self.w == 0.0 else None


# --- 視点の動き（zoom）---

def _interp_view(c0, R0, c1, R1, u):
    """視点 (c0, R0) → (c1, R1) の進み具合 u の視点。R は等比、中心は 1/R の変化に比例して
    メルカトルの (M(φ), λ) で動く（R が同じ流しは u に比例）"""
    lr0, lr1 = math.log(R0), math.log(R1)
    R = math.exp(lr0 + (lr1 - lr0) * u)
    if abs(lr1 - lr0) < 1e-12:
        v = u
    else:
        v = (1.0 / R - 1.0 / R0) / (1.0 / R1 - 1.0 / R0)
    m0, m1 = _merc(c0[0]), _merc(c1[0])
    lat = _inv_merc(m0 + (m1 - m0) * v)
    lon = _wrap(c0[1] + _wrap(c1[1] - c0[1]) * v)
    return (lat, lon), R


def _view_at(view0, zooms, t):
    """t 秒の視点 (中心, R)（zooms は時刻の順で重ならない）"""
    c, R = view0
    for z in zooms:
        a, d = z["t"], z["dur"]
        tgt = (tuple(z["center"]), z["R"])
        if d <= 0.0:
            if t >= a:
                c, R = tgt
                continue
            break
        if t <= a:
            break
        if t >= a + d - _DONE_EPS:
            c, R = tgt
            continue
        return _interp_view(c, R, tgt[0], tgt[1], z["_f"](fk.clamp01((t - a) / d)))
    return (tuple(c), R)


def _rest_index(zooms, t):
    """t 秒の「止まっている視点」の番号（0 = 最初の視点、k = k 番目の zoom の着いた先）。
    動いている間は動き出す前の視点の番号"""
    r = 0
    for z in zooms:
        a, d = z["t"], z["dur"]
        if (d <= 0.0 and t >= a) or (d > 0.0 and t >= a + d - _DONE_EPS):
            r += 1
        else:
            break
    return r


def _zoom_label_alpha(zooms, t):
    """札の不透明度に掛ける値: 動く間は min(0.25, dur) 秒で消え、着いてから 0.25 秒で現れる"""
    f = 1.0
    for z in zooms:
        a, d = z["t"], z["dur"]
        if d <= 0.0:
            continue
        end = a + d
        if a < t < end - _DONE_EPS:
            f *= 1.0 - fk.clamp01((t - a) / min(_LABEL_FADE, d))
        elif end - _DONE_EPS <= t < end + _LABEL_FADE:
            f *= fk.clamp01((t - end) / _LABEL_FADE)
    return round(f, 9)


# --- データの読み込み ---

def _read_svgeo(path):
    """.svgeo（scripts/make_geo_data.py の形式）→ {"land": [環（(n,2) の経度・緯度）…],
    "borders": [(線, 種類の名前)…], "sha": 内容の SHA-256}。fk.memo で1回だけ読む"""
    with open(path, "rb") as f:
        blob = f.read()
    sha = hashlib.sha256(blob).hexdigest()

    def compute():
        np = fk.need("geomap").np
        if not blob.startswith(_SVGEO_MAGIC):
            raise ValueError(f"geomap: 下地のデータの形式が違います（.svgeo ではありません）: {path}")
        nl = blob.index(b"\n", len(_SVGEO_MAGIC))
        header = json.loads(blob[len(_SVGEO_MAGIC):nl].decode("utf-8"))
        body = zlib.decompress(blob[nl + 1:])
        q = float(header["quantum"])
        off = 0
        out = {"sha": sha}
        for ly in header["layers"]:
            n_rec, n_ring, n_pt = ly["records"], ly["rings"], ly["points"]
            rc = np.frombuffer(body, "<u4", n_rec, off).astype(np.int64)
            off += 4 * n_rec
            cls = None
            if ly["kind"] == "line":
                cls = np.frombuffer(body, "u1", n_rec, off)
                off += n_rec
            pc = np.frombuffer(body, "<u4", n_ring, off).astype(np.int64)
            off += 4 * n_ring
            d = np.frombuffer(body, "<i4", 2 * n_pt, off).reshape(-1, 2)
            off += 8 * n_pt
            coords = np.cumsum(d, axis=0, dtype=np.int64).astype(np.float64) / q
            ends = np.cumsum(pc)
            rings = np.split(coords, ends[:-1]) if n_ring else []
            if ly["kind"] == "polygon":
                out[ly["name"]] = [_orient(np, r, outer=_area(np, r) <= 0) for r in rings]
            else:
                rec_of = np.repeat(np.arange(n_rec), rc)
                names = ly["classes"]
                out[ly["name"]] = [(r, names[int(cls[rec_of[k]])]) for k, r in enumerate(rings)]
        return out
    return fk.memo("geomap_svgeo", [sha], compute)


def _area(np, r):
    """環の符号つき面積（経度・緯度。正 = 反時計回り）"""
    x, y = r[:, 0], r[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _orient(np, r, outer):
    """外側は反時計回り・穴は時計回り（経度・緯度で）にそろえる"""
    a = _area(np, r)
    if (outer and a < 0) or (not outer and a > 0):
        return r[::-1].copy()
    return r


def _read_geojson(fn, path):
    """GeoJSON → (sha16, 地物の並び [(属性 dict, [環 …])])。多角形だけを読む（環は向きをそろえる）"""
    with open(path, "rb") as f:
        blob = f.read()
    sha = hashlib.sha256(blob).hexdigest()

    def compute():
        np = fk.need(fn).np
        try:
            doc = json.loads(blob.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ValueError(f"{fn}: GeoJSON として読めません: {path}（{exc}）") from None
        if isinstance(doc, dict) and doc.get("type") == "FeatureCollection":
            feats = doc.get("features") or []
        elif isinstance(doc, dict) and doc.get("type") == "Feature":
            feats = [doc]
        else:
            raise ValueError(f"{fn}: GeoJSON の FeatureCollection か Feature を渡してください: {path}")
        out = []
        for f in feats:
            g = (f or {}).get("geometry") or {}
            props = (f or {}).get("properties") or {}
            t = g.get("type")
            if t == "Polygon":
                polys = [g.get("coordinates") or []]
            elif t == "MultiPolygon":
                polys = g.get("coordinates") or []
            else:
                continue
            rings = []
            for poly in polys:
                for k, ring in enumerate(poly):
                    arr = np.asarray([(float(p[0]), float(p[1])) for p in ring], np.float64)
                    if len(arr) >= 3:
                        rings.append(_orient(np, arr, outer=k == 0))
            if rings:
                out.append((props, rings))
        return out
    return sha[:16], fk.memo("geomap_geojson", [sha], compute)


def _file_path(fn, name, path):
    if not isinstance(path, (str, os.PathLike)):
        raise TypeError(f"{fn}: {name} はファイルのパスで指定してください: {path!r}")
    p = os.fspath(path)
    if not os.path.isfile(p):
        raise FileNotFoundError(f"{fn}: {name} のファイルが見つかりません: {p}")
    return os.path.abspath(p)


def _densify(np, P, step):
    """(経度, 緯度) の折れ線の、経度・緯度で step 度より長い辺を一次補間で切る（経度の差は ±180° に
    折り返す。混ぜた投影では長い辺がまっすぐでなくなる）"""
    if len(P) < 2:
        return P
    d = np.diff(P, axis=0)
    d[:, 0] = (d[:, 0] + 180.0) % 360.0 - 180.0
    n = np.maximum(1, np.ceil(np.abs(d).max(axis=1) / step)).astype(np.int64)
    if not (n > 1).any():
        return P
    idx = np.repeat(np.arange(len(d)), n)
    frac = (np.arange(int(n.sum())) - np.repeat(np.cumsum(n) - n, n)) / np.repeat(n, n)
    return np.vstack([P[idx] + d[idx] * frac[:, None], P[-1:]])


def _flat(np, polys):
    """折れ線の並び → {"P": (N, 2) の連結（長い辺は切る）, "starts", "lens"}（点が2つ未満のものは除く）"""
    rs = [_densify(np, p, _DENSIFY_DEG) for p in polys]
    keep = [k for k, r in enumerate(rs) if len(r) >= 2]
    rs = [rs[k] for k in keep]
    lens = np.array([len(r) for r in rs], np.int64)
    P = np.concatenate(rs) if rs else np.zeros((0, 2), np.float64)
    starts = np.cumsum(lens) - lens
    # 折れ線ごとの外接する球の帽子（中心の単位ベクトルと角の半径）。視点から遠いものを先に除く
    phi, lam = np.radians(P[:, 1]), np.radians(P[:, 0])
    U = np.stack([np.cos(phi) * np.cos(lam), np.cos(phi) * np.sin(lam), np.sin(phi)], axis=1)
    if len(starts):
        C = np.add.reduceat(U, starts, axis=0)
        n = np.linalg.norm(C, axis=1)
        ok = n > 1e-9
        C = np.where(ok[:, None], C / np.where(ok, n, 1.0)[:, None], np.array([0.0, 0.0, 1.0]))
        dots = np.einsum("ij,ij->i", U, np.repeat(C, lens, axis=0))
        rad = np.arccos(np.clip(np.minimum.reduceat(dots, starts), -1.0, 1.0))
        rad = np.where(ok, rad, np.pi)
    else:
        C, rad = np.zeros((0, 3)), np.zeros(0)
    return {"P": P, "starts": starts, "lens": lens, "ids": np.array(keep, np.int64),
            "cap_c": C, "cap_r": rad}


def _near_caps(np, proj, flat, W, H):
    """視点から見えうる折れ線の番号（球の帽子で控えめに除く。投影の前に数を減らすだけで、
    除いたものは画面のどこにも掛からない）"""
    n = len(flat["starts"])
    lat0 = proj.lat0
    # 画面の中心から d px の点は、中心からの角 c が d / (R·cos φ0·2/π) 以下（メルカトル・正射とも。
    # ±85° で切るメルカトルの縁の分と、線の太さの分の余裕を 10° 足す）
    d = math.hypot(W / 2.0 + _CLAMP_MARGIN, H / 2.0 + _CLAMP_MARGIN)
    cmax = d / (proj.R * max(1e-6, math.cos(math.radians(lat0))) * 2.0 / math.pi) + math.radians(10.0)
    if cmax >= math.pi or not n:
        return None
    c = np.array(proj._center_unit())
    ang = np.arccos(np.clip(flat["cap_c"] @ c, -1.0, 1.0))
    return np.flatnonzero(ang - flat["cap_r"] <= cmax)


# --- 幾何（画面の px。多くの折れ線を starts / lens で1本の配列に並べて扱う）---

def _tol(R):
    """単純化の許容 px（縮尺の段で 0.5px）"""
    level = math.ceil(math.log(R) / math.log(math.sqrt(2.0)) - 1e-9)
    return _SIMPLIFY_PX * R / (math.sqrt(2.0) ** level)


def _gather(np, P, starts, lens, sel, dxs=None):
    """sel 番目の折れ線だけを並べ直す（dxs だけ横にずらす）→ (P, starts, lens)"""
    L = lens[sel]
    ns = np.cumsum(L) - L
    idx = np.repeat(starts[sel] - ns, L) + np.arange(int(L.sum()))
    Q = P[idx]
    if dxs is not None and np.any(dxs != 0):
        Q = Q.copy()
        Q[:, 0] += np.repeat(dxs, L)
    return Q, ns, L


def _hits(np, XY, starts, lens, W, H, margin, period):
    """画面（＋余白）に掛かる折れ線の番号と横のずれ（w = 0 は経度 360° ずらした写しも）"""
    if not len(starts):
        return np.zeros(0, np.int64), np.zeros(0)
    x0 = np.minimum.reduceat(XY[:, 0], starts)
    x1 = np.maximum.reduceat(XY[:, 0], starts)
    y0 = np.minimum.reduceat(XY[:, 1], starts)
    y1 = np.maximum.reduceat(XY[:, 1], starts)
    vy = (y1 >= -margin) & (y0 <= H + margin)
    sels, dxs = [], []
    for s in ((0,) if period is None else (0, -1, 1)):
        dx = s * period if s else 0.0
        ids = np.flatnonzero(vy & (x1 + dx >= -margin) & (x0 + dx <= W + margin))
        sels.append(ids)
        dxs.append(np.full(len(ids), dx))
    sel = np.concatenate(sels)
    dx = np.concatenate(dxs)
    order = np.argsort(sel, kind="stable")
    return sel[order], dx[order]


def _split_starts(np, A, B, ts, seg):
    """線分 A[i]–B[i] を、seg[j] 番の線分の内側の t=ts[j] で切った小片の始点と、小片の線分の番号"""
    m = len(A)
    all_seg = np.concatenate([np.arange(m), seg])
    all_t = np.concatenate([np.zeros(m), ts])
    order = np.lexsort((all_t, all_seg))
    s, t = all_seg[order], all_t[order]
    return A[s] + (B[s] - A[s]) * t[:, None], s


def _clamp_rings(np, P, starts, lens, box):
    """環を箱 box=(x0, y0, x1, y1) へ寄せる（箱の外の部分は箱の縁の最も近い点へ写す）。

    辺を箱の4本の線で切ってから各点を寄せるので、寄せた辺は「元の辺を寄せた道」そのもの
    （箱の中の点の巻き数は変わらない＝箱の中の被覆率は同じ）。→ (P, starts, lens, 環の番号)
    """
    n = len(P)
    if not n:
        return P, starts, lens, np.zeros(0, np.int64)
    ring = np.repeat(np.arange(len(starts)), lens)
    nxt = np.arange(1, n + 1)
    nxt[starts + lens - 1] = starts
    A, B = P, P[nxt]
    ts, segs = [], []
    for axis, v in ((0, box[0]), (0, box[2]), (1, box[1]), (1, box[3])):
        d = B[:, axis] - A[:, axis]
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (v - A[:, axis]) / d
        m = (d != 0) & (t > 0) & (t < 1)
        ts.append(t[m])
        segs.append(np.flatnonzero(m))
    Q, s = _split_starts(np, A, B, np.concatenate(ts), np.concatenate(segs))
    Q[:, 0] = np.clip(Q[:, 0], box[0], box[2])
    Q[:, 1] = np.clip(Q[:, 1], box[1], box[3])
    r = ring[s]
    keep = np.ones(len(Q), bool)
    keep[1:] = ~((r[1:] == r[:-1]) & (Q[1:, 0] == Q[:-1, 0]) & (Q[1:, 1] == Q[:-1, 1]))
    Q, r = Q[keep], r[keep]
    cnt = np.bincount(r, minlength=len(starts))
    ok = cnt >= 3
    if not ok.all():
        keep = ok[r]
        Q, r = Q[keep], r[keep]
        cnt = cnt[ok]
        rid = np.flatnonzero(ok)
    else:
        rid = np.arange(len(starts))
    return Q, np.cumsum(cnt) - cnt, cnt, rid


def _simplify_many(np, P, starts, lens, tol):
    """折れ線ごとの Douglas–Peucker（許容 tol px。最初と最後の点は残す）。全部の折れ線の区間を
    まとめて1段ずつ分ける（再帰と同じ結果: 区間ごとに一番遠い点（同じ距離は先の点）で分ける）"""
    n = len(P)
    if n == 0 or tol <= 0:
        return P, starts, lens
    ends = starts + lens - 1
    keep = np.zeros(n, bool)
    keep[starts] = True
    keep[ends] = True
    m = ends > starts + 1
    I, J = starts[m], ends[m]
    while len(I):
        cnt = J - I - 1
        off = np.cumsum(cnt) - cnt
        sid = np.repeat(np.arange(len(I)), cnt)
        idx = np.repeat(I + 1 - off, cnt) + np.arange(int(cnt.sum()))
        a, b, q = P[I][sid], P[J][sid], P[idx]
        dx, dy = b[:, 0] - a[:, 0], b[:, 1] - a[:, 1]
        L = np.hypot(dx, dy)
        small = L < 1e-12
        dist = np.where(small, np.hypot(q[:, 0] - a[:, 0], q[:, 1] - a[:, 1]),
                        np.abs(dx * (q[:, 1] - a[:, 1]) - dy * (q[:, 0] - a[:, 0]))
                        / np.where(small, 1.0, L))
        mx = np.maximum.reduceat(dist, off)
        pos = np.flatnonzero(dist == mx[sid])
        ps = sid[pos]
        first = pos[np.concatenate([[True], ps[1:] != ps[:-1]])]
        split = idx[first]
        sel = mx > tol
        keep[split[sel]] = True
        I2 = np.concatenate([I[sel], split[sel]])
        J2 = np.concatenate([split[sel], J[sel]])
        m = J2 > I2 + 1
        I, J = I2[m], J2[m]
    ring = np.repeat(np.arange(len(starts)), lens)
    r = ring[keep]
    cnt = np.bincount(r, minlength=len(starts))
    return P[keep], np.cumsum(cnt) - cnt, cnt


def _runs_many(np, P, starts, lens, W, H, margin):
    """折れ線の並びを、画面（＋余白）に掛かる線分のひと続きごとの折れ線の並びに切る"""
    n = len(P)
    if n < 2:
        return np.zeros((0, 2)), np.zeros(0, np.int64), np.zeros(0, np.int64)
    a, b = P[:-1], P[1:]
    valid = np.ones(n - 1, bool)
    last = starts + lens - 1
    valid[last[last < n - 1]] = False
    hit = valid & ((np.maximum(a[:, 0], b[:, 0]) >= -margin)
                   & (np.minimum(a[:, 0], b[:, 0]) <= W + margin)
                   & (np.maximum(a[:, 1], b[:, 1]) >= -margin)
                   & (np.minimum(a[:, 1], b[:, 1]) <= H + margin))
    idx = np.flatnonzero(hit)
    if not len(idx):
        return np.zeros((0, 2)), np.zeros(0, np.int64), np.zeros(0, np.int64)
    br = np.flatnonzero(np.diff(idx) > 1)
    s = np.concatenate([[idx[0]], idx[br + 1]])
    e = np.concatenate([idx[br], [idx[-1]]])
    L = e - s + 2
    ns = np.cumsum(L) - L
    return P[np.repeat(s - ns, L) + np.arange(int(L.sum()))], ns, L


def _closed(np, P, starts, lens):
    """環の並びを、最初の点を末尾に足した閉じた折れ線の並びにする"""
    if not len(starts):
        return P, starts, lens
    L = lens + 1
    ns = np.cumsum(L) - L
    out = np.empty((int(L.sum()), 2), np.float64)
    body = np.ones(len(out), bool)
    body[ns + lens] = False
    out[body] = P
    out[ns + lens] = P[starts]
    return out, ns, L


def _screen_rings(np, proj, flat, tol, W, H):
    """(経度, 緯度) の環の並び → 画面の環の並び（画面に掛からない環は除き、箱へ寄せて単純化）。
    → (P, starts, lens, 元の環の番号（flat の並びの番号）)"""
    P, st, ln = flat["P"], flat["starts"], flat["lens"]
    if not len(st):
        return P, st, ln, np.zeros(0, np.int64)
    near = _near_caps(np, proj, flat, W, H)
    if near is not None:
        P, st, ln = _gather(np, P, st, ln, near)
        if not len(st):
            return P, st, ln, near
    XY = proj.arr(np, P, starts=st)
    m = _CLAMP_MARGIN
    sel, dx = _hits(np, XY, st, ln, W, H, m, proj.lon_period)
    if not len(sel):
        return np.zeros((0, 2)), np.zeros(0, np.int64), np.zeros(0, np.int64), sel
    Q, qs, ql = _gather(np, XY, st, ln, sel, dx)
    Q, qs, ql, rid = _clamp_rings(np, Q, qs, ql, (-m, -m, W + m, H + m))
    Q, qs, ql = _simplify_many(np, Q, qs, ql, tol)
    ok = ql >= 3
    if not ok.all():
        Q, qs, ql = _gather(np, Q, qs, ql, np.flatnonzero(ok))
        rid = rid[ok]
    rid = sel[rid]
    return Q, qs, ql, (rid if near is None else near[rid])


def _screen_lines(np, proj, flat, tol, W, H):
    """(経度, 緯度) の線の並び → 画面に掛かるひと続きの線の並び（単純化つき）"""
    P, st, ln = flat["P"], flat["starts"], flat["lens"]
    if not len(st):
        return P, st, ln
    near = _near_caps(np, proj, flat, W, H)
    if near is not None:
        P, st, ln = _gather(np, P, st, ln, near)
        if not len(st):
            return P, st, ln
    XY = proj.arr(np, P, starts=st)
    sel, dx = _hits(np, XY, st, ln, W, H, _CLIP_MARGIN, proj.lon_period)
    if not len(sel):
        return np.zeros((0, 2)), np.zeros(0, np.int64), np.zeros(0, np.int64)
    Q, qs, ql = _gather(np, XY, st, ln, sel, dx)
    Q, qs, ql = _runs_many(np, Q, qs, ql, W, H, _CLIP_MARGIN)
    return _simplify_many(np, Q, qs, ql, tol)


def _runs(np, P, W, H, margin):
    """1本の折れ線を、画面（＋余白）に掛かる線分のひと続きごとの折れ線に切る"""
    Q, st, ln = _runs_many(np, P, np.zeros(1, np.int64), np.array([len(P)], np.int64), W, H, margin)
    return [Q[s:s + n] for s, n in zip(st, ln)]


def _fill_segments(np, A, B, w, h):
    """線分 A→B（窓の原点からの px）の巻き数の和の絶対値を 1 で切った被覆率 (h, w) の float32"""
    cov = np.zeros((h, w), np.float32)
    if not len(A):
        return cov
    # 横向きの線分は面積を運ばない。窓の上下の外だけにある線分も除く
    keep = (A[:, 1] != B[:, 1]) & ~((A[:, 1] <= 0) & (B[:, 1] <= 0)) & ~((A[:, 1] >= h) & (B[:, 1] >= h))
    A, B = A[keep], B[keep]
    if not len(A):
        return cov
    # 上下を窓で切る
    dy = B[:, 1] - A[:, 1]
    ta = np.clip((0.0 - A[:, 1]) / dy, 0, 1)
    tb = np.clip((h - A[:, 1]) / dy, 0, 1)
    tlo, thi = np.minimum(ta, tb), np.maximum(ta, tb)
    d = B - A
    A, B = A + d * tlo[:, None], A + d * thi[:, None]
    ok = thi > tlo
    A, B = A[ok], B[ok]
    if not len(A):
        return cov
    # 左右の窓の縁（x=0・x=w）で切ってから、外の部分を縁へ寄せる（左の外は全部を覆い、右の外は見えない）
    ts, seg = [], []
    for edge in (0.0, float(w)):
        dx = B[:, 0] - A[:, 0]
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (edge - A[:, 0]) / dx
        m = (dx != 0) & (t > 0) & (t < 1)
        ts.append(t[m])
        seg.append(np.flatnonzero(m))
    A, B = _split_at(np, A, B, np.concatenate(ts), np.concatenate(seg))
    A[:, 0] = np.clip(A[:, 0], 0, w)
    B[:, 0] = np.clip(B[:, 0], 0, w)
    # 画素の格子で切る
    tx, sx = _crossings(np, A[:, 0], B[:, 0])
    ty, sy = _crossings(np, A[:, 1], B[:, 1])
    A, B = _split_at(np, A, B, np.concatenate([tx, ty]), np.concatenate([sx, sy]))
    dy = B[:, 1] - A[:, 1]
    nz = dy != 0
    A, B, dy = A[nz], B[nz], dy[nz]
    xm = (A[:, 0] + B[:, 0]) * 0.5
    ym = (A[:, 1] + B[:, 1]) * 0.5
    col = np.clip(np.floor(xm).astype(np.int64), 0, w)
    row = np.clip(np.floor(ym).astype(np.int64), 0, h - 1)
    frac = np.clip(xm - col, 0.0, 1.0)
    stride = w + 2
    idx = row * stride + col
    acc = np.bincount(np.concatenate([idx, idx + 1]),
                      weights=np.concatenate([dy * (1.0 - frac), dy * frac]),
                      minlength=h * stride).reshape(h, stride)
    np.cumsum(acc, axis=1, out=acc)
    np.abs(acc, out=acc)
    np.minimum(acc, 1.0, out=acc)
    cov[:] = acc[:, :w]
    return cov


def _split_at(np, A, B, ts, seg):
    """線分 A[i]–B[i] を、seg[j] 番の線分の内側の t=ts[j] で切った小片 (A', B') を返す"""
    m = len(A)
    all_seg = np.concatenate([np.arange(m), np.arange(m), seg])
    all_t = np.concatenate([np.zeros(m), np.ones(m), ts])
    order = np.lexsort((all_t, all_seg))
    s_sorted, t_sorted = all_seg[order], all_t[order]
    same = s_sorted[1:] == s_sorted[:-1]
    s_i = s_sorted[:-1][same]
    t0, t1 = t_sorted[:-1][same], t_sorted[1:][same]
    d = B[s_i] - A[s_i]
    return A[s_i] + d * t0[:, None], A[s_i] + d * t1[:, None]


def _crossings(np, a, b):
    """a→b（(m,) の座標）が横切る整数の値の t と線分の番号"""
    lo = np.minimum(a, b)
    hi = np.maximum(a, b)
    k0 = np.floor(lo) + 1
    k1 = np.ceil(hi) - 1
    cnt = np.maximum(0, (k1 - k0 + 1)).astype(np.int64)
    if not cnt.sum():
        return np.zeros(0), np.zeros(0, np.int64)
    seg = np.repeat(np.arange(len(a)), cnt)
    first = np.repeat(k0, cnt)
    offs = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    vals = first + offs
    t = (vals - a[seg]) / (b[seg] - a[seg])
    return t, seg


def _fill_cov(np, rings, x0, y0, w, h):
    """環（キャンバスの px の (n,2)。外側と穴は逆向き）の被覆率 (h, w) の float32。

    窓 [x0, x0+w)×[y0, y0+h)。画素の正方形が多角形に入る面積を、辺を画素の格子で切った小片の
    符号つき面積の累積で正確に求める（巻き数の和の絶対値を 1 で切る）。
    """
    rings = [r for r in rings if len(r) >= 3]
    if not rings:
        return np.zeros((h, w), np.float32)
    lens = np.array([len(r) for r in rings], np.int64)
    return _fill_cov_flat(np, np.concatenate(rings), np.cumsum(lens) - lens, lens, x0, y0, w, h)


def _fill_cov_flat(np, P, starts, lens, x0, y0, w, h):
    """_fill_cov の環の並び（starts / lens）版"""
    if not len(P):
        return np.zeros((h, w), np.float32)
    nxt = np.arange(1, len(P) + 1)
    nxt[starts + lens - 1] = starts
    A = P - np.array([x0, y0], np.float64)
    return _fill_segments(np, A, A[nxt], w, h)


def _edge_cov(np, t, a, b):
    """画素の正方形のうち、縁の内側に入る面積（箱フィルタ。framekit の線と同じ台形の分布）。
    t: 画素中心から縁までの内側への距離、a ≥ b: 縁の法線の成分の絶対値"""
    f32 = np.float32
    s = a + b
    u = np.clip(t + s * f32(0.5), f32(0.0), s)
    d2 = np.maximum(f32(2.0) * a * b, f32(1e-6))
    r1 = u * u / d2
    r3 = f32(1.0) - (s - u) * (s - u) / d2
    r2 = (u - b * f32(0.5)) / a
    return np.where(u <= b, r1, np.where(u >= a, r3, r2))


def _stroke_into(np, buf, W, H, P, starts, lens, width, dash=None):
    """折れ線の並びの被覆率を、全面の通し番号の層 buf（(H·W,) の float32）へ最大で足す（継ぎ目と端は丸い）。

    全部の線分を _STROKE_PIECE px 以下の小片に切り、小片の近くの画素ごとに、一番近い点までの
    距離と縁の向き（線分の内側は線分の法線、端の外は放射の向き）から帯の両縁の面積を求める
    （framekit の線と同じ箱フィルタの考え方）。dash=(線, 隙間) は折れ線ごとの弧長で切る（端は平ら）。
    """
    n = len(P)
    if n < 2:
        return
    hw = width / 2.0
    valid = np.ones(n - 1, bool)
    last = starts + lens - 1
    valid[last[last < n - 1]] = False
    ia = np.flatnonzero(valid)
    if not len(ia):
        return
    A, B = P[ia], P[ia + 1]
    D = B - A
    seglen = np.hypot(D[:, 0], D[:, 1])
    s0 = None
    if dash is not None:
        line = np.repeat(np.arange(len(starts)), lens)[ia]
        cs = np.cumsum(seglen) - seglen
        first = np.concatenate([[True], line[1:] != line[:-1]])
        s0 = cs - np.repeat(cs[first], np.diff(np.append(np.flatnonzero(first), len(cs))))
    m = np.maximum(1, np.ceil(seglen / _STROKE_PIECE)).astype(np.int64)
    k = np.repeat(np.arange(len(A)), m)
    j = np.arange(int(m.sum())) - np.repeat(np.cumsum(m) - m, m)
    f0 = j / m[k]
    pa = A[k] + D[k] * f0[:, None]
    pb = A[k] + D[k] * ((j + 1) / m[k])[:, None]
    r = hw + 0.75                 # 画素の中心がこれより遠ければ、画素の正方形は帯に掛からない
    x0 = np.clip(np.floor(np.minimum(pa[:, 0], pb[:, 0]) - r), 0, W).astype(np.int64)
    x1 = np.clip(np.ceil(np.maximum(pa[:, 0], pb[:, 0]) + r), 0, W).astype(np.int64)
    y0 = np.clip(np.floor(np.minimum(pa[:, 1], pb[:, 1]) - r), 0, H).astype(np.int64)
    y1 = np.clip(np.ceil(np.maximum(pa[:, 1], pb[:, 1]) + r), 0, H).astype(np.int64)
    nx, ny = x1 - x0, y1 - y0
    cnt = np.where((nx > 0) & (ny > 0), nx * ny, 0)
    tot = int(cnt.sum())
    if not tot:
        return
    pid = np.repeat(np.arange(len(pa)), cnt)
    loc = np.arange(tot) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    nxp = nx[pid]
    ix = x0[pid] + loc % nxp
    iy = y0[pid] + loc // nxp
    f32 = np.float32
    ax, ay = pa[:, 0].astype(f32), pa[:, 1].astype(f32)
    ex, ey = (pb[:, 0] - pa[:, 0]).astype(f32), (pb[:, 1] - pa[:, 1]).astype(f32)
    L2p = ex * ex + ey * ey
    segp = L2p > f32(1e-12)
    inv2 = np.where(segp, f32(1.0) / np.where(segp, L2p, f32(1.0)), f32(0.0))
    Lr = np.sqrt(L2p)
    invL = np.where(segp, f32(1.0) / np.where(segp, Lr, f32(1.0)), f32(0.0))
    cx = ix.astype(f32) + f32(0.5) - ax[pid]
    cy = iy.astype(f32) + f32(0.5) - ay[pid]
    exq, eyq = ex[pid], ey[pid]
    traw = (cx * exq + cy * eyq) * inv2[pid]
    t = np.clip(traw, f32(0.0), f32(1.0))
    qx, qy = cx - t * exq, cy - t * eyq
    dist = np.sqrt(qx * qx + qy * qy)
    near = dist < f32(r)
    if not near.all():
        ix, iy, traw, t, qx, qy, dist, pid = (v[near] for v in (ix, iy, traw, t, qx, qy, dist, pid))
        exq, eyq = ex[pid], ey[pid]
    inner = (traw > 0.0) & (traw < 1.0) & segp[pid]
    rad = dist > f32(1e-9)
    il = invL[pid]
    invd = np.where(rad, f32(1.0) / np.where(rad, dist, f32(1.0)), f32(0.0))
    nxv = np.where(inner, np.abs(eyq) * il, np.where(rad, np.abs(qx) * invd, f32(1.0)))
    nyv = np.where(inner, np.abs(exq) * il, np.where(rad, np.abs(qy) * invd, f32(0.0)))
    a = np.maximum(nxv, nyv)
    b = np.minimum(nxv, nyv)
    axis = b < f32(1e-5)
    b = np.where(axis, f32(0.0), b)
    a = np.where(axis, f32(1.0), a)
    c = _edge_cov(np, f32(hw) - dist, a, b)
    if hw < 0.75:                 # 細い帯は反対側の縁も同じ画素を横切る
        c = c - _edge_cov(np, f32(-hw) - dist, a, b)
    if dash is not None:
        on, off = dash
        ps0 = (s0[k] + seglen[k] * f0)[pid]
        c = np.where(np.mod(ps0 + t * Lr[pid], on + off) < on, c, f32(0.0))
    pos = c > 0.0
    np.maximum.at(buf, (iy * W + ix)[pos], np.minimum(c[pos], f32(1.0)).astype(f32))


def _take(np, buf):
    """_stroke_into で足した層を (通し番号の昇順, 被覆率) にして、buf を 0 に戻す"""
    idx = np.flatnonzero(buf > 0.0)
    val = buf[idx]
    buf[idx] = 0.0
    return idx, val


def _planes_paint(np, planes, idx, val, rgba, alpha, nch=4):
    """平面の並び planes（(4, H, W) の事前乗算）の画素 idx（全面の通し番号）に、被覆率 val ×
    色 rgba（ストレート、0..255）の α × alpha を重ねる（全面でも一部の画素でも同じ式）。
    nch=3 は α の平面を触らない（不透明の地図。α はどこも 1 のまま）"""
    if not len(idx):
        return
    c = val * np.float32(alpha * rgba[3] / 255.0)
    keep = np.float32(1.0) - c
    flat = planes.reshape(4, -1)
    for ch in range(nch):
        col = np.float32(rgba[ch] / 255.0 if ch < 3 else 1.0)
        flat[ch, idx] = flat[ch, idx] * keep + c * col


def _in_window(np, idx, W, win):
    """通し番号 idx のうち窓 win=(x0, y0, x1, y1) に入るものの位置"""
    x, y = idx % W, idx // W
    return (x >= win[0]) & (x < win[2]) & (y >= win[1]) & (y < win[3])


def _slerp_unit(np, lat, lon):
    phi, lam = np.radians(lat), np.radians(lon)
    return np.array([math.cos(phi) * math.cos(lam), math.cos(phi) * math.sin(lam), math.sin(phi)])


def _gc_samples(np, a, b, n):
    """大円 a→b（(緯度, 経度)）を n 点で等角に切った (n, 2) の (経度, 緯度) と、その間の角（ラジアン）"""
    u, v = _slerp_unit(np, *a), _slerp_unit(np, *b)
    om = math.acos(max(-1.0, min(1.0, float(np.dot(u, v)))))
    s = np.linspace(0.0, 1.0, n)
    if om < 1e-12:
        p = np.repeat(u[None, :], n, axis=0)
    else:
        p = (np.sin((1 - s) * om)[:, None] * u + np.sin(s * om)[:, None] * v) / math.sin(om)
    lat = np.degrees(np.arcsin(np.clip(p[:, 2], -1, 1)))
    lon = np.degrees(np.arctan2(p[:, 1], p[:, 0]))
    return np.stack([lon, lat], axis=1), om


def _route_geom(np, proj, pts):
    """経路の点 → (画面の折れ線 (n,2), 各点までの道のりの割合 (n,))。点の間は大円"""
    lonlats, fracs, acc = [], [], 0.0
    for a, b in zip(pts, pts[1:]):
        coarse, om = _gc_samples(np, a, b, 64)
        lat_max = min(_LAT_MAX, float(np.abs(coarse[:, 1]).max()))
        f = math.cos(math.radians(proj.lat0)) / max(1e-6, math.cos(math.radians(lat_max)))
        n = int(min(20000, max(2, math.ceil(om * proj.R * f / _ROUTE_SAMPLE_PX) + 1)))
        ll, _ = _gc_samples(np, a, b, n)
        s = acc + om * np.linspace(0.0, 1.0, n)
        if lonlats:
            ll, s = ll[1:], s[1:]
        lonlats.append(ll)
        fracs.append(s)
        acc += om
    ll = np.concatenate(lonlats)
    s = np.concatenate(fracs)
    xy = proj.arr(np, ll, unwrap=True)
    return xy, (s / acc if acc > 0 else np.zeros_like(s)), acc


def _route_point(np, proj, pts, e):
    """道のりの割合 e の点の画面の位置（大円の上で正確に）と、その点が乗る脚の番号"""
    legs = []
    for a, b in zip(pts, pts[1:]):
        _ll, om = _gc_samples(np, a, b, 2)
        legs.append(om)
    total = sum(legs)
    target = e * total
    acc = 0.0
    for k, om in enumerate(legs):
        if acc + om >= target or k == len(legs) - 1:
            s = 0.0 if om <= 0 else min(1.0, max(0.0, (target - acc) / om))
            u, v = _slerp_unit(np, *pts[k]), _slerp_unit(np, *pts[k + 1])
            if om < 1e-12:
                p = u
            else:
                p = (math.sin((1 - s) * om) * u + math.sin(s * om) * v) / math.sin(om)
            lat = math.degrees(math.asin(max(-1.0, min(1.0, float(p[2])))))
            lon = math.degrees(math.atan2(float(p[1]), float(p[0])))
            return lat, lon
        acc += om
    return pts[-1]


def _ease(u):
    return fk.ease_io(u)


def _overlaps(a, da, b, db):
    """区間 [a, a+da) と [b, b+db) が重なるか（dur=0 のカットは点。同じ秒の点どうしも重なり）"""
    if a == b:
        return True
    return a < b + db and b < a + da


# --- 組み立て役 ---

class GeoMap:
    """geomap() が返す組み立て役。要素を積んで build() で動画 Object にする。

    時刻 at・until・land はすべて build() で作る動画の先頭を 0 とした秒（float だけ）。
    メソッドは自分を返す（build を除く）。
    """

    def __init__(self, p, pal, font_spec, basemap):
        self._p = p
        self._pal = pal
        self._font_spec = font_spec
        self._basemap = basemap
        self._shapes = []
        self._events = []
        self._zooms = []
        self._legend = None

    def __repr__(self):
        kinds = {}
        for e in self._events:
            kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
        if self._zooms:
            kinds["zoom"] = len(self._zooms)
        return f"GeoMap({self._p['W']}x{self._p['H']}, 幅 {self._p['km']:.0f}km, 要素={kinds})"

    def shapes(self, path, *, key, borders=True):
        """GeoJSON の多角形を、属性 key の値の名前で region() から引けるようにする。

        path: GeoJSON（FeatureCollection か Feature。Polygon / MultiPolygon だけを読む）。
          fetch naturalearth で取ったものなど。見つからなければ FileNotFoundError。
        key: 名前にする属性（'iso_3166_2' など。値は文字列にして使う。同じ値の地物は1つの地域）。
        borders: True は全部の地物の境界を細い線で描く（塗りの上・経路の下）。
        """
        fn = "geomap.shapes"
        p = _file_path(fn, "path", path)
        if not isinstance(key, str) or not key:
            raise ValueError(f"{fn}: key は属性の名前（文字列）で指定してください: {key!r}")
        if not isinstance(borders, bool):
            raise ValueError(f"{fn}: borders は True / False で指定してください: {borders!r}")
        sha, feats = _read_geojson(fn, p)
        if not feats:
            raise ValueError(f"{fn}: {os.path.basename(p)} に多角形（Polygon / MultiPolygon）がありません")
        attrs = sorted({k for props, _r in feats for k in props})
        if not any(key in props for props, _r in feats):
            raise ValueError(f"{fn}: 属性 '{key}' はどの地物にもありません（ある属性: {', '.join(attrs)}）"
                             f"{_suggest_hint(key, attrs)}")
        names = {}
        for k, (props, _r) in enumerate(feats):
            if props.get(key) is None:
                continue
            names.setdefault(str(props[key]), []).append(k)
        self._shapes.append({"path": p, "sha": sha, "key": key, "borders": borders,
                             "names": names})
        return self

    def _find(self, fn, name):
        if not self._shapes:
            raise ValueError(f"{fn}: 先に shapes() で形の GeoJSON を渡してください")
        hits = [k for k, sh in enumerate(self._shapes) if name in sh["names"]]
        if not hits:
            cands = sorted({n for sh in self._shapes for n in sh["names"]})
            raise ValueError(f"{fn}: '{name}' はどの shapes にもありません"
                             f"（key={self._shapes[0]['key']!r}）{_suggest_hint(name, cands)}")
        if len(hits) > 1:
            raise ValueError(f"{fn}: '{name}' が複数の shapes にあります（どちらか1つにしてください）")
        return hits[0]

    def _color(self, fn, color):
        return tuple(int(v) for v in fk.color(fn, color, self._pal))

    def _legend_text(self, fn, legend):
        if legend is None:
            return None
        return _text(fn, "legend", legend)

    def region(self, name, at=0, *, color, dur=0.5, legend=None):
        """shapes の名前 name の地域を、at〜at+dur 秒で color に塗る（前の色から変わる）。

        color: 図の色の名前・色の表記・(r, g, b[, a])。None は塗りを消す。
        同じ名前を後で呼ぶと塗り替え（at の順。同じ at は呼んだ順）。
        legend: 凡例に出す字（legend() を呼んだときだけ出る）。
        """
        fn = "geomap.region"
        if not isinstance(name, str) or not name:
            raise ValueError(f"{fn}: name は shapes の key の値（文字列）で指定してください: {name!r}")
        sh = self._find(fn, name)
        at = fk.sec(fn, "at", at)
        dur = fk.dur(fn, "dur", dur, zero=True)
        rgba = None if color is None else self._color(fn, color)
        legend = self._legend_text(fn, legend)
        if legend is not None and rgba is None:
            raise ValueError(f"{fn}: color=None（消す）には legend を付けられません")
        self._events.append({"kind": "region", "name": name, "shape": sh, "t": at, "dur": dur,
                             "color": None if rgba is None else list(rgba), "legend": legend})
        return self

    def route(self, pts, at=0, *, dur=1.0, draw="trace", head=None, legend=None, color="accent",
              width=3):
        """点 [(緯度, 経度), …]（2点以上）を結ぶ経路。点の間は大円。

        draw: 'trace'（大円の道のりに比例して先が進む。ease_in_out_cubic）/ 'fade'（丸ごと現れる）。
        head: 矢じりの大きさ px（None は無し）。color・width: 線の色と太さ px。
        legend: 凡例に出す字。
        """
        fn = "geomap.route"
        if not isinstance(pts, (tuple, list)) or len(pts) < 2:
            raise ValueError(f"{fn}: pts は (緯度, 経度) の2点以上の並びで指定してください: {pts!r}")
        cs = [_coord(fn, f"pts[{k}]", p) for k, p in enumerate(pts)]
        at = fk.sec(fn, "at", at)
        dur = fk.dur(fn, "dur", dur, zero=True)
        _require_choice(fn, "draw", draw, _DRAWS)
        if head is not None:
            head = float(_require_number(fn, "head", head, 2, 200))
        width = float(_require_number(fn, "width", width, 0.5, 64))
        rgba = self._color(fn, color)
        legend = self._legend_text(fn, legend)
        self._events.append({"kind": "route", "pts": [list(c) for c in cs], "t": at, "dur": dur,
                             "draw": draw, "head": head, "color": list(rgba), "width": width,
                             "legend": legend})
        return self

    def label(self, coord, text, at=0, *, until=None):
        """coord（(緯度, 経度)）に点・引き出し線・板つきの字の札を出す（at から 0.25 秒で現れ、
        until から 0.25 秒で消える。None は最後まで）。置く側は build のときに、止まっている
        視点ごとに決める（点がキャンバスの外の視点では出さない）。"""
        fn = "geomap.label"
        c = _coord(fn, "coord", coord)
        text = _text(fn, "text", text)
        at = fk.sec(fn, "at", at)
        until = fk.sec(fn, "until", until, none=True)
        if until is not None and until <= at:
            raise ValueError(f"{fn}: until（{until:g}）は at（{at:g}）より後にしてください")
        self._events.append({"kind": "label", "coord": list(c), "text": text, "t": at,
                             "until": until})
        return self

    def legend(self, corner="br", at=0):
        """凡例を corner（'tl'・'tr'・'bl'・'br'）の隅に出す。行は現れる秒の順（同じ秒は
        呼んだ順。同じ種類・字・色は1行。塗りと経路は別の行）。1つの地図に1回だけ。板の高さは出ている
        行に合わせて伸びる。"""
        fn = "geomap.legend"
        _require_choice(fn, "corner", corner, _CORNERS)
        at = fk.sec(fn, "at", at)
        if self._legend is not None:
            raise ValueError(f"{fn}: legend は1つの地図に1回だけです")
        self._legend = {"corner": corner, "t": at}
        return self

    def zoom(self, view, at=None, *, land=None, dur=1.0, easing="ease_in_out_cubic"):
        """at 秒から dur 秒で、視点を view へ動かす（寄る・引く・横へ動く）。

        view: (南, 西, 北, 東) か ((緯度, 経度), 幅km)（geomap の view と同じ。幅は 8000km まで）。
        at / land: 動き始める秒 / 着く秒（片方でよい。validate._require_span）。land だけ →
          at = land − dur（負は ValueError）。両方 → dur = land − at（dur を 1.0 以外にして
          食い違えば ValueError）。どちらも無ければ at=0。
        dur: 動くのにかける秒（0 は at のコマで切り替わるカット）。
        easing: 動きの速さの変化（イージングの名前・関数・Expr。None は等速）。
        縮尺は等比で、中心は 1/R の変化に比例して動く。線・字の大きさは画面で一定。
        zoom は区間が重ならないように順に積む。
        """
        fn = "geomap.zoom"
        p = self._p
        center, R = _resolve_view(fn, view, p["W"], p["H"])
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
        self._zooms.append({"center": [center[0], center[1]], "R": R, "t": at, "dur": dur,
                            "easing": key, "_f": f})
        return self

    # -- 組み立て --

    def _zoom_list(self):
        return sorted(self._zooms, key=lambda z: z["t"])

    def _legend_rows(self):
        """凡例の行 [{"kind", "color", "text", "t", "width"}]（同じ字・色・種類は1行）。並びは行が
        現れる秒の順（同じ秒は呼んだ順。板が伸びる向きに順に現れ、行が入れ替わらない）"""
        rows = []
        index = {}
        for ev in self._events:
            if ev.get("legend") is None:
                continue
            k = (ev["kind"], tuple(ev["color"]), ev["legend"])
            if k in index:
                rows[index[k]]["t"] = min(rows[index[k]]["t"], ev["t"])
                continue
            index[k] = len(rows)
            rows.append({"kind": ev["kind"], "color": list(ev["color"]), "text": ev["legend"],
                         "t": ev["t"], "width": ev.get("width")})
        lt = self._legend["t"] if self._legend is not None else 0.0
        order = sorted(range(len(rows)), key=lambda k: (max(lt, rows[k]["t"]), k))
        return [rows[k] for k in order]

    def _used(self):
        """描くのに使う shapes と、その番号へ詰め直した出来事の写し。

        borders=False で、どの region からも引かない shapes は描かないので、鍵（params・files）にも
        描画役にも渡さない（同一出力なら同一鍵）。
        """
        keep = [k for k, sh in enumerate(self._shapes)
                if sh["borders"] or any(ev["kind"] == "region" and ev["shape"] == k
                                        for ev in self._events)]
        remap = {k: i for i, k in enumerate(keep)}
        events = [dict(ev, shape=remap[ev["shape"]]) if ev["kind"] == "region" else dict(ev)
                  for ev in self._events]
        return [self._shapes[k] for k in keep], events

    def _end_time(self, rows):
        end = 0.0
        for ev in self._events:
            k = ev["kind"]
            if k in ("region", "route"):
                end = max(end, ev["t"] + ev["dur"])
            elif k == "label":
                end = max(end, ev["t"] + _LABEL_FADE)
                if ev["until"] is not None:
                    end = max(end, ev["until"] + _LABEL_FADE)
        for z in self._zooms:
            end = max(end, z["t"] + z["dur"])
            if z["dur"] > 0 and any(ev["kind"] == "label" for ev in self._events):
                end = max(end, z["t"] + z["dur"] + _LABEL_FADE)
        if self._legend is not None:
            lt = self._legend["t"]
            end = max(end, lt + _LEGEND_FADE)
            for r in rows:
                end = max(end, max(lt, r["t"]) + _LEGEND_FADE)
        return end

    def _label_fmt(self, size):
        fs = self._font_spec
        return dict(size=size, font=fs["font"], weight=fs["weight"])

    def _sprites(self, rows):
        """札の板（fk.plate）と凡例の字（fk.label・縁取りつき）"""
        p = self._p
        labels = {}
        for k, ev in enumerate(self._events):
            if ev["kind"] == "label":
                labels[k] = fk.plate("geomap.label", ev["text"], **self._label_fmt(p["label_size"]))
        legend = []
        if self._legend is not None:
            ls = max(8, int(round(p["label_size"] * 0.8)))
            for r in rows:
                legend.append(fk.label("geomap.legend", r["text"], color=tuple(self._pal["fg"]),
                                       border=max(2, int(round(ls / 10.0))),
                                       border_color="black", **self._label_fmt(ls)))
        return labels, legend

    def _legend_layout(self, rows, sprites):
        """凡例の板の箱（全部の行が出たとき）と、各行の (見本の箱, 字の左上, 行の下端)"""
        if self._legend is None:
            return None
        if not rows:
            raise ValueError("geomap.build: legend() を呼びましたが、legend= を付けた要素がありません")
        p = self._p
        ls = max(8, int(round(p["label_size"] * 0.8)))
        sw = int(round(ls * 1.6))
        gap = int(round(ls * 0.5))
        pad = _LEGEND_PAD
        row_h = [int(round(ls * 1.4)) for _sp in sprites]
        inner_w = sw + gap + max(sp.w for sp in sprites)
        bw = inner_w + 2 * pad
        bh = sum(row_h) + 2 * pad
        W, H = p["W"], p["H"]
        corner = self._legend["corner"]
        x0 = _LEGEND_MARGIN if corner[1] == "l" else W - _LEGEND_MARGIN - bw
        y0 = _LEGEND_MARGIN if corner[0] == "t" else H - _LEGEND_MARGIN - bh
        out = []
        y = y0 + pad
        for r, sp, rh in zip(rows, sprites, row_h):
            cy = y + rh / 2.0
            if r["kind"] == "region":
                s = int(round(ls * 0.75))
                sbox = (x0 + pad + (sw - s) / 2.0, cy - s / 2.0, x0 + pad + (sw + s) / 2.0, cy + s / 2.0)
            else:
                sbox = (x0 + pad, cy, x0 + pad + sw, cy)
            out.append((sbox, (x0 + pad + sw + gap, int(round(cy - sp.h / 2.0))), y, rh))
            y += rh
        return {"box": (x0, y0, x0 + bw, y0 + bh), "rows": out, "pad": pad,
                "bottom": corner[0] == "b"}

    def _params(self, shapes, events_used):
        p = self._p
        used = {"panel"}
        if self._basemap[0] is not None:
            used |= {"dim", "line"}
        if any(sh["borders"] for sh in shapes):
            used.add("line")
        if any(ev["kind"] == "label" for ev in events_used) or self._legend is not None:
            used |= {"fg", "line"}
        events = []
        for ev in events_used:
            ev = {k: v for k, v in ev.items() if v is not None or k in ("color",)}
            if self._legend is None:
                # legend() を呼ばない地図は凡例を描かないので、legend= の字は鍵に入れない
                ev.pop("legend", None)
            events.append(ev)
        params = {
            "size": [p["W"], p["H"]], "center": list(p["center"]), "R": p["R"],
            "basemap": self._basemap[0] if self._basemap[0] is not None else False,
            "basemap_sha": self._basemap[2],
            "shapes": [{"sha": sh["sha"], "key": sh["key"], "borders": sh["borders"]}
                       for sh in shapes],
            "colors": {k: list(self._pal[k]) for k in sorted(used)},
            "events": events,
        }
        if any(ev["kind"] == "label" for ev in events_used) or self._legend is not None:
            params["label_size"] = p["label_size"]
        if self._legend is not None:
            params["legend"] = dict(self._legend)
        if self._zooms:
            params["zooms"] = [{k: v for k, v in z.items() if k != "_f"} for z in self._zoom_list()]
        return params

    def _place_labels(self, np, views, legend, label_sprites):
        """止まっている視点ごとの札の置き場所 [{札の番号: {"side", "box", "point", "end"} か None}]"""
        p = self._p
        W, H = p["W"], p["H"]
        lab_idx = [k for k, ev in enumerate(self._events) if ev["kind"] == "label"]
        out = []
        for center, R in views:
            proj = _Proj(center, R, W, H)
            placed = {k: None for k in lab_idx}
            show = []
            for k in lab_idx:
                q = proj.xy_vis(*self._events[k]["coord"])
                if q is not None and 0.0 <= q[0] <= W and 0.0 <= q[1] <= H:
                    show.append((k, q))
            if show:
                obstacles = []
                for ev in self._events:
                    if ev["kind"] == "route":
                        xy, _f, _tot = _route_geom(np, proj, [tuple(c) for c in ev["pts"]])
                        for run in _runs(np, xy, W, H, _CLIP_MARGIN):
                            obstacles.append([(float(a), float(b)) for a, b in run])
                if legend is not None:
                    obstacles.append(legend["box"])
                b = _LABEL_BOUNDS
                res = fk.place_callouts([q for _k, q in show], [label_sprites[k] for k, _q in show],
                                        obstacles, (b, b, W - b, H - b), gap=_LABEL_GAP)
                for (k, pt), r in zip(show, res):
                    sp = label_sprites[k]
                    bx = math.floor(r["box"][0] + 0.5)
                    by = math.floor(r["box"][1] + 0.5)
                    box = (bx, by, bx + sp.w, by + sp.h)
                    mids = [(box[0], (box[1] + box[3]) / 2.0), ((box[0] + box[2]) / 2.0, box[1]),
                            (box[2], (box[1] + box[3]) / 2.0), ((box[0] + box[2]) / 2.0, box[3])]
                    m = min(range(4), key=lambda j: (math.hypot(mids[j][0] - pt[0],
                                                                mids[j][1] - pt[1]), j))
                    placed[k] = {"side": r["side"], "box": box, "point": pt, "end": mids[m]}
            out.append(placed)
        return lab_idx, out

    def build(self, duration=None):
        """積んだ要素の地図を、1本の動画 Object にする（framekit.build）。

        duration: 秒。省略時は最後の要素が出終わるまで（要素が無ければ1コマ）。
        戻り値の Object の obj.figure に次が付く:
          figure.xy(coord, t=0)  … (緯度, 経度) の t 秒のキャンバスの (x, y) px（w > 0 の裏側は None）
          figure.view           … 最初の視点 ((中心の緯度, 経度), 幅km)
          figure.view_at(t)     … t 秒の視点 ((中心の緯度, 経度), 幅km)
          figure.size           … キャンバスの (幅, 高さ)
          figure.labels         … 札ごとの {"text", "side", "box", "point", "views"}（最初の視点の
                                  置き場所。"views" は止まっている視点ごとの置き場所。出さない視点は
                                  None）
          figure.legend_box     … 凡例の板の箱（全部の行が出たとき。無ければ None）
        札は part（'label1'…。at は現れ終わる秒、until は消え始める秒。rect は板の箱で、zoom の
        無い地図だけ）、凡例は part 'legend' で p.audit() へ申告する。図の尺の中で一度も描かれない
        札・凡例と、どの視点でも点がキャンバスの外の札は申告せず、警告する（annotate と同じ）。
        """
        fn = "geomap.build"
        p = self._p
        fps = _resolve_fps(fn, None)
        fps_frac = _fps_fraction(fps)
        rows = self._legend_rows()
        label_sprites, legend_sprites = self._sprites(rows)
        legend = self._legend_layout(rows, legend_sprites)
        if duration is None:
            end = self._end_time(rows)
            e = Fraction(repr(end)) * fps_frac
            n_frames = math.ceil(e) + 1 if e > 0 else 1
        else:
            total = fk.dur(fn, "duration", duration)
            n_frames = fk.n_frames_for(total, fps_frac)
        np = fk.need(fn).np
        zooms = self._zoom_list()
        view0 = (tuple(p["center"]), p["R"])
        views = [view0] + [(tuple(z["center"]), z["R"]) for z in zooms]
        lab_idx, placed = self._place_labels(np, views, legend, label_sprites)
        shapes, events_used = self._used()
        spec = {
            "W": p["W"], "H": p["H"], "view0": view0, "zooms": zooms, "pal": dict(self._pal),
            "basemap": self._basemap, "shapes": [dict(sh) for sh in shapes],
            "events": json.loads(json.dumps(events_used)), "placed": placed,
            "legend": legend, "legend_t": None if self._legend is None else self._legend["t"],
            "legend_rows": rows,
        }
        draw = fk.renderer_draw(lambda: _Renderer(spec, label_sprites, legend_sprites),
                                n_frames, fps_frac)
        W, H = p["W"], p["H"]

        def view_of(t):
            c, R = _view_at(view0, zooms, t)
            return ((c[0], c[1]), p["km"] if (c, R) == view0 else W / R * _EARTH_KM)

        def xy(coord, t=0):
            c = _coord("figure.xy", "coord", coord)
            t = fk.sec("figure.xy", "t", t)
            center, R = _view_at(view0, zooms, t)
            return _Proj(center, R, W, H).xy_vis(*c)

        def view_at(t):
            return view_of(fk.sec("figure.view_at", "t", t))

        def first_place(k):
            for pl in placed:
                if pl[k] is not None:
                    return pl[k]
            return None
        lab_info = []
        for k in lab_idx:
            pl0 = placed[0][k]
            lab_info.append({"text": self._events[k]["text"],
                             "side": None if pl0 is None else pl0["side"],
                             "box": None if pl0 is None else pl0["box"],
                             "point": None if pl0 is None else pl0["point"],
                             "views": [None if pl[k] is None else
                                       {key: pl[k][key] for key in ("side", "box", "point")}
                                       for pl in placed]})
        info = SimpleNamespace(
            xy=xy, view=((view0[0][0], view0[0][1]), p["km"]), view_at=view_at, size=(W, H),
            labels=lab_info, legend_box=None if legend is None else legend["box"])
        sprites_all = [label_sprites[k] for k in lab_idx] + list(legend_sprites)
        end_s = float(Fraction(n_frames) / fps_frac)
        proj_ = current_project()
        shown = []
        parts = []
        for n, k in enumerate(lab_idx, 1):
            ev = self._events[k]
            if first_place(k) is None:
                _warn(proj_, f"geomap.label: 札 {n}（{ev['text']!r}）の点はどの視点でもキャンバスの"
                             f"外なので描かれません")
                continue
            if not _drawn(ev["t"], ev["until"], n_frames, fps_frac):
                _warn(proj_, f"geomap.label: 札 {n}（{ev['text']!r}）は図の尺（{end_s:g} 秒）の中で"
                             f"一度も出ないので描かれません（at を前へずらすか build(duration=) を"
                             f"延ばしてください）")
                continue
            shown.append(label_sprites[k])
            d = dict(name=f"label{n}", at=ev["t"] + _LABEL_FADE, text=ev["text"],
                     size=label_sprites[k].meta["size"])
            if not zooms:
                d["rect"] = placed[0][k]["box"]
            if ev["until"] is not None:
                d["until"] = ev["until"]
            parts.append(d)
        if legend is not None:
            if _drawn(self._legend["t"], None, n_frames, fps_frac):
                shown.extend(legend_sprites)
                parts.append(dict(name="legend", rect=legend["box"],
                                  at=max([self._legend["t"]] + [r["t"] for r in rows]) + _LEGEND_FADE,
                                  text=" / ".join(r["text"] for r in rows),
                                  size=legend_sprites[0].meta["size"]))
            else:
                _warn(proj_, f"geomap.legend: 凡例は図の尺（{end_s:g} 秒）の中で一度も出ないので"
                             f"描かれません（at を前へずらすか build(duration=) を延ばしてください）")
        text = fk.text_meta(shown, width=W, height=H) if shown else None
        files = [sh["path"] for sh in shapes]
        if self._basemap[1] is not None:
            files.append(self._basemap[1])
        return fk.build(fn, kind="geomap", ver=_GEOMAP_VER, params=self._params(shapes, events_used),
                        draw=draw, n_frames=n_frames, size=(W, H), fps=fps, fonts=sprites_all,
                        files=files, text=text, info=info, parts=parts or None)


def _drawn(t0, t1, n_frames, fps_frac):
    """at=t0 から現れ、t1（None は最後まで）から _LABEL_FADE 秒で消える物が、描くコマ
    （i / fps 秒、i < n_frames）のどれかで見えるか（_Renderer._fade と同じ境目: t > t0 で現れる）"""
    i = math.floor(Fraction(repr(float(t0))) * fps_frac) + 1
    while i < n_frames and float(Fraction(i) / fps_frac) <= t0:
        i += 1
    if i >= n_frames:
        return False
    return t1 is None or float(Fraction(i) / fps_frac) < t1 + _LABEL_FADE


# --- 描画 ---

def _prem(np, rgba, alpha=1.0):
    r, g, b, a = rgba
    a = a / 255.0 * alpha
    return np.array([r / 255.0 * a, g / 255.0 * a, b / 255.0 * a, a], np.float32)


def _region_paint(np, evs, t):
    """地域の出来事（at の順）の t 秒の塗り（事前乗算の4つ組）。無ければ None"""
    def value(k, t):
        if k < 0:
            return np.zeros(4, np.float32)
        ev = evs[k]
        if t < ev["t"]:
            return value(k - 1, t)
        prev = value(k - 1, ev["t"])
        new = np.zeros(4, np.float32) if ev["color"] is None else _prem(np, ev["color"])
        if ev["dur"] <= 0 or t >= ev["t"] + ev["dur"] - _DONE_EPS:
            return new
        u = fk.clamp01((t - ev["t"]) / ev["dur"])
        return (prev * (1.0 - u) + new * u).astype(np.float32)
    v = value(len(evs) - 1, t)
    if float(v[3]) <= 0.0:
        return None
    return v


_POOL = None
_BAND_PX = 1 << 18          # これより広い窓は行の帯に分けて並べて描く（numpy の演算は GIL を手放す）


def _pool():
    """描画の手伝いの thread の溜まり（帯ごとの画素の演算を並べる。結果は帯の分け方に依らない）"""
    global _POOL
    if _POOL is None:
        from concurrent.futures import ThreadPoolExecutor
        _POOL = ThreadPoolExecutor(max_workers=max(1, min(8, os.cpu_count() or 1)),
                                   thread_name_prefix="geomap")
    return _POOL


def _bands(win):
    """窓を行の帯に分ける（広い窓だけ）"""
    x0, y0, x1, y1 = win
    n = (x1 - x0) * (y1 - y0) // _BAND_PX
    if n < 2:
        return [win]
    n = min(n, 8)
    edges = [y0 + (y1 - y0) * k // n for k in range(n + 1)]
    return [(x0, a, x1, b) for a, b in zip(edges, edges[1:]) if b > a]


def _flat_of(kind, key, polys):
    """折れ線の並びの連結（fk.memo。key は内容の SHA-256 と種類）"""
    np = fk.need("geomap").np
    return fk.memo("geomap_flat", [kind] + list(key), lambda: _flat(np, polys()))


class _Renderer:
    """コマを描く（fk.renderer_draw が持つ）。視点ごとに下地・境界の層を作り、塗りの状態が
    変わったときは変わった地域の箱だけを描き直す。"""

    def __init__(self, spec, label_sprites, legend_sprites):
        d = fk.need("geomap")
        self.np = d.np
        self.spec = spec
        self.label_sprites = label_sprites
        self.legend_sprites = legend_sprites
        self.zooms = spec["zooms"]
        self.data = None
        self.geo = None          # (視点, 形と層)
        self.map = None          # (視点, 塗りの状態, 層)
        self.route_xy = (None, {})
        self.buf = None
        self.bufs = []
        self.opaque = spec["pal"]["panel"][3] == 255
        self.nch = 3 if self.opaque else 4
        self.last_sig = None
        self.last = None
        # 地域の出来事（名前ごと。at の順、同じ at は呼んだ順）
        regions = {}
        for k, ev in enumerate(spec["events"]):
            if ev["kind"] == "region":
                regions.setdefault(ev["name"], []).append((ev["t"], k, ev))
        self.regions = {n: [e for _t, _k, e in sorted(v, key=lambda x: (x[0], x[1]))]
                        for n, v in regions.items()}
        self.region_order = sorted(self.regions, key=lambda n: min(
            k for k, ev in enumerate(spec["events"]) if ev["kind"] == "region" and ev["name"] == n))

    # -- 形の準備 --

    def _load(self):
        """下地と shapes の（経度, 緯度）の連結（視点に依らない。1回だけ）"""
        if self.data is not None:
            return self.data
        spec = self.spec
        kind, path, _sig = spec["basemap"]
        data = {"land": None, "solid": None, "other": None, "shapes": []}
        if kind == "bundled":
            svg = _read_svgeo(path)
            sha = svg["sha"]
            data["land"] = _flat_of("land", [sha], lambda: svg["land"])
            data["solid"] = _flat_of("solid", [sha], lambda: [
                ln for ln, c in svg["borders"] if c.startswith("International")])
            data["other"] = _flat_of("other", [sha], lambda: [
                ln for ln, c in svg["borders"] if not c.startswith("International")])
        elif kind is not None:
            sha, feats = _read_geojson("geomap", path)
            data["land"] = _flat_of("geojson", [sha], lambda: [r for _p, rs in feats for r in rs])
        for sh in spec["shapes"]:
            sha, feats = _read_geojson("geomap", sh["path"])
            flat = _flat_of("geojson", [sha], lambda: [r for _p, rs in feats for r in rs])
            feat_of = self.np.repeat(self.np.arange(len(feats)),
                                     [len(rs) for _p, rs in feats])[flat["ids"]]
            data["shapes"].append((flat, feat_of))
        self.data = data
        return data

    def _bufs(self, n):
        """線の被覆率を集める全面の層（(H·W,) の float32。_take が 0 に戻す）を n 枚"""
        np = self.np
        W, H = self.spec["W"], self.spec["H"]
        while len(self.bufs) < n:
            self.bufs.append(np.zeros(H * W, np.float32))
        return self.bufs[:n]

    def _geom(self, view):
        """視点 view の画面の形と、下地（海・陸・海岸線・国境）の平面 (4, H, W) と shapes の境界の線。

        陸・国境・shapes はそれぞれ別の層に集めるので、並べて求めてから順に重ねる（結果は同じ）"""
        if self.geo is not None and self.geo[0] == view:
            return self.geo[1]
        np = self.np
        spec = self.spec
        W, H = spec["W"], spec["H"]
        pal = spec["pal"]
        proj = _Proj(view[0], view[1], W, H)
        tol = _tol(view[1])
        data = self._load()
        b_land, b_border, b_top = self._bufs(3)
        pool = _pool()

        def land():
            P, st, ln, _rid = _screen_rings(np, proj, data["land"], tol, W, H)
            C, cs, cl = _closed(np, P, st, ln)
            C, cs, cl = _runs_many(np, C, cs, cl, W, H, _CLIP_MARGIN)
            _stroke_into(np, b_land, W, H, C, cs, cl, _COAST_W)
            return (P, st, ln), _take(np, b_land)

        def borders():
            _stroke_into(np, b_border, W, H, *_screen_lines(np, proj, data["solid"], tol, W, H),
                         _BORDER_W)
            _stroke_into(np, b_border, W, H, *_screen_lines(np, proj, data["other"], tol, W, H),
                         _BORDER_W, dash=_BORDER_DASH)
            return _take(np, b_border)

        def shapes():
            feats = []
            any_top = False
            for (flat, feat_of), sh in zip(data["shapes"], spec["shapes"]):
                P, st, ln, rid = _screen_rings(np, proj, flat, tol, W, H)
                feats.append((P, st, ln, feat_of[rid]))
                if sh["borders"] and len(st):
                    C, cs, cl = _closed(np, P, st, ln)
                    C, cs, cl = _runs_many(np, C, cs, cl, W, H, _CLIP_MARGIN)
                    _stroke_into(np, b_top, W, H, C, cs, cl, _SHAPE_W)
                    any_top = True
            return feats, (_take(np, b_top) if any_top else None)
        f_land = pool.submit(land) if data["land"] is not None else None
        f_border = pool.submit(borders) if data["solid"] is not None else None
        f_shapes = pool.submit(shapes)
        base = np.empty((4, H, W), np.float32)
        p0 = _prem(np, pal["panel"])
        nch = self.nch
        if nch == 3:
            base[3].fill(1.0)
        if f_land is not None:
            (P, st, ln), coast = f_land.result()
            cov = _fill_cov_flat(np, P, st, ln, 0, 0, W, H)
            col = _prem(np, pal["dim"])
            d = col - p0 * col[3]

            def plane(ch):
                np.multiply(cov, d[ch], out=base[ch])
                base[ch] += p0[ch]
            list(pool.map(plane, range(nch)))
            _planes_paint(np, base, *coast, pal["line"], _COAST_A, nch)
            if f_border is not None:
                _planes_paint(np, base, *f_border.result(), pal["line"], _BORDER_A, nch)
        else:
            for ch in range(nch):
                base[ch].fill(p0[ch])
        base.flags.writeable = False
        feats, top = f_shapes.result()
        g = {"proj": proj, "base": base, "top": top, "feats": feats, "gcov": {}}
        self.geo = (view, g)
        return g

    def _group_cov(self, g, members):
        """地域の組 members（同じ塗りの地域の名前の並び）の合併の被覆率 (x0, y0, cov)。
        視点ごとに最初に使うときに1回だけ求める（どの窓から描いても同じ値を使う）"""
        if members not in g["gcov"]:
            g["gcov"][members] = self._group_cov_calc(g, members)
        return g["gcov"][members]

    def _group_cov_calc(self, g, members):
        np = self.np
        W, H = self.spec["W"], self.spec["H"]
        parts = []
        for name in members:
            ev = self.regions[name][0]
            sh = self.spec["shapes"][ev["shape"]]
            P, st, ln, feat = g["feats"][ev["shape"]]
            sel = np.flatnonzero(np.isin(feat, sh["names"][name]))
            if len(sel):
                parts.append(_gather(np, P, st, ln, sel))
        res = None
        if parts:
            Q = np.concatenate([q for q, _s, _l in parts])
            ql = np.concatenate([l for _q, _s, l in parts])
            qs = np.cumsum(ql) - ql
            x0 = max(0, int(math.floor(Q[:, 0].min())))
            y0 = max(0, int(math.floor(Q[:, 1].min())))
            x1 = min(W, int(math.ceil(Q[:, 0].max())) + 1)
            y1 = min(H, int(math.ceil(Q[:, 1].max())) + 1)
            if x1 > x0 and y1 > y0:
                res = (x0, y0, _fill_cov_flat(np, Q, qs, ql, x0, y0, x1 - x0, y1 - y0))
        return res

    def _compose(self, g, out, groups, win):
        """_compose_band を、広い窓は行の帯に分けて並べて行う（組の被覆率は先に1回だけ求める）"""
        todo = [members for members, _P in groups if members not in g["gcov"]]
        if len(todo) > 1:
            for members, res in zip(todo, _pool().map(lambda m: self._group_cov_calc(g, m), todo)):
                g["gcov"][members] = res
        for members, _P in groups:
            self._group_cov(g, members)
        bands = _bands(win)
        if len(bands) == 1:
            self._compose_band(g, out, groups, win)
        else:
            list(_pool().map(lambda b: self._compose_band(g, out, groups, b), bands))

    def _compose_band(self, g, out, groups, win):
        """窓 win=(x0, y0, x1, y1) の中の地図の平面 out (4, H, W) を、下地 → 地域の塗り → 境界で
        描き直す。塗りは組ごとの被覆率 c と事前乗算の色 P の和 Σ c·P（被覆率の和が 1 を超える画素は
        割って 1 にそろえる）を、下地の上に over で重ねる（隣り合う地域の境目に下地がにじまない）。
        どの式も画素ごとの numpy の演算なので、窓の大きさに依らず全面を描いたのと同じ画素になる。"""
        np = self.np
        wx0, wy0, wx1, wy1 = win
        if wx1 <= wx0 or wy1 <= wy0:
            return
        b = g["base"][:, wy0:wy1, wx0:wx1]
        o = out[:, wy0:wy1, wx0:wx1]
        L = S = None
        for members, P in groups:
            c = self._group_cov(g, members)
            if c is None:
                continue
            x0, y0, cov = c
            h, w = cov.shape
            ax0, ay0 = max(x0, wx0), max(y0, wy0)
            ax1, ay1 = min(x0 + w, wx1), min(y0 + h, wy1)
            if ax1 <= ax0 or ay1 <= ay0:
                continue
            if L is None:
                L = np.zeros((4, wy1 - wy0, wx1 - wx0), np.float32)
                S = np.zeros((wy1 - wy0, wx1 - wx0), np.float32)
            cc = cov[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0]
            ys, xs = slice(ay0 - wy0, ay1 - wy0), slice(ax0 - wx0, ax1 - wx0)
            for ch in range(4):
                L[ch, ys, xs] += cc * P[ch]
            S[ys, xs] += cc
        nch = self.nch
        if L is None:
            o[:nch] = b[:nch]
        else:
            m = np.flatnonzero(S > np.float32(1.0))
            if len(m):
                inv = np.float32(1.0) / S.ravel()[m]
                for ch in range(4):
                    Lf = L[ch].reshape(-1)
                    Lf[m] *= inv
            keep = np.float32(1.0) - L[3]
            for ch in range(nch):
                np.multiply(b[ch], keep, out=o[ch])
                o[ch] += L[ch]
        if g["top"] is not None:
            idx, val = g["top"]
            W = self.spec["W"]
            if win != (0, 0, W, self.spec["H"]):
                sel = _in_window(np, idx, W, win)
                idx, val = idx[sel], val[sel]
            _planes_paint(np, out, idx, val, self.spec["pal"]["line"], _SHAPE_A, nch)

    def _groups(self, paints):
        """塗りの状態 → 同じ塗りの地域の組 ((名前の並び), 事前乗算の色) の並び（最初の地域の順）。
        色は小数 6 けたへ丸めた値（コマの署名と同じ。同じ署名のコマは同じ画素）"""
        np = self.np
        by = {}
        for name, P in paints:
            key = tuple(round(float(v), 6) for v in P)
            by.setdefault(key, []).append(name)
        return tuple((tuple(names), key) for key, names in by.items()), {
            key: np.array(key, np.float32) for key in by}

    def _map_layer(self, view, paints):
        """下地 + 地域の塗り + 境界の層（(H, W, 4) の事前乗算）。同じ視点で塗りだけが変わったときは、
        変わった組の箱だけを描き直す（箱の中は全部の組を下地から重ね直すので、全面を描いたのと
        同じ画素）"""
        np = self.np
        cv2 = fk.need("geomap").cv2
        g = self._geom(view)
        groups, cols = self._groups(paints)
        if self.map is not None and self.map[0] == view and self.map[1] == groups:
            return self.map[3]
        W, H = self.spec["W"], self.spec["H"]
        gl = [(members, cols[key]) for members, key in groups]
        if self.map is not None and self.map[0] == view:
            _v, old, out, inter = self.map
            inter.flags.writeable = True
            wins = []
            for members, _key in sorted(set(old) ^ set(groups)):
                c = self._group_cov(g, members)
                if c is not None:
                    x0, y0, cov = c
                    win = (x0, y0, x0 + cov.shape[1], y0 + cov.shape[0])
                    if win not in wins:
                        wins.append(win)
            for x0, y0, x1, y1 in wins:
                self._compose(g, out, gl, (x0, y0, x1, y1))
                inter[y0:y1, x0:x1] = np.moveaxis(out[:, y0:y1, x0:x1], 0, -1)
        else:
            out = np.empty((4, H, W), np.float32)
            if self.nch == 3:
                out[3].fill(1.0)
            self._compose(g, out, gl, (0, 0, W, H))
            inter = cv2.merge([out[0], out[1], out[2], out[3]])
        inter.flags.writeable = False
        self.map = (view, groups, out, inter)
        return inter

    # -- 1コマ --

    def _route_state(self, ev, t):
        if t < ev["t"]:
            return 0.0
        if ev["dur"] <= 0 or t >= ev["t"] + ev["dur"] - _DONE_EPS:
            return 1.0
        u = fk.clamp01((t - ev["t"]) / ev["dur"])
        return round(_ease(u), 9) if ev["draw"] == "trace" else round(u, 9)

    def _fade(self, t, t0, t1=None):
        a = fk.clamp01((t - t0) / _LABEL_FADE) if t >= t0 else 0.0
        if t1 is not None and t >= t1:
            a *= 1.0 - fk.clamp01((t - t1) / _LABEL_FADE)
        return round(a, 9)

    def _routes(self, view):
        """視点ごとの経路の画面の折れ線（使うときに求める）"""
        if self.route_xy[0] != view:
            self.route_xy = (view, {})
        return self.route_xy[1]

    def frame(self, t):
        np = self.np
        spec = self.spec
        view = _view_at(spec["view0"], self.zooms, t)
        paints = []
        for name in self.region_order:
            P = _region_paint(np, self.regions[name], t)
            if P is not None:
                paints.append((name, P))
        rstate = [(k, self._route_state(ev, t)) for k, ev in enumerate(spec["events"])
                  if ev["kind"] == "route"]
        rest = _rest_index(self.zooms, t)
        zf = _zoom_label_alpha(self.zooms, t)
        moving = False
        if rest < len(self.zooms):
            z = self.zooms[rest]
            moving = z["dur"] > 0.0 and z["t"] < t < z["t"] + z["dur"] - _DONE_EPS
        lstate = []
        proj = None
        for k, ev in enumerate(spec["events"]):
            if ev["kind"] != "label":
                continue
            pl = spec["placed"][rest][k]
            a = 0.0 if pl is None else round(self._fade(t, ev["t"], ev["until"]) * zf, 9)
            off = (0.0, 0.0)
            if a > 0 and moving:
                if proj is None:
                    proj = _Proj(view[0], view[1], spec["W"], spec["H"])
                q = proj.xy_vis(*ev["coord"])
                if q is None:
                    a = 0.0
                else:
                    off = (round(q[0] - pl["point"][0], 6), round(q[1] - pl["point"][1], 6))
            lstate.append((k, a, off))
        gstate = None
        if spec["legend"] is not None:
            lt = spec["legend_t"]
            ga = round(fk.clamp01((t - lt) / _LEGEND_FADE), 9) if t >= lt else 0.0
            rows = tuple(round(fk.clamp01((t - max(lt, r["t"])) / _LEGEND_FADE), 9)
                         if t >= max(lt, r["t"]) else 0.0 for r in spec["legend_rows"])
            gstate = (ga, rows)
        sig = (view, tuple((n, tuple(round(float(v), 6) for v in P)) for n, P in paints),
               tuple(rstate), tuple(lstate), gstate)
        if sig == self.last_sig:
            return self.last
        dst = self._map_layer(view, paints).copy()
        g = self.geo[1]
        for k, e in rstate:
            if e > 0:
                cache = self._routes(view)
                if k not in cache:
                    ev = spec["events"][k]
                    cache[k] = _route_geom(np, g["proj"], [tuple(c) for c in ev["pts"]])[:2]
                self._draw_route(dst, g["proj"], spec["events"][k], cache[k], e)
        for k, a, off in lstate:
            if a > 0:
                self._draw_label(dst, spec["placed"][rest][k], k, a, off)
        if gstate is not None and gstate[0] > 0:
            self._draw_legend(dst, gstate)
        if self.opaque:
            # 不透明の海の上の絵は全面で α = 1（丸めの誤差だけ）なので、事前乗算のまま 8bit へ
            out = fk.need("geomap").cv2.convertScaleAbs(dst, alpha=255.0)
            out[..., 3] = 255
        else:
            out = fk.to_rgba8(dst)
        out.flags.writeable = False
        self.last_sig, self.last = sig, out
        return out

    def _draw_route(self, dst, proj, ev, geom, e):
        np = self.np
        xy, frac = geom
        rgba = tuple(ev["color"])
        width = ev["width"]
        W, H = self.spec["W"], self.spec["H"]
        pts = xy
        # 軸と矢じりは不透明の色で1枚の層に描き、最後に α（色の α と fade の進み具合）を掛けて
        # 重ねる（軸と矢じりの重なる所が二重に濃くならない）
        col = rgba[:3] + (255,)
        alpha = rgba[3] / 255.0
        if ev["draw"] == "fade":
            alpha *= e
            e_draw = 1.0
        else:
            e_draw = e
        if e_draw < 1.0:
            k = int(np.searchsorted(frac, e_draw, side="right"))
            lat, lon = _route_point(np, proj, [tuple(c) for c in ev["pts"]], e_draw)
            tip = np.array(self._near(proj, pts[k - 1], proj.xy(lat, lon)))
            pts = np.vstack([pts[:k], tip[None, :]])
        if len(pts) < 2:
            return
        strokes = []     # 層へ描く (折れ線の run の並び, 三角形か None)
        head = ev.get("head")
        if head:
            path = [(float(a), float(b)) for a, b in pts]
            total = sum(math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in zip(path, path[1:]))
            # 描いた長さが矢じりより短い間は、矢じりを描いた長さまで縮める（向きが定まらない点で描かない）
            head = min(head, total)
        if head and head >= 1.0:
            tip = path[-1]
            # 先端の向き: 先端から head だけ戻った点から先端へ（細かい折れ線の揺れを拾わない）
            back = fk.cut_path(path, max(0.0, total - head))[-1]
            dx, dy = tip[0] - back[0], tip[1] - back[1]
            L = math.hypot(dx, dy)
            if L > 1e-9:
                dx, dy = dx / L, dy / L
                bx, by = tip[0] - dx * head, tip[1] - dy * head
                hw = head * 0.55
                tri = [tip, (bx - dy * hw, by + dx * hw), (bx + dy * hw, by - dx * hw)]
                shaft = fk.cut_path(path, max(0.0, total - head * 0.5))
                runs = []
                if len(shaft) >= 2:
                    runs = _runs(np, np.asarray(shaft, np.float64), W, H, _CLIP_MARGIN + width)
                strokes = (runs, tri)
        if not strokes:
            strokes = (_runs(np, pts, W, H, _CLIP_MARGIN + width), None)
        self._route_layer(dst, strokes, col, width, alpha)

    def _route_layer(self, dst, strokes, col, width, alpha):
        """経路の軸（run の並び）と矢じり（三角形）の被覆率を最大で1枚にまとめ、色の α を掛けて
        dst へ重ねる（軸と矢じりの重なる所が二重に濃くならない）"""
        np = self.np
        runs, tri = strokes
        if alpha <= 0:
            return
        H, W = dst.shape[:2]
        if self.buf is None:
            self.buf = np.zeros(H * W, np.float32)
        runs = [np.asarray(r, np.float64) for r in runs if len(r) >= 2]
        if runs:
            ln = np.array([len(r) for r in runs], np.int64)
            _stroke_into(np, self.buf, W, H, np.concatenate(runs), np.cumsum(ln) - ln, ln, width)
        if tri is not None:
            T = np.asarray(tri, np.float64)
            x0 = max(0, int(math.floor(float(T[:, 0].min()))) - 2)
            y0 = max(0, int(math.floor(float(T[:, 1].min()))) - 2)
            x1 = min(W, int(math.ceil(float(T[:, 0].max()))) + 2)
            y1 = min(H, int(math.ceil(float(T[:, 1].max()))) + 2)
            if x1 > x0 and y1 > y0:
                layer = fk.canvas(x1 - x0, y1 - y0)
                fk.polygon(layer, [(a - x0, b - y0) for a, b in tri], (255, 255, 255, 255))
                iy, ix = np.nonzero(layer[..., 3] > 0.0)
                np.maximum.at(self.buf, (iy + y0) * W + ix + x0, layer[iy, ix, 3])
        idx, val = _take(np, self.buf)
        if not len(idx):
            return
        c = (val * np.float32(alpha))[:, None]
        colv = np.array([col[0] / 255.0, col[1] / 255.0, col[2] / 255.0, 1.0], np.float32)
        d = dst.reshape(-1, 4)
        d[idx] = d[idx] * (np.float32(1.0) - c) + c * colv

    def _near(self, proj, prev, xy):
        """経度 360° の写しのうち prev に近いもの（日付変更線の近くの先端。w = 0 のときだけ）"""
        per = proj.lon_period
        if per is None:
            return xy
        x, y = xy
        best = min((x + s * per for s in (-1, 0, 1)), key=lambda v: abs(v - prev[0]))
        return (best, y)

    def _draw_label(self, dst, pl, k, a, off):
        pal = self.spec["pal"]
        ox, oy = off
        x, y = pl["point"][0] + ox, pl["point"][1] + oy
        ex, ey = pl["end"][0] + ox, pl["end"][1] + oy
        fg = pal["fg"]
        fk.polyline(dst, [(x, y), (ex, ey)], fg[:3] + (int(round(fg[3] * a * 0.9)),), _LEADER_W,
                    cap="round")
        fk.circle(dst, (x, y), _POINT_R + 1.5, pal["panel"][:3] + (int(round(255 * a)),))
        fk.circle(dst, (x, y), _POINT_R, fg[:3] + (int(round(fg[3] * a)),))
        sp = self.label_sprites[k]
        fk.blit(dst, sp, pl["box"][0] + ox, pl["box"][1] + oy, alpha=a)

    def _draw_legend(self, dst, gstate):
        """凡例。板の高さは出ている行に合わせる: 下の縁 = 一番下の出ている行の上端 + 行の高さ × 現れ方
        + 余白。行は全部の行が出たときの位置のまま別の層に描き、板の内側で切ってから重ねる（現れ
        かけの行は伸びる板の縁から少しずつ見える）。下の隅は板の下の縁を隅に付けたまま上へ伸ばす"""
        np = self.np
        lg = self.spec["legend"]
        pal = self.spec["pal"]
        ga, rows = gstate
        bottom = None
        for (_sbox, _txy, ry, rh), a in zip(lg["rows"], rows):
            if a > 0:
                bottom = max(bottom or 0.0, ry + rh * a)
        if bottom is None:
            return
        x0, y0, x1, yb = lg["box"]
        y1 = round(bottom + lg["pad"], 6)
        dy = round(yb - y1, 6) if lg["bottom"] else 0.0
        panel = pal["panel"]
        fk.rect(dst, (x0, y0 + dy, x1, y1 + dy), panel[:3] + (int(round(235 * ga)),), radius=8)
        line = pal["line"]
        fk.rect(dst, (x0 + 0.5, y0 + dy + 0.5, x1 - 0.5, y1 + dy - 0.5),
                line[:3] + (int(round(line[3] * 0.6 * ga)),), width=1, radius=8)
        lay = fk.canvas(int(x1 - x0), int(math.ceil(yb - y0)))
        for (sbox, (tx, ty), _ry, _rh), r, a, sp in zip(lg["rows"], self.spec["legend_rows"], rows,
                                                         self.legend_sprites):
            a = a * ga
            if a <= 0:
                continue
            col = tuple(r["color"])
            c = col[:3] + (int(round(col[3] * a)),)
            if r["kind"] == "region":
                fk.rect(lay, (sbox[0] - x0, sbox[1] - y0, sbox[2] - x0, sbox[3] - y0), c, radius=2)
            else:
                fk.polyline(lay, [(sbox[0] - x0, sbox[1] - y0), (sbox[2] - x0, sbox[1] - y0)], c,
                            min(float(r["width"]), 8.0), cap="round")
            fk.blit(lay, sp, tx - x0, ty - y0, alpha=a)
        # 板の内側（縁の線の内側）で切る。端数の行は覆う割合を掛ける
        cut = y1 - 1.0 - y0
        k = int(math.floor(cut))
        if k < lay.shape[0]:
            if k >= 0:
                lay[k] *= np.float32(cut - k)
            lay[max(0, k + 1):] = 0.0
        fk.over(dst, lay, x0, y0 + dy)

# --- 公開の入口 ---

def geomap(view, *, size=None, basemap=True, colors=None, font=None, weight=None, label_size=32):
    """地図（平面）の組み立て役を返す（build() で動画にする）。

    view: (南, 西, 北, 東)（度。西 > 東 は日付変更線をまたぐ。範囲が画面に収まる）か
      ((緯度, 経度), 幅km)（その点が真ん中・画面の幅が 幅km）。幅は 8000km まで、緯度は ±85° まで。
      幅 1500km からは正射を混ぜ、4000km 以上は正射（globe の ortho と同じ形）になる。
    size: (幅, 高さ) px。None は Project の寸法。
    basemap: True（既定。同梱の陸と国境 = Natural Earth 1:50m。パブリックドメイン。出典は
      data/NOTICE.md）/ GeoJSON のパス（その多角形を陸として塗る）/ False（下地なし。海の色だけ）。
    colors: 図の色の名前の差し替え（framekit の fg / accent / muted / line / dim / panel。
      海は panel、陸は dim、海岸線・国境・境界は line、札と凡例の字は fg）。
    font / weight / label_size: 札と凡例の字の書体・太さ（可変フォントの wght）・札の字の大きさ px
      （凡例の字は 0.8 倍）。

    要素（at・until・land は図の頭からの秒。メソッドは自分を返す）:
      m.shapes(path, key=, borders=True)                       GeoJSON の多角形を名前で引けるようにする
      m.region(name, at=0, color=, dur=0.5, legend=None)       地域を塗る（color=None で消す）
      m.route(pts, at=0, dur=1.0, draw="trace", head=None, legend=None, color="accent", width=3)
      m.label(coord, text, at=0, until=None)                   点・引き出し線・板つきの字
      m.legend(corner="br", at=0)                              凡例（legend= を付けた要素）
      m.zoom(view, at=None, land=None, dur=1.0, easing="ease_in_out_cubic")  視点を動かす
      obj = m.build(duration=None)   → obj.figure.xy(coord, t=0)・view・view_at(t)・size・labels
    """
    fn = "geomap"
    if size is None:
        proj = current_project()
        size = (proj.width, proj.height) if proj else (1920, 1080)
    W, H = _resolve_size(fn, size)
    if W > _SIZE_MAX or H > _SIZE_MAX or W < 16 or H < 16:
        raise ValueError(f"{fn}: size は 16〜{_SIZE_MAX} px にしてください: {size!r}")
    center, R = _resolve_view(fn, view, W, H)
    if basemap is True:
        bm = ("bundled", _BASEMAP, "ne_50m")
    elif basemap is False:
        bm = (None, None, None)
    elif isinstance(basemap, (str, os.PathLike)):
        path = _file_path(fn, "basemap", basemap)
        sha, feats = _read_geojson(fn, path)
        if not feats:
            raise ValueError(f"{fn}: basemap の GeoJSON に多角形（Polygon / MultiPolygon）がありません: {path}")
        bm = ("geojson", path, sha)
    else:
        raise ValueError(f"{fn}: basemap は True（同梱の陸と国境）・GeoJSON のパス・False で"
                         f"指定してください: {basemap!r}")
    pal = fk.palette(fn, colors)
    if font is not None and not isinstance(font, (str, os.PathLike)):
        raise ValueError(f"{fn}: font はフォントファイルのパスで指定してください: {font!r}")
    label_size = float(_require_number(fn, "label_size", label_size, 8, 400))
    p = {"W": W, "H": H, "center": center, "R": R, "km": W / R * _EARTH_KM,
         "label_size": label_size}
    font_spec = {"font": os.fspath(font) if font is not None else None, "weight": weight}
    return GeoMap(p, pal, font_spec, bm)
