# -*- coding: utf-8 -*-
"""レイヤーキャッシュ（p.layer(cache=...)）の鮮度判定・再生・生成コマンド構築。

`cache="make"` で1レイヤーを透過中間動画へ焼き、`"use"` / `"auto"` で
それを1つの Object として差し込む。鮮度判定は anchors.json に記録した依存集合
（素材の内容指紋・解決済み param）と**現在の依存集合の完全一致**で行い、
欠損・破損・未知形式はすべて fail-closed（陳腐扱い）にする。

parallel.py / preview.py と同じ方式で、Project インスタンスを第1引数に受ける
自由関数を提供する（Project は import しない＝循環 import を起こさない）。
ffmpeg を実際に起動する段（`_render_layer_to_cache`）だけは project.py に
残してあり、ここは「何を作るか」「使ってよいか」を決めるだけ。

project.py 側は、外部（viz.py・テスト）がインスタンス経由で呼ぶ関数を
クラス本体でそのままメソッドへ束縛する（薄いラッパ関数を挟まないのは、
スタックフレームを増やさず `_warn` の stacklevel を従来どおりに保つため）。
"""

import os
import json
import builtins as _builtins
import concurrent.futures as _futures

# --- scriptvedit 内モジュール（循環しないので先頭で import する）---
from scriptvedit.cache import _file_fingerprint, _layer_cache_encode_args, _layer_cache_paths
from scriptvedit.filters.video import _build_input_args, _build_overlay_chain
from scriptvedit.nametags import _layer_objects, _meta_cues, _meta_rows, layer_cues, layer_rows
from scriptvedit.wheremap import _meta_scenes, layer_scenes, layer_where
from scriptvedit.objects import Object, _register_object
from scriptvedit.plugins import _EFFECT_PLUGINS
from scriptvedit.timeline import _AnchorMarker, _anchor_refs
from scriptvedit.warn import _warn


def _layer_cache_paths_for(project, spec):
    """spec の品質を反映したレイヤーキャッシュパスを返す（呼び出し側の取り違え防止）"""
    return _layer_cache_paths(spec["filename"], project, spec.get("cache_quality"))


def _validate_cache_specs(project):
    """解決済み Plan でキャッシュの適用条件と外部アンカー依存を検証する。"""
    project._layer_external_anchors = {}
    visual = [(i, o) for i, o in enumerate(project.objects)
              if isinstance(o, Object) and o.has_video]
    visual_by_index = dict(visual)
    # 他レイヤーも同時に1枚へ畳まれる場合の順序を先に求める。
    # auto は片側だけ命中しうるので、後段では未圧縮側との比較も残す。
    cached_order = {}
    for spec, (start, end, _) in zip(project._layer_specs, project._layers):
        if spec["cache"] != "off":
            for i in range(start, end):
                cached_order[i] = (spec["priority"], start)
    for layer_index, spec in enumerate(project._layer_specs):
        if spec["cache"] == "make" and project._render_window is not None:
            raise ValueError(
                "部分レンダでは cache='make' を使えません。全編用キャッシュへ"
                "部分的な素材を保存しないため、cache='off' にするか、"
                "start/end を外して全編をレンダしてください。")
        if layer_index < len(project._layers):
            start, end, _ = project._layers[layer_index]
            refs = set()
            for item in project.objects[start:end]:
                # until・@・anchor(名前, at=) が参照するアンカー名（Cue の名前も拾う）
                refs |= _anchor_refs(getattr(item, "_until", None))
                refs |= _anchor_refs(getattr(item, "_fixed_start", None))
                if isinstance(item, _AnchorMarker):
                    refs |= _anchor_refs(item.at)
            # このレイヤーのカメラつきの場面の動きの at・land（アンカー名・Cue。scene M4）。
            # 焼いた webm には動きのコマが入るので、別のレイヤーの時刻が動けば作り直す
            for sc in getattr(project, "_scenes", None) or []:
                if sc._layer_file == spec["filename"]:
                    for z in sc._zooms:
                        refs |= _anchor_refs(z.at) | _anchor_refs(z.land)
            # 正規リゾルバの結果だけを控える。Render pass で Object を
            # キャッシュへ置き換えても Plan の依存が失われないようにする。
            project._layer_external_anchors[spec["filename"]] = {
                name: project._anchors[name] for name in sorted(refs)
                if name in project._anchors
                and project._anchor_defined_in.get(name) != spec["filename"]
            }
            if spec["cache"] != "off":
                for i in range(start, end):
                    obj = visual_by_index.get(i)
                    # 上書きの無い Object は外部との順序を変えない。
                    # 通常レイヤーでは全 Object 対の比較を省く。
                    if obj is None or obj.priority == spec["priority"]:
                        continue
                    for j, other in visual:
                        if start <= j < end:
                            continue
                        before = (obj.priority, i) < (other.priority, j)
                        own_after = (spec["priority"], start)
                        after = own_after < (other.priority, j)
                        both_after = own_after < cached_order.get(j, (other.priority, j))
                        if before != after or before != both_after:
                            raise ValueError(
                                f"レイヤー '{spec['filename']}' は Object の priority "
                                "上書きにより他レイヤーとの重なり順が変わるため、"
                                "レイヤーキャッシュを使えません。cache='off' にするか、"
                                "Object を同じ priority の別レイヤーへ分けてください。")
        if spec["cache"] == "use":
            webm_path, json_path = project._layer_cache_paths_for(spec)
            if not os.path.exists(webm_path):
                raise FileNotFoundError(
                    f"キャッシュファイルが見つかりません: {webm_path}\n"
                    f"レイヤー '{spec['filename']}' に cache='use' が指定されていますが、"
                    f"先に cache='make' でキャッシュを生成してください。"
                )


