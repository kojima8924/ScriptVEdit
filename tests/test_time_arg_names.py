# -*- coding: utf-8 -*-
"""時刻の引数の名前の決まり（CLAUDE.md §7・describe の constraints time_arg_names /
zoom_land）のテスト。

固定すること:
  - validate._require_span（at・land・dur から動きの区間 (at, dur) を決める1か所の規則）:
    at だけ → [at, at+dur]、land だけ → [land−dur, land]、両方 → dur = land − at
    （dur を None 以外で渡して食い違えば ValueError）。dur が None なら default_dur。
    land − dur が負・land が at より前・at と land の両方が None は ValueError。返す値は
    float（-0.0 は 0.0）。書いた値は丸めない（コマの時刻ちょうどの値を動かさない）。land から
    引いて求めた値は引き算の誤差を取り、小数 9 けた以内で書いた区間はどの書き方でも同じ値
  - 図の出来事の時刻は at、globe.spin は (at, until)、終端 Effect の時間指定は at・dur、
    freeze_frame(at, dur)、chart の今の値の札は series(readout=)。古い名前（t・t0・t1・
    delay・duration・tag）は必ずエラーで止まる（受けて置き換える分岐は無い）。**kwargs で
    受ける終端 Effect は未知のキーとして弾く（morph の依存が無い環境でも）
  - 書く名前を変えても鍵に入るキーは同じ（終端 Effect の Effect.params は delay / duration）
  - describe の文字列（例・notes など）・文書・本体のソース・プラグインの例・tests/layers に、
    改名前の keyword で書いた呼び出しが無い（行をまたぐ呼び出しも見る）
"""
import math
import os
import re
import sys
import warnings
from decimal import Decimal

import pytest

import scriptvedit as sv
from scriptvedit.context import _exec_stack, activate, current_project
from scriptvedit.validate import _require_span


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """各テストを tmp_path で動かす（Project は空から始める）"""
    old_current = current_project()
    old_stack = list(_exec_stack)
    activate(None)
    _exec_stack[:] = []
    monkeypatch.chdir(tmp_path)
    try:
        yield
    finally:
        activate(old_current)
        _exec_stack[:] = old_stack


# --- validate._require_span ---------------------------------------------------------

def test_require_span_at_only_and_land_only():
    assert _require_span("f", 2, None, 1, 0.5) == (2.0, 1.0)          # at だけ → [at, at+dur]
    assert _require_span("f", 2, None, None, 0.5) == (2.0, 0.5)       # dur 省略は既定
    assert _require_span("f", None, 3, 1, 0.5) == (2.0, 1.0)          # land だけ → [land−dur, land]
    assert _require_span("f", None, 3, None, 0.5) == (2.5, 0.5)
    assert _require_span("f", None, 1, 1, 0.5) == (0.0, 1.0)          # 始まりがちょうど 0
    # land から求めた始まりは引き算の誤差を取る（land=3.3, dur=1.1 と at=2.2 が同じ値）
    assert _require_span("f", None, 3.3, 1.1, 1.0) == _require_span("f", 2.2, None, 1.1, 1.0)
    # 返す値は float（int で書いても鍵が割れない）。at だけで既定の長さを使う経路も同じ
    for args in ((None, 3, 1, 0.5), (2, None, None, 1), (2, None, 1, 0.5), (1, 3, None, 1)):
        at, dur = _require_span("f", *args)
        assert type(at) is float and type(dur) is float, args
    assert _require_span("f", 2, None, None, None) == (2.0, None)   # 長さが決まらなければ None
    # -0.0 は 0.0 にそろえる（land − dur・land − at が浮動小数の誤差で -0.0 になる所）
    at, dur = _require_span("f", None, 0.3, 0.1 + 0.2, 1.0)
    assert at == 0.0 and math.copysign(1.0, at) == 1.0
    at, dur = _require_span("f", 0.1 + 0.2, 0.3, None, 1.0)
    assert dur == 0.0 and math.copysign(1.0, dur) == 1.0
    at, dur = _require_span("f", -0.0, None, -0.0, 1.0)
    assert math.copysign(1.0, at) == 1.0 and math.copysign(1.0, dur) == 1.0
    # 同じ区間はどの書き方でも同じ値（repr まで同じ。Effect.params の鍵が割れない）
    forms = [_require_span("f", 2, None, 1, 0.5), _require_span("f", None, 3, 1, 0.5),
             _require_span("f", 2, 3, None, 0.5), _require_span("f", 2, None, None, 1)]
    assert len({repr(f) for f in forms}) == 1, forms


