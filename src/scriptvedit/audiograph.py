# -*- coding: utf-8 -*-
"""1本レンダの音声グラフ（音声入力・Object ごとの加工チェーン・duck_under・ミックス・正規化）。

`Project._build_ffmpeg_cmd` の音声チェーンを、文字列を1バイトも変えずに移したもの
（refactor M4）。本レンダ・並列レンダと区間結合の音声レグ（`_audio_only_render`）・
normalize_audio(mode="linear") の測定パス（`_loudness_measure_render`）が同じ
`_build_ffmpeg_cmd` → ここを通るので、音声グラフはこの1か所で組む。

段の分け方（音の M3 の系列の測定は、最後のミックスを置き換えるだけで済むように）:

1. `_audio_inputs` … 音声を出す Object と、元素材から取る音声専用の入力
   （チェックポイントで source が `-an` の中間物へ差し替わった Object の分）。
2. `_duck_plans` … duck_under の計画（検出用枝をどの相手から何本取るか）。
3. `_object_chains` … Object ごとの加工チェーン（loop → 前処理 → 音声 Effect →
   adelay → mute → 形式の統一 `_MIX_AUDIO_FORMAT`）。ラベル `[aK]`。
4. `_duck_graph` … sidechaincompress で下げた枝 `[duckK]` へ置き換える。
5. `_mix_labels` … amix で1本へ（1本ならそのまま）。系列の測定（p.audit(source=)）では
   代わりに `_stem_taps` が BGM 役と前景の2組に分けて組ごとに測る（正規化は通さない）。
6. `_normalize_tail` … 測定パスの測定フィルタ、または normalize_audio の
   正規化 → aresample → alimiter。

parallel.py / loudness.py と同じく「project を第1引数に取る自由関数」で、
Project は import しない（project.py からだけ import される。SCC の外）。
"""
import math as _math

from scriptvedit.audio import _duck_targets, _measure_loop_decay, _probe_audio_length
from scriptvedit.cache import _fold_time_effects, _is_cache_artifact_path
from scriptvedit.expr import max
from scriptvedit.ffmpeg import _decoder_input_args
from scriptvedit.filters.audio import _MIX_AUDIO_FORMAT, _SIDECHAIN_FORMAT, _SIDECHAIN_MIX_FORMAT, _build_audio_effect_filters, _build_audio_pre_filters, _build_mute_filters, _is_bed, _loop_crossfade_graph, _sidechain_hold_filter
from scriptvedit.loudness import _LINEAR_GAIN_PLACEHOLDER, _LOUDNESS_MEASURE_FILTER, _format_gain_db, _processing_peak
from scriptvedit.state import _detect_media_type


def _audio_inputs(project, sorted_objects, input_map, n_inputs, fmt):
    """音声を出す Object と、音声専用の入力を決める。

    戻り値: (audio_objects, audio_input_map, 追加する入力の引数, 入力の総数)。
    audio_input_map は id(obj) → 音声入力の index（既定は映像と同じ入力）。

    チェックポイントで source が中間物（-an の映像専用）へ差し替わった
    Object は、音声を元素材（audio_source）から取るため専用の入力を足す。
    こうしないと中間物に音声を焼き込む必要があり、その場合
    「未生成(cold)＝音声なし／生成済み(warm)＝音声あり」とキャッシュの
    有無で出力コマンドが変わる（_build_checkpoint_video_cmd の -an 参照）。
    """
    audio_objects = ([o for o in sorted_objects if o.has_audio]
                     if fmt["has_audio"] else [])
    audio_input_map = dict(input_map)  # obj id → 音声入力index（既定は映像と同じ）
    extra_inputs = []
    for obj in audio_objects:
        if obj.audio_source == obj.source:
            continue
        audio_input_map[id(obj)] = n_inputs
        extra_inputs.extend(_decoder_input_args(
            obj.audio_source, _detect_media_type(obj.audio_source),
            project.fps))
        n_inputs += 1
    return audio_objects, audio_input_map, extra_inputs, n_inputs


