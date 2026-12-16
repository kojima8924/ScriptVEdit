# -*- coding: utf-8 -*-
"""実制作で必要になる音声の終端・総尺・マスタリング保護の回帰テスト。"""

import json
import os
import re
import subprocess

import pytest

from scriptvedit import Object, Project, asset, audio_sequence, duck_under


def _asset(relpath):
    try:
        return asset(relpath)
    except FileNotFoundError:
        pytest.skip(f"テスト素材 assets/{relpath} がありません")


def _project():
    p = Project()
    p.configure(width=160, height=90, fps=8, background_color="black")
    return p


def _write_layer(tmp_path, source):
    path = tmp_path / "audio_layer.py"
    path.write_text(source, encoding="utf-8")
    return str(path)


def _run_quiet_ffmpeg(*args):
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)],
        check=True,
    )


def _audio_stream(path):
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0",
         "-show_entries", "stream=duration,sample_rate", "-of", "json",
         str(path)],
        capture_output=True, text=True, encoding="utf-8", check=True,
    )
    streams = json.loads(proc.stdout)["streams"]
    assert streams, "出力に音声ストリームがありません"
    return streams[0]


def _decoded_true_peak(path):
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(path), "-map", "0:a:0",
         "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
         "-f", "null", "NUL" if os.name == "nt" else "/dev/null"],
        capture_output=True, text=True, encoding="utf-8", check=True,
    )
    match = re.search(r'\{\s*"input_i".*?\}', proc.stderr, re.DOTALL)
    assert match, proc.stderr
    return float(json.loads(match.group(0))["input_tp"])


def test_audio_sequence_sets_resolved_total_as_duration():
    """time(total) 無しでも連結尺がタイムライン尺として使える。"""
    src1 = _asset("audio/bgm_loop.mp3")
    src2 = _asset("audio/効果音.mp3")
    p = _project()
    p._dry_run = True
    p._pending_compute_cmds = {}

    seq = audio_sequence(src1, src2, crossfade=0.5)

    assert seq.duration == pytest.approx(seq._resolved_length)
    assert seq.duration > 0
    p._layers = [(0, len(p.objects), 0)]
    p._resolve_anchors()
    assert p._calc_total_duration() == pytest.approx(seq.duration)


def test_audio_sequence_uses_audio_stream_duration_for_video_input(tmp_path):
    """映像の方が長い動画でも、連結Objectの尺は音声実尺に一致する。"""
    video = tmp_path / "long_video_short_audio.mp4"
    wav = tmp_path / "one_second.wav"
    _run_quiet_ffmpeg(
        "-f", "lavfi", "-i", "color=red:s=64x64:r=10:d=2",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-t", "2", video,
    )
    _run_quiet_ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=660:duration=1", wav,
    )
    p = _project()
    p._dry_run = True
    p._pending_compute_cmds = {}

    seq = audio_sequence(str(video), str(wav), crossfade=0.5)

    assert seq.duration == pytest.approx(1.5, abs=0.08)


def test_audio_sequence_rejects_video_without_audio(tmp_path):
    silent_video = tmp_path / "silent.mp4"
    wav = tmp_path / "one_second.wav"
    _run_quiet_ffmpeg(
        "-f", "lavfi", "-i", "color=red:s=64x64:r=10:d=1",
        "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", silent_video,
    )
    _run_quiet_ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=660:duration=1", wav,
    )
    p = _project()
    p._dry_run = True
    p._pending_compute_cmds = {}

    with pytest.raises(ValueError, match="音声ストリームがありません"):
        audio_sequence(str(silent_video), str(wav), crossfade=0.5)


def test_duck_under_pads_sidechain_and_keeps_bgm_to_project_end(tmp_path):
    """短いナレーションが終わってもBGMの音声ストリームは切れない。"""
    narration = os.path.abspath(_asset("audio/効果音.mp3"))
    bgm = os.path.abspath(_asset("audio/bgm_loop.mp3"))
    layer = _write_layer(
        tmp_path,
        "from scriptvedit import Object, duck_under\n"
        f"narration = Object({narration!r}).show(0.5)\n"
        f"bgm = Object({bgm!r}).time(2.0)\n"
        "bgm <= duck_under(narration)\n",
    )
    p = _project()
    p.layer(layer)

    dry = p.render(str(tmp_path / "duck.mp4"), dry_run=True)
    graph = dry["main"][dry["main"].index("-filter_complex") + 1]
    # 検出用枝は相手（ナレーション）の形式統一より前から取り出す
    assert "asplit[apre" in graph
    assert ",apad[dside" in graph

    output = tmp_path / "duck.mp4"
    p.render(str(output), timeout=60)
    assert float(_audio_stream(output)["duration"]) >= 1.95