def test_require_span_decimal_forms_agree():
    """小数 9 けた以内で書いた区間は、どの書き方でも同じ値（repr まで同じ。鍵が割れない）。
    land から引いて求めた値の引き算の誤差（3.3 − 1.1 = 2.1999999999999997 など）を取る。
    land を小数で書いても、at + dur と float で足して作っても同じ"""
    cases = [("2.2", "1.1"), ("0.1", "0.2"), ("1.25", "0.05"), ("12.345678", "0.000321"),
             ("3599.9", "0.1"), ("0.000000001", "0.000000002"), ("7", "0.123456789"),
             ("35999.999999999", "3599.123456789"), ("0", "0.3")]
    for a, d in cases:
        at, dur = float(a), float(d)
        for land in (float(Decimal(a) + Decimal(d)), at + dur):
            forms = [_require_span("f", at, None, dur, 1.0),           # at と dur
                     _require_span("f", None, land, dur, 1.0),         # land と dur
                     _require_span("f", at, land, None, 1.0),          # at と land
                     _require_span("f", at, land, dur, 1.0),           # 3つとも（食い違わない）
                     _require_span("f", at, None, None, dur)]          # at と既定の長さ
            assert len({repr(f) for f in forms}) == 1, (a, d, land, forms)
            assert forms[0] == (at, dur), (a, d, forms)


def test_require_span_keeps_written_values():
    """書いた値（at・dur・既定の長さ）は丸めない。コマの時刻ちょうどの値（30fps の 2/30 秒）を
    小数 9 けたへ丸めるとコマの時刻より後（0.066666667）になり、dur=0 のカットを「at のコマから
    後」で分ける口では1コマ遅れる。land だけで書いた dur=0 の区間も、land のコマのまま"""
    for fps in (24, 30, 60):
        for k in (1, 2, 7, 20, 299, 1801):
            frame = k / fps                                   # k コマ目の時刻（float）
            assert _require_span("f", frame, None, 0, 1.0) == (frame, 0.0)
            assert _require_span("f", None, frame, 0, 1.0) == (frame, 0.0)
            assert _require_span("f", frame, frame, None, 1.0) == (frame, 0.0)
            assert _require_span("f", frame, None, None, 5 / fps) == (frame, 5 / fps)
    # 小数で書き切れない値の land は、引いた値のまま（小数 9 けたへ丸めない）。at で書いた値とは
    # 引き算の誤差（1 ulp 程度）だけ違うことがある（docstring に書いた限り）
    at, dur = _require_span("f", None, 15 / 30, 5 / 30, 1.0)
    assert at == 15 / 30 - 5 / 30 and abs(at - 10 / 30) < 1e-15 and dur == 5 / 30
    at, dur = _require_span("f", 10 / 30, 15 / 30, None, 1.0)
    assert at == 10 / 30 and dur == 15 / 30 - 10 / 30


def test_require_span_both_at_and_land():
    assert _require_span("f", 1, 3, None, 0.5) == (1.0, 2.0)          # 両方 → dur = land − at
    assert _require_span("f", 1, 3, 2, 0.5) == (1.0, 2.0)             # 食い違わない dur はよい
    assert _require_span("f", 0.1, 0.3, 0.2, 1.0) == (0.1, 0.2)       # 浮動小数の誤差は許す
    assert _require_span("f", 2, 2, None, 1.0) == (2.0, 0.0)          # 0 秒の動き（呼ぶ側が検証）
    with pytest.raises(ValueError, match="食い違って"):
        _require_span("f", 1, 3, 1, 0.5)
    with pytest.raises(ValueError, match="land.*at.*より後"):
        _require_span("f", 3, 1, None, 0.5)


