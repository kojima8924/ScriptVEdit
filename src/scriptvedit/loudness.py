# -*- coding: utf-8 -*-
"""normalize_audio(mode="linear") の2パス線形正規化（測定パスと増幅量の決定）。

dynamic（既定）は測定値を渡さない1パスの loudnorm で、3秒窓の短期ラウドネスを
目標へ寄せ続ける。声の無い区間では BGM が持ち上がり、声が入ると沈む
（ポンピング）。linear は次の2段で、区間どうしの音量差を変えない:

1. 測定パス: 本レンダと同じ音声グラフ（audiograph.py。_build_ffmpeg_cmd から呼ぶ）を
   音声だけ・全編・null 出力で1回流し、ミックス結果の統合ラウドネスと
   true peak を loudnorm の print_format=json で測る。
2. 本レンダ: 一定の増幅 volume=(target - 測定値)dB → aresample → alimiter。
   動的な loudnorm は通さない。

測定結果は ``__cache__/artifacts/loudness/<鍵>.json`` に保存する。鍵は測定
コマンドそのもの（入力は _src_signature＝素材は内容指紋・キャッシュ生成物は
パス署名）から作るので、音声グラフと音声素材が同じなら再測定しない
（映像だけを直した再レンダで毎回全編を流さない）。目標値・true_peak・
limiter・sample_rate は測定コマンドに現れない＝鍵に入らないので、
それらを変えても測り直さない。

dry_run との関係（CLAUDE.md §3「dry_run はキャッシュ状態に依存しない」）:
  - 測定パスのコマンドは dry_run の ``cache`` 側に「実行予定」として常に出す
    （JSON の有無は見ない。_collect_loudness_cmds）。
  - 増幅量は測定して初めて決まるので、dry_run の ``main`` では
    _LINEAR_GAIN_PLACEHOLDER（``volume=<MEASURED_GAIN>dB``）と表記する。
    warm（測定済み）でも同じ表記にする（キャッシュ状態で main を変えない）。

音の実測（p.audit(source=)。docs/plan/area_audio.md の M3）もここに置く:
  - `_measure_source` … 書き出した動画の音声の統合・true peak・LRA（毎回測る。鍵は無い）。
  - `_build_stem_measure_cmd` / `_ensure_stems` / `_read_stems` … 本レンダと同じ音声グラフを、
    最後の amix の代わりに BGM 役と前景の2組に分けて流し、組ごとのコマごとの M（0.1 秒）を
    ``__cache__/artifacts/loudness/stems_<鍵>.json`` に控える。render の外（p.audit(source=) を
    呼んだときだけ）で走り、dry_run の収集経路には載せない。linear の測定パスと JSON は変えない。

parallel.py / preview.py と同じく「project を第1引数に取る自由関数」として
project.py から切り出している（Project は import しない＝循環 import を増やさない）。
"""

import json
import math as _math
import os
import re
import shutil
import subprocess

from scriptvedit.cache import _sig_key, _src_signature, _touch_hit
from scriptvedit.ffmpeg import _atomic_write_text, _run_ffmpeg
from scriptvedit.objects import Object
from scriptvedit.filters.audio import _is_bed
from scriptvedit.state import _ARTIFACT_DIR, _CACHE_DIR, _ENGINE_VER, _GEN_COUNTER, _GEN_COUNTER_LOCK
from scriptvedit.warn import _warn


# 測定フィルタ。目標値などの引数は input_* の測定結果に影響しないので付けない
# （付けると target を変えただけで測定の鍵が変わり、全編を測り直すことになる）。
# ebur128 ではなく loudnorm を使うのは、測定値が小数2桁の JSON で得られるため
# （ebur128 の Summary は小数1桁のテキスト）。どちらも libavfilter の同じ
# EBU R128 実装（ff_ebur128）で測る。
_LOUDNESS_MEASURE_FILTER = "loudnorm=print_format=json"

