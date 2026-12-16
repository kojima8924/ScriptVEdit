# -*- coding: utf-8 -*-

import itertools as _itertools
import json as _json
import math as _math
import os
import sys as _sys
import warnings

# context は scriptvedit 内 import を持たない葉なので先頭で import できる。
from scriptvedit.context import current_project, current_scope, pop_scope, push_scope

# --- scriptvedit 内モジュール（循環しないので先頭で import する）---
from scriptvedit.state import _TIME_SHIFT_AUDIO_EFFECTS, _TIME_SHIFT_EFFECTS, _suggest_hint
from scriptvedit.validate import (_require_number, _require_span, _require_time, _span_diff,
                                  _validate_placement_anchor)
from scriptvedit.camera import (Camera, _MAX_MOVES as _CAM_MAX_MOVES, _require_rect as _require_cam_rect,
                                _require_tilt, _require_world, _resolve_easing as _resolve_cam_easing)


# --- Cue（後で解ける時刻）----------------------------------------------------

# Object を持ち主にする Cue の端（頭・終わり）。アンカー名の Cue は点なので端を持たない
_CUE_EDGES = ("start", "end")

# 0 秒より前とみなさない幅（秒）。引き算の浮動小数の誤差だけを 0 秒へそろえる
_CUE_NEG_TOL = 1e-9

# Project の無い所（レイヤーの外のテスト等）で Cue の持ち主になった Object の番号
_CUE_NO_FALLBACK = _itertools.count()


def _cue_number(owner):
    """Cue の持ち主（Object）の番号 n（repr の「#n」）を返す。無ければ振る。

    番号は「レイヤーの1回の実行の中で、Cue の持ち主になった順」（Project._exec_layer が
    レイヤーの頭で 0 に戻す）。Plan と Render は同じレイヤーを同じ順に実行するので同じ番号に
    なり、Cue を持つ until の構造の比較（_layer_structure_signature）を通る。
    アドレス（id）は repr に出さない。持ち主に名札（obj.tag）があれば repr は名札の ID を使う
    （_owner_label。番号は振るが表示には出ない）。
    """
    n = getattr(owner, "_cue_no", None)
    if n is None:
        proj = current_project()
        if proj is not None and hasattr(proj, "_cue_no_next"):
            n = proj._cue_no_next
            proj._cue_no_next = n + 1
        else:
            n = next(_CUE_NO_FALLBACK)
        owner._cue_no = n
    return n


def _cue_seconds(fn, name, value):
    """Cue の秒（offset・Cue ± 秒の秒・X.at(秒)）の検証。値はそのまま返す。

    数でないもの（bool・Cue・Expr を含む）は TypeError、NaN / ±Infinity は ValueError。
    負も受ける（X.at(-0.5) は X の頭の 0.5 秒前。0 秒より前かは解くときに見る）。
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{fn}: {name} は秒（数値）で書いてください: {value!r}")
    if not _math.isfinite(value):
        raise ValueError(f"{fn}: {name} に NaN / Infinity は使えません: {value!r}")
    return value


class Cue:
    """後で解ける時刻（Object・語り・場面・アンカーの頭か終わりから何秒）。

    作り方: X.start・X.end・X.at(秒)（X は Object・Narration・Scene）、say.at("語", nth=0)、
    cue("アンカー名")。語り（Narration）の Cue の持ち主は say.audio、場面は名前で持つ。
    Cue ± 秒は Cue。同じ持ち主・同じ端の Cue − Cue は秒（float。say.start と say.at(…) は
    同じ端）で、端や持ち主が違えば ValueError（尺は X.duration）。float(cue)・比較は TypeError
    （秒が決まるのはタイムラインを解いた後）。
    受ける口: obj @ ・until・show_until・pause.until・p.marker・anchor(名前, at=)。
    図の中の秒（図の at=・sfx(at=)）は float だけなので、語へは Cue − Cue で渡す
    （例: t0 = say.start; a.box(r, at=say.at("語") - t0); a.build().show(3) @ t0）。
    別のレイヤーへは名前で渡す（anchor("語", at=say.at("語")) → 別のレイヤーで cue("語")）。
    repr は、Object の Cue が「<名札の ID か #n>.<端>±<秒 小数6桁>」（#n は
    レイヤーの1回の実行の中で Cue の持ち主になった順）、アンカー名の Cue が「<アンカー名>±<秒>」
    （点の時刻なので端を付けない。"q2.end" のように名前が端を含む）。アドレスを出さないので
    Plan / Render の比較を通る。
    offset の既定は int の 0: ずらしを書かない Cue（obj.end・cue("名前")）を解いた秒は、端・アンカーの
    値の型（int のこともある）のまま（名前で書いた @ "名前" と同じコマンドの文字列になる）。
    """
    __slots__ = ("_owner", "_edge", "_offset", "_word")

    def __init__(self, owner, edge=None, offset=0):
        offset = _cue_seconds("Cue", "offset", offset)
        if isinstance(owner, str):
            if not owner.strip():
                raise ValueError("Cue: アンカー名は空でない文字列にしてください")
            if edge is not None:
                raise ValueError(
                    f"Cue: アンカー名の Cue は点の時刻なので端を持ちません（edge={edge!r}）。"
                    f"Object の頭・終わりは obj.start / obj.end で取ってください")
        else:
            if not hasattr(owner, "start_time") or isinstance(owner, (int, float)):
                raise TypeError(
                    f"Cue: 持ち主は Object かアンカー名（文字列）です: {owner!r}"
                    f"（場面は scene.start / scene.end、語りは say.start / say.at('語')）")
            if edge not in _CUE_EDGES:
                raise ValueError(
                    f"Cue: Object の端は 'start' か 'end' です: {edge!r}")
            # 検証を通った後で番号を振る（失敗した呼び出しで番号を進めない）
            _cue_number(owner)
        self._owner = owner
        self._edge = edge
        self._offset = offset
        # say.at("語") が作った Cue だけが持つ (語, nth, 精度, 文)。Cue ± 秒にも引き継ぐ
        self._word = None

    def _moved(self, delta):
        """持ち主・端・語の情報が同じで、秒だけ delta ずらした Cue"""
        c = Cue(self._owner, self._edge, self._offset + delta)
        c._word = self._word
        return c

    def _same_point(self, other):
        """(同じ持ち主か, 同じ持ち主・同じ端か) を返す（後者が Cue − Cue が秒になる条件）。

        Object の持ち主は同一性で、アンカー名の持ち主は名前の一致で比べる。
        """
        a, b = self._owner, other._owner
        if isinstance(a, str) or isinstance(b, str):
            same = isinstance(a, str) and isinstance(b, str) and a == b
        else:
            same = a is b
        return same, same and self._edge == other._edge

    def __add__(self, other):
        if isinstance(other, Cue):
            raise TypeError(
                f"Cue + Cue は書けません（{self!r} + {other!r}）。時刻どうしは足せません。"
                f"Cue ± 秒、または同じ持ち主の Cue − Cue（秒）を使ってください")
        return self._moved(_cue_seconds("Cue +", "秒", other))

    __radd__ = __add__

    def __sub__(self, other):
        if not isinstance(other, Cue):
            return self._moved(-_cue_seconds("Cue -", "秒", other))
        same_owner, same_point = self._same_point(other)
        if same_point:
            return float(self._offset - other._offset)
        if same_owner:
            raise ValueError(
                f"Cue − Cue: 端が違います（{self!r} − {other!r}）。頭と終わりの差は持ち主の尺で、"
                f"後で尺が変わると古い秒が残るので秒にしません。尺は X.duration で取ってください")
        raise ValueError(
            f"Cue − Cue: 持ち主が違います（{self!r} − {other!r}）。違う持ち主どうしの差は"
            f"タイムラインを解くまで決まりません。同じ持ち主・同じ端どうし"
            f"（say.at('語') − say.start など）で引くか、尺なら X.duration を使ってください")

    def __rsub__(self, other):
        raise TypeError(
            f"秒 − Cue は書けません（{other!r} − {self!r}）。Cue − 秒、または同じ持ち主の "
            f"Cue − Cue を使ってください")

    def __neg__(self):
        raise TypeError(f"-Cue は書けません（{self!r}）。Cue − 秒 を使ってください")

    def __float__(self):
        raise TypeError(
            f"Cue は秒（float）にできません（{self!r}）。秒が決まるのはタイムラインを解いた後です。"
            f"図の at= などの秒には、同じ持ち主の Cue − Cue（say.at('語') − say.start など）で"
            f"秒にして渡してください")

    __int__ = __float__

    def _no_compare(self, other):
        raise TypeError(
            f"Cue は比べられません（{self!r} と {other!r}）。秒が決まるのはタイムラインを"
            f"解いた後です。同じ持ち主の Cue どうしなら Cue − Cue（秒）で比べてください")

    def __lt__(self, other):
        self._no_compare(other)

    def __le__(self, other):
        self._no_compare(other)

    def __gt__(self, other):
        self._no_compare(other)

    def __ge__(self, other):
        self._no_compare(other)

    def __eq__(self, other):
        if isinstance(other, (Cue, int, float, str)):
            self._no_compare(other)
        return NotImplemented

    def __ne__(self, other):
        if isinstance(other, (Cue, int, float, str)):
            self._no_compare(other)
        return NotImplemented

    # 等しさを比べないので、ハッシュは同一性で取る（set・dict のキーにはできる）
    __hash__ = object.__hash__

    def _sig(self):
        """構造の比較と表示に使う文字列（＝ repr。アドレスを出さない）"""
        off = f"{float(self._offset) + 0.0:+.6f}"
        owner = self._owner
        if isinstance(owner, str):
            return f"{owner}{off}"
        return f"{_owner_label(owner)}.{self._edge}{off}"

    def __repr__(self):
        return self._sig()


def _owner_label(obj):
    """Cue の repr に出す持ち主の名前（名札の ID か「#作った順」）"""
    name = getattr(obj, "_tag", None)
    if name:
        return name
    return f"#{_cue_number(obj)}"


