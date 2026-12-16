# -*- coding: utf-8 -*-
"""p.audit() の読みやすさの点検（audit M1・M2）のテスト

- 指摘の形（start・end・ref・part・data）と表示（format_finding）
- code の表 _CODES の網羅と configure(audit=) の効き方（levels・min_show・None・足し込み）
- text-too-brief の境目（1.0 秒ちょうど・6 字・英数字 0.5 字・skim・spoken・推定・行を足す字）
- 字の項目の出どころ（text・subtitles の .srt / .vtt・karaoke・text_image・part）
- 既存の指摘（code と重さ）が変わらないこと、part・audit の設定が出力と鍵に効かないこと
- M2: unread-too-fast（単独・同時・境目・重さ・設定）、part の size の text-too-small、
  fk.build(parts=) と annotate の札からも流れること、compute を含む Project の cold / warm の一致
- M3: 恒等の矩形（画面と同じ寸法の stills の part）の text-outside-safe・text-crowded（境目・
  1px 以内の info・0.3 秒・重なり・spoken・block・size）、矩形が不明な Object（move・scale・
  寸法の違う stills・カメラの world のメンバー）、layer-cache-uninspected、text_gap の設定、
  cold・warm・実レンダ後の一致
- M4: 矩形を時刻表から読む（恒等の場合は M3 と同じ指摘・定数の move / scale / resize・寸法の違う絵・
  text_image でも出て、動く・回る Object とカメラのメンバーでは出ない）、label-during-move（式の move の
  中ほど・0.1 秒の境目・動きの後・skim・読み上げる字・字幕・カメラの zoom の途中・画面に固定の物）、
  カメラのメンバーの字の大きさに一番引いた倍率、出力と鍵が変わらないこと
"""
import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from scriptvedit import Object, Project, asset, karaoke, subtitles, text  # noqa: E402
from scriptvedit import audit as A  # noqa: E402
from scriptvedit.manifest_data import _MANIFEST_NOTES  # noqa: E402


def _project(tmp_path, body, *, width=1280, height=720, audit=None, name="layer.py"):
    """レイヤー1枚の Project（body はレイヤーの本文）。タイムラインは p.audit() が解く"""
    layer = tmp_path / name
    layer.write_text("from scriptvedit import *\n" + body, encoding="utf-8")
    p = Project()
    p.configure(width=width, height=height, fps=30)
    if audit is not None:
        p.configure(audit=audit)
    p.layer(str(layer))
    return p


def _brief(findings):
    return [f for f in findings if f["code"] == "text-too-brief"]


def _srt(tmp_path, body, name="sub.srt"):
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return path.as_posix()


# 読める字（縁取りあり・大きい）。ほかの規則を出さない
_T = "size=60, border=3"


# --- text-too-brief の境目 ----------------------------------------------------

def test_brief_boundary_one_second_exactly_is_not_reported(tmp_path):
    p = _project(tmp_path,
                 f"text('ちょうど一秒の字', {_T}).time(1.0)\n"
                 f"text('一秒に足りない字', {_T}).time(0.9)\n")
    found = _brief(p.audit(quiet=True))
    assert len(found) == 1
    f = found[0]
    assert "一秒に足りない字" in f["message"] and f["severity"] == "info"
    assert f["start"] == pytest.approx(1.0) and f["end"] == pytest.approx(1.9)
    assert f["data"] == {"chars": 8.0, "seconds": pytest.approx(0.9), "min_show": 1.0}
    assert f["ref"] == "text#2"
    assert "0.90 秒しか" in f["message"]


def test_brief_message_floors_seconds():
    """表示の秒は切り捨て（1.0 秒にわずかに足りない字を「1.00 秒しか」と出さない）"""
    assert A._floor_cs(0.999) == 0.99
    assert A._floor_cs(0.3) == 0.3 and A._floor_cs(0.29999999999) == 0.3
    assert A._floor_cs(0.9) == 0.9


def test_brief_needs_six_chars_and_ascii_counts_half(tmp_path):
    p = _project(tmp_path,
                 f"text('五文字だよ', {_T}).time(0.3)\n"          # 5 字 → 外す
                 f"text('ABCDEFGHIJK', {_T}).time(0.3)\n"         # 5.5 字 → 外す
                 f"text('ABCDEFGHIJKL', {_T}).time(0.3)\n"        # 6 字 → 出る
                 f"text('、、、。。。！？「」 　', {_T}).time(0.3)\n")  # 数える字なし
    found = _brief(p.audit(quiet=True))
    assert [f["data"]["chars"] for f in found] == [6.0]


def test_brief_skim_and_spoken_parts_are_not_reported(tmp_path):
    img = asset("images/shape_badge.png")
    p = _project(tmp_path,
                 f"o = Object({img!r}).time(3)\n"
                 "o.part('注', text='流し読みでよい出典の字', at=0, until=0.4, skim=True)\n"
                 "o.part('字幕', text='読み上げている字幕の字', at=0.5, until=0.9, spoken=True)\n"
                 "o.part('札', text='短く出るだけの札の字', at=1.0, until=1.5)\n"
                 "o.part('長い', text='十分に長く見えている字', at=1.0)\n"
                 "o.part('絵', (0, 0, 10, 10))\n")
    found = _brief(p.audit(quiet=True))
    assert [f["part"] for f in found] == ["札"]
    f = found[0]
    assert f["start"] == pytest.approx(1.0) and f["end"] == pytest.approx(1.5)
    assert f["ref"] == "image#1" and "部品 '札'" in f["message"]


def test_subtitle_cues_are_spoken_and_partners_of_inferred_spoken(tmp_path):
    """.srt の行は読み上げる字。spoken=None の part は重なる字幕と一致度 0.5 以上なら外す"""
    srt = _srt(tmp_path,
               "1\n00:00:00,000 --> 00:00:00,500\n<i>短く出る字幕の一行目です</i>\n\n"
               "2\n00:00:01,000 --> 00:00:01,400\n{\\an8}画面の札と同じ文の字幕\n\n")
    img = asset("images/shape_badge.png")
    p = _project(tmp_path,
                 f"subtitles({srt!r}).time(3)\n"
                 f"o = Object({img!r}).time(3) @ 0\n"
                 "o.part('同じ', text='画面の札と同じ文の字幕です', at=1.0, until=1.4)\n"
                 "o.part('違う', text='まったく別の話題の注記', at=1.0, until=1.4)\n")
    found = _brief(p.audit(quiet=True))
    assert [f["part"] for f in found] == ["違う"]


def test_spoken_inference_boundary_half(tmp_path):
    """一致度（3字以上の一致ブロックの和 ÷ 自分の字数）0.5 ちょうどは読み上げる字"""
    srt = _srt(tmp_path, "1\n00:00:00,000 --> 00:00:00,500\nあいうえおか\n")
    img = asset("images/shape_badge.png")
    p = _project(tmp_path,
                 f"subtitles({srt!r}).time(3)\n"
                 f"o = Object({img!r}).time(3) @ 0\n"
                 "o.part('半分', text='あいうえおかきくけこさし', until=0.5)\n"      # 6/12 = 0.5
                 "o.part('足りない', text='あいうえおなにぬねのはひへ', until=0.5)\n")  # 5/13
    found = _brief(p.audit(quiet=True))
    assert [f["part"] for f in found] == ["足りない"]


