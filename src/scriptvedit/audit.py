# -*- coding: utf-8 -*-
"""p.audit(): 動画の品質lint（レンダ前チェック）。

過去の人間レビューで繰り返し指摘された品質問題と、`~` 品質ヒントの契約
（未対応opは通常処理・実行時警告は出さない→報告はaudit側に集約する）を
静的に検査する。エラーにはせず、findings のリストを返す。

ルール一覧（code / severity）:
  quality-hint-ignored (info)    … `~` を付けたが軽量代替の無いop（通常処理される）
  text-too-small (warning/info)  … 文字が小さい（1080p換算 32px未満=warning, 44px未満=info）
  text-no-decoration (warning/info) … 縁取り・影・下地のいずれも無い文字（背景に溶ける）。
                                   configure(background_color=) で明示した単色の背景だけの
                                   上にあり、文字色とのコントラスト比が 4.5 以上なら info
                                   （render() から呼ばれたときは、透過出力
                                   （alpha=True・連番PNG）なら格下げしない。単独の
                                   p.audit() は出力先を知らないので不透明を仮定する）
  offscreen-placement (warning)  … x/y が 0..1 の比率の外（画面外で描画されない）
  text-overflow (warning)        … 推定描画幅がフレーム幅（safe area差引）を超える
  outside-duration (warning)     … 表示区間が動画の総尺と交差しない（一切映らない）
  font-missing-glyph (warning)   … 解決したフォントに日本語グリフが無い（豆腐になる）
  ※ 文字の4項目（text-too-small / text-no-decoration / text-overflow /
    font-missing-glyph）は text_image() の画像にも効く。画像は文字サイズ・装飾・
    寸法を Object に申告しており、resize / scale の倍率を掛けた画面上の実寸で見る
  audio-overlap-no-duck (warning)… BGM 役（duck_under / loop / mute を持つ音声）と、それが
                                   ダックしていない音声が1秒以上重なる（BGM 役が無ければ
                                   全ての組を調べる。前景同士の重なりは数えない。
                                   sfx() は各発音区間で判定。mute(db=None) で無音の
                                   区間は鳴っていないと数える。組の件数も示す）
  bgm-loop (info)                … crossfade なしの loop() 使用（短い曲のループは人間に
                                   気付かれやすい。loop(crossfade=…) なら出さない）
  bgm-too-short (warning)        … BGM（duck_under / mute を持つ音声。loop は除く）の実尺が表示区間より
                                   短い（実尺より後ろが全部 mute(db=None) の無音なら出さない）
  no-normalize-audio (info)      … 音声があるのに normalize_audio() 未設定
  web-content-uninspected (info) … Canvas/DOM内部は静的lint対象外。storyboard確認を促す
  morph-sdf-crossfade (warning)  … morph_to（sdf）の2枚が重ならない／輪郭が取れない
                                   （形が動かず、実質クロスフェードになる）
  cue-approx (info)              … say.at("語") の語の時刻が近似（漢字・英数字の途中など。
                                   tts_marks の精度 approx）
  text-too-brief (info)          … 読み上げない字（skim を除く。6 字以上）の見えている秒が
                                   min_show（既定 1.0 秒）未満（_text_items の字の項目で見る）
  unread-too-fast (warning/info) … 読み上げない字が unread_min_chars（既定 20）字以上で
                                   unread_cps（既定 8）字/秒を超える（単独の字と、見え始めが
                                   0.5 秒以内に揃う字の組）。warning は spoken=False の字か
                                   読み上げる字のある Project だけ。skim の字はいつも info
  text-outside-safe (warning/info) … 画面の矩形が確定した字（時刻表の矩形の精度が exact の part と
                                   text_image() の Object。図の字は除く）が画面の外へ出る（warning）／各辺 2.5% の安全域から
                                   出る（info）
  text-crowded (warning/info)    … 確定の矩形の字どうしが 0.3 秒以上同時に見え、あきが
                                   max(text_gap × 高さ/1080, 0.5 × 小さい方の size) 未満（重なりも。
                                   不足 1px 以内は info。両方が読み上げる字・同じ block の組は比べない）
  layer-cache-uninspected (info) … レイヤーキャッシュから再生したレイヤー（中身を点検しない。
                                   レイヤーごとに1件）
  camera-upscale (warning)       … カメラつきの場面のメンバーの画素が寄りで 1.5 倍を超えて引き伸ばされる
  label-during-move (info)       … 読み上げない字（skim を除く。6 字以上）の見え始めが、持ち主の
                                   Object の動き（時刻表の moving）かカメラの動き（場面の moves）の
                                   内側（両端から 0.1 秒以上）にある
  ※ text-too-small は obj.part(size=) の字にも効く（Object の resize / scale の縦の倍率を掛けた
    画面上の大きさ。装飾の規則は当てない）。カメラつきの場面のメンバー（画面に固定の物を除く）の
    text_image と part の字には、場面で一番引いた倍率（時刻表の scenes[].zoom の最小）も掛ける
  ※ 矩形と動きの区間は時刻表（wheremap.build。p.timetable() と同じ表）からだけ読み、配置を
    点検の側で計算しない

音の実測（p.audit(source=) のときだけ。_audit_audio_measured。source なしの p.audit() と
render(strict=True) は測定の JSON を読まず ffmpeg も起動しない）:
  bgm-under-voice (warning)      … 前景も BGM 役も鳴るコマ（0.1 秒）の「前景 M − BGM M」の中央値が
                                   bgm_under_voice（既定 6 dB）未満（start・end は差が最小の 10 秒）
  loudness-range (info)          … source の LRA が lra_max（既定 10 LU）を超える
  audio-balance (info)           … まとめ1件（統合・true peak・LRA・bed_ratio・差の中央値と P10・P90）

指摘の形: {severity, code, message} に、あるものだけ start・end（タイムラインの秒）・
ref（名札の ID。nametags.object_ids）・part（部品名）・rect（画面の px）・data（字数・秒・基準など）。
code と既定の重さの表は _CODES。configure(audit={"levels": {code: 'warning'|'info'|'off'},
"min_show": 秒, "unread_cps": 字/秒, "unread_min_chars": 字, "text_gap": px, "bgm_under_voice": dB,
"lra_max": LU}) で重さと数を変える（levels は全 code に効く。_merge_rules が検証する）。

severity の使い分け: warning=過去に人間レビューで実際に差し戻された類、
info=判断が分かれる・意図的な場合もある注意喚起。

過検出を避ける方針: 判定不能（Expr が数値評価できない・フォントが解析できない等）は
「報告しない」側へ倒す。位置は 6 点サンプルの全点が画面外のときだけ報告する
（スライドイン/アウトの一部が画面外なのは正常なため）。
"""

import bisect
import difflib
import math
import os
import re
import struct
import unicodedata

from scriptvedit.audio import _duck_targets
from scriptvedit.cache import _is_cache_artifact_path, _respects_fast_hint
from scriptvedit.filters.audio import (
    _audio_window, _has_time_shift, _is_bed, _silent_spans, _sounding_intervals)
from scriptvedit.nametags import _shown_duration, object_ids as _object_ids
from scriptvedit.nametags import cues as _nametag_cues
from scriptvedit.expr import Const
from scriptvedit.filters.video import _fps_fraction, _tpad_first_frame
from scriptvedit.increment import _layout as _increment_layout
from scriptvedit.loudness import _ensure_stems, _measure_source, _stem_groups
from scriptvedit.timeline import _camera_scene_of, _is_screen_fixed
from scriptvedit.validate import _parse_color_rgb
from scriptvedit.wheremap import build as _timetable_build
from scriptvedit.warn import _warn


# 文字サイズの目安（1080p基準。人間レビュー由来: 本文44px以上・注釈32px以上）
_TEXT_MIN_PX_1080 = 32
_TEXT_BODY_PX_1080 = 44

# 音声の重なり判定のしきい値[秒]（SFXの一瞬の重なりまで警告しない）
_OVERLAP_MIN_SEC = 1.0

# audio-overlap-no-duck のメッセージに列挙する組の上限（件数は全体を数える）
_OVERLAP_SHOW_MAX = 3

# 音の鳴る区間（sfx の発音区間・mute の無音を引いた区間）・BGM 役の判定は
# filters/audio.py の _sounding_intervals / _is_bed（viz・レビューと共用）

# 位置アニメーションのサンプル点（u=0,0.2,…,1 の6点）。
# 全点が範囲外のときだけ offscreen-placement を報告する
_SAMPLE_US = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)

# 「px を比率のつもりで渡した」疑いを持つ下限（0..1 の比率としては明らかに過大）
_PX_SUSPECT_MIN = 1.5

# はみ出し判定: フレーム幅から safe area 5% を差し引いた幅の 1.05 倍超で報告
# （幅推定は size×文字数の粗い近似なので、閾値に余裕を持たせる）
_SAFE_AREA_RATIO = 0.95
_OVERFLOW_TOLERANCE = 1.05

# 文字幅の粗い推定係数（全角=size, 半角=size*0.5）
_HALFWIDTH_RATIO = 0.5

# 位置・文字幅を検査するテキスト種別（drawtext ベースで x/y/size を持つもの）
_DRAWTEXT_KINDS = ("text", "typewriter", "counter")


def _finding(severity, code, message, obj=None, **extra):
    """指摘1件。extra は値が None でないものだけ載せる（start・end・ref・part・data）。

    obj を渡すと、audit_project の最後に _obj_extra がその Object の start・end・ref を
    （extra に無いものだけ）足す。"""
    f = {"severity": severity, "code": code, "message": message}
    f.update((k, v) for k, v in extra.items() if v is not None)
    if obj is not None:
        f["_obj"] = obj
    return f


def _obj_label(obj):
    """finding 表示用のオブジェクト名（明示の名札の ID、ソース名 or テキスト内容の先頭）。

    自動の ID（種類#n）は表示名に使わない（ref にだけ入る）。"""
    tag = getattr(obj, "_tag", None)
    if tag:
        return str(tag)
    spec = getattr(obj, "_text_spec", None)
    if spec is not None:
        content = str(spec.get("content", spec.get("format", "")))
        short = content[:20] + ("…" if len(content) > 20 else "")
        return f"{spec.get('kind', 'text')}('{short}')"
    info = getattr(obj, "_text_image", None)
    if info is not None:
        # text_image() の生成物は __cache__ のハッシュ名なので、文字の先頭で示す
        content = str(info.get("content", "")).replace("\n", " ")
        short = content[:20] + ("…" if len(content) > 20 else "")
        return f"text_image('{short}')"
    if getattr(obj, "_sfx_hits", None) is not None:
        # sfx() の生成物は __cache__ のハッシュ名なので、元の音源名で示す
        origins = getattr(obj, "_origin_sources", None) or ["?"]
        return f"sfx({os.path.basename(str(origins[0]))})"
    return os.path.basename(str(getattr(obj, "source", "?")))


def _audit_quality_hints(objects, findings):
    """`~` を付けたが軽量代替の無い op を列挙する（通常処理＝正常動作）"""
    for obj in objects:
        ops = (list(getattr(obj, "transforms", []))
               + list(getattr(obj, "effects", []))
               + list(getattr(obj, "audio_effects", [])))
        for op in ops:
            if getattr(op, "quality", "final") != "fast":
                continue
            name = getattr(op, "name", "?")
            if not _respects_fast_hint(name):
                findings.append(_finding(
                    "info", "quality-hint-ignored",
                    f"{_obj_label(obj)}: ~{name} は軽量代替が無いため通常と同一の"
                    f"処理になります（品質ヒントの契約どおり。害はありません）", obj=obj))


# 単色背景の上の文字を「読める」とみなすコントラスト比の下限（WCAG の本文基準）
_SOLID_BG_MIN_CONTRAST = 4.5


def _opaque_rgb(color):
    """不透明な色指定を (R, G, B) にする。透過つき・解釈できない色は None"""
    if not isinstance(color, str) or "@" in color:
        return None
    try:
        return _parse_color_rgb(color)
    except ValueError:
        return None


