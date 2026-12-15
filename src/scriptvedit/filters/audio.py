# -*- coding: utf-8 -*-

import builtins as _builtins
import math as _math

# context は scriptvedit 内 import を持たない葉なので先頭で import できる。
from scriptvedit.context import current_project

# --- scriptvedit 内モジュール（循環しないので先頭で import する）---
from scriptvedit.expr import Const, _UStr
from scriptvedit.state import _TIME_SHIFT_AUDIO_EFFECTS, _TIME_SHIFT_EFFECTS
# timeline は SCC の中（SCC の外 → 中の一方向なので先頭で import する）
from scriptvedit.timeline import _abs_seconds, _when_text


# 音声を混ぜる前に全入力を揃える共通形式（48kHz・ステレオ・float planar）。
# amix / sidechaincompress / acrossfade の出力のチャンネル配置と
# サンプリング周波数は「先頭入力」に従う（FFmpeg 8 で実測）。入力の並びは
# priority 順＋生成順なので、モノラル 24kHz の TTS が先頭に来ると、章全体が
# 24kHz・モノラルになりステレオの BGM が L/R 平均に潰れる。これを防ぐため、
# 各入力の加工チェーンの**末尾**にこれを付けてから混ぜる。
# - 末尾に置くこと: aloop / arepeat の size は素材の実サンプルレートで
#   見積もっているので、先頭で 48kHz へ変えると size が不足しうる。
# - モノラル → ステレオの自動変換は各チャンネル約 -3dB（パンの法則。
#   libswresample の再マトリクスが中央を左右へ 1/√2 ずつ振る。実測 -3.01dB）。
# - 48000 は normalize_audio() の sample_rate 既定値・libopus の固定値と同じ。
_MIX_AUDIO_FORMAT = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"

# duck_under（sidechaincompress）の検出用枝の形式。検出用枝は相手の加工チェーンの
# _MIX_AUDIO_FORMAT より**前**から asplit で取り出す（project.py の _build_ffmpeg_cmd）。
# 揃えた後から取ると、モノラルのナレーションは各チャンネル -3dB のステレオになり、
# sidechaincompress の既定 link=average では検出レベルがそのまま 3dB 下がる
# （既定値でダッキングが約 2.6dB 浅くなることを実測）。
# - 相手が1つ: チャンネル構成は素材のまま、サンプリング周波数だけ本線（48kHz）へ
#   明示的に揃える（sidechaincompress は全入出力で同じ周波数を要求する。自動の
#   交渉に任せると、どちらの枝がリサンプルされるかがグラフの並びに左右されうる）。
_SIDECHAIN_FORMAT = "aformat=sample_fmts=fltp:sample_rates=48000"
# - 相手が複数: amix で合算するので全枝の形式を揃える必要がある（揃えないと
#   合算結果が先頭入力の形式に従い、並び順で検出レベルが 3dB 変わる）。
#   48kHz モノラルへダウンミックスする。rematrix_maxval=1 で係数を正規化するので
#   ステレオは (L+R)/2 になり、link=average の検出（|L| と |R| の平均）と
#   左右が同相の音で一致する。モノラルは変換されず元の音量のまま。
_SIDECHAIN_MIX_FORMAT = "aresample=48000:ochl=mono:rematrix_maxval=1"


# duck_under(hold=…) の包絡を作るときのサンプリング周波数（_SIDECHAIN_MIX_FORMAT の出力）
_SIDECHAIN_HOLD_RATE = 48000

# hold 中に保つ「直前の発声の平均的な検出レベル」の時定数（秒）
_SIDECHAIN_HOLD_AVG_SEC = 0.2


