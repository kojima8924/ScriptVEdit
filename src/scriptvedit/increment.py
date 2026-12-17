# -*- coding: utf-8 -*-
"""段階的な書き出し（render(incremental=True)）。base M4。

場面の頭で全編をいくつかの区間に切り、区間ごとに「原点からの時刻で組んだコマンド」から
鍵を取って __cache__/artifacts/vseg/<鍵>.mp4 に書き出す。鍵が同じ区間は作り直さないので、
場面を1つ直すと書き出すのはその区間だけになる。区間は区間結合（segments.py）と同じ
concat（-c copy）でつなぎ、音声は全編1本の音声レグ（parallel._build_audio_leg_cmd）を mux する。

区切りと原点（_layout）:
  - 区切り = 全レイヤーの場面の頭を最も近いコマ（tpad・enable と同じ丸め。_tpad_first_frame）へ
    丸めた所。キャッシュから再生したレイヤーの場面はメタの控えの f0。30 コマ（_SEGMENT_MIN_FRAMES）
    未満の区間は前の区間へ足す（最初の区間なら次へ）。
  - 区間には、そこに映る Object を全部入れる（enable の閉区間と同じ丸め。境目の1枚も）。
  - 原点 ko = 区間の頭と「時間に依る Object の開始」の早い方をコマへ切り下げた所。時間に依る
    Object は開始を原点ぶんずらして組む（秒は 0.1µs に丸める）。subtitles / karaoke は字幕の
    ファイルの時刻を入力の時刻と比べるので、開始を 0 とみなす（原点は 0 になる）。
  - 区間へ切り詰める物（原点を引き戻さない。_static_ops: Transform と Effect の値が定数で、Effect が
    move・blend_mode だけ）:
      ① 静止画（"still"）。区間に映るコマだけの尺に置き直す。
      ② stills() の列（"stills"）。項目の時刻表（開始コマ）を区間に映るコマで切り出した列を
         stillseq._stills_artifact で作り直し、それに差し替える（章を通した列でも、直した項目の
         区間しか鍵が変わらない）。保持中のコマは最後の項目で埋める。
      ③ 最後のコマを保持中（区間に映る最初のコマが「開始のコマ＋コマ数」以降）の frames / 図 /
         puppet_clip の生成物（"hold"）。最後のコマだけの .mov（frames/ の下。保持の対象）を
         作り、静止画と同じに区間へ切り詰める。
  - 全体を1区間にする（_whole_reason。点検の info segment-whole）: 尺の未確定の映像（time() の
    無い映像・progress_bar。総尺が式に入る）。
  - カメラつきの場面（scene M4）も場面の頭で切る。カメラの時刻は場面の頭のコマからの数
    （perspective の in-1+F の F = 枝の最初のコマ − 場面の頭のコマ）なので、区間を組む間は場面の頭の
    コマ（Scene._head_frame）も Object の開始と同じだけ原点ぶんずらす（F は変わらず、前の場面の尺で
    区間の鍵が動かない）。区間へ切り詰めたメンバー・固定の物の写しは、元の Object と同じ合成の役
    （project._cam_roles）で場面の画に入れる。どちらも呼ぶ間だけで、finally で戻す。カメラの式は
    枝が映すコマの範囲で選ばれる部分だけにする（Camera.filters の window。区間に映らない動きの
    書き方で鍵が変わらない。境目の1枚で次の区間に入る場面も、その1枚で選ばれる動きだけが入る）。
  - 上流の尺で後ろの区間の鍵が変わらない条件は、場面の頭が格子に乗り（点検の info
    scene-off-grid）、区間の頭をまたぐ時間に依る Object が無いこと（segment-straddler）。

区間のコマンド（_segment_cmd）は並列レンダのチャンク（parallel._build_chunk_ffmpeg_cmd）と同じ形:
背景の PTS を区間の頭（原点からの秒）へ送り、合成のループ filters/video._build_overlay_chain（T8 の
4つ目の経路）を区間の窓で呼び、最後に PTS を戻す。開始のずらしは呼ぶ間だけで、finally で戻す。

鍵（_segment_key）= 区間のコマンド（-i の直後は _src_signature。出力パスと -threads は除く）＋
コマ数＋_SEGMENT_VER。区切り・原点・切り詰めの決まりを変えたら _SEGMENT_VER を上げる。
フィルタ文字列の中のパス（fontfile・movie= など）は render_key と同じく書き換えない。

dry_run（CLAUDE.md §3 の収集経路「段階的な書き出しの区間」）: 全区間・切り出した列・最後のコマの
.mov・音声レグ・測定の「パス → コマンド」を、有無を見ずに cache に載せ、main は結合と mux の
コマンド（concat リストは __cache__/work/increment_<鍵>/。鍵は区間の鍵と音声レグの鍵から）。

実レンダ（_render_incremental）: チェックポイントは計画して最終状態だけ当て（実行しない）、
鍵を dry_run の規則で取ってから（_plan）、欠けた区間に映る Object と cache='make' のレイヤーの
Object の分だけ実行する（_ensure_checkpoints(only=)）。区間は一時パスへ書いてコマ数を確かめてから
os.replace（stillseq._commit_verified）。区間・切り出した列・最後のコマの .mov の命中は「0 バイトで
なく、コマ数が合う」とき（違えば作り直す）で、命中したら cache._touch_hit で mtime を更新する
（命中した区間に映る Object のチェックポイントは触らない）。ただし音声レグが外れたときは、
音声つきの Object のチェックポイントも実行する（音声レグと正規化の測定パスは、映像入力の添字を
保つためにそれを -i に入れる）。

場面の終わりまで出る物は、閉区間の窓の境目の1枚で次の区間にも入る（中身を直すと次の区間の鍵も
変わり、時間に依る物なら次の区間の原点を引き戻す）。覆われているかは見ない。

parallel.py・segments.py と同じく project を第1引数に取る自由関数だけを置く（Project は
import しない）。import は increment → segments・parallel の一方向（逆向きにしない）。
"""

