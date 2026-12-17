# -*- coding: utf-8 -*-
"""svb の純粋な計算（bpy を使わない。標準ライブラリだけ）。

Blender の中の svb.py と、Blender の無い環境のテスト（tests/test_svb_geo.py）が使う。
scriptvedit 本体を import しない（Blender の Python には scriptvedit が入っていない）。

座標の決まり（1 = 1km。x は東、y は北、z は上）:
    「基準の視点の中心で縮尺を合わせた Web メルカトル」
    x = R·cosφ0·(λ − λ0)、y = R·cosφ0·(M(φ) − M(φ0))、M(φ) = ln tan(π/4 + φ/2)、R = 6371
    （φ・λ はラジアン。λ − λ0 は ±180° に折り返す。z = 標高 m ÷ 1000 × z_scale）
単位が km に一致するのは基準の視点の中心の緯度だけ（メルカトルなので、北ほど地面が引き伸ばされる）。

視点は geomap と同じ2つの形 (南, 西, 北, 東) か ((緯度, 経度), 幅km)。中心・幅は fx_geomap の
_resolve_view の w = 0（メルカトルだけ）の場合と同じ式で、幅 1500km を超える視点は ValueError
（geomap が正射を混ぜ始める幅。立体はメルカトルの平面だけで作る）。
"""
import math

EARTH_KM = 6371.0
LAT_MAX = 85.0
WIDTH_MIN_KM = 1.0
WIDTH_MAX_KM = 1500.0
GSI_NODATA = 1 << 23


# --- 値の検証 ---

def _num(fn, name, v, lo=None, hi=None):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{fn}: {name} は数で指定してください: {v!r}")
    v = float(v)
    if not math.isfinite(v):
        raise ValueError(f"{fn}: {name} は有限の数で指定してください: {v!r}")
    if lo is not None and v < lo:
        raise ValueError(f"{fn}: {name} は {lo:g} 以上で指定してください: {v!r}")
    if hi is not None and v > hi:
        raise ValueError(f"{fn}: {name} は {hi:g} 以下で指定してください: {v!r}")
    return v


def wrap(lon):
    """経度を -180〜180 に折り返す"""
    return (lon + 180.0) % 360.0 - 180.0


def coord(fn, name, value):
    """(緯度, 経度) を検証して (緯度, 経度)（経度は -180〜180）にする（fx_geomap._coord と同じ）"""
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError(f"{fn}: {name} は (緯度, 経度) の度で指定してください: {value!r}")
    lat = _num(fn, f"{name} の緯度", value[0], -90, 90)
    lon = _num(fn, f"{name} の経度", value[1], -360, 360)
    return (lat, wrap(lon))


def merc(lat):
    """M(φ) = ln tan(π/4 + φ/2)（φ は度。±85° で切る。fx_geomap._merc と同じ）"""
    phi = math.radians(max(-LAT_MAX, min(LAT_MAX, lat)))
    return math.log(math.tan(math.pi / 4 + phi / 2))


def inv_merc(m):
    return math.degrees(math.atan(math.sinh(m)))


def _is_center_form(view):
    return (isinstance(view, (tuple, list)) and len(view) == 2
            and isinstance(view[0], (tuple, list)))


def _bbox(fn, view):
    """(南, 西, 北, 東) を検証して (南, 西, 北, 東)（東 > 西 に広げた経度）にする"""
    if not isinstance(view, (tuple, list)) or len(view) != 4:
        raise ValueError(f"{fn}: view は (南, 西, 北, 東) か ((緯度, 経度), 幅km) で指定してください: "
                         f"{view!r}")
    s = _num(fn, "view の南", view[0], -LAT_MAX, LAT_MAX)
    w = _num(fn, "view の西", view[1], -180, 180)
    n = _num(fn, "view の北", view[2], -LAT_MAX, LAT_MAX)
    e = _num(fn, "view の東", view[3], -180, 180)
    if not s < n:
        raise ValueError(f"{fn}: view の南（{s:g}）は北（{n:g}）より小さくしてください")
    if w == e:
        raise ValueError(f"{fn}: view の西と東が同じです（西 > 東 は日付変更線をまたぐ範囲）")
    if e < w:
        e += 360.0
    return s, w, n, e