def test_normalize_audio_adds_limiter_and_fixed_sample_rate(tmp_path):
    """既定の呼び出しで増幅後のピーク保護と48kHz化が有効。"""
    bgm = os.path.abspath(_asset("audio/bgm_loop.mp3"))
    layer = _write_layer(
        tmp_path,
        "from scriptvedit import Object\n"
        f"Object({bgm!r}).time(1)\n",
    )
    p = _project()
    p.normalize_audio(-16)
    p.layer(layer)

    command = p.render(str(tmp_path / "normalized.mp4"), dry_run=True)["main"]
    graph = command[command.index("-filter_complex") + 1]
    assert "volume=<MEASURED_GAIN>dB" in graph
    assert "loudnorm" not in graph
    assert "alimiter=limit=0.794328235:attack=5:release=50:level=0:latency=1" in graph
    assert "aresample=48000" in graph
    assert graph.index("aresample=48000") < graph.index("alimiter=")
    assert command[command.index("-ar") + 1] == "48000"
    assert command[command.index("-b:a") + 1] == "160k"

    output = tmp_path / "normalized.mp4"
    p.render(str(output), timeout=60)
    assert _audio_stream(output)["sample_rate"] == "48000"
    # コマンド存在だけでなく、AACデコード後のtrue peakが公開目標内か実測する。
    assert _decoded_true_peak(output) <= -1.5


def test_normalize_audio_custom_controls_and_validation(tmp_path):
    bgm = os.path.abspath(_asset("audio/bgm_loop.mp3"))
    layer = _write_layer(
        tmp_path,
        "from scriptvedit import Object\n"
        f"Object({bgm!r}).time(1)\n",
    )
    p = _project()
    p.normalize_audio(
        -18, true_peak=-2.5, limiter=False, sample_rate=None)
    p.layer(layer)

    command = p.render(str(tmp_path / "custom.mp4"), dry_run=True)["main"]
    graph = command[command.index("-filter_complex") + 1]
    assert "volume=<MEASURED_GAIN>dB" in graph
    assert "alimiter=" not in graph
    assert "aresample=" not in graph
    assert "-ar" not in command

    with pytest.raises(ValueError, match="true_peak"):
        p.normalize_audio(-14, true_peak=-10)
    with pytest.raises(ValueError, match="limiter"):
        p.normalize_audio(-14, limiter=1)
    with pytest.raises(ValueError, match="sample_rate"):
        p.normalize_audio(-14, sample_rate=48000.0)


def test_normalize_audio_rejects_non_48k_opus_output(tmp_path):
    bgm = os.path.abspath(_asset("audio/bgm_loop.mp3"))
    layer = _write_layer(
        tmp_path,
        "from scriptvedit import Object\n"
        f"Object({bgm!r}).time(1)\n",
    )
    p = _project()
    p.normalize_audio(-16, sample_rate=44100)
    p.layer(layer)

    with pytest.raises(ValueError, match="libopus音声は48kHz固定"):
        p.render(str(tmp_path / "normalized.webm"), dry_run=True)


def test_normalize_audio_rejects_sample_rate_unsupported_by_aac(tmp_path):
    bgm = os.path.abspath(_asset("audio/bgm_loop.mp3"))
    layer = _write_layer(
        tmp_path,
        "from scriptvedit import Object\n"
        f"Object({bgm!r}).time(1)\n",
    )
    p = _project()
    p.normalize_audio(-16, sample_rate=384000)
    p.layer(layer)

    with pytest.raises(ValueError, match="AAC出力で未対応"):
        p.render(str(tmp_path / "normalized.mp4"), dry_run=True)


def _aloop_sizes(cmd):
    """dry_run のコマンドから aloop の size を全部拾う"""
    return [int(m) for m in re.findall(r"aloop=loop=[-\d]+:size=(\d+)", " ".join(cmd))]