def cue(name):
    """アンカー名の時刻（Cue）を返す（別のレイヤーの語・場面・名前つきの Object に合わせる）。

    name はアンカー名（anchor("答え", at=say.at("答え")) の "答え"・名札 obj.tag("x") の
    "x.start" / "x.end"（場面の中なら "場面/x.start"）・場面の "名前.start" / "名前.end"）。
    cue("答え") - 0.8 のように秒をずらせる。名前はタイムラインを解くときに引き、未定義なら
    候補つきの RuntimeError。同じレイヤーの Object・語りは obj.start / say.at("語") で直に書ける。
    """
    if not isinstance(name, str):
        raise TypeError(
            f"cue: アンカー名は文字列で指定してください: {name!r}"
            f"（Object の時刻は obj.start / obj.end / obj.at(秒)）")
    if not name.strip():
        raise ValueError("cue: アンカー名は空でない文字列にしてください")
    return Cue(name)


def _require_when(fn, name, value):
    """タイムラインの時刻を受ける口の検証。値はそのまま返す。

    数値は 0 以上の有限（NaN・±Infinity・負は ValueError）、アンカー名は空でない str
    （空は ValueError）、Cue はそのまま。それ以外（bool・None・list・Expr など）は TypeError。
    解くのは _abs_seconds（タイムラインを解いた後）。
    """
    if isinstance(value, Cue):
        return value
    if isinstance(value, str):
        if not value.strip():
            raise ValueError(f"{fn}: {name} のアンカー名は空でない文字列にしてください")
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(
            f"{fn}: {name} は秒（数値）・アンカー名（文字列）・Cue のどれかです: {value!r}")
    _require_time(fn, name, value, lo=0)
    return value


def _item_desc(project, item):
    """エラー表示用のアイテムの短い名前（Project._describe_timeline_item を使う）"""
    describe = getattr(project, "_describe_timeline_item", None)
    if describe is not None:
        return describe(item)
    return type(item).__name__


def _anchor_hint(name, anchors):
    """未定義のアンカー名へ付ける「もしかして」（近い名前の候補。無ければ空文字列）。

    場面のアンカーの古い書き方（'scene:名前' / 'scene:名前.end'）は、名前の比べでは今の名前
    （'名前.start' / '名前.end'）に届かないので、今の書き方に直した名前で候補を探す
    （エラーの文だけ。古い名前を受けて解く分岐は作らない）。
    """
    if name.startswith("scene:"):
        rest = name[len("scene:"):]
        new = rest if rest.endswith(".end") else f"{rest}.start"
        found = f"{new}?" if new in anchors else _suggest_hint(new, anchors, prefix="")
        return (f"場面のアンカーは '名前.start' / '名前.end' です（'scene:' は付けません）。"
                + (f"\nもしかして: {found}" if found else ""))
    return _suggest_hint(name, anchors)


def _anchor_time(project, name, what, partial):
    """アンカー名 → 秒（解決済みの値をそのまま返す。int のこともある）"""
    anchors = project._anchors
    if name in anchors:
        return anchors[name]
    if partial:
        return None
    if name in (getattr(project, "_anchor_defined_in", None) or {}):
        reason = _tag_anchor_reason(project, name)
        if reason is not None:
            raise RuntimeError(f"{what}: アンカー '{name}' の時刻が決まりません。{reason}")
        raise RuntimeError(
            f"{what}: アンカー '{name}' の時刻が決まりません（定義はありますが、"
            f"参照が循環しているか、決まらない時刻に依存しています）。"
            f"anchor(名前, at=)・@・until の参照の向きを見直してください")
    defined = ", ".join(f"'{n}'" for n in sorted(anchors)) or "(なし)"
    raise RuntimeError(
        f"{what}: アンカー '{name}' が定義されていません。{_anchor_hint(name, anchors)}\n"
        f"定義済みアンカー: {defined}\n"
        f"anchor('名前')・obj.tag('名前')・scene('名前') で定義した名前"
        f"（名札と場面は '名前.start' / '名前.end'。場面の中の名札は "
        f"'場面/名前.start'）を指定してください。")


def _owner_start(project, obj, what, partial, seen):
    """Cue の持ち主の頭の秒。audio_sequence に消費された音声は連結の開始＋連結の中の位置。

    partial=True（_resolve_anchors の反復中）は今の start_time をそのまま使う。
    partial=False は持ち主がタイムラインに置かれているかも確かめる。
    """
    if id(obj) in seen:
        raise RuntimeError(
            f"{what}: Cue の持ち主の開始時刻の依存が循環しています（{_item_desc(project, obj)}）")
    seen.add(id(obj))
    slot = getattr(obj, "_sequence_slot", None)
    if slot is not None:
        # audio_sequence に消費された音声（タイムラインには無い）: 連結の開始 + 連結の中の位置。
        # 字幕の相対配置（project.py の _resolve_anchors が読む _timeline_owner）と同じ式
        seq, offset = slot
        base = _owner_start(project, seq, what, partial, seen)
        if base is None:
            return None
        return base + float(offset)
    if not partial and not any(o is obj for o in project.objects):
        raise RuntimeError(
            f"{what}: Cue の持ち主（{_item_desc(project, obj)}）がタイムラインに置かれていません"
            f"（morph_to などに消費されたか、別のレイヤーの実行・別の Project で作った Object です）。"
            f"タイムラインに置いた Object の Cue を使うか、アンカー名（cue('名前')）で書いてください")
    return obj.start_time


def _check_word_owner(project, c, what):
    """語の Cue（say.at("語")）の持ち主と、それを消費した連結（audio_sequence）に時間を変える op が無いこと"""
    word = c._word[0]
    node, seen = c._owner, set()
    while node is not None and id(node) not in seen:
        seen.add(id(node))
        names = sorted(
            {e.name for e in getattr(node, "effects", ()) if e.name in _TIME_SHIFT_EFFECTS}
            | {e.name for e in getattr(node, "audio_effects", ())
               if e.name in _TIME_SHIFT_AUDIO_EFFECTS})
        if names:
            raise ValueError(
                f"{what}: say.at({word!r}) の時刻は、時間を変える op（{', '.join(names)}）が付いた"
                f"音声では決まりません（{_item_desc(project, node)}）。語の秒は合成した wav の中の"
                f"秒なので、切り出し（スライス）・速度・逆再生・繰り返し・ループで wav の時間が"
                f"変わると語の位置がずれます。op を外すか、Cue を使わずに秒で書いてください")
        slot = getattr(node, "_sequence_slot", None)
        node = slot[0] if slot is not None else None


def _cue_time(project, c, what, partial, allow_negative):
    """Cue → 秒（持ち主の端 + offset）。未確定（partial のときだけ）は None"""
    owner = c._owner
    if isinstance(owner, str):
        base = _anchor_time(project, owner, what, partial)
    else:
        if c._word is not None:
            _check_word_owner(project, c, what)
        base = _owner_start(project, owner, what, partial, set())
        if base is not None and c._edge == "end":
            dur = getattr(owner, "duration", None)
            if dur is None:
                if partial:
                    return None
                raise RuntimeError(
                    f"{what}: {c!r} の持ち主（{_item_desc(project, owner)}）の尺が確定していません。"
                    f"time(秒)・スライス・until() で尺を決めてください")
            base = base + dur
    if base is None:
        return None
    t = base + c._offset
    if t < 0 and not allow_negative:
        if t > -_CUE_NEG_TOL:
            return 0.0
        if not partial:
            raise RuntimeError(
                f"{what}: {_when_text(c)} は {t:.6f} 秒で、0 秒より前です。"
                f"ずらす秒を小さくするか、持ち主を後ろへ置いてください")
    return t


def _abs_seconds(project, value, *, what="時刻", partial=False, allow_negative=False):
    """タイムラインの時刻（数値・アンカー名・Cue）を絶対秒へ解く（ここだけが解く）。

    数値はそのまま、アンカー名は project._anchors の値（int のこともある）、Cue は持ち主の
    端の秒 + offset（Object は start_time と duration、audio_sequence に消費された音声は
    連結の開始 + 連結の中の位置、アンカー名の Cue は project._anchors）。
    partial=True（_resolve_anchors の固定点反復）は、未確定の時刻を None で返す
    （呼ぶ側は前の値を据え置く）。partial=False（収束後の読み手: marker・検査など）は、
    未定義（近い名前の候補つき）・0 秒より前・循環を RuntimeError にする。
    allow_negative=True は 0 秒より前の秒もそのまま返す（pause.until だけが使う。目標が
    カーソルより前なら間を空けないだけなので、0 秒より前も同じ扱いにする）。
    語の Cue は持ち主に時間を変える op があれば ValueError。型違いは TypeError。
    """
    if isinstance(value, Cue):
        return _cue_time(project, value, what, partial, allow_negative)
    if isinstance(value, bool):
        raise TypeError(
            f"{what}: 時刻は秒（数値）・アンカー名（文字列）・Cue のどれかです: {value!r}")
    if isinstance(value, (int, float)):
        if not partial and (not _math.isfinite(value) or (value < 0 and not allow_negative)):
            raise RuntimeError(f"{what}: 時刻 {value!r} は 0 以上の有限の秒にしてください")
        return value
    if isinstance(value, str):
        return _anchor_time(project, value, what, partial)
    raise TypeError(
        f"{what}: 時刻は秒（数値）・アンカー名（文字列）・Cue のどれかです: {value!r}")


def _until_target(value):
    """until(value) の目標を1つの値（Object._until / Pause._until）にする。

    ずらすときは until(cue(名前) + 秒)・until(obj.end - 秒) と Cue で書く（offset の引数は無い）。
    アンカー名は Cue(名前, None, 0.0) にする（解くと anchors[名前] + 0.0。float の 0.0 を足すので、
    until の秒はいつも float）。数値は value + 0.0、Cue も常に Cue + 0.0（until(a.end) と
    until("a.end")、until(cue("a.end") + 1) と until(a.end + 1) が同じ型の秒になり、同じ時刻なら
    同じコマンドの文字列になる）。
    """
    if isinstance(value, str):
        return Cue(value, None, 0.0)
    return value + 0.0


