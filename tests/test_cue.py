# -*- coding: utf-8 -*-
"""Cue（後で解ける時刻。base M1）のテスト。

確かめること（docs/plan/area_base.md §7 の Cue の項）:
  * 語りの文を変えると、@ cue の Object・Cue − Cue で渡した図の印・他レイヤーの cue("名前") が
    同じ秒だけ動く
  * 数値・名前・Cue で書いた同じ時刻が同じ秒に解ける（@・until・show_until・pause.until・
    p.marker・anchor(名前, at=)）。dry_run のコマンドも同じ（int / float の型まで。同一出力なら同一鍵）
  * Cue の算術と、§3 のエラー（端・持ち主の違う引き算・float・比較・未定義・0 秒より前・循環
    （名前を通るもの・値が動かないものも）・タイムラインに無い持ち主・時間を変える op・backend の明示）。
    pause.until の目標だけは 0 秒より前でも間を空けないだけ（前からの決まり）
  * audio_sequence に消費した音声を time()・@ で戻すと、戻した位置に置く（前と同じ）
  * レイヤーの中で打った marker（Object の Cue）は実行ごとに打ち直す（Plan の分が残らない）。
    部分レンダで窓の外の web Object を外しても、その Object の Cue の marker は解ける
  * Plan / Render の構造検査を通り、repr(cue) が毎回同じ（アドレスを出さない）
  * VOICEVOX のエンジンが止まっていても marks の控えがあれば dry_run が通り、控えが無ければ
    ConnectionError
  * audio_sequence に入れた語りの語が正しい秒になる
  * 精度 approx の語は p.audit() の info cue-approx
  * カメラの動きの Cue（scene M2。sc.zoom の戻り値の .start / .end）: 語りの文を変えると着地のコマと
    @ mv.end の物が同じだけ動く・同じ時刻を数値・名前・Cue で書くと同じコマンド・repr が毎回同じ

VOICEVOX は urllib.request.urlopen をモックした偽のエンジン（文から audio_query を作り、
モーラの所だけ音のある wav を返す）で代役する。実エンジンは使わない。
"""
import array
import io
import json
import math
import os
import re
import shutil
import urllib.error
import urllib.parse
import urllib.request
import wave

import pytest

import scriptvedit as sv
from scriptvedit import Object, Project, asset, cue
from scriptvedit import tts as svtts
from scriptvedit.audio import _probe_audio_length
from scriptvedit.chapters import _sorted_markers
from scriptvedit.context import _exec_stack, activate, current_project
from scriptvedit.timeline import Cue, _abs_seconds

_F = 93.75          # VOICEVOX のフレームレート（24000 / 256）
_MORA = 10          # 偽のエンジンの1モーラのフレーム数
_PAUSE = 20         # 句読点の間のフレーム数
_PRE = 9            # 前後の無音（0.1 秒 → 9 フレームへ丸まる）

needs_ffprobe = pytest.mark.skipif(
    shutil.which("ffprobe") is None, reason="ffprobe が無い環境（ffmpeg の同梱）")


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


# =============================================================================
# 偽の VOICEVOX エンジン（文 → audio_query → 音のある wav）
# =============================================================================

def _kata(ch):
    return chr(ord(ch) + 0x60) if "ぁ" <= ch <= "ゖ" else ch


def _mora(text):
    return {"text": text, "consonant": None, "consonant_length": None,
            "vowel": "a", "vowel_length": _MORA / _F, "pitch": 5.0}


def _query_for(text):
    """文から audio_query を作る: 仮名は1モーラ、漢字は2モーラ（カ・ン。読みと対応しない
    ので精度は近似になる）、「、」「。」の所で句を切り、文中の切れ目には間を置く"""
    phrases, cur = [], []

    def flush():
        if cur:
            phrases.append({"moras": list(cur), "accent": 1, "is_interrogative": False,
                            "pause_mora": {"text": "、", "consonant": None,
                                           "consonant_length": None, "vowel": "pau",
                                           "vowel_length": _PAUSE / _F, "pitch": 0.0}})
            cur.clear()

    for ch in text:
        k = _kata(ch)
        if "ァ" <= k <= "ヺ":
            cur.append(_mora(k))
        elif ch in "、。":
            flush()
        elif "一" <= ch <= "鿿":
            cur.extend([_mora("カ"), _mora("ン")])
    flush()
    phrases[-1]["pause_mora"] = None       # 文末の句点は間にならない
    return {"accent_phrases": phrases, "speedScale": 1.0, "pitchScale": 0.0,
            "intonationScale": 1.0, "volumeScale": 1.0,
            "prePhonemeLength": 0.1, "postPhonemeLength": 0.1,
            "pauseLength": None, "pauseLengthScale": 1.0,
            "outputSamplingRate": 24000, "outputStereo": False}


def _wav_for(query):
    """クエリの時刻どおりの wav（モーラの間だけ 440Hz の音、間と前後は無音）"""
    tl = svtts._query_timeline(query)
    n = int(round(tl["duration"] * _F)) * 256
    samples = array.array("h", [0]) * n
    for e in tl["elems"]:
        if e["kind"] != "mora":
            continue
        for i in range(int(round(e["start"] * 24000)), int(round(e["end"] * 24000))):
            samples[i] = int(6000 * math.sin(2 * math.pi * 440 * i / 24000))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(samples.tobytes())
    return buf.getvalue()


class _Resp:
    def __init__(self, body):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _TextEngine:
    """文ごとに audio_query を作る VOICEVOX のモック"""

    def __init__(self):
        self.up = True
        self.calls = []

    def urlopen(self, req, timeout=None):
        url = getattr(req, "full_url", req)
        parsed = urllib.parse.urlparse(url)
        self.calls.append(parsed.path)
        if not self.up:
            raise urllib.error.URLError(ConnectionRefusedError(10061, "refused"))
        if parsed.path == "/version":
            return _Resp(json.dumps("0.25.2").encode("utf-8"))
        if parsed.path == "/audio_query":
            text = urllib.parse.parse_qs(parsed.query)["text"][0]
            return _Resp(json.dumps(_query_for(text)).encode("utf-8"))
        if parsed.path == "/synthesis":
            return _Resp(_wav_for(json.loads(req.data)))
        raise AssertionError(f"想定外の URL: {url}")


def _new_process(monkeypatch):
    """tts のプロセス内のメモを空にする（別のプロセスで動かしたのと同じにする）"""
    monkeypatch.setattr(svtts, "_VOICEVOX_ENGINE_SIG_MEMO", {})
    monkeypatch.setattr(svtts, "_VOICEVOX_OFFLINE_SIG_MEMO", {})
    monkeypatch.setattr(svtts, "_VOICEVOX_SIG_SAVED", set())
    monkeypatch.setattr(svtts, "_VOICEVOX_OFFLINE_WARNED", set())


