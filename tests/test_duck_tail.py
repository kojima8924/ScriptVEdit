# -*- coding: utf-8 -*-
"""duck_under で下げた音の末尾が欠けない（area_audio M0）。

FFmpeg 8 の sidechaincompress は、本線（下げる音）の EOF を受けた時点で、検出用枝の
まだ届いていない分の本線を捨てて終わる（activate が本線の EOF をそのまま出力へ渡す）。
検出用枝が本線より遅れて届く形（相手が本線の終わりの後も鳴っている・相手が多い・
hold の包絡の計算が重い）では、下げた音の最後が実行ごとに不定に欠けた（手元の実測で
1 回のレンダごとに 0〜約 1.1 秒。形ごとの値は docs/plan/area_audio.md の M0 の結果）。
相手が本線より先に止む形では検出用枝は apad の無音を即座に出せるので欠けず、そのため
「相手1つでは再現しない」と見えていた。

直し（project.py の duck_under の段）: 本線の写しを取り、本線は apad で無限に延ばして
sidechaincompress へ渡す（本線の EOF が届かない）。長さは写しを音量 0 にして
amix(duration=first) の先頭に置いて決める（amix は先頭入力の残りを出し切ってから終わる）。
0 を足すだけなので、下げた音の値は直す前に欠けなかった回とビット単位で同じ。

- グラフの形（dry_run）は常に走る。
- 実レンダ: 欠けが一番出やすい形（本線は素材の終わりで終わり、相手は本線の後まで鳴る）を
  6 回レンダする軽い回帰は常に走る（直す前は 6 回のうち数回で欠けた）。
- 相手が多い形・hold・loop の BGM・断片に切った BGM・normalize_audio の dynamic / linear・
  並列レンダの音声レグ・区間結合の音声レグの一覧は realrender の印つき（--realrender-all）。

測り方: BGM は左チャンネルだけ、声（相手）は中央（モノラル）に置き、出力の L−R
（声が打ち消され、下げた BGM だけが残る）を 20ms ごとに見て、BGM が鳴るはずの区間に
無音の窓が無いことと、最後の 1 秒の RMS を確かめる。
"""
import math
import shutil
import struct
import subprocess
import wave

import pytest

from scriptvedit import Project
from scriptvedit.context import _exec_stack, activate, current_project

_SR = 48000
_WIN = _SR // 50                 # 20ms
_SILENT_PEAK = 30                # s16 のピークがこれ未満の窓は「無音」（約 -61 dBFS）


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


def _write_wav(path, seconds, rate, channels, sample):
    n = int(round(seconds * rate))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = bytearray()
        for i in range(n):
            for c in range(channels):
                v = sample(i / rate, c)
                frames += struct.pack("<h", int(max(-1.0, min(1.0, v)) * 32767))
        w.writeframes(bytes(frames))


def _bgm(path, seconds, rate=48000):
    """左チャンネルだけの 880Hz（ステレオ。L−R で声を打ち消して BGM だけを見る）。

    既定は 48kHz。混ぜる前の形式（48kHz）と同じ周波数の本線は途中にリサンプラが入らず、
    素材の EOF がすぐ sidechaincompress へ届くので欠けやすい（44.1kHz の本線は
    リサンプラが EOF を求められるまで抱えるので、手元では欠けなかった）。
    """
    _write_wav(path, seconds, rate, 2,
               lambda t, c: 0.4 * math.sin(2 * math.pi * 880 * t) if c == 0 else 0.0)


def _voice(path, seconds):
    """200Hz の「声」（24kHz モノラル。TTS の形）"""
    _write_wav(path, seconds, 24000, 1, lambda t, c: 0.3 * math.sin(2 * math.pi * 200 * t))


def _project(tmp_path, body, name="l_duck_tail.py", **cfg):
    layer = tmp_path / name
    layer.write_text("from scriptvedit import *\n" + body, encoding="utf-8")
    p = Project()
    p.configure(width=64, height=36, fps=30, background_color="black", **cfg)
    p.layer(str(layer), priority=1)
    return p


def _side_minus(video):
    """出力の L−R（s16・48kHz）"""
    raw = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(video),
         "-map", "0:a", "-af", "pan=mono|c0=c0-c1", "-ar", str(_SR),
         "-f", "s16le", "-"],
        check=True, capture_output=True, timeout=300).stdout
    return struct.unpack(f"<{len(raw) // 2}h", raw)


