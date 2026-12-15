# -*- coding: utf-8 -*-
"""名札と部品（base M2）のテスト。

確かめること（docs/plan/area_base.md §7 の「名札と part」）:
  * 名札の ID は 文脈（with scene / with tag の入れ子を / でつなぐ）＋葉。アンカー「ID.start」
    「ID.end」を兼ね、Cue の repr にも出る。info は外の文脈から継いで内側が勝つ。site は
    レイヤーのフォルダからの相対（外は basename）
  * 名札の無い Object は自動の「文脈/種類#n」（n は同じ文脈・種類で作った順。名札の Object も
    番号を1つ使う）。別の場面に Object を足しても、名札を付け足しても既存の ID は変わらない
  * 名札・part・with tag・scene(info=) の有無で dry_run の出力と render_key が変わらない
    （fk.build(parts=) も図の鍵を変えない）
  * 内容の署名 sig はチェックポイント・web の差し替えの前後、組むたび、置き場所を変えても同じ
    （焼く前の値で作り、duck_under の相手のような Object・入れ子の Expr を安定な書き方にする）
  * 行の duration はレンダが使う尺（time() の無い動画・絵の列・静止画も）
  * audio_sequence に消費された音声の名札もアンカーを張る（連結の中の位置）
  * レイヤーキャッシュから再生しても、行（自動の葉の数え方・尺も）と語の Cue（p.audit() の
    cue-approx・nametags.cues の ref）が出る。外部アンカーの控えは名札のアンカー名も拾う。
    object_rows は行から Object（再生したレイヤーは再生の Object）へ戻れる
  * 行に絶対パスが出ない。describe に tag・part が載る
エラー（§3）は tests/test_errors.py の check_tag_*・check_part_*。
"""
import json
import os
import re
import shutil

import pytest

import scriptvedit as sv
from scriptvedit import Object, Project, asset, describe, nametags
from scriptvedit.context import _exec_stack, activate, current_project

IMG = asset("images/shape_badge.png").replace("\\", "/")
DOTS = asset("images/shape_dots.png").replace("\\", "/")
STAR = asset("images/shape_starburst.png").replace("\\", "/")
BGM = asset("audio/bgm_loop.mp3").replace("\\", "/")
SE = asset("audio/効果音.mp3").replace("\\", "/")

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


def _layer(folder, name, body):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text("from scriptvedit import *\n" + body, encoding="utf-8")
    return str(path)


def _project(*layers, cache=None):
    p = Project()
    p.configure(width=320, height=180, fps=30, background_color="black")
    for i, path in enumerate(layers):
        mode = (cache or {}).get(i, "off")
        p.layer(path, priority=i, cache=mode)
    return p


def _render(p, tmp_path):
    return p.render(str(tmp_path / "o.mp4"), dry_run=True)


def _rows(p):
    return nametags.rows(p)


def _by_id(rows):
    return {r["id"]: r for r in rows}


def _skip_without_font(exc):
    if isinstance(exc, FileNotFoundError) and "フォント" in str(exc):
        pytest.skip(f"日本語フォントが無い環境: {str(exc).splitlines()[0]}")
    raise exc


# =============================================================================
# 名札の ID・アンカー・info・site
# =============================================================================

def test_tag_ids_from_scene_and_with_tag(tmp_path):
    """ID は文脈＋葉。場面と with tag の入れ子を / でつなぎ、名札はアンカーを兼ねる"""
    la = _layer(tmp_path, "a.py", (
        f"top = Object({IMG!r}).time(1).tag('表紙', who='top')\n"
        "with scene('sales', 4, info={'src': 's.md:120', 'who': 'scene'}):\n"
        "    with tag('図', block='A'):\n"
        f"        bar = Object({DOTS!r}).time(1).tag('棒', who='bar')\n"   # sales/図 の image の 1 番目
        f"        Object({DOTS!r}).time(1)\n"                              # sales/図/image#2
        f"    Object({STAR!r}).time(1)\n"                                  # sales/image#1
    ))
    lb = _layer(tmp_path, "b.py", (
        f"Object({STAR!r}).show(0.5) @ cue('sales/図/棒.end')\n"   # image#2（表紙が 1 番目）
        f"Object({IMG!r}).show(0.5) @ '表紙.start'\n"              # image#3
    ))
    p = _project(la, lb)
    _render(p, tmp_path)
    rows = _by_id(_rows(p))
    top, bar = rows["表紙"], rows["sales/図/棒"]
    assert (top["auto"], top["scene"], top["kind"]) == (False, None, "image")
    assert (bar["auto"], bar["scene"], bar["kind"]) == (False, "sales", "image")
    # info は外の文脈から継ぎ、内側が勝つ
    assert top["info"] == {"who": "top"}
    assert bar["info"] == {"src": "s.md:120", "who": "bar", "block": "A"}
    assert rows["sales/図/image#2"]["info"] == {"src": "s.md:120", "who": "scene", "block": "A"}
    assert rows["sales/image#1"]["info"] == {"src": "s.md:120", "who": "scene"}
    # アンカー「ID.start」「ID.end」
    assert p._anchors["sales/図/棒.start"] == 1 and p._anchors["sales/図/棒.end"] == 2
    assert p._anchors["表紙.start"] == 0
    lb_file = p._layer_specs[1]["filename"]
    starts = {str(o.source).replace("\\", "/"): o.start_time for o in p.objects
              if isinstance(o, Object) and o._defined_in_layer == lb_file}
    assert starts == {STAR: 2, IMG: 0}
    # site はレイヤーのフォルダからの相対「パス:行」
    assert top["site"] == "a.py:2" and bar["site"] == "a.py:5"
    assert rows["image#2"]["site"] == "b.py:2" and rows["image#3"]["site"] == "b.py:3"