def _current_layer_sources_meta(project, filename):
    """レイヤーの「現在の」依存集合（正規化パス → 内容指紋）を構築する。

    キャッシュ書き込み時のメタと同じ規則で作り、鮮度判定はこの現在集合と
    メタの**完全一致**で行う。旧メタに載っている依存だけを再検査する方式だと、
    環境変数等でレイヤーが参照する素材を a→b へ切り替えたとき、a が無変化な
    だけで fresh と誤判定し旧映像を使い続ける（監査 issue #16 P0）。
    指紋を取得できない依存は None（呼び出し側で stale 扱い＝fail-closed）。
    """
    meta = {}
    for src in project._layer_sources.get(filename, []):
        key = str(src).replace("\\", "/")
        if key.startswith("text://"):
            # text系の合成ソースは実体ファイルを持たないが、名前自体が
            # テキスト内容+スタイルのハッシュで一意（_text_synthetic_source）。
            # 名前を指紋として記録する。None のままだと fail-closed により
            # text を含むレイヤーが永遠に fresh にならない。テキスト内容の
            # 変更は名前（キー）の変化として完全一致比較で検出される。
            # フォント実ファイルは別途 _layer_sources に登録済み（issue #16 P2）
            meta[key] = key
            continue
        try:
            meta[key] = _file_fingerprint(src)
        except (OSError, TypeError):
            meta[key] = None
    # 登録済みプラグインのソース（書き込み側と同じ粗い粒度・安全側）
    for plug in _EFFECT_PLUGINS.values():
        src_file = getattr(plug, "source_file", None)
        if not src_file:
            # 定義元ファイルを持たないプラグイン（REPL / exec(<文字列>) /
            # zip 同梱）。以前は continue で依存集合から丸ごと外れ、
            # ビルダーを書き換えてもレイヤーキャッシュが陳腐化しなかった
            # （監査 項目22b）。バイトコード指紋を鍵として載せる。
            meta[f"plugin://{plug.name}"] = getattr(plug, "code_ffp", None)
            continue
        key = str(src_file).replace("\\", "/")
        try:
            meta[key] = _file_fingerprint(src_file)
        except (OSError, TypeError):
            meta[key] = None
    return meta