@pytest.fixture
def engine(monkeypatch):
    eng = _TextEngine()
    monkeypatch.setattr(urllib.request, "urlopen", eng.urlopen)
    _new_process(monkeypatch)
    return eng


def _word_time(text, word, cache, nth=0):
    """偽のエンジンで、文の中の語が読まれ始める秒（wav の先頭から）"""
    return svtts.tts_marks(text, backend="voicevox", speaker=3,
                           cache_dir=str(cache)).time_of(word, nth)


# =============================================================================
# 共通
# =============================================================================

IMG = asset("images/shape_badge.png").replace("\\", "/")
DOTS = asset("images/shape_dots.png").replace("\\", "/")
STAR = asset("images/shape_starburst.png").replace("\\", "/")


def _layer(tmp_path, name, body):
    path = tmp_path / name
    path.write_text("from scriptvedit import *\n" + body, encoding="utf-8")
    return str(path)


def _project(*layers):
    p = Project()
    p.configure(width=320, height=180, fps=30, background_color="black")
    for i, path in enumerate(layers):
        p.layer(path, priority=i)
    return p


def _render(p, tmp_path, name="o.mp4"):
    return p.render(str(tmp_path / name), dry_run=True)


def _by_source(p, src):
    found = [o for o in p.objects if isinstance(o, Object)
             and str(o.source).replace("\\", "/") == src]
    assert found, f"{src} が見つからない"
    return found


def _narrate_line(text, cache, extra=""):
    return (f"say = narrate({text!r}, backend='voicevox', speaker=3, "
            f"cache_dir={str(cache)!r}, subtitle=False{extra})\n")


# =============================================================================
# Cue の値（算術・repr・エラー）
# =============================================================================

def test_cue_arithmetic_and_repr():
    p = Project()
    a = Object(IMG).time(2)
    b = Object(DOTS).tag("intro").time(1)
    # Cue ± 秒は Cue、同じ持ち主・同じ端の Cue − Cue は秒（float）
    assert isinstance(a.start + 1, Cue) and isinstance(1 + a.start, Cue)
    assert (a.at(1.5) - a.start) == 1.5 and isinstance(a.at(1.5) - a.start, float)
    assert (a.end + 0.25) - (a.end - 0.5) == 0.75
    assert cue("x") + 2 - cue("x") == 2.0
    # repr はアドレスを出さず「名前か #作った順」.端±秒
    assert repr(a.start) == "#0.start+0.000000"
    assert repr(a.end - 0.5) == "#0.end-0.500000"
    assert repr(b.at(0.25)) == "intro.start+0.250000"        # 名札の ID
    assert repr(cue("q2.end") + 1) == "q2.end+1.000000"      # アンカー名の Cue は点
    assert repr(a.at(3)) == repr(a.start + 3)                # 何度作っても同じ
    assert "0x" not in repr(a.start) and str(a.start) == repr(a.start)
    # 番号は持ち主ごとに1つ（何度 Cue を作っても増えない）
    assert (a._cue_no, b._cue_no, p._cue_no_next) == (0, 1, 2)


def test_cue_difference_of_other_edges_or_owners_is_valueerror():
    Project()
    a = Object(IMG).time(2)
    b = Object(DOTS).time(1)
    with pytest.raises(ValueError, match="duration"):
        a.end - a.start                                      # 端が違う
    with pytest.raises(ValueError, match="duration"):
        b.start - a.start                                    # 持ち主が違う
    with pytest.raises(ValueError, match="持ち主"):
        cue("x.end") - cue("x.start")
    with pytest.raises(ValueError, match="持ち主"):
        a.start - cue("a.start")


def test_cue_is_not_a_number():
    Project()
    a = Object(IMG).time(2)
    for fn in (float, int):
        with pytest.raises(TypeError, match="Cue − Cue"):
            fn(a.start)
    for cmp in (lambda c: c < 1, lambda c: c >= 1, lambda c: c == 1.0,
                lambda c: c != c, lambda c: 1 < c):
        with pytest.raises(TypeError, match="比べられません"):
            cmp(a.start)
    with pytest.raises(TypeError):
        3 - a.start
    with pytest.raises(TypeError):
        a.start + a.end
    with pytest.raises(TypeError):
        -a.start
    with pytest.raises(TypeError):
        a.start + "1"
    with pytest.raises(ValueError, match="NaN"):
        a.start + float("nan")
    # 同一性のハッシュ（set に入れられる）
    s = {a.start}
    assert len(s) == 1


def test_receivers_validate_types():
    Project()
    o = Object(IMG)
    with pytest.raises(TypeError):
        o @ [1, 2]
    with pytest.raises(TypeError):
        o @ None
    with pytest.raises(ValueError):
        o @ -1
    with pytest.raises(ValueError):
        o @ "  "
    with pytest.raises(TypeError):
        o.until(None)
    with pytest.raises(TypeError):
        o.show_until(True)
    with pytest.raises(ValueError):
        o.until(float("inf"))
    with pytest.raises(TypeError):
        sv.pause.until(object())
    with pytest.raises(TypeError):
        sv.anchor("t", at=[3])
    with pytest.raises(TypeError):
        cue(3)
    with pytest.raises(ValueError):
        cue("")
    p = Project()
    with pytest.raises(TypeError):
        p.marker(True, "x")
    with pytest.raises(ValueError):
        p.marker(-1, "x")
    with pytest.raises(TypeError):
        o.at("1")
    # 図の中の秒は float だけ（Cue の口は作らない）
    a = sv.annotate(IMG)
    with pytest.raises((TypeError, ValueError)):
        a.box((0, 0, 10, 10), at=o.start)
    with pytest.raises((TypeError, ValueError)):
        sv.sfx(asset("audio/bgm_loop.mp3"), at=o.start)


# =============================================================================
# 数値・名前・Cue で書いた同じ時刻が同じ秒に解ける
# =============================================================================

