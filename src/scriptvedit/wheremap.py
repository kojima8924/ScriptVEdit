# -*- coding: utf-8 -*-
"""時刻表（p.timetable()。形式名 scriptvedit.timetable/1）の計算。review W。

「どのコマの・どこに・どの名札が映っているか」を dict にする。project を第1引数に取る自由関数
だけを置く（parallel.py・nametags.py と同じ型。project.py は import しない）。import は SCC の外の
モジュールと SCC の中のモジュールへの一方向で、ここを import するのは project.py・layercache.py・
audit.py（点検 M4 が矩形と動きの区間を読む）だけなので SCC（7）は増えない。

本体の規則は再実装しない（CLAUDE.md §5「検査系は本体の規則を再実装しない」）:
  - 行・ID・自動の葉・sig・site・info・部品の表は nametags.object_rows（自動の ID を数え直さない）
  - 位置は filters/video._plan_placement の _Placement（xy_at・box_at。T24）、寸法は
    _placed_base_dims（生成物は _generated_dims。__cache__ の生成物を probe しない）と
    _effect_ctx（Effect ごとの寸法の移り変わり。trace）
  - 重ねる順は filters/video._overlay_steps（合成のループ _build_overlay_chain と同じ段）
  - コマの丸めは enable と同じ _tpad_first_frame・_t_ceil・_output_frame_count
  - カメラは場面の Camera（point_to_screen・rect_to_screen・moves・min_zoom / max_zoom）
  - 鳴っている区間は filters/audio._sounding_intervals（T22）
  - 区分線形の式の頂点は expr_scan._pl_pieces（全コマを評価しない。CLAUDE.md §4.13）

何も生成せず、どの鍵にも入らない。生成物を probe しないので、解決済みの Project なら dry_run の
前後・実レンダの後で同じ値を返す（p.timetable() は必ず自分の dry_run の後に呼ぶ）。

表の形（T23。area_review.md §3）:
  format   "scriptvedit.timetable/1"
  source   {width, height, fps, frames, window}（window は全編なので None）
  objects  Object ごとの行（作った順）: id・auto・sig・scene・screen・site・info・kind・z・f0・f1・
           rect・moving・sound・parts
  scenes   {id, info, f0, f1, world, zoom, moves}
  cues     {ref, word, nth, f, precision}
  markers  {f, label}
  segments 段階的な書き出し（render(incremental=True)。increment._plan）の区間 {f0, f1, id}。
           id は区間の鍵（同じなら同じ画）。全編を書き出すかどうかに依らず、いつも計画から埋める

コマ: f0・f1 は enable の閉区間に入る最初と最後のコマ（終わりは ffmpeg と同じ浮動小数で比べる。
境目の1枚は、境目が double で格子に乗るときだけ前後の両方に入る）。尺の未確定（duration=None）は
enable が無く、開始の前も tpad の複製で最初の絵が映るので f0 は 0。f1 は、画像・字は全編、動画は
映像の終わり（EOF）で消えるので映像の最後のコマ（_video_eof_frame）。time() のある動画も、素材の映像
（と _video_tail_hold の保持）が enable の終わりより先に尽きればそのコマで終わる（_obj_frames）。
EOF のコマを近似で求めた行（reverse などの時間系 Effect）は rect の q を approx にする。上限は総コマ数 − 1。
rect: {q, keys:[[f, x0, y0, x1, y1], …]}（画面の px・小数1桁。キーの間は線形、動かなければ1点）。
q は exact（寸法が分かり配置が定数）・approx（動く・回る・shake・カメラ・終端フレーム Effect・
影など）・unknown（drawtext 系と寸法の分からない物。keys は空）。映像の無い Object は rect・z が None。
"""
import copy as _copy
import json as _json
import math as _math
import os as _os
from fractions import Fraction

from scriptvedit.cache import (
    _fold_time_effects, _is_cache_artifact_path, _is_hold_artifact_path)
from scriptvedit.chapters import _resolve_marker_time
from scriptvedit.context import activate, current_project
from scriptvedit.expr import Const, Expr
from scriptvedit.expr_scan import _compile_u_eval, _pl_ends, _pl_pieces
from scriptvedit.filters.audio import _sounding_intervals
from scriptvedit.filters.video import (
    _canvas_dims, _drop_shadow_extent, _effect_ctx, _enable_last_frame, _fps_fraction,
    _outline_width,
    _output_frame_count, _overlay_steps, _placed_base_dims, _plan_placement, _scale_value,
    _t_ceil, _t_floor, _tpad_first_frame, _video_tail_hold)
from scriptvedit.increment import _timetable_segments
from scriptvedit.nametags import object_rows
from scriptvedit.nametags import cues as _word_cues
from scriptvedit.state import _TERMINAL_FRAME_EFFECTS, _TIME_SHIFT_EFFECTS
from scriptvedit.timeline import _ScenePad, _abs_seconds, _camera_scene_of, _is_screen_fixed
from scriptvedit.warn import _warn

FORMAT = "scriptvedit.timetable/1"

# 区分線形でない動き（イージング・振動系・カメラの動き）を刻む秒
_STEP_SEC = 0.2

# 1つの Object の矩形のキーの上限（超えたら刻みを広げる）
_MAX_KEYS = 2000

# キーを間引くときの許容（px）。キーの間を線形で結んだ値との差がこれ以下なら同じとみなす
_KEY_TOL = 0.05

# 絵の中身の位置を変えない Effect（色・不透明度・切り抜き・合成の仕方・時間。部品の矩形を写せる）
_PIC_KEEP_EFFECTS = frozenset({
    "fade", "opacity", "wipe", "color_shift", "chroma_key", "vignette", "pixelize", "glow",
    "lut", "tint", "mask", "mask_wipe", "rounded", "blend_mode", "delete",
    "trim", "speed", "reverse", "freeze_frame", "repeat",
})

# 元の画素の位置を変えない Transform（部品の矩形を写せる。resize は倍率で写す）
_PIC_KEEP_TRANSFORMS = frozenset({"blur", "eq"})