def _check_km(fn, km, what):
    if km > WIDTH_MAX_KM:
        raise ValueError(f"{fn}: {what}（画面の幅が {km:.0f}km。立体は {WIDTH_MAX_KM:g}km まで。"
                         f"もっと広い所は geomap・globe で描いてください）")


def resolve_view(fn, view, W, H):
    """view → ((中心の緯度, 経度), 幅km)。幅km は出力 W×H の画面の幅（中心の緯度で）。

    fx_geomap._resolve_view と同じ式（幅 km = W ÷ R × 6371。R は地球の半径の px）。
    (南, 西, 北, 東) は経度の真ん中・M の真ん中を中心にし、出力の縦横比で4隅がちょうど収まる幅にする。
    """
    W = int(W)
    H = int(H)
    if W <= 0 or H <= 0:
        raise ValueError(f"{fn}: 出力の寸法が正しくありません: {W}x{H}")
    if _is_center_form(view):
        c = coord(fn, "view の中心", view[0])
        if abs(c[0]) > LAT_MAX:
            raise ValueError(f"{fn}: view の中心の緯度は ±{LAT_MAX:g}° の内にしてください: {view!r}")
        km = _num(fn, "view の幅km", view[1], WIDTH_MIN_KM, None)
        _check_km(fn, km, "view の幅が広すぎます")
        return c, km
    s, w, n, e = _bbox(fn, view)
    lon0 = wrap((w + e) / 2.0)
    m_s, m_n = merc(s), merc(n)
    lat0 = inv_merc((m_s + m_n) / 2.0)
    k = min(W / math.radians(e - w), H / (m_n - m_s))
    R = k / math.cos(math.radians(lat0))
    km = W / R * EARTH_KM
    _check_km(fn, km, "view の範囲が広すぎます")
    return (lat0, lon0), km


class Geo:
    """基準の視点（use_view）の座標系。km の座標と、geomap の画面の座標を求める。"""

    def __init__(self, view, W, H, z_scale=1.0, fn="svb.use_view"):
        z_scale = _num(fn, "z_scale", z_scale, 0.0, None)
        (self.lat0, self.lon0), self.km = resolve_view(fn, view, W, H)
        self.W, self.H = int(W), int(H)
        self.z_scale = z_scale
        self.c = EARTH_KM * math.cos(math.radians(self.lat0))   # 1 ラジアンの経度が何 km 単位か
        self.m0 = merc(self.lat0)

    def xy(self, lat, lon):
        """(緯度, 経度) → (x, y)（km 単位。経度は基準の中心から ±180° に折り返す）"""
        return (self.c * math.radians(wrap(lon - self.lon0)),
                self.c * (merc(lat) - self.m0))

    def z(self, elev_m):
        return float(elev_m) / 1000.0 * self.z_scale

    def xyz(self, lat, lon, elev_m=0.0):
        x, y = self.xy(lat, lon)
        return (x, y, self.z(elev_m))

    def latlon(self, x, y):
        """xy の逆"""
        return (inv_merc(y / self.c + self.m0), wrap(self.lon0 + math.degrees(x / self.c)))

    def view_box(self, view, fn="svb.camera_top"):
        """view を撮る真上のカメラの (中心の x, 中心の y, 地面の上の見える幅)（km 単位の座標系で）。

        幅は「geomap の同じ視点の画面の幅」を、この座標系の単位に直したもの（km_V × cosφ0 ÷ cosφV）。
        z = 0 の面の点は、このカメラで geomap の figure.xy と同じ画素に来る（screen_xy と同じ式）。
        """
        (lat, lon), km = resolve_view(fn, view, self.W, self.H)
        cx, cy = self.xy(lat, lon)
        return cx, cy, km * math.cos(math.radians(self.lat0)) / math.cos(math.radians(lat))

    def screen_xy(self, view, lat, lon):
        """geomap(view) の最初のコマの figure.xy と同じ (x, y) px（幅 1500km 以下なので w = 0 のメルカトル）

        fx_geomap._Proj._one の w = 0 の式: x = W/2 + R·cosφV·Δλ、y = H/2 − R·cosφV·(M(φ) − M(φV))、
        R = W ÷ (幅km ÷ 6371)。
        """
        (clat, clon), km = resolve_view("screen_xy", view, self.W, self.H)
        R = self.W / (km / EARTH_KM)
        k = R * math.cos(math.radians(clat))
        return (self.W / 2.0 + k * math.radians(wrap(lon - clon)),
                self.H / 2.0 - k * (merc(lat) - merc(clat)))


