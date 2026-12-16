# -*- coding: utf-8 -*-
"""音の実測（p.audit(source=)。docs/plan/area_audio.md の M3）。

- 系列の測定: 本レンダと同じ音声グラフを、最後の amix の代わりに BGM 役と前景の2組に分けて流し、
  組ごとのコマごとの M から「前景 M − BGM M」の中央値を求める（差 12 dB の声と BGM で ±0.5 dB）。
- bgm-under-voice（差 4 dB で warning・差が最小の 10 秒の区間）・loudness-range・audio-balance の
  指摘のキーが §3 の表どおり。BGM 役が無ければ bgm-under-voice を出さず系列も測らない。
- キャッシュ: 2回目としきい値の変更では系列を測らない。壊れた JSON は測り直す。dry_run の後と
  render の後で同じ鍵。levels で重さが下がる。strict=True で止まる。
- source なしの p.audit() と render(strict=True) は JSON の有無で変わらず、測定を起動しない。
- エラー: source が無い（FileNotFoundError）・音声が無い（ValueError）・系列の入力が無い（RuntimeError）。

音はその場で lavfi の anoisesrc（ピンクノイズ）から作る。声と BGM を同じ色のノイズにして、
音量の差だけが M の差に出るようにする。
"""
import glob
import json
import os
import shutil
import subprocess

import pytest

from scriptvedit import Project
from scriptvedit import loudness as L
from scriptvedit.context import _exec_stack, activate, current_project


@pytest.fixture(autouse=True)
def _restore_project_globals():
    old_current = current_project()
    old_stack = list(_exec_stack)
    activate(None)
    _exec_stack[:] = []
    try:
        yield
    finally:
        activate(old_current)
        _exec_stack[:] = old_stack


@pytest.fixture(autouse=True)
def _need_ffmpeg():
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg / ffprobe が無い環境")


def _lavfi(path, graph, *extra):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", graph, *extra, str(path)], check=True)
    return str(path).replace("\\", "/")


def _noise(path, seconds, seed, db=0.0):
    """48kHz ステレオのピンクノイズの wav（db で下げる）"""
    return _lavfi(path, f"anoisesrc=d={seconds}:c=pink:a=0.2:seed={seed},volume={db}dB",
                  "-ac", "2", "-ar", "48000")


def _project(tmp_path, monkeypatch, *, diff_db=12.0, bed=True, seconds=12):
    """声（前景）と BGM（loop() つき＝BGM 役。bed=False なら素の音声）の2レイヤー。

    作業ディレクトリを tmp_path へ移す（__cache__ は cwd 相対。リポジトリの __cache__ に触らない）。"""
    monkeypatch.chdir(tmp_path)
    voice = _noise(tmp_path / "voice.wav", seconds, 1)
    bgm = _noise(tmp_path / "bgm.wav", seconds, 2, -diff_db)
    (tmp_path / "v.py").write_text(
        f"from scriptvedit import *\nv = Object('{voice}')\nv.time({seconds})\n", encoding="utf-8")
    bed_ops = " <= loop()" if bed else ""
    (tmp_path / "b.py").write_text(
        f"from scriptvedit import *\nb = Object('{bgm}'){bed_ops}\nb.time({seconds})\n",
        encoding="utf-8")
    p = Project()
    # 計画の点検の重なり（duck なし）はこの試験と関係が無いので消す（render(strict=True) を通す）
    p.configure(width=64, height=36, fps=30, background_color="black",
                audit={"levels": {"audio-overlap-no-duck": "off"}})
    p.layer(str(tmp_path / "v.py"), priority=0)
    p.layer(str(tmp_path / "b.py"), priority=1)
    return p


def _measured(findings):
    return {f["code"]: f for f in findings
            if f["code"] in ("bgm-under-voice", "loudness-range", "audio-balance")}


