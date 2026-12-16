# -*- coding: utf-8 -*-
"""地図のデータの取得（CLI の `fetch`）と、Shapefile（.shp / .dbf）の読み込み。

    python -m scriptvedit fetch naturalearth admin_1_states_provinces --scale 10m \\
        --bbox 24,122,46,146 --where iso_a2=JP --out assets/geo/jp_admin1.geojson

`fetch naturalearth` は Natural Earth（パブリックドメイン）の公式の配布元
（https://naciscdn.org/naturalearth/<scale>/<cultural|physical>/ne_<scale>_<name>.zip）から zip を
1回だけ取り、.shp と .dbf を標準ライブラリだけで読み、範囲（--bbox）に掛かる地物だけを GeoJSON に
書く。横に `<名前>.source.json`（取得元の URL・zip の SHA-256・利用条件・出典・範囲・地物の数）を置く。
geomap の `shapes()` はこの GeoJSON をそのまま読む。

- 手元の zip・.shp を使うときは --src（テストはネットに出ず、手で作った小さな .shp / .dbf を渡す）。
- 形は切らない（範囲に掛かる地物を丸ごと残す。切るのは geomap が視点に合わせて行う）。
- 座標は小数 6 桁（約 0.1m）。属性は .dbf の全部（--fields で絞る）。
- 書き出しは原子的（同じフォルダの一時ファイル → os.replace）。改行は LF。
- 多角形の環は Shapefile の約束（外側が時計回り・穴が反時計回り）で外側と穴に分け、GeoJSON の
  約束（RFC 7946。外側が反時計回り）の向きで書く。穴は、それを含む一番小さい外側へ付ける。

このモジュールは scriptvedit の他のモジュールを import しない（標準ライブラリだけ）。
scripts/make_geo_data.py（同梱の陸と国境の作り直し）も、ここの読み込みを使う。
"""

import hashlib
import io
import json
import math
import os
import struct
import sys
import uuid
import zipfile


# --- 定数 ---

_NE_BASE = "https://naciscdn.org/naturalearth"
_NE_SCALES = ("10m", "50m", "110m")
# physical に分類される Natural Earth のデータの名前（ほかは cultural）
_NE_PHYSICAL = frozenset({
    "land", "ocean", "coastline", "lakes", "lakes_europe", "lakes_north_america",
    "lakes_historic", "lakes_pluvial", "rivers_lake_centerlines", "rivers_europe",
    "rivers_north_america", "rivers_lake_centerlines_scale_rank", "minor_islands",
    "minor_islands_coastline", "reefs", "glaciated_areas", "antarctic_ice_shelves_polys",
    "antarctic_ice_shelves_lines", "playas", "geography_regions_polys",
    "geography_regions_points", "geography_regions_elevation_points",
    "geography_marine_polys", "geographic_lines", "land_scale_rank", "bathymetry_all",
    "graticules_1", "graticules_5", "graticules_10", "graticules_15", "graticules_20",
    "graticules_30", "wgs84_bounding_box",
})
_NE_TERMS = "https://www.naturalearthdata.com/about/terms-of-use/"
_NE_LICENSE = ("Public domain (Natural Earth terms of use: " + _NE_TERMS
               + "). Made with Natural Earth.")
_FETCH_KINDS = ("naturalearth",)

# .shp の形の種類（Z / M つきは XY だけを読む）
_SHP_NULL = 0
_SHP_POINT = (1, 11, 21)
_SHP_POLYLINE = (3, 13, 23)
_SHP_POLYGON = (5, 15, 25)
_SHP_MULTIPOINT = (8, 18, 28)

_COORD_DIGITS = 6


# --- Shapefile の読み込み ---