# 元の媒体の種類（作ったときの _kind がこれなら、焼く前の姿の media_type に戻す）
_MEDIA_KINDS = frozenset({"image", "video", "audio", "text", "web"})


# --- コマ ---------------------------------------------------------------------

def _fps(project):
    return _fps_fraction(project.fps)


def _total_frames(project):
    """出力の総コマ数（1本レンダの枚数）"""
    total = project.duration or project._calc_total_duration()
    if not total:
        return 0
    return _output_frame_count(total, project.fps)


def _first_frame(t, fps):
    """時刻 t（秒）に映り始めるコマ（enable の開始と同じ丸め。0 以下は 0）"""
    if t is None or t <= 0:
        return 0
    return max(0, _tpad_first_frame(t, fps))


def _last_frame(t, fps):
    """時刻 t（秒）を終わりとする enable の閉区間 between(t, …, _t_ceil(終わり)) に入る最後のコマ。

    ffmpeg の enable の t は「pts × タイムベースの double 値」（タイムベースは背景の 1/fps）なので、
    同じ浮動小数の掛け算で比べる（有理数で数えると、10fps の 0.7 秒の終わりは 7 × 0.1 =
    0.7000000000000001 > 0.7 で窓の外なのに、コマ 7 を入れてしまう）。本体は
    filters/video._enable_last_frame（段階的な書き出しと共用）。
    """
    return _enable_last_frame(t, fps)


def _clamp_frame(f, total):
    return max(0, min(f, total - 1)) if total > 0 else 0


def _span_frames(project, start, duration, total):
    """表示の区間（開始秒・尺）→ (f0, f1)。尺の未確定（None）は全編"""
    if duration is None:
        return 0, max(total - 1, 0)
    fps = project.fps
    f0 = _first_frame(start, fps)
    f1 = _last_frame((start or 0) + duration, fps)
    return _clamp_frame(f0, total), _clamp_frame(f1, total)


def _obj_frames(project, obj, start, dur, total):
    """Object の映るコマ (f0, f1, f1 が確かか)。start は解いた開始秒、dur はレンダの尺（_resolve_obj_duration）。

    time() のある Object は enable の閉区間（_span_frames）。time() の無い Object は enable が無いので
    頭から映る（開始が 0 より後でも、tpad の start_mode=clone の複製で最初の絵が頭から映る）。
    画像・字は全編。動画は eof_action=pass で映像の終わり（EOF）に消えるので、f1 は EOF の前の
    最後のコマ（_video_eof_frame）。time() のある動画も、素材の映像（と _video_tail_hold の保持）が
    enable の終わりより先に尽きれば EOF で消える（§4.10: time(d) で素材より長く伸ばした分は保持しない）
    ので、f1 は enable の終わりと EOF の前の最後のコマの小さい方。
    3つ目は f1 の確からしさ（False は ±1 コマの誤差がありうる。_video_eof_frame）。
    """
    if obj.media_type == "video" and (obj.duration is not None or dur):
        eof = _video_eof_frame(project, obj, start, dur)
        if eof is not None:
            last, exact = eof
            if obj.duration is None:
                return 0, _clamp_frame(max(last, 0), total), exact
            f0, f1 = _span_frames(project, start, obj.duration, total)
            if last < f1 + (0 if exact else 2):
                # EOF が enable の終わりより先（不確かなら際どいときも）。f1 は小さい方
                return f0, _clamp_frame(max(min(last, f1), f0), total), exact
            return f0, f1, True
    f0, f1 = _span_frames(project, start, obj.duration, total)
    return f0, f1, True


# EOF のコマを数え上げで正確に求められる時間系 Effect（ほかは尺を畳んだ近似）
_EOF_EXACT_EFFECTS = frozenset({"trim", "speed"})


def _video_eof_frame(project, obj, start, dur):
    """動画の映像が EOF で消える前の最後のコマと、それが確かか（(コマ, bool)。None は EOF で切らない）。

    overlay（eof_action=pass）が重ねる側の最後のコマを映す最後のコマは、そのコマの pts × fps の
    四捨五入（半分は切り上げ）。FFmpeg 8.0 の実測で、素材の fps（10・25・30）と Project の fps
    （10・30）の組、speed の倍率（0.5・0.7・1・1.3・1.5・1.7・2・2.5・3）の全部で合う（「pts＋素材の
    1コマの長さ」の前のコマでは speed(1.7) などが1コマ多い）。最後のコマの pts =
    開始の tpad の複製の尺 ＋ 時間系 Effect を通した最後のコマの pts ＋ 終わりの保持（_video_tail_hold
    の分を tpad が素材のコマ数へ丸めた尺。time() のある Object だけ）。tpad の複製・保持の数は
    素材の fps で数える（tpad は入力のコマの速さで数える）。
    素材は焼く前の元素材（チェックポイントへ差し替わっていれば _audio_source）を probe し、素材の
    fps で並ぶコマの pts を trim・speed の順に通す（_EOF_EXACT_EFFECTS）。それ以外の時間系 Effect・
    コマの速さが分からない・素材の fps が Project と違うのにチェックポイントへ焼いた（焼いた動画は
    Project の fps）・stills / frames の生成物を焼いた（焼く側が最後の絵を保持して1コマ多く焼く
    ことがある）ときは尺を畳んだ近似で、確かさは False。__cache__ の生成物は probe せず
    _generated_length（Project の fps のコマ）。stills・frames・blender の生成物（_is_hold_artifact_path）は
    time(d) の分も保持するので、time() があれば EOF で切らない（None）。尺の分からない物も None
    （enable のまま。time() が無ければ「開始＋レンダの尺」。_shown_length_frame）。
    """
    fps = _fps(project)
    pre = obj._pre_checkpoint_ops
    baked = pre is not None and bool(obj._audio_source)
    src = obj._audio_source if baked else obj.source
    effects = [e for e in _ops_of(obj)[1] if e.name in _TIME_SHIFT_EFFECTS]
    if not isinstance(src, str):
        return None
    if _is_cache_artifact_path(src):
        if _is_hold_artifact_path(src) and obj.duration is not None:
            return None
        length = getattr(obj, "_generated_length", None)
        if not length:
            return None if obj.duration is not None else _shown_length_frame(project, start, dur)
        rate = fps
    else:
        if not _os.path.exists(src):
            return None if obj.duration is not None else _shown_length_frame(project, start, dur)
        info = project._probe_media(src)
        if not info or not info.get("has_video"):
            return None
        length = info.get("video_duration") or info.get("duration")
        if not length:
            return None
        try:
            rate = Fraction(info.get("video_rate") or 0)
        except (ValueError, ZeroDivisionError):
            rate = Fraction(0)
    exact = rate > 0 and all(e.name in _EOF_EXACT_EFFECTS for e in effects) \
        and not (baked and (rate != fps or _is_hold_artifact_path(src)))
    rate = rate if rate > 0 else fps
    if exact:
        last = _last_pts_by_frames(length, rate, effects)
        if last is None:
            return None
    else:
        last = Fraction(repr(float(_fold_time_effects(float(length), effects)))) - 1 / rate
    t0 = start or 0
    if t0 > 0:
        last += Fraction(_math.floor(Fraction(repr(_t_floor(t0))) * rate + Fraction(1, 2))) / rate
    if obj.duration is not None:
        hold = _video_tail_hold(obj)
        if hold > 0:
            pad = Fraction(repr(float(_t_ceil(hold + 1.0 / float(fps)))))
            last += Fraction(_math.floor(pad * rate + Fraction(1, 2))) / rate
    return _math.floor(last * fps + Fraction(1, 2)), exact