def test_karaoke_lines_are_spoken_and_broken_srt_does_not_crash(tmp_path):
    bad = tmp_path / "broken.srt"
    bad.write_bytes(b"1\n00:00:00,000 --> xx\n\xff\xfe\x00broken\n")
    p = _project(tmp_path,
                 "karaoke([(0.0, 0.4, '短いカラオケの一行目'), (0.5, 0.9, '二行目も短い')]).time(2)\n"
                 f"subtitles({bad.as_posix()!r}).time(2) @ 0\n")
    assert _brief(p.audit(quiet=True)) == []
    obj = next(o for o in p.objects if (o._text_spec or {}).get("cues"))
    assert obj._text_spec["spoken"] is True
    assert [c[2] for c in obj._text_spec["cues"]] == ["短いカラオケの一行目", "二行目も短い"]


def test_read_cues_vtt_without_hours_and_failures(tmp_path):
    vtt = tmp_path / "a.vtt"
    vtt.write_text("WEBVTT\n\n00:01.000 --> 00:02.500\n一行目\n<b>二行目</b>\n\n"
                   "01:00:00.000 --> 01:00:01.000\n時のある行\n", encoding="utf-8")
    assert A._read_cues(str(vtt)) == [(1.0, 2.5, "一行目\n二行目"),
                                      (3600.0, 3601.0, "時のある行")]
    assert A._read_cues(str(tmp_path / "無い.srt")) == []
    bad = tmp_path / "bad.srt"
    bad.write_bytes(b"\xff\xfe\x00\x01")
    assert A._read_cues(str(bad)) == []


def test_line_growing_text_is_one_item(tmp_path):
    """行を足す字（前方一致で3段に伸びる）は一番長い姿の1件にまとめ、読み始めを早める"""
    p = _project(tmp_path,
                 f"text('一行目の字です', {_T}).time(0.3)\n"
                 f"text('一行目の字です\\n二行目を足した', {_T}).time(0.3)\n"
                 f"text('一行目の字です\\n二行目を足した\\n三行目', {_T}).time(0.3)\n")
    found = _brief(p.audit(quiet=True))
    assert len(found) == 1
    f = found[0]
    assert f["data"]["seconds"] == pytest.approx(0.9)
    assert f["start"] == pytest.approx(0.0) and f["end"] == pytest.approx(0.9)
    assert "三行目" in f["message"]


def test_same_text_shown_twice_is_summed(tmp_path):
    """同じ文の項目は1つにし、見えている秒は区間の和（2コマ以下の切れ目はつなぐ）"""
    p = _project(tmp_path,
                 f"text('二回に分けて出る字', {_T}).time(0.6)\n"
                 "pause.time(2)\n"
                 f"text('二回に分けて出る字', {_T}).time(0.6)\n")
    assert _brief(p.audit(quiet=True)) == []
    p = _project(tmp_path,
                 f"text('二回に分けて出る字', {_T}).time(0.4)\n"
                 "pause.time(2)\n"
                 f"text('二回に分けて出る字', {_T}).time(0.4)\n", name="l2.py")
    found = _brief(p.audit(quiet=True))
    assert len(found) == 1 and found[0]["data"]["seconds"] == pytest.approx(0.8)


def test_text_image_and_narrate_like_spoken_text(tmp_path):
    p = _project(tmp_path,
                 "text_image('画像の中の短い字です', size=60, border=3).time(0.5)\n")
    found = _brief(p.audit(quiet=True))
    assert len(found) == 1 and found[0]["message"].startswith("text_image(")
    # narrate の字幕と同じ印（_text_spec['spoken']）の字は外す
    p = _project(tmp_path, f"t = text('読み上げる字幕の字です', {_T}).time(0.5)\n"
                           "t._text_spec['spoken'] = True\n", name="l2.py")
    assert _brief(p.audit(quiet=True)) == []


# --- configure(audit=) --------------------------------------------------------

def test_configure_audit_levels_and_min_show(tmp_path):
    body = (f"text('一秒に足りない字', {_T}).time(0.9)\n"
            "text('裸の文字で読めない', size=60).time(2)\n")
    p = _project(tmp_path, body)
    codes = {f["code"]: f["severity"] for f in p.audit(quiet=True)}
    assert codes == {"text-too-brief": "info", "text-no-decoration": "warning"}
    # off は消し、格上げ・格下げは既存の code にも効く。呼ぶたびに code ごとに足し込む
    p.configure(audit={"levels": {"text-too-brief": "off"}})
    p.configure(audit={"levels": {"text-no-decoration": "info"}})
    assert [(f["code"], f["severity"]) for f in p.audit(quiet=True)] == [
        ("text-no-decoration", "info")]
    assert p._audit_rules == {"levels": {"text-too-brief": "off",
                                         "text-no-decoration": "info"}}
    p.audit(strict=True, quiet=True)   # warning が無いので止まらない
    # min_show を下げると出ない・上げると増える。None で既定へ戻す
    p.configure(audit={"min_show": 0.5, "levels": {"text-too-brief": "info"}})
    assert _brief(p.audit(quiet=True)) == []
    p.configure(audit={"min_show": 3})
    assert len(_brief(p.audit(quiet=True))) == 2
    p.configure(audit=None)
    assert p._audit_rules == {}
    assert {f["code"]: f["severity"] for f in p.audit(quiet=True)} == codes


def test_levels_upgrade_stops_strict_and_render_strict(tmp_path):
    p = _project(tmp_path, f"text('一秒に足りない字', {_T}).time(0.9)\n",
                 audit={"levels": {"text-too-brief": "warning"}})
    with pytest.raises(RuntimeError) as e:
        p.audit(strict=True, quiet=True)
    assert "⚠ [text-too-brief] 00:00.0–00:00.9 text('一秒に足りない字')" in str(e.value)
    with pytest.raises(RuntimeError, match=r"(?s)render\(strict=True\).*\[text-too-brief\]"):
        p.render(str(tmp_path / "out.mp4"), dry_run=True, strict=True)


def test_audit_settings_do_not_change_output_or_key(tmp_path):
    """part・configure(audit=) の有無で dry_run の出力と render_key が同じ"""
    img = asset("images/shape_badge.png")
    # p.layer() は登録だけで、実行は render の時。同じ名前のレイヤーを別のフォルダに置く
    # （同じパスへ書き直すと、先に作った Project も後の本文を実行して空振りする）
    dirs = {k: tmp_path / k for k in ("plain", "marked", "other")}
    for d in dirs.values():
        d.mkdir()
    plain = _project(dirs["plain"], f"Object({img!r}).time(2)\ntext('字', {_T}).time(2)\n",
                     name="a.py")
    marked = _project(dirs["marked"],
                      f"Object({img!r}).time(2).part('札', (0, 0, 4, 4), text='札の字', "
                      "at=0.1, until=0.3, spoken=False, skim=True, block='A')\n"
                      f"text('字', {_T}).time(2)\n", name="a.py",
                      audit={"levels": {"text-too-brief": "off"}, "min_show": 2})
    # 対照: 本文（字）が違えば dry_run も鍵も変わる（比べ方が空振りしていないこと）
    other = _project(dirs["other"], f"Object({img!r}).time(2)\ntext('別', {_T}).time(2)\n",
                     name="a.py")
    out = str(tmp_path / "o.mp4")
    base = plain.render(out, dry_run=True)
    assert marked.render(out, dry_run=True) == base
    assert other.render(out, dry_run=True) != base
    assert plain.render_key(out) == marked.render_key(out)
    assert other.render_key(out) != plain.render_key(out)