# 測定パスの出力先（null muxer。何も書かない）
_LOUDNESS_MEASURE_OUTPUT = "-"

# dry_run の main で増幅量の代わりに置く表記。増幅量は測定パスを実行して
# 初めて決まる（dry_run は測定しない）。実行されるコマンドでは
# _format_gain_db が返す "3.21dB" の形になる。
_LINEAR_GAIN_PLACEHOLDER = "<MEASURED_GAIN>dB"

# loudnorm の print_format=json 出力（最後の1個を使う）
_LOUDNORM_JSON_RE = re.compile(r'\{\s*"input_i".*?\}', re.DOTALL)

# 測定 JSON に必ずある数値（None は -inf＝無音で測れない、の意味）
_MEASUREMENT_KEYS = ("integrated_lufs", "true_peak_dbtp")


def _processing_peak(true_peak):
    """loudnorm / alimiter / 線形の増幅上限に使う内部のピーク上限 (dB)。

    AAC/Opus の量子化で true peak がわずかに再上昇するため、利用者の
    true_peak は最終出力の目標とし、内部処理は 0.5dB 低くする。
    loudnorm の TP の許容下限は -9。dynamic / linear で同じ値を使う。
    """
    return max(-9.0, float(true_peak) - 0.5)


def _format_gain_db(gain):
    """増幅量を volume フィルタの値（例: "3.21dB"）へ整形する。

    av_strtod が "dB" 接尾辞を 10^(x/20) の倍率として解釈する。
    """
    return f"{gain:.2f}dB"


def _linear_mode(project):
    """normalize_audio(mode="linear") が設定されているか"""
    opts = project._loudnorm_options
    return (project._loudnorm_target is not None and bool(opts)
            and opts.get("mode") == "linear")


def _needs_measurement(project, output_path):
    """この出力で測定パスが要るか。

    _build_ffmpeg_cmd が正規化チェーンを組む条件と同じ:
    音声を持てる出力形式（h264 / webm）で、音声を持つ Object がある。
    gif / webp / png連番 / サムネイル / 絵コンテは音声枝自体を組まない。
    """
    if not _linear_mode(project):
        return False
    if not project._resolve_output_format(output_path)["has_audio"]:
        return False
    return any(isinstance(o, Object) and o.has_audio for o in project.objects)


def _build_loudness_measure_cmd(project):
    """測定パス（音声だけ・全編・null 出力）の ffmpeg コマンドを組む。

    音声グラフは本レンダと同じ _build_ffmpeg_cmd を測定モードで呼んで得る
    （並列レンダの音声レグ parallel._build_audio_leg_cmd と同じ再利用の仕方）。
    別に組み直すと、duck_under・loop・形式統一などの変更が測定側にだけ
    反映されない乖離が起きる。映像の無い Object は入力にも含めない
    （測定の鍵が映像側の変更で動かないように）。
    """
    saved_objects = project.objects
    project._loudness_measure_render = True
    try:
        project.objects = [o for o in saved_objects
                           if isinstance(o, Object) and o.has_audio]
        return project._build_ffmpeg_cmd(_LOUDNESS_MEASURE_OUTPUT)
    finally:
        project.objects = saved_objects
        project._loudness_measure_render = False


def _loudness_measure_path(cmd):
    """測定結果 JSON のキャッシュパス（測定コマンド由来の鍵）。

    入力パスは _src_signature に置き換えて鍵へ入れる（生パスを鍵に混ぜない。
    CLAUDE.md §5）。lavfi の入力（-f lavfi -i color=...）はパスではないので
    そのまま入れる。
    """
    sigs = ["loudness_measure", f"ev={_ENGINE_VER}"]
    for i, arg in enumerate(cmd):
        arg = str(arg)
        if (i >= 1 and cmd[i - 1] == "-i"
                and not (i >= 2 and cmd[i - 2] == "lavfi")):
            sigs.append(f"in:{_src_signature(arg)}")
        else:
            sigs.append(arg)
    return os.path.join(_ARTIFACT_DIR, "loudness", f"{_sig_key(sigs)}.json")