def _layer_cache_is_fresh(project, spec):
    """anchors.jsonに記録された依存（素材FFP・解決済みparam）と現状を比較して鮮度判定

    メタの欠損・破損・未知形式は fail-closed（=陳腐扱い）。fail-open にすると
    書きかけ・欠損メタの成果物が「常に新鮮」と誤判定され、依存変更を
    取りこぼす（issue #13 P2-7）。後方互換の旧形式救済はしない（方針どおり）。
    audio_sources の無いメタ（音声の控えを書く前の旧形式）も陳腐扱いで、
    cache='auto' はレイヤーを実行し直し、cache='use' は再生成を促す警告を出す。
    比較は「現在の依存集合とメタの完全一致」（キー集合の増減・差し替えも検出。
    監査 issue #16 P0）。
    """
    _, json_path = project._layer_cache_paths_for(spec)
    if not os.path.exists(json_path):
        return False  # 成果物と完了メタの整合を必須化（メタ欠損=不完全）
    try:
        with open(json_path, encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, json.JSONDecodeError):
        return False  # 破損メタ
    if (not isinstance(meta, dict) or "sources" not in meta
            or "audio_sources" not in meta):
        return False  # 未知形式・sources無し・音声の控えの無い旧形式
    # パース済みメタを保持し、_load_cached_layerでの再読込をスキップする
    project._layer_meta_cache[json_path] = meta
    current = project._current_layer_sources_meta(spec["filename"])
    if any(ffp is None for ffp in current.values()):
        return False  # 現在の依存に指紋不能なものがある（fail-closed）
    if current != (meta["sources"] or {}):
        return False  # 依存の追加・削除・差し替え・内容変化のいずれか
    # 解決済み param の比較（plan passが常にライブ実行するため、
    # 現在値は project._layer_params に揃っている）
    if meta.get("params", None) != project._layer_params.get(
            spec["filename"], {}):
        return False
    if meta.get("external_anchors", {}) != getattr(
            project, "_layer_external_anchors", {}).get(spec["filename"], {}):
        return False
    return True


def _should_use_cache(project, spec):
    """キャッシュ利用判定"""
    cache = spec["cache"]
    if cache == "use":
        if not _layer_cache_is_fresh(project, spec):
            _warn(project,
                  f"レイヤーキャッシュの素材が更新されています: {spec['filename']}。"
                  f"cache='make' で再生成してください"
                  f"（cache='use' 指定のため続行します）。")
        return True
    if cache == "auto":
        webm_path, _ = project._layer_cache_paths_for(spec)
        # 素材更新済みの古いキャッシュは使わず再実行
        return os.path.exists(webm_path) and _layer_cache_is_fresh(project, spec)
    return False  # off, make


