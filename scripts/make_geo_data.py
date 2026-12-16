# -*- coding: utf-8 -*-
"""Natural Earth の 1:50m の陸と国境から、geomap() の下地のデータ（.svgeo）を作る。

本体に同梱している src/scriptvedit/data/ne_50m_land_borders.svgeo（geomap() の basemap の既定
＝「同梱の陸と国境」）は、このスクリプトで作ったもの。

出典:
  Natural Earth — Land（1:50m physical vectors, ne_50m_land, v4.1.0）
    https://www.naturalearthdata.com/downloads/50m-physical-vectors/50m-land/
    取得先（公式の配布 CDN）: https://naciscdn.org/naturalearth/50m/physical/ne_50m_land.zip
  Natural Earth — Admin 0 – Boundary Lines（1:50m cultural vectors,
    ne_50m_admin_0_boundary_lines_land, v5.1.0）
    https://www.naturalearthdata.com/downloads/50m-cultural-vectors/50m-admin-0-boundary-lines/
    取得先: https://naciscdn.org/naturalearth/50m/cultural/ne_50m_admin_0_boundary_lines_land.zip
利用条件: パブリックドメイン（https://www.naturalearthdata.com/about/terms-of-use/。
  クレジットの表記は任意だが、推奨は "Made with Natural Earth."）。

同梱の理由と扱いは src/scriptvedit/data/NOTICE.md（1:110m の陸のマスクと同じ扱いの例外。
ユーザーの承認済み・2026-12-10）。

    python scripts/make_geo_data.py                                          # 作り直す（ネットに出る）
    python scripts/make_geo_data.py --land ne_50m_land.zip \\
        --borders ne_50m_admin_0_boundary_lines_land.zip --check             # 再現できるか確かめる

形式（.svgeo の版 1。読むのは fx_geomap._read_svgeo）:
  b"SVGEO1\\n" + ヘッダの JSON（1行・UTF-8・キー順）+ b"\\n" + 本体（zlib）。
  ヘッダ: format・quantum（1 度あたりの整数の単位 = 10000。座標は 1e-4 度に丸める）・layers
  （名前・種類 polygon / line・レコード・環・点の数、line は classes = 国境の種類の表）・
  出典・利用条件・元データの SHA-256。
  本体（リトルエンディアン）: 層ごとに uint32[レコード] 環の数、（line だけ）uint8[レコード] 種類の番号、
  uint32[環] 点の数、int32[2×点] 座標（経度, 緯度）の差分（層の中で前の点からの差。最初は 0 から）。
  環の向きは Shapefile のまま（多角形の外側は時計回り・穴は反時計回り）。

- ダウンロードは1回だけ（zip を SHA-256 で照合し、合わなければ止める）。CI では走らない。
- .shp / .dbf は scriptvedit.geofetch（標準ライブラリだけ）で読む。
- 書き出しは原子的（同じディレクトリの一時ファイル → os.replace）。
- --check は書き出さず、作った中身とヘッダを同梱のファイルと比べる（zlib の圧縮の結果は
  zlib の版で変わりうるので、展開した本体とヘッダを比べる。違えば終了コード 1）。
"""

import argparse
import hashlib
import json
import os
import struct
import sys
import uuid
import zlib

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_HERE, "src"))

from scriptvedit import geofetch  # noqa: E402

LAND_URL = "https://naciscdn.org/naturalearth/50m/physical/ne_50m_land.zip"
LAND_SHA256 = "0b8e670cf80dce9cbebe2a193bc44ba5602758c22e1fa603980553646d7ff162"
BORDERS_URL = "https://naciscdn.org/naturalearth/50m/cultural/ne_50m_admin_0_boundary_lines_land.zip"
BORDERS_SHA256 = "02f369ae10578c4ce33fc4a08f8cdd69ea11eb39b44d7923e88eb7199aaff8ea"
QUANTUM = 10000
MAGIC = b"SVGEO1\n"
BUNDLED = os.path.join(_HERE, "src", "scriptvedit", "data", "ne_50m_land_borders.svgeo")
SOURCE = {
    "land": "Natural Earth - Land 1:50m (ne_50m_land v4.1.0), "
            "https://www.naturalearthdata.com/downloads/50m-physical-vectors/50m-land/",
    "borders": "Natural Earth - Admin 0 Boundary Lines 1:50m "
               "(ne_50m_admin_0_boundary_lines_land v5.1.0), "
               "https://www.naturalearthdata.com/downloads/50m-cultural-vectors/50m-admin-0-boundary-lines/",
}
LICENSE = ("Public domain (Natural Earth terms of use: "
           "https://www.naturalearthdata.com/about/terms-of-use/). Made with Natural Earth.")


def check_sha256(data, sha256, what):
    got = hashlib.sha256(data).hexdigest()
    if got != sha256:
        raise ValueError(
            f"make_geo_data: {what} の zip の SHA-256 が合いません（期待 {sha256}、実際 {got}）。"
            f"配布元のデータが変わった可能性があります。中身を確かめてから SHA-256 を更新してください")


