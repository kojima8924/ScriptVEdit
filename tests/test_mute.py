# -*- coding: utf-8 -*-
"""mute（タイムラインの区間で音を下げる AudioEffect。docs/plan/area_audio.md の M1）。

- 形（dry_run）: 数値・アンカー名・Cue のどれで書いても、積む順・@ を変えても、解いた秒が
  同じなら aeval の式が文字列まで同じ。語りの文を変えると、語の Cue で書いた谷が語と同じ秒だけ
  動く。mute を使わない音声のチェーンには何も足さない。並列レンダの音声レグ・区間結合の音声レグ・
  normalize_audio(mode="linear") の測定パスに同じ式が入る。cold / warm の dry_run が同じ。
- 計画の点検（p.audit()）: 無音（db=None）の区間の重なりを数えない。実尺より後ろが全部無音なら
  bgm-too-short を出さない。mute を持つ音声は BGM 役。
- viz: p.inspect() の文字のレポートに解いた区間が出る（Cue のアドレスを出さない）。
- 実レンダ（短い合成音。0.1 秒ごとの RMS）: 振幅の直線のランプ（±0.5 dB）・区間の中は −90 dBFS
  未満・戻りきる・段の列（0 → −6 → −3 → 無音 → 0）が期待の区分線形どおりでこぶが無い・
  fade=0 でクリックが出ない・loop(crossfade)・duck_under・式の avolume との併用・区間 200 個。
"""
import math
import os
import shutil
import struct
import subprocess
import time
import wave

import pytest

from scriptvedit import Project
from scriptvedit.context import _exec_stack, activate, current_project
from scriptvedit.filters.audio import _mute_regions
from scriptvedit.objects import Object
from scriptvedit.parallel import _build_audio_leg_cmd

_SR = 48000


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


def _need_ffmpeg():
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg / ffprobe が無い環境")


def _tone(path, seconds, *, freq=440.0, amp=0.25, rate=_SR, channels=2):
    """正弦波の wav（s16）"""
    n = int(round(seconds * rate))
    w = 2 * math.pi * freq / rate
    frames = bytearray()
    for i in range(n):
        v = int(amp * math.sin(w * i) * 32767)
        frames += struct.pack("<h", v) * channels
    with wave.open(str(path), "wb") as f:
        f.setnchannels(channels)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(bytes(frames))
    return str(path)


def _dummy_wav(tmp_path, name="dummy.wav"):
    """dry_run 用の短い wav（probe が通れば中身は使わない）"""
    path = tmp_path / name
    if not path.exists():
        _tone(path, 0.2, rate=8000, channels=1)
    return str(path).replace("\\", "/")


def _project(tmp_path, layers, **cfg):
    """layers: [(ファイル名, 本文), ...]（並び順が priority）"""
    p = Project()
    conf = dict(width=64, height=36, fps=30, background_color="black")
    conf.update(cfg)
    p.configure(**conf)
    for i, (name, body) in enumerate(layers):
        path = tmp_path / name
        path.write_text("from scriptvedit import *\n" + body, encoding="utf-8")
        p.layer(str(path), priority=i)
    return p


def _filter_complex(cmd):
    return cmd[cmd.index("-filter_complex") + 1]


def _aeval(cmd):
    """コマンドの mute の aeval（1つ）"""
    parts = [x for x in _filter_complex(cmd).split(",") if "aeval='val(ch)" in x]
    # aeval の式の中の , は \, なので split(",") で切れるのは区切りの , だけではない。
    # 式は \, だけを使うので、aeval で始まる片から次の「:c=same」までをつなぐ
    fc = _filter_complex(cmd)
    out = []
    i = 0
    while True:
        j = fc.find("aeval='val(ch)", i)
        if j < 0:
            break
        k = fc.index("':c=same", j) + len("':c=same")
        out.append(fc[j:k])
        i = k
    assert parts or not out
    return out