def test_same_time_written_as_number_name_or_cue(tmp_path):
    body = (
        f"a = Object({IMG!r}).tag('a').time(2)\n"          # a: 0〜2、a.end = 2
        "anchor('t3', at=3.0)\n"
        "anchor('t3c', at=a.end + 1.0)\n"
        f"Object({DOTS!r}).show(1) @ 3.0\n"
        f"Object({DOTS!r}).show(1) @ 't3'\n"
        f"Object({DOTS!r}).show(1) @ 't3c'\n"
        f"Object({DOTS!r}).show(1) @ (a.end + 1.0)\n"
        f"Object({DOTS!r}).show(1) @ a.at(3.0)\n"
        f"Object({DOTS!r}).show(1) @ (cue('a.end') + 1.0)\n"
        f"Object({STAR!r}).show_until(3.0) @ 1.0\n"
        f"Object({STAR!r}).show_until(cue('a.end') + 1) @ 1.0\n"
        f"Object({STAR!r}).show_until(a.end + 1.0) @ 1.0\n"
        f"Object({STAR!r}).show_until(cue('t3')) @ 1.0\n"
    )
    p = _project(_layer(tmp_path, "same.py", body))
    p.marker(3.0, "数値")
    p.marker("t3", "名前")
    p.marker(cue("a.end") + 1.0, "Cue")
    _render(p, tmp_path)
    assert p._anchors["t3"] == 3.0 and p._anchors["t3c"] == 3.0
    starts = [o.start_time for o in _by_source(p, DOTS)]
    assert starts == [3.0] * 6, starts
    ends = [o.start_time + o.duration for o in _by_source(p, STAR)]
    assert ends == [3.0] * 4, ends
    assert [t for t, _ in _sorted_markers(p)] == [3.0, 3.0, 3.0]


# 書き方ごとに別の Project で dry_run し、置いた秒とコマンドを比べる（同一出力なら同一鍵）。
# a は 0〜2 秒（a.end = 2 は int）、t3 は 3 秒（anchor(at=3.0)）
_FORM_HEAD = (f"a = Object({IMG!r}).tag('a').time(2)\n"
              "anchor('t3', at=3.0)\n")

_SAME_TIME_FORMS = {
    # @ で a.end（2 秒）に置く: 名前とずらしを書かない Cue は、アンカーの値そのまま（int の 2）
    "at_end": ("x = Object({dots!r}).show(1) @ {w}\n",
               ["'a.end'", "cue('a.end')", "a.end", "(cue('a.end') + 0)"]),
    # @ で 3 秒に置く: 数値とずらしのある Cue は float
    "at_3": ("x = Object({dots!r}).show(1) @ {w}\n",
             ["3", "3.0", "'t3'", "cue('t3')", "(a.end + 1)", "(a.end + 1.0)", "a.at(3)",
              "(cue('a.end') + 1.0)"]),
    # until（カーソルを進める）で 3 秒まで伸ばす
    "until_3": ("x = Object({dots!r})\nx.until({w})\n",
                ["3.0", "3", "cue('a.end') + 1", "a.end + 1.0", "cue('t3')", "'t3'",
                 "cue('a.end') + 1.0"]),
    # until で a.end（2 秒）まで: until はどの書き方も 0.0 を足す（前と同じ float）
    "until_end": ("x = Object({dots!r})\nx.show_until({w}) @ 0.5\n",
                  ["'a.end'", "a.end", "cue('a.end')"]),
    # show_until で 1 秒から 3 秒まで
    "show_until_3": ("x = Object({dots!r}).show_until({w}) @ 1.0\n",
                     ["3.0", "cue('a.end') + 1.0", "a.end + 1.0", "cue('t3')"]),
    # pause.until で 3 秒まで空ける
    "pause_3": ("pause.until({w})\nx = Object({dots!r}).time(1)\n",
                ["3.0", "cue('a.end') + 1", "a.end + 1.0", "cue('t3')", "'t3'"]),
    # anchor(名前, at=) で 3 秒に打って @ '名前' で置く
    "anchor_3": ("anchor('x3', at={w})\nx = Object({dots!r}).show(1) @ 'x3'\n",
                 ["3", "3.0", "'t3'", "cue('t3')", "a.end + 1", "a.at(3.0)"]),
}


@pytest.mark.parametrize("group", sorted(_SAME_TIME_FORMS))
def test_same_time_gives_same_commands(tmp_path, group):
    """同じ時刻を数値・名前・Cue のどれで書いても、同じ秒に解け、dry_run のコマンドも同じ。

    @ と anchor(at=) は、数値とずらしのある Cue を float、名前とずらしを書かない Cue を
    アンカーの値そのまま（int のこともある）で置く（timeline._placement_value）。until は
    どの書き方も「時刻 + 0.0」（float）。型が食い違うと、同じ絵なのにコマンドの
    文字列（d=3 と d=3.0 など）と render_key が変わる。
    """
    line, forms = _SAME_TIME_FORMS[group]
    got = []
    for i, w in enumerate(forms):
        d = tmp_path / f"{group}{i}"
        d.mkdir()
        p = _project(_layer(d, "form.py", _FORM_HEAD + line.format(dots=DOTS, w=w)))
        out = _render(p, tmp_path)
        x = _by_source(p, DOTS)[0]
        got.append((w, x.start_time, x.duration, out))
    first = got[0]
    for w, start, dur, out in got[1:]:
        assert (start, dur) == (first[1], first[2]), (w, start, dur, first[:3])
        assert type(start) is type(first[1]) and type(dur) is type(first[2]), (w, start, dur)
        assert out == first[3], f"{w} と {first[0]} でコマンドが違う"


def test_pause_until_accepts_cue(tmp_path):
    body = (
        f"a = Object({IMG!r}).time(2)\n"
        "pause.until(a.end + 0.5)\n"                        # カーソルは 2 → 2.5
        f"b = Object({DOTS!r}).time(1)\n"
    )
    p = _project(_layer(tmp_path, "pause.py", body))
    _render(p, tmp_path)
    assert _by_source(p, DOTS)[0].start_time == 2.5


def test_scene_cues_and_registry(tmp_path):
    body = (
        "with scene('s1', 2) as s1:\n"
        f"    Object({IMG!r}).time(1)\n"
        "with scene('s2', 3) as s2:\n"
        f"    Object({IMG!r}).time(1)\n"
        f"Object({DOTS!r}).show(0.5) @ s2.start\n"
        f"Object({DOTS!r}).show(0.5) @ s2.at(1.5)\n"
        f"Object({DOTS!r}).show(0.5) @ (s1.end + 0.25)\n"
        "anchor('gap', at=s2.end - 0.5)\n"
    )
    p = _project(_layer(tmp_path, "scene.py", body))
    _render(p, tmp_path)
    assert [o.start_time for o in _by_source(p, DOTS)] == [2, 3.5, 2.25]
    assert p._anchors["gap"] == 4.5
    assert [s.name for s in p._scenes] == ["s1", "s2"]
    assert repr(p._scenes[0].start) == "s1.start+0.000000"
    assert repr(p._scenes[0].end) == "s1.end+0.000000"
    with pytest.raises(ValueError, match="duration"):
        p._scenes[0].end - p._scenes[0].start
    assert p._scenes[1].at(2) - p._scenes[1].start == 2.0