def _build_audio_graph(project, audio_objects, audio_input_map, fmt, measure, *, stems=None):
    """音声チェーンの filter_complex の部品と、-map する出力ラベルを返す。

    戻り値: (filter_parts, audio_out)。audio_objects が空なら ([], None)。
    filter_parts は映像チェーンの部品の後ろへそのまま足す（順番も文字列の一部）。

    stems: 系列の測定（p.audit(source=)。loudness._build_stem_measure_cmd）のときだけ、
    ametadata の書き出し先のフォルダ。最後の amix と正規化の代わりに _stem_taps を置き、
    audio_out は組ごとの出力ラベルのリストになる。
    """
    filter_parts = []
    if not audio_objects:
        return filter_parts, None
    duck_plans, side_taps = _duck_plans(audio_objects)
    audio_labels = _object_chains(
        project, audio_objects, audio_input_map, side_taps, filter_parts)
    _duck_graph(duck_plans, audio_labels, filter_parts)
    if stems is not None:
        return filter_parts, _stem_taps(audio_objects, audio_labels, stems, filter_parts)
    audio_out = _mix_labels(audio_labels, filter_parts)
    audio_out = _normalize_tail(project, fmt, measure, audio_out, filter_parts)
    return filter_parts, audio_out


def _duck_plans(audio_objects):
    """duck_under の計画を立てる。

    戻り値: (duck_plans, side_taps)。duck_plans は (ai, duck, 検出用枝ラベルのリスト)、
    side_taps は相手の ai → そのチェーンから取り出す検出用枝ラベルのリスト。

    検出用枝は相手の加工チェーンの形式統一（_MIX_AUDIO_FORMAT）より**前**から
    asplit で取り出すので、チェーンを組む前に「どの相手から何本取るか」が決まって
    いる必要がある。揃えた後から取ると、モノラルのナレーションが各チャンネル -3dB の
    ステレオとして検出され、ダッキングが浅くなる（_SIDECHAIN_FORMAT 参照）。
    """
    # id(obj) → audio_labels内index（duck_underのother参照用）
    idx_by_id = {id(obj): ai for ai, obj in enumerate(audio_objects)}
    duck_plans = []  # (ai, duck, 検出用枝ラベルのリスト)
    side_taps = {}   # 相手の ai → そのチェーンから取り出す検出用枝ラベル
    for ai, obj in enumerate(audio_objects):
        duck = next(
            (e for e in obj.audio_effects if e.name == "duck_under"), None)
        if duck is None:
            continue
        others = _duck_targets(duck)
        for other in others:
            if other is obj:
                raise ValueError("duck_under: other に自分自身は指定できません")
            if id(other) not in idx_by_id:
                raise ValueError(
                    "duck_under: other が同じProjectの再生対象音声に含まれていません。"
                    "other 側の音声が adelete 等で除外されていないか確認してください。")
        if len(others) == 1:
            taps = [f"[dside_src{ai}]"]
        else:
            taps = [f"[dside_src{ai}_{k}]" for k in range(len(others))]
        for other, tap in zip(others, taps):
            side_taps.setdefault(idx_by_id[id(other)], []).append(tap)
        duck_plans.append((ai, duck, taps))
    return duck_plans, side_taps