def test_cue_repr_uses_tag_id(tmp_path):
    """持ち主に名札があれば、Cue の repr は名札の ID を使う（Plan / Render の構造検査も通る）"""
    la = _layer(tmp_path, "a.py", (
        "with scene('s', 3):\n"
        f"    a = Object({IMG!r}).time(1).tag('x')\n"
        f"    b = Object({DOTS!r})\n"
        "    b.until(a.end + 0.5)\n"
    ))
    p = _project(la)
    _render(p, tmp_path)
    sig = p._layer_structure_signature()[la]
    assert "s/x.end+0.500000" in [item[4] for item in sig]
    assert "s/x" in [item[6] for item in sig]
    a = next(o for o in p.objects if isinstance(o, Object) and o._tag == "s/x")
    assert repr(a.end + 0.5) == "s/x.end+0.500000"
    assert repr(a.at(0.25)) == "s/x.start+0.250000"


def test_with_tag_outside_project_and_scene_info_validation():
    """with tag は Project が無くても文脈に積め、例外でも戻る。名前・info は検証する"""
    from scriptvedit.context import current_scope
    with sv.tag("外", a=1) as t:
        assert current_scope() == (t,)
        o = Object(IMG)
        assert o._scope == (t,) and o._info == {"a": 1} and o._scene is None
        o.tag("葉", b=[1, 2])
        assert o._tag == "外/葉" and o._info == {"a": 1, "b": [1, 2]}
    assert current_scope() == ()
    with pytest.raises(KeyError):
        with sv.tag("壊れる"):
            raise KeyError("x")
    assert current_scope() == ()
    # info は JSON に通した写し（tuple は list に。渡した dict を後で書き換えても変わらない）
    src = {"k": (1, 2)}
    with sv.tag("t", **src) as t2:
        pass
    src["k"] = "changed"
    assert t2.info == {"k": [1, 2]}


def test_same_name_retag_adds_info():
    """同じ名前で付け直すと info を足すだけ（重複にならない）"""
    p = Project()
    o = Object(IMG).time(1).tag("x", a=1)
    o.tag("x", b=2)
    assert o._tag == "x" and o._info == {"a": 1, "b": 2}
    assert p._layer_tag_sites["x"][0] is o


# =============================================================================
# 自動の葉（種類#n）
# =============================================================================

def test_auto_leaf_counts_per_context_and_kind(tmp_path):
    """名札の無い Object の ID は「文脈/種類#n」。名札を付けた Object も番号を1つ使う（名乗らないだけ）"""
    la = _layer(tmp_path, "a.py", (
        f"Object({IMG!r}).time(1)\n"                       # image#1
        f"Object({IMG!r}).time(1).tag('明示')\n"            # 明示（番号 2 を使うが名乗らない）
        f"Object({DOTS!r}).time(1)\n"                      # image#3
        "with scene('s', 3):\n"
        f"    Object({IMG!r}).time(1)\n"                   # s/image#1
        f"    Object({IMG!r}).time(1)\n"                   # s/image#2
    ))
    lb = _layer(tmp_path, "b.py", f"Object({STAR!r}).time(1)\n")   # image#4（レイヤーをまたいで数える）
    p = _project(la, lb)
    _render(p, tmp_path)
    ids = [(r["id"], r["auto"]) for r in _rows(p)]
    assert ids == [("image#1", True), ("明示", False), ("image#3", True),
                   ("s/image#1", True), ("s/image#2", True), ("image#4", True)]