def test_scene_exit_restores_scope_on_error(tmp_path):
    """Scene.__exit__ は例外でも文脈を外す（レイヤーの中で例外を受けた後・main.py の with）。

    レイヤーの外で見るだけだと、_exec_layer_body が終わりに文脈を戻すので、__exit__ が
    外さなくても空に見える。レイヤーの中で、例外を受けた直後の文脈の深さを確かめる。
    """
    from scriptvedit import context
    body = (
        "from scriptvedit import context as _ctx\n"
        "try:\n"
        "    with scene('boom', 2):\n"
        "        raise KeyError('落とす')\n"
        "except KeyError:\n"
        "    pass\n"
        "anchor(f'scope_after_{len(_ctx._scope)}')\n"   # 例外を受けた後の文脈の深さ
        f"Object({IMG!r}).time(1)\n"
    )
    p = _project(_layer(tmp_path, "boom.py", body))
    _render(p, tmp_path)
    assert "scope_after_0" in p._anchors, sorted(p._anchors)
    # レイヤーの外（main.py の with p.scene(...)）でも同じ
    before = list(context._scope)
    p2 = Project()
    with pytest.raises(KeyError):
        with p2.scene("outside", 2):
            assert context._scope[-1] is p2._scenes[-1]
            raise KeyError("落とす")
    assert context._scope == before


# =============================================================================
# 解くときのエラー
# =============================================================================

def test_undefined_cue_name_is_runtimeerror_with_candidates(tmp_path):
    body = (
        f"Object({IMG!r}).tag('intro').time(1)\n"
        f"Object({DOTS!r}).show(1) @ (cue('intro.edn') + 0.5)\n"
    )
    p = _project(_layer(tmp_path, "undef.py", body))
    with pytest.raises(RuntimeError) as ei:
        _render(p, tmp_path)
    msg = str(ei.value)
    assert "intro.edn" in msg and "もしかして: intro.end" in msg


def test_time_before_zero_is_runtimeerror(tmp_path):
    body = (
        f"a = Object({IMG!r}).time(1)\n"
        f"Object({DOTS!r}).show(1) @ (a.start - 0.5)\n"
    )
    p = _project(_layer(tmp_path, "neg.py", body))
    with pytest.raises(RuntimeError, match="0 秒より前"):
        _render(p, tmp_path)


def test_start_cycle_through_cue_is_runtimeerror(tmp_path):
    body = (
        f"a = Object({IMG!r}).show(1)\n"
        f"b = Object({DOTS!r}).show(1)\n"
        "a @ b.end\n"
        "b @ a.end\n"
    )
    p = _project(_layer(tmp_path, "cycle.py", body))
    with pytest.raises(RuntimeError, match="循環"):
        _render(p, tmp_path)


def test_anchor_at_cycle_is_runtimeerror(tmp_path):
    body = (
        "anchor('x', at=cue('y') + 1)\n"
        "anchor('y', at=cue('x') + 1)\n"
        f"Object({IMG!r}).show(1) @ 'x'\n"
    )
    p = _project(_layer(tmp_path, "acycle.py", body))
    with pytest.raises(RuntimeError, match="循環"):
        _render(p, tmp_path)


@pytest.mark.parametrize("body", [
    # 値が動かない形（前は a も x も 0 秒のまま黙って通っていた）
    "a = Object({img!r}).time(1)\na @ cue('x')\nanchor('x', at=a.start)\n",
    # 名札の名前を通る形（Cue を使わない書き方も同じ検査）
    "a = Object({img!r}).tag('a').time(1)\nb = Object({dots!r}).tag('b').time(1)\n"
    "a @ 'b.start'\nb @ 'a.start'\n",
    "a = Object({img!r}).tag('a').time(1)\na @ 'a.start'\n",
    # anchor(名前, at=) と @ '名前' と Object の Cue が混ざった形
    "a = Object({img!r}).time(1)\nb = Object({dots!r}).time(1)\n"
    "anchor('x', at=b.end)\na @ 'x'\nb @ (a.start + 0.5)\n",
], ids=["anchor_at_cue", "names", "self", "mixed"])
def test_start_cycle_through_anchor_names_is_runtimeerror(tmp_path, body):
    """名前（@ '名前'・cue('名前')・anchor(名前, at=)・名札）を通る開始時刻の循環も止める。

    固定点反復は、値が動かない循環を初期値（0 秒）のまま「収束した」と受け取ってしまうので、
    解く前の検査（_detect_start_after_cycles）が名前の先の定義までたどる。
    """
    p = _project(_layer(tmp_path, "ncycle.py", body.format(img=IMG, dots=DOTS)))
    with pytest.raises(RuntimeError, match="循環"):
        _render(p, tmp_path)


def test_names_without_cycle_still_resolve(tmp_path):
    """名前の先をたどっても、循環でなければ止めない（定義の向きが一方なら解ける）"""
    body = (f"a = Object({IMG!r}).tag('a').time(1)\n"
            "anchor('x', at=a.end + 0.5)\n"
            f"b = Object({DOTS!r}).show(1) @ 'x'\n"
            f"c = Object({STAR!r}).show(1) @ (cue('x') + 0.25)\n"
            "anchor('y', at=c.end)\n"
            f"Object({DOTS!r}).show(1) @ 'y'\n")
    p = _project(_layer(tmp_path, "nocycle.py", body))
    _render(p, tmp_path)
    assert [o.start_time for o in _by_source(p, DOTS)] == [1.5, 2.75]
    assert _by_source(p, STAR)[0].start_time == 1.75


@needs_ffprobe
def test_consumed_audio_put_back_keeps_its_own_place(tmp_path):
    """audio_sequence に消費した音声を time()・@ でタイムラインへ戻すと、戻した位置に置く。

    連結の中の位置は Cue だけがたどる控え（_sequence_slot）で、配置（_resolve_anchors）は
    読まない（Cue を使わない書き方の秒は前と同じ）。戻した音声の Cue も戻した位置で解く。
    """
    bgm = asset("audio/bgm_loop.mp3").replace("\\", "/")
    body = (f"a = Object({bgm!r})\nb = Object({bgm!r})\n"
            "seq = audio_sequence(a, b, crossfade=0.5)\n"
            "seq @ 1.0\n"
            f"Object({IMG!r}).show(0.5) @ b.start\n"        # b は消費されたまま: 連結の中の位置
            "a.time(1.0) @ 7.0\n"                            # a は戻す
            f"Object({DOTS!r}).show(0.5) @ a.start\n")
    p = _project(_layer(tmp_path, "back.py", body))
    _render(p, tmp_path)
    Project()
    length = _probe_audio_length(asset("audio/bgm_loop.mp3"))
    back = [o for o in p.objects if isinstance(o, Object) and o.duration == 1.0]
    assert [o.start_time for o in back] == [7.0]
    assert back[0]._sequence_slot is None
    assert _by_source(p, DOTS)[0].start_time == 7.0
    assert _by_source(p, IMG)[0].start_time == pytest.approx(1.0 + length - 0.5, abs=1e-9)