def _last_pts_by_frames(length, rate, effects):
    """素材のコマ（pts = i / rate。数は尺 × rate の四捨五入）を trim・speed の順に通した最後のコマの pts
    （コマが残らなければ None）。

    コマは等間隔のまま（m 枚・間隔 step）なので、列を作らずに数える。trim は pts ≥ start の最初の
    コマから「そのコマからの pts の差 < duration」のコマまでを残し、頭を 0 へ（setpts=PTS-STARTPTS）、
    speed は間隔を倍率で割る（setpts=PTS/倍率）。
    """
    m = _math.floor(Fraction(repr(float(length))) * rate + Fraction(1, 2))
    step = 1 / Fraction(rate)
    if m <= 0:
        return None
    for e in effects:
        if e.name == "trim":
            st = Fraction(repr(float(e.params.get("start") or 0)))
            d = e.params.get("duration")
            if not st and d is None:
                continue
            i0 = _math.ceil(st / step)
            i1 = m - 1
            if d is not None:
                i1 = min(i1, _math.ceil(i0 + Fraction(repr(float(d))) / step) - 1)
            if i1 < i0:
                return None
            m = i1 - i0 + 1
        elif e.name == "speed":
            f = Fraction(repr(float(e.params.get("factor", 1.0))))
            if f > 0:
                step = step / f
    return (m - 1) * step


def _shown_length_frame(project, start, dur):
    """尺の分からない生成物を「開始＋レンダの尺」に最も近いコマの1つ前で切る（time() の無い物だけ）"""
    if not dur or not _math.isfinite(float(dur)):
        return None
    return _first_frame((start or 0) + float(dur), project.fps) - 1, True


def _sec_frames(project, spans, total):
    """秒の区間の列 → コマの区間の列（[[f0, f1], …]。開始は最も近いコマ、終わりは閉区間）"""
    out = []
    fps = project.fps
    for s, e in spans:
        f0 = _clamp_frame(_first_frame(s, fps), total)
        f1 = _clamp_frame(_last_frame(e, fps), total)
        if f1 < f0:
            continue
        if out and f0 <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], f1)
        else:
            out.append([f0, f1])
    return out


# --- 焼く前の姿 -----------------------------------------------------------------

def _planning_copy(obj):
    """配置の計画に渡す浅い複製（チェックポイント・web で差し替わる前の素材と op に戻す）。

    焼いた Object は source が中間物、op が残りだけになっているので、焼く前の素材
    （_audio_source）と op（_pre_checkpoint_ops）を戻す（area_review.md §4）。終端フレーム Effect は
    「元の絵の箱」で置く（_terminal_bake を外し、Effect の列から除く）。shake は除き、振れ幅は
    呼ぶ側が広げる。元の Object は変えない。
    """
    c = _copy.copy(obj)
    pre = obj._pre_checkpoint_ops
    if pre is not None:
        c.transforms, c.effects = list(pre[0]), list(pre[1])
        if obj._audio_source:
            c.source = obj._audio_source
        if obj._kind in _MEDIA_KINDS:
            c.media_type = obj._kind
    if obj._web_source:
        c.source = obj._web_source
        c.media_type = "web"
    c._terminal_bake = None
    c.effects = [e for e in c.effects
                 if e.name not in _TERMINAL_FRAME_EFFECTS and e.name != "shake"]
    return c


def _ops_of(obj):
    """焼く前の (transforms, effects)"""
    pre = obj._pre_checkpoint_ops
    return (list(pre[0]), list(pre[1])) if pre is not None else (obj.transforms, obj.effects)


# --- 絵の中身の箱（Effect ごとの寸法の移り変わりを追う） ---------------------------

