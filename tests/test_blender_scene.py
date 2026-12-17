# -*- coding: utf-8 -*-
"""blender()（script で組む Blender のシーン）の鍵・dry_run・生成・再開・命中を確かめる。

ほとんどのテストは本物の Blender を使わない（CI の通常のジョブに Blender は無い）。tests/fake_blender/
の代役が、ドライバとの取り決め（job.json → 連番 PNG と track の行）どおりに書く。符号化は本物の ffmpeg。
末尾の実レンダのテスト（realrender。--realrender-all で集める）だけが本物の Blender とドライバ・svb を
使う（無ければ skip）。
"""
import importlib
import json
import os
import shutil
import subprocess
import sys

import pytest

import scriptvedit as sv
from scriptvedit.cache import _is_hold_artifact_path
from scriptvedit.context import activate, current_project, _exec_stack
from scriptvedit.stillseq import _count_video_frames, _finalize_hold_object

# scriptvedit.blender は関数 blender() に隠れるので、モジュールは sys.modules から引く
backend = importlib.import_module("scriptvedit.blender")
_FAKE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_blender")
# 本物の Blender（実レンダのテストだけが使う。isolated が環境変数を差し替える前に控える）
_REAL_BLENDER = backend._find_blender()


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    old, stack = current_project(), list(_exec_stack)
    activate(None)
    _exec_stack[:] = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(backend, "_VERSIONS", {})
    # 既定は「Blender の無い環境」（PATH に本物があっても拾わない）
    monkeypatch.setenv("SCRIPTVEDIT_BLENDER", str(tmp_path / "no-such-blender"))
    for name in ("FAKE_BLENDER_VERSION", "FAKE_BLENDER_CRASH_AT", "FAKE_BLENDER_FAIL"):
        monkeypatch.delenv(name, raising=False)
    yield
    activate(old)
    _exec_stack[:] = stack


def _need_ffmpeg():
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg / ffprobe が無い環境")


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """代役の Blender を tmp_path/bin に置いて SCRIPTVEDIT_BLENDER で指す。戻り値は記録のファイル。"""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    shutil.copy(os.path.join(_FAKE_DIR, "fake_blender.py"), bin_dir / "fake_blender.py")
    if os.name == "nt":
        exe = bin_dir / "blender.cmd"
        shutil.copy(os.path.join(_FAKE_DIR, "fake_blender.cmd"), exe)
    else:
        # git の改行の変換・実行ビットに頼らない（LF で書き直して実行可能にする）
        exe = bin_dir / "blender"
        with open(os.path.join(_FAKE_DIR, "fake_blender.sh"), encoding="utf-8") as f:
            exe.write_text(f.read().replace("\r\n", "\n"), encoding="utf-8", newline="\n")
        exe.chmod(0o755)
    log = tmp_path / "fake.log"
    monkeypatch.setenv("SCRIPTVEDIT_BLENDER", str(exe))
    monkeypatch.setenv("FAKE_BLENDER_PYTHON", sys.executable)
    monkeypatch.setenv("FAKE_BLENDER_LOG", str(log))
    return log


def _records(log):
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def _rendered(log):
    """起動ごとの描いたコマ番号の列。"""
    runs = []
    for line in _records(log):
        if line == "launch":
            runs.append([])
        elif line.isdigit():
            runs[-1].append(int(line))
    return runs


def _script(tmp_path, name="scene.py"):
    path = tmp_path / name
    path.write_text("def build(scene, args, data):\n    pass\n", encoding="utf-8")
    return path


def _project(tmp_path, call, *, size=(32, 18), fps=10, prelude=""):
    """blender の呼び出し（式の文字列）を1つ持つレイヤーの Project。"""
    _script(tmp_path)
    p = sv.Project()
    p.configure(width=size[0], height=size[1], fps=fps)
    layer = tmp_path / "layer.py"
    layer.write_text("from scriptvedit import *\n" + prelude
                     + f"shot = {call}\nshot.time(0.5)\n", encoding="utf-8")
    p.layer(str(layer))
    return p