def read_shp(data, fn="read_shp"):
    """.shp の中身（bytes）→ [{"type": "point"|"line"|"polygon"|None, "box": (西, 南, 東, 北) か None,
    "parts": [[(経度, 緯度), …], …]}, …]（レコードの順。Null の形は type=None・parts=[]）。

    ESRI Shapefile Technical Description（1998）の形式: 100 バイトのヘッダ（ファイル長は 16bit 語の数・
    ビッグエンディアン）、続いてレコード（番号と長さはビッグエンディアン、中身はリトルエンディアン）。
    多角形・折れ線は境界の箱・部分の数・点の数・部分の開始位置・点の列（Z / M はその後ろなので読まない）。
    """
    if len(data) < 100:
        raise ValueError(f"{fn}: .shp が短すぎます（{len(data)} バイト）")
    code, = struct.unpack(">i", data[0:4])
    if code != 9994:
        raise ValueError(f"{fn}: .shp ではありません（ファイルコード {code}）")
    file_len = struct.unpack(">i", data[24:28])[0] * 2
    end = min(file_len, len(data))
    pos = 100
    out = []
    while pos + 8 <= end:
        _num, clen = struct.unpack(">ii", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + clen * 2]
        pos += 8 + clen * 2
        if len(body) < 4 or len(body) < clen * 2:
            raise ValueError(f"{fn}: レコードが途中で切れています（{len(out) + 1} 件目）")
        st, = struct.unpack("<i", body[0:4])
        if st == _SHP_NULL:
            out.append({"type": None, "box": None, "parts": []})
            continue
        if st in _SHP_POINT:
            x, y = struct.unpack("<2d", body[4:20])
            out.append({"type": "point", "box": (x, y, x, y), "parts": [[(x, y)]]})
            continue
        if st in _SHP_MULTIPOINT:
            box = struct.unpack("<4d", body[4:36])
            n, = struct.unpack("<i", body[36:40])
            c = struct.unpack(f"<{2 * n}d", body[40:40 + 16 * n])
            out.append({"type": "point", "box": box,
                        "parts": [[(c[2 * k], c[2 * k + 1])] for k in range(n)]})
            continue
        if st not in _SHP_POLYLINE and st not in _SHP_POLYGON:
            raise ValueError(f"{fn}: 読めない形の種類です（{st}）")
        box = struct.unpack("<4d", body[4:36])
        n_parts, n_points = struct.unpack("<ii", body[36:44])
        if n_parts < 0 or n_points < 0 or 44 + 4 * n_parts + 16 * n_points > len(body):
            raise ValueError(f"{fn}: レコードの部分・点の数が壊れています（{len(out) + 1} 件目）")
        starts = list(struct.unpack(f"<{n_parts}i", body[44:44 + 4 * n_parts]))
        off = 44 + 4 * n_parts
        c = struct.unpack(f"<{2 * n_points}d", body[off:off + 16 * n_points])
        pts = list(zip(c[0::2], c[1::2]))
        parts = []
        for k, s in enumerate(starts):
            e = starts[k + 1] if k + 1 < n_parts else n_points
            if not 0 <= s <= e <= n_points:
                raise ValueError(f"{fn}: 部分の開始位置が壊れています（{len(out) + 1} 件目）")
            parts.append(pts[s:e])
        out.append({"type": "polygon" if st in _SHP_POLYGON else "line", "box": box,
                    "parts": parts})
    return out