def _collect_loudness_cmds(project, output_path):
    """dry_run 用: {測定結果JSONのパス: 測定コマンド}（測定不要なら空）。

    JSON の有無は見ない（dry_run は「キャッシュが空の状態で何を実行するか」を
    返す契約。CLAUDE.md §3 の4経路と同じ扱い）。
    """
    if not _needs_measurement(project, output_path):
        return {}
    cmd = _build_loudness_measure_cmd(project)
    return {_loudness_measure_path(cmd): cmd}


def _finite_or_none(value):
    """数値へ変換し、±inf / NaN は None にする（loudnorm は無音で "-inf" を出す）"""
    v = float(value)
    return v if _math.isfinite(v) else None


def _parse_loudnorm_json(lines):
    """ffmpeg の stderr（行のリスト）から loudnorm の測定 JSON を取り出す。"""
    text = "\n".join(lines or [])
    matches = _LOUDNORM_JSON_RE.findall(text)
    if not matches:
        raise RuntimeError(
            "normalize_audio(mode='linear'): ラウドネス測定の結果（loudnorm の "
            "JSON）が ffmpeg の出力に見つかりません")
    raw = json.loads(matches[-1])
    try:
        return {
            "integrated_lufs": _finite_or_none(raw["input_i"]),
            "true_peak_dbtp": _finite_or_none(raw["input_tp"]),
            "lra_lu": _finite_or_none(raw["input_lra"]),
            "threshold_lufs": _finite_or_none(raw["input_thresh"]),
        }
    except (KeyError, TypeError, ValueError) as e:
        raise RuntimeError(
            "normalize_audio(mode='linear'): ラウドネス測定の結果を読めません: "
            f"{raw!r}") from e


