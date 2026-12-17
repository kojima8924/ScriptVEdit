# -*- coding: utf-8 -*-
"""Blender を別プロセスで呼ぶ: JSON 駆動の切り絵 puppet_clip() と、script で組むシーンの blender()。

bpy はこのモジュールには import しない。Blender が無い環境でも通常の
ScriptVEdit、マニフェストと dry_run は使える。実生成だけ外部 Blender が要る。
実行ファイルの探し方・版・起動（ログ・一時フォルダ・異常終了の文）は2つで共有する。
"""
import copy
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from scriptvedit.cache import (
    _BLENDER_KIND, _file_fingerprint, _is_cache_artifact_path, _sig_key, _src_signature,
    _touch_hit,
)
from scriptvedit.context import current_project
from scriptvedit.ffmpeg import (
    _atomic_write_text, _decoder_input_args, _run_ffmpeg, _unique_tmp_path,
)
from scriptvedit.filters.video import _fps_fraction
from scriptvedit.formula import _render_formula_png
from scriptvedit.objects import Object
from scriptvedit.state import _ARTIFACT_DIR, _CACHE_DIR, _ENGINE_VER
from scriptvedit.stillseq import (
    _commit_verified, _finalize_hold_object, _fps_text, _resolve_fps,
    _resolve_size, _round_frame, _sec_fraction,
)

# puppet_clip の描き方の版。ワーカー（blender_runtime.py）・ジョブの形を変えたら上げる（鍵に入る。
# ワーカー・実行ファイルの内容指紋は入れない）。2: 鍵を Blender の版 X.Y にした
_PUPPET_VERSION = "2"
_RUNTIME = Path(__file__).with_name("blender_runtime.py")
_NODE_FIELDS = {"id", "parent", "position", "pivot", "size", "image", "color",
                "shape", "rotation", "scale", "opacity", "z"}
_PROPERTIES = {"position", "rotation", "scale", "opacity"}


def _number(value, field, minimum=None, maximum=None):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or (minimum is not None and value < minimum)
            or (maximum is not None and value > maximum)):
        raise ValueError(f"puppet_clip: {field} の数値が不正です: {value!r}")
    return float(value)


def _pair(value, field, minimum=None, maximum=None):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"puppet_clip: {field} は数値2つの配列にしてください")
    return [_number(v, field, minimum, maximum) for v in value]


def _document(value, field):
    if isinstance(value, (str, os.PathLike)):
        path = Path(value).resolve()
        with path.open(encoding="utf-8-sig") as source:
            obj = json.load(source)
        return obj, path.parent, [str(path)]
    if not isinstance(value, dict):
        raise TypeError(f"puppet_clip: {field} は JSON ファイルか dict にしてください")
    return copy.deepcopy(value), Path.cwd(), []


def _check_fields(obj, allowed, field):
    if not isinstance(obj, dict):
        raise ValueError(f"puppet_clip: {field} は object にしてください")
    extra = set(obj) - allowed
    if extra:
        raise ValueError(f"puppet_clip: {field} に未対応のキーがあります: {sorted(extra)}")


def _normalize_rig(rig):
    data, base, deps = _document(rig, "rig")
    _check_fields(data, {"schema", "canvas", "nodes"}, "rig")
    if data.get("schema", 1) != 1:
        raise ValueError("puppet_clip: rig.schema は 1 にしてください")
    canvas = list(_resolve_size("puppet_clip", data.get("canvas", [1280, 720])))
    nodes = data.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise ValueError("puppet_clip: rig.nodes は空でない配列にしてください")
    normalized, ids = [], set()
    for i, node in enumerate(nodes):
        field = f"nodes[{i}]"
        _check_fields(node, _NODE_FIELDS, field)
        name = node.get("id")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", name):
            raise ValueError(f"puppet_clip: {field}.id は英数字・_・- の識別子にしてください")
        if name in ids:
            raise ValueError(f"puppet_clip: node.id が重複しています: {name}")
        ids.add(name)
        n = {
            "id": name,
            "parent": node.get("parent"),
            "position": _pair(node.get("position", [0, 0]), field + ".position"),
            "pivot": _pair(node.get("pivot", [.5, .5]), field + ".pivot", 0, 1),
            "size": _pair(node.get("size", [100, 100]), field + ".size", .000001),
            "rotation": _number(node.get("rotation", 0), field + ".rotation"),
            "scale": _pair(node.get("scale", [1, 1]), field + ".scale"),
            "opacity": _number(node.get("opacity", 1), field + ".opacity", 0, 1),
            "z": _number(node.get("z", 0), field + ".z"),
        }
        if n["parent"] is not None and not isinstance(n["parent"], str):
            raise ValueError(f"puppet_clip: {field}.parent は node.id にしてください")
        if "image" in node and "color" in node:
            raise ValueError(f"puppet_clip: {field} の image と color はどちらか一方です")
        if "image" in node:
            if not isinstance(node["image"], str) or not node["image"]:
                raise ValueError(f"puppet_clip: {field}.image は画像パスにしてください")
            path = (base / node["image"]).resolve()
            if not path.is_file():
                raise FileNotFoundError(f"puppet_clip: 画像が見つかりません: {path}")
            if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".tga", ".bmp"}:
                raise ValueError(f"puppet_clip: image はラスター画像にしてください: {path}")
            n["image"] = str(path)
            deps.append(str(path))
        elif "color" in node:
            color = node["color"]
            if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", color):
                raise ValueError(f"puppet_clip: {field}.color は #RRGGBB か #RRGGBBAA です")
            n["color"] = color.lower()
        shape = node.get("shape", "rect")
        if shape not in ("rect", "ellipse"):
            raise ValueError(f"puppet_clip: {field}.shape は rect / ellipse です")
        if "image" in n and shape != "rect":
            raise ValueError("puppet_clip: 画像ノードは shape=rect を使用します")
        n["shape"] = shape
        normalized.append(n)
    parents = {n["id"]: n["parent"] for n in normalized}
    for name in ids:
        chain = set()
        while name is not None:
            if name not in parents:
                raise ValueError(f"puppet_clip: 存在しない parent です: {name}")
            if name in chain:
                raise ValueError(f"puppet_clip: parent が循環しています: {name}")
            chain.add(name)
            name = parents[name]
    return {"schema": 1, "canvas": canvas, "nodes": normalized}, deps