def _relative_luminance(rgb):
    """sRGB の相対輝度（WCAG 2.x の定義）"""
    def lin(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _solid_background_contrast(project, objects, obj, spec, transparent=False):
    """文字が「明示された単色の背景」だけの上にあるとき、そのコントラスト比を返す。

    それ以外（背景色が未指定・透過つき、表示区間が重なる画像/動画/web がある、
    色を解釈できない、透過出力）は None（＝背景は分からないので従来どおり warning）。
    transparent: render() が渡す「この出力は透過か」。alpha=True の webm / webp と
    連番 PNG は background_color を使わず背景が透明で、別の絵に重ねる前提なので、
    背景は単色と言えない。
    重なり順は見ない: 文字の上に載る絵でも、同じ時間に絵があるなら背景は
    単色と言い切れない、という安全側の判定。"""
    if transparent or not getattr(project, "_background_color_set", False):
        return None
    bg = _opaque_rgb(project.background_color)
    fg = _opaque_rgb(spec.get("color"))
    if bg is None or fg is None:
        return None
    try:
        start = float(getattr(obj, "start_time", 0) or 0)
        end = start + float(project._resolve_obj_duration(obj))
        for other in objects:
            if other is obj or getattr(other, "_text_spec", None) is not None:
                continue
            if (getattr(other, "media_type", None) == "audio"
                    or getattr(other, "_video_deleted", False)):
                continue
            o_start = float(getattr(other, "start_time", 0) or 0)
            o_end = o_start + float(project._resolve_obj_duration(other))
            if o_start < end and start < o_end:
                return None
    except Exception:
        return None     # 尺を決められない（判定不能）→ 格下げしない
    hi, lo = sorted((_relative_luminance(bg), _relative_luminance(fg)),
                    reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _audit_text_readability(project, objects, findings, transparent=False):
    """文字サイズと縁取り/影/下地の有無（人間レビューで最多の指摘）"""
    scale = (project.height or 1080) / 1080.0
    min_px = _TEXT_MIN_PX_1080 * scale
    body_px = _TEXT_BODY_PX_1080 * scale
    for obj in objects:
        spec = getattr(obj, "_text_spec", None)
        if spec is None or spec.get("kind") not in (
                "text", "typewriter", "counter"):
            continue
        size_expr = spec.get("size")
        size = getattr(size_expr, "value", None)
        if isinstance(size, (int, float)):
            if size < min_px:
                findings.append(_finding(
                    "warning", "text-too-small",
                    f"{_obj_label(obj)}: size={size:g}px は小さすぎます"
                    f"（{project.height}p では {min_px:.0f}px 以上を推奨。"
                    f"入らないときは文章を分割してください）", obj=obj))
            elif size < body_px:
                findings.append(_finding(
                    "info", "text-too-small",
                    f"{_obj_label(obj)}: size={size:g}px は本文には小さめです"
                    f"（{project.height}p の本文目安は {body_px:.0f}px 以上）", obj=obj))
        border = spec.get("border", 0)
        shadow = tuple(spec.get("shadow", (0, 0)))
        box = spec.get("box", False)
        if not border and shadow == (0, 0) and not box:
            contrast = _solid_background_contrast(
                project, objects, obj, spec, transparent)
            if contrast is not None and contrast >= _SOLID_BG_MIN_CONTRAST:
                findings.append(_finding(
                    "info", "text-no-decoration",
                    f"{_obj_label(obj)}: 縁取り(border)・影(shadow)・下地(box)は"
                    f"ありませんが、単色の背景（{project.background_color}）だけの"
                    f"上にあり、コントラスト比 {contrast:.1f} で読めます"
                    f"（背景に画像や動画を敷くとき、alpha=True・連番PNG の透過出力で"
                    f"別の絵に重ねるときは border=3 等を付けてください）", obj=obj))
                continue
            findings.append(_finding(
                "warning", "text-no-decoration",
                f"{_obj_label(obj)}: 縁取り(border)・影(shadow)・下地(box)の"
                f"いずれも無く、背景に溶けて読めなくなりがちです"
                f"（例: border=3, border_color='black'）", obj=obj))


# --- 位置（画面外配置）-----------------------------------------------------

def _sample_param(param):
    """Expr/定数の位置パラメータを u=0,0.2,…,1 の6点で数値評価する。

    数値化できない（未対応関数・未知変数など）場合は None を返し、
    呼び出し側は「判定不能＝報告しない」に倒す。
    """
    if param is None:
        return None
    if isinstance(param, (int, float)) and not isinstance(param, bool):
        return [float(param)] * len(_SAMPLE_US)
    eval_at = getattr(param, "eval_at", None)
    if eval_at is None:
        return None
    values = []
    for u in _SAMPLE_US:
        try:
            v = eval_at(u)
        except Exception:
            return None
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            return None
        v = float(v)
        if v != v or v in (float("inf"), float("-inf")):  # NaN/Inf は判定不能
            return None
        values.append(v)
    return values


def _placement_params(obj):
    """検査対象の位置パラメータを [(軸名, param), ...] で返す。

    テキストは _text_spec の x/y、それ以外は move Effect の x/y を見る
    （move が無ければ中央配置なので検査不要）。
    """
    spec = getattr(obj, "_text_spec", None)
    if spec is not None and spec.get("kind") in _DRAWTEXT_KINDS:
        return [("x", spec.get("x")), ("y", spec.get("y"))]
    move_effect = None
    for e in getattr(obj, "effects", []):
        if getattr(e, "name", None) == "move":
            move_effect = e  # 最後の move が有効（_plan_placement と同じ規則）
    if move_effect is None:
        return []
    params = getattr(move_effect, "params", {}) or {}
    return [(axis, params.get(axis)) for axis in ("x", "y") if axis in params]


def _px_hint(axis, values, frame_px):
    """px を比率のつもりで渡した疑いがあれば、換算値つきのヒント文を返す"""
    for v in values:
        if v >= _PX_SUSPECT_MIN and abs(v - round(v)) < 1e-6 and frame_px:
            return (f"px を渡していませんか（{axis}={v:g} → "
                    f"{axis}={v / frame_px:.3g}）。")
    return ""


def _format_samples(values):
    """サンプル値を表示用の文字列にする（定数なら1値・アニメなら範囲）"""
    lo, hi = min(values), max(values)
    if abs(hi - lo) < 1e-9:
        return f"{lo:g}"
    return f"{lo:g}〜{hi:g}"


def _audit_placement(project, objects, findings):
    """x/y が 0..1 の比率の外に出ている（＝画面に映らない）配置を検出する。

    Expr は 6 点サンプルし、全点が範囲外のときだけ報告する
    （スライドイン等で一部が画面外になるのは正常な演出のため）。
    """
    for obj in objects:
        for axis, param in _placement_params(obj):
            values = _sample_param(param)
            if not values:
                continue
            if all(v < 0 for v in values):
                side = "左" if axis == "x" else "上"
            elif all(v > 1 for v in values):
                side = "右" if axis == "x" else "下"
            else:
                continue
            frame_px = project.width if axis == "x" else project.height
            findings.append(_finding(
                "warning", "offscreen-placement",
                f"{_obj_label(obj)}: {axis}={_format_samples(values)} は"
                f"画面の{side}外で、この要素は動画に映りません。"
                f"{axis} は 0〜1 のキャンバス比率で指定してください"
                f"（0=左上、1=右下、中央は0.5）。"
                f"{_px_hint(axis, values, frame_px)}", obj=obj))


# --- 文字のはみ出し ---------------------------------------------------------

def _estimated_text_width(content, size):
    """size×(全角数 + 0.5×半角数) の粗い描画幅推定（改行は最長行を採る）"""
    widest = 0.0
    for line in str(content).split("\n"):
        units = 0.0
        for ch in line:
            if unicodedata.east_asian_width(ch) in ("F", "W"):
                units += 1.0
            else:
                units += _HALFWIDTH_RATIO
        widest = max(widest, units)
    return widest * size


def _overflow_content(spec):
    """はみ出し推定に使う文字列（counter は前後リテラル＋桁数から組み立てる）"""
    kind = spec.get("kind")
    if kind in ("text", "typewriter"):
        return str(spec.get("content", ""))
    if kind == "counter":
        digits = spec.get("width") or len(str(int(
            getattr(spec.get("to"), "value", 0) or 0))) or 1
        return f"{spec.get('prefix', '')}{'0' * int(digits)}{spec.get('suffix', '')}"
    return ""


def _audit_text_overflow(project, objects, findings):
    """推定描画幅がフレーム幅（safe area 5% 差引）を超える文字を検出する"""
    frame_w = project.width or 1920
    safe_w = frame_w * _SAFE_AREA_RATIO
    for obj in objects:
        spec = getattr(obj, "_text_spec", None)
        if spec is None or spec.get("kind") not in _DRAWTEXT_KINDS:
            continue
        size = getattr(spec.get("size"), "value", None)
        if not isinstance(size, (int, float)) or isinstance(size, bool):
            continue
        content = _overflow_content(spec)
        if not content:
            continue
        est = _estimated_text_width(content, float(size))
        if est <= safe_w * _OVERFLOW_TOLERANCE:
            continue
        findings.append(_finding(
            "warning", "text-overflow",
            f"{_obj_label(obj)}: 推定描画幅 {est:.0f}px が安全域 {safe_w:.0f}px"
            f"（フレーム幅 {frame_w}px の {_SAFE_AREA_RATIO:.0%}）を超え、"
            f"左右がはみ出して読めなくなります"
            f"（改行 \\n で分割するか size を {safe_w / est * size:.0f}px 以下へ）", obj=obj))


# --- 画像の中の文字（text_image）---------------------------------------------

def _text_image_scale(obj):
    """text_image の画面上の倍率 (横, 縦)。画像は等倍で置かれるので、
    resize（Transform）と scale（Effect）の倍率を掛け合わせる。

    - チェックポイントで焼かれた op は Object から外れるので、焼く前の控え
      （_pre_checkpoint_ops）があればそちらを見る
    - scale がアニメーションのときは 6 点サンプルの**最大**を採る（ポップイン等で
      一瞬小さいのは正常。いちばん大きい時点で読めるかを見る）
    - 数値化できない倍率は 1 とみなす（判定不能を warning にしない）
    - compute() / from_project で素材化した後の倍率は追わない
    """
    ops = getattr(obj, "_pre_checkpoint_ops", None)
    transforms, effects = ops if ops else (obj.transforms, obj.effects)
    sx = sy = 1.0
    for t in transforms:
        if getattr(t, "name", None) != "resize":
            continue
        params = getattr(t, "params", {}) or {}
        fx, fy = params.get("sx", 1), params.get("sy", 1)
        if all(isinstance(v, (int, float)) and not isinstance(v, bool)
               for v in (fx, fy)):
            sx *= float(fx)
            sy *= float(fy)
    for e in effects:
        if getattr(e, "name", None) != "scale":
            continue
        values = _sample_param((getattr(e, "params", {}) or {}).get("value"))
        if values:
            sx *= max(values)
            sy *= max(values)
    return sx, sy


def _text_image_is_rotated(obj):
    """text_image が回転されていて、画面上の幅を倍率だけでは求められないか。

    rotate（Transform）が 0 / 180 度の整数倍以外、または rotate_to（Effect。
    アニメーション）があれば True。数値化できない角度も True（判定不能は
    報告しない、という _text_image_scale と同じ方針）。
    """
    ops = getattr(obj, "_pre_checkpoint_ops", None)
    transforms, effects = ops if ops else (obj.transforms, obj.effects)
    for t in transforms:
        if getattr(t, "name", None) != "rotate":
            continue
        # rotate() の rad は定数の Expr（時間依存の式は構築時に拒否される）
        values = _sample_param((getattr(t, "params", {}) or {}).get("rad"))
        if not values:
            return True
        half_turns = values[0] / math.pi
        if abs(half_turns - round(half_turns)) > 1e-6:
            return True
    return any(getattr(e, "name", None) == "rotate_to" for e in effects)


def _audit_text_images(project, objects, findings, tt=None):
    """text_image() の文字を、画面上の実寸で検査する。

    text() 系と同じ基準（text-too-small / text-no-decoration / text-overflow /
    font-missing-glyph）を、Object が申告した文字サイズ・装飾・寸法に当てる。
    画像の中の文字は ffmpeg からは見えないので、申告が無い画像（自前の PNG・
    動画・HTML）は従来どおり検査されない。
    tt（_Timetable）を渡せば、カメラつきの場面のメンバーの字の大きさに場面で一番引いた倍率を
    掛ける（_camera_zoom。text-too-small だけ）。
    """
    ratio = (project.height or 1080) / 1080.0
    min_px = _TEXT_MIN_PX_1080 * ratio
    body_px = _TEXT_BODY_PX_1080 * ratio
    frame_w = project.width or 1920
    safe_w = frame_w * _SAFE_AREA_RATIO
    for obj in objects:
        info = getattr(obj, "_text_image", None)
        if info is None:
            continue
        sx, sy = _text_image_scale(obj)
        zoom = _camera_zoom(tt, obj)
        scaled = abs(sx - 1.0) > 1e-9 or abs(sy - 1.0) > 1e-9
        size = float(info.get("size_min", info.get("size", 0))) * sy * zoom
        note = (f"（text_image の size={info.get('size_min'):g}px × 倍率 {sy:g}）"
                if scaled else "") + _zoom_note(zoom)
        if size < min_px:
            findings.append(_finding(
                "warning", "text-too-small",
                f"{_obj_label(obj)}: 画面上の文字サイズ {size:.0f}px は小さすぎます{note}"
                f"（{project.height}p では {min_px:.0f}px 以上を推奨。"
                f"入らないときは文章を分割してください）", obj=obj))
        elif size < body_px:
            findings.append(_finding(
                "info", "text-too-small",
                f"{_obj_label(obj)}: 画面上の文字サイズ {size:.0f}px は本文には小さめです{note}"
                f"（{project.height}p の本文目安は {body_px:.0f}px 以上）", obj=obj))
        shadow = tuple(info.get("shadow", (0, 0)))
        if (not info.get("border") and shadow == (0, 0)
                and not info.get("shadow_blur") and not info.get("background")):
            findings.append(_finding(
                "warning", "text-no-decoration",
                f"{_obj_label(obj)}: 縁取り(border)・影(shadow)・下地(background)の"
                f"いずれも無く、背景に溶けて読めなくなりがちです"
                f"（例: border=3, border_color='black'）", obj=obj))
        width = float(info.get("content_width", 0)) * sx
        # 回転した文字は画面上の幅が倍率だけでは決まらないので、はみ出しは判定しない
        # （90 度回した縦長の文字に「幅が安全域を超える」と誤報しない）
        if (width > safe_w * _OVERFLOW_TOLERANCE
                and not _text_image_is_rotated(obj)):
            findings.append(_finding(
                "warning", "text-overflow",
                f"{_obj_label(obj)}: 文字の幅 {width:.0f}px が安全域 {safe_w:.0f}px"
                f"（フレーム幅 {frame_w}px の {_SAFE_AREA_RATIO:.0%}）を超え、"
                f"左右がはみ出して読めなくなります"
                f"（max_width={safe_w:.0f} で折り返すか、改行 \\n で分割するか、"
                f"size を下げてください）", obj=obj))
        missing = info.get("missing") or []
        if missing:
            shown = "".join(missing[:5]) + ("…" if len(missing) > 5 else "")
            findings.append(_finding(
                "warning", "font-missing-glyph",
                f"{_obj_label(obj)}: フォントに '{shown}' のグリフが無く、"
                f"豆腐（□）で描画されています"
                f"（その字を持つフォントを font= か区間の書式で指定してください）", obj=obj))


def _audit_part_sizes(project, objects, findings, tt=None):
    """obj.part(size=) の字の大きさ（text-too-small）。size は Object の元の画素の字の高さで、
    text_image と同じく resize / scale の縦の倍率を掛けた画面上の大きさで見る。

    装飾の規則（text-no-decoration）は当てない（part は縁取りを申告しない）。
    映像を消した Object と web の Object の part は見ない（_text_items と同じ）。
    字の申告（_text_image。text_image と fk.text_meta の図）を持つ Object では、part の size が
    申告の一番小さい字（size_min）以上なら出さない（_audit_text_images がその字を見ているので、
    annotate の札のように同じ字を2回知らせない）。size_min より小さい part だけ部品の指摘になる。
    カメラつきの場面のメンバーの字には、場面で一番引いた倍率も掛ける（_camera_zoom）。"""
    ratio = (project.height or 1080) / 1080.0
    min_px = _TEXT_MIN_PX_1080 * ratio
    body_px = _TEXT_BODY_PX_1080 * ratio
    for obj in objects:
        parts = [p for p in (getattr(obj, "_parts", None) or ()) if p.get("size") is not None]
        if (not parts or getattr(obj, "_video_deleted", False)
                or getattr(obj, "_web_source", None)):
            continue
        image = getattr(obj, "_text_image", None)
        if image is not None:
            floor = float(image.get("size_min", image.get("size", 0)))
            parts = [p for p in parts if float(p["size"]) < floor - 1e-9]
            if not parts:
                continue
        _sx, sy = _text_image_scale(obj)
        zoom = _camera_zoom(tt, obj)
        scaled = abs(sy - 1.0) > 1e-9
        for p in parts:
            size = float(p["size"]) * sy * zoom
            where = f"{_obj_label(obj)} の部品 '{p['name']}'"
            note = (f"（part の size={float(p['size']):g}px × 倍率 {sy:g}）"
                    if scaled else "") + _zoom_note(zoom)
            if size < min_px - 1e-9:
                findings.append(_finding(
                    "warning", "text-too-small",
                    f"{where}: 画面上の文字サイズ {size:.0f}px は小さすぎます{note}"
                    f"（{project.height}p では {min_px:.0f}px 以上を推奨。"
                    f"入らないときは文章を分割してください）", obj=obj, part=p["name"]))
            elif size < body_px - 1e-9:
                findings.append(_finding(
                    "info", "text-too-small",
                    f"{where}: 画面上の文字サイズ {size:.0f}px は本文には小さめです{note}"
                    f"（{project.height}p の本文目安は {body_px:.0f}px 以上）",
                    obj=obj, part=p["name"]))


# --- 表示区間 ---------------------------------------------------------------

def _project_total_duration(project):
    """audit 時点で参照できる総尺（未確定なら構成から算出する）。

    Project の private な内部（_configured_duration / _calc_total_duration）へ
    ダックタイピングで依存するが、**例外は握り潰さない**。以前はここで全例外を
    捨てて 0.0 を返しており、0 は _audit_outside_duration の早期 return 条件
    なので、Project 側を改名した瞬間に「例外も警告も出ないまま総尺系の検査だけが
    黙って無効化される」状態になっていた。静かに間違うより爆発させる方針に合わせ、
    想定外の例外はそのまま呼び出し側へ伝播させる（private 属性に getattr の
    フォールバックを置かないのも同じ理由）。
    """
    total = getattr(project, "duration", None)
    if total:
        return float(total)
    if project._configured_duration:
        return float(project._configured_duration)
    return float(project._calc_total_duration())


def _audit_outside_duration(project, objects, findings):
    """表示区間が動画の総尺と交差しない（＝一切映らない）配置を検出する"""
    total = _project_total_duration(project)
    if not total:
        return
    for obj in objects:
        start = getattr(obj, "start_time", 0) or 0
        if start >= total:
            findings.append(_finding(
                "warning", "outside-duration",
                f"{_obj_label(obj)}: 開始 {start:g}秒 は動画の総尺 {total:g}秒 "
                f"以降なので一度も表示されません"
                f"（@ の絶対配置時刻を見直すか、configure(duration=…) で"
                f"総尺を伸ばしてください）", obj=obj))
            continue
        if start < 0:
            dur = project._resolve_obj_duration(obj)
            if start + dur <= 0:
                findings.append(_finding(
                    "warning", "outside-duration",
                    f"{_obj_label(obj)}: 表示区間 {start:g}〜{start + dur:g}秒 が"
                    f"動画の開始(0秒)より前で終わるため一度も表示されません"
                    f"（開始時刻を 0 以上にしてください）", obj=obj))


# --- フォントのグリフ被覆 ---------------------------------------------------

# 日本語（CJK）としてグリフ被覆を検査するコードポイント範囲
_CJK_RANGES = (
    (0x3000, 0x303F),    # CJK 記号・句読点
    (0x3040, 0x309F),    # ひらがな
    (0x30A0, 0x30FF),    # カタカナ
    (0x3400, 0x4DBF),    # CJK 統合漢字 拡張A
    (0x4E00, 0x9FFF),    # CJK 統合漢字
    (0xF900, 0xFAFF),    # CJK 互換漢字
    (0xFF00, 0xFF60),    # 全角英数・記号
    (0xFF61, 0xFF9F),    # 半角カタカナ
    (0x20000, 0x2FA1F),  # CJK 統合漢字 拡張B以降
)

# フォントパス -> 被覆範囲リスト（解析不能は None）のプロセス内キャッシュ
_CMAP_CACHE = {}

# 異常なヘッダで巨大ループに入らないための上限
_MAX_CMAP_GROUPS = 200000


def _is_cjk(ch):
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in _CJK_RANGES)


def _cmap_format4_ranges(data, off):
    """cmap format 4（BMP）の被覆範囲を返す。

    グリフID=0 の穴までは追わず start..end をそのまま採る。被覆を広めに
    見積もる方向の誤差なので、過検出（本当は在るのに「無い」と言う）は起きない。
    """
    seg_x2 = struct.unpack_from(">H", data, off + 6)[0]
    seg = seg_x2 // 2
    if seg <= 0 or seg > _MAX_CMAP_GROUPS:
        return None
    end_off = off + 14
    start_off = end_off + seg_x2 + 2
    out = []
    for i in range(seg):
        end = struct.unpack_from(">H", data, end_off + 2 * i)[0]
        start = struct.unpack_from(">H", data, start_off + 2 * i)[0]
        if start == 0xFFFF or start > end:  # 末尾の番兵セグメント
            continue
        out.append((start, min(end, 0xFFFE)))
    return out


def _cmap_format12_ranges(data, off):
    """cmap format 12（BMP外を含む）の被覆範囲を返す"""
    n = struct.unpack_from(">I", data, off + 12)[0]
    if n <= 0 or n > _MAX_CMAP_GROUPS:
        return None
    out = []
    for i in range(n):
        start, end, _gid = struct.unpack_from(">III", data, off + 16 + 12 * i)
        if start > end:
            continue
        out.append((start, end))
    return out


def _parse_cmap_ranges(data):
    """TTF/OTF/TTC のバイト列から cmap の被覆範囲を読む（標準ライブラリのみ）。

    .ttc はコレクション先頭のフォントだけを見る（既定候補の meiryo.ttc /
    NotoSansCJK.ttc とも先頭が本体なので実用上これで足りる）。
    """
    if len(data) < 12:
        return None
    base = 0
    if data[:4] == b"ttcf":
        if struct.unpack_from(">I", data, 8)[0] < 1:
            return None
        base = struct.unpack_from(">I", data, 12)[0]
    num_tables = struct.unpack_from(">H", data, base + 4)[0]
    cmap_off = None
    for i in range(num_tables):
        rec = base + 12 + 16 * i
        if data[rec:rec + 4] == b"cmap":
            cmap_off = struct.unpack_from(">I", data, rec + 8)[0]
            break
    if cmap_off is None:
        return None
    best = None
    for i in range(struct.unpack_from(">H", data, cmap_off + 2)[0]):
        rec = cmap_off + 4 + 8 * i
        pid, eid = struct.unpack_from(">HH", data, rec)
        sub = cmap_off + struct.unpack_from(">I", data, rec + 4)[0]
        fmt = struct.unpack_from(">H", data, sub)[0]
        if (pid, eid) == (3, 10) and fmt == 12:
            prio = 3
        elif (pid, eid) == (3, 1) and fmt == 4:
            prio = 2
        elif pid == 0 and fmt in (4, 12):
            prio = 1
        else:
            continue
        if best is None or prio > best[0]:
            best = (prio, sub, fmt)
    if best is None:
        return None
    _prio, sub, fmt = best
    ranges = (_cmap_format4_ranges(data, sub) if fmt == 4
              else _cmap_format12_ranges(data, sub))
    if not ranges:
        return None
    return sorted(ranges)


def _font_coverage(path):
    """フォントの被覆範囲（ソート済み [(start, end), ...]）。解析不能なら None"""
    key = str(path)
    if key in _CMAP_CACHE:
        return _CMAP_CACHE[key]
    ranges = None
    try:
        with open(key, "rb") as f:
            ranges = _parse_cmap_ranges(f.read())
    except Exception:
        ranges = None
    _CMAP_CACHE[key] = ranges
    return ranges


def _covers(ranges, cp):
    """被覆範囲にコードポイントが含まれるか（ソート済み前提の二分探索）"""
    i = bisect.bisect_right(ranges, (cp, float("inf"))) - 1
    return i >= 0 and ranges[i][0] <= cp <= ranges[i][1]


def _audit_font_glyphs(objects, findings):
    """日本語を含む文字に、その文字を持たないフォントが指定されていないか。

    drawtext は cmap に無い文字を無言で豆腐（□）にするため、レンダは成功する。
    フォントを解析できない場合は報告しない（判定不能を warning にしない）。
    """
    for obj in objects:
        spec = getattr(obj, "_text_spec", None)
        if spec is None or spec.get("kind") not in _DRAWTEXT_KINDS:
            continue
        font = spec.get("font")
        if not font:
            continue
        content = str(spec.get("content", "")) + str(spec.get("prefix", "")) \
            + str(spec.get("suffix", ""))
        targets = sorted({ch for ch in content if _is_cjk(ch)})
        if not targets:
            continue
        ranges = _font_coverage(font)
        if not ranges:
            continue
        missing = [ch for ch in targets if not _covers(ranges, ord(ch))]
        if not missing:
            continue
        shown = "".join(missing[:5]) + ("…" if len(missing) > 5 else "")
        findings.append(_finding(
            "warning", "font-missing-glyph",
            f"{_obj_label(obj)}: フォント {os.path.basename(font)} に "
            f"'{shown}' のグリフが無く、豆腐（□）で描画されます"
            f"（日本語対応フォントを font= か環境変数 SCRIPTVEDIT_FONT で"
            f"指定してください。例: 'C:/Windows/Fonts/meiryo.ttc'）", obj=obj))


def _longest_overlap(a, b):
    """区間リスト a・b の重なりのうち、最も長い連続区間の秒数（重ならなければ 0 以下）"""
    best = 0.0
    for s1, e1 in a:
        for s2, e2 in b:
            best = max(best, min(e1, e2) - max(s1, s2))
    return best


def _tail_is_silent(project, obj, t0, t1):
    """[t0, t1]（実尺より後ろの窓）が全部 mute(db=None) の無音の区間に入っているか"""
    spans = [(t0, t1)]
    for a, b in _silent_spans(project, obj):
        spans = [(s, e) for s0, e0 in spans
                 for s, e in ((s0, min(e0, a)), (max(s0, b), e0)) if e > s]
    return not spans


def _ducked_pairs(audio_objs):
    """duck_under で結ばれた音声の組（順不同）を frozenset({id(a), id(b)}) の集合で返す。

    a <= duck_under(b, c) なら {a,b} と {a,c}。どちらがどちらの下にダックして
    いても「重なりは処理済み」とみなす。
    """
    pairs = set()
    for obj in audio_objs:
        for e in getattr(obj, "audio_effects", []):
            if getattr(e, "name", None) != "duck_under":
                continue
            for other in _duck_targets(e):
                pairs.add(frozenset((id(obj), id(other))))
    return pairs


def _overlap_candidates(audio_objs):
    """重なりを調べる音声の組 [(a, b), ...] と、BGM 役が見つかったかを返す。

    BGM 役（duck_under / loop / mute を持つ音声）が1つでもあれば「BGM 役 × それ以外」の
    組だけを調べ、BGM 役が duck_under の相手に入れている組は除く。
    ナレーション同士・ナレーションと効果音のような前景同士の重なりは
    「ナレーションが BGM に埋もれる」問題ではないので数えない（同じ duck_under の
    相手に並んだ n1・n2 が重なっても、その間 BGM は下がっている）。BGM 役同士
    （BGM と環境音の重ね敷き等）も同じ理由で数えない。
    BGM 役が1つも無いときはどれが BGM か分からないので全ての組を調べる
    （duck_under を1つも書いていない＝この警告が一番拾いたい構成）。
    """
    backdrops = [o for o in audio_objs if _is_bed(o)]
    if not backdrops:
        return [(audio_objs[i], audio_objs[j])
                for i in range(len(audio_objs))
                for j in range(i + 1, len(audio_objs))], False
    ducked = _ducked_pairs(audio_objs)
    back_ids = {id(o) for o in backdrops}
    pairs = []
    for bgm in backdrops:
        for fg in audio_objs:
            if id(fg) in back_ids:
                continue
            if frozenset((id(bgm), id(fg))) in ducked:
                continue
            pairs.append((bgm, fg))
    return pairs, True


def _audit_audio(project, objects, findings):
    """音声構成: duck_under・ループ・BGM尺・normalize_audio"""
    audio_objs = [o for o in objects if getattr(o, "has_audio", False)]
    if not audio_objs:
        return

    # 重なり判定: 1秒以上続けて重なる「BGM 役と、それがダックしていない音声」の組を
    # 数える（組の選び方は _overlap_candidates）。以前は duck_under がどこかに
    # 1つでもあると検査を丸ごと飛ばしていたため、BGM が片方のナレーションにだけ
    # ダックしていると、もう片方との重なりが見逃された。
    if len(audio_objs) >= 2:
        pairs, has_backdrop = _overlap_candidates(audio_objs)
        intervals = {}
        overlaps = []
        for a, b in pairs:
            for o in (a, b):
                if id(o) not in intervals:
                    intervals[id(o)] = _sounding_intervals(project, o)
            d = _longest_overlap(intervals[id(a)], intervals[id(b)])
            if d >= _OVERLAP_MIN_SEC:
                overlaps.append((a, b, d))
        if overlaps:
            shown = "、".join(
                f"{_obj_label(a)} と {_obj_label(b)}（{d:.1f}秒）"
                for a, b, d in overlaps[:_OVERLAP_SHOW_MAX])
            if len(overlaps) > _OVERLAP_SHOW_MAX:
                shown += f" ほか{len(overlaps) - _OVERLAP_SHOW_MAX}組"
            if has_backdrop:
                hint = ("BGM がこの音の再生中に下がりません。BGM 側の duck_under に"
                        "相手を加えてください（無ければ付ける）。"
                        "例: bgm <= duck_under(n1, n2, n3)。duck_under は1つの音声に1回だけ")
            else:
                hint = ("ナレーションが BGM に埋もれます。例: bgm <= duck_under(narration_audio)。"
                        "相手が複数なら bgm <= duck_under(n1, n2, n3)")
            findings.append(_finding(
                "warning", "audio-overlap-no-duck",
                f"1秒以上重なるのに duck_under で処理されていない音声が"
                f" {len(overlaps)}組 あります: {shown}（{hint}）"))

    for obj in audio_objs:
        effects = list(getattr(obj, "audio_effects", []))
        loop_effect = next(
            (e for e in effects if getattr(e, "name", None) == "loop"), None)
        looped = loop_effect is not None
        if looped:
            # loop(crossfade=…) は減衰を避けて周を重ねてつなぐので、つなぎ目の注意は出さない
            if not loop_effect.params.get("crossfade"):
                findings.append(_finding(
                    "info", "bgm-loop",
                    f"{_obj_label(obj)}: loop() はつなぎ目が人間に気付かれやすいです"
                    f"（動画より長い曲を選ぶのが確実。ループするなら loop(crossfade=2) で"
                    f"曲の終わりの減衰を避けて周をクロスフェードでつなぐ）", obj=obj))
        elif _is_bed(obj):
            # duck_under / mute を持つ音声＝BGM相当。実尺が表示区間より短いと途中で切れる
            try:
                actual = obj.length()
            except Exception:
                continue
            start, end = _audio_window(project, obj)
            window = end - start
            if (actual is not None and window and actual + 0.05 < window
                    and not _tail_is_silent(project, obj, start + actual, end)):
                findings.append(_finding(
                    "warning", "bgm-too-short",
                    f"{_obj_label(obj)}: 実尺 {actual:.1f}秒 が表示区間 "
                    f"{window:.1f}秒 より短く、途中で無音になります"
                    f"（長い曲にするか loop() を検討）", obj=obj))

    if project._loudnorm_target is None:
        findings.append(_finding(
            "info", "no-normalize-audio",
            "normalize_audio() が未設定です（ラウドネス正規化。"
            "投稿先の音量基準に合わせるなら p.normalize_audio() を推奨）"))


def _audit_web(objects, findings):
    """Web/Canvas内部を静的audit済みと誤認しないための明示的なinfo。"""
    web_objects = [obj for obj in objects if getattr(obj, "_web_source", None)]
    if not web_objects:
        return
    findings.append(_finding(
        "info", "web-content-uninspected",
        f"Web/Canvas Objectが{len(web_objects)}件あります。Canvas/DOM内部の文字サイズ・"
        "重なり・safe areaは静的auditの対象外です。"
        "p.storyboard('board.png')で代表フレームを一括確認するか、"
        "完成動画がある場合はsource=を指定して高速確認してください"))


def _audit_morph(objects, findings):
    """morph_to（sdf）が実質クロスフェードになる組を報告する。

    焼いた後の Object は effects から morph_to が消えているので、チェックポイントの
    計画が刻んだ _terminal_bake（op, 入力画像）から元の2枚を読む。
    判定は morph.py の diagnose_sdf_morph（生成時の警告と同じ関数）。
    判定不能（PIL / numpy / OpenCV が無い・入力が未生成の中間物・読めない画像）は
    報告しない。
    """
    for obj in objects:
        bake = getattr(obj, "_terminal_bake", None)
        if bake is None:
            continue
        op, src = bake
        if getattr(op, "name", None) != "morph_to":
            continue
        target = getattr(getattr(op, "_morph_target", None), "source", None)
        if not (target and os.path.isfile(str(src)) and os.path.isfile(str(target))):
            continue
        try:
            from scriptvedit import morph as _morph
        except ImportError:
            return
        params = {k: v for k, v in op.params.items() if k != "blend"}
        if _morph._morph_method(params) != "sdf":
            continue
        try:
            reason = _morph.diagnose_sdf_morph(
                str(src), str(target), align=params.get("align", True),
                fit=params.get("fit"))
        except (OSError, ValueError):
            continue
        if reason:
            findings.append(_finding(
                "warning", "morph-sdf-crossfade",
                f"morph_to（{os.path.basename(str(src))} → "
                f"{os.path.basename(str(target))}）: {reason}", obj=obj))


def _audit_cues(project, findings):
    """say.at("語") の語のうち、時刻の精度が近似（approx）のものを知らせる。

    語の記録は nametags.cues（実行したレイヤーの Project._word_cues と、キャッシュから再生した
    レイヤーの cache='make' のメタに控えた記録。同じ語りの同じ語（nth も同じ）は1件）。秒は
    タイムラインを解いた値（再生の語は作ったときに解いた値。解けなければ出さない）。
    """
    items = [(c["word"], c["nth"], c["text"], c["t"], c["ref"])
             for c in _nametag_cues(project) if c["precision"] == "approx"]
    for word, nth, text, t, ref in items:
        when = f"（{t:.2f} 秒）" if isinstance(t, (int, float)) else ""
        which = f"（{nth + 1} 個目）" if nth else ""
        short = text[:20] + ("…" if len(text) > 20 else "")
        findings.append(_finding(
            "info", "cue-approx",
            f"narrate('{short}') の語 '{word}'{which}{when}: 語の時刻は近似です"
            f"（漢字・英数字はカナとの対応が取れないので、前後の対応点の間のモーラへ"
            f"文字数で按分しています。誤差は最大でその区間の長さ）。句読点の直後の語に"
            f"着けるか、readings={{'語': 'よみ'}} で読みを仮名にすると確実になります",
            start=float(t) if isinstance(t, (int, float)) else None, ref=ref))


# --- 字の項目（text 系・字幕・text_image・part の字）-------------------------

# 字幕ファイル（.srt / .vtt）の時刻行。時は省略可（VTT の MM:SS.mmm）
_CUE_TIME_RE = re.compile(
    r"^\s*((?:\d+:)?\d{1,2}:\d{1,2}[,.]\d{1,3})\s*-->\s*((?:\d+:)?\d{1,2}:\d{1,2}[,.]\d{1,3})")
# 字幕の行から除く書式（<i>…</i> などのタグと {\an8} などの ASS の上書き）
_CUE_TAG_RE = re.compile(r"<[^>]*>|\{[^}]*\}")

# 字数を数えない Unicode の区分（区切り Z・句読点 P・制御など C）
_UNCOUNTED_CATEGORIES = ("Z", "P", "C")
# ASCII の英数字は 0.5 字
_ASCII_ALNUM_CHARS = 0.5
# この字数未満の項目は時刻の規則（短すぎる表示など）から外す
_TIMED_MIN_CHARS = 6
# このコマ数以下の切れ目は見えている区間をつなぐ（行を足す字の待ちもこの幅）
_JOIN_FRAMES = 2
# 読み上げる字の推定: 一致ブロックの最小の長さと、一致度の下限
_SPOKEN_BLOCK_MIN = 3
_SPOKEN_MATCH_RATIO = 0.5


def _cue_seconds(text):
    """'時:分:秒,ミリ'（時は省略可）を秒にする"""
    parts = text.replace(",", ".").split(":")
    sec = float(parts[-1])
    mul = 60.0
    for p in reversed(parts[:-1]):
        sec += int(p) * mul
        mul *= 60.0
    return sec


def _read_cues(path):
    """.srt / .vtt の時刻行ごとの [(開始, 終わり, 文)]（字幕ファイルの中の秒）。読めなければ []。

    時刻行（時:分:秒[,.]ミリ --> …）に続く空行までを文とし、<…>・{…} を除く。"""
    try:
        with open(path, encoding="utf-8-sig", errors="strict") as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeDecodeError, ValueError):
        return []
    cues = []
    i = 0
    try:
        while i < len(lines):
            m = _CUE_TIME_RE.match(lines[i])
            i += 1
            if not m:
                continue
            body = []
            while i < len(lines) and lines[i].strip():
                if _CUE_TIME_RE.match(lines[i]):
                    break
                body.append(_CUE_TAG_RE.sub("", lines[i]).strip())
                i += 1
            t0, t1 = _cue_seconds(m.group(1)), _cue_seconds(m.group(2))
            text = "\n".join(b for b in body if b)
            if text and t1 > t0:
                cues.append((t0, t1, text))
    except ValueError:
        return []
    return cues