class _Inner:
    """overlay へ入る絵（フレーム）の中での、元の絵の箱（pic）と見える物の箱（outer）の計算。

    trace は _effect_ctx の (Effect, 前の寸法, 後の寸法) の列。scale は「寸法 × 倍率を偶数へ
    切り捨て、最大の寸法の pad の中央」（_fx_scale と同じ書き方を読む）、outline は縁の幅だけ
    広げる、drop_shadow は影の側へ広げる（approx）、ほかで寸法を変える Effect は中身の位置が
    決まらないので pic を None・outer をフレーム全体にする（approx）。
    引数の既定値と drop_shadow の広げ方は filters/video の _scale_value・_outline_width・
    _drop_shadow_extent を本体のフィルタ（_fx_scale・_fx_outline・_fx_drop_shadow）と共用する。
    scale の「偶数へ切り捨て・pad の中央」と outline の「四方へ縁の幅」は ffmpeg の式と同じ数え方を
    ここに Python で書いている（あちらの docstring にも「ここも直す」と書いてある）。どちらかを
    変えたら両方を直し、tests/test_timetable.py の画素の外接矩形のテストで確かめる。
    """

    def __init__(self, base, trace, dur):
        self.base = base
        self.steps = []
        self.exact = True
        self.mappable = True
        self.exprs = []   # 時刻で変わる倍率の式
        for e, before, after in trace:
            name = e.name
            if name == "scale":
                v = _scale_value(e.params)
                if before is None or before[0] is None or after is None:
                    self.steps.append(("whole", after))
                    self.mappable = False
                    self.exact = False
                    continue
                ev = None
                if isinstance(v, Expr) and not isinstance(v, Const):
                    ev = _compile_u_eval(v, dur)
                    self.exprs.append(v)
                const = float(v.value) if isinstance(v, Const) else (
                    float(v) if not isinstance(v, Expr) else None)
                self.steps.append(("scale", before, after, ev, const))
            elif name == "outline":
                wd = int(_outline_width(e.params))
                self.steps.append(("outline", wd, after))
            elif name == "drop_shadow":
                self.steps.append(("shadow", e.params, after))
                self.exact = False
            elif before != after:
                self.steps.append(("whole", after))
                self.mappable = False
                self.exact = False
            elif name not in _PIC_KEEP_EFFECTS:
                # 寸法は変えないが中身を歪める・動かす（perspective_warp・lens・glitch・
                # rotate_to・プラグイン）
                self.mappable = False
                self.exact = False
                self.steps.append(("whole", after))

    def boxes(self, u):
        """進行度 u の (pic, outer)（フレームの左上が原点。pic は決まらなければ None）"""
        w, h = self.base
        pic = (0.0, 0.0, float(w), float(h))
        outer = pic
        for st in self.steps:
            kind = st[0]
            if kind == "scale":
                _k, before, after, ev, const = st
                fw, fh = before
                s = const if ev is None else float(ev(u))
                sw = _math.trunc(fw * s / 2) * 2
                sh = _math.trunc(fh * s / 2) * 2
                pw, ph = after
                ox, oy = (pw - sw) / 2.0, (ph - sh) / 2.0
                kx = sw / float(fw) if fw else 0.0
                ky = sh / float(fh) if fh else 0.0

                def m(b, ox=ox, oy=oy, kx=kx, ky=ky):
                    return (ox + b[0] * kx, oy + b[1] * ky, ox + b[2] * kx, oy + b[3] * ky)
                pic = m(pic) if pic is not None else None
                outer = m(outer)
            elif kind == "outline":
                wd = st[1]
                pic = None if pic is None else (pic[0] + wd, pic[1] + wd, pic[2] + wd, pic[3] + wd)
                outer = (outer[0], outer[1], outer[2] + 2 * wd, outer[3] + 2 * wd)
            elif kind == "shadow":
                p, after = st[1], st[2]
                dx, dy, _bl, m_, left, _right, top, _bottom = _drop_shadow_extent(p)
                pic = None if pic is None else (pic[0] + left, pic[1] + top,
                                                pic[2] + left, pic[3] + top)
                body = (outer[0] + left, outer[1] + top, outer[2] + left, outer[3] + top)
                shadow = (body[0] + dx - m_, body[1] + dy - m_, body[2] + dx + m_, body[3] + dy + m_)
                outer = (max(0.0, min(body[0], shadow[0])), max(0.0, min(body[1], shadow[1])),
                         min(float(after[0]), max(body[2], shadow[2])),
                         min(float(after[1]), max(body[3], shadow[3])))
            else:   # whole
                after = st[1]
                pic = None
                outer = (0.0, 0.0, float(after[0]), float(after[1])) if after else outer
        return pic, outer


# --- Object の矩形 ----------------------------------------------------------------