def test_findings_same_cold_warm_and_after_render(tmp_path, monkeypatch):
    """生成物（stills）を含む Project の指摘（code・start・end・ref・data）が、__cache__ の
    空のとき・実レンダの後（warm）で同じ（end はレンダの尺 _shown_duration に依る）"""
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg が無い環境")
    img = asset("images/shape_badge.png")
    monkeypatch.chdir(tmp_path)   # __cache__ は cwd 相対。リポジトリの __cache__ に触らない
    body = (f"stills([({img!r}, 0.7)]).tag('絵').part('札', text='絵の中の短い札')\n"
            f"text('一秒に足りない字', {_T}).time(0.9)\n")

    def found():
        p = _project(tmp_path, body, width=320, height=180)
        return p, [{k: f.get(k) for k in ("code", "severity", "start", "end", "ref", "part",
                                           "data")} for f in p.audit(quiet=True)]

    _p, cold = found()
    assert not os.path.isdir(tmp_path / "__cache__" / "artifacts" / "stills")
    assert [(f["code"], f["ref"], f["part"]) for f in cold
            if f["code"] == "text-too-brief"][0][1:] == ("絵", "札")
    p, again = found()
    assert again == cold
    p.render(str(tmp_path / "o.mp4"))
    assert os.listdir(tmp_path / "__cache__" / "artifacts" / "stills")
    _p, warm = found()
    assert warm == cold


# --- 指摘の形・表 -------------------------------------------------------------

def test_existing_findings_get_start_end_ref_and_tag_label(tmp_path):
    p = _project(tmp_path,
                 "text('裸の文字', size=60).time(2)\n"
                 "text('名札つき', size=60).time(1.5).tag('見出し')\n")
    found = [f for f in p.audit(quiet=True) if f["code"] == "text-no-decoration"]
    assert [(f["start"], f["end"], f["ref"]) for f in found] == [
        (0.0, 2.0, "text#1"), (2.0, 3.5, "見出し")]
    assert found[0]["message"].startswith("text('裸の文字')")
    assert found[1]["message"].startswith("見出し: ")
    assert set(found[0]) == {"severity", "code", "message", "start", "end", "ref"}


def test_project_level_findings_have_no_extra_keys(tmp_path):
    p = _project(tmp_path, "pass\n")
    f = A._finding("info", "no-normalize-audio", "文", start=None, data=None)
    assert f == {"severity": "info", "code": "no-normalize-audio", "message": "文"}
    assert p.audit(quiet=True) == []


def test_format_finding_and_report():
    f = {"severity": "warning", "code": "text-too-brief", "message": "文",
         "start": 192.4, "end": 194.0}
    assert A.format_finding(f) == "⚠ [text-too-brief] 03:12.4–03:14.0 文"
    assert A.format_finding(dict(f, end=None, start=3725.04)) == \
        "⚠ [text-too-brief] 1:02:05.0 文"
    assert A.format_finding({"severity": "info", "code": "bgm-loop", "message": "m"}) == \
        "・ [bgm-loop] m"
    assert A.format_report([f]) == ("audit: 1 warning / 0 info\n"
                                    "  ⚠ [text-too-brief] 03:12.4–03:14.0 文")


def test_codes_table_covers_emitted_codes_and_manifest(tmp_path):
    """出した code は全部 _CODES にあり、describe の Project.audit の表にも載っている"""
    for code, level in A._CODES.items():
        assert level in ("warning", "info"), code
    notes = "\n".join(_MANIFEST_NOTES["Project.audit"])
    missing = [c for c in A._CODES if c not in notes]
    assert not missing, missing
    img = asset("images/shape_badge.png")
    p = _project(tmp_path,
                 "text('小さい裸の字がはみ出すほど長い長い長い長い長い長い長い', size=20, x=3).time(0.5)\n"
                 f"Object({img!r}).time(1) <= ~fade(0.2)\n"
                 "text_image('画像の字', size=20).time(1)\n"
                 "text('尺の外', size=60, border=3) @ 99\n",
                 audit=None)
    p.configure(duration=5)
    found = p.audit(quiet=True)
    assert {f["code"] for f in found} <= set(A._CODES)
    assert "text-too-brief" in {f["code"] for f in found}


def test_existing_rules_unchanged(tmp_path):
    """M1 より前からある規則の code と重さは変わらない（text-too-brief が足されるだけ）"""
    p = _project(tmp_path,
                 "text('小さい', size=20, border=3).time(2)\n"
                 "text('注釈', size=36, border=3).time(2)\n"
                 "text('裸の文字', size=60).time(2)\n"
                 "text('画面外', size=60, border=3, x=3.5).time(2)\n", height=1080)
    got = [(f["code"], f["severity"]) for f in p.audit(quiet=True)]
    assert got == [("text-too-small", "warning"), ("text-too-small", "info"),
                   ("text-no-decoration", "warning"), ("offscreen-placement", "warning")], got


def test_merge_rules_errors():
    with pytest.raises(ValueError, match="不明なキー"):
        A._merge_rules({}, {"text_gaps": 12})
    with pytest.raises(ValueError, match="不明な code"):
        A._merge_rules({}, {"levels": {"no-such-code": "off"}})
    with pytest.raises(ValueError, match="'warning' / 'info' / 'off'"):
        A._merge_rules({}, {"levels": {"bgm-loop": "error"}})
    for bad in (0, -1, float("nan"), float("inf"), True, "1"):
        with pytest.raises(ValueError, match="正の有限数"):
            A._merge_rules({}, {"min_show": bad})
    with pytest.raises(ValueError, match="dict か None"):
        A._merge_rules({}, [("min_show", 1)])
    # 失敗した configure は設定を変えない
    p = Project()
    p.configure(audit={"min_show": 2})
    with pytest.raises(ValueError):
        p.configure(audit={"min_show": 3}, width=-1)
    assert p._audit_rules == {"min_show": 2.0}


def test_many_items_are_fast(tmp_path):
    """字の項目 2000 個で audit_project が 10 秒以内"""
    import time
    p = _project(tmp_path,
                 "for i in range(2000):\n"
                 f"    text(f'番号{{i:04d}}の短く出る字', {_T}).time(0.5)\n")
    p.render(str(tmp_path / "o.mp4"), dry_run=True)
    t = time.perf_counter()
    found = A.audit_project(p)
    assert time.perf_counter() - t < 10
    assert len(_brief(found)) == 2000


# =============================================================================
# audit M2: unread-too-fast と part の size の text-too-small
# =============================================================================

def _fast(findings):
    return [f for f in findings if f["code"] == "unread-too-fast"]


# 数える字がちょうど 20 字の文（仮名だけ）と 19 字の文
_C20 = "あいうえおかきくけこさしすせそたちつてと"
_C19 = _C20[:19]
# 前方一致しない（行を足す字にまとめられない）20 字の文
_K2 = "なにぬねのはひふへほまみむめもやゆよらり"
_K3 = "アイウエオカキクケコサシスセソタチツテト"
_K4 = "ナニヌネノハヒフヘホマミムメモヤユヨラリ"
# ASCII の英数字は 0.5 字（39 字 → 19.5 字、40 字 → 20 字）
_A39 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklm"
_A40 = _A39 + "n"


def test_unread_single_boundaries(tmp_path):
    """20 字以上で 8 字/秒超。20 字・8 字/秒ちょうどは出ない。19 字・19.5 字は出ない"""
    p = _project(tmp_path,
                 f"text('{_C20}', {_T}).time(2.5)\n"           # 8.0 字/秒ちょうど → 出ない
                 f"text('{_K2}ー', {_T}).time(2.4)\n"         # 21 字 ÷ 2.4 = 8.75 → 出る
                 f"text('{_K3[:19]}', {_T}).time(1.0)\n"       # 19 字 → 出ない
                 f"text('{_A39}', {_T}).time(1.0)\n"           # 19.5 字 → 出ない
                 f"text('{_A40}', {_T}).time(1.0)\n")          # 20 字 → 出る
    found = _fast(p.audit(quiet=True))
    assert [f["data"]["chars"] for f in found] == [21.0, 20.0]
    f = found[0]
    assert f["severity"] == "info"     # 読み上げる字の無い Project・spoken=None は info
    assert f["start"] == pytest.approx(2.5) and f["end"] == pytest.approx(4.9)
    assert f["ref"] == "text#2" and "part" not in f
    assert f["data"] == {"chars": 21.0, "seconds": pytest.approx(2.4),
                         "cps": pytest.approx(8.75), "unread_cps": 8.0}
    assert "8.75 字/秒" in f["message"] and f["message"].startswith("text('")
    # 8 字/秒ちょうど（ほかの書き方: 24 字 ÷ 3 秒）も出ない
    p = _project(tmp_path, f"text('{_C20}なにぬね', {_T}).time(3)\n", name="l2.py")
    assert _fast(p.audit(quiet=True)) == []