def _plan(tmp_path, **kwargs):
    """Plan pass で blender() を呼んで Object を返す（鍵だけを見る）。"""
    p = sv.Project()
    p.configure(width=32, height=18, fps=10)
    p._mode = "plan"
    kwargs.setdefault("duration", 0.5)
    script = kwargs.pop("script", None) or _script(tmp_path)
    try:
        return sv.blender(str(script), **kwargs)
    finally:
        activate(None)


def _artifacts(tmp_path):
    return tmp_path / "__cache__" / "artifacts" / "blender"


# ---------------------------------------------------------------------------
# 鍵・dry_run（Blender も ffmpeg も呼ばない）
# ---------------------------------------------------------------------------

def test_dry_run_shape_and_render_key(tmp_path, fake):
    p = _project(tmp_path, "blender('scene.py', duration=0.5)")
    out = str(tmp_path / "out.mp4")
    cold = p.render(out, dry_run=True)
    items = list(cold["cache"].items())
    (track, blender_cmd), (video, encode) = items[-2:]
    key = os.path.basename(video)[:-len(".mp4")]
    assert track == os.path.join("__cache__", "artifacts", "blender", key + ".track.json")
    assert video == os.path.join("__cache__", "artifacts", "blender", key + ".mp4")
    assert blender_cmd == ["<BLENDER>", key]
    pattern = os.path.join("__cache__", "work", f"blender_{key}", "frames", "%06d.png")
    body = encode[encode.index("-framerate"):]
    assert body == ["-framerate", "10", "-start_number", "1", "-i", pattern, "-frames:v", "5",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "10", "-pix_fmt", "yuv444p",
                    "-an", video]
    assert encode[0] == "ffmpeg" and "-y" in encode
    assert _is_hold_artifact_path(video)
    # dry_run は Blender を起動せず、何も書かない（版を調べる --version は記録に残らない）
    assert "launch" not in _records(fake)
    assert not _artifacts(tmp_path).exists()
    assert not (tmp_path / "__cache__" / "work").exists()
    k1 = p.render_key(out)
    assert k1 == p.render_key(str(tmp_path / "other.mp4"))
    assert len(k1) == 16


def test_dry_run_cold_and_warm_match(tmp_path):
    p = _project(tmp_path, "blender('scene.py', duration=0.5)")
    out = str(tmp_path / "out.mp4")
    cold = p.render(out, dry_run=True)
    key_cold = p.render_key(out)
    track, video = list(cold["cache"])[-2:]
    os.makedirs(os.path.dirname(video), exist_ok=True)
    with open(video, "wb") as f:
        f.write(b"warm")
    with open(track, "w", encoding="utf-8") as f:
        f.write("{}")
    assert p.render(out, dry_run=True) == cold
    assert p.render_key(out) == key_cold


def test_key_is_independent_of_data_location(tmp_path):
    objs = []
    for name in ("one", "two"):
        folder = tmp_path / name
        (folder / "tiles" / "sub").mkdir(parents=True)
        (folder / "dem.bin").write_bytes(b"\x01\x02\x03")
        (folder / "tiles" / "a.txt").write_text("a", encoding="utf-8")
        (folder / "tiles" / "sub" / "b.txt").write_text("b", encoding="utf-8")
        objs.append(_plan(tmp_path, data=[str(folder / "dem.bin"), str(folder / "tiles")]))
    assert objs[0].source == objs[1].source
    # フォルダの中身が変われば鍵も変わる
    (tmp_path / "two" / "tiles" / "sub" / "b.txt").write_text("BB", encoding="utf-8")   # 大きさも変える（指紋の memo）
    assert _plan(tmp_path, data=[str(tmp_path / "two" / "dem.bin"),
                                 str(tmp_path / "two" / "tiles")]).source != objs[0].source
    # 名前が変われば鍵も変わる
    os.rename(tmp_path / "one" / "tiles" / "a.txt", tmp_path / "one" / "tiles" / "c.txt")
    assert _plan(tmp_path, data=[str(tmp_path / "one" / "dem.bin"),
                                 str(tmp_path / "one" / "tiles")]).source != objs[0].source