def _read_measurement(path):
    """保存済みの測定結果を読む。無い・壊れている・形式違いなら None（再測定）。"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    for key in _MEASUREMENT_KEYS:
        if key not in data:
            return None
        v = data[key]
        if v is None:
            continue
        if (isinstance(v, bool) or not isinstance(v, (int, float))
                or not _math.isfinite(v)):
            return None
    return data


def _decide_linear_gain(target, true_peak, limiter, measured):
    """測定値から一定の増幅量 (dB) を決める。戻り値: (増幅量, 上限で抑えたか)

    - 基本は target - 統合ラウドネス。区間どうしの音量差はそのまま保たれる。
    - 無音（統合ラウドネスを測れない）なら増幅しない。
    - limiter=False のときはピークを抑える手段が無いので、測定 true peak +
      増幅量が内部上限（_processing_peak）を超えない所で増幅を止める
      （統合ラウドネスは目標より低くなる）。limiter=True なら上限を超える
      ピークだけをリミッターが抑える。
    """
    integrated = measured.get("integrated_lufs")
    if integrated is None:
        return 0.0, False
    gain = float(target) - float(integrated)
    capped = False
    peak = measured.get("true_peak_dbtp")
    if not limiter and peak is not None:
        headroom = _processing_peak(true_peak) - float(peak)
        if gain > headroom:
            gain = headroom
            capped = True
    gain = round(gain, 2)
    return (0.0 if gain == 0 else gain), capped


def _ensure_linear_gain(project, output_path, timeout):
    """実レンダ用: 測定（キャッシュ済みなら読むだけ）→ 増幅量を project へ設定する。

    本レンダ・並列レンダの音声レグは project._linear_gain_db を
    volume=<増幅>dB として使う。測定は部分レンダ（start/end）でも全編を対象にする
    （同じ動画のどの区間を書き出しても同じ増幅量になるように）。
    """
    project._linear_gain_db = None
    if not _needs_measurement(project, output_path):
        return None
    opts = project._loudnorm_options
    target = project._loudnorm_target
    cmd = _build_loudness_measure_cmd(project)
    path = _loudness_measure_path(cmd)
    project._note_planned_artifact(path)
    measured = _read_measurement(path)
    cached = measured is not None
    if not cached:
        print("ラウドネス測定（normalize_audio mode='linear'）: "
              "音声だけを全編1回流して統合ラウドネスを測ります")
        if project._verbose():  # SCRIPTVEDIT_VERBOSE=1（本レンダのコマンド表示と同じ扱い）
            print(f"  ffmpeg {' '.join(str(a) for a in cmd[1:])}")
        # -loglevel info の出力（入力ごとのストリーム情報）で端末を埋めないよう
        # 親へは流さない。失敗時は FFmpegError が stderr 末尾の原因行を載せる。
        tail = _run_ffmpeg(
            cmd, timeout=timeout, echo=False,
            context="normalize_audio(mode='linear') のラウドネス測定"
                    "（音声のみ・全編・null 出力）")
        measured = _parse_loudnorm_json(tail)
        _atomic_write_text(
            path, json.dumps(measured, ensure_ascii=False, indent=2) + "\n")
        with _GEN_COUNTER_LOCK:
            _GEN_COUNTER[0] += 1
    gain, capped = _decide_linear_gain(
        target, opts["true_peak"], opts["limiter"], measured)
    project._linear_gain_db = gain
    integrated = measured["integrated_lufs"]
    peak = measured["true_peak_dbtp"]
    src = "測定キャッシュ" if cached else "測定"
    if integrated is None:
        print(f"線形正規化: 音声が無音で統合ラウドネスを測れないため増幅しません（{src}）")
        return gain
    peak_txt = "-inf" if peak is None else f"{peak:.2f}"
    line = (f"線形正規化: 統合 {integrated:.2f} LUFS / true peak {peak_txt} dBTP"
            f" → 増幅 {gain:+.2f} dB（目標 {target} LUFS・{src}）")
    if opts["limiter"] and peak is not None:
        over = peak + gain - _processing_peak(opts["true_peak"])
        if over > 0:
            line += f"。上限を超えるピークはリミッターが最大 {over:.2f} dB 抑えます"
    print(line)
    if capped:
        _warn(project,
              f"normalize_audio(mode='linear', limiter=False): true peak を"
              f" {opts['true_peak']} dBTP 以下に保つため増幅を {gain:+.2f} dB に"
              f"抑えました。統合ラウドネスは目標 {target} LUFS より約"
              f" {float(target) - integrated - gain:.2f} LU 低くなります"
              f"（目標どおりにするには limiter=True）")
    return gain


# --- 音の実測（p.audit(source=)。docs/plan/area_audio.md の M3） ---

# 系列の JSON の版。測り方（グラフの分け方・ebur128 の設定・JSON の形）を変えたら上げる
_STEMS_VER = 1

# 系列の M のコマの長さ（ebur128 の metadata=1 は 100ms ごとに1コマ）
_STEM_DT = 0.1

# 鍵を作るときに ametadata の書き出し先の代わりに置く固定の印（生のパスを鍵に入れない）
_STEMS_DIR_TOKEN = "<STEMS_DIR>"

# 系列の測定の作業フォルダ（読んだ後に消す）
_STEMS_WORK_DIR = os.path.join(_CACHE_DIR, "work")

# ametadata の print の行（「frame:0 pts:0 pts_time:0」と「lavfi.r128.M=-120.691」）
_PTS_TIME_RE = re.compile(r"pts_time:\s*(-?[0-9.]+)")
_M_RE = re.compile(r"lavfi\.r128\.M=(\S+)")


def _stem_groups(project):
    """音声を持つ Object を BGM 役（filters.audio._is_bed）と前景に分けた (bed, fg)"""
    audio = [o for o in project.objects if isinstance(o, Object) and o.has_audio]
    bed = [o for o in audio if _is_bed(o)]
    fg = [o for o in audio if not _is_bed(o)]
    return bed, fg


def _build_stem_measure_cmd(project, work_dir=_STEMS_DIR_TOKEN):
    """系列の測定（音声だけ・全編・null 出力）の ffmpeg コマンドを組む。

    _build_loudness_measure_cmd と同じ組み方で、本レンダと同じ _build_ffmpeg_cmd を
    系列の測定のモード（project._stem_measure_dir）で呼ぶ。音声グラフは audiograph.py の
    1か所のまま、最後の amix と正規化の代わりに _stem_taps が組ごとに ebur128 を置く。
    work_dir は ametadata の書き出し先（既定は鍵を作るための固定の印）。
    """
    saved_objects = project.objects
    project._stem_measure_dir = work_dir
    try:
        project.objects = [o for o in saved_objects
                           if isinstance(o, Object) and o.has_audio]
        return project._build_ffmpeg_cmd(_LOUDNESS_MEASURE_OUTPUT)
    finally:
        project.objects = saved_objects
        project._stem_measure_dir = None


def _stems_key(cmd):
    """系列の JSON の鍵（固定の印で組んだ測定コマンド・入力は _src_signature・_STEMS_VER）"""
    sigs = ["loudness_stems", f"ev={_ENGINE_VER}", f"sv={_STEMS_VER}"]
    for i, arg in enumerate(cmd):
        arg = str(arg)
        if (i >= 1 and cmd[i - 1] == "-i"
                and not (i >= 2 and cmd[i - 2] == "lavfi")):
            sigs.append(f"in:{_src_signature(arg)}")
        else:
            sigs.append(arg)
    return _sig_key(sigs)


def _stems_path(key):
    return os.path.join(_ARTIFACT_DIR, "loudness", f"stems_{key}.json")


def _stem_inputs(cmd):
    """測定コマンドのファイルの入力（lavfi を除く）"""
    return [str(cmd[i + 1]) for i in range(len(cmd) - 1)
            if cmd[i] == "-i" and not (i >= 1 and cmd[i - 1] == "lavfi")]


def _read_stems(path):
    """保存済みの系列を読む。無い・壊れている・版違いなら None（測り直す）。"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("ver") != _STEMS_VER:
        return None
    if data.get("dt") != _STEM_DT:
        return None
    for key in ("bed", "fg"):
        vals = data.get(key)
        if not isinstance(vals, list):
            return None
        for v in vals:
            if v is None:
                continue
            if (isinstance(v, bool) or not isinstance(v, (int, float))
                    or not _math.isfinite(v)):
                return None
    return data