import copy as _copy
import math as _math
import os
import shutil as _shutil
import time as _time
from fractions import Fraction

from scriptvedit.cache import _is_hold_artifact_path, _sig_key, _src_signature, _touch_hit
from scriptvedit.chapters import _chapters_metadata_path, _write_chapters_metadata
from scriptvedit.context import activate, current_project
from scriptvedit.expr import Const, Expr
from scriptvedit.ffmpeg import _decoder_input_args, _run_ffmpeg, _unique_tmp_path
from scriptvedit.filters.video import (
    _DRAFT_SCALE_FILTER, _build_input_args, _build_overlay_chain, _enable_last_frame,
    _fps_fraction, _output_frame_count, _tpad_first_frame, _unwrap_raw_stream_ref)
from scriptvedit.objects import Object
from scriptvedit.parallel import _build_audio_leg_cmd, _build_concat_mux_cmd, _write_concat_list
from scriptvedit.segments import (_audio_leg_ok, _audio_leg_path, _ensure_audio_leg,
                                  _segments_has_audio)
from scriptvedit.state import _ARTIFACT_DIR, _CACHE_DIR, _ENGINE_VER
from scriptvedit.stillseq import (
    _ENCODE_ARGS, _FRAMES_KIND, _commit_verified, _count_video_frames, _fps_text,
    _stills_artifact)
from scriptvedit.timeline import _abs_seconds

# 区切り・原点・切り詰めの決まりの版（鍵に入る。変えたら上げる）
_SEGMENT_VER = "1"

# これより短い区間は前の区間へ足す（コマ）
_SEGMENT_MIN_FRAMES = 30

# 区間の置き場（内容鍵の名前の .mp4）と、結合の作業ディレクトリ
_VSEG_DIR = os.path.join(_ARTIFACT_DIR, "vseg")
_INCREMENT_WORK_DIR = os.path.join(_CACHE_DIR, "work")

# 区間へ切り詰めてよい Effect（値が定数なら絵が時間で変わらない）
_STATIC_EFFECTS = frozenset({"move", "blend_mode"})

# 場面の頭が格子に乗っているとみなす誤差（秒）
_GRID_TOL = 1e-6

# lossless=True（テスト用）の符号化。1本レンダの -qp 0 と画素まで比べる
_LOSSLESS_ARGS = ["-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", "-an"]


class _Member:
    """区間に入る Object 1つ。kind は "shift"（開始を原点ぶんずらす）・"still"・"stills"・"hold"
    （区間へ切り詰める）。a・b は区間に映る最初と最後のコマ（全編のコマ番号）、f0 は Object の
    映る最初のコマ。"""
    __slots__ = ("obj", "kind", "a", "b", "f0")

    def __init__(self, obj, kind, a, b, f0):
        self.obj, self.kind, self.a, self.b, self.f0 = obj, kind, a, b, f0