def _object_chains(project, audio_objects, audio_input_map, side_taps, filter_parts):
    """Object ごとの加工チェーンを filter_parts へ足し、ラベル [aK] の列を返す。"""
    audio_labels = []
    for ai, obj in enumerate(audio_objects):
        input_idx = audio_input_map[id(obj)]
        dur = project._resolve_obj_duration(obj)
        start = obj.start_time

        a_filters = []
        src_label = f"[{input_idx}:a]"
        # loop（aloop）: atrim/adelayより前に置き、以降のトリムで尺を確定
        loop_effect = next(
            (e for e in obj.audio_effects if e.name == "loop"), None)
        if loop_effect is not None and loop_effect.params.get("crossfade"):
            # loop(crossfade=…): 周をクロスフェードでつなぐ部分グラフを前に置き、
            # その出力を以降のチェーンの入力にする（無限長。後段のトリムで尺を確定）
            head, body_end = _loop_body_bounds(obj, loop_effect)
            parts, src_label = _loop_crossfade_graph(
                src_label, ai, head, body_end,
                loop_effect.params["crossfade"])
            filter_parts.extend(parts)
        elif loop_effect is not None:
            a_filters.append(_build_aloop_filter(project, obj, loop_effect))
        # atrim/atempo前処理
        a_pre = _build_audio_pre_filters(obj)
        # 素材選択の atrim と表示尺のトリムは別。前処理後の上限が
        # 表示尺以内と確定した場合だけ、従来どおり最終トリムを省く。
        # 素材を probe せず無限長から畳み、cold/warm で判定を変えない。
        has_explicit_atrim = any(
            e.name == "atrim" for e in obj.audio_effects)
        audio_bound = _math.inf
        for effect in obj.audio_effects:
            if effect.name == "atempo":
                # atempo は理論尺より数サンプル長く出ることがある。
                # 後続の atrim で再確定するまで上限不明として扱う。
                audio_bound = _math.inf
            else:
                audio_bound = _fold_time_effects(
                    audio_bound, (effect,), audio=True)
        if (obj.duration is not None
                and (not has_explicit_atrim or audio_bound > obj.duration)):
            # auto atrim は atempo（speed 追従含む）の後段に置く。
            # 先頭に前置すると atrim=(base/factor)→atempo=factor の順になり
            # 音声尺が base/factor² まで縮む不具合になるため末尾に回す。
            a_pre = a_pre + [f"atrim=duration={obj.duration}",
                             "asetpts=PTS-STARTPTS"]
        # loop で until 指定かつ obj.duration 未設定なら until までトリム
        if (loop_effect is not None and not has_explicit_atrim
                and obj.duration is None):
            lt = _loop_trim_duration(project, obj, loop_effect)
            a_pre = [f"atrim=duration={lt}", "asetpts=PTS-STARTPTS"] + a_pre
        a_filters.extend(a_pre)
        # 音声エフェクト（avolume 等）
        a_filters.extend(_build_audio_effect_filters(obj, dur))
        # adelay（タイミングシフト）: all=1 で全チャンネルに適用（2ch前提を排除）
        delay_ms = int(start * 1000)
        if delay_ms > 0:
            a_filters.append(f"adelay={delay_ms}:all=1")
        # mute（タイムラインの区間で下げる）: adelay の後なので式の t は
        # タイムラインの秒（Object の開始が式に入らない）。mute が無ければ空
        a_filters.extend(_build_mute_filters(project, obj))
        # 形式の統一（48kHz・ステレオ・fltp）: 必ずチェーンの末尾に置く。
        # amix / sidechaincompress の出力形式は先頭入力に従うため、
        # 揃えずに混ぜるとモノラル 24kHz の TTS が先頭に来ただけで全体が
        # モノラル化する（filters/audio.py の _MIX_AUDIO_FORMAT 参照）。
        # 単一音声でも付ける（出力形式が素材次第で変わらないように）ので、
        # 加工の無い生入力参照 [N:a] は作られず、常にラベル付きチェーンになる。
        a_label = f"[a{ai}]"
        taps = side_taps.get(ai)
        if taps:
            # duck_under の相手: 形式統一の直前で検出用枝を分け、
            # ミックス用の枝だけを揃える（[N:a]…,asplit[apreK][検出用…];
            # [apreK]aformat…[aK]）。検出用枝は素材のチャンネル構成のまま。
            split = ("asplit" if len(taps) == 1
                     else f"asplit={len(taps) + 1}")
            pre_label = f"[apre{ai}]"
            filter_parts.append(
                f"{src_label}{','.join(a_filters + [split])}"
                f"{pre_label}{''.join(taps)}")
            filter_parts.append(
                f"{pre_label}{_MIX_AUDIO_FORMAT}{a_label}")
        else:
            a_filters.append(_MIX_AUDIO_FORMAT)
            filter_parts.append(
                f"{src_label}{','.join(a_filters)}{a_label}"
            )
        audio_labels.append(a_label)
    return audio_labels


