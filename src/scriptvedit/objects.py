# -*- coding: utf-8 -*-

import os
import math as _math
import numbers as _numbers
import builtins as _builtins
import shutil as _shutil

# context は scriptvedit 内 import を持たない葉なので先頭で import できる。
# from_project の型判定（is_project）も context 経由にすることで
# objects → project の辺を落とし、18モジュールの循環を解いている。
from scriptvedit.context import (
    activate, current_project, current_scope, exec_parent, is_project)

# --- scriptvedit 内モジュール（循環しないので先頭で import する）---
from scriptvedit.state import _ARTIFACT_DIR, _BAKE_PIX_FMT, _BAKE_PIXFMT_VER, _CACHE_DIR, _ENGINE_VER, _GEN_COUNTER, _GEN_COUNTER_LOCK, _TERMINAL_FRAME_EFFECTS, _TIME_LIVE_EFFECTS, _detect_media_type, _suggest_hint
from scriptvedit.validate import _require_time, _validate_placement_anchor


class TransformChain:
    """複数のTransformをまとめたチェーン"""
    def __init__(self, transforms):
        self.transforms = list(transforms)

    def __or__(self, other):
        """TransformChain | Transform/TransformChain → TransformChain"""
        if isinstance(other, Transform):
            return TransformChain(self.transforms + [other])
        if isinstance(other, TransformChain):
            return TransformChain(self.transforms + other.transforms)
        return NotImplemented

    def __invert__(self):
        """~(tf1 | tf2 | tf3) → chain内全opに quality='fast' 付与"""
        new_list = [t._copy(quality="fast") for t in self.transforms]
        return TransformChain(new_list)

    def __pos__(self):
        """+(tf1 | tf2 | tf3) → 末尾opに policy='force'"""
        if not self.transforms:
            raise ValueError("空のTransformChainには + を適用できません")
        new_list = list(self.transforms)
        new_list[-1] = new_list[-1]._copy(policy="force")
        return TransformChain(new_list)

    def __neg__(self):
        """-(tf1 | tf2 | tf3) → 末尾opに policy='off'"""
        if not self.transforms:
            raise ValueError("空のTransformChainには - を適用できません")
        new_list = list(self.transforms)
        new_list[-1] = new_list[-1]._copy(policy="off")
        return TransformChain(new_list)

    def __repr__(self):
        return f"TransformChain({self.transforms})"


class EffectChain:
    """複数のEffectをまとめたチェーン"""
    def __init__(self, effects):
        self.effects = list(effects)

    def __and__(self, other):
        """EffectChain & Effect/EffectChain → EffectChain"""
        if isinstance(other, Effect):
            return EffectChain(self.effects + [other])
        if isinstance(other, EffectChain):
            return EffectChain(self.effects + other.effects)
        return NotImplemented

    def __invert__(self):
        """~(eff1 & eff2) → chain内全opに quality='fast' 付与"""
        new_list = [e._copy(quality="fast") for e in self.effects]
        return EffectChain(new_list)

    def __pos__(self):
        """+(eff1 & eff2) → 末尾opに policy='force'"""
        if not self.effects:
            raise ValueError("空のEffectChainには + を適用できません")
        new_list = list(self.effects)
        new_list[-1] = new_list[-1]._copy(policy="force")
        return EffectChain(new_list)

    def __neg__(self):
        """-(eff1 & eff2) → 末尾opに policy='off'"""
        if not self.effects:
            raise ValueError("空のEffectChainには - を適用できません")
        new_list = list(self.effects)
        new_list[-1] = new_list[-1]._copy(policy="off")
        return EffectChain(new_list)

    def __repr__(self):
        return f"EffectChain({self.effects})"


class AudioEffect:
    """音声エフェクト（avolume, adelete, atrim, atempo等）"""
    def __init__(self, name, *, quality="final", **params):
        self.name = name
        self.params = params
        self.quality = quality

    def _copy(self, **overrides):
        """属性をコピーした新AudioEffectを返す"""
        kw = dict(quality=self.quality, **self.params)
        kw.update(overrides)
        return AudioEffect(self.name, **kw)

    def __and__(self, other):
        if isinstance(other, AudioEffect):
            return AudioEffectChain([self, other])
        if isinstance(other, AudioEffectChain):
            return AudioEffectChain([self] + other.effects)
        return NotImplemented

    def __invert__(self):
        """~op → 軽い代替処理を要求する品質ヒント"""
        return self._copy(quality="fast")

    def __repr__(self):
        return f"AudioEffect({self.name}, {self.params})"


class AudioEffectChain:
    """複数のAudioEffectをまとめたチェーン"""
    def __init__(self, effects):
        self.effects = list(effects)

    def __and__(self, other):
        if isinstance(other, AudioEffect):
            return AudioEffectChain(self.effects + [other])
        if isinstance(other, AudioEffectChain):
            return AudioEffectChain(self.effects + other.effects)
        return NotImplemented

    def __invert__(self):
        """~chain → 全opへ軽い代替処理を要求する品質ヒント"""
        return AudioEffectChain(
            [effect._copy(quality="fast") for effect in self.effects])

    def __repr__(self):
        return f"AudioEffectChain({self.effects})"


class Transform:
    def __init__(self, name, *, policy="auto", quality="final", **params):
        self.name = name
        self.params = params
        self.policy = policy
        self.quality = quality

    def _copy(self, **overrides):
        """属性をコピーした新Transformを返す"""
        kw = dict(policy=self.policy, quality=self.quality, **self.params)
        kw.update(overrides)
        return Transform(self.name, **kw)

    def __or__(self, other):
        """Transform | Transform/TransformChain → TransformChain"""
        if isinstance(other, Transform):
            return TransformChain([self, other])
        if isinstance(other, TransformChain):
            return TransformChain([self] + other.transforms)
        return NotImplemented

    def __invert__(self):
        """~op → quality='fast'"""
        return self._copy(quality="fast")

    def __pos__(self):
        """+op → policy='force'"""
        return self._copy(policy="force")

    def __neg__(self):
        """-op → policy='off'"""
        return self._copy(policy="off")

    def __repr__(self):
        return f"Transform({self.name}, {self.params})"


class Effect:
    def __init__(self, name, *, policy="auto", quality="final", **params):
        self.name = name
        self.params = params
        self.policy = policy
        self.quality = quality
        # anchor を持つ move Effect のファクトリは move / move_along /
        # path_bezier / throw / inertia / pip と複数あるため、検証はここ
        # （Effect 構築という単一の関門）で行う。ファクトリ側に書くと必ず抜ける。
        if name == "move" and "anchor" in params:
            _validate_placement_anchor("move", params["anchor"])

    def _copy(self, **overrides):
        """属性をコピーした新Effectを返す"""
        kw = dict(policy=self.policy, quality=self.quality, **self.params)
        kw.update(overrides)
        new = Effect(self.name, **kw)
        # Effect ファクトリが付与した補助情報も保持する。
        # morph/assemble の素材参照や path 式が落ちると、~ の
        # 品質ヒントだけで通常処理と内容が変わってしまう。
        core = {"name", "params", "policy", "quality"}
        for key, value in self.__dict__.items():
            if key not in core:
                setattr(new, key, value)
        return new

    def __and__(self, other):
        """Effect & Effect/EffectChain → EffectChain"""
        if isinstance(other, Effect):
            return EffectChain([self, other])
        if isinstance(other, EffectChain):
            return EffectChain([self] + other.effects)
        return NotImplemented

    def __invert__(self):
        """~op → quality='fast'"""
        return self._copy(quality="fast")

    def __pos__(self):
        """+op → policy='force'"""
        return self._copy(policy="force")

    def __neg__(self):
        """-op → policy='off'"""
        return self._copy(policy="off")

    def __repr__(self):
        return f"Effect({self.name}, {self.params})"


_WEB_KWARGS = {"duration", "size", "fps", "data", "name", "debug_frames", "deps"}

# slide(): web Objectの_web_dataに埋め込むページ切替キー（内部規約・非公開API）
_SLIDE_PAGE_KEY = "__svt_slide_page__"


def _validate_web_name(name):
    """web Object の name を単一のディレクトリ名成分に制限する。

    name はキャッシュディレクトリ（__cache__/webclip/<name>_frames と
    __cache__/artifacts/web/<name>/）のパス成分になり、生成前に rmtree される。
    パス区切り・ドライブ・相対参照を許すとキャッシュ外の既存ディレクトリを
    削除・上書きできてしまうため、構築時に拒否する。
    """
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"web Object の name は空でない文字列が必要です: {name!r}")
    bad = set('/\\:\0') | {os.sep}
    if os.altsep:
        bad.add(os.altsep)
    if any(ch in name for ch in bad) or name in (".", "..") \
            or os.path.basename(name) != name:
        raise ValueError(
            f"web Object の name にパス区切り・ドライブ・相対参照は使えません: {name!r}")
    return name


def _web_frames_dir(name, *, unique=False):
    """webフレーム作業ディレクトリを返す（__cache__/webclip 配下を保証）。

    削除(rmtree)対象になるため、realpath 解決後もキャッシュルート内に
    収まることを最終確認する（symlink 等で外へ出る経路の防御）。

    unique=True は pid+uuid 付きのディレクトリを返す。実生成では同名 web
    Object の並列レンダが相互にフレームを削除・混入しないようこちらを使う
    （issue #13 P2-15）。既定の決定的パスは dry_run のコマンド組み立て用
    （スナップショットの安定性のため）。
    """
    cache_dir = os.path.join(_CACHE_DIR, "webclip")
    suffix = ""
    if unique:
        import uuid as _uuid
        suffix = f"_{os.getpid()}_{_uuid.uuid4().hex[:8]}"
    frames_dir = os.path.join(
        cache_dir, f"{_validate_web_name(name)}_frames{suffix}")
    real_root = os.path.realpath(cache_dir)
    real = os.path.realpath(frames_dir)
    try:
        contained = os.path.commonpath([real_root, real]) == real_root
    except ValueError:
        contained = False
    if not contained or real == real_root:
        raise ValueError(f"web Object の name が不正です: {name!r}")
    return frames_dir