@pytest.mark.parametrize("args, match", [
    ((None, None, 1, 0.5), "at.*land"),                    # 両方 None は受けない
    ((None, 0.5, 1, 0.5), "負"),                           # land − dur が負
    ((None, 0.2, None, 0.5), "負"),                        # 既定の dur でも同じ
    ((None, 2, None, None), "dur"),                        # land だけで長さが決まらない
    ((-1, None, 1, 0.5), "at"),
    ((float("nan"), None, 1, 0.5), "at"),
    ((None, "3", 1, 0.5), "land"),
    ((None, 3, -1, 0.5), "dur"),
    ((True, None, 1, 0.5), "at"),
])
def test_require_span_errors(args, match):
    with pytest.raises(ValueError, match=match):
        _require_span("f", *args)


# --- 古い名前はエラーで止まる ----------------------------------------------------------

def _need_figures():
    pytest.importorskip("numpy", reason="numpy が無い環境")
    pytest.importorskip("cv2", reason="numpy・opencv が無い環境")
    pytest.importorskip("PIL", reason="Pillow が無い環境")


def _png(name="a.png", size=(32, 24), color=(255, 0, 0, 255)):
    from PIL import Image
    Image.new("RGBA", size, color).save(name)
    return os.path.abspath(name)


def _logo(name="logo.png"):
    """透明な地に赤い四角（glint の光が当たる画素がある絵）"""
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (48, 32), (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle([8, 6, 39, 25], fill=(200, 30, 30, 255))
    im.save(name)
    return os.path.abspath(name)


def _dry():
    p = sv.Project()
    p.configure(width=320, height=180, fps=30)
    activate(p)
    return p


def test_figure_methods_reject_t():
    """図の組み立て役のメソッドの時刻は at。t= は TypeError（黙って無視しない）"""
    _need_figures()
    _dry()
    a = sv.annotate(_png(), size=(64, 48))
    for name in ("box", "underline", "focus", "zoom"):
        with pytest.raises(TypeError, match="'t'"):
            getattr(a, name)((0, 0, 10, 10), t=0.5)
    g = sv.glint(_logo())
    for call in (lambda: g.sweep(t=0.5), lambda: g.enter(t=0.5), lambda: g.exit(t=0.5)):
        with pytest.raises(TypeError, match="'t'"):
            call()
    e = sv.globe(size=200, land=False)
    tokyo, sf = (35.7, 139.7), (37.8, -122.4)
    for call in (lambda: e.turn(t=0.5, to=tokyo), lambda: e.points([tokyo], t=0.5),
                 lambda: e.arc(sf, tokyo, t=0.5), lambda: e.ripple(tokyo, t=0.5),
                 lambda: e.label(tokyo, "東京", t=0.5)):
        with pytest.raises(TypeError, match="'t'"):
            call()
    with pytest.raises(TypeError, match="'t0'"):
        e.spin(t0=0, t1=1, deg_per_sec=1)
    f = sv.flow_graph({"a": {"pos": (40, 40)}, "b": {"pos": (200, 40)}}, [("a", "b")])
    for call in (lambda: f.send(t=0.5, path=["a", "b"]), lambda: f.broadcast(t=0.5, root="a"),
                 lambda: f.state(t=0.5, node="a", dim=0.5), lambda: f.cut(t=0.5, edge=("a", "b"))):
        with pytest.raises(TypeError, match="'t'"):
            call()
    with pytest.raises(TypeError, match="'t'"):
        sv.flow_tree([1, 3], t=0.5)
    s = sv.slots()
    s.row("r", 3)
    for call in (lambda: s.fill(t=0.5, row="r", count=2), lambda: s.read(t=0.5, row="r", index=1),
                 lambda: s.put(t=0.5, row="r", index=1, text="x"),
                 lambda: s.halt(t=0.5), lambda: s.to_str(t=0.5, row="r")):
        with pytest.raises(TypeError, match="'t'"):
            call()
    c = sv.chart()
    with pytest.raises(TypeError, match="'tag'"):
        c.series([(0, 1), (1, 2)], tag="{v}")


def test_figure_methods_accept_at_and_spin_until():
    """新しい名前で書けて、図の spec の中のキー（鍵に入る）は同じ"""
    _need_figures()
    _dry()
    a = sv.annotate(_png(), size=(64, 48))
    a.box((0, 0, 10, 10), at=0.5, dur=0.2)
    assert a._marks[0]["t"] == 0.5
    e = sv.globe(size=200, land=False)
    e.spin(at=0.5, until=1.5, deg_per_sec=1)
    assert e._events[-1] == {"kind": "spin", "t0": 0.5, "t1": 1.5, "dps": 1.0}
    with pytest.raises(ValueError, match="until"):
        e.spin(2.0, 1.8, 1)
    g = sv.flow_tree([1, 3], at=None)              # at=None は配らない
    assert g._log == []
    c = sv.chart()
    c.series([(0, 1), (1, 2)], readout="{v}")
    assert c._series[0]["tag"] == "{v}"            # 鍵の中のキーは tag のまま


def test_terminal_effects_reject_delay_and_duration():
    """終端 Effect の時間指定は at / dur。delay / duration は未知のキー（fly_to は TypeError）"""
    pytest.importorskip("numpy", reason="numpy が無い環境")
    pytest.importorskip("cv2", reason="numpy・opencv が無い環境")
    _dry()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for old in ({"delay": 0.5}, {"duration": 1.0}):
            with pytest.raises(ValueError, match="未知のパラメータ"):
                sv.morph_to(sv.Object(_png("b.png")), **old)
            with pytest.raises(ValueError, match="未知のパラメータ"):
                sv.explode_to(**old)
            with pytest.raises(ValueError, match="未知のパラメータ"):
                sv.assemble_from(sv.Object(_png("c.png")), **old)
            with pytest.raises(TypeError):
                sv.fly_to(sv.Object(_png("d.png")), **old)
        # 書く名前 at / dur は Effect.params のキー delay / duration に入る（鍵に入るのはキー）
        eff = sv.explode_to(at=0.5, dur=1.0)
        assert eff.params["delay"] == 0.5 and eff.params["duration"] == 1.0
        assert "at" not in eff.params and "dur" not in eff.params
        fly = sv.fly_to(sv.Object(_png("e.png")), at=0.25, dur=1)
        assert fly.params["delay"] == 0.25 and fly.params["duration"] == 1
    with pytest.raises(TypeError):
        sv.freeze_frame(1.0, duration=1.0)
    ff = sv.freeze_frame(at=1.0, dur=2)
    assert ff.params == {"at": 1.0, "duration": 2.0}


def test_terminal_effects_reject_delay_without_morph(monkeypatch):
    """morph の依存が無い（import できない）環境でも、delay / duration は Effect.params へ
    黙って入らず未知のキーで止まる（ほかのキーの検査はレンダのときに morph が行う）"""
    monkeypatch.setitem(sys.modules, "scriptvedit.morph", None)
    _dry()
    with pytest.raises(ValueError, match="未知のパラメータ \\['delay'\\]"):
        sv.explode_to(delay=0.5)
    with pytest.raises(ValueError, match="未知のパラメータ \\['duration'\\]"):
        sv.assemble_from(sv.Object("src.png"), duration=1.0)
    with pytest.raises(ValueError, match="未知のパラメータ \\['delay'\\]"):
        sv.morph_to(sv.Object("dst.png"), delay=0.5)
    # 方式のキー（speed など）を知らないので「有効なキー」の一覧は出さない
    # （at / dur だけが有効だと誤って案内しない）。時間の書き方だけを案内する
    with pytest.raises(ValueError) as e:
        sv.explode_to(speed=10, delay=0.5, duration=1.0)
    msg = str(e.value)
    assert "未知のパラメータ ['delay', 'duration']" in msg and "at / dur" in msg, msg
    assert "有効なキー" not in msg and "speed" not in msg, msg
    eff = sv.explode_to(at=0.5, speed=10)
    assert eff.params["delay"] == 0.5 and eff.params["speed"] == 10


# --- 文書・例・雛形に古い名前の呼び出しが残っていない ----------------------------------

# 改名した口 → 改名前の keyword（今は TypeError か未知のキーで止まる名前）
_OLD_KEYWORDS = {
    "morph_to": {"delay", "duration"}, "explode_to": {"delay", "duration"},
    "assemble_from": {"delay", "duration"}, "fly_to": {"delay", "duration"},
    "freeze_frame": {"duration"}, "series": {"tag"}, "spin": {"t0", "t1"}, "flow_tree": {"t"},
    # 図の組み立て役のメソッド（annotate・glint・globe・flow_graph / flow_tree・slots）の時刻
    **{name: {"t"} for name in (
        "box", "underline", "dim", "focus", "zoom",                 # annotate
        "sweep", "enter", "exit",                                   # glint
        "turn", "points", "arc", "ripple", "label",                 # globe
        "send", "broadcast", "state", "cut",                        # flow
        "fill", "read", "link", "put", "set", "mark", "unmark",     # slots
        "to_str", "compare", "swap", "halt")},
}
_OLD_CALL = re.compile(
    r"(?<![\w])(" + "|".join(sorted(_OLD_KEYWORDS, key=len, reverse=True)) + r")\(")


def _top_level_args(text, i):
    """text[i:]（開き括弧の直後）から閉じ括弧までの引数。入れ子の括弧の中は空白にする
    （行をまたぐ呼び出しも1つにまとめて見る。入れ子の呼び出しの keyword は数えない）"""
    depth, out = 0, []
    for c in text[i:i + 2000]:
        if c in "([{":
            depth += 1
            out.append(" ")
        elif c in ")]}":
            if depth == 0:
                break
            depth -= 1
            out.append(" ")
        else:
            out.append(c if depth == 0 else " ")
    return "".join(out)


def _old_keyword_calls(text):
    """改名した口を古い keyword で呼んでいる所（"名前(keyword=) … 前後の文" の並び）"""
    hits = []
    for m in _OLD_CALL.finditer(text):
        args = _top_level_args(text, m.end())
        for kw in sorted(_OLD_KEYWORDS[m.group(1)]):
            if re.search(r"(?<![\w.])" + kw + r"\s*=(?!=)", args):
                hits.append(f"{m.group(1)}({kw}=) … {text[m.start():m.start() + 90]!r}")
    return hits


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _strings(v)


def test_old_keyword_scanner_finds_multiline_calls():
    """走査そのものの確かめ（行をまたぐ呼び出しを見つけ、別の口・入れ子の keyword は数えない）"""
    assert _old_keyword_calls("red <= fly_to(close, arc=0.2,\n    duration=2.0)")
    assert _old_keyword_calls("a.box(r,\n  t=1.0)") and _old_keyword_calls("g.spin(t0=0, t1=1)")
    assert _old_keyword_calls("c.series(rows, tag='{v}')")
    assert not _old_keyword_calls("fly_to(b, dur=2.0, blend=ramp(duration=1))")
    assert not _old_keyword_calls("g.build(duration=3); transition(a, b, duration=1.0)")
    assert not _old_keyword_calls("a.box(r, at=1.0); s.fill(0.5, 'r', 3); obj.figure.state(t)")


def test_describe_strings_have_no_old_keywords():
    """describe の例・notes・usage・constraints など全部の文字列に、改名前の keyword で書いた
    呼び出しが無い（行をまたぐ例も見る。例をそのまま動かすと TypeError になるため）"""
    from scriptvedit.manifest import describe
    hits = [h for s in _strings(describe()) for h in _old_keyword_calls(s)]
    assert hits == []


def test_docs_templates_and_layers_have_no_old_keywords():
    """文書（README・CLAUDE.md・docs/。改名の表の CHANGES.md と計画の docs/plan/ は除く）・
    本体のソース（docstring の例・雛形）・プラグインの例・tests/layers の DSL に、改名前の
    keyword で書いた呼び出しが無い"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    paths = [os.path.join(root, "README.md"), os.path.join(root, "CLAUDE.md")]
    for sub, ext in (("docs", ".md"), ("plugins", ".py"), (os.path.join("src", "scriptvedit"), ".py"),
                     (os.path.join("tests", "layers"), ".py")):
        for dp, dns, fns in os.walk(os.path.join(root, sub)):
            dns[:] = [d for d in dns if d not in ("plan", "__pycache__", "vendor")]
            paths += [os.path.join(dp, fn) for fn in sorted(fns) if fn.endswith(ext)]
    hits = []
    for path in paths:
        with open(path, encoding="utf-8") as f:
            hits += [f"{os.path.relpath(path, root)}: {h}" for h in _old_keyword_calls(f.read())]
    assert len(paths) > 100
    assert hits == []