def read_dbf(data, encoding="utf-8", fn="read_dbf"):
    """.dbf の中身（bytes）→ (属性の名前の並び, [{名前: 値}, …])。

    dBASE III の形式: 32 バイトのヘッダ（レコード数・ヘッダ長・レコード長）、32 バイトずつの
    属性の定義（名前 11 バイト・型 1 バイト・長さ・小数の桁）、0x0D、レコード（先頭 1 バイトが
    削除の印 '*'）。型 C は文字列（右の空白を除く）、N / F は数（空は None。小数の桁 0 で
    小数点が無ければ int）、L は真偽、ほかは文字列のまま。削除の印の付いたレコードも
    （.shp と並びを揃えるため）読んで返す。
    """
    if len(data) < 33:
        raise ValueError(f"{fn}: .dbf が短すぎます（{len(data)} バイト）")
    n_rec, hlen, rlen = struct.unpack("<IHH", data[4:12])
    fields = []
    i = 32
    while i + 32 <= hlen and data[i] != 0x0D:
        name = data[i:i + 11].split(b"\0")[0].decode("ascii", "replace").strip()
        ftype = chr(data[i + 11])
        flen = data[i + 16]
        fdec = data[i + 17]
        fields.append((name, ftype, flen, fdec))
        i += 32
    if hlen + n_rec * rlen > len(data):
        raise ValueError(f"{fn}: .dbf のレコードが途中で切れています")
    rows = []
    for r in range(n_rec):
        rec = data[hlen + r * rlen:hlen + (r + 1) * rlen]
        pos = 1
        row = {}
        for name, ftype, flen, fdec in fields:
            raw = rec[pos:pos + flen]
            pos += flen
            if ftype in ("N", "F"):
                txt = raw.decode("ascii", "replace").strip().replace("\0", "")
                if not txt or set(txt) <= {"*"}:
                    row[name] = None
                    continue
                try:
                    if fdec == 0 and "." not in txt and "e" not in txt.lower():
                        row[name] = int(txt)
                    else:
                        v = float(txt)
                        row[name] = v if math.isfinite(v) else None
                except ValueError:
                    row[name] = None
            elif ftype == "L":
                ch = raw[:1].decode("ascii", "replace").upper()
                row[name] = True if ch in ("T", "Y") else (False if ch in ("F", "N") else None)
            else:
                row[name] = raw.decode(encoding, "replace").rstrip(" \0")
        rows.append(row)
    return [f[0] for f in fields], rows


def ring_area(ring):
    """環の符号つき面積（経度・緯度の平面。正 = 反時計回り）"""
    a = 0.0
    n = len(ring)
    for k in range(n):
        x0, y0 = ring[k]
        x1, y1 = ring[(k + 1) % n]
        a += x0 * y1 - x1 * y0
    return a / 2.0


def _inside(pt, ring):
    """点が環の内側か（偶奇の規則）"""
    x, y = pt
    inside = False
    n = len(ring)
    for k in range(n):
        x0, y0 = ring[k]
        x1, y1 = ring[(k + 1) % n]
        if (y0 > y) != (y1 > y):
            xc = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
            if xc > x:
                inside = not inside
    return inside


def polygon_rings(parts):
    """Shapefile の多角形の環 → [[外側, 穴, …], …]（GeoJSON の向き: 外側が反時計回り・穴が時計回り）。

    Shapefile の約束（外側が時計回り = 面積が負）で外側と穴に分け、穴はそれを含む一番小さい
    外側へ付ける（含む外側が無い穴は、向きを直して外側として扱う）。
    """
    rings = [list(r) for r in parts if len(r) >= 4 or (len(r) >= 3 and r[0] != r[-1])]
    outers, holes = [], []
    for r in rings:
        (outers if ring_area(r) <= 0 else holes).append(r)
    polys = [[o[::-1]] for o in outers]               # 外側を反時計回りへ
    areas = [abs(ring_area(o)) for o in outers]
    for h in holes:
        best = None
        for k, o in enumerate(outers):
            if _inside(h[0], o) and (best is None or areas[k] < areas[best]):
                best = k
        if best is None:
            polys.append([h])                         # 含む外側の無い穴は外側として扱う
        else:
            polys[best].append(h[::-1])               # 穴を時計回りへ
    return polys


# --- 範囲 ---

def parse_bbox(text, fn="fetch"):
    """'南,西,北,東'（度）→ (南, 西, 北, 東)。西 > 東 は日付変更線をまたぐ範囲"""
    try:
        vals = [float(v) for v in str(text).split(",")]
    except ValueError:
        vals = []
    if len(vals) != 4 or not all(math.isfinite(v) for v in vals):
        raise ValueError(f"{fn}: --bbox は '南,西,北,東'（度）の4つの数で指定してください: {text!r}")
    s, w, n, e = vals
    if not (-90 <= s < n <= 90) or not (-180 <= w <= 180 and -180 <= e <= 180) or w == e:
        raise ValueError(
            f"{fn}: --bbox の範囲が正しくありません（-90 ≦ 南 < 北 ≦ 90、経度は -180〜180。"
            f"西 > 東 は日付変更線をまたぐ範囲）: {text!r}")
    return s, w, n, e


