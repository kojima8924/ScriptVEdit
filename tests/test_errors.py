# エラーケーステスト: 各種エラー条件の自動検証
import sys, os, tempfile, shutil, json, re, subprocess
import uuid as _uuid
from unittest.mock import patch
import pytest

# tests ディレクトリ内一時ファイルのプロセス単位ユニーク化トークン。
# 固定名 _tmp_*.py だと同一 checkout での同時 pytest 実行が相互に
# 書きかけ・削除で壊し合う（issue #13 P2-20）。同一プロセス内の check は
# 逐次実行なので、プロセスごとに決定的なら十分。
_TMP_TOKEN = f"{os.getpid()}_{_uuid.uuid4().hex[:6]}"


def _tmp_file(name):
    """tests ディレクトリ内の一時ファイルパス（プロセス単位でユニーク）"""
    base, ext = os.path.splitext(name)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        f"{base}_{_TMP_TOKEN}{ext}")
import scriptvedit as sv
from scriptvedit.context import activate, current_project
from scriptvedit import (
    asset,
    describe, describe_markdown,
    Project, P, Object, VideoView, AudioView,
    avolume, move, fade, resize, rotate, rotate_to, morph_to, AudioEffect, AudioEffectChain,
    explode_to, assemble_from, move_along, path_bezier, throw, inertia, look_at, perlin,
    group, tile, scene, keyframes,
    subtitle, subtitle_box, bubble, diagram, circle, label,
    crop, pad, blur, eq, flip, wipe, color_shift, shake, scale,
    chroma_key, vignette, pixelize, glow, lut, glitch,
    perspective_warp, lens, drop_shadow, outline,
    slideshow, transition,
    Transform, TransformChain, Effect, EffectChain,
    anchor, pause,
    text, typewriter, counter, subtitles,
    duck_under, loop, audio_sequence, sfx, audio_viz,
    mask, mask_wipe, opacity, blend_mode, rounded, pip,
    blur_background_fill, progress_bar,
    speed, reverse, freeze_frame, video_sequence,
    trim, adelete, atempo,
    narrate, Narration, karaoke, beat_sync, slide,
    formula, formula_lines,
)
# 内部ヘルパーは実体モジュールから直接 import する
# （package root からの private 再エクスポートは廃止済み）
from scriptvedit.cache import (
    _checkpoint_cache_path, _compute_save_points, _file_fingerprint,
    _layer_cache_paths, _morph_cache_path, _web_cache_path,
)
from scriptvedit.expr import _resolve_param
from scriptvedit.ffmpeg import (
    _FILTER_SCRIPT_THRESHOLD, _externalize_long_filters,
)
from scriptvedit.filters.audio import _atempo_chain_rates
from scriptvedit.filters.video import _build_effect_filters, _build_video_pre_filters
from scriptvedit.cache import _is_bakeable, _is_cache_artifact_path, _op_fingerprint_str
from scriptvedit.effects.composite import _BLEND_MODES
from scriptvedit.manifest import _MANIFEST_ENTRY_SECTIONS
from scriptvedit.media import _XFADE_TRANSITIONS
from scriptvedit.plugins import _EFFECT_PLUGINS, _LOADED_PLUGIN_FILES
from scriptvedit.params import check_unconsumed_params
from scriptvedit.state import (
    _ARTIFACT_DIR, _BAKEABLE_EFFECTS, _ENCODER_MAP, _PRESETS,
    _TERMINAL_FRAME_EFFECTS, _TIME_LIVE_EFFECTS,
)


# --- 依存不在時のスキップ ---
#
# 依存（numpy/scipy・Playwright・ffprobe 等）が無いときに (True, "スキップ…") を
# 返すと **pytest では PASS になり、検証が素通りしていることが隠れる**。
# 必ず pytest.skip() で正直に skip させること。
def _skip(reason):
    """依存不在などで検証不能なときに skip する（PASS 扱いにしない）"""
    pytest.skip(reason)


def _require_beat_env():
    """beat_sync 系テストの前提（音声素材 + numpy/scipy）を要求する"""
    if not os.path.exists(asset("audio/bgm_loop.mp3", must_exist=False)):
        _skip("素材 assets/audio/bgm_loop.mp3 が無い環境")
    try:
        import scriptvedit.beat  # noqa: F401
    except ImportError:
        _skip("scriptvedit.beat（numpy/scipy）が無い環境")


def _require_asset(relpath):
    """gitignore 対象を含む素材が無い環境では正直に skip する。"""
    try:
        return asset(relpath)
    except FileNotFoundError:
        _skip(f"素材 assets/{relpath} が無い環境")


def check_math_sin_in_lambda():
    """lambda内でmath.sinを使用 → TypeErrorかつ案内メッセージ"""
    import math
    try:
        _resolve_param(lambda u: math.sin(u))
        return False, "例外が発生しませんでした"
    except TypeError as e:
        msg = str(e)
        if "scriptvedit" in msg and "sin" in msg:
            return True, msg.split('\n')[0]
        return False, f"メッセージが不適切: {msg}"


def check_undefined_anchor():
    """未定義アンカー参照 → RuntimeError"""
    layer_code = (
        'from scriptvedit import *\n'
        'pause.until("nonexistent")\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj.time(1) <= move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_err_undef.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        p.layer(temp_path, priority=0)
        p.render("_tmp_err.mp4", dry_run=True)
        return False, "例外が発生しませんでした"
    except RuntimeError as e:
        msg = str(e)
        if "nonexistent" in msg and "pause.until" in msg:
            return True, msg.split('\n')[0]
        return False, f"メッセージが不適切: {msg}"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_same_anchor_different_files():
    """異ファイル間で同名アンカー定義 → RuntimeError"""
    layer1_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj.time(1) <= move(x=0.5, y=0.5, anchor="center")\n'
        'anchor("my_anchor")\n'
    )
    layer2_code = (
        'from scriptvedit import *\n'
        'anchor("my_anchor")\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj.time(1) <= move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp1 = _tmp_file("_tmp_err_dup1.py")
    temp2 = _tmp_file("_tmp_err_dup2.py")
    try:
        with open(temp1, "w", encoding="utf-8") as f:
            f.write(layer1_code)
        with open(temp2, "w", encoding="utf-8") as f:
            f.write(layer2_code)
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        p.layer(temp1, priority=0)
        p.layer(temp2, priority=1)
        p.render("_tmp_err.mp4", dry_run=True)
        return False, "例外が発生しませんでした"
    except RuntimeError as e:
        msg = str(e)
        if "my_anchor" in msg and "再定義は禁止" in msg:
            return True, msg.split('\n')[0]
        return False, f"メッセージが不適切: {msg}"
    finally:
        for f in [temp1, temp2]:
            if os.path.exists(f):
                os.unlink(f)


def check_configure_typo():
    """configure()のtypo → ValueError"""
    p = Project()
    try:
        p.configure(widht=1280)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "widht" in msg and "width" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_percent_value():
    """50%P == 0.5 の確認"""
    result = 50%P
    if result == 0.5:
        return True, f"50%P = {result}"
    return False, f"50%P = {result} (期待: 0.5)"


def check_cache_invalid():
    """cache='invalid' → ValueError"""
    p = Project()
    try:
        p.layer("dummy.py", cache="invalid")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "invalid" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_cache_use_no_file():
    """cache='use' でキャッシュ未生成 → FileNotFoundError（案内付き）

    キャッシュ鍵が解決済み総尺を含むため、検証はplan pass後に行われる。
    レイヤーファイル自体が無い場合はplanが先にファイル不在エラーを出す。
    """
    temp_path = _tmp_file("_tmp_cache_use_layer.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(
                'from scriptvedit import *\n'
                'o = Object(asset("images/shape_badge.png"))\n'
                'o.time(1)\n')
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        p.layer(temp_path, cache="use")
        try:
            p.render("_tmp.mp4", dry_run=True)
            return False, "例外が発生しませんでした"
        except FileNotFoundError as e:
            msg = str(e)
            if "キャッシュファイルが見つかりません" in msg:
                return True, msg.split('\n')[0]
            return False, f"メッセージが不適切: {msg}"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_image_length():
    """画像の length() → TypeError"""
    p = Project()
    obj = Object(asset("images/shape_badge.png"))
    try:
        obj.length()
        return False, "例外が発生しませんでした"
    except TypeError as e:
        msg = str(e)
        if "画像" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_missing_file_length():
    """存在しないファイルの length() → FileNotFoundError"""
    p = Project()
    obj = Object("nonexistent_video.mp4")
    try:
        obj.length()
        return False, "例外が発生しませんでした"
    except FileNotFoundError as e:
        msg = str(e)
        if "メディアの長さを取得できません" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_view_time_forbidden():
    """VideoView.time() / AudioView.time() → TypeError"""
    p = Project()
    obj = Object(asset("images/shape_badge.png"))
    vv = VideoView(obj)
    try:
        vv.time(3)
        return False, "VideoView.time() 例外が発生しませんでした"
    except TypeError as e:
        msg = str(e)
        if "禁止" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_view_until_forbidden():
    """VideoView.until() / AudioView.until() → TypeError"""
    p = Project()
    obj = Object(asset("audio/bgm_loop.mp3"))
    av = AudioView(obj)
    try:
        av.until("test")
        return False, "AudioView.until() 例外が発生しませんでした"
    except TypeError as e:
        msg = str(e)
        if "禁止" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_video_audio_effect_mismatch():
    """VideoView <= avolume() → TypeError"""
    p = Project()
    obj = Object(asset("images/shape_badge.png"))
    vv = VideoView(obj)
    try:
        vv <= avolume(0.5)
        return False, "例外が発生しませんでした"
    except TypeError as e:
        msg = str(e)
        if "映像系のみ" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_audio_video_effect_mismatch():
    """AudioView <= move() → TypeError"""
    p = Project()
    obj = Object(asset("audio/bgm_loop.mp3"))
    av = AudioView(obj)
    try:
        av <= move(x=0.5, y=0.5)
        return False, "例外が発生しませんでした"
    except TypeError as e:
        msg = str(e)
        if "音声系のみ" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_web_kwargs_on_non_web():
    """画像にduration/sizeを渡す → TypeError"""
    p = Project()
    try:
        Object(asset("images/shape_badge.png"), duration=2.0, size=(640, 360))
        return False, "例外が発生しませんでした"
    except TypeError as e:
        msg = str(e)
        if "web Object" in msg and ".html" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_web_unknown_kwarg():
    """HTMLに不明なkwarg → TypeError"""
    p = Project()
    try:
        Object("test.html", duration=2.0, size=(640, 360), unknown_param=True)
        return False, "例外が発生しませんでした"
    except TypeError as e:
        msg = str(e)
        if "不明なキーワード引数" in msg and "unknown_param" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_web_no_duration():
    """HTMLにdurationなし → ValueError"""
    p = Project()
    try:
        Object("test.html", size=(640, 360))
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "duration" in msg and "必須" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_web_name_traversal():
    """webのnameにパス区切り・相対参照 → ValueError（cache外rmtree防止）"""
    p = Project()
    # name="" は falsy のため basename へフォールバックする（既存仕様・安全）
    bad_names = ["../../valuable", "a/b", "a\\b", "..", "C:evil", "  "]
    for bad in bad_names:
        try:
            Object("test.html", duration=2.0, size=(640, 360), name=bad)
            return False, f"例外が発生しませんでした: name={bad!r}"
        except ValueError:
            continue
        except Exception as e:
            return False, f"想定外の例外({bad!r}): {type(e).__name__}: {e}"
    return True, f"{len(bad_names)}件の不正nameを全て拒否"


def check_web_frames_dir_guard():
    """_web_frames_dirはキャッシュルート外へ解決されるnameを拒否する"""
    from scriptvedit.objects import _web_frames_dir
    try:
        _web_frames_dir("../escape")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        ok_dir = _web_frames_dir("scene1")
        if "webclip" not in ok_dir.replace("\\", "/"):
            return False, f"正常nameの解決先が不正: {ok_dir}"
        return True, str(e)


def check_subtitle_no_project():
    """subtitle() でProject未設定 + size省略 → RuntimeError"""
    old = current_project()
    activate(None)
    try:
        subtitle("テスト")
        return False, "例外が発生しませんでした"
    except RuntimeError as e:
        msg = str(e)
        if "アクティブなProject" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"
    finally:
        activate(old)


def check_diagram_no_project():
    """diagram() でProject未設定 + size省略 → RuntimeError"""
    old = current_project()
    activate(None)
    try:
        diagram([circle(0.5, 0.5, 0.1)])
        return False, "例外が発生しませんでした"
    except RuntimeError as e:
        msg = str(e)
        if "アクティブなProject" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"
    finally:
        activate(old)


def check_subtitle_with_explicit_size():
    """subtitle() にsize明示 → Project不要で成功"""
    old = current_project()
    activate(None)
    try:
        obj = subtitle("テスト", size=(640, 360))
        if obj.media_type == "web" and obj._web_size == (640, 360):
            return True, f"size=(640,360) で正常生成"
        return False, f"属性が不正: type={obj.media_type}, size={obj._web_size}"
    finally:
        activate(old)


def check_neg_transform():
    """-resize() → policy='off' のTransformを返す"""
    result = -resize(sx=0.5, sy=0.5)
    if not isinstance(result, Transform):
        return False, f"型が不正: {type(result)}"
    if result.policy != "off":
        return False, f"policyが不正: {result.policy}"
    return True, f"policy={result.policy}"


def check_neg_effect():
    """-scale(0.5) → policy='off' のEffectを返す"""
    from scriptvedit import scale
    result = -scale(0.5)
    if not isinstance(result, Effect):
        return False, f"型が不正: {type(result)}"
    if result.policy != "off":
        return False, f"policyが不正: {result.policy}"
    return True, f"policy={result.policy}"


def check_chain_sugar():
    """~(tf1 | tf2) で全opがquality='fast'になる"""
    tf1 = resize(sx=0.5, sy=0.5)
    tf2 = resize(sx=0.3, sy=0.3)
    chain = tf1 | tf2
    result = ~chain
    if not isinstance(result, TransformChain):
        return False, f"型が不正: {type(result)}"
    # 全opがquality="fast"
    for i, t in enumerate(result.transforms):
        if not isinstance(t, Transform):
            return False, f"transforms[{i}]がTransformでない: {type(t)}"
        if t.quality != "fast":
            return False, f"transforms[{i}].quality={t.quality} (期待: fast)"
    return True, f"全{len(result.transforms)}opがquality=fast"


def check_force_operator():
    """+op で policy='force' 確認"""
    result = +resize(sx=0.5, sy=0.5)
    if not isinstance(result, Transform):
        return False, f"型が不正: {type(result)}"
    if result.policy != "force":
        return False, f"policyが不正: {result.policy}"
    return True, f"policy={result.policy}"


def check_off_operator():
    """-op で policy='off' 確認"""
    result = -resize(sx=0.5, sy=0.5)
    if not isinstance(result, Transform):
        return False, f"型が不正: {type(result)}"
    if result.policy != "off":
        return False, f"policyが不正: {result.policy}"
    return True, f"policy={result.policy}"


def check_fast_quality():
    """~op で quality='fast' 確認"""
    result = ~resize(sx=0.5, sy=0.5)
    if not isinstance(result, Transform):
        return False, f"型が不正: {type(result)}"
    if result.quality != "fast":
        return False, f"qualityが不正: {result.quality}"
    return True, f"quality={result.quality}"


def check_chain_force():
    """+chain で末尾policy='force' 確認"""
    tf1 = resize(sx=0.5, sy=0.5)
    tf2 = resize(sx=0.3, sy=0.3)
    chain = tf1 | tf2
    result = +chain
    if not isinstance(result, TransformChain):
        return False, f"型が不正: {type(result)}"
    last = result.transforms[-1]
    if last.policy != "force":
        return False, f"末尾policy={last.policy} (期待: force)"
    first = result.transforms[0]
    if first.policy != "auto":
        return False, f"先頭policy={first.policy} (期待: auto)"
    return True, f"末尾policy=force, 先頭policy=auto"


def check_ffp_change_detection():
    """ファイル変更でfingerprintが変わることを確認"""
    import time
    tmp = os.path.join(tempfile.gettempdir(), f"_test_ffp_change_{_TMP_TOKEN}.png")
    try:
        with open(tmp, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)
        ffp1 = _file_fingerprint(tmp)
        # わずかに待ってから内容変更
        time.sleep(0.05)
        with open(tmp, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"\xFF" * 200)
        ffp2 = _file_fingerprint(tmp)
        if ffp1 == ffp2:
            return False, f"fingerprintが変わっていない: {ffp1}"
        # 内容ハッシュ方式: touch（mtimeのみ変更）では指紋は変わらないこと
        with open(tmp, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"\xFF" * 200)
        os.utime(tmp, None)
        if _file_fingerprint(tmp) != ffp2:
            return False, "touchで指紋が変わってしまった（内容ハッシュでない）"
        return True, f"ffp1={ffp1}, ffp2={ffp2}（touchでは不変）"
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_checkpoint_signature_uses_ffp():
    """checkpoint signatureにFFPが含まれることを確認"""
    import time
    tmp = os.path.join(tempfile.gettempdir(), f"_test_cp_sig_{_TMP_TOKEN}.png")
    try:
        with open(tmp, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)
        path1 = _checkpoint_cache_path(tmp, [])
        time.sleep(0.05)
        with open(tmp, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"\xFF" * 200)
        path2 = _checkpoint_cache_path(tmp, [])
        if path1 == path2:
            return False, "ファイル変更後もキャッシュパスが同じ"
        return True, "ファイル変更でキャッシュパスが変化"
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_web_deps_accepted():
    """web Objectにdeps引数が渡せることを確認"""
    old = current_project()
    try:
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        obj = subtitle("テスト", size=(320, 240), deps=["a.png", "b.png"])
        if obj._web_deps == ["a.png", "b.png"]:
            return True, f"deps={obj._web_deps}"
        return False, f"deps={obj._web_deps}"
    finally:
        activate(old)


def check_video_no_time_checkpoint_has_duration():
    """video + transform-only + time未指定 → checkpointコマンドに-tが含まれる"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("video/clip_with_audio.mp4"))\n'
        'obj <= resize(sx=0.5, sy=0.5)\n'
    )
    temp_path = _tmp_file("_tmp_vid_notime.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=1280, height=720, fps=30, background_color="black")
        p.layer(temp_path, priority=0)
        result = p.render("_tmp_vid_notime.mp4", dry_run=True)
        # resultはdict（cache付き）であるべき
        if not isinstance(result, dict):
            return False, f"dictでない: {type(result)}"
        cache = result.get("cache", {})
        if not cache:
            return False, "cacheが空"
        # cacheの各コマンドに-tが含まれ、値がNoneでないこと
        for path, cmd in cache.items():
            if not (path.endswith(".mkv") or path.endswith(".webm")):
                return False, f"拡張子が.mkvまたは.webmでない: {path}"
            if "-t" not in cmd:
                return False, f"-tがコマンドにない: {cmd}"
            t_idx = cmd.index("-t")
            t_val = cmd[t_idx + 1]
            if t_val == "None":
                return False, f"-tの値がNone"
            dur = float(t_val)
            if dur <= 0:
                return False, f"-tの値が不正: {dur}"
        return True, f"checkpoint .webm + -t={t_val}"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_video_with_time_uses_specified_duration():
    """video + time指定 → obj.time()の値がcheckpointのdurationに使われる"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("video/clip_with_audio.mp4"))\n'
        'obj <= resize(sx=0.5, sy=0.5)\n'
        'obj.time(2.5) <= move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_vid_time.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=1280, height=720, fps=30, background_color="black")
        p.layer(temp_path, priority=0)
        result = p.render("_tmp_vid_time.mp4", dry_run=True)
        if not isinstance(result, dict):
            return False, f"dictでない: {type(result)}"
        cache = result.get("cache", {})
        if not cache:
            return False, "cacheが空"
        for path, cmd in cache.items():
            if "-t" not in cmd:
                return False, f"-tがコマンドにない"
            t_idx = cmd.index("-t")
            t_val = float(cmd[t_idx + 1])
            # 焼くのは閉区間の窓を覆う枚数（time(2.5)・30fps なら 76 枚 = 2.533333 秒。
            # checkpoint.py の _bake_t_arg）。素材の実長（約 5 秒）ではなく time() の値で決まる
            if t_val != 2.533333:
                return False, f"-tの値が time(2.5) の 76 枚ぶん（2.533333）でない: {t_val}"
        return True, f"time指定=2.5が正しく使用される"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_morph_to_non_object():
    """morph_to に Object 以外 → TypeError"""
    p = Project()
    try:
        morph_to("not_an_object")
        return False, "例外が発生しませんでした"
    except TypeError as e:
        msg = str(e)
        if "Object のみ" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_morph_to_not_last():
    """morph_to が bakeable ops の末尾でない → ValueError"""
    layer_code = (
        'from scriptvedit import *\n'
        'img1 = Object(asset("images/shape_badge.png"))\n'
        'img2 = Object(asset("images/shape_figure.png"))\n'
        'img1.time(3) <= morph_to(img2)\n'
        'img1 <= scale(0.5)\n'
    )
    temp_path = _tmp_file("_tmp_morph_order.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        p.layer(temp_path, priority=0)
        p.render("_tmp_morph.mp4", dry_run=True)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "morph_to" in msg and "末尾" in msg:
            return True, msg.split('\n')[0]
        return False, f"メッセージが不適切: {msg}"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_rotate_no_args():
    """rotate() に deg/rad なし → ValueError"""
    try:
        rotate()
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "deg" in msg and "rad" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_rotate_to_no_args():
    """rotate_to() に deg/rad/from/to なし → ValueError"""
    try:
        rotate_to()
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "deg" in msg or "rad" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_rotate_to_preserves_move():
    """rotate_to(bakeable) + move(live) → checkpoint後もmoveが残る"""
    layer_code = (
        'from scriptvedit import *\n'
        'img = Object(asset("images/shape_badge.png"))\n'
        'img <= resize(sx=0.5, sy=0.5)\n'
        'img.time(2) <= rotate_to(from_deg=0, to_deg=90)\n'
        'img <= move(x=0.3, y=0.7, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_rotate_move.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        p.layer(temp_path, priority=0)
        result = p.render("_tmp_rotate_move.mp4", dry_run=True)
        if not isinstance(result, dict):
            return False, f"dictでない: {type(result)}"
        # mainコマンドにoverlayがあること（moveが残っている）
        main_cmd = " ".join(result["main"])
        if "overlay" not in main_cmd:
            return False, "overlayがmainコマンドにない（moveが消えた）"
        return True, "rotate_to checkpoint後もmove保持"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_morph_to_hint_message():
    """morph_to末尾でないときエラーに「回避策」が含まれる"""
    layer_code = (
        'from scriptvedit import *\n'
        'img1 = Object(asset("images/shape_badge.png"))\n'
        'img2 = Object(asset("images/shape_figure.png"))\n'
        'img1.time(3) <= morph_to(img2)\n'
        'img1 <= scale(0.5)\n'
    )
    temp_path = _tmp_file("_tmp_morph_hint.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        p.layer(temp_path, priority=0)
        p.render("_tmp_morph_hint.mp4", dry_run=True)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "回避策" in msg and "除外" in msg:
            return True, msg.split('\n')[0]
        return False, f"メッセージに回避策がない: {msg}"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_image_time_no_args():
    """画像に対する time() 省略は TypeError"""
    try:
        obj = Object(asset("images/shape_badge.png"))
        obj.time()
        return False, "例外が発生しませんでした"
    except TypeError as e:
        msg = str(e)
        if "画像" in msg and "time()" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_probe_failure_has_audio_false():
    """probe不可時 has_audio=False"""
    old = current_project()
    try:
        activate(None)
        obj = Object("nonexistent_media.mp4")
        result = obj.has_audio
        if result is False:
            return True, f"has_audio={result} (probe不可→False)"
        return False, f"has_audio={result} (期待: False)"
    finally:
        activate(old)


def check_crop_no_size():
    """crop w/h未指定 → ValueError"""
    try:
        crop(x=0, y=0)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "w" in msg and "h" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_pad_no_size():
    """pad w/h未指定 → ValueError"""
    try:
        pad(x=0, y=0)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "w" in msg and "h" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_color_shift_no_args():
    """color_shift引数なし → ValueError"""
    try:
        color_shift()
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "hue" in msg or "saturation" in msg or "brightness" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def _filter_found_in_cache(cmd_result, filter_str):
    """dry_run結果のcacheコマンドに指定フィルタ文字列が含まれるか検証"""
    if not isinstance(cmd_result, dict):
        return False, f"dictでない: {type(cmd_result)}"
    cache_cmds = cmd_result.get("cache", {})
    if not cache_cmds:
        return False, "cacheが空"
    for path, cmd in cache_cmds.items():
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if filter_str in cmd_str:
            return True, f"'{filter_str}' found"
    return False, f"'{filter_str}' NOT found in any cache cmd"


def _make_image_checkpoint_project(transforms_code, effects_code=""):
    """画像+Transform/Effect→dry_run結果を返すヘルパー"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        f'obj <= {transforms_code}\n'
        f'obj.time(1) <= move(x=0.5, y=0.5, anchor="center"){" & " + effects_code if effects_code else ""}\n'
    )
    temp_path = _tmp_file("_tmp_filter_test.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=640, height=360, fps=30, background_color="black")
        p.layer(temp_path, priority=0)
        return p.render("_tmp_filter.mp4", dry_run=True)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_crop_filter_in_checkpoint():
    """crop Transformがcheckpointのfiltergraphに出ること"""
    cmd = _make_image_checkpoint_project('crop(x=10, y=10, w=200, h=150)')
    return _filter_found_in_cache(cmd, "crop=200:150:10:10")


def check_pad_filter_in_checkpoint():
    """pad Transformがcheckpointのfiltergraphに出ること"""
    cmd = _make_image_checkpoint_project('pad(w=640, h=480)')
    return _filter_found_in_cache(cmd, "pad=640:480:")


def check_blur_filter_in_checkpoint():
    """blur Transformがcheckpointのfiltergraphに出ること"""
    cmd = _make_image_checkpoint_project('blur(radius=10)')
    return _filter_found_in_cache(cmd, "boxblur=10:10")


def check_eq_filter_in_checkpoint():
    """eq Transformがcheckpointのfiltergraphに出ること"""
    cmd = _make_image_checkpoint_project('eq(brightness=0.2, contrast=1.2)')
    return _filter_found_in_cache(cmd, "eq=brightness=0.2:contrast=1.2")


def check_wipe_filter_in_checkpoint():
    """wipe Effectがcheckpointのfiltergraphに出ること"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj <= resize(sx=0.5, sy=0.5)\n'
        'obj.time(2) <= wipe("left") & move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_wipe_test.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=640, height=360, fps=30, background_color="black")
        p.layer(temp_path, priority=0)
        cmd = p.render("_tmp_wipe.mp4", dry_run=True)
        ok1, msg1 = _filter_found_in_cache(cmd, "geq=")
        if not ok1:
            return ok1, msg1
        return _filter_found_in_cache(cmd, "lte(X")
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_wipe_invalid_direction():
    """wipe の未知方向は構築時 ValueError（旧実装は無言no-opだった）"""
    try:
        wipe("diagonal")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "direction" in msg and "diagonal" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_wipe_top_bottom_removed():
    """wipe('top'/'bottom')（up/down の別名だった）は消した: 方向の検証の ValueError で
    正しい値 up / down を案内する（refactor M3。黙って別の方向にしない）"""
    for old, new in (("top", "up"), ("bottom", "down")):
        try:
            wipe(old)
            return False, f"wipe({old!r}) が例外になりませんでした"
        except ValueError as e:
            msg = str(e)
            if not ("direction" in msg and repr(old) in msg and new in msg):
                return False, f"wipe({old!r}) のメッセージが {new} を案内していない: {msg}"
    if (wipe("up").params["direction"], wipe("down").params["direction"]) != ("up", "down"):
        return False, "up / down が通らない"
    return True, "top / bottom は ValueError（up / down を案内）"


def check_scale_expr_filter_in_checkpoint():
    """scale(lambda u: lerp(a, b, u)) Effectがcheckpointのfiltergraphに出ること
    （消した zoom(from_value=, to_value=) の書き換え先）"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj <= resize(sx=0.5, sy=0.5)\n'
        'obj.time(2) <= scale(lambda u: lerp(1, 2, u)) & move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_scale_expr_test.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=640, height=360, fps=30, background_color="black")
        p.layer(temp_path, priority=0)
        cmd = p.render("_tmp_scale_expr.mp4", dry_run=True)
        ok1, msg1 = _filter_found_in_cache(cmd, "scale=w=")
        if not ok1:
            return ok1, msg1
        return _filter_found_in_cache(cmd, "eval=frame")
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_color_shift_filter_in_checkpoint():
    """color_shift Effectがcheckpointのfiltergraphに出ること"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj <= resize(sx=0.5, sy=0.5)\n'
        'obj.time(2) <= color_shift(hue=90) & move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_cshift_test.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=640, height=360, fps=30, background_color="black")
        p.layer(temp_path, priority=0)
        cmd = p.render("_tmp_cshift.mp4", dry_run=True)
        return _filter_found_in_cache(cmd, "hue=h=")
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_rotate_to_filter_in_checkpoint():
    """rotate_to Effectがcheckpointのfiltergraphに出ること"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj <= resize(sx=0.5, sy=0.5)\n'
        'obj.time(2) <= rotate_to(from_deg=0, to_deg=90) & move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_rotto_test.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=640, height=360, fps=30, background_color="black")
        p.layer(temp_path, priority=0)
        cmd = p.render("_tmp_rotto.mp4", dry_run=True)
        return _filter_found_in_cache(cmd, "rotate=angle=")
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_move_survives_bakeable_checkpoint():
    """move(live) + wipe(bakeable) でcheckpoint後もmoveがoverlayに残ること"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj <= resize(sx=0.5, sy=0.5)\n'
        'obj.time(2) <= wipe("left") & move(from_x=0.2, from_y=0.5, to_x=0.8, to_y=0.5, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_move_surv.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=640, height=360, fps=30, background_color="black")
        p.layer(temp_path, priority=0)
        cmd = p.render("_tmp_move_surv.mp4", dry_run=True)
        if not isinstance(cmd, dict):
            return False, f"dictでない: {type(cmd)}"
        main_str = " ".join(cmd["main"])
        has_move = "0.2" in main_str and ("0.8" in main_str or "0.6" in main_str)
        if has_move:
            return True, "move preserved after bakeable checkpoint"
        return False, "move lost after checkpoint"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_shake_is_live():
    """shake(live)がcheckpointに焼かれずoverlayに残ること"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj <= resize(sx=0.5, sy=0.5)\n'
        'obj.time(2) <= shake(amplitude=0.05, frequency=8) & move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_shake_live.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=640, height=360, fps=30, background_color="black")
        p.layer(temp_path, priority=0)
        cmd = p.render("_tmp_shake_live.mp4", dry_run=True)
        if isinstance(cmd, dict):
            main_str = " ".join(cmd["main"])
        else:
            main_str = " ".join(cmd)
        has_shake = "sin(" in main_str and "cos(" in main_str
        if has_shake:
            return True, "shake in overlay"
        return False, "shake NOT in overlay"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_web_deps_invalidation():
    """depsファイルの内容変更でweb cache pathが変わること（touchでは変わらないこと）"""
    with tempfile.NamedTemporaryFile(suffix=".css", delete=False, mode="w") as f:
        f.write("body{}")
        dep_path = f.name
    old = current_project()
    try:
        p = Project()
        p.configure(width=640, height=360, fps=30, background_color="black")
        obj1 = subtitle_box("test", deps=[dep_path])
        path1 = _web_cache_path(obj1, p)
        # touch（内容そのまま）ではキャッシュ鍵が変わらないこと＝移植性
        os.utime(dep_path, None)
        obj_t = subtitle_box("test", deps=[dep_path])
        if _web_cache_path(obj_t, p) != path1:
            activate(old)
            return False, "touchでcache pathが変わった（内容ハッシュでない）"
        # 内容を変更すると鍵が変わること
        with open(dep_path, "w") as f:
            f.write("body{color:red}")
        obj2 = subtitle_box("test", deps=[dep_path])
        path2 = _web_cache_path(obj2, p)
        activate(old)
        if path1 != path2:
            return True, "cache path changed on dep content change"
        return False, f"cache path unchanged: {path1}"
    finally:
        os.unlink(dep_path)
        activate(old)


def check_until_offset_positive():
    """anchor後 pause.until(cue(name) + 0.2) → 0.2秒待ち"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj.time(1) <= move(x=0.5, y=0.5, anchor="center")\n'
        'anchor("A")\n'
        'pause.until(cue("A") + 0.2)\n'
        'obj2 = Object(asset("images/shape_badge.png"))\n'
        'obj2.time(1) <= move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_offset_pos.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        p.layer(temp_path, priority=0)
        p.render("_tmp.mp4", dry_run=True)
        # anchor Aは1.0秒、pause.until(cue("A") + 0.2)は target=1.2秒
        # pause start=1.0 → duration = max(0, 1.2 - 1.0) = 0.2
        # obj2 start = 1.2
        found = [o for o in p.objects if isinstance(o, Object)]
        obj2 = found[-1]
        if abs(obj2.start_time - 1.2) < 0.001:
            return True, f"obj2.start_time={obj2.start_time}"
        return False, f"obj2.start_time={obj2.start_time} (期待: 1.2)"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_until_offset_negative():
    """obj.until(cue(name) - 0.5) → anchor前に終了"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj.time(2) <= move(x=0.5, y=0.5, anchor="center")\n'
        'anchor("B")\n'
        'pause.time(1)\n'
    )
    temp_path1 = _tmp_file("_tmp_offset_neg1.py")
    layer_code2 = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj.until(cue("B") - 0.5)\n'
        'obj.time(3) <= move(x=0.3, y=0.3, anchor="center")\n'
    )
    temp_path2 = _tmp_file("_tmp_offset_neg2.py")
    try:
        with open(temp_path1, "w", encoding="utf-8") as f:
            f.write(layer_code)
        with open(temp_path2, "w", encoding="utf-8") as f:
            f.write(layer_code2)
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        p.layer(temp_path1, priority=0)
        p.layer(temp_path2, priority=1)
        p.render("_tmp.mp4", dry_run=True)
        # anchor B = 2.0, ずらし -0.5 → target=1.5
        # obj start=0 → duration = max(0, 1.5 - 0) = 1.5
        found = [o for o in p.objects if isinstance(o, Object)]
        obj2 = found[-1]
        if abs(obj2.duration - 1.5) < 0.001:
            return True, f"obj.duration={obj2.duration}"
        return False, f"obj.duration={obj2.duration} (期待: 1.5)"
    finally:
        for f in [temp_path1, temp_path2]:
            if os.path.exists(f):
                os.unlink(f)


def check_until_offset_zero_default():
    """ずらしなしの pause.until(name) はアンカーの時刻ちょうど"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj.time(2) <= move(x=0.5, y=0.5, anchor="center")\n'
        'anchor("C")\n'
        'pause.until("C")\n'
        'obj2 = Object(asset("images/shape_badge.png"))\n'
        'obj2.time(1) <= move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_offset_zero.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        p.layer(temp_path, priority=0)
        p.render("_tmp.mp4", dry_run=True)
        # anchor C=2.0, pause.until("C") → duration=0 (既にat anchor)
        # obj2 start=2.0
        found = [o for o in p.objects if isinstance(o, Object)]
        obj2 = found[-1]
        if abs(obj2.start_time - 2.0) < 0.001:
            return True, f"obj2.start_time={obj2.start_time} (従来互換)"
        return False, f"obj2.start_time={obj2.start_time} (期待: 2.0)"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_tag_name_anchors():
    """名札 obj.tag(name) で .start/.end アンカーが自動生成"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj.tag("s1").time(1.5) <= move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_name_anchor.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        p.layer(temp_path, priority=0)
        p.render("_tmp.mp4", dry_run=True)
        start = p._anchors.get("s1.start")
        end = p._anchors.get("s1.end")
        if start is not None and end is not None:
            if abs(start - 0.0) < 0.001 and abs(end - 1.5) < 0.001:
                return True, f"s1.start={start}, s1.end={end}"
            return False, f"s1.start={start}, s1.end={end} (期待: 0.0, 1.5)"
        return False, f"アンカー未生成: start={start}, end={end}"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_tag_name_duplicate():
    """名札の X.start と別レイヤーの anchor('X.start') は衝突として止める（RuntimeError）"""
    layer_code1 = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj.tag("dup").time(1) <= move(x=0.5, y=0.5, anchor="center")\n'
    )
    layer_code2 = (
        'from scriptvedit import *\n'
        'anchor("dup.start")\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj.time(1) <= move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp1 = _tmp_file("_tmp_name_dup1.py")
    temp2 = _tmp_file("_tmp_name_dup2.py")
    try:
        with open(temp1, "w", encoding="utf-8") as f:
            f.write(layer_code1)
        with open(temp2, "w", encoding="utf-8") as f:
            f.write(layer_code2)
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        p.layer(temp1, priority=0)
        p.layer(temp2, priority=1)
        # 名札の dup.start も anchor() と同じ重複管理（_register_anchor_owner）に載る
        return _cue_expect(lambda: p.render("_tmp.mp4", dry_run=True), RuntimeError,
                           ("dup.start", "再定義は禁止"))
    finally:
        for f in [temp1, temp2]:
            if os.path.exists(f):
                os.unlink(f)


def check_tag_name_with_until():
    """名札の .end を pause.until で参照"""
    layer_code1 = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj.tag("scene1").time(2) <= move(x=0.5, y=0.5, anchor="center")\n'
    )
    layer_code2 = (
        'from scriptvedit import *\n'
        'pause.until("scene1.end")\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj.time(1) <= move(x=0.3, y=0.3, anchor="center")\n'
    )
    temp1 = _tmp_file("_tmp_name_until1.py")
    temp2 = _tmp_file("_tmp_name_until2.py")
    try:
        with open(temp1, "w", encoding="utf-8") as f:
            f.write(layer_code1)
        with open(temp2, "w", encoding="utf-8") as f:
            f.write(layer_code2)
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        p.layer(temp1, priority=0)
        p.layer(temp2, priority=1)
        p.render("_tmp.mp4", dry_run=True)
        # layer2: pause.until("scene1.end") → scene1.end=2.0
        # obj start=2.0
        found = [o for o in p.objects if isinstance(o, Object)]
        obj2 = found[-1]
        if abs(obj2.start_time - 2.0) < 0.001:
            return True, f"pause.until(scene1.end) → obj2.start={obj2.start_time}"
        return False, f"obj2.start_time={obj2.start_time} (期待: 2.0)"
    finally:
        for f in [temp1, temp2]:
            if os.path.exists(f):
                os.unlink(f)


def check_show_no_advance():
    """show() で current_time が進まない"""
    layer_code = (
        'from scriptvedit import *\n'
        'bg = Object(asset("images/shape_badge.png"))\n'
        'bg.time(6) <= move(x=0.5, y=0.5, anchor="center")\n'
        'a = Object(asset("images/shape_badge.png"))\n'
        'a.show(6) <= move(x=0.3, y=0.3, anchor="center")\n'
        'b = Object(asset("images/shape_badge.png"))\n'
        'b.time(1) <= move(x=0.7, y=0.7, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_show_noadvance.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        p.layer(temp_path, priority=0)
        p.render("_tmp.mp4", dry_run=True)
        found = [o for o in p.objects if isinstance(o, Object)]
        bg, a, b = found[0], found[1], found[2]
        # bg: start=0, dur=6 → current_time=6
        # a: show(6) → start=6, advance=False → current_time=6 のまま
        # b: time(1) → start=6, dur=1
        if abs(a.start_time - 6.0) < 0.001 and abs(b.start_time - 6.0) < 0.001:
            return True, f"a.start={a.start_time}, b.start={b.start_time} (current_time非進行)"
        return False, f"a.start={a.start_time}, b.start={b.start_time}"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_show_until_with_anchor():
    """show_until がanchor確定後にduration正しくなる"""
    # show_until は「同時表示」なので基準アイテムより前に置く。後ろに置くと
    # 開始時刻＝アンカー時刻になって尺0（＝不可視）になるが、それは
    # tests/test_until_zero_duration.py が RuntimeError として固定している。
    layer_code = (
        'from scriptvedit import *\n'
        'overlay = Object(asset("images/shape_badge.png"))\n'
        'overlay.show_until("main.end") <= move(x=0.3, y=0.3, anchor="center")\n'
        'obj1 = Object(asset("images/shape_badge.png"))\n'
        'obj1.tag("main").time(3) <= move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_show_until.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        p.layer(temp_path, priority=0)
        p.render("_tmp.mp4", dry_run=True)
        found = [o for o in p.objects if isinstance(o, Object)]
        overlay = found[0]
        # overlay は show_until なので開始0・非進行のまま main.end=3.0 まで伸びる
        if overlay.start_time != 0:
            return False, f"show_until が開始時刻を進めた: start={overlay.start_time}"
        if overlay.duration != 3.0:
            return False, f"アンカーまで伸びていない: dur={overlay.duration}"
        return True, f"overlay.start={overlay.start_time}, dur={overlay.duration}"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_show_priority_override():
    """show(priority=10) で z-order が変わる"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj.show(3, priority=10) <= move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_show_priority.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=320, height=240, fps=1, background_color="black")
        p.layer(temp_path, priority=0)
        p.render("_tmp.mp4", dry_run=True)
        found = [o for o in p.objects if isinstance(o, Object)]
        obj = found[0]
        if obj.priority == 10:
            return True, f"priority={obj.priority}"
        return False, f"priority={obj.priority} (期待: 10)"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_compute_removes_from_objects():
    """compute() で Project.objects から除外"""
    p = Project()
    p.configure(width=320, height=240, fps=1, background_color="black")
    obj = Object(asset("images/shape_badge.png"))
    obj <= resize(sx=0.5, sy=0.5)
    # compute前: objectsに含まれる
    before = obj in p.objects
    obj.compute()
    # compute後: objectsから除外
    after = obj in p.objects
    if before and not after:
        return True, "compute前: objects内, compute後: objects外"
    return False, f"before={before}, after={after}"


def check_compute_live_effect_error():
    """compute() で live Effect 使用時にエラー"""
    p = Project()
    p.configure(width=320, height=240, fps=1, background_color="black")
    obj = Object(asset("images/shape_badge.png"))
    obj <= resize(sx=0.5, sy=0.5)
    obj.effects.append(move(x=0.5, y=0.5))
    try:
        obj.compute()
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "live" in msg or "move" in msg:
            return True, msg[:60]
        return False, f"メッセージが不適切: {msg}"


def check_compute_returns_object():
    """compute() の戻り値が Object"""
    p = Project()
    p.configure(width=320, height=240, fps=1, background_color="black")
    obj = Object(asset("images/shape_badge.png"))
    obj <= resize(sx=0.5, sy=0.5)
    result = obj.compute()
    if isinstance(result, Object):
        return True, f"戻り値はObject, source={os.path.basename(result.source)}"
    return False, f"戻り値の型: {type(result)}"


def check_chroma_key_similarity_range():
    """chroma_key similarity範囲外 → ValueError"""
    try:
        chroma_key("green", similarity=1.5)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "similarity" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_chroma_key_bad_color():
    """chroma_key 不正な16進色 → ValueError"""
    try:
        chroma_key("#12345")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "RRGGBB" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_vignette_both_args():
    """vignette angle+strength同時指定 → ValueError"""
    try:
        vignette(angle=0.5, strength=0.5)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "angle" in msg and "strength" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_pixelize_expr_rejected():
    """pixelize size=Expr → ValueError（定数のみの明示エラー）"""
    try:
        pixelize(lambda u: 8 + u * 24)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "定数" in msg:
            return True, msg.split('\n')[0]
        return False, f"メッセージが不適切: {msg}"


def check_glow_intensity_range():
    """glow intensity範囲外 → ValueError"""
    try:
        glow(radius=8, intensity=1.5)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "intensity" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_lut_missing_file():
    """lut ファイル不在 → ValueError"""
    try:
        lut("__no_such_lut__.cube")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "見つかりません" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_lut_bad_ext():
    """lut 未対応拡張子 → ValueError"""
    temp_path = _tmp_file("_tmp_lut.txt")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write("dummy")
        lut(temp_path)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "未対応" in msg and ".cube" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_glitch_interval_range():
    """glitch interval=0 → ValueError"""
    try:
        glitch(strength=1.0, interval=0)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "interval" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_perspective_warp_non_numeric():
    """perspective_warp 非数値座標 → ValueError"""
    try:
        perspective_warp(0, 0, "300", 50, 0, 200, 300, 180)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "x1" in msg and "数値" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_lens_k1_range():
    """lens k1範囲外 → ValueError"""
    try:
        lens(k1=2.0)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "k1" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_drop_shadow_bad_color():
    """drop_shadow 未対応の色名 → ValueError"""
    try:
        drop_shadow(color="not_a_color")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "色名" in msg:
            return True, msg.split('\n')[0]
        return False, f"メッセージが不適切: {msg}"


def check_outline_width_range():
    """outline width=0 → ValueError"""
    try:
        outline(width=0)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "width" in msg and "1" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_slideshow_one_image():
    """slideshow 画像1枚 → ValueError"""
    try:
        slideshow([asset("images/shape_badge.png")])
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "2枚以上" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_slideshow_unknown_transition():
    """slideshow 未知のtransition名 → ValueError"""
    try:
        slideshow([asset("images/shape_badge.png"), asset("images/shape_figure.png")],
                  transition="explode")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "explode" in msg and "fade" in msg:
            return True, msg.split('\n')[0]
        return False, f"メッセージが不適切: {msg}"


def check_slideshow_tdur_too_long():
    """slideshow t_dur >= each → ValueError"""
    try:
        slideshow([asset("images/shape_badge.png"), asset("images/shape_figure.png")],
                  each=1.0, t_dur=1.0)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "t_dur" in msg and "each" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_transition_with_effects():
    """transition 加工済みObject → ValueError（compute()の案内）"""
    p = Project()
    p.configure(width=320, height=240, fps=1, background_color="black")
    a = Object(asset("images/shape_badge.png")).time(2)
    a <= resize(sx=0.5, sy=0.5)
    b = Object(asset("images/shape_figure.png")).time(2)
    try:
        transition(a, b)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "compute()" in msg:
            return True, msg.split('\n')[0]
        return False, f"メッセージが不適切: {msg}"


def check_transition_image_needs_time():
    """transition 画像に.time()未指定 → ValueError"""
    p = Project()
    p.configure(width=320, height=240, fps=1, background_color="black")
    a = Object(asset("images/shape_badge.png"))
    b = Object(asset("images/shape_figure.png")).time(2)
    try:
        transition(a, b)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if ".time" in msg:
            return True, msg
        return False, f"メッセージが不適切: {msg}"


def check_transition_consumes_objects():
    """transition 両Objectがタイムラインから除外されること"""
    p = Project()
    p.configure(width=320, height=240, fps=1, background_color="black")
    p._mode = "plan"  # 生成をスキップ
    a = Object(asset("images/shape_badge.png")).time(2)
    b = Object(asset("images/shape_figure.png")).time(2)
    tr = transition(a, b, kind="fade", duration=0.5)
    if a in p.objects or b in p.objects:
        return False, "消費されたObjectがobjectsに残っています"
    if tr not in p.objects:
        return False, "合成Objectがobjectsに登録されていません"
    if tr._resolved_length != 3.5:
        return False, f"合成尺が不正: {tr._resolved_length} (期待: 3.5)"
    return True, f"合成Object生成 source={os.path.basename(tr.source)}, 尺=3.5"


def check_glow_filter_in_checkpoint():
    """glow Effect（split/blend複合チェーン）がcheckpointのfiltergraphに出ること"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj <= resize(sx=0.5, sy=0.5)\n'
        'obj.time(2) <= glow(radius=8, intensity=0.8) & move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_glow_test.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=640, height=360, fps=30, background_color="black")
        p.layer(temp_path, priority=0)
        cmd = p.render("_tmp_glow.mp4", dry_run=True)
        ok1, msg1 = _filter_found_in_cache(cmd, "gblur=sigma=8")
        if not ok1:
            return ok1, msg1
        return _filter_found_in_cache(cmd, "blend=all_mode=screen:all_opacity=0.8")
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_drop_shadow_filter_in_checkpoint():
    """drop_shadow Effect（split/overlay複合チェーン）がcheckpointに出ること"""
    layer_code = (
        'from scriptvedit import *\n'
        'obj = Object(asset("images/shape_badge.png"))\n'
        'obj <= resize(sx=0.5, sy=0.5)\n'
        'obj.time(2) <= drop_shadow(dx=8, dy=8, blur=6) & move(x=0.5, y=0.5, anchor="center")\n'
    )
    temp_path = _tmp_file("_tmp_dshadow_test.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = Project()
        p.configure(width=640, height=360, fps=30, background_color="black")
        p.layer(temp_path, priority=0)
        cmd = p.render("_tmp_dshadow.mp4", dry_run=True)
        ok1, msg1 = _filter_found_in_cache(cmd, "gblur=sigma=6")
        if not ok1:
            return ok1, msg1
        return _filter_found_in_cache(cmd, "alpha(X")
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def _mk_project():
    p = Project()
    p.configure(width=640, height=360, fps=30, background_color="black")
    return p


def check_text_font_missing():
    """text: 存在しないフォント → FileNotFoundError"""
    _mk_project()
    try:
        text("あ", font="C:/no/such/font.ttc")
        return False, "例外が発生しませんでした"
    except FileNotFoundError as e:
        msg = str(e)
        return (True, msg.split("\n")[0]) if "フォント" in msg else (False, msg)


def check_text_size_expr_rejected():
    """text: size=Expr → ValueError（FFmpeg 8.0 fontsize式SEGV回避）"""
    _mk_project()
    try:
        text("あ", size=lambda u: 40 + 20 * u)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg.split("\n")[0]) if "定数" in msg else (False, msg)


def check_text_bad_anchor():
    """text: 未知のanchor → ValueError"""
    _mk_project()
    try:
        text("あ", anchor="middle")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "anchor" in msg else (False, msg)


def check_text_time_omit():
    """text: time()省略 → TypeError（画像/テキストは尺必須）"""
    _mk_project()
    t = text("あ")
    try:
        t.time()
        return False, "例外が発生しませんでした"
    except TypeError as e:
        msg = str(e)
        return (True, msg.split("\n")[0]) if "テキスト" in msg else (False, msg)


def check_text_border_negative():
    """text: border負値 → ValueError"""
    _mk_project()
    try:
        text("あ", border=-1)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "border" in msg else (False, msg)


def check_text_border_expr_rejected():
    """text: border=lambda → ValueError（定数のみ）"""
    _mk_project()
    try:
        text("あ", border=lambda u: u * 4)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "border" in msg and "定数" in msg else (False, msg)


def check_text_shadow_bad_shape():
    """text: shadowが2要素タプルでない → ValueError"""
    _mk_project()
    for bad in (5, (1,), (1, 2, 3), "2,2"):
        try:
            text("あ", shadow=bad)
            return False, f"例外が発生しませんでした: shadow={bad!r}"
        except ValueError as e:
            if "shadow" not in str(e):
                return False, f"メッセージが不適切: {e}"
    return True, "shadow形状の検証OK（4パターン）"


def check_typewriter_bad_cps():
    """typewriter: cps<=0 → ValueError"""
    _mk_project()
    try:
        typewriter("あ", cps=0)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "cps" in msg else (False, msg)


def check_counter_float_format():
    """counter: 未対応の変換指定（%s 等）・ゼロ埋めと小数の併用 → ValueError"""
    _mk_project()
    for fmt, key in (("%s", "変換指定"), ("%08.2f", "併用"), ("%d %d", "1個")):
        try:
            counter(0, 10, format=fmt)
            return False, f"例外が発生しませんでした: {fmt}"
        except ValueError as e:
            if key not in str(e):
                return False, str(e)
    return True, "未対応の書式を拒否"


def check_counter_apostrophe_format():
    """counter: formatリテラルにアポストロフィ → ValueError（inline不可）"""
    _mk_project()
    try:
        counter(0, 10, format="it's %d")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg.split("\n")[0]) if "アポストロフィ" in msg else (False, msg)


def check_subtitles_missing_file():
    """subtitles: SRTファイル不在 → FileNotFoundError"""
    _mk_project()
    try:
        subtitles("__no_such__.srt")
        return False, "例外が発生しませんでした"
    except FileNotFoundError as e:
        msg = str(e)
        return (True, msg) if "字幕" in msg else (False, msg)


def check_subtitles_bad_ext():
    """subtitles: 非対応拡張子 → ValueError"""
    _mk_project()
    tmp = _tmp_file("_tmp_subs.txt")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("x")
    try:
        subtitles(tmp)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "拡張子" in msg else (False, msg)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_duck_under_non_object():
    """duck_under: other非Object → TypeError"""
    try:
        duck_under("not_an_object")
        return False, "例外が発生しませんでした"
    except TypeError as e:
        msg = str(e)
        return (True, msg) if "other" in msg else (False, msg)


def check_duck_under_other_not_in_project():
    """duck_under: other が再生対象外 → ValueError（レンダ時）"""
    _require_asset("audio/効果音.mp3")
    layer_code = (
        "from scriptvedit import *\n"
        "narr = Object(asset(\"audio/効果音.mp3\"))\n"
        "narr.time(2) <= adelete()\n"  # 音声を除外
        "bgm = Object(asset(\"audio/bgm_loop.mp3\"))\n"
        "bgm.time(3) <= duck_under(narr)\n"
    )
    tmp = _tmp_file("_tmp_duck.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = _mk_project()
        p.layer(tmp, priority=0)
        p.render("_tmp.mp4", dry_run=True)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg.split("\n")[0]) if "duck_under" in msg else (False, msg)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_audio_sequence_too_few():
    """audio_sequence: 入力1つ → ValueError"""
    _mk_project()
    try:
        audio_sequence(asset("audio/bgm_loop.mp3"))
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "2つ以上" in msg else (False, msg)


def check_audio_sequence_non_audio():
    """audio_sequence: 画像パス → ValueError"""
    _mk_project()
    try:
        audio_sequence(asset("images/shape_badge.png"), asset("audio/bgm_loop.mp3"))
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "音声" in msg else (False, msg)


def check_sfx_missing_source():
    """sfx: ソース不在 → FileNotFoundError"""
    _mk_project()
    try:
        sfx("__no_such__.mp3", at=[0.5])
        return False, "例外が発生しませんでした"
    except FileNotFoundError as e:
        msg = str(e)
        return (True, msg) if "見つかりません" in msg else (False, msg)


def check_sfx_empty_at():
    """sfx: at空リスト → ValueError"""
    _mk_project()
    try:
        sfx(_require_asset("audio/効果音.mp3"), at=[])
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "at" in msg else (False, msg)


def check_audio_viz_bad_kind():
    """audio_viz: 未知kind → ValueError"""
    _mk_project()
    try:
        audio_viz(asset("audio/bgm_loop.mp3"), kind="bogus")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "kind" in msg else (False, msg)


def check_audio_viz_missing_source():
    """audio_viz: ソース不在 → FileNotFoundError"""
    _mk_project()
    try:
        audio_viz("__no_such__.mp3")
        return False, "例外が発生しませんでした"
    except FileNotFoundError as e:
        msg = str(e)
        return (True, msg) if "見つかりません" in msg else (False, msg)


def check_normalize_audio_range():
    """normalize_audio: target範囲外 → ValueError"""
    p = _mk_project()
    try:
        p.normalize_audio(10)  # 0より大きいLUFSは不正
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "target" in msg else (False, msg)


def check_normalize_audio_removed_args():
    """normalize_audio: 消した mode・lra（audio M4）を渡すと TypeError"""
    msgs = []
    for kw in ({"mode": "linear"}, {"lra": 11}):
        p = _mk_project()
        try:
            p.normalize_audio(-14, **kw)
            return False, f"{kw} で例外が発生しませんでした"
        except TypeError as e:
            msg = str(e)
            if next(iter(kw)) not in msg:
                return False, msg
            msgs.append(msg)
    return True, " / ".join(msgs)


def check_text_drawtext_in_cmd():
    """text: 生成コマンドに drawtext と textfile が出ること"""
    layer_code = (
        "from scriptvedit import *\n"
        "t = text(\"日本語: 100% 'x'\")\n"
        "t.time(2) <= fade(lambda u: u)\n"
    )
    tmp = _tmp_file("_tmp_text.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = _mk_project()
        p.layer(tmp, priority=0)
        cmd = p.render("_tmp.mp4", dry_run=True)
        s = " ".join(cmd["main"])
        if "drawtext" in s and "textfile=" in s:
            return True, "drawtext+textfile 出力OK"
        return False, "drawtext/textfile が見つからない"
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _text_dry_run_cmd(layer_body):
    """テキスト系レイヤーを dry_run してメインコマンド文字列を返すヘルパー"""
    layer_code = "from scriptvedit import *\n" + layer_body
    tmp = _tmp_file("_tmp_text_deco.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = _mk_project()
        p.layer(tmp, priority=0)
        cmd = p.render("_tmp.mp4", dry_run=True)
        return " ".join(cmd["main"])
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_text_border_shadow_in_cmd():
    """text: border/shadow指定 → drawtextに borderw/bordercolor/shadowx/y/color"""
    s = _text_dry_run_cmd(
        "t = text('縁取り', border=3, border_color='black@0.8',\n"
        "         shadow=(2, 2), shadow_color='gray@0.5')\n"
        "t.time(2)\n")
    expected = ("borderw=3:bordercolor=black@0.8",
                "shadowx=2:shadowy=2:shadowcolor=gray@0.5")
    for e in expected:
        if e not in s:
            return False, f"'{e}' が生成コマンドに見つからない"
    return True, "borderw/bordercolor/shadowx/shadowy/shadowcolor 出力OK"


def check_text_default_no_border_shadow():
    """text: 既定値では borderw/shadowx 等を一切出力しない（既存出力と不変）"""
    s = _text_dry_run_cmd(
        "t = text('既定')\n"
        "t.time(2)\n")
    for bad in ("borderw", "bordercolor", "shadowx", "shadowy", "shadowcolor"):
        if bad in s:
            return False, f"既定値なのに '{bad}' が出力された"
    return True, "既定値で縁取り・影オプション非出力OK"


def check_typewriter_counter_border_in_cmd():
    """typewriter/counter: border指定がdrawtextに反映される"""
    s = _text_dry_run_cmd(
        "tw = typewriter('あい', cps=5, border=2)\n"
        "tw.time(2)\n"
        "c = counter(0, 10, border=2, shadow=(1, 1))\n"
        "c.time(2)\n")
    if s.count("borderw=2:bordercolor=black") < 3:  # typewriter2文字分 + counter
        return False, "typewriter/counter の borderw 出力が不足"
    if "shadowx=1:shadowy=1:shadowcolor=black@0.6" not in s:
        return False, "counter の shadow 出力が見つからない"
    return True, "typewriter/counter の縁取り・影 出力OK"


def check_loudnorm_in_cmd():
    """normalize_audio: main は一定の増幅（表記）で、測定の loudnorm は cache 側に出ること"""
    layer_code = (
        "from scriptvedit import *\n"
        "bgm = Object(asset(\"audio/bgm_loop.mp3\"))\n"
        "bgm.time(3)\n"
    )
    tmp = _tmp_file("_tmp_ln.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = _mk_project()
        p.normalize_audio(-16)
        p.layer(tmp, priority=0)
        cmd = p.render("_tmp.mp4", dry_run=True)
        s = " ".join(cmd["main"])
        if "volume=<MEASURED_GAIN>dB" not in s or "loudnorm" in s:
            return False, "main の増幅の表記が無い（または loudnorm が残る）"
        measured = [c for c in cmd["cache"].values()
                    if "loudnorm=print_format=json" in " ".join(c)]
        return (True, "増幅の表記と測定コマンド OK") if measured else (False, "測定コマンド欠落")
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_explode_to_not_last():
    """explode_to の後に bakeable op → エラー"""
    layer = (
        "from scriptvedit import *\n"
        "o = Object(asset(\"images/shape_badge.png\"))\n"
        "o.time(2) <= explode_to()\n"
        "o <= scale(1.2)\n"
    )
    tmp = _tmp_file("_tmp_expl.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer)
        p = _mk_project()
        p.layer(tmp, priority=0)
        p.render("_tmp.mp4", dry_run=True)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        return (True, str(e).split("\n")[0]) if "explode_to" in str(e) else (False, str(e)[:60])
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_explode_to_needs_duration():
    """explode_to を含む画像に time() 未指定 → エラー"""
    layer = (
        "from scriptvedit import *\n"
        "o = Object(asset(\"images/shape_badge.png\"))\n"
        "o <= explode_to()\n"
        "o <= move(x=0.5, y=0.5)\n"
    )
    tmp = _tmp_file("_tmp_expl2.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer)
        p = _mk_project()
        p.layer(tmp, priority=0)
        p.render("_tmp.mp4", dry_run=True)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        return (True, str(e).split("\n")[0]) if "時間" in str(e) else (False, str(e)[:60])
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_assemble_from_non_object():
    """assemble_from の source が非Object → TypeError"""
    try:
        assemble_from("notanobject")
        return False, "例外が発生しませんでした"
    except TypeError as e:
        return True, str(e)[:60]


def check_two_terminal_effects():
    """morph_to と explode_to を同時指定 → エラー"""
    layer = (
        "from scriptvedit import *\n"
        "tgt = Object(asset(\"images/shape_figure.png\"))\n"
        "o = Object(asset(\"images/shape_badge.png\"))\n"
        "o.time(2) <= morph_to(tgt)\n"
        "o <= explode_to()\n"
    )
    tmp = _tmp_file("_tmp_two.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer)
        p = _mk_project()
        p.layer(tmp, priority=0)
        p.render("_tmp.mp4", dry_run=True)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        return (True, str(e).split("\n")[0]) if "1回" in str(e) else (False, str(e)[:60])
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_move_along_too_few():
    """move_along: 点が1つ → ValueError"""
    try:
        move_along([(0.5, 0.5)])
        return False, "例外が発生しませんでした"
    except ValueError as e:
        return True, str(e)[:60]


def check_path_bezier_bad_count():
    """path_bezier: 制御点数が 3n+1 でない → ValueError"""
    try:
        path_bezier((0, 0), (1, 1), (0.5, 0.5))  # 3点 → 不正
        return False, "例外が発生しませんでした"
    except ValueError as e:
        return True, str(e)[:60]


def check_group_non_object():
    """group: 非Object → TypeError"""
    try:
        group(Object(asset("images/shape_badge.png")), "x")
        return False, "例外が発生しませんでした"
    except TypeError as e:
        return True, str(e)[:60]


def check_grid_on_non_image():
    """grid: 音声素材 → TypeError"""
    try:
        o = Object(asset("audio/bgm_loop.mp3"))
        o.grid(2, 2)
        return False, "例外が発生しませんでした"
    except TypeError as e:
        return True, str(e)[:60]


def check_render_window_bad_range():
    """render: end <= start → ValueError"""
    layer = (
        "from scriptvedit import *\n"
        "o = Object(asset(\"images/shape_badge.png\"))\n"
        "o.time(3) <= move(x=0.5, y=0.5)\n"
    )
    tmp = _tmp_file("_tmp_win.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer)
        p = _mk_project()
        p.layer(tmp, priority=0)
        p.render("_tmp.mp4", dry_run=True, start=3, end=2)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        return (True, str(e).split("\n")[0]) if "end" in str(e) else (False, str(e)[:60])
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_inertia_bad_damping():
    """inertia: damping<=0 → ValueError"""
    try:
        inertia(0.5, 0.0, damping=0)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        return True, str(e)[:60]


def check_perlin_bad_octaves():
    """perlin: octaves<1 → ValueError"""
    try:
        perlin(0.5, octaves=0)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        return True, str(e)[:60]


def check_look_at_bad_path():
    """look_at: パス以外 → TypeError"""
    try:
        look_at("notapath")
        return False, "例外が発生しませんでした"
    except TypeError as e:
        return True, str(e)[:60]


def check_param_cli_override():
    """p.param: --param name=値 で上書きされる"""
    old = list(sys.argv)
    try:
        sys.argv = ["x", "--param", "greeting=こんにちは"]
        p = _mk_project()
        val = p.param("greeting", "無題")
        return (True, val) if val == "こんにちは" else (False, f"取得値={val}")
    finally:
        sys.argv = old


def check_marker_in_cmd():
    """p.marker: 生成コマンドに ffmetadata/-map_metadata が出る"""
    layer = (
        "from scriptvedit import *\n"
        "o = Object(asset(\"images/shape_badge.png\"))\n"
        "o.time(4) <= move(x=0.5, y=0.5)\n"
    )
    tmp = _tmp_file("_tmp_mrk.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer)
        p = _mk_project()
        p.marker(0, "A")
        p.marker(2, "B")
        p.layer(tmp, priority=0)
        cmd = p.render("_tmp.mp4", dry_run=True)
        s = " ".join(cmd["main"])
        ok = "ffmetadata" in s and "-map_metadata" in s
        return (True, "チャプター埋め込みOK") if ok else (False, "ffmetadata欠落")
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_explode_produces_particle_cache():
    """explode_to: dry_runでparticle .mkv キャッシュコマンドが出る"""
    layer = (
        "from scriptvedit import *\n"
        "o = Object(asset(\"images/shape_badge.png\"))\n"
        "o.time(2) <= explode_to()\n"
    )
    tmp = _tmp_file("_tmp_pc.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer)
        p = _mk_project()
        p.layer(tmp, priority=0)
        res = p.render("_tmp.mp4", dry_run=True)
        if not isinstance(res, dict):
            return False, "cacheコマンドが返りませんでした"
        has_particle = any("particle" in k.replace("\\", "/") and k.endswith(".mkv")
                           for k in res["cache"])
        return (True, "particleキャッシュOK") if has_particle else (False, "particle欠落")
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_bad_preset_suggest():
    """不正preset名 → ValueError かつ suggest（もしかして）"""
    p = Project()
    try:
        p.configure(preset="shortz")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "shortz" in msg and "もしかして" in msg and "shorts" in msg:
            return True, msg.split("\n")[0]
        return False, f"メッセージが不適切: {msg}"


def check_bad_encoder_suggest():
    """不正encoder名 → ValueError かつ suggest"""
    p = Project()
    try:
        p.configure(encoder="libx246")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "libx246" in msg and "もしかして" in msg:
            return True, msg.split("\n")[0]
        return False, f"メッセージが不適切: {msg}"


def check_configure_typo_suggest():
    """configureキーtypo → suggest（widht→width）"""
    p = Project()
    try:
        p.configure(widht=1280)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "もしかして" in msg and "width" in msg:
            return True, msg.split("\n")[0]
        return False, f"suggestが出ませんでした: {msg}"


def check_encoder_fallback():
    """未対応エンコーダ指定は libx264 へフォールバックし例外を投げない"""
    import warnings as _w
    p = Project()
    with _w.catch_warnings():
        _w.simplefilter("ignore")
        p.configure(encoder="nvenc")
    # 環境により nvenc 有無が異なる: h264_nvenc（利用可）か libx264（フォールバック）
    if p._encoder_cv in ("h264_nvenc", "libx264"):
        return True, f"encoder解決: {p._encoder_cv}"
    return False, f"予期しないencoder: {p._encoder_cv}"


def check_preset_sets_dimensions():
    """preset='square' で width/height/fps が設定される"""
    p = Project()
    p.configure(preset="square")
    if (p.width, p.height) == (1080, 1080):
        return True, f"{p.width}x{p.height}"
    return False, f"寸法不正: {p.width}x{p.height}"


def check_preset_override():
    """preset の後に width 個別指定で上書きできる"""
    p = Project()
    p.configure(preset="hd", width=1000)
    if p.width == 1000 and p.height == 1080:
        return True, f"{p.width}x{p.height}"
    return False, f"上書き失敗: {p.width}x{p.height}"


def check_gif_output_format():
    """.gif 出力で palettegen/paletteuse が cmd に出る"""
    layer = (
        "from scriptvedit import *\n"
        "o = Object(asset(\"images/shape_badge.png\"))\n"
        "o.time(2) <= move(x=0.5, y=0.5, anchor='center')\n"
    )
    tmp = _tmp_file("_tmp_gif.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer)
        p = _mk_project()
        p.layer(tmp, priority=0)
        cmd = p.render("_tmp.gif", dry_run=True)
        s = " ".join(cmd["main"])
        if "palettegen" in s and "paletteuse" in s and "-an" in cmd["main"]:
            return True, "GIFパレット出力OK"
        return False, f"パレット欠落: {s[-120:]}"
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_alpha_webm_format():
    """.webm + alpha=True で透明背景 + yuva420p"""
    layer = (
        "from scriptvedit import *\n"
        "o = Object(asset(\"images/shape_badge.png\"))\n"
        "o.time(2) <= move(x=0.5, y=0.5, anchor='center')\n"
    )
    tmp = _tmp_file("_tmp_webm.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer)
        p = _mk_project()
        p.layer(tmp, priority=0)
        cmd = p.render("_tmp.webm", dry_run=True, alpha=True)
        s = " ".join(cmd["main"])
        if "yuva420p" in s and "black@0.0" in s and "libvpx-vp9" in s:
            return True, "透過webm出力OK"
        return False, f"透過設定欠落: {s[:160]}"
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_draft_key_separation():
    """draft と本番でチェックポイント鍵が共有される（中間物は同一内容のため）

    以前は draft 時に鍵へ rq=draft を混ぜて分離していたが、生成される中間物の
    内容は draft/本番で同一のため、分離すると本番↔draft で全キャッシュミスに
    なり無駄な再生成が起きる。よって鍵は共有されるのが正しい。

    鍵分離用のグローバル _ACTIVE_QUALITY は「書き込みだけで読み出しが無い
    死んだ状態」だったため撤去済み（監査 項目15a）。ここでは実際のレンダ経路
    （draft=True / draft=False）が同じチェックポイントパスを指すことを見る。"""
    import tempfile
    from scriptvedit import Project

    layer_dir = tempfile.mkdtemp()
    layer_path = os.path.join(layer_dir, "draftkey.py")
    src = asset("images/shape_badge.png").replace("\\", "/")
    with open(layer_path, "w", encoding="utf-8") as f:
        f.write("from scriptvedit import *\n"
                f"Object({src!r}).time(1) <= resize(sx=0.5, sy=0.5)\n")

    def _checkpoints(draft):
        p = Project()
        p.configure(width=64, height=36, fps=10)
        p.layer(layer_path)
        result = p.render(os.path.join(layer_dir, "o.mp4"),
                          dry_run=True, draft=draft)
        return sorted(k for k in result["cache"] if "checkpoint" in k)

    final_paths = _checkpoints(False)
    draft_paths = _checkpoints(True)
    if not final_paths:
        return False, "チェックポイントが計画されていない（テストの前提崩れ）"
    if final_paths == draft_paths:
        return True, "draft/final鍵共有OK（無駄な再生成なし）"
    return False, f"鍵が分離している: {final_paths} != {draft_paths}"


def check_voice_without_tts_module():
    """voice()（tts依存が使えない環境想定）: scriptvedit.tts 経由の呼び出し形が正しい

    VOICEVOX未起動でも ImportError/ConnectionError の適切な例外になることを確認。
    """
    from scriptvedit import voice
    try:
        voice("テスト", speaker=1)
        return True, "voice実行成功（VOICEVOX起動中）"
    except (ImportError, ConnectionError, TimeoutError, RuntimeError) as e:
        # tts依存不在 or VOICEVOX未起動: いずれも想定内の親切なエラー
        return True, f"想定内エラー: {type(e).__name__}"
    except Exception as e:
        return False, f"予期しない例外: {type(e).__name__}: {e}"


def check_inspect_report_text():
    """inspect()（out_html省略）でテキストレポート文字列を返す"""
    layer = (
        "from scriptvedit import *\n"
        "o = Object(asset(\"images/shape_badge.png\"))\n"
        "o.time(2) <= move(x=0.5, y=0.5, anchor='center')\n"
    )
    tmp = _tmp_file("_tmp_insp.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer)
        p = _mk_project()
        p.layer(tmp, priority=0)
        p.render("_tmp.mp4", dry_run=True)
        rep = p.inspect()
        if isinstance(rep, str) and "タイムライン" in rep:
            return True, "レポート生成OK"
        return False, f"レポート不正: {type(rep)}"
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_alpha_on_mp4_rejected():
    """alpha=True を .mp4(非透過コンテナ)で指定 → ValueError（黒潰れ防止）"""
    layer = (
        "from scriptvedit import *\n"
        "o = Object(asset(\"images/shape_badge.png\"))\n"
        "o.time(2) <= move(x=0.5, y=0.5, anchor='center')\n"
    )
    tmp = _tmp_file("_tmp_alpha_mp4.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer)
        p = _mk_project()
        p.layer(tmp, priority=0)
        p.render("_tmp_alpha.mp4", dry_run=True, alpha=True)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "alpha=True" in msg and (".webm" in msg or "透過" in msg):
            return True, msg.split("\n")[0]
        return False, f"メッセージが不適切: {msg}"
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_audio_sequence_short_crossfade():
    """audio_sequence: 素材長 < crossfade → ValueError"""
    try:
        # bgm_loop.mp3 は約31秒。crossfade=100 は素材長を超える
        audio_sequence(asset("audio/bgm_loop.mp3"), asset("audio/bgm_loop.mp3"), crossfade=100)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "crossfade" in msg and "素材長" in msg:
            return True, msg.split("\n")[0]
        return False, f"メッセージが不適切: {msg}"


def check_move_along_too_many_points():
    """move_along: 128点超 → ValueError"""
    pts = [(i / 200.0, 0.5) for i in range(200)]
    try:
        move_along(pts)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "128" in msg else (False, f"不適切: {msg}")


def check_keyframes_too_many_points():
    """keyframes: 128点超 → ValueError"""
    args = []
    for i in range(200):
        args.append((i / 200.0, 0.5))
    try:
        keyframes(*args)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "128" in msg else (False, f"不適切: {msg}")


def check_counter_reaches_target():
    """counter: 値の進行度が最後のコマで 1 に達し、四捨五入して目標値に到達する"""
    layer = (
        "from scriptvedit import *\n"
        "c = counter(0, 100, format='%d', x=0.5, y=0.5, size=48)\n"
        "c.time(4)\n"
    )
    tmp = _tmp_file("_tmp_counter_reach.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer)
        p = _mk_project()
        p.layer(tmp, priority=0)
        cmd = p.render("_tmp_counter.mp4", dry_run=True)
        s = " ".join(cmd["main"])
        # eif の式が round() で、進行度の分母が 尺 - 1フレーム（4 - 1/30 秒）で
        # あること（最後のコマで u=1 → 100 が表示される）
        if "eif" in s and "round(" in s and "/3.966666" in s:
            return True, "round と 1フレーム短い分母を確認"
        return False, f"最後のコマで到達する式になっていない: {s[:200]}"
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_typewriter_halfopen_enable():
    """typewriter: 隣接窓が半開区間(gte/lt)で境界二重描画を防ぐ"""
    layer = (
        "from scriptvedit import *\n"
        "tw = typewriter('あいう', cps=5, x=0.1, y=0.5, size=48)\n"
        "tw.time(2)\n"
    )
    tmp = _tmp_file("_tmp_tw_boundary.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer)
        p = _mk_project()
        p.layer(tmp, priority=0)
        cmd = p.render("_tmp_tw.mp4", dry_run=True)
        s = " ".join(cmd["main"])
        # 中間文字の drawtext enable が gte(t,..)*lt(t,..) の半開区間であること
        # （オーバーレイ側の enable は between を使うため、drawtext の gte*lt を確認）
        if "gte(t" in s and "lt(t" in s and "gte(t\\,0.2000)*lt(t" in s:
            return True, "半開区間enable(gte*lt)を確認"
        return False, f"半開区間になっていない: {s[:200]}"
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


# --- 合成・時間操作（Wave: mask/blend_mode/speed 等） ---

def check_blend_mode_bad_name():
    """blend_mode: 未知のモード名 → ValueError + suggest"""
    try:
        blend_mode("screeen")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "screeen" in msg and "もしかして" in msg and "screen" in msg:
            return True, msg.split("\n")[0]
        return False, f"suggestなし: {msg}"


def check_blend_mode_add_plus_removed():
    """blend_mode の 'add' / 'plus'（addition の別名だった）は消した: ValueError で
    addition を案内する（refactor M3）。add は名前で始まるモードとして「もしかして」に出る"""
    for old in ("add", "plus"):
        try:
            blend_mode(old)
            return False, f"blend_mode({old!r}) が例外になりませんでした"
        except ValueError as e:
            msg = str(e)
            if not (repr(old) in msg and "addition" in msg):
                return False, f"blend_mode({old!r}) のメッセージが addition を案内していない: {msg}"
    try:
        blend_mode("add")
    except ValueError as e:
        if "もしかして: addition" not in str(e):
            return False, f"add の「もしかして」が addition でない: {e}"
    if blend_mode("addition").params["mode"] != "addition":
        return False, "addition が通らない"
    return True, "add / plus は ValueError（addition を案内）"


def check_reverse_too_long():
    """reverse: 実効尺が30秒超（speedで引き伸ばし） → ValueError"""
    _require_asset("video/guitar_noaudio.mp4")
    layer = (
        "from scriptvedit import *\n"
        "obj = Object(asset(\"video/guitar_noaudio.mp4\"))\n"
        "obj.time(5) <= speed(0.1) & reverse() & move(x=0.5, y=0.5)\n"
    )
    tmp = _tmp_file("_tmp_rev_long.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(layer)
        p = _mk_project()
        p.layer(tmp, priority=0)
        p.render("_tmp_rev.mp4", dry_run=True)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "reverse" in msg and "30" in msg:
            return True, msg.split("\n")[0]
        return False, f"メッセージが不適切: {msg}"
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_video_sequence_tdur_too_big():
    """video_sequence: t_dur が最短クリップ以上 → ValueError"""
    guitar = _require_asset("video/guitar_noaudio.mp4")
    _mk_project()
    try:
        video_sequence(asset("video/clip_with_audio.mp4"), guitar, t_dur=6.0)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        if "t_dur" in msg and "clip_with_audio" in msg:
            return True, msg.split("\n")[0]
        return False, f"メッセージが不適切: {msg}"


def check_video_sequence_one_clip():
    """video_sequence: 1クリップのみ → ValueError"""
    _mk_project()
    try:
        video_sequence(asset("video/clip_with_audio.mp4"))
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "2つ以上" in msg else (False, msg)


def check_video_sequence_non_video():
    """video_sequence: 画像パスを混ぜる → ValueError"""
    _mk_project()
    try:
        video_sequence(asset("video/clip_with_audio.mp4"), asset("images/shape_badge.png"))
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "動画のみ" in msg else (False, msg)


def check_speed_bad_factor():
    """speed: factor=0 → ValueError（範囲外）"""
    try:
        speed(0)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "factor" in msg else (False, msg)


def check_speed_on_image():
    """speed: 画像素材への適用 → ValueError"""
    _mk_project()
    obj = Object(asset("images/shape_badge.png"))
    try:
        obj <= speed(2.0)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg.split("\n")[0]) if "動画素材にのみ" in msg else (False, msg)


def check_speed_length_reflected():
    """speed: length() に factor が反映される（自動atempoの二重計上なし）"""
    p = _mk_project()
    obj = Object(asset("video/clip_with_audio.mp4"))
    obj <= speed(2.0)
    ln = obj.length()
    expected = 5.545 / 2.0
    if abs(ln - expected) < 0.01:
        # 自動atempoが追加されフラグ付きであること
        auto = [ae for ae in obj.audio_effects
                if ae.name == "atempo" and getattr(ae, "_auto_from_speed", False)]
        if auto:
            return True, f"length={ln:.4f} (期待{expected:.4f}) + 自動atempo確認"
        return False, "自動atempoが追加されていない"
    return False, f"length不一致: {ln} (期待{expected})"


def check_freeze_frame_length_reflected():
    """freeze_frame: length() に +dur（静止の長さ）が反映される"""
    p = _mk_project()
    obj = Object(asset("video/clip_with_audio.mp4"))
    obj <= freeze_frame(at=1.0, dur=2.0)
    ln = obj.length()
    expected = 5.545 + 2.0
    if abs(ln - expected) < 0.01:
        return True, f"length={ln:.4f} (期待{expected:.4f})"
    return False, f"length不一致: {ln} (期待{expected})"


def check_freeze_frame_bad_at():
    """freeze_frame: at が負 → ValueError"""
    try:
        freeze_frame(at=-1.0, dur=1.0)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "at" in msg else (False, msg)


def check_opacity_out_of_range():
    """opacity: 定数が範囲外(1.5) → ValueError"""
    try:
        opacity(1.5)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "value" in msg else (False, msg)


def check_rounded_negative():
    """rounded: 負のradius → ValueError"""
    try:
        rounded(-5)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "radius" in msg else (False, msg)


def check_mask_missing_file():
    """mask: マスク画像不在 → FileNotFoundError"""
    try:
        mask("no_such_mask_image.png")
        return False, "例外が発生しませんでした"
    except FileNotFoundError as e:
        msg = str(e)
        return (True, msg) if "マスク画像" in msg else (False, msg)


def check_mask_wipe_non_image():
    """mask_wipe: 動画をマスクに指定 → ValueError"""
    try:
        mask_wipe(asset("video/clip_with_audio.mp4"))
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "画像のみ" in msg else (False, msg)


def check_pip_bad_border():
    """pip: border が非整数 → ValueError"""
    try:
        pip(border=2.5)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "border" in msg else (False, msg)


def check_pip_returns_chain():
    """pip: EffectChain（scale/rounded/outline/drop_shadow/move）を返す"""
    ch = pip(x=0.7, y=0.7, scale=0.3, radius=12, border=2, shadow=True)
    names = [e.name for e in ch.effects]
    expected = ["scale", "rounded", "outline", "drop_shadow", "move"]
    if names == expected:
        return True, f"構成: {names}"
    return False, f"構成不一致: {names}"


def check_progress_bar_bad_color():
    """progress_bar: 不正な色名 → ValueError"""
    _mk_project()
    try:
        progress_bar(color="not_a_color")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg.split("\n")[0]) if "色名" in msg or "16進" in msg else (False, msg)


def check_from_project_non_project():
    """from_project: Project以外 → TypeError"""
    try:
        Object.from_project("not_a_project")
        return False, "例外が発生しませんでした"
    except TypeError as e:
        msg = str(e)
        return (True, msg) if "Project" in msg else (False, msg)


def check_from_project_bad_cache():
    """from_project: cache不正値 → ValueError + suggest"""
    sub = Project()
    try:
        Object.from_project(sub, cache="always")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg.split("\n")[0]) if "cache" in msg else (False, msg)


def check_from_project_no_layers():
    """from_project: layer()未登録のサブProject → ValueError"""
    sub = Project()
    try:
        Object.from_project(sub)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg.split("\n")[0]) if "layer()" in msg else (False, msg)


def check_atempo_chain_decompose():
    """_atempo_chain_rates: 範囲外レートの多段分解（範囲内はそのまま）"""
    if _atempo_chain_rates(0.25) != [0.5, 0.5]:
        return False, f"0.25の分解失敗: {_atempo_chain_rates(0.25)}"
    if _atempo_chain_rates(2.0) != [2.0]:
        return False, f"2.0が分解された: {_atempo_chain_rates(2.0)}"
    if _atempo_chain_rates(200.0) != [100.0, 2.0]:
        return False, f"200.0の分解失敗: {_atempo_chain_rates(200.0)}"
    return True, "0.25→[0.5,0.5] / 2.0→[2.0] / 200→[100,2]"


def check_compute_rejects_blend_mode():
    """compute: live Effect blend_mode → ValueError"""
    _mk_project()
    obj = Object(asset("images/shape_badge.png"))
    obj <= blend_mode("screen")
    try:
        obj.compute()
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg.split("\n")[0]) if "blend_mode" in msg else (False, msg)


# --- 外部モジュール統合（narrate/karaoke/beat_sync/slide/export_metadata/storyboard） ---

def check_narrate_without_voicevox():
    """narrate()（VOICEVOX未起動環境想定）: voice()同様に想定内エラーへ透過する"""
    try:
        narrate("テストナレーション", speaker=1)
        return True, "narrate実行成功（VOICEVOX起動中）"
    except (ImportError, ConnectionError, TimeoutError, RuntimeError) as e:
        return True, f"想定内エラー: {type(e).__name__}"
    except FileNotFoundError as e:
        if "フォント" in str(e):
            raise  # フォント不在はランナー側で skip される（最小環境）
        return False, f"予期しない例外: {type(e).__name__}: {e}"
    except Exception as e:
        return False, f"予期しない例外: {type(e).__name__}: {e}"


def check_narrate_returns_narration_tuple():
    """narrate()の戻り値: Narrationは(audio, subtitle)としてタプルアンパック可能"""
    from scriptvedit import tts as tts_mod
    orig_tts, orig_dur = tts_mod.tts, tts_mod.tts_duration
    tts_mod.tts = lambda text, **kw: asset("audio/bgm_loop.mp3")
    tts_mod.tts_duration = lambda path: 1.5
    try:
        _mk_project()
        n = narrate("テスト", subtitle=True)
        if not isinstance(n, Narration):
            return False, f"Narration型ではありません: {type(n)}"
        a, s = n
        if a is not n.audio or s is not n.subtitle:
            return False, "タプルアンパックが属性と一致しません"
        if n.duration != 1.5:
            return False, f"durationがtts_durationと不一致: {n.duration}"
        if s.media_type != "text":
            return False, f"subtitleがtext Objectではありません: {s.media_type}"
        return True, f"audio.duration={a.duration}, subtitle.media_type={s.media_type}"
    finally:
        tts_mod.tts = orig_tts
        tts_mod.tts_duration = orig_dur


def check_narrate_subtitle_false_no_subtitle():
    """narrate(subtitle=False): subtitle属性がNoneになる"""
    from scriptvedit import tts as tts_mod
    orig_tts, orig_dur = tts_mod.tts, tts_mod.tts_duration
    tts_mod.tts = lambda text, **kw: asset("audio/bgm_loop.mp3")
    tts_mod.tts_duration = lambda path: 1.0
    try:
        _mk_project()
        n = narrate("テスト", subtitle=False)
        ok = n.subtitle is None and n.audio is not None
        return (True, "subtitle=Noneを確認") if ok else (False, f"subtitle={n.subtitle!r}")
    finally:
        tts_mod.tts = orig_tts
        tts_mod.tts_duration = orig_dur


def check_narrate_subtitle_style_border_shadow():
    """narrate(subtitle_style={...}): border/shadow が字幕の _text_spec に渡る"""
    from scriptvedit import tts as tts_mod
    orig_tts, orig_dur = tts_mod.tts, tts_mod.tts_duration
    tts_mod.tts = lambda text, **kw: asset("audio/bgm_loop.mp3")
    tts_mod.tts_duration = lambda path: 1.0
    try:
        _mk_project()
        n = narrate("テスト", subtitle=True,
                    subtitle_style={"border": 2, "border_color": "black@0.9",
                                    "shadow": (2, 3), "shadow_color": "gray"})
        spec = n.subtitle._text_spec
        if spec["border"] != 2 or spec["border_color"] != "black@0.9":
            return False, f"border が渡っていない: {spec['border']!r}/{spec['border_color']!r}"
        if spec["shadow"] != (2, 3) or spec["shadow_color"] != "gray":
            return False, f"shadow が渡っていない: {spec['shadow']!r}/{spec['shadow_color']!r}"
        # 既定（指定なし）では border=0 / shadow=(0,0) のまま
        n2 = narrate("テスト2", subtitle=True)
        spec2 = n2.subtitle._text_spec
        if spec2["border"] != 0 or spec2["shadow"] != (0, 0):
            return False, f"既定値が変わっている: {spec2['border']!r}/{spec2['shadow']!r}"
        return True, "narrate subtitle_style の border/shadow 透過OK"
    finally:
        tts_mod.tts = orig_tts
        tts_mod.tts_duration = orig_dur


# --- TTS バックエンド（voicevox / edge / sapi） ---

def _tts_scratch_dir():
    """TTS テスト用の一時キャッシュディレクトリ（テストごとに掃除して使う）"""
    import tempfile
    return tempfile.mkdtemp(prefix="svtts_test_")


def _edge_or_skip():
    """edge-tts が使えない環境は正直に skip（PASS 扱いにしない）"""
    from scriptvedit import tts as tts_mod
    if not tts_mod._edge_available():
        _skip("edge-tts 未導入（pip install edge-tts）")
    return tts_mod


def check_tts_backend_invalid():
    """tts(backend='???'): 未知のバックエンドは ValueError"""
    from scriptvedit import tts as tts_mod
    try:
        tts_mod.tts("テスト", backend="unknown_engine")
        return False, "未知の backend が通ってしまいました"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "backend" in msg else (False, msg)


def check_tts_backend_env_selection():
    """backend=None の自動選択: 環境変数 SCRIPTVEDIT_TTS_BACKEND が最優先される"""
    import os
    from scriptvedit import tts as tts_mod
    orig = os.environ.get("SCRIPTVEDIT_TTS_BACKEND")
    os.environ["SCRIPTVEDIT_TTS_BACKEND"] = "sapi"
    try:
        got = tts_mod._resolve_backend(None)
        return (True, "env→sapi") if got == "sapi" else (False, f"env が無視された: {got}")
    finally:
        if orig is None:
            os.environ.pop("SCRIPTVEDIT_TTS_BACKEND", None)
        else:
            os.environ["SCRIPTVEDIT_TTS_BACKEND"] = orig


def check_tts_backend_fallback_to_edge():
    """backend=None の自動選択: VOICEVOX 未起動なら edge にフォールバックする"""
    import os
    tts_mod = _edge_or_skip()
    orig = os.environ.pop("SCRIPTVEDIT_TTS_BACKEND", None)
    try:
        # 到達不能ポートを指定して「VOICEVOX 未起動」を再現する
        got = tts_mod._resolve_backend(None, port=1)
        return (True, "未起動→edge") if got == "edge" else (False, f"edge にならない: {got}")
    finally:
        if orig is not None:
            os.environ["SCRIPTVEDIT_TTS_BACKEND"] = orig


def check_tts_voicevox_error_suggests_edge():
    """VOICEVOX 未起動エラー: 代替案（backend="edge"）を案内する日本語メッセージ"""
    from scriptvedit import tts as tts_mod
    try:
        tts_mod.tts("テスト", backend="voicevox", port=1, cache_dir=_tts_scratch_dir())
        return False, "未起動なのに例外になりませんでした（ポート1で応答?）"
    except ConnectionError as e:
        msg = str(e)
        ok = "VOICEVOX" in msg and 'backend="edge"' in msg and "edge-tts" in msg
        return (True, msg.splitlines()[0]) if ok else (False, f"代替案の案内が無い: {msg}")


def check_tts_cache_key_includes_backend():
    """キャッシュ鍵に backend が含まれる（同じ text/speaker でも別ファイルになる）"""
    from scriptvedit import tts as tts_mod
    a = tts_mod._cache_path("voicevox", "こんにちは", 1, 1.0, 0.0, "c")
    b = tts_mod._cache_path("edge", "こんにちは", 1, 1.0, 0.0, "c")
    if a == b:
        return False, "backend 違いで同じキャッシュパスになりました"
    c = tts_mod._cache_path("edge", "こんにちは", 1, 1.0, 0.0, "c")
    if b != c:
        return False, "同一条件でキャッシュパスが安定しません"
    return True, f"backend でキー分離: {os.path.basename(a)} != {os.path.basename(b)}"


def check_tts_edge_rate_pitch_mapping():
    """edge: speed/pitch を edge-tts の rate/pitch 文字列へ写像する"""
    from scriptvedit import tts as tts_mod
    cases = [
        (tts_mod._edge_rate(1.0), "+0%"), (tts_mod._edge_rate(1.2), "+20%"),
        (tts_mod._edge_rate(0.8), "-20%"),
        (tts_mod._edge_pitch(0.0), "+0Hz"), (tts_mod._edge_pitch(0.1), "+10Hz"),
        (tts_mod._edge_pitch(-0.1), "-10Hz"),
    ]
    bad = [(got, want) for got, want in cases if got != want]
    if bad:
        return False, f"写像が不正: {bad}"
    try:
        tts_mod._edge_rate(0)
        return False, "speed=0 が通ってしまいました"
    except ValueError:
        pass
    return True, "rate/pitch 写像OK（speed<=0 は ValueError）"


def check_tts_edge_speaker_resolution():
    """edge: speaker の解釈（音声名／短縮名／数値は警告付きで写像）"""
    import warnings as _w
    from scriptvedit import tts as tts_mod
    if tts_mod._edge_voice(None) != "ja-JP-NanamiNeural":
        return False, "既定音声が ja-JP-NanamiNeural ではありません"
    if tts_mod._edge_voice("keita") != "ja-JP-KeitaNeural":
        return False, "短縮名 keita が解決できません"
    if tts_mod._edge_voice("ja-JP-NanamiNeural") != "ja-JP-NanamiNeural":
        return False, "音声名がそのまま通りません"
    with _w.catch_warnings(record=True) as rec:
        _w.simplefilter("always")
        v = tts_mod._edge_voice(1)
    if v not in tts_mod._EDGE_JA_VOICES:
        return False, f"数値 speaker の写像先が不正: {v}"
    if not rec:
        return False, "数値 speaker で警告が出ていません"
    return True, f"speaker 解決OK（数値1→{v}・警告あり）"


def check_tts_edge_synth_wav():
    """edge: 実際に日本語を合成して wav が得られ、tts_duration で尺が取れる（要ネット）"""
    import shutil as _sh
    tts_mod = _edge_or_skip()
    cache = _tts_scratch_dir()
    try:
        try:
            wav = tts_mod.tts("テスト音声です", backend="edge", cache_dir=cache)
        except ConnectionError as e:
            _skip(f"edge-tts はオンライン必須（ネットワーク不通）: {str(e).splitlines()[0]}")
        if not wav.endswith(".wav") or not os.path.exists(wav):
            return False, f"wav が生成されていません: {wav}"
        dur = tts_mod.tts_duration(wav)   # wave モジュールで開ける＝mp3→wav 変換済み
        if dur <= 0:
            return False, f"尺が0以下: {dur}"
        # 2回目はキャッシュヒット（ファイルの mtime が変わらない）
        mtime = os.path.getmtime(wav)
        wav2 = tts_mod.tts("テスト音声です", backend="edge", cache_dir=cache)
        if wav2 != wav or os.path.getmtime(wav2) != mtime:
            return False, "2回目にキャッシュが効いていません（再合成された）"
        # backend を変えれば別キャッシュ（voicevox 未起動でも鍵が違えば別パス）
        other = tts_mod._cache_path("voicevox", "テスト音声です", 1, 1.0, 0.0, cache)
        if other == wav:
            return False, "backend 違いで同じキャッシュになりました"
        return True, f"edge 合成OK: {dur:.2f}秒・キャッシュヒット確認"
    finally:
        _sh.rmtree(cache, ignore_errors=True)


def check_tts_edge_speakers_list():
    """edge: 話者一覧に日本語音声が含まれる（要ネット）"""
    tts_mod = _edge_or_skip()
    try:
        sp = tts_mod.speakers(backend="edge")
    except ConnectionError as e:
        _skip(f"edge-tts はオンライン必須（ネットワーク不通）: {str(e).splitlines()[0]}")
    ids = [s["id"] for s in sp]
    if "ja-JP-NanamiNeural" not in ids:
        return False, f"日本語音声が見つかりません: {ids[:5]}"
    if not all({"id", "name", "style"} <= set(s) for s in sp):
        return False, "話者エントリのキーが不足しています"
    return True, f"edge 話者 {len(sp)}件（{ids[:2]}）"


def check_voice_edge_backend_object():
    """voice(backend="edge"): 音声Object が TTS 実長の duration を持つ（要ネット）"""
    _edge_or_skip()
    from scriptvedit import voice as _voice
    _mk_project()
    try:
        v = _voice("エッジのテスト", backend="edge")
    except ConnectionError as e:
        _skip(f"edge-tts はオンライン必須（ネットワーク不通）: {str(e).splitlines()[0]}")
    if v.duration is None or v.duration <= 0:
        return False, f"duration が不正: {v.duration}"
    if not str(v.source).endswith(".wav"):
        return False, f"素材が wav ではありません: {v.source}"
    return True, f"voice(edge) OK: {v.duration:.2f}秒"


def check_narrate_edge_backend():
    """narrate(backend="edge"): 音声+字幕が生成され、字幕窓が音声実長に一致（要ネット）"""
    _edge_or_skip()
    _mk_project()
    try:
        n = narrate("エッジのナレーション", backend="edge")
    except ConnectionError as e:
        _skip(f"edge-tts はオンライン必須（ネットワーク不通）: {str(e).splitlines()[0]}")
    if n.subtitle is None:
        return False, "字幕が生成されていません"
    if abs(n.subtitle.duration - n.audio.duration) > 1e-6:
        return False, f"字幕窓が音声実長と不一致: {n.subtitle.duration} != {n.audio.duration}"
    return True, f"narrate(edge) OK: {n.duration:.2f}秒・字幕あり"


def check_karaoke_ass_kfired():
    """karaoke: 生成ASSに\\kタグ・Dialogue・スタイル色が含まれる"""
    obj = karaoke([(0.0, 2.0, "abc")], style={"primary": "yellow", "secondary": "white"})
    ass_path = obj._text_spec["srt"]
    with open(ass_path, encoding="utf-8") as f:
        content = f.read()
    checks = [
        "\\k" in content, "Dialogue: 0,0:00:00.00,0:00:02.00" in content,
        "&H0000FFFF" in content,  # primary=yellow (BGR: 00,FF,FF)
        content.count("\\k") == 3,  # 'a','b','c' の3語
    ]
    return (True, "ASS生成OK") if all(checks) else (False, f"検証失敗: {content[:200]}")


def check_karaoke_word_durations_equal_split():
    """karaoke: word_durations省略時は均等割りされる"""
    obj = karaoke([(0.0, 3.0, "ab")])
    ass_path = obj._text_spec["srt"]
    with open(ass_path, encoding="utf-8") as f:
        content = f.read()
    # 2文字で3秒 → 1文字あたり1.5秒 = 150centiseconds
    ok = "{\\k150}" in content
    return (True, "均等割りOK") if ok else (False, content)


def check_karaoke_word_durations_mismatch():
    """karaoke: word_durations数がトークン数と不一致 → ValueError"""
    try:
        karaoke([(0.0, 2.0, "abc", [0.5, 0.5])])
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg.split("\n")[0]) if "word_durations" in msg else (False, msg)


def check_karaoke_bad_line_tuple():
    """karaoke: lines要素の長さ不正 → ValueError"""
    try:
        karaoke([(0.0, 2.0)])
        return False, "例外が発生しませんでした"
    except ValueError as e:
        return True, str(e).split("\n")[0]


def check_karaoke_end_before_start():
    """karaoke: end <= start → ValueError"""
    try:
        karaoke([(2.0, 1.0, "x")])
        return False, "例外が発生しませんでした"
    except ValueError as e:
        return True, str(e).split("\n")[0]


def check_beat_sync_detects_and_caches():
    """beat_sync: 実音声でビート検出し、2回目はJSONキャッシュから即返す"""
    _require_beat_env()
    audio = asset("audio/bgm_loop.mp3")
    from scriptvedit.state import _ARTIFACT_DIR
    import shutil as _sh
    beats_dir = os.path.join(_ARTIFACT_DIR, "beats")
    if os.path.isdir(beats_dir):
        _sh.rmtree(beats_dir)
    r1 = beat_sync(audio, min_bpm=60, max_bpm=200)
    if "bpm" not in r1 or "beats" not in r1 or not r1["beats"]:
        return False, f"結果構造が不正: {list(r1.keys())}"
    cache_files_before = os.listdir(beats_dir) if os.path.isdir(beats_dir) else []
    if not cache_files_before:
        return False, "キャッシュJSONが生成されていません"
    r2 = beat_sync(audio, min_bpm=60, max_bpm=200)
    ok = r1 == r2
    return (True, f"bpm={r1['bpm']}, beats={len(r1['beats'])}拍, キャッシュ一致") if ok \
        else (False, "1回目と2回目の結果が不一致")


def check_beat_sync_missing_file():
    """beat_sync: 存在しない音声ファイル → FileNotFoundError"""
    try:
        beat_sync("no_such_audio.mp3")
        return False, "例外が発生しませんでした"
    except FileNotFoundError as e:
        return True, str(e).split("\n")[0]


def check_slide_missing_file():
    """slide: 存在しないHTML → FileNotFoundError"""
    _mk_project()
    try:
        slide("no_such_slide.html", page=0)
        return False, "例外が発生しませんでした"
    except FileNotFoundError as e:
        return True, str(e).split("\n")[0]


def check_slide_bad_extension():
    """slide: .html/.htm以外 → ValueError"""
    _mk_project()
    try:
        slide(asset("images/shape_badge.png"), page=0)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        return True, str(e).split("\n")[0]


def check_slide_size_without_project():
    """slide: width/height省略時にアクティブProjectが無ければRuntimeError"""
    activate(None)
    html = os.path.join(os.path.dirname(__file__), "layers", "test19_scene.html")
    try:
        slide(html, page=0)
        return False, "例外が発生しませんでした"
    except RuntimeError as e:
        return True, str(e).split("\n")[0]


def check_export_metadata_json():
    """p.export_metadata(): JSON出力にtitle/chapters/tagsが反映される"""
    p = _mk_project()
    p.marker(0, "イントロ")
    p.marker(3.0, "本編")
    out = _tmp_file("_tmp_meta.json")
    try:
        import json as _json
        p.export_metadata(out, title="テスト動画", description="説明文",
                          tags=["tag1", "tag2"])
        with open(out, encoding="utf-8") as f:
            data = _json.load(f)
        ok = (data["title"] == "テスト動画" and data["tags"] == ["tag1", "tag2"]
              and len(data["chapters"]) == 2 and "0:00" in data["chapters_text"])
        return (True, "JSON構造OK") if ok else (False, f"内容不一致: {data}")
    finally:
        if os.path.exists(out):
            os.remove(out)


def check_export_metadata_title_from_param():
    """p.export_metadata(): title省略時はparam('title')を使う"""
    p = _mk_project()
    argv_bak = sys.argv[:]
    sys.argv = [argv_bak[0], "--param", "title=パラメータ由来タイトル"]
    out = _tmp_file("_tmp_meta2.json")
    try:
        import json as _json
        p.export_metadata(out)
        with open(out, encoding="utf-8") as f:
            data = _json.load(f)
        ok = data["title"] == "パラメータ由来タイトル"
        return (True, "param由来title OK") if ok else (False, f"title={data['title']!r}")
    finally:
        sys.argv = argv_bak
        if os.path.exists(out):
            os.remove(out)


def check_export_metadata_txt_format():
    """p.export_metadata(): .txt拡張子ではプレーンテキスト形式で出力される"""
    p = _mk_project()
    p.marker(0, "イントロ")
    out = _tmp_file("_tmp_meta.txt")
    try:
        p.export_metadata(out, title="タイトル", tags=["a", "b"])
        with open(out, encoding="utf-8") as f:
            content = f.read()
        ok = "タイトル" in content and "0:00" in content and "#a" in content
        return (True, "txt形式OK") if ok else (False, content)
    finally:
        if os.path.exists(out):
            os.remove(out)


# --- 統合レビュー修正の検証（S1/S3/S7/S8/S11/S12/S13/S14/S15） ---

def check_freeze_frame_at_beyond_clip():
    """S3: freeze_frame の at がクリップ実効尺以上 → 構築時にValueError"""
    _mk_project()
    obj = Object(asset("video/clip_with_audio.mp4"))
    # trim(2) 後の実効尺は2s。at=5 はそれ以上なので空セグメントになる
    obj <= trim(2) & freeze_frame(at=5.0, dur=1.0)
    try:
        _build_video_pre_filters(obj)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        ok = "freeze_frame" in msg and "at" in msg
        return (True, msg.split("\n")[0]) if ok else (False, msg)


def check_freeze_frame_at_beyond_length_no_overcount():
    """S3: at>=実尺 のとき length() は +dur（静止の長さ）を計上しない"""
    _mk_project()
    obj = Object(asset("video/clip_with_audio.mp4"))
    # trim(2) で実尺2s、freeze at=5(>=2) → 静止区間は成立しないので尺は2sのまま
    # ※この素材は名前に反して音声streamを持つ。issue #13 P2-11 で length() が
    #   「有効streamの最大」になったため、映像側の計算を検証するには音声を除外する
    obj <= adelete()
    obj <= trim(2) & freeze_frame(at=5.0, dur=1.0)
    ln = obj.length()
    if abs(ln - 2.0) < 0.01:
        return True, f"length={ln:.4f}（+dur計上なし）"
    return False, f"length={ln}（期待2.0、+durが誤って計上された）"


def check_speed_auto_atrim_after_atempo():
    """S1: speed の自動atrimはatempoの後段（音声尺がfactor²短縮されない）"""
    import re
    layer = _tmp_file("_tmp_s1_layer.py")
    with open(layer, "w", encoding="utf-8") as f:
        f.write("from scriptvedit import *\n"
                "a = Object(asset(\"video/clip_with_audio.mp4\"))\n"
                "a.time(2.0) <= speed(2.0) & move(x=0.5, y=0.5)\n")
    p = _mk_project()
    p.layer(layer)
    try:
        cmd = p.render("_tmp_s1.mp4", dry_run=True)
        flat = str(cmd)
        # 正: atempo → atrim の順。誤: atrim → atempo（旧バグ）
        good = re.search(r"atempo=2\.0,atrim=duration=2\.0", flat)
        bad = re.search(r"atrim=duration=[\d.]+,asetpts=PTS-STARTPTS,atempo", flat)
        ok = (good is not None) and (bad is None)
        return (True, "atempo→atrim順を確認") if ok else (False, flat[:400])
    finally:
        if os.path.exists(layer):
            os.remove(layer)


def check_rounded_radius_clamped_in_geq():
    """S7: rounded の geq が半径を実寸(min(W,H)/2)で上限クランプする"""
    _mk_project()
    obj = Object(asset("images/shape_badge.png"))
    obj <= rounded(40)
    filters = _build_effect_filters(obj, 0.0, 4.0)
    flat = str(filters)
    # 生の "40" ではなく min(40, min(W,H)/2) 形式でクランプされていること
    ok = "min(40" in flat and "min(W" in flat and "hypot" in flat
    return (True, "半径クランプ式を確認") if ok else (False, flat[:300])


def check_probe_stream_durations():
    """S8: _probe_media が映像/音声ストリーム個別の尺を返す"""
    p = _mk_project()
    info = p._probe_media(asset("video/clip_with_audio.mp4"))
    if info is None:
        _skip("ffprobe が使えない環境")
    # 映像ストリーム尺のキーが存在する（コンテナ尺と食い違ってもよい）
    if "video_duration" not in info or "audio_duration" not in info:
        return False, f"stream尺キーが無い: {list(info.keys())}"
    return True, (f"container={info.get('duration')}, "
                  f"video={info.get('video_duration')}, "
                  f"audio={info.get('audio_duration')}")


def check_narrate_zero_duration():
    """S15: narrate の tts_duration=0 → ValueError（連続narrate重なり防止）"""
    from scriptvedit import tts as tts_mod
    orig_tts, orig_dur = tts_mod.tts, tts_mod.tts_duration
    tts_mod.tts = lambda text, **kw: asset("audio/bgm_loop.mp3")
    tts_mod.tts_duration = lambda path: 0.0
    try:
        _mk_project()
        narrate("", subtitle=True)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg.split("\n")[0]) if "0以下" in msg or "dur" in msg else (False, msg)
    finally:
        tts_mod.tts = orig_tts
        tts_mod.tts_duration = orig_dur


def check_karaoke_equal_split_sum_matches():
    """S12: karaoke 均等割りの\\k総和が行尺(センチ秒)に一致する（丸め累積なし）"""
    import re
    # 7文字を2.0秒 → 均等割り。旧実装は round(2/7*100)*7=203cs で3cs超過
    obj = karaoke([(0.0, 2.0, "こんにちは世界")])
    ass_path = obj._text_spec["srt"]
    with open(ass_path, encoding="utf-8") as f:
        content = f.read()
    ks = [int(x) for x in re.findall(r"\\k(\d+)", content)]
    if sum(ks) == 200 and len(ks) == 7:
        return True, f"\\k={ks} 総和={sum(ks)}cs（=2.00s）"
    return False, f"\\k={ks} 総和={sum(ks)}cs（期待200）"


def check_export_metadata_json_intro_chapter():
    """S13: 先頭マーカーが0より後なら json chapters に0:00イントロ章が入る"""
    import json as _json
    p = _mk_project()
    p.marker(2.0, "本編")     # 先頭マーカーが0:00より後
    p.marker(4.5, "まとめ")
    out = _tmp_file("_tmp_meta_intro.json")
    try:
        p.export_metadata(out, title="T")
        with open(out, encoding="utf-8") as f:
            data = _json.load(f)
        ch = data["chapters"]
        ok = (len(ch) == 3 and abs(ch[0]["time"]) < 1e-6
              and ch[0]["label"] == "イントロ")
        return (True, f"先頭章={ch[0]}") if ok else (False, f"chapters={ch}")
    finally:
        if os.path.exists(out):
            os.remove(out)


def check_beat_sync_corrupt_cache_self_heal():
    """S11: 破損キャッシュJSONは無視して再解析（self-heal）"""
    _require_beat_env()
    audio = asset("audio/bgm_loop.mp3")
    import glob as _glob
    beats_dir = os.path.join(_ARTIFACT_DIR, "beats")
    # 一旦正常に解析してキャッシュを作る
    beat_sync(audio, min_bpm=60, max_bpm=200)
    caches = _glob.glob(os.path.join(beats_dir, "*.json"))
    if not caches:
        return False, "キャッシュJSONが生成されていない"
    # キャッシュを破損させる
    with open(caches[0], "w", encoding="utf-8") as f:
        f.write("{ this is not valid json ")
    try:
        r = beat_sync(audio, min_bpm=60, max_bpm=200)  # 例外を投げず再解析
    except Exception as e:
        return False, f"破損キャッシュで例外: {type(e).__name__}: {e}"
    ok = isinstance(r, dict) and "beats" in r
    return (True, "破損キャッシュを無視して再解析") if ok else (False, f"結果不正: {r}")


def check_slide_page_js_normalizes_id():
    """S14: slide のページ切替JSがゼロ埋めid正規化と未表示検出を含む"""
    import inspect
    src = inspect.getsource(Object._render_web_frames)
    checks = ["getElementById", "parseInt", "shown === 0", "throw new Error"]
    missing = [c for c in checks if c not in src]
    if not missing:
        return True, "id正規化+未表示例外フックを確認"
    return False, f"JSに不足: {missing}"


# --- プラグイン機構 ---

import scriptvedit as _sv


def _def_plugin(name, **kw):
    """テスト用プラグインを登録してファクトリを返す"""
    params = kw.pop("params", {
        "radius": {"type": "number", "default": 5, "min": 0, "max": 100,
                   "desc": "半径"},
        "amount": {"type": "expr", "default": 1.0, "min": 0, "max": 2,
                   "desc": "強さ"},
    })

    @_sv.effect_plugin(name, params=params, **kw)
    def _builder(params, ctx):
        """テスト用プラグイン"""
        return [f"gblur=sigma={params['radius']}"]

    return getattr(_sv, name)


def check_plugin_unknown_param():
    """プラグイン: 未知パラメータ → 日本語エラー + suggest"""
    _sv.unregister_plugin("t_unknown")
    f = _def_plugin("t_unknown")
    try:
        f(radus=3)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        ok = "未知のパラメータ" in msg and "もしかして" in msg and "radius" in msg
        return (True, msg.split("\n")[0]) if ok else (False, f"メッセージ不足: {msg}")
    finally:
        _sv.unregister_plugin("t_unknown")


def check_plugin_out_of_range():
    """プラグイン: number/expr の範囲外 → ValueError"""
    _sv.unregister_plugin("t_range")
    f = _def_plugin("t_range")
    errs = []
    for kw in ({"radius": 500}, {"amount": 5.0}):
        try:
            f(**kw)
            errs.append(f"{kw} で例外なし")
        except ValueError as e:
            if "範囲" not in str(e):
                errs.append(f"{kw}: {e}")
    _sv.unregister_plugin("t_range")
    return (not errs), ("範囲外を検出" if not errs else "; ".join(errs))


def check_plugin_expr_accepted():
    """プラグイン: type='expr' は lambda/Expr を受理（liveアニメ）"""
    _sv.unregister_plugin("t_expr")
    f = _def_plugin("t_expr")
    e = f(amount=lambda u: u * 0.5)
    ok = isinstance(e.params["amount"], _sv.Expr)
    _sv.unregister_plugin("t_expr")
    return (ok, "lambda を Expr に解決") if ok else (False, f"未解決: {e.params}")


def check_plugin_duplicate_registration():
    """プラグイン: 同名の二重登録は明示エラー（override=True で許可）"""
    _sv.unregister_plugin("t_dup")
    _def_plugin("t_dup")
    try:
        _def_plugin("t_dup")
        _sv.unregister_plugin("t_dup")
        return False, "二重登録が通ってしまいました"
    except _sv.PluginError as e:
        if "既に登録" not in str(e):
            _sv.unregister_plugin("t_dup")
            return False, f"メッセージ不適切: {e}"
    try:
        _def_plugin("t_dup", override=True)  # 明示フラグなら許可
    except _sv.PluginError as e:
        _sv.unregister_plugin("t_dup")
        return False, f"override=True が拒否された: {e}"
    _sv.unregister_plugin("t_dup")
    return True, "二重登録を拒否 / override=True は許可"


def check_plugin_builtin_name_conflict():
    """プラグイン: 組込Effect名の上書きは常に禁止"""
    try:
        _def_plugin("glow")
        _sv.unregister_plugin("glow")
        return False, "組込 glow を上書きできてしまいました"
    except _sv.PluginError as e:
        ok = "組込" in str(e)
        return (True, str(e).split("\n")[0]) if ok else (False, f"メッセージ不適切: {e}")


def check_plugin_reserved_submodule_name():
    """プラグイン: サブモジュール名(beat/tts/viz/morph/testkit)の乗っ取りは禁止

    禁止しないと `import scriptvedit.beat`（beat_sync 等）が注入済みファクトリ関数に
    隠され AttributeError で壊れる。
    """
    for name in ("beat", "tts", "viz", "morph", "testkit"):
        try:
            _def_plugin(name)
            _sv.unregister_plugin(name)
            return False, f"予約名 '{name}' を乗っ取れてしまいました"
        except _sv.PluginError as e:
            if "予約名" not in str(e) and "組込" not in str(e):
                return False, f"メッセージ不適切（{name}）: {e}"
    # 予約名の登録が拒否されたので、beat_sync のモジュール参照は健全なまま
    from importlib import import_module
    try:
        mod = import_module("scriptvedit.beat")
    except ImportError:
        mod = None  # numpy/scipy 不在。名前が奪われていないことは上で確認済み
    if mod is not None and not hasattr(mod, "detect_beats"):
        return False, "scriptvedit.beat が壊れています"
    return True, "5つの予約名すべてを拒否"


def check_ffp_no_disk_cache():
    """ffp: 内容ハッシュのディスクキャッシュ(ffp.json)を持たない

    (パス, サイズ, mtime) を参照キーにディスクへ永続化すると、mtime を保持する
    コピー（cp -p / rsync -t / unzip -o 等）で同サイズの別内容へ差し替えたときに
    古いハッシュを返し、内容ハッシュ化の目的そのものが破れる。
    """
    from scriptvedit.state import _ARTIFACT_DIR
    from scriptvedit.cache import _FFP_MEMO
    cache_root = os.path.dirname(_ARTIFACT_DIR)
    ffp_json = os.path.join(cache_root, "ffp.json")
    if os.path.exists(ffp_json):
        return False, f"ffp.json が残っています: {ffp_json}"
    tmp = tempfile.mkdtemp(prefix="svffp_")
    try:
        path = os.path.join(tmp, "a.bin")
        with open(path, "wb") as f:
            f.write(b"AAAA")
        h1 = _file_fingerprint(path)
        st = os.stat(path)
        # 同サイズ・同mtimeの別内容へ差し替え（cp -p 相当）
        with open(path, "wb") as f:
            f.write(b"BBBB")
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        _FFP_MEMO.clear()  # 別プロセス（別レンダ）相当
        h2 = _file_fingerprint(path)
        if h1 == h2:
            return False, "mtime保持の差し替えで古い指紋が返りました（ディスクキャッシュ残存）"
        if os.path.exists(ffp_json):
            return False, "ffp.json が生成されました"
        return True, f"内容変更で指紋が更新される（{h1} → {h2}）"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_plugin_bakeable_checkpoint():
    """プラグイン: bakeable=True はチェックポイント経路でも同じビルダーが使われる"""
    _sv.unregister_plugin("t_bake")
    _def_plugin("t_bake", bakeable=True)
    try:
        if "t_bake" not in _BAKEABLE_EFFECTS:
            return False, "_BAKEABLE_EFFECTS に登録されていません"
        e = getattr(_sv, "t_bake")(radius=7)
        if not _is_bakeable("effect", e):
            return False, "_is_bakeable が False"
        obj = Object.__new__(Object)
        obj.source = asset("images/shape_badge.png")
        obj.transforms = []
        obj.effects = [e]
        obj.media_type = "image"
        filters, _pad = _build_effect_filters(obj, 0, 2, base_dims=(100, 100))
        ok = any("gblur=sigma=7" in f for f in filters)
        return (True, "bakeable登録+ビルダー共有") if ok else (False, f"フィルタ不正: {filters}")
    finally:
        _sv.unregister_plugin("t_bake")


def check_plugin_live_not_bakeable():
    """プラグイン: bakeable=False は _BAKEABLE_EFFECTS に入らない"""
    _sv.unregister_plugin("t_live")
    _def_plugin("t_live", bakeable=False)
    ok = "t_live" not in _BAKEABLE_EFFECTS
    _sv.unregister_plugin("t_live")
    return (ok, "live扱い") if ok else (False, "bakeable集合に混入")


def check_plugin_fingerprint_includes_source():
    """プラグイン: ソースコードのFFPがキャッシュ鍵(_op_fingerprint_str)に入る"""
    d = tempfile.mkdtemp()
    path = os.path.join(d, "fp_plugin.py")
    src = (
        "from scriptvedit import effect_plugin\n\n"
        "@effect_plugin('t_fp', bakeable=True, params={'k': "
        "{'type': 'number', 'default': %d}})\n"
        "def build_t_fp(params, ctx):\n"
        "    '''FFPテスト'''\n"
        "    return [f\"eq=gamma={params['k']}\"]\n"
    )
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(src % 1)
        _sv.unregister_plugin("t_fp")
        _LOADED_PLUGIN_FILES.discard(os.path.abspath(path).replace("\\", "/"))
        _sv.load_plugin(path)
        e1 = getattr(_sv, "t_fp")(k=1)
        fp1 = _op_fingerprint_str(e1)
        # プラグインのソースを書き換える → 同じパラメータでも指紋が変わる
        with open(path, "w", encoding="utf-8") as f:
            f.write((src % 1).replace("eq=gamma=", "eq=contrast="))
        _sv.unregister_plugin("t_fp")
        _LOADED_PLUGIN_FILES.discard(os.path.abspath(path).replace("\\", "/"))
        _sv.load_plugin(path)
        e2 = getattr(_sv, "t_fp")(k=1)
        fp2 = _op_fingerprint_str(e2)
        if "plugin_ffp=" not in fp1:
            return False, f"指紋にplugin_ffpなし: {fp1}"
        if fp1 == fp2:
            return False, "ソース変更で指紋が変わりません"
        return True, "ソース変更で指紋が変化"
    finally:
        _sv.unregister_plugin("t_fp")
        shutil.rmtree(d, ignore_errors=True)


def check_plugin_load_failure_skips_only_bad():
    """プラグイン: 読み込み失敗は警告+該当のみスキップ（他は生かす）"""
    import warnings as _w
    d = tempfile.mkdtemp()
    good = os.path.join(d, "a_good.py")
    bad = os.path.join(d, "b_bad.py")
    try:
        with open(good, "w", encoding="utf-8") as f:
            f.write(
                "from scriptvedit import effect_plugin\n\n"
                "@effect_plugin('t_good', params={})\n"
                "def build_t_good(params, ctx):\n"
                "    '''OK'''\n"
                "    return ['null']\n")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("import no_such_module_xyz\n")
        _sv.unregister_plugin("t_good")
        with _w.catch_warnings(record=True) as rec:
            _w.simplefilter("always")
            loaded = _sv.load_plugins(d)
        warned = any("プラグインをスキップ" in str(x.message) for x in rec)
        ok = warned and len(loaded) == 1 and "t_good" in _EFFECT_PLUGINS
        # load_plugin 単体は PluginError を送出
        raised = False
        try:
            _sv.load_plugin(bad)
        except _sv.PluginError:
            raised = True
        ok = ok and raised
        return (True, "不正プラグインのみスキップ+警告") if ok else (
            False, f"warned={warned} loaded={loaded} raised={raised}")
    finally:
        _sv.unregister_plugin("t_good")
        shutil.rmtree(d, ignore_errors=True)


def check_plugin_builder_bad_return():
    """プラグイン: ビルダーの戻り値が不正 → PluginError"""
    _sv.unregister_plugin("t_badret")

    @_sv.effect_plugin("t_badret", params={})
    def _b(params, ctx):
        """不正戻り値"""
        return 123

    try:
        obj = Object.__new__(Object)
        obj.source = asset("images/shape_badge.png")
        obj.transforms = []
        obj.effects = [getattr(_sv, "t_badret")()]
        obj.media_type = "image"
        _build_effect_filters(obj, 0, 2)
        return False, "例外が発生しませんでした"
    except _sv.PluginError as e:
        return True, str(e).split("\n")[0]
    finally:
        _sv.unregister_plugin("t_badret")


def check_plugin_choice_suggest():
    """プラグイン: choice 型の不正値 → 候補提示(suggest)"""
    _sv.unregister_plugin("t_choice")
    f = _def_plugin("t_choice", params={
        "mode": {"type": "choice", "default": "soft",
                 "choices": ["soft", "hard"], "desc": "モード"}})
    try:
        f(mode="softt")
        return False, "例外が発生しませんでした"
    except ValueError as e:
        ok = "soft" in str(e) and "もしかして" in str(e)
        return (True, str(e).split("\n")[0]) if ok else (False, f"メッセージ不適切: {e}")
    finally:
        _sv.unregister_plugin("t_choice")


def check_plugin_bad_schema():
    """プラグイン: スキーマの type が不正 → PluginError(候補提示つき)"""
    try:
        _def_plugin("t_schema", params={"x": {"type": "numbr", "default": 1}})
        _sv.unregister_plugin("t_schema")
        return False, "不正スキーマが通ってしまいました"
    except _sv.PluginError as e:
        ok = "type" in str(e)
        return (True, str(e).split("\n")[0]) if ok else (False, f"メッセージ不適切: {e}")


def check_plugin_manifest():
    """プラグイン: plugin_manifest が登録内容を返す"""
    _sv.unregister_plugin("t_man")
    _def_plugin("t_man", bakeable=True, category="テスト")
    items = {i["name"]: i for i in _sv.plugin_manifest()}
    txt = _sv.plugin_manifest(as_text=True)
    ok = ("t_man" in items and items["t_man"]["bakeable"] is True
          and items["t_man"]["category"] == "テスト"
          and "radius" in items["t_man"]["params"] and "t_man" in txt)
    _sv.unregister_plugin("t_man")
    return (ok, "マニフェスト出力OK") if ok else (False, f"内容不正: {items.get('t_man')}")


def check_plugin_namespace_injection():
    """プラグイン: ファクトリが scriptvedit 名前空間(__all__)へ注入される"""
    _sv.unregister_plugin("t_ns")
    _def_plugin("t_ns")
    ns = {}
    exec("from scriptvedit import *\nE = t_ns(radius=3)", ns)
    ok = ns["E"].name == "t_ns" and "t_ns" in _sv.__all__
    _sv.unregister_plugin("t_ns")
    ok = ok and "t_ns" not in _sv.__all__
    return (ok, "import * で使用可 / 解除で除去") if ok else (False, "名前空間注入に失敗")


# --- 数式（formula / formula_lines） ---

def check_formula_invalid_latex():
    """formula: 不正なLaTeXはKaTeXのエラーを日本語で明示する（実レンダ時）"""
    from scriptvedit.formula import _build_formula_spec, _formula_cache_path, _render_formula_png
    spec = _build_formula_spec("formula", [r"\frac{1}{"], 48, "white", True, 4, 0, "left")
    try:
        _render_formula_png(spec, _formula_cache_path(spec))
        return False, "不正なLaTeXが通ってしまいました"
    except ValueError as e:
        msg = str(e)
        ok = "LaTeX の構文エラー" in msg and "KaTeX" in msg and "\\frac{1}{" in msg
        return (True, msg.split("\n")[0]) if ok else (False, f"メッセージ不適切: {msg}")
    except RuntimeError as e:
        # Playwright/Chromium が無い環境は正直に skip（PASS 扱いにしない）
        # ※ 親切なエラーメッセージであること自体は check_formula_playwright_missing で検証
        _skip(f"Playwright/Chromium 未導入: {str(e).splitlines()[0]}")


def check_formula_bad_params():
    """formula: 不正なパラメータ（空LaTeX/色/size/align/display）を構築時に弾く"""
    cases = [
        (lambda: formula(""), ValueError, "空"),
        (lambda: formula(123), TypeError, "文字列"),
        (lambda: formula("x", color="not a color!"), ValueError, "CSSカラー"),
        (lambda: formula("x", size=0), ValueError, "size"),
        (lambda: formula("x", display="yes"), TypeError, "display"),
        (lambda: formula("x", align="middle"), ValueError, "align"),
        (lambda: formula("x", unknown=1), TypeError, "unknown"),
        (lambda: formula_lines("x^2"), TypeError, "リスト"),
        (lambda: formula_lines([]), ValueError, "空"),
    ]
    for fn, exc, needle in cases:
        try:
            fn()
            return False, f"例外が出ませんでした（期待: {exc.__name__} / {needle}）"
        except exc as e:
            if needle not in str(e):
                return False, f"メッセージ不適切（{needle} を含まない）: {e}"
        except Exception as e:  # noqa: BLE001
            return False, f"想定外の例外型 {type(e).__name__}（期待 {exc.__name__}）: {e}"
    return True, f"{len(cases)}件すべて適切に拒否"


def check_formula_cache_key():
    """formula: LaTeX/size/color/display がキャッシュ鍵に効く（同内容は同一パス）"""
    from scriptvedit.formula import _formula_cache_path, _build_formula_spec
    def path(**kw):
        args = dict(lines=[r"x^2"], size=48, color="white", display=True,
                    padding=4, gap=0, align="left")
        args.update(kw)
        return _formula_cache_path(_build_formula_spec("formula", **args))
    base = path()
    if path() != base:
        return False, "同一内容で異なるパスになりました（content-addressed でない）"
    variants = {
        "latex": path(lines=[r"x^3"]),
        "size": path(size=64),
        "color": path(color="red"),
        "display": path(display=False),
        "padding": path(padding=8),
    }
    same = [k for k, v in variants.items() if v == base]
    if same:
        return False, f"キャッシュ鍵に反映されていません: {same}"
    if len(set(variants.values())) != len(variants):
        return False, "異なる入力が同一パスに衝突しました"
    if "__cache__" not in base.replace("\\", "/") or not base.endswith(".png"):
        return False, f"キャッシュ配下のPNGパスではありません: {base}"
    return True, f"5要素すべてが鍵に反映（例: {os.path.basename(base)}）"


def check_formula_object_is_image():
    """formula: 戻り値は画像Objectで、通常のEffect（fade/move）を適用できる"""
    obj = formula(r"E = mc^2", size=48, duration=3)
    if obj.media_type != "image":
        return False, f"media_type が image ではありません: {obj.media_type}"
    if obj.duration != 3.0:
        return False, f"duration が反映されていません: {obj.duration}"
    obj <= fade(lambda u: u) & move(x=0.5, y=0.5, anchor="center")
    names = [e.name for e in obj.effects]
    if "fade" not in names or "move" not in names:
        return False, f"Effectが適用できていません: {names}"
    if _is_cache_artifact_path(obj.source) is not True:
        return False, f"sourceがキャッシュ配下ではありません: {obj.source}"
    return True, f"画像Object / effects={names}"


def check_formula_playwright_missing():
    """formula: Playwright 未導入時は導入方法を示す親切なエラーになる"""
    import builtins
    real_import = builtins.__import__

    def fake_import(name, *a, **kw):
        if name.startswith("playwright"):
            raise ImportError("No module named 'playwright'")
        return real_import(name, *a, **kw)

    builtins.__import__ = fake_import
    try:
        from scriptvedit.formula import _import_playwright
        _import_playwright("formula")
        return False, "Playwright 不在でも例外になりませんでした"
    except RuntimeError as e:
        msg = str(e)
        ok = "Playwright" in msg and "pip install playwright" in msg and "chromium" in msg
        return (True, msg.splitlines()[0]) if ok else (False, f"メッセージ不適切: {msg}")
    finally:
        builtins.__import__ = real_import


def check_formula_katex_vendored():
    """formula: KaTeX がリポジトリ同梱（CDN参照なし＝オフラインで動く）"""
    from scriptvedit.formula import _KATEX_DIR, _FORMULA_TEMPLATE
    from scriptvedit.web import _template_path
    missing = [f for f in ("katex.min.css", "katex.min.js")
               if not os.path.exists(os.path.join(_KATEX_DIR, f))]
    if missing:
        return False, f"同梱KaTeXが不足: {missing}"
    fonts = [f for f in os.listdir(os.path.join(_KATEX_DIR, "fonts"))
             if f.endswith(".woff2")]
    if len(fonts) < 5:
        return False, f"KaTeXフォントが不足: {len(fonts)}件"
    with open(_template_path(_FORMULA_TEMPLATE), encoding="utf-8") as f:
        html = f.read()
    if "//" in html.split("vendor/katex")[0].replace("<!DOCTYPE", "").replace("http-equiv", ""):
        pass  # コメント等の // は許容（下の http 参照チェックが本命）
    if "http://" in html or "https://" in html:
        return False, "テンプレートが外部URLを参照しています（オフライン動作不可）"
    return True, f"KaTeX同梱OK（フォント{len(fonts)}件・外部URL参照なし）"


def check_formula_katex_fingerprint_includes_fonts():
    """formula: KaTeXフォント(woff2)もキャッシュ鍵に入る（字形崩れPNGの焼き付き防止）

    git管理下のvendorフォントを直接書き換えると、同時pytest実行や中断で
    tracked ファイルに変更が残留する事故になる（issue #13 P2-20）。
    vendor全体を一時ディレクトリへコピーし、モジュール属性を差し替えて検証する。
    """
    import shutil
    # 属性参照だと公開関数 formula に隠されるため、モジュールを直接 import
    from importlib import import_module
    formula_mod = import_module("scriptvedit.formula")
    from scriptvedit.cache import _FFP_MEMO

    orig_dir = formula_mod._KATEX_DIR
    tmp_root = tempfile.mkdtemp(prefix="svkatex_")
    try:
        katex_copy = os.path.join(tmp_root, "katex")
        shutil.copytree(orig_dir, katex_copy)
        fonts_dir = os.path.join(katex_copy, "fonts")
        fonts = sorted(f for f in os.listdir(fonts_dir) if f.endswith(".woff2"))
        if not fonts:
            return False, "KaTeXフォントがありません"
        target = os.path.join(fonts_dir, fonts[0])
        formula_mod._KATEX_DIR = katex_copy
        try:
            _FFP_MEMO.clear()
            before = formula_mod._katex_fingerprint()
            with open(target, "ab") as f:
                f.write(b"\x00")  # コピーしたフォントを壊す（内容を変える）
            _FFP_MEMO.clear()  # 同一プロセス内メモ化を無効化
            after = formula_mod._katex_fingerprint()
        finally:
            formula_mod._KATEX_DIR = orig_dir
            _FFP_MEMO.clear()
        if before == after:
            return False, "フォントを変更しても指紋が変わりません（鍵にフォントが入っていない）"
        return True, f"フォント{len(fonts)}件が鍵に反映（{fonts[0]} 変更で指紋変化）"
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


# --- 素材ディレクトリ解決（assets） ---

def check_assets_dir_prefers_user_project():
    """assets: 利用者プロジェクト(cwd)の assets/ がパッケージ同梱より優先される

    想定運用: 動画編集用フォルダから scriptvedit をライブラリとして使い、
    そのフォルダ固有の assets/ を持つ（editable install でリポジトリの assets/ に
    奪われてはならない）。
    SCRIPTVEDIT_ASSETS は assets/ の上書きではなく共有ライブラリの探索パスなので、
    設定されていてもプロジェクトの assets/ が勝つ（新仕様）。
    """
    from scriptvedit import assets_dir
    tmp = tempfile.mkdtemp(prefix="svproj_")
    img_dir = os.path.join(tmp, "assets", "images")
    os.makedirs(img_dir)
    logo = os.path.join(img_dir, "logo.png")
    with open(logo, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n dummy")
    # 共有ライブラリ（環境変数）を設定しても assets/ の場所は乗っ取られない
    lib = os.path.join(tmp, "shared_lib")
    os.makedirs(os.path.join(lib, "images"))
    with open(os.path.join(lib, "images", "shared.png"), "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n shared")
    old_cwd = os.getcwd()
    old_env = os.environ.get("SCRIPTVEDIT_ASSETS")
    os.environ["SCRIPTVEDIT_ASSETS"] = lib
    try:
        os.chdir(tmp)
        got_dir = assets_dir()
        got = asset("images/logo.png")
        if not os.path.samefile(got_dir, os.path.join(tmp, "assets")):
            return False, f"利用者プロジェクトの assets/ が選ばれていません: {got_dir}"
        if not os.path.samefile(got, logo):
            return False, f"asset() が別ファイルを返しました: {got}"
        # 共有ライブラリの素材は assets/_imported/ へコピーされて解決される
        shared = asset("images/shared.png")
        want = os.path.join(tmp, "assets", "_imported", "images", "shared.png")
        if not os.path.samefile(shared, want):
            return False, f"共有ライブラリの素材が _imported へ取り込まれていません: {shared}"
        # cwd を戻せばリポジトリの assets/ に追随する（キャッシュで固まらない）
        os.chdir(old_cwd)
        if os.path.samefile(assets_dir(), os.path.join(tmp, "assets")):
            return False, "cwd を戻しても前回の assets/ を返しています（キャッシュ汚染）"
        return True, f"利用者プロジェクト優先＋共有ライブラリ取り込みを確認: {got}"
    finally:
        os.chdir(old_cwd)
        if old_env is None:
            os.environ.pop("SCRIPTVEDIT_ASSETS", None)
        else:
            os.environ["SCRIPTVEDIT_ASSETS"] = old_env
        shutil.rmtree(tmp, ignore_errors=True)


# --- thumbnail / storyboard ---

def check_thumbnail_generates_formula_png():
    """thumbnail(): formula の数式PNGが未生成でも生成される（render不要で完結する）"""
    if shutil.which("ffmpeg") is None:
        _skip("ffmpeg が無い環境")
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        _skip("Playwright が無い環境")
    layer = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "layers", "test93_formula_thumb.py")
    out = os.path.join(tempfile.gettempdir(), "sv_thumb_formula.png")
    if os.path.exists(out):
        os.remove(out)
    p = Project()
    p.configure(width=640, height=360, fps=15, background_color="black")
    p.layer(layer, priority=0)
    try:
        p.thumbnail(1.0, out)
    except RuntimeError as e:
        if "Chromium" in str(e):
            _skip("Chromium 未導入")
        raise
    try:
        if not os.path.exists(out):
            return False, "サムネイルが生成されませんでした"
        pngs = [o.source for o in p.objects
                if isinstance(o, Object) and getattr(o, "_formula_spec", None)]
        if not pngs:
            return False, "formula Object が登録されていません"
        missing = [s for s in pngs if not os.path.exists(s)]
        if missing:
            return False, f"数式PNGが生成されていません: {missing}"
        return True, f"数式PNG {len(pngs)}件 + サムネイル生成OK"
    finally:
        if os.path.exists(out):
            os.remove(out)


# --- ケイパビリティ・マニフェスト（describe） ---

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# マニフェストのエントリを持つセクション（kind ごと）
_OP_SECTIONS = (("effects", "effect"), ("transforms", "transform"),
                ("audio_effects", "audio_effect"))


def _ground_truth_ops():
    """実装コードから「存在しうる操作名」を機械的に抽出する（網羅性検証の正解集合）。

    scriptvedit パッケージ内で構築される Effect("x")/Transform("x")/AudioEffect("x")
    の全リテラルに加え、_BAKEABLE_EFFECTS 等のレジストリも突き合わせる。
    将来 Effect を足してマニフェストに載せ忘れたら、このテストが落ちる。
    """
    # パッケージの全 .py を走査（分割後はモジュールをまたいで定義される）
    pkg_dir = os.path.dirname(os.path.abspath(sv.__file__))
    src = ""
    for root, _dirs, files in os.walk(pkg_dir):
        for fn in sorted(files):
            if fn.endswith(".py"):
                with open(os.path.join(root, fn), encoding="utf-8") as f:
                    src += f.read() + "\n"
    kinds = {"Effect": "effect", "Transform": "transform",
             "AudioEffect": "audio_effect"}
    ground = {"effect": set(), "transform": set(), "audio_effect": set()}
    for m in re.finditer(r"\b(AudioEffect|Effect|Transform)\(\s*[\"']([a-z_0-9]+)[\"']", src):
        ground[kinds[m.group(1)]].add(m.group(2))
    # レジストリ側（ディスパッチを持たない bakeable/時間操作も取りこぼさない）
    ground["effect"] |= set(_BAKEABLE_EFFECTS)
    ground["effect"] |= set(_TIME_LIVE_EFFECTS)
    ground["effect"] |= set(_TERMINAL_FRAME_EFFECTS)
    # プラグインは plugins セクションで扱う（組込Effectの網羅性からは除外）
    ground["effect"] -= set(_EFFECT_PLUGINS)
    return ground


def _manifest_covered_ops(m):
    """マニフェストが internal 名でカバーしている操作名"""
    cov = {"effect": set(), "transform": set(), "audio_effect": set()}
    for section, kind in _OP_SECTIONS:
        for e in m[section]:
            cov[kind] |= set(e.get("effect_names", []))
    return cov


def check_describe_json_serializable():
    """describe() が JSON シリアライズ可能な dict を返す"""
    m = describe()
    if not isinstance(m, dict):
        return False, f"dict ではない: {type(m)}"
    try:
        s = json.dumps(m, ensure_ascii=False)
    except (TypeError, ValueError) as e:
        return False, f"JSON 化できません: {e}"
    back = json.loads(s)
    if back["library"] != "scriptvedit":
        return False, "library フィールドが不正"
    for key in ("usage", "constraints", "enums", "effects", "transforms",
                "audio_effects", "factories", "objects", "project_methods",
                "expr", "plugins", "stats"):
        if key not in back:
            return False, f"セクション欠落: {key}"
    return True, f"JSON {len(s)}バイト / {back['stats']}"


def check_describe_effect_exhaustive():
    """網羅性: 実装が構築しうる全 Effect がマニフェストに載っている"""
    m = describe()
    ground = _ground_truth_ops()
    cov = _manifest_covered_ops(m)
    missing = ground["effect"] - cov["effect"]
    if missing:
        return False, ("マニフェスト未掲載の Effect: %s（describe() に載るよう "
                       "ファクトリを __all__ へ公開するか _MANIFEST_INTERNAL_OPS へ宣言）"
                       % sorted(missing))
    return True, f"組込Effect {len(ground['effect'])}件すべて掲載"


def check_describe_transform_audio_exhaustive():
    """網羅性: 全 Transform / AudioEffect がマニフェストに載っている"""
    m = describe()
    ground = _ground_truth_ops()
    cov = _manifest_covered_ops(m)
    miss_t = ground["transform"] - cov["transform"]
    miss_a = ground["audio_effect"] - cov["audio_effect"]
    if miss_t or miss_a:
        return False, f"未掲載 Transform={sorted(miss_t)} AudioEffect={sorted(miss_a)}"
    return True, (f"Transform {len(ground['transform'])}件 / "
                  f"AudioEffect {len(ground['audio_effect'])}件すべて掲載")


def check_describe_public_api_exhaustive():
    """網羅性: __all__ の公開callableが必ずどこかのセクションに載る"""
    m = describe()
    listed = set()
    for section in _MANIFEST_ENTRY_SECTIONS:
        for e in m.get(section, []):
            listed.add(e["name"])
            listed.add(e["name"].split(".")[-1])
    missing = []
    for name in sv.__all__:
        obj = getattr(sv, name, None)
        if obj is None or not callable(obj):
            continue  # PI/E/P などの定数は対象外
        if name not in listed:
            missing.append(name)
    if missing:
        return False, f"マニフェスト未掲載の公開API: {sorted(missing)}"
    return True, f"公開callable {len(listed)}件を掲載"


def check_describe_bakeable_matches_registry():
    """bakeable フラグが _BAKEABLE_EFFECTS と整合している"""
    m = describe()
    bad = []
    for e in m["effects"]:
        inames = e.get("effect_names") or []
        if not inames:
            continue
        expect = all(n in _BAKEABLE_EFFECTS for n in inames)
        if e.get("bakeable") != expect:
            bad.append(f"{e['name']}: manifest={e.get('bakeable')} 実体={expect}")
    if bad:
        return False, f"bakeable 不一致: {bad}"
    live = [e["name"] for e in m["effects"] if not e.get("bakeable")]
    return True, f"bakeable 整合。live: {len(live)}件"


def check_describe_plugin_listed():
    """登録済みプラグインが plugins セクションに載る（スキーマ形式もそろう）"""
    from scriptvedit import effect_plugin, unregister_plugin

    @effect_plugin("t_manifest_fx", bakeable=True, category="視覚効果",
                   params={"radius": {"type": "number", "default": 4,
                                      "min": 0, "max": 50, "desc": "半径"}})
    def build_t_manifest_fx(params, ctx):
        """マニフェスト検証用プラグイン"""
        return [f"gblur=sigma={params['radius']}"]

    try:
        m = describe()
        entry = next((e for e in m["plugins"] if e["name"] == "t_manifest_fx"), None)
        if entry is None:
            return False, "plugins セクションに載っていません"
        if entry["bakeable"] is not True or entry["category"] != "視覚効果":
            return False, f"メタ情報が不正: {entry}"
        p = entry["params"].get("radius")
        if not p or p["type"] != "number" or p["default"] != 4 or p["max"] != 50:
            return False, f"params スキーマが不正: {p}"
        if entry["summary"] != "マニフェスト検証用プラグイン":
            return False, f"summary が docstring 由来でない: {entry['summary']}"
        # プラグインは組込 effects セクションには出ない
        if any(e["name"] == "t_manifest_fx" for e in m["effects"]):
            return False, "effects セクションに重複掲載されています"
        json.dumps(m, ensure_ascii=False)
        return True, f"プラグイン掲載 OK: {entry['summary']}"
    finally:
        unregister_plugin("t_manifest_fx")


def check_describe_constraints_nonempty():
    """constraints（既知の落とし穴）が空でなく、主要な地雷を含む"""
    m = describe()
    cons = m["constraints"]
    if not cons:
        return False, "constraints が空です"
    ids = {c["id"] for c in cons}
    required = {"text_size_const", "reverse_max_30s", "alpha_container",
                "layer_cache_no_audio", "blend_mode_canvas", "tts_backend",
                "scipy_required", "one_file_one_layer", "terminal_frame_effect_last"}
    missing = required - ids
    if missing:
        return False, f"必須の制約が欠落: {sorted(missing)}"
    for c in cons:
        for key in ("id", "topic", "severity", "text", "applies_to"):
            if key not in c:
                return False, f"制約 {c.get('id')} に {key} がありません"
    return True, f"constraints {len(cons)}件（必須{len(required)}件を含む）"


def check_describe_notes_propagated():
    """制約が該当エントリの notes にも展開される（text の size 定数制約）"""
    m = describe()
    text_entry = next(e for e in m["factories"] if e["name"] == "text")
    notes = " ".join(text_entry.get("notes", []))
    if "size" not in notes or "SEGV" not in notes:
        return False, f"text の notes に size 制約がありません: {notes[:60]}"
    rev = next(e for e in m["effects"] if e["name"] == "reverse")
    if "30" not in " ".join(rev.get("notes", [])):
        return False, "reverse の notes に30秒上限がありません"
    return True, "notes に制約が展開されている"


def check_describe_usage_section():
    """usage セクションに AI が書き始めるための最小情報がある"""
    m = describe()
    u = m["usage"]
    for key in ("overview", "concepts", "main_script", "layer_file", "dsl",
                "plugin_template", "workflow", "cli"):
        if not u.get(key):
            return False, f"usage.{key} が空です"
    if "from scriptvedit import *" not in u["layer_file"]:
        return False, "layer_file に import 行がありません"
    if "@effect_plugin" not in u["plugin_template"]:
        return False, "plugin_template が不正です"
    return True, f"usage OK（concepts {len(u['concepts'])}件）"


def check_describe_enums():
    """enums が実装側の集合と一致する"""
    m = describe()
    en = m["enums"]
    if set(en["blend_mode"]) != set(_BLEND_MODES):
        return False, "blend_mode の集合が実装と不一致"
    if set(en["xfade_transition"]) != set(_XFADE_TRANSITIONS):
        return False, "xfade_transition の集合が実装と不一致"
    if set(en["preset"]) != set(_PRESETS):
        return False, "preset の集合が実装と不一致"
    if set(en["encoder"]) != set(_ENCODER_MAP):
        return False, "encoder の集合が実装と不一致"
    # blend_mode の choices がエントリにも展開される
    bm = next(e for e in m["effects"] if e["name"] == "blend_mode")
    if "screen" not in bm["params"]["mode"]["choices"]:
        return False, "blend_mode の choices が展開されていません"
    return True, (f"blend_mode {len(en['blend_mode'])} / "
                  f"xfade {len(en['xfade_transition'])} / preset {len(en['preset'])}")


def check_describe_filter_kind():
    """describe(kind=...) で種別を絞れる / 未知の kind は suggest 付きエラー"""
    m = describe(kind="effect")
    if "effects" not in m or "factories" in m:
        return False, f"kind フィルタが効いていません: {list(m)}"
    if not m["effects"]:
        return False, "effects が空です"
    try:
        describe(kind="effects")   # 単数形が正しい
        return False, "未知の kind でエラーになりません"
    except ValueError as e:
        if "もしかして" not in str(e):
            return False, f"suggest がありません: {e}"
    return True, f"kind=effect → {len(m['effects'])}件"


def check_describe_filter_name():
    """describe(name=...) で単一エントリ / 未知の名前は suggest 付きエラー"""
    m = describe(name="fade")
    if len(m.get("effects", [])) != 1 or m["effects"][0]["name"] != "fade":
        return False, f"単一エントリになっていません: {m.get('effects')}"
    if m["effects"][0]["params"]["alpha"]["type"] != "expr":
        return False, "fade の alpha が expr 型ではありません"
    # 該当する制約だけが残る
    ids = {c["id"] for c in m["constraints"]}
    if "text_size_const" in ids:
        return False, "無関係な制約が残っています"
    # 名前の決まり（topic 命名）は全体の describe と --kind に載せ、--name には付けない
    if any(c["topic"] == "命名" for c in m["constraints"]):
        return False, "名前の決まり（topic 命名）が --name の結果に付いています"
    if not {"time_arg_names", "zoom_land", "rect_xyxy"} <= {
            c["id"] for c in describe()["constraints"]}:
        return False, "名前の決まり（topic 命名）が全体の describe にありません"
    # メソッドも短縮名で引ける
    m2 = describe(name="render")
    if not m2.get("project_methods"):
        return False, "Project.render を name=render で引けません"
    try:
        describe(name="fadee")
        return False, "未知の name でエラーになりません"
    except ValueError as e:
        if "もしかして" not in str(e) or "fade" not in str(e):
            return False, f"suggest がありません: {e}"
    return True, "name フィルタ + suggest OK"


def check_describe_signature_autoderived():
    """シグネチャ/既定値が inspect から自動導出されている"""
    m = describe()
    idx = {e["name"]: e for e in m["effects"]}
    wipe_e = idx["wipe"]
    if wipe_e["signature"] != "wipe(direction='left', progress=None)":
        return False, f"シグネチャが自動導出されていません: {wipe_e['signature']}"
    if wipe_e["params"]["direction"]["choices"] != ["left", "right", "up", "down"]:
        return False, "choices が展開されていません"
    # throw は内部 Effect 名が move（公開名と内部名の差を記録する）
    if idx["throw"]["effect_names"] != ["move"]:
        return False, f"throw の internal 名が不正: {idx['throw']['effect_names']}"
    # lambda/Expr を受け取れる引数は expr 型として自動検出される
    if idx["scale"]["params"]["value"]["type"] != "expr":
        return False, "scale.value が expr 型ではありません"
    return True, "signature/choices/expr型の自動導出 OK"


def check_describe_markdown():
    """describe_markdown() が Markdown を返す"""
    md = describe_markdown()
    if not md.startswith("# scriptvedit"):
        return False, "見出しがありません"
    for needed in ("## 既知の制約・落とし穴", "### `fade(alpha=1.0)`", "bakeable",
                   "## 使い方（AI向け）"):
        if needed not in md:
            return False, f"Markdown に {needed} がありません"
    return True, f"Markdown {len(md)}文字"


def _run_cli(*args):
    """python -m scriptvedit ... をリポジトリルートで実行する"""
    return subprocess.run(
        [sys.executable, "-m", "scriptvedit"] + list(args),
        cwd=_REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120)


def check_describe_cli_json():
    """CLI: python -m scriptvedit describe → JSON を stdout"""
    r = _run_cli("describe")
    if r.returncode != 0:
        return False, f"終了コード {r.returncode}: {r.stderr[:120]}"
    try:
        m = json.loads(r.stdout)
    except ValueError as e:
        return False, f"stdout が JSON ではありません: {e}"
    if m["library"] != "scriptvedit" or not m["effects"]:
        return False, "マニフェスト内容が不正"
    return True, f"CLI JSON OK（effects {len(m['effects'])}件）"


def check_describe_cli_md_and_filters():
    """CLI: --format md / --kind / --name / 未知名は終了コード2"""
    r = _run_cli("describe", "--format", "md")
    if r.returncode != 0 or not r.stdout.startswith("# scriptvedit"):
        return False, f"--format md が失敗: rc={r.returncode}"
    r = _run_cli("describe", "--kind", "transform")
    if r.returncode != 0:
        return False, "--kind が失敗"
    m = json.loads(r.stdout)
    if "transforms" not in m or "effects" in m:
        return False, f"--kind が効いていません: {list(m)}"
    r = _run_cli("describe", "--name", "fade")
    if r.returncode != 0:
        return False, "--name が失敗"
    m = json.loads(r.stdout)
    if len(m["effects"]) != 1:
        return False, "--name が単一エントリになりません"
    # 近い名前があれば suggest 付き、無くてもエラー終了（rc=2）
    r = _run_cli("describe", "--name", "fadee")
    if r.returncode != 2 or "もしかして" not in r.stderr or "fade" not in r.stderr:
        return False, f"typo の suggest が出ません: rc={r.returncode}"
    r = _run_cli("describe", "--name", "nonexistent_fx")
    if r.returncode != 2 or "ありません" not in r.stderr:
        return False, f"未知名の扱いが不正: rc={r.returncode}"
    return True, "CLI md/--kind/--name/エラー終了コード OK"


def check_describe_cli_output_file():
    """CLI: -o でファイル出力"""
    # 固定名だと同時pytest実行で相互に消し合うため pid+uuid でユニーク化
    import uuid as _uuid
    out = os.path.join(
        tempfile.gettempdir(),
        f"_sv_manifest_test_{os.getpid()}_{_uuid.uuid4().hex[:8]}.json")
    try:
        r = _run_cli("describe", "-o", out)
        if r.returncode != 0:
            return False, f"終了コード {r.returncode}"
        if not os.path.exists(out):
            return False, "ファイルが作られていません"
        with open(out, encoding="utf-8") as f:
            m = json.load(f)
        if not m["effects"]:
            return False, "内容が空です"
        return True, f"-o 出力 OK（{os.path.getsize(out)}バイト）"
    finally:
        if os.path.exists(out):
            os.remove(out)


# --- issue #3〜#7 の回帰テスト（dry_runでは検出できないffmpeg式レベルのバグ） ---

def check_easing_numeric_regression():
    """#3: 全easing 34本が標準定義（easings.net）と数値一致（誤差<1e-3）"""
    import math as _m
    _PI = _m.pi
    c1 = 1.70158
    c2 = c1 * 1.525
    c3 = c1 + 1
    c4 = (2 * _PI) / 3
    c5 = (2 * _PI) / 4.5

    def _out_bounce(t):
        n1, d1 = 7.5625, 2.75
        if t < 1 / d1:
            return n1 * t * t
        if t < 2 / d1:
            t -= 1.5 / d1
            return n1 * t * t + 0.75
        if t < 2.5 / d1:
            t -= 2.25 / d1
            return n1 * t * t + 0.9375
        t -= 2.625 / d1
        return n1 * t * t + 0.984375

    def _in_out_elastic(t):
        if t <= 0.001:
            return 0.0
        if t >= 0.999:
            return 1.0
        if t < 0.5:
            return -(2 ** (20 * t - 10)) * _m.sin((20 * t - 11.125) * c5) / 2
        return (2 ** (-20 * t + 10)) * _m.sin((20 * t - 11.125) * c5) / 2 + 1

    refs = {
        "linear": lambda t: t,
        "ease_in_quad": lambda t: t ** 2,
        "ease_out_quad": lambda t: 1 - (1 - t) ** 2,
        "ease_in_out_quad": lambda t: 2 * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 2 / 2,
        "ease_in_cubic": lambda t: t ** 3,
        "ease_out_cubic": lambda t: 1 - (1 - t) ** 3,
        "ease_in_out_cubic": lambda t: 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2,
        "ease_in_quart": lambda t: t ** 4,
        "ease_out_quart": lambda t: 1 - (1 - t) ** 4,
        "ease_in_out_quart": lambda t: 8 * t ** 4 if t < 0.5 else 1 - (-2 * t + 2) ** 4 / 2,
        "ease_in_quint": lambda t: t ** 5,
        "ease_out_quint": lambda t: 1 - (1 - t) ** 5,
        "ease_in_out_quint": lambda t: 16 * t ** 5 if t < 0.5 else 1 - (-2 * t + 2) ** 5 / 2,
        "ease_in_sine": lambda t: 1 - _m.cos(t * _PI / 2),
        "ease_out_sine": lambda t: _m.sin(t * _PI / 2),
        "ease_in_out_sine": lambda t: (1 - _m.cos(t * _PI)) / 2,
        "ease_in_expo": lambda t: 0.0 if t <= 0.001 else 2 ** (10 * t - 10),
        "ease_out_expo": lambda t: 1.0 if t >= 0.999 else 1 - 2 ** (-10 * t),
        "ease_in_out_expo": lambda t: (
            0.0 if t <= 0.001 else 1.0 if t >= 0.999 else
            2 ** (20 * t - 10) / 2 if t < 0.5 else (2 - 2 ** (-20 * t + 10)) / 2),
        "ease_in_circ": lambda t: 1 - _m.sqrt(1 - t * t),
        "ease_out_circ": lambda t: _m.sqrt(1 - (t - 1) ** 2),
        "ease_in_out_circ": lambda t: (
            (1 - _m.sqrt(1 - (2 * t) ** 2)) / 2 if t < 0.5
            else (_m.sqrt(1 - (2 * t - 2) ** 2) + 1) / 2),
        "ease_in_back": lambda t: c3 * t ** 3 - c1 * t ** 2,
        "ease_out_back": lambda t: 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2,
        "ease_in_out_back": lambda t: (
            ((2 * t) ** 2 * ((c2 + 1) * 2 * t - c2)) / 2 if t < 0.5
            else ((2 * t - 2) ** 2 * ((c2 + 1) * (2 * t - 2) + c2) + 2) / 2),
        "ease_in_elastic": lambda t: (
            0.0 if t <= 0.001 else 1.0 if t >= 0.999 else
            -(2 ** (10 * t - 10)) * _m.sin((10 * t - 10.75) * c4)),
        "ease_out_elastic": lambda t: (
            0.0 if t <= 0.001 else 1.0 if t >= 0.999 else
            2 ** (-10 * t) * _m.sin((10 * t - 0.75) * c4) + 1),
        "ease_in_out_elastic": _in_out_elastic,
        "ease_in_bounce": lambda t: 1 - _out_bounce(1 - t),
        "ease_out_bounce": _out_bounce,
        "ease_in_out_bounce": lambda t: (
            (1 - _out_bounce(1 - 2 * t)) / 2 if t < 0.5
            else (1 + _out_bounce(2 * t - 1)) / 2),
    }
    points = [0.0, 0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875, 1.0]
    bad = []
    for name, ref in refs.items():
        fn = getattr(sv, name)
        for t in points:
            got = fn(sv.Const(t)).eval_at(0)
            want = ref(t)
            if abs(got - want) >= 1e-3:
                bad.append(f"{name}(t={t}): got={got:.6f} want={want:.6f}")
    # #3 の症状固有チェック: t=0.5 で 0.5（修正前は 1.5）かつ連続
    v_mid = sv.ease_in_out_elastic(sv.Const(0.5)).eval_at(0)
    if abs(v_mid - 0.5) >= 1e-6:
        bad.append(f"ease_in_out_elastic(0.5)={v_mid:.4f}（0.5であるべき）")
    lo = sv.ease_in_out_elastic(sv.Const(0.4999999)).eval_at(0)
    hi = sv.ease_in_out_elastic(sv.Const(0.5000001)).eval_at(0)
    if abs(hi - lo) >= 1e-3:
        bad.append(f"t=0.5で不連続: {lo:.4f} → {hi:.4f}")
    if bad:
        return False, "; ".join(bad[:5])
    return True, f"easing {len(refs)}本 × {len(points)}点が標準定義と一致"


def check_and_or_no_unknown_ffmpeg_funcs():
    """#4: and_/or_ が ffmpeg 非対応の and()/or() を出力せず、0/1論理値は従来と同値"""
    u = sv.Var("u")
    a = sv.and_(sv.gt(u, 0.2), sv.lt(u, 0.8))
    o = sv.or_(sv.lt(u, 0.2), sv.gt(u, 0.8))
    sa = a.to_ffmpeg("T")
    so = o.to_ffmpeg("T")
    if "and(" in sa or "or(" in sa:
        return False, f"and_ が and()/or() を出力: {sa}"
    if "and(" in so or "or(" in so:
        return False, f"or_ が and()/or() を出力: {so}"
    # eval_at の論理値が従来（a!=0 and/or b!=0 → 1.0/0.0）と同値であること
    cases = [
        (a.eval_at(0.1), 0.0), (a.eval_at(0.5), 1.0), (a.eval_at(0.9), 0.0),
        (o.eval_at(0.1), 1.0), (o.eval_at(0.5), 0.0), (o.eval_at(0.9), 1.0),
        # 非0/1入力（負数・2）でも真理値互換
        (sv.and_(sv.Const(-1), sv.Const(1)).eval_at(0), 1.0),
        (sv.and_(sv.Const(2), sv.Const(0)).eval_at(0), 0.0),
        (sv.or_(sv.Const(0), sv.Const(0)).eval_at(0), 0.0),
        (sv.or_(sv.Const(-2), sv.Const(0)).eval_at(0), 1.0),
    ]
    for i, (got, want) in enumerate(cases):
        if got != want:
            return False, f"eval_at不一致 case[{i}]: got={got} want={want}"
    return True, f"and_={sa[:40]}… / or_={so[:40]}…"


def check_min_max_two_arg_fold():
    """#5: 3引数以上の min/max が2引数の左畳み込み（ffmpegは2引数固定）"""
    u = sv.Var("u")
    m = sv.min(u, 0.5, 0.8)
    sm = m.to_ffmpeg("T")
    if sm != "min(min(T\\,0.5)\\,0.8)":
        return False, f"min の畳み込み不正: {sm}"
    x = sv.max(u, 0.5, 0.8, 0.9)
    sx = x.to_ffmpeg("T")
    if sx != "max(max(max(T\\,0.5)\\,0.8)\\,0.9)":
        return False, f"max の畳み込み不正: {sx}"
    # eval_at は従来通り
    if m.eval_at(0.9) != 0.5 or m.eval_at(0.3) != 0.3:
        return False, f"min eval_at 不一致: {m.eval_at(0.9)}, {m.eval_at(0.3)}"
    if x.eval_at(0.95) != 0.95 or x.eval_at(0.1) != 0.9:
        return False, f"max eval_at 不一致: {x.eval_at(0.95)}, {x.eval_at(0.1)}"
    # 非Expr は builtins へ委譲
    if sv.min(3, 1, 2) != 1 or sv.max(3, 1, 2) != 3:
        return False, "非Expr の min/max が builtins と不一致"
    return True, f"{sm} / {sx}"


def check_wipe_geq_uses_uppercase_T():
    """#6: wipe の geq 進行度式が大文字 T（geq に小文字 t は無い）"""
    _mk_project()
    obj = Object(asset("images/shape_badge.png"))
    obj <= wipe("left")
    flat = str(_build_effect_filters(obj, 0, 2))
    if "clip((t-" in flat:
        return False, f"小文字 t が残存: {flat[:300]}"
    if "clip((T-0)" not in flat:
        return False, f"大文字 T の進行度式が無い: {flat[:300]}"
    return True, "wipe の geq が大文字 T を使用"


def check_color_shift_eq_eval_frame():
    """#7: color_shift の動的 saturation/brightness に eval=frame が付く（定数には付かない）"""
    _mk_project()
    # 動的式 → eval=frame 必須（既定 eval=init だと t=0 で凍結する）
    obj = Object(asset("images/shape_badge.png"))
    obj <= color_shift(saturation=lambda u: 1 + u, brightness=lambda u: 0.2 * u)
    flat = str(_build_effect_filters(obj, 0, 2))
    if "eq=saturation=" not in flat or ":eval=frame" not in flat:
        return False, f"動的式に eval=frame が無い: {flat[:300]}"
    # 定数のみ → eval=frame 不要（挙動不変の最小差分）
    obj2 = Object(asset("images/shape_badge.png"))
    obj2 <= color_shift(saturation=1.2)
    flat2 = str(_build_effect_filters(obj2, 0, 2))
    if "eval=frame" in flat2:
        return False, f"定数のみなのに eval=frame が付いた: {flat2[:300]}"
    if "eq=saturation=1.2" not in flat2:
        return False, f"eq フィルタが無い: {flat2[:300]}"
    return True, "動的=eval=frame付与 / 定数=付与なし"


ALL_TESTS = [
    ("math.sin in lambda", check_math_sin_in_lambda),
    ("未定義アンカー参照", check_undefined_anchor),
    ("同名アンカー異ファイル", check_same_anchor_different_files),
    ("configure typo", check_configure_typo),
    ("50%P == 0.5", check_percent_value),
    ("cache='invalid'", check_cache_invalid),
    ("cache='use' ファイル不在", check_cache_use_no_file),
    ("画像のlength()", check_image_length),
    ("存在しないファイルのlength()", check_missing_file_length),
    ("VideoView.time()禁止", check_view_time_forbidden),
    ("AudioView.until()禁止", check_view_until_forbidden),
    ("VideoView<=音声エフェクト", check_video_audio_effect_mismatch),
    ("AudioView<=映像エフェクト", check_audio_video_effect_mismatch),
    ("非webにkwargs", check_web_kwargs_on_non_web),
    ("web不明kwarg", check_web_unknown_kwarg),
    ("web duration未指定", check_web_no_duration),
    ("web nameパストラバーサル", check_web_name_traversal),
    ("web frames_dir包含ガード", check_web_frames_dir_guard),
    ("subtitle Project未設定", check_subtitle_no_project),
    ("diagram Project未設定", check_diagram_no_project),
    ("subtitle size明示", check_subtitle_with_explicit_size),
    ("-Transform", check_neg_transform),
    ("-Effect", check_neg_effect),
    ("~chain糖衣", check_chain_sugar),
    ("+force演算子", check_force_operator),
    ("-off演算子", check_off_operator),
    ("~fast品質", check_fast_quality),
    ("+chain force", check_chain_force),
    ("FFP変化検出", check_ffp_change_detection),
    ("checkpoint FFP署名", check_checkpoint_signature_uses_ffp),
    ("web deps引数", check_web_deps_accepted),
    ("video time未指定checkpoint", check_video_no_time_checkpoint_has_duration),
    ("video time指定checkpoint", check_video_with_time_uses_specified_duration),
    ("morph_to非Object", check_morph_to_non_object),
    ("morph_to末尾でない", check_morph_to_not_last),
    ("rotate引数なし", check_rotate_no_args),
    ("rotate_to引数なし", check_rotate_to_no_args),
    ("rotate_to move保持", check_rotate_to_preserves_move),
    ("morph_to回避策メッセージ", check_morph_to_hint_message),
    ("probe不可has_audio=False", check_probe_failure_has_audio_false),
    ("画像time()省略", check_image_time_no_args),
    ("crop w/h未指定", check_crop_no_size),
    ("pad w/h未指定", check_pad_no_size),
    ("color_shift引数なし", check_color_shift_no_args),
    ("crop filter in checkpoint", check_crop_filter_in_checkpoint),
    ("pad filter in checkpoint", check_pad_filter_in_checkpoint),
    ("blur filter in checkpoint", check_blur_filter_in_checkpoint),
    ("eq filter in checkpoint", check_eq_filter_in_checkpoint),
    ("wipe filter in checkpoint", check_wipe_filter_in_checkpoint),
    ("wipe 未知方向", check_wipe_invalid_direction),
    ("wipe top/bottom は消した", check_wipe_top_bottom_removed),
    ("scale(式) filter in checkpoint", check_scale_expr_filter_in_checkpoint),
    ("color_shift filter in checkpoint", check_color_shift_filter_in_checkpoint),
    ("rotate_to filter in checkpoint", check_rotate_to_filter_in_checkpoint),
    ("move survives bakeable", check_move_survives_bakeable_checkpoint),
    ("shake is live", check_shake_is_live),
    ("web deps invalidation", check_web_deps_invalidation),
    ("until cue+秒 正", check_until_offset_positive),
    ("until cue+秒 負", check_until_offset_negative),
    ("until ずらしなし", check_until_offset_zero_default),
    ("tag name anchors", check_tag_name_anchors),
    ("tag name重複", check_tag_name_duplicate),
    ("tag name+until", check_tag_name_with_until),
    ("show非進行", check_show_no_advance),
    ("show_until anchor", check_show_until_with_anchor),
    ("show priority", check_show_priority_override),
    ("compute objects除外", check_compute_removes_from_objects),
    ("compute live error", check_compute_live_effect_error),
    ("compute戻り値", check_compute_returns_object),
    ("chroma_key similarity範囲", check_chroma_key_similarity_range),
    ("chroma_key 不正色", check_chroma_key_bad_color),
    ("vignette angle+strength同時", check_vignette_both_args),
    ("pixelize Expr拒否", check_pixelize_expr_rejected),
    ("glow intensity範囲", check_glow_intensity_range),
    ("lut ファイル不在", check_lut_missing_file),
    ("lut 未対応拡張子", check_lut_bad_ext),
    ("glitch interval範囲", check_glitch_interval_range),
    ("perspective_warp 非数値", check_perspective_warp_non_numeric),
    ("lens k1範囲", check_lens_k1_range),
    ("drop_shadow 不正色", check_drop_shadow_bad_color),
    ("outline width範囲", check_outline_width_range),
    ("slideshow 画像1枚", check_slideshow_one_image),
    ("slideshow 未知transition", check_slideshow_unknown_transition),
    ("slideshow t_dur過大", check_slideshow_tdur_too_long),
    ("transition 加工済み拒否", check_transition_with_effects),
    ("transition 画像time必須", check_transition_image_needs_time),
    ("transition Object消費", check_transition_consumes_objects),
    ("glow filter in checkpoint", check_glow_filter_in_checkpoint),
    ("drop_shadow filter in checkpoint", check_drop_shadow_filter_in_checkpoint),
    # --- テキスト/字幕/オーディオ系（新機能） ---
    ("text フォント不在", check_text_font_missing),
    ("text size式拒否", check_text_size_expr_rejected),
    ("text 不正anchor", check_text_bad_anchor),
    ("text time省略", check_text_time_omit),
    ("text border負値", check_text_border_negative),
    ("text border式拒否", check_text_border_expr_rejected),
    ("text shadow形状不正", check_text_shadow_bad_shape),
    ("typewriter cps不正", check_typewriter_bad_cps),
    ("counter 未対応format", check_counter_float_format),
    ("counter アポストロフィformat", check_counter_apostrophe_format),
    ("subtitles ファイル不在", check_subtitles_missing_file),
    ("subtitles 拡張子不正", check_subtitles_bad_ext),
    ("duck_under 非Object", check_duck_under_non_object),
    ("duck_under other対象外", check_duck_under_other_not_in_project),
    ("audio_sequence 入力不足", check_audio_sequence_too_few),
    ("audio_sequence 非音声", check_audio_sequence_non_audio),
    ("sfx ソース不在", check_sfx_missing_source),
    ("sfx at空", check_sfx_empty_at),
    ("audio_viz 不正kind", check_audio_viz_bad_kind),
    ("audio_viz ソース不在", check_audio_viz_missing_source),
    ("normalize_audio 範囲外", check_normalize_audio_range),
    ("normalize_audio 消した引数", check_normalize_audio_removed_args),
    ("text drawtext出力", check_text_drawtext_in_cmd),
    ("text 縁取り・影出力", check_text_border_shadow_in_cmd),
    ("text 既定で縁取り・影なし", check_text_default_no_border_shadow),
    ("typewriter/counter 縁取り出力", check_typewriter_counter_border_in_cmd),
    ("normalize_audio loudnorm出力", check_loudnorm_in_cmd),
    # --- 構成・タイムライン・Expr拡張（新機能） ---
    ("explode_to末尾でない", check_explode_to_not_last),
    ("explode_to duration必須", check_explode_to_needs_duration),
    ("assemble_from非Object", check_assemble_from_non_object),
    ("終端Effect2個", check_two_terminal_effects),
    ("move_along点不足", check_move_along_too_few),
    ("path_bezier点数不正", check_path_bezier_bad_count),
    ("group非Object", check_group_non_object),
    ("grid非画像", check_grid_on_non_image),
    ("render窓範囲不正", check_render_window_bad_range),
    ("inertia damping不正", check_inertia_bad_damping),
    ("perlin octaves不正", check_perlin_bad_octaves),
    ("look_at不正パス", check_look_at_bad_path),
    ("param CLI上書き", check_param_cli_override),
    ("marker埋め込み出力", check_marker_in_cmd),
    ("explode particleキャッシュ", check_explode_produces_particle_cache),
    # --- 出力形式・DX（最終ウェーブ） ---
    ("不正preset suggest", check_bad_preset_suggest),
    ("不正encoder suggest", check_bad_encoder_suggest),
    ("configure typo suggest", check_configure_typo_suggest),
    ("encoder フォールバック", check_encoder_fallback),
    ("preset 寸法設定", check_preset_sets_dimensions),
    ("preset 個別上書き", check_preset_override),
    ("GIF出力形式", check_gif_output_format),
    ("透過webm形式", check_alpha_webm_format),
    ("draft鍵分離", check_draft_key_separation),
    ("voice例外処理", check_voice_without_tts_module),
    ("inspect レポート", check_inspect_report_text),
    # --- 統合レビュー修正の追加検証 ---
    ("alpha=True on mp4拒否", check_alpha_on_mp4_rejected),
    ("audio_sequence crossfade過大", check_audio_sequence_short_crossfade),
    ("move_along点数上限", check_move_along_too_many_points),
    ("keyframes点数上限", check_keyframes_too_many_points),
    ("counter目標到達(最後のコマ)", check_counter_reaches_target),
    ("typewriter半開区間", check_typewriter_halfopen_enable),
    # --- 合成・時間操作（mask/blend_mode/speed/video_sequence 等） ---
    ("blend_mode 不正名 suggest", check_blend_mode_bad_name),
    ("blend_mode add/plus は消した", check_blend_mode_add_plus_removed),
    ("reverse 長尺拒否", check_reverse_too_long),
    ("video_sequence t_dur過大", check_video_sequence_tdur_too_big),
    ("video_sequence 1クリップ", check_video_sequence_one_clip),
    ("video_sequence 非動画", check_video_sequence_non_video),
    ("speed factor不正", check_speed_bad_factor),
    ("speed 画像適用拒否", check_speed_on_image),
    ("speed length反映", check_speed_length_reflected),
    ("freeze_frame length反映", check_freeze_frame_length_reflected),
    ("freeze_frame at負", check_freeze_frame_bad_at),
    ("opacity 範囲外", check_opacity_out_of_range),
    ("rounded 負radius", check_rounded_negative),
    ("mask 画像不在", check_mask_missing_file),
    ("mask_wipe 非画像", check_mask_wipe_non_image),
    ("pip border不正", check_pip_bad_border),
    ("pip チェーン構成", check_pip_returns_chain),
    ("progress_bar 不正色", check_progress_bar_bad_color),
    ("from_project 非Project", check_from_project_non_project),
    ("from_project cache不正", check_from_project_bad_cache),
    ("from_project layerなし", check_from_project_no_layers),
    ("atempo 多段分解", check_atempo_chain_decompose),
    ("compute blend_mode拒否", check_compute_rejects_blend_mode),
    # --- 外部モジュール統合（narrate/karaoke/beat_sync/slide/export_metadata） ---
    ("narrate VOICEVOX未起動", check_narrate_without_voicevox),
    ("narrate Narrationタプル", check_narrate_returns_narration_tuple),
    ("narrate subtitle=False", check_narrate_subtitle_false_no_subtitle),
    ("narrate subtitle_style縁取り", check_narrate_subtitle_style_border_shadow),
    # --- TTS バックエンド（voicevox / edge / sapi） ---
    ("tts backend不正", check_tts_backend_invalid),
    ("tts backend環境変数", check_tts_backend_env_selection),
    ("tts backend自動edge", check_tts_backend_fallback_to_edge),
    ("tts VOICEVOX未起動の代替案", check_tts_voicevox_error_suggests_edge),
    ("tts キャッシュ鍵にbackend", check_tts_cache_key_includes_backend),
    ("tts edge rate/pitch写像", check_tts_edge_rate_pitch_mapping),
    ("tts edge speaker解決", check_tts_edge_speaker_resolution),
    ("tts edge 合成wav", check_tts_edge_synth_wav),
    ("tts edge 話者一覧", check_tts_edge_speakers_list),
    ("voice edge バックエンド", check_voice_edge_backend_object),
    ("narrate edge バックエンド", check_narrate_edge_backend),
    ("karaoke ASS \\k生成", check_karaoke_ass_kfired),
    ("karaoke 均等割り", check_karaoke_word_durations_equal_split),
    ("karaoke word_durations不一致", check_karaoke_word_durations_mismatch),
    ("karaoke lines要素不正", check_karaoke_bad_line_tuple),
    ("karaoke end<=start", check_karaoke_end_before_start),
    ("beat_sync 検出+キャッシュ", check_beat_sync_detects_and_caches),
    ("beat_sync ファイル不在", check_beat_sync_missing_file),
    ("slide HTML不在", check_slide_missing_file),
    ("slide 拡張子不正", check_slide_bad_extension),
    ("slide サイズ省略+Project無し", check_slide_size_without_project),
    ("export_metadata JSON形式", check_export_metadata_json),
    ("export_metadata param由来title", check_export_metadata_title_from_param),
    ("export_metadata txt形式", check_export_metadata_txt_format),
    # --- 統合レビュー修正の検証 ---
    ("S3 freeze_frame at>=尺エラー", check_freeze_frame_at_beyond_clip),
    ("S3 freeze at>=尺で尺不加算", check_freeze_frame_at_beyond_length_no_overcount),
    ("S1 speed 自動atrim後置", check_speed_auto_atrim_after_atempo),
    ("S7 rounded 半径クランプ", check_rounded_radius_clamped_in_geq),
    ("S8 probe ストリーム個別尺", check_probe_stream_durations),
    ("S15 narrate dur<=0エラー", check_narrate_zero_duration),
    ("S12 karaoke \\k総和一致", check_karaoke_equal_split_sum_matches),
    ("S13 export json先頭章", check_export_metadata_json_intro_chapter),
    ("S11 beat_sync破損キャッシュ自己修復", check_beat_sync_corrupt_cache_self_heal),
    ("S14 slide ページ切替JS正規化", check_slide_page_js_normalizes_id),
    # --- プラグイン機構 ---
    ("plugin 未知パラメータ+suggest", check_plugin_unknown_param),
    ("plugin 範囲外", check_plugin_out_of_range),
    ("plugin expr受理(liveアニメ)", check_plugin_expr_accepted),
    ("plugin 同名二重登録", check_plugin_duplicate_registration),
    ("plugin 組込名の上書き禁止", check_plugin_builtin_name_conflict),
    ("plugin bakeableチェックポイント", check_plugin_bakeable_checkpoint),
    ("plugin bakeable=Falseはlive", check_plugin_live_not_bakeable),
    ("plugin ソースFFPがキャッシュ鍵", check_plugin_fingerprint_includes_source),
    ("plugin 読込失敗は該当のみスキップ", check_plugin_load_failure_skips_only_bad),
    ("plugin ビルダー戻り値不正", check_plugin_builder_bad_return),
    ("plugin choice suggest", check_plugin_choice_suggest),
    ("plugin スキーマ不正", check_plugin_bad_schema),
    ("plugin マニフェスト", check_plugin_manifest),
    ("plugin 名前空間注入", check_plugin_namespace_injection),
    ("plugin 予約名(サブモジュール)禁止", check_plugin_reserved_submodule_name),
    # --- キャッシュ鍵 ---
    ("ffp ディスクキャッシュ撤廃", check_ffp_no_disk_cache),
    # --- 数式（formula） ---
    ("formula 不正LaTeX", check_formula_invalid_latex),
    ("formula 不正パラメータ", check_formula_bad_params),
    ("formula キャッシュ鍵", check_formula_cache_key),
    ("formula 画像Object+Effect", check_formula_object_is_image),
    ("formula Playwright不在", check_formula_playwright_missing),
    ("formula KaTeX同梱", check_formula_katex_vendored),
    ("formula 鍵にフォント含む", check_formula_katex_fingerprint_includes_fonts),
    # --- 素材解決 / thumbnail ---
    ("assets 利用者プロジェクト優先", check_assets_dir_prefers_user_project),
    ("thumbnail 数式PNG生成", check_thumbnail_generates_formula_png),
    # --- ケイパビリティ・マニフェスト（describe） ---
    ("describe JSON化可能", check_describe_json_serializable),
    ("describe 網羅性: Effect", check_describe_effect_exhaustive),
    ("describe 網羅性: Transform/Audio", check_describe_transform_audio_exhaustive),
    ("describe 網羅性: 公開API", check_describe_public_api_exhaustive),
    ("describe bakeable整合", check_describe_bakeable_matches_registry),
    ("describe プラグイン掲載", check_describe_plugin_listed),
    ("describe constraints非空", check_describe_constraints_nonempty),
    ("describe notes展開", check_describe_notes_propagated),
    ("describe usageセクション", check_describe_usage_section),
    ("describe enums一致", check_describe_enums),
    ("describe --kindフィルタ", check_describe_filter_kind),
    ("describe --nameフィルタ", check_describe_filter_name),
    ("describe シグネチャ自動導出", check_describe_signature_autoderived),
    ("describe Markdown出力", check_describe_markdown),
    ("describe CLI JSON", check_describe_cli_json),
    ("describe CLI md/filter", check_describe_cli_md_and_filters),
    ("describe CLI -o出力", check_describe_cli_output_file),
    # --- issue #3〜#7 回帰 ---
    ("#3 easing 34本数値回帰", check_easing_numeric_regression),
    ("#4 and_/or_ ffmpeg対応関数", check_and_or_no_unknown_ffmpeg_funcs),
    ("#5 min/max 2引数畳み込み", check_min_max_two_arg_fold),
    ("#6 wipe geq 大文字T", check_wipe_geq_uses_uppercase_T),
    ("#7 color_shift eval=frame", check_color_shift_eq_eval_frame),
]


# --- 監査 項目3: ファクトリの引数検証を「拒否」で統一する -------------------
#
# いずれも「引数を渡したのに無言で効かない / 違う意味になる」失敗モード。
# 誤った呼び出しが確実に例外になることを固定する。

def _expect_raise(fn, exc, must_contain=()):
    """fn() が exc を投げ、メッセージに must_contain を全部含むこと"""
    try:
        fn()
    except exc as e:
        msg = str(e)
        missing = [s for s in must_contain if s not in msg]
        if missing:
            return False, f"メッセージに {missing} が無い: {msg}"
        return True, msg
    except Exception as e:
        return False, f"{exc.__name__} ではなく {type(e).__name__}: {e}"
    return False, "例外が発生しませんでした"


def check_resize_pixel_kwargs_rejected():
    """resize(w=, h=): px 指定の誤用 → TypeError（crop/pad へ誘導）"""
    return _expect_raise(lambda: resize(w=640, h=360), TypeError,
                         ("resize", "crop", "pad", "sx"))


def check_resize_unknown_kwargs_rejected():
    """resize(sxx=): 未知キーワード → TypeError（もしかして付き）"""
    return _expect_raise(lambda: resize(sxx=2), TypeError, ("sxx", "sx"))


def check_resize_normal_call_ok():
    """resize(sx=, sy=): 正しい呼び出しは従来どおり倍率 Transform になる"""
    t = resize(sx=0.5, sy=0.5)
    if t.name != "resize" or t.params != {"sx": 0.5, "sy": 0.5}:
        return False, f"params が想定外: {t.params}"
    return True, str(t.params)


def check_move_unknown_kwargs_rejected():
    """move(easing=): 未知キーワードが黙って捨てられず TypeError になる"""
    return _expect_raise(lambda: move(x=0.5, easing=lambda u: u), TypeError,
                         ("easing", "move"))


def check_move_typo_anchor_rejected():
    """move(anchor='cetner'): 誤記 anchor → ValueError（既定へ黙って戻らない）"""
    return _expect_raise(lambda: move(x=0.9, anchor="cetner"), ValueError,
                         ("anchor", "center"))


def check_move_edge_anchors_accepted():
    """move(anchor='right' 等): 辺の中点 anchor が受理され、左上へ換算される

    left/right/top/bottom は以前「公称だけで未実装」だったため構築時に
    ValueError で拒否していた。実装後は受理され、かつ各辺に応じた
    オフセット（右辺なら幅ぶん・下辺なら高さぶん）が引かれる。
    """
    from scriptvedit.filters.video import _plan_placement
    _mk_project()
    expected = {
        # anchor: (x式に含まれるべき引き算, y式に含まれるべき引き算)
        "left":   ("",     "-h/2"),
        "right":  ("-w",   "-h/2"),
        "top":    ("-w/2", ""),
        "bottom": ("-w/2", "-h"),
    }
    for a, (want_x, want_y) in expected.items():
        o = Object(asset("images/shape_badge.png"))
        o <= move(x=0.9, y=0.5, anchor=a)
        x_expr, y_expr = _plan_placement(o, None, 0, 3).exprs()
        if want_x and want_x not in x_expr:
            return False, f"anchor={a}: x式に {want_x} がない: {x_expr}"
        if not want_x and ("-w/2" in x_expr or "-w)" in x_expr):
            return False, f"anchor={a}: x式に不要な引き算がある: {x_expr}"
        if want_y and want_y not in y_expr:
            return False, f"anchor={a}: y式に {want_y} がない: {y_expr}"
        if not want_y and ("-h/2" in y_expr or "-h)" in y_expr):
            return False, f"anchor={a}: y式に不要な引き算がある: {y_expr}"
    return True, "left/right/top/bottom の4値が実装どおり換算された"


def check_path_effects_validate_anchor():
    """anchor 検証は Effect 構築側の共通関門（move系ファクトリ全部に効く）"""
    cases = [
        lambda: move_along([(0, 0), (1, 1)], anchor="cetner"),
        lambda: path_bezier((0, 0), (0.3, 0.2), (0.6, 0.8), (1, 1), anchor="rigth"),
        lambda: throw(0.1, -0.2, anchor="bottm"),
        lambda: inertia(0.1, 0.1, anchor="topleftt"),
    ]
    for fn in cases:
        ok, msg = _expect_raise(fn, ValueError, ("anchor",))
        if not ok:
            return False, msg
    # 正しい値は従来どおり通る
    if move_along([(0, 0), (1, 1)]).params["anchor"] != "center":
        return False, "既定 anchor が center でない"
    return True, "move系4ファクトリすべてで anchor が検証された"


def check_move_normal_call_ok():
    """move の正しい呼び出しは従来どおり（未指定の引数は params に載らない）"""
    e = move(x=0.5, y=0.5, anchor="center")
    if sorted(e.params) != ["anchor", "x", "y"]:
        return False, f"params が想定外: {sorted(e.params)}"
    if sorted(move(from_x=0, to_x=1).params) != ["x", "y"]:
        return False, "from/to 指定で x/y の自動 lerp にならない"
    return True, "OK"


def check_anchor_choices_produce_distinct_exprs():
    """公称する anchor の値はそれぞれ互いに異なる overlay 座標式を返す

    「6値公称・1値実装」の再発防止。manifest の choices を増やすときは
    実装（_plan_placement）が実際に区別できることをここで担保する。
    """
    from scriptvedit.filters.video import _plan_placement
    from scriptvedit.state import _PLACEMENT_ANCHORS
    _mk_project()
    exprs = {}
    for a in _PLACEMENT_ANCHORS:
        o = Object(asset("images/shape_badge.png"))
        o <= move(x=0.5, y=0.5, anchor=a)
        exprs[a] = _plan_placement(o, None, 0, 3).exprs()
    if len(set(map(str, exprs.values()))) != len(exprs):
        return False, f"互いに同じ式を返す anchor がある: {exprs}"
    if sorted(exprs) != sorted(describe()["enums"]["anchor"]):
        return False, "manifest の enums.anchor と実装の語彙がずれている"
    return True, str(exprs)


def check_trim_without_args_rejected():
    """trim(): 何も切り出さない trim → ValueError（Effect スロットだけ消費する）"""
    ok, msg = _expect_raise(lambda: trim(), ValueError, ("trim", "duration"))
    if not ok:
        return False, msg
    return _expect_raise(lambda: sv.atrim(), ValueError, ("atrim",))


def check_trim_start_is_reachable():
    """trim(start=, duration=): イン点が公開ファクトリから届く"""
    e = trim(start=2, duration=3)
    if e.params.get("start") != 2 or e.params.get("duration") != 3:
        return False, f"params が想定外: {e.params}"
    if trim(2).params != {"duration": 2}:
        return False, f"trim(2) の位置引数が duration でない: {trim(2).params}"
    a = sv.atrim(start=1, duration=2)
    if a.params.get("start") != 1:
        return False, f"atrim の start が届かない: {a.params}"
    return True, str(e.params)


def check_slice_reapply_rejected():
    """src[0:2] と src[3:5] を同じ Object へ → ValueError（trim 2段重ねを防ぐ）"""
    _mk_project()
    src = asset("video/clip_with_audio.mp4")

    def _twice():
        o = Object(src)
        o[0:2]
        o[3:5]
    ok, msg = _expect_raise(_twice, ValueError, ("obj[a:b]", "Object(src)"))
    if not ok:
        return False, msg

    def _mul_twice():
        o = Object(src)[0:1]
        o * 2
        o * 3
    ok, msg = _expect_raise(_mul_twice, ValueError, ("obj * n",))
    if not ok:
        return False, msg

    def _neg_twice():
        o = Object(src)[0:1]
        -(-o)
    return _expect_raise(_neg_twice, ValueError, ("-obj",))


def check_slice_compose_still_ok():
    """異種の糖衣の合成（[0:2] * 3 / -[0:2]）は従来どおり通る"""
    _mk_project()
    src = asset("video/clip_with_audio.mp4")
    names = [e.name for e in (Object(src)[0:2] * 3).effects]
    if names != ["trim", "repeat"]:
        return False, f"[0:2]*3 の effects が想定外: {names}"
    names = [e.name for e in (-Object(src)[0:2]).effects]
    if names != ["trim", "reverse"]:
        return False, f"-[0:2] の effects が想定外: {names}"
    return True, "OK"


def check_subtitle_second_positional_is_duration():
    """subtitle('セリフ', 3): 第2位置引数は duration（who=3 にならない）"""
    _mk_project()
    o = subtitle("セリフ", 3, size=(320, 180))
    if o.duration != 3:
        return False, f"duration が {o.duration}"
    if o._web_data["who"] is not None:
        return False, f"who に位置引数が流れ込んでいる: {o._web_data['who']!r}"
    o2 = subtitle_box("x", 3, size=(320, 180))
    o3 = bubble("x", 3, size=(320, 180))
    if (o2.duration, o3.duration) != (3, 3):
        return False, f"3兄弟の第2位置引数が揃っていない: {o2.duration}/{o3.duration}"
    # who はキーワードでは従来どおり届く
    if subtitle("x", who="Alice", size=(320, 180))._web_data["who"] != "Alice":
        return False, "who= キーワードが届かない"
    return True, "OK"


# --- 監査 項目16: API 語彙の整理 -------------------------------------------

def check_bubble_tail_validated():
    """bubble(tail=): 0..1 の (x,y) タプル以外を拒否し、旧 anchor= を誘導する"""
    _mk_project()
    ok, msg = _expect_raise(
        lambda: bubble("x", tail="center", size=(320, 180)), TypeError, ("tail",))
    if not ok:
        return False, msg
    ok, msg = _expect_raise(
        lambda: bubble("x", tail=(2, 0), size=(320, 180)), ValueError, ("tail",))
    if not ok:
        return False, msg
    ok, msg = _expect_raise(
        lambda: bubble("x", anchor=(0.6, 0.7), size=(320, 180)), TypeError,
        ("anchor", "tail"))
    if not ok:
        return False, msg
    o = bubble("x", tail=(0.6, 0.75), size=(320, 180))
    if o._web_data["anchor"] != {"x": 0.6, "y": 0.75}:
        return False, f"テンプレートへ渡る JSON が想定外: {o._web_data['anchor']}"
    return True, "OK"


def check_avolume_replaces_again_and_afade():
    """again/afade は廃止され avolume に一本化されている（フィルタは不変）"""
    from scriptvedit.filters.audio import _build_audio_effect_filters
    for gone in ("again", "afade"):
        if hasattr(sv, gone) or gone in sv.__all__:
            return False, f"{gone} が残っている"
    o = Object(asset("audio/bgm_loop.mp3"))
    o.duration = 5
    o <= avolume(0.8) & avolume(lambda u: u)
    filters = _build_audio_effect_filters(o, 5)
    # t は初期化時の NaN 評価を避けるため if(isnan(t),0,t) に包む
    # （filters/audio.py の _VOLUME_T_EXPR。tests/test_volume_nan.py）。
    # 時間で変わる音量の前には、フレームを 256 サンプルに刻む asetnsamples が入る
    expected = ["volume=volume='0.8':eval=frame",
                "asetnsamples=n=256:p=0",
                "volume=volume='clip(if(isnan(t)\\,0\\,t)/5\\,0\\,1)':eval=frame"]
    if filters != expected:
        return False, f"volume フィルタが変わった: {filters}"
    return True, str(filters)


ALL_TESTS += [
    # --- 監査 項目3: ファクトリの引数検証 ---
    ("resize px誤用拒否", check_resize_pixel_kwargs_rejected),
    ("resize 未知kwargs拒否", check_resize_unknown_kwargs_rejected),
    ("resize 正常呼び出し", check_resize_normal_call_ok),
    ("move 未知kwargs拒否", check_move_unknown_kwargs_rejected),
    ("move anchor誤記拒否", check_move_typo_anchor_rejected),
    ("move 辺anchor実装", check_move_edge_anchors_accepted),
    ("anchor検証は共通関門", check_path_effects_validate_anchor),
    ("move 正常呼び出し", check_move_normal_call_ok),
    ("anchor 各値は別の式", check_anchor_choices_produce_distinct_exprs),
    ("trim 引数なし拒否", check_trim_without_args_rejected),
    ("trim start露出", check_trim_start_is_reachable),
    ("スライス二重適用拒否", check_slice_reapply_rejected),
    ("スライス合成は従来どおり", check_slice_compose_still_ok),
    ("subtitle 第2位置引数=duration", check_subtitle_second_positional_is_duration),
    # --- 監査 項目16: API 語彙の整理 ---
    ("bubble tail検証", check_bubble_tail_validated),
    ("avolume 一本化", check_avolume_replaces_again_and_afade),
]


# =============================================================================
# Wave2: 各レーンが「test_errors.py は担当外」として積み残した回帰ケース
# =============================================================================

# --- manifest / describe: レイヤー間タイムラインの独立性 ---

def check_describe_has_layer_timeline_constraint():
    """describe の constraints に layer_timeline_independent が warning で載る

    「レイヤーをまたぐと順次カーソルが 0 へ戻る」はエラーにならず黙って重なる
    ため、AI/利用者が describe を読んだ時点で気付けることが唯一の防御になる。
    """
    m = describe()
    hit = [c for c in m["constraints"] if c["id"] == "layer_timeline_independent"]
    if not hit:
        return False, f"constraint が無い: {[c['id'] for c in m['constraints']]}"
    if hit[0]["severity"] != "warning":
        return False, f"severity が warning でない: {hit[0]['severity']}"
    if set(hit[0]["applies_to"]) != {"Project.layer", "Object.time"}:
        return False, f"applies_to が想定外: {hit[0]['applies_to']}"
    return True, f"severity={hit[0]['severity']} applies_to={hit[0]['applies_to']}"


def check_describe_entries_cite_layer_timeline_constraint():
    """describe(name='layer'/'time') の notes に [layer_timeline_independent] が入る

    constraints は全文が1か所にあるだけでは読まれない。該当エントリを
    単体で引いたときにも制約への参照が出ることまでが要件。
    """
    for name, section, entry in (("layer", "project_methods", "Project.layer"),
                                 ("time", "object_methods", "Object.time")):
        m = describe(name=name)
        found = [e for e in m.get(section, []) if e["name"] == entry]
        if not found:
            return False, f"describe(name={name!r}) に {entry} が無い"
        notes = " ".join(found[0].get("notes") or [])
        if "[layer_timeline_independent]" not in notes:
            return False, f"{entry} の notes に制約参照が無い: {notes[:120]}"
    return True, "Project.layer / Object.time の両方が制約を引用"


def _two_layer_start_times(second_layer_prologue=""):
    """2レイヤー構成を dry_run し {素材ファイル名: start_time} を返す

    a.py は shape_badge を 5 秒、b.py は shape_figure を 3 秒配置する。
    second_layer_prologue は b.py の先頭へ差し込む行（pause.time(5) 等）。
    """
    a_path = _tmp_file("_tmp_tl_a.py")
    b_path = _tmp_file("_tmp_tl_b.py")
    try:
        with open(a_path, "w", encoding="utf-8") as f:
            f.write('from scriptvedit import *\n'
                    'a = Object(asset("images/shape_badge.png"))\n'
                    'a.time(5)\n')
        with open(b_path, "w", encoding="utf-8") as f:
            f.write('from scriptvedit import *\n'
                    + second_layer_prologue +
                    'b = Object(asset("images/shape_figure.png"))\n'
                    'b.time(3)\n')
        p = _mk_project()
        p.layer(a_path, priority=0)
        p.layer(b_path, priority=1)
        p.render("_tmp.mp4", dry_run=True)
        # p.objects には Pause 等のタイムライン項目も並ぶので素材だけを拾う
        return {os.path.basename(str(o.source)): o.start_time
                for o in p.objects if hasattr(o, "source")}
    finally:
        for path in (a_path, b_path):
            if os.path.exists(path):
                os.unlink(path)


def check_layer_timeline_cursor_resets_per_layer():
    """別レイヤーの obj.time(5) は次レイヤーの開始位置を動かさない（制約の実装側）

    describe が警告している挙動そのもの。ここが 5 になったら
    「レイヤー内は順次・レイヤー間は並行」という記述が嘘になる。
    """
    starts = _two_layer_start_times()
    if starts.get("shape_badge.png") != 0:
        return False, f"1レイヤー目が 0 で始まっていない: {starts}"
    if starts.get("shape_figure.png") != 0:
        return False, f"2レイヤー目が 0 から始まっていない（制約の記述と不一致）: {starts}"
    return True, f"start_time={starts}"


def check_layer_pause_time_shifts_second_layer():
    """b.py 先頭の pause.time(5) は 2レイヤー目を 5 秒へずらす（制約が案内する回避策）"""
    starts = _two_layer_start_times("pause.time(5)\n")
    if starts.get("shape_figure.png") != 5.0:
        return False, f"pause.time(5) が効いていない: {starts}"
    return True, f"start_time={starts}"


# --- assets: must_exist=False は共有ライブラリを探索しない ---

def check_asset_must_exist_false_skips_library():
    """asset(must_exist=False) は共有ライブラリを探索せず _imported へコピーもしない

    「素材があれば使う」判定に must_exist=False を使うと、共有ライブラリに
    しか無い素材が永久に取り込まれず条件が常に False になる（assets.py の
    docstring が警告している誤用）。既定呼び出しとの差をここで固定する。
    """
    from scriptvedit.assets import IMPORTED_DIR, assets_dir
    rel = "images/_tmp_lane_shared.png"
    lib = tempfile.mkdtemp(prefix="sv_assetlib_")
    os.makedirs(os.path.join(lib, "images"))
    with open(os.path.join(lib, "images", "_tmp_lane_shared.png"), "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n_tmp_lane_shared")
    imported = os.path.join(assets_dir(), IMPORTED_DIR, "images",
                            "_tmp_lane_shared.png")
    old_env = os.environ.get("SCRIPTVEDIT_ASSETS")
    os.environ["SCRIPTVEDIT_ASSETS"] = lib
    try:
        lazy = asset(rel, must_exist=False)
        if os.path.exists(lazy):
            return False, f"must_exist=False が実在パスを返した: {lazy}"
        if os.path.exists(imported):
            return False, "must_exist=False で _imported へコピーされた"
        eager = asset(rel)
        if eager != imported or not os.path.exists(eager):
            return False, f"既定呼び出しで _imported へコピーされない: {eager}"
        return True, f"lazy={os.path.basename(lazy)} / eager=_imported へコピー"
    finally:
        if os.path.exists(imported):
            os.unlink(imported)
        shutil.rmtree(lib, ignore_errors=True)
        if old_env is None:
            os.environ.pop("SCRIPTVEDIT_ASSETS", None)
        else:
            os.environ["SCRIPTVEDIT_ASSETS"] = old_env


# --- checkpoint と音声 ---

def check_checkpoint_adelete_keeps_output_silent():
    """adelete() 付き動画をベイクしても音声専用入力が増えず -an のまま出る

    チェックポイントは映像専用(-an)なので、音声は元素材から別入力で取り直す
    経路がある。adelete() のときにその入力まで足すと、消したはずの音声が
    ミキサへ戻る（かつ入力が1本増えてコマンドが変わる）。
    """
    layer_code = (
        'from scriptvedit import *\n'
        'v = Object(asset("video/clip_with_audio.mp4"))\n'
        'v <= glow()\n'
        'v <= adelete()\n'
        'v.time(2)\n')
    temp_path = _tmp_file("_tmp_cp_adelete.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(layer_code)
        p = _mk_project()
        p.layer(temp_path, priority=0)
        result = p.render("_tmp.mp4", dry_run=True)
        main = " ".join(result["main"])
        if "-an" not in result["main"]:
            return False, f"-an が無い: {main[:300]}"
        if "clip_with_audio.mp4" in main:
            return False, f"元素材が音声入力として追加された: {main[:300]}"
        if not result["cache"]:
            return False, "チェックポイントが計画されていない（前提が崩れた）"
        return True, "音声入力なし・-an 維持"
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def check_checkpoint_final_state_audio_is_cache_independent():
    """元素材を probe できないとき has_audio は False へ倒れ、キャッシュ有無で変わらない

    音声判定を差し替え後（チェックポイント）のパスで行うと、未生成(cold)＝
    音声なし / 生成済み(warm)＝音声ありとキャッシュの有無で結論が変わる。
    差し替え先に「音声を持つ実在ファイル」を与えても False のままになることで、
    probe 対象が元素材に固定されていることを示す。
    """
    import warnings as _warnings
    p = _mk_project()
    unreadable = "__tmp_no_such_source__.mp4"
    results = []
    for replaced in (_require_asset("video/clip_with_audio.mp4"),
                     "__tmp_no_such_checkpoint__.mkv"):
        obj = Object(unreadable)
        if obj._has_audio is not None:
            return False, f"前提が崩れた（動画の _has_audio が未判定でない）: {obj._has_audio}"
        final = {"source": replaced, "audio_source": unreadable,
                 "media_type": "video", "transforms": [], "effects": [],
                 "dur": 2.0, "live_effects": []}
        with _warnings.catch_warnings():
            _warnings.simplefilter("ignore")
            p._apply_checkpoint_final_state(obj, final)
        results.append((obj._has_audio, obj.has_audio, obj._audio_source))
    if any(r[0] is not False or r[1] is not False for r in results):
        return False, f"has_audio が False へ倒れていない: {results}"
    if len(set(results)) != 1:
        return False, f"キャッシュの有無で結論が変わった: {results}"
    if results[0][2] != unreadable:
        return False, f"_audio_source が元素材を指していない: {results[0][2]}"
    return True, f"has_audio=False（差し替え先に依らず一定）: {results[0]}"


# --- レイヤーキャッシュのメタ破損 ---

def _fake_layer_cache(meta, cache="use"):
    """レイヤーキャッシュの成果物と anchors.json を偽装した Project を作る

    cache はレイヤーの cache= の値（既定 'use'）。
    戻り値: (project, 成果物パス, 後始末関数)
    総尺を configure(duration=...) で固定するのは、キャッシュ鍵に尺が入るため
    render 前後でパスがずれないようにするため。
    """
    layer_path = _tmp_file("_tmp_layer_cache.py")
    with open(layer_path, "w", encoding="utf-8") as f:
        f.write('from scriptvedit import *\n'
                'o = Object(asset("images/shape_badge.png"))\n'
                'o.time(2)\n')
    p = Project()
    p.configure(width=320, height=240, fps=10, background_color="black",
                duration=2)
    p.layer(layer_path, priority=0, cache=cache)
    art_path, json_path = p._layer_cache_paths_for(p._layer_specs[0])
    os.makedirs(os.path.dirname(art_path), exist_ok=True)
    with open(art_path, "wb") as f:
        f.write(b"dummy-layer-cache")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(meta, f)

    def cleanup():
        for path in (layer_path, art_path, json_path):
            if os.path.exists(path):
                os.unlink(path)
        # レイヤー名がプロセス単位でユニークなので、置き場ごと消さないと
        # __cache__ に空ディレクトリが実行のたび積み上がる
        shutil.rmtree(os.path.dirname(art_path), ignore_errors=True)

    return p, art_path, cleanup


def check_layer_cache_meta_without_anchors_key():
    """anchors キーを欠いた anchors.json でも cache='use' が落ちない（警告して続行）

    手で壊した／旧版が書いたメタでも KeyError にせず、鮮度判定は
    fail-closed（陳腐扱いの警告）のまま通す。duration は読めた分だけ反映する。
    """
    import warnings as _warnings
    p, art_path, cleanup = _fake_layer_cache({"duration": 2.0, "sources": {}})
    try:
        with _warnings.catch_warnings(record=True) as caught:
            _warnings.simplefilter("always")
            p.render("_tmp.mp4", dry_run=True)
        msgs = [str(w.message) for w in caught]
        if not any("レイヤーキャッシュの素材が更新されています" in m for m in msgs):
            return False, f"陳腐警告が出ていない: {msgs}"
        if p._anchors:
            return False, f"anchors キーが無いのにアンカーが増えた: {p._anchors}"
        cached = [o for o in p.objects if str(o.source) == art_path]
        if len(cached) != 1:
            return False, f"キャッシュ Object が1件でない: {[o.source for o in p.objects]}"
        if cached[0].duration != 2.0:
            return False, f"duration がメタから読めていない: {cached[0].duration}"
        return True, f"警告1件・anchors 空・duration={cached[0].duration}"
    finally:
        cleanup()


def check_cached_layer_object_attrs_match_init():
    """_load_cached_layer が作る Object の属性集合が Object.__init__ と一致する

    __init__ を通さず Object._bare() で組み立てるので、_bare の後に置く属性や、
    _init_fields に入れず __init__ に直接足した属性を取りこぼしても構築の時点では
    気付けず、Project 側が getattr のフォールバックをやめて直接参照した瞬間に
    AttributeError になる。
    """
    import warnings as _warnings
    p, art_path, cleanup = _fake_layer_cache({"duration": 2.0, "sources": {}})
    try:
        with _warnings.catch_warnings():
            _warnings.simplefilter("ignore")
            p.render("_tmp.mp4", dry_run=True)
        cached = [o for o in p.objects if str(o.source) == art_path]
        if len(cached) != 1:
            return False, f"キャッシュ Object が1件でない: {len(cached)}"
        _mk_project()
        reference = Object(_require_asset("images/shape_badge.png"))
        missing = set(vars(reference)) - set(vars(cached[0]))
        if missing:
            return False, f"__init__ が設定する属性が欠けている: {sorted(missing)}"
        return True, f"{len(vars(reference))} 属性すべてを保持"
    finally:
        cleanup()


# --- viz（inspect の予想キャッシュ） ---

def check_inspect_text_object_has_no_checkpoint_prediction():
    """text Object は実体ファイルを持たないので [予想キャッシュ] に出ない

    かつて viz が「source に __cache__ を含めばキャッシュ由来」という緩い規則で
    判定しており、drawtext の textfile（__cache__/artifacts/text/*.txt）を
    checkpoint として誤って予告していた。
    """
    layer_path = _tmp_file("_tmp_inspect_text.py")
    try:
        with open(layer_path, "w", encoding="utf-8") as f:
            f.write('from scriptvedit import *\n'
                    't = text("あ", size=48) <= fade(0.5)\n'
                    't.time(2)\n')
        p = _mk_project()
        p.layer(layer_path, priority=0)
        p.render("_tmp.mp4", dry_run=True)
        report = p.inspect()
        if "checkpoint" in report:
            return False, f"checkpoint 行が出た:\n{report}"
        if "[予想キャッシュ]" in report:
            return False, f"[予想キャッシュ] 節が出た:\n{report}"
        return True, "予想キャッシュ節なし"
    finally:
        if os.path.exists(layer_path):
            os.unlink(layer_path)


def check_inspect_layer_cache_path_honors_quality():
    """inspect() が予告するレイヤーキャッシュパスは本体の算出値と一致する（.mkv）

    viz が _layer_cache_paths(filename, project) を直に呼ぶと cache_quality が
    落ち、拡張子も鍵も違う「決して実在しないパス」を予告してしまう。
    """
    layer_path = _tmp_file("_tmp_inspect_q.py")
    try:
        with open(layer_path, "w", encoding="utf-8") as f:
            f.write('from scriptvedit import *\n'
                    'o = Object(asset("images/shape_badge.png"))\n'
                    'o.time(2)\n')
        p = _mk_project()
        p.layer(layer_path, priority=0, cache="auto", cache_quality="lossless")
        p.render("_tmp.mp4", dry_run=True)
        expected = p._layer_cache_paths_for(p._layer_specs[0])[0]
        if not expected.endswith(".mkv"):
            return False, f"lossless なのに .mkv でない: {expected}"
        report = p.inspect()
        if "[予想キャッシュ]" not in report:
            return False, f"予想キャッシュ節が無い:\n{report}"
        if expected not in report:
            return False, f"予告パスが一致しない（期待 {expected}）:\n{report}"
        return True, f"予告={expected}"
    finally:
        if os.path.exists(layer_path):
            os.unlink(layer_path)


# --- キャッシュ鍵: 読めないパスのフォールバックも正規化する ---

def _unreadable_path_cache_keys(root):
    """root を cwd にして「読めないパス」由来のキャッシュ鍵を2種類計算する

    素材本体は実在の絶対パス（内容指紋）なので、鍵の差は読めないパスの
    正規化だけに由来する。
    """
    import types
    old_cwd = os.getcwd()
    try:
        os.chdir(root)
        morph_op = Effect("morph_to")
        morph_op._morph_target = types.SimpleNamespace(
            source=os.path.join(root, "sub", "no_such_target.png"))
        morph_key = os.path.basename(_morph_cache_path(
            _require_asset("images/shape_badge.png"), morph_op, 2.0, 30))
        proj = Project()
        proj.configure(width=320, height=240, fps=10,
                       background_color="black", duration=2)
        layer_key = os.path.basename(_layer_cache_paths(
            os.path.join(root, "sub", "no_such_layer.py"), proj)[0])
        return morph_key, layer_key
    finally:
        os.chdir(old_cwd)


def check_cache_keys_normalize_unreadable_paths():
    """読めない素材のパス署名は cwd 相対・`/` 区切りへ正規化される（移植性）

    _morph_cache_path のターゲット画像と _layer_cache_paths のレイヤーファイルは
    どちらも「指紋が取れなければパス署名」へ落ちる。ここが生パスのままだと
    リポジトリの置き場所でキャッシュ鍵が変わり、別マシンで全再生成になる。
    """
    root_a = tempfile.mkdtemp(prefix="sv_norm_a_")
    root_b = tempfile.mkdtemp(prefix="sv_norm_b_")
    try:
        keys_a = _unreadable_path_cache_keys(root_a)
        keys_b = _unreadable_path_cache_keys(root_b)
        if keys_a != keys_b:
            return False, f"置き場所で鍵が変わった: {keys_a} vs {keys_b}"
        return True, f"morph={keys_a[0]} layer={keys_a[1]}（置き場所非依存）"
    finally:
        shutil.rmtree(root_a, ignore_errors=True)
        shutil.rmtree(root_b, ignore_errors=True)


def check_web_cache_key_normalizes_unreadable_dep():
    """_web_cache_path の deps も指紋不能時は正規化パスで鍵化する（移植性）"""
    root_a = tempfile.mkdtemp(prefix="sv_web_a_")
    root_b = tempfile.mkdtemp(prefix="sv_web_b_")
    old = current_project()
    try:
        keys = []
        for root in (root_a, root_b):
            old_cwd = os.getcwd()
            try:
                os.chdir(root)
                p = Project()
                p.configure(width=640, height=360, fps=30,
                            background_color="black")
                obj = subtitle_box(
                    "test", deps=[os.path.join(root, "sub", "no_such.css")])
                keys.append(os.path.basename(_web_cache_path(obj, p)))
            finally:
                os.chdir(old_cwd)
        if keys[0] != keys[1]:
            return False, f"置き場所で鍵が変わった: {keys}"
        return True, f"key={keys[0]}（置き場所非依存）"
    finally:
        activate(old)
        shutil.rmtree(root_a, ignore_errors=True)
        shutil.rmtree(root_b, ignore_errors=True)


def check_compute_save_points_multiple_force():
    """_compute_save_points: force 複数 + 最右 auto の判定

    RAA（最右 auto）は「最後の force より後ろにある」ときだけ保存点になる。
    force が複数あるとき last_force を取り違えると最右 auto を拾い損ねる／
    余計に拾うため、4パターンで固定する。
    """
    cases = [
        # force 2つ + 最後の force より後ろの auto → 3点
        ([glow(), +vignette(), pixelize(4), +opacity(0.5), glitch()], {1, 3, 4}),
        # 末尾が force → RAA 無し
        ([glow(), +vignette(), pixelize(4), +opacity(0.5)], {1, 3}),
        # 全部 force → 全位置
        ([+glow(), +vignette()], {0, 1}),
        # force 無し → 最右 auto だけ
        ([glow(), pixelize(4)], {1}),
    ]
    for effects, expected in cases:
        ops = [("effect", e) for e in effects]
        got = _compute_save_points(ops)
        if got != expected:
            names = [(e.name, getattr(e, "policy", "auto")) for e in effects]
            return False, f"{names}: 期待 {sorted(expected)} / 実際 {sorted(got)}"
    return True, f"{len(cases)}パターン一致"


# --- audio_viz: 出力に効かない色はキャッシュ鍵へ混ぜない ---

def check_audio_viz_color_key_only_for_waves():
    """audio_viz: color は waves だけが鍵に効く（spectrum/cqt は同一パス）

    showspectrum / showcqt は ffmpeg カラーを受け取るパラメータを持たないため
    color を変えても出力は同じ。鍵に混ぜると同一出力なのにキャッシュだけ
    分裂する（cache.py の方針違反）。
    """
    src = _require_asset("audio/bgm_loop.mp3")
    p = _mk_project()
    p._mode = "plan"   # 生成をスキップ（鍵だけ見る＝ffmpeg を起動しない）

    def source_of(kind, color):
        return str(audio_viz(src, kind=kind, color=color, duration=3.0).source)

    for kind in ("spectrum", "cqt"):
        if source_of(kind, "white") != source_of(kind, "red"):
            return False, f"kind={kind} で color がキャッシュを分裂させた"
    if source_of("waves", "white") == source_of("waves", "red"):
        return False, "kind='waves' で color 違いが同じパスになった"
    return True, "spectrum/cqt は色非依存・waves は色依存"


# --- text 系 Object は通常の Object と同じ形をしている ---

def check_text_factories_produce_standard_objects():
    """text 系ファクトリの Object は通常の Object と同じ属性集合（差分は _text_spec のみ）

    これらは __init__ を通さず Object._bare() で組み立てるので、_bare の後に置く
    属性や、_init_fields に入れず __init__ に直接足した属性を取りこぼしても、
    構築の時点では気付けない。
    """
    _mk_project()
    reference = set(vars(Object(_require_asset("images/shape_badge.png"))))
    srt_path = _tmp_file("_tmp_text_attrs.srt")
    with open(srt_path, "w", encoding="utf-8") as f:
        f.write("1\n00:00:00,000 --> 00:00:02,000\nあ\n\n")
    try:
        factories = {
            "text": lambda: text("あ", size=48),
            "typewriter": lambda: typewriter("あい", size=48),
            "counter": lambda: counter(0, 10, size=48),
            "progress_bar": progress_bar,
            "subtitles": lambda: subtitles(srt_path),
            "karaoke": lambda: karaoke([(0.0, 2.0, "あい")]),
        }
        for name, factory in factories.items():
            obj = factory()
            if not isinstance(obj, Object):
                return False, f"{name}: Object ではない: {type(obj).__name__}"
            attrs = set(vars(obj))
            missing = reference - attrs
            extra = attrs - reference
            if missing:
                return False, f"{name}: 属性が欠けている: {sorted(missing)}"
            if extra != {"_text_spec"}:
                return False, f"{name}: 想定外の差分: {sorted(extra)}"
        return True, f"{len(factories)}ファクトリが {len(reference)} 属性 + _text_spec"
    finally:
        if os.path.exists(srt_path):
            os.unlink(srt_path)


def check_text_object_timeline_operators():
    """text Object も `a >> b` / `t @ 3.5` で通常の Object と同じく解決される"""
    layer_path = _tmp_file("_tmp_text_timeline.py")
    try:
        with open(layer_path, "w", encoding="utf-8") as f:
            f.write('from scriptvedit import *\n'
                    'a = text("あ", size=48)\n'
                    'a.time(2)\n'
                    'b = text("い", size=48)\n'
                    'b.time(1)\n'
                    'a >> b\n'
                    'c = text("う", size=48)\n'
                    'c.time(1)\n'
                    'c @ 3.5\n')
        p = _mk_project()
        p.layer(layer_path, priority=0)
        p.render("_tmp.mp4", dry_run=True)
        starts = {o._text_spec["content"]: o.start_time for o in p.objects}
        if starts != {"あ": 0, "い": 2, "う": 3.5}:
            return False, f"タイムライン解決が想定外: {starts}"
        return True, f"start_time={starts}"
    finally:
        if os.path.exists(layer_path):
            os.unlink(layer_path)


def check_karaoke_ass_regenerated_after_truncation():
    """切り詰められた .ass の残骸があっても karaoke が正しい内容へ再生成する

    ファイル名が内容ハッシュなので「存在すればスキップ」ガードを置くと、
    中断で 0 バイトになった ASS が以後どのレンダでも使われ続ける。
    """
    lines = [(0.0, 2.0, "あいう")]
    obj = karaoke(lines)
    ass_path = obj._text_spec["srt"]
    with open(ass_path, encoding="utf-8") as f:
        original = f.read()
    with open(ass_path, "w", encoding="utf-8") as f:
        f.write("")            # 切り詰められた残骸を再現
    again = karaoke(lines)
    if again._text_spec["srt"] != ass_path:
        return False, f"同じ内容で別パスになった: {again._text_spec['srt']}"
    with open(ass_path, encoding="utf-8") as f:
        restored = f.read()
    if restored != original:
        return False, f"再生成されなかった（{len(restored)} バイト）"
    return True, f"{len(restored)} バイトへ再生成"


# --- 公開 API の名前空間 ---

def check_star_import_exposes_only_public_names():
    """`from scriptvedit import *` に Pause/Scene/Group が入り、内部ヘルパーは入らない

    Pause / Scene / Group は DSL の戻り値型なので isinstance 判定に要る。
    逆に resolve_layer_path / Percent は private 再エクスポートを廃止した
    内部ヘルパーで、復活させると公開 API と誤解される。
    """
    namespace = {}
    exec("from scriptvedit import *", namespace)
    missing = [n for n in ("Pause", "Scene", "Group") if n not in namespace]
    if missing:
        return False, f"公開されていない: {missing}"
    revived = [n for n in ("resolve_layer_path", "Percent")
               if n in namespace or hasattr(sv, n)]
    if revived:
        return False, f"内部ヘルパーが復活している: {revived}"
    return True, "Pause/Scene/Group 公開・内部ヘルパー非公開"


def check_filter_externalization_threshold_boundary():
    """-/filter_complex への切り替えは長さが閾値ちょうどで発火する（境界）

    Windows のコマンドライン長制限は「超えたら失敗」なので、境界が 1 文字
    ずれると長大フィルタのレンダだけが環境依存で落ちる。
    """
    for length, should_externalize in ((_FILTER_SCRIPT_THRESHOLD, True),
                                       (_FILTER_SCRIPT_THRESHOLD - 1, False)):
        cmd = ["ffmpeg", "-filter_complex", "x" * length, "out.mp4"]
        new_cmd, tmp_files = _externalize_long_filters(cmd)
        try:
            externalized = new_cmd[1] == "-/filter_complex"
            if externalized != should_externalize:
                return False, (f"len={length}: 外部化={externalized} "
                               f"（期待 {should_externalize}）")
            if externalized:
                if len(tmp_files) != 1 or not os.path.exists(tmp_files[0]):
                    return False, f"一時ファイルが作られていない: {tmp_files}"
                with open(tmp_files[0], encoding="utf-8") as f:
                    if f.read() != "x" * length:
                        return False, "一時ファイルの内容が一致しない"
            elif tmp_files:
                return False, f"閾値未満なのに一時ファイルが出来た: {tmp_files}"
        finally:
            for path in tmp_files:
                if os.path.exists(path):
                    os.unlink(path)
    return True, f"閾値 {_FILTER_SCRIPT_THRESHOLD} ちょうどで発火"


# --- 音声ファクトリ / audit / tts の入口検証 ---

def check_atempo_invalid_rate_rejected():
    """atempo: 非数値・範囲外・非有限・Expr/lambda を入口で ValueError にする

    rate はフィルタ文字列へ直に埋まるため、通すと atempo=abc / atempo=0 という
    壊れたフィルタになり、原因の分からない ffmpeg エラーとして利用者に届く。
    有効範囲 0.01〜100 は兄弟の speed() と揃えてある。
    """
    for bad, marker in (("x", "数値"), (0, "範囲"), (-1, "範囲"),
                        (0.001, "範囲"), (101, "範囲"),
                        (float("inf"), "NaN/Infinity"),
                        (float("nan"), "NaN/Infinity"),
                        (True, "数値")):
        ok, msg = _expect_raise(lambda b=bad: atempo(b), ValueError,
                                ("atempo", "rate", marker))
        if not ok:
            return False, f"atempo({bad!r}): {msg}"
    ok, msg = _expect_raise(lambda: atempo(lambda u: u), ValueError,
                            ("atempo", "Expr/lambda"))
    if not ok:
        return False, f"atempo(lambda): {msg}"
    # 有効値は素通しし、int を float へ正規化しない
    # （"atempo=2" という既存のフィルタ文字列とキャッシュ鍵を変えないため）
    rate = atempo(2).params["rate"]
    if rate != 2 or isinstance(rate, float):
        return False, f"有効値が正規化された: {rate!r}"
    return True, "不正値8種+lambdaを拒否・atempo(2) は int のまま"


def check_audit_total_duration_propagates_attribute_error():
    """_project_total_duration: 総尺を出せない相手には AttributeError を伝播させる

    以前はここで全例外を握り潰して 0.0 を返しており、0 は総尺系の検査の
    早期 return 条件なので「例外も警告も出ないまま検査だけが黙って無効化
    される」状態だった。静かに間違うより爆発させる。
    """
    import types
    from scriptvedit.audit import _project_total_duration
    stub = types.SimpleNamespace(duration=None, _configured_duration=None)
    try:
        result = _project_total_duration(stub)
    except AttributeError as e:
        if "_calc_total_duration" not in str(e):
            return False, f"別の AttributeError: {e}"
        return True, str(e)
    return False, f"例外にならず {result!r} を返した"


def check_tts_zero_byte_cache_is_not_a_hit():
    """tts: 0 バイトのキャッシュ残骸を命中扱いにせず合成経路へ進む

    TTS は再生成にエンジン/ネットワークが要るためキャッシュ命中そのものは
    残すが、0 バイトの残骸まで使うと黙って無音のナレーションになる。
    合成はモックする（SAPI/VOICEVOX/ネットワークに依存させない）。
    """
    from scriptvedit import tts as tts_mod
    cache_dir = tempfile.mkdtemp(prefix="sv_tts_")
    calls = []

    def fake_synth(content, voice, speed, pitch, cache_path):
        calls.append(cache_path)
        with open(cache_path, "wb") as f:
            f.write(b"RIFF----WAVEfmt ")

    orig_synth, orig_voice = tts_mod._synth_sapi, tts_mod._sapi_voice
    tts_mod._synth_sapi = fake_synth
    tts_mod._sapi_voice = lambda speaker: "テスト音声"
    try:
        path = tts_mod._cache_path("sapi", "テスト", "テスト音声", 1.0, 0.0,
                                   cache_dir)
        with open(path, "wb") as f:
            f.write(b"")       # 0 バイトの残骸
        got = tts_mod.tts("テスト", backend="sapi", cache_dir=cache_dir)
        if got != path:
            return False, f"キャッシュパスが違う: {got} != {path}"
        if len(calls) != 1:
            return False, f"0 バイト残骸を命中扱いにした（合成 {len(calls)} 回）"
        if os.path.getsize(path) == 0:
            return False, "合成後も 0 バイトのまま"
        # 非空になった以後は命中して再合成しない
        tts_mod.tts("テスト", backend="sapi", cache_dir=cache_dir)
        if len(calls) != 1:
            return False, f"非空キャッシュを命中扱いにしなかった（合成 {len(calls)} 回）"
        return True, "0バイト=再合成 / 非空=命中"
    finally:
        tts_mod._synth_sapi, tts_mod._sapi_voice = orig_synth, orig_voice
        shutil.rmtree(cache_dir, ignore_errors=True)


def check_flip_both_false():
    """flip: horizontal/vertical が両方 False → ValueError（何も反転しない指定）"""
    try:
        flip(horizontal=False, vertical=False)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "両方 False" in msg else (False, msg)


def check_flip_non_bool():
    """flip: bool 以外（1 / "yes"）→ TypeError（truthy で黙って通さない）"""
    for kwargs in ({"horizontal": 1}, {"vertical": "yes"}):
        try:
            flip(**kwargs)
            return False, f"{kwargs}: 例外が発生しませんでした"
        except TypeError as e:
            if "True / False" not in str(e):
                return False, str(e)
    return True, "bool 以外は TypeError"


def check_unknown_transform_rejected():
    """_build_transform_filters: 未知の Transform 名 → ValueError（黙って捨てない）"""
    from scriptvedit.filters.video import _build_transform_filters
    _mk_project()
    obj = Object(asset("images/shape_badge.png"))
    obj.transforms.append(Transform("no_such_transform"))
    try:
        _build_transform_filters(obj)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "no_such_transform" in msg else (False, msg)


def check_sfx_at_bool_rejected():
    """sfx: at=True → ValueError（数値1つは受けるが bool は時刻ではない）"""
    _mk_project()
    try:
        sfx(_require_asset("audio/効果音.mp3"), at=True)
        return False, "例外が発生しませんでした"
    except ValueError as e:
        msg = str(e)
        return (True, msg) if "at" in msg else (False, msg)


ALL_TESTS += [
    # --- manifest / describe: レイヤー間タイムラインの独立性 ---
    ("describe レイヤー時間制約", check_describe_has_layer_timeline_constraint),
    ("describe notesが制約引用", check_describe_entries_cite_layer_timeline_constraint),
    ("レイヤー間で順次カーソル独立", check_layer_timeline_cursor_resets_per_layer),
    ("pause.timeでレイヤーをずらす", check_layer_pause_time_shifts_second_layer),
    # --- assets ---
    ("asset must_exist=False は非探索", check_asset_must_exist_false_skips_library),
    # --- checkpoint と音声 ---
    ("checkpoint+adeleteで-an維持", check_checkpoint_adelete_keeps_output_silent),
    ("checkpoint音声判定はキャッシュ非依存",
     check_checkpoint_final_state_audio_is_cache_independent),
    ("anchorsキー欠損メタ", check_layer_cache_meta_without_anchors_key),
    ("キャッシュObject属性=__init__", check_cached_layer_object_attrs_match_init),
    # --- viz ---
    ("inspect: textにcheckpoint無し",
     check_inspect_text_object_has_no_checkpoint_prediction),
    ("inspect: 品質込みレイヤーパス", check_inspect_layer_cache_path_honors_quality),
    # --- キャッシュ鍵 ---
    ("読めないパスの鍵正規化", check_cache_keys_normalize_unreadable_paths),
    ("web depsの鍵正規化", check_web_cache_key_normalizes_unreadable_dep),
    ("save points: force複数", check_compute_save_points_multiple_force),
    # --- audio / text ---
    ("audio_viz colorはwavesのみ鍵", check_audio_viz_color_key_only_for_waves),
    ("text系Objectの属性集合", check_text_factories_produce_standard_objects),
    ("text系の>>と@", check_text_object_timeline_operators),
    ("karaoke ASS残骸の再生成", check_karaoke_ass_regenerated_after_truncation),
    # --- 公開 API ---
    ("star importの公開名", check_star_import_exposes_only_public_names),
    ("filter外部化の閾値境界", check_filter_externalization_threshold_boundary),
    # --- 入口検証 ---
    ("atempo 不正値拒否", check_atempo_invalid_rate_rejected),
    ("audit総尺は例外を伝播", check_audit_total_duration_propagates_attribute_error),
    ("tts 0バイト残骸は非命中", check_tts_zero_byte_cache_is_not_a_hit),
    # --- flip / Transform ディスパッチ / sfx ---
    ("flip 両方False", check_flip_both_false),
    ("flip bool以外", check_flip_non_bool),
    ("未知Transformを拒否", check_unknown_transform_rejected),
    ("sfx at=True拒否", check_sfx_at_bool_rejected),
]


# --- text 系 + 終端フレーム Effect / compute、text_image の引数エラー ---

def _expect_text_image_hint(action, *needles):
    """action() が text_image() を案内する ValueError になること"""
    try:
        action()
        return False, "例外が発生しませんでした（黙って無視されている）"
    except ValueError as e:
        msg = str(e)
    lacking = [n for n in ("text_image",) + needles if n not in msg]
    return (False, f"メッセージに {lacking} が無い: {msg}") if lacking else (True, msg)


def check_text_terminal_frame_effects_rejected():
    """text / typewriter / counter <= morph_to / explode_to / assemble_from → ValueError"""
    import warnings as _warnings
    _mk_project()
    img = _require_asset("images/shape_badge.png")
    makers = (lambda: sv.text("文字", size=48), lambda: sv.typewriter("文字", size=48),
              lambda: sv.counter(0, 10, size=48))
    last = ""
    for make in makers:
        for name, eff in (("explode_to", lambda: sv.explode_to()),
                          ("morph_to", lambda: sv.morph_to(Object(img))),
                          ("assemble_from", lambda: sv.assemble_from(Object(img)))):
            with _warnings.catch_warnings():
                _warnings.simplefilter("ignore")
                ok, last = _expect_text_image_hint(
                    lambda: make().time(1) <= eff(), name)
            if not ok:
                return False, f"{name}: {last}"
    return True, last


def check_text_terminal_effect_rejected_at_plan_time():
    """effects を直接触った text も、計画時に黙って None を返さず ValueError"""
    p = _mk_project()
    t = sv.text("直接", size=48)
    t.time(1)
    t.effects.append(Effect("explode_to"))
    return _expect_text_image_hint(lambda: p._plan_object_checkpoints(t), "explode_to")


def check_text_as_terminal_target_rejected():
    """morph_to(target=text系) / assemble_from(source=text系) → ValueError"""
    _mk_project()
    ok, msg = _expect_text_image_hint(lambda: sv.morph_to(sv.text("的", size=48)))
    if not ok:
        return ok, msg
    return _expect_text_image_hint(lambda: sv.assemble_from(sv.text("元", size=48)))


def check_text_compute_rejected():
    """text().compute() → 'text://… Protocol not found' ではなく ValueError"""
    _mk_project()
    ok, msg = _expect_text_image_hint(
        lambda: sv.text("素材化", size=48).compute(), "compute()")
    if not ok:
        return ok, msg
    return _expect_text_image_hint(
        lambda: sv.counter(0, 5, size=48).compute(1.0), "compute()")


def check_text_image_argument_errors():
    """text_image: 引数エラーは関数名つきの ValueError / TypeError（素の例外を漏らさない）"""
    pytest.importorskip("PIL", reason="Pillow が無い環境")
    _mk_project()
    cases = [
        (dict(content=""), ValueError, "content が空"),
        (dict(content="a", align="middle"), ValueError, "align"),
        (dict(content="a", missing="skip"), ValueError, "missing"),
        (dict(content="{size=abc|x}", markup=True), ValueError, "size は数値"),
        (dict(content="{x}", markup=True), ValueError, "書式|文字"),
        (dict(content="a", styles=["x"]), TypeError, "styles は"),
        (dict(content=[("a", {"colour": "red"})]), ValueError, "未知の書式キー"),
        (dict(content="幅", size=100, max_width=20), ValueError, "max_width"),
    ]
    for kwargs, exc, needle in cases:
        kwargs.setdefault("size", 40)
        try:
            sv.text_image(**kwargs)
            return False, f"{kwargs}: 例外が発生しませんでした"
        except (ValueError, TypeError) as e:
            msg = str(e)
            if type(e) is not exc:
                return False, f"{kwargs}: {type(e).__name__}（期待 {exc.__name__}）: {msg}"
            if not msg.startswith("text_image:") or needle not in msg:
                return False, f"{kwargs}: メッセージが不適切: {msg}"
    return True, f"{len(cases)} 件"


ALL_TESTS += [
    ("text+終端フレームEffect拒否", check_text_terminal_frame_effects_rejected),
    ("text+終端Effect 計画時も拒否", check_text_terminal_effect_rejected_at_plan_time),
    ("text をmorph target に不可", check_text_as_terminal_target_rejected),
    ("text.compute() 拒否", check_text_compute_rejected),
    ("text_image 引数エラー", check_text_image_argument_errors),
]


# --- tint / 秒で書く式（ramp / keyframes_sec）/ duck_under(hold=) の引数エラー ---

def _expect_each_raises(cases):
    """cases: [(説明, 呼び出し, 例外型, メッセージに含まれる語)]。全件が期待どおり落ちること"""
    for label, call, exc, needle in cases:
        try:
            call()
        except exc as e:
            if needle not in str(e):
                return False, f"{label}: メッセージが不適切: {e}"
        except Exception as e:
            return False, f"{label}: 例外の型が違います: {type(e).__name__}: {e}"
        else:
            return False, f"{label}: 例外が発生しませんでした"
    return True, f"{len(cases)} 件"


def check_tint_argument_errors():
    """tint: 色・amount の範囲・mode の不正値 → ValueError"""
    return _expect_each_raises([
        ("未知の色名", lambda: sv.tint("nosuchcolor"), ValueError, "未対応の色名"),
        ("桁の足りない16進", lambda: sv.tint("#12345"), ValueError, "16進カラー"),
        ("色が None", lambda: sv.tint(None), ValueError, "色名か16進"),
        ("amount > 1", lambda: sv.tint("red", 1.5), ValueError, "amount"),
        ("amount < 0", lambda: sv.tint("red", -0.1), ValueError, "amount"),
        ("amount が NaN", lambda: sv.tint("red", float("nan")), ValueError, ""),
        ("未知の mode", lambda: sv.tint("red", mode="screen"), ValueError, "mode"),
    ])


def check_ramp_argument_errors():
    """ramp: a >= b・負値・非数値・from_end の向き・easing の型"""
    return _expect_each_raises([
        ("a > b", lambda: sv.ramp(2, 1), ValueError, "<"),
        ("a == b", lambda: sv.ramp(1, 1), ValueError, "<"),
        ("負の秒", lambda: sv.ramp(-1, 1), ValueError, "0 以上の秒"),
        ("文字列の秒", lambda: sv.ramp("0", 1), ValueError, "0 以上の秒"),
        ("無限大", lambda: sv.ramp(0, float("inf")), ValueError, "0 以上の秒"),
        ("from_end で a < b", lambda: sv.ramp(0, 0.5, from_end=True),
         ValueError, "from_end"),
        ("easing が文字列", lambda: sv.ramp(0, 1, easing="ease_out_cubic"),
         TypeError, "イージング関数"),
    ])


def check_keyframes_sec_argument_errors():
    """keyframes_sec: 点数・奇数個・負の秒・NaN・タプルの形・上限・easing の型"""
    return _expect_each_raises([
        ("引数なし", lambda: sv.keyframes_sec(), ValueError, "最低2つ"),
        ("1点だけ", lambda: sv.keyframes_sec((0, 0)), ValueError, "最低2つ"),
        ("奇数個の数値", lambda: sv.keyframes_sec(0, 0, 1), ValueError, "偶数個"),
        ("負の秒", lambda: sv.keyframes_sec((0, 0), (-1, 1)), ValueError, "0 以上の秒"),
        ("値が NaN", lambda: sv.keyframes_sec((0, 0), (1, float("nan"))),
         ValueError, "有限の数値"),
        ("3要素タプル", lambda: sv.keyframes_sec((0, 0), (1, 1, 1)),
         ValueError, "2要素タプル"),
        ("129点", lambda: sv.keyframes_sec(*[(i, 0) for i in range(129)]),
         ValueError, "最大128点"),
        ("easing が数値", lambda: sv.keyframes_sec((0, 0), (1, 1), easing=3),
         TypeError, "イージング関数"),
    ])


def check_seconds_expr_without_display_seconds():
    """秒の式を表示秒の無い文脈で数値評価 → ValueError（誤った値を黙って返さない）"""
    return _expect_each_raises([
        ("ramp を素の u で評価", lambda: sv.ramp(1, 2).eval_at(0.5), ValueError, ""),
        ("elapsed を素の u で評価", lambda: sv.elapsed().eval_at(0.5), ValueError, ""),
    ])


def check_duck_under_hold_errors():
    """duck_under: hold の負値・文字列・NaN・None → ValueError / TypeError"""
    _mk_project()
    v = Object("v.wav")
    return _expect_each_raises([
        ("負の hold", lambda: duck_under(v, hold=-1), (ValueError, TypeError), "hold"),
        ("文字列の hold", lambda: duck_under(v, hold="400"),
         (ValueError, TypeError), "hold"),
        ("NaN の hold", lambda: duck_under(v, hold=float("nan")),
         (ValueError, TypeError), "hold"),
        ("None の hold", lambda: duck_under(v, hold=None),
         (ValueError, TypeError), "hold"),
        ("bool の hold", lambda: duck_under(v, hold=True),
         (ValueError, TypeError), "hold"),
    ])


ALL_TESTS += [
    ("tint 引数エラー", check_tint_argument_errors),
    ("ramp 引数エラー", check_ramp_argument_errors),
    ("keyframes_sec 引数エラー", check_keyframes_sec_argument_errors),
    ("秒の式: 表示秒なしの数値評価", check_seconds_expr_without_display_seconds),
    ("duck_under hold 引数エラー", check_duck_under_hold_errors),
]


def check_from_project_unconsumed_params():
    """親子で未使用の CLI 上書きは拒否し、無関係な Project と消費記録を共有しない。"""
    previous = current_project()
    argv = sys.argv
    try:
        sys.argv = ["main.py", "--param", "clip_count=2", "--param", "typo=9"]
        with tempfile.TemporaryDirectory() as directory:
            child = os.path.join(directory, "child.py")
            parent = os.path.join(directory, "parent.py")
            with open(child, "w", encoding="utf-8", newline="\r\n") as f:
                f.write(
                    "from scriptvedit import pause\n"
                    "from scriptvedit.context import current_project\n"
                    "pause.time(current_project().param('clip_count', 1))\n")
            with open(parent, "w", encoding="utf-8", newline="\r\n") as f:
                f.write(
                    "from scriptvedit import Object, Project\n"
                    "sub = Project()\n"
                    "sub.configure(width=160, height=90, fps=10)\n"
                    f"sub.layer({child!r})\n"
                    "Object.from_project(sub).time(2)\n")
            p = Project()
            p.configure(width=160, height=90, fps=10)
            p.layer(parent)
            with pytest.raises(ValueError, match="--param typo=9") as caught:
                p.render(os.path.join(directory, "out.mp4"), dry_run=True)
            if "--param clip_count=2" in str(caught.value):
                return False, "サブで使用済みの上書きを誤って拒否しました"
            if "clip_count" not in p._param_consumed:
                return False, "親にサブの消費記録が届いていません"
            other = Project()
            other.param("title", "既定")
            with pytest.raises(ValueError, match="--param clip_count=2"):
                check_unconsumed_params(other)
        return True, "親子の真の未使用名を拒否し、独立 Project は別に検査"
    finally:
        sys.argv = argv
        activate(previous)


def check_plugin_failed_override_restores_namespace():
    """読込失敗で上書き済みファクトリを戻し、新規登録も全て取り消す。"""
    name = "t_failed_override"
    added = "t_failed_override_added"
    try:
        old_factory = _def_plugin(name, bakeable=True, params={
            "radius": {"type": "number", "default": 1}})
        old_spec = _EFFECT_PLUGINS[name]
        old_all = list(_sv.__all__)
        with tempfile.TemporaryDirectory() as directory:
            for error_type in ("RuntimeError", "PluginError"):
                path = os.path.join(directory, f"broken_{error_type}.py")
                with open(path, "w", encoding="utf-8", newline="\r\n") as f:
                    f.write(
                        "from scriptvedit import effect_plugin, PluginError\n"
                        f"@effect_plugin({name!r}, override=True, bakeable=False, "
                        "params={'radius': {'type': 'number', 'default': 2}})\n"
                        "def replacement(params, ctx):\n"
                        "    return ['null']\n"
                        f"@effect_plugin({added!r}, bakeable=True, params={{}})\n"
                        "def added_factory(params, ctx):\n"
                        "    return ['null']\n"
                        f"raise {error_type}('意図した読み込み失敗')\n")
                with pytest.raises(_sv.PluginError):
                    _sv.load_plugin(path)
                restored = (
                    getattr(_sv, name) is old_factory
                    and _EFFECT_PLUGINS[name] is old_spec
                    and getattr(_sv, name)().params["radius"] == 1
                    and name in _BAKEABLE_EFFECTS
                    and list(_sv.__all__) == old_all
                    and not hasattr(_sv, added)
                    and added not in _EFFECT_PLUGINS
                    and added not in _BAKEABLE_EFFECTS)
                if not restored:
                    return False, f"{error_type} 後の登録状態が元に戻りません"
        return True, "両例外経路で元ファクトリ・登録・公開名を復元"
    finally:
        _sv.unregister_plugin(added)
        _sv.unregister_plugin(name)


def check_storyboard_too_many_frames():
    """絵コンテの120コマ上限は素材の実体化・コマ抽出より前に拒否する。"""
    pytest.importorskip("PIL", reason="Pillow が無い環境")
    previous = current_project()
    try:
        p = Project()
        p.configure(duration=121, fps=1)
        with tempfile.TemporaryDirectory() as directory:
            output = os.path.join(directory, "board.png")
            with patch("scriptvedit.preview._prepare_thumbnail_plan"), \
                    patch("scriptvedit.preview._ensure_thumbnail_media") as ensure, \
                    patch("scriptvedit.preview._extract_storyboard_frames") as extract:
                with pytest.raises(ValueError, match="120") as caught:
                    p.storyboard(output, interval=1)
                assert "interval" in str(caught.value)
                ensure.assert_not_called()
                extract.assert_not_called()
            with patch("scriptvedit.preview._review_source",
                       return_value=("unused.mp4", 121)), \
                    patch("scriptvedit.preview._extract_source_frame") as extract:
                with pytest.raises(ValueError, match="120") as caught:
                    p.storyboard(output, interval=1, source="unused.mp4")
                assert "interval" in str(caught.value)
                extract.assert_not_called()
        return True, "Project・完成動画の両経路で抽出前に上限を検査"
    finally:
        activate(previous)


ALL_TESTS += [
    ("from_project 未使用paramと独立性", check_from_project_unconsumed_params),
    ("plugin 失敗時の名前空間復元", check_plugin_failed_override_restores_namespace),
    ("storyboard コマ数上限", check_storyboard_too_many_frames),
]


def check_review3_partial_layer_cache_make():
    """部分 make は dry_run と実レンダの両方で生成前に拒否する。"""
    layer = _tmp_file("_tmp_review3_partial_layer.py")
    try:
        with open(layer, "w", encoding="utf-8", newline="\r\n") as f:
            f.write('from scriptvedit import *\ntext("部分").time(4)\n')
        for dry_run in (True, False):
            p = Project()
            p.configure(width=64, height=36, fps=10, duration=4)
            p.layer(layer, cache="make")
            with patch("scriptvedit.project._run_ffmpeg",
                       side_effect=AssertionError("計画エラーより先に FFmpeg が起動した")):
                try:
                    p.render("_tmp_review3_partial.mp4", start=0, end=1,
                             dry_run=dry_run)
                except ValueError as e:
                    if not all(word in str(e) for word in ("部分レンダ", "cache='make'", "cache='off'")):
                        return False, str(e)
                else:
                    return False, "部分 make が拒否されなかった"
        return True, "dry_run / 実レンダとも計画時に部分 make を拒否"
    finally:
        if os.path.exists(layer):
            os.remove(layer)
        activate(None)


def check_review3_layer_cache_priority():
    """片側・両側のキャッシュ化で順序が変わる priority を拒否する。"""
    a = _tmp_file("_tmp_review3_priority_a.py")
    b = _tmp_file("_tmp_review3_priority_b.py")
    try:
        # (A の実 priority, B の実 priority, A の層 priority, B の層 priority, 両側キャッシュ)
        cases = [(2, 1, 0, 1, False),
                 (0, 2, 1.5, 0.5, True),  # 片側ずつなら同順でも両側を畳むと逆転
                 (0, 1, 2, 3, True)]     # 両側なら同順でも片側だけ命中すると逆転
        for own_a, own_b, layer_a, layer_b, both in cases:
            for filename, color, priority in ((a, "赤", own_a), (b, "青", own_b)):
                with open(filename, "w", encoding="utf-8", newline="\r\n") as f:
                    f.write("from scriptvedit import *\n"
                            f'text("{color}").show(1, priority={priority})\n')
            for cache in ("make", "auto", "use"):
                p = Project()
                p.configure(width=64, height=36, fps=10)
                p.layer(a, cache=cache, priority=layer_a)
                p.layer(b, cache=cache if both else "off", priority=layer_b)
                try:
                    p.render("_tmp_review3_priority.mp4", dry_run=True)
                except ValueError as e:
                    if not all(word in str(e) for word in ("priority", "重なり順", "cache='off'")):
                        return False, str(e)
                else:
                    return False, f"cache={cache}, priority={(own_a, own_b, layer_a, layer_b)} の順序変更が拒否されなかった"
        return True, "片側・両側の make / auto / use で順序変更を拒否"
    finally:
        for filename in (a, b):
            if os.path.exists(filename):
                os.remove(filename)
        activate(None)


def check_review3_terminal_compute():
    """終端フレーム Effect を compute が黙って捨てず、状態を変える前に止める。"""
    previous = current_project()
    try:
        p = Project()
        for name in sorted(_TERMINAL_FRAME_EFFECTS):
            obj = Object("dummy.png")
            obj <= Effect(name)
            effects = list(obj.effects)
            with pytest.raises(ValueError, match="compute.*終端フレーム"):
                obj.compute(duration=1)
            assert obj.source == "dummy.png" and obj.effects == effects
            assert obj in p.objects
        return True, "全終端 Effect を compute 前に拒否"
    finally:
        activate(previous)


ALL_TESTS += [
    ("review3 部分レンダのmake拒否", check_review3_partial_layer_cache_make),
    ("review3 レイヤー外とのpriority順序", check_review3_layer_cache_priority),
    ("review3 終端Effectのcompute拒否", check_review3_terminal_compute),
]


def check_review3_live_time_before_trim():
    """live 時間操作の後ろの trim をチェックポイント計画で拒否する。"""
    for effect in (speed(2), reverse(), freeze_frame(0.2, 0.2),
                   Effect("repeat", count=2)):
        p = Project()
        p.configure(width=64, height=36, fps=10)
        obj = Object("review3_pending.mp4").time(1)
        obj <= effect & trim(start=0.1, duration=0.5)
        ok, msg = _expect_raise(
            lambda: p._plan_object_checkpoints(obj), ValueError,
            (effect.name, "trim", "処理順", "off"))
        if not ok:
            return False, msg
    return True, "speed/reverse/freeze_frame/repeat の後ろの trim を拒否"


def check_review3_terminal_off():
    """終端フレーム Effect は全 off でも部分 off でも消さずに拒否する。"""
    for name in ("morph_to", "explode_to", "assemble_from", "fly_to"):
        for with_prefix in (False, True):
            p = Project()
            p.configure(width=64, height=36, fps=10)
            obj = Object(asset("images/shape_dots.png")).time(1)
            if with_prefix:
                obj <= opacity(0.5)
            obj <= -Effect(name)
            ok, msg = _expect_raise(
                lambda: p._plan_object_checkpoints(obj), ValueError,
                (name, "終端フレーム", "off"))
            if not ok:
                return False, msg
    return True, "終端4種の全 off/部分 off を計画で拒否"


ALL_TESTS += [
    ("review3 live時間操作後のtrim拒否", check_review3_live_time_before_trim),
    ("review3 終端Effectのoff拒否", check_review3_terminal_off),
]


def check_loop_tail_without_crossfade():
    """loop: tail / head は crossfade と一緒でなければ ValueError（黙って無視しない）"""
    for kwargs in (dict(tail=2), dict(head=0.5)):
        ok, msg = _expect_raise(lambda: loop(**kwargs), ValueError, ("crossfade",))
        if not ok:
            return False, msg
    return _expect_raise(lambda: loop(crossfade=1, tail="end"), ValueError, ("auto",))


def check_loop_crossfade_too_long():
    """loop(crossfade=…): 各周で使う区間がクロスフェードの2倍以下 → ValueError（レンダ時）"""
    tmp = _tmp_file("_tmp_loop_xf.py")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("from scriptvedit import *\n"
                    "bgm = Object(asset(\"audio/bgm_loop.mp3\"))\n"
                    # 31.56 秒の素材の 0.5〜(31.56 − 28) 秒 = 3.06 秒に 1.6 秒のつなぎは入らない
                    "bgm.time(10) <= loop(crossfade=1.6, tail=28, head=0.5)\n")
        p = _mk_project()
        p.layer(tmp, priority=0)
        return _expect_raise(lambda: p.render("_tmp.mp4", dry_run=True), ValueError,
                             ("crossfade", "2倍より短い"))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


ALL_TESTS += [
    ("loop tail/head は crossfade と一緒", check_loop_tail_without_crossfade),
    ("loop crossfade が区間に入らない", check_loop_crossfade_too_long),
]


def check_mute_argument_errors():
    """mute: 構築時の検証（fade / back・db・時刻の型と範囲・数値どうしの end ≤ start）"""
    mute = sv.mute
    return _expect_each_raises([
        ("負の fade", lambda: mute(1, 2, fade=-1), ValueError, "fade"),
        ("NaN の fade", lambda: mute(1, 2, fade=float("nan")), ValueError, "fade"),
        ("3600 を超える back", lambda: mute(1, 2, back=3601), ValueError, "back"),
        ("Infinity の back", lambda: mute(1, 2, back=float("inf")), ValueError, "back"),
        ("正の db", lambda: mute(1, 2, db=3), ValueError, "avolume"),
        ("NaN の db", lambda: mute(1, 2, db=float("nan")), ValueError, "db"),
        ("文字列の db", lambda: mute(1, 2, db="-6"), TypeError, "db"),
        ("bool の start", lambda: mute(True), TypeError, "start"),
        ("None の start", lambda: mute(None), TypeError, "start"),
        ("list の end", lambda: mute(1, [2]), TypeError, "end"),
        ("負の start", lambda: mute(-1, 2), ValueError, "start"),
        ("空のアンカー名", lambda: mute(""), ValueError, "start"),
        ("end ≤ start（数値）", lambda: mute(3, 3), ValueError, "end"),
    ])


def _mute_layer_project(name, body):
    """mute の解いた後の検証用: 本文のレイヤー1つの Project（音声は実ファイル不要の控え）"""
    tmp = _tmp_file(name)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("from scriptvedit import *\n"
                "bgm = Object('dummy.wav')\n"
                "bgm._has_audio = True\n"
                "bgm.time(6) @ 2\n" + body)
    p = _mk_project()
    p.layer(tmp, priority=0)
    return p, tmp


def _expect_mute_render_raise(name, body, exc, must_contain):
    p, tmp = _mute_layer_project(name, body)
    try:
        return _expect_raise(lambda: p.render("_tmp.mp4", dry_run=True), exc, must_contain)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_mute_resolved_end_before_start():
    """mute: アンカー・Cue を解いた後に end ≤ start → ValueError（dry_run でも）"""
    return _expect_mute_render_raise(
        "_tmp_mute_order.py",
        "anchor('a', at=5.0)\nbgm <= mute('a', cue('a') - 1)\n",
        ValueError, ("mute", "end"))


def check_mute_outside_window():
    """mute: ランプを含めても音の鳴る窓（2〜8 秒）に掛からない → ValueError（dry_run でも）"""
    for body in ("bgm <= mute(0.2, 0.5, fade=1, back=1)\n",
                 "bgm <= mute(9.5, fade=1)\n"):
        ok, msg = _expect_mute_render_raise(
            "_tmp_mute_window.py", body, ValueError, ("mute", "鳴る窓"))
        if not ok:
            return False, msg
    return True, msg


def check_mute_undefined_anchor():
    """mute: 未定義のアンカー名 → 土台と同じ RuntimeError（候補つき）"""
    return _expect_mute_render_raise(
        "_tmp_mute_anchor.py",
        "anchor('ch2', at=4.0)\nbgm <= mute('ch3')\n",
        RuntimeError, ("ch3", "定義されていません"))


def check_mute_in_audio_sequence():
    """mute つきの音声は audio_sequence へ渡せない（既存の「AudioEffect つきは拒否」）"""
    _mk_project()
    a = Object("a.wav")
    a._has_audio = True
    a.media_type = "audio"
    a <= sv.mute(1, 2)
    b = Object("b.wav")
    b.media_type = "audio"
    return _expect_raise(lambda: sv.audio_sequence(a, b), ValueError, ("AudioEffect",))


ALL_TESTS += [
    ("mute 引数エラー", check_mute_argument_errors),
    ("mute 解いた後の end ≤ start", check_mute_resolved_end_before_start),
    ("mute 鳴る窓に掛からない", check_mute_outside_window),
    ("mute 未定義のアンカー", check_mute_undefined_anchor),
    ("mute つきの音声は連結できない", check_mute_in_audio_sequence),
]


def _segments_tmp_dir():
    """render(video_segments=) の check_* 用の一時ディレクトリ（tests 内・プロセス単位）"""
    d = _tmp_file("_tmp_segments")
    os.makedirs(d, exist_ok=True)
    return d


def _segments_audio_project(duration=2):
    """実ファイル不要の音声 Object だけの Project（160x90・10fps）"""
    p = Project()
    p.configure(width=160, height=90, fps=10)
    layer = os.path.join(_segments_tmp_dir(), "audio_layer.py")
    with open(layer, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("from scriptvedit import *\n"
                "o = Object('dummy.wav')\n"
                "o._has_audio = True\n"
                f"o.time({duration})\n")
    p.layer(layer, priority=0)
    return p


def _segments_make_clip(name, frames, size="160x90", fps=10):
    """lavfi の単色で小さな h264 区間を作る（ffmpeg が無ければ skip）"""
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg/ffprobe が無い環境")
    path = os.path.join(_segments_tmp_dir(), name)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", f"color=c=gray:s={size}:r={fps}", "-frames:v", str(frames),
         "-c:v", "libx264", "-pix_fmt", "yuv420p", path], check=True, timeout=60)
    return path


def check_segments_frame_count_mismatch():
    """video_segments: 区間のコマ数の合計 != ceil(総尺×fps) → ValueError（実レンダ時）"""
    try:
        segs = [_segments_make_clip("fc_a.mp4", 10), _segments_make_clip("fc_b.mp4", 9)]
        p = _segments_audio_project(duration=2)  # 20 コマのはずが 19
        out = os.path.join(_segments_tmp_dir(), "fc_out.mp4")
        ok, msg = _expect_raise(lambda: p.render(out, video_segments=segs), ValueError,
                                ("コマ数", "19", "20"))
        if not ok:
            return False, msg
        if os.path.exists(out):
            return False, "コマ数が合わないのに出力が作られた"
        return True, msg.splitlines()[0]
    finally:
        shutil.rmtree(_segments_tmp_dir(), ignore_errors=True)
        activate(None)


def check_segments_dimension_mismatch():
    """video_segments: 区間どうしの寸法が違う → ValueError（-c copy で結合できない）"""
    try:
        segs = [_segments_make_clip("dm_a.mp4", 10),
                _segments_make_clip("dm_b.mp4", 10, size="320x180")]
        p = _segments_audio_project(duration=2)
        out = os.path.join(_segments_tmp_dir(), "dm_out.mp4")
        return _expect_raise(lambda: p.render(out, video_segments=segs), ValueError,
                             ("width", "揃っていません"))
    finally:
        shutil.rmtree(_segments_tmp_dir(), ignore_errors=True)
        activate(None)


def check_segments_fps_mismatch():
    """video_segments: 区間の fps が Project の fps と違う → ValueError"""
    try:
        segs = [_segments_make_clip("fps_a.mp4", 20, fps=20)]
        p = _segments_audio_project(duration=2)  # 10fps の 20 コマと同数だが fps が違う
        out = os.path.join(_segments_tmp_dir(), "fps_out.mp4")
        return _expect_raise(lambda: p.render(out, video_segments=segs), ValueError,
                             ("fps",))
    finally:
        shutil.rmtree(_segments_tmp_dir(), ignore_errors=True)
        activate(None)


def check_segments_rejects_video_objects():
    """video_segments: 映像を持つ Object（text 等）がある Project → ValueError（dry_run でも）"""
    try:
        seg = os.path.join(_segments_tmp_dir(), "vo.mp4")
        with open(seg, "wb"):
            pass
        p = _segments_audio_project()
        layer = os.path.join(_segments_tmp_dir(), "video_layer.py")
        with open(layer, "w", encoding="utf-8", newline="\r\n") as f:
            f.write("from scriptvedit import *\ntext('a').time(1)\n")
        p.layer(layer, priority=1)
        return _expect_raise(
            lambda: p.render(os.path.join(_segments_tmp_dir(), "vo_out.mp4"),
                             dry_run=True, video_segments=[seg]),
            ValueError, ("映像を持つ Object", "音声 Object と marker"))
    finally:
        shutil.rmtree(_segments_tmp_dir(), ignore_errors=True)
        activate(None)


def check_segments_rejects_non_h264_and_options():
    """video_segments: 出力が .mp4 以外、start/end・draft・alpha・parallel との併用 → ValueError"""
    try:
        seg = os.path.join(_segments_tmp_dir(), "opt.mp4")
        with open(seg, "wb"):
            pass
        d = _segments_tmp_dir()
        cases = [
            (dict(), os.path.join(d, "o.webm"), ("h264", ".mp4")),
            (dict(), os.path.join(d, "o.gif"), ("h264", ".mp4")),
            (dict(start=0, end=1), os.path.join(d, "o.mp4"), ("start / end",)),
            (dict(draft=True), os.path.join(d, "o.mp4"), ("draft",)),
            (dict(alpha=True), os.path.join(d, "o.mp4"), ("alpha",)),
            (dict(parallel=2), os.path.join(d, "o.mp4"), ("parallel",)),
        ]
        for kwargs, out, words in cases:
            p = _segments_audio_project()
            ok, msg = _expect_raise(
                lambda: p.render(out, dry_run=True, video_segments=[seg], **kwargs),
                ValueError, words)
            if not ok:
                return False, f"{kwargs} {out}: {msg}"
        # 区間の指定が文字列1つ・空 → ValueError
        for bad in (seg, []):
            p = _segments_audio_project()
            ok, msg = _expect_raise(
                lambda: p.render(os.path.join(d, "o.mp4"), dry_run=True, video_segments=bad),
                ValueError, ("区間",))
            if not ok:
                return False, f"{bad!r}: {msg}"
        return True, "非 .mp4 の出力と併用不可のオプションを全部拒否"
    finally:
        shutil.rmtree(_segments_tmp_dir(), ignore_errors=True)
        activate(None)


def check_segments_missing_file():
    """video_segments: 区間の動画が無い → FileNotFoundError（dry_run でも。素材と同じ扱い）"""
    try:
        p = _segments_audio_project()
        missing = os.path.join(_segments_tmp_dir(), "no_such_segment.mp4")
        return _expect_raise(
            lambda: p.render(os.path.join(_segments_tmp_dir(), "o.mp4"),
                             dry_run=True, video_segments=[missing]),
            FileNotFoundError, ("区間", "no_such_segment.mp4"))
    finally:
        shutil.rmtree(_segments_tmp_dir(), ignore_errors=True)
        activate(None)


ALL_TESTS += [
    ("video_segments コマ数の不一致", check_segments_frame_count_mismatch),
    ("video_segments 寸法の不一致", check_segments_dimension_mismatch),
    ("video_segments fps の不一致", check_segments_fps_mismatch),
    ("video_segments 映像 Object の拒否", check_segments_rejects_video_objects),
    ("video_segments 非h264/併用不可オプションの拒否", check_segments_rejects_non_h264_and_options),
    ("video_segments 区間が無い", check_segments_missing_file),
]


# --- refactor M3: 消した別名と後方互換の救済（古い書き方は必ずエラーで止まる） ---

def _exec_star_import(code):
    """レイヤーの .py と同じく `from scriptvedit import *` の後に code を実行する（名前空間は使い捨て）"""
    exec(compile("from scriptvedit import *\n" + code, "<refactor-m3>", "exec"), {})


def check_zoom_effect_removed():
    """Effect の zoom（scale の別名）は消した: import は ImportError、
    `from scriptvedit import *` の後の呼び出しは NameError（refactor M3）。
    書き換え先は scale(lambda u: lerp(a, b, u))。図のメソッドの annotate.zoom・
    chart.zoom は別物なので残る"""
    try:
        from scriptvedit import zoom  # noqa: F401
        return False, "from scriptvedit import zoom が通りました"
    except ImportError:
        pass
    try:
        _exec_star_import("zoom(from_value=0.5, to_value=1.5)\n")
        return False, "zoom(...) が NameError になりませんでした"
    except NameError as e:
        if "zoom" not in str(e):
            return False, f"NameError の文言が不適切: {e}"
    import scriptvedit.effects.basic as _basic
    if hasattr(_basic, "zoom") or "zoom" in sv.__all__:
        return False, "effects.basic か __all__ に zoom が残っています"
    from scriptvedit.fx_annotate import Annotate
    from scriptvedit.fx_chart import Chart
    if not (callable(getattr(Annotate, "zoom", None)) and callable(getattr(Chart, "zoom", None))):
        return False, "図のメソッド annotate.zoom / chart.zoom まで消えています"
    return True, "zoom は ImportError / NameError（annotate.zoom・chart.zoom は残る）"


def check_clamp_removed():
    """Expr の clamp（clip の別名）は消した: import は ImportError、
    `from scriptvedit import *` の後の呼び出しは NameError（refactor M3。書き換え先は clip）"""
    try:
        from scriptvedit import clamp  # noqa: F401
        return False, "from scriptvedit import clamp が通りました"
    except ImportError:
        pass
    try:
        _exec_star_import("clamp(Var('u'), 0, 1)\n")
        return False, "clamp(...) が NameError になりませんでした"
    except NameError as e:
        if "clamp" not in str(e):
            return False, f"NameError の文言が不適切: {e}"
    import scriptvedit.expr as _expr
    if hasattr(_expr, "clamp") or "clamp" in sv.__all__:
        return False, "expr か __all__ に clamp が残っています"
    clipped = sv.clip(sv.Var("u"), 0, 1).to_ffmpeg("u")
    if not clipped.startswith("clip(u"):
        return False, f"clip の式が不正: {clipped}"
    return True, "clamp は ImportError / NameError（書き換え先の clip は使える）"


def check_morph_to_transport_keys_need_method():
    """morph_to の method の自動切り替えは消した（refactor M3）: method を書かずに transport の
    キー（max_pixels など）を渡すと、既定の sdf として構築時に ValueError（method="transport" を
    書くよう案内する）。method を書いた呼び出しは通り、書かない呼び出しの params に method は
    入らない（鍵は変えない）"""
    import warnings as _warnings
    try:
        import scriptvedit.morph  # noqa: F401
    except ImportError:
        _skip("scriptvedit.morph（numpy / scipy / OpenCV / Pillow）が無い環境")
    img = _require_asset("images/shape_dots.png")
    _mk_project()
    with _warnings.catch_warnings():
        # ターゲットの自動除外の警告は本題ではない
        _warnings.simplefilter("ignore")
        try:
            morph_to(Object(img), max_pixels=400)
            return False, "method を書かない transport のキーが通りました"
        except ValueError as e:
            msg = str(e)
            if not ("max_pixels" in msg and 'method="transport"' in msg
                    and msg.startswith("morph_to:")):
                return False, f'method="transport" を案内していない: {msg}'
        eff = morph_to(Object(img), method="transport", max_pixels=400)
        if (eff.params.get("method"), eff.params.get("max_pixels")) != ("transport", 400):
            return False, f"method を書いた呼び出しの params が不正: {eff.params}"
        if "method" in morph_to(Object(img)).params:
            return False, "method を書かない呼び出しの params に method が入った（鍵が変わる）"
    return True, msg.split("\n")[0]


def check_layer_cache_meta_without_audio_sources_is_stale():
    """audio_sources の無い古いレイヤーキャッシュのメタは古いもの（陳腐）として扱う（refactor M3）

    以前は再生時に記録済みの素材を probe して音声の控えを補っていた（救済）。今は鮮度の
    判定で陳腐扱いにし、cache='auto' はレイヤーを実行し直し（キャッシュを使わない）、
    cache='use' は従来の陳腐と同じく再生成を促す警告を出して続ける。audio_sources を足しただけの
    同じメタはキャッシュが使われるので、差は audio_sources の有無だけ。
    プラグインの登録（ほかの検査が残したもの）が依存集合に入らないよう、検査の間は空にする。
    """
    import warnings as _warnings
    with patch.dict(_EFFECT_PLUGINS, clear=True):
        p, art_path, cleanup = _fake_layer_cache({"duration": 2.0, "sources": {}}, cache="auto")
        try:
            spec = p._layer_specs[0]
            fn = spec["filename"]
            _, json_path = p._layer_cache_paths_for(spec)
            with _warnings.catch_warnings():
                _warnings.simplefilter("ignore")
                p.render("_tmp.mp4", dry_run=True)  # Plan で依存（素材の指紋・param）が決まる
            sources = p._current_layer_sources_meta(fn)
            if not sources or any(v is None for v in sources.values()):
                return False, f"依存の指紋が取れない（検査の前提が崩れている）: {sources}"
            legacy = {"duration": 2.0, "anchors": {}, "sources": sources,
                      "params": p._layer_params.get(fn, {}), "external_anchors": {}}
            current = dict(legacy, audio_sources=[], unknown_audio_sources=[])

            def replay(meta, mode):
                spec["cache"] = mode
                with open(json_path, "w", encoding="utf-8") as f:
                    json.dump(meta, f)
                with _warnings.catch_warnings(record=True) as caught:
                    _warnings.simplefilter("always")
                    p.render("_tmp.mp4", dry_run=True)
                used = any(str(o.source) == art_path for o in p.objects)
                return used, [str(w.message) for w in caught]

            used, _ = replay(legacy, "auto")
            if used:
                return False, "cache='auto': audio_sources の無いメタのキャッシュが使われた"
            used, _ = replay(current, "auto")
            if not used:
                return False, "cache='auto': audio_sources を足したメタでもキャッシュが使われない"
            used, msgs = replay(legacy, "use")
            if not (used and any("レイヤーキャッシュの素材が更新されています" in m for m in msgs)):
                return False, f"cache='use': 陳腐の警告が出ていない: {msgs}"
            if any("旧形式" in m for m in msgs):
                return False, f"cache='use': 消した救済（旧形式の警告）が残っている: {msgs}"
            used, msgs = replay(current, "use")
            if any("レイヤーキャッシュの素材が更新されています" in m for m in msgs):
                return False, f"cache='use': audio_sources を足したメタまで陳腐扱い: {msgs}"
            return True, "audio_sources の無いメタは陳腐（auto は実行し直し・use は警告）"
        finally:
            cleanup()


ALL_TESTS += [
    ("Effect zoom は消した", check_zoom_effect_removed),
    ("Expr clamp は消した", check_clamp_removed),
    ("morph_to の method の自動切り替えは消した", check_morph_to_transport_keys_need_method),
    ("audio_sources の無いレイヤーキャッシュのメタは陳腐", check_layer_cache_meta_without_audio_sources_is_stale),
]


# --- Cue（後で解ける時刻。base M1）のエラー ---------------------------------

_CUE_IMG = "images/shape_badge.png"
_CUE_DOTS = "images/shape_dots.png"


def _cue_render(body):
    """Cue を使う1レイヤーを dry_run でレンダする（例外はそのまま上へ）"""
    temp_path = _tmp_file("_tmp_cue.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write("from scriptvedit import *\n" + body)
        p = Project()
        p.configure(width=320, height=180, fps=30, background_color="black")
        p.layer(temp_path, priority=0)
        p.render("_tmp_cue.mp4", dry_run=True)
        return p
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)
        activate(None)


def _cue_expect(fn, exc, words):
    """fn() が exc を投げ、メッセージに words が全部入っていれば (True, 1行目)"""
    try:
        fn()
    except exc as e:
        msg = str(e)
        missing = [w for w in words if w not in msg]
        if missing:
            return False, f"メッセージに {missing} がありません: {msg}"
        return True, msg.splitlines()[0]
    return False, f"{exc.__name__} が発生しませんでした"


class _CueFakeTts:
    """narrate の tts / tts_duration / tts_marks を差し替える（VOICEVOX 不要）。

    wav は同梱の BGM、語の時刻は「あいう、えお。」の控え（仮名1字 10 フレーム・間 20 フレーム）。
    """

    def __enter__(self):
        from scriptvedit import tts as svtts
        self._mod = svtts
        self._orig = (svtts.tts, svtts.tts_duration, svtts.tts_marks)
        f = 1 / 93.75

        def mora(k):
            return {"text": k, "consonant": None, "consonant_length": None,
                    "vowel": "a", "vowel_length": 10 * f, "pitch": 5.0}

        query = {"accent_phrases": [
                     {"moras": [mora("ア"), mora("イ"), mora("ウ")], "accent": 1,
                      "pause_mora": {"text": "、", "vowel": "pau", "vowel_length": 20 * f,
                                     "consonant_length": None, "pitch": 0.0}},
                     {"moras": [mora("エ"), mora("オ")], "accent": 1, "pause_mora": None}],
                 "speedScale": 1.0, "prePhonemeLength": 0.1, "postPhonemeLength": 0.1}
        svtts.tts = lambda text, **kw: asset("audio/bgm_loop.mp3")
        svtts.tts_duration = lambda path: 2.5
        svtts.tts_marks = lambda text, **kw: svtts.TtsMarks(text, query)
        return self

    def __exit__(self, *exc):
        self._mod.tts, self._mod.tts_duration, self._mod.tts_marks = self._orig
        return False


def check_cue_difference_needs_same_owner_and_edge():
    """Cue − Cue は同じ持ち主・同じ端だけ秒。違えば ValueError（X.duration を案内）"""
    try:
        Project()
        a = Object(asset(_CUE_IMG)).time(2)
        b = Object(asset(_CUE_DOTS)).time(1)
        if a.at(1.5) - a.start != 1.5:
            return False, "同じ持ち主・同じ端の Cue − Cue が 1.5 秒になりません"
        ok, msg = _cue_expect(lambda: a.end - a.start, ValueError, ("端", "duration"))
        if not ok:
            return ok, msg
        return _cue_expect(lambda: b.start - a.start, ValueError, ("持ち主", "duration"))
    finally:
        activate(None)


def check_cue_float_and_compare_are_typeerror():
    """float(cue)・大小や等しさの比較は TypeError（秒はタイムラインを解いた後に決まる）"""
    try:
        Project()
        a = Object(asset(_CUE_IMG)).time(2)
        for fn in (lambda: float(a.start), lambda: a.start < 1, lambda: a.end == 2.0):
            ok, msg = _cue_expect(fn, TypeError, ("Cue",))
            if not ok:
                return ok, msg
        return True, "float(cue)・比較は TypeError"
    finally:
        activate(None)


def check_cue_receivers_check_types():
    """@・until・marker・anchor(at=) は数値・アンカー名・Cue だけ（型違いは TypeError）"""
    try:
        p = Project()
        o = Object(asset(_CUE_IMG))
        for fn in (lambda: o @ [1], lambda: o.until(None), lambda: p.marker(True, "x"),
                   lambda: anchor("t", at=object())):
            ok, msg = _cue_expect(fn, TypeError, ("秒（数値）・アンカー名（文字列）・Cue",))
            if not ok:
                return ok, msg
        return _cue_expect(lambda: o @ -1, ValueError, ("@",))
    finally:
        activate(None)


def check_cue_undefined_name_is_runtimeerror():
    """cue('名前') の未定義は、解くときに候補つきの RuntimeError"""
    body = (f"Object(asset({_CUE_IMG!r})).tag('intro').time(1)\n"
            f"Object(asset({_CUE_DOTS!r})).show(1) @ (cue('intro.edn') + 0.5)\n")
    return _cue_expect(lambda: _cue_render(body), RuntimeError,
                       ("intro.edn", "もしかして: intro.end"))


def check_cue_marker_undefined_is_runtimeerror():
    """p.marker の未定義のアンカー名は RuntimeError（base M1 で ValueError から変えた）"""
    temp_path = _tmp_file("_tmp_cue_marker.py")
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write("from scriptvedit import *\n"
                    f"Object(asset({_CUE_IMG!r})).tag('q2').time(1)\n")
        p = Project()
        p.configure(width=320, height=180, fps=30)
        p.layer(temp_path)
        p.marker("q2.strat", "問題2")
        return _cue_expect(lambda: p.render("_tmp_cue.mp4", dry_run=True), RuntimeError,
                           ("q2.strat", "もしかして: q2.start"))
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)
        activate(None)


def check_cue_before_zero_is_runtimeerror():
    """Cue が 0 秒より前に解けたら RuntimeError"""
    body = (f"a = Object(asset({_CUE_IMG!r})).time(1)\n"
            f"Object(asset({_CUE_DOTS!r})).show(1) @ (a.start - 0.5)\n")
    return _cue_expect(lambda: _cue_render(body), RuntimeError, ("0 秒より前",))


def check_cue_cycle_is_runtimeerror():
    """@ Cue の持ち主をたどって循環していたら RuntimeError"""
    body = (f"a = Object(asset({_CUE_IMG!r})).show(1)\n"
            f"b = Object(asset({_CUE_DOTS!r})).show(1)\n"
            "a @ b.end\n"
            "b @ a.end\n")
    return _cue_expect(lambda: _cue_render(body), RuntimeError, ("循環",))


def check_cue_cycle_through_name_is_runtimeerror():
    """名前（cue('x')・anchor(名前, at=)）を通る循環も RuntimeError（値が動かない形でも止める）"""
    body = (f"a = Object(asset({_CUE_IMG!r})).time(1)\n"
            "a @ cue('x')\n"
            "anchor('x', at=a.start)\n")
    return _cue_expect(lambda: _cue_render(body), RuntimeError, ("循環", "anchor('x')"))


def check_cue_word_needs_explicit_voicevox():
    """say.at('語') は narrate(backend='voicevox') を明示した語りだけ（無ければ ValueError）"""
    with _CueFakeTts():
        try:
            Project()
            say = narrate("あいう、えお。", speaker=3, subtitle=False)
            ok, msg = _cue_expect(lambda: say.at("え"), ValueError, ("backend", "voicevox"))
            if not ok:
                return ok, msg
            say2 = narrate("あいう、えお。", backend="voicevox", speaker=3, subtitle=False)
            if abs((say2.at("え") - say2.start) - 59 / 93.75) > 1e-12:
                return False, "明示した語りの語の秒が控えと違います"
            return True, msg
        finally:
            activate(None)


def check_cue_word_rejects_time_shift_ops():
    """語の Cue は、時間を変える op（atempo・スライス・loop）の付いた音声では解くときに ValueError"""
    body = ("say = narrate('あいう、えお。', backend='voicevox', speaker=3, subtitle=False)\n"
            "say.audio <= atempo(1.25)\n"
            f"Object(asset({_CUE_IMG!r})).show(0.5) @ say.at('え')\n")
    with _CueFakeTts():
        return _cue_expect(lambda: _cue_render(body), ValueError, ("時間を変える op", "atempo"))


ALL_TESTS += [
    ("Cue − Cue は同じ持ち主・同じ端だけ", check_cue_difference_needs_same_owner_and_edge),
    ("Cue の float・比較は TypeError", check_cue_float_and_compare_are_typeerror),
    ("時刻の口の型違いは TypeError", check_cue_receivers_check_types),
    ("cue の未定義の名前は RuntimeError", check_cue_undefined_name_is_runtimeerror),
    ("marker の未定義の名前は RuntimeError", check_cue_marker_undefined_is_runtimeerror),
    ("Cue の 0 秒より前は RuntimeError", check_cue_before_zero_is_runtimeerror),
    ("@ Cue の循環は RuntimeError", check_cue_cycle_is_runtimeerror),
    ("名前を通る循環は RuntimeError", check_cue_cycle_through_name_is_runtimeerror),
    ("say.at の語は voicevox の明示が要る", check_cue_word_needs_explicit_voicevox),
    ("語の Cue と時間を変える op", check_cue_word_rejects_time_shift_ops),
]


# =============================================================================
# 名札と部品（base M2）: obj.tag・with tag・scene(info=)・obj.part の §3 のエラー
# =============================================================================

def _tag_layers_render(*bodies):
    """名札を使うレイヤー（1つ以上）を dry_run でレンダする（例外はそのまま上へ）"""
    paths = []
    try:
        for i, body in enumerate(bodies):
            path = _tmp_file(f"_tmp_tag{i}.py")
            with open(path, "w", encoding="utf-8") as f:
                f.write("from scriptvedit import *\n" + body)
            paths.append(path)
        p = Project()
        p.configure(width=320, height=180, fps=30, background_color="black")
        for i, path in enumerate(paths):
            p.layer(path, priority=i)
        p.render("_tmp_tag.mp4", dry_run=True)
        return p
    finally:
        for path in paths:
            if os.path.exists(path):
                os.unlink(path)
        activate(None)


def check_tag_name_rules():
    """名札の名前は空でない str で '/'・':' を含まない（obj.tag も with tag も。型違いは TypeError）"""
    try:
        Project()
        o = Object(asset(_CUE_IMG))
        for fn in (lambda: o.tag(""), lambda: o.tag("  "), lambda: o.tag("a/b"),
                   lambda: o.tag("a:b"), lambda: sv.tag("x/y"), lambda: sv.tag("")):
            ok, msg = _cue_expect(fn, ValueError, ("名札",))
            if not ok:
                return ok, msg
        for fn in (lambda: o.tag(1), lambda: sv.tag(None)):
            ok, msg = _cue_expect(fn, TypeError, ("名札",))
            if not ok:
                return ok, msg
        if o._tag is not None:
            return False, f"検証で落ちた名札が付いています: {o._tag!r}"
        return True, msg
    finally:
        activate(None)


def check_tag_scene_name_rules():
    """場面の名前も名札の ID の段なので、名札の名前と同じ規則（'/'・':'・空は ValueError、型違いは TypeError）"""
    try:
        Project()
        for name in ("", "  ", "s/x", "s:x"):
            ok, msg = _cue_expect(lambda: sv.scene(name, 3), ValueError, ("場面の名前",))
            if not ok:
                return ok, msg
        ok, msg = _cue_expect(lambda: sv.scene(1, 3), TypeError, ("場面の名前",))
        if not ok:
            return ok, msg
        # 正しい名前の場面では名札の ID が「場面/葉」になる
        with sv.scene("s", 3):
            o = Object(asset(_CUE_IMG)).tag("p")
        if o._tag != "s/p":
            return False, f"場面の中の名札の ID が違います: {o._tag!r}"
        return True, msg
    finally:
        activate(None)


def check_tag_duplicate_in_context_is_valueerror():
    """同じ文脈で同じ名札は ValueError（先に付けた行を示す）。別の文脈なら同じ名前を使える"""
    body = (f"Object(asset({_CUE_IMG!r})).time(1).tag('x')\n"
            "with scene('s', 2):\n"
            f"    Object(asset({_CUE_DOTS!r})).time(1).tag('x')\n"   # s/x（別の文脈なので通る）
            f"Object(asset({_CUE_DOTS!r})).time(1).tag('x')\n")      # x の重複
    return _cue_expect(lambda: _tag_layers_render(body), ValueError,
                       ("名札 'x'", "2行目", "一意"))


def check_tag_duplicate_across_layers_is_valueerror():
    """別のレイヤーでも、同じ文脈の同じ名札は ValueError"""
    a = f"Object(asset({_CUE_IMG!r})).time(1).tag('x')\n"
    b = f"Object(asset({_CUE_DOTS!r})).time(1).tag('x')\n"
    return _cue_expect(lambda: _tag_layers_render(a, b), ValueError, ("名札 'x'", "既に"))


def check_tag_retag_and_info_errors():
    """名札の付け替えは ValueError。info は JSON にできる値だけ（型違いは TypeError、NaN は ValueError）"""
    try:
        p = Project()
        o = Object(asset(_CUE_IMG)).tag("x")
        ok, msg = _cue_expect(lambda: o.tag("y"), ValueError, ("既に名札 'x'",))
        if not ok:
            return ok, msg
        for fn in (lambda: o.tag("x", f=lambda: 1), lambda: sv.tag("t", s={1, 2}),
                   lambda: scene("s", 1, info=["a"]), lambda: p.scene("s", 1, info={"o": o})):
            ok, msg = _cue_expect(fn, TypeError, ("info",))
            if not ok:
                return ok, msg
        # info={…} と書くと info の中に 'info' が入れ子になる → キーは平らに渡す（scene の info= とは違う）
        for fn in (lambda: o.tag("x", info={"src": "a.md:1"}), lambda: sv.tag("t", info={"a": 1})):
            ok, msg = _cue_expect(fn, ValueError, ("info={…}", "平らに"))
            if not ok:
                return ok, msg
        if o._info:
            return False, f"検証で落ちた info が残っています: {o._info}"
        return _cue_expect(lambda: sv.tag("t", v=float("nan")), ValueError, ("info", "NaN"))
    finally:
        activate(None)


def _tag_audio_assets():
    """消費された音声の名札のエラー用の音声素材2つ（連結の尺の probe に ffprobe が要る）"""
    if shutil.which("ffprobe") is None:
        _skip("ffprobe が無い環境（ffmpeg の同梱）")
    return (_require_asset("audio/bgm_loop.mp3").replace("\\", "/"),
            _require_asset("audio/効果音.mp3").replace("\\", "/"))


def check_tag_of_consumed_object_says_why():
    """transition などに消費された Object の名札のアンカーは、原因（タイムラインに無い）を言う RuntimeError"""
    a = (f"a = Object(asset({_CUE_IMG!r})).time(1).tag('T')\n"
         f"b = Object(asset({_CUE_DOTS!r})).time(1)\n"
         "transition(a, b, kind='fade', duration=0.5)\n")
    b = f"Object(asset({_CUE_IMG!r})).show(0.5) @ 'T.start'\n"
    return _cue_expect(lambda: _tag_layers_render(a, b), RuntimeError,
                       ("名札 'T'", "タイムラインに置かれていません"))


def check_tag_consumed_audio_end_needs_duration():
    """audio_sequence に消費された音声の名札の ID.end は、尺が決まっていなければ原因つきの RuntimeError"""
    bgm, se = _tag_audio_assets()
    a = (f"x = Object({bgm!r}).time(1.0)\n"
         f"y = Object({se!r}).tag('A')\n"
         "audio_sequence(x, y, crossfade=0.1)\n")
    b = f"Object(asset({_CUE_IMG!r})).show(0.5) @ cue('A.end')\n"
    return _cue_expect(lambda: _tag_layers_render(a, b), RuntimeError,
                       ("名札 'A'", "尺が確定していません"))


def check_tag_consumed_audio_cycle_is_runtimeerror():
    """連結を、その連結に消費された音声の名札のアンカーへ置くと循環の RuntimeError（黙って 0 秒にしない）"""
    bgm, se = _tag_audio_assets()
    a = (f"x = Object({bgm!r}).time(1.0)\n"
         f"y = Object({se!r}).tag('A')\n"
         "seq = audio_sequence(x, y, crossfade=0.1)\n"
         "seq @ cue('A.start')\n")
    return _cue_expect(lambda: _tag_layers_render(a), RuntimeError, ("循環",))


def check_part_errors():
    """part の §3 のエラー（ValueError）: name が空・':' を含む・重複、rect の右下が左上以下、
    at < 0、until ≤ at、text が str でない。型違い（name・数・spoken・skim）は TypeError"""
    try:
        Project()
        o = Object(asset(_CUE_IMG)).time(2).part("表")
        cases = [
            (lambda: o.part(""), ("name",)),
            (lambda: o.part("a:b"), ("':'",)),
            (lambda: o.part("表"), ("既に使われています",)),
            (lambda: o.part("r", (10, 10, 5, 20)), ("右下",)),
            (lambda: o.part("r", (10, 10, 10, 20)), ("右下",)),
            (lambda: o.part("a", at=-0.5), ("at",)),
            (lambda: o.part("u", at=1.0, until=1.0), ("until",)),
            (lambda: o.part("u0", until=0), ("until",)),
            (lambda: o.part("t", text=12), ("text",)),
            # info={…} は入れ子になる（行の info の中に 'info'）→ キーは平らに渡す
            (lambda: o.part("i", info={"block": "A"}), ("info={…}", "平らに")),
        ]
        for fn, words in cases:
            ok, msg = _cue_expect(fn, ValueError, words)
            if not ok:
                return ok, msg
        for fn in (lambda: o.part(3), lambda: o.part("s", skim=None),
                   lambda: o.part("p", spoken="yes"), lambda: o.part("q", (0, 0, "1", 2))):
            ok, msg = _cue_expect(fn, TypeError, ("part",))
            if not ok:
                return ok, msg
        if [pt["name"] for pt in o._parts] != ["表"]:
            return False, f"検証で落ちた部品が表に残っています: {o._parts}"
        return True, "part の §3 のエラーは ValueError、型違いは TypeError"
    finally:
        activate(None)


# =============================================================================
# 名前の整理（base M3）: 消した書き方は止まる
# =============================================================================

def check_name_time_name_is_typeerror():
    """time() の name 引数（Object・Group）は消した: TypeError（名前は obj.tag('x') で付ける）"""
    try:
        Project()
        a, b = Object(asset(_CUE_IMG)), Object(asset(_CUE_DOTS))
        for fn in (lambda: a.time(1, name="x"), lambda: sv.group(a, b).time(1, name="x")):
            ok, msg = _cue_expect(fn, TypeError, ("name",))
            if not ok:
                return ok, msg
        if a._tag is not None:
            return False, f"time() の name で名札が付きました: {a._tag!r}"
        return True, msg
    finally:
        activate(None)


def check_name_until_offset_is_typeerror():
    """until・show_until・pause.until の offset は消した: TypeError（ずらすのは until(cue(名前) + 秒)）"""
    try:
        Project()
        o = Object(asset(_CUE_IMG))
        g = sv.group(Object(asset(_CUE_IMG)), Object(asset(_CUE_DOTS)))
        for fn in (lambda: o.until("a.end", 0.5), lambda: o.until("a.end", offset=0.5),
                   lambda: o.show_until("a.end", 0.5),
                   lambda: o.show_until("a.end", offset=0.5, priority=1),
                   lambda: sv.pause.until("a.end", 0.5), lambda: sv.pause.until("a.end", offset=0.5),
                   lambda: g.until("a.end", 0.5)):
            ok, msg = _cue_expect(fn, TypeError, ())
            if not ok:
                return ok, msg
        if o._until is not None:
            return False, f"offset つきの until で目標が入りました: {o._until!r}"
        return True, msg
    finally:
        activate(None)


def check_name_old_scene_anchor_is_runtimeerror():
    """場面のアンカーは '名前.start' / '名前.end'。古い 'scene:名前' は今の名前の候補つきの RuntimeError"""
    head = ("with scene('s1', 2):\n"
            f"    Object(asset({_CUE_IMG!r})).time(1)\n")
    cases = [
        (head + f"Object(asset({_CUE_DOTS!r})).show(0.5) @ 'scene:s1'\n",
         ("'scene:s1'", "もしかして: s1.start", "'名前.start' / '名前.end'")),
        (head + f"Object(asset({_CUE_DOTS!r})).show(0.5) @ (cue('scene:s1.end') + 0.5)\n",
         ("'scene:s1.end'", "もしかして: s1.end")),
        (head + "pause.until('scene:s1.end')\n", ("もしかして: s1.end",)),
    ]
    for body, words in cases:
        ok, msg = _cue_expect(lambda: _cue_render(body), RuntimeError, words)
        if not ok:
            return ok, msg
    # 今の名前は解ける
    p = _cue_render(head + f"Object(asset({_CUE_DOTS!r})).show(0.5) @ 's1.end'\n")
    if p._anchors.get("s1.start") != 0 or p._anchors.get("s1.end") != 2:
        return False, f"場面のアンカーが違います: {p._anchors}"
    return True, msg


def check_name_scene_and_tag_collide():
    """場面の名前と同じ文脈の名札の葉は同じ名前空間: 重なれば ValueError（どちらが先でも、別のレイヤーでも）"""
    cases = [
        (("with scene('s', 2):\n"
          f"    Object(asset({_CUE_IMG!r})).time(1)\n"
          f"Object(asset({_CUE_DOTS!r})).time(1).tag('s')\n",), ("名札 's'", "scene('s')", "tag('s')")),
        ((f"Object(asset({_CUE_DOTS!r})).time(1).tag('s')\n"
          "with scene('s', 2):\n"
          f"    Object(asset({_CUE_IMG!r})).time(1)\n",), ("名札 's'", "scene('s')", "tag('s')")),
        (("with scene('s', 2):\n"
          f"    Object(asset({_CUE_IMG!r})).time(1)\n",
          f"Object(asset({_CUE_DOTS!r})).time(1).tag('s')\n"), ("名札 's'", "既に")),
    ]
    for layers, words in cases:
        ok, msg = _cue_expect(lambda: _tag_layers_render(*layers), ValueError, words)
        if not ok:
            return ok, msg
    return True, msg


ALL_TESTS += [
    ("time の name 引数は TypeError", check_name_time_name_is_typeerror),
    ("until の offset は TypeError", check_name_until_offset_is_typeerror),
    ("古い scene: のアンカーは候補つきの RuntimeError", check_name_old_scene_anchor_is_runtimeerror),
    ("場面の名前と名札の葉の重複は ValueError", check_name_scene_and_tag_collide),
]


ALL_TESTS += [
    ("名札の名前の決まり", check_tag_name_rules),
    ("場面の名前も名札の段の決まり", check_tag_scene_name_rules),
    ("同じ文脈の名札の重複は ValueError", check_tag_duplicate_in_context_is_valueerror),
    ("別のレイヤーの名札の重複も ValueError", check_tag_duplicate_across_layers_is_valueerror),
    ("名札の付け替えと info の型", check_tag_retag_and_info_errors),
    ("消費された Object の名札は原因を言う", check_tag_of_consumed_object_says_why),
    ("消費された音声の名札の end は尺が要る", check_tag_consumed_audio_end_needs_duration),
    ("消費された音声の名札を通る循環", check_tag_consumed_audio_cycle_is_runtimeerror),
    ("part のエラー", check_part_errors),
]


# --- p.audit() の設定（audit M1。configure(audit=)）---------------------------

def check_audit_configure_unknown_key():
    """configure(audit=) の不明なキー → ValueError（使えるキーを示す）"""
    return _expect_raise(lambda: Project().configure(audit={"safe_inset": 0.05}), ValueError,
                         ("audit", "safe_inset", "levels", "min_show", "unread_cps",
                          "unread_min_chars", "text_gap"))


def check_audit_configure_unknown_code():
    """levels の不明な code → ValueError（使える code を示す）"""
    return _expect_raise(
        lambda: Project().configure(audit={"levels": {"text-too-briefs": "off"}}),
        ValueError, ("text-too-briefs", "text-too-brief"))


def check_audit_configure_bad_level():
    """levels の値が 'warning' / 'info' / 'off' 以外 → ValueError"""
    return _expect_raise(
        lambda: Project().configure(audit={"levels": {"bgm-loop": "error"}}),
        ValueError, ("bgm-loop", "'warning' / 'info' / 'off'"))


def check_audit_configure_bad_min_show():
    """min_show が正の有限数でない → ValueError"""
    for bad in (0, -1.0, float("nan"), float("inf"), True, "1"):
        ok, msg = _expect_raise(
            lambda: Project().configure(audit={"min_show": bad}), ValueError,
            ("min_show", "正の有限数"))
        if not ok:
            return False, f"{bad!r}: {msg}"
    return True, "0・負・NaN・Infinity・bool・文字列を拒否"


def check_audit_configure_bad_unread():
    """unread_cps・unread_min_chars（audit M2）が正の有限数でない → ValueError"""
    for key in ("unread_cps", "unread_min_chars"):
        for bad in (0, -8, float("nan"), float("inf"), False, "8"):
            ok, msg = _expect_raise(
                lambda: Project().configure(audit={key: bad}), ValueError,
                (key, "正の有限数"))
            if not ok:
                return False, f"{key}={bad!r}: {msg}"
    return True, "unread_cps・unread_min_chars の 0・負・NaN・Infinity・bool・文字列を拒否"


def check_audit_configure_bad_text_gap():
    """text_gap（audit M3）が正の有限数でない → ValueError"""
    for bad in (0, -12, float("nan"), float("inf"), True, "12"):
        ok, msg = _expect_raise(
            lambda: Project().configure(audit={"text_gap": bad}), ValueError,
            ("text_gap", "正の有限数"))
        if not ok:
            return False, f"{bad!r}: {msg}"
    return True, "0・負・NaN・Infinity・bool・文字列を拒否"


def check_audit_configure_not_dict():
    """audit= が dict でも None でもない → ValueError（形の例を示す）"""
    return _expect_raise(lambda: Project().configure(audit=["off"]), ValueError,
                         ("dict か None", "levels"))


ALL_TESTS += [
    ("audit 設定の不明なキー", check_audit_configure_unknown_key),
    ("audit 設定の不明な code", check_audit_configure_unknown_code),
    ("audit 設定の不正な重さ", check_audit_configure_bad_level),
    ("audit 設定の不正な min_show", check_audit_configure_bad_min_show),
    ("audit 設定の不正な unread_cps・unread_min_chars", check_audit_configure_bad_unread),
    ("audit 設定の不正な text_gap", check_audit_configure_bad_text_gap),
    ("audit 設定が dict でない", check_audit_configure_not_dict),
]


# --- カメラつきの場面（scene の size・zoom・screen。scene M1）---------------------

_CAM_IMG = "asset('images/shape_badge.png')"


def _expect_camera_render_raise(name, body, exc, must_contain):
    """本文のレイヤー1つの Project を dry_run して exc を期待する（レイヤーは消す）"""
    tmp = _tmp_file(name)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("from scriptvedit import *\n" + body)
    p = _mk_project()
    p.layer(tmp, priority=0)
    try:
        return _expect_raise(lambda: p.render("_tmp.mp4", dry_run=True), exc, must_contain)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def check_scene_size_errors():
    """scene(size=): 型・0 以下・各辺 8192 超・2000万画素超 → TypeError / ValueError"""
    _mk_project()
    return _expect_each_raises([
        ("size が数1つ", lambda: sv.scene("s", 1, size=1920), TypeError, "size"),
        ("size の小数", lambda: sv.scene("s", 1, size=(1920.5, 1080)), TypeError, "整数"),
        ("size の 0", lambda: sv.scene("s", 1, size=(0, 1080)), ValueError, "1 以上"),
        ("各辺の上限", lambda: sv.scene("s", 1, size=(8193, 100)), ValueError, "8192"),
        ("画素数の上限", lambda: sv.scene("s", 1, size=(8000, 3000)), ValueError, "20000000"),
    ])


def check_camera_zoom_argument_errors():
    """sc.zoom: target・at・land・dur・margin・easing の型と範囲（構築時）"""
    _mk_project()
    sc = sv.scene("s", 3)
    return _expect_each_raises([
        ("target が文字列", lambda: sc.zoom("全体"), TypeError, "target"),
        ("矩形が3つ", lambda: sc.zoom((0, 0, 10)), TypeError, "target"),
        ("x1 ≤ x0（幅と高さの取り違え）", lambda: sc.zoom((100, 0, 50, 10)), ValueError, "x1 > x0"),
        ("矩形に NaN", lambda: sc.zoom((0, 0, float("nan"), 10)), ValueError, "NaN"),
        ("負の at", lambda: sc.zoom(None, -1), ValueError, "at"),
        ("bool の land", lambda: sc.zoom(None, land=True), TypeError, "land"),
        ("負の dur", lambda: sc.zoom(None, 0, dur=-1), ValueError, "dur"),
        ("文字列の dur", lambda: sc.zoom(None, 0, dur="1"), TypeError, "dur"),
        ("負の margin", lambda: sc.zoom(None, 0, margin=-5), ValueError, "margin"),
        ("知らない easing", lambda: sc.zoom(None, 0, easing="ease_wobble"), ValueError, "easing"),
        ("数値の easing", lambda: sc.zoom(None, 0, easing=2), TypeError, "easing"),
    ])


def check_camera_zoom_limit():
    """sc.zoom は1場面 32 個まで（33 個目で ValueError）"""
    _mk_project()
    sc = sv.scene("s", 40)
    for i in range(32):
        sc.zoom(None, i, dur=0.5)
    return _expect_raise(lambda: sc.zoom(None, 33, dur=0.5), ValueError, ("32",))


def check_camera_zoom_overlap():
    """動きどうしの重なり → ValueError（書き出すとき。dry_run でも）"""
    return _expect_camera_render_raise(
        "_tmp_cam_overlap.py",
        "with scene('s', 4, size=(1280, 720)) as sc:\n"
        f"    a = Object({_CAM_IMG}).show(4)\n"
        "    sc.zoom((0, 0, 640, 360), 1, dur=2)\n"
        "    sc.zoom(None, 2, dur=1)\n",
        ValueError, ("重なっています",))


def check_camera_zoom_span_mismatch():
    """at・land・dur の食い違い（dur を既定以外で書いて land − at と違う）→ ValueError"""
    return _expect_camera_render_raise(
        "_tmp_cam_span.py",
        "with scene('s', 4) as sc:\n"
        f"    a = Object({_CAM_IMG}).show(4)\n"
        "    sc.zoom((0, 0, 640, 360), 1, land=2, dur=3)\n",
        ValueError, ("dur",))


def check_camera_zoom_before_scene_head():
    """Cue の at が場面の頭より前 → ValueError"""
    return _expect_camera_render_raise(
        "_tmp_cam_head.py",
        "pause.time(1)\nanchor('mark')\npause.time(1)\n"
        "with scene('s', 4) as sc:\n"
        f"    a = Object({_CAM_IMG}).show(4)\n"
        "    sc.zoom((0, 0, 640, 360), cue('mark'))\n",
        ValueError, ("場面の頭", "より前"))


def check_camera_target_not_member():
    """的の Object が場面のメンバーでない（場面の外・字幕・screen した物）→ ValueError"""
    for body in (
            f"b = Object({_CAM_IMG}).show(4)\n"
            "with scene('s', 4, size=(1280, 720)) as sc:\n"
            f"    a = Object({_CAM_IMG}).show(4)\n"
            "    sc.zoom(b, 1)\n",
            "with scene('s', 4, size=(1280, 720)) as sc:\n"
            f"    a = Object({_CAM_IMG}).show(4)\n"
            "    sc.screen(a)\n"
            "    sc.zoom(a, 1)\n"):
        ok, msg = _expect_camera_render_raise(
            "_tmp_cam_member.py", body, ValueError, ("メンバーではありません",))
        if not ok:
            return False, msg
    return True, msg


def check_camera_target_box_undetermined():
    """的のメンバーの箱が決まらない（式の move・式の scale）→ ValueError（理由つき）"""
    for body, why in (
            ("    a = Object({img}).show(4) <= move(x=lambda u: u, y=0.5)\n", "move"),
            ("    a = Object({img}).show(4) <= scale(lambda u: 1 + u)\n", "scale")):
        ok, msg = _expect_camera_render_raise(
            "_tmp_cam_box.py",
            "with scene('s', 4, size=(1280, 720)) as sc:\n"
            + body.format(img=_CAM_IMG) + "    sc.zoom(a, 1)\n",
            ValueError, ("箱が決まりません", why))
        if not ok:
            return False, msg
    return True, msg


def check_camera_nested_scenes():
    """カメラつきの場面の入れ子 → ValueError"""
    return _expect_camera_render_raise(
        "_tmp_cam_nest.py",
        "with scene('outer', 4, size=(1280, 720)):\n"
        "    with scene('inner', 4, size=(1280, 720)):\n"
        f"        a = Object({_CAM_IMG}).show(4)\n",
        ValueError, ("入れ子",))


def check_camera_blend_mode_member():
    """blend_mode のメンバー → ValueError（screen で固定するよう案内）"""
    return _expect_camera_render_raise(
        "_tmp_cam_blend.py",
        "with scene('s', 4, size=(1280, 720)) as sc:\n"
        f"    a = Object({_CAM_IMG}).show(4) <= blend_mode('screen')\n",
        ValueError, ("blend_mode", "screen"))


def check_camera_outside_object_between_members():
    """with の外の物（別のレイヤー）がメンバーの重なり順の間に入る → ValueError"""
    tmp_a = _tmp_file("_tmp_cam_order_a.py")
    tmp_b = _tmp_file("_tmp_cam_order_b.py")
    with open(tmp_a, "w", encoding="utf-8") as f:
        f.write("from scriptvedit import *\n"
                "with scene('s', 4, size=(1280, 720)) as sc:\n"
                f"    a = Object({_CAM_IMG}).show(4)\n"
                f"    b = Object({_CAM_IMG}).show(4)\n"
                "    b.priority = 2\n"
                "    b._priority_override = 2\n")
    with open(tmp_b, "w", encoding="utf-8") as f:
        f.write("from scriptvedit import *\n"
                f"c = Object({_CAM_IMG}).show(4)\n")
    p = _mk_project()
    p.layer(tmp_a, priority=0)
    p.layer(tmp_b, priority=1)
    try:
        return _expect_raise(lambda: p.render("_tmp.mp4", dry_run=True), ValueError,
                             ("場面の外の物", "間"))
    finally:
        for t in (tmp_a, tmp_b):
            if os.path.exists(t):
                os.unlink(t)


def check_camera_screen_errors():
    """sc.screen: Object でない・場面の外の物・world ≠ 画面で compute 済み → TypeError / ValueError"""
    _mk_project()
    outside = Object(asset("images/shape_badge.png"))
    with sv.scene("s", 3, size=(1280, 720)) as sc:
        inner = Object(asset("images/shape_badge.png"))
        inner._compute_canvas = (1280, 720)   # world の寸法で焼いた印（compute の実行は省く）
    return _expect_each_raises([
        ("Object でない", lambda: sc.screen("dots.png"), TypeError, "Object"),
        ("場面の外の物", lambda: sc.screen(outside), ValueError, "with の中"),
        ("world ≠ 画面で compute 済み", lambda: sc.screen(inner), ValueError, "compute"),
    ])


def check_camera_screen_on_errors():
    """sc.screen(obj, on=…, anchor=…): on の形・anchor の語彙・on の無い anchor・drawtext 系・move / shake
    → TypeError / ValueError（構築時。scene M3）"""
    _mk_project()
    with sv.scene("s", 3, size=(1280, 720)) as sc:
        band = Object(asset("images/shape_badge.png"))
        pin = Object(asset("images/shape_dots.png"))
        moved = Object(asset("images/shape_dots.png")) <= move(x=0.2, y=0.2)
        shaken = Object(asset("images/shape_dots.png")) <= shake()
        cap = text("札", size=40)
    return _expect_each_raises([
        ("on が数1つ", lambda: sc.screen(pin, on=3), TypeError, "on"),
        ("on が3つの数", lambda: sc.screen(pin, on=(1, 2, 3)), TypeError, "(x, y)"),
        ("on の点が NaN", lambda: sc.screen(pin, on=(float("nan"), 2)), ValueError, "NaN"),
        ("メンバーの点が数1つ", lambda: sc.screen(pin, on=(band, 5)), TypeError, "(x, y)"),
        ("知らない anchor", lambda: sc.screen(pin, on=(1, 2), anchor="centre"), ValueError, "anchor"),
        ("on の無い anchor", lambda: sc.screen(pin, anchor="topleft"), ValueError, "on と一緒"),
        ("drawtext 系", lambda: sc.screen(cap, on=(1, 2)), ValueError, "text_image"),
        ("move つき", lambda: sc.screen(moved, on=(1, 2)), ValueError, "move"),
        ("shake つき", lambda: sc.screen(shaken, on=(1, 2)), ValueError, "shake"),
    ])


def check_camera_screen_on_render_errors():
    """screen(on=) を解くとき: on のメンバーが場面のメンバーでない・メンバーの点を写せない・後から move →
    ValueError（dry_run でも。scene M3）"""
    for body, words in (
            ("    a = Object({img}).show(4)\n"
             "    b = Object({img}).show(4)\n"
             "    sc.screen(b)\n"
             "    p = Object({img}).show(4)\n"
             "    sc.screen(p, on=(b, (10, 10)))\n", ("メンバーではありません",)),
            ("    a = Object({img}).show(4) <= outline(4, 'white')\n"
             "    p = Object({img}).show(4)\n"
             "    sc.screen(p, on=(a, (10, 10)))\n", ("写せません", "outline")),
            ("    p = Object({img}).show(4)\n"
             "    sc.screen(p, on=(100, 100))\n"
             "    p <= move(x=0.5, y=0.5)\n", ("move",))):
        ok, msg = _expect_camera_render_raise(
            "_tmp_cam_screen_on.py",
            "with scene('s', 4, size=(1280, 720)) as sc:\n" + body.format(img=_CAM_IMG),
            ValueError, words)
        if not ok:
            return False, msg
    return True, msg


def check_camera_tilt_errors():
    """sc.zoom(tilt=): 形（2つの数）・NaN・45 度超 → TypeError / ValueError（構築時。scene M6）"""
    _mk_project()
    sc = sv.scene("s", 3)
    return _expect_each_raises([
        ("tilt が数1つ", lambda: sc.zoom(None, tilt=10), TypeError, "(yaw, pitch)"),
        ("tilt が3つの数", lambda: sc.zoom(None, tilt=(1, 2, 3)), TypeError, "(yaw, pitch)"),
        ("tilt に bool", lambda: sc.zoom(None, tilt=(True, 0)), TypeError, "(yaw, pitch)"),
        ("tilt の NaN", lambda: sc.zoom(None, tilt=(float("nan"), 0)), ValueError, "NaN"),
        ("yaw が 45 度超", lambda: sc.zoom(None, tilt=(45.5, 0)), ValueError, "45"),
        ("pitch が -45 度未満", lambda: sc.zoom(None, tilt=(0, -46)), ValueError, "pitch"),
    ])


def check_camera_tilt_depth_errors():
    """傾き: 画面の4隅の奥行きが中心の 3 倍を超える（縦長の画面の (45, 45)・動いて着く (30, 45)）→
    ValueError（書き出すとき。dry_run でも。scene M6）"""
    for body in (
            "    a = Object({img}).show(2)\n"
            "    sc.zoom(None, 0.5, dur=0, tilt=(45, 45))\n",
            # 動いて着く傾き (30, 45) が超える（縦長の画面では着地の止めだけで約 3.39 倍。
            # 両端は 3 倍以下で途中だけが超える場合の刻みは tests/test_camera_tilt.py の
            # test_depth_limit_checks_inside_of_move が見る）
            "    a = Object({img}).show(2)\n"
            "    sc.zoom(None, 0.2, dur=0, tilt=(30, 30))\n"
            "    sc.zoom(None, 0.5, dur=1, tilt=(30, 45))\n"):
        tmp = _tmp_file("_tmp_cam_tilt_depth.py")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("from scriptvedit import *\nwith scene('s', 2) as sc:\n" + body.format(img=_CAM_IMG))
        p = Project()
        p.configure(width=180, height=320, fps=30, background_color="black")
        p.layer(tmp, priority=0)
        try:
            ok, msg = _expect_raise(lambda: p.render("_tmp.mp4", dry_run=True), ValueError,
                                    ("奥行き", "3 倍"))
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        if not ok:
            return False, msg
    return True, msg



def check_camera_tilt_screen_on_behind():
    """傾き: screen(on=) の点が傾いたカメラの後ろにある → どの場面・どの物かを名乗る ValueError
    （scene M6。書き出すとき。dry_run でも）"""
    tmp = _tmp_file("_tmp_cam_tilt_behind.py")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("from scriptvedit import *\n"
                "with scene('s', 2, size=(4000, 180)) as sc:\n"
                f"    a = Object({_CAM_IMG}).show(2)\n"
                f"    m = Object({_CAM_IMG}).show(1)\n"
                "    sc.screen(m, on=(10, 90))\n"
                "    sc.zoom((3800, 40, 3960, 130), 0, dur=0, tilt=(45, 0))\n")
    p = Project()
    p.configure(width=320, height=180, fps=30, background_color="black")
    p.layer(tmp, priority=0)
    try:
        return _expect_raise(lambda: p.render("_tmp.mp4", dry_run=True), ValueError,
                             ("scene 's'.screen", "後ろ"))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def check_ken_burns_removed():
    """ken_burns は消した（scene M3）: import は ImportError、レイヤーの中の呼び出しは sc.zoom を案内する
    NameError（古い書き方を受ける口は作らない）"""
    try:
        from scriptvedit import ken_burns  # noqa: F401
        return False, "from scriptvedit import ken_burns が通りました"
    except ImportError:
        pass
    if "ken_burns" in sv.__all__:
        return False, "__all__ に ken_burns が残っています"
    from scriptvedit.state import _BAKEABLE_EFFECTS
    from scriptvedit.filters.video import _FX_BUILDERS
    if "ken_burns" in _BAKEABLE_EFFECTS or "ken_burns" in _FX_BUILDERS:
        return False, "_BAKEABLE_EFFECTS か _FX_BUILDERS に ken_burns が残っています"
    return _expect_camera_render_raise(
        "_tmp_ken_burns.py",
        f"img = Object({_CAM_IMG}).time(3) <= ken_burns((0, 0, 80, 45), (20, 15, 40, 22))\n",
        NameError, ("ken_burns", "sc.zoom", "dur=0"))


def check_camera_move_cue_cycle():
    """動きの Cue の循環: mv.end に置いた物の頭を、その動きの at に使う → RuntimeError（循環）"""
    return _expect_camera_render_raise(
        "_tmp_cam_cue_cycle.py",
        "with scene('s', 4, size=(1280, 720)) as sc:\n"
        f"    a = Object({_CAM_IMG}).show(4)\n"
        f"    lab = Object({_CAM_IMG}).show(1)\n"
        "    mv = sc.zoom((0, 0, 640, 360), at=lab.start, dur=1)\n"
        "    lab @ mv.end\n",
        RuntimeError, ("循環",))


def check_camera_move_cue_cycle_via_anchor():
    """動きの Cue の循環（名前を通る）: anchor('k', at=mv.end) の mv が cue('k') から動く → RuntimeError"""
    return _expect_camera_render_raise(
        "_tmp_cam_cue_cycle_anchor.py",
        "with scene('s', 4, size=(1280, 720)) as sc:\n"
        f"    a = Object({_CAM_IMG}).show(4)\n"
        "    mv = sc.zoom((0, 0, 640, 360), at=cue('k') + 0.5, dur=1)\n"
        "    anchor('k', at=mv.end)\n",
        RuntimeError, ("循環",))


def check_camera_move_cue_is_not_a_number():
    """動きの Cue は秒ではない（float は TypeError）。持ち主の違う Cue との差は ValueError"""
    _mk_project()
    with sv.scene("s", 4, size=(1280, 720)) as sc:
        a = Object(asset("images/shape_badge.png")).show(4)
        mv = sc.zoom(None, at=1, dur=2)
        mv2 = sc.zoom(None, at=a.start + 3.5, dur=0.5)
    return _expect_each_raises([
        ("float(mv.end)", lambda: float(mv.end), TypeError, "Cue"),
        ("mv.end と比べる", lambda: mv.end < 3, TypeError, "比べられません"),
        ("持ち主の違う差", lambda: mv2.start - mv.end, ValueError, "持ち主"),
    ])


ALL_TESTS += [
    ("scene の size の型と上限", check_scene_size_errors),
    ("camera zoom 引数エラー", check_camera_zoom_argument_errors),
    ("camera zoom は32個まで", check_camera_zoom_limit),
    ("camera zoom の重なり", check_camera_zoom_overlap),
    ("camera zoom の at・land・dur の食い違い", check_camera_zoom_span_mismatch),
    ("camera zoom が場面の頭より前", check_camera_zoom_before_scene_head),
    ("camera 的がメンバーでない", check_camera_target_not_member),
    ("camera 的の箱が決まらない", check_camera_target_box_undetermined),
    ("camera 場面の入れ子", check_camera_nested_scenes),
    ("camera blend_mode のメンバー", check_camera_blend_mode_member),
    ("camera 場面の外の物がメンバーの間", check_camera_outside_object_between_members),
    ("camera screen の引数エラー", check_camera_screen_errors),
    ("camera 動きの Cue の循環", check_camera_move_cue_cycle),
    ("camera 動きの Cue の循環（名前を通る）", check_camera_move_cue_cycle_via_anchor),
    ("camera 動きの Cue は秒ではない", check_camera_move_cue_is_not_a_number),
    ("camera screen(on=) の引数", check_camera_screen_on_errors),
    ("camera screen(on=) を解くときのエラー", check_camera_screen_on_render_errors),
    ("ken_burns は消した（sc.zoom を案内）", check_ken_burns_removed),
    ("camera tilt の引数", check_camera_tilt_errors),
    ("camera tilt の奥行きの上限", check_camera_tilt_depth_errors),
    ("camera tilt の screen(on=) の点がカメラの後ろ", check_camera_tilt_screen_on_behind),
]


# --- smallfigs M2: framed_text（枠つきの字）の引数エラー ---

def check_framed_text_argument_errors():
    """framed_text: lines の選択肢・line_width（1〜64 の整数）・gap（0 以上の整数か組）・
    draw / fade（負・3600 超）・線の色 → ValueError。字の書式の知らない引数 → TypeError"""
    pytest.importorskip("numpy", reason="numpy が無い環境")
    pytest.importorskip("cv2", reason="opencv-python（numpy と一緒に入る図の依存）が無い環境")
    pytest.importorskip("PIL", reason="Pillow が無い環境")
    p = _mk_project()
    p._dry_run = True
    ft = sv.framed_text
    return _expect_each_raises([
        ("lines の選択肢", lambda: ft("A", lines="frame"), ValueError, "lines"),
        ("line_width 0", lambda: ft("A", line_width=0), ValueError, "line_width"),
        ("line_width 65", lambda: ft("A", line_width=65), ValueError, "line_width"),
        ("line_width 小数", lambda: ft("A", line_width=2.5), ValueError, "line_width"),
        ("line_width bool", lambda: ft("A", line_width=True), ValueError, "line_width"),
        ("gap 負", lambda: ft("A", gap=-1), ValueError, "gap"),
        ("gap 3つ", lambda: ft("A", gap=(1, 2, 3)), ValueError, "gap"),
        ("gap 小数", lambda: ft("A", gap=(1.5, 2)), ValueError, "gap"),
        ("draw 負", lambda: ft("A", draw=-0.1), ValueError, "draw"),
        ("fade 負", lambda: ft("A", fade=-1), ValueError, "fade"),
        ("draw が長すぎる", lambda: ft("A", draw=4000), ValueError, "draw"),
        ("線の色", lambda: ft("A", line_color="nosuchcolor"), ValueError, "nosuchcolor"),
        ("字の書式の誤記", lambda: ft("A", colour="red"), TypeError, "colour"),
    ])

ALL_TESTS += [
    ("framed_text 引数エラー", check_framed_text_argument_errors),
]


# --- smallfigs M3: chart の対数の軸（y_scale='log'）と書式 {ja}・{short} のエラー ---

def check_chart_log_scale_errors():
    """chart(y_scale='log'): 選択肢の誤り・面 / 棒 / ローソク足・0 以下の値（系列・基準線・寄り・y・
    y_ticks）・1e-300〜1e300 の外の値・y_ticks の間隔 → ValueError。{ja}・{short} に数の書式を当てる → ValueError。
    figure.y の 0 以下 → ValueError"""
    pytest.importorskip("numpy", reason="numpy が無い環境")
    pytest.importorskip("cv2", reason="opencv-python（numpy と一緒に入る図の依存）が無い環境")
    pytest.importorskip("PIL", reason="Pillow が無い環境")
    p = _mk_project()
    p._dry_run = True
    ch = sv.chart

    def log():
        return ch(y_scale="log", size=(320, 180), padding=8, label_size=14, tick_size=12)

    def fig_y_zero():
        c = log()
        c.series([(0, 1), (1, 100)], dur=0.5)
        c.build().figure.y(0)

    return _expect_each_raises([
        ("y_scale の選択肢", lambda: ch(y_scale="logarithmic"), ValueError, "y_scale"),
        ("log の面", lambda: log().series([(0, 1), (1, 2)], kind="area"), ValueError, "line / step"),
        ("log の棒", lambda: log().series([(0, 1)], kind="bar"), ValueError, "line / step"),
        ("log のローソク足", lambda: log().series([(0, 1, 2, 0.5, 1)], kind="candle"), ValueError,
         "line / step"),
        ("log の値 0", lambda: log().series([(0, 1), (1, 0)]), ValueError, "正の値"),
        ("log の基準線 負", lambda: log().rule(-1), ValueError, "正の値"),
        ("log の寄り 0", lambda: log().zoom((0, 10), at=0), ValueError, "正の値"),
        ("log の y 0", lambda: ch(y_scale="log", y=(0, 10)), ValueError, "正の値"),
        ("log の y_ticks 間隔", lambda: ch(y_scale="log", y_ticks=10), ValueError, "リスト"),
        ("log の y_ticks 0", lambda: ch(y_scale="log", y_ticks=[0, 10]), ValueError, "正の値"),
        ("log の値 1e301", lambda: log().series([(0, 1), (1, 1e301)]), ValueError, "1e300 以下"),
        ("log の y の上端 1e301", lambda: ch(y_scale="log", y=(1, 1e301)), ValueError, "1e300 以下"),
        ("log の寄りの上端 1e301", lambda: log().zoom((1, 1e301), at=0), ValueError, "1e300 以下"),
        ("log の値 1e-301", lambda: log().series([(0, 1e-301), (1, 1)]), ValueError, "1e-300 以上"),
        ("{ja} に数の書式", lambda: ch(y_format="{ja:.1f}"), ValueError, "y_format"),
        ("{short} に数の書式", lambda: ch().series([(0, 1)], readout="{short:d}"), ValueError,
         "readout"),
        ("log の figure.y 0", fig_y_zero, ValueError, "正の値"),
    ])

ALL_TESTS += [
    ("chart 対数の軸・{ja}・{short} のエラー", check_chart_log_scale_errors),
]



# --- map M1: geomap（地図）と framekit.place_callouts の引数エラー ---

def _geomap_shapes_file():
    """geomap のエラーケース用の小さな GeoJSON（一時フォルダに書く）"""
    import json
    import tempfile
    d = tempfile.mkdtemp(prefix="sv_geomap_err_")
    path = os.path.join(d, "shapes.geojson")
    feats = [{"type": "Feature", "properties": {"code": c},
              "geometry": {"type": "Polygon", "coordinates": [[[w, 34], [w + 1, 34], [w + 1, 35],
                                                               [w, 35], [w, 34]]]}}
             for c, w in (("AAA", 134), ("BBB", 136))]
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": feats}, f)
    return path


def check_geomap_argument_errors():
    """geomap: view の形・幅 8000km 超・緯度 ±85° 超・basemap の型・size。要素の名前・時刻・
    選択肢・色・点・凡例の誤り → ValueError（型違いは TypeError、無いファイルは FileNotFoundError）"""
    pytest.importorskip("numpy", reason="numpy が無い環境")
    pytest.importorskip("cv2", reason="opencv-python（numpy と一緒に入る図の依存）が無い環境")
    pytest.importorskip("PIL", reason="Pillow が無い環境")
    p = _mk_project()
    p._dry_run = True
    gm = sv.geomap
    shp = _geomap_shapes_file()
    try:
        return _check_geomap_argument_errors(gm, shp)
    finally:
        shutil.rmtree(os.path.dirname(shp), ignore_errors=True)


def _check_geomap_argument_errors(gm, shp):
    def m():
        return gm(((35.0, 135.0), 1000), size=(320, 180), basemap=False)
    return _expect_each_raises([
        ("view の形", lambda: gm((35, 135)), ValueError, "view"),
        ("view の幅が広すぎる", lambda: gm(((35.0, 135.0), 9000)), ValueError, "8000"),
        ("範囲が広すぎる", lambda: gm((-60, -170, 80, 170)), ValueError, "広すぎ"),
        ("view の緯度", lambda: gm((30, 128, 89, 146)), ValueError, "北"),
        ("view の南北が逆", lambda: gm((46, 128, 30, 146)), ValueError, "南"),
        ("中心の緯度", lambda: gm(((88.0, 0.0), 500)), ValueError, "85"),
        ("basemap の型", lambda: gm(((35.0, 135.0), 500), basemap=1), ValueError, "basemap"),
        ("basemap が無い", lambda: gm(((35.0, 135.0), 500), basemap="nope.geojson"),
         FileNotFoundError, "basemap"),
        ("size", lambda: gm(((35.0, 135.0), 500), size=(8, 8)), ValueError, "size"),
        ("shapes の前の region", lambda: m().region("AAA", color="fg"), ValueError, "shapes"),
        ("shapes の key", lambda: m().shapes(shp, key="cod"), ValueError, "code"),
        ("shapes のファイル", lambda: m().shapes("nope.geojson", key="code"),
         FileNotFoundError, "path"),
        ("region の名前", lambda: m().shapes(shp, key="code").region("AAB", color="fg"),
         ValueError, "AAA"),
        ("region の色", lambda: m().shapes(shp, key="code").region("AAA", color="nosuchcolor"),
         ValueError, "nosuchcolor"),
        ("region の at 負", lambda: m().shapes(shp, key="code").region("AAA", at=-1, color="fg"),
         ValueError, "at"),
        ("region に Cue の名前", lambda: m().shapes(shp, key="code").region("AAA", at="x.start",
                                                                           color="fg"),
         ValueError, "at"),
        ("消す塗りに凡例", lambda: m().shapes(shp, key="code").region("AAA", color=None,
                                                                      legend="L"),
         ValueError, "legend"),
        ("route の点が1つ", lambda: m().route([(35, 135)]), ValueError, "pts"),
        ("route の緯度", lambda: m().route([(95, 135), (35, 136)]), ValueError, "緯度"),
        ("route の draw", lambda: m().route([(35, 135), (35, 136)], draw="wipe"), ValueError,
         "draw"),
        ("route の head", lambda: m().route([(35, 135), (35, 136)], head=0.5), ValueError, "head"),
        ("route の dur 負", lambda: m().route([(35, 135), (35, 136)], dur=-1), ValueError, "dur"),
        ("label の空の字", lambda: m().label((35, 135), "  "), ValueError, "text"),
        ("label の改行", lambda: m().label((35, 135), "A\nB"), ValueError, "1行"),
        ("label の until", lambda: m().label((35, 135), "A", at=2, until=1), ValueError, "until"),
        ("legend の隅", lambda: m().legend("center"), ValueError, "corner"),
        ("legend を2回", lambda: m().legend().legend(), ValueError, "1回"),
        ("凡例の行が無い", lambda: m().legend().build(), ValueError, "legend"),
        ("build の duration", lambda: m().build(duration=0), ValueError, "duration"),
        ("figure.xy の座標", lambda: m().build().figure.xy((100, 0)), ValueError, "緯度"),
    ])


def check_geomap_zoom_errors():
    """geomap.zoom: view の形・幅 8000km 超・at と land の両方が無い時の既定・dur の食い違い・
    land − dur が負・区間の重なり・イージングの名前・Cue の名前 → ValueError（型違いは TypeError）。
    globe.figure.frame: plate の地図・幅km と aspect が 0 以下 → ValueError"""
    pytest.importorskip("numpy", reason="numpy が無い環境")
    pytest.importorskip("cv2", reason="opencv-python（numpy と一緒に入る図の依存）が無い環境")
    pytest.importorskip("PIL", reason="Pillow が無い環境")
    p = _mk_project()
    p._dry_run = True
    gm = sv.geomap

    def m():
        return gm(((35.0, 135.0), 1000), size=(320, 180), basemap=False)
    E = (34.0, 134.0, 36.0, 136.0)
    return _expect_each_raises([
        ("zoom の view の形", lambda: m().zoom((35, 135)), ValueError, "view"),
        ("zoom の幅が広すぎる", lambda: m().zoom(((35.0, 135.0), 9000)), ValueError, "8000"),
        ("zoom の dur が食い違う", lambda: m().zoom(E, at=1, land=3, dur=1.5), ValueError, "dur"),
        ("zoom の land − dur が負", lambda: m().zoom(E, land=0.5, dur=1.0), ValueError, "land"),
        ("zoom の at 負", lambda: m().zoom(E, at=-1), ValueError, "at"),
        ("zoom の dur 負", lambda: m().zoom(E, at=1, dur=-1), ValueError, "dur"),
        ("zoom に Cue の名前", lambda: m().zoom(E, at="x.start"), ValueError, "at"),
        ("zoom の重なり", lambda: m().zoom(E, at=1, dur=2).zoom(((35.0, 135.0), 500), at=2),
         ValueError, "重なって"),
        ("同じ秒のカット", lambda: m().zoom(E, at=1, dur=0).zoom(((35.0, 135.0), 500), at=1, dur=0),
         ValueError, "重なって"),
        ("zoom の easing", lambda: m().zoom(E, at=1, easing="nosuch"), ValueError, "easing"),
        ("zoom の easing の型", lambda: m().zoom(E, at=1, easing=3), TypeError, "easing"),
        ("figure.view_at の t 負", lambda: m().zoom(E, at=1).build().figure.view_at(-1),
         ValueError, "t"),
        ("globe.frame の plate", lambda: sv.globe(size=(400, 200), projection="plate")
         .build().figure.frame(3000), ValueError, "plate"),
        ("globe.frame の幅", lambda: sv.globe(size=200).build().figure.frame(0), ValueError, "幅km"),
        ("globe.frame の aspect", lambda: sv.globe(size=200).build().figure.frame(3000, aspect=0),
         ValueError, "aspect"),
    ])


def check_place_callouts_errors():
    """framekit.place_callouts: 点と札の数の食い違い・点・札・避けるもの・bounds・gap の形 → ValueError"""
    from scriptvedit import framekit as fk
    pc = fk.place_callouts
    return _expect_each_raises([
        ("数の食い違い", lambda: pc([(0, 0)], [], []), ValueError, "数が違います"),
        ("点が NaN", lambda: pc([(0, float("nan"))], [(1, 1)], []), ValueError, "points"),
        ("札の寸法が負", lambda: pc([(0, 0)], [(1, -1)], []), ValueError, "sprites"),
        ("矩形が裏返し", lambda: pc([(0, 0)], [(1, 1)], [(5, 5, 1, 1)]), ValueError, "obstacles"),
        ("折れ線が1点", lambda: pc([(0, 0)], [(1, 1)], [[(1, 1)]]), ValueError, "obstacles"),
        ("bounds の形", lambda: pc([(0, 0)], [(1, 1)], [], (0, 0, 1)), ValueError, "bounds"),
        ("gap が負", lambda: pc([(0, 0)], [(1, 1)], [], gap=-1), ValueError, "gap"),
    ])

ALL_TESTS += [
    ("geomap 引数エラー", check_geomap_argument_errors),
    ("geomap.zoom・globe.figure.frame 引数エラー", check_geomap_zoom_errors),
    ("place_callouts 引数エラー", check_place_callouts_errors),
]


def _timetable_stub(width=320, height=180, fps=10, frames=10, fmt="scriptvedit.timetable/1"):
    return {"format": fmt, "source": {"width": width, "height": height, "fps": fps,
                                      "frames": frames, "window": None},
            "objects": [], "scenes": [], "cues": [], "markers": [], "segments": []}


def check_timetable_concat_errors():
    """wheremap.concat: 表が無い・形式違い・寸法や fps の違う表 → ValueError"""
    from scriptvedit import wheremap
    t = _timetable_stub
    return _expect_each_raises([
        ("表が無い", lambda: wheremap.concat([]), ValueError, "1つもありません"),
        ("形式違い", lambda: wheremap.concat([("a", t(fmt="other/1"))]), ValueError, "形式"),
        ("寸法違い", lambda: wheremap.concat([("a", t()), ("b", t(width=640))]),
         ValueError, "寸法・fps"),
        ("fps 違い", lambda: wheremap.concat([("a", t()), ("b", t(fps=30))]),
         ValueError, "寸法・fps"),
        # 先頭の表も source を読む前に形を確かめる（KeyError で落ちない）
        ("先頭に source が無い", lambda: wheremap.concat([("a", {"format": t()["format"]})]),
         ValueError, "source"),
        ("先頭が dict でない", lambda: wheremap.concat([("a", [])]), ValueError, "形式"),
        ("先頭が形式違い", lambda: wheremap.concat([("a", {"objects": []}), ("b", t())]),
         ValueError, "形式"),
    ])


def check_timetable_needs_layers_resolved():
    """p.timetable(): レイヤーのエラー（未定義のアンカー）は dry_run と同じ例外で止まる"""
    tmpdir = tempfile.mkdtemp()
    try:
        path = os.path.join(tmpdir, "tt_layer.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write("from scriptvedit import *\n"
                    "Object('no_such.png').time(1) @ 'nowhere.end'\n")
        p = _mk_project()
        p.layer(path)
        return _expect_raise(lambda: p.timetable(), RuntimeError, ("nowhere",))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


ALL_TESTS += [
    ("timetable の concat の引数エラー", check_timetable_concat_errors),
    ("timetable はレイヤーのエラーで止まる", check_timetable_needs_layers_resolved),
]


# --- base M4: 段階的な書き出し render(incremental=True)（increment.py） ---

def _increment_project(tmpdir):
    """画像1枚の Project（dry_run だけで使う。160x90・10fps）"""
    path = os.path.join(tmpdir, "inc_layer.py")
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("from scriptvedit import *\n"
                "with scene('a'):\n"
                "    Object('assets/images/shape_dots.png').time(2)\n")
    p = Project()
    p.configure(width=160, height=90, fps=10)
    p.layer(path)
    return p


def check_increment_rejects_options():
    """render(incremental=True): start / end・parallel・video_segments・alpha・.mp4 以外の出力 → ValueError
    （レイヤーを実行する前に止める）"""
    tmpdir = tempfile.mkdtemp()
    try:
        seg = os.path.join(tmpdir, "seg.mp4")
        with open(seg, "wb"):
            pass
        out = os.path.join(tmpdir, "o.mp4")
        cases = [
            (dict(start=0, end=1), out, ("start / end",)),
            (dict(end=1), out, ("start / end",)),
            (dict(parallel=2), out, ("parallel",)),
            (dict(video_segments=[seg]), out, ("video_segments",)),
            (dict(alpha=True), out, ("alpha",)),
            (dict(), os.path.join(tmpdir, "o.webm"), ("h264", ".mp4")),
            (dict(), os.path.join(tmpdir, "o.mov"), ("h264", ".mp4")),
            (dict(), os.path.join(tmpdir, "o.gif"), ("h264", ".mp4")),
        ]
        for kwargs, path, words in cases:
            p = _increment_project(tmpdir)
            ok, msg = _expect_raise(
                lambda: p.render(path, dry_run=True, incremental=True, **kwargs),
                ValueError, ("incremental",) + words)
            if not ok:
                return False, f"{kwargs} {path}: {msg}"
        return True, "併用できない引数と .mp4 以外の出力を全部拒否"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
        activate(None)


def check_increment_requires_bool():
    """render(incremental=…) は True / False だけ（1・'yes' は TypeError）"""
    tmpdir = tempfile.mkdtemp()
    try:
        for bad in (1, "yes", None):
            p = _increment_project(tmpdir)
            ok, msg = _expect_raise(
                lambda: p.render(os.path.join(tmpdir, "o.mp4"), dry_run=True, incremental=bad),
                TypeError, ("incremental",))
            if not ok:
                return False, f"{bad!r}: {msg}"
        return True, "True / False 以外を拒否"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
        activate(None)


ALL_TESTS += [
    ("incremental 併用できない引数・出力の拒否", check_increment_rejects_options),
    ("incremental は bool だけ", check_increment_requires_bool),
]


# --- audio M3: 音の実測 p.audit(source=) のエラー ---

def _audio_measure_dir():
    """音の実測の check の作業フォルダ（cwd を移す。__cache__ は cwd 相対）"""
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg / ffprobe が無い環境")
    return tempfile.mkdtemp(prefix="sv_audio_measure_")


def _audio_measure_noise(path, seconds, seed):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", f"anoisesrc=d={seconds}:c=pink:a=0.2:seed={seed}",
                    "-ac", "2", "-ar", "48000", path], check=True)
    return path.replace("\\", "/")


def check_audit_source_missing():
    """p.audit(source=): source が無い → FileNotFoundError"""
    tmpdir = _audio_measure_dir()
    cwd = os.getcwd()
    try:
        os.chdir(tmpdir)
        return _expect_raise(lambda: Project().audit(source="no_such_out.mp4", quiet=True),
                             FileNotFoundError, ("source", "no_such_out.mp4"))
    finally:
        os.chdir(cwd)
        shutil.rmtree(tmpdir, ignore_errors=True)
        activate(None)


def check_audit_source_without_audio():
    """p.audit(source=): source に音声ストリームが無い → ValueError"""
    tmpdir = _audio_measure_dir()
    cwd = os.getcwd()
    try:
        os.chdir(tmpdir)
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                        "-i", "color=c=black:s=32x32:d=1:r=10", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "silent.mp4"], check=True)
        return _expect_raise(lambda: Project().audit(source="silent.mp4", quiet=True),
                             ValueError, ("source", "音声ストリーム"))
    finally:
        os.chdir(cwd)
        shutil.rmtree(tmpdir, ignore_errors=True)
        activate(None)


def check_audit_source_stem_inputs_missing():
    """p.audit(source=): 系列の測定の入力（render で作る生成物）が無い → RuntimeError（先に render）"""
    tmpdir = _audio_measure_dir()
    cwd = os.getcwd()
    try:
        os.chdir(tmpdir)
        voice = _audio_measure_noise(os.path.join(tmpdir, "voice.wav"), 8, 1)
        a = _audio_measure_noise(os.path.join(tmpdir, "a.wav"), 4, 2)
        b = _audio_measure_noise(os.path.join(tmpdir, "b.wav"), 4, 3)
        with open(os.path.join(tmpdir, "v.py"), "w", encoding="utf-8") as f:
            f.write(f"from scriptvedit import *\nv = Object('{voice}')\nv.time(8)\n")
        with open(os.path.join(tmpdir, "b.py"), "w", encoding="utf-8") as f:
            f.write("from scriptvedit import *\n"
                    f"bgm = audio_sequence('{a}', '{b}', crossfade=0.5) <= loop()\n"
                    "bgm.time(8)\n")
        p = _mk_project()
        p.layer(os.path.join(tmpdir, "v.py"), priority=0)
        p.layer(os.path.join(tmpdir, "b.py"), priority=1)
        p.render("out.mp4", dry_run=True)
        return _expect_raise(lambda: p.audit(source=voice, quiet=True),
                             RuntimeError, ("系列の測定の入力", "先に p.render"))
    finally:
        os.chdir(cwd)
        shutil.rmtree(tmpdir, ignore_errors=True)
        activate(None)


ALL_TESTS += [
    ("audit(source=) source が無い", check_audit_source_missing),
    ("audit(source=) source に音声が無い", check_audit_source_without_audio),
    ("audit(source=) 系列の入力が無い", check_audit_source_stem_inputs_missing),
]


# --- map M4: blender()（script で組む Blender のシーン）と puppet_clip の口 ---

def _blender_tiny_png(path):
    import struct
    import zlib

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress((b"\0" + bytes((1, 2, 3, 255)) * 4) * 4))
                + chunk(b"IEND", b""))


def check_blender_argument_errors():
    """blender(): script・duration・samples・seed・alpha・args の型と範囲（Blender を探す前に止める）"""
    tmpdir = tempfile.mkdtemp()
    try:
        script = os.path.join(tmpdir, "scene.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write("def build(scene, args, data):\n    pass\n")
        cases = [
            (dict(script=os.path.join(tmpdir, "missing.py"), duration=1), FileNotFoundError, ("script",)),
            (dict(script=3, duration=1), TypeError, ("script",)),
            (dict(script=script), TypeError, ("duration",)),
        ]
        for bad in (0, -1, float("nan"), float("inf"), True, "1"):
            cases.append((dict(script=script, duration=bad), ValueError, ("duration",)))
        for bad in (0, 4097, 1.5, True):
            cases.append((dict(script=script, duration=1, samples=bad), ValueError, ("samples",)))
        for bad in (-1, 2147483648, False):
            cases.append((dict(script=script, duration=1, seed=bad), ValueError, ("seed",)))
        for bad in (1, "yes", None):
            cases.append((dict(script=script, duration=1, alpha=bad), ValueError, ("alpha",)))
        for bad in ([1], "x", {"a": float("nan")}, {1: 2}, {"f": object()}):
            cases.append((dict(script=script, duration=1, args=bad), ValueError, ("args",)))
        with patch.dict(os.environ, {"SCRIPTVEDIT_BLENDER": os.path.join(tmpdir, "no-blender")}):
            for kwargs, exc, words in cases:
                ok, msg = _expect_raise(lambda: sv.blender(**kwargs), exc, words)
                if not ok:
                    return False, f"{kwargs}: {msg}"
        return True, "script・duration・samples・seed・alpha・args の誤りを拒否"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
        activate(None)


def check_blender_data_errors():
    """blender(data=): 並びでない・無いファイル・型違い・op 付きの Object・画像でも生成物でもない Object"""
    tmpdir = tempfile.mkdtemp()
    try:
        script = os.path.join(tmpdir, "scene.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write("def build(scene, args, data):\n    pass\n")
        img = os.path.join(tmpdir, "img.png")
        _blender_tiny_png(img)
        p = Project()
        p._mode = "plan"
        with_op = Object(img) <= fade(0.5)
        cases = [
            (img, ValueError, ("data", "並び")),
            (Object(img), ValueError, ("data", "並び")),
            ([os.path.join(tmpdir, "missing.bin")], FileNotFoundError, ("data[0]",)),
            ([img, 3], TypeError, ("data[1]",)),
            ([with_op], ValueError, ("data[0]", "Effect")),
            ([text("x")], ValueError, ("data[0]", "text")),
        ]
        with patch.dict(os.environ, {"SCRIPTVEDIT_BLENDER": os.path.join(tmpdir, "no-blender")}):
            for data, exc, words in cases:
                ok, msg = _expect_raise(lambda: sv.blender(script, duration=1, data=data), exc, words)
                if not ok:
                    return False, f"{data!r}: {msg}"
            # __cache__ の生成物のパスは構築時に実在を求めない
            sv.blender(script, duration=1, data=[os.path.join("__cache__", "artifacts", "x.png")])
        return True, "data の誤りを拒否"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
        activate(None)


def check_blender_puppet_removed_arguments():
    """puppet_clip の blender= / renderer_id= は消した（TypeError。実行ファイルは SCRIPTVEDIT_BLENDER → PATH）"""
    rig = {"schema": 1, "canvas": [16, 16], "nodes": [{"id": "root"}]}
    for kwargs in ({"blender": "blender"}, {"renderer_id": "x"}):
        ok, msg = _expect_raise(lambda: sv.puppet_clip(rig, duration=1, **kwargs), TypeError,
                                (next(iter(kwargs)),))
        if not ok:
            return False, f"{kwargs}: {msg}"
    return True, "消した引数は TypeError"


ALL_TESTS += [
    ("blender 引数エラー", check_blender_argument_errors),
    ("blender data の誤り", check_blender_data_errors),
    ("puppet_clip の blender=・renderer_id= は消した", check_blender_puppet_removed_arguments),
]

@pytest.mark.parametrize("name,check", ALL_TESTS, ids=[n for n, _ in ALL_TESTS])
def test_error_case(name, check):
    """各エラーケースを pytest 経由で検証する（失敗時はメッセージを表示）

    check が pytest.skip() を投げた場合はそのまま skip になる（依存不在を隠さない）。
    日本語フォントが1つも無い最小環境では text 系 check が FileNotFoundError に
    なるため、これも正直に skip する（CLAUDE.md の方針。CI の Linux では
    fonts-noto-cjk を導入して実際に走らせる）。
    """
    try:
        ok, msg = check()
    except FileNotFoundError as e:
        if "フォント" in str(e):
            pytest.skip(f"日本語フォントが無い環境: {str(e).splitlines()[0]}")
        raise
    assert ok, f"{name}: {msg}"


def test_all_checks_are_registered():
    """定義済みの check_* が全て ALL_TESTS に登録されていること（重複なし）

    登録し忘れると「テストを書いたのに一度も実行されない」状態になり、差分上は
    テストを追加したように見えてしまう（監査項目23-4）。逆に、削除した関数が
    登録に残っていないことも同時に見る。
    """
    with open(os.path.abspath(__file__), encoding="utf-8") as f:
        source = f.read()
    defined = set(re.findall(r"^def (check_\w+)", source, re.M))
    registered = [fn.__name__ for _, fn in ALL_TESTS]
    duplicated = sorted({n for n in registered if registered.count(n) > 1})
    assert not duplicated, f"ALL_TESTS に重複登録があります: {duplicated}"
    missing = sorted(defined - set(registered))
    assert not missing, (
        f"ALL_TESTS へ未登録の check があります（一度も実行されません）: {missing}")
    stale = sorted(set(registered) - defined)
    assert not stale, f"ALL_TESTS に定義の無い名前が残っています: {stale}"


def test_all_check_display_names_are_unique():
    """ALL_TESTS の表示名が一意であること（pytest の id が衝突しない）"""
    names = [n for n, _ in ALL_TESTS]
    duplicated = sorted({n for n in names if names.count(n) > 1})
    assert not duplicated, f"表示名が重複しています: {duplicated}"