def _sidechain_hold_filter(threshold, attack, release, hold):
    """duck_under の検出用枝（48kHz モノラル・apad 済み）に保持つきの包絡を作る aeval。

    sidechaincompress には保持（hold）が無く、release だけでは読点や文の間
    （0.3〜0.6 秒）のたびに BGM が戻りかける。ここで検出用の枝そのものを
    「保持つきの包絡」（正の直流に近い信号）へ置き換えてから渡す。
    aeval の st() / ld() の変数はサンプルをまたいで残る（FFmpeg 8 で実測）ので、
    1サンプルごとに次の3つを更新する:
      ld(0) … 包絡 s（二乗値）。sidechaincompress（detection=rms）と同じ一次の追従
              s += (x² − s) × (x² > s ? ka : kr)、ka / kr = 1/(ms × rate / 4000)
      ld(1) … 保持の残りサンプル数。s が threshold² を超えている間は hold へ巻き戻す
      ld(2) … 発声中の s の平均 m（時定数 _SIDECHAIN_HOLD_AVG_SEC）。保持が切れたら 0
    出力は sqrt(max(s, m))。発声中は s がそのまま出るので下げ幅は hold 無しと
    ほぼ同じ（谷が m まで埋まる分だけ実測で約 1dB 深い）。相手が止むと m を
    hold ms だけ保ち、その後 0 へ落ちて sidechaincompress の release で戻る。
    式の中の「*0+」は、st() の戻り値を捨てて順に評価させるための書き方。
    """
    rate = _SIDECHAIN_HOLD_RATE
    ka = _builtins.min(1.0, 1.0 / (attack * rate / 4000.0)) if attack > 0 else 1.0
    kr = _builtins.min(1.0, 1.0 / (release * rate / 4000.0)) if release > 0 else 1.0
    km = 1.0 / (_SIDECHAIN_HOLD_AVG_SEC * rate)
    thr2 = threshold * threshold
    n = int(_builtins.round(hold * rate / 1000.0))
    expr = (
        f"st(0\\,ld(0)+(val(0)*val(0)-ld(0))*if(gt(val(0)*val(0)\\,ld(0))\\,{ka!r}\\,{kr!r}))*0"
        f"+st(1\\,if(gt(ld(0)\\,{thr2!r})\\,{n}\\,ld(1)-1))*0"
        f"+st(2\\,if(gt(ld(1)\\,0)\\,ld(2)+(ld(0)-ld(2))*if(gt(ld(0)\\,{thr2!r})\\,{km!r}\\,0)\\,0))*0"
        f"+sqrt(max(ld(0)\\,ld(2)))")
    return f"aeval='{expr}':c=same"


# loop(crossfade=…) の周のつなぎを組むサンプリング周波数。つなぎの区間はサンプル数で
# 書くので、素材の周波数を probe せずに済むよう先に揃える（混ぜる前の
# _MIX_AUDIO_FORMAT と同じ 48kHz なので、後段で周波数がもう一度変わることは無い）。
_LOOP_XF_RATE = 48000


def _loop_xf_samples(seconds):
    """秒を _LOOP_XF_RATE のサンプル数へ（四捨五入）"""
    return int(_builtins.round(float(seconds) * _LOOP_XF_RATE))


def _loop_crossfade_graph(in_label, tag, head, body_end, crossfade):
    """loop(crossfade=…) の周をクロスフェードでつなぐ音声の部分グラフを組む。

    使う区間 S = 素材[head, body_end)（長さ L）を、次の周が crossfade（X）秒前から
    等パワー（qsin）で重なるように無限に繰り返す。周期は P = L − X。
    出力は「最初の周の前半 A = S[0, P)」の後に「定常の1周期 Q」を aloop で
    無限に続けたもの（後段の atrim / 表示尺のトリムで尺が決まる）:
      Q = fadein(A) + apad(fadeout(S[P, L)))
    Q の頭 X 秒は「前の周の終わり S[P, L) の fade out」と「次の周の頭 S[0, X) の
    fade in」の和で、それ以降は S[X, P)。A の最後のサンプルは S[P−1]、Q の最初は
    S[P]×1 + S[0]×0 なので、A→Q・Q→Q のどちらの境目でも波形が途切れない。
    1周ずつ asplit / adelay で並べて amix する形より、aloop が抱えるのが1周期
    （P サンプル）だけで済み、周の数が尺に依らない（グラフの形が素材・尺で変わらない）。

    戻り値: (filter_complex の部品のリスト, 出力ラベル)。部品は ";" で並べる。
    区間は全て _LOOP_XF_RATE のサンプル数で書く（秒の丸めで周がずれない）。
    呼び出し側で L > 2X（P > X）を検証しておくこと。
    """
    h = _loop_xf_samples(head)
    e = _loop_xf_samples(body_end)
    x = _loop_xf_samples(crossfade)
    p = e - h - x
    if x <= 0 or p <= x:
        raise ValueError(
            f"loop(crossfade={crossfade}): 使う区間（{head}〜{body_end} 秒）が"
            f"クロスフェードの2倍より短い")
    t = f"lx{tag}"
    span = (f"atrim=start_sample={h}:end_sample={e}" if h
            else f"atrim=end_sample={e}")
    out = f"[{t}]"
    parts = [
        # 48kHz へ揃えてから時刻をサンプル番号に振り直し、使う区間だけを取り出す
        f"{in_label}aresample={_LOOP_XF_RATE},asetpts=N/SR/TB,{span},"
        f"asetpts=N/SR/TB,asplit[{t}m][{t}e]",
        # 周の終わり S[P, L): fade out して1周期の長さまで無音で延ばす
        f"[{t}e]atrim=start_sample={p},asetpts=N/SR/TB,"
        f"afade=t=out:ns={x}:curve=qsin,apad=whole_len={p}[{t}t]",
        # 周の前半 A = S[0, P): 最初の周にはそのまま、定常の周には fade in して使う
        f"[{t}m]atrim=end_sample={p},asplit[{t}f][{t}c]",
        f"[{t}c]afade=t=in:ns={x}:curve=qsin[{t}h]",
        f"[{t}h][{t}t]amix=inputs=2:normalize=0:duration=first,"
        f"aloop=loop=-1:size={p}[{t}r]",
        f"[{t}f][{t}r]concat=n=2:v=0:a=1,asetpts=N/SR/TB{out}",
    ]
    return parts, out