def _duck_graph(duck_plans, audio_labels, filter_parts):
    """duck_under（sidechaincompress）: other音声再生中に自音量を下げる。

    検出用枝は _object_chains で相手から取り出し済み（_duck_plans の side_taps）。
    下げた Object の audio_labels の要素を [duckK] へ置き換える。
    """
    for ai, duck, taps in duck_plans:
        # sidechaincompress はサイドチェイン入力の EOF で
        # メイン(BGM)も終端しうる。検出用枝のみ無音で
        # 延長し、ナレーション終了後は原音量で継続させる。
        p = duck.params
        # hold（保持）: 検出用の枝を保持つきの包絡へ置き換える。包絡は
        # 1本のモノラルで作るので、相手が1つでも 48kHz モノラルへまとめる。
        # apad の**後**に置く（相手が止んだ後の無音の間も保持を数えるため）
        hold = p.get("hold", 0)
        hold_tail = ""
        if hold:
            hold_tail = "," + _sidechain_hold_filter(
                p["threshold"], p["attack"], p["release"], hold)
        if len(taps) == 1 and hold:
            filter_parts.append(
                f"{taps[0]}{_SIDECHAIN_MIX_FORMAT},apad{hold_tail}[dside{ai}]")
        elif len(taps) == 1:
            # 相手が1つ: チャンネル構成は素材のまま、周波数だけ本線へ揃える
            filter_parts.append(
                f"{taps[0]}{_SIDECHAIN_FORMAT},apad[dside{ai}]")
        else:
            # 複数の相手: 各検出用枝を 48kHz モノラルへダウンミックスしてから
            # amix(normalize=0) で1本へ合算し、同様に apad する
            # （normalize=0 なので各 other の音量はそのまま検出に効く。
            # 形式を揃えないと合算結果が先頭入力の形式に従い、並び順で
            # 検出レベルが変わる。_SIDECHAIN_MIX_FORMAT 参照）
            side_refs = []
            for k, tap in enumerate(taps):
                mono_ref = f"[dside_m{ai}_{k}]"
                filter_parts.append(
                    f"{tap}{_SIDECHAIN_MIX_FORMAT}{mono_ref}")
                side_refs.append(mono_ref)
            filter_parts.append(
                f"{''.join(side_refs)}amix=inputs={len(side_refs)}"
                f":normalize=0,apad{hold_tail}[dside{ai}]")
        # 本線の末尾を欠かさない（FFmpeg 8 の sidechaincompress は本線の EOF を
        # 受けた時点で、検出用枝の届いていない分の本線を捨てて終わる。検出用枝が
        # 遅れて届く（相手がまだ鳴っている・検出用枝の計算が重い）と、下げた音の
        # 最後が実行ごとに不定に欠けた。実測で最大約 1.1 秒。docs/plan/area_audio.md の
        # M0 の結果）。本線を apad で無限に延ばして EOF を渡さず、
        # 長さは本線の写しを音量 0 にして amix(duration=first) の先頭に置いて
        # 決める（amix は先頭入力の残りを出し切ってから終わる。0 を足すだけなので圧縮後の値は変わらない）
        my_ref = audio_labels[ai]
        filter_parts.append(
            f"{my_ref}asplit[dlen{ai}][dmain{ai}]")
        filter_parts.append(
            f"[dmain{ai}]apad[dmainp{ai}]")
        filter_parts.append(
            f"[dmainp{ai}][dside{ai}]sidechaincompress="
            f"threshold={p['threshold']}:ratio={p['ratio']}"
            f":attack={p['attack']}:release={p['release']}[dcomp{ai}]")
        filter_parts.append(
            f"[dlen{ai}]volume=0[dzero{ai}]")
        filter_parts.append(
            f"[dzero{ai}][dcomp{ai}]amix=inputs=2:duration=first"
            f":normalize=0[duck{ai}]")
        audio_labels[ai] = f"[duck{ai}]"


def _mix_labels(audio_labels, filter_parts):
    """各音声の枝を1本へまとめ、そのラベルを返す（1本ならそのまま）。"""
    if len(audio_labels) == 1:
        # 各入力は必ず aformat 付きのラベル付きチェーンなので、
        # 生入力参照（[N:a]）のブラケット外しは要らない
        return audio_labels[0]
    amix_in = "".join(audio_labels)
    audio_out = "[aout]"
    filter_parts.append(
        f"{amix_in}amix=inputs={len(audio_labels)}:normalize=0{audio_out}"
    )
    return audio_out


# 系列の測定の組（ラベルの名前と ametadata の書き出し先のファイル名）。BGM 役が先
_STEM_GROUPS = ("bed", "fg")