def _norm_text(text):
    """字数を数える字だけの列（区分 Z・P・C を除く）。同じ文・前方一致の判定に使う"""
    return "".join(ch for ch in str(text)
                   if unicodedata.category(ch)[0] not in _UNCOUNTED_CATEGORIES)


def _char_count(norm):
    """字数（_norm_text の後の字。ASCII の英数字は 0.5 字）"""
    return sum(_ASCII_ALNUM_CHARS if (ch.isascii() and ch.isalnum()) else 1.0
               for ch in norm)


def _obj_window(project, obj):
    """Object の見えている区間 (開始, 終わり)（解決済みの start_time とレンダの尺）。決まらなければ None"""
    start = getattr(obj, "start_time", None)
    if start is None:
        return None
    try:
        dur = _shown_duration(project, obj)
    except Exception:
        return None
    if dur is None:
        return None
    return float(start), float(start) + float(dur)


def _union(spans, join):
    """区間の和（join 秒以下の切れ目はつなぐ）。昇順・互いに素"""
    out = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1] + join + 1e-9:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def _clip(span, window):
    s, e = max(span[0], window[0]), min(span[1], window[1])
    return (s, e) if e > s else None


def _text_items(project, objects, tt=None):
    """字の項目を作る唯一の場所。戻り値 (項目のリスト, 読み上げる字があるか)。

    項目は {text, spans, spoken, skim, obj, part, size, rect, block}（spans はタイムラインの秒の
    区間。rect は画面の矩形が確定した字（時刻表 tt の矩形の精度が exact の part と text_image。
    _exact_rect。図（framekit.build）の字の申告は除く）だけ画面の px、ほかは None。rect のある項目の size は画面の上の字の高さ。block は
    part の info の 'block'）。tt を省けば時刻表を作る（解決済みの Project に呼ぶ）:
    - text(): 文は _text_spec["content"]（typewriter・counter・progress_bar は外す）。
      narrate の字幕は _text_spec["spoken"] が True
    - subtitles(): .srt / .vtt の時刻行ごと（読み上げる字）。karaoke() は _text_spec["cues"] の
      行ごと。外から渡した .ass と読めないファイルは項目にしない（読み上げる字がある印だけ残す）
    - text_image(): _text_image["content"]
    - obj.part(text=…): 区間は at〜until（Object の頭からの秒。省略は全区間）。時間を変える op の
      Object と web の Object の part は見ない
    区間は Object の見えている区間で切る。判定できない Object は項目にしない。"""
    if tt is None:
        tt = _Timetable(project)
    items = []
    has_spoken = False
    for obj in objects:
        if getattr(obj, "_video_deleted", False):
            continue
        spec = getattr(obj, "_text_spec", None)
        image = getattr(obj, "_text_image", None)
        parts = [p for p in (getattr(obj, "_parts", None) or ())
                 if isinstance(p.get("text"), str) and p["text"].strip()]
        kind = spec.get("kind") if spec is not None else None
        if kind == "subtitles":
            has_spoken = True
        if kind not in ("text", "subtitles") and image is None and not parts:
            continue
        window = _obj_window(project, obj)
        if window is None:
            continue
        base = dict(obj=obj, part=None, skim=False)
        if kind == "text":
            content = str(spec.get("content", ""))
            spoken = True if spec.get("spoken") else None
            items.append(dict(base, text=content, spans=[window], spoken=spoken,
                              size=getattr(spec.get("size"), "value", None)))
        elif kind == "subtitles":
            cues = spec.get("cues")
            if cues is None:
                path = str(spec.get("srt", ""))
                cues = (_read_cues(path)
                        if os.path.splitext(path)[1].lower() in (".srt", ".vtt") else [])
            for t0, t1, text in cues:
                span = _clip((float(t0), float(t1)), window)
                if span is not None:
                    items.append(dict(base, text=str(text), spans=[span], spoken=True,
                                      size=None))
        # 行を引くのは矩形の要る項目だけ（時刻表は最初に引いたときに作る。_Timetable._load）
        row = tt.row(obj) if image is not None or parts else None
        if image is not None:
            size = image.get("size_min")
            # 矩形を付けるのは text_image() の Object だけ（PNG 全体が字の箱）。framekit.build の図
            # （fk.text_meta の申告。obj.figure を持つ）はキャンバス全体が字の箱ではないので付けない
            rect = (_exact_rect(row["rect"])
                    if row is not None and getattr(obj, "figure", None) is None else None)
            if rect is not None and size is not None:
                size = float(size) * _text_image_scale(obj)[1]
            items.append(dict(base, text=str(image.get("content", "")), spans=[window],
                              spoken=None, size=size, rect=rect, block=None))
        if parts and not _has_time_shift(obj) and not getattr(obj, "_web_source", None):
            start, end = window
            # 時刻表の部品の行は obj._parts と同じ順（nametags の行の parts）
            part_rows = {id(p): pr for p, pr in zip(obj._parts, row["parts"])} \
                if row is not None and len(row["parts"]) == len(obj._parts) else {}
            for p in parts:
                at = p.get("at")
                until = p.get("until")
                span = _clip((start + (at or 0.0),
                              start + until if until is not None else end), window)
                if span is None:
                    continue
                size = p.get("size")
                rect = None
                pr = part_rows.get(id(p))
                if p.get("rect") and pr is not None:
                    # rect の無い part の行は Object の矩形なので使わない（字の箱ではない）
                    rect = _exact_rect(pr["rect"])
                    if rect is not None and size is not None:
                        size = float(size) * _rect_ratio(p["rect"], rect)
                items.append(dict(obj=obj, part=p["name"], text=p["text"], spans=[span],
                                  spoken=p.get("spoken"), skim=bool(p.get("skim")),
                                  size=size, rect=rect,
                                  block=(p.get("info") or {}).get("block")))
    if any(it["spoken"] for it in items):
        has_spoken = True
    return items, has_spoken