class _Segment:
    """区間 [k0, k1)（コマ）と原点 ko。key・path・cmd・arts（切り出した列などの
    {パス: (コマンド, 生成する関数, コマ数)}）は _plan が置く。"""

    def __init__(self, k0, k1):
        self.k0, self.k1 = k0, k1
        self.ko = k0
        self.members = []
        self.straddlers = []
        self.split = True          # False は全体を1区間（原点 0・Object をそのまま使う）
        self.key = None
        self.path = None
        self.cmd = None
        self.arts = {}

    @property
    def frames(self):
        return self.k1 - self.k0


class _Layout:
    """区切りの計画（鍵の無い部分。点検も読む）"""

    def __init__(self):
        self.total = 0
        self.whole = None          # 全体を1区間にする理由（None は場面で切る）
        self.has_scenes = False
        self.off_grid = []         # [(場面の ID, 頭の秒, 丸めたコマ)]
        self.segments = []


def _with_project(project, fn):
    prev = current_project()
    if prev is not project:
        activate(project)
    try:
        return fn()
    finally:
        if prev is not project:
            activate(prev)


def _const(v):
    """値が時間で変わらない定数か（Const 以外の Expr・関数・Object を含めば False）"""
    if isinstance(v, Const):
        return True
    if isinstance(v, (Expr, Object)) or callable(v):
        return False
    if isinstance(v, dict):
        return all(_const(x) for x in v.values())
    if isinstance(v, (list, tuple)):
        return all(_const(x) for x in v)
    return True


def _static_ops(obj):
    """区間へ切り詰めてよい op だけか（Transform の値が定数、Effect は move・blend_mode の定数だけ）。

    焼ける Effect（fade・scale など）はチェックポイントへ焼かれて時間に依る動画になるので、
    焼く前（点検）と焼いた後（書き出し）で結論が変わらない。
    """
    if any(not _const(t.params) for t in obj.transforms):
        return False
    return all(e.name in _STATIC_EFFECTS and _const(e.params) for e in obj.effects)


def _is_subtitles(obj):
    spec = getattr(obj, "_text_spec", None)
    return obj.media_type == "text" and isinstance(spec, dict) and spec.get("kind") == "subtitles"


def _whole_reason(project, objs):
    """全体を1区間にする理由（None は場面で切ってよい）"""
    for o in objs:
        spec = getattr(o, "_text_spec", None)
        if isinstance(spec, dict) and spec.get("kind") == "progress_bar":
            return "progress_bar があります（総尺が式に入る）"
        if o.duration is None:
            return f"尺の決まっていない映像（time() の無い {os.path.basename(str(o.source))}）があります"
    return None


def _scene_heads(project, fps):
    """(場面の ID, 頭の秒, 丸めたコマ) の列。再生したレイヤーの場面はメタの控えの f0（秒は None）"""
    heads = []
    for sc in getattr(project, "_scenes", None) or []:
        try:
            t = _abs_seconds(project, f"{sc.id}.start", what=f"scene '{sc.name}' の頭")
        except (RuntimeError, ValueError, TypeError):
            continue
        t = float(t)
        heads.append((sc.id, t, 0 if t <= 0 else _tpad_first_frame(t, fps)))
    for rows in (getattr(project, "_layer_cache_scenes", None) or {}).values():
        for r in rows or []:
            if isinstance(r, dict) and isinstance(r.get("f0"), int):
                heads.append((r.get("id"), None, r["f0"]))
    return heads


def _merge_short(bounds):
    """[0, b1, …, total] → 30 コマ未満の区間を前の区間へ足した [(k0, k1), …]"""
    spans = [[a, b] for a, b in zip(bounds, bounds[1:]) if b > a]
    out = []
    for s in spans:
        if out and s[1] - s[0] < _SEGMENT_MIN_FRAMES:
            out[-1][1] = s[1]
        else:
            out.append(s)
    if len(out) > 1 and out[0][1] - out[0][0] < _SEGMENT_MIN_FRAMES:
        out[1][0] = out[0][0]
        out.pop(0)
    return [tuple(s) for s in out]


def _visible_frames(obj, fps, total):
    """Object の映る (最初, 最後) のコマ（enable の閉区間と同じ丸め。尺の未確定は全編）"""
    if obj.duration is None:
        return 0, total - 1
    s = obj.start_time
    f0 = 0 if s <= 0 else _tpad_first_frame(s, fps)
    f1 = _enable_last_frame(s + obj.duration, fps)
    return max(0, f0), min(f1, total - 1)