def _bgm_object(p):
    return next(o for o in p.objects if isinstance(o, Object)
                and any(e.name == "mute" for e in o.audio_effects))


# --- 形（dry_run） ---

def test_same_seconds_same_filter_regardless_of_form_order_and_position(tmp_path):
    """数値・アンカー名・Cue・積む順・@ の位置を変えても、解いた秒が同じなら式が同じ"""
    wav = _dummy_wav(tmp_path)
    marks = ("m = Object('" + wav + "')\nm.tag('ev').time(4) @ 6\n"
             "anchor('ch2', at=12.0)\n")
    forms = {
        "数値": ("bgm <= mute(6, 10, fade=1.5, back=0.5)\n"
                 "bgm <= mute(12, db=-6, fade=0)\n"),
        "名前": ("bgm <= mute('ev.start', 'ev.end', fade=1.5, back=0.5)\n"
                 "bgm <= mute('ch2', db=-6, fade=0)\n"),
        "Cue": ("bgm <= mute(cue('ch2') - 6, cue('ev.end'), fade=1.5, back=0.5)\n"
                "bgm <= mute(cue('ev.start') + 6.0, db=-6, fade=0)\n"),
        "逆順": ("bgm <= mute('ch2', db=-6, fade=0)\n"
                 "bgm <= mute(6.0, 'ev.end', fade=1.5, back=0.5)\n"),
    }
    exprs = {}
    for label, body in forms.items():
        for at in (3, 5):
            p = _project(tmp_path, [
                (f"l_marks_{label}_{at}.py", marks),
                (f"l_bgm_{label}_{at}.py",
                 f"bgm = Object('{wav}')\nbgm._has_audio = True\nbgm.time(14) @ {at}\n" + body)])
            res = p.render(str(tmp_path / "out.mp4"), dry_run=True)
            ae = _aeval(res["main"])
            assert len(ae) == 1, (label, at, ae)
            exprs[(label, at)] = ae[0]
    values = set(exprs.values())
    assert len(values) == 1, exprs
    expr = values.pop()
    # 数値は小数6桁の固定小数。区間2つ（6〜10 秒・12 秒〜）
    assert "6.000000" in expr and "10.000000" in expr and "12.000000" in expr
    assert "0.501187+0.498813*clip" in expr       # -6 dB の段
    assert "0.010000" in expr                      # fade=0 は 10ms のランプ
    # 式に Object の開始（@ 3 / @ 5）は入らない（adelay の後の t はタイムラインの秒）
    assert "3.000000" not in expr and "5.000000" not in expr


def test_mute_filter_follows_adelay_and_precedes_format(tmp_path):
    """順: avolume → adelay → mute → 形式統一（→ duck_under）。mute の無い音声には何も足さない"""
    wav = _dummy_wav(tmp_path)
    p = _project(tmp_path, [("l.py", (
        f"v = Object('{wav}')\nv._has_audio = True\nv.time(3)\n"
        f"bgm = Object('{wav}')\nbgm._has_audio = True\n"
        "bgm.time(8) @ 1 <= avolume(lambda u: 1 - 0.5 * u) & duck_under(v)\n"
        "bgm <= mute(4, 5)\n"))])
    fc = _filter_complex(p.render(str(tmp_path / "out.mp4"), dry_run=True)["main"])
    chain = next(seg for seg in fc.split(";") if "adelay=1000" in seg)
    i_vol = chain.index("volume=volume=")
    i_delay = chain.index("adelay=1000:all=1")
    i_mute = chain.index("aeval='val(ch)")
    i_fmt = chain.index("aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo")
    assert i_vol < i_delay < i_mute < i_fmt
    # v（mute なし）のチェーンに aeval は無い（音声の duck の検出用枝も mute を通らない）
    v_chain = next(seg for seg in fc.split(";") if seg.startswith("[1:a]"))
    assert "aeval" not in v_chain
    assert fc.count("aeval='val(ch)") == 1