def _normalize_motion(motion, ids, duration):
    if motion is None:
        data, deps = {}, []
    else:
        data, _base, deps = _document(motion, "motion")
    _check_fields(data, {"schema", "duration", "tracks"}, "motion")
    if data.get("schema", 1) != 1:
        raise ValueError("puppet_clip: motion.schema は 1 にしてください")
    if duration is None:
        duration = data.get("duration")
    duration = _number(duration, "duration", .000001)
    tracks = data.get("tracks", [])
    if not isinstance(tracks, list):
        raise ValueError("puppet_clip: motion.tracks は配列にしてください")
    normalized, seen = [], set()
    for i, track in enumerate(tracks):
        field = f"tracks[{i}]"
        _check_fields(track, {"node", "property", "keys", "interpolation"}, field)
        node, prop = track.get("node"), track.get("property")
        if node not in ids or prop not in _PROPERTIES:
            raise ValueError(f"puppet_clip: {field} の node / property が不正です")
        if (node, prop) in seen:
            raise ValueError(f"puppet_clip: 同一プロパティの track が重複しています: {node}.{prop}")
        seen.add((node, prop))
        mode = track.get("interpolation", "smooth")
        if mode not in ("linear", "smooth", "step"):
            raise ValueError(f"puppet_clip: {field}.interpolation は linear / smooth / step です")
        keys = track.get("keys")
        if not isinstance(keys, list) or not keys:
            raise ValueError(f"puppet_clip: {field}.keys は空でない配列にしてください")
        output, previous = [], -1.0
        for key in keys:
            if not isinstance(key, (list, tuple)) or len(key) != 2:
                raise ValueError(f"puppet_clip: {field}.keys は [秒, 値] の配列です")
            when = _number(key[0], field + ".keys.time", 0)
            if when <= previous:
                raise ValueError(f"puppet_clip: {field}.keys の秒は重複しない昇順にしてください")
            previous = when
            value = (_pair(key[1], field + ".keys.value") if prop in ("position", "scale")
                     else _number(key[1], field + ".keys.value", 0 if prop == "opacity" else None,
                                  1 if prop == "opacity" else None))
            output.append([when, value])
        normalized.append({"node": node, "property": prop, "keys": output,
                           "interpolation": mode})
    return {"tracks": normalized}, duration, deps


# ---------------------------------------------------------------------------
# Blender の実行ファイル・版・起動（puppet_clip() と blender() が共有する）
# ---------------------------------------------------------------------------

# 実行ファイルを指す環境変数（無ければ PATH の blender）
_BLENDER_ENV = "SCRIPTVEDIT_BLENDER"
# 実行ファイルの絶対パス → 版 "X.Y"（調べられなければ "none"）。プロセスにつき実行ファイルごとに1回
_VERSIONS = {}


def _find_blender():
    """Blender の実行ファイルの絶対パス（無ければ None）。

    SCRIPTVEDIT_BLENDER があればそれだけを見る（指した先が無ければ PATH へ落ちずに None。
    書いた実行ファイルと違う Blender で黙って描かないため）。無ければ PATH の blender。
    """
    named = os.environ.get(_BLENDER_ENV, "")
    found = shutil.which(named if named else "blender")
    return os.path.abspath(found) if found else None