def _atempo_chain_rates(rate):
    """atempoの有効範囲(0.5〜100)を超えるレートを複数段に分解する。
    範囲内はそのまま1段で返す（既存出力との互換維持）。"""
    try:
        r = float(rate)
    except (TypeError, ValueError):
        return [rate]
    if r <= 0 or 0.5 <= r <= 100.0:
        return [rate]  # 範囲内（or 不正値はffmpegに検出させる）
    rates = []
    while r < 0.5:
        rates.append(0.5)
        r /= 0.5
    while r > 100.0:
        rates.append(100.0)
        r /= 100.0
    rates.append(_builtins.round(r, 6))
    return rates


def _build_audio_pre_filters(obj):
    """atrim/atempo等の前処理フィルタ"""
    filters = []
    for e in obj.audio_effects:
        if e.name == "atrim":
            d = e.params.get("duration")
            s = e.params.get("start") or 0
            parts = ([f"start={s}"] if s else []) \
                + ([f"duration={d}"] if d is not None else [])
            if parts:
                # atrim の duration は「出力の最大尺」（start=2:duration=3 → 2〜5秒）
                filters.append("atrim=" + ":".join(parts))
                filters.append("asetpts=PTS-STARTPTS")
        elif e.name == "atempo":
            rate = e.params.get("rate", 1.0)
            for r in _atempo_chain_rates(rate):
                filters.append(f"atempo={r}")
        elif e.name == "arepeat":
            # obj * n（DSL糖衣）の音声側: 区間全体を n 回連続再生。
            # aloop の size は「ループ対象としてバッファするサンプル数」
            # （segment × sample_rate）。aloop に入る時点の音声は直前の
            # atrim/atempo 適用後＝ちょうど segment 秒なので、size が実サンプル数
            # を上回っても全区間をバッファして繰り返すだけで無害。逆に足りないと
            # 各周回の末尾が黙って欠ける。**必ず多めに見積もる**こと。
            # sample_rate は probe で取得し、不能時（素材が読めない等）は
            # 192kHz 相当で見積もる。ここを 44100 固定にしていると、48kHz 素材で
            # size が約8%不足し毎周ぶん末尾が落ちる（project.py の
            # _build_aloop_filter も同じ理由で 192000 を使っている）。
            #
            # probe 先は obj.source ではなく **obj.audio_source（元素材）**。
            # source はチェックポイントで `-an` の映像専用中間物へ差し替わりうるので、
            # そちらを見ると sample_rate が取れないうえ、cold/warm で probe の成否が
            # 変わって dry_run の出力がキャッシュ状態に依存してしまう。
            n = e.params["count"]
            segment = e.params["segment"]
            sr = None
            proj = current_project()
            if proj is not None:
                info = proj._probe_media(obj.audio_source)
                sr = (info or {}).get("sample_rate")
            sr = sr or 192000
            size = int(_math.ceil(segment * sr))
            filters.append(f"aloop=loop={n - 1}:size={size}")
            filters.append("asetpts=N/SR/TB")
    return filters