class _Geo:
    """Object 1つの幾何（重ねる先・配置の計画・中身の箱・カメラ・精度）"""

    def __init__(self, project, obj, start, dur):
        self.ok = False
        self.reason = None
        self.q = "unknown"
        self.mappable = False
        self.src = None
        self.cam = None
        self.head = 0
        self.shake = None
        self.start = start
        self.dur = dur
        if obj.media_type == "text" or not obj.has_video or not dur:
            self.reason = "drawtext 系・映像なし・尺なし"
            return
        c = _planning_copy(obj)
        base, reason = _placed_base_dims(c)
        if base is None:
            self.reason = reason
            return
        transforms, effects = _ops_of(obj)
        canvas = _canvas_dims(obj)
        trace = []
        try:
            ctx = _effect_ctx(c, start, dur, base_dims=base, canvas=canvas, trace=trace)
        except ValueError as e:   # 寸法の決まらない式など（本レンダ自身も止まる）
            self.reason = str(e)
            return
        dims = ctx.pad_size or ctx.current_dims
        if dims is None or dims[0] is None:
            self.reason = "Effect の後の寸法が決まりません"
            return
        self.plan = _plan_placement(c, canvas, start, dur, pad_size=ctx.pad_size, dims=dims)
        self.inner = _Inner(base, trace, dur)
        self.canvas = canvas
        exact = self.inner.exact
        names = {e.name for e in effects}
        if names & _TERMINAL_FRAME_EFFECTS:
            exact = False
        self.shake = next((e for e in effects if e.name == "shake"), None)
        if self.shake is not None:
            exact = False
        tnames = [t.name for t in transforms]
        rotate = [t for t in transforms if t.name == "rotate"]
        for t in rotate:
            ang = t.params.get("rad")
            if isinstance(ang, Expr) and not isinstance(ang, Const):
                exact = False
            elif float(ang.value if isinstance(ang, Const) else ang or 0) % (2 * _math.pi) != 0:
                exact = False
        sc = _camera_scene_of(obj)
        if sc is not None and not _is_screen_fixed(obj) and sc._cam is not None:
            self.cam = sc._cam
            self.head = sc._head_frame
            exact = False
        if not self.plan.constant or self.inner.exprs:
            exact = False
        self.q = "exact" if exact else "approx"
        # 部品の矩形を写せるか（元の画素 → 中身の箱の線形）: 幾何を変えない op だけの Object
        self.mappable = (self.inner.mappable and not (names & _TERMINAL_FRAME_EFFECTS)
                         and all(n in _PIC_KEEP_TRANSFORMS or n == "resize" for n in tnames))
        if self.mappable:
            s = _copy.copy(c)
            s.transforms = []
            src, _r = _placed_base_dims(s)
            self.src = src
            self.mappable = src is not None and src[0] and src[1]
        self.time_shift = bool(names & _TIME_SHIFT_EFFECTS)
        self.ok = True

    def _exprs(self):
        """時刻で変わる式（move の x・y と scale の倍率）"""
        out = list(self.inner.exprs)
        mv = self.plan._move
        if mv is not None:
            for k in ("x", "y"):
                v = mv.params.get(k)
                if isinstance(v, Expr) and not isinstance(v, Const):
                    out.append(v)
        return out

    def key_frames(self, project, f0, f1):
        """矩形を求めるコマの列（区分線形の式の頂点の前後・刻み・カメラの動きの端）"""
        if f1 < f0:
            return [f0]
        fr = _fps(project)
        fps = float(fr)
        frames = {f0, f1}
        exprs = self._exprs()
        uniform = False   # shake は刻まず振れ幅で広げる（boxes_at）
        ends = []
        for ex in exprs:
            pieces = _pl_pieces(ex, self.dur)
            if pieces is None:
                uniform = True
                break
            ends.extend(_pl_ends(pieces))
        step = max(1, int(round(_STEP_SEC * fps)))
        if (f1 - f0) // step > _MAX_KEYS:
            step = -(-(f1 - f0) // _MAX_KEYS)
        if uniform:
            frames.update(range(f0, f1 + 1, step))
        else:
            for x in ends:
                base = _math.floor((self.start + x * self.dur) * fps)
                frames.update(k for k in range(base - 1, base + 3) if f0 <= k <= f1)
        must = {f0, f1}
        if self.cam is not None:
            for k0, k1 in self.cam.moves():
                a, b = self.head + k0, self.head + k1
                for k in (a - 1, a, b, b + 1):
                    if f0 <= k <= f1:
                        frames.add(k)
                        must.add(k)
                lo, hi = max(a, f0), min(b, f1)
                if lo <= hi:
                    frames.update(range(lo, hi + 1, step))
        return _cap_frames(sorted(frames), must)

    def boxes_at(self, f, fps):
        """コマ f の (pic, outer)（画面の座標。pic は決まらなければ None）"""
        t = float(Fraction(f) / fps)
        frame = self.plan.box_at(t)
        u = float(self.plan._u(t))
        pic, outer = self.inner.boxes(u)
        x, y = frame[0], frame[1]
        pic = None if pic is None else (pic[0] + x, pic[1] + y, pic[2] + x, pic[3] + y)
        outer = (outer[0] + x, outer[1] + y, outer[2] + x, outer[3] + y)
        if self.shake is not None:
            W, H = self.canvas
            amp = self.shake.params.get("amplitude", 0.02)
            outer = (outer[0] - amp * W, outer[1] - amp * H, outer[2] + amp * W, outer[3] + amp * H)
        if self.cam is not None:
            k = f - self.head
            outer = self.cam.rect_to_screen(outer, k)
            pic = None if pic is None else self.cam.rect_to_screen(pic, k)
        return pic, outer


def _cap_frames(frames, must):
    """コマの列を _MAX_KEYS 点までに間引く（must（両端・カメラの動きの端）は残し、ほかは等間隔に選ぶ）。

    刻む経路は刻みを広げて上限に収めるが、区分線形の式の頂点の経路は頂点ごとに最大4コマを足すので、
    点の多い keyframes を move と scale の両方に書くと上限を超えうる。そのときだけ間引く。
    """
    if len(frames) <= _MAX_KEYS:
        return frames
    keep = sorted(k for k in must if k in set(frames))
    rest = [k for k in frames if k not in must]
    room = max(_MAX_KEYS - len(keep), 0)
    if room and rest:
        stride = len(rest) / float(room)
        keep.extend(rest[min(int(i * stride), len(rest) - 1)] for i in range(min(room, len(rest))))
    return sorted(set(keep))


def _r1(v):
    return round(float(v) + 0.0, 1) + 0.0


def _key(f, box):
    return [f] + [_r1(v) for v in box]


def _compress(keys):
    """キーの列を間引く（キーの間を線形で結んだ値と _KEY_TOL 以内の中間のキーを除く。全部同じなら1点）"""
    if not keys:
        return []
    if all(k[1:] == keys[0][1:] for k in keys):
        return [keys[0]]
    out = [keys[0]]
    for i in range(1, len(keys) - 1):
        a, b, c = out[-1], keys[i], keys[i + 1]
        span = c[0] - a[0]
        r = (b[0] - a[0]) / float(span) if span else 0.0
        if all(abs(a[j] + (c[j] - a[j]) * r - b[j]) <= _KEY_TOL for j in range(1, 5)):
            continue
        out.append(b)
    out.append(keys[-1])
    return out


def _moving(keys):
    """矩形が変わる区間（[[f0, f1], …]）"""
    out = []
    for a, b in zip(keys, keys[1:]):
        if a[1:] == b[1:]:
            continue
        if out and a[0] <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b[0])
        else:
            out.append([a[0], b[0]])
    return out


def _map_rect(rect, src, pic):
    """元の画素の矩形 rect を中身の箱 pic へ線形に写す"""
    sw, sh = src
    kx = (pic[2] - pic[0]) / float(sw)
    ky = (pic[3] - pic[1]) / float(sh)
    return (pic[0] + rect[0] * kx, pic[1] + rect[1] * ky, pic[0] + rect[2] * kx, pic[1] + rect[3] * ky)