def _round7(x):
    """秒を 0.1µs に丸める（上流の足し算の端数で鍵を変えない）"""
    return round(float(x), 7)


def _origin_frame(obj, fr):
    """時間に依る Object の原点の候補（開始を切り下げたコマ。字幕は 0）。

    開始がコマの格子から 1µs 以内なら、そのコマ（time() の足し算の端数で 2.0333333333333 が
    60.99999 コマになり、1つ前のコマへ切り下がって原点がずれないように）。
    """
    if _is_subtitles(obj):
        return 0
    x = Fraction(repr(float(obj.start_time))) * fr
    n = round(x)
    if abs(x - n) <= _GRID_TOL * fr:
        return int(n)
    return _math.floor(x)


def _classify(obj, a, f0, fr):
    """区間に入る Object の扱い（_Member の kind）"""
    if not _static_ops(obj):
        return "shift"
    if obj.media_type == "image":
        return "still"
    seq = getattr(obj, "_hold_seq", None)
    if (obj.media_type == "video" and seq and _is_hold_artifact_path(obj.source)
            and Fraction(seq["fps"]) == fr):
        if "paths" in seq:
            return "stills"
        if a - f0 >= int(seq["frames"]):
            return "hold"
    return "shift"


def _layout(project):
    """区切り・映る Object・切り詰め・原点を決める（コマンドは組まない。点検も読む）"""
    lay = _Layout()
    fps = project.fps
    fr = _fps_fraction(fps)
    duration = project.duration or project._calc_total_duration()
    lay.total = total = _output_frame_count(duration, fps) if duration else 0
    if total <= 0:
        return lay
    objs = [o for o in project._render_order() if o.has_video]
    lay.whole = _whole_reason(project, objs)
    heads = _scene_heads(project, fps)
    lay.has_scenes = bool(heads)
    bounds = {0, total}
    for sid, t, b in heads:
        if t is not None and abs(t - float(Fraction(b) / fr)) > _GRID_TOL:
            lay.off_grid.append((sid, t, b))
        if 0 < b < total:
            bounds.add(b)
    if lay.whole is not None:
        spans = [(0, total)]
    else:
        spans = _merge_short(sorted(bounds))
    frames = {id(o): _visible_frames(o, fps, total) for o in objs}
    for k0, k1 in spans:
        seg = _Segment(k0, k1)
        seg.split = lay.whole is None
        ko = k0
        for o in objs:
            f0, f1 = frames[id(o)]
            if f1 < k0 or f0 > k1 - 1 or f1 < f0:
                continue
            a, b = max(f0, k0), min(f1, k1 - 1)
            kind = "shift" if lay.whole is not None else _classify(o, a, f0, fr)
            seg.members.append(_Member(o, kind, a, b, f0))
            if kind == "shift" and lay.whole is None:
                ko = min(ko, _origin_frame(o, fr))
                if f0 < k0:
                    seg.straddlers.append(o)
        seg.ko = 0 if lay.whole is not None else max(0, ko)
        lay.segments.append(seg)
    return lay


# --- 切り詰めた Object（区間の中だけの写し）----------------------------------------

def _grid_sec(frames, fr):
    return _round7(Fraction(frames) / fr)


def _cut_span(m, ko, fr):
    """切り詰めた写しの (開始秒, 尺)。開始は区間に映る最初のコマちょうど、尺は最後のコマの
    半コマ先まで（enable の閉区間が最後のコマを必ず含み、次のコマを含まない）"""
    start = _grid_sec(m.a - ko, fr)
    dur = _round7((Fraction(m.b - m.a) + Fraction(1, 2)) / fr)
    return start, dur


def _stills_cut(m):
    """"stills" の区間の列: (パス, 開始コマ, コマ数)。保持中のコマは最後の項目で埋める"""
    seq = m.obj._hold_seq
    paths, starts = seq["paths"], seq["starts"]
    j0 = m.a - m.f0
    count = m.b - m.a + 1
    sub_paths, sub_starts = [], []
    for i, p in enumerate(paths):
        lo = starts[i]
        hi = starts[i + 1] if i + 1 < len(paths) else None   # 最後の項目は保持の分も
        lo, hi = max(lo, j0), (j0 + count if hi is None else min(hi, j0 + count))
        if lo < hi:
            sub_paths.append(p)
            sub_starts.append(lo - j0)
    return sub_paths, sub_starts, count