def _placement_value(value, t):
    """@・anchor(名前, at=) が置く秒の型をそろえる（解くのは _abs_seconds。ここは型だけ）。

    同じ時刻を数値・名前・Cue のどれで書いても、コマンドの文字列（int / float）が同じに
    なるようにする: 数値と、ずらし（offset）のある Cue は float（`@ 3` と `@ (a.end + 1)` が
    同じ）。名前と、ずらしを書かない Cue は解いた値そのまま（`@ "a.end"`・`@ cue("a.end")`・
    `@ a.end` が同じ。アンカーの値は int のこともある。数値の `@ 2` だけは前から float）。
    t が None（未確定）なら None。
    """
    if t is None:
        return None
    if isinstance(value, (int, float)) or (isinstance(value, Cue) and value._offset != 0):
        return float(t)
    return t


def _when_text(value):
    """エラー表示用の時刻の書き方（until(…) の中身など。アンカー名は引用符つき）"""
    if isinstance(value, Cue):
        if isinstance(value._owner, str) and value._word is None:
            if value._offset == 0:
                return repr(value._owner)
            sign = "-" if value._offset < 0 else "+"
            return f"cue({value._owner!r}) {sign} {abs(value._offset)}"
        if value._word is not None:
            return f"{value!r}（語 {value._word[0]!r}）"
        return repr(value)
    return repr(value)


def _when_label(value):
    """検査ビュー（viz.py）に出す時刻の書き方（アンカー名は引用符なし。None は None）"""
    if value is None:
        return None
    if isinstance(value, Cue) and isinstance(value._owner, str) and value._offset == 0:
        return value._owner
    if isinstance(value, str):
        return value
    return repr(value) if isinstance(value, Cue) else str(value)


def _cue_sig(value):
    """構造の比較（_layer_structure_signature）に入れる値（Cue は repr、ほかはそのまま）"""
    return value._sig() if isinstance(value, Cue) else value


def _anchor_refs(value):
    """時刻の値が参照するアンカー名の集合（レイヤーキャッシュの外部アンカーの控え用）"""
    if isinstance(value, str):
        return {value}
    if isinstance(value, Cue) and isinstance(value._owner, str):
        return {value._owner}
    return set()


def _start_dependency(item, names=None):
    """item の開始時刻（アンカーのマーカーなら打つ時刻）が依存する先のアイテム（無ければ None）。

    _resolve_anchors・_owner_start と同じ優先順: audio_sequence に消費された音声の連結
    （_sequence_slot）→ 字幕の連結（_timeline_owner）→ `>>`（_start_after）→ `@` の時刻
    （anchor(名前, at=) のマーカーは at）。時刻が Object の Cue なら持ち主、名前（アンカー名と、
    アンカー名の Cue）なら names（アンカー名 → それを定義したアイテム。anchor() のマーカーか
    名札の Object・場面のマーカー）で引いた先。循環の検出（_detect_start_after_cycles）が読む。
    数値の時刻・順次カーソルの位置（at の無い anchor()）は依存なし。
    """
    slot = getattr(item, "_sequence_slot", None)
    if slot is not None:
        return slot[0]
    owner = getattr(item, "_timeline_owner", None)
    if owner is not None:
        return owner
    after = getattr(item, "_start_after", None)
    if after is not None:
        return after
    when = item.at if isinstance(item, _AnchorMarker) else getattr(item, "_fixed_start", None)
    if isinstance(when, Cue):
        if not isinstance(when._owner, str):
            return when._owner
        when = when._owner
    if isinstance(when, str) and names:
        return names.get(when)
    return None


def _item_anchor_bases(item):
    """アイテムが「名前.start」「名前.end」を張る名前の列（名札の ID。無ければ空）。

    _resolve_anchors（値を張る）と _anchor_definers（循環の検出）が同じ列を読む。
    """
    tid = getattr(item, "_tag", None)
    return [tid] if tid else []


def _anchor_definers(items):
    """アンカー名 → それを定義したアイテム（anchor() と場面のマーカー・名札の Object）の表。

    循環の検出（_start_dependency の names）が使う。キャッシュ再生したレイヤーのアンカーは
    定義したアイテムがタイムラインに無いので載らない（値は定数）。
    """
    names = {}
    for item in items:
        if isinstance(item, _AnchorMarker):
            names[item.name] = item
            continue
        for name in _item_anchor_bases(item):
            names[f"{name}.start"] = item
            names[f"{name}.end"] = item
    return names


class _AnchorMarker:
    """アンカー位置マーカー（タイムライン上の位置を記録、レンダリングなし）。

    at が None ならレイヤーの順次カーソルの位置、そうでなければ at（数値・アンカー名・Cue）を
    _abs_seconds で解いた時刻（anchor(名前, at=)）。
    """
    def __init__(self, name, at=None):
        self.name = name
        self.at = at
        self.duration = None
        self.start_time = 0
        self.priority = 0


def _link_after(prev, nxt):
    """DSL糖衣 `prev >> nxt`: nxt を prev の終了直後に開始する（浮動配置）。

    nxt は順次配置のカーソルを進めない（_advance=False）。prev の尺は
    リゾルバ時点で確定している必要がある（time()/スライス/until のいずれか）。
    戻り値は nxt（`a >> b >> c` と連結できる）。
    """
    from scriptvedit.objects import Object as _Object
    if not isinstance(nxt, (_Object, Pause)):
        raise TypeError(
            f">> の右辺は Object か pause.time(...) を指定してください: "
            f"{type(nxt).__name__}")
    if nxt is prev:
        raise ValueError(">> に自分自身は連結できません")
    nxt._start_after = prev
    nxt._fixed_start = None
    nxt._advance = False
    return nxt


class Pause:
    """非描画タイムラインアイテム（時間のみ占有、レンダリングなし）"""
    def __init__(self):
        self.duration = None
        self.start_time = 0
        self.priority = 0
        # until の目標（アンカー名の Cue・秒・Cue。_until_target）。None は until なし
        self._until = None
        # Object と共通の浮動配置属性。Pause は @ を持たない（pause.time(1) @ 3 は
        # TypeError）ので常に None。_resolve_anchors が Object と同じ経路で読むためだけに置く
        self._fixed_start = None
        self._start_after = None   # >> による直後連結

    def time(self, duration):
        _require_time("pause.time", "duration", duration, lo=0)
        self.duration = duration
        return self

    def until(self, name):
        """時刻（アンカー名・秒・Cue）まで空ける（ずらすのは pause.until(cue(名前) + 秒)）。

        目標がカーソルより前なら間を空けない（0 尺。目標が 0 秒より前でも同じで止めない）。
        """
        _require_when("pause.until", "name", name)
        self._until = _until_target(name)
        return self

    def __rshift__(self, other):
        """`a >> pause.time(0.5) >> b` の中継（次を自分の直後に配置）"""
        return _link_after(self, other)


def _check_until_zero_duration(project, items):
    """until() の解決結果が 0 尺以下になったアイテムを明示エラーにする。

    `until('mark')` は「アンカー時刻まで伸ばす」だが、アンカーが開始時刻以前に
    あると尺が 0 になる。0 尺はチェックポイント経路の尺基準をすり抜け、最終的に
    `clip((t-start)/0,0,1)` という式が filtergraph に埋まって ffmpeg が
    Division by zero / EINVAL で落ちる。利用者に届くのは原因不明の ffmpeg エラー
    なので、タイムライン解決の時点で「何が悪いか + どう直すか」を出す
    （監査項目6）。time()/show() は既に 0 を lo_exclusive で弾いている。

    引数は解決済みの project（目標の時刻を _abs_seconds で解く）と、タイムライン解決後の
    items（Object / Pause 等）。_resolve_anchors の収束後（check_unresolved のブロック）で
    1回だけ呼ぶこと。反復の途中は尺が一時的に 0 になりうるため、収束前に呼んではいけない。
    目標が決まらない（未定義のアンカー）ものは扱わない（その検査は別にある）。
    """
    for item in items:
        until = getattr(item, "_until", None)
        if until is None:
            continue
        if isinstance(item, Pause):
            # Pause はタイムライン上の間隔で、フィルタグラフに出ない。
            # 0 尺でも「間隔なし」になるだけで壊れないため対象外にする
            # （エラーにすると無害な書き方まで弾いてしまう）
            continue
        dur = getattr(item, "duration", None)
        if dur is None or dur > 0:
            continue
        target = _abs_seconds(project, until, partial=True)
        if target is None:
            continue
        who = getattr(item, "source", None) or type(item).__name__
        raise RuntimeError(
            f"until({_when_text(until)}) の解決結果が開始時刻以前のため"
            f"表示尺が 0 になりました: {who}\n"
            f"  開始時刻 = {getattr(item, 'start_time', 0)} 秒 / "
            f"目標時刻 = {target} 秒\n"
            f"アンカーをこのアイテムより後ろに定義するか、until() をやめて "
            f"time(秒) で明示的な尺を指定してください。")


class _ScenePad:
    """シーン末尾の遅延パディングマーカー（レンダリングなし）。

    _resolve_anchors 実行時に「シーン開始時刻 + 目標尺」まで current_time を進める。
    自動尺(.time()省略/until)の尺確定後に実 used が反映されるため、
    exec 時点で即 pad するより正確（pad 過大で後続シーンがずれるのを防ぐ）。
    target_duration が None（scene の duration の省略）なら、場面の終わり（順次カーソル）を
    µs へ丸め、次のコマの格子へ切り上げた所まで詰める（格子に乗っていれば詰めない）。
    scene_id は場面の ID（アンカー「ID.start」で場面の頭を引く）。
    """
    def __init__(self, scene_name, target_duration, scene_id=None, scene=None):
        self.scene_name = scene_name
        self.scene_id = scene_name if scene_id is None else scene_id
        self.target_duration = target_duration
        self.duration = None
        self.start_time = 0
        self.priority = 0
        # 場面そのもの（構造の比較がカメラの指定を読む）
        self.scene = scene


# --- カメラ（scene の world・zoom。数値の計算とフィルタは camera.py）---------------