def test_word_cue_moves_with_the_word(tmp_path):
    """語りの文を変えると、語の Cue で書いた谷が語と同じ秒だけ動く"""
    from projects import _mock_tts_with_marks
    from scriptvedit import tts as svtts
    wav = _dummy_wav(tmp_path)

    def region(text):
        p = _project(tmp_path, [("l_say.py", (
            f"say = narrate({text!r}, backend='voicevox', speaker=3, subtitle=False)\n"
            f"bgm = Object('{wav}')\nbgm._has_audio = True\nbgm.time(20) @ 0\n"
            "bgm <= mute(say.at('え') - 0.5, say.at('お'), fade=1, back=0.5)\n"))])
        p.render(str(tmp_path / "out.mp4"), dry_run=True)
        return _mute_regions(p, _bgm_object(p))

    with _mock_tts_with_marks():
        r1 = region("あいう、えお。")
        r2 = region("あいうかきく、えお。")
        shift = (svtts.tts_marks("あいうかきく、えお。").time_of("え")
                 - svtts.tts_marks("あいう、えお。").time_of("え"))
    assert shift > 0.2
    assert len(r1) == len(r2) == 1
    assert r2[0][0] - r1[0][0] == pytest.approx(shift, abs=1e-9)
    assert r2[0][1] - r1[0][1] == pytest.approx(shift, abs=1e-9)


def test_audio_legs_and_measure_carry_the_same_filter(tmp_path):
    """並列レンダの音声レグ・区間結合の音声レグ・linear の測定パスに同じ式が入る"""
    wav = _dummy_wav(tmp_path)
    body = (f"bgm = Object('{wav}')\nbgm._has_audio = True\nbgm.time(6)\n"
            "bgm <= mute(2, 3, db=-12, fade=0.5) & mute(5, fade=1)\n")
    p = _project(tmp_path, [("l.py", body)])
    p.normalize_audio(mode="linear")
    res = p.render(str(tmp_path / "out.mp4"), dry_run=True)
    main_ae = _aeval(res["main"])
    assert len(main_ae) == 1
    measure = [c for k, c in res["cache"].items() if k.endswith(".json")]
    assert len(measure) == 1 and _aeval(measure[0]) == main_ae
    leg = _build_audio_leg_cmd(p, "audio.m4a")
    assert _aeval(leg) == main_ae

    seg = tmp_path / "seg_0.mp4"
    seg.write_bytes(b"")
    p2 = _project(tmp_path, [("l2.py", body)])
    p2.normalize_audio(mode="linear")
    res2 = p2.render(str(tmp_path / "out2.mp4"), dry_run=True, video_segments=[str(seg)])
    legs = [c for k, c in res2["cache"].items() if k.endswith(".m4a")]
    assert len(legs) == 1 and _aeval(legs[0]) == main_ae


def test_without_mute_chain_is_unchanged(tmp_path):
    """mute を使わない音声のチェーンは mute を足す前と同じ（aeval が現れない）"""
    wav = _dummy_wav(tmp_path)
    p = _project(tmp_path, [("l.py", (
        f"bgm = Object('{wav}')\nbgm._has_audio = True\nbgm.time(4) @ 1 <= avolume(0.5)\n"))])
    fc = _filter_complex(p.render(str(tmp_path / "out.mp4"), dry_run=True)["main"])
    assert "aeval" not in fc
    assert ("[1:a]atrim=duration=4,asetpts=PTS-STARTPTS,volume=volume='0.5':eval=frame,"
            "adelay=1000:all=1,aformat=sample_fmts=fltp:sample_rates=48000:"
            "channel_layouts=stereo[a0]") in fc