def box_hits(box, bbox):
    """レコードの箱 (西, 南, 東, 北) が範囲 (南, 西, 北, 東) に掛かるか"""
    if box is None:
        return False
    x0, y0, x1, y1 = box
    s, w, n, e = bbox
    if y1 < s or y0 > n:
        return False
    spans = [(w, e)] if w <= e else [(w, 180.0), (-180.0, e)]
    return any(x1 >= a and x0 <= b for a, b in spans)


# --- GeoJSON ---

def _r(v):
    r = round(float(v), _COORD_DIGITS)
    return 0.0 if r == 0 else r


def _pts(ring):
    return [[_r(x), _r(y)] for x, y in ring]


def geometry(rec):
    """read_shp のレコード → GeoJSON の geometry（Null は None）"""
    t = rec["type"]
    if t is None:
        return None
    if t == "point":
        pts = [p[0] for p in rec["parts"]]
        if len(pts) == 1:
            return {"type": "Point", "coordinates": [_r(pts[0][0]), _r(pts[0][1])]}
        return {"type": "MultiPoint", "coordinates": _pts(pts)}
    if t == "line":
        lines = [_pts(p) for p in rec["parts"] if len(p) >= 2]
        if len(lines) == 1:
            return {"type": "LineString", "coordinates": lines[0]}
        return {"type": "MultiLineString", "coordinates": lines}
    polys = [[_pts(r) for r in p] for p in polygon_rings(rec["parts"])]
    if len(polys) == 1:
        return {"type": "Polygon", "coordinates": polys[0]}
    return {"type": "MultiPolygon", "coordinates": polys}


def _json_value(v):
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    return v


def _case_hint(name, names):
    """大文字・小文字の違いだけの名前があれば「（もしかして: X）」"""
    hits = [n for n in names if n.lower() == name.lower() and n != name]
    return f"（もしかして: {', '.join(hits)}。属性の名前は大文字・小文字を区別します）" if hits else ""


def to_geojson(records, rows, *, bbox=None, where=None, fields=None, fn="fetch"):
    """レコードと属性 → GeoJSON の FeatureCollection（dict）。

    bbox: (南, 西, 北, 東)。箱が掛かるレコードだけを残す（形は切らない）。
    where: [(属性の名前, 値の文字列), …]。どれかの属性が文字列として一致するレコードだけ
      （同じ名前を何度も書くとそのどれか、違う名前はすべてを満たす）。
    fields: 残す属性の名前（None は全部）。知らない名前は ValueError。
    """
    names = list(rows[0].keys()) if rows else []
    if rows and len(rows) != len(records):
        raise ValueError(f"{fn}: .shp（{len(records)} 件）と .dbf（{len(rows)} 件）の件数が違います")
    if fields is not None:
        bad = [f for f in fields if f not in names]
        if bad:
            raise ValueError(f"{fn}: --fields の {', '.join(bad)} は .dbf にありません"
                             f"（あるもの: {', '.join(names)}）"
                             + "".join(_case_hint(b, names) for b in bad))
    conds = {}
    for k, v in where or ():
        if rows and k not in names:
            raise ValueError(f"{fn}: --where の {k} は .dbf にありません（あるもの: {', '.join(names)}）"
                             + _case_hint(k, names))
        conds.setdefault(k, set()).add(str(v))
    feats = []
    for i, rec in enumerate(records):
        if rec["type"] is None:
            continue
        if bbox is not None and not box_hits(rec["box"], bbox):
            continue
        props = rows[i] if rows else {}
        if any(str(props.get(k)) not in vs for k, vs in conds.items()):
            continue
        if fields is not None:
            props = {k: props.get(k) for k in fields}
        feats.append({"type": "Feature",
                      "properties": {k: _json_value(v) for k, v in props.items()},
                      "geometry": geometry(rec)})
    return {"type": "FeatureCollection", "features": feats}


def dumps_geojson(fc):
    """FeatureCollection を、地物を1行ずつの JSON の文字列にする（改行は LF）"""
    head = '{"type":"FeatureCollection","features":['
    body = ",\n".join(json.dumps(f, ensure_ascii=False, separators=(",", ":"))
                      for f in fc["features"])
    return head + ("\n" + body + "\n" if body else "") + "]}\n"