class _ZoomSpec:
    """sc.zoom(...) の戻り値（動き）。書いた値をそのまま持つ（解くのは _resolve_camera_scenes）。

    .start / .end は動きの始まり・終わり（着地）の Cue。持ち主の種類は増やさず、渡された Cue・
    アンカー名か、数値なら cue("場面の ID.start") + 秒 から作る（T2）。カメラのコマ（k0・k1）も
    同じ Cue を _abs_seconds で解いて決めるので、`obj @ mv.end` の物と着地のコマが食い違わない。
    """
    __slots__ = ("target", "at", "land", "dur", "easing", "ease", "margin", "tilt", "k0", "k1",
                 "scene", "prev")

    def __init__(self, target, at, land, dur, easing, ease, margin, tilt, scene, prev):
        self.target = target
        self.at = at
        self.land = land
        self.dur = dur
        self.easing = easing
        self.ease = ease
        self.margin = margin
        # 着地の傾き (yaw, pitch)（度。None は前の動きの値のまま）
        self.tilt = tilt
        # 動きの場面と、同じ場面で直前に呼んだ動き（at・land の両方を省いた動きの始まり）
        self.scene = scene
        self.prev = prev
        # 解いた後の場面の頭からのコマ（_resolve_camera_scenes が置く）
        self.k0 = None
        self.k1 = None

    def _span_cues(self):
        """(始まりの Cue, 終わりの Cue)。

        at だけ → (at, at + dur)、land だけ → (land − dur, land)、両方 → (at, land)、
        両方なし → 直前の動きの終わり（最初の動きなら場面の頭）から dur。数値は場面の頭からの秒
        （cue("場面.start") + 秒）、アンカー名は cue(名前)、Cue はそのまま。数値の land から引いた
        始まりは _require_span と同じ丸め（validate._span_diff。land=3.3, dur=1.1 → 2.2）。
        dur と at・land の食い違いなどの検査は解くとき（_resolve_camera_scenes）に行う。
        """
        head = Cue(f"{self.scene.id}.start")

        def as_cue(v):
            if isinstance(v, Cue):
                return v
            if isinstance(v, str):
                return Cue(v)
            return head + v

        at, land, dur = self.at, self.land, self.dur
        if at is None and land is None:
            a = self.prev._span_cues()[1] if self.prev is not None else head
            return a, a + dur
        if land is None:
            a = as_cue(at)
            return a, a + dur
        if at is None:
            if isinstance(land, (int, float)):
                return head + _span_diff(land, dur), head + land
            e = as_cue(land)
            return e - dur, e
        return as_cue(at), as_cue(land)

    def _uses_cue(self):
        """at・land を名前か Cue で書いた動きか（両方なしは直前の動きに従う）"""
        if self.at is None and self.land is None:
            return self.prev is not None and self.prev._uses_cue()
        return any(isinstance(v, (str, Cue)) for v in (self.at, self.land))

    @property
    def start(self):
        """動きの始まりの時刻（Cue）"""
        return self._span_cues()[0]

    @property
    def end(self):
        """動きの終わり（着地）の時刻（Cue。`obj @ mv.end`・`until(mv.end)`・`anchor(名前, at=mv.end)`）"""
        return self._span_cues()[1]

    def __repr__(self):
        return f"<zoom at={self.at!r} land={self.land!r} dur={self.dur!r}>"


def _require_zoom_target(fn, target):
    """zoom の的の検証: None／world の矩形／Object／(Object, 矩形)。正規化した値を返す"""
    from scriptvedit.objects import Object as _Object
    if target is None or isinstance(target, _Object):
        return target
    if isinstance(target, (tuple, list)):
        if len(target) == 2 and isinstance(target[0], _Object):
            return (target[0], _require_cam_rect(fn, "target の矩形", target[1]))
        if len(target) == 4:
            return _require_cam_rect(fn, "target", target)
    raise TypeError(
        f"{fn}: target は None・world の矩形 (x0, y0, x1, y1)・メンバーの Object・"
        f"(メンバー, 矩形) のどれかです: {target!r}")


def _require_screen_point(fn, name, pt):
    """点 (x, y)（有限の数）を float の tuple で返す"""
    if not isinstance(pt, (tuple, list)) or len(pt) != 2 or any(
            isinstance(v, bool) or not isinstance(v, (int, float)) for v in pt):
        raise TypeError(f"{fn}: {name} は (x, y) の2つの数で指定してください: {pt!r}")
    for v in pt:
        _require_number(fn, name, v)
    return (float(pt[0]), float(pt[1]))


def _require_screen_on(fn, on):
    """screen(on=) の検証: world の点 (x, y) か (メンバー, その px の点 (x, y))。正規化した値を返す"""
    from scriptvedit.objects import Object as _Object
    if isinstance(on, (tuple, list)) and len(on) == 2 and isinstance(on[0], _Object):
        return (on[0], _require_screen_point(fn, "on の点", on[1]))
    if isinstance(on, (tuple, list)) and len(on) == 2 and not any(
            isinstance(v, (tuple, list, _Object)) for v in on):
        return _require_screen_point(fn, "on", on)
    raise TypeError(
        f"{fn}: on は world の点 (x, y) か (メンバー, その px の点 (x, y)) で指定してください: {on!r}")


def _require_no_position_effect(fn, obj):
    """screen(on=) の物に位置を動かす Effect（move・shake）が無いこと（あれば ValueError）"""
    names = [e.name for e in obj.effects if e.name in ("move", "shake")]
    if names:
        raise ValueError(
            f"{fn}: on で点に付ける物に {'・'.join(dict.fromkeys(names))} は使えません"
            f"（位置は on と anchor で決まります。{obj.source}）")