def test_unread_warning_with_spoken_project_or_spoken_false_and_skim_is_info(tmp_path):
    srt = _srt(tmp_path, "1\n00:00:05,000 --> 00:00:06,000\n別の時刻の字幕です\n")
    img = asset("images/shape_badge.png")
    body = (f"o = Object({img!r}).time(4)\n"
            f"o.part('注', text='{_C20}ー', until=2.0)\n"
            f"o.part('出典', text='{_K2}ー', at=2.5, until=4.0, skim=True)\n"
            f"o.part('札', text='{_K3}ー', at=2.5, until=4.0, spoken=False)\n")
    # 読み上げる字の無い Project: spoken=None は info、spoken=False は warning、skim は info
    p = _project(tmp_path, body)
    got = {f["part"]: f["severity"] for f in _fast(p.audit(quiet=True))}
    assert got == {"注": "info", "出典": "info", "札": "warning"}
    # 読み上げる字（字幕）がある Project: skim 以外は warning
    p = _project(tmp_path, body + f"subtitles({srt!r}).time(7) @ 0\n", name="l2.py")
    got = {f["part"]: f["severity"] for f in _fast(p.audit(quiet=True))}
    assert got == {"注": "warning", "出典": "info", "札": "warning"}


def test_unread_spoken_and_inferred_spoken_are_not_reported(tmp_path):
    """読み上げる字（spoken=True・字幕・推定で読み上げる字）は出ない"""
    srt = _srt(tmp_path, f"1\n00:00:00,000 --> 00:00:01,000\n{_C20}ーー\n\n")
    img = asset("images/shape_badge.png")
    p = _project(tmp_path,
                 f"subtitles({srt!r}).time(3)\n"
                 f"o = Object({img!r}).time(3) @ 0\n"
                 f"o.part('字幕', text='{_C20}ー', until=1.0, spoken=True)\n"
                 f"o.part('同じ', text='{_C20}ーー！', until=1.0)\n"       # 字幕と同じ文
                 f"o.part('違う', text='{_C20[::-1]}ー', until=1.0)\n")    # 逆順 → 一致しない
    found = _fast(p.audit(quiet=True))
    assert [f["part"] for f in found] == ["違う"]


def test_unread_together_two_items(tmp_path):
    """見え始めの差 0.5 秒以内の2項目を、消えるのが早い順に足して見る（単独では出ない字数）"""
    a, b = "かきくけこさしすせそたち", "なにぬねのはひふへほまみ"       # 12 字ずつ
    p = _project(tmp_path,
                 f"text('{a}', {_T}).time(2)\n"
                 f"text('{b}', {_T}).time(2.5) @ 0.5\n")
    found = _fast(p.audit(quiet=True))
    assert len(found) == 1
    f = found[0]
    # 24 字 ÷ 2 番目（遅く消える方）の 2.5 秒 = 9.6 字/秒
    assert f["data"]["count"] == 2 and f["data"]["chars"] == 24.0
    assert f["data"]["seconds"] == pytest.approx(2.5) and f["data"]["cps"] == pytest.approx(9.6)
    assert f["start"] == pytest.approx(0.0) and f["end"] == pytest.approx(3.0)
    assert f["ref"] == "text#1" and "ほか 1 件" in f["message"]
    assert f["severity"] == "info"
    # 0.5 秒より離れて出る組は見ない。skim は組に入れない
    p = _project(tmp_path,
                 f"text('{a}', {_T}).time(2)\n"
                 f"text('{b}', {_T}).time(2.5) @ 0.51\n", name="l2.py")
    assert _fast(p.audit(quiet=True)) == []
    img = asset("images/shape_badge.png")
    p = _project(tmp_path,
                 f"o = Object({img!r}).time(3)\n"
                 f"o.part('a', text='{a}', until=2.0)\n"
                 f"o.part('b', text='{b}', until=2.5, skim=True)\n", name="l3.py")
    assert _fast(p.audit(quiet=True)) == []
    # 同時の組の境目: 20 字 ÷ 2.5 秒 = 8 字/秒ちょうどは出ない
    p = _project(tmp_path,
                 f"text('{_C20[:10]}', {_T}).time(2.5)\n"
                 f"text('{_C20[10:]}', {_T}).time(2.5) @ 0\n", name="l4.py")
    assert _fast(p.audit(quiet=True)) == []


def test_unread_together_is_not_doubled_with_single(tmp_path):
    """単独で出た項目は組に入れない（同じ字を二重に知らせない）"""
    p = _project(tmp_path,
                 f"text('{_C20}ーーーーー', {_T}).time(1)\n"           # 25 字 ÷ 1 秒（単独で出る）
                 f"text('かきくけこさし', {_T}).time(2) @ 0\n")
    found = _fast(p.audit(quiet=True))
    assert len(found) == 1 and "count" not in found[0]["data"]


def test_unread_configure_cps_min_chars_and_levels(tmp_path):
    body = f"text('{_C20}ー', {_T}).time(2.4)\n"              # 21 字・8.75 字/秒
    p = _project(tmp_path, body, audit={"unread_cps": 9})
    assert _fast(p.audit(quiet=True)) == []
    p.configure(audit={"unread_cps": 8, "unread_min_chars": 22})
    assert _fast(p.audit(quiet=True)) == []
    p.configure(audit={"unread_min_chars": 21})
    assert len(_fast(p.audit(quiet=True))) == 1
    assert p._audit_rules == {"unread_cps": 8.0, "unread_min_chars": 21.0}
    p.configure(audit={"levels": {"unread-too-fast": "warning"}})
    with pytest.raises(RuntimeError, match=r"\[unread-too-fast\] 00:00\.0–00:02\.4"):
        p.audit(strict=True, quiet=True)
    p.configure(audit={"levels": {"unread-too-fast": "off"}})
    assert _fast(p.audit(quiet=True)) == []
    p.configure(audit=None)
    assert [f["severity"] for f in _fast(p.audit(quiet=True))] == ["info"]
    for key in ("unread_cps", "unread_min_chars"):
        for bad in (0, -1, float("nan"), float("inf"), True, "8"):
            with pytest.raises(ValueError, match=f"{key} は正の有限数"):
                A._merge_rules({}, {key: bad})