def _stem_taps(audio_objects, audio_labels, work_dir, filter_parts):
    """系列の測定: duck の後の枝を BGM 役（filters.audio._is_bed）と前景の2組に分け、
    組ごとに（2本以上なら amix=normalize=0 で合算して）ebur128 のコマごとの M（0.1 秒ごと）を
    ``<work_dir>/<組>.txt`` へ書く。戻り値は -map する出力ラベルのリスト（空の組は出さない）。

    最後の amix（_mix_labels）と正規化（_normalize_tail）の代わりに置く。正規化の前を測るので、
    点検は M の絶対値ではなく前景の山（P95）からの差で鳴っているかを決める（audit.py）。
    書き出し先は cwd からの相対パスで、区切りは / にする（フィルタ文字列の中のパス）。
    """
    groups = {"bed": [], "fg": []}
    for obj, label in zip(audio_objects, audio_labels):
        groups["bed" if _is_bed(obj) else "fg"].append(label)
    base = str(work_dir).replace("\\", "/").rstrip("/")
    outs = []
    for name in _STEM_GROUPS:
        labels = groups[name]
        if not labels:
            continue
        src = labels[0]
        if len(labels) > 1:
            src = f"[smix_{name}]"
            filter_parts.append(
                f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0{src}")
        out = f"[stem_{name}]"
        filter_parts.append(
            f"{src}ebur128=metadata=1:framelog=quiet,"
            f"ametadata=mode=print:key=lavfi.r128.M:file={base}/{name}.txt{out}")
        outs.append(out)
    return outs


def _normalize_tail(project, fmt, measure, audio_out, filter_parts):
    """normalize_audio: 正規化 → sample rate確定 → peak limiter。出力ラベルを返す。

    正規化は mode="dynamic" なら loudnorm、"linear" なら測定済みの
    一定の増幅（volume=<増幅>dB）。リサンプルは補間により新しい
    ピークを作り得るため、リミッターを必ず最終sample rateの後段に置く。
    測定パス（loudness.py）では正規化の代わりに測定フィルタを付ける
    （測るのは正規化前のミックス。増幅量はその測定値から決まる）。
    """
    if measure and audio_out is not None:
        filter_parts.append(
            f"{audio_out}{_LOUDNESS_MEASURE_FILTER}[ameas]")
        audio_out = "[ameas]"
    elif project._loudnorm_target is not None and audio_out is not None:
        ln_in = audio_out
        opts = project._loudnorm_options or {
            "true_peak": -1.5, "lra": 11,
            "limiter": False, "sample_rate": None,
            "mode": "dynamic",
        }
        if (fmt["kind"] == "webm"
                and opts["sample_rate"] not in (None, 48000)):
            raise ValueError(
                "normalize_audio: WebMのlibopus音声は48kHz固定です。"
                "sample_rate=48000 または None を指定してください")
        aac_sample_rates = {
            8000, 11025, 12000, 16000, 22050, 24000,
            32000, 44100, 48000, 64000, 88200, 96000,
        }
        if (fmt["kind"] == "h264"
                and opts["sample_rate"] is not None
                and opts["sample_rate"] not in aac_sample_rates):
            raise ValueError(
                "normalize_audio: AAC出力で未対応のsample_rateです: "
                f"{opts['sample_rate']}。対応値: "
                + ", ".join(str(v) for v in sorted(aac_sample_rates)))
        # AAC/Opusの量子化でtrue peakがわずかに再上昇するため、
        # ユーザー指定は最終出力目標とし、loudnorm/limiterには
        # 0.5dBのcodec headroomを確保する（loudness._processing_peak）。
        processing_peak = _processing_peak(opts["true_peak"])
        if opts.get("mode", "dynamic") == "linear":
            # 一定の増幅だけで目標へ合わせる（動的な loudnorm は通さない）。
            # 増幅量は _ensure_linear_gain が本レンダの前に測定して決める。
            # dry_run は測定しないので表記（volume=<MEASURED_GAIN>dB）で置く
            gain = project._linear_gain_db
            if gain is None:
                if not (project._dry_run or project._gain_placeholder_render):
                    raise RuntimeError(
                        "normalize_audio(mode='linear'): 増幅量を測定する前に"
                        "本レンダのコマンドを組もうとしました（内部エラー。"
                        "render() が _ensure_linear_gain を呼んでいません）")
                gain_txt = _LINEAR_GAIN_PLACEHOLDER
            else:
                gain_txt = _format_gain_db(gain)
            filter_parts.append(f"{ln_in}volume={gain_txt}[aout_gain]")
            normalized = "[aout_gain]"
        else:
            filter_parts.append(
                f"{ln_in}loudnorm=I={project._loudnorm_target}"
                f":TP={processing_peak}:LRA={opts['lra']}[aout_ln]")
            normalized = "[aout_ln]"
        if opts["sample_rate"] is not None:
            filter_parts.append(
                f"{normalized}aresample={opts['sample_rate']}[aout_sr]")
            normalized = "[aout_sr]"
        if opts["limiter"]:
            # alimiter.limit は dB ではなく線形振幅で受け取る。
            limit = 10 ** (processing_peak / 20.0)
            filter_parts.append(
                f"{normalized}alimiter=limit={limit:.9f}"
                ":attack=5:release=50:level=0:latency=1[aout_lim]")
            normalized = "[aout_lim]"
        audio_out = normalized
    return audio_out


def _loop_trim_duration(project, obj, loop_effect):
    """loop(until=...) の実効トリム尺を返す（until優先→duration→全体尺）"""
    start = obj.start_time
    until = loop_effect.params.get("until")
    if until is not None:
        return max(0.0, until - start)
    if obj.duration is not None:
        return obj.duration
    total = project.duration or project._calc_total_duration()
    return max(0.0, total - start)


def _build_aloop_filter(project, obj, loop_effect):
    """aloop フィルタ文字列を構築（元素材長からループ用サンプル数を決定）。
    aloopは無限ループ(loop=-1)し、後段のatrim/durationで尺を確定する。

    probe 先は obj.source ではなく **obj.audio_source（元素材）**。
    source はチェックポイントで `-an` の映像専用中間物へ差し替わりうるので、
    そちらを見ると (a) 音声ストリームが無いので sample_rate が取れず、
    (b) cold（未生成）と warm（実体化済み）で probe の成否が変わって
    **dry_run の出力コマンドがキャッシュ状態に依存してしまう**
    （CLAUDE.md §3「dry_run はキャッシュ状態に依存しない」の違反）。
    音声は常に元素材から取るので、尺も SR も元素材を見るのが正しい。
    """
    audio_src = obj.audio_source
    length = _probe_audio_length(audio_src)
    # 実サンプルレートを取得（高SR素材でも1周期分を確実に確保するため）。
    info = project._probe_media(audio_src)
    sr = info.get("sample_rate") if info else None
    if length and sr:
        size = int(_math.ceil(length * sr)) + sr
    elif length:
        # SR不明時は大きめ（192kHz相当）で1周期分＋余裕を確保
        size = int(_math.ceil(length * 192000)) + 192000
    else:
        size = 192000 * 60  # 取得不能時のフォールバック（約1分・192kHz相当）
    return f"aloop=loop=-1:size={size}"


def _loop_body_bounds(obj, loop_effect):
    """loop(crossfade=…) の各周で使う素材の区間 (head, body_end) を秒で返す。

    tail="auto" は元素材の減衰の始まりを測る（audio._measure_loop_decay。dry_run でも
    測る。値は素材の内容だけで決まり、測定済みかどうかでコマンドは変わらない）。
    tail が秒なら「素材の長さ − tail」。素材は _build_aloop_filter と同じく
    obj.audio_source（元素材）を見る。

    __cache__ の生成物（audio_sequence / from_project 等）は cold の dry_run では
    まだ無いので、測ると cold と warm でコマンドが食い違う。tail="auto" は拒否し、
    秒の指定の長さは生成物の合成尺（Object._generated_length）から取る（probe しない）。
    """
    p = loop_effect.params
    xf, tail, head = p["crossfade"], p["tail"], p["head"]
    src = obj.audio_source
    generated = _is_cache_artifact_path(src)
    if tail == "auto":
        if generated:
            raise ValueError(
                "loop(crossfade=…, tail='auto'): 生成物（audio_sequence / "
                "from_project 等）の減衰は測れません（初回の dry_run ではまだ無いため）。"
                "tail=秒 で指定してください")
        body_end = _measure_loop_decay(src)
    else:
        if generated:
            length = getattr(obj, "_generated_length", None)
        else:
            length = _probe_audio_length(src)
        if not length:
            raise ValueError(
                f"loop(crossfade=…, tail={tail}): 素材の長さを取得できません: {src}")
        body_end = float(length) - float(tail)
    if body_end - head <= 2 * xf:
        raise ValueError(
            f"loop(crossfade={xf}): 各周で使う区間（head {head} 秒〜減衰の始まり"
            f" {body_end:g} 秒）がクロスフェードの2倍より短い。crossfade を短くするか、"
            f"head / tail を小さくしてください")
    return head, body_end