# volume フィルタの式で使う時刻 t（NaN を 0 に読み替える）。
# volume は eval=frame でも**初期化時に1回** t=NaN で式を評価する（FFmpeg 8 の
# af_volume.c: config_output が変数を NAN で埋めて set_volume を呼ぶ）。
# clip(NaN/dur,0,1) は NaN なので、式を使う音声1本ごとに
# "Invalid value NaN for volume, setting to 0" の警告が出て、数百行で本当の
# エラーが埋もれる。初期化時の値は使われず（各フレームで t を入れて評価し直す）
# 実害は無いが、ログを汚さないよう NaN の間だけ 0 として評価させる。
# フレームごとの t は NaN にならないので、出力音声は置き換え前と同一。
_VOLUME_T_EXPR = "if(isnan(t)\\,0\\,t)"

# 時間で変わる volume の前に入れるフレームの刻み（_build_audio_effect_filters の説明を参照）
_VOLUME_EXPR_FRAMING = "asetnsamples=n=256:p=0"


def _build_audio_effect_filters(obj, dur):
    """音声エフェクトフィルタを生成（avolume）。

    旧 again / afade は引数名（value / alpha）が違うだけの同一実装だったため
    avolume に一本化した（定数なら固定音量、Expr ならフェード）。
    """
    filters = []
    for e in obj.audio_effects:
        if e.name == "avolume":
            value_expr = e.params.get("value", Const(1))
            # _UStr: 秒で書く式（elapsed / ramp / keyframes_sec）用に経過秒も渡す
            u_expr = _UStr(f"clip({_VOLUME_T_EXPR}/{dur}\\,0\\,1)", dur,
                           sec=f"clip({_VOLUME_T_EXPR}\\,0\\,{dur})")
            ffmpeg_str = value_expr.to_ffmpeg(u_expr)
            if not isinstance(value_expr, Const):
                # 時間で変わる音量は、フレームを細かく刻んでから評価する。
                # volume（eval=frame）は音声フレーム1枚につき式を1回しか評価しない。
                # デコーダのフレームは 1024〜4096 サンプル（44.1kHz で最大約 93ms）あり、
                # 立ち上がりのフェード clip(u/a,0,1) は最初の1枚が丸ごと u=0（無音）になって
                # 語の頭が最大 93ms 欠ける。256 サンプル（48kHz で約 5ms）に刻めば、
                # フェードや音量の変化が 5ms 単位で効く。定数の音量は刻む必要が無い。
                filters.append(_VOLUME_EXPR_FRAMING)
            filters.append(f"volume=volume='{ffmpeg_str}':eval=frame")
    return filters


# --- 音声の鳴る区間（audit.py の計画の点検・viz.py が読む。mute の無音を引く）---

def _audio_window(project, obj):
    """音声オブジェクトの再生区間 (start, end) を返す（タイムライン秒）"""
    start = getattr(obj, "start_time", 0) or 0
    dur = project._resolve_obj_duration(obj)
    return start, start + dur


def _has_time_shift(obj):
    """発音区間の時刻をずらす時間系の op（切り出し・速度・繰り返し・ループ）を持つか"""
    return (any(getattr(e, "name", None) in _TIME_SHIFT_EFFECTS
                for e in getattr(obj, "effects", []))
            or any(getattr(e, "name", None) in _TIME_SHIFT_AUDIO_EFFECTS
                   for e in getattr(obj, "audio_effects", [])))


def _is_bed(obj):
    """BGM 役（duck_under・loop・mute のどれかを持つ＝他の音の下に敷く音声）か"""
    return any(getattr(e, "name", None) in ("duck_under", "loop", "mute")
               for e in getattr(obj, "audio_effects", []))


def _subtract_intervals(spans, holes):
    """区間の列 spans（昇順・互いに素）から holes の区間を引いた列を返す"""
    out = list(spans)
    for hs, he in holes:
        nxt = []
        for s, e in out:
            if he <= s or hs >= e:
                nxt.append((s, e))
                continue
            if s < hs:
                nxt.append((s, hs))
            if he < e:
                nxt.append((he, e))
        out = nxt
    return out


def _silent_spans(project, obj):
    """mute(db=None) で無音になりきっている区間 [(a, b), ...]（ランプは含めない。b=None は再生の終わりまで）"""
    regions = _mute_regions(project, obj)
    if not regions:
        return []
    _start, end = _audio_window(project, obj)
    return [(a, end if b is None else b) for a, b, g, _f, _k in regions if g == 0]