def _spoken_of(values):
    """まとめた項目の spoken（True が1つでもあれば True、無くて False があれば False、ほかは None）"""
    if any(v is True for v in values):
        return True
    if any(v is False for v in values):
        return False
    return None


def _merge_items(items, fps):
    """字数の数え方で同じ文の項目を1つにし、行を足す字（前方一致）を一番長い姿へまとめる。

    戻り値の項目は {norm, chars, text, spans, spoken, skim, obj, part}（spans は和）。"""
    join = _JOIN_FRAMES / float(fps or 30)
    groups = {}
    for it in items:
        norm = _norm_text(it["text"])
        if not norm:
            continue
        groups.setdefault(norm, []).append(it)
    merged = []
    for norm, members in groups.items():
        members.sort(key=lambda it: min(s for s, _e in it["spans"]))
        head = members[0]
        merged.append({
            "norm": norm, "chars": _char_count(norm), "text": head["text"],
            "spans": _union([sp for it in members for sp in it["spans"]], join),
            "spoken": _spoken_of([it["spoken"] for it in members]),
            "skim": all(it["skim"] for it in members),
            "obj": head["obj"], "part": head["part"]})
    # 行を足す字: 短い方から、前方一致する長い項目の出る join 前まで見えていれば、長い方へまとめる
    merged.sort(key=lambda m: (len(m["norm"]), m["spans"][0][0]))
    alive = [True] * len(merged)
    for i, a in enumerate(merged):
        best = None
        for j in range(i + 1, len(merged)):
            b = merged[j]
            if not alive[j] or len(b["norm"]) <= len(a["norm"]):
                continue
            if not b["norm"].startswith(a["norm"]):
                continue
            b0 = b["spans"][0][0]
            if any(s <= b0 + 1e-9 and e >= b0 - join - 1e-9 for s, e in a["spans"]):
                best = j
                break   # 長さの昇順なので、最初に当たるのが一番短い長い項目
        if best is None:
            continue
        b = merged[best]
        b["spans"] = _union(a["spans"] + b["spans"], join)
        b["spoken"] = _spoken_of([a["spoken"], b["spoken"]])
        b["skim"] = a["skim"] and b["skim"]
        alive[i] = False
    return [m for m, ok in zip(merged, alive) if ok]