def write_text_atomic(path, text):
    """UTF-8・LF のまま、同じフォルダの一時ファイル → os.replace で書く"""
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, f".{os.path.basename(path)}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


# --- Natural Earth ---

def ne_dataset(name, scale="10m", fn="fetch naturalearth"):
    """データの名前（'admin_1_states_provinces' か 'ne_10m_admin_1_states_provinces'）→
    (完全な名前, scale, 分類, URL)"""
    if not isinstance(name, str) or not name:
        raise ValueError(f"{fn}: データの名前を指定してください（例: admin_1_states_provinces）")
    if name.startswith("ne_"):
        head, _, rest = name[3:].partition("_")
        if head not in _NE_SCALES or not rest:
            raise ValueError(f"{fn}: 名前 {name!r} の縮尺が読めません（ne_10m_… / ne_50m_… / ne_110m_…）")
        scale, base = head, rest
    else:
        base = name
    if scale not in _NE_SCALES:
        raise ValueError(f"{fn}: --scale は {', '.join(_NE_SCALES)} のどれかにしてください: {scale!r}")
    if not all(c.isalnum() or c == "_" for c in base):
        raise ValueError(f"{fn}: データの名前は英数字と _ だけにしてください: {name!r}")
    cat = "physical" if base in _NE_PHYSICAL else "cultural"
    full = f"ne_{scale}_{base}"
    return full, scale, cat, f"{_NE_BASE}/{scale}/{cat}/{full}.zip"


def download(url, timeout=120):
    """URL の中身（bytes）を取る（1回だけ。失敗はそのまま例外）"""
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "scriptvedit-fetch"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _zip_member(z, ext, prefer=None):
    names = [n for n in z.namelist() if n.lower().endswith(ext)]
    if prefer is not None:
        for n in names:
            if os.path.basename(n)[:-len(ext)] == prefer:
                return n
    if len(names) == 1:
        return names[0]
    return None


def read_source(src, prefer=None, fn="fetch naturalearth"):
    """zip の bytes か .shp のパス → (shp の bytes, dbf の bytes か None, 文字コード, 版か None)"""
    if isinstance(src, (bytes, bytearray)):
        z = zipfile.ZipFile(io.BytesIO(src))
        shp = _zip_member(z, ".shp", prefer)
        if shp is None:
            raise ValueError(f"{fn}: zip の中に .shp が見つかりません（または複数あって選べません）")
        stem = shp[:-4].lower()
        # 拡張子は大文字・小文字を区別せずに探す（_zip_member と同じ。.DBF の zip もある）
        names = {n.lower(): n for n in z.namelist()}

        def sibling(ext):
            n = names.get(stem + ext.lower())
            return None if n is None else z.read(n)
        dbf = sibling(".dbf")
        cpg = sibling(".cpg")
        enc = cpg.decode("ascii", "replace").strip() if cpg is not None else ""
        v = sibling(".VERSION.txt")
        ver = v.decode("ascii", "replace").strip() if v is not None else None
        return z.read(shp), dbf, enc or "utf-8", ver
    path = os.fspath(src)
    stem = path[:-4] if path.lower().endswith(".shp") else path
    if not os.path.isfile(stem + ".shp"):
        raise FileNotFoundError(f"{fn}: .shp が見つかりません: {stem}.shp")
    with open(stem + ".shp", "rb") as f:
        shp = f.read()
    dbf = enc = None
    if os.path.isfile(stem + ".dbf"):
        with open(stem + ".dbf", "rb") as f:
            dbf = f.read()
    if os.path.isfile(stem + ".cpg"):
        with open(stem + ".cpg", "rb") as f:
            enc = f.read().decode("ascii", "replace").strip()
    return shp, dbf, enc or "utf-8", None


def _encoding(enc):
    import codecs
    try:
        return codecs.lookup(enc).name
    except LookupError:
        return "utf-8"