def _records(zip_bytes, name):
    shp, dbf, enc, _ver = geofetch.read_source(zip_bytes, prefer=name, fn="make_geo_data")
    recs = geofetch.read_shp(shp, "make_geo_data")
    _names, rows = geofetch.read_dbf(dbf, enc, "make_geo_data") if dbf else ([], [])
    return recs, rows


def build(land_zip, borders_zip):
    """2つの zip → (ヘッダの dict, 本体の bytes（展開した形）)"""
    land, _ = _records(land_zip, "ne_50m_land")
    borders, rows = _records(borders_zip, "ne_50m_admin_0_boundary_lines_land")
    classes = sorted({r["FEATURECLA"] for r in rows})
    out = bytearray()
    layers = []
    for name, kind, recs, cls in (("land", "polygon", land, None),
                                  ("borders", "line", borders,
                                   [classes.index(r["FEATURECLA"]) for r in rows])):
        keep = [k for k, r in enumerate(recs) if r["type"] is not None]
        ring_counts, point_counts, coords = [], [], []
        px = py = 0
        for k in keep:
            parts = [p for p in recs[k]["parts"] if len(p) >= 2]
            ring_counts.append(len(parts))
            for p in parts:
                point_counts.append(len(p))
                for lon, lat in p:
                    qx, qy = int(round(lon * QUANTUM)), int(round(lat * QUANTUM))
                    coords.append(qx - px)
                    coords.append(qy - py)
                    px, py = qx, qy
        out += struct.pack(f"<{len(ring_counts)}I", *ring_counts)
        if cls is not None:
            out += bytes(cls[k] for k in keep)
        out += struct.pack(f"<{len(point_counts)}I", *point_counts)
        out += struct.pack(f"<{len(coords)}i", *coords)
        layer = {"name": name, "kind": kind, "records": len(keep), "rings": len(point_counts),
                 "points": len(coords) // 2}
        if cls is not None:
            layer["classes"] = classes
        layers.append(layer)
    header = {
        "format": 1, "quantum": QUANTUM, "layers": layers, "source": SOURCE, "license": LICENSE,
        "source_sha256": {"land": hashlib.sha256(land_zip).hexdigest(),
                          "borders": hashlib.sha256(borders_zip).hexdigest()},
        "software": "scriptvedit scripts/make_geo_data.py",
    }
    return header, bytes(out)


def encode(header, body):
    head = json.dumps(header, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return MAGIC + head.encode("utf-8") + b"\n" + zlib.compress(body, 9)


def decode(blob):
    """.svgeo → (ヘッダの dict, 本体の bytes)"""
    if not blob.startswith(MAGIC):
        raise ValueError("make_geo_data: .svgeo ではありません")
    nl = blob.index(b"\n", len(MAGIC))
    return json.loads(blob[len(MAGIC):nl].decode("utf-8")), zlib.decompress(blob[nl + 1:])


def write_atomic(path, blob):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, f".{os.path.basename(path)}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(blob)
        os.replace(tmp, path)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _load(path, url, sha256, what):
    if path:
        with open(path, "rb") as f:
            data = f.read()
    else:
        print(f"取得: {url}", file=sys.stderr)
        data = geofetch.download(url)
    check_sha256(data, sha256, what)
    return data


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out", nargs="?", default=BUNDLED,
                    help="出力する .svgeo のパス（省略時は本体に同梱する "
                         "src/scriptvedit/data/ne_50m_land_borders.svgeo）")
    ap.add_argument("--land", help="手元の ne_50m_land.zip（省略時はダウンロードする）")
    ap.add_argument("--borders",
                    help="手元の ne_50m_admin_0_boundary_lines_land.zip（省略時はダウンロードする）")
    ap.add_argument("--check", action="store_true",
                    help="書き出さずに、out が同じ手順で再現できるか確かめる（違えば終了コード 1）")
    args = ap.parse_args(argv)
    land = _load(args.land, LAND_URL, LAND_SHA256, "陸")
    borders = _load(args.borders, BORDERS_URL, BORDERS_SHA256, "国境")
    header, body = build(land, borders)
    if args.check:
        if not os.path.isfile(args.out):
            print(f"再現できません: {args.out} がありません", file=sys.stderr)
            sys.exit(1)
        with open(args.out, "rb") as f:
            old_header, old_body = decode(f.read())
        if old_header != header:
            print(f"再現できません: {args.out}: ヘッダが違います", file=sys.stderr)
            sys.exit(1)
        if old_body != body:
            print(f"再現できません: {args.out}: 本体（座標）が違います", file=sys.stderr)
            sys.exit(1)
        print(f"再現できました: {args.out}", file=sys.stderr)
        return
    blob = encode(header, body)
    write_atomic(args.out, blob)
    print(f"書き出し: {args.out}（{len(blob)} バイト、"
          + "、".join(f"{ly['name']} {ly['records']} 件・{ly['points']} 点" for ly in header["layers"])
          + f"、SHA-256 {hashlib.sha256(blob).hexdigest()}）", file=sys.stderr)


if __name__ == "__main__":
    main()