def test_adding_a_tag_keeps_the_other_auto_ids(tmp_path):
    """Object に名札を付けても外しても、ほかの Object の自動の ID は変わらない"""
    def body(tag):
        return (f"Object({IMG!r}).time(1)\n"
                f"Object({DOTS!r}).time(1){tag}\n"
                f"Object({STAR!r}).time(1)\n"
                "with scene('s', 2):\n"
                f"    Object({IMG!r}).time(1){tag}\n"
                f"    Object({DOTS!r}).time(1)\n")

    p0 = _project(_layer(tmp_path / "plain", "l.py", body("")))
    p1 = _project(_layer(tmp_path / "tagged", "l.py", body(".tag('x')")))
    _render(p0, tmp_path)
    _render(p1, tmp_path)
    ids0 = [r["id"] for r in _rows(p0)]
    ids1 = [r["id"] for r in _rows(p1)]
    assert ids0 == ["image#1", "image#2", "image#3", "s/image#1", "s/image#2"]
    assert ids1 == ["image#1", "x", "image#3", "s/x", "s/image#2"]


def test_auto_id_taken_by_an_explicit_tag_moves_past_the_count(tmp_path):
    """明示の葉が「種類#n」の形で自動の ID と重なるときだけ、自動の側はその文脈・種類の数より後ろの番号を使う"""
    la = _layer(tmp_path, "a.py", (
        f"Object({IMG!r}).time(1)\n"                       # image#1
        f"Object({DOTS!r}).time(1)\n"                      # image#2
        f"Object({STAR!r}).time(1).tag('image#4')\n"       # 明示（番号 3 を使う）
        f"Object({IMG!r}).time(1)\n"                       # 番号 4 は明示と重なる → image#5
    ))
    p = _project(la)
    _render(p, tmp_path)
    assert [(r["id"], r["auto"]) for r in _rows(p)] == [
        ("image#1", True), ("image#2", True), ("image#4", False), ("image#5", True)]


def test_adding_objects_to_another_scene_keeps_existing_ids(tmp_path):
    """別の場面（と別の種類）に Object を足しても、既存の ID は変わらない"""
    def body(extra_a, extra_b):
        return ("with scene('a', 3):\n"
                f"    Object({IMG!r}).time(1)\n"
                f"    Object({DOTS!r}).time(1)\n"
                + extra_a +
                "with scene('b', 3):\n"
                f"    Object({STAR!r}).time(1)\n"
                + extra_b +
                f"Object({IMG!r}).time(1)\n")

    p1 = _project(_layer(tmp_path / "v1", "l.py", body("", "")))
    _render(p1, tmp_path)
    p2 = _project(_layer(tmp_path / "v2", "l.py", body(
        f"    Object({STAR!r}).time(1)\n",
        f"    Object(asset('audio/bgm_loop.mp3')).time(1)\n")))
    _render(p2, tmp_path)
    old = {r["id"]: r["sig"] for r in _rows(p1)}
    new = {r["id"]: r["sig"] for r in _rows(p2)}
    assert sorted(old) == ["a/image#1", "a/image#2", "b/image#1", "image#1"]
    for tid, sig in old.items():
        assert new[tid] == sig, tid
    assert set(new) - set(old) == {"a/image#3", "b/audio#1"}


def test_figure_kind_and_parts_from_fk_build(tmp_path):
    """図は framekit の kind が種類になる。fk.build(parts=) は obj.part() へ渡すだけで鍵を変えない"""
    pytest.importorskip("numpy", reason="numpy が無い環境")
    body = (
        "import numpy as np\n"
        "from scriptvedit import framekit as fk\n"
        "obj = fk.build('test', kind='testfig', ver=1, params={{'a': 1}},\n"
        "               draw=lambda i: np.zeros((16, 16, 4), np.uint8), n_frames=3,\n"
        "               size=(16, 16){parts})\n"
        "obj.time(0.3)\n")
    parts = (", parts=[dict(name='札1', rect=(1, 2, 9, 10), at=0.0, until=0.05, text='字', size=8),"
             " dict(name='札2', spoken=True, block='B')]")
    p0 = _project(_layer(tmp_path / "plain", "f.py", body.format(parts="")))
    p1 = _project(_layer(tmp_path / "parts", "f.py", body.format(parts=parts)))
    assert _render(p0, tmp_path) == _render(p1, tmp_path)
    assert p0.render_key(str(tmp_path / "o.mp4")) == p1.render_key(str(tmp_path / "o.mp4"))
    (row,) = _rows(p1)
    assert (row["id"], row["auto"], row["kind"]) == ("testfig#1", True, "testfig")
    assert [pt["id"] for pt in row["parts"]] == ["testfig#1:札1", "testfig#1:札2"]
    assert row["parts"][1]["info"] == {"block": "B"} and row["parts"][1]["spoken"] is True
    fig = next(o for o in p1.objects if isinstance(o, Object))
    assert fig._parts[0] == {"name": "札1", "rect": (1, 2, 9, 10), "at": 0.0, "until": 0.05,
                             "text": "字", "size": 8, "spoken": None, "skim": False, "info": {}}
    with pytest.raises(TypeError, match="parts"):
        from scriptvedit import framekit as fk
        fk.build("test", kind="testfig", ver=1, params={}, draw=lambda i: None,
                 n_frames=1, size=(4, 4), parts={"name": "x"})


