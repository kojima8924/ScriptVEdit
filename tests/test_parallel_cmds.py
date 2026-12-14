# -*- coding: utf-8 -*-
"""並列レンダ（render(parallel=N)）のコマンドの控え

dry_run は parallel を見ない（1本レンダのコマンドだけを返す）ので、並列レンダの
チャンクと音声レグのコマンドは tests/test_snapshot.py のスナップショットに現れない。
ここでは tests/projects.py の spec を dry_run した後の Project から、

  - チャンクのコマンド（parallel._build_chunk_ffmpeg_cmd）を2区間
    [0, n//2) と [n//2, n)（n は1本レンダの出力コマ数 = filters/video.py の
    _output_frame_count。チャンクのパスと threads は固定）
  - 音声 Object のある spec は音声レグ（parallel._build_audio_leg_cmd）

を組み、tests/snapshots/parallel/<名前>.json の控えと突き合わせる。

    pytest tests/test_parallel_cmds.py                    # 検証
    pytest tests/test_parallel_cmds.py --snapshot-update  # 控えの作り直し（差分を目で見てから）

spec（_PARALLEL_SPECS）:
  - test138 … 動画と字（text 系）。素材の mp4 が区間の境目をまたぎ、2つ目の字は後ろの区間だけ
  - test11  … 焼く Effect（resize の PNG と、scale・fade の mkv のチェックポイント）。
              2つ目の Object が区間の境目ちょうどから始まる（start>0 の settb + tpad）
  - test17  … 音声 Object（音声つき動画の映像だけを焼き、音声は元素材から取る。BGM の音量の式）

比べる前の正規化は test_snapshot.py の normalize_cmd / _normalize_snapshot_comparison と
同じ物を使う（パスをルート相対へ・fontfile を <FONT> へ・環境で変わる鍵ハッシュを畳む）。

キャッシュの状態（cold / warm）:
  - test_parallel_cmds は、いまの作業ディレクトリ（conftest がリポジトリ直下へ移す）の
    __cache__ のまま組む。同じ spec を2回組んで同じことも見る（決定性。1回目の dry_run は
    生成物を作らないので、2回目も同じキャッシュの状態で組んでいる）。
  - test_parallel_cmds_cold_warm は、作業ディレクトリを tmp_path へ移して（__cache__ は
    cwd 相対）空の __cache__（cold）で組み、dry_run の cache 側のコマンド（チェックポイント）を
    実際に走らせて生成物を作った後（warm。実レンダの並列レンダがチャンクを組む状態）に
    もう一度組んで、どちらも同じ控えに通ることを見る。リポジトリの __cache__ には触らない。
"""
import json
import os
import shutil
import subprocess

import pytest

from scriptvedit.filters.video import _output_frame_count
from scriptvedit.objects import Object
from scriptvedit.parallel import _build_audio_leg_cmd, _build_chunk_ffmpeg_cmd
from scriptvedit.text import _resolve_font

from projects import PROJECTS
from test_snapshot import (
    _FFPROBE_TESTS,
    _normalize_snapshot_comparison,
    _skip_missing_snapshot_assets,
    _snapshot_update_requested,
    normalize_cmd,
)

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
PARALLEL_DIR = os.path.join(TESTS_DIR, "snapshots", "parallel")

# spec 名 → その spec に控えさせる役（役を失った spec は _check_role が落とす）
_PARALLEL_SPECS = {
    "test138": "動画と字",
    "test11": "焼く Effect",
    "test17": "音声",
}

# チャンクの出力パスと音声レグのパス（_render_parallel の作業ディレクトリ内の名前と同じ形）
_CHUNK_PATH = "chunk_{i:03d}.mp4"
_AUDIO_PATH = "audio.m4a"
_THREADS = 2


def _skip_unless_ready(name, spec):
    """test_snapshot.py と同じ条件で skip する（ffprobe・大容量素材・フォント）"""
    if name in _FFPROBE_TESTS and shutil.which("ffprobe") is None:
        pytest.skip("ffprobe が見つからないためスキップします")
    _skip_missing_snapshot_assets(spec)
    if "font" in spec.needs:
        try:
            _resolve_font(None)
        except FileNotFoundError as exc:
            pytest.skip(str(exc))


def _check_role(name, project, dry):
    """spec がまだ控えの役（_PARALLEL_SPECS）を果たしているか"""
    objs = [o for o in project.objects if isinstance(o, Object)]
    role = _PARALLEL_SPECS[name]
    if role == "動画と字":
        kinds = {o.media_type for o in objs}
        assert {"video", "text"} <= kinds, f"{name}: 動画と字が揃っていません: {kinds}"
    elif role == "焼く Effect":
        baked = [k for k in dry["cache"] if "/checkpoint/" in k.replace("\\", "/")]
        assert baked, f"{name}: チェックポイントが出ません"
    else:
        assert any(o.has_audio for o in objs), f"{name}: 音声 Object がありません"