def _probe_version(executable):
    """[exe, "--version"] の最初の空でない行の「Blender X.Y」から "X.Y"（読めなければ "none"）。"""
    try:
        out = subprocess.run([executable, "--version"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=120, check=False)
    except (OSError, subprocess.SubprocessError):
        return "none"
    if out.returncode:
        return "none"
    for line in out.stdout.decode("utf-8", "replace").splitlines():
        if line.strip():
            m = re.match(r"Blender (\d+)\.(\d+)", line.strip())
            return f"{m.group(1)}.{m.group(2)}" if m else "none"
    return "none"


def _blender_identity():
    """(実行ファイルの絶対パス か None, 版 "X.Y" か "none")。

    版は実行ファイルごとにプロセスで1回だけ調べる（dry_run でも。起動は 0.2 秒ほど）。
    鍵には版の X.Y だけを入れる（修正版 X.Y.Z の入れ替えで数時間の描画を捨てない。
    実行ファイルの内容指紋は入れない）。
    """
    executable = _find_blender()
    if executable is None:
        return None, "none"
    if executable not in _VERSIONS:
        _VERSIONS[executable] = _probe_version(executable)
    return executable, _VERSIONS[executable]


def _require_blender(what, executable, version):
    """実レンダの前に、実行ファイルと版が揃っていることを確かめる（無ければ RuntimeError）。"""
    if executable is None:
        raise RuntimeError(
            f"{what}: Blender が見つかりません。環境変数 {_BLENDER_ENV} に実行ファイルのパスを"
            "書くか、blender を PATH に入れてください（dry_run と通常の機能は Blender なしで"
            "使えます）")
    if version == "none":
        raise RuntimeError(
            f"{what}: Blender の版を調べられませんでした（{executable} --version の1行目が"
            "「Blender X.Y」ではありません）。Blender の実行ファイルを指しているか確かめてください")


def _log_tail(log_path, limit=16000):
    try:
        with open(log_path, "rb") as log:
            log.seek(max(0, os.path.getsize(log_path) - limit))
            return log.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _run_blender(cmd, work, *, what, timeout=None, progress=False):
    """Blender を1回起動して終わるまで待つ（puppet_clip() と blender() の共通の起動）。

    - 子の TEMP・TMP・TMPDIR を work/tmp へ向ける（Cycles のタイルの exr・blender.crash.txt が
      システムの一時フォルダに残らない。M3 の実測）。
    - 標準出力と標準エラーは work/blender.log へ追記する。progress なら、ドライバの進み具合の
      行（"svb: frame k/N …"）だけ親の標準出力へも流す。
    - 終了コードが 0 でなければ、ログの末尾（約 16KB）と tmp/blender.crash.txt を付けた
      RuntimeError（メモリ不足は Python の例外ではなくプロセスの異常終了になる）。
    - 親が中断されたら子を止めてから例外を伝える（作業フォルダは残る）。
    """
    tmp = os.path.join(work, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = dict(os.environ)
    for name in ("TEMP", "TMP", "TMPDIR"):
        env[name] = os.path.abspath(tmp)
    log_path = os.path.join(work, "blender.log")
    with open(log_path, "ab") as log:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, env=env)

        def pump():
            for line in proc.stdout:
                log.write(line)
                if progress and line.lstrip().startswith(b"svb: frame "):
                    print(line.decode("utf-8", "replace").rstrip(), flush=True)

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            proc.kill()
            proc.wait()
            reader.join()
            raise RuntimeError(f"{what}: Blender が {timeout} 秒で終了しませんでした") from exc
        except BaseException:
            proc.kill()
            proc.wait()
            raise
        reader.join()
        proc.stdout.close()
    if code:
        message = f"{what}: Blender が失敗しました（終了コード {code}）\n{_log_tail(log_path)}"
        crash = os.path.join(tmp, "blender.crash.txt")
        if os.path.isfile(crash):
            message += f"\n--- blender.crash.txt ---\n{_log_tail(crash)}"
        raise RuntimeError(message)


def _render_batch(job, executable, version, cache_path, encode_cmd, timeout):
    _require_blender("puppet_clip", executable, version)
    out_dir = os.path.dirname(cache_path)
    tmp_path = _unique_tmp_path(cache_path)
    try:
        # Blender は .blend の無いシーンで相対パスの出力先をドライブの根へ解決する（5.3 で実測）ので、
        # ワーカーへ渡すパスは絶対パスにする。
        with tempfile.TemporaryDirectory(prefix="puppet_", dir=os.path.abspath(out_dir)) as work:
            job_path = os.path.join(work, "job.json")
            frames_dir = os.path.join(work, "frames")
            os.mkdir(frames_dir)
            _atomic_write_text(job_path, json.dumps(job, ensure_ascii=False, sort_keys=True))
            cmd = [executable, "--background", "--factory-startup", "--disable-autoexec",
                   "--python-exit-code", "1", "--python", str(_RUNTIME), "--",
                   "--job", job_path, "--output", frames_dir]
            _run_blender(cmd, work, what="puppet_clip", timeout=timeout)
            expected = [os.path.join(frames_dir, f"{i:06d}.png") for i in range(1, job["n_frames"] + 1)]
            if any(not os.path.isfile(p) or os.path.getsize(p) < 24 for p in expected):
                raise RuntimeError("puppet_clip: Blender の出力フレームが不足しています。キャッシュには書きません")
            run_cmd = [tmp_path if item == cache_path else item for item in encode_cmd]
            run_cmd[run_cmd.index("-i") + 1] = os.path.join(frames_dir, "%06d.png")
            _run_ffmpeg(run_cmd, timeout=timeout, context="Blender puppet の RGBA 符号化", echo=False)
            _commit_verified(tmp_path, cache_path, job["n_frames"], "Blender puppet")
    finally:
        try:
            os.remove(tmp_path)
        except FileNotFoundError:
            pass


def puppet_clip(rig, motion=None, *, duration=None, fps=None, size=None,
                samples=8, seed=0, timeout=600):
    """Blender で切り絵リグを動かし、透過動画の Object を返す。

    rig: schema=1、canvas=[幅,高さ]、nodes の JSON ファイルか dict。
      画像パスは rig JSON の親ディレクトリ基準（dict は現在のディレクトリ基準）。
      ノードは id / parent / position / pivot / size / image または color / shape /
      rotation / scale / opacity / z。親子の移動・回転・拡大縮小を継承する。
    motion: duration と tracks の JSON ファイルか dict。track は node / property /
      keys=[[秒,値],...] / interpolation。property は position / rotation / scale /
      opacity、補間は smooth / linear / step。キーの外側は端の値を保持する。
    duration: 秒。省略時は motion.duration。最も近いフレーム数へ丸める。
    fps: 省略時は Project の fps。size: 出力寸法。省略時は rig.canvas。
    samples: Cycles のサンプル数。CPU / Standard sRGB / RGBA で固定する。
    seed: レンダの乱数シード。timeout: Blender と FFmpeg それぞれの上限秒。

    Blender の実行ファイルは環境変数 SCRIPTVEDIT_BLENDER → PATH の blender（blender() と同じ）。
    無ければ実生成は RuntimeError（dry_run は通る）。

    1素材につき Blender を1回だけ起動し、全コマを生成して可逆 qtrle MOV にまとめる。
    time() で尺を伸ばすと最後の絵を保持する。音声は無い。キャッシュはリグ・動き・
    画像内容・寸法・fps・samples・seed・Blender の版（X.Y）で決まる（実行ファイル・
    ワーカーの内容指紋は入らない。ワーカーを直したら _PUPPET_VERSION を上げる）。
    dry_run では Blender 起動もファイル生成もせず、2段の予定コマンドを返す。
    """
    rig_data, deps = _normalize_rig(rig)
    motion_data, duration, motion_deps = _normalize_motion(
        motion, {n["id"] for n in rig_data["nodes"]}, duration)
    deps.extend(motion_deps)
    fps_frac = _fps_fraction(_resolve_fps("puppet_clip", fps))
    n_frames = max(1, _round_frame(_sec_fraction(duration), fps_frac))
    size = _resolve_size("puppet_clip", size if size is not None else rig_data["canvas"])
    if any(value < 4 or value > 65536 for value in size):
        raise ValueError("puppet_clip: size の各辺は Blender の制限に合わせて 4〜65536 px にしてください")
    for name, value, lo, hi in (("samples", samples, 1, 4096), ("seed", seed, 0, 2147483647)):
        if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
            raise ValueError(f"puppet_clip: {name} は {lo}〜{hi} の整数にしてください")
    timeout = _number(timeout, "timeout", .001)
    executable, version = _blender_identity()
    job = {"rig": rig_data, "motion": motion_data, "n_frames": n_frames,
           "fps": _fps_text(fps_frac), "size": list(size), "samples": samples, "seed": seed}
    signature = copy.deepcopy(job)
    for node in signature["rig"]["nodes"]:
        if "image" in node:
            node["image"] = _file_fingerprint(node["image"])
    # ファイルの置き場所・JSON の書式・timeout は描画結果を変えないので鍵に入れない。
    key = _sig_key(["blender_puppet", _PUPPET_VERSION, _ENGINE_VER,
                    json.dumps(signature, sort_keys=True, separators=(",", ":")),
                    f"blender={version}"])
    cache_path = os.path.join(_ARTIFACT_DIR, _BLENDER_KIND, key + ".mov")
    work = os.path.join(_CACHE_DIR, "work", "blender", key)
    pattern = os.path.join(work, "frames", "%06d.png")
    cmd = ["ffmpeg", "-y", "-framerate", _fps_text(fps_frac), "-start_number", "1",
           "-i", pattern, "-vf", "format=argb", "-frames:v", str(n_frames),
           "-c:v", "qtrle", "-g", "1000000", "-an", cache_path]
    obj = _finalize_hold_object(
        cache_path, cmd, deps, n_frames, fps_frac,
        lambda: _render_batch(job, executable, version, cache_path, cmd, timeout), dims=size,
        extra_cmds={pattern: ["<BLENDER>", key]})
    obj._puppet = {"schema": 1, "frames": n_frames, "fps": _fps_text(fps_frac),
                   "size": list(size), "blender": version, "cache_key": key}
    return obj


# ---------------------------------------------------------------------------
# blender(): Python の script で組んだシーンを描き、点の画面座標の表（track）を出す
# ---------------------------------------------------------------------------

# ドライバ（templates/blender/driver.py）・svb（svb.py・svb_geo.py）を変えたら上げる（鍵に入る。
# ドライバの内容指紋は入れない）
_BLENDER_VER = "1"
# job.json と track.json の形の版（ドライバとの取り決め）
_TRACK_VER = 1
_DRIVER = Path(__file__).parent / "templates" / "blender" / "driver.py"
_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_PNG_END = b"\x00\x00\x00\x00IEND\xaeB`\x82"


def _png_complete(path):
    """PNG として書き終わっているか（先頭の署名 8 バイトと末尾の IEND の塊）。"""
    try:
        size = os.path.getsize(path)
        if size < len(_PNG_SIG) + len(_PNG_END):
            return False
        with open(path, "rb") as f:
            head = f.read(len(_PNG_SIG))
            f.seek(size - len(_PNG_END))
            tail = f.read(len(_PNG_END))
    except OSError:
        return False
    return head == _PNG_SIG and tail == _PNG_END


def _finite(v):
    return (not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v))


