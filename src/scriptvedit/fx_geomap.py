# -*- coding: utf-8 -*-
"""地図（平面）: geomap()

範囲を切った地域の地図に、地域の塗り（region）・経路（route）・札（label）・凡例（legend）を
図の頭からの秒で出し入れし、build() で1本の動画にする（framekit.build。frames() と同じ
qtrle・alpha つきの .mov。time() で尺より長く出すと最後のコマが残る）。

    m = geomap(view=(30, 128, 46, 146))                     # (南, 西, 北, 東) か ((緯度, 経度), 幅km)
    m.shapes(asset("geo/admin1.geojson"), key="iso_3166_2")  # 県の形（fetch naturalearth で取る）
    m.region("JP-28", at=1.0, color="accent", legend="領地")
    m.route([(34.7, 135.5), (35.7, 139.7)], at=2.0, dur=2.0, head=14, legend="道のり")
    m.label((35.7, 139.7), "江戸", at=4.0)
    m.legend("br", at=1.0)
    obj = m.build()
    obj.figure.xy((35.7, 139.7))                            # キャンバスの px

座標はすべて (緯度, 経度) の度（北緯・東経が正）。GeoJSON の中だけは GeoJSON の約束どおり
(経度, 緯度)。

投影
----
中心で縮尺を合わせた Web メルカトル（緯度 ±85° で切る）: x = W/2 + k·(λ − λ0)、
y = H/2 − k·(M(φ) − M(φ0))、M(φ) = ln tan(π/4 + φ/2)、k = R·cos φ0。R は「地球の半径の px」
（中心で 1 ラジアンの弧が R px）で、幅 km = 画面の幅 px ÷ R × 6371。
- view=(南, 西, 北, 東): 中心の経度は西と東の真ん中（西 > 東 は日付変更線をまたぐ）、中心の緯度は
  M(南) と M(北) の真ん中。範囲が画面に収まる最大の縮尺にする（縦横の余りは真ん中に寄せる）。
- view=((緯度, 経度), 幅km): その点が真ん中、画面の幅が 幅km。
幅は 8000km まで（超えると ValueError）。幅の広い所で正射と混ぜるのは後の段（map M2）で、
投影の関数（_Proj）は混ぜの重み w を足せる形にしてある（いまは w = 0 のメルカトルだけ）。

下地（basemap）
---------------
True（既定）は同梱の陸と国境（Natural Earth 1:50m。パブリックドメイン。data/NOTICE.md）、
GeoJSON のパスはその多角形を陸として塗る（国境は無し）、False は下地なし（海の色だけ）。
海は図の色 panel（キャンバス全面。透明にしたければ colors={"panel": (0, 0, 0, 0)}）、陸は dim、
海岸線と国境は line の細い線（国境の「係争中・未確定・管理ライン」の種類は破線）。

絵の重なり（下から）: 下地（海・陸・海岸線・国境）→ 地域の塗り → shapes の境界 → 経路 → 点 → 札 → 凡例。
線の太さ・字の大きさは画面の px で一定（キャンバスの寸法では変えない）。

形の扱い（中の作り）
--------------------
- 読み込みは fk.memo（同梱のデータは内容の SHA-256、GeoJSON も同じ）。投影・単純化は描画役が
  最初のコマで1回だけ行う（dry_run では draw を呼ばないので、重い処理は走らない）。
- 単純化は Douglas–Peucker。許容は「縮尺の段（√2 倍ごと）で 0.5px」: R を √2 の累乗へ切り上げた
  R' で 0.5px、いまの縮尺では 0.5·R/R' ≦ 0.5px（zoom で縮尺が動いても同じ段は同じ形になる）。
- 塗り（陸・地域）は画素の正方形が多角形に入る面積（箱フィルタの被覆率）を、辺を画素の格子で
  切った小片の符号つき面積の累積で正確に求める（_fill_cov。framekit の polygon は頂点の多い
  形で重いので使わない。外側と穴は向きを揃えて巻き数の和で決める）。
- 線（海岸線・国境・境界）は framekit.polyline。画面の外の線分は先に除く（_runs）。
  重なった線が二重に濃くならないよう、不透明の色で1枚の層に描いてから色の α を掛ける。
- 動かない下地・境界の層は1回だけ描き、地域の塗りの状態が変わったときだけ塗りを重ね直す
  （fk.layer_cache）。何も変わらないコマは前のコマを返す。順に描いたコマと単独で描いたコマは
  画素まで同じ（層は状態だけで決まる）。

時刻（図の頭からの秒。T1・T2・T19: アンカー名・Cue は受けない。語へは Cue − Cue）
--------------------------------------------------------------------------------
- region(name, at, color=, dur=0.5): at〜at+dur で前の色から color へ（事前乗算の線形の補間）。
  color=None は消す。同じ名前を後で呼ぶと塗り替え（at の順。同じ at は呼んだ順）。
- route(pts, at, dur=1.0, draw="trace"): trace は大円の道のり（km）に比例して先が進む
  （ease_in_out_cubic）。fade は丸ごと dur 秒で現れる。head=矢じりの大きさ px。
- label(coord, text, at, until=None): 0.25 秒で現れ、until から 0.25 秒で消える。
- legend(corner, at): 板が 0.3 秒で現れ、各行は legend= を付けた要素が出る秒（と at の遅い方）から
  0.3 秒で現れる。行は legend= を付けた要素の呼んだ順（同じ種類・字・色は1行）。

札の置き場所は build のとき、framekit.place_callouts で決める（点・引き出し線・板つきの字
fk.plate。経路と凡例を避け、先に呼んだ札が優先。キャンバスの内側 8px に収める）。

重さ（実測は docs と tests/test_fx_geomap.py の計時。1920×1080・同梱の陸と国境・県境つき）:
最初のコマで下地と境界の層を作る（1〜2 秒）。その後の動くコマは、実物の県境（47 地域）で
中央値 約 130ms、塗りが毎コマ変わる間は最大 160ms 前後（塗りの層を毎回全部描き直す。全面の
uint8 への変換が約 35ms）。何も変わらないコマは前のコマを返す。

鍵（framekit.build）: 寸法・投影（中心と R）・下地（同梱のデータ・GeoJSON の内容指紋は files=）・
shapes（内容の SHA-256 の先頭 16 桁・key・borders）・出来事（呼んだ順。色は解いた RGBA）・
使う図の色・札の大きさ・字の絵の署名（fonts=）・描画の版 _GEOMAP_VER。配置・単純化・投影の
混ぜ方は鍵に入らないので、変えたら版を上げる。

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
from scriptvedit.validate import _require_choice, _require_number
from scriptvedit.warn import _warn


# --- 定数 ---

# 描画の版。描き方（投影・単純化・塗り・線・札の置き方・凡例）を変えたら上げる（鍵に入る）
_GEOMAP_VER = "2"

# 同梱の陸と国境（basemap=True）: Natural Earth 1:50m（パブリックドメイン。出典と利用条件は
# data/NOTICE.md と .svgeo のヘッダ。作り直しは scripts/make_geo_data.py）
_BASEMAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data",
                        "ne_50m_land_borders.svgeo")
_SVGEO_MAGIC = b"SVGEO1\n"

_EARTH_KM = 6371.0
_WIDTH_MAX_KM = 8000.0
_WIDTH_MIN_KM = 1.0
_LAT_MAX = 85.0
_SIZE_MAX = 8192
_CORNERS = ("tl", "tr", "bl", "br")
_DRAWS = ("trace", "fade")
_SIMPLIFY_PX = 0.5
_CLIP_MARGIN = 8.0          # 線を画面の外で切るときの余白 px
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
    lon0 = ((w + e) / 2.0 + 180.0) % 360.0 - 180.0
    m_s, m_n = _merc(s), _merc(n)
    m0 = (m_s + m_n) / 2.0
    lat0 = math.degrees(math.atan(math.sinh(m0)))
    k = min(W / math.radians(e - w), H / (m_n - m_s))
    R = k / math.cos(math.radians(lat0))
    km = W / R * _EARTH_KM
    if km > _WIDTH_MAX_KM:
        raise ValueError(f"{fn}: view の範囲が広すぎます（画面の幅が {km:.0f}km。"
                         f"{_WIDTH_MAX_KM:g}km まで。もっと広い所は globe で描いてください）")
    return (lat0, lon0), R


# --- 投影 ---

class _Proj:
    """中心で縮尺を合わせた Web メルカトル（緯度 ±85° で切る）。

    M2 で幅の広い所の正射を混ぜるときは、ここに重み w を足す（いまは w = 0 だけ）。
    """

    def __init__(self, center, R, W, H):
        self.lat0, self.lon0 = center
        self.R = R
        self.W, self.H = W, H
        self.k = R * math.cos(math.radians(self.lat0))
        self.m0 = _merc(self.lat0)

    def xy(self, lat, lon):
        """1点 (緯度, 経度) → (x, y)（経度は中心から ±180° に折り返す）"""
        dl = (lon - self.lon0 + 180.0) % 360.0 - 180.0
        return (self.W / 2.0 + self.k * math.radians(dl),
                self.H / 2.0 - self.k * (_merc(lat) - self.m0))

    def arr(self, np, lonlat, unwrap=True):
        """(n, 2) の (経度, 緯度) → (n, 2) の (x, y)。unwrap=True は最初の点だけ中心から ±180° に
        折り返し、その後は前の点から続ける（環・線が日付変更線で千切れない）"""
        lon = lonlat[:, 0]
        lat = np.clip(lonlat[:, 1], -_LAT_MAX, _LAT_MAX)
        dl = lon - self.lon0
        if unwrap and len(dl):
            d = np.diff(dl)
            d = (d + 180.0) % 360.0 - 180.0
            first = (dl[0] + 180.0) % 360.0 - 180.0
            dl = np.concatenate([[first], first + np.cumsum(d)])
        else:
            dl = (dl + 180.0) % 360.0 - 180.0
        x = self.W / 2.0 + self.k * np.radians(dl)
        phi = np.radians(lat)
        y = self.H / 2.0 - self.k * (np.log(np.tan(np.pi / 4 + phi / 2)) - self.m0)
        return np.stack([x, y], axis=1)

    @property
    def lon_period(self):
        """経度 360° の画面の幅 px"""
        return self.k * 2.0 * math.pi


# --- データの読み込み ---

def _read_svgeo(path):
    """.svgeo（scripts/make_geo_data.py の形式）→ {"land": [環（(n,2) の経度・緯度）…],
    "borders": [(線, 種類の名前)…]}。fk.memo で1回だけ読む"""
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
        out = {}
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


# --- 幾何 ---

def _simplify(np, P, tol):
    """Douglas–Peucker（許容 tol px）。最初と最後の点は残す"""
    n = len(P)
    if n <= 2 or tol <= 0:
        return P
    keep = np.zeros(n, bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        a, b = P[i], P[j]
        seg = P[i + 1:j]
        d = b - a
        L = math.hypot(d[0], d[1])
        if L < 1e-12:
            dist = np.hypot(seg[:, 0] - a[0], seg[:, 1] - a[1])
        else:
            dist = np.abs(d[0] * (seg[:, 1] - a[1]) - d[1] * (seg[:, 0] - a[0])) / L
        k = int(np.argmax(dist))
        if dist[k] > tol:
            m = i + 1 + k
            keep[m] = True
            stack.append((i, m))
            stack.append((m, j))
    return P[keep]


def _copies(np, P, period, W, H, margin):
    """経度 360° ずらした写しのうち、画面（＋余白）に掛かるものの並び"""
    out = []
    x0, x1 = float(P[:, 0].min()), float(P[:, 0].max())
    y0, y1 = float(P[:, 1].min()), float(P[:, 1].max())
    if y1 < -margin or y0 > H + margin:
        return out
    for s in (0, -1, 1):
        dx = s * period
        if x1 + dx >= -margin and x0 + dx <= W + margin:
            out.append(P + np.array([dx, 0.0]) if s else P)
    return out


def _runs(np, P, W, H, margin):
    """折れ線を、画面（＋余白）に掛かる線分のひと続きごとの折れ線に切る"""
    if len(P) < 2:
        return []
    a, b = P[:-1], P[1:]
    hit = ((np.maximum(a[:, 0], b[:, 0]) >= -margin) & (np.minimum(a[:, 0], b[:, 0]) <= W + margin)
           & (np.maximum(a[:, 1], b[:, 1]) >= -margin) & (np.minimum(a[:, 1], b[:, 1]) <= H + margin))
    if not hit.any():
        return []
    idx = np.flatnonzero(hit)
    breaks = np.flatnonzero(np.diff(idx) > 1)
    starts = np.concatenate([[idx[0]], idx[breaks + 1]])
    stops = np.concatenate([idx[breaks], [idx[-1]]])
    return [P[s:e + 2] for s, e in zip(starts, stops)]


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
    A_list, B_list = [], []
    for r in rings:
        if len(r) < 3:
            continue
        P = r - np.array([x0, y0], np.float64)
        Q = np.roll(P, -1, axis=0)
        A_list.append(P)
        B_list.append(Q)
    cov = np.zeros((h, w), np.float32)
    if not A_list:
        return cov
    A = np.concatenate(A_list)
    B = np.concatenate(B_list)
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
    acc = np.bincount(row * stride + col, weights=dy * (1.0 - frac), minlength=h * stride)
    acc += np.bincount(row * stride + col + 1, weights=dy * frac, minlength=h * stride)
    acc = acc.reshape(h, stride)
    cov[:] = np.minimum(np.abs(np.cumsum(acc, axis=1)[:, :w]), 1.0)
    return cov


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


# --- 組み立て役 ---

class GeoMap:
    """geomap() が返す組み立て役。要素を積んで build() で動画 Object にする。

    時刻 at・until はすべて build() で作る動画の先頭を 0 とした秒（float だけ）。
    メソッドは自分を返す（build を除く）。
    """

    def __init__(self, p, pal, font_spec, basemap):
        self._p = p
        self._pal = pal
        self._font_spec = font_spec
        self._basemap = basemap
        self._shapes = []
        self._events = []
        self._legend = None

    def __repr__(self):
        kinds = {}
        for e in self._events:
            kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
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
        until から 0.25 秒で消える。None は最後まで）。置く側は build のときに決める。"""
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
        """凡例を corner（'tl'・'tr'・'bl'・'br'）の隅に出す。行は legend= を付けた要素の呼んだ順
        （同じ種類・字・色は1行。塗りと経路は別の行）。1つの地図に1回だけ。"""
        fn = "geomap.legend"
        _require_choice(fn, "corner", corner, _CORNERS)
        at = fk.sec(fn, "at", at)
        if self._legend is not None:
            raise ValueError(f"{fn}: legend は1つの地図に1回だけです")
        self._legend = {"corner": corner, "t": at}
        return self

    # -- 組み立て --

    def _legend_rows(self):
        """凡例の行 [{"kind", "color", "text", "t", "width"}]（呼んだ順。同じ字・色・種類は1行）"""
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
        return rows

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
        """凡例の板の箱と、各行の (見本の箱, 字の左上)"""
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
            out.append((sbox, (x0 + pad + sw + gap, int(round(cy - sp.h / 2.0)))))
            y += rh
        return {"box": (x0, y0, x0 + bw, y0 + bh), "rows": out}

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
        return params

    def build(self, duration=None):
        """積んだ要素の地図を、1本の動画 Object にする（framekit.build）。

        duration: 秒。省略時は最後の要素が出終わるまで（要素が無ければ1コマ）。
        戻り値の Object の obj.figure に次が付く:
          figure.xy(coord, t=0)  … (緯度, 経度) のキャンバスの (x, y) px
          figure.view           … 最初の視点 ((中心の緯度, 経度), 幅km)
          figure.view_at(t)     … t 秒の視点（zoom の無い M1 ではいつも view）
          figure.size           … キャンバスの (幅, 高さ)
          figure.labels         … 札ごとの {"text", "side", "box", "point"}（置いた結果）
          figure.legend_box     … 凡例の板の箱（無ければ None）
        札は part（'label1'…。rect は板の箱、at は現れ終わる秒、until は消え始める秒）、
        凡例は part 'legend' で p.audit() へ申告する。図の尺の中で一度も描かれない札・凡例は
        申告せず、警告する（annotate と同じ）。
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
        proj = _Proj(p["center"], p["R"], p["W"], p["H"])
        # 経路の画面の折れ線（札が避ける）
        routes = {}
        for k, ev in enumerate(self._events):
            if ev["kind"] == "route":
                xy, frac, _tot = _route_geom(np, proj, [tuple(c) for c in ev["pts"]])
                routes[k] = (xy, frac)
        # 札の置き場所
        lab_idx = [k for k, ev in enumerate(self._events) if ev["kind"] == "label"]
        placed = {}
        if lab_idx:
            points = [proj.xy(*self._events[k]["coord"]) for k in lab_idx]
            obstacles = []
            for xy, _f in routes.values():
                for run in _runs(np, xy, p["W"], p["H"], _CLIP_MARGIN):
                    obstacles.append([(float(a), float(b)) for a, b in run])
            if legend is not None:
                obstacles.append(legend["box"])
            b = _LABEL_BOUNDS
            res = fk.place_callouts(points, [label_sprites[k] for k in lab_idx], obstacles,
                                    (b, b, p["W"] - b, p["H"] - b), gap=_LABEL_GAP)
            for k, pt, r in zip(lab_idx, points, res):
                sp = label_sprites[k]
                bx = math.floor(r["box"][0] + 0.5)
                by = math.floor(r["box"][1] + 0.5)
                box = (bx, by, bx + sp.w, by + sp.h)
                mids = [(box[0], (box[1] + box[3]) / 2.0), ((box[0] + box[2]) / 2.0, box[1]),
                        (box[2], (box[1] + box[3]) / 2.0), ((box[0] + box[2]) / 2.0, box[3])]
                m = min(range(4), key=lambda j: (math.hypot(mids[j][0] - pt[0], mids[j][1] - pt[1]), j))
                placed[k] = {"side": r["side"], "box": box, "point": pt, "end": mids[m]}
        shapes, events_used = self._used()
        spec = {
            "W": p["W"], "H": p["H"], "center": p["center"], "R": p["R"], "pal": dict(self._pal),
            "basemap": self._basemap, "shapes": [dict(sh) for sh in shapes],
            "events": json.loads(json.dumps(events_used)), "routes": routes, "placed": placed,
            "legend": legend, "legend_t": None if self._legend is None else self._legend["t"],
            "legend_rows": rows,
        }
        draw = fk.renderer_draw(lambda: _Renderer(spec, label_sprites, legend_sprites),
                                n_frames, fps_frac)
        km = p["km"]
        view = ((p["center"][0], p["center"][1]), km)

        def xy(coord, t=0):
            c = _coord("figure.xy", "coord", coord)
            fk.sec("figure.xy", "t", t)
            return proj.xy(*c)

        def view_at(t):
            fk.sec("figure.view_at", "t", t)
            return view

        info = SimpleNamespace(
            xy=xy, view=view, view_at=view_at, size=(p["W"], p["H"]),
            labels=[{"text": self._events[k]["text"], "side": placed[k]["side"],
                     "box": placed[k]["box"], "point": placed[k]["point"]} for k in lab_idx],
            legend_box=None if legend is None else legend["box"])
        sprites_all = [label_sprites[k] for k in lab_idx] + list(legend_sprites)
        end_s = float(Fraction(n_frames) / fps_frac)
        proj_ = current_project()
        shown = []
        parts = []
        for n, k in enumerate(lab_idx, 1):
            ev = self._events[k]
            if not _drawn(ev["t"], ev["until"], n_frames, fps_frac):
                _warn(proj_, f"geomap.label: 札 {n}（{ev['text']!r}）は図の尺（{end_s:g} 秒）の中で"
                             f"一度も出ないので描かれません（at を前へずらすか build(duration=) を"
                             f"延ばしてください）")
                continue
            shown.append(label_sprites[k])
            d = dict(name=f"label{n}", rect=placed[k]["box"], at=ev["t"] + _LABEL_FADE,
                     text=ev["text"], size=label_sprites[k].meta["size"])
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
        text = fk.text_meta(shown, width=p["W"], height=p["H"]) if shown else None
        files = [sh["path"] for sh in shapes]
        if self._basemap[1] is not None:
            files.append(self._basemap[1])
        return fk.build(fn, kind="geomap", ver=_GEOMAP_VER, params=self._params(shapes, events_used), draw=draw,
                        n_frames=n_frames, size=(p["W"], p["H"]), fps=fps, fonts=sprites_all,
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


class _Renderer:
    """コマを描く（fk.renderer_draw が持つ）。下地・境界の層は最初に1回だけ描く。"""

    def __init__(self, spec, label_sprites, legend_sprites):
        d = fk.need("geomap")
        self.np = d.np
        self.spec = spec
        self.label_sprites = label_sprites
        self.legend_sprites = legend_sprites
        self.proj = _Proj(spec["center"], spec["R"], spec["W"], spec["H"])
        self.static = None
        self.map_cache = fk.layer_cache()
        self.cov = {}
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

    def _tol(self):
        R = self.spec["R"]
        level = math.ceil(math.log(R) / math.log(math.sqrt(2.0)) - 1e-9)
        return _SIMPLIFY_PX * R / (math.sqrt(2.0) ** level)

    def _screen_rings(self, rings):
        """(経度, 緯度) の環 → 画面の環（単純化・経度 360° の写し・画面の外は除く）"""
        np = self.np
        proj = self.proj
        W, H = self.spec["W"], self.spec["H"]
        tol = self._tol()
        out = []
        for r in rings:
            lat0, lat1 = float(r[:, 1].min()), float(r[:, 1].max())
            if lat1 < -_LAT_MAX - 5 or lat0 > _LAT_MAX + 5:
                continue
            P = proj.arr(np, r)
            for Q in _copies(np, P, proj.lon_period, W, H, _CLIP_MARGIN):
                S = _simplify(np, Q, tol)
                if len(S) >= 3:
                    out.append(S)
        return out

    def _screen_lines(self, lines):
        np = self.np
        proj = self.proj
        W, H = self.spec["W"], self.spec["H"]
        tol = self._tol()
        out = []
        for line in lines:
            P = proj.arr(np, line)
            for Q in _copies(np, P, proj.lon_period, W, H, _CLIP_MARGIN):
                S = _simplify(np, Q, tol)
                out.extend(_runs(np, S, W, H, _CLIP_MARGIN))
        return out

    def _stroke_layer(self, dst, paths, rgba, width, alpha, dash=None):
        """paths を不透明の色で1枚の層に描き、α を掛けて dst へ重ねる"""
        np = self.np
        if not paths:
            return
        W, H = self.spec["W"], self.spec["H"]
        layer = fk.canvas(W, H)
        r, g, b, a = rgba
        for P in paths:
            if len(P) >= 2:
                fk.polyline(layer, P, (r, g, b, 255), width, dash=dash, cap="round")
        layer *= np.float32(alpha * a / 255.0)
        fk.over(dst, layer)

    def _prepare(self):
        np = self.np
        spec = self.spec
        W, H = spec["W"], spec["H"]
        pal = spec["pal"]
        kind, path, _sig = spec["basemap"]
        base = fk.canvas(W, H)
        base[...] = _prem(np, pal["panel"])
        if kind is not None:
            if kind == "bundled":
                data = _read_svgeo(path)
                land = data["land"]
                borders = data["borders"]
            else:
                _sha, feats = _read_geojson("geomap", path)
                land = [r for _p, rings in feats for r in rings]
                borders = []
            rings = self._screen_rings(land)
            cov = _fill_cov(np, rings, 0, 0, W, H)
            col = _prem(np, pal["dim"])
            base *= (1.0 - cov[..., None] * col[3])
            base += cov[..., None] * col
            coast = [np.vstack([r, r[:1]]) for r in rings]
            coast = [run for P in coast for run in _runs(np, P, W, H, _CLIP_MARGIN)]
            self._stroke_layer(base, coast, pal["line"], _COAST_W, _COAST_A)
            solid = [ln for ln, c in borders if c.startswith("International")]
            other = [ln for ln, c in borders if not c.startswith("International")]
            self._stroke_layer(base, self._screen_lines(solid), pal["line"], _BORDER_W, _BORDER_A)
            self._stroke_layer(base, self._screen_lines(other), pal["line"], _BORDER_W, _BORDER_A,
                               dash=_BORDER_DASH)
        base.flags.writeable = False
        # shapes の地物の画面の環（地域の塗りと境界で使う）
        self.feat_rings = []
        outlines = []
        for sh in spec["shapes"]:
            _sha, feats = _read_geojson("geomap", sh["path"])
            rings_of = [self._screen_rings(rings) for _p, rings in feats]
            self.feat_rings.append(rings_of)
            if sh["borders"]:
                for rs in rings_of:
                    for r in rs:
                        outlines.extend(_runs(np, np.vstack([r, r[:1]]), W, H, _CLIP_MARGIN))
        top = fk.canvas(W, H)
        self._stroke_layer(top, outlines, pal["line"], _SHAPE_W, _SHAPE_A)
        top.flags.writeable = False
        self.static = (base, top)

    def _region_cov(self, name):
        """地域 name の被覆率 (x0, y0, cov)（最初に使うときに1回だけ求める）"""
        if name in self.cov:
            return self.cov[name]
        np = self.np
        W, H = self.spec["W"], self.spec["H"]
        ev = self.regions[name][0]
        sh = self.spec["shapes"][ev["shape"]]
        rings = [r for k in sh["names"][name] for r in self.feat_rings[ev["shape"]][k]]
        res = None
        if rings:
            allp = np.concatenate(rings)
            x0 = max(0, int(math.floor(allp[:, 0].min())))
            y0 = max(0, int(math.floor(allp[:, 1].min())))
            x1 = min(W, int(math.ceil(allp[:, 0].max())) + 1)
            y1 = min(H, int(math.ceil(allp[:, 1].max())) + 1)
            if x1 > x0 and y1 > y0:
                res = (x0, y0, _fill_cov(np, rings, x0, y0, x1 - x0, y1 - y0))
        self.cov[name] = res
        return res

    def _map_layer(self, paints):
        """下地 + 地域の塗り + 境界の層（塗りの状態 paints が変わったときだけ描き直す）"""
        np = self.np

        def draw():
            base, top = self.static
            dst = base.copy()
            for name, P in paints:
                c = self._region_cov(name)
                if c is None:
                    continue
                x0, y0, cov = c
                h, w = cov.shape
                win = dst[y0:y0 + h, x0:x0 + w]
                cc = cov[..., None]
                win *= (1.0 - cc * P[3])
                win += cc * P
            fk.over(dst, top)
            return dst
        key = tuple((n, tuple(round(float(v), 6) for v in P)) for n, P in paints)
        return self.map_cache(key, draw)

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

    def frame(self, t):
        np = self.np
        spec = self.spec
        paints = []
        for name in self.region_order:
            P = _region_paint(np, self.regions[name], t)
            if P is not None:
                paints.append((name, P))
        rstate = [(k, self._route_state(ev, t)) for k, ev in enumerate(spec["events"])
                  if ev["kind"] == "route"]
        lstate = [(k, self._fade(t, ev["t"], ev["until"])) for k, ev in enumerate(spec["events"])
                  if ev["kind"] == "label"]
        gstate = None
        if spec["legend"] is not None:
            lt = spec["legend_t"]
            ga = round(fk.clamp01((t - lt) / _LEGEND_FADE), 9) if t >= lt else 0.0
            rows = tuple(round(fk.clamp01((t - max(lt, r["t"])) / _LEGEND_FADE), 9)
                         if t >= max(lt, r["t"]) else 0.0 for r in spec["legend_rows"])
            gstate = (ga, rows)
        sig = (tuple((n, tuple(round(float(v), 6) for v in P)) for n, P in paints),
               tuple(rstate), tuple(lstate), gstate)
        if sig == self.last_sig:
            return self.last
        if self.static is None:
            self._prepare()
        dst = self._map_layer(paints).copy()
        for k, e in rstate:
            if e > 0:
                self._draw_route(dst, spec["events"][k], spec["routes"][k], e)
        for k, a in lstate:
            if a > 0:
                self._draw_label(dst, k, a)
        if gstate is not None and gstate[0] > 0:
            self._draw_legend(dst, gstate)
        out = fk.to_rgba8(dst)
        out.flags.writeable = False
        self.last_sig, self.last = sig, out
        return out

    def _draw_route(self, dst, ev, geom, e):
        np = self.np
        xy, frac = geom
        rgba = tuple(ev["color"])
        width = ev["width"]
        W, H = self.spec["W"], self.spec["H"]
        pts = xy
        # 軸と矢じりは不透明の色で1枚の層に描き、最後に α（色の α と fade の進み具合）を掛けて
        # 重ねる（軸と矢じりの重なる所が二重に濃くならない。_stroke_layer と同じ形）
        col = rgba[:3] + (255,)
        alpha = rgba[3] / 255.0
        if ev["draw"] == "fade":
            alpha *= e
            e_draw = 1.0
        else:
            e_draw = e
        if e_draw < 1.0:
            k = int(np.searchsorted(frac, e_draw, side="right"))
            lat, lon = _route_point(np, self.proj, [tuple(c) for c in ev["pts"]], e_draw)
            tip = np.array(self._near(pts[k - 1], self.proj.xy(lat, lon)))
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
        """経路の軸（run の並び）と矢じり（三角形）を、触れる範囲の大きさの層へ不透明の色で描き、
        α を掛けて dst へ重ねる（層の原点は整数の画素なので、ずらしても画素は同じ）"""
        np = self.np
        runs, tri = strokes
        allp = [np.asarray(r, np.float64) for r in runs if len(r) >= 2]
        if tri is not None:
            allp.append(np.asarray(tri, np.float64))
        if not allp or alpha <= 0:
            return
        P = np.concatenate(allp)
        H, W = dst.shape[:2]
        m = width + 3
        x0 = max(0, int(math.floor(float(P[:, 0].min()) - m)))
        y0 = max(0, int(math.floor(float(P[:, 1].min()) - m)))
        x1 = min(W, int(math.ceil(float(P[:, 0].max()) + m)))
        y1 = min(H, int(math.ceil(float(P[:, 1].max()) + m)))
        if x1 <= x0 or y1 <= y0:
            return
        layer = fk.canvas(x1 - x0, y1 - y0)
        off = np.array([x0, y0], np.float64)
        for r in allp[:len(allp) - (tri is not None)]:
            fk.polyline(layer, r - off, col, width, cap="round")
        if tri is not None:
            fk.polygon(layer, [(a - x0, b - y0) for a, b in tri], col)
        if alpha < 1.0:
            layer *= np.float32(alpha)
        fk.over(dst, layer, x0, y0)

    def _near(self, prev, xy):
        """経度 360° の写しのうち prev に近いもの（日付変更線の近くの先端）"""
        per = self.proj.lon_period
        x, y = xy
        best = min((x + s * per for s in (-1, 0, 1)), key=lambda v: abs(v - prev[0]))
        return (best, y)

    def _draw_label(self, dst, k, a):
        pl = self.spec["placed"][k]
        pal = self.spec["pal"]
        x, y = pl["point"]
        ex, ey = pl["end"]
        fg = pal["fg"]
        fk.polyline(dst, [(x, y), (ex, ey)], fg[:3] + (int(round(fg[3] * a * 0.9)),), _LEADER_W,
                    cap="round")
        fk.circle(dst, (x, y), _POINT_R + 1.5, pal["panel"][:3] + (int(round(255 * a)),))
        fk.circle(dst, (x, y), _POINT_R, fg[:3] + (int(round(fg[3] * a)),))
        sp = self.label_sprites[k]
        fk.blit(dst, sp, pl["box"][0], pl["box"][1], alpha=a)

    def _draw_legend(self, dst, gstate):
        lg = self.spec["legend"]
        pal = self.spec["pal"]
        ga, rows = gstate
        x0, y0, x1, y1 = lg["box"]
        panel = pal["panel"]
        fk.rect(dst, (x0, y0, x1, y1), panel[:3] + (int(round(235 * ga)),), radius=8)
        line = pal["line"]
        fk.rect(dst, (x0 + 0.5, y0 + 0.5, x1 - 0.5, y1 - 0.5),
                line[:3] + (int(round(line[3] * 0.6 * ga)),), width=1, radius=8)
        for (sbox, (tx, ty)), r, a, sp in zip(lg["rows"], self.spec["legend_rows"], rows,
                                              self.legend_sprites):
            a = a * ga
            if a <= 0:
                continue
            col = tuple(r["color"])
            c = col[:3] + (int(round(col[3] * a)),)
            if r["kind"] == "region":
                fk.rect(dst, sbox, c, radius=2)
            else:
                fk.polyline(dst, [(sbox[0], sbox[1]), (sbox[2], sbox[1])], c,
                            min(float(r["width"]), 8.0), cap="round")
            fk.blit(dst, sp, tx, ty, alpha=a)


# --- 公開の入口 ---

def geomap(view, *, size=None, basemap=True, colors=None, font=None, weight=None, label_size=32):
    """地図（平面）の組み立て役を返す（build() で動画にする）。

    view: (南, 西, 北, 東)（度。西 > 東 は日付変更線をまたぐ。範囲が画面に収まる）か
      ((緯度, 経度), 幅km)（その点が真ん中・画面の幅が 幅km）。幅は 8000km まで、緯度は ±85° まで。
    size: (幅, 高さ) px。None は Project の寸法。
    basemap: True（既定。同梱の陸と国境 = Natural Earth 1:50m。パブリックドメイン。出典は
      data/NOTICE.md）/ GeoJSON のパス（その多角形を陸として塗る）/ False（下地なし。海の色だけ）。
    colors: 図の色の名前の差し替え（framekit の fg / accent / muted / line / dim / panel。
      海は panel、陸は dim、海岸線・国境・境界は line、札と凡例の字は fg）。
    font / weight / label_size: 札と凡例の字の書体・太さ（可変フォントの wght）・札の字の大きさ px
      （凡例の字は 0.8 倍）。

    要素（at・until は図の頭からの秒。メソッドは自分を返す）:
      m.shapes(path, key=, borders=True)                       GeoJSON の多角形を名前で引けるようにする
      m.region(name, at=0, color=, dur=0.5, legend=None)       地域を塗る（color=None で消す）
      m.route(pts, at=0, dur=1.0, draw="trace", head=None, legend=None, color="accent", width=3)
      m.label(coord, text, at=0, until=None)                   点・引き出し線・板つきの字
      m.legend(corner="br", at=0)                              凡例（legend= を付けた要素）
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