def test_part_size_text_too_small(tmp_path):
    """part の size にも text-too-small（Object の縦の倍率を掛けた画面上の大きさ）。装飾の規則は当てない"""
    img = asset("images/shape_badge.png")
    p = _project(tmp_path,
                 f"o = Object({img!r}).time(3).tag('絵')\n"
                 "o.part('小', text='小さい字', size=20)\n"      # 720p の下限 21.3px 未満 → warning
                 "o.part('小さめ', size=25)\n"                    # 本文の目安 29.3px 未満 → info
                 "o.part('足りる', text='足りる字', size=30)\n"
                 f"s = Object({img!r}).time(3) @ 0\n"
                 "s <= scale(2)\n"
                 "s.part('倍', text='倍にする字', size=12)\n"   # 12 × 2 = 24px → info
                 f"d = Object({img!r}).time(3) @ 0\n"
                 "d <= delete()\n"
                 "d.part('消えた', text='消えた字', size=8)\n")
    found = [f for f in p.audit(quiet=True) if f["code"] == "text-too-small"]
    assert [(f["part"], f["severity"], f["ref"]) for f in found] == [
        ("小", "warning", "絵"), ("小さめ", "info", "絵"), ("倍", "info", "image#2")]
    assert found[0]["message"].startswith("絵 の部品 '小': 画面上の文字サイズ 20px")
    assert "part の size=12px × 倍率 2" in found[2]["message"]
    assert not [f for f in p.audit(quiet=True) if f["code"] == "text-no-decoration"]


def test_fk_build_parts_flow_into_audit(tmp_path):
    """fk.build(parts=) の字も obj.part() を通るので、unread-too-fast と text-too-small に流れる"""
    pytest.importorskip("numpy", reason="numpy が無い環境")
    p = _project(tmp_path,
                 "import numpy as np\n"
                 "from scriptvedit import framekit as fk\n"
                 "obj = fk.build('test', kind='testfig', ver=1, params={'a': 1},\n"
                 "               draw=lambda i: np.zeros((16, 16, 4), np.uint8), n_frames=3,\n"
                 "               size=(16, 16),\n"
                 f"               parts=[dict(name='札1', at=0.0, until=1.0, text='{_C20}ー',"
                 " size=16, spoken=False)])\n"
                 "obj.time(2)\n")
    found = [(f["code"], f["severity"], f["ref"], f["part"]) for f in p.audit(quiet=True)
             if f["code"] in ("unread-too-fast", "text-too-small") and f.get("part")]
    assert found == [("text-too-small", "warning", "testfig#1", "札1"),
                     ("unread-too-fast", "warning", "testfig#1", "札1")]


def test_annotate_label_parts_flow_into_audit(tmp_path):
    """annotate の札（label1… の part。spoken=False・size は画面の px）も点検に流れる"""
    pytest.importorskip("numpy", reason="numpy が無い環境")
    pytest.importorskip("cv2", reason="numpy・opencv が無い環境")
    from PIL import Image
    page = tmp_path / "page.png"
    Image.new("RGB", (320, 240), (248, 248, 244)).save(page)
    font = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "textmove",
                        "svtm_block.ttf")
    p = _project(tmp_path,
                 f"a = annotate({page.as_posix()!r}, size=(320, 240))\n"
                 f"a.label((20, 100, 300, 140), '{_A40[:20]}\\n{_A40[20:]}', at=0, dur=0,"
                 " until=2.0, size=20,"
                 f" font={font!r})\n"
                 "a.build(duration=3).tag('図')\n")
    found = [(f["code"], f["severity"], f["ref"], f.get("part")) for f in p.audit(quiet=True)
             if f["code"] in ("unread-too-fast", "text-too-small")]
    # 札の字の大きさは図の字の申告（fk.text_meta の size_min）が1回だけ知らせる。部品の size が
    # size_min 以上なので、同じ字を部品 'label1' の text-too-small として二重に出さない
    assert sorted(found, key=str) == sorted([("text-too-small", "warning", "図", None),
                                             ("unread-too-fast", "warning", "図", "label1")],
                                            key=str)


def test_figure_text_declaration_has_no_rect(tmp_path):
    """図（framekit.build。fk.text_meta の字の申告）の項目には矩形を付けない（キャンバス全体は
    字の箱ではない）。画面より大きい図に札を置いても text-outside-safe・text-crowded は出ない"""
    pytest.importorskip("numpy", reason="numpy が無い環境")
    pytest.importorskip("cv2", reason="numpy・opencv が無い環境")
    from PIL import Image
    page = tmp_path / "page.png"
    Image.new("RGB", (320, 240), (248, 248, 244)).save(page)
    font = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "textmove",
                        "svtm_block.ttf")
    for size in ("(1280, 720)", "(1328, 768)"):
        p = _project(tmp_path,
                     f"a = annotate({page.as_posix()!r}, size={size})\n"
                     "a.label((20, 100, 300, 140), 'LABEL', at=0, dur=0, until=2.0, size=40,"
                     f" font={font!r})\n"
                     "a.build(duration=3).tag('図')\n")
        findings = p.audit(quiet=True)
        assert not _codes(findings, "text-outside-safe", "text-crowded"), findings
        items, _sp = A._text_items(p, [o for o in p.objects if o.media_type is not None])
        figs = [it for it in items if it["part"] is None]
        assert figs and all(it["rect"] is None for it in figs)


def test_timetable_is_lazy_and_failure_does_not_stop_audit(tmp_path, monkeypatch):
    """時刻表は矩形・動き・カメラの倍率の要る項目があるときだけ作る。作れなくても点検・strict の
    レンダを止めず、警告してその規則だけ飛ばす"""
    calls = []
    real = A._timetable_build

    def counting(project):
        calls.append(1)
        return real(project)

    monkeypatch.setattr(A, "_timetable_build", counting)
    p = _project(tmp_path, "text('ただの字', size=48).time(2)\n")
    p.audit(quiet=True)
    assert calls == []

    def broken(project):
        raise RuntimeError("壊れた時刻表")

    monkeypatch.setattr(A, "_timetable_build", broken)
    body = _stills_layer(_RECT_PARTS)
    p = _project(tmp_path, body, width=320, height=180, name="broken.py")
    with pytest.warns(UserWarning, match="時刻表を作れない"):
        findings = p.audit(quiet=True)
    assert not _codes(findings, "text-outside-safe", "text-crowded", "label-during-move")


def test_part_size_below_text_declaration_still_reported(tmp_path):
    """字の申告（text_image）を持つ Object でも、申告の一番小さい字より小さい part の size は
    部品の指摘になり、size_min 以上の part は出ない（同じ字を二重に知らせない）"""
    p = _project(tmp_path,
                 "t = text_image('見出しの字', size=60, border=3).time(3)\n"
                 "t.part('同じ', size=60)\n"
                 "t.part('小さい', size=10)\n",
                 width=1920, height=1080)
    found = [(f["severity"], f.get("part")) for f in p.audit(quiet=True)
             if f["code"] == "text-too-small"]
    assert found == [("warning", "小さい")]


def test_findings_same_cold_warm_and_after_render_with_compute(tmp_path, monkeypatch):
    """compute() の生成物を含む Project の指摘（code・start・end・ref・part・data）が、cold・
    もう一度・実レンダの後（warm）で同じ"""
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg が無い環境")
    img = asset("images/shape_badge.png")
    monkeypatch.chdir(tmp_path)   # __cache__ は cwd 相対。リポジトリの __cache__ に触らない
    body = (f"c = Object({img!r})\n"
            "c <= resize(sx=0.5, sy=0.5)\n"
            "c.compute()\n"
            "c.time(2).tag('焼いた絵')\n"
            f"c.part('札', text='{_C20}ー', until=2.0, size=4)\n"
            f"c.part('短い', text='一秒に足りない字', until=0.5)\n"
            f"(stills([({img!r}, 0.7)]) @ 0).part('注', text='{_K2}', size=6, spoken=False)\n"
            f"text('{_K3[:12]}', {_T}).time(1.5) @ 0\n"
            f"text('{_K4[:12]}', {_T}).time(1.5) @ 0.2\n")

    def found():
        p = _project(tmp_path, body, width=320, height=180)
        return [{k: f.get(k) for k in ("code", "severity", "start", "end", "ref", "part",
                                        "data")} for f in p.audit(quiet=True)], p

    cold, _p = found()
    assert not os.path.isdir(tmp_path / "__cache__" / "artifacts" / "stills")
    codes = {(f["code"], f["part"]) for f in cold}
    assert {("unread-too-fast", "札"), ("unread-too-fast", "注"), ("text-too-small", "札"),
            ("text-too-small", "注"), ("text-too-brief", "短い")} <= codes, codes
    assert any(f["code"] == "unread-too-fast" and (f["data"] or {}).get("count", 0) >= 2
               for f in cold), cold
    again, p = found()
    assert again == cold
    p.render(str(tmp_path / "o.mp4"))
    assert os.listdir(tmp_path / "__cache__" / "artifacts" / "stills")
    warm, _p = found()
    assert warm == cold