def _last_frame_artifact(obj, fr):
    """"hold" の最後のコマだけの .mov の (パス, コマンド, 生成する関数)。frames/ の下（保持の対象）"""
    seq = obj._hold_seq
    n = int(seq["frames"])
    fps_text = _fps_text(fr)
    key = _sig_key(["vseg_last", _src_signature(obj.source), f"n={n}", f"fps={fps_text}",
                    f"sv={_SEGMENT_VER}", f"ev={_ENGINE_VER}"])
    path = os.path.join(_ARTIFACT_DIR, _FRAMES_KIND, f"{key}.mov")
    # 入力は全経路と同じ _decoder_input_args（blender() の .webm は libvpx-vp9 で読む。§4.5。
    # .mov・.mp4 は "-i パス" だけで、前と同じコマンド）
    cmd = ["ffmpeg", "-y", *_decoder_input_args(obj.source, "video", fps_text),
           "-vf", f"trim=start_frame={n - 1},setpts=PTS-STARTPTS,format=argb",
           "-frames:v", "1"]
    cmd.extend(_ENCODE_ARGS)
    cmd.append(path)

    def generate():
        tmp = _unique_tmp_path(path)
        try:
            _run_ffmpeg([tmp if a == path else a for a in cmd], timeout=600,
                        context=f"段階的な書き出し: 最後のコマの切り出し: {path}")
            _commit_verified(tmp, path, 1, "段階的な書き出し（最後のコマ）")
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    return path, cmd, generate


def _cut_copy(m, seg, fr, arts):
    """切り詰めた写し（元の Object は変えない）。切り出した列・最後のコマの生成物は arts へ"""
    c = _copy.copy(m.obj)
    c.start_time, c.duration = _cut_span(m, seg.ko, fr)
    if m.kind == "stills":
        seq = m.obj._hold_seq
        paths, starts, count = _stills_cut(m)
        path, cmd, generate = _stills_artifact(paths, starts, count, fr, seq.get("size"))
        arts[path] = (cmd, generate, count)
        c.source = path
        c._generated_length = c._resolved_length = float(Fraction(count) / fr)
        c._hold_seq = {"fps": fr, "frames": count, "paths": paths, "starts": starts,
                       "size": seq.get("size")}
    elif m.kind == "hold":
        path, cmd, generate = _last_frame_artifact(m.obj, fr)
        arts[path] = (cmd, generate, 1)
        c.source = path
        c._generated_length = c._resolved_length = float(Fraction(1) / fr)
        c._hold_seq = {"fps": fr, "frames": 1}
    return c


# --- 区間のコマンドと鍵 ---------------------------------------------------------------

