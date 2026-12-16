# -*- coding: utf-8 -*-

import os
import sys
import difflib as _difflib


# --- media_type判定 ---

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".gif"}
_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
_WEB_EXTS = {".html", ".htm"}


def _detect_media_type(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in _IMAGE_EXTS:
        return "image"
    if ext in _VIDEO_EXTS:
        return "video"
    if ext in _AUDIO_EXTS:
        return "audio"
    if ext in _WEB_EXTS:
        return "web"
    return "image"  # フォールバック


# --- configure許可キー ---

_CONFIGURE_KEYS = {"width", "height", "fps", "duration", "background_color",
                   "preset", "encoder", "parallel", "draft_web_fps", "audit"}

# 出力プリセット: name -> (width, height, fps)
_PRESETS = {
    "shorts": (1080, 1920, 30),
    "reel":   (1080, 1920, 30),
    "reels":  (1080, 1920, 30),
    "tiktok": (1080, 1920, 30),
    "vertical": (1080, 1920, 30),
    "square": (1080, 1080, 30),
    "hd":     (1920, 1080, 30),
    "fhd":    (1920, 1080, 30),
    "1080p":  (1920, 1080, 30),
    "720p":   (1280, 720, 30),
    "2k":     (2560, 1440, 30),
    "4k":     (3840, 2160, 30),
}

# エンコーダ名 -> {cv: -c:v の値, args: 追加エンコード引数, draft: ドラフト用引数}
_ENCODER_MAP = {
    # libx264 の既定は追加引数なし（従来の出力・スナップショットと一致させる）
    "libx264":    {"cv": "libx264", "args": [],
                   "draft": ["-preset", "ultrafast", "-crf", "28"]},
    "nvenc":      {"cv": "h264_nvenc", "args": ["-preset", "p5", "-cq", "23"],
                   "draft": ["-preset", "p1", "-cq", "30"]},
    "hevc_nvenc": {"cv": "hevc_nvenc", "args": ["-preset", "p5", "-cq", "25"],
                   "draft": ["-preset", "p1", "-cq", "32"]},
    "qsv":        {"cv": "h264_qsv", "args": ["-global_quality", "23"],
                   "draft": ["-global_quality", "32"]},
    "hevc":       {"cv": "libx265", "args": ["-preset", "medium", "-crf", "24"],
                   "draft": ["-preset", "ultrafast", "-crf", "30"]},
}

# 生成した中間ファイル数のカウンタ（render統計用）。0 へはリセットしない:
# render() は開始時の値を控えて終了時の増分を数える（ネストした render
# （from_project）が同じカウンタを共有するため。project.py の render 参照）
_GEN_COUNTER = [0]
# _GEN_COUNTER の並列更新保護（並列レイヤー生成での過少計上を防ぐ）
import threading as _threading
_GEN_COUNTER_LOCK = _threading.Lock()

# ffmpeg 利用可能エンコーダ集合のキャッシュ（None=未取得）
_AVAILABLE_ENCODERS = [None]


def _suggest_hint(name, candidates, prefix="\nもしかして: "):
    """未知の名前に対し近い候補を difflib で探し、'もしかして: X?' を返す。
    候補が無ければ空文字列。エラーメッセージ末尾に連結して使う。"""
    try:
        matches = _difflib.get_close_matches(
            str(name), [str(c) for c in candidates], n=3, cutoff=0.6)
    except Exception:
        matches = []
    if not matches:
        return ""
    return f"{prefix}{', '.join(matches)}?"


_CACHE_DIR = "__cache__"
_ARTIFACT_DIR = os.path.join(_CACHE_DIR, "artifacts")
_ENGINE_VER = "8"

# --- 中間ベイク(FFV1 .mkv)のピクセル形式 -------------------------------------
# checkpoint / compute / morph / particle / xfade の中間物はすべてこの形式で焼く。
#
# bgra であって yuva444p でないのは実測に基づく。FFV1 自体は可逆だが、
# yuva444p は RGBA→YUV の行列変換を挟むため往復がビット完全にならない:
#   - 実測(640x360・高彩度の細字＋半透明グラデ＋ノイズ): yuva444p は
#     不透明部PSNR 54.92dB / RGB最大誤差 2 / alpha不一致 20,064px。
#     bgra は PSNR=inf・最大誤差0・alpha不一致0（完全にビット完全）。
#   - colorspace/color_range を明示しても往復はビット完全にならない。生成側と
#     再利用側が colorspace 未タグのまま別々に BT.601/709 を推定して食い違うため。
# bgra はチャンネル並べ替えのみで色変換が無い。中間物は多段（morph→checkpoint→
# 本レンダ）で積み上がるため、ここでの微小な色ずれ・alpha ずれが累積する。
# 代償は中間ファイルの肥大（実測 +12.7%）だが、中間物は最終出力に残らない。
#
# 注: xfade は bgra を直接扱えず gbrap（プレーナRGBA）へ自動変換されるが、
# どちらも8bit RGB フルレンジのため詰め替えのみで劣化しない（YUVは経由しない）。
_BAKE_PIX_FMT = "bgra"

# 中間ベイクのピクセル形式世代。_BAKE_PIX_FMT を変えたら上げる。
# （_ENGINE_VER を上げると layer/web/audio を含む全キャッシュが飛ぶため、
#   ベイク系のキャッシュ鍵だけを無効化する。morph/particle は
#   _MORPH_RENDER_VER 側で無効化する）
_BAKE_PIXFMT_VER = "1"

_BAKEABLE_EFFECTS = {"scale", "fade", "trim", "morph_to", "rotate_to", "wipe", "color_shift",
                     "chroma_key", "vignette", "pixelize", "glow", "lut", "glitch",
                     "perspective_warp", "lens", "drop_shadow", "outline",
                     "explode_to", "assemble_from", "fly_to",
                     "mask", "mask_wipe", "opacity", "rounded", "tint"}

# 終端フレーム生成Effect（bakeable末尾に1つだけ・映像を生成する）
_TERMINAL_FRAME_EFFECTS = {"morph_to", "explode_to", "assemble_from", "fly_to"}

# fly_to（morph_flight.py）の選択肢。実装（effects/terminal.py の検証・
# morph_flight.py の分岐）と manifest の choices が同じ集合を見るように一本化する
# （_AUDIO_VIZ_KINDS と同じ方式）。
#   match      … 粒の対応の付け方。ot=スライスした最適輸送（移動の総量が小さい・
#                道すじが交差しにくい）/ angle=重心まわりの角度の順 / random=無作為
#   stagger_by … 粒が出発する順番。x / y=横 / 縦の並びで進む向きの先頭から /
#                distance=遠くへ行く粒から / random=無作為
#   color_path … 粒の色の通り道（morph.py の mix_oklab）。oklab=直線 / oklch=色相を回す
_FLY_MATCH_MODES = ("ot", "angle", "random")
_FLY_STAGGER_BY = ("x", "y", "distance", "random")
_FLY_COLOR_PATHS = ("oklab", "oklch")

# 終端フレーム生成Effect に共通の時間指定（秒）の Effect.params のキー。フレーム生成
# （morph.py）には渡さず、チェックポイントの計画（checkpoint.py の _terminal_frame_plan）が読む:
#   delay    … 動き出すまでの秒数（その間は最初のコマを出す。フレームは作らない）
#   duration … 動く秒数（None は残り全部）。終わった後は最後のコマを尺の終わりまで保持
# 書く名前は at / dur（_TERMINAL_TIMING_ARGS）。Effect.params のキーは鍵に入るので、
# 書く名前とは別に持つ（書く名前を変えても鍵が変わらない）
_TERMINAL_TIMING_KEYS = ("delay", "duration")

# 終端フレーム生成Effect の時間指定の書く名前 → Effect.params のキー（_TERMINAL_TIMING_KEYS）
_TERMINAL_TIMING_ARGS = {"at": "delay", "dur": "duration"}

# 時間操作系の live Effect（setpts/reverse/concat による時間変形）。
# チェックポイントベイクの表示尺基準と食い違うため bakeable にはしない
# （ベイク済みソースに対して毎レンダ live で適用する）。
_TIME_LIVE_EFFECTS = {"speed", "reverse", "freeze_frame", "repeat"}

# 素材の中の秒とタイムラインの秒の対応をずらす op（切り出し・速度・逆再生・静止・繰り返し・
# ループ）。p.audit() は sfx() の発音区間を、語の Cue（timeline.py の _abs_seconds）は
# 合成した wav の中の語の秒を、これが付いた音声では使わない（どちらもここが正）
_TIME_SHIFT_EFFECTS = frozenset({"trim", "speed", "reverse", "freeze_frame", "repeat"})
_TIME_SHIFT_AUDIO_EFFECTS = frozenset({"atrim", "atempo", "arepeat", "loop"})

# reverse Effect の実効尺上限（全フレームをメモリに保持するため長尺は危険）
_REVERSE_MAX_SEC = 30.0


# --- 配置基準点（anchor）の語彙 ---------------------------------------------
# move 系 Effect（move / move_along / path_bezier / throw / inertia / pip）の
# anchor。座標式を分岐するのは filters/video.py の _plan_placement だけで、
# 6値すべてが互いに異なる overlay 座標式を生む（辺の中点／角／中心）。
# ファクトリが複数あるため検証は Effect 構築側（objects.py の Effect.__init__）に
# 置く。ファクトリ単位で書くと必ず抜ける。
#
# 値を増やすときは filters/video.py の _ANCHOR_OFFSETS へ実装を同時に足すこと。
# 公称だけ増やすと「指定しても topleft にずれる」沈黙する失敗になる
# （tests/test_errors.py の check_anchor_choices_produce_distinct_exprs が
#  「公称値がすべて互いに異なる式を返すこと」で再発を検出する）。
_PLACEMENT_ANCHORS = ("center", "topleft", "left", "right", "top", "bottom")

# 消した公開名 → 書き換え先の案内（レイヤーの実行で NameError になったとき、Project._exec_layer_body が
# 文に足す）。古い書き方を受ける口ではない（呼び出しは必ず止まる）。案内の要る名前だけを載せる
_REMOVED_NAMES = {
    "ken_burns": ("ken_burns は消しました（scene M3）。場面のカメラで書きます: "
                  "with scene(名前, 尺) as sc: の中で obj を作り、sc.zoom((obj, (x0, y0, x1, y1)), dur=0) で"
                  "始めの範囲 → sc.zoom((obj, 矩形2), at=0, dur=尺, easing=...) で動かす"
                  "（矩形は (x, y, 幅, 高さ) ではなく左上と右下）"),
}

# audio_viz(kind=) の可視化方式。実装（audio.py の audio_viz）と
# manifest の choices が同じ集合を見るように一本化する（layer_cache と同じ方式）。
# 以前は manifest だけが存在しない 'bars' を公称し、実在の 'spectrum' を隠していた。
_AUDIO_VIZ_KINDS = ("waves", "spectrum", "cqt")

# normalize_audio(mode=) の方式。実装（project.py の normalize_audio の検証）と
# manifest の choices が同じ集合を見るように一本化する（_AUDIO_VIZ_KINDS と同じ方式）。
#   dynamic … 1パスの loudnorm（短期ラウドネスを目標へ寄せ続ける。BGMだけの区間が膨らむ）
#   linear  … 測定パス → 一定の増幅 + リミッター（区間どうしの音量差を保つ。loudness.py）
_NORMALIZE_AUDIO_MODES = ("dynamic", "linear")

# text / typewriter / counter の anchor（drawtext の x 起点）。
# overlay 配置の _PLACEMENT_ANCHORS とは別軸の語彙なので値も別に持つ。
_TEXT_ANCHORS = ("center", "left")

# 名前で指定できるイージング（名前 -> u を受け取って Expr を返す1引数関数）。
# easing.py が定義の直後に登録する。text.py（counter の easing="名前"）が
# easing.py を import すると循環 import の SCC が育つので、葉であるここを介す。
_NAMED_EASINGS = {}


# --- パッケージ名前空間（プラグイン注入・describe のイントロスペクション用）---
# 旧単一ファイル版の globals() / __all__ に相当。分割後は公開名前空間である
# scriptvedit パッケージ本体を指す（プラグインのファクトリはここへ注入される）。
def _pkg_ns():
    """scriptvedit パッケージの名前空間 dict を返す"""
    return sys.modules["scriptvedit"].__dict__


def _pkg_all():
    """scriptvedit パッケージの __all__ リスト（実体・破壊的更新可）を返す"""
    return sys.modules["scriptvedit"].__all__
