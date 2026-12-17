# -*- coding: utf-8 -*-
"""テスト用の代役の Blender（本物の Blender の無い CI で blender() / puppet_clip() の流れを確かめる）。

bpy は使わない。引数の形とジョブの取り決め（docs/plan/area_map.md の M4）だけを本物と同じにする:
  --version                  1行目に "Blender 5.3.1"（FAKE_BLENDER_VERSION で差し替え）
  ... --python <driver.py> -- <job.json>
                             blender() のドライバの代わり。全コマの PNG（zlib で書く。Pillow 不要）と
                             track の行を書き、"svb: frame f/N rendered|skipped" を出す。
                             書き終えた PNG（署名と IEND）のコマは描かずに飛ばす（再開）
  ... --python <runtime.py> -- --job <job.json> --output <フォルダ>
                             puppet_clip() のワーカーの代わり（RGBA の PNG を n_frames 枚）

環境変数:
  FAKE_BLENDER_VERSION   --version の1行目
  FAKE_BLENDER_LOG       記録を1行ずつ追記するファイル（起動ごとに "launch"、描いたコマ番号、
                         "temp=<TEMP>"、"data=<JSON>"）
  FAKE_BLENDER_CRASH_AT  k コマ目を描く前に終了コード 3 で落ちる
  FAKE_BLENDER_FAIL      この文を標準エラーへ出して終了コード 3（--version 以外）
"""
import json
import os
import struct
import sys
import zlib

_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_PNG_END = b"\x00\x00\x00\x00IEND\xaeB`\x82"


def _log(text):
    path = os.environ.get("FAKE_BLENDER_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def _png_bytes(w, h, color):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    kind = 6 if len(color) == 4 else 2
    raw = (b"\0" + bytes(color) * w) * h
    return (_PNG_SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, kind, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _png_complete(path):
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return False
    return len(data) >= 20 and data.startswith(_PNG_SIG) and data.endswith(_PNG_END)


def _replace(path, data):
    tmp = os.path.join(os.path.dirname(path), "." + os.path.basename(path) + ".partial")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _scene(job):
    """blender() のドライバの代わり。"""
    for path in [job["script"], *job["data"], job["frames_dir"], job["track_dir"]]:
        if not os.path.isabs(path) or not os.path.exists(path):
            sys.stderr.write(f"fake_blender: 絶対パスでないか、無いパス: {path}\n")
            return 4
    for path in job["data"]:
        if path.lower().endswith(".png") and not _png_complete(path):
            sys.stderr.write(f"fake_blender: data の PNG が壊れています: {path}\n")
            return 4
    _log("data=" + json.dumps(job["data"], ensure_ascii=False))
    w, h = job["size"]
    n = job["frames"]
    crash = int(os.environ.get("FAKE_BLENDER_CRASH_AT") or 0)
    points = job["args"].get("points", {"p": [1.5, 2.25]})
    for f in range(1, n + 1):
        png = os.path.join(job["frames_dir"], f"{f:06d}.png")
        if _png_complete(png):
            status = "skipped"
        else:
            if crash == f:
                sys.stderr.write(f"fake_blender: {f} コマ目で落ちます\n")
                sys.stderr.flush()
                return 3
            color = (f * 20 % 256, 100, 200) + ((128,) if job["alpha"] else ())
            _replace(png, _png_bytes(w, h, color))
            _log(str(f))
            status = "rendered"
        row = {"frame": f, "points": {}}
        for name, (x0, y0) in points.items():
            x, y = round(x0 + f, 3), round(y0, 3)
            row["points"][name] = [x, y, 1 if 0 <= x <= w and 0 <= y <= h else 0]
        _replace(os.path.join(job["track_dir"], f"{f:06d}.json"),
                 json.dumps(row).encode("utf-8"))
        print(f"svb: frame {f}/{n} {status}", flush=True)
    return 0


def _puppet(job, output):
    """puppet_clip() のワーカーの代わり。"""
    w, h = job["size"]
    for f in range(1, job["n_frames"] + 1):
        _replace(os.path.join(output, f"{f:06d}.png"), _png_bytes(w, h, (200, 50, 50, 255)))
        _log(str(f))
    return 0


def main(argv):
    if "--version" in argv:
        print(os.environ.get("FAKE_BLENDER_VERSION", "Blender 5.3.1"))
        print("\tbuild hash: fake")
        return 0
    fail = os.environ.get("FAKE_BLENDER_FAIL")
    if fail:
        sys.stderr.write(fail + "\n")
        return 3
    # 本物と同じ並び: --python-exit-code 1 は --python より前（後ろでは効かない）
    if argv.index("--python-exit-code") > argv.index("--python"):
        sys.stderr.write("fake_blender: --python-exit-code が --python より後ろです\n")
        return 4
    _log("launch")
    _log("temp=" + os.environ.get("TEMP", ""))
    rest = argv[argv.index("--") + 1:]
    if rest and rest[0] == "--job":
        with open(rest[1], encoding="utf-8") as f:
            job = json.load(f)
        return _puppet(job, rest[3])
    with open(rest[0], encoding="utf-8") as f:
        job = json.load(f)
    return _scene(job)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