@pytest.fixture
def ffmpeg_log(monkeypatch):
    """loudness._run_ffmpeg を通った測定の context を数える"""
    calls = []
    orig = L._run_ffmpeg

    def spy(cmd, *a, **kw):
        calls.append(kw.get("context") or "")
        return orig(cmd, *a, **kw)
    monkeypatch.setattr(L, "_run_ffmpeg", spy)
    return calls


def _stem_runs(calls):
    return sum("系列の測定" in c for c in calls)


def _stems_files():
    return glob.glob(os.path.join("__cache__", "artifacts", "loudness", "stems_*.json"))


# --- 差の中央値・区間・キー ---

def test_twelve_db_median_and_no_warning(tmp_path, monkeypatch):
    """差 12 dB の声と BGM: 差の中央値が 12 ± 0.5 dB、bgm-under-voice は出ない"""
    p = _project(tmp_path, monkeypatch, diff_db=12)
    p.render("out.mp4")
    m = _measured(p.audit(source="out.mp4", quiet=True))
    assert "bgm-under-voice" not in m
    data = m["audio-balance"]["data"]
    assert abs(data["median"] - 12.0) <= 0.5, data
    assert data["p10"] <= data["median"] <= data["p90"]
    assert data["bed_ratio"] == pytest.approx(1.0)
    # 作業フォルダは読んだ後に消す・JSON は1つ
    assert not glob.glob(os.path.join("__cache__", "work", "stems_*"))
    assert len(_stems_files()) == 1


def test_four_db_warning_with_ten_second_window_and_keys(tmp_path, monkeypatch):
    """差 4 dB: warning と 10 秒の区間。指摘のキーが §3 の表どおり"""
    p = _project(tmp_path, monkeypatch, diff_db=4)
    p.render("out.mp4")
    m = _measured(p.audit(source="out.mp4", quiet=True))
    f = m["bgm-under-voice"]
    assert f["severity"] == "warning"
    assert set(f) == {"severity", "code", "message", "start", "end", "ref", "data"}
    assert set(f["data"]) == {"value", "limit", "p10", "p90"}
    assert abs(f["data"]["value"] - 4.0) <= 0.5
    assert f["data"]["limit"] == 6.0
    assert f["end"] - f["start"] == pytest.approx(10.0)
    assert 0.0 <= f["start"] and f["end"] <= 12.0 + 1e-6
    bal = m["audio-balance"]
    assert set(bal) == {"severity", "code", "message", "data"}
    assert set(bal["data"]) == {"integrated", "true_peak", "lra", "bed_ratio",
                                "median", "p10", "p90"}


def test_no_bed_role_no_warning_and_no_stem_measure(tmp_path, monkeypatch, ffmpeg_log):
    """BGM 役が無ければ bgm-under-voice を出さず、系列も測らない（audio-balance は出る）"""
    p = _project(tmp_path, monkeypatch, diff_db=2, bed=False)
    p.render("out.mp4")
    m = _measured(p.audit(source="out.mp4", quiet=True))
    assert "bgm-under-voice" not in m
    assert m["audio-balance"]["data"]["median"] is None
    assert _stem_runs(ffmpeg_log) == 0
    assert not _stems_files()


def test_loudness_range(tmp_path, monkeypatch):
    """LRA: 途中で 16.5 dB 下がる音は loudness-range（LRA の相対ゲート −20 LU の内側。lra_max を上げれば出ない）"""
    p = _project(tmp_path, monkeypatch, bed=False)
    p.render("out.mp4")
    step = _lavfi(tmp_path / "step.wav",
                  "anoisesrc=d=12:c=pink:a=0.3:seed=3,volume='if(lt(t,6),1,0.15)':eval=frame")
    m = _measured(p.audit(source=step, quiet=True))
    f = m["loudness-range"]
    assert f["severity"] == "info"
    assert set(f) == {"severity", "code", "message", "data"}
    assert set(f["data"]) == {"value", "limit"}
    assert f["data"]["value"] > 10 and f["data"]["limit"] == 10.0
    p.configure(audit={"lra_max": 40})
    assert "loudness-range" not in _measured(p.audit(source=step, quiet=True))
    # 同じ尺の短い出力（out.mp4）は LRA が小さい
    assert "loudness-range" not in _measured(p.audit(source="out.mp4", quiet=True))