def _segment_cmd(project, seg, out_path, *, lossless=False):
    """区間 1 つのコマンド（原点からの時刻で組む）と、使う生成物 {パス: (コマンド, 生成する関数, コマ数)}。

    並列レンダのチャンクと同じ形（背景の PTS を区間の頭へ送り、合成のループを区間の窓で呼び、
    最後に戻す）。時間に依る Object の開始は呼ぶ間だけ原点ぶんずらし、finally で戻す。
    """
    fps = project.fps
    fr = _fps_fraction(fps)
    nf = seg.frames
    off = seg.k0 - seg.ko
    t0 = off / fps
    dur = nf / fps
    arts = {}
    saved = []
    use = []
    roles = getattr(project, "_cam_roles", None) or {}
    saved_heads = []
    try:
        if roles:
            # 切り詰めた写しを元と同じ合成の役で場面の画に入れる（呼ぶ間だけの写しの表）
            project._cam_roles = dict(roles)
        if seg.split:
            # カメラの時刻は場面の頭のコマからの数。場面の頭も原点ぶんずらす（F は変わらない）
            for sc in getattr(project, "_scenes", None) or []:
                if getattr(sc, "_cam", None) is not None and sc._head_frame is not None:
                    saved_heads.append((sc, sc._head_frame))
                    sc._head_frame = sc._head_frame - seg.ko
        for m in seg.members:
            if m.kind == "shift":
                if seg.split:
                    # 開始を原点ぶんずらし 0.1µs へ丸める（全体の1区間はそのまま）
                    saved.append((m.obj, m.obj.start_time))
                    m.obj.start_time = _round7(
                        float(m.obj.start_time) - float(Fraction(seg.ko) / fr))
                use.append(m.obj)
            else:
                c = _cut_copy(m, seg, fr, arts)
                if id(m.obj) in roles:
                    project._cam_roles[id(c)] = roles[id(m.obj)]
                use.append(c)
        inputs = ["-f", "lavfi", "-i",
                  f"color=c={project.background_color}"
                  f":s={project.width}x{project.height}:d={dur}:r={fps}"]
        input_map = {}
        for i, o in enumerate(use):
            input_map[id(o)] = i + 1
            inputs.extend(_build_input_args(o, fps))
        filter_parts = []
        base = "[0:v]"
        if off > 0:
            filter_parts.append(f"[0:v]setpts=PTS+{t0!r}/TB[chbase]")
            base = "[chbase]"
        margin = 2.0 / fps
        clip = (max(0.0, t0 - margin), (seg.k1 - seg.ko) / fps + margin)
        parts, base = _build_overlay_chain(project, use, input_map, base, clip=clip, k0=off,
                                           cam_window=seg.split)
        filter_parts.extend(parts)
        vmap = base
        if off > 0:
            filter_parts.append(f"{vmap}setpts=PTS-{t0!r}/TB[chout]")
            vmap = "[chout]"
        if getattr(project, "_draft", False):
            filter_parts.append(f"{vmap}{_DRAFT_SCALE_FILTER}[chdraft]")
            vmap = "[chdraft]"
    finally:
        for o, st in saved:
            o.start_time = st
        for sc, head in saved_heads:
            sc._head_frame = head
        if roles:
            project._cam_roles = roles
    cmd = ["ffmpeg", "-y"]
    cmd.extend(inputs)
    if filter_parts:
        cmd.extend(["-filter_complex", ";".join(filter_parts)])
        cmd.extend(["-map", _unwrap_raw_stream_ref(vmap, "v")])
    else:
        cmd.extend(["-map", "0:v"])
    if lossless:
        cmd.extend(_LOSSLESS_ARGS)
    else:
        cmd.extend(project._encode_args(
            {"kind": "h264", "alpha": False, "has_audio": False, "output_path": out_path},
            False))
    cmd.extend(["-t", str(dur), "-frames:v", str(nf), out_path])
    return cmd, arts


def _segment_key(cmd, nf):
    """区間の鍵（16桁）。-i の直後は _src_signature（lavfi の式はそのまま）、出力パス（最後の引数）と
    -threads は除き、コマ数と _SEGMENT_VER を足す"""
    args = [str(a) for a in cmd[:-1]]
    sigs = ["vseg", f"sv={_SEGMENT_VER}", f"ev={_ENGINE_VER}", f"nf={nf}"]
    skip = False
    for i, a in enumerate(args):
        if skip:
            skip = False
            continue
        if a == "-threads":
            skip = True
            continue
        if i >= 1 and args[i - 1] == "-i" and not (i >= 2 and args[i - 2] == "lavfi"):
            sigs.append(f"in:{_src_signature(a)}")
        else:
            sigs.append(a)
    return _sig_key(sigs)


def _plan(project):
    """全区間の計画（_layout に鍵・パス・コマンド・切り出した生成物を足す）。計画だけで、何も書かない。

    チェックポイントの最終状態を当てた後（dry_run の後・実レンダの計画の後）に呼ぶ。

    鍵とコマンドは、実レンダでも **dry_run と同じ規則**（project._dry_run を立てた間）で組む。
    __cache__ の生成物（チェックポイント・stills / frames の .mov など）の寸法は dry_run では
    いつも不明扱い（filters/video._get_media_dimensions）で、実レンダでは在れば probe される。
    寸法で文字列が変わるフィルタ（live の scale の pad＝§4.1 のバリア・rotate の expand など）を
    持つ Project で、cold（生成物がまだ無い）と warm で鍵が食い違わないように、鍵＝dry_run の鍵＝
    時刻表の id にそろえる。書き出しに使うコマンドは _render_segment が生成物を作った後に
    実レンダの規則（probe して pad を入れる）で組み直す。寸法は入力から決まるので、鍵が同じなら
    中身も同じ。
    """
    def run():
        lay = _layout(project)
        prev = project._dry_run
        project._dry_run = True
        try:
            for seg in lay.segments:
                probe_cmd, arts = _segment_cmd(project, seg, "<vseg>.mp4")
                seg.key = _segment_key(probe_cmd, seg.frames)
                seg.path = os.path.join(_VSEG_DIR, f"{seg.key}.mp4")
                seg.cmd, seg.arts = _segment_cmd(project, seg, seg.path)
        finally:
            project._dry_run = prev
        return lay
    return _with_project(project, run)


