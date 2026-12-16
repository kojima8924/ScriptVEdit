# -*- coding: utf-8 -*-
"""fetch naturalearth と Shapefile（.shp / .dbf）の読み込み（src/scriptvedit/geofetch.py）の回帰テスト。

ネットには出ない: .shp / .dbf / .cpg は手で作った小さなフィクスチャ（このファイルの _write_shp /
_write_dbf）を tmp_path に書いて --src で渡す。ダウンロードの関数は呼ばれたら失敗させる。

  (a) .shp の多角形（穴つき）・折れ線・点・Null、.dbf の文字列（UTF-8）・整数・小数・空
  (b) 多角形の外側と穴の振り分けと、GeoJSON の向き（外側が反時計回り）
  (c) CLI: --bbox・--where・--fields で絞った GeoJSON と <名前>.source.json（SHA-256・利用条件）
  (d) zip を --src に渡す・--sha256 の照合・日付変更線をまたぐ --bbox
  (e) 名前から公式の配布元の URL を作る（physical / cultural・縮尺）
  (f) エラー（--bbox の形・知らない属性・件数の食い違い・壊れた .shp）
"""
import hashlib
import io
import json
import os
import struct
import zipfile

import pytest

from scriptvedit import geofetch as gf
from scriptvedit.cli import _main


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("テストはネットに出ない（download が呼ばれた）")
    monkeypatch.setattr(gf, "download", boom)


def _box(w, s, e, n, cw=True):
    """(西, 南, 東, 北) の矩形の環（Shapefile の外側の向き = 時計回り。cw=False は反時計回り）"""
    r = [(w, s), (w, n), (e, n), (e, s), (w, s)]
    return r if cw else r[::-1]


