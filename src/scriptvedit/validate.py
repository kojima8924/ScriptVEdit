# -*- coding: utf-8 -*-

import math as _math
import difflib as _difflib

# --- scriptvedit 内モジュール（循環しないので先頭で import する）---
from scriptvedit.expr import Expr
from scriptvedit.state import _PLACEMENT_ANCHORS, _suggest_hint


# --- Effect用バリデーションヘルパー ---

_COLOR_NAME_RGB = {
    "black": (0, 0, 0), "white": (255, 255, 255),
    "red": (255, 0, 0), "green": (0, 128, 0), "lime": (0, 255, 0),
    "blue": (0, 0, 255), "yellow": (255, 255, 0), "cyan": (0, 255, 255),
    "magenta": (255, 0, 255), "gray": (128, 128, 128), "grey": (128, 128, 128),
    "orange": (255, 165, 0), "purple": (128, 0, 128), "pink": (255, 192, 203),
    "brown": (165, 42, 42), "navy": (0, 0, 128),
}

# `ffmpeg -colors` が公開する組み込み色名（大文字小文字は区別しない）。
# 実行時にffmpegへ問い合わせると最小環境で構築時検証できないため、安定した
# libavutilの色名集合を本体へ保持する。CSS専用の transparent 等は含めない。
_FFMPEG_COLOR_NAMES = frozenset("""
aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond
blue blueviolet brown burlywood cadetblue chartreuse chocolate coral
cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray
darkgreen darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred
darksalmon darkseagreen darkslateblue darkslategray darkturquoise darkviolet
deeppink deepskyblue dimgray dodgerblue firebrick floralwhite forestgreen
fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow honeydew
hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen
lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgreen
lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray
lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine
mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue
mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream
mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered
orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff
peru pink plum powderblue purple red rosybrown royalblue saddlebrown salmon
sandybrown seagreen seashell sienna silver skyblue slateblue slategray snow
springgreen steelblue tan teal thistle tomato turquoise violet wheat
white whitesmoke yellow yellowgreen
""".split())


def _parse_color_rgb(color):
    """色名/16進文字列を (R, G, B) タプルに変換（drop_shadow/outline のgeq色付け用）"""
    if not isinstance(color, str) or not color:
        raise ValueError(f"color には色名か16進(#RRGGBB)の文字列を指定してください: {color!r}")
    s = color.strip().lower()
    if s.startswith("#"):
        s = s[1:]
    elif s.startswith("0x"):
        s = s[2:]
    else:
        if s in _COLOR_NAME_RGB:
            return _COLOR_NAME_RGB[s]
        raise ValueError(
            f"未対応の色名です: '{color}'。"
            f"対応色名: {', '.join(sorted(_COLOR_NAME_RGB))} または16進(#RRGGBB)")
    if len(s) != 6 or any(c not in "0123456789abcdef" for c in s):
        raise ValueError(f"16進カラーは #RRGGBB / 0xRRGGBB 形式で指定してください: '{color}'")
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def _validate_ffmpeg_color(func_name, color):
    """ffmpeg色（色名[@alpha] / 0xRRGGBB[AA]）を検証して返す"""
    if not isinstance(color, str) or not color:
        raise ValueError(f"{func_name}: color には色名か16進の文字列を指定してください: {color!r}")
    s = color.strip()
    if s.startswith("#") or s.lower().startswith("0x"):
        h = s[1:] if s.startswith("#") else s[2:]
        if len(h) not in (6, 8) or any(c not in "0123456789abcdefABCDEF" for c in h):
            raise ValueError(
                f"{func_name}: 16進カラーは #RRGGBB[AA] / 0xRRGGBB[AA] 形式です: "
                f"'{color}'")
        return "0x" + h.upper()

    name, sep, alpha_text = s.partition("@")
    normalized_name = name.lower()
    if normalized_name not in _FFMPEG_COLOR_NAMES:
        hint = _difflib.get_close_matches(normalized_name, _FFMPEG_COLOR_NAMES, n=1)
        suggestion = f"（候補: {hint[0]}）" if hint else ""
        raise ValueError(f"{func_name}: 不正な色名です: '{color}'{suggestion}")
    if sep:
        try:
            alpha = float(alpha_text)
        except (TypeError, ValueError):
            raise ValueError(f"{func_name}: 不正なアルファ指定です: '{color}'") from None
        if not 0.0 <= alpha <= 1.0:
            raise ValueError(
                f"{func_name}: 色のアルファは0〜1で指定してください: '{color}'")
        return f"{normalized_name}@{alpha_text}"
    if not name:
        raise ValueError(f"{func_name}: 無効な色指定です: '{color}'")
    return normalized_name