def _parse_stem_log(path):
    """ametadata の print の書き出しを、コマ番号（pts_time / 0.1 の四捨五入）→ M の列にする。

    書き出されなかったコマ（組の音が先に終わった後）と無限大は None（鳴っていない）。
    ファイルが無い（その組がグラフに入らなかった）ときは空の列（全部鳴っていない）。"""
    vals = {}
    k = None
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = _PTS_TIME_RE.search(line)
            if m:
                k = int(round(float(m.group(1)) / _STEM_DT))
                continue
            m = _M_RE.search(line)
            if m and k is not None and k >= 0:
                try:
                    v = float(m.group(1))
                except ValueError:
                    v = None
                vals[k] = round(v, 3) if v is not None and _math.isfinite(v) else None
    n = max(vals) + 1 if vals else 0
    return [vals.get(i) for i in range(n)]


def _ensure_stems(project, timeout=3600):
    """系列（BGM 役の合計と前景の合計のコマごとの M）を読むか測る。

    戻り値: {"ver", "dt", "bed", "fg"}。BGM 役か前景の音声が無ければ None（測らない）。
    命中したら cache._touch_hit で mtime を更新する（作り直しに全編の音声パスが要るので
    命中ガードを置く。壊れた JSON は測り直す）。入力（チェックポイントなど）が無ければ
    RuntimeError で「先に render する」と案内する。JSON は原子的に書き、作業用の
    ファイルは読んだ後に消す。
    """
    bed, fg = _stem_groups(project)
    if not bed or not fg:
        return None
    key_cmd = _build_stem_measure_cmd(project)
    key = _stems_key(key_cmd)
    path = _stems_path(key)
    data = _read_stems(path)
    if data is not None:
        _touch_hit(path)
        return data
    missing = [p for p in _stem_inputs(key_cmd) if not os.path.exists(p)]
    if missing:
        raise RuntimeError(
            "p.audit(source=): 系列の測定の入力が見つかりません（チェックポイントなどの"
            "生成物は render で作られます。先に p.render(...) してから測ってください）: "
            + ", ".join(missing[:3]) + (" ほか" if len(missing) > 3 else ""))
    work_dir = os.path.join(_STEMS_WORK_DIR, f"stems_{key}")
    os.makedirs(work_dir, exist_ok=True)
    try:
        cmd = _build_stem_measure_cmd(project, work_dir)
        print("音の実測: BGM 役と前景を本レンダと同じ音声グラフで別々に流し、"
              "コマごとのラウドネスを測ります")
        if project._verbose():
            print(f"  ffmpeg {' '.join(str(a) for a in cmd[1:])}")
        _run_ffmpeg(cmd, timeout=timeout, echo=False,
                    context="p.audit(source=) の系列の測定（音声のみ・全編・null 出力）")
        data = {"ver": _STEMS_VER, "dt": _STEM_DT,
                "bed": _parse_stem_log(os.path.join(work_dir, "bed.txt")),
                "fg": _parse_stem_log(os.path.join(work_dir, "fg.txt"))}
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
    _atomic_write_text(path, json.dumps(data, ensure_ascii=False) + "\n")
    with _GEN_COUNTER_LOCK:
        _GEN_COUNTER[0] += 1
    return data