class Scene:
    """シーンのコンテキストマネージャ（p.scene() が返す）。

    with 内で定義したObjectはシーン相対の時刻になり、シーン終端を duration まで
    パディングすることで、複数シーンが時間軸上に順次配置される。duration を省くと、
    場面の終わり（順次カーソル）を µs へ丸めて次のコマの格子へ切り上げた所まで詰める
    （明示の duration と場面の頭は動かさない）。
    場面の頭と終わりにアンカー「ID.start」「ID.end」を張り、他レイヤーから参照できる
    （ID は名札と同じく文脈＋名前。場面の外なら名前そのもの）。
    scene.start / scene.end / scene.at(秒) はその時刻の Cue（持ち主はそのアンカー名）。
    with 内で作った Object の名札の ID は「場面の名前/葉」（with tag(...) の入れ子も / でつなぐ）。
    場面の名前は名札の名前と同じ規則（空でない str、'/' と ':' を含まない。違えば ValueError）で、
    名札の ID と同じ名前空間に入る（同じ文脈の名札の葉・場面の名前と重なれば ValueError）。
    info（JSON にできる値の dict）は中の Object の名札の info へ継ぐ（内側が勝つ）。どの鍵にも入らない。
    """
    def __init__(self, project, name, duration=None, *, size=None, info=None):
        # 場面の名前は名札の ID の段になる（'/' と ':' は区切りなので使えない）
        _require_tag_name("scene", name, what="場面の名前")
        if duration is not None:
            _require_time(f"scene '{name}'", "duration", duration,
                          lo=0, lo_exclusive=True)
        self.project = project
        self.name = name
        self.duration = duration
        # world の寸法（None は画面と同じ）。size か zoom があればカメラつきの場面
        self.size = None if size is None else _require_world(f"scene '{name}'", size)
        # 場面の ID（作ったときの文脈＋名前。名札の ID と同じ作り方）
        self.id = _tag_id(current_scope(), name)
        # 名札の info（中の Object へ継ぐ。JSON に通した写し）
        self.info = {} if info is None else _require_info(f"scene '{name}'", info)
        self._start_index = None
        # カメラの指定（zoom を呼んだ順の _ZoomSpec）と、画面に固定した Object（screen を呼んだ順）
        self._zooms = []
        self._screen = []
        # 作ったときの文脈（カメラつきの場面の入れ子の検査）とレイヤー（cache= の検査）
        self._outer_scope = current_scope()
        self._layer_file = getattr(project, "_current_layer_file", None)
        # _resolve_camera_scenes が置く（Camera・場面の頭のコマ）
        self._cam = None
        self._head_frame = None

    def _has_camera(self):
        """カメラつきの場面か（size か zoom がある。どちらも無ければ今までと同じグラフ）"""
        return self.size is not None or bool(self._zooms)

    def zoom(self, target, at=None, *, land=None, dur=1.0, easing="ease_in_out_cubic",
             margin=0, tilt=None):
        """場面の画（world）の見る範囲を target へ動かす（止め → 動き → 止め）。

        target: None（world 全体）／world の矩形 (x0, y0, x1, y1)／メンバーの Object／
          (メンバー, その画素の矩形 (x0, y0, x1, y1))。margin（world の px）を四方へ足し、
          画面の縦横比でそれを含む最小の範囲を映す。メンバーを的にできるのは、move が定数で、
          寸法が宣言で決まり（素材・text_image・stills / frames / 図）、式で寸法を変える Effect
          （式の scale）が無い物だけ（他は書き出すときに ValueError）。
        at・land・dur（秒）: at だけ → [at, at+dur]、land だけ → [land−dur, land]、両方 →
          dur = land − at（dur を既定以外で書いて食い違えば ValueError）。数値は場面の頭からの秒、
          アンカー名・Cue はタイムラインの時刻。at・land の両方を省くと直前の動きの終わりから
          （最初の動きなら場面の頭から）。dur=0 はカット。動きどうしが重なれば ValueError。
          時刻は最も近いコマへ丸める。
        easing: イージングの名前・関数・Expr（None は線形）。
        幅は等比、中心は幅の変化に比例して動く（幅が同じ流しは線形）。最初の画は world 全体。
        tilt: 着地の傾き (yaw, pitch)（度）。None は前の動きの値のまま、(0, 0) は正面（最初は正面）。
          向きは CSS の rotateY / rotateX と同じ（yaw > 0 で右の辺、pitch > 0 で上の辺が奥へ）。
          軸は的の中心を通り、的の中心が画面の中心に映り、的の4隅が全部画面に入る最小の範囲を映す。
          画角は横 30° で固定。|yaw|・|pitch| は 45 度まで、かつ画面の4隅の奥行きが中心の 3 倍まで
          （超えれば ValueError。後者は書き出すときに確かめる）。動く間の角度は進行度に線形。
          world の外は透明、画面に固定の物は傾かない。奥の側は縮むので細かい字がちらつく（実用は 30 度まで）。
        with を出た後も呼べる。1場面 32 個まで。
        戻り値は動き（mv）。mv.start / mv.end は動きの始まり・着地の Cue で、`obj @ mv.end`・
        `until(mv.end)`・`anchor(名前, at=mv.end)` に使える（数値の at・land は「場面の頭 + 秒」の
        Cue、Cue・アンカー名はそのまま。語の 0.7 秒前に着地: land=say.at("語") - 0.7）。
        """
        fn = f"scene '{self.name}'.zoom"
        if len(self._zooms) >= _CAM_MAX_MOVES:
            raise ValueError(f"{fn}: zoom は1つの場面に {_CAM_MAX_MOVES} 個までです")
        target = _require_zoom_target(fn, target)
        if at is not None:
            _require_when(fn, "at", at)
        if land is not None:
            _require_when(fn, "land", land)
        if isinstance(dur, bool) or not isinstance(dur, (int, float)):
            raise TypeError(f"{fn}: dur は秒（数値）で指定してください: {dur!r}")
        _require_time(fn, "dur", dur, lo=0)
        if isinstance(margin, bool) or not isinstance(margin, (int, float)):
            raise TypeError(f"{fn}: margin は world の px（数値）で指定してください: {margin!r}")
        _require_time(fn, "margin", margin, lo=0)
        ease = _resolve_cam_easing(fn, easing)
        tilt = _require_tilt(fn, tilt)
        prev = self._zooms[-1] if self._zooms else None
        spec = _ZoomSpec(target, at, land, dur, easing, ease, margin, tilt, self, prev)
        self._zooms.append(spec)
        return spec

    def screen(self, obj, on=None, anchor="center"):
        """with の中で作った Object を画面に固定する（カメラで動かさず、場面の画の上に重ねる）。

        字幕・text などの drawtext 系は書かなくても固定される。world ≠ 画面の場面で、
        compute() 済みの Object は固定できない（compute が world の寸法で焼いているため。ValueError）。
        on: world の点 (x, y) か (メンバー, そのメンバーの px の点 (x, y))。書くと、obj の出る時刻
          （最初のコマ）にその点が画面に映る位置へ obj の anchor（move と同じ語彙。既定 'center'）を
          合わせる（左上を整数の画素へ丸める。動きには付いて行かない）。move・shake と併用不可、
          drawtext 系（text・字幕など）には使えない（text_image() で作る）。
        """
        from scriptvedit.objects import Object as _Object
        fn = f"scene '{self.name}'.screen"
        if not isinstance(obj, _Object):
            raise TypeError(f"{fn}: 固定する物は Object で指定してください: {obj!r}")
        _validate_placement_anchor(fn, anchor)
        if on is None:
            if anchor != "center":
                raise ValueError(
                    f"{fn}: anchor は on と一緒に指定してください（on が無ければ obj 自身の配置のまま）")
        else:
            on = _require_screen_on(fn, on)
            if obj.media_type == "text":
                raise ValueError(
                    f"{fn}: drawtext 系（text・字幕・counter など）には on を使えません"
                    f"（絵の寸法が決まらない）。text_image() で作った字を付けてください")
            _require_no_position_effect(fn, obj)
        if not any(e is self for e in (getattr(obj, "_scope", ()) or ())):
            raise ValueError(
                f"{fn}: この場面の with の中で作った Object ではありません（{obj.source}）。"
                f"画面に固定できるのは、その場面の中で作った Object だけです")
        cc = getattr(obj, "_compute_canvas", None)
        proj = self.project
        if cc is not None and tuple(cc) != (proj.width, proj.height):
            raise ValueError(
                f"{fn}: compute() 済みの Object は、world（{cc[0]}x{cc[1]}）が画面"
                f"（{proj.width}x{proj.height}）と違う場面では固定できません（compute が world の"
                f"寸法で焼いています）。screen() を compute() より前に呼んでください")
        obj._on_screen = True
        # on は最後に呼んだ screen() のものを使う（on を書かない呼び出しは付けた点を外す）
        obj._screen_on = None if on is None else (on, anchor)
        if not any(o is obj for o in self._screen):
            self._screen.append(obj)
        return obj

    def _has_screen_on(self):
        """screen(on=) で点に付けた物があるか（カメラの無い場面でも位置を解く）"""
        return any(getattr(o, "_screen_on", None) is not None for o in self._screen)

    def _camera_sig(self, items):
        """構造の比較（_layer_structure_signature）に入れるカメラの指定（items はそのレイヤーの列）"""
        def ref(o):
            for i, it in enumerate(items):
                if it is o:
                    return i
            return "?"
        zooms = []
        for z in self._zooms:
            t = z.target
            if isinstance(t, tuple) and len(t) == 2:
                tsig = (ref(t[0]), t[1])
            elif t is None or isinstance(t, tuple):
                tsig = t
            else:
                tsig = ref(t)
            # 傾きは書いたときだけ足す（tilt を使わない場面の構造は M3 までと同じ）
            zooms.append((tsig, _cue_sig(z.at), _cue_sig(z.land), z.dur,
                          z.easing if isinstance(z.easing, (str, type(None))) else "fn",
                          z.margin) + (() if z.tilt is None else (("tilt", z.tilt),)))
        def screen_sig(o):
            spec = getattr(o, "_screen_on", None)
            if spec is None:
                return ref(o)
            on, anchor = spec
            if len(on) == 2 and not isinstance(on[0], (int, float)):
                on = (ref(on[0]), on[1])
            return (ref(o), on, anchor)
        return (self.size, tuple(zooms), tuple(screen_sig(o) for o in self._screen))

    @property
    def start(self):
        """場面の頭の時刻（Cue。アンカー「ID.start」）"""
        return Cue(f"{self.id}.start")

    @property
    def end(self):
        """場面の終わりの時刻（Cue。アンカー「ID.end」）"""
        return Cue(f"{self.id}.end")

    def at(self, sec):
        """場面の頭から sec 秒の時刻（Cue）を返す。scene.start + sec と同じ。"""
        return self.start + _cue_seconds("scene.at", "sec", sec)

    def __enter__(self):
        desc = f"scene('{self.name}')"
        # 場面の名前は名札の ID と同じ名前空間（同じ文脈の名札の葉・場面の名前と重なれば ValueError）
        _register_tag_id(self.project, self.id, self, desc)
        # 開始位置にアンカー（他レイヤー/シーンからの参照点）
        _add_anchor(self.project, f"{self.id}.start", desc=desc)
        self._start_index = len(self.project.objects)
        # 場面の一覧（カメラ・時刻表が読む）。同じ Scene で2回入っても1つだけ
        scenes = getattr(self.project, "_scenes", None)
        if scenes is not None and not any(s is self for s in scenes):
            scenes.append(self)
        push_scope(self)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        # 文脈は例外のときも戻す（下の検査や終端アンカーの登録が失敗しても残さない）
        pop_scope(self)
        if exc_type is not None:
            return False
        if self.duration is not None:
            # 目安の used（確定尺のみ）で明らかな超過だけ警告する。
            # 実パディングは _ScenePad による遅延解決（自動尺/until 確定後に正確化）。
            est_used = 0.0
            for o in self.project.objects[self._start_index:]:
                if isinstance(o, (_AnchorMarker, _ScenePad)):
                    continue
                if getattr(o, "_advance", True) and getattr(o, "duration", None):
                    est_used += o.duration
            if est_used - self.duration > 1e-6:
                warnings.warn(
                    f"scene '{self.name}': 内容尺 {est_used:.3f}s が duration "
                    f"{self.duration}s を超えています（シーンが重なります）")
        # 遅延パディングマーカー（_resolve_anchors でシーン開始+duration まで、
        # duration の省略はコマの格子まで進める）
        self.project.objects.append(_ScenePad(self.name, self.duration, self.id, scene=self))
        # 終端アンカー（pad 後の時刻に解決される）
        _add_anchor(self.project, f"{self.id}.end", desc=f"scene('{self.name}')")
        return False


# --- アンカー/同期 ---

# scriptvedit パッケージのディレクトリ（利用者コードの呼び出し位置を探すときに飛ばす）
_PKG_DIR = os.path.normcase(os.path.dirname(os.path.abspath(__file__)))


def _user_call_site():
    """scriptvedit の外で最も内側の呼び出し位置 (ファイル名, 行番号) を返す。

    レイヤー .py は exec(compile(code, filename, ...)) されるので、そのフレームの
    co_filename はレイヤーファイルになる。scene() のようにパッケージ内部から
    anchor() を呼ぶ経路でも、利用者が書いた行（with scene(...) の行）を指す。
    """
    frame = _sys._getframe(1)
    while frame is not None:
        fn = frame.f_code.co_filename
        try:
            d = os.path.normcase(os.path.dirname(os.path.abspath(fn)))
        except (TypeError, ValueError):
            d = ""
        if d != _PKG_DIR and not d.startswith(_PKG_DIR + os.sep):
            return fn, frame.f_lineno
        frame = frame.f_back
    return None, None