def _sounding_intervals(project, obj):
    """音声が実際に鳴る区間のリスト [(s, e), ...]（タイムライン絶対秒・昇順・互いに素）。

    通常の音声は再生区間そのもの1つ。sfx() が作った Object は「開始0・尺は
    最後の at + 素材長」の1本だが、実際に鳴るのは各 at から素材長ぶんだけなので、
    発音区間（重なる発音は結合）で返す。0.3秒の効果音を2発置いただけで
    「7秒重なる」と数えないため。時間系の op が付いて発音区間の時刻がずれる
    場合は、再生区間1つで返す（数え過ぎる側へ倒す）。
    mute(db=None) の無音になりきった区間（_mute_regions。ランプは鳴っている側）は引く。
    """
    start, end = _audio_window(project, obj)
    hits = getattr(obj, "_sfx_hits", None)
    if hits is None or _has_time_shift(obj):
        merged = [(start, end)]
    else:
        merged = []
        for rel_s, rel_e in sorted(hits):
            s = start + rel_s
            e = _builtins.min(start + rel_e, end)
            if e <= s:
                continue
            if merged and s <= merged[-1][1]:
                merged[-1] = (merged[-1][0], _builtins.max(merged[-1][1], e))
            else:
                merged.append((s, e))
    silent = _silent_spans(project, obj)
    return _subtract_intervals(merged, silent) if silent else merged


# --- mute（タイムラインの区間で音を下げる AudioEffect。audio.py の mute）---

# mute の aeval の前で時刻を標本の番号から振り直す（_build_mute_filters の説明を参照）
_MUTE_PTS = "asetpts=N/SR/TB"

# fade / back が 0 のときのランプの秒（段差のクリックを出さない）
_MUTE_MIN_RAMP = 0.01


def _mute_gain(db):
    """mute の db → 区間の中の倍率（None は無音 = 0）"""
    if db is None:
        return 0.0
    return 10.0 ** (float(db) / 20.0)


def _mute_regions(project, obj):
    """Object の mute を解いて検証し、タイムライン秒の区間の列を返す。

    戻り値: [(a, b, g, fade, back), ...]（a・b は区間 [start, end] の秒。b は end=None なら
    None。g は区間の中の倍率（無音は 0.0）。fade・back はランプの秒（0 は _MUTE_MIN_RAMP）。
    並びは書き方・積む順に依らない（値で並べ替える）。
    フィルタ（_build_mute_filters）・計画の点検（audit.py）・viz がこの1関数を呼ぶ。
    時刻は timeline._abs_seconds で解く（未定義のアンカーは RuntimeError）。
    解いた後に end ≤ start、またはランプを含めても Object の鳴る窓に掛からなければ ValueError。
    """
    effects = [e for e in getattr(obj, "audio_effects", ()) if e.name == "mute"]
    if not effects:
        return []
    w_start, w_end = _audio_window(project, obj)
    regions = []
    for e in effects:
        p = e.params
        a = float(_abs_seconds(project, p["start"], what="mute の start"))
        b = None
        if p.get("end") is not None:
            b = float(_abs_seconds(project, p["end"], what="mute の end"))
            if b <= a:
                raise ValueError(
                    f"mute: end（{_when_text(p['end'])} = {b:.6f} 秒）が start"
                    f"（{_when_text(p['start'])} = {a:.6f} 秒）より後になっていません")
        fade = _builtins.max(float(p.get("fade", 2.0)), _MUTE_MIN_RAMP)
        back = _builtins.max(float(p.get("back", 1.0)), _MUTE_MIN_RAMP)
        lo = a - fade
        hi = _math.inf if b is None else b + back
        if hi <= w_start or lo >= w_end:
            span = (f"{a:.3f}〜{b:.3f} 秒" if b is not None else f"{a:.3f} 秒〜")
            raise ValueError(
                f"mute: 区間（{span}。ランプを含めて {lo:.3f}〜"
                f"{'終わり' if b is None else f'{hi:.3f}'} 秒）が音の鳴る窓"
                f"（{w_start:.3f}〜{w_end:.3f} 秒）に掛かりません。mute の時刻は"
                f"タイムラインの秒です（Object の中の秒ではありません）")
        regions.append((a, b, _mute_gain(p.get("db")), fade, back))
    regions.sort(key=lambda r: (r[0], _math.inf if r[1] is None else r[1],
                                r[2], r[3], r[4]))
    return regions


def _mute_num(x):
    """mute の式に書く数（小数6桁の固定小数。-0 は書かない）"""
    return f"{float(x) + 0.0:.6f}".replace("-0.000000", "0.000000")