# =============================================================================
# audit M3: 恒等の矩形・text-outside-safe・text-crowded・layer-cache-uninspected
# =============================================================================

def _codes(findings, *codes):
    return [f for f in findings if f["code"] in codes]


def _stills_layer(parts, *, size=(320, 180), extra="", dur=3.0, head=""):
    """画面と同じ寸法（既定）の stills に part を並べたレイヤーの本文"""
    img = asset("images/shape_badge.png")
    lines = [f"s = stills([({img!r}, {dur})], size={size!r}).tag('絵')", head]
    lines += [f"s.part({p})" for p in parts]
    return "\n".join(lines) + "\n" + extra


def test_outside_safe_warning_info_and_boundary(tmp_path):
    """320x180 の安全域は (8, 4.5, 312, 175.5)。境目ちょうどは出ない"""
    body = _stills_layer([
        "'外', (300, 150, 321, 170), text='画面の外へ出る字'",
        "'端', (7, 40, 100, 60), text='安全域から出る字'",
        "'境', (8, 4.5, 312, 30), text='境目ちょうどの字'",
        "'下', (100, 160, 200, 175.6), text='下の安全域の字'",
    ])
    p = _project(tmp_path, body, width=320, height=180)
    got = {f["part"]: f for f in _codes(p.audit(quiet=True), "text-outside-safe")}
    assert set(got) == {"外", "端", "下"}, got
    assert got["外"]["severity"] == "warning" and got["端"]["severity"] == "info"
    assert got["下"]["severity"] == "info"
    f = got["外"]
    assert f["rect"] == (300.0, 150.0, 321.0, 170.0)
    assert f["start"] == 0.0 and f["end"] == pytest.approx(3.0) and f["ref"] == "絵"
    assert f["data"]["safe"] == [8.0, 4.5, 312.0, 175.5]


def test_crowded_gap_boundaries_and_soft_info(tmp_path):
    """あきの下限は max(12 × 180/1080 = 2, 0.5 × 小さい方の size)。不足 1px 以内は info"""
    body = _stills_layer([
        # size なし: 下限 2px。あき 1px（不足 1px → info）
        "'a1', (20, 20, 100, 30), text='左上の一つ目の字'",
        "'a2', (20, 31, 100, 41), text='左上の二つ目の字'",
        # size 10 と 20: 下限 5px。あき 5px ちょうど → 出ない
        "'b1', (120, 20, 200, 30), text='右上の一つ目の字', size=10",
        "'b2', (120, 35, 200, 55), text='右上の二つ目の字', size=20",
        # size 20 と 20: 下限 10px。あき 3px → warning
        "'c1', (20, 80, 100, 100), text='左下の一つ目の字', size=20",
        "'c2', (20, 103, 100, 123), text='左下の二つ目の字', size=20",
        # 重なり → warning
        "'d1', (200, 80, 280, 100), text='右下の一つ目の字'",
        "'d2', (260, 90, 300, 110), text='右下の二つ目の字'",
    ])
    p = _project(tmp_path, body, width=320, height=180)
    got = {tuple(f["data"]["parts"]): f for f in _codes(p.audit(quiet=True), "text-crowded")}
    assert set(got) == {("a1", "a2"), ("c1", "c2"), ("d1", "d2")}, got
    assert got[("a1", "a2")]["severity"] == "info"
    assert got[("a1", "a2")]["data"]["min_gap"] == pytest.approx(2.0)
    assert got[("c1", "c2")]["severity"] == "warning"
    assert got[("c1", "c2")]["data"]["gap"] == 3.0
    d = got[("d1", "d2")]
    assert d["severity"] == "warning" and d["data"]["overlap"] is True
    assert "重なって" in d["message"] and d["part"] == "d1" and d["rect"] == (200, 80, 280, 100)


def test_crowded_needs_point_three_seconds_together(tmp_path):
    body = _stills_layer([
        "'a1', (20, 20, 100, 30), text='短く重なる一つ目', until=1.0",
        "'a2', (20, 30, 100, 40), text='短く重なる二つ目', at=0.71",
        "'b1', (120, 20, 200, 30), text='ちょうど重なる一', until=1.0",
        "'b2', (120, 30, 200, 40), text='ちょうど重なる二', at=0.7",
    ])
    p = _project(tmp_path, body, width=320, height=180)
    got = [f for f in _codes(p.audit(quiet=True), "text-crowded")]
    assert [f["data"]["parts"] for f in got] == [["b1", "b2"]], got
    assert got[0]["start"] == pytest.approx(0.7) and got[0]["end"] == pytest.approx(1.0)


def test_crowded_skips_spoken_pairs_and_same_block(tmp_path):
    body = _stills_layer([
        "'s1', (20, 20, 100, 30), text='読み上げる一つ目', spoken=True",
        "'s2', (20, 30, 100, 40), text='読み上げる二つ目', spoken=True",
        "'k1', (120, 20, 200, 30), text='同じ塊の一つ目の字', block='表'",
        "'k2', (120, 30, 200, 40), text='同じ塊の二つ目の字', block='表'",
        "'m1', (20, 100, 100, 110), text='片方だけ読む字', spoken=True",
        "'m2', (20, 110, 100, 120), text='片方は読まない字'",
    ])
    p = _project(tmp_path, body, width=320, height=180)
    got = [f["data"]["parts"] for f in _codes(p.audit(quiet=True), "text-crowded")]
    assert got == [["m1", "m2"]], got


_RECT_PARTS = [
    "'外', (300, 150, 330, 170), text='画面の外へ出る字'",
    "'c1', (20, 80, 100, 100), text='左下の一つ目の字', size=20",
    "'c2', (20, 103, 100, 123), text='左下の二つ目の字', size=20",
]


def _rect_findings(p):
    return {(f["code"], f["part"]): f for f in _codes(p.audit(quiet=True),
                                                    "text-outside-safe", "text-crowded")}


@pytest.mark.parametrize("variant", ["identity", "move", "resize"])
def test_rect_rules_constant_placement_same_as_identity(tmp_path, variant):
    """M4: 恒等の場合（画面と同じ寸法・配置の op 無し）と、中央の定数の move・等倍の resize の
    指摘は M3 と同じ（矩形は時刻表の exact の矩形）"""
    extra = {"identity": "", "move": "s <= move(x=0.5, y=0.5)\n",
             "resize": "s <= resize(sx=1.0, sy=1.0)\n"}[variant]
    p = _project(tmp_path, _stills_layer(_RECT_PARTS, extra=extra), width=320, height=180)
    got = _rect_findings(p)
    assert set(got) == {("text-outside-safe", "外"), ("text-crowded", "c1")}, got
    f = got[("text-outside-safe", "外")]
    assert f["severity"] == "warning" and f["rect"] == (300.0, 150.0, 330.0, 170.0)
    c = got[("text-crowded", "c1")]
    assert c["severity"] == "warning" and c["data"]["gap"] == 3.0
    assert c["data"]["min_gap"] == 10.0 and c["rect"] == (20.0, 80.0, 100.0, 100.0)