@pytest.mark.parametrize("form", ["cue('a.start') - 0.5", "a.start - 0.5", "cue('a.start') + (-0.5)"])
def test_pause_until_before_zero_is_no_gap(tmp_path, form):
    """pause.until の目標がカーソルより前なら間を空けない（0 秒より前でも同じで止めない。前からの決まり）"""
    body = (f"a = Object({IMG!r}).tag('a').time(2)\n"
            f"pause.until({form})\n"
            f"Object({DOTS!r}).time(1)\n")
    p = _project(_layer(tmp_path, "pz.py", body))
    _render(p, tmp_path)
    assert _by_source(p, DOTS)[0].start_time == 2
    assert [o.duration for o in p.objects if isinstance(o, sv.Pause)] == [0]


def test_object_until_before_zero_is_runtimeerror(tmp_path):
    """Object の until の目標が 0 秒より前なら止める（0 尺の検査より先に、原因の分かる文言で）"""
    body = (f"a = Object({IMG!r}).tag('a').time(2)\n"
            f"Object({DOTS!r}).show_until(cue('a.start') - 0.5) @ 0\n")
    p = _project(_layer(tmp_path, "oz.py", body))
    with pytest.raises(RuntimeError, match="0 秒より前"):
        _render(p, tmp_path)


def test_marker_with_object_cue_from_layer(tmp_path, monkeypatch):
    """レイヤーの中で打った marker（Object の Cue）は、レイヤーの実行ごとに打ち直す。

    Plan pass の分（持ち主は Plan pass の Object）が Render pass に残ると解けない。
    2回目のレンダでも重ならず、main.py で打った分はそのまま。キャッシュ再生したレイヤー
    （Render pass で実行し直さない）は、Plan pass の秒で控えた分を使う。
    """
    body = ("from scriptvedit.context import current_project\n"
            f"a = Object({IMG!r}).time(2)\n"
            "current_project().marker(a.start + 0.5, '半')\n"
            "current_project().marker(a.end, '終わり')\n")
    layer = _layer(tmp_path, "mk.py", body)
    p = _project(layer)
    p.marker(1.0, "main")
    for _ in range(2):
        _render(p, tmp_path)
        assert _sorted_markers(p) == [(0.5, "半"), (1.0, "main"), (2.0, "終わり")]
        assert len(p._markers) == 3
    # キャッシュ再生: Render pass でレイヤーを実行せず、空のレイヤーとして戻す
    monkeypatch.setattr(Project, "_should_use_cache", lambda self, spec: True)

    def _replay(self, spec):
        start = len(self.objects)
        self._layers.append((start, start, spec["priority"]))

    monkeypatch.setattr(Project, "_load_cached_layer", _replay)
    p2 = _project(layer)
    _render(p2, tmp_path)
    assert _sorted_markers(p2) == [(0.5, "半"), (2.0, "終わり")]
    assert all(isinstance(t, float) for t, _ in p2._markers)


def test_marker_on_web_object_cue_survives_partial_render(tmp_path):
    """部分レンダで窓の外の web Object を外しても、その Object の Cue で打った marker は解ける。

    部分レンダは、タイムラインを解いた後で窓の外の web Object を objects から外す
    （_prune_window_invisible_web_objects）。marker の Object の Cue は、外す前（Render pass の
    タイムライン解決の直後）に秒にしておくので、チャプターを作る所（dry_run の main）と、
    その後の export_chapters が通る。続けて全編をレンダしても marker は重ならない。
    """
    html = tmp_path / "page.html"
    html.write_bytes(b"<script>function renderFrame(s){}</script>")
    body = ("from scriptvedit.context import current_project\n"
            f"page = Object({html.as_posix()!r}, duration=2.0, size=(320, 180))\n"
            f"img = Object({IMG!r}).time(2)\n"
            "current_project().marker(page.start + 0.5, '頁')\n"
            "current_project().marker(img.end, '終わり')\n")
    p = _project(_layer(tmp_path, "webmk.py", body))
    res = p.render(str(tmp_path / "o.mp4"), dry_run=True, start=2.5, end=4.0)
    # web Object（0〜2 秒）は窓（2.5〜4 秒）の外なので外れ、チャプターは作れている
    assert [str(o.source).replace("\\", "/") for o in p.objects
            if isinstance(o, Object)] == [IMG]
    assert "ffmetadata" in res["main"]
    assert _sorted_markers(p) == [(0.5, "頁"), (4.0, "終わり")]
    out = tmp_path / "chapters.txt"
    p.export_chapters(str(out))
    assert out.read_text(encoding="utf-8").splitlines() == [
        "0:00 イントロ", "0:00 頁", "0:04 終わり"]
    # 続けて全編: Plan pass が打ち直す（web Object も戻る）ので重ならない
    _render(p, tmp_path)
    assert len([o for o in p.objects if isinstance(o, Object)]) == 2
    assert _sorted_markers(p) == [(0.5, "頁"), (4.0, "終わり")]
    assert len(p._markers) == 2


def test_owner_off_timeline_is_runtimeerror(tmp_path):
    body = (
        f"src = Object({IMG!r})\n"
        "src.compute()                  # タイムラインから外れる（time() などで戻していない）\n"
        f"Object({DOTS!r}).show(1) @ (src.start + 1)\n"
    )
    p = _project(_layer(tmp_path, "off.py", body))
    with pytest.raises(RuntimeError, match="タイムラインに置かれていません"):
        _render(p, tmp_path)


def test_end_of_owner_without_duration_is_runtimeerror(tmp_path):
    body = (
        f"a = Object({IMG!r})               # 尺を決めていない\n"
        f"Object({DOTS!r}).show(1) @ a.end\n"
    )
    p = _project(_layer(tmp_path, "nodur.py", body))
    with pytest.raises(RuntimeError, match="尺が確定していません"):
        _render(p, tmp_path)


def test_undefined_until_name_reports_reference(tmp_path):
    body = f"Object({IMG!r}).show_until(cue('nowhere') + 0.5)\n"
    # アンカー名の until は Plan pass の検査（参照元つき）で止まる
    p = _project(_layer(tmp_path, "nountil.py", body))
    with pytest.raises(RuntimeError, match="nowhere"):
        _render(p, tmp_path)