def _load_cached_layer(project, spec):
    """キャッシュからObject生成 + anchors.jsonマージ"""
    webm_path, json_path = project._layer_cache_paths_for(spec)
    start_idx = len(project.objects)
    # キャッシュwebmをObjectとして生成。
    # __init__ を通さない（自動登録・media_type 判定・web 検証を避けるため）ので
    # Object._bare で作る（属性の初期値は _init_fields が __init__ と同じものを置く）。
    # これはタイムラインに載る本物の Object。キャッシュの webm は映像だけ
    # （_build_layer_cache_cmd が映像のラベルだけを -map する）なので has_audio=False を
    # 明示する（ここへ来るのは webm が在るときだけで、未判定にしても probe の結論は
    # 同じ False だが、has_audio を読んだときに webm へ ffprobe が余計に走る）。
    cached_obj = Object._bare(webm_path, "video", has_video=True, has_audio=False)
    cached_obj.priority = spec["priority"]
    # 再生した印（p.audit() はこのレイヤーの中身を見ないので layer-cache-uninspected を出す）
    cached_obj._cache_replay = spec["filename"]
    # anchors.jsonからduration/anchorsを読み込み
    # （_layer_cache_is_freshでパース済みならそのメタを流用し二重読みを避ける）
    cache_meta = project._layer_meta_cache.get(json_path)
    if cache_meta is None and os.path.exists(json_path):
        with open(json_path, encoding="utf-8") as f:
            cache_meta = json.load(f)
    if cache_meta is not None:
        cached_obj.duration = cache_meta.get("duration")
        for name, time_val in cache_meta.get("anchors", {}).items():
            project._anchors[name] = time_val
            project._anchor_defined_in[name] = spec["filename"]
    # 名札の行と語の Cue は、作ったときにメタへ控えた分から出す（このレイヤーは実行しないので、
    # Object も語の Cue も無い）。どちらもこの再生の Object ごとに控え、nametags.rows が再生の
    # Object の位置に行を出し、nametags.cues が語の持ち主（owner。そのレイヤーの行の添字）を
    # 行の ID へ引く（p.audit() の cue-approx も cues を読む）。控えの無い古いメタ（base M2 より
    # 前）・壊れた控えは行・語を出さない（鮮度には使わない。出力と鍵は変わらないため）
    meta = cache_meta if isinstance(cache_meta, dict) else {}
    project._layer_cache_rows[id(cached_obj)] = _meta_rows(meta.get("nametags"))
    project._layer_cache_cues[id(cached_obj)] = _meta_cues(meta.get("cues"))
    # 時刻表の場面の行も控えから出す（このレイヤーの with scene(...) は実行されないため）
    project._layer_cache_scenes[id(cached_obj)] = _meta_scenes(meta.get("scenes"))
    filename = spec["filename"]
    audio_sources = project._layer_audio_sources.get(filename, [])
    unknown_audio_sources = project._layer_unknown_audio_sources.get(filename, [])
    if filename not in project._layer_audio_sources and cache_meta is not None:
        # このレンダでレイヤーを実行していない（Plan pass を経ずに再生した）ときは
        # メタの控えを使う。控えの無い旧形式のメタは鮮度の判定で陳腐扱いになる
        # （_layer_cache_is_fresh）ので、素材を probe して補うことはしない
        audio_sources = cache_meta.get("audio_sources", [])
        unknown_audio_sources = cache_meta.get("unknown_audio_sources", [])
    if audio_sources or unknown_audio_sources:
        if unknown_audio_sources:
            details = list(audio_sources) + list(unknown_audio_sources)
            _warn(project,
                f"レイヤーキャッシュを再生しますが、ffprobeで音声の有無を"
                f"確認できない動画があるため音声が脱落する可能性があります "
                f"(cache='{spec['cache']}', {spec['filename']}): "
                f"{', '.join(details)}。"
                f"音声素材を cache='off' の別レイヤーへ分離してください。")
        else:
            _warn(project,
                f"レイヤーキャッシュを再生するため音声が脱落します "
                f"(cache='{spec['cache']}', {spec['filename']}): "
                f"{', '.join(audio_sources)}。"
                f"音声素材を cache='off' の別レイヤーへ分離してください。")
    # 登録の連番（_serial）も振る（nametags.rows が、控えた行をこの位置の作った順に並べる）
    _register_object(project, cached_obj)
    end_idx = len(project.objects)
    project._layers.append((start_idx, end_idx, spec["priority"]))
    project._stamp_layer_origin(start_idx, end_idx, spec["filename"])