# =============================================================================
# 有無で出力・鍵が変わらない
# =============================================================================

_INVARIANT_BODY = (
    "bg = Object({img!r}).time(2){t1}\n"
    "bg <= fade(lambda u: u)\n"
    "with scene('s1', 3{sinfo}):\n"
    "    {ctx}\n"
    "        t = text('名札の試し', size=40).time(1){t2}\n"
    "        d = Object({dots!r}).time(1){p1}\n"
    "        d <= scale(lambda u: 1 + 0.2 * u)\n"
    "s = stills([({dots!r}, 0.5), ({dots!r}, 0.5)]).time(1){t3}\n"
    "Object({star!r}).show(0.5) @ cue('scene:s1.end')\n"
)


def test_tags_and_parts_do_not_change_dry_run_or_render_key(tmp_path):
    """名札・part・with tag・scene(info=) の有無で dry_run の出力と render_key が同じ"""
    plain = _INVARIANT_BODY.format(img=IMG, dots=DOTS, star=STAR, t1="", t2="", t3="", p1="",
                                   sinfo="", ctx="if True:")
    tagged = _INVARIANT_BODY.format(
        img=IMG, dots=DOTS, star=STAR,
        t1=".tag('背景', src='x.md:1')", t2=".tag('字幕')",
        t3=".tag('図の列').part('表', (10, 20, 300, 200), at=0.5, until=1.0, text='出典', skim=True)",
        p1=".part('点', None, at=0.1)", sinfo=", info={'src': 's.md:3'}",
        ctx="with tag('図', block='A'):")
    p0 = _project(_layer(tmp_path / "plain", "l.py", plain))
    p1 = _project(_layer(tmp_path / "tagged", "l.py", tagged))
    try:
        r0, r1 = _render(p0, tmp_path), _render(p1, tmp_path)
    except FileNotFoundError as e:
        _skip_without_font(e)
    assert r0 == r1
    out = str(tmp_path / "o.mp4")
    assert p0.render_key(out) == p1.render_key(out)
    # 行は違う（名札がある方は明示の ID）が、内容の署名は同じ
    s0 = [r["sig"] for r in _rows(p0)]
    s1 = [r["sig"] for r in _rows(p1)]
    assert s0 == s1
    assert [r["id"] for r in _rows(p1)] == ["背景", "s1/図/字幕", "s1/図/image#1", "図の列",
                                            "image#2"]


def test_sig_does_not_change_when_checkpoint_bakes_the_object(tmp_path):
    """sig は焼く前の値（_audio_source・_pre_checkpoint_ops）で作る（policy は op の指紋に入らない）"""
    baked = _layer(tmp_path / "baked", "l.py", f"Object({IMG!r}).time(1) <= fade(lambda u: u)\n")
    live = _layer(tmp_path / "live", "l.py", f"Object({IMG!r}).time(1) <= -fade(lambda u: u)\n")
    p0, p1 = _project(baked), _project(live)
    _render(p0, tmp_path)
    _render(p1, tmp_path)
    obj = next(o for o in p0.objects if isinstance(o, Object))
    assert obj._pre_checkpoint_ops is not None and "__cache__" in str(obj.source)
    (r0,), (r1,) = _rows(p0), _rows(p1)
    assert r0["sig"] == r1["sig"] and r0["kind"] == r1["kind"] == "image"


def test_web_object_kind_survives_source_swap(tmp_path):
    """web Object は dry_run で source が webm へ差し替わっても、種類 web・同じ sig のまま"""
    html = tmp_path / "page.html"
    html.write_bytes(b"<script>function renderFrame(s){}</script>")
    body = f"Object({html.as_posix()!r}, duration=1.0, size=(320, 180))\n"
    p = _project(_layer(tmp_path, "w.py", body))
    p._begin_render_pass(dry_run=True)
    p._resolve_plan_duration()
    before = _rows(p)
    _render(p, tmp_path)
    after = _rows(p)
    web = next(o for o in p.objects if isinstance(o, Object))
    assert web.media_type == "video"            # 差し替わっている
    assert [(r["id"], r["kind"], r["sig"]) for r in after] == \
        [(r["id"], r["kind"], r["sig"]) for r in before] == [("web#1", "web", before[0]["sig"])]