def test_key_follows_args_samples_seed_alpha_and_script(tmp_path):
    base = _plan(tmp_path, args={"view": [1, 2]})
    assert _plan(tmp_path, args={"view": (1, 2)}).source == base.source   # tuple は list と同じ
    assert _plan(tmp_path, args={"view": [1, 3]}).source != base.source
    assert _plan(tmp_path, args={"view": [1, 2]}, samples=8).source != base.source
    assert _plan(tmp_path, args={"view": [1, 2]}, seed=1).source != base.source
    alpha = _plan(tmp_path, args={"view": [1, 2]}, alpha=True)
    assert alpha.source.endswith(".webm") and base.source.endswith(".mp4")
    assert os.path.basename(alpha.source)[:16] != os.path.basename(base.source)[:16]
    assert _plan(tmp_path, args={"view": [1, 2]}, duration=0.6).source != base.source
    other = tmp_path / "other.py"
    other.write_text("def build(scene, args, data):\n    return 1\n", encoding="utf-8")
    assert _plan(tmp_path, args={"view": [1, 2]}, script=other).source != base.source
    assert base._track_path == base.source[:-len(".mp4")] + ".track.json"
    assert base._blender["frames"] == 5 and base._blender["size"] == [32, 18]
    assert base._generated_length == 0.5 and base._generated_dims == (32, 18)


def test_key_follows_args_values_exactly(tmp_path):
    """args の鍵はドライバへ渡す JSON の値そのもの（丸めない。int と float を分ける）"""
    def key(args):
        return _plan(tmp_path, args=args).source
    assert key({"s": 1e-07}) != key({"s": 2e-07})
    assert key({"n": 3}) != key({"n": 3.0})
    assert key({"x": 35.1234561}) != key({"x": 35.1234564})
    assert key({"a": 1, "b": 2}) == key({"b": 2, "a": 1})          # キーの順は鍵に入らない


def test_key_follows_blender_version_xy(tmp_path, fake, monkeypatch):
    monkeypatch.setenv("FAKE_BLENDER_VERSION", "Blender 5.3.1")
    a = _plan(tmp_path)
    assert a._blender["blender"] == "5.3"
    monkeypatch.setattr(backend, "_VERSIONS", {})
    monkeypatch.setenv("FAKE_BLENDER_VERSION", "Blender 5.3.0")
    assert _plan(tmp_path).source == a.source        # 修正版は同じ鍵
    monkeypatch.setattr(backend, "_VERSIONS", {})
    monkeypatch.setenv("FAKE_BLENDER_VERSION", "Blender 4.0.2")
    b = _plan(tmp_path)
    assert b._blender["blender"] == "4.0" and b.source != a.source
    # 版はプロセスに1回（キャッシュを消さなければ環境を変えても調べ直さない）
    monkeypatch.setenv("FAKE_BLENDER_VERSION", "Blender 9.9")
    assert _plan(tmp_path).source == b.source


def test_identity_without_blender(tmp_path):
    assert backend._blender_identity() == (None, "none")
    assert _plan(tmp_path)._blender["blender"] == "none"


def test_missing_blender_fails_only_real_render(tmp_path):
    p = _project(tmp_path, "blender('scene.py', duration=0.5)")
    out = str(tmp_path / "out.mp4")
    p.render(out, dry_run=True)
    with pytest.raises(RuntimeError, match="SCRIPTVEDIT_BLENDER"):
        p.render(out)
    assert not _artifacts(tmp_path).exists() or not list(_artifacts(tmp_path).iterdir())


# ---------------------------------------------------------------------------
# _finalize_hold_object の hit= / extra_cmds=
# ---------------------------------------------------------------------------

def _hold(tmp_path, *, dry, hit):
    from fractions import Fraction
    p = sv.Project()
    p._dry_run = dry
    calls = []
    path = os.path.join("__cache__", "artifacts", "frames", "x.mov")
    try:
        _finalize_hold_object(path, ["ffmpeg", "-y", path], [], 3, Fraction(10), lambda: calls.append("gen"),
                              hit=hit, extra_cmds={"a.json": ["<BLENDER>", "k"]})
    finally:
        activate(None)
    return p, calls