def _get_layer_data(project, spec_index):
    """指定レイヤーのオブジェクト群と、そのレイヤーが定義したアンカーを返す。

    アンカーは**正規リゾルバ(_resolve_anchors)が解決済みの project._anchors**
    から「このレイヤーが定義した名前」だけを切り出す。所有レイヤーは
    timeline.py の _register_anchor_owner が _anchor_defined_in に記録済みで、
    明示 anchor() も名札の生成アンカー（X.start / X.end）も
    場面の X.start / X.end も同じ経路を通る。他レイヤーのアンカーを混ぜると、
    キャッシュ再生時に「そのレイヤーが定義していない時刻」まで復元してしまう。

    以前はここに独自の時刻走査があり、_AnchorMarker / _ScenePad / _advance
    しか解釈しなかった。名前つきの Object が生む X.start・X.end、`@`
    (_fixed_start)、`>>`(_start_after)、until() を一切扱わないため、
    正規リゾルバが {'A.start': 0, 'A.end': 2} を出す構成でも anchors.json へ
    空の辞書を書いていた。その結果 cache='make' したレイヤーを cache='use'
    で再生すると、別レイヤーの until('A.end') が「未定義のアンカー」で落ちるか
    時刻が静かにずれる。二重実装をやめ、正規リゾルバの結果だけを正とする。

    呼び出し経路は _collect_cache_cmds（dry_run）と _render_layer_to_cache /
    _build_layer_cache_cmd（実レンダ）だけで、どちらも
    _execute_render_pass の _resolve_anchors 完了後に走るため
    project._anchors は確定済み。
    """
    # _layersのインデックスはspec_indexに対応
    if spec_index >= len(project._layers):
        return [], {}
    start_idx, end_idx, _ = project._layers[spec_index]
    objects = project.objects[start_idx:end_idx]
    filename = project._layer_specs[spec_index]["filename"]
    anchors = {name: time_val for name, time_val in project._anchors.items()
               if project._anchor_defined_in.get(name) == filename}
    return objects, anchors


def _nametag_meta(project, spec_index):
    """cache='make' のメタ（anchors.json）に足す名札の行と語の Cue の記録。

    "nametags": nametags.layer_rows（Object ごとの生の行。開始秒とレンダの尺つき。自動の葉は
    再生のときに rows が数え直す）、"cues": nametags.layer_cues（say.at("語") の語・精度・解いた
    秒・持ち主のこのレイヤーの行の添字）。行には "where"（wheremap.layer_where。時刻表の矩形・
    動きの区間・鳴っている区間・部品・コマ）も足し、"scenes"（wheremap.layer_scenes。このレイヤーの
    場面の行）も控える。
    再生（_load_cached_layer）はここから行と語を出す。鮮度の判定には使わない（どちらも
    出力に効かない。名札・語の書き方で鍵を変えない）。_render_layer_to_cache が、レイヤーの
    時刻を解いた後（_resolve_anchors の後）に呼ぶ。
    """
    rows = layer_rows(project, spec_index)
    # 時刻表（review W）の矩形・動きの区間・鳴っている区間・部品を行に控える（再生した
    # レイヤーの行は控えから出す。控えの無い古いメタは unknown）。鍵・鮮度には使わない
    for raw, where in zip(rows, layer_where(project, _layer_objects(project, spec_index))):
        raw["where"] = where
    meta = {"nametags": rows, "cues": layer_cues(project, spec_index)}
    if spec_index < len(project._layers):
        start, end, _ = project._layers[spec_index]
        meta["scenes"] = layer_scenes(project, start, end)
    return meta


def _collect_cache_cmds(project):
    """dry_run用のキャッシュ生成コマンド辞書構築。

    必ず _collect_checkpoint_cmds の後に呼ぶこと（実レンダの
    _generate_pending_caches と同じオブジェクト状態＝チェックポイント
    適用後を見るため）。順序は _collect_all_extra_cmds が保証する。
    """
    cache_cmds = {}
    for i, spec in enumerate(project._layer_specs):
        # "make" は常に生成（"auto" はキャッシュ有無に関わらず生成コマンドを持たない）
        if spec["cache"] == "make":
            webm_path, _ = project._layer_cache_paths_for(spec)
            cmd = project._build_layer_cache_cmd(i, webm_path)
            cache_cmds[webm_path] = cmd
    return cache_cmds