def _require_number(func_name, param_name, value, lo=None, hi=None):
    """定数数値パラメータの型・範囲検証（Expr/lambda不可）"""
    if isinstance(value, Expr) or callable(value):
        raise ValueError(
            f"{func_name}: {param_name} には Expr/lambda は使えません（定数のみ）")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(
            f"{func_name}: {param_name} は数値で指定してください: {value!r}")
    if not _math.isfinite(value):
        raise ValueError(
            f"{func_name}: {param_name} に NaN/Infinity は使えません: {value!r}")
    if (lo is not None and value < lo) or (hi is not None and value > hi):
        rng = f"{lo if lo is not None else ''}〜{hi if hi is not None else ''}"
        raise ValueError(
            f"{func_name}: {param_name} は {rng} の範囲で指定してください: {value}")
    return value


def _require_choice(func_name, param_name, value, choices):
    """選択肢の検証。choices（並びのある tuple / list）に無い値は ValueError。

    誤記には近い候補を案内する（_suggest_hint）。ハッシュできない値（list など）も
    TypeError ではなく ValueError にする。値はそのまま返す。
    図解アニメ（fx_flow / fx_regex / fx_slots / fx_textmove）の選択肢の検証を1つにまとめたもの。
    """
    try:
        ok = value in choices
    except TypeError:
        ok = False
    if not ok:
        raise ValueError(
            f"{func_name}: {param_name} は {', '.join(repr(c) for c in choices)} の"
            f"いずれかで指定してください: {value!r}{_suggest_hint(value, choices)}")
    return value


def _reject_unknown_keys(func_name, params, valid_keys):
    """**params の未知キー（タイポの可能性大）を構築時に明示エラーにする。

    func_name が None のときはプレフィックス無しの従来文言
    （morph モジュール単体利用時の書式）を維持する。
    エラーメッセージの書式は既存テスト・利用者スクリプトが照合しているため
    変えないこと。
    """
    unknown = set(params) - set(valid_keys)
    if unknown:
        prefix = f"{func_name}: 未知のパラメータ " if func_name else "未知のパラメータ: "
        raise ValueError(
            f"{prefix}{sorted(unknown)}"
            f"（有効なキー: {sorted(valid_keys)}）")


def _validate_placement_anchor(func_name, anchor):
    """move 系 Effect の anchor を検証する（誤記を構築時に拒否）。

    anchor は overlay の配置基準点。誤記（'cetner'）を既定へ黙って戻すと
    半オブジェクト分ずれた絵になり、ffmpeg は正常終了するので気付けない。
    呼び出しは Effect 構築の1箇所（objects.py の Effect.__init__）に集約する。
    """
    if not isinstance(anchor, str):
        raise TypeError(
            f"{func_name}: anchor は文字列で指定してください: {anchor!r}"
            f"（有効な値: {', '.join(_PLACEMENT_ANCHORS)}）")
    if anchor in _PLACEMENT_ANCHORS:
        return anchor
    hint = _suggest_hint(anchor, _PLACEMENT_ANCHORS)
    raise ValueError(
        f"{func_name}: 未知の anchor '{anchor}'。{hint}\n"
        f"有効な値: {', '.join(_PLACEMENT_ANCHORS)}")


def _require_time(func_name, param_name, value, *, lo=None, lo_exclusive=False):
    """時刻・尺パラメータ共通の検証（有限・非bool・下限）。

    time()/show()/pause/scene/@ 等のタイムラインAPIは、NaN・±Infinity・負数を
    受理すると filtergraph や総尺へ黙って伝播する（監査 issue #14 P1）。
    入口で一括拒否する。値は変換せずそのまま返す（int→float 変換で
    コマンド文字列やスナップショットが揺れるのを防ぐ）。
    """
    _require_number(func_name, param_name, value, lo, None)
    if lo is not None and lo_exclusive and value == lo:
        raise ValueError(
            f"{func_name}: {param_name} は {lo} より大きい値が必要です: {value!r}")
    return value


