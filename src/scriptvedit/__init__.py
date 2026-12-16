# -*- coding: utf-8 -*-
"""scriptvedit: スクリプトから動画を組み立てる DSL / レンダラ

レイヤーファイルは `from scriptvedit import *` で全公開APIを取り込む。
実体は各サブモジュールに分割されており、本ファイルは公開名前空間の集約点。
プラグイン（@effect_plugin）はこのパッケージ名前空間へファクトリを注入する。
"""
import os
import sys

def _fix_console_encoding():
    """符号化不能文字で print が落ちないようコンソールを replace 化する。

    進捗表示は日本語のため、コンソールが日本語を符号化できないロケール
    （英語版Windowsのcp1252等）では print が UnicodeEncodeError で
    レンダ自体が落ちる。エンコーディングは変えず、符号化不能文字だけ
    置換して継続する（cp932/UTF-8環境には影響しない）。issue #13 CI で実測。

    関数に包むのはループ変数・作業変数をモジュール名前空間へ残さないため
    （以前は scriptvedit.enc / scriptvedit._stream が dir() の公開名に
    混ざっていた。監査 項目15c）。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            enc = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
            if enc and enc != "utf8":
                stream.reconfigure(errors="replace")
        except Exception:
            pass  # リダイレクト先やIDE組込コンソール等、reconfigure非対応は無視


_fix_console_encoding()

__all__ = [
    # コアクラス
    "Project", "Object", "Transform", "TransformChain", "Effect", "EffectChain",
    "AudioEffect", "AudioEffectChain",
    # group() / tile() の返り値型（利用者が isinstance で判別できるよう公開する）
    "Group",
    "VideoView", "AudioView",
    "FFmpegError",
    # ファクトリ関数
    "resize", "rotate", "crop", "pad", "blur", "eq", "flip",
    "scale", "fade", "move", "morph_to", "rotate_to",
    "move_along", "path_bezier", "throw", "inertia", "look_at", "perlin",
    "explode_to", "assemble_from", "fly_to", "group", "tile",
    "wipe", "color_shift", "shake",
    "chroma_key", "vignette", "pixelize", "glow", "lut", "glitch",
    "perspective_warp", "lens", "ken_burns", "drop_shadow", "outline", "tint",
    "slideshow", "transition", "video_sequence",
    # 絵の列を1本の動画（入力1本）にする
    "stills", "frames", "puppet_clip",
    # 合成・コンポジション
    "mask", "mask_wipe", "opacity", "blend_mode", "rounded", "pip",
    "blur_background_fill", "progress_bar",
    # 時間操作（映像）
    "speed", "reverse", "freeze_frame",
    "avolume", "adelete", "delete", "trim", "atrim", "atempo",
    # テキスト・字幕（drawtext/subtitlesベース）
    "text", "typewriter", "counter", "subtitles", "karaoke",
    # オーディオ系
    "duck_under", "loop", "mute", "audio_sequence", "sfx", "audio_viz", "voice",
    # 統合サブモジュール（tts/beat/web）
    "narrate", "Narration", "beat_sync", "slide",
    # アンカー/同期
    # Pause / Scene は pause.time() / p.scene() が返す型。利用者が isinstance で
    # タイムライン項目を振り分けられるよう型も公開する
    "anchor", "pause", "scene", "Pause", "Scene",
    # 後で解ける時刻（obj.start・say.at("語")・cue("名前") が返す型と、名前から作る口）
    "cue", "Cue",
    # 名札の文脈（with tag("名前"): の中で作った Object の ID は「名前/葉」。obj.tag は Object のメソッド）
    "tag",
    # Expr
    "Expr", "Const", "Var",
    # 数学関数
    "sin", "cos", "tan", "asin", "acos", "atan", "atan2",
    "sinh", "cosh", "tanh",
    "exp", "log", "sqrt", "floor", "ceil", "trunc",
    "log10", "cbrt", "lerp", "clip",
    "step", "smoothstep", "mod", "frac", "deg2rad", "rad2deg",
    # 条件分岐・比較
    "if_", "lt", "gt", "lte", "gte", "eq_", "neq",
    "and_", "or_", "not_", "between", "case",
    "sign", "random",
    # Python組み込み互換
    "abs", "min", "max", "round", "pow",
    # 定数
    "PI", "E",
    # DSL糖衣
    "P",
    # イージング関数
    "linear",
    "ease_in_quad", "ease_out_quad", "ease_in_out_quad",
    "ease_in_cubic", "ease_out_cubic", "ease_in_out_cubic",
    "ease_in_quart", "ease_out_quart", "ease_in_out_quart",
    "ease_in_quint", "ease_out_quint", "ease_in_out_quint",
    "ease_in_sine", "ease_out_sine", "ease_in_out_sine",
    "ease_in_expo", "ease_out_expo", "ease_in_out_expo",
    "ease_in_circ", "ease_out_circ", "ease_in_out_circ",
    "ease_in_back", "ease_out_back", "ease_in_out_back",
    "ease_in_elastic", "ease_out_elastic", "ease_in_out_elastic",
    "ease_in_bounce", "ease_out_bounce", "ease_in_out_bounce",
    "ease_cubic_bezier", "ease_spring", "steps", "apply_easing",
    # シーケンス・キーフレーム
    "phase", "sequence_param", "repeat", "bounce", "alternate", "staircase",
    "keyframes",
    # 秒で書く時間（表示区間の中の経過秒）
    "elapsed", "remaining", "ramp", "keyframes_sec",
    # テンプレートラッパー
    "subtitle", "subtitle_box", "bubble", "diagram",
    # 数式（KaTeX同梱）
    "formula", "formula_lines",
    # 文字を透過 PNG に焼く（PIL）
    "text_image",
    # 文字列の組み替え（字単位で滑る・回る・落ちる）
    "text_transition", "odometer",
    # 枠つきの字（線が先に引かれ、字が後から現れる）
    "framed_text",
    # 後戻り型の正規表現の照合（記録した手順・回数・図）
    "regex_trace", "regex_count", "regex_view",
    # 点で描いた地球と世界地図（正射影・正距円筒）
    "globe",
    # 地図（平面。範囲を切った地域の塗り・経路・札・凡例）
    "geomap",
    # 点と線の図の上をパケット・送金が流れて広がる
    "flow_graph", "flow_tree",
    # 番号つきの箱の列・読みにいく針・上限の線
    "slots",
    # 画像（スクリーンショット）の矩形に時刻つきの囲み・下線・暗くする・寄り
    "annotate",
    # ロゴなどの画像に光の帯が一度走る（ライトスイープ）
    "glint",
    # 年表・時刻の帯・期間の横棒
    "timeline",
    # データのグラフ（線・階段・面・ローソク足・棒）
    "chart",
    # 図形ビルダー
    "circle", "rect", "arrow", "label", "spotlight",
    # プラグイン機構
    "effect_plugin", "load_plugin", "load_plugins", "unregister_plugin",
    "plugin_manifest", "PluginError",
    # ケイパビリティ・マニフェスト
    "describe", "describe_markdown", "MANIFEST_VERSION",
    # 素材・パス解決（cwd 非依存）
    "asset", "assets_dir", "here",
    # ファイル監視（READMEの例が star import 前提のため公開する）
    "watch",
    # キャッシュ操作（レンダ後に cache_gc(7) を呼ぶ等、Python API として使う）
    "cache_clear", "cache_gc", "cache_stats",
]


# --- 各サブモジュールから公開名を集約する ---
#
# 再エクスポートするのは **公開名（アンダースコア始まりでない名前）だけ**。
# 以前は内部ヘルパー 202 名も束ねていたが、実際に参照していたのは 25 名で、
# 「内部ヘルパーを足すたびに 26 ブロックのどれかを直す」「private だが
# package root から見えるので内部専用かテスト契約か区別できない」という
# 二重の負債になっていた。内部ヘルパーは実体モジュールから直接 import すること
#   例: from scriptvedit.cache import _checkpoint_cache_path
#
# 以下の import 順は循環 import を避けるための生命線なので並び替えないこと。


def _preload(*module_names):
    """公開名を持たない内部モジュールを読み込む（読み込み順の維持のみが目的）

    再エクスポートする名前が無いので `from ... import ...` では書けないが、
    ここで読み込まれる順序自体が循環 import 回避の前提になっている。
    `import scriptvedit.xxx` と書くとパッケージ自身への自己参照名が
    名前空間へ残るため、関数に包んで名前空間を汚さない。
    """
    for name in module_names:
        __import__(name)


# resolve_layer_path は Project.layer() 専用の内部ヘルパーなので
# ここでは再エクスポートしない（project.py が assets から直接 import する）
from scriptvedit.assets import (  # noqa: F401
    asset, assets_dir, here
)
_preload("scriptvedit.state")
from scriptvedit.expr import (  # noqa: F401
    Const, E, Expr, P, PI, Var, abs, acos, and_, asin, atan, atan2, between, case,
    cbrt, ceil, clip, cos, cosh, deg2rad, eq_, exp, floor, frac, gt, gte, if_, lerp,
    elapsed, log, log10, lt, lte, max, min, mod, neq, not_, or_, pow, rad2deg, random,
    remaining, round, sign,
    sin, sinh, smoothstep, sqrt, step, tan, tanh, trunc
)
from scriptvedit.easing import (  # noqa: F401
    alternate, apply_easing, bounce, ease_cubic_bezier, ease_in_back, ease_in_bounce,
    ease_in_circ, ease_in_cubic, ease_in_elastic, ease_in_expo, ease_in_out_back,
    ease_in_out_bounce, ease_in_out_circ, ease_in_out_cubic, ease_in_out_elastic,
    ease_in_out_expo, ease_in_out_quad, ease_in_out_quart, ease_in_out_quint,
    ease_in_out_sine, ease_in_quad, ease_in_quart, ease_in_quint, ease_in_sine, ease_out_back,
    ease_out_bounce, ease_out_circ, ease_out_cubic, ease_out_elastic, ease_out_expo,
    ease_out_quad, ease_out_quart, ease_out_quint, ease_out_sine, ease_spring, keyframes,
    keyframes_sec, linear, phase, ramp, repeat, sequence_param, staircase, steps
)
_preload("scriptvedit.validate")
# FFmpegError は利用者が except で捕まえる公開例外（レンダ失敗の原因と
# 対象オブジェクトを持つ）。ffmpeg モジュールの読み込み順もここで確定する
from scriptvedit.ffmpeg import FFmpegError  # noqa: F401
from scriptvedit.cache import (  # noqa: F401
    cache_clear, cache_gc, cache_stats
)
from scriptvedit.text import (  # noqa: F401
    counter, karaoke, subtitles, text, typewriter
)
_preload("scriptvedit.filters.video", "scriptvedit.filters.audio")
from scriptvedit.objects import (  # noqa: F401
    AudioEffect, AudioEffectChain, AudioView, Effect, EffectChain, Group, Object, Transform,
    TransformChain, VideoView, group, tile
)
from scriptvedit.timeline import (  # noqa: F401
    Cue, Pause, Scene, anchor, cue, pause, scene, tag
)
from scriptvedit.project import (  # noqa: F401
    Project
)
from scriptvedit.effects.basic import (  # noqa: F401
    adelete, atempo, atrim, avolume, blur, color_shift, crop, delete, eq, fade, flip, move,
    pad, resize, rotate, rotate_to, scale, shake, trim, wipe
)
from scriptvedit.effects.paths import (  # noqa: F401
    inertia, look_at, move_along, path_bezier, perlin, throw
)
from scriptvedit.effects.terminal import (  # noqa: F401
    assemble_from, explode_to, fly_to, morph_to
)
from scriptvedit.effects.visual import (  # noqa: F401
    chroma_key, drop_shadow, glitch, glow, ken_burns, lens, lut, outline, perspective_warp,
    pixelize, tint, vignette
)
from scriptvedit.effects.composite import (  # noqa: F401
    blend_mode, blur_background_fill, mask, mask_wipe, opacity, pip, progress_bar, rounded
)
from scriptvedit.effects.time import (  # noqa: F401
    freeze_frame, reverse, speed
)
from scriptvedit.audio import (  # noqa: F401
    Narration, audio_sequence, audio_viz, beat_sync, duck_under, loop, mute, narrate, sfx, voice
)
from scriptvedit.media import (  # noqa: F401
    slideshow, transition, video_sequence
)
from scriptvedit.stillseq import (  # noqa: F401
    frames, stills
)
from scriptvedit.blender import (  # noqa: F401
    puppet_clip
)
from scriptvedit.web import (  # noqa: F401
    arrow, bubble, circle, diagram, label, rect, slide, spotlight, subtitle, subtitle_box
)
from scriptvedit.formula import (  # noqa: F401
    formula, formula_lines
)
from scriptvedit.textimage import (  # noqa: F401
    text_image
)
from scriptvedit.fx_textmove import (  # noqa: F401
    odometer, text_transition
)
from scriptvedit.fx_framedtext import (  # noqa: F401
    framed_text
)
from scriptvedit.regex_vm import (  # noqa: F401
    regex_count, regex_trace
)
from scriptvedit.fx_regex import (  # noqa: F401
    regex_view
)
from scriptvedit.fx_globe import (  # noqa: F401
    globe
)
from scriptvedit.fx_geomap import (  # noqa: F401
    geomap
)
from scriptvedit.fx_flow import (  # noqa: F401
    flow_graph, flow_tree
)
from scriptvedit.fx_slots import (  # noqa: F401
    slots
)
from scriptvedit.fx_annotate import (  # noqa: F401
    annotate
)
from scriptvedit.fx_glint import (  # noqa: F401
    glint
)
from scriptvedit.fx_timeline import (  # noqa: F401
    timeline
)
from scriptvedit.fx_chart import (  # noqa: F401
    chart
)
from scriptvedit.plugins import (  # noqa: F401
    PluginError, effect_plugin, load_plugin, load_plugins, plugin_manifest, unregister_plugin
)
from scriptvedit.manifest import (  # noqa: F401
    MANIFEST_VERSION, describe, describe_markdown
)
from scriptvedit.cli import (  # noqa: F401
    watch
)


# --- プラグイン自動読込（import 時: カレントディレクトリの plugins/）---
def _autoload_plugins_on_import():
    """カレントディレクトリの plugins/ を自動読込する。

    環境変数 SCRIPTVEDIT_NO_PLUGINS を設定すると自動読込を無効化できる。
    `python -m scriptvedit` でも本モジュールは正規名 "scriptvedit" で
    一度だけロードされる。関数に包むのは _autoload_plugins を
    パッケージ名前空間へ再エクスポートしないため。
    """
    from scriptvedit.plugins import _autoload_plugins
    _autoload_plugins(os.getcwd())


_autoload_plugins_on_import()