def _read_row(path, frame):
    """ドライバが書いた1コマの行 {"frame": f, "points": {名前: [x, y, vis]}} の points（壊れていれば None）。"""
    try:
        with open(path, encoding="utf-8") as f:
            row = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(row, dict) or row.get("frame") != frame or isinstance(row.get("frame"), bool):
        return None
    points = row.get("points")
    if not isinstance(points, dict):
        return None
    for name, p in points.items():
        if (not isinstance(name, str) or not name or not isinstance(p, list) or len(p) != 3
                or not _finite(p[0]) or not _finite(p[1]) or p[2] not in (0, 1)
                or isinstance(p[2], bool)):
            return None
    return points


def _read_track(path, *, size, fps, frames):
    """track.json を読んで形・version・size・fps・frames を確かめる（合わなければ None）。

    size: (幅, 高さ)、fps: 正規化した表記（"30"・"30000/1001"）、frames: コマ数。
    """
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    if (not isinstance(doc, dict) or doc.get("version") != _TRACK_VER
            or isinstance(doc.get("version"), bool)
            or doc.get("size") != [int(size[0]), int(size[1])]
            or doc.get("fps") != fps
            or doc.get("frames") != frames or isinstance(doc.get("frames"), bool)):
        return None
    points = doc.get("points")
    if not isinstance(points, dict):
        return None
    for name, p in points.items():
        if not isinstance(name, str) or not name or not isinstance(p, dict) or set(p) != {"x", "y", "vis"}:
            return None
        xs, ys, vis = p["x"], p["y"], p["vis"]
        if not all(isinstance(a, list) and len(a) == frames for a in (xs, ys, vis)):
            return None
        if not all(_finite(v) for v in xs) or not all(_finite(v) for v in ys):
            return None
        if any(v not in (0, 1) or isinstance(v, bool) for v in vis):
            return None
    return doc