def _web_frame_count(duration, fps):
    """Web Objectのキャプチャフレーム数を返す（短尺でも最低1フレームを保証）。

    旧実装の int(dur * fps) は duration < 1/fps で 0 フレームになり、
    ffmpeg が入力なしで失敗していた。切り上げ + 最低1で全尺をカバーする。
    """
    if not isinstance(duration, (int, float)) or duration <= 0:
        raise ValueError(
            f"web Object の duration は正の数値が必要です: {duration!r}")
    if not isinstance(fps, (int, float)) or fps <= 0:
        raise ValueError(f"web Object の fps は正の数値が必要です: {fps!r}")
    return _builtins.max(1, int(_math.ceil(float(duration) * float(fps))))


def _text_terminal_effect_message(effect_name):
    """text 系 Object に終端フレーム Effect を掛けたときのエラー文（構築時・計画時で共通）"""
    return (
        f"{effect_name}: text() / typewriter() / counter() などのテキスト Object には"
        f"適用できません（実体の画像が無く drawtext で描くため、焼き込みの対象外です。"
        f"以前は黙って無視され、文字が静止表示されるだけでした）。"
        f"文字を粒子化・モーフするには text_image(\"文字\", size=..., font=...) で"
        f"透過 PNG の画像 Object にしてから適用してください。"
        f"例: text_image(\"崩壊\", size=160, border=6, padding=60).time(2) "
        f"<= explode_to(max_pixels=8000, expand=300)")


def _register_object(proj, obj):
    """obj を proj のタイムラインの末尾へ登録する（まだ無ければ登録の連番 _serial を振る）。

    Object.__init__・_ensure_registered・text 系（text.py）・キャッシュ再生のレイヤー
    （layercache.py）が通る。連番は Project の1回のパスの中で登録した順（Project._serial_next。
    パスの頭で 0 に戻す）。登録し直し（compute の後の time() など）は最初の連番を保つ。
    """
    if obj._serial is None:
        n = getattr(proj, "_serial_next", 0)
        obj._serial = n
        proj._serial_next = n + 1
    proj.objects.append(obj)


def _part_number(name, value, *, positive=False):
    """part の数（rect の座標・size）の検証。int / float へそろえて返す（numpy の数も受ける）"""
    if isinstance(value, bool) or not isinstance(value, _numbers.Real):
        raise TypeError(f"part: {name} は数で指定してください: {value!r}")
    value = int(value) if isinstance(value, _numbers.Integral) else float(value)
    if not _math.isfinite(value):
        raise ValueError(f"part: {name} に NaN / Infinity は使えません: {value!r}")
    if positive and value <= 0:
        raise ValueError(f"part: {name} は正の数にしてください: {value!r}")
    return value


def _part_sec(name, value):
    """part の at / until（Object の頭からの秒）の検証。None はそのまま、数は float にする"""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, _numbers.Real):
        raise TypeError(f"part: {name} は秒（数）で指定してください: {value!r}"
                        f"（Cue は渡せません。Object の頭からの秒は Cue − Cue で作る）")
    value = float(value)
    if not _math.isfinite(value):
        raise ValueError(f"part: {name} に NaN / Infinity は使えません: {value!r}")
    return value


def _part_row(parts, name, rect, at, until, text, size, spoken, skim, info):
    """obj.part() の引数を検証して表の1行（T4 の引数名そのままの dict）にする。

    ValueError: name が空・':' を含む・同じ Object で重複、rect の右下が左上以下、at < 0、
    until ≤ at（at の省略は 0）、text が str でない、info のキー 'info'（info={…} と書いた。
    info はキーを平らに渡す）。型違い（name・rect の座標・at・until・size の数・spoken・skim）は
    TypeError。info は JSON に通した写し（timeline._require_info）。
    """
    if not isinstance(name, str):
        raise TypeError(f"part: name は文字列で指定してください: {name!r}")
    if not name.strip():
        raise ValueError(f"part: name は空でない文字列にしてください: {name!r}")
    if ":" in name:
        raise ValueError(
            f"part: name に ':' は使えません（部品の ID は「名札の ID:部品名」）: {name!r}")
    if any(p["name"] == name for p in parts):
        raise ValueError(
            f"part: 部品名 '{name}' はこの Object で既に使われています"
            f"（部品名は同じ Object の中で一意にしてください）")
    if rect is not None:
        if isinstance(rect, (str, bytes)) or not hasattr(rect, "__len__") or len(rect) != 4:
            raise ValueError(
                f"part: rect は Object の元の画素の (x0, y0, x1, y1) の4つの数です: {rect!r}")
        x0, y0, x1, y1 = (_part_number("rect", v) for v in rect)
        if x1 <= x0 or y1 <= y0:
            raise ValueError(
                f"part: rect の右下 (x1, y1) は左上 (x0, y0) より右・下にしてください"
                f"（(x0, y0, x1, y1) の形。(x, y, 幅, 高さ) ではありません）: {tuple(rect)!r}")
        rect = (x0, y0, x1, y1)
    at = _part_sec("at", at)
    until = _part_sec("until", until)
    if at is not None and at < 0:
        raise ValueError(f"part: at は 0 以上の秒（Object の頭から）にしてください: {at!r}")
    if until is not None and until <= (0.0 if at is None else at):
        raise ValueError(
            f"part: until（{until!r}）は at（{0.0 if at is None else at!r}）より後の秒にしてください")
    if text is not None and not isinstance(text, str):
        raise ValueError(f"part: text は文字列で指定してください: {text!r}")
    if size is not None:
        size = _part_number("size", size, positive=True)
    if spoken is not None and not isinstance(spoken, bool):
        raise TypeError(f"part: spoken は True / False / None で指定してください: {spoken!r}")
    if not isinstance(skim, bool):
        raise TypeError(f"part: skim は True / False で指定してください: {skim!r}")
    return {"name": name, "rect": rect, "at": at, "until": until, "text": text,
            "size": size, "spoken": spoken, "skim": skim,
            "info": _require_info("part", info, flat=True)}