def test_arepeat_aloop_size_uses_real_sample_rate(tmp_path):
    """obj * n の aloop size を実サンプルレートで見積もる（過小だと各周回の末尾が欠ける）。

    aloop の size は「ループ対象としてバッファするサンプル数」で、過大は無害だが
    過小だと毎周ぶん末尾が黙って落ちる。48kHz 素材に 44100 固定で見積もると
    約8%不足するので、sample_rate は必ず probe した実値を使う
    （probe 不能時のフォールバックも 44100 ではなく 192000）。
    """
    src = os.path.abspath(_asset("video/clip_with_audio.mp4"))  # 48kHz
    layer = _write_layer(
        tmp_path,
        "from scriptvedit import Object\n"
        f"clip = Object({src!r})[0:2]\n"
        "clip * 3\n"
        "clip.time(6)\n",
    )
    p = _project()
    p.layer(layer)
    sizes = _aloop_sizes(p.render(str(tmp_path / "rep.mp4"), dry_run=True)["main"])

    assert sizes, "arepeat の aloop が生成されていない"
    # segment=2秒 × 48000Hz。44100 固定だと 88200 になり実サンプル数に足りない
    assert sizes[0] >= 2 * 48000, (
        f"aloop size {sizes[0]} が実サンプル数 {2 * 48000} を下回っている"
        "（44100 固定へ戻すとこうなる）")


def test_arepeat_aloop_size_fallback_is_192k_and_ceils(monkeypatch):
    """sample_rate を probe できないときは 192kHz 相当で切り上げること。

    aloop の size は過小だと各周回の末尾が黙って欠ける（過大は無害）ので、
    見積もりは必ず安全側へ倒す。44100 固定へ戻すと 48kHz 素材で約8%不足し、
    round へ戻すと1サンプル足りない場合が出る。
    どちらも「音が僅かに途切れる」だけなので実レンダでは気付けない。
    """
    from scriptvedit.filters.audio import _build_audio_pre_filters
    from scriptvedit.objects import AudioEffect, Object

    # probe が必ず失敗する状況を作る（Project 未活性＝current_project() が None）
    import scriptvedit.context as _ctx
    monkeypatch.setattr(_ctx, "_current", None)
    monkeypatch.setattr(_ctx, "_exec_stack", [])

    obj = Object.__new__(Object)
    obj.source = "dummy.mp4"
    obj._audio_source = None
    # 0.7777 秒 * 192000 = 149318.4 → ceil なら 149319、round なら 149318
    obj.audio_effects = [AudioEffect("arepeat", count=3, segment=0.7777)]

    filters = _build_audio_pre_filters(obj)
    sizes = [int(m) for f in filters
             for m in re.findall(r"aloop=loop=\d+:size=(\d+)", f)]
    assert sizes == [149319], (
        f"{sizes}: 192000 相当での切り上げになっていない"
        "（44100 固定なら 34291、round なら 149318）")


def test_loop_aloop_size_is_independent_of_cache_state(tmp_path):
    """loop() の aloop size がチェックポイントの有無で変わらないこと。

    音声は常に元素材（Object.audio_source）から取るので、size の見積もりも
    元素材を probe しなければならない。obj.source を見ると checkpoint で
    `-an` の映像専用中間物へ差し替わったときに sample_rate が取れなくなり、
    cold（未生成）と warm（実体化済み）で dry_run の出力が変わってしまう。
    """
    src = os.path.abspath(_asset("video/clip_with_audio.mp4"))  # 48kHz / 5.545s
    layer = _write_layer(
        tmp_path,
        "from scriptvedit import Object, resize, loop, avolume\n"
        f"v = Object({src!r})\n"
        "v.time(12) <= resize(sx=0.5, sy=0.5)\n"   # bakeable → checkpoint が挟まる
        "v <= loop() & avolume(0.5)\n",
    )

    def dry():
        p = _project()
        p.configure(duration=12)
        p.layer(layer)
        return _aloop_sizes(p.render(str(tmp_path / "loop.mp4"), dry_run=True)["main"])

    cold = dry()
    assert cold, "loop() の aloop が生成されていない"
    # チェックポイントを実体化してから同じ dry_run を取り直す
    p = _project()
    p.configure(duration=12)
    p.layer(layer)
    p.render(str(tmp_path / "loop.mp4"), timeout=180)
    warm = dry()

    assert cold == warm, (
        f"aloop size がキャッシュの有無で変わった: cold={cold} warm={warm}"
        "（obj.source ではなく obj.audio_source を probe すること）")
    # 元素材（48kHz / 5.545s）基準の値であること。映像専用中間物を見ていたら外れる
    assert cold[0] >= 5.5 * 48000