def _folder_signature(path):
    """フォルダの署名（中のファイルの「相対名（/ 区切り）と内容指紋」を名前順に並べた鍵）と中のファイル。"""
    entries = []
    for root, dirs, files in os.walk(path):
        dirs.sort()
        for name in files:
            full = os.path.join(root, name)
            rel = os.path.relpath(full, path).replace(os.sep, "/")
            entries.append((rel, full))
    entries.sort()
    sig = _sig_key([f"{rel}:{_file_fingerprint(full)}" for rel, full in entries])
    return f"dir={sig}", [full for _rel, full in entries]


def _blender_data(data):
    """data の並びを検証して、要素ごとの {"kind", "path" / "obj", "sig", "deps"} にする。

    kind: "file"（ファイル・画像の Object）、"dir"（フォルダ）、"last"（絵の列の生成物の
    最後のコマを生成時に PNG にして渡す Object）。
    """
    if (isinstance(data, (str, bytes, os.PathLike, Object))
            or not isinstance(data, (list, tuple))):
        raise ValueError(
            "blender: data はファイル・フォルダ・Object の並び（list / tuple）にしてください: "
            f"{data!r}")
    items = []
    for i, item in enumerate(data):
        if isinstance(item, Object):
            if item.transforms or item.effects or item.audio_effects:
                raise ValueError(
                    f"blender: data[{i}] の Object に Effect・Transform が付いています。data には"
                    "素材のままの Object を渡してください（加工した絵は compute() などで別に作る）")
            if item._hold_seq is not None:
                items.append({"kind": "last", "obj": item, "sig": f"last:{_src_signature(item.source)}",
                              "deps": [item.source]})
            elif item.media_type == "image":
                path = item.source
                if not _is_cache_artifact_path(path) and not os.path.isfile(path):
                    raise FileNotFoundError(f"blender: data[{i}] の画像が見つかりません: {path}")
                items.append({"kind": "file", "path": path, "sig": _src_signature(path),
                              "deps": [path], "obj": item})
            else:
                raise ValueError(
                    f"blender: data[{i}] の Object は画像か、stills()・frames()・図・blender() の"
                    f"生成物にしてください（{item.media_type} は渡せません）")
        elif isinstance(item, (str, os.PathLike)):
            path = os.fspath(item)
            if os.path.isdir(path):
                sig, files = _folder_signature(path)
                items.append({"kind": "dir", "path": path, "sig": sig, "deps": files})
            elif os.path.isfile(path) or _is_cache_artifact_path(path):
                items.append({"kind": "file", "path": path, "sig": _src_signature(path),
                              "deps": [path]})
            else:
                raise FileNotFoundError(f"blender: data[{i}] のファイルが見つかりません: {path}")
        else:
            raise TypeError(
                f"blender: data[{i}] はファイル・フォルダのパスか Object にしてください: {item!r}")
    return items