def test_dry_run_cold_warm_identical(tmp_path, monkeypatch):
    """mute は式だけなので、実レンダの前後で dry_run が同じ（loop(crossfade) の素材と併用）"""
    _need_ffmpeg()
    monkeypatch.chdir(tmp_path)
    wav = _tone(tmp_path / "tone.wav", 3.0).replace("\\", "/")
    body = (f"bgm = Object('{wav}')\n"
            "bgm.time(6) <= loop(crossfade=0.5, tail=0) & mute(2, 3, fade=0.5)\n")
    p1 = _project(tmp_path, [("l.py", body)])
    cold = p1.render("out.mp4", dry_run=True)
    _project(tmp_path, [("l.py", body)]).render("out.mp4")
    warm = _project(tmp_path, [("l.py", body)]).render("out.mp4", dry_run=True)
    assert cold == warm


def test_many_regions_build_a_shallow_expression(tmp_path):
    """区間 200 個: 式は二分木（深さ log）で、全区間の min と同じ値"""
    wav = _dummy_wav(tmp_path)
    body = (f"bgm = Object('{wav}')\nbgm._has_audio = True\nbgm.time(21)\n"
            "for i in range(200):\n"
            "    bgm <= mute(0.1 * i + 0.04, 0.1 * i + 0.06, db=-20, fade=0.01, back=0.01)\n")
    p = _project(tmp_path, [("l.py", body)])
    res = p.render(str(tmp_path / "out.mp4"), dry_run=True)
    regions = _mute_regions(p, _bgm_object(p))
    assert len(regions) == 200
    ae = _aeval(res["main"])
    assert len(ae) == 1
    # 入れ子の深さ（括弧の最大の深さ）は区間の数に比例しない
    depth = cur = 0
    for ch in ae[0]:
        cur += ch == "("
        cur -= ch == ")"
        depth = max(depth, cur)
    assert depth < 40


# --- 計画の点検・viz ---

def test_audit_counts_silence_as_not_sounding(tmp_path):
    """無音の区間の重なりは audio-overlap-no-duck に数えない。mute を持つ音声は BGM 役"""
    wav = _dummy_wav(tmp_path)

    def codes(mute_line):
        p = _project(tmp_path, [("l.py", (
            f"bgm = Object('{wav}')\nbgm._has_audio = True\nbgm.time(10) @ 0\n"
            f"v = Object('{wav}')\nv._has_audio = True\nv.time(3) @ 4\n" + mute_line))])
        p.render(str(tmp_path / "out.mp4"), dry_run=True)
        return [f["code"] for f in p.audit(quiet=True)]

    # 声の間（4〜7 秒）BGM は無音 → 重なりなし
    assert "audio-overlap-no-duck" not in codes("bgm <= mute(4, 7, fade=1, back=1)\n")
    # 段（-6 dB）は鳴っている → 重なる
    assert "audio-overlap-no-duck" in codes("bgm <= mute(4, 7, db=-6)\n")
    # 無音が声の一部だけ（4〜5 秒）→ 残りの 2 秒が重なる
    assert "audio-overlap-no-duck" in codes("bgm <= mute(4, 5)\n")


def test_audit_bgm_too_short_respects_silence(tmp_path):
    """実尺より後ろの窓が全部 mute(db=None) の無音なら bgm-too-short を出さない"""
    _need_ffmpeg()
    wav = _tone(tmp_path / "short.wav", 3.0).replace("\\", "/")

    def codes(mute_line):
        p = _project(tmp_path, [("l.py", (
            f"bgm = Object('{wav}')\nbgm.time(8) @ 0\n" + mute_line))])
        p.render(str(tmp_path / "out.mp4"), dry_run=True)
        return [f["code"] for f in p.audit(quiet=True)]

    assert "bgm-too-short" in codes("bgm <= mute(1, 2, db=-6)\n")
    assert "bgm-too-short" not in codes("bgm <= mute(2.5, fade=1)\n")
    assert "bgm-too-short" in codes("bgm <= mute(2.5, 6, fade=1)\n")