def _silent_windows(vals, a, b):
    """[a, b) 秒の中で無音の 20ms 窓の数"""
    n = 0
    for j in range(int(a * _SR) // _WIN, int(b * _SR) // _WIN):
        seg = vals[j * _WIN:(j + 1) * _WIN]
        if len(seg) < _WIN or max(abs(x) for x in seg) < _SILENT_PEAK:
            n += 1
    return n


def _rms_db(vals, a, b):
    seg = vals[int(a * _SR):int(b * _SR)]
    if not seg:
        return -999.0
    return 20 * math.log10(math.sqrt(sum(x * x for x in seg) / len(seg)) / 32768 + 1e-12)


def _check_spans(video, spans, edge=0.06):
    """BGM の各区間 [a, b) に無音の窓が無いこと。戻り値は (音声の長さ, 最後の区間の最後の 1 秒の RMS)。

    edge は区間の両端で見ない幅（AAC の前後のにじみと、区間の端の 20ms 窓のずれの分）。
    """
    vals = _side_minus(video)
    length = len(vals) / _SR
    for a, b in spans:
        miss = _silent_windows(vals, a + edge, b - edge)
        assert miss == 0, (
            f"BGM の区間 {a}〜{b} 秒に無音の窓が {miss} 個（{miss * 0.02:.2f} 秒）"
            f"あります（下げた音の末尾が欠けた）。音声の長さ {length:.3f} 秒")
    a, b = spans[-1]
    return length, _rms_db(vals, b - 1.0 - edge, b - edge)


# --- グラフの形 ----------------------------------------------------------

def test_graph_pads_main_and_takes_length_from_zeroed_copy(tmp_path):
    _need_ffmpeg()
    _bgm(tmp_path / "bgm.wav", 1)
    _voice(tmp_path / "v.wav", 1)
    p = _project(tmp_path,
                 f"v = Object({str(tmp_path / 'v.wav')!r})\n"
                 "v.show(1)\n"
                 f"bg = Object({str(tmp_path / 'bgm.wav')!r})\n"
                 "bg.show(1) <= duck_under(v)\n")
    cmd = p.render(str(tmp_path / "dry.mp4"), dry_run=True)["main"]
    parts = cmd[cmd.index("-filter_complex") + 1].split(";")
    # 本線の写しを取り、本線は apad で延ばしてから下げる（本線の EOF を sidechaincompress へ渡さない）
    assert "[a1]asplit[dlen1][dmain1]" in parts
    assert "[dmain1]apad[dmainp1]" in parts
    assert ("[dmainp1][dside1]sidechaincompress=threshold=0.05:ratio=8"
            ":attack=20:release=250[dcomp1]") in parts
    # 長さは写し（音量 0）を先頭にした amix(duration=first) で決める
    assert "[dlen1]volume=0[dzero1]" in parts
    assert "[dzero1][dcomp1]amix=inputs=2:duration=first:normalize=0[duck1]" in parts
    assert parts[-1] == "[a0][duck1]amix=inputs=2:normalize=0[aout]"


# --- 実レンダ（軽い回帰。常に走る）-----------------------------------------

def test_tail_survives_when_other_outlasts_main(tmp_path):
    """本線は素材の終わりで終わり、相手は本線の後も鳴る（欠けが一番出やすい形）。6 回とも欠けない"""
    _need_ffmpeg()
    _bgm(tmp_path / "bgm.wav", 5)
    _voice(tmp_path / "v.wav", 6)
    body = (f"v = Object({str(tmp_path / 'v.wav')!r})\n"
            "(v @ 0).show(6)\n"
            f"bg = Object({str(tmp_path / 'bgm.wav')!r})\n"
            "bg @ 0\n"
            "bg <= duck_under(v)\n")
    for i in range(6):
        out = tmp_path / f"o{i}.mp4"
        _project(tmp_path, body).render(str(out), timeout=300)
        length, tail = _check_spans(out, [(0.0, 5.0)])
        assert length == pytest.approx(6.0, abs=0.05)
        assert tail > -40, tail


# --- 実レンダ（形の一覧。--realrender-all）-----------------------------------

def _voices_body(tmp_path, n, t_end):
    """n 本の声を 0.5 秒から並べ、最後の1本は t_end の 0.5 秒前から t_end の 1 秒後まで鳴らす。

    戻り値は (レイヤーの本文, 声の (開始, 終わり) の列)。声の素材は長さ 4 種を使い回す。
    """
    lengths = (0.9, 1.3, 1.7, 2.2)
    for k, ln in enumerate(lengths):
        path = tmp_path / f"v{k}.wav"
        if not path.exists():
            _voice(path, ln)
    last = tmp_path / "vlast.wav"
    if not last.exists():
        _voice(last, 1.5)
    lines = ["vs = []"]
    spans = []
    t = 0.5
    step = max(0.4, (t_end - 1.5) / max(1, n - 1))
    for k in range(n - 1):
        ln = lengths[k % len(lengths)]
        t0 = round(t, 3)
        lines.append(f"v = Object({str(tmp_path / f'v{k % len(lengths)}.wav')!r})")
        lines.append(f"(v @ {t0}).show({ln})")
        lines.append("vs.append(v)")
        spans.append((t0, t0 + ln))
        t += step
    t0 = round(t_end - 0.5, 3)
    lines.append(f"v = Object({str(last)!r})")
    lines.append(f"(v @ {t0}).show(1.5)")
    lines.append("vs.append(v)")
    spans.append((t0, t0 + 1.5))
    return "\n".join(lines) + "\n", spans


_FORMS = [
    # (id, 声の本数, hold, BGM の形, normalize_audio の mode, レンダの経路)
    ("one_long_other", 1, 0, "file", None, "plain"),
    ("voices10", 10, 0, "file", None, "plain"),
    ("voices10_bgm44k", 10, 0, "file44k", None, "plain"),
    ("voices10_hold", 10, 600, "file", None, "plain"),
    ("voices40", 40, 0, "file", None, "plain"),
    ("voices40_hold", 40, 600, "file", None, "plain"),
    ("loop_voices20_hold", 20, 600, "loop", None, "plain"),
    ("pieces_voices20", 20, 0, "pieces", None, "plain"),
    ("pieces_voices20_hold", 20, 600, "pieces", None, "plain"),
    ("voices20_dynamic", 20, 0, "file", "dynamic", "plain"),
    ("voices20_linear", 20, 600, "file", "linear", "plain"),
    ("voices20_parallel", 20, 600, "file", None, "parallel"),
    ("voices20_linear_segments", 20, 600, "file", "linear", "segments"),
]


@pytest.mark.realrender
@pytest.mark.parametrize("form", _FORMS, ids=[f[0] for f in _FORMS])
def test_tail_survives_in_many_forms(form, tmp_path, monkeypatch):
    _need_ffmpeg()
    name, n, hold, shape, mode, route = form
    monkeypatch.chdir(tmp_path)        # __cache__（音声レグ・測定 JSON）を試験ごとに空にする
    t_end = 12.0 if n <= 20 else 24.0  # BGM の終わり（40 本は長めに並べる）
    body, voice_spans = _voices_body(tmp_path, n, t_end)
    bgm = tmp_path / "bgm.wav"
    if shape in ("file", "file44k"):
        # 素材の終わり＝BGM の終わり
        _bgm(bgm, t_end, rate=44100 if shape == "file44k" else 48000)
        body += f"bg = Object({str(bgm)!r})\nbg @ 0\n"
        body += f"bg <= duck_under(*vs, hold={hold})\n"
        spans = [(0.0, t_end)]
    elif shape == "loop":
        _bgm(bgm, 5)                   # 5 秒の素材を loop で伸ばす
        body += f"bg = Object({str(bgm)!r})\n(bg @ 0).show({t_end})\n"
        body += f"bg <= loop() & duck_under(*vs, hold={hold})\n"
        spans = [(0.0, t_end)]
    else:                              # 断片に切って並べ、重なる声だけを相手にする
        _bgm(bgm, 20)
        cuts = [0.0, 4.4, 8.1, t_end]
        body += "spans = " + repr(voice_spans) + "\n"
        spans = []
        for a, b in zip(cuts, cuts[1:]):
            off = round(1.0 + a / 3, 3)
            body += (f"o = Object({str(bgm)!r})[{off}:{round(off + b - a, 3)}]\n"
                     f"o @ {a}\n"
                     f"others = [v for v, (s, e) in zip(vs, spans) if e > {a} and s < {b}]\n"
                     f"o <= duck_under(*others, hold={hold})\n")
            spans.append((a, b))
    p = _project(tmp_path, body, name=f"l_{name}.py")
    if mode is not None:
        p.normalize_audio(mode=mode)
    out = tmp_path / f"{name}.mp4"
    total = max(e for _s, e in voice_spans)
    if route == "plain":
        p.render(str(out), timeout=600)
    elif route == "parallel":
        p.render(str(out), timeout=600, parallel=2)
    else:
        # 映像は音声の総尺と同じ長さの区間 1 本（黒）
        seg_layer = tmp_path / "seg_layer.py"
        seg_layer.write_text(
            "from scriptvedit import *\n"
            f"pause.time({total})\n", encoding="utf-8")
        seg = Project()
        seg.configure(width=64, height=36, fps=30, background_color="black")
        seg.layer(str(seg_layer), priority=0)
        seg_path = tmp_path / "seg.mp4"
        seg.render(str(seg_path), timeout=300)
        p.render(str(out), timeout=600, video_segments=[str(seg_path)])
    length, tail = _check_spans(out, spans)
    assert length == pytest.approx(total, abs=0.05), (length, total)
    # 最後の 1 秒は最後の声で下がっているが、無音ではない
    assert tail > -45, tail
    print(f"{name}: 音声の長さ {length:.3f} 秒（期待 {total:.3f}）・最後の 1 秒の L−R の RMS {tail:.1f} dBFS")