# at・land・dur の食い違いを許す幅（秒。浮動小数の誤差だけを許す）
_SPAN_TOL = 1e-9


def _require_span(fn, at, land, dur, default_dur):
    """動きの区間を at（始まり）・land（終わり）・dur（長さ）から (at, dur) にする。

    at だけ → [at, at + dur]。land だけ → [land − dur, land]。両方 → dur = land − at
    （dur を None 以外で渡して land − at と食い違えば ValueError）。dur が None なら
    default_dur を使う（at・land の両方を書いたときは使わない）。
    at と land の両方が None は ValueError（省いたときの扱いは呼ぶ側が決める）。
    land − dur が負・land が at より前も ValueError。at・land・dur は 0 以上の有限の数。
    dur の範囲（0 を許すか・上限）はここでは見ない（返した dur を呼ぶ側が検証する）。
    返す値はどれも float（int で書いた値・既定の長さも。-0.0 は 0.0 にそろえる）。
    書いた値（at・dur・default_dur）は丸めない。コマの時刻ちょうどの値（30fps の 2/30 秒）を
    小数 9 けたへ丸めると 0.066666667 とコマの時刻より後になり、dur=0 のカットを「at の
    コマから後」で分ける口では1コマ遅れる。前からある口の at をここへ通しても値（鍵）が
    変わらない。
    land から引いて求めた値（land だけのときの at、両方のときの dur）は _span_diff が
    引き算の誤差を取る（land=3.3, dur=1.1 → at=2.2）。そのため小数 9 けた以内で書いた区間は、
    どの書き方でも同じ値になり、Effect.params などの鍵が割れない。小数で書き切れない値は、
    引き算の誤差（1 ulp 程度）の分だけ違うことがある（コマの格子の [10/30, 15/30] 秒を
    land=0.5, dur=5/30 で書くと at=0.33333333333333337、at=10/30 は 0.3333333333333333）。
    dur と default_dur がどちらも None で at だけのときは、長さを None のまま返す。
    """
    if at is None and land is None:
        raise ValueError(f"{fn}: at（始まりの秒）か land（終わりの秒）を指定してください")
    if at is not None:
        _require_number(fn, "at", at, 0, None)
    if land is not None:
        _require_number(fn, "land", land, 0, None)
    if dur is not None:
        _require_number(fn, "dur", dur, 0, None)
    d = default_dur if dur is None else dur
    if land is None:
        return _span_sec(at), (None if d is None else _span_sec(d))
    if at is None:
        if d is None:
            raise ValueError(f"{fn}: land だけを書くときは dur も指定してください")
        start = _span_diff(land, d)
        if start < 0:
            raise ValueError(
                f"{fn}: land（{land:g} 秒）− dur（{d:g} 秒）が負です"
                f"（動きの始まりが 0 秒より前になります）。land を遅らせるか dur を縮めてください")
        return start, _span_sec(d)
    span = _span_diff(land, at)
    if span < 0:
        raise ValueError(f"{fn}: land（{land:g} 秒）は at（{at:g} 秒）より後にしてください")
    if dur is not None and abs(float(dur) - (float(land) - float(at))) > _SPAN_TOL:
        raise ValueError(
            f"{fn}: dur（{dur:g} 秒）が land − at（{span:g} 秒）と食い違っています"
            f"（at・land・dur のうち2つだけを書いてください）")
    return _span_sec(at), (span if dur is None else _span_sec(dur))


def _span_sec(v):
    """_require_span が返す書いた秒（float。丸めない。-0.0 は 0.0 にそろえる）"""
    return float(v) + 0.0


def _span_diff(a, b):
    """_require_span が land から引いて求める秒 a − b（float。-0.0 は 0.0 にそろえる）。

    差が小数 9 けたの値から引き算の浮動小数の誤差の幅（a・b の大きい方の 4 ulp）しか
    離れていなければ、その値にそろえる（3.3 − 1.1 = 2.1999999999999997 → 2.2。小数 9 けた
    以内で書いた区間の値を、at で書いた値と同じにする）。それより離れていれば引いた値のまま
    （20/30 − 0 などのコマの時刻ちょうどの値を、丸めてコマの時刻からずらさない）。
    """
    a, b = float(a), float(b)
    v = a - b
    r = round(v, 9)
    if abs(r - v) <= 4 * _math.ulp(max(abs(a), abs(b))):
        v = r
    return v + 0.0