def test_viz_report_shows_resolved_regions(tmp_path):
    """p.inspect() の文字のレポートに解いた区間（タイムラインの秒）が出る"""
    from scriptvedit.viz import report_text
    wav = _dummy_wav(tmp_path)
    p = _project(tmp_path, [
        ("l_marks.py", "anchor('ch2', at=5.0)\n"),
        ("l.py", (f"bgm = Object('{wav}')\nbgm._has_audio = True\nbgm.time(8) @ 1\n"
                  "bgm <= mute(cue('ch2') - 2, 'ch2', fade=1, back=0)\n"
                  "bgm <= mute(6, db=-6)\n"))])
    p.render(str(tmp_path / "out.mp4"), dry_run=True)
    text = report_text(p)
    assert "mute=3–5s 無音（fade 1・back 0.01）" in text
    assert "6s〜終わり -6.0dB（fade 2）" in text
    assert "0x" not in text.split("mute=")[1].split("\n")[0]


# --- 実レンダ ---

def _render_pcm(tmp_path, body, name, *, seconds=None):
    """body のレイヤーを書き出して、左チャンネルの PCM（float・48kHz）を返す"""
    p = _project(tmp_path, [(f"l_{name}.py", body)])
    out = tmp_path / f"{name}.mp4"
    p.render(str(out))
    raw = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(out), "-map", "0:a",
         "-af", "pan=mono|c0=c0", "-ar", str(_SR), "-f", "f32le", "-"],
        check=True, capture_output=True, timeout=300).stdout
    return struct.unpack(f"<{len(raw) // 4}f", raw)


def _rms_db(vals, a, b):
    seg = vals[int(round(a * _SR)):int(round(b * _SR))]
    if not seg:
        return -999.0
    return 20 * math.log10(math.sqrt(sum(x * x for x in seg) / len(seg)) + 1e-15)


def _gain(t, regions):
    """期待の倍率（区間ごとの g+(1-g)*clip(max((a-t)/fade, (t-b)/back), 0, 1) の最小）"""
    g_all = 1.0
    for a, b, db, fade, back in regions:
        g = 0.0 if db is None else 10 ** (db / 20)
        fade, back = max(fade, 0.01), max(back, 0.01)
        r = (a - t) / fade
        if b is not None:
            r = max(r, (t - b) / back)
        g_all = min(g_all, g + (1 - g) * min(max(r, 0.0), 1.0))
    return g_all


def _expected_db(ref_db, a, b, regions):
    """窓 [a, b) の期待の RMS（参照の RMS × 倍率の二乗平均の平方根）"""
    n = 200
    ms = sum(_gain(a + (b - a) * (k + 0.5) / n, regions) ** 2 for k in range(n)) / n
    return ref_db + 10 * math.log10(ms + 1e-30)


def _check_shape(vals, regions, t0, t1, *, tol=0.5, floor=-40.0):
    """[t0, t1) の 0.1 秒ごとの RMS が期待（区分線形の倍率）と ±tol dB。

    期待が参照より floor dB 以上小さい窓は「無音か十分小さい」側で見る（−90 dBFS 未満か、
    期待より小さくない程度）。参照は最初の 1 秒（mute の外）。
    """
    ref = _rms_db(vals, 0.5, 1.5)
    bad = []
    for k in range(int(round(t0 * 10)), int(round(t1 * 10))):
        a, b = k / 10, (k + 1) / 10
        exp = _expected_db(ref, a, b, regions)
        got = _rms_db(vals, a, b)
        if exp < ref + floor:
            if exp < -200 and got >= -90:
                bad.append((a, round(got, 2), "無音のはず"))
            continue
        if abs(got - exp) > tol:
            bad.append((a, round(got, 2), round(exp, 2)))
    assert not bad, bad