def _register_anchor_owner(proj, name, *, owner=None, desc=None, shown=None):
    """アンカー名の定義元レイヤーを登録し、重複定義を拒否する。

    明示 anchor() と、名札・場面の生成アンカー（X.start / X.end）の
    共通経路。
    - 別レイヤーでの同名定義は last-write-wins にせず RuntimeError
      （監査 issue #14 P1）。同一レイヤーファイルの再実行（Plan/Render の
      複数 pass）はこちらでは許容する。
    - **同じレイヤーの1回の実行の中**での同名定義（anchor('x') の2回、
      anchor('x.start') と tag('x') の混在）は、
      定義した時点で行番号つきの ValueError にする。放置すると固定点反復が
      2つの時刻の間で振動し、原因の分からない「タイムライン解決が
      収束しませんでした」になる（位置が偶然同じだと黙って通る）。

    owner: 定義したアイテム（anchor()・場面は新しいマーカー、名札は Object）。
        同じ owner の登録のやり直しは再定義ではないので許す。
    desc: エラー表示用の定義の書き方（例 "anchor('x')" / "tag('x')"）。
    shown: エラー表示用のアンカー名（tag('x') なら 'x'）。
    """
    current_file = proj._current_layer_file or "(unknown)"
    if name in proj._anchor_defined_in:
        existing_file = proj._anchor_defined_in[name]
        if existing_file != current_file:
            raise RuntimeError(
                f"アンカー '{name}' は既に '{existing_file}' で定義されています "
                f"('{current_file}' で再定義は禁止)"
            )
    fn, line = _user_call_site()
    desc = desc or f"anchor('{name}')"
    sites = getattr(proj, "_layer_anchor_sites", None)
    if sites is None:
        sites = proj._layer_anchor_sites = {}
    prev = sites.get(name)
    if prev is not None and prev[0] is not owner:
        _, prev_fn, prev_line, prev_desc = prev
        now_desc = desc
        if shown and prev_desc == desc:
            # 同じ書き方の2回（名札など） → 利用者が書いた名前 'x' で示す
            label = f"'{shown}'"
        else:
            # anchor() の2回、または anchor('x.start') と tag('x') の混在
            label = f"'{name}'"
            if shown and shown != name:
                now_desc += f"（'{name}' を作る）"
        where = f"{prev_line}行目" if prev_line else "行番号不明"
        if prev_fn and fn and os.path.normcase(prev_fn) != os.path.normcase(fn):
            where = f"{os.path.basename(prev_fn)} の {where}"
        now = f"{line}行目の " if line else ""
        raise ValueError(
            f"アンカー名 {label} はこのレイヤーで既に定義されています"
            f"（{where}: {prev_desc}）。{now}{now_desc} で再定義しようとしました。\n"
            f"同じレイヤーの中でアンカー名は1回しか定義できません"
            f"（2回定義するとタイムラインの時刻が1つに決まりません）。"
            f"別の名前にしてください。")
    sites[name] = (owner, fn, line, desc)
    proj._anchor_defined_in[name] = current_file


def _add_anchor(proj, name, *, desc=None, at=None):
    """アンカーマーカーを重複検査つきでタイムラインへ置く（anchor() / scene() 共通）"""
    marker = _AnchorMarker(name, at)
    _register_anchor_owner(proj, name, owner=marker, desc=desc)
    proj.objects.append(marker)


def anchor(name, at=None):
    """現在のレイヤー位置（at を渡せばその時刻）に名前つきのアンカーを登録する。

    at: アンカーを打つ時刻（秒・アンカー名・Cue）。None はレイヤーの順次カーソルの位置。
    語や Object の時刻を別のレイヤーへ渡す口（anchor("答え", at=say.at("答え")) と書き、
    別のレイヤーで cue("答え") や @ "答え" で引く）。カーソルは進めない。
    """
    proj = current_project()
    if proj is None:
        raise RuntimeError("anchor()にはアクティブなProjectが必要です")
    if at is not None:
        _require_when("anchor", "at", at)
    _add_anchor(proj, name, at=at)


class _PauseFactory:
    """pause.time(N) / pause.until(時刻) でPauseを生成・登録するファクトリ（時刻は秒・アンカー名・Cue）"""
    def time(self, duration):
        p = Pause().time(duration)
        if current_project() is not None:
            current_project().objects.append(p)
        return p

    def until(self, name):
        p = Pause().until(name)
        if current_project() is not None:
            current_project().objects.append(p)
        return p


pause = _PauseFactory()


def scene(name, duration=None, *, size=None, info=None):
    """シーンのコンテキストマネージャ（アクティブProjectに対して動作）。

    レイヤーファイル内で `with scene("intro", 5): ...` のように使う。
    duration を省くと、場面の終わり（順次カーソル）を次のコマの格子へ切り上げた所まで詰める。
    場面の頭と終わりはアンカー "intro.start" / "intro.end"（他レイヤーは cue("intro.end") などで合わせる）。
    p.scene() と同義だが current_project() を暗黙に使う（anchor/pause と同様）。
    name は名札の ID の段になるので、空でない str で '/' と ':' を含まないこと（違えば ValueError）。
    info: 名札の info（JSON にできる値の dict。例 {"src": "台本.md:120"}）。with の中で作った
    Object の名札の info へ継ぐ（内側の with tag(...)・obj.tag(...) の値が勝つ）。どの鍵にも入らない。
    size: world の寸法 (幅, 高さ)（各辺 8192・2000万画素まで。省略は画面と同じ）。size か
    sc.zoom(...) があればカメラつきの場面になり、with の中で作った映像の Object（メンバー）は
    world へ重ねてから sc.zoom の範囲で画面へ映る（メンバーの move は world への比率）。
    drawtext 系（text・字幕・counter）と sc.screen(obj) した物は画面に固定される。
    """
    proj = current_project()
    if proj is None:
        raise RuntimeError("scene()にはアクティブなProjectが必要です")
    return Scene(proj, name, duration, size=size, info=info)


# --- 名札（tag）・文脈 --------------------------------------------------------
#
# 名札の ID = 文脈（with scene(...) と with tag(...) の入れ子の名前を / でつなぐ）＋葉。
# 明示の葉（obj.tag(名前)）は同じ文脈で一意で、アンカー「ID.start」「ID.end」を兼ねる。
# 名札の無い Object の自動の葉（種類#n）は nametags.rows が作る（手掛かりで、正ではない）。
# 名札・info・site・文脈はどの鍵にも入れない（同一出力なら同一鍵）。

def _require_tag_name(fn, name, *, what="名札の名前"):
    """名札の名前（obj.tag の葉・with tag の段・場面の名前）の検証。値をそのまま返す。

    空でない str で、'/'（文脈の区切り）と ':'（部品の区切り。部品の ID は「名札の ID:部品名」）を
    含まない。型違いは TypeError、空・空白だけ・'/' や ':' を含むものは ValueError。
    場面の名前も名札の ID の段になるので同じ規則で検証する（what で文言の主語だけ変える）。
    """
    if not isinstance(name, str):
        raise TypeError(f"{fn}: {what}は文字列で指定してください: {name!r}")
    if not name.strip():
        raise ValueError(f"{fn}: {what}は空でない文字列にしてください: {name!r}")
    bad = [c for c in "/:" if c in name]
    if bad:
        raise ValueError(
            f"{fn}: {what}に {' と '.join(repr(c) for c in bad)} は使えません: {name!r}"
            f"（'/' は文脈の区切り（場面/名前）、':' は部品の区切り（名札の ID:部品名）です）")
    return name


def _require_info(fn, info, *, flat=False):
    """名札・場面・部品の info（JSON にできる値の dict）を検証し、JSON に通した写しを返す。

    値は JSON にできるもの（文字列・数・真偽・None・list・dict）だけ。tuple は list に、
    dict のキーは文字列になる（JSON の決まり）。写しなので、渡した dict を後で書き換えても
    控えは変わらない。dict でないもの・JSON にできない値（関数・set・Object など）は
    TypeError、NaN / ±Infinity（と循環する入れ子）は ValueError。
    flat=True は **info で受けた info（obj.tag・with tag・obj.part）で、キー 'info' は ValueError
    （info={…} と書くと、行の info の中に 'info' が入れ子になって読む側に届かない。
    scene の info= とは書き方が違う）。
    """
    if not isinstance(info, dict):
        raise TypeError(f"{fn}: info は dict で指定してください: {info!r}")
    if flat and "info" in info:
        raise ValueError(
            f"{fn}: info={{…}} とは書けません（info のキー 'info' は使えません）。info は"
            f" {fn}(…, src='台本.md:3') のようにキーワード引数で平らに渡します"
            f"（info={{…}} と書くと info の中に 'info' が入れ子になります。scene(…, info={{…}}) とは"
            f"書き方が違います）")
    try:
        text = _json.dumps(info, ensure_ascii=False, allow_nan=False)
    except TypeError as e:
        raise TypeError(
            f"{fn}: info の値は JSON にできるもの（文字列・数・真偽・None・list・dict）"
            f"だけです: {e}") from None
    except ValueError as e:
        raise ValueError(
            f"{fn}: info に NaN / Infinity（や循環する入れ子）は使えません: {e}") from None
    return _json.loads(text)


class _TagScope:
    """with tag(名前, **info): の文脈（中で作った Object の名札の ID に「名前/」の段を足す）"""
    __slots__ = ("name", "info")

    def __init__(self, name, info):
        self.name = name
        self.info = info

    def __enter__(self):
        push_scope(self)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        # 文脈は例外のときも戻す（Scene.__exit__ と同じ）
        pop_scope(self)
        return False

    def __repr__(self):
        return f"tag({self.name!r})"


def tag(name, **info):
    """名札の文脈を返す（with tag("名前", **info): の中で作った Object の ID は「名前/葉」）。

    with scene(...) と同じ文脈のスタックに積み、入れ子の名前を / でつなぐ
    （with scene("s", 5): with tag("図"): の中の obj.tag("棒") は "s/図/棒"）。
    info（JSON にできる値。tag("図", block="A") のようにキーを平らに渡す。info={…} は ValueError）は
    中の Object の名札の info へ継ぐ（外の文脈から継ぎ、内側が勝つ）。
    名前は空でない文字列で、'/' と ':' を含まない。文脈の名札はアンカーを張らない
    （アンカー「ID.start」「ID.end」を兼ねるのは Object に付けた obj.tag(名前) の ID）。
    名札・info はどの鍵にも入らない（付けても出力・render_key は変わらない）。
    """
    _require_tag_name("tag", name)
    return _TagScope(name, _require_info("tag", info, flat=True))


def _scope_path(scope):
    """文脈の列（Scene・with tag の段）の名前を / でつないだ文字列（文脈が無ければ ""）"""
    return "/".join(str(entry.name) for entry in scope)


def _scope_info(scope):
    """文脈の列の info を外側から順に重ねた dict（内側が勝つ）"""
    merged = {}
    for entry in scope:
        merged.update(getattr(entry, "info", None) or {})
    return merged


def _scope_scene(scope):
    """文脈の列の一番内側の Scene（無ければ None）"""
    for entry in reversed(scope):
        if isinstance(entry, Scene):
            return entry
    return None


def _scene_id(scope):
    """一番内側の場面の ID（文脈の列のその場面までの段を / でつないだもの。無ければ None）"""
    for i in range(len(scope) - 1, -1, -1):
        if isinstance(scope[i], Scene):
            return _scope_path(scope[:i + 1])
    return None