# =============================================================================
# Plan / Render の構造検査と repr
# =============================================================================

def test_cue_until_passes_plan_render_structure_check(tmp_path):
    body = (
        f"a = Object({IMG!r}).time(2)\n"
        f"b = Object({DOTS!r})\n"
        "b.until(a.end + 0.5)\n"
        f"c = Object({STAR!r}).show(1) @ a.at(0.5)\n"
        "c.until(b.at(1.25))\n"
    )
    layer = _layer(tmp_path, "struct.py", body)
    p = _project(layer)
    first = _render(p, tmp_path)
    sig = p._layer_structure_signature()[layer]
    assert "#0.end+0.500000" in [item[4] for item in sig]
    assert "#1.start+1.250000" in [item[4] for item in sig]
    assert not any("0x" in str(item) for item in sig)
    # 2回目のレンダも同じ（repr が毎回同じ・コマンドも同じ）
    p2 = _project(layer)
    assert _render(p2, tmp_path) == first
    assert p2._layer_structure_signature()[layer] == sig


def test_layer_cache_records_cue_anchor_names(tmp_path):
    la = _layer(tmp_path, "src.py", f"Object({IMG!r}).tag('a').time(2)\n"
                                     "anchor('mid', at=1.0)\n")
    lb = _layer(tmp_path, "dst.py", f"Object({DOTS!r}).show(1) @ (cue('a.end') - 0.5)\n"
                                     f"Object({STAR!r}).show_until(cue('mid') + 1)\n")
    p = Project()
    p.configure(width=320, height=180, fps=30)
    p.layer(la)
    p.layer(lb, priority=1, cache="make")
    _render(p, tmp_path)
    assert p._layer_external_anchors[lb] == {"a.end": 2, "mid": 1.0}


# =============================================================================
# 語（say.at）
# =============================================================================

def _word_layers(tmp_path, cache, text, tag):
    la = _layer(tmp_path, f"say_{tag}.py", (
        "pause.time(0.5)\n"
        + _narrate_line(text, cache) +
        f"Object({IMG!r}).show(0.4) @ say.at('え')\n"
        "anchor('答え', at=say.at('え'))\n"
        f"Object({DOTS!r}).show_until(say.at('え') + 0.3) @ say.start\n"
        "pause.time(0.2)\n"
    ))
    lb = _layer(tmp_path, f"other_{tag}.py", f"Object({STAR!r}).show(0.4) @ (cue('答え') - 0.2)\n")
    return la, lb


@needs_ffprobe
def test_word_cue_moves_with_the_text(tmp_path, engine):
    cache = tmp_path / "tts"
    got = {}
    for tag, text in (("1", "あいう、えお。"), ("2", "あいうかき、えお。")):
        p = _project(*_word_layers(tmp_path, cache, text, tag))
        _render(p, tmp_path, f"o{tag}.mp4")
        word = _word_time(text, "え", cache)
        mark = _by_source(p, IMG)[0].start_time
        glow = _by_source(p, DOTS)[0]
        far = _by_source(p, STAR)[0].start_time
        got[tag] = (word, mark, glow.start_time + glow.duration, far, p._anchors["答え"])
        # 語りは 0.5 秒から。印は語の秒、他レイヤーは名前で 0.2 秒前
        assert mark == pytest.approx(0.5 + word, abs=1e-9)
        assert glow.start_time == 0.5
        assert glow.start_time + glow.duration == pytest.approx(0.5 + word + 0.3, abs=1e-9)
        assert far == pytest.approx(mark - 0.2, abs=1e-9)
        assert p._anchors["答え"] == pytest.approx(mark, abs=1e-9)
    # 文を変えると、どれも同じ秒（2モーラ = 20 フレーム）だけ動く
    delta = got["2"][0] - got["1"][0]
    assert delta == pytest.approx(2 * _MORA / _F, abs=1e-9)
    for i in range(1, 5):
        assert got["2"][i] - got["1"][i] == pytest.approx(delta, abs=1e-9)


@needs_ffprobe
def test_figure_mark_follows_word_via_cue_difference(tmp_path, engine):
    cache = tmp_path / "tts"
    ats = []
    for text in ("あいう、えお。", "あいうかき、えお。"):
        Project()
        say = sv.narrate(text, backend="voicevox", speaker=3, cache_dir=str(cache),
                         subtitle=False)
        t0 = say.start - 1.0
        a = sv.annotate(IMG)
        a.box((2, 2, 20, 20), at=say.at("え") - t0)       # Cue − Cue = 秒
        ats.append(a._marks[0]["t"])
        assert ats[-1] == pytest.approx(_word_time(text, "え", cache) + 1.0, abs=1e-12)
    assert ats[1] - ats[0] == pytest.approx(2 * _MORA / _F, abs=1e-9)


@needs_ffprobe
def test_word_cue_nth_and_seconds(tmp_path, engine):
    cache = tmp_path / "tts"
    Project()
    say = sv.narrate("あえ、あえ。", backend="voicevox", speaker=3, cache_dir=str(cache),
                     subtitle=False)
    first = say.at("え") - say.start
    second = say.at("え", nth=1) - say.start
    assert first == pytest.approx((_PRE + _MORA) / _F)
    assert second == pytest.approx((_PRE + 3 * _MORA + _PAUSE) / _F)
    assert say.at(0.25) - say.start == 0.25 and say.end - say.audio.end == 0.0
    with pytest.raises(ValueError, match="nth"):
        say.at(1.0, nth=1)
    with pytest.raises(ValueError, match="ありません"):
        say.at("か")


@needs_ffprobe
def test_word_cue_requires_explicit_voicevox(tmp_path, engine, monkeypatch):
    monkeypatch.delenv("SCRIPTVEDIT_TTS_BACKEND", raising=False)
    Project()
    say = sv.narrate("あいう。", speaker=3, cache_dir=str(tmp_path / "tts"), subtitle=False)
    with pytest.raises(ValueError, match="backend"):
        say.at("い")
    assert say.at(0.5) - say.start == 0.5                  # 秒は backend に依らない