def _overlaps(a, b):
    return any(s1 < e2 and s2 < e1 for s1, e1 in a for s2, e2 in b)


def _infer_spoken(item, merged):
    """spoken=None の項目が読み上げる字か（見えている間に重なる読み上げる字をつないだ文との一致度）。

    一致度は difflib.SequenceMatcher(autojunk=False) の3字以上の一致ブロックの和 ÷ 自分の字の数
    （_norm_text の後の字の数）。0.5 以上なら読み上げる字（指摘を減らす向きにだけ使う）。"""
    if item["spoken"] is not None:
        return item["spoken"]
    voices = sorted((m for m in merged if m["spoken"] and m is not item
                     and _overlaps(m["spans"], item["spans"])),
                    key=lambda m: m["spans"][0][0])
    if not voices:
        return False
    other = "".join(m["norm"] for m in voices)
    sm = difflib.SequenceMatcher(None, item["norm"], other, autojunk=False)
    hit = sum(b.size for b in sm.get_matching_blocks() if b.size >= _SPOKEN_BLOCK_MIN)
    return hit / len(item["norm"]) >= _SPOKEN_MATCH_RATIO


def _short_text(text, n=20):
    text = str(text).replace("\n", " ")
    return text[:n] + ("…" if len(text) > n else "")


def _merged_text(project, objects, tt=None):
    """字の項目（_text_items）・それをまとめたもの（_merge_items）・読み上げる字があるか。
    規則どうしで共用する（矩形の規則と動きの途中の規則はまとめる前の項目を、時刻の規則は
    まとめた項目を読む）"""
    items, has_spoken = _text_items(project, objects, tt)
    return items, (_merge_items(items, project.fps) if items else []), has_spoken


def _visible(m, total):
    """まとめた項目の見えている区間（動画の総尺の中だけ）"""
    return [sp for sp in (_clip(sp, (0.0, total)) for sp in m["spans"]) if sp]


def _where(m):
    return _obj_label(m["obj"]) + (f" の部品 '{m['part']}'" if m["part"] else "")


def _audit_brief(project, merged, findings, rules):
    """text-too-brief: 読み上げない字（skim を除く。6 字以上）の見えている秒が min_show 未満。

    見えている秒は区間の和（2コマ以下の切れ目はつなぐ）を動画の総尺の中で数える。"""
    if not merged:
        return
    total = _project_total_duration(project) or float("inf")
    min_show = float(rules["min_show"])
    for m in merged:
        if m["skim"] or m["spoken"] or m["chars"] < _TIMED_MIN_CHARS:
            continue
        spans = _visible(m, total)
        if not spans:
            continue    # 一度も映らない（outside-duration が知らせる）
        seconds = sum(e - s for s, e in spans)
        if seconds >= min_show - 1e-9:
            continue
        if _infer_spoken(m, merged):
            continue
        findings.append(_finding(
            "info", "text-too-brief",
            f"{_where(m)}: '{_short_text(m['text'])}'（{m['chars']:g} 字）は {_floor_cs(seconds):.2f} 秒しか"
            f"見えません（読み上げない字は {min_show:g} 秒以上を目安に。"
            f"流し読みでよい字・読み上げる字は part(skim=True / spoken=True) で申告するか、"
            f"configure(audit={{'levels': …}}) で下げる）",
            obj=m["obj"], start=spans[0][0], end=spans[-1][1], part=m["part"],
            data={"chars": m["chars"], "seconds": round(seconds, 6), "min_show": min_show}))


# 同時に出る字: 見え始めの差がこの秒以内の項目を組にする
_UNREAD_TOGETHER_SEC = 0.5
# 字/秒の比べの許し（ちょうどの値を浮動小数の端で超えたことにしない）
_UNREAD_EPS = 1e-6


def _unread_level(members, has_spoken):
    """unread-too-fast の重さ。skim を含めば info、spoken=False の字か読み上げる字のある
    Project なら warning、ほかは info（字幕を text() で出し声を別に置いた動画を止めない）"""
    if any(m["skim"] for m in members):
        return "info"
    if has_spoken or any(m["spoken"] is False for m in members):
        return "warning"
    return "info"


def _too_fast(chars, seconds, rules):
    return (chars >= float(rules["unread_min_chars"]) - 1e-9
            and chars - float(rules["unread_cps"]) * seconds > _UNREAD_EPS)