def test_finalize_hold_object_dry_run_does_not_call_hit(tmp_path):
    def hit():
        raise AssertionError("dry_run で hit を呼んだ")
    p, calls = _hold(tmp_path, dry=True, hit=hit)
    assert calls == []
    assert list(p._pending_compute_cmds.items()) == [
        ("a.json", ["<BLENDER>", "k"]),
        (os.path.join("__cache__", "artifacts", "frames", "x.mov"),
         ["ffmpeg", "-y", os.path.join("__cache__", "artifacts", "frames", "x.mov")])]


def test_finalize_hold_object_hit_decides_generation(tmp_path):
    # 0 バイトでない動画があっても hit が偽なら作り直す
    path = tmp_path / "__cache__" / "artifacts" / "frames" / "x.mov"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"old")
    _p, calls = _hold(tmp_path, dry=False, hit=lambda: False)
    assert calls == ["gen"]
    _p, calls = _hold(tmp_path, dry=False, hit=lambda: True)
    assert calls == []


# ---------------------------------------------------------------------------
# 代役の Blender での実生成
# ---------------------------------------------------------------------------

def _video_and_track(tmp_path, alpha=False):
    folder = _artifacts(tmp_path)
    videos = sorted(folder.glob("*.webm" if alpha else "*.mp4"))
    tracks = sorted(folder.glob("*.track.json"))
    assert len(videos) == 1 and len(tracks) == 1
    return videos[0], tracks[0]


def test_cold_render_with_fake_blender(tmp_path, fake):
    _need_ffmpeg()
    p = _project(tmp_path, "blender('scene.py', duration=0.5, args={'points': {'a': [1.5, 2.25], "
                           "'far': [100, 1]}})")
    p.render(str(tmp_path / "out.mp4"))   # Plan / Render の構造が一致しなければここで落ちる
    assert _rendered(fake) == [[1, 2, 3, 4, 5]]
    temps = [line for line in _records(fake) if line.startswith("temp=")]
    assert temps and temps[0].endswith(os.path.join("tmp"))   # 子の TEMP は作業フォルダの中
    video, track = _video_and_track(tmp_path)
    assert _count_video_frames(str(video)) == 5
    doc = json.loads(track.read_text(encoding="utf-8"))
    assert doc["version"] == 1 and doc["size"] == [32, 18] and doc["fps"] == "10"
    assert doc["frames"] == 5
    assert doc["points"]["a"] == {"x": [2.5, 3.5, 4.5, 5.5, 6.5], "y": [2.25] * 5, "vis": [1] * 5}
    assert doc["points"]["far"]["vis"] == [0] * 5
    # 成功したら作業フォルダは消す
    assert not list((tmp_path / "__cache__" / "work").glob("blender_*"))
    assert (tmp_path / "out.mp4").stat().st_size > 0


def test_second_render_hits_and_touches(tmp_path, fake):
    _need_ffmpeg()
    p = _project(tmp_path, "blender('scene.py', duration=0.5)")
    out = str(tmp_path / "out.mp4")
    p.render(out)
    video, track = _video_and_track(tmp_path)
    old = 1_000_000_000
    os.utime(video, (old, old))
    os.utime(track, (old, old))
    p.render(out)
    assert len(_rendered(fake)) == 1                 # 2回目は Blender を起動しない
    assert video.stat().st_mtime > old + 1 and track.stat().st_mtime > old + 1