def fetch_naturalearth(name, *, out, bbox, scale="10m", src=None, where=None, fields=None,
                       sha256=None, log=None):
    """Natural Earth のデータを取って範囲の地物を GeoJSON に書く。書いた地物の数を返す。

    name: 'admin_1_states_provinces' か 'ne_10m_admin_1_states_provinces'。
    out: 書く GeoJSON のパス（横に <名前>.source.json）。bbox: (南, 西, 北, 東)。
    src: 手元の zip・.shp のパスか URL（None は公式の配布元）。sha256: zip の SHA-256 を照合する。
    """
    fn = "fetch naturalearth"
    full, scale, _cat, url = ne_dataset(name, scale, fn)
    if not isinstance(out, (str, os.PathLike)) or not os.fspath(out):
        raise ValueError(f"{fn}: --out に書き出す GeoJSON のパスを指定してください")
    out = os.fspath(out)
    if src is None or str(src).startswith(("http://", "https://")):
        src_url = url if src is None else str(src)
        if log:
            log(f"取得: {src_url}")
        blob = download(src_url)
        digest = hashlib.sha256(blob).hexdigest()
        source = blob
    else:
        src_url = None
        p = os.fspath(src)
        if not os.path.isfile(p):
            raise FileNotFoundError(f"{fn}: --src が見つかりません: {p}")
        if p.lower().endswith(".zip"):
            with open(p, "rb") as f:
                source = f.read()
            digest = hashlib.sha256(source).hexdigest()
        else:
            source = p
            with open(p, "rb") as f:
                digest = hashlib.sha256(f.read()).hexdigest()
    if sha256 is not None and digest != sha256.lower():
        raise ValueError(f"{fn}: SHA-256 が合いません（期待 {sha256}、実際 {digest}）")
    shp, dbf, enc, ver = read_source(source, prefer=full, fn=fn)
    records = read_shp(shp, fn)
    names, rows = read_dbf(dbf, _encoding(enc), fn) if dbf is not None else ([], [])
    fc = to_geojson(records, rows, bbox=bbox, where=where, fields=fields, fn=fn)
    write_text_atomic(out, dumps_geojson(fc))
    meta = {
        "source": "Natural Earth",
        "dataset": full,
        "version": ver,
        "url": src_url if src_url is not None else url,
        "retrieved_from": "download" if src_url is not None else "local file",
        "sha256": digest,
        "license": _NE_LICENSE,
        "terms": _NE_TERMS,
        "credit": "Made with Natural Earth.",
        "bbox": list(bbox),
        "where": [list(w) for w in where or ()],
        "fields": list(fields) if fields is not None else names,
        "features": len(fc["features"]),
    }
    side = os.path.splitext(out)[0] + ".source.json"
    write_text_atomic(side, json.dumps(meta, ensure_ascii=False, indent=2) + "\n")
    if log:
        log(f"書き出し: {out}（{len(fc['features'])} 件）、{side}")
    return len(fc["features"])


def run_fetch(args):
    """CLI の fetch の本体（cli._main から呼ぶ）。終了コードを返す"""
    def log(msg):
        print(msg, file=sys.stderr)
    try:
        bbox = parse_bbox(args.bbox, f"fetch {args.kind}")
        where = []
        for w in args.where or ():
            k, sep, v = w.partition("=")
            if not sep or not k:
                raise ValueError(f"fetch {args.kind}: --where は 名前=値 で指定してください: {w!r}")
            where.append((k, v))
        fields = [f for f in args.fields.split(",") if f] if args.fields else None
        fetch_naturalearth(args.name, out=args.out, bbox=bbox, scale=args.scale, src=args.src,
                           where=where, fields=fields, sha256=args.sha256, log=log)
    except (ValueError, FileNotFoundError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except zipfile.BadZipFile as exc:
        print(f"fetch {args.kind}: zip を読めません（壊れているか zip ではありません）: {exc}",
              file=sys.stderr)
        return 2
    except struct.error as exc:
        print(f"fetch {args.kind}: .shp を読めません（レコードが途中で切れています）: {exc}",
              file=sys.stderr)
        return 2
    except OSError as exc:
        # ネットの失敗（urllib.error.URLError は OSError）・書き込みの失敗など
        print(f"fetch {args.kind}: 取得か書き込みに失敗しました: {exc}", file=sys.stderr)
        return 2
    return 0