def _probe_source_audio(path):
    """source の音声ストリームの有無と尺（秒。読めなければ None）"""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type:format=duration", "-of", "json", path],
            capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError(f"p.audit(source=): source を probe できません: {path}: {e}") from e
    if result.returncode != 0:
        err = (result.stderr or "").strip().splitlines()
        raise ValueError(
            f"p.audit(source=): source を読めません（ffprobe が失敗しました）: {path}"
            + (f": {err[-1]}" if err else ""))
    try:
        info = json.loads(result.stdout or "{}")
    except ValueError:
        info = {}
    has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams") or [])
    try:
        duration = float((info.get("format") or {}).get("duration"))
    except (TypeError, ValueError):
        duration = None
    return has_audio, duration


def _measure_source(path, timeout=3600):
    """書き出した動画（source）の音声の統合・true peak・LRA を測る（毎回。鍵は無い）。

    戻り値: _parse_loudnorm_json の dict に "duration"（source の尺）を足したもの。
    FileNotFoundError: source が無い。ValueError: 音声ストリームが無い・ffprobe で読めない。
    """
    path = os.fspath(path)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"p.audit(source=): source が見つかりません: {path}")
    has_audio, duration = _probe_source_audio(path)
    if not has_audio:
        raise ValueError(f"p.audit(source=): source に音声ストリームがありません: {path}")
    cmd = ["ffmpeg", "-y", "-loglevel", "info", "-nostats", "-i", path, "-vn",
           "-af", _LOUDNESS_MEASURE_FILTER, "-f", "null", _LOUDNESS_MEASURE_OUTPUT]
    tail = _run_ffmpeg(cmd, timeout=timeout, echo=False,
                       context="p.audit(source=) の source の音声の測定")
    measured = _parse_loudnorm_json(tail)
    measured["duration"] = duration
    return measured