# --- キャッシュ ---

def test_second_call_and_threshold_change_do_not_remeasure(tmp_path, monkeypatch, ffmpeg_log):
    """2回目としきい値の変更では系列を測らない（source は毎回測る）"""
    p = _project(tmp_path, monkeypatch, diff_db=12)
    p.render("out.mp4")
    p.audit(source="out.mp4", quiet=True)
    assert _stem_runs(ffmpeg_log) == 1
    path = _stems_files()[0]
    os.utime(path, (1_000_000, 1_000_000))
    p.audit(source="out.mp4", quiet=True)
    assert _stem_runs(ffmpeg_log) == 1
    assert os.path.getmtime(path) > 1_000_000 + 1   # 命中したら mtime を今にする
    p.configure(audit={"bgm_under_voice": 20})
    f = _measured(p.audit(source="out.mp4", quiet=True))["bgm-under-voice"]
    assert f["data"]["limit"] == 20.0
    assert _stem_runs(ffmpeg_log) == 1
    assert sum("source の音声" in c for c in ffmpeg_log) == 3


def test_broken_json_is_remeasured(tmp_path, monkeypatch, ffmpeg_log):
    """壊れた JSON（形違い・版違い）は測り直して書き直す"""
    p = _project(tmp_path, monkeypatch, diff_db=12)
    p.render("out.mp4")
    first = _measured(p.audit(source="out.mp4", quiet=True))["audio-balance"]["data"]
    path = _stems_files()[0]
    for broken in ('{"ver": 1, "dt": 0.1, "bed": [', '{"ver": 999, "dt": 0.1, "bed": [], "fg": []}',
                   '{"ver": 1, "dt": 0.1, "bed": ["x"], "fg": []}'):
        with open(path, "w", encoding="utf-8") as f:
            f.write(broken)
        runs = _stem_runs(ffmpeg_log)
        again = _measured(p.audit(source="out.mp4", quiet=True))["audio-balance"]["data"]
        assert _stem_runs(ffmpeg_log) == runs + 1
        assert again == first
        assert L._read_stems(path) is not None


def test_same_key_after_dry_run_and_render(tmp_path, monkeypatch):
    """系列のコマンドは dry_run の後でも render の後でも、素材の置き場所が違っても同じ鍵"""
    p1 = _project(tmp_path, monkeypatch, diff_db=12)
    p1.render("out.mp4", dry_run=True)
    cmd = L._build_stem_measure_cmd(p1)
    assert any(L._STEMS_DIR_TOKEN in str(a) for a in cmd)
    key1 = L._stems_key(cmd)
    # 同じ中身の素材を別のフォルダに置き、こちらは render の後で組む
    other = tmp_path / "other"
    other.mkdir()
    p2 = _project(other, monkeypatch, diff_db=12)
    p2.render("out.mp4")
    cmd2 = L._build_stem_measure_cmd(p2)
    assert cmd2 != cmd
    assert L._stems_key(cmd2) == key1


# --- levels・strict ---

def test_levels_lower_and_off(tmp_path, monkeypatch):
    """levels で bgm-under-voice を info へ下げる・off で消す"""
    p = _project(tmp_path, monkeypatch, diff_db=4)
    p.render("out.mp4")
    p.configure(audit={"levels": {"bgm-under-voice": "info"}})
    assert _measured(p.audit(source="out.mp4", quiet=True))["bgm-under-voice"]["severity"] == "info"
    p.configure(audit={"levels": {"bgm-under-voice": "off", "audio-balance": "off"}})
    m = _measured(p.audit(source="out.mp4", quiet=True))
    assert "bgm-under-voice" not in m and "audio-balance" not in m