def test_render_fade_region_back(tmp_path):
    """mute(10, 13, fade=2, back=1): 8〜10 秒が振幅の直線、10〜13 秒は −90 dBFS 未満、14 秒で戻りきる"""
    _need_ffmpeg()
    wav = _tone(tmp_path / "tone.wav", 16.0).replace("\\", "/")
    vals = _render_pcm(tmp_path, (f"bgm = Object('{wav}')\nbgm.time(16)\n"
                                  "bgm <= mute(10, 13, fade=2, back=1)\n"), "fade")
    regions = [(10, 13, None, 2, 1)]
    _check_shape(vals, regions, 1.0, 16.0)
    for k in range(100, 130):
        assert _rms_db(vals, k / 10, (k + 1) / 10) < -90, k / 10
    ref = _rms_db(vals, 0.5, 1.5)
    assert abs(_rms_db(vals, 14.0, 15.0) - ref) < 0.1
    # 前は元のまま（7 秒まで）
    assert abs(_rms_db(vals, 2.0, 7.0) - ref) < 0.1


def test_render_step_sequence_without_bump(tmp_path):
    """段の列（0 → −6 → −3 → 無音 → 0）が期待の区分線形どおりで、境目にこぶが無い"""
    _need_ffmpeg()
    wav = _tone(tmp_path / "tone.wav", 13.0).replace("\\", "/")
    regions = [(3, 5, -6, 1, 1), (5, 7, -3, 1, 1), (7, 9, None, 1, 1)]
    body = (f"bgm = Object('{wav}')\nbgm.time(13)\n"
            "bgm <= mute(3, 5, db=-6, fade=1, back=1)\n"
            "bgm <= mute(5, 7, db=-3, fade=1, back=1)\n"
            "bgm <= mute(7, 9, fade=1, back=1)\n")
    vals = _render_pcm(tmp_path, body, "steps")
    _check_shape(vals, regions, 1.0, 13.0)
    # こぶ: 期待は各区間で単調（下げ → 段 → 上げ → 段 → 下げ → 無音 → 上げ）。
    # 0.1 秒ごとの RMS が単調の向きから 0.3 dB を超えて逆へ振れない
    rms = [_rms_db(vals, k / 10, (k + 1) / 10) for k in range(10, 130)]
    for lo, hi, sign in ((2.0, 3.0, -1), (5.0, 6.0, +1), (6.0, 7.0, -1), (9.0, 10.0, +1)):
        seg = rms[int(lo * 10) - 10:int(hi * 10) - 10]
        for x, y in zip(seg, seg[1:]):
            if x < -200 or y < -200:
                continue
            assert sign * (y - x) > -0.3, (lo, hi, x, y)


def test_render_fade_zero_has_no_click(tmp_path):
    """fade=0 / back=0（10ms のランプ）: 隣り合う標本の差の最大が、mute なしの同じ音の 1.5 倍以下"""
    _need_ffmpeg()
    wav = _tone(tmp_path / "tone.wav", 6.0).replace("\\", "/")
    vals = _render_pcm(tmp_path, (f"bgm = Object('{wav}')\nbgm.time(6)\n"
                                  "bgm <= mute(2.5, 3.5, fade=0, back=0)\n"), "zero")

    def max_step(a, b):
        seg = vals[int(a * _SR):int(b * _SR)]
        return max(abs(y - x) for x, y in zip(seg, seg[1:]))

    plain = max_step(0.5, 2.0)
    assert max_step(2.3, 3.7) <= 1.5 * plain
    assert _rms_db(vals, 2.55, 3.45) < -90


def test_render_after_adelay(tmp_path):
    """後ろへ置いた音（adelay つき）でも区間はタイムラインの秒で効く"""
    _need_ffmpeg()
    wav = _tone(tmp_path / "tone.wav", 8.0).replace("\\", "/")
    vals = _render_pcm(tmp_path, (f"bgm = Object('{wav}')\nbgm.time(8) @ 2.5\n"
                                  "bgm <= mute(6, 8, fade=1, back=1)\n"), "delayed")
    assert _rms_db(vals, 0.0, 2.4) < -90
    ref = _rms_db(vals, 3.0, 4.9)
    assert ref > -40
    for k in range(60, 80):
        assert _rms_db(vals, k / 10, (k + 1) / 10) < -90, k / 10
    # 下げ（5〜6 秒）と戻し（8〜9 秒）の形
    for k in list(range(50, 60)) + list(range(80, 90)):
        a = k / 10
        exp = _expected_db(ref, a, a + 0.1, [(6, 8, None, 1, 1)])
        if exp > ref - 40:
            assert abs(_rms_db(vals, a, a + 0.1) - exp) < 0.5, a
    assert abs(_rms_db(vals, 9.1, 10.4) - ref) < 0.1


