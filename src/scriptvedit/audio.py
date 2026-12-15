# -*- coding: utf-8 -*-

import os
import json
import hashlib
import array as _array
import subprocess
import sys as _sys
import math as _math
import builtins as _builtins
from importlib import import_module as _import_module

# context は scriptvedit 内 import を持たない葉なので先頭で import できる。
from scriptvedit.context import current_project

# --- scriptvedit 内モジュール（循環しないので先頭で import する）---
from scriptvedit.cache import _sig_key, _src_signature
from scriptvedit.effects.basic import avolume
from scriptvedit.ffmpeg import _atomic_write_text
from scriptvedit.filters.audio import _MIX_AUDIO_FORMAT
from scriptvedit.media import _finalize_generated_object
from scriptvedit.objects import AudioEffect, Object
from scriptvedit.state import (
    _ARTIFACT_DIR, _AUDIO_VIZ_KINDS, _ENGINE_VER, _detect_media_type,
    _suggest_hint)
from scriptvedit.text import _text_synthetic_source, text
from scriptvedit.timeline import Cue, _require_when
from scriptvedit.validate import _require_number, _validate_ffmpeg_color


# --- オーディオ系ファクトリ ---

def duck_under(*others, ratio=8, threshold=0.05, attack=20, release=250, hold=0):
    """sidechaincompress で others（ナレーション等）再生中に自音量を下げるAudioEffect。

    others は同じProjectに存在する音声Object（Narration は自動で .audio）を
    1つ以上指定する。duck_under(a, b, c) と duck_under([a, b, c]) のどちらでもよい。
    複数渡すと、どれか1つでも鳴っている間は下がる（サイドチェーンは各 other を
    合算した1本）。検出は各 other の形式統一（48kHz・ステレオ化）より前の音声で
    行うので、モノラルのナレーションも元の音量のまま threshold と比べられる
    （複数のときは合算のため各 other を 48kHz モノラルへダウンミックスする）。

    hold: 相手が止んでから戻り始めるまでの保持時間（ms。既定 0 = 保持なし）。
    release だけだと読点や文の間のたびに音量が戻りかける（release を長くすると
    今度は声の無い場面でもなかなか戻らない）。hold を指定すると、相手の検出レベルが
    threshold を下回ってから hold ms の間は「直前の発声の平均的な検出レベル」を
    保ち、その後 release で戻る。hold より短い間では戻らない。
    hold > 0 のときは検出用の枝を 48kHz モノラルへまとめ、包絡（attack / release は
    sidechaincompress と同じ係数）を保持つきで作ってから sidechaincompress へ渡す
    （filters/audio.py の _sidechain_hold_filter）。"""
    _require_number("duck_under", "hold", hold, 0, None)
    targets = _normalize_duck_targets(others)
    # params["other"] は常に Object のタプル（読む側は _duck_targets 経由で扱う）
    return AudioEffect("duck_under", other=targets, ratio=ratio,
                       threshold=threshold, attack=attack, release=release,
                       hold=hold)


def _normalize_duck_targets(others):
    """duck_under の相手を Object のタプルへ正規化する（検証込み）。

    list/tuple は1段だけ展開し、Narration は .audio に置き換える。
    同じ音声の重複指定は、サイドチェーンを二重に足して効きが変わるので拒否する。
    """
    flat = []
    for arg in others:
        if isinstance(arg, (list, tuple)):
            flat.extend(arg)
        else:
            flat.append(arg)
    if not flat:
        raise TypeError(
            "duck_under: other（下げる合図になる音声Object）を1つ以上指定してください"
            "（例: bgm <= duck_under(narration_audio)）")
    targets = []
    for item in flat:
        if isinstance(item, Narration):
            item = item.audio
        if not isinstance(item, Object):
            raise TypeError(
                f"duck_under: other は音声Object（Narration なら .audio）を"
                f"指定してください: {type(item)}")
        if any(t is item for t in targets):
            raise ValueError(
                f"duck_under: other に同じ音声が重複しています: {item.source}")
        targets.append(item)
    return tuple(targets)


def _duck_targets(effect):
    """duck_under の AudioEffect から相手の Object のタプルを返す"""
    other = effect.params.get("other")
    if other is None:
        return ()
    if isinstance(other, (list, tuple)):
        return tuple(other)
    return (other,)


def loop(until=None, *, crossfade=0, tail="auto", head=0):
    """aloop で音声を until 時刻までループさせるAudioEffect。

    ループする尺は「time(N) / until() / show(N) で決まった尺 → until（タイムラインの
    絶対秒）→ Project の総尺」の順で決まる（project.py の音声チェーン）。
    引数なしの time() と組み合わせてはいけない: time() は尺を素材の長さで確定させるので
    bgm.time() <= loop() は1回再生で終わる。bgm <= loop() と time を呼ばずに書く。

    crossfade（秒。既定 0 = 従来どおり素材の終わりまで鳴らしてそのまま頭へ戻る）を
    指定すると、各周を「素材の head 秒から、末尾の減衰の始まりまで」に限り、次の周を
    crossfade 秒の等パワー（qsin）で重ねてつなぐ。曲の最後のフェードアウトや無音を
    繰り返さないので、周の境目で音が痩せたり途切れたりしない。
    tail: 末尾から捨てる秒。"auto"（既定）は減衰の始まりを測る（0.5 秒ごとの RMS が
      全体の中央値より 6dB 小さくなる前の最後の窓の終わり。結果は __cache__ に覚える）。
      0 なら素材の終わりまで使う。
    head: 各周の頭で飛ばす秒（曲の頭の無音。最初の周も同じ所から鳴る）。
    tail / head は crossfade > 0 のときだけ指定できる。"""
    _require_number("loop", "crossfade", crossfade, lo=0)
    if not crossfade:
        if tail != "auto" or head != 0:
            raise ValueError(
                "loop: tail / head は crossfade（周のつなぎの秒）と一緒に指定してください"
                "（crossfade=0 は素材の終わりまで鳴らしてそのまま頭へ戻る従来のループ）")
        return AudioEffect("loop", until=until)
    if tail != "auto":
        if isinstance(tail, str):
            raise ValueError(
                f"loop: tail は 'auto' か秒（0 以上の数値）で指定してください: {tail!r}")
        _require_number("loop", "tail", tail, lo=0)
    _require_number("loop", "head", head, lo=0)
    return AudioEffect("loop", until=until, crossfade=crossfade, tail=tail, head=head)