def _mute_term(region):
    """区間1つの倍率の式: g+(1-g)*clip(max((a-t)/fade, (t-b)/back), 0, 1)（end=None は前だけ）"""
    a, b, g, fade, back = region
    down = f"({_mute_num(a)}-t)/{_mute_num(fade)}"
    if b is None:
        ramp = down
    else:
        ramp = f"max({down}\\,(t-{_mute_num(b)})/{_mute_num(back)})"
    clip = f"clip({ramp}\\,0\\,1)"
    g6 = _builtins.round(g, 6)
    if g6 == 0:
        return clip
    return f"{_mute_num(g6)}+{_mute_num(1.0 - g6)}*{clip}"


def _balanced(items, join):
    """items を2つずつ join で畳む（深さ log2）"""
    if len(items) == 1:
        return items[0]
    mid = len(items) // 2
    return join(_balanced(items[:mid], join), _balanced(items[mid:], join))


def _mute_gain_expr(regions):
    """区間の列 → 時刻 t の倍率の式（全体は各区間の倍率の最小）。

    標本ごとに評価する（aeval）ので、区間の数に比例する min の入れ子をそのまま書くと
    重い。区間が効く範囲（ランプを含む [a − fade, b + back]）の端で時間を割り、
    各小区間には効く区間の項だけの min を置いて、if(lt(t, 境目)) の二分木で選ぶ
    （1標本あたり log の比較と、重なっている区間の数だけの項）。値は全区間の min と同じ
    （効く範囲の外では項が 1）。
    """
    edges = set()
    for a, b, _g, fade, back in regions:
        edges.add(a - fade)
        if b is not None:
            edges.add(b + back)
    edges = sorted(edges)
    bounds = [-_math.inf] + edges + [_math.inf]
    leaves = []
    for lo, hi in zip(bounds[:-1], bounds[1:]):
        terms = [_mute_term(r) for r in regions
                 if r[0] - r[3] <= lo
                 and (r[1] is None or r[1] + r[4] >= hi)]
        leaves.append("1" if not terms
                      else _balanced(terms, lambda x, y: f"min({x}\\,{y})"))
    # 隣り合う同じ式の小区間はつなぐ（境目の比較を減らす）
    cuts, merged = [], [leaves[0]]
    for edge, leaf in zip(edges, leaves[1:]):
        if leaf == merged[-1]:
            continue
        cuts.append(edge)
        merged.append(leaf)

    def tree(i, j):
        # merged[i..j] を選ぶ式（cuts[k] は merged[k] と merged[k+1] の境目）
        if i == j:
            return merged[i]
        mid = (i + j) // 2
        return (f"if(lt(t\\,{_mute_num(cuts[mid])})\\,"
                f"{tree(i, mid)}\\,{tree(mid + 1, j)})")

    return tree(0, len(merged) - 1)


def _build_mute_filters(project, obj):
    """mute の音声フィルタ（区間が無ければ空のリスト）。

    音声チェーンの adelay の**後**に置く（project.py の _build_ffmpeg_cmd）ので、
    式の t はタイムラインの秒で、Object の開始は式に入らない（@ を動かしても同じ文字列）。
    volume（eval=frame）は音声フレーム1枚に1回しか式を評価せず、_VOLUME_EXPR_FRAMING で
    256 サンプルに刻んでも 10ms のランプが 2 段の段差になってクリックが出る
    （CLAUDE.md §4.9）。mute は aeval で標本ごとに倍率を掛ける（ランプが振幅の直線になる）。
    aeval の t は入力のフレームの pts から数え、pts の無いフレームでは NaN になる
    （FFmpeg 8 で実測: loop(crossfade=, head>0) の部分グラフの後の adelay が頭に足す無音の
    最初のフレームに pts が無く、end=None の区間の式が NaN を返して 0 × NaN の標本で
    AAC のエンコーダが Invalid argument で止まった）。前で asetpts=N/SR/TB として
    標本の番号から時刻を振り直す（adelay の後の標本の番号 / 周波数 = タイムラインの秒。
    amix も標本の並びで混ぜる）。aeval は初期化時に式を評価しないので、volume の
    初期化時の t=NaN の手当て（§4.8 の _VOLUME_T_EXPR）は要らない。
    """
    regions = _mute_regions(project, obj)
    if not regions:
        return []
    return [_MUTE_PTS, f"aeval='val(ch)*({_mute_gain_expr(regions)})':c=same"]