def _audit_unread(project, merged, has_spoken, findings, rules):
    """unread-too-fast: 読み上げない字が unread_min_chars 字以上で unread_cps 字/秒を超える。

    - 単独: まとめた項目（6 字以上。読み上げる字と推定で読み上げる字は除く）の字数 ÷ 見えている秒
      （区間の和。動画の総尺の中）。skim の項目も見る（重さは info）
    - 同時: 見え始めの差 0.5 秒以内の項目（skim を除く）を、消えるのが早い順に足し、
      「k 番目までの字数の和 ÷ k 番目の見えている秒」の最大（k ≥ 2）を見る。同じ組は1件にし、
      単独で出た項目は組に入れない（同じ字を二重に知らせない）
    数は rules の unread_cps・unread_min_chars。ちょうどの値は出ない。"""
    if not merged:
        return
    total = _project_total_duration(project) or float("inf")
    cps = float(rules["unread_cps"])
    cands = []
    for m in merged:
        if m["spoken"] or m["chars"] < _TIMED_MIN_CHARS:
            continue
        spans = _visible(m, total)
        if not spans or _infer_spoken(m, merged):
            continue
        cands.append((m, spans, sum(e - s for s, e in spans)))
    reported = set()
    for i, (m, spans, seconds) in enumerate(cands):
        if not _too_fast(m["chars"], seconds, rules):
            continue
        reported.add(i)
        rate = m["chars"] / seconds
        findings.append(_finding(
            _unread_level([m], has_spoken), "unread-too-fast",
            f"{_where(m)}: '{_short_text(m['text'])}'（{m['chars']:g} 字）が "
            f"{_floor_cs(seconds):.2f} 秒しか見えず {rate:.2f} 字/秒です"
            f"（読み上げない字は {cps:g} 字/秒以下を目安に。見せる秒を延ばすか字を減らす。"
            f"流し読みでよい字・読み上げる字は part(skim=True / spoken=True) で申告するか、"
            f"configure(audit={{'levels': …}}) で下げる）",
            obj=m["obj"], start=spans[0][0], end=spans[-1][1], part=m["part"],
            data={"chars": m["chars"], "seconds": round(seconds, 6), "cps": round(rate, 6),
                  "unread_cps": cps}))
    # 同時に出る字（skim を除く）。見え始めの順に、各項目から 0.5 秒以内に出る項目を組にする
    order = sorted((i for i, c in enumerate(cands) if not c[0]["skim"] and i not in reported),
                   key=lambda i: (cands[i][1][0][0], i))
    done = []
    for a in order:
        t0 = cands[a][1][0][0]
        group = [i for i in order
                 if t0 - 1e-9 <= cands[i][1][0][0] <= t0 + _UNREAD_TOGETHER_SEC + 1e-9]
        if len(group) < 2:
            continue
        group.sort(key=lambda i: (cands[i][1][-1][1], cands[i][1][0][0], i))
        best = None
        chars = cands[group[0]][0]["chars"]
        for k in range(1, len(group)):
            chars += cands[group[k]][0]["chars"]
            seconds = cands[group[k]][2]
            if not _too_fast(chars, seconds, rules):
                continue
            rate = chars / seconds
            if best is None or rate > best[0] + 1e-12:
                best = (rate, k, chars, seconds)
        if best is None:
            continue
        rate, k, chars, seconds = best
        members = group[:k + 1]
        key = frozenset(members)
        if any(key <= d for d in done):
            continue
        done.append(key)
        ms = [cands[i][0] for i in members]
        first = min(members, key=lambda i: (cands[i][1][0][0], i))
        m = cands[first][0]
        findings.append(_finding(
            _unread_level(ms, has_spoken), "unread-too-fast",
            f"{_where(m)} ほか {len(ms) - 1} 件: 同時に出る読み上げない字 {chars:g} 字を "
            f"{_floor_cs(seconds):.2f} 秒で読むことになり {rate:.2f} 字/秒です"
            f"（読み上げない字は {cps:g} 字/秒以下を目安に。出す時をずらすか見せる秒を延ばす。"
            f"configure(audit={{'levels': …}}) で下げられる）",
            obj=m["obj"], start=min(cands[i][1][0][0] for i in members),
            end=cands[members[-1]][1][-1][1], part=m["part"],
            data={"chars": chars, "seconds": round(seconds, 6), "cps": round(rate, 6),
                  "unread_cps": cps, "count": len(ms),
                  "texts": [_short_text(x["text"]) for x in ms]}))


# --- 時刻表（wheremap.build）の読み手。矩形・動きの区間・カメラの倍率（M4） ------------------

class _Timetable:
    """audit_project の頭で1回作る時刻表（wheremap.build。p.timetable() と同じ表。表そのものは最初に
    行を引いたときに作る。_load）と、Object・
    場面からその行を引く表。点検は矩形・動きの区間・場面の倍率をここからだけ読む（配置を
    計算しない。T5・T7・T24）。Object の行は名札の ID（nametags.object_ids）で引く
    （自動の ID を数え直さない）。キャッシュから再生したレイヤーの Object は行を引かない。"""

    def __init__(self, project, refs=None):
        self.project = project
        self.refs = _object_ids(project) if refs is None else refs
        self.fps = float(_fps_fraction(project.fps))
        self._rows = None
        self._scenes = None

    def _load(self):
        """表は最初に行を引いたときに1回だけ作る（字の項目もカメラも無い Project では作らない。
        render() はレンダの後の要約でも毎回点検するため）。時刻表の計算が失敗しても点検・レンダを
        止めない（wheremap.layer_where と同じ方針。時刻表は出力に効かない）: 警告して空の表にし、
        矩形・動きの区間・カメラの倍率の規則だけが出なくなる。"""
        if self._rows is not None:
            return
        try:
            table = _timetable_build(self.project, segments=False)
        except Exception as e:   # 検査の失敗で点検・レンダを止めない
            _warn(self.project, f"点検: 時刻表を作れないので、字の矩形・動き・カメラの倍率の規則を"
                                f"飛ばします（{type(e).__name__}: {e}）")
            table = {"objects": [], "scenes": []}
        rows = {r["id"]: r for r in table["objects"]}
        self._rows = {oid: rows[tid] for oid, tid in self.refs.items() if tid in rows}
        self._scenes = {r["id"]: r for r in table["scenes"]}

    def row(self, obj):
        """obj の時刻表の行（無ければ None）"""
        self._load()
        return self._rows.get(id(obj))

    def scene_row(self, obj):
        """obj がカメラつきの場面のメンバー（画面に固定の物・drawtext 系を除く）なら、その場面の行。
        ほかは None"""
        sc = _camera_scene_of(obj)
        if sc is None or _is_screen_fixed(obj) or getattr(obj, "media_type", None) == "text":
            return None
        row = self.row(obj)
        if row is not None and row.get("screen"):
            return None
        self._load()
        srow = self._scenes.get(sc.id)
        return srow if srow is not None and srow.get("world") is not None else None


def _exact_rect(rect):
    """時刻表の矩形（{q, keys}）が exact で1つの箱に決まれば (x0, y0, x1, y1)、ほかは None"""
    if not rect or rect.get("q") != "exact" or not rect.get("keys"):
        return None
    boxes = {tuple(k[1:]) for k in rect["keys"]}
    if len(boxes) != 1:
        return None
    return tuple(float(v) for v in next(iter(boxes)))


def _rect_ratio(src, dst):
    """part の元の画素の矩形 src が画面の矩形 dst になる縦の倍率（高さ 0 なら 1）"""
    h = float(src[3]) - float(src[1])
    return (dst[3] - dst[1]) / h if h > 0 else 1.0


def _camera_zoom(tt, obj):
    """カメラつきの場面のメンバーの字の大きさに掛ける倍率（場面で一番引いた倍率。時刻表の
    scenes[].zoom の最小。T23）。メンバーでない物・tt が無いときは 1"""
    srow = None if tt is None else tt.scene_row(obj)
    if srow is None or not srow.get("zoom"):
        return 1.0
    return float(srow["zoom"][0])


def _zoom_note(zoom):
    return "" if abs(zoom - 1.0) <= 1e-9 else f"（場面で一番引いたカメラの倍率 {zoom:g} を掛けた大きさ）"


# --- 画面の矩形（時刻表の exact の矩形。M3・M4）・レイヤーキャッシュの再生 -------------------

# 安全域: 画面の各辺からこの比の内側（text-outside-safe の info）
_SAFE_INSET_RATIO = 0.025
# text-crowded: 2つの字がこの秒以上同時に見えるときだけ比べる
_CROWDED_MIN_SEC = 0.3
# text-crowded: あきの不足がこの px 以内なら info
_CROWDED_SOFT_PX = 1.0
# text-crowded: 字の大きさに掛ける、あきの下限の比
_CROWDED_SIZE_RATIO = 0.5
def _rect_text(r):
    return "(" + ", ".join(f"{v:g}" for v in r) + ")"


def _rect_gap(a, b):
    """2つの矩形のあき（軸ごとの離れの大きい方。px）。負なら重なる（0 は接する）"""
    return max(b[0] - a[2], a[0] - b[2], b[1] - a[3], a[1] - b[3])


def _together(a, b):
    """2つの区間の列が同時に見えている区間の列"""
    out = []
    for s1, e1 in a:
        for s2, e2 in b:
            s, e = max(s1, s2), min(e1, e2)
            if e > s:
                out.append((s, e))
    return sorted(out)


def _item_where(it):
    return _obj_label(it["obj"]) + (f" の部品 '{it['part']}'" if it["part"] else "")


def _audit_rects(project, items, findings, rules):
    """text-outside-safe・text-crowded: 画面の矩形が確定した字の項目（_text_items の rect。
    時刻表の矩形の精度が exact の part と text_image）。

    - text-outside-safe: 矩形が画面の外へ出れば warning、画面の各辺 2.5% の内側（安全域）から
      出れば info（境目ちょうどは出ない）
    - text-crowded: 2つの字が 0.3 秒以上同時に見え、あき（_rect_gap）が
      max(text_gap × 画面の高さ / 1080, 0.5 × 小さい方の size) より小さい（重なりも）。
      不足が 1px 以内なら info。両方が読み上げる字（spoken=True）の組と、同じ block
      （part の info）の組は比べない
    見えている区間は動画の総尺の中だけ。"""
    rects = [it for it in items if it.get("rect") is not None]
    if not rects:
        return
    total = _project_total_duration(project) or float("inf")
    W, H = float(project.width), float(project.height)
    ix, iy = W * _SAFE_INSET_RATIO, H * _SAFE_INSET_RATIO
    safe = (ix, iy, W - ix, H - iy)
    shown = []
    for it in rects:
        spans = [sp for sp in (_clip(sp, (0.0, total)) for sp in it["spans"]) if sp]
        if spans:
            shown.append((it, spans))
    for it, spans in shown:
        r = it["rect"]
        where = _item_where(it)
        if r[0] < -1e-9 or r[1] < -1e-9 or r[2] > W + 1e-9 or r[3] > H + 1e-9:
            level, what = "warning", f"画面（{W:g}x{H:g}）の外へ出ます"
        elif (r[0] < safe[0] - 1e-9 or r[1] < safe[1] - 1e-9
              or r[2] > safe[2] + 1e-9 or r[3] > safe[3] + 1e-9):
            level, what = "info", f"安全域（各辺 {_SAFE_INSET_RATIO:.1%} の内側 {_rect_text(safe)}）から出ます"
        else:
            continue
        findings.append(_finding(
            level, "text-outside-safe",
            f"{where}: '{_short_text(it['text'])}' の矩形 {_rect_text(r)} が{what}"
            f"（再生する画面や字幕で端が隠れることがあります。字を内側へ寄せる）",
            obj=it["obj"], start=spans[0][0], end=spans[-1][1], part=it["part"], rect=r,
            data={"rect": list(r), "screen": [W, H], "safe": list(safe)}))
    base_gap = float(rules["text_gap"]) * H / 1080.0
    order = sorted(range(len(shown)), key=lambda i: (shown[i][1][0][0], i))
    for n, i in enumerate(order):
        a, sa = shown[i]
        end_a = sa[-1][1]
        for j in order[n + 1:]:
            b, sb = shown[j]
            if sb[0][0] >= end_a:
                break
            if a["spoken"] is True and b["spoken"] is True:
                continue
            if a["block"] is not None and a["block"] == b["block"]:
                continue
            both = _together(sa, sb)
            seconds = sum(e - s for s, e in both)
            if seconds < _CROWDED_MIN_SEC - 1e-9:
                continue
            sizes = [float(x["size"]) for x in (a, b) if x["size"] is not None]
            need = max([base_gap] + ([_CROWDED_SIZE_RATIO * min(sizes)] if sizes else []))
            gap = _rect_gap(a["rect"], b["rect"])
            if gap >= need - 1e-9:
                continue
            level = "info" if need - gap <= _CROWDED_SOFT_PX + 1e-9 else "warning"
            what = (f"重なっています（{-gap:g}px）" if gap < 0
                    else f"あきが {gap:g}px しかありません（{need:g}px 以上を目安に）")
            findings.append(_finding(
                level, "text-crowded",
                f"{_item_where(a)} と "
                f"{_item_where(b)}: '{_short_text(a['text'], 12)}' と "
                f"'{_short_text(b['text'], 12)}' が同時に {_floor_cs(seconds):.2f} 秒見え、{what}"
                f"（離すか、出す時をずらす。同じ塊の字は part(block=…) で申告するか、"
                f"configure(audit={{'text_gap': …}}) で変える）",
                obj=a["obj"], start=both[0][0], end=both[-1][1], part=a["part"], rect=a["rect"],
                data={"gap": gap, "min_gap": need, "overlap": gap < 0,
                      "seconds": round(seconds, 6), "parts": [a["part"], b["part"]],
                      "rects": [list(a["rect"]), list(b["rect"])]}))