def test_resume_after_crash(tmp_path, fake, monkeypatch):
    _need_ffmpeg()
    p = _project(tmp_path, "blender('scene.py', duration=0.5)")
    out = str(tmp_path / "out.mp4")
    monkeypatch.setenv("FAKE_BLENDER_CRASH_AT", "3")
    with pytest.raises(RuntimeError, match="3 コマ目で落ちます"):
        p.render(out)
    assert not list(_artifacts(tmp_path).glob("*.mp4"))
    assert not list(_artifacts(tmp_path).glob("*.track.json"))
    works = list((tmp_path / "__cache__" / "work").glob("blender_*"))
    assert len(works) == 1 and (works[0] / "blender.log").is_file()
    assert sorted(os.listdir(works[0] / "frames")) == ["000001.png", "000002.png"]
    monkeypatch.delenv("FAKE_BLENDER_CRASH_AT")
    p.render(out)
    assert _rendered(fake) == [[1, 2], [3, 4, 5]]    # 2回目は残りのコマだけを描く
    video, _track = _video_and_track(tmp_path)
    assert _count_video_frames(str(video)) == 5


@pytest.mark.parametrize("damage", ["empty_video", "broken_track", "missing_track", "missing_video"])
def test_leftovers_are_regenerated(tmp_path, fake, damage):
    _need_ffmpeg()
    p = _project(tmp_path, "blender('scene.py', duration=0.5)")
    out = str(tmp_path / "out.mp4")
    p.render(out)
    video, track = _video_and_track(tmp_path)
    if damage == "empty_video":
        video.write_bytes(b"")
    elif damage == "broken_track":
        track.write_text('{"version": 1, "size": [32, 18], "fps": "10", "frames": 4, "points": {}}',
                         encoding="utf-8")
    elif damage == "missing_track":
        track.unlink()
    else:
        video.unlink()
    p.render(out)
    assert len(_rendered(fake)) == 2
    video, track = _video_and_track(tmp_path)
    assert _count_video_frames(str(video)) == 5
    assert backend._read_track(str(track), size=(32, 18), fps="10", frames=5) is not None


def test_lock_held_by_another_process(tmp_path, fake):
    _need_ffmpeg()
    p = _project(tmp_path, "blender('scene.py', duration=0.5)")
    out = str(tmp_path / "out.mp4")
    video = list(p.render(out, dry_run=True)["cache"])[-1]
    key = os.path.basename(video)[:-len(".mp4")]
    work = tmp_path / "__cache__" / "work" / f"blender_{key}"
    work.mkdir(parents=True)
    fd = backend._acquire_lock(str(work / "lock"))
    try:
        with pytest.raises(RuntimeError, match="別のプロセスが同じ鍵を描いています"):
            p.render(out)
        assert "launch" not in _records(fake)
    finally:
        backend._release_lock(fd)
    p.render(out)
    assert len(_rendered(fake)) == 1


def test_alpha_makes_webm(tmp_path, fake):
    _need_ffmpeg()
    p = _project(tmp_path, "blender('scene.py', duration=0.5, alpha=True)")
    out = str(tmp_path / "out.mp4")
    dry = p.render(out, dry_run=True)
    video_path = list(dry["cache"])[-1]
    assert video_path.endswith(".webm")
    assert "libvpx-vp9" in dry["cache"][video_path] and "yuva420p" in dry["cache"][video_path]
    # 重ねるときは libvpx-vp9 で読む（ネイティブの VP9 は alpha を捨てる）
    main = dry["main"]
    assert main[main.index(video_path) - 2:main.index(video_path)] == ["libvpx-vp9", "-i"]
    p.render(out)
    video, _track = _video_and_track(tmp_path, alpha=True)
    assert _count_video_frames(str(video)) == 5
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream_tags=alpha_mode", "-of", "csv=p=0", str(video)],
                           capture_output=True, text=True).stdout.strip()
    assert probe == "1"