def _tag_id(scope, leaf):
    """文脈の列と葉から名札の ID を作る（文脈が無ければ葉そのもの）"""
    ctx = _scope_path(scope)
    return f"{ctx}/{leaf}" if ctx else leaf


def _site_label(fn, line, layer_file):
    """作った行の表示「パス:行」（レイヤーのフォルダからの相対。外なら basename）。

    絶対パスは出さない（時刻表・レビュー・レイヤーキャッシュのメタへそのまま書く）。
    "<string>" のような実体の無い名前はそのまま。区切りは '/'。fn が無ければ None。
    """
    if not fn:
        return None
    name = str(fn)
    if not name.startswith("<"):
        rel = None
        if layer_file:
            try:
                rel = os.path.relpath(os.path.abspath(name),
                                      os.path.dirname(os.path.abspath(layer_file)))
            except ValueError:   # 別のドライブ（Windows）
                rel = None
        outside = (rel is None or os.path.isabs(rel) or rel == os.pardir
                   or rel.startswith(os.pardir + os.sep)
                   or rel.startswith(os.pardir + "/"))
        name = os.path.basename(name) if outside else rel
    name = name.replace("\\", "/")
    return f"{name}:{line}" if line else name


def _user_site():
    """利用者のコードの、いま Object を作っている行（_site_label の形。無ければ None）"""
    fn, line = _user_call_site()
    proj = current_project()
    layer = getattr(proj, "_current_layer_file", None) if proj is not None else None
    return _site_label(fn, line, layer)


def _register_tag_id(proj, tid, owner, desc):
    """名札・場面の ID を Project に登録する（同じ文脈の葉の重複を ValueError で止める）。

    名札（obj.tag）と場面（scene）は同じ名前空間で、どちらもアンカー「ID.start」「ID.end」を張る。
    重複の見方はアンカー（_register_anchor_owner）と同じ2段: 同じレイヤーの1回の実行の中は
    proj._layer_tag_sites（_exec_layer が実行ごとに空にする。Plan / Render の再実行は別の実行）、
    別のレイヤーは proj._tag_defined_in（ID → レイヤーファイル）。どちらも ValueError。
    同じ owner の登録のやり直しは許す。desc はエラー表示用の書き方（"tag('x')" / "scene('x')"）。
    """
    current_file = proj._current_layer_file or "(unknown)"
    fn, line = _user_call_site()
    sites = getattr(proj, "_layer_tag_sites", None)
    if sites is None:
        sites = proj._layer_tag_sites = {}
    defined_in = getattr(proj, "_tag_defined_in", None)
    if defined_in is None:
        defined_in = proj._tag_defined_in = {}
    ctx = tid.rsplit("/", 1)[0] if "/" in tid else ""
    where_ctx = f"文脈 '{ctx}'" if ctx else "文脈の外（場面・with tag の外）"
    prev = sites.get(tid)
    if prev is not None and prev[0] is not owner:
        _, prev_fn, prev_line, prev_desc = prev
        where = f"{prev_line}行目" if prev_line else "行番号不明"
        if prev_fn and fn and os.path.normcase(prev_fn) != os.path.normcase(fn):
            where = f"{os.path.basename(prev_fn)} の {where}"
        now = f"{line}行目の " if line else ""
        raise ValueError(
            f"名札 '{tid}' は{where_ctx}で既に使われています（{where}: {prev_desc}）。"
            f"{now}{desc} で同じ名前を使おうとしました。\n"
            f"名札の名前（葉）と場面の名前は同じ文脈の中で一意にしてください"
            f"（どちらもアンカー '{tid}.start' / '{tid}.end' を張るので、2つあると時刻が1つに決まりません）。")
    other = defined_in.get(tid)
    if other is not None and other != current_file:
        raise ValueError(
            f"名札 '{tid}' は既に '{os.path.basename(str(other))}' で使われています"
            f"（'{os.path.basename(str(current_file))}' の {desc} で同じ名前は使えません）。"
            f"名札の名前（葉）と場面の名前は同じ文脈の中で一意にしてください。別のレイヤーでは"
            f"別の名前にするか、with scene(...) / with tag(...) で文脈を分けてください。")
    sites[tid] = (owner, fn, line, desc)
    defined_in[tid] = current_file


def _register_tag_owner(proj, tid, owner, leaf):
    """名札の ID を Project に登録する（同じ文脈の葉の重複を ValueError で止め、アンカーを張る）。

    重複の検査は _register_tag_id（場面の名前と同じ名前空間）。通れば、アンカー「ID.start」
    「ID.end」を同じ重複管理（_register_anchor_owner）に載せる（anchor() の名前と重なれば、
    そちらの検査が止める）。
    """
    desc = f"tag('{leaf}')"
    _register_tag_id(proj, tid, owner, desc)
    _register_anchor_owner(proj, f"{tid}.start", owner=owner, desc=desc, shown=tid)
    _register_anchor_owner(proj, f"{tid}.end", owner=owner, desc=desc, shown=tid)
    # このパスの名札の持ち主（タイムラインに無い Object のアンカーは _resolve_anchors が
    # _offline_tag_owners から張る。パスの頭で空にする）
    owners = getattr(proj, "_tag_owners", None)
    if owners is None:
        owners = proj._tag_owners = {}
    owners[tid] = owner


def _offline_tag_owners(project):
    """名札の Object のうち、タイムラインに無く、連結の中の位置で時刻が決まるもの（(ID, Object) の列）。

    audio_sequence に消費された音声（_sequence_slot）だけが対象。Project._resolve_anchors が
    その「ID.start」「ID.end」を Cue と同じ解き方（連結の開始 + 連結の中の位置。end は尺が決まって
    いるときだけ）で張り、循環の検出（_anchor_definers）も同じ持ち主をたどる。transition・
    morph_to などに消費された Object の名札は時刻が決まらない（参照すると _anchor_time が原因を言う）。
    """
    owners = getattr(project, "_tag_owners", None) or {}
    on_timeline = {id(o) for o in project.objects}
    out = []
    for tid, owner in owners.items():
        if id(owner) in on_timeline:
            continue
        # 連結（入れ子の連結も）をたどった先がタイムラインに置かれているものだけ（置かれていない
        # 連結の開始は決まらない。_owner_start の partial は今の start_time を返してしまう）
        node, seen = owner, set()
        while getattr(node, "_sequence_slot", None) is not None and id(node) not in seen:
            seen.add(id(node))
            node = node._sequence_slot[0]
        if node is not owner and id(node) in on_timeline:
            out.append((tid, owner))
    return out


def _tag_anchor_reason(project, name):
    """名札のアンカー（ID.start / ID.end）の時刻が決まらない原因の文（名札のアンカーでなければ None）"""
    base, dot, edge = name.rpartition(".")
    if not dot or edge not in ("start", "end"):
        return None
    owner = (getattr(project, "_tag_owners", None) or {}).get(base)
    if owner is None:
        return None
    if (not any(o is owner for o in project.objects)
            and not any(o is owner for _tid, o in _offline_tag_owners(project))):
        return (f"名札 '{base}' の Object がタイムラインに置かれていません（transition・"
                f"video_sequence・morph_to などに消費された Object の時刻は決まりません）。"
                f"タイムラインに置いた Object（合成・連結の結果の Object）に名札を付けてください")
    if edge == "end" and getattr(owner, "duration", None) is None:
        return (f"名札 '{base}' の Object の尺が確定していません。"
                f"time(秒)・スライス・until() で尺を決めてください")
    return None


def _apply_tag(obj, name, info):
    """obj.tag(名前, **info) の本体（検証・重複の検査・アンカーの登録・info の上書き）。

    ID は Object を作ったときの文脈（obj._scope）＋名前。同じ名前で付け直すのは info を
    足すだけ。別の名前への付け替えは ValueError（アンカーの登録が古い名前に残らないように）。
    現在の Project が無ければ、検査と登録はせず ID と info だけを置く。
    """
    _require_tag_name("tag", name)
    info = _require_info("tag", info, flat=True)
    tid = _tag_id(getattr(obj, "_scope", ()) or (), name)
    old = getattr(obj, "_tag", None)
    if old is not None and old != tid:
        raise ValueError(
            f"tag: この Object には既に名札 '{old}' が付いています（'{tid}' への付け替えは"
            f"できません）。1つの Object に付ける名札は1つです")
    proj = current_project()
    if proj is not None and old is None:
        _register_tag_owner(proj, tid, obj, name)
    obj._tag = tid
    obj._info.update(info)


# --- カメラつきの場面を解く（Render pass の _resolve_anchors の直後。T27・T28）--------

def _camera_scene_of(obj):
    """obj を world へ重ねるカメラつきの場面（文脈の列の一番内側。無ければ None）"""
    for entry in reversed(getattr(obj, "_scope", ()) or ()):
        if isinstance(entry, Scene) and entry._has_camera():
            return entry
    return None


def _is_screen_fixed(obj):
    """カメラつきの場面の中で画面に固定される物か（drawtext 系と sc.screen(obj) した物）"""
    return obj.media_type == "text" or bool(getattr(obj, "_on_screen", False))


def _cam_rel(project, start, value, fn, name):
    """zoom の at / land を場面の頭からの秒にする（数値はそのまま。名前・Cue は _abs_seconds で解く）"""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        # 数値は場面の頭からの秒。場面の頭を足してから _abs_seconds を通す（T28）
        _abs_seconds(project, start + value, what=f"{fn} の {name}")
        return value
    t = _abs_seconds(project, value, what=f"{fn} の {name}")
    rel = t - start
    if rel < -_CUE_NEG_TOL:
        raise ValueError(
            f"{fn}: {name}（{_when_text(value)} = {t:.6f} 秒）が場面の頭（{start:.6f} 秒）より"
            f"前です。カメラの動きは場面の中に置いてください")
    return max(rel, 0.0)