def test_rect_rules_scale_and_other_size_read_timetable(tmp_path):
    """M4: 定数の scale つき・寸法の違う stills の part も時刻表の exact の矩形で見る。
    scale(0.5) は 160x90 の絵が中央に置かれ（y は overlay が偶数へ丸めて 44）、字の高さも 0.5 倍
    （あきの下限 5px）"""
    p = _project(tmp_path, _stills_layer(_RECT_PARTS, extra="s <= scale(0.5)\n"),
                 width=320, height=180)
    got = _rect_findings(p)
    assert set(got) == {("text-crowded", "c1")}, got
    c = got[("text-crowded", "c1")]
    assert c["data"]["rects"] == [[90.0, 84.0, 130.0, 94.0], [90.0, 95.5, 130.0, 105.5]]
    assert c["data"]["min_gap"] == 5.0 and c["data"]["gap"] == 1.5
    # 322x180 の絵は中央の x = -1 を overlay が偶数へ丸めて -2 に置かれる
    p = _project(tmp_path, _stills_layer(_RECT_PARTS, size=(322, 180)), width=320, height=180)
    got = _rect_findings(p)
    assert set(got) == {("text-outside-safe", "外"), ("text-crowded", "c1")}, got
    assert got[("text-outside-safe", "外")]["rect"] == (298.0, 150.0, 328.0, 170.0)


@pytest.mark.parametrize("variant", ["move", "scale", "rotate", "camera"])
def test_rect_rules_skip_moving_or_approx_objects(tmp_path, variant):
    """動く Object（式の move・式の scale）・回る Object・カメラの world のメンバーの part
    （時刻表の矩形が approx）では矩形の規則を出さない"""
    extra = {"move": "s <= move(x=lambda u: 0.4 + 0.2 * u, y=0.5)\n",
             "scale": "s <= scale(lambda u: 1 - 0.5 * u)\n",
             "rotate": "s <= rotate(deg=10)\n", "camera": ""}[variant]
    body = _stills_layer(_RECT_PARTS, extra=extra)
    if variant == "camera":
        body = ("from scriptvedit import *\nwith scene('場', size=(640, 360)):\n"
                + "".join("    " + ln + "\n" for ln in body.splitlines() if ln.strip()))
    p = _project(tmp_path, body, width=320, height=180)
    assert not _rect_findings(p)


def test_rect_rules_text_image_uses_object_rect(tmp_path):
    """M4: text_image の字は時刻表の行の矩形（exact）で見る（部品名なし）"""
    p = _project(tmp_path, "text_image('画面からはみ出す長い長い長い字', size=60, border=3)"
                           ".time(2) <= move(x=0.9, y=0.5)\n", width=320, height=180)
    got = [f for f in p.audit(quiet=True) if f["code"] == "text-outside-safe"]
    assert len(got) == 1 and got[0]["severity"] == "warning" and "part" not in got[0], got
    assert "の部品" not in got[0]["message"]
    table = p.timetable()
    row = table["objects"][0]
    assert row["rect"]["q"] == "exact"
    assert list(got[0]["rect"]) == row["rect"]["keys"][0][1:]


def test_identity_rect_function_is_gone():
    assert not hasattr(A, "_identity_rect")


def test_exact_rect_allows_color_and_time_ops(tmp_path):
    """色・不透明度だけの op（fade）なら矩形は確定のまま"""
    body = _stills_layer(_RECT_PARTS, extra="s <= fade(alpha=lambda u: u)\n")
    p = _project(tmp_path, body, width=320, height=180)
    codes = [f["code"] for f in _codes(p.audit(quiet=True), "text-outside-safe", "text-crowded")]
    assert codes == ["text-outside-safe", "text-crowded"], codes


def test_rect_rules_configure_text_gap_and_levels(tmp_path):
    body = _stills_layer(_RECT_PARTS[1:])
    # text_gap 120 → 下限 20px（size の 10px より大きい）
    p = _project(tmp_path, body, width=320, height=180, audit={"text_gap": 120})
    f = _codes(p.audit(quiet=True), "text-crowded")[0]
    assert f["data"]["min_gap"] == pytest.approx(20.0)
    # 下限 2px（size の 10px が勝つ）
    p = _project(tmp_path, body, width=320, height=180, audit={"text_gap": 12})
    assert _codes(p.audit(quiet=True), "text-crowded")[0]["data"]["min_gap"] == 10.0
    p = _project(tmp_path, body, width=320, height=180,
                 audit={"levels": {"text-crowded": "info"}})
    assert [f["severity"] for f in _codes(p.audit(quiet=True), "text-crowded")] == ["info"]
    p = _project(tmp_path, body, width=320, height=180,
                 audit={"levels": {"text-crowded": "off"}})
    assert not _codes(p.audit(quiet=True), "text-crowded")
    assert A._merge_rules({}, {"text_gap": 8}) == {"text_gap": 8.0}
    for bad in (0, -1, float("nan"), True):
        with pytest.raises(ValueError, match="正の有限数"):
            A._merge_rules({}, {"text_gap": bad})


def test_layer_cache_uninspected_one_per_replayed_layer(tmp_path, monkeypatch):
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg が無い環境")
    monkeypatch.chdir(tmp_path)   # __cache__ は cwd 相対。リポジトリの __cache__ に触らない
    img = asset("images/shape_badge.png")
    layers = []
    for name in ("a.py", "b.py"):
        path = tmp_path / name
        path.write_text("from scriptvedit import *\n"
                        f"Object({img!r}).time(0.5)\n"
                        f"Object({img!r}).time(0.5)\n", encoding="utf-8")
        layers.append(str(path))
    plain = tmp_path / "c.py"
    plain.write_text("from scriptvedit import *\n"
                     f"Object({img!r}).time(0.5)\n", encoding="utf-8")

    def project(cache):
        p = Project()
        p.configure(width=64, height=36, fps=10)
        for path in layers:
            p.layer(path, cache=cache)
        p.layer(str(plain))
        return p

    assert not _codes(project("make").audit(quiet=True), "layer-cache-uninspected")
    project("make").render(str(tmp_path / "m.mp4"), timeout=120)
    found = _codes(project("auto").audit(quiet=True), "layer-cache-uninspected")
    assert [(f["severity"], f["data"]) for f in found] == [
        ("info", {"layer": "a.py"}), ("info", {"layer": "b.py"})], found
    assert all(f["data"]["layer"] in f["message"] for f in found), found
    assert found[0]["start"] == 0.0


def test_rect_findings_same_cold_warm_and_after_render(tmp_path, monkeypatch):
    """矩形の指摘（code・severity・start・end・ref・part・rect・data）が、cold・もう一度・
    実レンダの後（warm）で同じ（_generated_dims は構築時の値で、probe しない）"""
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg が無い環境")
    monkeypatch.chdir(tmp_path)
    body = _stills_layer(_RECT_PARTS, dur=0.7, extra="s <= fade(alpha=0.9)\n")

    def found():
        p = _project(tmp_path, body, width=320, height=180)
        return [{k: f.get(k) for k in ("code", "severity", "start", "end", "ref", "part",
                                        "rect", "data")} for f in p.audit(quiet=True)], p

    cold, _p = found()
    assert not os.path.isdir(tmp_path / "__cache__" / "artifacts" / "stills")
    assert {f["code"] for f in cold} >= {"text-outside-safe", "text-crowded"}, cold
    again, p = found()
    assert again == cold
    p.render(str(tmp_path / "o.mp4"))
    assert os.listdir(tmp_path / "__cache__" / "artifacts" / "stills")
    warm, _p = found()
    assert warm == cold