def test_data_objects_are_passed_as_png(tmp_path, fake):
    _need_ffmpeg()
    import struct
    import zlib

    def png(path, color):
        def chunk(tag, data):
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 6, 0, 0, 0))
                         + chunk(b"IDAT", zlib.compress((b"\0" + bytes(color) * 8) * 8))
                         + chunk(b"IEND", b""))
    png(tmp_path / "img.png", (10, 20, 30, 255))
    png(tmp_path / "s1.png", (200, 0, 0, 255))
    png(tmp_path / "s2.png", (0, 0, 220, 255))
    (tmp_path / "dem.bin").write_bytes(b"dem")
    prelude = ("img = Object('img.png').time(0.1)\n"
               "seq = stills([('s1.png', 0.2), ('s2.png', 0.2)]).time(0.4)\n")
    kept = []
    original = backend._last_frame_png

    def keep(obj, out, fps_text):
        original(obj, out, fps_text)
        copy = tmp_path / f"kept{len(kept)}.png"
        shutil.copy(out, copy)
        kept.append(copy)
    backend._last_frame_png, restore = keep, original
    p = _project(tmp_path, "blender('scene.py', duration=0.5, data=[img, seq, 'dem.bin'])",
                 prelude=prelude)
    try:
        p.render(str(tmp_path / "out.mp4"))
    finally:
        backend._last_frame_png = restore
    # 絵の列は最後の項目（青）のコマを渡す
    assert len(kept) == 1 and _first_pixel(kept[0])[:3] == (0, 0, 220)
    data = json.loads(next(line for line in _records(fake) if line.startswith("data="))[5:])
    assert data[0] == str(tmp_path / "img.png")
    assert data[1].endswith(os.path.join("data", "1.png")) and os.path.isabs(data[1])
    assert data[2] == str(tmp_path / "dem.bin")
    # data に渡した Object は消費され、画面には blender の動画だけが残る
    shown = [o for o in p.objects if getattr(o, "media_type", None) != "audio"]
    assert len(shown) == 1 and shown[0]._track_path is not None


def _first_pixel(path):
    """PNG の左上の画素（8bit の RGB / RGBA）。1行目の最初の画素はどのフィルタでも生の値"""
    import struct
    import zlib
    data = path.read_bytes()
    pos, idat, kind = 8, b"", None
    while pos < len(data):
        n, tag = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if tag == b"IHDR":
            kind = body[9]
        elif tag == b"IDAT":
            idat += body
        pos += 12 + n
    raw = zlib.decompress(idat)
    bpp = {2: 3, 6: 4}[kind]
    return tuple(raw[1:1 + bpp])


def test_formula_data_is_rendered_before_blender(tmp_path, fake, monkeypatch):
    """formula() の PNG（本レンダの直前に作る物）を data に渡しても、生成時に作って渡す"""
    _need_ffmpeg()
    made = []

    def fake_formula(spec, out, fn="formula"):
        os.makedirs(os.path.dirname(out), exist_ok=True)
        shutil.copy(tmp_path / "f.png", out)
        made.append(out)
    import struct
    import zlib

    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))
    (tmp_path / "f.png").write_bytes(
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\0" + bytes((1, 2, 3, 255)) * 8) * 8)) + chunk(b"IEND", b""))
    monkeypatch.setattr(backend, "_render_formula_png", fake_formula)
    p = _project(tmp_path, "blender('scene.py', duration=0.5, data=[f])",
                 prelude="f = formula(r'x^2')\n")
    p.render(str(tmp_path / "out.mp4"), dry_run=True)
    assert made == []
    p.render(str(tmp_path / "out.mp4"))
    assert len(made) == 1
    data = json.loads(next(line for line in _records(fake) if line.startswith("data="))[5:])
    assert data[0] == os.path.abspath(made[0])


def test_failed_blender_reports_log_tail(tmp_path, fake, monkeypatch):
    _need_ffmpeg()
    p = _project(tmp_path, "blender('scene.py', duration=0.5)")
    monkeypatch.setenv("FAKE_BLENDER_FAIL", "driver exploded here")
    with pytest.raises(RuntimeError, match="driver exploded here"):
        p.render(str(tmp_path / "out.mp4"))
    assert not list(_artifacts(tmp_path).glob("*.mp4"))


# ---------------------------------------------------------------------------
# 本物の Blender（ドライバ・svb）での実レンダ（--realrender-all。Blender が無ければ skip）
# ---------------------------------------------------------------------------

# 平らな所の3地点と、真ん中の山（円錐。半径 3km・高さ 1000m）。外は標高 0
_REAL_VIEW = [35.0, 138.0, 35.25, 138.5]
_REAL_POINTS = {"a": [35.03, 138.05], "b": [35.21, 138.12], "c": [35.08, 138.44]}
_REAL_SCRIPT = """import svb


def build(scene, args, data):
    view = tuple(args["view"])
    svb.use_view(view)
    svb.terrain(data[0], (tuple(args["dem_center"]), args["dem_km"]))
    svb.sun()
    svb.camera_top(view, frame=1)
    for name, coord in args["points"].items():
        svb.track(name, tuple(coord))
    svb.track("peak", tuple(args["dem_center"]), occlude=True)
    # 最後のコマへ向けてカメラを東へずらす（track が動く）
    if scene.frame_end > 1:
        cam = scene.camera
        cam.location.x += 2.0
        cam.keyframe_insert("location", frame=scene.frame_end)
"""


@pytest.fixture
def real(tmp_path, monkeypatch):
    """本物の Blender を指す。無ければ skip。"""
    if _REAL_BLENDER is None:
        pytest.skip("Blender 実行ファイルが無い環境（SCRIPTVEDIT_BLENDER も PATH の blender も無い。"
                    "通常機能は任意依存）")
    _need_ffmpeg()
    monkeypatch.setenv("SCRIPTVEDIT_BLENDER", _REAL_BLENDER)
    return _REAL_BLENDER


def _real_dem(path, center, km, n=160):
    """GSI の符号化の自作 DEM（円錐の山。外は標高 0）。範囲は ((中心), km) の正方形。"""
    import math
    import struct
    import zlib
    res = km / n
    rows = []
    for i in range(n):
        row = bytearray()
        for j in range(n):
            r = math.hypot((j + 0.5 - n / 2) * res, (n / 2 - i - 0.5) * res)
            v = int(round(max(0.0, 1000.0 * (1 - r / 3.0)) * 100))
            row += bytes(((v >> 16) & 255, (v >> 8) & 255, v & 255))
        rows.append(b"\0" + bytes(row))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b""))


