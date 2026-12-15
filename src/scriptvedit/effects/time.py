# -*- coding: utf-8 -*-

# --- scriptvedit 内モジュール（循環しないので先頭で import する）---
from scriptvedit.objects import Effect
from scriptvedit.validate import _require_number


# --- 時間操作Effect（映像・live） ---

def speed(factor):
    """再生速度Effect（setpts=PTS/factor）。実効尺は 元尺/factor になる。

    尺の変化は length()/duration の自動決定に反映される。

    音声付き動画には <= 適用時に対応する atempo が自動適用される
    （atempo有効範囲0.5〜100を超える場合は多段に自動分解）。
    live Effect（チェックポイントベイク対象外。ベイク済みソースに毎レンダ適用）。
    """
    _require_number("speed", "factor", factor, 0.01, 100.0)
    return Effect("speed", factor=float(factor))


def reverse():
    """逆再生Effect（reverseフィルタ）。

    注意: 全フレームをメモリに保持するため、実効尺が30秒を超える素材には
    使用できません（明示エラー）。長い素材は trim() で短くしてから適用すること。
    音声は反転されません（必要なら adelete() で除外するか別素材を用意）。
    live Effect（チェックポイントベイク対象外）。
    """
    return Effect("reverse")


def freeze_frame(at, dur):
    """フリーズフレームEffect: 時刻 at のフレームで dur 秒だけ静止させる。

    静止のあとは続きを再生する（トータル尺は +dur。length() に反映される）。

    trim 3分割 + loop + concat のチェーン内サブグラフで実装。
    音声は変化しません（音声も止めたい場合は別途編集）。
    live Effect（チェックポイントベイク対象外）。
    """
    _require_number("freeze_frame", "at", at, 0.0, None)
    _require_number("freeze_frame", "dur", dur, 0.01, None)
    # Effect.params のキーは duration のまま（鍵とフィルタの組み立て・尺の計算が読む）
    return Effect("freeze_frame", at=float(at), duration=float(dur))