@needs_ffprobe
def test_word_cue_rejects_time_shift_ops(tmp_path, engine):
    cache = tmp_path / "tts"
    for op in ("say.audio <= atempo(1.25)", "say.audio[0.1:]", "say.audio <= loop()"):
        layer = _layer(tmp_path, "shift.py", (
            _narrate_line("あいう、えお。", cache) + op + "\n"
            f"Object({IMG!r}).show(0.4) @ say.at('え')\n"))
        p = _project(layer)
        with pytest.raises(ValueError, match="時間を変える op"):
            _render(p, tmp_path)
    # 語でない Cue（say.start・say.at(秒)）は op があっても解ける
    layer = _layer(tmp_path, "shift_ok.py", (
        _narrate_line("あいう、えお。", cache) + "say.audio <= atempo(1.25)\n"
        f"Object({IMG!r}).show(0.4) @ say.at(0.5)\n"))
    p = _project(layer)
    _render(p, tmp_path)
    assert _by_source(p, IMG)[0].start_time == 0.5


@needs_ffprobe
def test_word_cue_dry_run_with_engine_down_uses_marks(tmp_path, engine, monkeypatch):
    cache = tmp_path / "tts"
    la, lb = _word_layers(tmp_path, cache, "あいう、えお。", "x")
    first = _render(_project(la, lb), tmp_path)             # エンジンが動いている間に合成
    # 別のプロセスで、エンジンが止まっている
    _new_process(monkeypatch)
    engine.up = False
    with pytest.warns(UserWarning, match="VOICEVOX に接続できません"):
        again = _render(_project(la, lb), tmp_path)
    assert again == first                                   # 控え（marks.json）から同じ秒
    # 控えが無ければ tts() と同じ ConnectionError（仮の表記で通さない）
    for path in cache.glob("*.marks.json"):
        path.unlink()
    _new_process(monkeypatch)
    with pytest.raises(ConnectionError, match="audio_query"):
        _render(_project(la, lb), tmp_path)


@needs_ffprobe
def test_word_cue_in_audio_sequence(tmp_path, engine):
    cache = tmp_path / "tts"
    t1, t2 = "あい、う。", "かき、くけこ。"
    layer = _layer(tmp_path, "seq.py", (
        f"s1 = narrate({t1!r}, backend='voicevox', speaker=3, cache_dir={str(cache)!r}, subtitle=False)\n"
        f"s2 = narrate({t2!r}, backend='voicevox', speaker=3, cache_dir={str(cache)!r}, subtitle=False)\n"
        "pause.time(0.7)\n"
        "seq = audio_sequence(s1, s2, crossfade=0.1)\n"
        "seq @ 1.0\n"
        f"Object({IMG!r}).show(0.3) @ s2.at('け')\n"
        f"Object({DOTS!r}).show(0.3) @ s1.at('う')\n"
        f"Object({STAR!r}).show(0.3) @ s2.end\n"))
    p = _project(layer)
    _render(p, tmp_path)
    Project()   # 尺の probe 用（audio_sequence と同じ関数で、連結の中の位置を出す）
    w1, w2 = svtts.tts(t1, backend="voicevox", speaker=3, cache_dir=str(cache)), \
        svtts.tts(t2, backend="voicevox", speaker=3, cache_dir=str(cache))
    len1 = _probe_audio_length(w1)
    off2 = len1 - 0.1
    assert _by_source(p, IMG)[0].start_time == pytest.approx(
        1.0 + off2 + _word_time(t2, "け", cache), abs=1e-9)
    assert _by_source(p, DOTS)[0].start_time == pytest.approx(
        1.0 + _word_time(t1, "う", cache), abs=1e-9)
    assert _by_source(p, STAR)[0].start_time == pytest.approx(
        1.0 + off2 + svtts.tts_duration(w2), abs=1e-9)


@needs_ffprobe
def test_audit_reports_approximate_words(tmp_path, engine):
    cache = tmp_path / "tts"
    layer = _layer(tmp_path, "approx.py", (
        _narrate_line("あい、金銀はう。", cache) +
        f"Object({IMG!r}).show(0.3) @ say.at('銀')\n"       # 漢字の2字目: 近似
        f"Object({DOTS!r}).show(0.3) @ say.at('い')\n"       # 仮名: 確実
        "x = say.at('銀')\n"))                               # 同じ語は1件にまとめる
    p = _project(layer)
    findings = p.audit(quiet=True)
    hits = [f for f in findings if f["code"] == "cue-approx"]
    assert len(hits) == 1, hits
    assert hits[0]["severity"] == "info" and "'銀'" in hits[0]["message"]
    assert "readings" in hits[0]["message"]
    prec = svtts.tts_marks("あい、金銀はう。", backend="voicevox", speaker=3,
                           cache_dir=str(cache)).precision_of("銀")
    assert prec == "approx"


def test_cue_resolves_only_through_abs_seconds():
    """_abs_seconds: 数値はそのまま・名前は anchors・Cue は持ち主の端 + offset"""
    p = Project()
    p._anchors = {"x": 2, "y": 1.5}
    a = Object(IMG).time(2)
    a.start_time = 4.0
    assert _abs_seconds(p, 3) == 3 and _abs_seconds(p, "x") == 2
    assert _abs_seconds(p, cue("y") + 0.25) == 1.75
    p.objects = [a]
    assert _abs_seconds(p, a.end - 0.5) == 5.5
    assert _abs_seconds(p, cue("z"), partial=True) is None
    with pytest.raises(RuntimeError, match="定義されていません"):
        _abs_seconds(p, "z")
    with pytest.raises(TypeError):
        _abs_seconds(p, [1])
    # 引き算の誤差だけ負になったものは 0 秒にそろえる
    assert _abs_seconds(p, cue("y") - 1.5000000000000002) == 0.0
    assert re.fullmatch(r"#\d+\.end-0\.500000", repr(a.end - 0.5))


# =============================================================================
# カメラの動きの Cue（scene M2。sc.zoom の戻り値の .start / .end）
# =============================================================================

def _main_filter(out):
    main = out["main"]
    return main[main.index("-filter_complex") + 1]


def _input_index(out, src):
    main = out["main"]
    ins = [main[i + 1].replace("\\", "/") for i, a in enumerate(main) if a == "-i"]
    return ins.index(src)


def _camera_moves(out):
    """main の perspective の式から、動きの (k0, k1)（場面の頭からのコマ）を順に取る"""
    fc = _main_filter(out)
    x0 = re.search(r"perspective=x0='([^']*)'", fc).group(1)
    found = re.findall(r"clip\(\((?:in|\(in[+-]\d+\))-(\d+)\)/(\d+),0,1\)", x0)
    return sorted({(int(k0), int(k0) + int(dk)) for k0, dk in found})


def _enable_from(out, src):
    """src の overlay の enable の開始（秒）"""
    i = _input_index(out, src)
    m = re.search(rf"\[obj{i}\]overlay=[^\[]*?enable='between\(t\\,([0-9.]+)\\,", _main_filter(out))
    return float(m.group(1))