def _require_str_keys(value):
    """dict のキーが全部 str か（json.dumps は数・bool・None のキーを黙って文字列にするので先に止める）"""
    if isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str):
                raise TypeError(f"キーは文字列にしてください: {k!r}")
            _require_str_keys(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _require_str_keys(v)


def _blender_args(args):
    """args（JSON にできる値の dict か None）を (ドライバへ渡す値, 鍵の正規形の JSON 文字列) にする。"""
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise ValueError(f"blender: args は JSON にできる値の dict にしてください: {args!r}")
    try:
        _require_str_keys(args)
        payload = json.loads(json.dumps(args, allow_nan=False, ensure_ascii=False))
        # 鍵はドライバへ渡すのと同じ値の正規の JSON（float は repr の往復で値が決まり、int と float の
        # 区別も残る。framekit.norm の丸めを使うと 1e-07 と 2e-07、3 と 3.0 が同じ鍵になり誤命中する）
        key = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                         allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"blender: args は JSON にできる値の dict にしてください（キーは文字列、値は数・"
            f"文字列・bool・None・list・dict。NaN・Infinity は不可）: {exc}") from exc
    return payload, key


def _acquire_lock(path):
    """作業フォルダのロック（OS のロック。取れなければ RuntimeError）。ファイル記述子を返す。

    プロセスが落ちれば OS がロックを外す（Windows で os.kill(pid, 0) による生存確認は
    プロセスを終了させてしまうので使わない）。
    """
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        os.close(fd)
        raise RuntimeError(
            f"blender: 別のプロセスが同じ鍵を描いています（{os.path.dirname(path)} のロックを"
            "取れません）。終わるのを待ってから実行し直してください") from exc
    return fd


def _release_lock(fd):
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass
    finally:
        os.close(fd)


def _last_frame_png(obj, png, fps_text):
    """絵の列の生成物の最後のコマを PNG にする（原子的。書き終えた PNG があれば作り直さない）。"""
    if _png_complete(png):
        return
    if not os.path.isfile(obj.source):
        raise RuntimeError(f"blender: data の生成物が見つかりません: {obj.source}")
    n = int(obj._hold_seq["frames"])
    tmp = _unique_tmp_path(png)
    try:
        _run_ffmpeg(["ffmpeg", "-y", *_decoder_input_args(obj.source, "video", fps_text),
                     "-vf", f"trim=start_frame={n - 1},setpts=PTS-STARTPTS",
                     "-frames:v", "1", "-update", "1", tmp],
                    context=f"blender: data の最後のコマ: {obj.source}", echo=False)
        if not _png_complete(tmp):
            raise RuntimeError(f"blender: data の最後のコマを PNG にできませんでした: {obj.source}")
        os.replace(tmp, png)
    finally:
        try:
            os.remove(tmp)
        except FileNotFoundError:
            pass


def _frames_ready(frames_dir, track_dir, n_frames):
    """全コマの PNG と track の行が揃っているか（揃っていれば Blender を起動しない）。"""
    return all(_png_complete(os.path.join(frames_dir, f"{f:06d}.png"))
               and _read_row(os.path.join(track_dir, f"{f:06d}.json"), f) is not None
               for f in range(1, n_frames + 1))


def _collect_track(frames_dir, track_dir, n_frames):
    """全コマの PNG と行を確かめ、track の points（名前 → {"x", "y", "vis"}）を組む。"""
    points, names = {}, None
    for f in range(1, n_frames + 1):
        if not _png_complete(os.path.join(frames_dir, f"{f:06d}.png")):
            raise RuntimeError(
                f"blender: Blender の出力のコマが欠けています（{f} コマ目の PNG）。キャッシュには書きません")
        row = _read_row(os.path.join(track_dir, f"{f:06d}.json"), f)
        if row is None:
            raise RuntimeError(
                f"blender: Blender の出力の track の行が欠けているか壊れています（{f} コマ目）。"
                "キャッシュには書きません")
        if names is None:
            names = set(row)
            points = {name: {"x": [], "y": [], "vis": []} for name in sorted(row)}
        elif set(row) != names:
            raise RuntimeError(
                f"blender: track の点の名前がコマによって違います（{f} コマ目: "
                f"{sorted(set(row) ^ names)}）")
        for name, (x, y, vis) in row.items():
            points[name]["x"].append(x)
            points[name]["y"].append(y)
            points[name]["vis"].append(vis)
    return points