def _real_setup(tmp_path, *, size=(320, 180), fps=10, duration=0.3, samples=2, alpha=False):
    lat0 = (_REAL_VIEW[0] + _REAL_VIEW[2]) / 2
    center = [lat0, (_REAL_VIEW[1] + _REAL_VIEW[3]) / 2]
    _real_dem(tmp_path / "dem.png", center, 80.0)
    (tmp_path / "region.py").write_text(_REAL_SCRIPT, encoding="utf-8")
    args = {"view": _REAL_VIEW, "dem_center": center, "dem_km": 80.0, "points": _REAL_POINTS}
    p = sv.Project()
    p.configure(width=size[0], height=size[1], fps=fps)
    layer = tmp_path / "layer.py"
    layer.write_text(
        "from scriptvedit import *\n"
        f"shot = blender('region.py', duration={duration!r}, args={args!r}, data=['dem.png'], "
        f"samples={samples}, alpha={alpha!r})\n", encoding="utf-8")
    p.layer(str(layer))
    return p


def _decode_rgb(path, w, h):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return [raw[i:i + w * h * 3] for i in range(0, len(raw), w * h * 3)]


@pytest.mark.realrender
def test_real_blender_video_track_and_cache(tmp_path, real, monkeypatch):
    """本物の Blender: 動画と track・cold / warm の dry_run・2回目は起動しない。"""
    p = _real_setup(tmp_path)
    out = str(tmp_path / "out.mp4")
    cold = p.render(out, dry_run=True)
    key_cold = p.render_key(out)
    assert cold["cache"][list(cold["cache"])[-2]] == ["<BLENDER>", os.path.basename(
        list(cold["cache"])[-1])[:-len(".mp4")]]
    p.render(out)
    video, track = _video_and_track(tmp_path)
    assert _count_video_frames(str(video)) == 3
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height,pix_fmt", "-of", "csv=p=0", str(video)],
                           capture_output=True, text=True).stdout.strip()
    assert probe == "320,180,yuv444p"
    doc = backend._read_track(str(track), size=(320, 180), fps="10", frames=3)
    assert doc is not None and set(doc["points"]) == {"a", "b", "c", "peak"}
    assert doc["points"]["a"]["vis"] == [1, 1, 1]
    # カメラが東へ 2km 動くので、点は画面で左へ動く
    xs = doc["points"]["a"]["x"]
    assert xs[0] > xs[1] > xs[2]
    assert not list((tmp_path / "__cache__" / "work").glob("blender_*"))
    # cold / warm の dry_run が同じ
    assert p.render(out, dry_run=True) == cold
    assert p.render_key(out) == key_cold
    # 2回目は Blender を起動しない
    monkeypatch.setattr(backend, "_run_blender",
                        lambda *a, **k: pytest.fail("命中したのに Blender を起動した"))
    p.render(out)