@needs_ffprobe
def test_sig_is_the_same_each_build_and_place_with_duck_under(tmp_path):
    """duck_under の相手（Object）と、相手に付けた Expr の op があっても、sig は組むたびに同じで、
    プロジェクトを別の場所へ動かしても同じ（相手は「種類:素材の署名」、Expr は to_ffmpeg で書く）。

    鍵の _op_fingerprint_str は params を repr で書くので、そのままでは Object.__repr__ の素材の
    絶対パスと、Expr の repr のアドレスが sig に入っていた。
    """
    def rows_of(folder):
        folder.mkdir(parents=True, exist_ok=True)
        voice = folder / "voice.mp3"
        shutil.copyfile(BGM, voice)            # 素材もプロジェクトと一緒に動く
        body = (f"voice = Object({voice.as_posix()!r}).time(2)\n"
                "voice <= avolume(lambda u: 1 - 0.5 * u)\n"
                f"bgm = Object({BGM!r}).time(2)\n"
                "bgm <= duck_under(voice)\n")
        p = _project(_layer(folder, "duck.py", body))
        _render(p, tmp_path)
        return _rows(p)

    first = rows_of(tmp_path / "one")
    again = rows_of(tmp_path / "one")
    moved = rows_of(tmp_path / "two" / "deeper")
    assert first == again == moved
    assert [r["id"] for r in first] == ["audio#1", "audio#2"]
    # 相手の素材は sig に入る（相手を別の素材にすれば変わる）
    folder = tmp_path / "other"
    folder.mkdir()
    body = (f"voice = Object({SE!r}).time(2)\n"
            "voice <= avolume(lambda u: 1 - 0.5 * u)\n"
            f"bgm = Object({BGM!r}).time(2)\n"
            "bgm <= duck_under(voice)\n")
    p = _project(_layer(folder, "duck.py", body))
    _render(p, tmp_path)
    assert _rows(p)[1]["sig"] != first[1]["sig"]


def test_op_sig_keeps_the_key_text_for_plain_params():
    """変わりうる値の無い op の署名は、鍵の _op_fingerprint_str そのもの（同じ書き方）"""
    from scriptvedit import duck_under, fade, move
    from scriptvedit.cache import _op_fingerprint_str
    Project()
    for op in (fade(lambda u: u), move(x=0.25, y=lambda u: u, anchor="topleft")):
        assert nametags._op_sig(op) == _op_fingerprint_str(op)
    voice = Object(BGM).time(1)
    voice <= sv.avolume(lambda u: 0.5 + 0.5 * u)
    duck = duck_under(voice)
    text = nametags._op_sig(duck)
    assert "Object(audio:ffp=" in text and " at 0x" not in text and BGM not in text


@needs_ffprobe
def test_rows_duration_is_the_render_duration(tmp_path):
    """行の duration はレンダが使う尺（Project._resolve_obj_duration）。time() の無い動画は素材の長さ、
    絵の列は生成の尺、静止画は既定の 5 秒。現在の Project が別でも（無くても）同じ値"""
    vid = asset("video/clip_with_audio.mp4").replace("\\", "/")
    body = (f"Object({vid!r})\n"
            f"Object({IMG!r}).time(1)\n"
            f"stills([({IMG!r}, 0.5), ({IMG!r}, 0.7)])\n"
            f"Object({STAR!r})\n")
    p = _project(_layer(tmp_path, "d.py", body))
    _render(p, tmp_path)
    objs = [o for o in p.objects if isinstance(o, Object)]
    rows = _rows(p)
    assert [r["duration"] for r in rows] == [p._resolve_obj_duration(o) for o in objs]
    assert rows[0]["duration"] == pytest.approx(5.545, abs=0.01)
    assert [r["duration"] for r in rows[1:]] == [1, pytest.approx(1.2), 5]
    activate(None)          # length() の probe は行の Project で行う
    assert _rows(p) == rows
    assert current_project() is None


# =============================================================================
# 消費された Object の名札
# =============================================================================