def _approx_end(where, sure):
    """f1 が確かでない（EOF のコマに ±1 の誤差がありうる）行は、矩形の q の exact を approx にする"""
    if not sure and where.get("rect") and where["rect"].get("q") == "exact":
        where["rect"]["q"] = "approx"
    return where


def _unknown():
    return {"q": "unknown", "keys": []}


def object_where(project, obj, start, duration, f0, f1, parts):
    """Object 1つの矩形・動きの区間・部品の矩形と区間・鳴っている区間（時刻表の行の review の列）。

    start・duration は名札の行の値（解いた開始秒とレンダの尺）、f0・f1 は行のコマ、parts は
    obj._parts（T4）。戻り値 {rect, moving, sound, parts:[{f0, f1, rect}]}（rect は {q, keys}、
    映像の無い Object は None）。キャッシュを作るとき（layercache._nametag_meta）も同じ値を控える。
    """
    total = _total_frames(project)
    fr = _fps(project)
    sound = []
    if obj.has_audio:
        try:
            sound = _sec_frames(project, _sounding_intervals(project, obj), total)
        except RuntimeError:   # 尺の取れない素材（レンダ自身も止まる）
            sound = []
    if not obj.has_video:
        return {"rect": None, "moving": [], "sound": sound,
                "parts": [_part_frames(project, p, start, f0, f1, False, total) for p in parts]}
    geo = _Geo(project, obj, start, duration)
    rect, moving, pics = _unknown(), [], None
    if geo.ok:
        frames = geo.key_frames(project, f0, f1)
        outer_keys, pics = [], []
        for f in frames:
            pic, outer = geo.boxes_at(f, fr)
            outer_keys.append(_key(f, outer))
            pics.append((f, pic))
        keys = _compress(outer_keys)
        rect = {"q": geo.q, "keys": keys}
        moving = _moving(keys)
    out_parts = []
    for p in parts:
        row = _part_frames(project, p, start, f0, f1, geo.ok and geo.time_shift, total)
        if not geo.ok:
            row["rect"] = _unknown()
        elif p.get("rect") is None:
            row["rect"] = dict(rect)
        elif geo.mappable and all(pic is not None for _f, pic in pics):
            row["rect"] = {"q": geo.q, "keys": _compress(
                [_key(f, _map_rect(p["rect"], geo.src, pic)) for f, pic in pics])}
        else:
            # 写せない Object（幾何を変える op）は Object の矩形へ落とす
            row["rect"] = {"q": "approx" if geo.q != "unknown" else "unknown",
                           "keys": list(rect["keys"])}
        out_parts.append(row)
    return {"rect": rect, "moving": moving, "sound": sound, "parts": out_parts}


def _part_frames(project, p, start, f0, f1, whole, total):
    """部品の見えるコマ（at・until は Object の頭からの秒。時間系の Effect つきは Object の全区間）"""
    if whole or (p.get("at") is None and p.get("until") is None):
        return {"f0": f0, "f1": f1, "rect": None}
    fps = project.fps
    a = f0 if p.get("at") is None else max(f0, _first_frame(start + p["at"], fps))
    b = f1 if p.get("until") is None else min(f1, _last_frame(start + p["until"], fps))
    if b < a:
        return {"f0": None, "f1": None, "rect": None}
    return {"f0": _clamp_frame(a, total), "f1": _clamp_frame(b, total), "rect": None}


# --- 表 ------------------------------------------------------------------------

def _z_order(project):
    """重ねる順（z。0 が一番下）: id(Object) → 添字。

    映像の Object を Project._render_order()（本レンダ・並列チャンクの sorted_objects と同じ関数）で
    並べ、合成のループの段（_overlay_steps）を開いた順。カメラつきの場面のメンバーは場面の画の
    位置に、その中で重ねる順に並び、直後に場面の固定の物が来る。
    """
    vids = [o for o in project._render_order() if o.has_video]
    order = []
    for step in _overlay_steps(project, vids):
        if step[0] == "scene":
            order.extend(step[2])
            order.extend(step[3])
        else:
            order.append(step[1])
    return {id(o): i for i, o in enumerate(order)}


def _replay_where(raw):
    """キャッシュの控え（cache='make' のメタ）の where（形が正しければ。無ければ None）"""
    w = raw.get("where") if isinstance(raw, dict) else None
    if not isinstance(w, dict) or not all(k in w for k in ("rect", "moving", "sound", "parts")):
        return None
    return w


def _scene_row(project, sc, total):
    """場面1つの行 {id, info, f0, f1, world, zoom, moves}"""
    try:
        s = _abs_seconds(project, f"{sc.id}.start", what=f"scene '{sc.name}' の頭")
        e = _abs_seconds(project, f"{sc.id}.end", what=f"scene '{sc.name}' の終わり")
    except (RuntimeError, ValueError, TypeError):
        s = e = None
    fps = project.fps
    f0 = None if s is None else _clamp_frame(_first_frame(s, fps), total)
    # 場面は区切り: 終わりのコマは次の場面の頭（終わりの秒に最も近いコマ）の1つ前
    f1 = None if e is None else _clamp_frame(max(_first_frame(e, fps) - 1,
                                                   f0 if f0 is not None else 0), total)
    cam = sc._cam
    row = {"id": sc.id, "info": _json.loads(_json.dumps(sc.info, ensure_ascii=False)),
           "f0": f0, "f1": f1, "world": None, "zoom": None, "moves": []}
    if cam is not None:
        row["world"] = [cam.world[0], cam.world[1]]
        row["zoom"] = [round(cam.min_zoom(), 4), round(cam.max_zoom(), 4)]
        row["moves"] = [[sc._head_frame + k0, sc._head_frame + k1] for k0, k1 in cam.moves()]
    return row