@pytest.mark.realrender
def test_real_blender_flat_points_match_geomap(tmp_path, real):
    """平らな所の3地点の1コマ目の track が、geomap(view=同じ視点) の figure.xy と 2px 以内。"""
    pytest.importorskip("numpy", reason="numpy が無い環境")
    pytest.importorskip("cv2", reason="opencv-python（numpy と一緒に入る図の依存）が無い環境")
    pytest.importorskip("PIL", reason="Pillow が無い環境")
    from scriptvedit.fx_geomap import geomap
    p = _real_setup(tmp_path, duration=0.1)
    p.render(str(tmp_path / "out.mp4"))
    _video, track = _video_and_track(tmp_path)
    doc = json.loads(track.read_text(encoding="utf-8"))
    g = sv.Project()
    g.configure(width=320, height=180, fps=10)
    g._dry_run = True
    try:
        fig = geomap(tuple(_REAL_VIEW), basemap=False).build().figure
    finally:
        activate(None)
    worst = 0.0
    for name, coord in _REAL_POINTS.items():
        gx, gy = fig.xy(tuple(coord))
        pt = doc["points"][name]
        assert pt["vis"][0] == 1
        worst = max(worst, abs(pt["x"][0] - gx), abs(pt["y"][0] - gy))
    print(f"track と figure.xy の差の最大: {worst:.4f}px")
    assert worst <= 2.0


@pytest.mark.realrender
def test_real_blender_resume_after_interruption(tmp_path, real, monkeypatch):
    """中断の後は残りのコマだけを描き、再開したコマは通しで描いたコマと同じ画素。"""
    p = _real_setup(tmp_path, duration=0.3, alpha=True)
    out = str(tmp_path / "out.mp4")
    real_collect = backend._collect_track

    def interrupted(*a, **k):
        raise RuntimeError("テストの中断")
    monkeypatch.setattr(backend, "_collect_track", interrupted)
    with pytest.raises(RuntimeError, match="テストの中断"):
        p.render(out)
    work = next((tmp_path / "__cache__" / "work").glob("blender_*"))
    frames = work / "frames"
    assert sorted(f for f in os.listdir(frames) if not f.startswith(".")) == [
        "000001.png", "000002.png", "000003.png"]
    before = {f: _decode_rgb(frames / f, 320, 180)[0] for f in ("000002.png", "000003.png")}
    (frames / "000002.png").unlink()
    data = (frames / "000003.png").read_bytes()
    (frames / "000003.png").write_bytes(data[:len(data) // 2])       # 書きかけの残骸
    # 再開した PNG を見るため、成功の後の作業フォルダの片付けを止める
    monkeypatch.setattr(backend, "_collect_track", real_collect)
    monkeypatch.setattr(backend.shutil, "rmtree", lambda *a, **k: None)
    p.render(out)
    log = (work / "blender.log").read_text(encoding="utf-8", errors="replace").splitlines()
    second = [ln.strip() for ln in log if ln.startswith("svb: frame")][3:]
    assert second == ["svb: frame 1/3 skipped", "svb: frame 2/3 rendered", "svb: frame 3/3 rendered"]
    for name, pixels in before.items():
        assert _decode_rgb(frames / name, 320, 180)[0] == pixels, name
    video, _track = _video_and_track(tmp_path, alpha=True)
    assert _count_video_frames(str(video)) == 3