def _audit_cache_replay(objects, findings):
    """layer-cache-uninspected: レイヤーキャッシュから再生したレイヤーは中身を点検していない
    （レイヤーごとに1件。info）"""
    seen = set()
    for obj in objects:
        layer = getattr(obj, "_cache_replay", None)
        if not layer or layer in seen:
            continue
        seen.add(layer)
        name = os.path.basename(str(layer))
        findings.append(_finding(
            "info", "layer-cache-uninspected",
            f"レイヤー {name}: レイヤーキャッシュから再生したので、中の字・音・配置は点検していません"
            f"（点検するときは p.layer(..., cache='off') か cache='make' で実行し直す）",
            obj=obj, data={"layer": name}))


def _audit_segments(project, findings):
    """段階的な書き出し（render(incremental=True)。increment._layout）の区切りの注意（どれも info）。
    場面（scene）のある Project だけ見る（場面が無ければ区切りも無い）。区切り・原点の決まりは
    increment._layout をそのまま読む（ここで再実装しない）。

    segment-whole: 全体を1区間にする（progress_bar・尺の未確定の映像）。
    scene-off-grid: 場面の頭がコマの格子に乗っていない（場面ごとに1件）。
    segment-straddler: 区間の頭をまたいで時間に依る Object が映り、原点を引き戻す（Object ごとに1件）。
    """
    lay = _increment_layout(project)
    if not lay.has_scenes or lay.total <= 0:
        return
    fps = float(_fps_fraction(project.fps))
    if lay.whole is not None:
        findings.append(_finding(
            "info", "segment-whole",
            f"段階的な書き出し（render(incremental=True)）は全体を1区間にします: {lay.whole}。"
            f"場面を1つ直しても全編を書き出し直します",
            data={"reason": lay.whole}))
    for sid, t, b in lay.off_grid:
        findings.append(_finding(
            "info", "scene-off-grid",
            f"場面 '{sid}' の頭（{t:.6f} 秒）がコマの格子に乗っていません（区切りは最も近いコマ {b}）。"
            f"前の場面の尺を変えると、後ろの区間の中身の位置がコマの端数ぶん動いて書き出し直しになります"
            f"（scene の duration を省くと格子へ詰まる）",
            start=t, data={"scene": sid, "frame": b}))
    if lay.whole is not None:
        return
    seen = {}
    for seg in lay.segments:
        for obj in seg.straddlers:
            seen.setdefault(id(obj), (obj, []))[1].append([seg.k0, seg.k1])
    for obj, spans in seen.values():
        heads = "・".join(f"{k0 / fps:.3f}秒" for k0, _k1 in spans)
        label = _obj_label(obj)
        origin = getattr(obj, "_audio_source", None)
        if origin and not getattr(obj, "_tag", None) and getattr(obj, "_text_spec", None) is None:
            label = os.path.basename(str(origin))   # 焼いた後は元の素材の名前で示す
        findings.append(_finding(
            "info", "segment-straddler",
            f"{label}: 区間の頭（{heads}）をまたいで映る、時間に依る Object です。"
            f"その区間の原点がこの Object の開始まで戻るので、前の場面でこの Object の位置や尺が変わると"
            f"その区間も書き出し直しになります（静止画・stills()・保持中の図は区間へ切り詰めるので当たらない）",
            obj=obj, data={"segments": spans}))


# camera-upscale: メンバーの画素が画面の何倍まで引き伸ばされてよいか（これを超えると warning）
_CAMERA_UPSCALE_MAX = 1.5


def _member_scale(obj):
    """メンバーの絵の画素 → world の px の倍率（定数の scale Effect の積。焼いた op は焼く前の控え。
    式の scale は 1 として数えない）"""
    ops = getattr(obj, "_pre_checkpoint_ops", None)
    effects = ops[1] if ops else obj.effects
    s = 1.0
    for e in effects:
        if getattr(e, "name", None) != "scale":
            continue
        v = e.params.get("value")
        if isinstance(v, Const):
            s *= float(v.value)
    return s


def _camera_obj_label(obj):
    """camera-upscale の文の物の名前。scale を焼いたメンバーは source が __cache__ の生成物へ
    差し替わっているので、焼く前の素材（_audio_source）の名前で示す"""
    label = _obj_label(obj)
    if (getattr(obj, "_tag", None) is None and getattr(obj, "_text_spec", None) is None
            and getattr(obj, "_text_image", None) is None
            and getattr(obj, "_audio_source", None)
            and _is_cache_artifact_path(str(getattr(obj, "source", "")))):
        return os.path.basename(str(obj._audio_source))
    return label


def _audit_camera(project, findings):
    """camera-upscale: カメラつきの場面で、メンバーが見えている間の寄りの倍率（world 1px が画面の
    何 px か）× メンバー自身の倍率（定数の scale）が 1.5 を超え、カメラが寄っている（倍率 > 1）
    （メンバーごとに1件。warning）。倍率は解いたカメラ（scene._cam。Camera.max_zoom_between）から
    読む（カメラの計算を点検の側に書かない）"""
    fps = project.fps
    for sc in getattr(project, "_scenes", None) or []:
        cam = getattr(sc, "_cam", None)
        if cam is None:
            continue
        head = sc._head_frame
        for obj in getattr(sc, "_members", None) or []:
            window = _obj_window(project, obj)
            start = getattr(obj, "start_time", None)
            if start is None:
                continue
            ka = _tpad_first_frame(start, fps) - head
            kb = None if window is None else _tpad_first_frame(window[1], fps) - head
            zoom = cam.max_zoom_between(ka, kb)
            if zoom <= 1.0:
                continue
            scale = _member_scale(obj)
            ratio = zoom * scale
            if ratio <= _CAMERA_UPSCALE_MAX + 1e-9:
                continue
            findings.append(_finding(
                "warning", "camera-upscale",
                f"{_camera_obj_label(obj)}: 場面 '{sc.id}' の寄りで画素が {ratio:.2f} 倍に引き伸ばされます"
                f"（カメラ {zoom:.2f} 倍"
                + (f" × scale {scale:g}" if scale != 1.0 else "")
                + f"。{_CAMERA_UPSCALE_MAX:g} 倍まで）。図なら scene(size=) で world を大きくし、world の px で"
                f"描いてください。写真のように素材の画素より寄るのが意図なら、寄りを浅くするか"
                f" configure(audit={{\"levels\": {{\"camera-upscale\": \"info\"}}}}) にしてください",
                obj=obj, data={"scene": sc.id, "ratio": round(ratio, 4),
                               "zoom": round(zoom, 4), "scale": scale}))


# label-during-move: 動きの両端からこの秒以上内側で出る字だけ数える
_MOVE_EDGE_SEC = 0.1


def _audit_moves(project, items, merged, tt, findings):
    """label-during-move: 読み上げない字（skim を除く。6 字以上。推定で読み上げる字も除く）の
    見え始めが、動きの区間の内側（両端から 0.1 秒以上）にある（項目ごとに1件。info）。

    動きの区間は時刻表から読む（T10・T23）: ①持ち主の Object の行の moving（矩形が変わるコマの
    区間。カメラのメンバーはカメラの動きも入る）、②持ち主がカメラつきの場面のメンバー（画面に
    固定の物・drawtext 系を除く）ならその場面の moves。区間はコマ [f0, f1] で、秒は f / fps。
    矩形の分からない物（drawtext 系など。moving が空）・図の中だけの動きは見ない。
    見え始めは、まとめる前の項目の最初の区間の始まり（Object の見えている区間で切った秒）。"""
    if not items:
        return
    fps = tt.fps
    for it in items:
        if it["skim"] or it["spoken"] is True:
            continue
        norm = _norm_text(it["text"])
        if not norm or _char_count(norm) < _TIMED_MIN_CHARS:
            continue
        obj = it["obj"]
        if getattr(obj, "media_type", None) == "text":
            # drawtext 系は時刻表の矩形が分からず（moving が空）、カメラでも画面に固定
            continue
        moves = []
        row = tt.row(obj)
        if row is not None:
            moves.extend(("move", f0, f1) for f0, f1 in row["moving"])
        srow = tt.scene_row(obj)
        if srow is not None:
            moves.extend(("camera", f0, f1) for f0, f1 in srow["moves"])
        if not moves:
            continue
        s = float(it["spans"][0][0])
        hit = None
        for by, f0, f1 in sorted(moves, key=lambda m: (m[1], m[2], m[0])):
            a, b = f0 / fps, f1 / fps
            if a + _MOVE_EDGE_SEC - 1e-9 <= s <= b - _MOVE_EDGE_SEC + 1e-9:
                hit = (by, f0, f1, a, b)
                break
        if hit is None:
            continue
        if _infer_spoken(dict(it, norm=norm), merged):
            continue
        by, f0, f1, a, b = hit
        what = "カメラの動き" if by == "camera" else "動き"
        findings.append(_finding(
            "info", "label-during-move",
            f"{_item_where(it)}: '{_short_text(it['text'])}' が{what}（{_clock(a)}–{_clock(b)}）の"
            f"途中の {_clock(s)} に出ます（動いている間に出る字は読みにくい。動き終わってから出すか、"
            f"流し読みでよい字は part(skim=True) で申告する）",
            obj=obj, start=s, end=float(it["spans"][-1][1]), part=it["part"],
            data={"at": round(s, 6), "move": [round(a, 6), round(b, 6)], "frames": [f0, f1],
                  "by": by}))


def _floor_cs(seconds):
    """表示用に秒を 0.01 秒へ切り捨てる（0.999 秒を「1.00 秒しか」と出さない。浮動小数の端は 1e-6 で吸う）"""
    return math.floor(seconds * 100 + 1e-6) / 100


# --- 音の実測（p.audit(source=)。docs/plan/area_audio.md の M3） -------------------

# コマの先頭から除く秒（M は 400ms の窓なので、頭の 0.4 秒は窓が埋まっていない）
_MEASURE_SKIP_SEC = 0.4

# 前景が鳴る ＝ 前景 M ≥ R − この LU、BGM が鳴る ＝ BGM M ≥ R − この LU（R は前景 M の P95）。
# 正規化の前を測るので絶対値では切らない
_FG_SOUNDING_LU = 20.0
_BED_SOUNDING_LU = 50.0

# bgm-under-voice の区間（差の中央値が最小の窓）の長さと、窓に要る両方鳴るコマの数
_UNDER_WINDOW_SEC = 10.0
_UNDER_WINDOW_MIN_FRAMES = 20

# source の尺と総尺がこの秒以上違えば audio-balance の文に書く
_SOURCE_DURATION_TOL = 0.5


def _percentile(sorted_vals, q):
    """昇順の列の q 分位（0〜1。隣り合う値の線形補間）"""
    if not sorted_vals:
        return None
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def _stem_balance(stems):
    """系列（loudness._ensure_stems）から、前景と BGM 役が両方鳴るコマの差の統計を求める。

    戻り値: {"pairs": [(秒, 差)], "median", "p10", "p90", "bed_ratio"}。前景が鳴らなければ None。"""
    dt = stems["dt"]
    fg, bed = stems["fg"], stems["bed"]
    k0 = int(math.ceil(_MEASURE_SKIP_SEC / dt - 1e-9))
    fg_vals = sorted(v for v in fg[k0:] if v is not None)
    if not fg_vals:
        return None
    ref = _percentile(fg_vals, 0.95)
    pairs = []
    fg_frames = 0
    for k in range(k0, len(fg)):
        f = fg[k]
        if f is None or f < ref - _FG_SOUNDING_LU:
            continue
        fg_frames += 1
        b = bed[k] if k < len(bed) else None
        if b is None or b < ref - _BED_SOUNDING_LU:
            continue
        pairs.append((round(k * dt, 6), f - b))
    diffs = sorted(d for _, d in pairs)
    return {"pairs": pairs,
            "median": _percentile(diffs, 0.5), "p10": _percentile(diffs, 0.1),
            "p90": _percentile(diffs, 0.9),
            "bed_ratio": (len(pairs) / fg_frames) if fg_frames else None}


def _weakest_window(pairs, total):
    """差の中央値が最小の 10 秒の (開始, 終わり)（両方鳴るコマが少ない窓は比べない）"""
    if total is not None and total <= _UNDER_WINDOW_SEC:
        return 0.0, float(total)
    times = [t for t, _ in pairs]
    need = min(_UNDER_WINDOW_MIN_FRAMES, len(pairs))
    best = None
    for i, t in enumerate(times):
        j = bisect.bisect_left(times, t + _UNDER_WINDOW_SEC - 1e-9)
        if j - i < need:
            continue
        med = _percentile(sorted(d for _, d in pairs[i:j]), 0.5)
        if best is None or med < best[0] - 1e-12:
            best = (med, t)
    start = best[1] if best is not None else times[0]
    if total is not None:
        start = max(0.0, min(start, float(total) - _UNDER_WINDOW_SEC))
    end = start + _UNDER_WINDOW_SEC
    return round(start, 6), round(end, 6)


