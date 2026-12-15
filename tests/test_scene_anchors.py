# -*- coding: utf-8 -*-
"""場面のアンカー（base M3）: 場面の頭と終わりは「ID.start」「ID.end」、duration の省略はコマの格子まで。

- 背景と語りの2レイヤーを場面のアンカー（'名前.start' / '名前.end' と scene.start / scene.end の Cue）で
  合わせ、30 場面でずれない（解いた秒が、レイヤーの外で数えた期待値と同じ）。
- scene の duration の省略は、場面の終わり（順次カーソル）を µs へ丸めて次のコマの格子へ切り上げた所まで
  詰める。明示の duration と場面の頭は動かさない。
- 場面の名前は名札の ID と同じ名前空間（同じ文脈の名札の葉と重なれば ValueError）。
"""
import math
from fractions import Fraction

import pytest

from scriptvedit import Object, Project, asset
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


IMG = asset("images/shape_badge.png").replace("\\", "/")
DOTS = asset("images/shape_dots.png").replace("\\", "/")
STAR = asset("images/shape_starburst.png").replace("\\", "/")


def _layer(tmp_path, name, body):
    path = tmp_path / name
    path.write_text("from scriptvedit import *\n" + body, encoding="utf-8")
    return str(path)


def _project(*layers, fps=30):
    p = Project()
    p.configure(width=320, height=180, fps=fps, background_color="black")
    for i, path in enumerate(layers):
        p.layer(path, priority=i)
    return p


def _render(p, tmp_path):
    return p.render(str(tmp_path / "o.mp4"), dry_run=True)


def _by_source(p, src):
    return [o for o in p.objects if isinstance(o, Object)
            and str(o.source).replace("\\", "/") == src]


def _grid_end(t, fps):
    """期待値: t を µs へ丸め、次のコマの格子へ切り上げた秒（project._scene_grid_end と独立に数える）"""
    us = round(Fraction(t) * 1000000)
    n = math.ceil(Fraction(us, 1000000) * Fraction(fps))
    return n / Fraction(fps)


# 30 場面の中身の尺（端数を含む）と、明示の duration（None は省略＝格子まで）
_N = 30
_CONTENT = [round(0.8 + (i % 7) * 0.37 + (i % 3) * 0.013, 3) for i in range(_N)]
_DURATION = [None if i % 2 == 0 else round(_CONTENT[i] + 0.25 + (i % 4) * 0.1, 3)
             for i in range(_N)]


def _expected_scene_times(fps):
    """レイヤーの外で数えた場面の (頭, 終わり) の列（Fraction）"""
    out, t = [], Fraction(0)
    for c, d in zip(_CONTENT, _DURATION):
        start = t
        end = _grid_end(start + Fraction(str(c)), fps) if d is None else start + Fraction(str(d))
        out.append((start, end))
        t = end
    return out


def test_two_layers_aligned_by_scene_anchors_over_30_scenes(tmp_path):
    """背景（場面）と語り（別のレイヤー）を場面のアンカーで合わせ、30 場面でずれない"""
    bg = []
    for i, (c, d) in enumerate(zip(_CONTENT, _DURATION)):
        dur = "" if d is None else f", {d}"
        bg.append(f"with scene('s{i}'{dur}) as sc:\n"
                  f"    Object({IMG!r}).time({c})\n"
                  # 同じレイヤーの中は scene.start / scene.end の Cue で
                  f"    Object({STAR!r}).show(0.1) @ (sc.end - 0.1)\n"
                  f"    Object({STAR!r}).show(0.1) @ sc.at(0.05)\n")
    say = []
    for i in range(_N):
        # 別のレイヤーは名前（'名前.start' / '名前.end'）と cue('名前') で
        say.append(f"Object({DOTS!r}).show_until(cue('s{i}.end') - 0.2) @ 's{i}.start'\n")
    p = _project(_layer(tmp_path, "bg.py", "".join(bg)), _layer(tmp_path, "say.py", "".join(say)))
    _render(p, tmp_path)

    expected = _expected_scene_times(30)
    for i, (start, end) in enumerate(expected):
        got_start, got_end = p._anchors[f"s{i}.start"], p._anchors[f"s{i}.end"]
        assert got_start == pytest.approx(float(start), abs=1e-9), (i, got_start, start)
        assert got_end == pytest.approx(float(end), abs=1e-9), (i, got_end, end)
        if _DURATION[i] is None:
            # 省略の場面の終わり（＝次の場面の頭）はコマの格子に乗る（float の誤差なし）
            assert got_end == float(end), (i, got_end, end)
    # 語りは場面の頭から、場面の終わりの 0.2 秒前まで（名前で引いた秒そのもの）
    lines = _by_source(p, DOTS)
    assert len(lines) == _N
    for i, o in enumerate(lines):
        assert o.start_time == p._anchors[f"s{i}.start"], i
        assert o.start_time + o.duration == pytest.approx(p._anchors[f"s{i}.end"] - 0.2, abs=1e-9), i
    # 背景の印は scene.end - 0.1 と scene.at(0.05)（同じアンカーを Cue で引く）
    marks = _by_source(p, STAR)
    for i in range(_N):
        assert marks[2 * i].start_time == pytest.approx(p._anchors[f"s{i}.end"] - 0.1, abs=1e-9)
        assert marks[2 * i + 1].start_time == pytest.approx(p._anchors[f"s{i}.start"] + 0.05,
                                                           abs=1e-9)
    # 場面の Cue の repr は場面のアンカー名
    assert [repr(s.start) for s in p._scenes[:2]] == ["s0.start+0.000000", "s1.start+0.000000"]
    assert repr(p._scenes[0].end) == "s0.end+0.000000"
    # 総尺は最後の場面の終わり
    assert p._calc_total_duration() == pytest.approx(float(expected[-1][1]), abs=1e-9)