@needs_ffprobe
def test_tag_on_audio_consumed_by_audio_sequence(tmp_path):
    """audio_sequence に消費された音声の名札も「ID.start」「ID.end」を張る。値は Cue の y.start /
    y.end と同じ（連結の開始 + 連結の中の位置）で、別のレイヤーから引ける"""
    la = _layer(tmp_path, "seq.py", (
        f"x = Object({BGM!r}).time(1.0)\n"
        f"y = Object({SE!r}).time(0.3).tag('A')\n"
        "seq = audio_sequence(x, y, crossfade=0.1)\n"
        "seq @ 2.0\n"
        f"Object({IMG!r}).show(0.5) @ y.start\n"           # 同じレイヤーの Cue（M1）
        f"Object({IMG!r}).show(0.5) @ y.end\n"
    ))
    lb = _layer(tmp_path, "other.py", (
        f"Object({DOTS!r}).show(0.5) @ cue('A.start')\n"
        f"Object({STAR!r}).show(0.5) @ 'A.end'\n"
    ))
    p = _project(la, lb)
    _render(p, tmp_path)
    by_cue = [o.start_time for o in p.objects
              if isinstance(o, Object) and str(o.source).replace("\\", "/") == IMG]
    by_name = [o.start_time for o in p.objects if isinstance(o, Object)
               and str(o.source).replace("\\", "/") in (DOTS, STAR)]
    assert by_name == by_cue == [p._anchors["A.start"], p._anchors["A.end"]]
    assert p._anchors["A.start"] > 2.0
    assert p._anchors["A.end"] == pytest.approx(p._anchors["A.start"] + 0.3, abs=1e-9)
    # 消費された音声はタイムラインに無いので行は無い（連結の Object の行がある）
    assert "A" not in [r["id"] for r in _rows(p)]


# =============================================================================
# 部品の表
# =============================================================================

def test_part_table_and_rows(tmp_path):
    """obj._parts は T4 の引数名そのままの dict。行の部品の ID は「行の ID:name」"""
    body = (
        f"col = Object({IMG!r}).time(3).tag('図の列')\n"
        "col.part('1-03/表', (120, 200, 900, 640), at=1, until=2.5, text='出典', size=30,\n"
        "         spoken=False, skim=True, block='A')\n"
        "col.part('全面')\n"
        f"Object({DOTS!r}).time(1).part('点', (0, 0, 10, 10))\n"
    )
    p = _project(_layer(tmp_path, "pt.py", body))
    _render(p, tmp_path)
    col = next(o for o in p.objects if isinstance(o, Object) and o._tag == "図の列")
    assert col._parts == [
        {"name": "1-03/表", "rect": (120, 200, 900, 640), "at": 1.0, "until": 2.5, "text": "出典",
         "size": 30, "spoken": False, "skim": True, "info": {"block": "A"}},
        {"name": "全面", "rect": None, "at": None, "until": None, "text": None,
         "size": None, "spoken": None, "skim": False, "info": {}}]
    rows = _by_id(_rows(p))
    assert [pt["id"] for pt in rows["図の列"]["parts"]] == ["図の列:1-03/表", "図の列:全面"]
    assert rows["図の列"]["parts"][0]["rect"] == [120, 200, 900, 640]
    assert rows["image#2"]["parts"][0]["id"] == "image#2:点"


# =============================================================================
# 絶対パスを出さない・site の相対
# =============================================================================

def test_rows_have_no_absolute_paths(tmp_path):
    """site はレイヤーのフォルダからの相対（中のフォルダはパス、外は basename）。絶対パスは出ない"""
    (tmp_path / "proj" / "sub").mkdir(parents=True)
    (tmp_path / "other").mkdir()
    helper_in = tmp_path / "proj" / "sub" / "helper.py"
    helper_in.write_text("from scriptvedit import Object\n\ndef make(src):\n"
                         "    return Object(src).time(1)\n", encoding="utf-8")
    helper_out = tmp_path / "other" / "far.py"
    helper_out.write_text("from scriptvedit import Object\n\ndef make(src):\n"
                          "    return Object(src).time(1)\n", encoding="utf-8")
    load = ("import importlib.util as _u\n"
            "def _load(name, path):\n"
            "    spec = _u.spec_from_file_location(name, path)\n"
            "    m = _u.module_from_spec(spec)\n"
            "    spec.loader.exec_module(m)\n"
            "    return m\n")
    body = (load +
            f"_load('nt_in', {helper_in.as_posix()!r}).make({IMG!r})\n"
            f"_load('nt_out', {helper_out.as_posix()!r}).make({DOTS!r})\n"
            f"Object({STAR!r}).time(1)\n")
    p = _project(_layer(tmp_path / "proj", "main_layer.py", body))
    _render(p, tmp_path)
    sites = [r["site"] for r in _rows(p)]
    assert sites == ["sub/helper.py:4", "far.py:4", "main_layer.py:10"]
    text = json.dumps(_rows(p), ensure_ascii=False)
    for absolute in (str(tmp_path), tmp_path.as_posix(), os.getcwd(),
                     os.getcwd().replace("\\", "/")):
        assert absolute not in text
    assert not re.search(r"[A-Za-z]:[\\/]", text)