def _db(v):
    return None if v is None else round(float(v), 2)


def _audit_audio_measured(project, source, findings):
    """音の実測（p.audit(source=) のときだけ）: bgm-under-voice・loudness-range・audio-balance。

    ①source の音声を流して統合・true peak・LRA を読む（毎回。loudness._measure_source）
    ②系列（BGM 役の合計と前景の合計のコマごとの M）を読むか測る（キャッシュ。loudness._ensure_stems）。
    しきい値（bgm_under_voice・lra_max）は configure(audit=) の規則で、変えても測り直さない。"""
    rules = _rules(project)
    src = _measure_source(source)
    total = _project_total_duration(project)
    bed, fg = _stem_groups(project)
    stems = _ensure_stems(project)
    bal = _stem_balance(stems) if stems is not None else None
    limit = rules["bgm_under_voice"]
    if bal is not None and bal["median"] is not None and bal["median"] < limit:
        start, end = _weakest_window(bal["pairs"], total)
        findings.append(_finding(
            "warning", "bgm-under-voice",
            (f"語りの下で BGM が {bal['median']:.1f} dB しか下がっていません（中央値。"
             if bal["median"] >= 0 else
             f"語りの下で BGM が語りより {-bal['median']:.1f} dB 大きく鳴っています（中央値。")
            + f"語りより {limit:g} dB 以上下に置くことを勧めます。P10 {bal['p10']:.1f}・P90 {bal['p90']:.1f}。"
            f"区間は差が最も小さい {_UNDER_WINDOW_SEC:g} 秒）。BGM を下げるか duck_under の"
            f"下げ幅を深くする",
            obj=bed[0] if len(bed) == 1 else None, start=start, end=end,
            data={"value": _db(bal["median"]), "limit": limit,
                  "p10": _db(bal["p10"]), "p90": _db(bal["p90"])}))
    lra = src.get("lra_lu")
    lra_max = rules["lra_max"]
    if lra is not None and lra > lra_max:
        findings.append(_finding(
            "info", "loudness-range",
            f"source の音量の幅（LRA）が {lra:.1f} LU あります（{lra_max:g} LU 超）。"
            f"小さい所が聞こえにくくないか確かめる",
            data={"value": _db(lra), "limit": lra_max}))
    integ, peak = src.get("integrated_lufs"), src.get("true_peak_dbtp")
    parts = [f"統合 {'-inf' if integ is None else f'{integ:.1f}'} LUFS"
             f" / true peak {'-inf' if peak is None else f'{peak:.1f}'} dBTP"
             f" / LRA {'-' if lra is None else f'{lra:.1f}'} LU"]
    if stems is None:
        parts.append("BGM 役か前景の音声が無いので、語りと BGM の差は測っていません")
    elif bal is None or bal["median"] is None:
        parts.append("語りと BGM 役が同時に鳴るコマがありません")
    else:
        m = bal["median"]
        where = (f"語りの下の BGM は中央値 {m:.1f} dB 下" if m >= 0
                 else f"語りの下の BGM は中央値で語りより {-m:.1f} dB 大きい")
        parts.append(f"{where}（差の P10 {bal['p10']:.1f}・P90 {bal['p90']:.1f}）、"
                     f"語りの間に BGM が鳴る割合 {bal['bed_ratio']:.0%}")
    src_dur = src.get("duration")
    if src_dur is not None and total and abs(src_dur - total) >= _SOURCE_DURATION_TOL:
        parts.append(f"source の尺 {src_dur:.2f} 秒が総尺 {total:.2f} 秒と違います"
                     "（別の書き出しを測っていないか確かめる）")
    findings.append(_finding(
        "info", "audio-balance", "音の実測: " + "。".join(parts),
        data={"integrated": _db(integ), "true_peak": _db(peak), "lra": _db(lra),
              "bed_ratio": None if bal is None or bal["bed_ratio"] is None
              else round(bal["bed_ratio"], 3),
              "median": _db(bal and bal["median"]), "p10": _db(bal and bal["p10"]),
              "p90": _db(bal and bal["p90"])}))


# --- 指摘の表・設定・仕上げ ---------------------------------------------------

# code → 既定の重さ（両方出す code は重い方。configure(audit={"levels": …}) が全 code に効く）。
# code を足す段はここと manifest_data.py の Project.audit の表に足す
_CODES = {
    "quality-hint-ignored": "info",
    "text-too-small": "warning",
    "text-no-decoration": "warning",
    "offscreen-placement": "warning",
    "text-overflow": "warning",
    "outside-duration": "warning",
    "font-missing-glyph": "warning",
    "audio-overlap-no-duck": "warning",
    "bgm-loop": "info",
    "bgm-too-short": "warning",
    "no-normalize-audio": "info",
    "web-content-uninspected": "info",
    "morph-sdf-crossfade": "warning",
    "cue-approx": "info",
    "text-too-brief": "info",
    "unread-too-fast": "warning",
    "text-outside-safe": "warning",
    "text-crowded": "warning",
    "layer-cache-uninspected": "info",
    "camera-upscale": "warning",
    "label-during-move": "info",
    "segment-whole": "info",
    "scene-off-grid": "info",
    "segment-straddler": "info",
    "bgm-under-voice": "warning",
    "loudness-range": "info",
    "audio-balance": "info",
}

# 規則の数の既定（configure(audit=) のキー。levels のほかに、その規則を入れた段が足す）
_DEFAULT_RULES = {"min_show": 1.0, "unread_cps": 8.0, "unread_min_chars": 20.0,
                  "text_gap": 12.0, "bgm_under_voice": 6.0, "lra_max": 10.0}

_LEVELS = ("warning", "info", "off")


def _merge_rules(current, value):
    """configure(audit=value) を検証し、current に足し込んだ新しい設定を返す。

    None は既定へ戻す（{}）。キーごとに足し込み、levels は code ごとに足し込む。
    ValueError: dict でない・不明なキー / code・levels の値が 'warning' / 'info' / 'off' 以外・
    数が正の有限数でない。"""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(
            f"configure: audit は dict か None で指定してください: {value!r}"
            f"（例: audit={{'levels': {{'text-too-brief': 'off'}}, 'min_show': 1.5}}）")
    keys = ("levels",) + tuple(_DEFAULT_RULES)
    unknown = sorted(k for k in value if k not in keys)
    if unknown:
        raise ValueError(
            f"configure: audit の不明なキー: {', '.join(map(str, unknown))}"
            f"（使えるキー: {', '.join(keys)}）")
    merged = {k: v for k, v in (current or {}).items() if k != "levels"}
    levels = dict((current or {}).get("levels") or {})
    if "levels" in value:
        lv = value["levels"]
        if not isinstance(lv, dict):
            raise ValueError(
                f"configure: audit の levels は {{code: 'warning' | 'info' | 'off'}} の dict で"
                f"指定してください: {lv!r}")
        for code, level in lv.items():
            if code not in _CODES:
                raise ValueError(
                    f"configure: audit の levels に不明な code: {code!r}"
                    f"（使える code: {', '.join(sorted(_CODES))}）")
            if level not in _LEVELS:
                raise ValueError(
                    f"configure: audit の levels['{code}'] は 'warning' / 'info' / 'off' の"
                    f"どれかです: {level!r}")
            levels[code] = level
    for key in _DEFAULT_RULES:
        if key not in value:
            continue
        v = value[key]
        if (isinstance(v, bool) or not isinstance(v, (int, float))
                or not math.isfinite(v) or v <= 0):
            raise ValueError(f"configure: audit の {key} は正の有限数で指定してください: {v!r}")
        merged[key] = float(v)
    if levels:
        merged["levels"] = levels
    return merged


def _rules(project):
    """既定（_DEFAULT_RULES）に configure(audit=) の設定を重ねた規則（levels は dict）"""
    custom = getattr(project, "_audit_rules", None) or {}
    rules = dict(_DEFAULT_RULES)
    rules.update((k, v) for k, v in custom.items() if k != "levels")
    rules["levels"] = dict(custom.get("levels") or {})
    return rules


def _obj_extra(project, obj, refs):
    """Object に付く指摘の start・end（見えている区間）・ref（名札の ID）。決まらないものは入れない"""
    extra = {}
    start = getattr(obj, "start_time", None)
    if isinstance(start, (int, float)) and not isinstance(start, bool):
        extra["start"] = float(start)
        window = _obj_window(project, obj)
        if window is not None:
            extra["end"] = window[1]
    ref = refs.get(id(obj))
    if ref is not None:
        extra["ref"] = ref
    return extra


def _finish(project, findings, rules, refs=None):
    """Object の start・end・ref を足し（extra に無いものだけ）、levels を当てる（'off' は除く）"""
    if refs is None:
        refs = _object_ids(project)   # 読むだけの純関数。壊れたら黙って ref を落とさず止める
    levels = rules["levels"]
    out = []
    for f in findings:
        obj = f.pop("_obj", None)
        if obj is not None:
            for k, v in _obj_extra(project, obj, refs).items():
                f.setdefault(k, v)
        level = levels.get(f["code"])
        if level == "off":
            continue
        if level is not None:
            f["severity"] = level
        out.append(f)
    return out


def audit_project(project, *, transparent=False, source=None):
    """Project を検査して findings のリストを返す（本体実装）。

    呼び出し時点で objects が未解決（layer登録のみ）の場合、呼び出し側の
    Project.audit() が dry_run で解決してから渡す。

    transparent: 出力が透過（alpha=True の webm / webp・連番 PNG）か。render() が
    出力先から決めて渡す。透過出力では background_color が使われないので、
    text-no-decoration を「単色の背景の上」として info へ格下げしない。
    単独の p.audit() は出力先を知らないので False（不透明な出力を仮定）。

    頭で時刻表（wheremap.build。公開の p.timetable() は内部で dry_run するので呼ばない）を1回作り、
    矩形・動きの区間・カメラの倍率はそこからだけ読む（M4）。

    source: 書き出した動画のパス。渡したときだけ、計画の点検の後に音の実測
    （_audit_audio_measured）を足す。None なら測定の JSON を読まず ffmpeg も起動しない。
    """
    rules = _rules(project)
    tt = _Timetable(project)
    findings = []
    objects = [o for o in project.objects
               if getattr(o, "media_type", None) is not None]
    _audit_quality_hints(objects, findings)
    _audit_text_readability(project, objects, findings, transparent)
    _audit_placement(project, objects, findings)
    _audit_text_overflow(project, objects, findings)
    _audit_outside_duration(project, objects, findings)
    _audit_font_glyphs(objects, findings)
    _audit_text_images(project, objects, findings, tt)
    _audit_part_sizes(project, objects, findings, tt)
    _audit_audio(project, objects, findings)
    _audit_web(objects, findings)
    _audit_morph(objects, findings)
    _audit_cues(project, findings)
    items, merged, has_spoken = _merged_text(project, objects, tt)
    _audit_brief(project, merged, findings, rules)
    _audit_unread(project, merged, has_spoken, findings, rules)
    _audit_rects(project, items, findings, rules)
    _audit_moves(project, items, merged, tt, findings)
    _audit_cache_replay(objects, findings)
    _audit_camera(project, findings)
    _audit_segments(project, findings)
    if source is not None:
        _audit_audio_measured(project, source, findings)
    return _finish(project, findings, rules, tt.refs)


def _clock(t):
    """秒を「分:秒.1桁」（1時間以上は「時:分:秒.1桁」）にする"""
    tenths = int(round(float(t) * 10))
    sign = "-" if tenths < 0 else ""
    m, d = divmod(abs(tenths), 600)
    h, m = divmod(m, 60)
    sec = f"{d // 10:02d}.{d % 10}"
    return f"{sign}{h}:{m:02d}:{sec}" if h else f"{sign}{m:02d}:{sec}"


def format_finding(f):
    """指摘1件の1行（「⚠ [code] 03:12.4–03:14.0 文」。時刻は start / end があるときだけ）。

    format_report と strict の一覧（p.audit(strict=True)・render(strict=True)）が使う。"""
    mark = {"warning": "⚠", "info": "・"}.get(f.get("severity"), "?")
    when = ""
    start, end = f.get("start"), f.get("end")
    if start is not None:
        when = _clock(start) + (f"–{_clock(end)}" if end is not None else "") + " "
    return f"{mark} [{f['code']}] {when}{f['message']}"


def format_report(findings):
    """findings を人間可読の日本語レポート文字列にする"""
    if not findings:
        return "audit: 指摘はありません ✓"
    lines = [f"audit: {sum(1 for f in findings if f['severity'] == 'warning')} warning / "
             f"{sum(1 for f in findings if f['severity'] == 'info')} info"]
    for f in findings:
        lines.append(f"  {format_finding(f)}")
    return "\n".join(lines)