# --- ラスタ（DEM・絵）の範囲 ---

def raster_extent(fn, view, wi, hi):
    """メルカトルで等間隔の行（北が 0 行）・経度で等間隔の列の絵が覆う範囲。

    戻り値 (西の経度, 東の経度（> 西）, 北の M, 南の M)。view は (南, 西, 北, 東) か
    ((緯度, 経度), 幅km)（後者は中心を真ん中に、幅km を絵の横幅にし、縦は絵の縦横比で決める）。
    """
    if wi <= 0 or hi <= 0:
        raise ValueError(f"{fn}: 画像の寸法が正しくありません: {wi}x{hi}")
    if _is_center_form(view):
        (lat, lon), km = resolve_view(fn, view, wi, hi)
        dlam = km / (EARTH_KM * math.cos(math.radians(lat)))   # ラジアン
        dm = dlam * hi / wi
        m0 = merc(lat)
        half = math.degrees(dlam) / 2.0
        return (lon - half, lon + half, m0 + dm / 2.0, m0 - dm / 2.0)
    s, w, n, e = _bbox(fn, view)
    return (w, e, merc(n), merc(s))


def pixel_center_lon(extent, wi, j):
    lw, le = extent[0], extent[1]
    return lw + (j + 0.5) / wi * (le - lw)


def pixel_center_m(extent, hi, i):
    mn, ms = extent[2], extent[3]
    return mn - (i + 0.5) / hi * (mn - ms)


def grid_indices(n, step):
    """0, step, 2·step, … と、最後の添字 n − 1（範囲の端まで覆う）"""
    idx = list(range(0, n, step))
    if idx[-1] != n - 1:
        idx.append(n - 1)
    return idx


def default_step(wi, hi, limit=1_000_000):
    """頂点がおよそ limit 以下になる最小の整数の間引き"""
    s = 1
    while len(grid_indices(wi, s)) * len(grid_indices(hi, s)) > limit:
        s += 1
    return s


def decode_gsi(r, g, b):
    """国土地理院の標高 PNG の1画素（8bit の R, G, B）→ 標高 m（欠けは None）

    v = R·65536 + G·256 + B。v < 2^23 → v·0.01 m、v > 2^23 → (v − 2^24)·0.01 m、v = 2^23 → 欠け。
    """
    v = (int(r) << 16) | (int(g) << 8) | int(b)
    if v == GSI_NODATA:
        return None
    if v > GSI_NODATA:
        v -= 1 << 24
    return v * 0.01


def encode_gsi(m):
    """decode_gsi の逆（m は 0.01 m 単位へ四捨五入。None は欠け）。テストと見本の DEM を作るため"""
    if m is None:
        v = GSI_NODATA
    else:
        v = int(round(m * 100.0))
        if not -GSI_NODATA < v < GSI_NODATA:
            raise ValueError(f"encode_gsi: 標高 {m!r} m は符号化できる範囲の外です")
        if v < 0:
            v += 1 << 24
    return ((v >> 16) & 255, (v >> 8) & 255, v & 255)