def test_strict_stops_on_measured_warning(tmp_path, monkeypatch):
    """strict=True は実測の warning でも止まる"""
    p = _project(tmp_path, monkeypatch, diff_db=4)
    p.render("out.mp4")
    p.audit(strict=True, quiet=True)          # 計画の点検だけなら warning は無い
    with pytest.raises(RuntimeError, match="bgm-under-voice"):
        p.audit(source="out.mp4", strict=True, quiet=True)


# --- source なしは測らない ---

def test_without_source_no_measure_and_json_independent(tmp_path, monkeypatch):
    """source なしの p.audit() と render(strict=True) は JSON の有無で変わらず、測定を起動しない"""
    p = _project(tmp_path, monkeypatch, diff_db=4)
    import scriptvedit.audit as A

    def boom(*a, **kw):
        raise AssertionError("source なしで測定を起動した")

    def plan_only():
        with monkeypatch.context() as m:
            for name in ("_measure_source", "_ensure_stems"):
                m.setattr(A, name, boom)
            m.setattr(L, "_run_ffmpeg", boom)
            m.setattr(L, "_read_stems", boom)
            return p.audit(quiet=True)

    p.render("out.mp4", strict=True)
    before = plan_only()
    p.audit(source="out.mp4", quiet=True)     # JSON を作る（warning が出る）
    assert _stems_files()
    after = plan_only()
    assert before == after
    with monkeypatch.context() as m:
        m.setattr(A, "_measure_source", boom)
        m.setattr(A, "_ensure_stems", boom)
        m.setattr(L, "_read_stems", boom)
        p.render("out2.mp4", strict=True)     # 実測の warning では止まらない


# --- エラー ---

def test_errors(tmp_path, monkeypatch):
    """source が無い → FileNotFoundError。音声が無い → ValueError。系列の入力が無い → RuntimeError"""
    p = _project(tmp_path, monkeypatch, diff_db=12)
    with pytest.raises(FileNotFoundError, match="source"):
        p.audit(source="nothing.mp4", quiet=True)
    silent = _lavfi(tmp_path / "video_only.mp4", "color=c=black:s=32x32:d=1:r=10",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p")
    with pytest.raises(ValueError, match="音声"):
        p.audit(source=silent, quiet=True)
    # メディアでないファイル → ffprobe の失敗を「読めません」と案内する（音声が無い、ではなく）
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"not a media file\n" * 8)
    with pytest.raises(ValueError, match="読めません"):
        p.audit(source=str(junk), quiet=True)
    # BGM 役を audio_sequence の生成物（render で作られる）にして、dry_run だけで測る
    a = _noise(tmp_path / "a.wav", 6, 4)
    b = _noise(tmp_path / "b2.wav", 6, 5)
    (tmp_path / "b.py").write_text(
        "from scriptvedit import *\n"
        f"b = audio_sequence('{a}', '{b}', crossfade=0.5) <= loop()\nb.time(12)\n",
        encoding="utf-8")
    p2 = Project()
    p2.configure(width=64, height=36, fps=30, background_color="black")
    p2.layer(str(tmp_path / "v.py"), priority=0)
    p2.layer(str(tmp_path / "b.py"), priority=1)
    p2.render("out.mp4", dry_run=True)
    src = _noise(tmp_path / "src.wav", 12, 6)
    with pytest.raises(RuntimeError, match="先に p.render"):
        p2.audit(source=src, quiet=True)


def test_parse_stem_log_missing_file_is_silent(tmp_path):
    """組の書き出しが無い（その組がグラフに入らなかった）ときは空の列（鳴っていない）"""
    assert L._parse_stem_log(str(tmp_path / "nothing.txt")) == []
    log = tmp_path / "bed.txt"
    log.write_text("frame:0 pts:0 pts_time:0\nlavfi.r128.M=-20.5\n"
                   "frame:1 pts:4800 pts_time:0.1\nlavfi.r128.M=-inf\n"
                   "frame:3 pts:14400 pts_time:0.3\nlavfi.r128.M=-18.25\n", encoding="utf-8")
    assert L._parse_stem_log(str(log)) == [-20.5, None, None, -18.25]