# =============================================================================
# audit M4: label-during-move とカメラの倍率（時刻表から読む）
# =============================================================================

def _moves(findings):
    return {f["part"]: f for f in findings if f["code"] == "label-during-move"}


# 0〜1.5 秒（u = 0〜0.5）で左から右へ動き、後は止まる（区分線形。1コマに約 5.7px 動くので
# 時刻表の moving は [[0, 45]]）
_MOVE_HALF = "s <= move(x=lambda u: lerp(0.1, 0.9, clip(u * 2, 0, 1)), y=0.5)\n"


def test_label_during_move_inside_edges_after_skim_spoken(tmp_path):
    """式の move の中ほどで出る part に出る。端から 0.1 秒未満・動きの後・skim・読み上げる字・
    6 字未満には出ない。0.1 秒ちょうどは出る"""
    body = _stills_layer([
        "'中', (20, 20, 100, 30), text='動いている間の字', at=0.75",
        "'頭', (20, 40, 100, 50), text='動き始めの直後の字', at=0.09",
        "'境', (20, 60, 100, 70), text='ちょうど一割の秒の字', at=0.1",
        "'尾', (20, 80, 100, 90), text='動き終わりの直前の字', at=1.45",
        "'後', (20, 100, 100, 110), text='動き終わった後の字', at=2.0",
        "'流', (120, 20, 200, 30), text='流し読みでよい字です', at=0.75, skim=True",
        "'声', (120, 40, 200, 50), text='読み上げる字幕の字です', at=0.75, spoken=True",
        "'短', (120, 60, 200, 70), text='短い字', at=0.75",
    ], extra=_MOVE_HALF)
    p = _project(tmp_path, body, width=320, height=180)
    got = _moves(p.audit(quiet=True))
    assert set(got) == {"中", "境"}, got
    f = got["中"]
    assert f["severity"] == "info" and f["ref"] == "絵"
    assert f["start"] == pytest.approx(0.75) and f["end"] == pytest.approx(3.0)
    assert f["data"]["by"] == "move" and f["data"]["frames"] == [0, 45]
    assert f["data"]["move"] == [0.0, 1.5] and f["data"]["at"] == pytest.approx(0.75)
    assert "動き（00:00.0–00:01.5）" in f["message"]
    # 時刻表の行の moving と同じ区間
    row = [o for o in p.timetable()["objects"] if o["id"] == "絵"][0]
    assert row["moving"] == [[0, 45]]


def test_label_during_move_not_on_static_or_subtitles(tmp_path):
    """止まっている Object・定数の move・字幕（drawtext。矩形は unknown で moving が無い）には出ない"""
    srt = _srt(tmp_path, "1\n00:00:00,500 --> 00:00:02,500\n字幕の字が動きの途中に出る\n")
    body = (_stills_layer(["'中', (20, 20, 100, 30), text='動いていない間の字', at=0.75"],
                          extra="s <= move(x=0.4, y=0.5)\n")
            + f"subtitles({srt!r}).time(3) <= move(x=lambda u: 0.3 + 0.4 * u, y=0.8)\n")
    p = _project(tmp_path, body, width=320, height=180)
    assert not _moves(p.audit(quiet=True))


def _camera_body(parts, *, fixed_parts=(), zoom="sc.zoom((0, 0, 640, 360), 1, dur=2)"):
    img = asset("images/shape_badge.png")
    lines = ["with scene('場', 4, size=(640, 360)) as sc:",
             f"    s = stills([({img!r}, 4)], size=(640, 360)).tag('紙')"]
    lines += [f"    s.part({x})" for x in parts]
    if fixed_parts:
        lines.append(f"    f = stills([({img!r}, 4)], size=(320, 180)).tag('札')")
        lines += [f"    f.part({x})" for x in fixed_parts]
        lines.append("    sc.screen(f)")
    lines.append(f"    {zoom}")
    return "\n".join(lines) + "\n"


def test_label_during_move_camera_zoom_members_only(tmp_path):
    """カメラの zoom（場面の頭から 1〜3 秒）の途中に出るメンバーの part に出る。画面に固定の物
    （sc.screen）・動きの前・端から 0.1 秒未満には出ない"""
    body = _camera_body([
        "'中', (20, 20, 200, 60), text='寄っている間に出る字', at=2.0",
        "'前', (20, 80, 200, 120), text='寄る前に出ている字', at=0.5",
        "'端', (20, 140, 200, 180), text='寄り始めの直後の字', at=1.05",
    ], fixed_parts=["'固', (20, 20, 200, 60), text='画面に固定の札の字', at=2.0"],
        zoom="sc.zoom((0, 0, 320, 180), 1, dur=2)")
    p = _project(tmp_path, body, width=320, height=180)
    got = _moves(p.audit(quiet=True))
    assert set(got) == {"中"}, got
    f = got["中"]
    assert f["ref"] == "場/紙" and f["data"]["frames"] == [30, 90]
    assert f["data"]["move"] == [1.0, 3.0]
    scene = p.timetable()["scenes"][0]
    assert scene["moves"] == [[30, 90]]


def test_camera_member_text_size_uses_widest_zoom(tmp_path):
    """カメラのメンバーの字の大きさ（text-too-small）に、場面で一番引いた倍率（scenes[].zoom の最小）を
    掛ける。world 640x360 を 320x180 の画面へ映す場面の最小は 0.5 倍。画面に固定の物には掛けない"""
    body = _camera_body(["'大', (20, 20, 200, 60), text='メンバーの字です', size=40"],
                        fixed_parts=["'固', (20, 20, 200, 60), text='画面に固定の字', size=40"],
                        zoom="sc.zoom((0, 0, 320, 180), 1, dur=2)")
    # 320x180 の画面: 小さすぎる < 32/6 ≈ 5.33px、本文の目安 < 44/6 ≈ 7.33px。40 × 0.5 = 20 は出ない
    p = _project(tmp_path, body, width=320, height=180)
    assert p.timetable()["scenes"][0]["zoom"][0] == 0.5
    small = [f for f in p.audit(quiet=True) if f["code"] == "text-too-small"]
    assert not small, small
    body = _camera_body(["'大', (20, 20, 200, 60), text='メンバーの字です', size=12"],
                        fixed_parts=["'固', (20, 20, 200, 60), text='画面に固定の字', size=12"],
                        zoom="sc.zoom((0, 0, 320, 180), 1, dur=2)")
    # 12 × 0.5 = 6 は本文には小さめ（info）。固定の物の 12 は出ない
    p = _project(tmp_path, body, width=320, height=180)
    small = {f["part"]: f for f in p.audit(quiet=True) if f["code"] == "text-too-small"}
    assert set(small) == {"大"}, small
    assert small["大"]["severity"] == "info"
    assert "一番引いたカメラの倍率 0.5" in small["大"]["message"]


def test_audit_m4_does_not_change_output_or_key(tmp_path):
    """M4 の点検（時刻表を読む）は dry_run の出力・render_key を変えない（audit の前後で同じ）"""
    body = _stills_layer(["'中', (20, 20, 100, 30), text='動いている間の字', at=0.75"],
                         extra=_MOVE_HALF)
    p = _project(tmp_path, body, width=320, height=180)
    before = p.render(str(tmp_path / "o.mp4"), dry_run=True)
    key = p.render_key(str(tmp_path / "o.mp4"))
    p.audit(quiet=True)
    assert p.render(str(tmp_path / "o.mp4"), dry_run=True) == before
    assert p.render_key(str(tmp_path / "o.mp4")) == key