def _resolve_camera_scenes(project):
    """カメラつきの場面（size か zoom のある scene）を数値に解き、合成の役を決める。

    project._cam_roles（id(Object) → (場面, "member" か "fixed")）を置き、場面には
    _cam（camera.Camera）と _head_frame（場面の頭のコマ）を置く。カメラつきの場面が無ければ
    _cam_roles は空（合成のループは今までと同じグラフを組む）。
    箱は素材の probe と Object._generated_dims だけで決め、チェックポイントを焼く前に呼ぶ
    （キャッシュの有無で変わらない）。
    """
    from scriptvedit.objects import Object as _Object
    from scriptvedit.filters.video import _member_box, _tpad_first_frame
    roles = {}
    project._cam_roles = roles
    all_scenes = getattr(project, "_scenes", None) or []
    scenes = [s for s in all_scenes if s._has_camera()]
    # カメラの無い場面でも screen(on=) の点は解く（world＝画面の恒等のカメラで写す）
    pinned = [s for s in all_scenes if not s._has_camera() and s._has_screen_on()]
    if not scenes and not pinned:
        return
    fps = project.fps
    screen = (int(project.width), int(project.height))
    vids = sorted([o for o in project.objects if isinstance(o, _Object) and o.has_video],
                  key=lambda o: o.priority)
    for sc in scenes:
        fn = f"scene '{sc.name}'"
        if any(isinstance(e, Scene) and e._has_camera() for e in sc._outer_scope):
            raise ValueError(
                f"{fn}: カメラつきの場面（size か zoom のある scene）は入れ子にできません。"
                f"外側か内側のどちらかだけにカメラを付けてください")
        spec = next((s for s in getattr(project, "_layer_specs", ())
                     if s["filename"] == sc._layer_file), None)
        if spec is not None and spec.get("cache", "off") != "off":
            raise ValueError(
                f"{fn}: カメラつきの場面を含むレイヤーに cache= は使えません"
                f"（{os.path.basename(str(sc._layer_file))} の cache='{spec['cache']}'）")
        members = [o for o in vids if _camera_scene_of(o) is sc and not _is_screen_fixed(o)]
        fixed = [o for o in vids
                 if _is_screen_fixed(o) and any(e is sc for e in (o._scope or ()))]
        for o in members:
            blend = next((e for e in o.effects if e.name == "blend_mode"), None)
            if blend is not None and blend.params.get("mode") != "normal":
                raise ValueError(
                    f"{fn}: blend_mode のメンバーは world へ重ねられません（{o.source}）。"
                    f"sc.screen(obj) で画面に固定するか、場面の外で重ねてください")
        if members:
            pos = [i for i, o in enumerate(vids) if any(o is m for m in members)]
            inside = {id(o) for o in members} | {id(o) for o in fixed}
            for o in vids[pos[0]:pos[-1] + 1]:
                if id(o) not in inside:
                    raise ValueError(
                        f"{fn}: 場面の外の物（{o.source}）がメンバーの重なり順の間に入っています。"
                        f"場面の画は1枚で重なるので、間に入れられません（priority を見直してください）")
        world = sc.size or screen
        start = _abs_seconds(project, f"{sc.id}.start", what=f"{fn} の頭")
        head = _tpad_first_frame(start, fps)
        planned = []
        prev_end = 0.0
        for z in sc._zooms:
            zf = f"{fn}.zoom"
            at = _cam_rel(project, start, z.at, zf, "at")
            land = _cam_rel(project, start, z.land, zf, "land")
            if at is None and land is None:
                at = prev_end
            at_r, dur_r = _require_span(zf, at, land, None if z.dur == 1.0 else z.dur, 1.0)
            prev_end = at_r + dur_r
            if z._uses_cue():
                # 名前・Cue で書いた動きのコマは mv.start / mv.end と同じ Cue を解いて決める
                # （`obj @ mv.end` の物と着地のコマが同じ秒になる）。浮動小数の誤差で場面の頭より
                # 前のコマにならないよう 0 で止める
                c0, c1 = z._span_cues()
                k0 = max(_tpad_first_frame(_abs_seconds(project, c0, what=f"{zf} の始まり"), fps)
                         - head, 0)
                k1 = max(_tpad_first_frame(_abs_seconds(project, c1, what=f"{zf} の終わり"), fps)
                         - head, 0)
            else:
                # 数値だけで書いた動きは M1 と同じ式（数値だけの Project の出力を変えない。名前・Cue の
                # 動きは mv の Cue を使わなくても上の式になり、1ulp が半コマの境に当たるときだけ M1 と違いうる）
                k0 = _tpad_first_frame(start + at_r, fps) - head
                k1 = _tpad_first_frame(start + at_r + dur_r, fps) - head
            rect = _zoom_rect(zf, z.target, world, members, _member_box)
            z.k0, z.k1 = k0, k1
            planned.append((k0, k1, rect, z))
        planned.sort(key=lambda m: m[0])
        for a, b in zip(planned, planned[1:]):
            # カットの直後に同じコマから動き出す（ken_burns の置き換え: dur=0 で始めの範囲 →
            # at=… で動く）のは重なりではない。カットどうし・動きの後のカットは同じコマに置けない
            cut_then_move = a[0] == a[1] and b[1] > b[0]
            if b[0] < a[1] or (b[0] == a[0] and not cut_then_move):
                raise ValueError(
                    f"{fn}.zoom: 動きが重なっています（{a[3]!r} と {b[3]!r}。場面の頭からのコマ "
                    f"[{a[0]}, {a[1]}] と [{b[0]}, {b[1]}]）。前の動きの終わり以降に置いてください")
        cam = Camera(world, screen, fps)
        for k0, k1, rect, z in planned:
            cam.add_move(k0, k1, rect, z.ease, float(z.margin), z.tilt)
        cam.check_depth(f"{fn}.zoom")
        sc._cam = cam
        sc._head_frame = head
        sc._members = members
        sc._fixed = fixed
        for o in members:
            roles[id(o)] = (sc, "member")
        for o in fixed:
            roles[id(o)] = (sc, "fixed")
        _place_screen_on(project, sc, cam, head, members)
    for sc in pinned:
        start = _abs_seconds(project, f"{sc.id}.start", what=f"scene '{sc.name}' の頭")
        members = [o for o in vids if any(e is sc for e in (o._scope or ()))
                   and not _is_screen_fixed(o)]
        _place_screen_on(project, sc, Camera(screen, screen, fps),
                         _tpad_first_frame(start, fps), members)


def _place_screen_on(project, sc, cam, head, members):
    """sc.screen(obj, on=…, anchor=…) の物の左上（画面の整数の位置）を obj._screen_xy に置く。

    点（world の点か、メンバーの px の点を _member_box の箱と倍率で world へ写した点）が、obj の
    最初のコマ（_tpad_first_frame。enable と同じ丸め）に映る画面の点を Camera.point_to_screen で
    求め、obj の anchor がそこに最も近く来る整数の左上にする（filters/video._anchored_xy）。
    カメラの無い場面は world＝画面の恒等のカメラ。場面がカメラつきの場面の中にあれば、
    その場面のカメラで写す（固定の物はそのカメラの画面に重なるため）。
    """
    from scriptvedit.objects import Object as _Object
    from scriptvedit.filters.video import _anchored_xy, _member_box, _tpad_first_frame
    fps = project.fps
    screen = (int(project.width), int(project.height))
    fn = f"scene '{sc.name}'.screen"
    for o in sc._screen:
        spec = getattr(o, "_screen_on", None)
        if spec is None:
            continue
        on, anchor = spec
        ocam, ohead, omembers = cam, head, members
        outer = _camera_scene_of(o)
        if outer is not None and outer is not sc and outer._cam is not None:
            ocam, ohead, omembers = outer._cam, outer._head_frame, outer._members
        _require_no_position_effect(fn, o)
        if isinstance(on[0], _Object):
            m, (px, py) = on
            if not any(m is x for x in omembers):
                raise ValueError(
                    f"{fn}: on のメンバー（{m.source}）はこの場面のメンバーではありません"
                    f"（with の中で作った映像の Object で、字幕などの drawtext 系や screen() した物を除く）")
            box, scale, reason = _member_box(m, ocam.world)
            if box is None or scale is None:
                raise ValueError(
                    f"{fn}: on のメンバー（{m.source}）の点を world へ写せません（{reason}）。"
                    f"world の点で書いてください")
            wx, wy = box[0] + px * scale[0], box[1] + py * scale[1]
        else:
            wx, wy = on
        k = _tpad_first_frame(o.start_time, fps) - ohead
        try:
            sx, sy = ocam.point_to_screen(wx, wy, k)
        except ValueError as e:
            raise ValueError(f"{fn}: on で点に付ける物（{o.source}）の点を画面へ写せません: {e}") from None
        xy, reason = _anchored_xy(o, screen, (sx, sy), anchor)
        if xy is None:
            raise ValueError(
                f"{fn}: on で点に付ける物（{o.source}）の寸法が決まりません（{reason}）。"
                f"寸法が宣言で決まる物（素材・text_image・stills / frames / 図）で書いてください")
        o._screen_xy = xy


def _zoom_rect(fn, target, world, members, member_box):
    """zoom の的 → world の矩形 (x0, y0, x1, y1)"""
    if target is None:
        return (0.0, 0.0, float(world[0]), float(world[1]))
    if isinstance(target, tuple) and len(target) == 4:
        return target
    obj, sub = (target if isinstance(target, tuple) else (target, None))
    if not any(obj is m for m in members):
        raise ValueError(
            f"{fn}: 的の Object（{obj.source}）はこの場面のメンバーではありません"
            f"（with の中で作った映像の Object で、字幕などの drawtext 系や screen() した物を除く）")
    box, scale, reason = member_box(obj, world)
    if box is None:
        raise ValueError(
            f"{fn}: 的の Object（{obj.source}）の箱が決まりません（{reason}）。"
            f"的にできるのは、move が定数で、寸法が宣言で決まり（素材・text_image・stills / frames / 図）、"
            f"式で寸法を変える Effect が無いメンバーです。world の矩形で書いてください")
    if sub is None:
        return box
    if scale is None:
        raise ValueError(
            f"{fn}: 的の Object（{obj.source}）の中の矩形を world へ写せません（{reason}）。"
            f"矩形なしでメンバーそのものを的にするか、world の矩形で書いてください")
    sx, sy = scale
    return (box[0] + sub[0] * sx, box[1] + sub[1] * sy,
            box[0] + sub[2] * sx, box[1] + sub[3] * sy)