def _scenes(project, total):
    """場面の行（入った順）。キャッシュから再生したレイヤーの場面は、メタの控え
    （layer_scenes。Project._layer_cache_scenes）を、そのレイヤーの位置に差し込む。
    """
    live = [(sc._start_index, _scene_row(project, sc, total))
            for sc in getattr(project, "_scenes", None) or []]
    stored = getattr(project, "_layer_cache_scenes", None) or {}
    if not any(stored.values()):
        return [row for _i, row in live]
    pos = {id(o): i for i, o in enumerate(project.objects)}
    groups = sorted((pos[k], rows) for k, rows in stored.items() if rows and k in pos)
    out = []
    for i, row in live:
        while groups and groups[0][0] < i:
            out.extend(_json.loads(_json.dumps(groups.pop(0)[1], ensure_ascii=False)))
        out.append(row)
    for _i, rows in groups:
        out.extend(_json.loads(_json.dumps(rows, ensure_ascii=False)))
    return out


def _meta_scenes(raw):
    """cache='make' のメタの scenes（layer_scenes の控え）を検証して返す（壊れていれば空）"""
    keys = ("id", "info", "f0", "f1", "world", "zoom", "moves")
    if not isinstance(raw, list) or not all(
            isinstance(r, dict) and all(k in r for k in keys) for r in raw):
        return []
    return raw


def layer_scenes(project, start, end):
    """レイヤー1つ（project.objects[start:end]）の場面の行（cache='make' のメタに控える形）。

    場面の終わりのマーカー（_ScenePad）がその範囲にある場面を、入った順に返す。再生したレイヤーは
    実行しないので、時刻表の scenes はこの控えから出す（カメラつきの場面の world・zoom・moves も
    控える。moves は Project のコマ。scene M4）。
    """
    def run():
        total = _total_frames(project)
        mine = {id(o.scene) for o in project.objects[start:end]
                if isinstance(o, _ScenePad) and getattr(o, "scene", None) is not None}
        rows = [_scene_row(project, sc, total) for sc in getattr(project, "_scenes", None) or []
                if id(sc) in mine]
        return _json.loads(_json.dumps(rows, ensure_ascii=False))
    return _with_project(project, run)


def _markers(project, total):
    out = []
    seen = set()
    fps = project.fps
    for t, label in getattr(project, "_markers", None) or []:
        sec = _resolve_marker_time(project, t, label)
        key = (sec, label)
        if key in seen:
            continue
        seen.add(key)
        out.append({"f": _clamp_frame(_first_frame(sec, fps), total), "label": label})
    out.sort(key=lambda m: m["f"])
    return out


def _cues(project, total):
    fps = project.fps
    return [{"ref": c["ref"], "word": c["word"], "nth": c["nth"],
             "f": None if c["t"] is None else _clamp_frame(_first_frame(c["t"], fps), total),
             "precision": c["precision"]}
            for c in _word_cues(project)]


def _with_project(project, fn):
    """project を現在の Project にして fn() を呼ぶ（length の probe・_frame_us が読む）"""
    prev = current_project()
    if prev is not project:
        activate(project)
    try:
        return fn()
    finally:
        if prev is not project:
            activate(prev)


def build(project, *, segments=True):
    """時刻表の dict（形式 scriptvedit.timetable/1）。タイムラインを解いた Project に呼ぶ。

    何も生成しない（生成物を probe しない）。p.timetable() は自分の dry_run の後にこれを呼ぶ。
    segments=False は segments を空にする（区間の鍵はコマンドを組んで取るので、読まない点検は省く）。
    """
    return _with_project(project, lambda: _build(project, segments))


def _screen_fixed(project, obj):
    """時刻表の行の screen: カメラつきの場面の画面に固定の物か、sc.screen(obj) した物"""
    roles = getattr(project, "_cam_roles", None) or {}
    return bool(roles.get(id(obj), (None, None))[1] == "fixed"
                or getattr(obj, "_on_screen", False))


def _build(project, segments=True):
    total = _total_frames(project)
    z = _z_order(project)
    replay_seen = {}
    objects = []
    for obj, rep, row in object_rows(project):
        live = obj is not None
        target = obj if live else rep
        if live:
            f0, f1, sure = _obj_frames(project, obj, row["start"], row["duration"], total)
            where = _approx_end(object_where(project, obj, row["start"], row["duration"], f0, f1,
                                             row["parts"]), sure)
            screen = _screen_fixed(project, obj)
        else:
            i = replay_seen[id(rep)] = replay_seen.get(id(rep), -1) + 1
            stored = (getattr(project, "_layer_cache_rows", None) or {}).get(id(rep)) or []
            where = _replay_where(stored[i]) if i < len(stored) else None
            if where is not None and isinstance(where.get("f0"), int) \
                    and isinstance(where.get("f1"), int):
                # 実行したときと同じコマ（time() の無い Object の規則は _obj_frames）
                f0, f1 = where["f0"], where["f1"]
            else:
                f0, f1 = _span_frames(project, row["start"], row["duration"], total)
            if where is None:
                where = {"rect": _unknown(), "moving": [], "sound": [],
                         "parts": [_part_frames(project, p, row["start"], f0, f1, False, total)
                                   for p in row["parts"]]}
                for pr in where["parts"]:
                    pr["rect"] = _unknown()
            # 再生した行は控えの screen（控えの無い古いメタは False）
            screen = bool(where.get("screen", False))
        parts = []
        for p, pw in zip(row["parts"], where["parts"]):
            parts.append({"id": p["id"], "name": p["name"], "f0": pw["f0"], "f1": pw["f1"],
                          "rect": pw["rect"], "text": p["text"], "size": p["size"],
                          "spoken": p["spoken"], "skim": p["skim"], "info": p["info"]})
        has_rect = where["rect"] is not None
        objects.append({
            "id": row["id"], "auto": row["auto"], "sig": row["sig"], "scene": row["scene"],
            "screen": screen, "site": row["site"], "info": row["info"], "kind": row["kind"],
            "z": z.get(id(target)) if has_rect else None,
            "f0": f0, "f1": f1, "rect": where["rect"], "moving": where["moving"],
            "sound": where["sound"], "parts": parts,
        })
    return {
        "format": FORMAT,
        "source": {"width": int(project.width), "height": int(project.height),
                   "fps": project.fps, "frames": total, "window": None},
        "objects": objects,
        "scenes": _scenes(project, total),
        "cues": _cues(project, total),
        "markers": _markers(project, total),
        # 段階的な書き出し（increment.py）の区間。id は区間の鍵（同じなら同じ画）
        "segments": _timetable_segments(project) if segments else [],
    }