def _generate_pending_caches(project):
    """レイヤーキャッシュ生成を実行（独立レイヤーは ThreadPoolExecutor で並列）"""
    pending = [i for i, spec in enumerate(project._layer_specs)
               if spec["cache"] == "make"]
    if not pending:
        return
    for i in pending:
        project._note_planned_artifact(
            project._layer_cache_paths_for(project._layer_specs[i])[0])
    workers = _builtins.min(project._parallel_workers(), len(pending))
    if workers <= 1 or len(pending) == 1:
        for i in pending:
            project._render_layer_to_cache(i)
        return
    # 各レイヤーキャッシュは独立（相互に入力参照しない）ため並列化して差し支えない
    print(f"レイヤーキャッシュを並列生成: {len(pending)}件 (workers={workers})")
    errors = []
    with _futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(project._render_layer_to_cache, i): i for i in pending}
        for fut in _futures.as_completed(futs):
            try:
                fut.result()
            except Exception as e:  # 1件失敗しても他の結果は確定させる
                errors.append((futs[fut], e))
    if errors:
        i, e = errors[0]
        raise RuntimeError(
            f"レイヤーキャッシュ生成に失敗しました "
            f"({project._layer_specs[i]['filename']}): {e}") from e


def _build_layer_cache_cmd(project, spec_index, webm_path):
    """レイヤーキャッシュ用ffmpegコマンド（透過を保つ中間ファイル）

    エンコード設定は spec の cache_quality で決まる（_LAYER_CACHE_QUALITY）。
    webm_path: 出力先パス。呼び出し側で計算して渡す
    （_layer_cache_pathsはFFP依存のため、二重計算するとレイヤーファイルの
    mtime変化等で構築時と実行時のパスが食い違うおそれがある）。
    拡張子は品質ごとに異なる（draft/balanced=.webm, lossless=.mkv）。
    """
    spec = project._layer_specs[spec_index]
    objects, anchors = project._get_layer_data(spec_index)
    # 本レンダと同じく priority ソート + 映像を持つオブジェクトのみ合成
    renderable = sorted(
        [o for o in objects if isinstance(o, Object) and o.has_video],
        key=lambda o: o.priority)
    # レイヤーキャッシュは映像のみ保存するため、既知の音声と判定不能動画を警告
    audio_sources = project._layer_audio_sources.get(spec["filename"], [])
    unknown_audio_sources = project._layer_unknown_audio_sources.get(
        spec["filename"], [])
    if audio_sources or unknown_audio_sources:
        details = list(audio_sources) + list(unknown_audio_sources)
        status = ("音声はキャッシュ再生時に脱落します" if not unknown_audio_sources
                  else "音声がキャッシュ再生時に脱落する可能性があります")
        _warn(project,
            f"レイヤーキャッシュ ({spec['filename']}) は映像のみ保存します。"
            f"{status}: {', '.join(details)}\n"
            f"回避策: 音声を持つ素材は cache を付けない別レイヤーに分離してください"
            f"（透過VP9への音声多重化はレイヤー内amix/adelay/duck_underの"
            f"再現が必要で本ウェーブでは見送り）。")

    dur = project.duration or project._calc_total_duration()

    inputs = []
    filter_parts = []

    # 入力0: 透明キャンバス
    inputs.extend([
        "-f", "lavfi",
        "-i", f"color=c=black@0.0:s={project.width}x{project.height}:d={dur}:r={project.fps},format=rgba",
    ])

    current_base = "[0:v]"

    input_map = {}
    for i, obj in enumerate(renderable):
        input_map[id(obj)] = i + 1
        inputs.extend(_build_input_args(obj, project.fps))
    # 合成のループは3経路で共通（T8。u 正規化の分母は本レンダと同じ _resolve_obj_duration。
    # レイヤー全体尺の fallback だと cache の有無でアニメ速度が変わる）
    parts, current_base = _build_overlay_chain(project, renderable, input_map, current_base)
    filter_parts.extend(parts)

    cmd = ["ffmpeg", "-y"]
    cmd.extend(inputs)

    if filter_parts:
        cmd.extend(["-filter_complex", ";".join(filter_parts)])
        cmd.extend(["-map", current_base])

    # 品質段階に応じたエンコード引数（draft/balanced=VP9 alpha, lossless=FFV1）
    cmd.extend(_layer_cache_encode_args(spec.get("cache_quality")))
    cmd.extend(["-t", str(dur), webm_path])
    return cmd