# =============================================================================
# レイヤーキャッシュの再生
# =============================================================================

def _fake_cache_writer(cmd, cache_path, **kwargs):
    """ffmpeg の代わりに空の成果物を置く（dry_run の経路は中身を読まない）"""
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    with open(cache_path, "wb") as f:
        f.write(b"")


def _make_cache(p, spec_index, monkeypatch, tmp_path):
    import scriptvedit.project as svp
    _render(p, tmp_path)
    monkeypatch.setattr(svp, "_run_ffmpeg_to_cache", _fake_cache_writer)
    p._render_layer_to_cache(spec_index)
    return p._layer_cache_paths_for(p._layer_specs[spec_index])


def _remove(*paths):
    for path in paths:
        try:
            os.remove(path)
        except OSError:
            pass


def test_layer_cache_replay_gives_the_same_rows(tmp_path, monkeypatch):
    """cache='make' のメタに行を控え、再生（use / auto）でも同じ行（自動の葉の数え方も）が出る"""
    la = _layer(tmp_path, "cached.py", (
        f"Object({IMG!r}).time(1)\n"                                   # image#1
        "with scene('s', 2, info={'src': 'c.md:1'}):\n"
        f"    Object({DOTS!r}).time(1).tag('x', k=1).part('表', (1, 2, 30, 40), at=0.5)\n"
        f"    Object({STAR!r}).time(1)\n"                              # s/image#2（x が 1 番目）
        f"Object({DOTS!r})\n"                                         # image#2（time なし。尺は 5 秒）
    ))
    lb = _layer(tmp_path, "live.py", (
        f"Object({STAR!r}).show(0.5) @ cue('s/x.end')\n"               # image#3（またいで数える）
        f"Object({IMG!r}).time(1)\n"                                   # image#4
    ))
    p = _project(la, lb, cache={0: "make"})
    paths = _make_cache(p, 0, monkeypatch, tmp_path)
    try:
        live_rows = _rows(p)
        assert [r["id"] for r in live_rows] == [
            "image#1", "s/x", "s/image#2", "image#2", "image#3", "image#4"]
        # 尺はレンダが使う値（time の無い静止画は既定の 5 秒）
        assert [r["duration"] for r in live_rows] == [1, 1, 1, 5, 0.5, 1]
        # 外部アンカーの控えは、名札のアンカー名（Cue の名前）も拾う
        assert p._layer_external_anchors[p._layer_specs[1]["filename"]] == {"s/x.end": 2}
        with open(paths[1], encoding="utf-8") as f:
            meta = json.load(f)
        assert [r["id"] for r in meta["nametags"]] == [None, "s/x", None, None]
        assert meta["nametags"][1]["start"] == 1 and meta["nametags"][1]["duration"] == 1
        assert meta["nametags"][3]["duration"] == 5   # time() の無い静止画もレンダの尺を控える
        assert meta["anchors"]["s/x.end"] == 2
        for mode in ("use", "auto"):
            p2 = _project(la, lb, cache={0: mode})
            _render(p2, tmp_path)
            assert [o for o in p2.objects if isinstance(o, Object)][0].source == paths[0]
            assert _rows(p2) == live_rows, mode
    finally:
        _remove(*paths)


def test_object_rows_lead_back_to_objects(tmp_path, monkeypatch):
    """object_rows は行と Object の組。実行したレイヤーは行の Object、再生したレイヤーは再生の Object"""
    la = _layer(tmp_path, "cached.py", (f"Object({IMG!r}).time(1).tag('a')\n"
                                        f"Object({DOTS!r}).time(1)\n"))
    lb = _layer(tmp_path, "live.py", f"Object({STAR!r}).time(1)\n")
    p = _project(la, lb, cache={0: "make"})
    paths = _make_cache(p, 0, monkeypatch, tmp_path)
    try:
        live = nametags.object_rows(p)
        objs = [o for o in p.objects if isinstance(o, Object)]
        assert [(o, rep) for o, rep, _row in live] == [(o, None) for o in objs]
        assert [row["id"] for *_x, row in live] == ["a", "image#2", "image#3"]
        assert [row for *_x, row in live] == _rows(p)
        p2 = _project(la, lb, cache={0: "use"})
        _render(p2, tmp_path)
        replayed = nametags.object_rows(p2)
        cached_obj, star = [o for o in p2.objects if isinstance(o, Object)]
        assert [(o, rep) for o, rep, _row in replayed] == [
            (None, cached_obj), (None, cached_obj), (star, None)]
        assert [row for *_x, row in replayed] == [row for *_x, row in live]
    finally:
        _remove(*paths)