@pytest.mark.parametrize("fps,content,want", [
    # 場面の頭は 0.5 秒。want は場面の終わり（＝頭 + 中身を格子へ切り上げた所）
    (30, 1.01, Fraction(46, 30)),          # 1.51 秒 = 45.3 コマ → 46 コマ目へ切り上げ
    (30, 1.0, Fraction(3, 2)),             # 格子に乗っていれば詰めない
    (30, 1.0000001, Fraction(3, 2)),       # µs へ丸めると格子（1.5 秒）
    (30, 1.0000006, Fraction(46, 30)),     # µs へ丸めても格子の外 → 次のコマ
    (24, 0.5, Fraction(1)),
    (29.97, 1.0, Fraction(45 * 100, 2997)),  # 29.97 は 2997/100 として数える（44.955 → 45 コマ）
])
def test_scene_duration_omitted_snaps_to_frame_grid(tmp_path, fps, content, want):
    """duration の省略は、場面の終わりを µs へ丸めて次のコマの格子へ切り上げた所まで詰める"""
    body = (f"Object({IMG!r}).time(0.5)\n"                      # 場面の頭は 0.5 秒（動かさない）
            "with scene('a'):\n"
            f"    Object({DOTS!r}).time({content})\n"
            f"Object({STAR!r}).time(1)\n")
    p = _project(_layer(tmp_path, "grid.py", body), fps=fps)
    _render(p, tmp_path)
    assert p._anchors["a.start"] == 0.5
    assert p._anchors["a.end"] == float(want)
    # 場面の後の Object は詰めた所から
    assert _by_source(p, STAR)[0].start_time == p._anchors["a.end"]


def test_scene_explicit_duration_is_not_snapped(tmp_path):
    """明示の duration は格子へ寄せない（場面の頭も動かさない）"""
    body = (f"Object({IMG!r}).time(0.51)\n"
            "with scene('a', 1.01):\n"
            f"    Object({DOTS!r}).time(0.3)\n"
            f"Object({STAR!r}).time(1)\n")
    p = _project(_layer(tmp_path, "explicit.py", body))
    _render(p, tmp_path)
    assert p._anchors["a.start"] == 0.51
    assert p._anchors["a.end"] == pytest.approx(1.52, abs=1e-12)
    assert _by_source(p, STAR)[0].start_time == pytest.approx(1.52, abs=1e-12)


def test_scene_duration_omitted_keeps_until_and_auto_lengths(tmp_path):
    """省略の場面の終わりは、until で伸ばした中身の尺が決まった後のカーソルから決まる"""
    body = ("anchor('t', at=1.234)\n"
            "with scene('a'):\n"
            f"    Object({DOTS!r}).until('t')\n"
            f"Object({STAR!r}).time(1)\n")
    p = _project(_layer(tmp_path, "until.py", body))
    _render(p, tmp_path)
    assert p._anchors["a.end"] == float(Fraction(38, 30))       # 1.234 → 37.02 コマ → 38 コマ目


@pytest.mark.parametrize("body", [
    # 場面の後に、同じ文脈で同じ葉の名札
    "with scene('s', 1):\n    Object({img!r}).time(1)\nObject({dots!r}).time(1).tag('s')\n",
    # 名札の後に、同じ名前の場面
    "Object({dots!r}).time(1).tag('s')\nwith scene('s', 1):\n    Object({img!r}).time(1)\n",
    # with tag の中の場面と、同じ文脈の名札
    "with tag('t'):\n    with scene('s', 1):\n        Object({img!r}).time(1)\n"
    "    Object({dots!r}).time(1).tag('s')\n",
], ids=["scene_then_tag", "tag_then_scene", "in_tag_context"])
def test_scene_name_collides_with_tag_leaf(tmp_path, body):
    """場面の名前と同じ文脈の名札の葉は同じ名前空間なので ValueError"""
    p = _project(_layer(tmp_path, "clash.py", body.format(img=IMG, dots=DOTS)))
    with pytest.raises(ValueError, match="名札 '(t/)?s' は.*既に使われています"):
        _render(p, tmp_path)


def test_scene_and_tag_in_different_contexts_coexist(tmp_path):
    """文脈が違えば同じ名前を使える（場面 s の中の名札 s は 's/s'）。場面の ID は文脈つき"""
    body = ("with scene('s', 2):\n"
            f"    Object({IMG!r}).time(1).tag('s')\n"
            "with tag('t'):\n"
            "    with scene('u', 1):\n"
            f"        Object({DOTS!r}).time(1)\n"
            f"Object({STAR!r}).show(0.5) @ 't/u.start'\n")
    p = _project(_layer(tmp_path, "ctx.py", body))
    _render(p, tmp_path)
    assert p._anchors["s.start"] == 0 and p._anchors["s.end"] == 2
    assert p._anchors["s/s.start"] == 0 and p._anchors["s/s.end"] == 1
    assert p._anchors["t/u.start"] == 2 and p._anchors["t/u.end"] == 3
    assert _by_source(p, STAR)[0].start_time == 2
    assert repr(p._scenes[1].end) == "t/u.end+0.000000"