def layer_where(project, objs):
    """cache='make' のメタに控える where の列（objs はレイヤーの Object。layer_rows と同じ順）。

    再生したレイヤーの行は、この控えから矩形・動きの区間・鳴っている区間・部品とコマ（f0・f1）を
    出す（無ければ unknown）。どの鍵・鮮度にも使わない。時刻表は出力に効かないので、1つの Object の
    計算が失敗しても警告してその行を None（再生では unknown）にし、キャッシュの書き出しは止めない。
    """
    def run():
        total = _total_frames(project)
        out = []
        for o in objs:
            try:
                dur = project._resolve_obj_duration(o)
                f0, f1, sure = _obj_frames(project, o, o.start_time, dur, total)
                w = _approx_end(object_where(project, o, o.start_time, dur, f0, f1, o._parts), sure)
                w["f0"], w["f1"] = f0, f1
                # カメラつきの場面の画面に固定の物か（再生した行の screen。scene M4）
                w["screen"] = _screen_fixed(project, o)
                out.append(_json.loads(_json.dumps(w, ensure_ascii=False)))
            except Exception as e:   # 検査の失敗でレンダを止めない
                _warn(project, f"時刻表: レイヤーキャッシュに控える矩形を求められません"
                               f"（{type(e).__name__}: {e}）。再生した行は unknown になります")
                out.append(None)
        return out
    return _with_project(project, run)


# --- つなぐ ----------------------------------------------------------------------

def _shift_keys(rect, df):
    if rect is None:
        return None
    return {"q": rect["q"], "keys": [[k[0] + df] + list(k[1:]) for k in rect["keys"]]}


def _shift_spans(spans, df):
    return [[a + df, b + df] for a, b in spans]


def _sf(f, df):
    return None if f is None else f + df


def concat(tables, segments=None):
    """章ごとの時刻表をつないだ1本の表を返す（dict だけを読む）。

    tables: [(接頭辞, 表), …]。ID（Object・部品・場面・語の ref）に「接頭辞/」を付け、コマを前の
    表の総コマ数だけずらし、z を前の表の映像の Object の数だけずらす。寸法・fps は全部の表で同じで
    なければ ValueError。segments を渡せばそれを最上位の segments にする（省略は各表の segments を
    ずらしてつなぐ）。
    """
    if not tables:
        raise ValueError("wheremap.concat: 表が1つもありません")
    for prefix, t in tables:
        if not isinstance(t, dict) or t.get("format") != FORMAT:
            got = t.get("format") if isinstance(t, dict) else type(t).__name__
            raise ValueError(f"wheremap.concat: 形式が違います（{prefix}: {got!r}）")
        if not isinstance(t.get("source"), dict) or not all(
                k in t["source"] for k in ("width", "height", "fps", "frames")):
            raise ValueError(f"wheremap.concat: source（width・height・fps・frames）がありません"
                             f"（{prefix}）")
    first = tables[0][1]
    src0 = first["source"]
    out = {"format": FORMAT,
           "source": {"width": src0["width"], "height": src0["height"], "fps": src0["fps"],
                      "frames": 0, "window": None},
           "objects": [], "scenes": [], "cues": [], "markers": [], "segments": []}
    df = 0
    dz = 0
    for prefix, t in tables:
        s = t["source"]
        if (s["width"], s["height"], s["fps"]) != (src0["width"], src0["height"], src0["fps"]):
            raise ValueError(
                f"wheremap.concat: 寸法・fps が違います（{prefix}: {s['width']}x{s['height']}"
                f"@{s['fps']}、先頭: {src0['width']}x{src0['height']}@{src0['fps']}）")

        def pid(x, prefix=prefix):
            return None if x is None else f"{prefix}/{x}"
        zmax = -1
        for o in t["objects"]:
            r = dict(o)
            r["id"] = pid(o["id"])
            r["scene"] = pid(o["scene"])
            r["z"] = None if o["z"] is None else o["z"] + dz
            if o["z"] is not None:
                zmax = max(zmax, o["z"])
            r["f0"], r["f1"] = _sf(o["f0"], df), _sf(o["f1"], df)
            r["rect"] = _shift_keys(o["rect"], df)
            r["moving"] = _shift_spans(o["moving"], df)
            r["sound"] = _shift_spans(o["sound"], df)
            r["parts"] = []
            for p in o["parts"]:
                q = dict(p)
                q["id"] = pid(p["id"])
                q["f0"], q["f1"] = _sf(p["f0"], df), _sf(p["f1"], df)
                q["rect"] = _shift_keys(p["rect"], df)
                r["parts"].append(q)
            out["objects"].append(r)
        for sc in t["scenes"]:
            r = dict(sc)
            r["id"] = pid(sc["id"])
            r["f0"], r["f1"] = _sf(sc["f0"], df), _sf(sc["f1"], df)
            r["moves"] = _shift_spans(sc["moves"], df)
            out["scenes"].append(r)
        for c in t["cues"]:
            r = dict(c)
            r["ref"] = pid(c["ref"])
            r["f"] = _sf(c["f"], df)
            out["cues"].append(r)
        for m in t["markers"]:
            out["markers"].append({"f": m["f"] + df, "label": m["label"]})
        for g in t["segments"]:
            out["segments"].append({"f0": g["f0"] + df, "f1": g["f1"] + df, "id": g["id"]})
        df += s["frames"]
        dz += zmax + 1
    out["source"]["frames"] = df
    if segments is not None:
        out["segments"] = [{"f0": int(g["f0"]), "f1": int(g["f1"]), "id": str(g["id"])}
                           for g in segments]
    return out