def test_old_meta_without_nametags_replays_without_rows(tmp_path, monkeypatch):
    """名札の控えの無い古いメタ（base M2 より前）も再生でき、そのレイヤーの行は出さない"""
    la = _layer(tmp_path, "old.py", f"Object({IMG!r}).time(1).tag('a')\n")
    lb = _layer(tmp_path, "live.py", f"Object({DOTS!r}).time(1)\n")
    p = _project(la, lb, cache={0: "make"})
    paths = _make_cache(p, 0, monkeypatch, tmp_path)
    try:
        with open(paths[1], encoding="utf-8") as f:
            meta = json.load(f)
        for key in ("nametags", "cues"):
            meta.pop(key)
        with open(paths[1], "w", encoding="utf-8") as f:
            json.dump(meta, f)
        p2 = _project(la, lb, cache={0: "auto"})
        _render(p2, tmp_path)
        assert [o.source for o in p2.objects if isinstance(o, Object)][0] == paths[0]
        # 古いメタのレイヤーの Object は数に入らないので、後ろの自動の ID がずれる（実行したときは
        # image#2。cache='make' で作り直すと戻る）
        assert [r["id"] for r in _rows(p)] == ["a", "image#2"]
        assert [r["id"] for r in _rows(p2)] == ["image#1"]
    finally:
        _remove(*paths)


@pytest.mark.filterwarnings("ignore:レイヤーキャッシュ")
def test_cue_approx_is_reported_for_replayed_layer(tmp_path, monkeypatch):
    """キャッシュから再生したレイヤーの語も p.audit() の cue-approx に出る（メタの語の控えから）"""
    import shutil
    import urllib.request
    if shutil.which("ffprobe") is None:
        pytest.skip("ffprobe が無い環境（ffmpeg の同梱）")
    from test_cue import _TextEngine, _new_process
    eng = _TextEngine()
    monkeypatch.setattr(urllib.request, "urlopen", eng.urlopen)
    _new_process(monkeypatch)
    cache = tmp_path / "tts"
    la = _layer(tmp_path, "approx.py", (
        f"say = narrate('あい、金銀はう。', backend='voicevox', speaker=3, cache_dir={str(cache)!r}, "
        "subtitle=False)\n"
        f"Object({IMG!r}).show(0.3) @ say.at('銀')\n"
        f"Object({DOTS!r}).show(0.3) @ say.at('い')\n"
    ))
    lb = _layer(tmp_path, "other.py", f"Object({STAR!r}).time(1)\n")
    p = _project(la, lb, cache={0: "make"})
    paths = _make_cache(p, 0, monkeypatch, tmp_path)
    try:
        live = [f for f in p.audit(quiet=True) if f["code"] == "cue-approx"]
        assert len(live) == 1 and "'銀'" in live[0]["message"]
        with open(paths[1], encoding="utf-8") as f:
            cues = json.load(f)["cues"]
        assert [(c["word"], c["precision"] == "approx") for c in cues] == [("銀", True), ("い", False)]
        assert cues[0]["owner"] is not None
        live_cues = nametags.cues(p)
        voice = next(r["id"] for r in _rows(p) if r["kind"] == "audio")
        assert [(c["ref"], c["word"]) for c in live_cues] == [(voice, "銀"), (voice, "い")]
        assert live_cues[0]["precision"] == "approx" != live_cues[1]["precision"]
        p2 = _project(la, lb, cache={0: "use"})
        _render(p2, tmp_path)
        assert not p2._word_cues                       # 再生したレイヤーは実行していない
        replayed = [f for f in p2.audit(quiet=True) if f["code"] == "cue-approx"]
        assert replayed == live
        # 再生の語の持ち主は、そのレイヤーの行の ID に引ける（実行したときと同じ記録）
        assert nametags.cues(p2) == live_cues
    finally:
        _remove(*paths)


# =============================================================================
# describe
# =============================================================================

def test_describe_lists_tag_and_part():
    """describe に cue・tag（factory）・Object.tag・Object.part と scene(info=) が載る"""
    m = describe()
    factories = {e["name"]: e for e in m["factories"]}
    methods = {e["name"]: e for e in m["object_methods"]}
    assert "cue" in factories
    assert factories["tag"]["signature"] == "tag(name, **info)"
    assert factories["tag"]["category"] == "名札・部品"
    assert methods["Object.tag"]["signature"] == "Object.tag(self, name, **info)"
    part = methods["Object.part"]
    assert set(part["params"]) == {"name", "rect", "at", "until", "text", "size", "spoken", "skim"}
    assert all(meta.get("desc") for meta in part["params"].values())
    assert "info" in factories["scene"]["params"]
    assert any(c["id"] == "tag_unique_in_context" for c in m["constraints"])