def _segment_ok(path, nf):
    """キャッシュの区間を使えるか（0 バイト・読めない・コマ数の違う残骸は使わない）"""
    try:
        if os.path.getsize(path) <= 0:
            return False
    except OSError:
        return False
    return _count_video_frames(path) == nf


def _work_dir(lay, audio_path):
    sigs = ["increment", f"sv={_SEGMENT_VER}", f"ev={_ENGINE_VER}"]
    sigs.extend(s.key for s in lay.segments)
    if audio_path is not None:
        sigs.append(os.path.basename(audio_path))
    return os.path.join(_INCREMENT_WORK_DIR, f"increment_{_sig_key(sigs)}")


def _mux_plan(project, output_path, lay):
    """(作業ディレクトリ, concat リスト, 音声レグ or None, チャプター or None, mux コマンド)"""
    audio_path = _audio_leg_path(project) if _segments_has_audio(project) else None
    work_dir = _work_dir(lay, audio_path)
    list_path = os.path.join(work_dir, "concat.txt")
    meta_path = _chapters_metadata_path(project) if project._markers else None
    final_path = project._resolve_output_format(output_path)["output_path"]
    mux = _build_concat_mux_cmd(list_path, audio_path, meta_path, final_path, project.fps)
    return work_dir, list_path, audio_path, meta_path, mux


# --- 入口 ------------------------------------------------------------------------------

def _check_increment_request(project, output_path, *, start, end, video_segments, parallel,
                             alpha):
    """render(incremental=True) の引数を、レイヤーを実行する前に検査する（違えば ValueError）"""
    if start is not None or end is not None:
        raise ValueError(
            "render(incremental=True): start / end の部分レンダとは併用できません"
            "（区間は全編を場面で切ります）")
    if video_segments is not None:
        raise ValueError(
            "render(incremental=True): video_segments とは併用できません"
            "（段階的な書き出しは区間を自分で書き出して結合します）")
    if parallel is not None and parallel != 1:
        raise ValueError(
            "render(incremental=True): parallel とは併用できません"
            "（区間は1つずつ書き出します）")
    if alpha:
        raise ValueError("render(incremental=True): alpha とは併用できません（出力は h264 の .mp4 だけ）")
    fmt = project._resolve_output_format(output_path)
    if fmt["kind"] != "h264" or os.path.splitext(output_path)[1].lower() != ".mp4":
        raise ValueError(
            f"render(incremental=True): 出力は h264 の .mp4 だけです: {output_path}")


def _collect_increment_cmds(project, output_path):
    """dry_run 用: {"main": 結合と mux, "cache": {…中間生成物, 切り出した列, 区間, 音声レグ, 測定}}

    区間・切り出した列・音声レグ・測定 JSON の有無は見ない（キャッシュが空なら何を実行するか）。
    """
    cache = project._collect_all_extra_cmds(output_path)
    lay = _plan(project)
    for seg in lay.segments:
        for path, (cmd, _gen, _n) in seg.arts.items():
            cache.setdefault(path, cmd)
        cache[seg.path] = seg.cmd
    _work, _list, audio_path, _meta, mux = _mux_plan(project, output_path, lay)
    if audio_path is not None:
        cache[audio_path] = _build_audio_leg_cmd(project, audio_path)
    return {"main": mux, "cache": cache}