def test_render_loop_head_after_adelay_has_no_nan(tmp_path):
    """loop(crossfade=, head>0) の部分グラフの後の adelay でも書き出せる。

    この形の adelay は頭に足す無音の最初のフレーム（2048 サンプル）に pts を付けず、
    aeval の t が NaN になる（asetpts=N/SR/TB で振り直す前。FFmpeg 8 で実測。手元の
    合成音の wav では再現せず、同梱の mp3 で再現した）。end=None の区間があると一番
    後ろの小区間の式が NaN を返し、0 × NaN の標本で AAC のエンコーダが Invalid argument
    で止まった。"""
    _need_ffmpeg()
    from scriptvedit import asset
    src = asset("audio/bgm_loop.mp3").replace("\\", "/")
    vals = _render_pcm(tmp_path, (
        f"bgm = Object('{src}')\n"
        "bgm.time(10) @ 2 <= loop(crossfade=1.5, tail=24, head=0.5)\n"
        "bgm <= mute(5, 7, fade=1, back=1) & mute(10, fade=1)\n"), "loophead")
    for k in list(range(50, 70)) + list(range(100, 120)):
        assert _rms_db(vals, k / 10, (k + 1) / 10) < -90, k / 10
    assert _rms_db(vals, 2.5, 3.9) > -50
    assert _rms_db(vals, 8.1, 8.9) > -50


def test_render_with_loop_duck_and_expression_volume(tmp_path):
    """loop(crossfade)・duck_under・式の avolume と併用しても区間は無音、外は鳴る"""
    _need_ffmpeg()
    bgm = _tone(tmp_path / "bgm.wav", 3.0).replace("\\", "/")
    voice = _tone(tmp_path / "voice.wav", 1.0, freq=200.0, rate=24000,
                  channels=1).replace("\\", "/")
    body = (f"v = Object('{voice}')\nv.time(1) @ 1\n"
            f"bgm = Object('{bgm}')\n"
            "bgm.time(10) @ 0 <= loop(crossfade=0.5, tail=0) "
            "& avolume(lambda u: 0.5 + 0.5 * u) & duck_under(v, ratio=6)\n"
            "bgm <= mute(5, 7, fade=1, back=1)\n")
    vals = _render_pcm(tmp_path, body, "combo")
    for k in range(50, 70):
        assert _rms_db(vals, k / 10, (k + 1) / 10) < -90, k / 10
    assert _rms_db(vals, 3.0, 3.9) > -40
    assert _rms_db(vals, 8.2, 9.8) > -40


def test_render_many_regions(tmp_path):
    """区間 200 個（0.1 秒ごとに 20 ms の -20 dB の谷）を書き出せ、谷の深さが合う"""
    _need_ffmpeg()
    wav = _tone(tmp_path / "tone.wav", 21.0).replace("\\", "/")
    body = (f"bgm = Object('{wav}')\nbgm.time(21)\n"
            "for i in range(200):\n"
            "    bgm <= mute(0.1 * i + 1.03, 0.1 * i + 1.07, db=-20, fade=0.01, back=0.01)\n")
    t0 = time.monotonic()
    vals = _render_pcm(tmp_path, body, "many")
    assert time.monotonic() - t0 < 120
    ref = _rms_db(vals, 0.2, 0.9)
    # 谷の真ん中（1.04〜1.06 秒など）は −20 dB
    for i in (0, 57, 199):
        c = 0.1 * i + 1.04
        assert abs(_rms_db(vals, c, c + 0.02) - (ref - 20)) < 1.0, i