def mute(start, end=None, *, db=None, fade=2.0, back=1.0):
    """タイムラインの区間 [start, end] の間、音を無音（か db の段）まで下げる AudioEffect。

    start / end: タイムラインの秒（数値）・アンカー名（文字列）・Cue（obj.end・say.at("語")・
      cue("名前") ± 秒）。解くのはタイムラインを解いた後（Object を @ で動かしても谷は動かない）。
      end=None は Object の終わりまで（曲を止める。back は使わない）。
    db: None は無音（倍率 0）。数値は 0 以下の dB（この間だけ下げる段。上げるのは avolume）。
    fade: start の手前で下げ終える秒（start の時点で db に着いている）。
    back: end から戻す秒。fade / back は 0〜3600 で、0 は 10ms のランプ。曲線は振幅の直線。
    いくつでも重ねられ、全体は各区間の倍率の最小（重なれば深い方）。曲の位置は下げている間も
    進む。avolume とは積で、duck_under と併用できる（音声チェーンの adelay の後に入る）。"""
    _require_when("mute", "start", start)
    if end is not None:
        _require_when("mute", "end", end)
    _require_number("mute", "fade", fade, 0, 3600)
    _require_number("mute", "back", back, 0, 3600)
    if db is not None:
        if isinstance(db, bool) or not isinstance(db, (int, float)):
            raise TypeError(f"mute: db は 0 以下の数値（dB）か None（無音）です: {db!r}")
        if not _math.isfinite(db):
            raise ValueError(
                f"mute: db に NaN / Infinity は使えません: {db!r}（無音は db=None）")
        if db > 0:
            raise ValueError(
                f"mute: db は 0 以下で指定してください: {db!r}"
                f"（音を上げるのは avolume。例: bgm <= avolume(1.5)）")
    if (isinstance(start, (int, float)) and isinstance(end, (int, float))
            and end <= start):
        raise ValueError(f"mute: end({end}) は start({start}) より後にしてください")
    return AudioEffect("mute", start=start, end=end, db=db, fade=fade, back=back)


# --- loop(crossfade=…, tail="auto") の減衰の始まりの測定 ---
# 0.5 秒ごとの RMS が全体の中央値より _LOOP_DECAY_DB 以上小さい窓を「減衰」とみなし、
# そうでない最後の窓の終わりを減衰の始まりとする（scriptvedit-projects の解説動画の
# エンジンで実測して決めた値。曲の最後のフェードアウト 2〜3 秒は本体より約 10dB 小さい）。
_LOOP_DECAY_RATE = 8000          # 測定用にデコードするサンプリング周波数（モノラル）
_LOOP_DECAY_WINDOW = 4000        # 窓のサンプル数（0.5 秒）
_LOOP_DECAY_DB = 6.0
# 測り方（デコードの引数・窓・閾値・判定）を変えたら上げる（測定結果 JSON の鍵に入る）
_LOOP_DECAY_VER = 1
_LOOP_DECAY_TIMEOUT = 600


def _loop_decay_path(path):
    """測定結果 JSON のキャッシュパス（素材の内容指紋と測り方から作る鍵）"""
    sigs = ["loop_decay", f"v={_LOOP_DECAY_VER}", _src_signature(path),
            f"rate={_LOOP_DECAY_RATE}", f"win={_LOOP_DECAY_WINDOW}",
            f"db={_LOOP_DECAY_DB!r}"]
    return os.path.join(_ARTIFACT_DIR, "loop_decay", f"{_sig_key(sigs)}.json")