class Object:
    # 下のクラス属性（_defined_in_layer 〜 _pre_checkpoint_ops）は、__init__ を通さずに
    # 組み立てた Object にも既定を行き渡らせるために置いたもので、動かさない。
    # **新しい属性はクラス属性にせず _init_fields() に足す**（__init__ と _bare() の
    # 両方がそこを通るので、初期値を書くのは1か所で済む）。

    # 生成元のレイヤーファイル名（Project._stamp_layer_origin が刻む）。
    # None のままレンダに入ったアイテムは「レイヤーファイルの外で作られた」＝
    # render() のレイヤー再実行で無言破棄される、という意味なので
    # Project._begin_render_pass が ValueError で弾く。
    # text() 等 _bare() で組み立てるファクトリのためにクラス属性で既定を持つ。
    _defined_in_layer = None

    # 音声を取り出す素材パス（None なら source と同じ）。チェックポイントは
    # 映像専用（-an）なので、source が中間物へ差し替わった Object の音声は
    # ここが指す元素材から取る（Project._apply_checkpoint_final_state が刻む）。
    # _bare() で組み立てる経路（text / レイヤーキャッシュ）
    # にも既定を行き渡らせるためクラス属性で持つ。
    _audio_source = None

    # sfx() が作った Object の発音区間（Object 先頭からの相対秒 (始, 終) のタプル）。
    # 生成物は「開始0・尺は最後の at + 素材長」の1本だが、実際に鳴るのは
    # この区間だけなので、p.audit() の重なり判定（audio-overlap-no-duck）が読む。
    # sfx 以外は None。_audio_source と同じ理由でクラス属性で既定を持つ。
    _sfx_hits = None

    # 終端フレーム生成Effect（morph_to 等）を焼いた Object の (op, 入力画像パス)。
    # 焼いた後は effects から op が消えるので、p.audit() の morph-sdf-crossfade が
    # ここから元の2枚を読む（Project._apply_checkpoint_final_state が刻む）。
    # それ以外は None。_audio_source と同じ理由でクラス属性で既定を持つ。
    _terminal_bake = None

    # 生成物（slideshow / transition / video_sequence / audio_sequence 等）の
    # 合成尺。生成コマンドを組んだ時点で入力の probe から確定している値。
    # length() はこれがあれば生成物を probe せずこの値を尺の基準にする:
    # Plan pass では生成物がまだ無く（probe すると FileNotFoundError）、
    # Render pass では在るので、probe に頼ると cold / warm で尺が食い違う
    # （コンテナの丸めで数 ms ずれ、Plan/Render の構造差として検出される）。
    # 生成物以外は None。_audio_source と同じ理由でクラス属性で既定を持つ。
    _generated_length = None

    # duration が「生成時の合成尺を仮に入れただけ」であることの印（video_sequence）。
    # レイヤーのコードから seq.duration を読めるよう値は入れておくが、レイヤーの
    # 実行後に _fill_auto_durations が length() で入れ直す（後から足した speed / trim /
    # compute(duration=) に追従させる。_duration_auto も True にしておく）。
    # time(d) / show(d) / スライス / `* n` で尺を明示したら外れる。
    _duration_provisional = False

    # text_image() が返した Object の「画像の中の文字」の申告（文字サイズ・縁取りの
    # 有無・寸法などの dict）。p.audit() の文字の検査が読む。text_image 以外は None。
    _text_image = None

    # チェックポイントで焼かれる前の (transforms, effects)。dry_run でも焼いた op は
    # Object から外れるので、p.audit() が「画面上の実寸」（resize / scale の倍率）を
    # 求めるために控える（checkpoint.py の _apply_checkpoint_final_state が刻む）。
    _pre_checkpoint_ops = None

    def _init_fields(self):
        """source・media_type・_has_video・_has_audio 以外の属性に、__init__ の初期値を置く。

        __init__ と _bare() の両方がここを通る（属性の初期値を書くのはここ1か所）。
        Object に属性を足すときはここに足す（クラス属性の既定は増やさない）。
        list・dict など可変の値は、呼ぶたびに新しく作る（Object どうしで共有しない）。
        """
        self.transforms = []
        self.effects = []
        self.audio_effects = []
        self.duration = None
        self._duration_auto = False
        self.start_time = 0
        self.priority = 0
        # until() / show_until() の目標（アンカー名の Cue・秒・Cue。timeline._until_target）
        self._until = None
        self._advance = True
        self._fixed_start = None   # `obj @ t` の絶対配置（秒・アンカー名・Cue）
        self._start_after = None   # `a >> b` の直後連結（先行アイテム参照）
        # Cue の repr の「#n」（Cue の持ち主になったときに timeline._cue_number が振る）
        self._cue_no = None
        # audio_sequence に消費された音声の、連結の中の位置（連結の Object, 頭からの秒）。
        # Cue（timeline._abs_seconds）と開始時刻の循環の検出だけが読む（配置は読まない）。
        # タイムラインへ戻したら外す（_ensure_registered）
        self._sequence_slot = None
        self._priority_override = None
        self._video_deleted = False
        self._audio_deleted = False
        # 名札（base M2）。どれも鍵に入れない（同一出力なら同一鍵）。
        #   _tag    明示の名札の ID（「文脈/葉」。obj.tag が置く。無ければ None）
        #   _scope  作ったときの文脈の列（with scene / with tag の段。外側から内側の tuple）
        #   _scene  その一番内側の Scene（無ければ None。カメラ・時刻表が読む。T27）
        #   _info   名札の info（文脈から継ぎ、obj.tag の値が勝つ。JSON に通した値）
        #   _site   作った行（「パス:行」。レイヤーのフォルダからの相対、外なら basename）
        #   _parts  obj.part の表（引数名そのままの dict の list。T4）
        #   _serial Project へ登録したときの連番（自動の葉「種類#n」の作った順）
        #   _kind   自動の葉の種類（作ったときの media_type。図は framekit の kind。
        #           チェックポイント・web の差し替えで media_type が変わっても変えない）
        # __init__ と text 系は _stamp_context で文脈から置き直し、登録で _serial を振る。
        # _bare の一時 Object（チェックポイント・compute のコマンド用）は既定のまま
        self._tag = None
        self._scope = ()
        self._scene = None
        self._info = {}
        self._site = None
        self._parts = []
        self._serial = None
        self._kind = None
        # web専用属性（常に初期化。web Object は __init__ が引数で上書きする）
        self._web_source = None
        self._web_size = None
        self._web_fps = None
        self._web_data = {}
        self._web_name = None
        self._web_debug_frames = False
        self._web_deps = []
        # 生成物の寸法（偶数へ切り上げた後の実寸 (w, h)。stills / frames / 図・text_image・
        # 生成物の Object 化が置く。T6・T30）。カメラの的の箱が probe せずに読む
        self._generated_dims = None
        # 絵の列の生成物（stills / frames / 図・puppet_clip。stillseq._finalize_hold_object が置く）の
        # 控え: {"fps": コマの速さ（Fraction）, "frames": コマ数}。stills() は列の中身
        # （"paths"・"starts"（各絵の開始コマ）・"size"）も足す。段階的な書き出し（increment.py）が
        # 区間へ切り詰めるときに読む（鍵には入らない。鍵は生成物のパス）
        self._hold_seq = None
        # カメラつきの場面で画面に固定するか（sc.screen(obj) が True にする。drawtext 系は
        # 書かなくても固定）。鍵には入らないが、重ねる先（_canvas_dims）が画面になる
        self._on_screen = False
        # sc.screen(obj, on=…, anchor=…) の点と基準点（(on, anchor)。付けていなければ None）と、
        # 解いた左上の画面の位置（整数 (x, y)。timeline._resolve_camera_scenes が置き、
        # filters/video._plan_placement が読む）。鍵には入らない（位置はフィルタにだけ現れる）
        self._screen_on = None
        self._screen_xy = None
        # compute() で焼いたときの重ねる先の寸法（_canvas_dims。焼いていなければ None）
        self._compute_canvas = None
        # レイヤーキャッシュから再生した Object の印（再生したレイヤーのファイル名。
        # layercache._load_cached_layer が置く。p.audit() の layer-cache-uninspected が読む）
        self._cache_replay = None
        # blender() の点の画面座標の表（__cache__/artifacts/blender/<鍵>.track.json のパス。
        # blender.py が置く。ほかは None）。中身はレイヤーの実行中に読まない（Plan では未生成）
        self._track_path = None

    @classmethod
    def _bare(cls, source, media_type, *, has_video, has_audio):
        """Project に登録しない素の Object を返す（__init__ を通さずに Object を作る唯一の口）。

        __init__ は media_type の判定・web の検証・現在の Project への自動登録まで
        するので、text 系（text.py の _new_text_object）・キャッシュ再生レイヤー
        （layercache.py の _load_cached_layer）・フィルタを組むための一時 Object
        （チェックポイントと compute のコマンド）はこれで作る。属性の初期値は
        _init_fields() が __init__ と同じものを置き、Project への登録は呼ぶ側がする。
        media_type は渡した値をそのまま置く（_detect_media_type は呼ばない）。

        has_video / has_audio は既定値を持たない（keyword 専用。呼ぶ側が必ず決める）。
        None は未判定の印で、has_video の None は True と同じ扱い、has_audio の None は
        読んだときに素材を probe して決める（__init__ が動画の _has_audio に置く値）。
        音声が無いと分かっている Object（text・レイヤーキャッシュ）は has_audio=False と
        明示する。未判定にすると has_audio を読んだときに素材を probe しに行く（text は
        合成 ID の probe が失敗して警告が出る。__cache__ の生成物を source に持つ Object
        では、未生成の間は probe しないので cold / warm が食い違いうる）。
        """
        obj = Object.__new__(cls)
        obj.source = source
        obj.media_type = media_type
        obj._init_fields()
        obj._has_video = has_video
        obj._has_audio = has_audio
        return obj

    def _stamp_context(self):
        """作ったときの文脈（_scope・_scene・_info）・行（_site）・種類（_kind）を置く。

        __init__ と text 系（text.py の _new_text_object）が呼ぶ。_bare で作る一時 Object
        （チェックポイント・compute のコマンド用）とキャッシュ再生のレイヤーは呼ばない
        （名札の行はメタの控えから出す。nametags.py）。
        """
        scope = current_scope()
        self._scope = scope
        self._scene = _scope_scene(scope)
        self._info = _scope_info(scope)
        self._site = _user_site()
        self._kind = self.media_type

    def __init__(self, source, **kwargs):
        self.source = source
        self.media_type = _detect_media_type(source)
        self._init_fields()

        # web Object のバリデーションと属性設定
        if self.media_type == "web":
            unknown = set(kwargs.keys()) - _WEB_KWARGS
            if unknown:
                hint = _suggest_hint(sorted(unknown)[0], _WEB_KWARGS)
                raise TypeError(
                    f"不明なキーワード引数: {', '.join(sorted(unknown))}。"
                    f"使用可能: {', '.join(sorted(_WEB_KWARGS))}{hint}")
            if "duration" not in kwargs:
                raise ValueError("web Object には duration が必須です")
            if "size" not in kwargs:
                raise ValueError("web Object には size が必須です")
            self._web_source = source
            self.duration = kwargs["duration"]
            if not isinstance(self.duration, (int, float)) or \
                    isinstance(self.duration, bool) or self.duration <= 0:
                raise ValueError(
                    f"web Object の duration は正の数値が必要です: {self.duration!r}")
            self._web_size = kwargs["size"]
            self._web_fps = kwargs.get("fps")
            self._web_data = kwargs.get("data", {})
            self._web_name = _validate_web_name(
                kwargs.get("name")
                or os.path.splitext(os.path.basename(source))[0])
            self._web_debug_frames = kwargs.get("debug_frames", False)
            self._web_deps = kwargs.get("deps", [])
        elif kwargs:
            raise TypeError(
                f"キーワード引数は web Object (.html/.htm) 専用です: "
                f"{', '.join(sorted(kwargs.keys()))}")

        # has_video / has_audio のデフォルト
        if self.media_type == "image":
            self._has_video = True
            self._has_audio = False
        elif self.media_type == "audio":
            self._has_video = False
            self._has_audio = True
        elif self.media_type == "web":
            self._has_video = True
            self._has_audio = False
        else:  # video
            self._has_video = True
            self._has_audio = None  # 未判定→ffprobeで解決
        # 作ったときの文脈・行・種類（名札。base M2）
        self._stamp_context()
        # 現在のProjectに自動登録
        proj = current_project()
        if proj is not None:
            _register_object(proj, self)

    @property
    def has_video(self):
        if self._video_deleted:
            return False
        return self._has_video if self._has_video is not None else True

    @property
    def audio_source(self):
        """音声を取り出す素材パス（差し替えが無ければ source と同じ）。

        チェックポイントの中間物は映像専用（-an）なので、source が中間物へ
        差し替わった後も音声は元素材から取る。
        """
        return self._audio_source or self.source

    @property
    def has_audio(self):
        if self._audio_deleted:
            return False
        if self._has_audio is None:
            proj = current_project()
            if proj:
                # probe 先は source ではなく audio_source（＝元素材）。
                # source を見ると、チェックポイント未生成(cold)では
                # _is_pending_cache_path により probe が None を返して
                # 「音声なし」、生成済み(warm)では probe が成功して
                # 「音声あり」となり、キャッシュの有無で dry_run と実レンダの
                # コマンドが食い違っていた。
                info = proj._probe_media(self.audio_source)
                if info:
                    self._has_audio = info.get("has_audio", False)
                    return self._has_audio
            return False  # probe不可→音声なしと推定（安全側）
        return self._has_audio

    def _ensure_registered(self):
        """現在の Project に未登録なら現在位置へ再登録する（重複登録はしない）。

        compute() は自身を「焼いた素材」へ変異させる際に Project.objects から
        除外する。その後 time()/show()/until()/@ で再配置されたら、呼び出し
        時点のタイムライン位置へ戻す（監査 issue #14 P1: README の
        compute()→time() の例が空タイムラインになる問題の修正）。
        audio_sequence に消費された音声を戻したときは、連結の中の位置（_sequence_slot）を
        外す（戻した音声の Cue は、連結ではなく戻した位置で解く）。
        """
        proj = current_project()
        if proj is None:
            return
        if not any(o is self for o in proj.objects):
            # 登録の連番（_serial）は最初の登録のものを保つ（作った順）
            _register_object(proj, self)
            self._sequence_slot = None

    def time(self, duration=None):
        """表示時間を設定。省略時は加工後長(length())で自動決定（layer exec後に確定）。

        名前（アンカー「名前.start」「名前.end」）は obj.tag("名前") で付ける。
        """
        if duration is None:
            if self.media_type in ("image", "text"):
                raise TypeError(
                    "画像/テキストには time() 省略は使えません。time(seconds) を指定してください。")
            self.duration = None
            self._duration_auto = True
        else:
            _require_time("time", "duration", duration, lo=0, lo_exclusive=True)
            self.duration = duration
            self._duration_auto = False
        self._duration_provisional = False
        self._ensure_registered()
        return self

    def until(self, name):
        """durationを時刻（アンカー名・秒・Cue）まで伸長（ずらすのは until(cue(名前) + 秒)）"""
        _require_when("until", "name", name)
        self._until = _until_target(name)
        self._ensure_registered()
        return self

    def show(self, duration, *, priority=None):
        """current_timeを進めずに表示。start=current_time, duration=指定値"""
        _require_time("show", "duration", duration, lo=0, lo_exclusive=True)
        self.duration = duration
        self._duration_provisional = False
        self._advance = False
        if priority is not None:
            self._priority_override = priority
        self._ensure_registered()
        return self

    def show_until(self, name, *, priority=None):
        """current_timeを進めずに時刻（アンカー名・秒・Cue）まで表示（ずらすのは show_until(cue(名前) + 秒)）"""
        _require_when("show_until", "name", name)
        self._until = _until_target(name)
        self._advance = False
        if priority is not None:
            self._priority_override = priority
        self._ensure_registered()
        return self

    # --- DSL糖衣: タイムライン3点セット（スライス / @ / >>）------------------

    def _reject_time_op_reapply(self, syntax, video_name, audio_name):
        """破壊的な時間操作糖衣の二重適用を拒否する。

        `obj[2:5]` / `obj * 3` / `-obj` はいずれも self を破壊的に変更して
        self を返す（新しいクリップは作らない）。そのため
        `a = src[0:2]` / `b = src[3:5]` と書くと a is b になり trim が2段
        重なって片方しか出ない。同じ op が既に積まれていたら拒否する。
        """
        applied = [e.name for e in self.effects if e.name == video_name]
        applied += [e.name for e in self.audio_effects if e.name == audio_name]
        if applied:
            raise ValueError(
                f"{syntax} は既にこの Object へ適用済みです"
                f"（{', '.join(sorted(set(applied)))} が積まれています）: {self.source}\n"
                f"{syntax} は Object を破壊的に変更して同じ Object を返します"
                f"（新しいクリップは作られません）。別の区間・回数が欲しいときは "
                f"Object(src) で作り直してから書いてください"
                f"（例: a = Object(src)[0:2]; b = Object(src)[3:5]）。")

    def __getitem__(self, key):
        """`obj[2:5]`: 素材時間の切り出し（イン点2秒〜アウト点5秒）。

        軸の区別: スライスは**素材時間**（trim/atrim）、`@` は**タイムライン時間**。
        `obj[3:8] @ 12` は「素材の3〜8秒をタイムライン12秒に置く」。
        表示尺は切り出し長（end-start）が既定になる（time()で上書き可）。
        負値は素材末尾からの相対（length()で解決。probe可能な素材のみ）。
        step（`obj[::2]`）は「2倍速」と「間引き」で曖昧なため不可（speed(2)を使う）。
        **破壊的**: self を変更して self を返すので、同じ Object へ2回は使えない。
        """
        if not isinstance(key, slice):
            raise TypeError(
                f"Object のインデックスは時間スライスのみです: obj[start:end]"
                f"（例: obj[2:5] = 2〜5秒を切り出し）。指定値: {key!r}")
        if key.step is not None:
            raise ValueError(
                "obj[a:b:step] の step は未対応です（2倍速なら speed(2)、"
                "コマ落としなら pixelize 等のEffectを使ってください）")
        if self.media_type in ("image", "text"):
            raise TypeError(
                f"{self.media_type} には素材時間がないためスライスできません。"
                f"表示尺は time(seconds) で指定してください。")
        self._reject_time_op_reapply("obj[a:b]", "trim", "atrim")
        start = 0.0 if key.start is None else float(key.start)
        end = None if key.stop is None else float(key.stop)
        # 負値は素材末尾からの相対（probe が必要）
        if start < 0 or (end is not None and end < 0):
            total = self.length()
            if start < 0:
                start = _builtins.max(0.0, total + start)
            if end is not None and end < 0:
                end = total + end
        if end is not None and end <= start:
            raise ValueError(
                f"スライスの範囲が不正です: [{key.start!r}:{key.stop!r}] "
                f"→ start={start:g}s, end={end:g}s（end > start が必要）")
        dur = None if end is None else end - start
        if self._has_video is not False and not self._video_deleted:
            self._append_effect(Effect("trim", start=start, duration=dur))
        if self._has_audio is not False and not self._audio_deleted:
            self.audio_effects.append(
                AudioEffect("atrim", start=start, duration=dur))
        if dur is not None:
            self.duration = dur
            self._duration_auto = False
        else:
            # アウト点省略（obj[3:]）: 素材末尾まで → 尺は自動確定に委ねる
            self.duration = None
            self._duration_auto = True
        self._duration_provisional = False
        return self

    def __matmul__(self, at):
        """`obj @ 12` / `obj @ "intro.end"` / `obj @ say.at("語")`: タイムライン上の絶対配置（浮動）。

        順次配置のカーソルは進めない（show() と同じ非進行）。数値は秒、
        文字列はアンカー名（`"名前.start"` / `"名前.end"` / `"場面.start"` 等）、
        Cue は後で解ける時刻（`other.end + 0.5`・`say.at("語") - 0.7`・`cue("名前")`）。
        """
        _require_when("@", "時刻", at)
        self._fixed_start = at
        self._start_after = None
        self._advance = False
        self._ensure_registered()
        return self

    def __rshift__(self, other):
        """`a >> b`: b を a の終了直後に開始する（`a >> pause.time(0.5) >> b` 可）"""
        return _link_after(self, other)

    # --- 後で解ける時刻（Cue）-------------------------------------------------

    @property
    def start(self):
        """この Object の頭の時刻（Cue。`other @ obj.start`・`until(obj.start + 2)`）"""
        return Cue(self, "start")

    @property
    def end(self):
        """この Object の終わり（頭 + 尺）の時刻（Cue。尺は解くときに読む）"""
        return Cue(self, "end")

    def at(self, sec):
        """この Object の頭から sec 秒の時刻（Cue）を返す。obj.start + sec と同じ。

        sec は秒（負なら頭より前）。返った Cue は @・until・show_until・pause.until・
        p.marker・anchor(名前, at=) に渡せる。同じ持ち主・同じ端の Cue − Cue は秒になる
        （obj.at(2.5) - obj.start == 2.5）。
        """
        return Cue(self, "start", _cue_seconds("at", "sec", sec))

    # --- 名札と部品（base M2）---------------------------------------------------

    def tag(self, name, **info):
        """この Object に名札（ID は「文脈/名前」）を付け、同じ Object を返す。

        文脈は Object を作ったときの with scene(...) / with tag(...) の入れ子（/ でつなぐ。
        場面 "sales" の中の obj.tag("図") は "sales/図"）。名前は空でない文字列で '/' と ':' を
        含まない。同じ文脈の中で一意（重複は ValueError。別のレイヤーどうしも同じ）。
        1つの Object に付ける名札は1つ（同じ名前で付け直すと info を足すだけ）。
        名札はアンカー「ID.start」「ID.end」を兼ね（別のレイヤーから cue("ID.end")・
        @ "ID.start" で引ける。audio_sequence に消費された音声は連結の中の位置）、Cue の repr にも
        ID が出る。
        info（JSON にできる値）は時刻表・点検・レビューへ渡す情報で、tag("x", src="台本.md:3") の
        ようにキーを平らに渡す（info={…} は ValueError）。外の文脈（scene の info・with tag の
        info）から継ぎ、ここの値が勝つ。作った行（site）は自動で控える。
        名札の無い Object にも自動の ID（「文脈/種類#n」。手掛かりで、正ではない）が付く。
        名札・info はどの鍵にも入らない（付けても出力・render_key は変わらない）。
        """
        _apply_tag(self, name, info)
        return self

    def part(self, name, rect=None, *, at=None, until=None, text=None, size=None,
             spoken=None, skim=False, **info):
        """この Object の中の要素（部品）を申告し、同じ Object を返す。

        絵の列（stills / frames）や図の中の「表」「注」「札」を、名前・矩形・見えている秒・字で
        申告する（点検・当たり判定・時刻表が読む。絵は変わらない）。
        name: 部品名（空でない文字列。':' は不可。同じ Object の中で一意）。部品の ID は
          「Object の名札の ID:name」。
        rect: Object の元の画素の (x0, y0, x1, y1)（右下は左上より右下）。None は全面。
        at / until: Object の頭からの秒（見えている区間。at は 0 以上、until は at より後）。
          省略は全区間。
        text: 部品の字（文字列）。size: 字の高さ（px）。spoken: 読み上げる字か（True / False /
          None）。skim: 流し読みでよい字なら True。字の引数の意味は p.audit() の点検が決める。
        info: 部品の info（JSON にできる値。block='A' のようにキーを平らに渡す。info={…} は
          ValueError）。
        表 obj._parts に引数名そのままの dict（info はキー 'info' の dict）で控える。自作の図からは
        fk.build(parts=[obj.part() のキーワード引数の dict, …])（info のキーも平らに書く）。
        どの鍵にも入らない（付けても出力・render_key は変わらない）。
        """
        self._parts.append(_part_row(self._parts, name, rect, at, until, text, size,
                                     spoken, skim, info))
        return self

    def __mul__(self, count):
        """`obj * 3`: 3回連続再生（映像はloopフィルタ、音声はaloop）。

        表示尺は「現時点の実効尺 × 回数」になる。繰り返す区間の尺は
        この時点で確定させて効果に焼き込む（後から time() で上書きしても
        繰り返し境界は変わらない）。
        **破壊的**: self を変更して self を返すので、同じ Object へ2回は使えない。
        """
        if isinstance(count, bool) or not isinstance(count, int):
            raise TypeError(
                f"* の右辺は繰り返し回数（2以上の整数）です: {count!r}"
                f"（音量なら avolume(), 速度なら speed() を使ってください）")
        if count < 1:
            raise ValueError(f"* の繰り返し回数は1以上が必要です: {count}")
        if count == 1:
            return self
        if self.media_type in ("image", "text"):
            raise TypeError(
                f"{self.media_type} には素材尺がないため * は使えません。"
                f"time(seconds) で表示尺を指定してください。")
        self._reject_time_op_reapply("obj * n", "repeat", "arepeat")
        segment = self.length()  # 繰り返す区間の実尺（この時点で確定）
        if self._has_video is not False and not self._video_deleted:
            self._append_effect(
                Effect("repeat", count=count, segment=segment))
        if self._has_audio is not False and not self._audio_deleted:
            self.audio_effects.append(
                AudioEffect("arepeat", count=count, segment=segment))
        self.duration = segment * count
        self._duration_auto = False
        self._duration_provisional = False
        return self

    __rmul__ = __mul__

    def __neg__(self):
        """`-obj`: 逆再生（reverse() の糖衣。音声は反転されない）。

        **破壊的**: self を変更して self を返すので、同じ Object へ2回は使えない
        （`--obj` は元に戻るのではなく reverse が2段重なる）。
        """
        self._reject_time_op_reapply("-obj", "reverse", "reverse")
        self._append_effect(Effect("reverse"))
        return self

    def _append_transform(self, t):
        """Transform追加の共通経路（Effect適用後のTransformを明示拒否）。

        適用順は「全Transform→全Effect」のカテゴリ順が正式仕様
        （transforms/effects を別配列で保持するため、記述順の交互適用は
        再現できない。監査 issue #14 P1）。Effect の後に Transform を書くと
        記述順と実行順が食い違うため、受理せずエラーにする。
        """
        if self.effects:
            names = ", ".join(e.name for e in self.effects)
            raise ValueError(
                f"Transform '{t.name}' は Effect より先に適用してください"
                f"（適用済み Effect: {names}）。適用順は「全Transform→全Effect」の"
                f"カテゴリ順です。Effect 適用後の静的変形が必要な場合は "
                f"compute() で素材化してから Transform を適用してください。")
        self.transforms.append(t)

    def _append_effect(self, e):
        """Effect追加の共通経路（delete処理・時間系の検証・speedの音声追従）"""
        if e.name == "delete":
            self._video_deleted = True
            return
        if e.name in _TERMINAL_FRAME_EFFECTS and self.media_type == "text":
            raise ValueError(_text_terminal_effect_message(e.name))
        if e.name in _TIME_LIVE_EFFECTS and self.media_type in ("image", "text", "web"):
            raise ValueError(
                f"{e.name}: 時間操作Effectは動画素材にのみ適用できます"
                f"（{self.media_type} には適用不可）: {self.source}")
        self.effects.append(e)
        if e.name == "speed" and not self._audio_deleted:
            # 音声付き動画のテンポを自動追従させる（atempo）。
            # length()での二重計上を防ぐためフラグを付ける
            ae = AudioEffect("atempo", rate=e.params.get("factor", 1.0))
            ae._auto_from_speed = True
            self.audio_effects.append(ae)

    # 1つのObjectに複数適用しても2個目以降がfiltergraphへ反映されない
    # AudioEffect（構築側が next(...) で1個だけ選ぶ）。黙殺せず適用時点で拒否する
    _SINGLE_AUDIO_EFFECTS = ("duck_under", "loop")

    def _append_audio_effect(self, ae):
        """AudioEffect追加の共通経路（adelete処理・重複不可Effectの明示拒否）"""
        if ae.name == "adelete":
            self._audio_deleted = True
            return
        if ae.name in self._SINGLE_AUDIO_EFFECTS and any(
                e.name == ae.name for e in self.audio_effects):
            raise ValueError(
                f"{ae.name}: 1つのObjectに {ae.name} は1回しか適用できません"
                f"（2個目以降はフィルタに反映されず黙って無視されるため拒否します）。"
                f"適用済みの {ae.name} を1つに統合してください。")
        self.audio_effects.append(ae)

    def __le__(self, rhs):
        """<= 演算子: Transform/Effect/AudioEffect等を適用"""
        if isinstance(rhs, Transform):
            self._append_transform(rhs)
        elif isinstance(rhs, TransformChain):
            for t in rhs.transforms:
                self._append_transform(t)
        elif isinstance(rhs, Effect):
            self._append_effect(rhs)
        elif isinstance(rhs, EffectChain):
            for e in rhs.effects:
                self._append_effect(e)
        elif isinstance(rhs, AudioEffect):
            self._append_audio_effect(rhs)
        elif isinstance(rhs, AudioEffectChain):
            for e in rhs.effects:
                self._append_audio_effect(e)
        else:
            raise TypeError(f"Object <= に渡せるのは Transform/Effect/AudioEffect 等のみ: {type(rhs)}")
        return self

    def _apply_compute_result(self, cache_path):
        """compute() の生成物へ自身をその場で変異させる（「焼いた素材」化）。

        source を生成物パスへ差し替え、焼き込み済みの transforms/effects を
        クリアする。生成物（PNG / FFV1 mkv）はどちらも音声 stream を持たない
        ため、音声状態も生成物に一致させる（audio_effects を残すと実体のない
        音声を map してしまう。監査 issue #14 P1）。
        """
        self.source = cache_path
        self.media_type = _detect_media_type(cache_path)
        self.transforms = []
        self.effects = []
        self.audio_effects = []
        self._has_audio = False
        return self

    def compute(self, duration=None):
        """タイムライン外で素材を生成。PNG(静止) か FFV1 bgra の .mkv(動画)へ差し替える

        自身を生成物（焼いた素材）へその場で変異させて返す。Project からは
        一旦除外されるが、time()/show()/until()/@ で再配置すればその時点の
        位置へ再登録される（README の compute()→time() の契約）。
        """
        if self.media_type == "text":
            # 実体ファイルが無い（source は text://… の合成 ID）ので、そのまま進むと
            # ffmpeg が "text://…: Protocol not found" で落ちる
            raise ValueError(
                "compute(): text() / typewriter() / counter() / subtitles() などの"
                "テキスト Object は実体ファイルを持たないため素材化できません。"
                "文字を画像にするなら text_image(\"文字\", size=..., font=...) を使ってください"
                "（透過 PNG の画像 Object を返すので compute() 自体が不要です）。"
                "drawtext の見た目のまま動画にするなら Object.from_project() で"
                "サブプロジェクトごと素材化します。")
        # live effects チェック（時間系 speed/reverse/freeze_frame は
        # _build_compute_video_cmd の前処理フィルタでベイクできるため許可）
        for e in self.effects:
            if e.name in ("move", "delete", "shake", "blend_mode"):
                raise ValueError(
                    f"compute() では live Effect '{e.name}' は使用できません。"
                    f"bakeable Effect のみ使用可能です。")
        # 終端フレーム生成はチェックポイント専用で、通常の ffmpeg フィルタでは焼けない。
        for e in self.effects:
            if e.name in _TERMINAL_FRAME_EFFECTS:
                raise ValueError(
                    f"compute() では終端フレーム Effect '{e.name}' は使用できません。"
                    "compute() の後に Effect を適用してください。")
        # 静止画（duration なし）の生成コマンドは Effect を適用しない
        # （u 正規化に尺が必要なため）。黙って捨てると fade 等が消えるので明示拒否
        if duration is None and self.effects:
            names = ", ".join(e.name for e in self.effects)
            raise ValueError(
                f"duration なしの compute() は静止画を生成するため "
                f"Effect ({names}) を焼き込めません。"
                f"Effect を焼くには duration を指定して動画として compute してください。")
        # Project.objects から除外
        proj = current_project()
        if proj is not None and self in proj.objects:
            proj.objects.remove(self)
        # キャッシュパス計算
        cache_path = self._compute_cache_path(duration)
        # 差し替え前の元素材パスを保持（レイヤーキャッシュの依存記録で
        # 導出キャッシュパスではなく元素材の変更を検知できるようにする）
        self._origin_sources = (getattr(self, '_origin_sources', None) or []) + [self.source]
        # ベイク尺を保持（差し替え後の未生成予定パスへのprobe fallback防止）
        if duration:
            self._resolved_length = duration
        # 尺の基準も焼いた尺へ差し替える。video_sequence 等の生成物を焼き直したとき
        # 古い合成尺が残ると、length()（time() 省略）が黙って元の尺を返す。
        # 素の動画でも、未生成の compute 生成物を probe せずに time() 省略が通る
        # （cold / warm で尺が変わらない）。静止画（duration なし）は尺を持たない。
        self._generated_length = duration if duration else None
        # 生成物の宣言した寸法は元の生成物のもの（compute の出力の寸法は宣言されない）
        self._generated_dims = None
        # 焼いたときの重ねる先（カメラつきの場面の screen() が world と食い違いを検査する）
        self._compute_canvas = _canvas_dims(self)
        # plan pass: source差し替えのみ
        if proj is not None and proj._mode == "plan":
            return self._apply_compute_result(cache_path)
        dry = bool(proj is not None and getattr(proj, '_dry_run', False))
        # キャッシュ存在チェック（dry_run では行わない。理由は下の dry_run 分岐）
        if not dry and os.path.exists(cache_path):
            return self._apply_compute_result(cache_path)
        # 生成コマンド構築
        if duration is None:
            cmd = self._build_compute_image_cmd(cache_path)
        else:
            cmd = self._build_compute_video_cmd(cache_path, duration)
        # dry_run: コマンドを記録して生成スキップ。
        # dry_run は「キャッシュが空の状態で何を実行するか」を返す契約なので、
        # 存在チェックで早期 return してはいけない（実レンダで生成物が実体化した
        # 途端に cache dict からコマンドが消え、スナップショットが落ちる）。
        # media.py の _finalize_generated_object と同じ方針。
        if dry:
            proj._pending_compute_cmds[cache_path] = cmd
            return self._apply_compute_result(cache_path)
        # 実生成
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        _run_ffmpeg_to_cache(cmd, cache_path, timeout=600)
        return self._apply_compute_result(cache_path)

    @staticmethod
    def from_project(sub_project, *, cache="auto"):
        """ネストコンポジション: サブProjectを透過webm素材化して1つのObjectにする。

        プリコンポーズ。返った Object は親タイムラインへ通常どおり配置できる。

        sub_project: layer() 登録済みの Project。render(alpha=True) 機構で
        透過webmキャッシュ生成物を作り、そのwebmをsourceとするObjectを返す。
        キャッシュ鍵は configure + レイヤーファイルFFP群 + レイヤーが参照する
        素材FFP群から導出する（素材更新で自動再生成）。dry_run 対応。
        cache: 'auto'（キャッシュがあれば再利用）/ 'force'（常に再生成）。
        """
        if not is_project(sub_project):
            raise TypeError(
                f"from_project: sub_project には Project を指定してください: "
                f"{type(sub_project)}")
        if cache not in ("auto", "force"):
            hint = _suggest_hint(cache, ("auto", "force"))
            raise ValueError(
                f"from_project: cache は 'auto' か 'force' のいずれか: {cache!r}{hint}")
        # 親 = 現在レイヤーを実行中のProject（sub = Project() が現在の Project を
        # 奪うため、_exec_stack から特定する）。レイヤー外では復元先のみ保持
        parent = exec_parent()
        if parent is None:
            raise ValueError(
                "from_project: レイヤー実行中の親Projectがありません。"
                "Object.from_project() は Project.layer() から読み込まれる"
                "レイヤーファイル内で呼び出してください。")
        if sub_project is parent:
            raise ValueError("from_project: 親Project自身は指定できません")
        if not sub_project._layer_specs:
            raise ValueError(
                "from_project: sub_project に layer() が登録されていません。"
                "sub.layer('xxx.py') でレイヤーを登録してから渡してください。")
        # サブProjectをdry_runで解決し、総尺・依存素材を確定する
        # （現在の Project が切り替わるため必ず親へ復元する）
        try:
            sub_project.render("__from_project_probe__.webm",
                               dry_run=True, alpha=True)
        finally:
            activate(parent)
        total = sub_project.duration
        # 音声有無: dry_run解決済みのサブオブジェクトから確定（未生成キャッシュの
        # probe不能でFalse固定になるのを防ぐ）。_build_ffmpeg_cmd が音声枝を組む
        # 条件（has_audio な Object があること）と同じ。鍵の audio_graph と
        # 返す Object の _has_audio の両方に使う。
        sub_has_audio = any(
            isinstance(o, Object) and o.has_audio for o in sub_project.objects)

        # 署名: configure + レイヤーファイルFFP群 + レイヤー参照素材FFP群
        sigs = ["from_project",
                f"cfg={sub_project.width}x{sub_project.height}"
                f"@{sub_project.fps}|bg={sub_project.background_color}"
                f"|dur={total}"]
        layer_files = []
        for spec in sub_project._layer_specs:
            sigs.append(
                f"layer={_src_signature(spec['filename'])}|p={spec['priority']}")
            layer_files.append(spec["filename"])
            # サブの解決済み値は環境や CLI で変わり、レイヤーファイルには現れない。
            params = sub_project._layer_params.get(spec["filename"], {})
            if params:
                sigs.append(f"params={sorted(params.items())!r}")
        dep_sources = []
        for srcs in sub_project._layer_sources.values():
            dep_sources.extend(srcs)
        dep_sources = sorted(set(dep_sources))
        for src in dep_sources:
            sigs.append(f"dep={_src_signature(src)}")
        # 登録済み全プラグインのコード指紋を混ぜる（サブレイヤーがどのプラグインを
        # 呼ぶかは静的に判別できないため全登録分。プラグインファイルだけ変更した
        # 場合も cache='auto' が再生成する。issue #16 P1）
        for pname in sorted(_EFFECT_PLUGINS):
            sigs.append(f"plugin={pname}:{_EFFECT_PLUGINS[pname].code_ffp}")
        # サブProject全体の出力へ影響する音声設定（normalize_audio）も署名対象
        sigs.append(f"loudnorm={sub_project._loudnorm_target}")
        loudnorm_options = getattr(sub_project, "_loudnorm_options", None)
        if loudnorm_options is not None:
            # 効く設定だけを署名へ入れる（CLAUDE.md §5「同一出力なら同一鍵」）。
            # 文字列は audio M4 の前の mode='linear' と同じ形（true_peak・limiter・
            # sample_rate・mode='linear' の順）に保つ。正規化は測定 → 一定の増幅
            # だけになったので mode は定数だが、旧 linear の webm を命中させるために
            # 残す（旧 dynamic の webm は署名が違うので外れる）。増幅量は測定値＝
            # サブProjectの素材で決まり、素材は dep= で署名済み
            opts_sig = dict(loudnorm_options)
            opts_sig["mode"] = "linear"
            sigs.append(f"loudnorm_options={opts_sig}")
        # duck_under のsidechain padや最終音声グラフはレイヤー/素材FFPに
        # 現れない。音声グラフ変更後に旧subproject WebMを再利用しないための
        # 局所バージョン（高コストなWeb/画像キャッシュ全体は無効化しない）。
        # 3: 各音声入力を混ぜる前に 48kHz・ステレオへ揃える aformat を追加
        #    （旧版は先頭入力の形式に潰れた音声を焼いていたため再生成させる）。
        # 4: duck_under の検出用枝を形式統一の前から取る（3 の途中版はモノラルの
        #    ナレーションを -3dB で検出し、ダッキングが浅い音声を焼いていた）。
        # 5: duck_under で下げた音の末尾が欠けないよう、本線を apad で延ばし
        #    長さを本線の写し（音量 0）と amix(duration=first) で決める（4 までは
        #    下げた音の最後が不定に欠けた音声を焼いていた）。duck_under を含む
        #    サブプロジェクトだけ上げる（含まないものは音声グラフが変わらない）。
        # 音声の無いサブプロジェクトは音声グラフに出力が左右されないので 2 に
        # 据え置く（上げると同一出力なのに Web/重い合成ごと作り直しになる。
        # CLAUDE.md §5「同一出力なら同一鍵」）。
        sub_has_duck = sub_has_audio and any(
            isinstance(o, Object) and o.has_audio
            and any(e.name == "duck_under" for e in o.audio_effects)
            for o in sub_project.objects)
        if sub_has_duck:
            sigs.append("audio_graph=5")
        else:
            sigs.append("audio_graph=4" if sub_has_audio else "audio_graph=2")
        sigs.append(f"ev={_ENGINE_VER}")
        key = _sig_key(sigs)
        cache_path = os.path.join(_ARTIFACT_DIR, "subproject", f"{key}.webm")

        parent_mode = getattr(parent, "_mode", None) if parent else None
        parent_dry = bool(getattr(parent, "_dry_run", False)) if parent else False
        if parent is not None and parent_mode == "plan":
            pass  # plan pass: 生成スキップ（尺解決のみ）
        elif parent_dry:
            # dry_run: サブProjectの生成コマンド（dict/list）をpendingに記録。
            # dry_run は「キャッシュが空の状態で何を実行するか」を返す契約なので、
            # 存在チェックより**先**に置く（逆順だと実レンダで webm が実体化した
            # 途端に cache dict からコマンドが消え、スナップショットが落ちる）。
            # media.py の _finalize_generated_object と同じ方針。
            try:
                sub_cmd = sub_project.render(cache_path, dry_run=True, alpha=True)
            finally:
                activate(parent)
            parent._pending_compute_cmds[cache_path] = sub_cmd
        elif cache == "auto" and os.path.exists(cache_path):
            pass  # キャッシュ命中（実レンダのみ。dry_run は上で処理済み）
        else:
            # 実生成: 一時パスへレンダし成功時のみ確定（アトミック書き込み）。
            # 一時パスは pid+uuid でユニーク化（固定 .tmp だと同一鍵の並列生成で
            # 相互に書きかけを壊す。issue #13 P2-15）
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            tmp_path = _unique_tmp_path(cache_path)
            print(f"サブプロジェクト生成: {cache_path}")
            try:
                sub_project.render(tmp_path, alpha=True)
                os.replace(tmp_path, cache_path)
                with _GEN_COUNTER_LOCK:
                    _GEN_COUNTER[0] += 1
            finally:
                activate(parent)
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

        # 親レイヤーの依存として登録（レイヤーキャッシュの鮮度検証に載せる）
        if parent is not None and parent._current_layer_file:
            parent._extra_layer_deps.setdefault(
                parent._current_layer_file, []).extend(layer_files + dep_sources)
        obj = Object(cache_path)
        # サブの解決済み param による鍵の変化も親レイヤーの鮮度へ伝える。
        obj._origin_sources = [cache_path] + list(layer_files) + list(dep_sources)
        obj._resolved_length = total
        obj._generated_length = total
        # 音声有無は鍵と同じ判定（上の sub_has_audio）を使う
        obj._has_audio = sub_has_audio
        return obj

    def _compute_cache_path(self, duration=None):
        """compute用キャッシュパスを計算"""
        ops = _build_unified_ops(self)
        sigs = []
        # 署名は _src_signature に一本化する（キャッシュ生成物＝パス署名 /
        # 素材＝内容指紋）。生の _file_fingerprint だと self.source が
        # __cache__ 配下の生成物（2段目の compute、from_project の subproject
        # webm）のとき、dry_run では未生成で OSError→パス署名、実レンダでは
        # 内容指紋、と鍵が食い違う（CLAUDE.md §5 が潰した罠）。
        sigs.append(_src_signature(self.source))
        sigs.append(_op_prefix_fingerprint(ops))
        quality = _ops_effective_quality(ops)
        sigs.append(f"q={quality}")
        # Project解像度/fpsを鍵に含める（blur_background_fill 等の一部Effectは
        # Projectのwidth/heightでフィルタが変わるため、解像度違いの出力が
        # 同一pathへ衝突していた。issue #16 P1。checkpoint側も同じ書式で対応）
        # 重ねる先の寸法（カメラつきの場面のメンバーは world。world＝画面なら今までと同じ鍵）
        proj = current_project()
        if proj is not None:
            cw, ch = _canvas_dims(self)
            sigs.append(f"pctx={cw}x{ch}@{proj.fps}")
        else:
            sigs.append("pctx=1280x720@30")
        sigs.append(f"ev={_ENGINE_VER}")
        if duration is not None:
            fps = proj.fps if proj else 30
            sigs.append(f"dur={duration}")
            sigs.append(f"fps={fps}")
            # 中間ベイクのpix_fmt世代（.mkvを焼く動画computeのみ。静止画PNGは無関係）
            sigs.append(f"bpf={_BAKE_PIXFMT_VER}")
            # fade / opacity の不透明度の経路の版（チェックポイントと同じ判定。cache.py）
            sigs.extend(_alpha_cmd_sigs(ops, duration))
        if duration is None and self.media_type == "video":
            decoder_args = _decoder_input_args(self.source, self.media_type,
                                               proj.fps if proj else 30)
            if decoder_args[:1] == ["-c:v"]:
                # alpha を失っていた旧静止画キャッシュは再利用しない。
                sigs.append(f"image_decoder={decoder_args[1]}")
        key = _sig_key(sigs)
        # バケットも _src_bucket に統一（生パス由来だとリポジトリを移動しただけで
        # compute キャッシュが全ミスする＝移植性が壊れる）
        src_hash = _src_bucket(self.source)
        ext = ".mkv" if duration is not None else ".png"
        return os.path.join(_ARTIFACT_DIR, "compute", src_hash, f"{key}{ext}")

    def _build_compute_image_cmd(self, cache_path):
        """compute静止画: Transform適用→PNG"""
        # 一時 Object は Transform のフィルタを組むためだけに使う（登録しない）。
        # media_type・has_video・has_audio は置いていなかった（_build_transform_filters は
        # 読まない）ので、置かない状態と同じ意味の None（未判定）を渡す。
        temp = Object._bare(self.source, None, has_video=None, has_audio=None)
        temp.transforms = list(self.transforms)
        filters = _build_transform_filters(temp)
        cmd = ["ffmpeg", "-y"]
        # 動画の先頭フレームにも共通のデコーダ選択を通す（WebM の alpha を保持）。
        if self.media_type == "video":
            proj = current_project()
            cmd.extend(_decoder_input_args(self.source, self.media_type,
                                           proj.fps if proj else 30))
        else:
            cmd.extend(["-i", self.source])
        if filters:
            cmd.extend(["-vf", ",".join(filters)])
        cmd.extend(["-frames:v", "1", "-pix_fmt", "rgba", cache_path])
        return cmd

    def _build_compute_video_cmd(self, cache_path, duration):
        """compute動画: Transform+Effect適用→FFV1(bgra) mkv（映像専用）"""
        proj = current_project()
        fps = proj.fps if proj else 30
        # 一時 Object は映像のフィルタを組むためだけに使う（登録しない）。has_video /
        # has_audio は読まないので、置いていなかった状態と同じ意味の None（未判定）を渡す。
        temp = Object._bare(self.source, self.media_type,
                            has_video=None, has_audio=None)
        temp.transforms = list(self.transforms)
        temp.effects = list(self.effects)
        base_dims = _get_base_dimensions(temp)
        filters = _build_transform_filters(temp)
        pre_filters = _build_video_pre_filters(temp)
        # stills() / frames() の生成物は最後のコマを保持してから焼く（-t が尺を切る）
        filters = pre_filters + _hold_source_filters(self.source) + filters
        eff_filters, _ = _build_effect_filters(temp, 0, duration, base_dims=base_dims,
                                               canvas=_canvas_dims(self))
        filters.extend(eff_filters)
        cmd = ["ffmpeg", "-y"]
        cmd.extend(_decoder_input_args(self.source, self.media_type, fps))
        if filters:
            cmd.extend(["-vf", ",".join(filters)])
        cmd.extend([
            "-c:v", "ffv1", "-level", "3",
            # 色変換を挟まない中間形式（理由と実測値は state.py の _BAKE_PIX_FMT）
            "-pix_fmt", _BAKE_PIX_FMT,
            # 中間生成物は映像専用。_apply_compute_result が _has_audio=False /
            # audio_effects=[] を立てて音声を一切 map しないため、音声を
            # 格納しても使われずサイズだけ増える。checkpoint と同じ方針。
            "-an",
            "-t", str(duration), cache_path,
        ])
        return cmd

    def length(self):
        """加工後の再生時間を返す（ffprobe + 時間影響エフェクト反映）"""
        if self.media_type in ("image", "text"):
            raise TypeError("画像/テキストにはlength()を使えません。動画/音声のみ対応です。")
        if self.media_type == "web":
            if self.duration is None:
                raise TypeError("web Objectにはduration引数が必須です")
            return self.duration
        proj = current_project()
        if proj is None:
            raise RuntimeError("length()にはアクティブなProjectが必要です")
        if self._generated_length:
            # 生成物は生成コマンドを組んだ時点の合成尺を基準にする（未生成でも
            # time() 省略が通り、生成の前後で尺が変わらない。クラス属性の説明を参照）。
            # 音声有無の判定に使う probe は、生成済みのときだけ当たる。
            info = (proj._probe_media(self.source)
                    if os.path.exists(self.source) else None) or {}
            base_dur = self._generated_length
        else:
            info = proj._probe_media(self.source)
            if info is None or info.get("duration") is None:
                raise FileNotFoundError(
                    f"メディアの長さを取得できません: {self.source}")
            base_dur = info["duration"]
        # 映像側・音声側の実効尺を別々に畳み込み、有効な stream の最大を返す。
        # delete()/adelete() で消した側や存在しない stream は計算から除外する
        # （音声だけ atrim(1) しても未編集の映像尺が縮まない）。
        # 音声有無は「確定済みの _has_audio があればそれ、無ければ今回の probe
        # 結果」。has_audio プロパティを呼ばないのは、ここで欲しいのが
        # self.source（映像側の尺基準）の probe 結果であり、プロパティ経由だと
        # audio_source（元素材）を probe して余分な ffprobe が走るため。
        if self._audio_deleted:
            audio_active = False
        elif self._has_audio is not None:
            audio_active = self._has_audio
        else:
            audio_active = bool(info.get("has_audio", False))
        durs = []
        if self.has_video:
            # 映像 時間系（trim/speed/freeze_frame/repeat）を並び順に反映
            durs.append(_fold_time_effects(base_dur, self.effects))
        if audio_active:
            # 音声 atrim/atempo/arepeat を並び順に反映
            # （speed()由来の自動atempoも音声の実尺を実際に変えるため含める）
            durs.append(_fold_time_effects(
                base_dur, self.audio_effects, audio=True))
        if not durs:
            # 両 stream とも削除/不在 → 元尺を返す（0 は返さない）
            return base_dur
        return _builtins.max(durs)

    def _build_web_cmd(self, project, webm_path=None, frames_dir=None):
        """webクリップ用ffmpegコマンド

        frames_dir 省略時は決定的パス（dry_run のコマンド組み立て用）。
        実生成では _ensure_web_objects がユニーク化したパスを渡す。
        """
        if webm_path is None:
            webm_path = _web_cache_path(self, project)
        if frames_dir is None:
            frames_dir = _web_frames_dir(self._web_name)
        frames_pattern = os.path.join(frames_dir, "frame_%05d.png")
        capture = self._web_capture_spec(project)
        fps = capture["fps"]
        dur = self.duration
        # 通常の本番全尺キャッシュは従来コマンドを完全に維持する。
        # draft低fpsも全尺なら同じ単純な連番入力でよい。
        if capture["frame_start"] == 0 and capture["frame_end"] == capture["full_frames"]:
            return [
                "ffmpeg", "-y",
                "-framerate", str(fps),
                "-i", frames_pattern,
                "-c:v", "libvpx-vp9",
                "-pix_fmt", "yuva420p",
                "-b:v", "0", "-crf", "30",
                "-auto-alt-ref", "0",
                "-t", str(dur),
                webm_path,
            ]

        # 部分レンダ用キャッシュは必要区間のPNGだけを持つ。透明な全尺背景へ
        # 元のローカル時刻から重ね、Objectのstart/durationやEffectのt基準を
        # 変えずに通常の合成経路へ渡せるWebMへする。
        w, h = self._web_size
        offset = capture["frame_start"] / fps
        graph = (
            f"[1:v]setpts=PTS-STARTPTS+{offset}/TB[wclip];"
            f"[0:v][wclip]overlay=eof_action=pass:repeatlast=0:format=auto,"
            "format=yuva420p[wout]")
        return [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i",
            f"color=c=black@0.0:s={w}x{h}:d={dur}:r={fps},format=rgba",
            "-framerate", str(fps),
            "-i", frames_pattern,
            "-filter_complex", graph,
            "-map", "[wout]",
            "-c:v", "libvpx-vp9",
            "-pix_fmt", "yuva420p",
            "-b:v", "0", "-crf", "30",
            "-auto-alt-ref", "0",
            "-t", str(dur),
            webm_path,
        ]

    def _web_capture_spec(self, project):
        """このレンダで実際に撮影するWebフレーム範囲を返す。

        final全尺は従来どおり。draftは ``configure(draft_web_fps=...)`` で
        screenshot FPSを下げ、部分レンダは表示窓と交差するローカルフレームだけを
        撮影する。trim/terminal Effectは時刻の1:1対応を壊すため安全側で全尺へ戻す。
        """
        # 既存full-final cache keyの表記（30 と 30.0 の差を含む）を維持するため、
        # 元の数値型を保ったまま計算時だけfloat変換されるようにする。
        base_fps = self._web_fps or project.fps
        fps = base_fps
        draft_fps = getattr(project, "draft_web_fps", None)
        if getattr(project, "_draft", False) and draft_fps is not None:
            fps = _builtins.min(base_fps, draft_fps)

        duration = float(self.duration)
        full_frames = _web_frame_count(duration, fps)
        frame_start = 0
        frame_end = full_frames
        visible = True

        unsafe_window_ops = {"trim"} | set(_TERMINAL_FRAME_EFFECTS)
        can_window = not any(
            getattr(effect, "name", None) in unsafe_window_ops
            for effect in getattr(self, "effects", []))
        window = getattr(project, "_render_window", None)
        if window is not None and can_window:
            global_start = float(self.start_time or 0.0)
            global_end = global_start + duration
            window_start, window_end = window
            if window_end is None:
                window_end = project.duration
            local_start = _builtins.max(0.0, float(window_start) - global_start)
            local_end = _builtins.min(
                duration, float(window_end) - global_start)
            visible = local_end > local_start and global_end > float(window_start)
            if visible:
                frame_start = _builtins.max(
                    0, int(_math.floor(local_start * fps)))
                frame_end = _builtins.min(
                    full_frames, int(_math.ceil(local_end * fps)))
                visible = frame_end > frame_start
            else:
                frame_start = frame_end = 0

        return {
            "base_fps": base_fps,
            "fps": fps,
            "full_frames": full_frames,
            "frame_start": frame_start,
            "frame_end": frame_end,
            "visible": visible,
        }

    def _render_web_frames(self, project, frames_dir=None):
        """Playwrightで HTML を連番PNGにキャプチャ"""
        from playwright.sync_api import sync_playwright
        if frames_dir is None:
            frames_dir = _web_frames_dir(self._web_name)
        # 前回実行（debug_frames 残留や中断）の stale フレームが混入すると
        # duration/fps/data 変更後も古い絵が使われるため、生成前に必ず空にする。
        # （ユニーク化された frames_dir では通常空だが、決定的パス経由の
        #   呼び出しにも備える。__cache__/webclip 配下であることは保証済み）
        if os.path.isdir(frames_dir):
            _shutil.rmtree(frames_dir, ignore_errors=True)
        os.makedirs(frames_dir, exist_ok=True)
        w, h = self._web_size
        capture = self._web_capture_spec(project)
        fps = capture["fps"]
        dur = self.duration
        full_frames = capture["full_frames"]
        frame_start = capture["frame_start"]
        frame_end = capture["frame_end"]
        if not capture["visible"]:
            raise RuntimeError("表示窓外のWeb Objectを撮影しようとしました")
        capture_frames = frame_end - frame_start
        html_path = os.path.abspath(self._web_source)
        url = f"file:///{html_path.replace(os.sep, '/')}"

        # slide(): ページ切替規約（_SLIDE_PAGE_KEY）が指定されていれば、
        # renderFrame待機の前にページ切替JSフックを実行する
        slide_page = self._web_data.get(_SLIDE_PAGE_KEY)

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": w, "height": h})
                page.goto(url)
                if slide_page is not None:
                    # window.showSlide(n) があれば呼び出し、無ければ
                    # id="page-N" 要素のみ表示（他のid^="page-"要素は非表示）。
                    # renderFrame未定義ならno-opを注入し、静止スライドとして
                    # 通常のWeb Objectキャプチャ経路をそのまま利用できるようにする。
                    page.evaluate(
                        "(n) => {"
                        "  if (typeof window.showSlide === 'function') {"
                        "    window.showSlide(n);"
                        "  } else {"
                        "    var els = document.querySelectorAll('[id^=\"page-\"]');"
                        "    var target = document.getElementById('page-' + n);"
                        "    if (!target) {"
                        # ゼロ埋めid(page-01等)対応: 数値正規化で一致を探す
                        "      els.forEach(function(el) {"
                        "        var m = el.id.match(/^page-(\\d+)$/);"
                        "        if (m && parseInt(m[1], 10) === parseInt(n, 10)) target = el;"
                        "      });"
                        "    }"
                        "    var shown = 0;"
                        "    els.forEach(function(el) {"
                        "      var vis = (el === target);"
                        "      el.style.display = vis ? '' : 'none';"
                        "      if (vis) shown++;"
                        "    });"
                        # 1つも表示されなければサイレント失敗を防ぐため例外にする
                        "    if (shown === 0) {"
                        "      throw new Error('slide: page-' + n + ' に一致する要素が見つかりません');"
                        "    }"
                        "  }"
                        "  if (typeof window.renderFrame !== 'function') {"
                        "    window.renderFrame = function(state) {};"
                        "  }"
                        "}", slide_page)
                page.wait_for_function("typeof globalThis.renderFrame === 'function'", timeout=5000)
                progress_step = _builtins.max(1, capture_frames // 10)
                captured = 0
                # statefulなrenderFrameとの互換性を保つため、窓より前も
                # evaluateだけは順に行い、高コストなscreenshotだけを省略する。
                for i in range(frame_end):
                    t = i / fps
                    u = 1.0 if full_frames <= 1 else i / (full_frames - 1)
                    state = {
                        "frame": i, "t": t, "u": u,
                        "fps": fps, "duration": dur,
                        "width": w, "height": h,
                        "data": self._web_data, "seed": 0,
                    }
                    page.evaluate("state => globalThis.renderFrame(state)", state)
                    if i < frame_start:
                        continue
                    page.screenshot(
                        path=os.path.join(
                            frames_dir, f"frame_{captured:05d}.png"),
                        omit_background=True)
                    captured += 1
                    if (capture_frames >= 20 and (
                            captured == 1 or captured % progress_step == 0
                            or captured == capture_frames)):
                        print(
                            f"  Webフレーム {captured}/{capture_frames} "
                            f"({captured / capture_frames:.0%})")
            finally:
                # 失敗時もブラウザプロセスを残さない
                browser.close()

    def grid(self, cols, rows, *, gap=0):
        """このObjectを cols×rows のグリッドに複製配置する Transform を追加。

        出力サイズは (cols*iw + gap*(cols-1)) × (rows*ih + gap*(rows-1))。
        背景パターン生成向け。静止画（-loop 1）を tile フィルタで並べる。
        """
        if self.media_type not in ("image",):
            raise TypeError("grid() は画像素材にのみ使用できます")
        if cols < 1 or rows < 1:
            raise ValueError("grid: cols/rows は1以上が必要です")
        self._append_transform(
            Transform("grid", cols=int(cols), rows=int(rows), gap=int(gap)))
        return self

    def split(self):
        """(VideoView or None, AudioView or None) を返す"""
        v = VideoView(self) if self.has_video else None
        a = AudioView(self) if self.has_audio else None
        return v, a

    def __repr__(self):
        return f"Object({self.source}, transforms={self.transforms}, effects={self.effects}, audio_effects={self.audio_effects})"


class VideoView:
    """映像ビュー（split()で生成、参照専用）"""
    def __init__(self, clip):
        self._clip = clip

    def __le__(self, rhs):
        """映像系のみ受け入れ"""
        if isinstance(rhs, (Transform, TransformChain, Effect, EffectChain)):
            self._clip.__le__(rhs)
            return self
        raise TypeError(f"VideoView <= には映像系のみ: {type(rhs)}")

    def time(self, *args, **kwargs):
        raise TypeError("VideoView.time() は禁止です。clip.time() を使ってください。")

    def until(self, *args, **kwargs):
        raise TypeError("VideoView.until() は禁止です。clip.until() を使ってください。")


class AudioView:
    """音声ビュー（split()で生成、参照専用）"""
    def __init__(self, clip):
        self._clip = clip

    def __le__(self, rhs):
        """音声系のみ受け入れ"""
        if isinstance(rhs, (AudioEffect, AudioEffectChain)):
            self._clip.__le__(rhs)
            return self
        raise TypeError(f"AudioView <= には音声系のみ: {type(rhs)}")

    def time(self, *args, **kwargs):
        raise TypeError("AudioView.time() は禁止です。clip.time() を使ってください。")

    def until(self, *args, **kwargs):
        raise TypeError("AudioView.until() は禁止です。clip.until() を使ってください。")


def tile(obj, cols, rows, gap=0):
    """obj を cols×rows のグリッドに複製配置（Object.grid の関数版）。obj を返す。"""
    if not isinstance(obj, Object):
        raise TypeError("tile: 第1引数は Object が必要です")
    return obj.grid(cols, rows, gap=gap)


class Group:
    """複数Objectをまとめて同一Transform/Effectを一括適用するプロキシ。

    使用例:
        group(a, b, c) <= move(x=0.5, y=0.5)   # 各Objectへ委譲
        group(a, b).time(3)                     # time/until も委譲
    各適用は個々のObjectの __le__ / time / until へ転送する。
    """
    def __init__(self, *objects):
        flat = []
        for o in objects:
            if isinstance(o, Group):
                flat.extend(o.objects)
            elif isinstance(o, Object):
                flat.append(o)
            else:
                raise TypeError(f"group: Object のみ渡せます: {type(o)}")
        if not flat:
            raise ValueError("group: 最低1つのObjectが必要です")
        self.objects = flat

    def __le__(self, rhs):
        for o in self.objects:
            o.__le__(rhs)
        return self

    def time(self, duration=None):
        """各メンバーを time() で「順次配置」する（メンバーが順番に並ぶ）。

        注意: time() は各メンバーを直列に配置するため、グループ全体の尺は
        メンバー数 N 倍（N*duration）になる。全メンバーを同一開始時刻に
        「同時に重ねて」配置したい場合は stack() または show() を使うこと。
        """
        for o in self.objects:
            o.time(duration)
        return self

    def until(self, name):
        """各メンバーの尺をアンカー時刻まで伸ばす（Object.until を全員へ委譲）。"""
        for o in self.objects:
            o.until(name)
        return self

    def show(self, duration, *, priority=None):
        """各メンバーを同一開始時刻に重ねて表示する（タイムラインは進めない）。

        タイムラインを duration 進めたい場合は stack() を使う。
        """
        for o in self.objects:
            o.show(duration, priority=priority)
        return self

    def stack(self, duration, *, priority=None):
        """全メンバーを同一開始時刻に重ねて配置し、タイムラインを duration だけ進める。

        time() が各メンバーを順次配置（グループ尺 N 倍）するのに対し、stack() は
        全メンバーを同時表示する。各メンバーは show() で配置（advance しない）し、
        タイムライン全体は末尾に一度だけ pause を挟んで duration 進める。
        """
        for o in self.objects:
            o.show(duration, priority=priority)
        # メンバーは advance しないため、タイムラインを一度だけ duration 進める
        if self.objects and current_project() is not None:
            pause.time(duration)
        return self


def group(*objects):
    """複数ObjectをまとめるGroupプロキシを返す（group(a,b,c) <= move(...)）。"""
    return Group(*objects)


# --- 循環 import の回避（同一 SCC のモジュールのみ末尾で束縛。scripts/check_import_cycles.py で計測）---
from scriptvedit.cache import _alpha_cmd_sigs, _build_unified_ops, _fold_time_effects, _op_prefix_fingerprint, _ops_effective_quality, _sig_key, _src_bucket, _src_signature, _web_cache_path
from scriptvedit.ffmpeg import _decoder_input_args, _run_ffmpeg_to_cache, _unique_tmp_path
from scriptvedit.filters.video import _build_effect_filters, _build_transform_filters, _build_video_pre_filters, _canvas_dims, _get_base_dimensions, _hold_source_filters
from scriptvedit.plugins import _EFFECT_PLUGINS
from scriptvedit.timeline import Cue, _apply_tag, _cue_seconds, _link_after, _require_info, _require_when, _scope_info, _scope_scene, _until_target, _user_site, pause