def _generate_blender(spec):
    """blender() の実生成（ロック → data → job.json → Blender → track → 動画 → 作業フォルダの片付け）。"""
    _require_blender("blender", spec["executable"], spec["version"])
    if not _DRIVER.is_file():
        raise RuntimeError(f"blender: ドライバが見つかりません（パッケージが壊れています）: {_DRIVER}")
    n_frames, fps_text = spec["frames"], spec["fps_text"]
    work = os.path.abspath(spec["work"])
    frames_dir = os.path.join(work, "frames")
    track_dir = os.path.join(work, "track")
    data_dir = os.path.join(work, "data")
    for d in (frames_dir, track_dir, data_dir):
        os.makedirs(d, exist_ok=True)
    fd = _acquire_lock(os.path.join(work, "lock"))
    done = False
    try:
        data_paths = []
        for i, item in enumerate(spec["data"]):
            if item["kind"] == "last":
                png = os.path.join(data_dir, f"{i}.png")
                _last_frame_png(item["obj"], png, fps_text)
                data_paths.append(png)
            else:
                path = os.path.abspath(item["path"])
                formula_spec = getattr(item.get("obj"), "_formula_spec", None)
                if formula_spec is not None and not os.path.exists(path):
                    # formula() の PNG は通常は本レンダの直前（Project._ensure_formula_objects）に作るが、
                    # data に渡した Object はタイムラインから外れて辿られないので、ここで作る
                    _render_formula_png(formula_spec, path,
                                        getattr(item["obj"], "_formula_fn", "formula"))
                if not os.path.exists(path):
                    raise RuntimeError(f"blender: data[{i}] が見つかりません: {path}")
                data_paths.append(path)
        job = {"version": _TRACK_VER, "script": os.path.abspath(spec["script"]),
               "args": spec["args"], "data": data_paths, "size": list(spec["size"]),
               "fps": [spec["fps_frac"].numerator, spec["fps_frac"].denominator],
               "frames": n_frames, "samples": spec["samples"], "seed": spec["seed"],
               "alpha": spec["alpha"], "frames_dir": frames_dir, "track_dir": track_dir}
        job_path = os.path.join(work, "job.json")
        _atomic_write_text(job_path, json.dumps(job, ensure_ascii=False, sort_keys=True, indent=1))
        if not _frames_ready(frames_dir, track_dir, n_frames):
            cmd = [spec["executable"], "--background", "--factory-startup", "--disable-autoexec",
                   "--python-exit-code", "1", "--python", str(_DRIVER.resolve()), "--", job_path]
            _run_blender(cmd, work, what="blender", progress=True)
        points = _collect_track(frames_dir, track_dir, n_frames)
        doc = {"version": _TRACK_VER, "size": list(spec["size"]), "fps": fps_text,
               "frames": n_frames, "points": points}
        # 順は track → 動画（どちらかが欠けた命中は作り直しになる）
        _atomic_write_text(spec["track"], json.dumps(doc, ensure_ascii=False, sort_keys=True,
                                                     separators=(",", ":")))
        video, cmd = spec["video"], spec["cmd"]
        tmp = _unique_tmp_path(video)
        try:
            _run_ffmpeg([tmp if a == video else a for a in cmd], timeout=None,
                        context=f"blender: 連番 PNG の符号化: {video}", echo=False)
            _commit_verified(tmp, video, n_frames, "blender")
        finally:
            try:
                os.remove(tmp)
            except FileNotFoundError:
                pass
        done = True
    finally:
        _release_lock(fd)
    if done:
        # 失敗・中断では残す（次回は描き終えたコマを飛ばして再開する）
        shutil.rmtree(work, ignore_errors=True)