def _read_loop_decay(path):
    """保存済みの測定結果を読む。無い・壊れている・形式違いなら None（測り直す）。"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    v = data.get("decay_start") if isinstance(data, dict) else None
    if (isinstance(v, bool) or not isinstance(v, (int, float))
            or not _math.isfinite(v) or v < 0):
        return None
    return float(v)


def _decay_start_from_pcm(samples):
    """s16 モノラル（_LOOP_DECAY_RATE）のサンプル列から減衰の始まり（秒）を求める。

    整数の二乗和で窓ごとの強さを比べるので、同じサンプル列なら環境によらず同じ値になる。
    窓が4つに満たない短い素材・全部が無音の素材は、素材の終わり（サンプル数 / 周波数）を返す。
    """
    win = _LOOP_DECAY_WINDOW
    n = len(samples) // win
    whole = len(samples) / _LOOP_DECAY_RATE
    if n < 4:
        return whole
    energy = [sum(x * x for x in samples[i * win:(i + 1) * win]) for i in range(n)]
    if not any(energy):
        return whole
    # 中央値（偶数個なら中の2つの平均）より _LOOP_DECAY_DB 小さい線。二乗和の比で比べる
    ordered = sorted(energy)
    mid = n // 2
    median = ordered[mid] if n % 2 else (ordered[mid - 1] + ordered[mid]) / 2
    floor = median * 10 ** (-_LOOP_DECAY_DB / 10)
    last = _builtins.max((i for i, en in enumerate(energy) if en >= floor), default=n - 1)
    return _builtins.min(whole, (last + 1) * win / _LOOP_DECAY_RATE)


def _measure_loop_decay(path):
    """素材の減衰の始まり（秒）を返す。結果は __cache__/artifacts/loop_decay/ に覚える。

    dry_run でも測る（text_image() が dry_run でも PNG を描くのと同じ扱い）。値は素材の
    内容だけで決まるので、測定済みか（キャッシュの有無）で main のコマンドは変わらない。
    再生成に素材の全編のデコードが要るので命中ガードを置く（書き込みは原子的、
    壊れた JSON は測り直す。loudness の測定結果 JSON と同じ扱い。CLAUDE.md §5）。
    """
    if not os.path.isfile(path):
        raise FileNotFoundError(
            f"loop(crossfade=…, tail='auto'): 減衰を測る素材がありません: {path}")
    cache_path = _loop_decay_path(path)
    cached = _read_loop_decay(cache_path)
    if cached is not None:
        return cached
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-vn",
           "-ac", "1", "-ar", str(_LOOP_DECAY_RATE), "-f", "s16le", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=_LOOP_DECAY_TIMEOUT)
    except FileNotFoundError as e:
        raise RuntimeError("ffmpeg が見つかりません。PATH を確認してください") from e
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"loop(crossfade=…, tail='auto'): 減衰を測るためのデコードに失敗しました: "
            f"{path}\n{err}")
    raw = proc.stdout
    samples = _array.array("h")
    samples.frombytes(raw[:len(raw) // 2 * 2])
    if _sys.byteorder != "little":
        samples.byteswap()
    value = _decay_start_from_pcm(samples)
    _atomic_write_text(cache_path, json.dumps(
        {"decay_start": value, "samples": len(samples)}, ensure_ascii=False) + "\n")
    return value


def _probe_audio_length(path):
    """音声/動画の長さを取得（取得不能時はNone）"""
    proj = current_project()
    if proj is not None:
        info = proj._probe_media(path)
        if info:
            # 動画コンテナは映像の方が長いことがある。自動設定した
            # audio_sequence.duration が実際の連結音声より伸びないよう、
            # 音声ストリーム尺を優先する。
            return info.get("audio_duration") or info.get("duration")
    return None


def _validate_audio_source(func, path):
    if not isinstance(path, str):
        raise TypeError(f"{func}: ソースはパス文字列で指定してください: {path!r}")
    if not os.path.exists(path):
        raise FileNotFoundError(f"{func}: 音声ファイルが見つかりません: {path}")
    media_type = _detect_media_type(path)
    if media_type not in ("audio", "video"):
        raise ValueError(f"{func}: 音声(または動画音声)のみ指定できます: {path}")
    if media_type == "video" and current_project() is not None:
        info = current_project()._probe_media(path)
        if info is not None and not info.get("has_audio", False):
            raise ValueError(
                f"{func}: 動画に音声ストリームがありません: {path}")


def audio_sequence(*objs, crossfade=1.0):
    """複数の音声を acrossfade で連結した1つの音声Objectを生成（キャッシュ生成物）。

    objs は音声Object、Narration、または音声パス文字列（2つ以上）。
    Narrationを渡すと字幕もcrossfade込みの相対時刻へ配置し、返却Objectを
    数値時刻へ ``@`` した際に字幕も一緒に移動する。"""
    if len(objs) < 2:
        raise ValueError("audio_sequence: 2つ以上の音声を指定してください")
    _require_number("audio_sequence", "crossfade", crossfade, 0.01, None)
    proj = current_project()
    sources = []
    input_volumes = []
    linked_subtitles = []
    linked_audio = []  # 入力ごとの音声 Object（パス文字列の入力は None）
    consumed = []  # 全検証を通過してからまとめて消費する（途中失敗で Project を壊さない）
    for o in objs:
        narration = o if isinstance(o, Narration) else None
        if narration is not None:
            o = narration.audio
        if isinstance(o, Object):
            if o.media_type != "audio":
                raise ValueError(
                    f"audio_sequence: 音声Objectのみ連結できます: {o.source}")
            if o.transforms or o.effects:
                raise ValueError(
                    f"audio_sequence: '{o.source}' に Effect が適用されています。\n"
                    f"連結時は素のObjectを渡し、効果は連結後の生成Objectに付けてください"
                    f"（例: seq <= avolume(0.5)）。")
            input_volume = 1.0
            if o.audio_effects:
                # narrate(volume=...) は voice() が音声Objectへ avolume(Const) を
                # 付けて表現する。Narrationを直接受け取る公開APIなのに、この標準
                # オプションまで「加工済み」として拒否しないよう、定数音量だけを
                # 連結前の各入力へ移植する。それ以外は従来どおり明示拒否する。
                if narration is None or any(
                        effect.name != "avolume" for effect in o.audio_effects):
                    raise ValueError(
                        f"audio_sequence: '{o.source}' に AudioEffect が適用されています。\n"
                        f"Narrationの volume 以外の効果は連結後の生成Objectに付けてください"
                        f"（例: seq <= avolume(0.5)）。")
                for effect in o.audio_effects:
                    value = getattr(effect.params.get("value"), "value", None)
                    if (isinstance(value, bool)
                            or not isinstance(value, (int, float))):
                        raise ValueError(
                            "audio_sequence: Narrationの volume は定数値のみ連結できます。"
                            "動的な音量効果は連結後の生成Objectに付けてください。")
                    try:
                        value = float(value)
                    except (OverflowError, TypeError, ValueError):
                        value = float("inf")
                    if not _math.isfinite(value):
                        raise ValueError(
                            "audio_sequence: Narrationの volume は有限値で指定してください。")
                    input_volume *= value
                    if not _math.isfinite(input_volume):
                        raise ValueError(
                            "audio_sequence: Narrationの volume の積が大きすぎます。"
                            "連結後の生成Objectで音量を調整してください。")
            sources.append(o.source)
            input_volumes.append(input_volume)
            linked_subtitles.append(
                narration.subtitle if narration is not None else None)
            linked_audio.append(o)
            if proj is not None and o in proj.objects:
                consumed.append(o)
        elif isinstance(o, str):
            _validate_audio_source("audio_sequence", o)
            sources.append(o)
            input_volumes.append(1.0)
            linked_subtitles.append(None)
            linked_audio.append(None)
        else:
            raise TypeError(
                "audio_sequence: Narration、音声Object、またはパス文字列のみ: "
                f"{type(o)}")
    n = len(sources)
    lengths = [_probe_audio_length(s) or 5.0 for s in sources]
    # acrossfade は各入力が crossfade 以上の長さを要する。
    # 素材長 < crossfade だと total が 0/負値になり後続配置が破綻するため拒否。
    for s, ln in zip(sources, lengths):
        if ln < crossfade:
            raise ValueError(
                f"audio_sequence: 素材長({ln:.3f}s)が crossfade({crossfade}s)未満です: {s}\n"
                f"crossfade を短くするか、より長い素材を指定してください。")
    total = sum(lengths) - crossfade * (n - 1)

    # 全入力の検証が済んだのでここで初めてタイムラインから除外する（原子的な消費）
    for o in consumed:
        proj.objects.remove(o)

    sigs = ["audio_sequence"]
    sigs.extend(_src_signature(source) for source in sources)
    # 音量1.0だけの従来ケースは既存キャッシュ鍵を維持する。入力ごとの音量が
    # 実際に出力へ影響する場合だけ追加署名を入れ、異なる音量同士を分離する。
    if any(volume != 1.0 for volume in input_volumes):
        sigs.append(
            "input_volumes=" + ",".join(repr(volume) for volume in input_volumes))
    # 入力形式の統一（下の aformat）は出力の中身を変えるので鍵にも入れる。
    # 入れないと、統一前に焼いた（先頭入力の形式に潰れた）旧キャッシュが
    # 命中し続けて直らない。
    sigs.extend([f"cf={crossfade}", f"afmt={_MIX_AUDIO_FORMAT}",
                 f"ev={_ENGINE_VER}"])
    key = _sig_key(sigs)
    cache_path = os.path.join(_ARTIFACT_DIR, "aseq", f"{key}.m4a")

    cmd = ["ffmpeg", "-y"]
    for s in sources:
        cmd.extend(["-i", s])
    parts = []
    input_refs = []
    for i, volume in enumerate(input_volumes):
        # 形式の統一（48kHz・ステレオ・fltp）: acrossfade の出力形式も先頭入力に
        # 従うため、揃えずに連結するとモノラル 24kHz の TTS が先頭に来ただけで
        # 後続のステレオ BGM まで 24kHz・L/R 平均に潰れる（_MIX_AUDIO_FORMAT 参照）
        chain = [f"volume={volume!r}"] if volume != 1.0 else []
        chain.append(_MIX_AUDIO_FORMAT)
        out = f"[af{i}]"
        parts.append(f"[{i}:a]{','.join(chain)}{out}")
        input_refs.append(out)
    cur = input_refs[0]
    for i in range(1, n):
        out = f"[axf{i}]"
        parts.append(f"{cur}{input_refs[i]}acrossfade=d={crossfade}{out}")
        cur = out
    cmd.extend(["-filter_complex", ";".join(parts), "-map", cur,
                "-c:a", "aac", "-b:a", "192k", cache_path])
    obj = _finalize_generated_object(cache_path, cmd, list(sources), total)
    # 尺は全入力のプローブ時に確定済み。time(total) を要求せず
    # そのままタイムラインの総尺と進行に反映する。
    obj.duration = total
    # Narration字幕は入力audioがタイムラインから消費されても順次時刻を
    # 失わないよう、連結後Objectからの相対offsetへ固定する。
    offset = 0.0
    for subtitle, audio_in, length in zip(linked_subtitles, linked_audio, lengths):
        if subtitle is not None:
            # 絶対時刻へ固定せず、sequenceの実開始（順次/@/アンカー解決後）
            # からの相対配置としてProject resolverへ渡す。
            # 連結の記録はこの字幕側の (_timeline_owner, _timeline_offset) が
            # 単一の正（Project._resolve_anchors が読む）。生成Object側に
            # 一覧を持たせても読み手がいないので持たせない。
            subtitle._timeline_owner = obj
            subtitle._timeline_offset = offset
            subtitle._fixed_start = None
            subtitle._start_after = None
            subtitle._advance = False
        if audio_in is not None and any(c is audio_in for c in consumed):
            # 消費した音声には、連結の中の位置を Cue 専用の控え（_sequence_slot）に置く。
            # タイムラインには載らない（尺の計算・フィルタには出ない）が、その音声を持ち主に
            # する Cue（say.start・say.at("語")）を timeline._abs_seconds が連結の開始 +
            # offset で解く。配置の控え（字幕の _timeline_owner）とは分ける: 消費した音声を
            # time()・@ でタイムラインへ戻したとき、戻した位置に置く（_ensure_registered が外す）
            audio_in._sequence_slot = (obj, offset)
        offset += length - crossfade
    return obj


def sfx(source, at, *, volume=1.0):
    """同一音源を複数時刻(at)に配置した1つの音声Objectを生成（adelay+amix合成）。

    at は秒のリスト、または数値1つ（`at=2.5` は `at=[2.5]` と同じ）。
    生成Objectは開始0でタイムラインに配置する想定。"""
    _validate_audio_source("sfx", source)
    # 数値1つは1要素のリストとして扱う（describe の例 `sfx(..., at=2.5)` の形）。
    # bool は int の派生だが時刻ではないので、ここでは包まず下の検証で弾く
    if isinstance(at, (int, float)) and not isinstance(at, bool):
        at = [at]
    if not isinstance(at, (list, tuple)) or len(at) == 0:
        raise ValueError(
            "sfx: at には配置時刻(秒)を数値1つ、または数値のリストで指定してください"
            f"（例: at=2.5 / at=[0.5, 1.5]）: {at!r}")
    for t in at:
        _require_number("sfx", "at要素", t, 0, None)
    _require_number("sfx", "volume", volume, 0, None)
    srclen = _probe_audio_length(source) or 5.0
    times = list(at)
    n = len(times)
    total = _builtins.max(times) + srclen

    sigs = ["sfx", _src_signature(source),
            "at=" + ",".join(str(t) for t in times),
            f"vol={volume}", f"ev={_ENGINE_VER}"]
    key = _sig_key(sigs)
    cache_path = os.path.join(_ARTIFACT_DIR, "sfx", f"{key}.m4a")

    parts = ["[0:a]asplit=" + str(n) + "".join(f"[s{i}]" for i in range(n))]
    delayed = []
    for i, t in enumerate(times):
        ms = int(t * 1000)
        if ms > 0:
            parts.append(f"[s{i}]adelay={ms}:all=1[d{i}]")
        else:
            parts.append(f"[s{i}]anull[d{i}]")
        delayed.append(f"[d{i}]")
    mix_in = "".join(delayed)
    tail = f",volume={volume}" if volume != 1.0 else ""
    if n == 1:
        parts.append(f"{mix_in}anull{tail}[a]")
    else:
        parts.append(f"{mix_in}amix=inputs={n}:normalize=0{tail}[a]")
    cmd = ["ffmpeg", "-y", "-i", source,
           "-filter_complex", ";".join(parts), "-map", "[a]",
           "-c:a", "aac", "-b:a", "192k", "-t", str(total), cache_path]
    obj = _finalize_generated_object(cache_path, cmd, [source], total)
    # 実際に鳴る区間（p.audit() の重なり判定が [0, total] ではなくこちらを使う）
    obj._sfx_hits = tuple((t, t + srclen) for t in times)
    return obj


def voice(text, *, backend=None, speaker=None, speed=1.0, pitch=0.0, volume=1.0,
          **tts_kwargs):
    """scriptvedit.tts で text を音声合成し、その wav を素材とする音声Objectを返す。

    backend: "voicevox"（キャラボイス・オフライン。要エンジン起動）/
             "edge"（pip install edge-tts。導入が楽・オンライン必須）/
             "sapi"（Windows標準・追加導入不要）。
             None なら自動選択（環境変数 SCRIPTVEDIT_TTS_BACKEND →
             VOICEVOX 起動中なら voicevox → 無ければ edge）。
    speaker: バックエンドごとに解釈が違う（voicevox: 数値ID / edge: 音声名
             （例 "ja-JP-NanamiNeural"） / sapi: 音声名）。None で各既定。

    duration は tts_duration による実長を自動設定するため、字幕・タイムラインと
    自然に同期する。scriptvedit.tts が使えない/バックエンド未使用可なら親切なエラーを投げる。

    使用例:
        v = voice("こんにちは、世界", speaker=3)                       # VOICEVOX
        v = voice("こんにちは、世界", backend="edge")                  # edge-tts
        v.show(v.duration)
    """
    try:
        # 属性参照(`from scriptvedit import tts`)ではなくモジュール直接 import。
        # プラグインがパッケージ名前空間へ同名を注入していても影響を受けない。
        _tts_mod = _import_module("scriptvedit.tts")
    except ImportError as e:
        raise ImportError(
            "voice() に必要な scriptvedit.tts が読み込めません。"
            "`pip install -e .[all]` で再インストールしてください。") from e
    wav = _tts_mod.tts(text, backend=backend, speaker=speaker, speed=speed,
                     pitch=pitch, **tts_kwargs)
    dur = _tts_mod.tts_duration(wav)
    obj = Object(wav)
    obj.duration = dur
    if volume != 1.0:
        _require_number("voice", "volume", volume, 0, None)
        obj.audio_effects.append(avolume(volume))
    return obj


class Narration:
    """narrate() の返値。(audio, subtitle) としてタプルアンパック可能な軽量ラッパー。

    audio:    音声Object（voice()相当。durationはTTS実長）
    subtitle: 字幕Object（subtitle=False指定時はNone）
    duration: 音声の実長（秒）のショートカットプロパティ
    start / end / at(秒) / at("語"): 語りの時刻（Cue。持ち主はどれも audio）
    """
    __slots__ = ("audio", "subtitle", "_tts", "_marks")

    def __init__(self, audio, subtitle):
        self.audio = audio
        self.subtitle = subtitle
        # narrate() が置く合成の控え {"text": 文, "backend": 明示の backend,
        # "kwargs": speaker・speed・pitch と **tts_kwargs}。say.at("語") が tts_marks() へ渡す
        self._tts = None
        self._marks = None   # tts_marks() の結果（同じ語りで何度引いても1回だけ計算する）

    @property
    def start(self):
        """語りの頭の時刻（Cue。持ち主は audio）"""
        return self.audio.start

    @property
    def end(self):
        """語りの終わりの時刻（Cue。持ち主は audio。頭 + 音声の尺）"""
        return self.audio.end

    def at(self, when, nth=0):
        """語りの頭から when 秒（数値）、または語 when（文字列）が読まれ始める時刻（Cue）。

        語は narrate() の文の中の語（readings で読み替える前の文で引く）。nth は同じ語の
        何個目か（0 が最初）。say.at("語") は say.audio.at(tts_marks(同じ引数).time_of("語"))
        の糖衣で、narrate(..., backend="voicevox") と明示したときだけ使える（明示が無いと
        自動選択がエンジンの有無で変わり、同じ台本でも語の時刻が変わりうるため ValueError）。
        語の時刻は wav と同じ鍵の控え（marks.json）から読み、控えが無くエンジンにも
        届かなければ tts() と同じ ConnectionError。切り出し・速度・ループなど時間を変える op を
        付けた音声では、タイムラインを解くときに ValueError。精度が近似（漢字の途中など）の語は
        p.audit() の info cue-approx で知らせる。
        """
        if not isinstance(when, str):
            if nth != 0:
                raise ValueError(
                    f"say.at: nth は語（文字列）を引くときだけ指定できます: nth={nth!r}")
            return self.audio.at(when)
        return self._word_cue(when, nth)

    def _word_cue(self, word, nth):
        """say.at("語") の本体（語の Cue を作り、Project の一覧に控える）"""
        info = self._tts
        backend = None if info is None else info.get("backend")
        if backend is None or str(backend).lower() != "voicevox":
            raise ValueError(
                f"say.at({word!r}): 語の時刻を引けるのは narrate(..., backend=\"voicevox\") と"
                f"明示した語りだけです（backend={backend!r}）。backend を省くと自動選択が"
                f"エンジンの有無で変わり、同じ台本でも語の時刻が変わりうるためです。"
                f"backend=\"voicevox\" を明示するか、say.at(秒) で秒を書いてください")
        marks = self._marks
        if marks is None:
            # 属性参照ではなくモジュール直接 import（名前空間注入の影響を受けない）
            _tts_mod = _import_module("scriptvedit.tts")
            marks = _tts_mod.tts_marks(info["text"], backend=backend, **info["kwargs"])
            self._marks = marks
        t = marks.time_of(word, nth)
        c = Cue(self.audio, "start", t)
        c._word = (word, nth, marks.precision_of(word, nth), str(info["text"]))
        proj = current_project()
        if proj is not None and getattr(proj, "_word_cues", None) is not None:
            proj._word_cues.append(c)
        return c

    def __iter__(self):
        yield self.audio
        yield self.subtitle

    def __repr__(self):
        return f"Narration(audio={self.audio!r}, subtitle={self.subtitle!r})"

    def __matmul__(self, at):
        """``narration @ t`` で音声と字幕を同じ時刻へ同期配置する。"""
        self.audio @ at
        if self.subtitle is not None:
            self.subtitle @ at
        return self

    @property
    def duration(self):
        return self.audio.duration


_SUBTITLE_NO_LINE_START = frozenset(
    "、。，．・：；？！ー―…‥ヽヾゝゞ々〃仝〆〇"
    "ぁぃぅぇぉっゃゅょゎゕゖァィゥェォッャュョヮヵヶ"
    "）〕］｝〉》」』】〙〗〟’”｠»)]},.!?:;%"
)
_SUBTITLE_NO_LINE_END = frozenset(
    "（〔［｛〈《「『【〘〖〝‘“｟«([{"
)


def _validate_subtitle_line_limit(name, value):
    """字幕の文字数/行数上限を正の整数へ正規化する。"""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(
            f"narrate: {name} は1以上の整数で指定してください: {value!r}")
    return value


def _wrap_subtitle_text(content, max_chars):
    """明示改行を保ち、日本語の行頭/行末禁則を避けながら固定文字数で折り返す。

    max_chars は表示幅の推測値ではなく、Unicode文字数（改行を除く）の上限。
    禁則を満たす分割点が上限内にない極端な記号列だけはハード分割する。
    """
    if max_chars is None:
        return content

    result = []
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    for paragraph in normalized.split("\n"):
        if not paragraph:
            result.append("")
            continue

        start = 0
        length = len(paragraph)
        while length - start > max_chars:
            hard_end = start + max_chars
            end = hard_end

            # 「次行が句読点」「現在行が開き括弧」で始終しない分割点を
            # 上限から後方へ探す。日本語本文は空白を持たないため、単語分割
            # ライブラリに依存せず決定的に処理する。
            while end > start + 1:
                starts_badly = paragraph[end] in _SUBTITLE_NO_LINE_START
                ends_badly = paragraph[end - 1] in _SUBTITLE_NO_LINE_END
                if not starts_badly and not ends_badly:
                    break
                end -= 1
            if end <= start or (
                    paragraph[end] in _SUBTITLE_NO_LINE_START
                    or paragraph[end - 1] in _SUBTITLE_NO_LINE_END):
                end = hard_end

            line = paragraph[start:end].rstrip()
            # 空白だけの区間でも進行を保証する。
            result.append(line if line else paragraph[start:end])
            start = end
            while start < length and paragraph[start].isspace():
                start += 1
        result.append(paragraph[start:])
    return "\n".join(result)


def _prepare_subtitle_text(text_content, *, subtitle_text=None,
                           subtitle_formatter=None,
                           subtitle_max_chars=None,
                           subtitle_max_lines=None):
    """narrate() の表示文を解決し、formatter→折り返し→行数検証を行う。"""
    max_chars = _validate_subtitle_line_limit(
        "subtitle_max_chars", subtitle_max_chars)
    max_lines = _validate_subtitle_line_limit(
        "subtitle_max_lines", subtitle_max_lines)
    if subtitle_text is not None and not isinstance(subtitle_text, str):
        raise TypeError(
            "narrate: subtitle_text は文字列またはNoneで指定してください: "
            f"{subtitle_text!r}")

    content = str(text_content) if subtitle_text is None else subtitle_text
    if subtitle_formatter is not None:
        if not callable(subtitle_formatter):
            raise TypeError(
                "narrate: subtitle_formatter は callable またはNoneを指定して"
                f"ください: {subtitle_formatter!r}")
        content = subtitle_formatter(content)
        if not isinstance(content, str):
            raise TypeError(
                "narrate: subtitle_formatter の戻り値は文字列が必要です: "
                f"{type(content).__name__}")

    content = _wrap_subtitle_text(content, max_chars)
    line_count = content.count("\n") + 1
    if max_lines is not None and line_count > max_lines:
        raise ValueError(
            "narrate: 字幕が subtitle_max_lines を超えました "
            f"({line_count}行 > {max_lines}行)。subtitle_textを短くするか、"
            "subtitle_max_chars/subtitle_max_linesを調整してください")
    return content


def _normalize_subtitle_safe_area(value):
    """字幕safe areaを(left, top, right, bottom)の比率マージンへ正規化する。

    数値は四辺共通、2要素は(horizontal, vertical)、4要素は
    (left, top, right, bottom) として扱う。
    """
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(
            f"narrate: subtitle_safe_area は比率の数値/タプルです: {value!r}")
    if isinstance(value, (int, float)):
        margins = (value, value, value, value)
    elif isinstance(value, (tuple, list)) and len(value) == 2:
        horizontal, vertical = value
        margins = (horizontal, vertical, horizontal, vertical)
    elif isinstance(value, (tuple, list)) and len(value) == 4:
        margins = tuple(value)
    else:
        raise ValueError(
            "narrate: subtitle_safe_area は数値、(horizontal, vertical)、"
            f"または(left, top, right, bottom)で指定してください: {value!r}")

    for margin in margins:
        if (isinstance(margin, bool) or not isinstance(margin, (int, float))
                or not _math.isfinite(margin) or margin < 0 or margin >= 1):
            raise ValueError(
                "narrate: subtitle_safe_area の各値は0以上1未満の有限数です: "
                f"{value!r}")
    left, top, right, bottom = (float(v) for v in margins)
    if left + right >= 1 or top + bottom >= 1:
        raise ValueError(
            "narrate: subtitle_safe_area の左右/上下マージン合計は1未満が"
            f"必要です: {value!r}")
    return left, top, right, bottom


def narrate(text_content, *, backend=None, speaker=None, speed=1.0, pitch=0.0,
            volume=1.0,
            subtitle=True, subtitle_text=None, subtitle_formatter=None,
            subtitle_max_chars=None, subtitle_max_lines=None,
            subtitle_safe_area=None, subtitle_style=None,
            x=0.5, y=0.9, size=36, color="white", font=None,
            box=True, box_color="black@0.6", box_border=10,
            border=0, border_color="black", shadow=(0, 0),
            shadow_color="black@0.6", alpha=1.0,
            anchor="center", **tts_kwargs):
    """TTSナレーション音声 + 同期字幕を1回の呼び出しで生成・配置する。

    voice()(scriptvedit.tts)でtext_contentを音声合成し、subtitle=Trueなら
    text()字幕Objectも生成する。subtitle_text で読み上げと異なる表示文を指定でき、
    subtitle_formatter は表示文を受け取って文字列を返すcallableとして、その後
    subtitle_max_charsによる日本語禁則対応の折り返しを行う。subtitle_max_linesを
    超えた場合は内容を黙って切らずValueErrorにする。字幕の表示窓は音声の実長に
    一致させ、両者は同じ開始時刻からタイムラインに配置される。
    複数回呼べば、音声の実長ぶんタイムラインが進むため順次配置される
    （字幕は各回の音声窓にだけ表示される）。

    x/y/size/color/font/box/box_color/box_border/border/border_color/
    shadow/shadow_color/alpha/anchor は text() と同じ意味の字幕スタイル引数
    （既定はナレーション向けに下部中央+半透明ボックス）。
    border=2 等の縁取りや shadow=(2, 2) の影は字幕の読みやすさ向上に有効。
    subtitle_style を渡すと、これらの既定値を辞書キー（同名）で個別に上書きできる
    （例: subtitle_style={"size": 44, "y": 0.85, "border": 2}）。
    subtitle_safe_area は画面比率の余白で、数値（四辺共通）、
    (horizontal, vertical)、(left, top, right, bottom)を受け付ける。指定時は
    drawtextが実測する文字矩形が余白領域以下なら、その位置を領域内へクランプする
    （長文はsubtitle_max_chars/max_linesも併用。subtitle_styleのsafe_areaで上書き可）。
    backend/speaker/volume/pitch/**tts_kwargs は voice() と同じ意味で音声側にのみ作用する
    （backend: "voicevox"/"edge"/"sapi"。None で自動選択）。

    戻り値: Narration(audio, subtitle) （タプルとして (a, t) = narrate(...) も可）。
    n.start / n.end / n.at(秒) / n.at("語", nth=0) は語りの時刻（Cue。@・until・
    anchor(名前, at=) などに渡す）。語は backend="voicevox" を明示したときだけ引ける。
    scriptvedit.tts が使えない/バックエンド未使用可時のエラーはvoice()同様に透過する。

    使用例:
        n = narrate("こんにちは、世界", speaker=3)                # VOICEVOX
        n = narrate("こんにちは、世界", backend="edge")           # edge-tts
        # n.audio / n.subtitle、または audio, sub = narrate(...)
    """
    subtitle_content = None
    st = None
    safe_area = None
    if subtitle:
        # 外部TTSを呼ぶ前に新規字幕オプションを検証し、入力ミスで合成コストを
        # 発生させない。formatterも表示文にだけ作用し、読み上げ文は変えない。
        subtitle_content = _prepare_subtitle_text(
            text_content, subtitle_text=subtitle_text,
            subtitle_formatter=subtitle_formatter,
            subtitle_max_chars=subtitle_max_chars,
            subtitle_max_lines=subtitle_max_lines)
        st = dict(subtitle_style or {})
        safe_area = _normalize_subtitle_safe_area(
            st.get("safe_area", subtitle_safe_area))

    try:
        # 属性参照ではなくモジュール直接 import（名前空間注入の影響を受けない）
        _tts_mod = _import_module("scriptvedit.tts")
    except ImportError as e:
        raise ImportError(
            "narrate() に必要な scriptvedit.tts が読み込めません。"
            "`pip install -e .[all]` で再インストールしてください。") from e
    wav = _tts_mod.tts(text_content, backend=backend, speaker=speaker, speed=speed,
                     pitch=pitch, **tts_kwargs)
    dur = _tts_mod.tts_duration(wav)
    # dur<=0（空テキスト等）だと show(0) で current_time が進まず
    # 連続 narrate が同じ開始点に重なるため明示エラーにする。
    if dur <= 0:
        raise ValueError(
            f"narrate: 合成音声の長さが0以下でした（dur={dur}）。"
            f"text_content が空でないか確認してください: {text_content!r}")

    text_obj = None
    if subtitle:
        text_obj = text(
            subtitle_content,
            x=st.get("x", x), y=st.get("y", y), size=st.get("size", size),
            color=st.get("color", color), font=st.get("font", font),
            box=st.get("box", box), box_color=st.get("box_color", box_color),
            box_border=st.get("box_border", box_border),
            border=st.get("border", border),
            border_color=st.get("border_color", border_color),
            shadow=st.get("shadow", shadow),
            shadow_color=st.get("shadow_color", shadow_color),
            alpha=st.get("alpha", alpha), anchor=st.get("anchor", anchor))
        if safe_area is not None:
            # text()の一般APIと既存キャッシュ署名を変えず、narrate字幕だけに
            # 描画時のsafe-areaクランプを付加する。
            text_obj._text_spec["safe_area"] = safe_area
            # text()生成後に追加した描画条件も合成sourceへ含め、checkpoint等が
            # safe_area違いの字幕を同一素材として再利用しないようにする。
            text_obj.source = _text_synthetic_source(
                f"{text_obj.source}|safe_area={safe_area!r}")
            text_obj._text_spec["synthetic_source"] = text_obj.source
        # 読み上げる字の印（p.audit() の字の項目が読む。合成ソースの ID には入れない）
        text_obj._text_spec["spoken"] = True
        # current_timeを進めず音声と同じ開始点に配置（音声側で進行させる）
        text_obj.show(dur)

    # text_objより後にaudio_objをobjects列へ追加することで、
    # 「同じ開始時刻→音声側だけがタイムラインを進める」順序を保証する
    audio_obj = Object(wav)
    audio_obj.duration = dur
    if volume != 1.0:
        _require_number("narrate", "volume", volume, 0, None)
        audio_obj.audio_effects.append(avolume(volume))

    narration = Narration(audio_obj, text_obj)
    # 語の時刻（say.at("語")）を tts_marks() で引くための控え（合成と同じ引数）
    narration._tts = {"text": text_content, "backend": backend,
                      "kwargs": dict(speaker=speaker, speed=speed, pitch=pitch,
                                     **tts_kwargs)}
    return narration


def audio_viz(source, *, kind="waves", color="white", size=None, duration=None):
    """音声を showwaves/showspectrum/showcqt で可視化した映像Objectを生成（キャッシュ生成物）。

    kind: 'waves' | 'spectrum' | 'cqt'。
    color は kind='waves' の描画色にのみ作用する（spectrum/cqt 側のフィルタは
    ffmpeg カラーを受け取る色指定を持たないため、指定しても出力は変わらない）。"""
    _validate_audio_source("audio_viz", source)
    color = _validate_ffmpeg_color("audio_viz", color)
    if kind not in _AUDIO_VIZ_KINDS:
        hint = _suggest_hint(str(kind), _AUDIO_VIZ_KINDS)
        raise ValueError(
            f"audio_viz: kind は "
            f"{'/'.join(repr(k) for k in _AUDIO_VIZ_KINDS)} "
            f"のいずれかです: {kind!r}{hint}")
    proj = current_project()
    fps = proj.fps if proj else 30
    dur = duration or _probe_audio_length(source) or 5.0
    if size is not None:
        if not isinstance(size, (tuple, list)) or len(size) != 2:
            raise ValueError(f"audio_viz: size は (w, h) タプル: {size!r}")
        w, h = int(size[0]), int(size[1])
    elif kind == "waves":
        w, h = (proj.width if proj else 1280), 240
    else:
        w, h = (proj.width if proj else 1280), (proj.height if proj else 720)

    if kind == "waves":
        viz = f"showwaves=s={w}x{h}:mode=cline:rate={fps}:colors={color}"
    elif kind == "spectrum":
        viz = f"showspectrum=s={w}x{h}:slide=scroll:fps={fps}"
    else:
        viz = f"showcqt=s={w}x{h}:fps={fps}"

    # color を鍵へ混ぜるのは、実際に出力へ現れる waves のときだけ。
    # showspectrum の color はカラーマップ名の列挙（channel/intensity/rainbow…）、
    # showcqt は cscheme（6係数の文字列）しか持たず、どちらも 'white' や
    # '#ff0000@0.5' 形式の ffmpeg カラーを受け取れない（FFmpeg 8.1 の
    # `-h filter=showspectrum` / `showcqt` で実測）。反映しようがない値を
    # 鍵に入れると、同一出力なのにキャッシュだけ分裂する（cache.py の方針違反）。
    sigs = ["audio_viz", _src_signature(source), f"kind={kind}"]
    if kind == "waves":
        sigs.append(f"color={color}")
    sigs.extend([f"size={w}x{h}", f"fps={fps}", f"dur={dur}",
                 f"ev={_ENGINE_VER}"])
    key = _sig_key(sigs)
    cache_path = os.path.join(_ARTIFACT_DIR, "aviz", f"{key}.mkv")

    cmd = ["ffmpeg", "-y", "-i", source,
           "-filter_complex", f"[0:a]{viz}[v]", "-map", "[v]",
           "-c:v", "ffv1", "-level", "3", "-pix_fmt", "yuv420p",
           "-t", str(dur), cache_path]
    return _finalize_generated_object(cache_path, cmd, [source], dur, dims=(w, h))


def beat_sync(audio_source, *, min_bpm=60, max_bpm=200):
    """scriptvedit.beat(numpy/scipyのみのビート検出)をDSLに統合し、拍時刻を返す。

    audio_source: 音声/動画ファイルパス（scriptvedit.beat がffmpegでデコードする）
    min_bpm/max_bpm: scriptvedit.beat.detect_beats に渡すテンポ探索範囲

    戻り値: {"bpm": float, "beats": [秒,...], "onsets": [秒,...], "duration": float}
    （detect_beats() と同じ形式。そのまま snap_times()/beats_to_keyframes()
    に渡せる）

    解析結果は audio_source のFFP + min_bpm/max_bpm をキーに
    __cache__/artifacts/beats/ へJSONキャッシュし、同じ入力の再解析を避ける。
    numpy/scipy が無い場合は導入方法を含む日本語エラーにする。
    """
    if not isinstance(audio_source, str):
        raise TypeError(
            f"beat_sync: audio_source はパス文字列で指定してください: {audio_source!r}")
    if not os.path.exists(audio_source):
        raise FileNotFoundError(
            f"beat_sync: 音声/動画ファイルが見つかりません: {audio_source}")
    try:
        # 属性参照ではなくモジュール直接 import（名前空間注入の影響を受けない）
        _beat_mod = _import_module("scriptvedit.beat")
    except ImportError as e:
        raise ImportError(
            "beat_sync() には numpy/scipy が必要です。\n"
            "`pip install numpy scipy`（または `pip install scriptvedit[beat]`）"
            "を実行してください。"
            f"(元エラー: {e})") from e

    sig = _src_signature(audio_source)
    key_str = (f"{sig}||min_bpm={min_bpm}||max_bpm={max_bpm}||ev={_ENGINE_VER}")
    key = hashlib.sha256(key_str.encode("utf-8")).hexdigest()[:16]
    cache_path = os.path.join(_ARTIFACT_DIR, "beats", f"{key}.json")
    if os.path.exists(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            # 破損キャッシュは無視して再解析（self-heal）
            pass

    try:
        result = _beat_mod.detect_beats(
            audio_source, min_bpm=min_bpm, max_bpm=max_bpm)
    except RuntimeError:
        raise
    except Exception as e:
        raise RuntimeError(f"beat_sync: ビート検出に失敗しました: {e}") from e

    # 原子的書き込み（一時パスは pid + 乱数でユニーク化 → os.replace で確定。
    # 並列実行での衝突・書きかけの残留を防ぐ）
    _atomic_write_text(cache_path, json.dumps(result, ensure_ascii=False))
    return result