def _camera_word_layer(tmp_path, cache, text, tag, extra=""):
    return _layer(tmp_path, f"cam_{tag}.py", (
        "with scene('s', 4, size=(640, 360)) as sc:\n"
        f"    band = Object({IMG!r}).show(4) @ 0\n"
        "    pause.time(1.0)\n"
        "    " + _narrate_line(text, cache) +
        "    mv = sc.zoom((0, 0, 320, 180), land=say.at('え') - 0.7, dur=0.6)\n"
        f"    lab = Object({DOTS!r}).show(1) @ mv.end\n" + extra))


@needs_ffprobe
def test_camera_move_cue_follows_word(tmp_path, engine):
    """語りの文を変えると、着地のコマと @ mv.end の物が同じ秒だけ動く（dry_run のコマンドで）"""
    cache = tmp_path / "tts"
    fps = 30
    got = {}
    for tag, text in (("1", "あいう、えお。"), ("2", "あいうかき、えお。")):
        p = _project(_camera_word_layer(tmp_path, cache, text, tag))
        out = _render(p, tmp_path, f"o{tag}.mp4")
        (k0, k1), = _camera_moves(out)
        lab = _by_source(p, DOTS)[0]
        land = 1.0 + _word_time(text, "え", cache) - 0.7
        assert lab.start_time == pytest.approx(land, abs=1e-9)
        # 着地のコマ（場面は 0 秒から）は @ mv.end の物の最初のコマと同じ
        first = round((_enable_from(out, DOTS) + 1e-6) * fps)
        assert k1 == first
        assert k1 - k0 == round(0.6 * fps)
        got[tag] = (lab.start_time, k0, k1, first)
    shift = 2 * _MORA / _F
    assert got["2"][0] - got["1"][0] == pytest.approx(shift, abs=1e-9)
    for i in (1, 2, 3):
        assert got["2"][i] - got["1"][i] == got["2"][3] - got["1"][3]
    assert got["2"][3] > got["1"][3]


def _same_time_layer(tmp_path, tag, place, zoom="at=1, dur=2"):
    return _layer(tmp_path, f"same_{tag}.py", (
        "pause.time(0.5)\n"
        "anchor('k', at=3.5)\n"
        "with scene('s', 4, size=(640, 360)) as sc:\n"
        f"    band = Object({IMG!r}).show(4)\n"
        f"    mv = sc.zoom((0, 0, 320, 180), {zoom})\n"
        f"Object({DOTS!r}).show(0.5) {place}\n"
        f"Object({STAR!r}).show(0.5).until({place.split(' ', 1)[1] if place.startswith('@') else '4'}) @ 0\n"))


def test_camera_move_cue_same_time_same_commands(tmp_path):
    """同じ時刻を数値・アンカー名・Cue（mv.end）で書くと同じコマンドの文字列（@ と until と zoom の land）"""
    outs = {}
    forms = {"num": "@ 3.5", "name": "@ 'k'", "cue": "@ mv.end", "cue2": "@ (cue('s.start') + 3)"}
    for tag, place in forms.items():
        p = _project(_same_time_layer(tmp_path, tag, place))
        outs[tag] = _render(p, tmp_path)
        assert _by_source(p, DOTS)[0].start_time == 3.5
    assert outs["num"] == outs["name"] == outs["cue"] == outs["cue2"]
    # 着地を数値・名前・Cue で書いても同じ（場面の頭 0.5 秒 + 3 秒 = アンカー k）
    zouts = []
    for tag, zoom in (("zn", "at=1, land=3"), ("za", "at=1, land='k'"),
                      ("zc", "at=1, land=cue('k')"), ("zs", "at=sc.at(1), land=sc.start + 3")):
        p = _project(_same_time_layer(tmp_path, tag, "@ mv.end", zoom))
        zouts.append(_render(p, tmp_path))
    assert all(o == zouts[0] for o in zouts[1:])
    assert zouts[0] == outs["num"]
    # until(mv.end) と anchor(名前, at=mv.end) も数値と同じ秒
    p = _project(_layer(tmp_path, "until.py", (
        "with scene('s', 4, size=(640, 360)) as sc:\n"
        f"    band = Object({IMG!r}).show(4)\n"
        "    mv = sc.zoom((0, 0, 320, 180), at=1, dur=2)\n"
        "    anchor('landed', at=mv.end)\n"
        f"Object({DOTS!r}).until(mv.end) @ mv.start\n")))
    _render(p, tmp_path)
    d = _by_source(p, DOTS)[0]
    assert (d.start_time, d.start_time + d.duration, p._anchors["landed"]) == (1.0, 3.0, 3.0)


def test_camera_move_cue_repr_and_chain():
    """mv の Cue の repr は毎回同じ（アドレスを出さない）。at・land を省いた動きは直前の終わりから"""
    reprs = []
    for _ in range(2):
        Project()
        with sv.scene("s", 6, size=(640, 360)) as sc:
            a = Object(IMG).show(6)
            mv = sc.zoom(None, at=1, dur=2)
            mv2 = sc.zoom((0, 0, 320, 180), dur=1.5)
            mv3 = sc.zoom(None, land=a.end - 0.5, dur=1)
        reprs.append([repr(c) for c in (mv.start, mv.end, mv2.start, mv2.end, mv3.start, mv3.end)])
    assert reprs[0] == reprs[1]
    assert reprs[0] == ["s.start+1.000000", "s.start+3.000000", "s.start+3.000000",
                        "s.start+4.500000", "#0.end-1.500000", "#0.end-0.500000"]
    assert all("0x" not in r for r in reprs[0])
    # 同じ持ち主・同じ端どうしの差は秒（動きの長さ）
    assert mv.end - mv.start == 2.0 and mv3.end - mv3.start == 1.0
    assert repr(mv.end) == repr(mv.end)


def test_camera_move_cue_plan_render_and_cold_warm(tmp_path):
    """mv.end を使うレイヤーが Plan / Render の構造検査を通り、dry_run が2回で同じ"""
    layer = _layer(tmp_path, "pr.py", (
        "with scene('s', 4, size=(640, 360)) as sc:\n"
        f"    band = Object({IMG!r}).show(4)\n"
        "    mv = sc.zoom((0, 0, 320, 180), at=0.5, dur=1)\n"
        "    mv2 = sc.zoom(band, land=mv.end + 1.5, dur=0.5)\n"
        f"    Object({DOTS!r}).show(1) @ mv2.end\n"
        f"    Object({STAR!r}).until(mv2.start) @ mv.end\n"))
    first = _render(_project(layer), tmp_path)
    again = _render(_project(layer), tmp_path)
    assert first == again
    assert _camera_moves(first) == [(15, 45), (75, 90)]