def blender(script, *, duration, args=None, data=(), samples=64, seed=0, alpha=False):
    """Python の script で組んだ Blender のシーンを描いた動画の Object を返す（点の画面座標の表つき）。

    script: build(scene, args, data) を持つ .py（任意コード。信頼できるものだけ）。ドライバが
      工場出荷のシーンの物（Cube・Light・Camera）を消してから build を呼ぶ。script の中では
      import svb（地形・真上のカメラ・太陽・点の追従）が使える。build の後でカメラが無ければ失敗。
      script と同じフォルダのモジュールは import できない（sys.path に足さない。隣のファイルは鍵にも
      レイヤーの依存にも入らず、直しても古い動画が命中するため）。使うファイルは data で渡す。
    duration: 秒（0 より大きい）。最も近いコマ数へ丸める（最低1コマ）。
    args: JSON にできる値の dict（None は {}）。ドライバへは JSON で渡すので tuple は list になる。
    data: ファイル・フォルダ・Object の並び。ドライバの data[i] には絶対パスが入る。Object は
      op（Effect・Transform）の無い画像か、stills()・frames()・図・blender() の生成物（最後の
      コマを生成時に PNG にして渡す）。__cache__ の生成物は構築時に実在を求めない（formula() の
      PNG は生成時に作る）。
      data に渡した Object は描く素材として消費され、タイムラインから外れる（画面には出ない。
      video_sequence と同じ）。
    samples: Cycles のサンプル数（1〜4096）。seed: 乱数の種（0〜2147483647）。
    alpha: True なら透過（VP9 lossless の .webm）。False は h264 yuv444p（crf 10）の .mp4。

    寸法・fps は Project のもの。描画は Cycles の CPU（GPU は使わない）・色変換 Standard で、
    ドライバが build の後で解像度・fps・コマ範囲・samples・seed・色の設定を上書きする。
    生成物は __cache__/artifacts/blender/<鍵>.mp4（.webm）と <鍵>.track.json
    （{"version", "size", "fps", "frames", "points": {名前: {"x": […], "y": […], "vis": […]}}}。
    x・y は出力 px の連続座標、vis はカメラの後ろ・枠の外・（occlude の点は）物の陰で 0）。
    track のパスは obj._track_path。**track の中身はレイヤーの実行中に読まない**（Plan では未生成）。

    鍵は script と data の内容（フォルダは相対名と内容指紋の並び、__cache__ の生成物はパス）・
    args・コマ数・fps・寸法・samples・seed・alpha・Blender の版（X.Y）・_BLENDER_VER。
    実行ファイルの場所・修正版（X.Y.Z）は入らない。**同じ鍵でも別の機械（CPU の命令セット・
    ノイズ除去の版）では画素が違いうる**（同じ機械では2回描いた画素が一致する。M3 の実測）。
    ただし発光の材質（Emission。emission_sampling が既定の AUTO）があると、同じ機械でもプロセスごとに
    画素が最大で百階調を超えて揺れる（5.3.1 の実測 18〜136。中断から再開したコマが通しのコマと揃わない）。揃えたいときは発光の材質を
    mat.cycles.emission_sampling = "NONE" にする（svb の docstring）。
    Blender の実行ファイルは環境変数 SCRIPTVEDIT_BLENDER → PATH の blender。無ければ実レンダは
    RuntimeError、dry_run は通る。dry_run は Blender も ffmpeg も呼ばず、cache 側に
    「track.json → ["<BLENDER>", 鍵]」「動画 → 符号化の ffmpeg」を載せる。
    描画は中断しても作業フォルダ（__cache__/work/blender_<鍵>/）に残り、次回は描き終えた
    コマを飛ばして続ける（同じ鍵を2つのプロセスで同時に描くと後の方が RuntimeError）。
    time() で尺より長く表示すると最後のコマを保持する。音声は無い。
    """
    if not isinstance(script, (str, os.PathLike)):
        raise TypeError(f"blender: script は .py のパスにしてください: {script!r}")
    script = os.fspath(script)
    if not os.path.isfile(script):
        raise FileNotFoundError(f"blender: script が見つかりません: {script}")
    if not _finite(duration) or duration <= 0:
        raise ValueError(f"blender: duration は 0 より大きい有限の秒にしてください: {duration!r}")
    for name, value, lo, hi in (("samples", samples, 1, 4096), ("seed", seed, 0, 2147483647)):
        if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
            raise ValueError(f"blender: {name} は {lo}〜{hi} の整数にしてください: {value!r}")
    if not isinstance(alpha, bool):
        raise ValueError(f"blender: alpha は True / False にしてください: {alpha!r}")
    payload, args_key = _blender_args(args)
    items = _blender_data(data)
    proj = current_project()
    if proj is not None:
        # data に渡した Object は描く素材として消費する（タイムラインから外す。video_sequence と同じ。
        # 全部の検証が済んでから外すので、途中の失敗で Project を壊さない）
        for item in items:
            consumed = item.get("obj")
            if consumed is not None and consumed in proj.objects:
                proj.objects.remove(consumed)
    w, h = (proj.width, proj.height) if proj else (1280, 720)
    fps_frac = _fps_fraction(_resolve_fps("blender", None))
    fps_text = _fps_text(fps_frac)
    n_frames = max(1, _round_frame(_sec_fraction(duration), fps_frac))
    executable, version = _blender_identity()
    key = _sig_key([
        "blender", f"v={_BLENDER_VER}", f"script={_src_signature(script)}",
        "data=" + json.dumps([item["sig"] for item in items], ensure_ascii=False),
        "args=" + args_key,
        f"n={n_frames}", f"fps={fps_text}", f"size={w}x{h}", f"samples={samples}",
        f"seed={seed}", f"alpha={int(alpha)}", f"blender={version}"])
    out_dir = os.path.join(_ARTIFACT_DIR, _BLENDER_KIND)
    video = os.path.join(out_dir, key + (".webm" if alpha else ".mp4"))
    track = os.path.join(out_dir, key + ".track.json")
    work = os.path.join(_CACHE_DIR, "work", f"blender_{key}")
    cmd = ["ffmpeg", "-y", "-framerate", fps_text, "-start_number", "1",
           "-i", os.path.join(work, "frames", "%06d.png"), "-frames:v", str(n_frames)]
    if alpha:
        cmd += ["-c:v", "libvpx-vp9", "-lossless", "1", "-pix_fmt", "yuva420p", "-row-mt", "1"]
    else:
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "10", "-pix_fmt", "yuv444p"]
    cmd += ["-an", video]
    spec = {"executable": executable, "version": version, "script": script, "args": payload,
            "data": items, "size": (w, h), "fps_frac": fps_frac, "fps_text": fps_text,
            "frames": n_frames, "samples": samples, "seed": seed, "alpha": alpha,
            "work": work, "video": video, "track": track, "cmd": cmd}

    def hit():
        if not (os.path.isfile(video) and os.path.getsize(video) > 0):
            return False
        if _read_track(track, size=(w, h), fps=fps_text, frames=n_frames) is None:
            return False
        _touch_hit(video, track)
        return True

    deps = [script]
    for item in items:
        deps.extend(item["deps"])
    obj = _finalize_hold_object(
        video, cmd, deps, n_frames, fps_frac, lambda: _generate_blender(spec), dims=(w, h),
        hit=hit, extra_cmds={track: ["<BLENDER>", key]})
    obj._track_path = track
    obj._blender = {"frames": n_frames, "fps": fps_text, "size": [w, h],
                    "blender": version, "cache_key": key}
    return obj