def _parallel_commands(name):
    """spec を dry_run した後の Project から、チャンク2つと音声レグのコマンドを組む（正規化前）

    戻り値: (控えの形の dict, dry_run の cache 側のコマンド {生成物のパス: コマンド})
    """
    spec = PROJECTS[name]
    with spec.build("dry_run") as project:
        dry = project.render(spec.output, dry_run=True, **spec.render_kwargs)
        _check_role(name, project, dry)
        n = _output_frame_count(project.duration, project.fps)
        bounds = [(0, n // 2), (n // 2, n)]
        chunks = []
        for i, (k0, k1) in enumerate(bounds):
            cmd = _build_chunk_ffmpeg_cmd(
                project, _CHUNK_PATH.format(i=i), k0, k1, _THREADS)
            chunks.append({"k0": k0, "k1": k1, "cmd": cmd})
        audio = None
        if any(o.has_audio for o in project.objects if isinstance(o, Object)):
            audio = _build_audio_leg_cmd(project, _AUDIO_PATH)
    value = {"frames": n, "threads": _THREADS, "chunks": chunks, "audio_leg": audio}
    return value, dry["cache"]


def _make_artifacts(cache_cmds):
    """dry_run の cache 側のコマンドを順に走らせて生成物を作る（warm の状態にする）

    dict は生成の順（後のステップの入力になる生成物が先に出る）。出力は cwd 相対の
    __cache__ の下。ffmpeg 以外の生成物（web・frames など）を持つ spec を足すときは、
    ここに作り方を足す。
    """
    for path, cmd in cache_cmds.items():
        assert isinstance(cmd, list) and cmd and cmd[0] == "ffmpeg", (
            f"ffmpeg 以外の生成物の作り方を知りません: {path}: {cmd!r}")
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=300)
        assert res.returncode == 0 and os.path.isfile(path), (
            f"生成物を作れません: {path}\n{res.stderr[-2000:]}")


def _normalize(value):
    """normalize_cmd（test_snapshot.py）を控えの入れ子へ当てる"""
    return {
        "frames": value["frames"],
        "threads": value["threads"],
        "chunks": [{"k0": c["k0"], "k1": c["k1"], "cmd": normalize_cmd(c["cmd"])}
                   for c in value["chunks"]],
        "audio_leg": (None if value["audio_leg"] is None
                      else normalize_cmd(value["audio_leg"])),
    }


def _control_path(name):
    return os.path.join(PARALLEL_DIR, f"{name}.json")


def _load_control(name):
    path = _control_path(name)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _save_control(name, value):
    os.makedirs(PARALLEL_DIR, exist_ok=True)
    with open(_control_path(name), "w", encoding="utf-8", newline="\r\n") as f:
        f.write(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def _require_control(name):
    expected = _load_control(name)
    assert expected is not None, (
        f"{name}: 並列レンダの控えがありません。"
        f"`pytest tests/test_parallel_cmds.py --snapshot-update` で作ってください")
    return expected


def _assert_matches_control(name, actual, expected, state=""):
    assert (_normalize_snapshot_comparison(name, actual)
            == _normalize_snapshot_comparison(name, expected)), (
        f"{name}: 並列レンダのコマンドが{state}控え（tests/snapshots/parallel/{name}.json）と"
        f"一致しません")


@pytest.mark.parametrize("name", sorted(_PARALLEL_SPECS))
def test_parallel_cmds(name, request):
    """並列レンダのチャンクと音声レグのコマンドが控えと一致し、2回組んで同じこと（決定性）"""
    spec = PROJECTS[name]
    _skip_unless_ready(name, spec)
    first, _cache = _parallel_commands(name)
    second, _cache = _parallel_commands(name)
    assert second == first, f"{name}: 2回目に組んだ並列レンダのコマンドが1回目と違います"
    actual = _normalize(second)
    if _snapshot_update_requested(request):
        _save_control(name, actual)
        pytest.skip(f"{name}: 並列レンダのスナップショットを再生成しました")
    _assert_matches_control(name, actual, _require_control(name))


@pytest.mark.parametrize("name", sorted(_PARALLEL_SPECS))
def test_parallel_cmds_cold_warm(name, tmp_path, monkeypatch):
    """空の __cache__（cold）と、生成物を作った後（warm）のどちらでも控えに通ること

    実レンダの並列レンダは、チェックポイントを作った後（warm）にチャンクを組む。CI の
    __cache__ は空（cold）で、手元は実レンダの残りがあれば warm なので、控えが片方の状態で
    しか通らないと、どちらかで落ちる。作業ディレクトリを tmp_path へ移して組むので、
    リポジトリの __cache__ には触らない（素材は絶対パスなので、正規化の結果は同じ）。
    """
    spec = PROJECTS[name]
    _skip_unless_ready(name, spec)
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg が見つからないためスキップします（生成物を作れない）")
    expected = _require_control(name)
    monkeypatch.chdir(tmp_path)
    cold, cache_cmds = _parallel_commands(name)
    _assert_matches_control(name, _normalize(cold), expected, "cold の状態で")
    _make_artifacts(cache_cmds)
    warm, _cache = _parallel_commands(name)
    _assert_matches_control(name, _normalize(warm), expected, "warm の状態で")


def test_parallel_control_files_match_specs():
    """控えのファイルと _PARALLEL_SPECS が過不足なく対応すること（消した spec の控えが残らない）"""
    files = ({os.path.splitext(f)[0] for f in os.listdir(PARALLEL_DIR) if f.endswith(".json")}
             if os.path.isdir(PARALLEL_DIR) else set())
    assert files == set(_PARALLEL_SPECS), (
        f"tests/snapshots/parallel の控え {sorted(files)} と spec {sorted(_PARALLEL_SPECS)} が"
        f"食い違っています")
    for name in _PARALLEL_SPECS:
        assert PROJECTS[name].snapshot, f"{name}: スナップショット対象の spec を選んでください"