def _render_segment(project, seg, out_path, *, lossless=False, timeout=None):
    """区間を1つ out_path へ書き出す（切り出した列などが無ければ先に作る）。

    一時パスへ書いてコマ数を確かめてから os.replace。lossless=True は可逆（x264 -qp 0）で、
    テストが1本レンダ（同じ -qp 0）と画素まで比べる（キャッシュには置かない）。
    """
    def run():
        cmd, arts = _segment_cmd(project, seg, out_path, lossless=lossless)
        return cmd, arts
    cmd, arts = _with_project(project, run)
    for path, (_cmd, generate, n) in arts.items():
        # 命中は区間と同じ「0 バイトでなく、コマ数が合う」とき（違えば作り直す）
        if _segment_ok(path, n):
            _touch_hit(path)
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        generate()
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    tmp = _unique_tmp_path(out_path)
    run_cmd = list(cmd)
    run_cmd[-1] = tmp
    if project._verbose():
        print(f"  ffmpeg {' '.join(str(a) for a in run_cmd[1:])}")
    try:
        _run_ffmpeg(run_cmd, timeout=timeout,
                    context=(f"段階的な書き出しの区間 コマ[{seg.k0}, {seg.k1}) "
                             f"原点 {seg.ko}: {out_path}"))
        _commit_verified(tmp, out_path, seg.frames,
                         f"段階的な書き出しの区間 コマ[{seg.k0}, {seg.k1})")
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _render_incremental(project, output_path, timeout):
    """実レンダ: 計画 → 欠けた区間だけ書き出す → 音声レグ → 結合と mux（一時パス → os.replace）。

    戻り値: (区間の数, 書き出した区間の数)。
    """
    project._ensure_formula_objects()
    project._ensure_web_objects()
    for path in project._pending_compute_cmds:
        project._note_planned_artifact(path)
    # チェックポイントは計画して最終状態だけ当てる（鍵は焼いた後の姿で取る）。実行は欠けた区間の分だけ
    plans = project._plan_checkpoints()
    lay = _plan(project)
    missing = []
    for seg in lay.segments:
        project._note_planned_artifact(seg.path)
        if _segment_ok(seg.path, seg.frames):
            # 命中した区間と、その区間が使う切り出した列・最後のコマの .mov は mtime を今にする
            # （cache --gc は mtime の古い順に消す）。命中した区間に映る Object のチェックポイントは
            # 実行も touch もしない（区間の中に焼き込まれているので要らない。gc で消えても、
            # その区間か音声レグを書き出し直すときに作り直す）
            _touch_hit(seg.path, *seg.arts)
        else:
            missing.append(seg)
    need = {id(m.obj) for seg in missing for m in seg.members}
    # cache='make' のレイヤーはレイヤー全体を最後に webm へ焼く（_generate_pending_caches）ので、
    # そのレイヤーの Object のチェックポイントは区間の命中に依らず要る
    for spec, (i0, i1, _) in zip(project._layer_specs, project._layers):
        if spec.get("cache") == "make":
            need.update(id(o) for o in project.objects[i0:i1])
    work_dir, list_path, audio_path, meta_path, mux = _mux_plan(project, output_path, lay)
    if audio_path is not None and not _audio_leg_ok(audio_path):
        # 音声レグ（と正規化の測定パス）は、映像入力の添字を保つために音声つきの Object の
        # source（焼いたチェックポイント）も -i に入れる。区間が全部命中していても、音声レグを
        # 作り直すときはそのチェックポイントが要る（gc で消えていれば作り直す）
        need.update(id(o) for o, _p in plans if o.has_audio)
    project._ensure_checkpoints(only=[(o, p) for o, p in plans if id(o) in need])
    fps = project.fps
    print(f"段階的な書き出し: {len(lay.segments)}区間（書き出し {len(missing)} / "
          f"キャッシュ {len(lay.segments) - len(missing)}）"
          + (f"。全体を1区間: {lay.whole}" if lay.whole and lay.has_scenes else ""))
    for seg in lay.segments:
        mark = "書き出し" if seg in missing else "キャッシュ"
        print(f"  コマ[{seg.k0}, {seg.k1}) t=[{seg.k0 / fps:.3f}s, {seg.k1 / fps:.3f}s) "
              f"原点 {seg.ko}: {mark}")
    for seg in missing:
        jt0 = _time.perf_counter()
        _render_segment(project, seg, seg.path, timeout=timeout)
        print(f"    コマ[{seg.k0}, {seg.k1}): {_time.perf_counter() - jt0:.2f}s")
    if audio_path is not None:
        _ensure_audio_leg(project, output_path, audio_path, timeout)
    final_path = mux[-1]
    os.makedirs(work_dir, exist_ok=True)
    try:
        _write_concat_list(list_path, [os.path.abspath(s.path) for s in lay.segments],
                           [s.frames for s in lay.segments], fps)
        if meta_path is not None:
            _write_chapters_metadata(project, meta_path)
        tmp = _unique_tmp_path(final_path)
        run_cmd = list(mux)
        run_cmd[-1] = tmp
        try:
            _run_ffmpeg(run_cmd, timeout=timeout,
                        context=f"段階的な書き出しの結合(concat)と音声mux: {final_path}")
            os.replace(tmp, final_path)
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    finally:
        _shutil.rmtree(work_dir, ignore_errors=True)
    return len(lay.segments), len(missing)


def _timetable_segments(project):
    """時刻表の segments（[{f0, f1, id}]。id は区間の鍵）。区間が無ければ空"""
    lay = _plan(project)
    return [{"f0": s.k0, "f1": s.k1 - 1, "id": s.key} for s in lay.segments]