def _write_shp(path, records):
    """records: [(種類, parts)]。種類は 'polygon' / 'line' / 'point' / None（Null）"""
    body = b""
    num = 0
    for kind, parts in records:
        num += 1
        if kind is None:
            content = struct.pack("<i", 0)
        elif kind == "point":
            x, y = parts[0][0]
            content = struct.pack("<i2d", 1, x, y)
        else:
            pts = [p for part in parts for p in part]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            starts, k = [], 0
            for part in parts:
                starts.append(k)
                k += len(part)
            content = struct.pack("<i4d2i", 5 if kind == "polygon" else 3,
                                  min(xs), min(ys), max(xs), max(ys), len(parts), len(pts))
            content += struct.pack(f"<{len(starts)}i", *starts)
            content += b"".join(struct.pack("<2d", *p) for p in pts)
        body += struct.pack(">ii", num, len(content) // 2) + content
    header = struct.pack(">i5ii", 9994, 0, 0, 0, 0, 0, (100 + len(body)) // 2)
    header += struct.pack("<ii4d4d", 1000, 5, -180, -90, 180, 90, 0, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(header + body)


def _write_dbf(path, fields, rows):
    """fields: [(名前, 型, 長さ, 小数)]。rows: [[値, …]]（文字列は UTF-8 で詰める）"""
    rlen = 1 + sum(f[2] for f in fields)
    hlen = 32 + 32 * len(fields) + 1
    out = struct.pack("<B3BIHH20x", 3, 126, 12, 16, len(rows), hlen, rlen)
    for name, ftype, flen, fdec in fields:
        out += name.encode("ascii").ljust(11, b"\0") + ftype.encode("ascii") + b"\0" * 4
        out += struct.pack("<BB", flen, fdec) + b"\0" * 14
    out += b"\r"
    for row in rows:
        rec = b" "
        for (name, ftype, flen, fdec), v in zip(fields, row):
            if v is None:
                raw = b" " * flen
            elif ftype == "C":
                raw = str(v).encode("utf-8").ljust(flen, b" ")
            else:
                raw = str(v).encode("ascii").rjust(flen, b" ")
            rec += raw[:flen]
        out += rec
    out += b"\x1a"
    with open(path, "wb") as f:
        f.write(out)


_FIELDS = [("code", "C", 16, 0), ("name", "C", 32, 0), ("pop", "N", 10, 0), ("area", "N", 12, 3)]


def _fixture(tmp_path, stem="ne_10m_admin_1_states_provinces"):
    """4 件: 穴あきの A（日本のあたり）・2つの島の B・日付変更線の東の C・Null"""
    shp = tmp_path / f"{stem}.shp"
    _write_shp(shp, [
        ("polygon", [_box(134, 34, 136, 36), _box(134.5, 34.5, 135.5, 35.5, cw=False)]),
        ("polygon", [_box(130, 31, 131, 32), _box(132, 31, 133, 32)]),
        ("polygon", [_box(-178, -20, -176, -18)]),
        (None, []),
    ])
    _write_dbf(tmp_path / f"{stem}.dbf", _FIELDS, [
        ["JP-A", "東の国", 1200, 3.5], ["JP-B", "西の島", None, 0.25],
        ["FJ-C", "Fiji-ish", 7, 1.0], ["NIL", "", 0, 0.0]])
    (tmp_path / f"{stem}.cpg").write_bytes(b"UTF-8")
    return shp


# --- (a) 読み込み ----------------------------------------------------------------------

def test_read_shp_and_dbf(tmp_path):
    shp = _fixture(tmp_path)
    recs = gf.read_shp(shp.read_bytes())
    assert [r["type"] for r in recs] == ["polygon", "polygon", "polygon", None]
    assert recs[0]["box"] == (134, 34, 136, 36)
    assert len(recs[0]["parts"]) == 2 and recs[0]["parts"][0][0] == (134.0, 34.0)
    names, rows = gf.read_dbf((tmp_path / "ne_10m_admin_1_states_provinces.dbf").read_bytes())
    assert names == ["code", "name", "pop", "area"]
    assert rows[0] == {"code": "JP-A", "name": "東の国", "pop": 1200, "area": 3.5}
    assert rows[1]["pop"] is None and rows[1]["area"] == 0.25
    assert rows[3]["name"] == ""
    # 線と点
    p2 = tmp_path / "lines.shp"
    _write_shp(p2, [("line", [[(0, 0), (1, 1), (2, 0)]]), ("point", [[(5, 6)]])])
    recs2 = gf.read_shp(p2.read_bytes())
    assert recs2[0]["type"] == "line" and recs2[0]["parts"] == [[(0, 0), (1, 1), (2, 0)]]
    assert recs2[1] == {"type": "point", "box": (5, 6, 5, 6), "parts": [[(5, 6)]]}
    assert gf.geometry(recs2[0]) == {"type": "LineString", "coordinates": [[0, 0], [1, 1], [2, 0]]}
    assert gf.geometry(recs2[1]) == {"type": "Point", "coordinates": [5, 6]}


# --- (b) 外側と穴 ---------------------------------------------------------------------

def test_polygon_rings_assign_holes_and_orient(tmp_path):
    shp = _fixture(tmp_path)
    recs = gf.read_shp(shp.read_bytes())
    g0 = gf.geometry(recs[0])
    assert g0["type"] == "Polygon" and len(g0["coordinates"]) == 2
    outer, hole = g0["coordinates"]
    assert gf.ring_area(outer) > 0 and gf.ring_area(hole) < 0      # RFC 7946 の向き
    g1 = gf.geometry(recs[1])
    assert g1["type"] == "MultiPolygon" and len(g1["coordinates"]) == 2


# --- (c) CLI ---------------------------------------------------------------------------

def test_cli_fetch_with_bbox_where_fields(tmp_path):
    shp = _fixture(tmp_path)
    out = tmp_path / "geo" / "jp.geojson"
    rc = _main(["fetch", "naturalearth", "admin_1_states_provinces", "--bbox", "30,128,46,146",
                "--src", str(shp), "--fields", "code,name", "--out", str(out)])
    assert rc == 0
    raw = out.read_bytes()
    assert b"\r\n" not in raw                         # LF で書く
    fc = json.loads(raw.decode("utf-8"))
    assert [f["properties"]["code"] for f in fc["features"]] == ["JP-A", "JP-B"]
    assert fc["features"][0]["properties"] == {"code": "JP-A", "name": "東の国"}
    side = json.loads((tmp_path / "geo" / "jp.source.json").read_text(encoding="utf-8"))
    assert side["sha256"] == hashlib.sha256(shp.read_bytes()).hexdigest()
    assert side["dataset"] == "ne_10m_admin_1_states_provinces"
    assert side["url"].startswith("https://naciscdn.org/naturalearth/10m/cultural/")
    assert "public domain" in side["license"].lower() and side["credit"] == "Made with Natural Earth."
    assert side["features"] == 2 and side["bbox"] == [30, 128, 46, 146]
    # --where（同じ名前はどれか）
    out2 = tmp_path / "b.geojson"
    assert _main(["fetch", "naturalearth", "admin_1_states_provinces", "--bbox=-90,-180,90,180",
                  "--src", str(shp), "--where", "code=JP-B", "--where", "code=FJ-C",
                  "--out", str(out2)]) == 0
    fc2 = json.loads(out2.read_text(encoding="utf-8"))
    assert [f["properties"]["code"] for f in fc2["features"]] == ["JP-B", "FJ-C"]
    # 同じ入力なら同じバイト列（決定的）
    out3 = tmp_path / "geo" / "again.geojson"
    _main(["fetch", "naturalearth", "admin_1_states_provinces", "--bbox", "30,128,46,146",
           "--src", str(shp), "--fields", "code,name", "--out", str(out3)])
    assert out3.read_bytes() == raw


def test_fetched_geojson_is_readable_by_geomap(tmp_path):
    pytest.importorskip("numpy", reason="numpy が無い環境")
    pytest.importorskip("cv2", reason="opencv-python（numpy と一緒に入る図の依存）が無い環境")
    pytest.importorskip("PIL", reason="Pillow が無い環境")
    import scriptvedit as sv
    from scriptvedit.context import activate
    shp = _fixture(tmp_path)
    out = tmp_path / "jp.geojson"
    assert _main(["fetch", "naturalearth", "admin_1_states_provinces", "--bbox", "30,128,46,146",
                  "--src", str(shp), "--out", str(out)]) == 0
    p = sv.Project()
    p.configure(width=160, height=90, fps=30)
    p._dry_run = True
    try:
        m = sv.geomap(((35.0, 134.0), 900), basemap=False).shapes(out, key="code")
        m.region("JP-A", color="accent").region("JP-B", color="fg")
        with pytest.raises(ValueError, match="JP-A"):
            m.region("JP-Z", color="fg")
    finally:
        activate(None)


# --- (d) zip・SHA-256・日付変更線 -------------------------------------------------------

def test_zip_src_sha256_and_antimeridian(tmp_path):
    shp = _fixture(tmp_path)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for ext in (".shp", ".dbf", ".cpg"):
            z.write(str(shp)[:-4] + ext, "ne_10m_admin_1_states_provinces" + ext)
        z.writestr("ne_10m_admin_1_states_provinces.VERSION.txt", "5.1.1\n")
    zpath = tmp_path / "ne.zip"
    zpath.write_bytes(buf.getvalue())
    sha = hashlib.sha256(buf.getvalue()).hexdigest()
    out = tmp_path / "fj.geojson"
    # 西 > 東 は日付変更線をまたぐ範囲（170°E〜170°W）
    n = gf.fetch_naturalearth("ne_10m_admin_1_states_provinces", out=out,
                              bbox=gf.parse_bbox("-30,170,0,-170"), src=zpath, sha256=sha)
    assert n == 1
    side = json.loads((tmp_path / "fj.source.json").read_text(encoding="utf-8"))
    assert side["version"] == "5.1.1" and side["sha256"] == sha
    with pytest.raises(ValueError, match="SHA-256"):
        gf.fetch_naturalearth("admin_1_states_provinces", out=out, bbox=(-90, -180, 90, 180),
                              src=zpath, sha256="0" * 64)


def test_zip_member_extensions_ignore_case(tmp_path):
    """zip の中の .DBF・.CPG も拡張子の大文字・小文字に依らず読む（属性なしで黙って通さない）"""
    shp = _fixture(tmp_path)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for ext in (".shp", ".dbf", ".cpg"):
            z.write(str(shp)[:-4] + ext, "NE_X" + ext.upper())
    zpath = tmp_path / "up.zip"
    zpath.write_bytes(buf.getvalue())
    out = tmp_path / "up.geojson"
    assert gf.fetch_naturalearth("ne_10m_admin_1_states_provinces", out=out,
                                 bbox=(30, 128, 46, 146), src=zpath) == 2
    fc = json.loads(out.read_text(encoding="utf-8"))
    assert fc["features"][0]["properties"]["code"] == "JP-A"


# --- (e) 名前と URL ---------------------------------------------------------------------

def test_dataset_name_and_url():
    assert gf.ne_dataset("admin_1_states_provinces") == (
        "ne_10m_admin_1_states_provinces", "10m", "cultural",
        "https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_1_states_provinces.zip")
    full, scale, cat, url = gf.ne_dataset("ne_50m_land")
    assert (full, scale, cat) == ("ne_50m_land", "50m", "physical")
    assert url == "https://naciscdn.org/naturalearth/50m/physical/ne_50m_land.zip"
    assert gf.ne_dataset("lakes", "110m")[2] == "physical"


# --- (f) エラー ------------------------------------------------------------------------

def test_errors(tmp_path, capsys):
    shp = _fixture(tmp_path)
    out = tmp_path / "x.geojson"
    base = ["fetch", "naturalearth", "admin_1_states_provinces", "--src", str(shp),
            "--out", str(out)]
    assert _main(base + ["--bbox", "1,2,3"]) == 2
    assert "--bbox" in capsys.readouterr().err
    assert _main(base + ["--bbox", "50,0,40,10"]) == 2                 # 南 > 北
    assert _main(base + ["--bbox", "0,0,10,10", "--fields", "nope"]) == 2
    assert "nope" in capsys.readouterr().err
    # 大文字・小文字の違いだけなら正しい綴りを候補に出す
    assert _main(base + ["--bbox", "0,0,10,10", "--fields", "CODE"]) == 2
    assert "もしかして: code" in capsys.readouterr().err
    assert _main(base + ["--bbox", "0,0,10,10", "--where", "Name=x"]) == 2
    assert "もしかして: name" in capsys.readouterr().err
    # 壊れた zip・途中で切れた .shp・ネットの失敗は日本語の1行と終了コード 2（トレースバックにしない）
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"PK\x03\x04 not a zip")
    assert _main(["fetch", "naturalearth", "x", "--bbox", "0,0,1,1", "--out", str(out),
                  "--src", str(bad)]) == 2
    assert "zip" in capsys.readouterr().err

    def offline(*a, **k):
        raise OSError("ネットに届きません")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(gf, "download", offline)
        assert _main(["fetch", "naturalearth", "land", "--bbox", "0,0,1,1",
                      "--out", str(out)]) == 2
    assert "失敗" in capsys.readouterr().err
    assert _main(base + ["--bbox", "0,0,10,10", "--where", "code"]) == 2
    assert _main(base + ["--bbox", "0,0,10,10", "--scale", "5m"]) == 2
    assert _main(["fetch", "naturalearth", "x", "--bbox", "0,0,1,1", "--out", str(out),
                  "--src", str(tmp_path / "missing.shp")]) == 2
    assert not out.exists()
    with pytest.raises(ValueError, match="shp"):
        gf.read_shp(b"\0" * 120)
    with pytest.raises(ValueError, match="件数"):
        gf.to_geojson(gf.read_shp(shp.read_bytes()), [{"code": "A"}])
    with pytest.raises(ValueError, match="名前"):
        gf.ne_dataset("bad-name")
    assert os.path.basename(gf._NE_BASE) == "naturalearth"
