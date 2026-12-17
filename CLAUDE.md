# CLAUDE.md — コーディングAI向けの作業ガイド

このリポジトリで作業する AI（Claude Code / Grok CLI 等）が、最初から正しい前提で
動けるようにするための文書。**まず「2. 最初に読むもの」を実行すること。**

## 1. プロジェクト概要

Python の DSL で動画を構成し、ffmpeg でレンダリングするライブラリ。

- **1ファイル = 1レイヤー**。`main.py` が構成（設定・レイヤー順・出力）だけを持ち、
  各レイヤー `.py` が素材とエフェクトを宣言する。
- 演算子オーバーロードによる DSL: `<=` 適用 / `&` Effect連結（AudioEffect 同士も `&`。
  Effect と AudioEffect は混ぜられず TypeError なので別々に `<=`）/ `|` Transform連結 /
  `~` 品質ヒント / `+` force / `-` cache off。`~` は内容を削除せず、軽い代替を
  持たない op では通常と同一の処理を警告なしで行う（音声削除は `adelete()`）。
  タイムライン系: `obj[2:5]` 素材切り出し（素材時間）/ `obj @ 12` 絶対配置
  （タイムライン時間・非進行）/ `a >> b` 直後連結（pause.time() を挟める）/
  `obj * n` リピート / `-obj` 逆再生（`reverse()` の糖衣）。
  **`-` は被演算子で意味が変わる**: Transform / Effect（とそのチェーン）なら policy="off"、
  Object なら逆再生。スライス・`* n`・`-obj` は Object を破壊的に変更して同じ Object を返す。
- **Cue（後で解ける時刻）**: `obj.start` / `obj.end` / `obj.at(秒)`・`say.start` / `say.at("語")`
  （narrate の語り。持ち主は `say.audio`）・`scene.start` / `scene.end` / `scene.at(秒)`・
  `cue("アンカー名")`。`Cue ± 秒` は Cue、同じ持ち主・同じ端の `Cue − Cue` は秒（float）。
  `@`・`until`・`show_until`・`pause.until`・`p.marker`・`anchor(名前, at=)` が数値・アンカー名・
  Cue を受け、図の中の秒（図の `at=`・`sfx(at=)`）は float だけ（語へは `Cue − Cue`）。
  語りの文を直すと、語に着いた物が付いて動く（§5「Cue」）。
- **名札と部品**: `obj.tag(名前, **info)` は名札（ID は「文脈/名前」。文脈は Object を作ったときの
  `with scene(...)` と `with tag(名前, **info):` の入れ子）。名前は同じ文脈で一意で、アンカー
  「ID.start」「ID.end」を兼ねる。名札の無い Object は自動の「文脈/種類#n」（手掛かりで、正ではない）。
  `obj.part(name, rect, at=, until=, text=, …)` は図・絵の列の中の要素の申告。名札・info・site・部品・
  文脈は**どの鍵にも入れない**（§5「名札と部品」）。
- レイヤー .py の中で作った `Object` は exec 中に `Project` へ**自動登録**される。
  `p.objects.append()` の手動追加はしない（render 時のレイヤー再実行で消える）。
- **タイムラインの順次カーソルはレイヤーごとに 0 秒へリセットされる**
  （`project.py` の `_resolve_anchors`）。**レイヤー内は順次・レイヤー間は並行**で、
  総尺は全レイヤーの最大値。別レイヤーのものを後ろに置きたいときは
  `pause.time()` / `obj @ t`（`@ "名前.end"` も可）/ 名札 `obj.tag("名前")` + `pause.until("名前.end")`
  （場面なら `scene("名前")` の `"名前.end"`）を使う。
  `a >> b` は**同じレイヤーの中だけ**（先行 Object を変数で参照するが、レイヤー .py は
  それぞれ別の名前空間で exec されるので別レイヤーの Object は見えない）。
  これは DSL で最も事故が多い規則なので `describe` の constraints
  （`layer_timeline_independent`）にも載せてある。
- **Object はコンストラクタを呼んだ時点のカーソル位置で登録される**（`Object.__init__`、
  text 系は `text.py` の `_new_text_object` が `objects._register_object` で登録し、
  `_resolve_anchors` はこの登録順で順次カーソルを進める）。
  後から呼んだ `time()` / `show()` では並び順は動かない。音声 `v` を作って `v.time(4)` した後に
  字幕 `text()` を作ると字幕は4秒後ろへずれるので、**字幕の text を先、音声 Object を後に作る**
  （または `narrate()`）。describe の constraints（`object_registered_at_creation`）にも載せてある。
- **priority が同じ Object は登録順に重なる**（`sorted(key=priority)` が安定ソートなので、
  `p.layer()` を呼んだ順・レイヤー内は作った順で、後が上）。
- パッケージ本体は `src/scriptvedit/`（70モジュール。`effects/`・`filters/` の中を含め、`__init__.py`・`__main__.py` と、Blender の中で動く `templates/blender/` の .py を除いた .py の数）。`pip install -e .` で
  どのディレクトリからでも `from scriptvedit import *`。

## 2. 最初に読むもの（最重要）

**本体ソースを全部読む必要はない。** 使える機能・シグネチャ・制約は
ケイパビリティ・マニフェストとして機械可読で取得できる。

```bash
python -m scriptvedit describe                        # 全機能を JSON で
python -m scriptvedit describe --format md            # 人間/AI が読みやすい Markdown
python -m scriptvedit describe --kind effect          # 種別で絞る
python -m scriptvedit describe --name fade            # 単一エントリだけ
```

`--kind` は audio_effect / class / effect / expr / factory / meta / object_method /
plugin / project_method / transform。

出力に含まれるもの:

- `usage` … 概念・main スクリプト雛形・レイヤー雛形・DSL・Expr・**プラグイン雛形**・CLI
- `constraints` … 守らないと壊れる制約（severity: error/warning/info）
- `effects`(40) / `transforms`(8) / `audio_effects`(8) / `factories`(54) /
  `objects`(20) / `object_methods`(12) / `project_methods`(16) / `expr`(101) / `plugins`(3)
  （件数は変動する。正は `describe` の実測で、整合は tests/test_issue17_docs.py が検証する）

組み立て役を返すファクトリ（annotate / chart / flow_graph / flow_tree / geomap / glint / globe /
slots / timeline）の項には `methods`（組み立て役の公開メソッドの名前・シグネチャ・要約。
`box` / `spin` など、build() までに呼ぶもの）が付く。
各 Effect エントリには `bakeable` フィールドがあり、キャッシュに焼けるかが分かる。
Effect / Transform / AudioEffect の `respects_fast_hint` は、その op が `~` の
軽い代替処理を実装しているかを示す。**現時点で true の op は1つも無い**
（`cache.py` の `_FAST_HINT_OPS` が空集合）。§5 の `~` の契約は
「軽い代替を実装したときに何を同時に更新するか」を定めた拡張点であって、
いま `~` を付けても出力もキャッシュ鍵も一切変わらない。

describe の中身を足すときは、**手書きの補助テーブルは `manifest_data.py`**
（choices / notes / constraints / usage 等の純データ）、**導出ロジックは `manifest.py`**。
この分担を守らないと manifest.py がまた肥大化する。

その他の CLI: `python -m scriptvedit new <path>`（プロジェクト雛形生成）、
`python -m scriptvedit cache`（統計/GC/全削除）、
`python -m scriptvedit watch`（変更監視して再実行）、
`python -m scriptvedit fetch naturalearth <名前> --bbox 南,西,北,東 --out <GeoJSON>`（Natural Earth の
地図のデータを公式の配布元から1回取って範囲の地物を GeoJSON に。geomap の shapes 用。ネットに出る）。

補足として `README.md` に DSL 記法と設計思想がまとまっている。

## 3. 開発ワークフロー

```bash
pip install -e .[all]      # コアは標準ライブラリのみ。extras: morph/figures/web/beat/tts/tools
pytest tests/              # 全テスト（約5分）
pytest tests/test_real_render.py --realrender  # 実レンダ回帰（選抜。CIと同じ）
pytest tests/test_fx_slots.py -k golden --golden-update  # 図の金型の作り直し（§5「図解アニメ」）
pytest tests/test_parallel_cmds.py         # 並列レンダのコマンドの控え（tests/snapshots/parallel/）
pytest tests/test_api_surface.py           # 公開 API の表面の控え（tests/snapshots/api_surface.txt）
pytest tests/test_framekit.py tests/test_fx_*.py --figure-hash=<リポジトリの外>/before.json  # 図の画素の控え（下記）
python tests/render_all.py # 実レンダリング全件（重い。出力は tests/output/）
python scripts/check_unused_imports.py   # 未使用importの検出（CIでも実行）
python scripts/check_import_cycles.py    # 循環import（SCC）の規模と葉のモジュールのチェック
```

未使用 import は CI で失敗にする。存在確認のためだけの import は `# noqa` を
付けて意図を示す（`__init__.py` の再エクスポートは対象外）。

出力を変えない整理（リファクタリング）の物差しは3つある。どれも作り直しは差分を目で見てから:

- **並列レンダのコマンドの控え**（`tests/test_parallel_cmds.py`）。dry_run は parallel を
  見ないので、並列レンダのチャンクと音声レグのコマンドはスナップショットに出ない。
  spec 3つ（test138 動画と字・test11 焼く Effect・test17 音声）を dry_run した後の
  Project から、チャンク2つ（`[0, n//2)` と `[n//2, n)`。n は `_output_frame_count`）と
  音声レグのコマンドを組んで `tests/snapshots/parallel/<名前>.json` と比べる
  （正規化は test_snapshot.py と同じ。同じ spec を2回組んで同じこと＝決定性も見る）。
  cold / warm は `test_parallel_cmds_cold_warm` が見る: 作業ディレクトリを tmp_path へ移し
  （`__cache__` は cwd 相対）、空の `__cache__` で組んだコマンドと、dry_run の cache 側の
  コマンド（チェックポイント）を実際に走らせた後に組んだコマンドが、どちらも同じ控えに通ること
  （実レンダの並列レンダは warm の状態でチャンクを組む。リポジトリの `__cache__` には触らない）。
  作り直しは `pytest tests/test_parallel_cmds.py --snapshot-update`。
- **公開 API の表面**（`tests/test_api_surface.py`）。describe の全項（plugins を除く）と、
  組み立て役のメソッド（`annotate.box` など）・クラスの項のメソッド（`Group.time`・
  `Pause.until` など）を「kind・名前・シグネチャ」の1行ずつ、名前順に
  `tests/snapshots/api_surface.txt` と比べる。`**kwargs` で受ける引数（シグネチャに出ず、
  `manifest_data.py` の補助テーブルにだけあるもの。`morph_to.at`・`Project.configure.width`
  など）も kind `kwarg`・「引数名=既定値」の行で入る。引数の名前・並び・既定値を変えると
  差分に出る（利用側の直しが要る変更は `CHANGES.md` の表にも足す。`**kwargs` の引数を
  改名したら補助テーブルも直す）。クラスのメソッドのうち、組み込みの例外から継ぐもの
  （Python の版で変わる）・ほかの項と同じ名前のもの（`Object.time` は object_methods の項）・
  項のある基底から継いだもの（`Const.smooth` は `Expr.smooth`）は入れない。
  作り直しは `pytest tests/test_api_surface.py --snapshot-update`。
- **図の画素の控え**（`--figure-hash=<path>`。`tests/conftest.py`）。指定したときだけ
  `framekit.draw_frame` を包み、テスト（nodeid）ごとに描いた全コマの sha256 を呼んだ順に
  集めて JSON へ書く。金型は閾値つきで、フォントの違う環境では skip するので、図に触れる
  段では同じ PC で前後の JSON を比べる（段を入れた後の `--figure-hash=<リポジトリの外>/after.json`
  の結果と、ファイルごと一致すること）。JSON はリポジトリの外へ書く（中のパスと `.json`
  以外は使い方の誤りとして止める）。テストの失敗・収集の失敗・記録が0件のときは JSON を
  書かず（同じパスの古い JSON は消す）、終了コードを0以外にする。`tests/test_fx_*.py` の
  展開はシェル任せなので、展開しない PowerShell・cmd では Git Bash などで走らせる。

### import の書き方（循環 import と「末尾 import」）

**scriptvedit 内の import は原則としてファイル先頭に書く。**
かつて全モジュールが1つの巨大な循環（SCC サイズ 19）に入っており、その回避策として
「scriptvedit 内 import はファイル末尾に書く」という不文律があったが、
`context.py` の新設（「現在の Project」を葉モジュールへ分離）で SCC は **7** まで縮んだ。
先頭 import に戻せるものは戻してある。

末尾 import が残ってよいのは、**同じ SCC に属するモジュール同士の import だけ**:

```
SCC(7) = cache / ffmpeg / filters.video / objects / plugins / text / timeline
```

この7つの相互 import のみ、ファイル末尾の
`# --- 循環 import の回避（同一 SCC のモジュールのみ末尾で束縛…）---` ブロックに置く。
それ以外（SCC 外→SCC 内、SCC 内→SCC 外、SCC 外同士）は必ず先頭 import にする。

`python scripts/check_import_cycles.py` が Tarjan で SCC を測り、
既定の上限（7）を超えたら失敗する。**モジュールを足して循環が育ったらここで落ちる。**
同じスクリプトが葉のモジュール（`_LEAF_MODULES`: `context` / `warn` / `regex_vm`）を検査し、
scriptvedit 内の import（パッケージ本体・相対 import・関数の中の import を含む）が
1つでも増えたら失敗する。
新しい循環を作りそうになったら、まず「共有している状態や定数を葉モジュール
（`context.py` / `state.py`）へ出せないか」を検討すること。

- `context.py` は **scriptvedit 内 import ゼロの葉**。`current_project()` /
  `activate()` / `push_exec()` / `pop_exec()` / `exec_parent()` / `in_layer_exec()` /
  `is_project()` と、文脈のスタック `_scope`（`with scene(...)` と `with tag(...)` の入れ子）の
  `push_scope()` / `pop_scope()` / `swap_scope()`（レイヤーの実行の頭で `swap_scope([])` する）・
  `current_scope()`（Object を作ったときに文脈を控える写し）を持つ。
  ここに依存を足すと集約した意味が消えるので、**絶対に import を増やさない**。
- `warn.py`（`_warn` / `_WARN_LOCK`）も同じ扱いの葉。レイヤーキャッシュを
  `layercache.py` へ分離したとき「project.py を import せずに警告を出す」必要が生じて
  切り出した。ここにも **import を増やさない**。
- `Project._current` / `Project._exec_stack` というクラス属性は**廃止**した。
  現在の Project は `from scriptvedit.context import current_project` で読む。
- `project.py` は純粋な sink（誰からも import されない）。例外は
  `__init__.py` の再エクスポートと `manifest.py`（`_inspect.getmembers(Project)` で
  型そのものが要る）の2つだけ。
  `objects.from_project` の型判定は `context.is_project()` 経由にしてあり、
  project.py がクラス定義直後に `register_project_class(Project)` で注入する。
  **sink であることは分割の武器でもある**: `parallel.py` / `preview.py` /
  `checkpoint.py` / `layercache.py` / `audiograph.py` は「`project` を第1引数に取る自由関数」として
  project.py から抽出されており、SCC を増やさずに済んでいる。
  project.py から何かを切り出すときはこの型に従うこと。
- morph（PIL/numpy）等 **optional 依存の遅延 import は関数内のままでよい**
  （循環回避ではなく依存の遅延ロードが目的なので、この規約の対象外）。

### スナップショットテスト

`tests/test_snapshot.py` は ffmpeg コマンド列を `tests/snapshots/*.json` と突き合わせる。

```bash
pytest tests/test_snapshot.py --snapshot-update   # 再生成
```

**再生成前に必ず差分を目視確認すること。** 意図しないコマンド変化を
スナップショットごと上書きしてしまうと、退行がテストをすり抜ける。

ffprobe・フォント・gitignore 対象の大容量素材・edge-tts またはネットワークが無い
環境では、依存するテストだけを `pytest.skip` にする。スキップを
PASS として返してはいけない。`test91` の数式 PNG 内容差が下流の
checkpoint 鍵に伝播する環境差は、比較時にその鍵だけを正規化する。
数式パスやフィルタ文字列の実質差分、保存/update 時の具体ハッシュは残す。
同じ理由で、鍵にフォントの内容指紋か Pillow の版が入る生成物（text_image の PNG・
図解アニメの frames の .mov・それを入力にした fly_to の flight）も、比較時だけ鍵ハッシュを
畳む（`_TEXT_IMAGE_DEPENDENT_TESTS` / `_FIGURE_FONT_DEPENDENT_TESTS`）。畳むと同じ種類の
生成物どうしの dict のキーがぶつかるので、正規化は dict を「キーと値の組の並べ替えた列」に
してから比べる（片方が黙って消えない）。

**スナップショットの限界: dry_run は寸法を予測できない。** `formula()` の数式PNGは
dry_run 時点で未生成のため `base_dims=None` になり、`scale` の
pad（SEGVバリア, §4.1）が付かないコマンドになる。**formula + scale の pad 経路は
実レンダでしかカバーできない** ので、CI でも回る `pytest tests/test_real_render.py --realrender` の選抜（test92 を含む）で踏む。

### dry_run はキャッシュ状態に依存しない（＝旧「実レンダ後の罠」は解消済み）

**`render(dry_run=True)` が返すのは「キャッシュが空の状態で何を実行するか」**であって
「いま何が未生成か」ではない。だから `__cache__` に何があっても出力コマンドは同じで、
**実レンダの後にキャッシュを消さずスナップショットを回してよい**。

この契約を守っているのは次の9つの収集経路。**新しい中間生成物を足すときも必ず揃えること**
（1つでも「存在すればコマンドを出さない」を入れると、実レンダの有無でスナップショットが落ちる）:

| 経路 | 場所 |
|---|---|
| チェックポイント | `checkpoint.py` の `_collect_checkpoint_cmds`（全 step の `build_cmd()` を必ず呼ぶ。終端フレーム Effect の morph / particle / flight（fly_to）も step） |
| web Object | `project.py` の `_collect_web_cmds` |
| レイヤーキャッシュ | `layercache.py` の `_collect_cache_cmds`（生成は `cache='make'` のときだけ。存在は見ない） |
| compute / from_project / xfade 生成物 | `objects.py` の `compute` / `from_project`、`media.py` の `_finalize_generated_object` |
| ラウドネス測定（`normalize_audio()`） | `loudness.py` の `_collect_loudness_cmds`（測定結果 JSON の有無は見ない） |
| `stills()` / `frames()` の動画（図解アニメの `framekit.build`・Blender の切り絵 `puppet_clip()` も） | `stillseq.py` の `_finalize_hold_object`（dry_run 分岐が存在チェックより前。`frames()` の `draw` は dry_run では呼ばない。`puppet_clip()` は dry_run で Blender を起動せず、連番 PNG を書く Blender のコマンドも cache 側に載せる） |
| blender() の動画と track | `blender.py` の `blender()` → `_finalize_hold_object(hit=, extra_cmds=)`（dry_run は Blender も ffmpeg も呼ばず存在も見ない。cache 側に `<鍵>.track.json` → `["<BLENDER>", 鍵]` と `<鍵>.mp4`（`.webm`）→ 符号化の ffmpeg をこの順で載せる。`puppet_clip()` の Blender のコマンドも `["<BLENDER>", 鍵]`） |
| 区間結合（`render(video_segments=)`）の音声レグ | `segments.py` の `_collect_segments_cmds`（音声レグは `__cache__/artifacts/audio_leg/<鍵>.m4a`、concat リストは `__cache__/work/segments_<鍵>/` の決定的な名前。音声レグのキャッシュ・作業ディレクトリの有無は見ない） |
| 段階的な書き出しの区間（`render(incremental=True)`） | `increment.py` の `_collect_increment_cmds`（ほかの経路の収集の後に、全区間 `__cache__/artifacts/vseg/<鍵>.mp4`・区間で切り出した列（`stills/`）・最後のコマの .mov（`frames/`）・音声レグを載せ、main は結合と mux。concat リストは `__cache__/work/increment_<鍵>/`。区間・生成物の有無は見ない） |

compute / from_project / xfade の経路だけが存在チェックを dry_run 分岐より**前**に置いており、それが
「実レンダ後に test18 / test24 / test57 / test74 が落ちる」罠の正体だった
（test18 / test24 はさらに別原因も重なっていた。§5 の「中間生成物は映像専用」を参照）。
現在は全経路が揃っており、`tests/test_compute_cache_path.py` が
**cold と warm の dry_run 出力が完全一致すること**を検証している。

**`normalize_audio()` の増幅量だけは dry_run の main に実値が入らない。**
増幅量は測定パス（音声だけ・全編・null 出力の ffmpeg）を実行して初めて決まり、dry_run は
測定しないので、main の正規化は `volume=<MEASURED_GAIN>dB`（`loudness.py` の
`_LINEAR_GAIN_PLACEHOLDER`）と表記する。測定パスのコマンドは cache 側に
`__cache__/artifacts/loudness/<鍵>.json` → コマンド、として「実行予定」で載る。
**測定済み（warm）でも表記のまま**にしている（測定値を読んで埋めると、測定キャッシュの
有無で main が変わりスナップショットが落ちる）。表記は実行されないので、実レンダで
増幅量が未設定のまま main を組むと `audiograph._normalize_tail` が RuntimeError で止める
（表記を ffmpeg へ流さない）。cold / warm の一致は `tests/test_normalize_linear.py` が検証する。

**例外はレイヤーキャッシュの `cache='auto'` / `'use'`**（`layercache.py` の
`_should_use_cache`）。これは「キャッシュを再生するか、レイヤーを実行し直すか」を
キャッシュの有無・鮮度で決める機能そのものなので、dry_run の main コマンドも変わる
（auto は warm なら入力が1本のキャッシュ webm になる。use は cold だと dry_run でも
`FileNotFoundError`）。上の表の「存在は見ない」は `cache='make'` の**生成コマンド**の話。
スナップショットで auto / use を扱うときは、dry_run の前にキャッシュの状態を固定すること
（test15 = `tests/projects.py` の `_test15_factory` は、dry_run 用にダミーの webm と
anchors.json を置いてから `use` を踏む）。固定しないと実レンダの有無でスナップショットが落ちる。

キャッシュはリポジトリルートの `__cache__/` に置かれる（`tests/conftest.py` が
実行ディレクトリに依存しないようルートへ chdir する）。実レンダ出力は `tests/output/`。
`python -m scriptvedit cache --clear` は不要になったが、害も無い。

## 4. FFmpeg 8 の地雷（実装済みの回避策。壊さないこと）

以下はすべて実測で踏み抜いた既知の不具合と、その回避策。**フィルタ生成に手を入れる
ときは、これらを外さないこと。**

### 4.1 `scale(eval=frame)` + `rotate` で SEGV (0xC0000005)

`pad` や `format=rgba` **単体では防げない**。固定サイズ・中央配置の `pad` の直後に
**`copy` フィルタ**を挟んでバッファを分離するのが唯一の回避策。

- `filters/video.py` の `_fx_scale` … pad サイズを scale 式の
  固定格子サンプリングで決定する（通常 `n_grid=100` ＝ 101点。振動系関数
  sin/cos/tan/mod/random を含む式は格子とエイリアスして点間ピークを取りこぼすため、
  `_expr_has_oscillatory` 判定で `n_grid=4999` ＝ 5000点の密格子に切り替える）。
  `pad=max_w:max_h:(ow-iw)/2:(oh-ih)/2:color=0x00000000:eval=frame` → **`copy`**。
- `scale(eval=frame)` を使う Effect を足すときは同じバリアを付けること（以前は `_fx_ken_burns` にも
  あった。ken_burns は scene M3 で消し、場面のカメラ（perspective。§4.14）で書く）。

### 4.2 overlay は全て `eof_action=pass`、start>0 の映像入力に `tpad`

overlay の既定 `eof_action=repeat` は `enable` と組み合わせると誤動作し、
enable=false の区間でも最終フレームが合成され続ける。`filters/video.py` が生成する
全 overlay で `eof_action=pass` を使う。

開始が 0 より後の映像入力には `tpad=start_duration=N:start_mode=clone` を入れる
（`_build_video_overlay_parts`）。**`tpad` は trim/setpts の「後」に挿入すること** — 前に置くと
trim がクローンフレーム込みで尺を切ってしまう。`tpad` の直前には `settb=1/120000` が要る（§4.7）。
※ `mask` / `mask_wipe` の `blend` 側は `eof_action=repeat` のままで正しい。

### 4.3 drawtext の fontsize 式アニメは SEGV

`text` / `typewriter` / `counter` の `size` は**定数のみ**。Expr/lambda は構築時に
`ValueError` で弾かれる（`text.py` の `_validate_text_size`）。
x / y / alpha のアニメーションは安全。文字サイズを変えたいときは `scale()` Effect を使う。

### 4.4 `movie=` の1フレーム入力を blend に渡すと式の `T` が約5倍速で進む

framesync のタイムベース評価が壊れるため、メイン入力と同じタイムベースへ正規化する:
`movie=filename=...,loop=loop=-1:size=1,fps={fps},setpts=N/({fps}*TB)`
（`filters/video.py` の `_fx_mask_wipe`）。無限ループは各レンダ経路の `-t` で打ち切られる。
※ T 非依存の素の `_fx_mask` は正規化不要。

### 4.5 ネイティブ VP9 デコーダは alpha 非対応

`.webm` 入力には `-c:v libvpx-vp9` を付ける。入力側の分岐は
`ffmpeg.py` の `_decoder_input_args` に一本化されている（動画→静止画の `compute()` も通す）。
**ただし無条件ではない**: `__cache__` 配下の `.webm` は拡張子で確定して強制、
**外部の `.webm` は probe して vp9/vp8 のときだけ指定**する。
一律に強制すると AV1 等が `Bitstream not supported` で落ちる（issue #15 で実際に踏んだ）。

### 4.6 長大フィルタは Windows のコマンドライン長制限に当たる

4000文字以上の `-filter_complex` / `-vf` / `-af` は一時ファイルへ書き出し、
FFmpeg 8 の `-/filter_complex <path>` 構文に自動で切り替える
（`ffmpeg.py` の `_FILTER_SCRIPT_THRESHOLD = 4000` と `_externalize_long_filters`）。
同じオプションが複数回現れても**全件**外部化する（以前は opt ごとに最初の1件で
break しており、「`-filter_complex` は1回しか出ない」という暗黙の前提に依存していた）。
**失敗時は一時ファイルを消さずパスをエラーに出す**（ffmpeg が指した式そのものが
消えると原因が追えないため）。成功時のみ削除する。

### 4.7 `tpad` のクローンが入力タイムベースに丸まり、中身が早く届く

`tpad=start_duration=N:start_mode=clone` はクローン1枚ごとに「1/フレームレート」を
**入力のタイムベースへ丸めて**積算する。Matroska/WebM のタイムベースは 1/1000 なので
30fps の 1/30 秒が 33ms に丸まり、中身が開始時刻の**約1%早く**届いて早く消える
（FFmpeg 8.0 実測: FFV1 mkv を 600 秒開始 → 実フレームが 594 秒から。60 秒開始 →
59.4 秒から届き、enable で隠れた分だけ「素材の途中から始まり最後が背景」になる。
GIF の 1/100 では約10%）。scriptvedit 自身の生成物（checkpoint の FFV1 .mkv、
web / compute / from_project / レイヤーキャッシュ）がすべてこの形なので、
長尺動画の後半ほど大きくずれる。mp4（1/15360 等、1/fps で割り切れる）はずれない。

回避策は **`tpad` の直前に `settb=1/120000`** を入れること
（`_build_video_overlay_parts` と `_tpad_timebase`。本レンダ・レイヤーキャッシュ・
時間分割並列レンダが共通で通る）。1/120000 なら 24 / 25 / 30 / 48 / 50 / 60 / 120fps と
NTSC の 24000/1001・30000/1001・60000/1001 の1フレーム長がすべて整数 tick になり、誤差は0。
Project の fps が割り切れない（90 / 144fps 等。`fps=29.97` のように小数で書いた fps も
2997/100 として扱うので割り切れない）ときは分母を fps との最小公倍数へ
広げる（90fps → 1/360000、29.97 → 1/119880000）。fps だけで決まり素材を probe しないので、
dry_run と実レンダで同じ文字列になる。

**`settb=AVTB`（1/1000000）では足りない。** 1/30 秒は 33333.3µs で割り切れず、
丸め誤差がクローン枚数ぶん積もって半フレームに達した時点で overlay が1フレームずれる
（FFmpeg 8.0 実測: 30fps の FFV1 mkv は開始が約28分を過ぎると1フレーム早く出て0枚目が飛ぶ
（1800 秒開始で確認）。60fps の mp4（1/15360）は約7分を過ぎると1フレーム遅れて0枚目が
2回出る（600 秒開始で確認）。
後者は settb 無しなら正確なので、AVTB は mp4 にとって退行だった。90fps では
1/120000 も割り切れず 600 秒開始で13フレーム早く出たので、分母を広げている）。
Project の fps と違い、かつ 1/120000 で割り切れない fps の素材だけ、
1枚あたり 1/240000 秒以下の誤差が残る。
**テキストの lavfi 入力は対象外**: タイムベースが 1/fps で丸めが起きない
（実測で 600 秒ちょうど）。画像入力には `tpad` 自体が無い。
回帰は `tests/test_tpad_timebase.py`（FFV1 mkv 30fps を 60 秒・1800 秒開始、
h264 mp4 60fps を 600 秒開始へ置いて、j 枚目が「開始 + j/fps 秒」に映ることを
画素で確かめる。後の2つは AVTB だと落ちる）。

### 4.8 `volume` の式は初期化時に `t=NaN` で評価される

`volume=volume='式':eval=frame` は、フレームごとの評価とは別に**初期化時に1回**
全変数を NaN にして式を評価する（`af_volume.c` の config_output → set_volume）。
`avolume(lambda u: ...)` の式 `clip((t)/dur,0,1)` は NaN になり、式を使う音声1本ごとに
`Invalid value NaN for volume, setting to 0` が出て、数百行で本当のエラーが埋もれた。
初期化時の値は使われない（各フレームで t を入れて評価し直す）ので実害は無い。

回避策は **式の `t` を `if(isnan(t),0,t)` で包む**こと（`filters/audio.py` の
`_VOLUME_T_EXPR`）。フレームごとの `t` は NaN にならないので出力は置き換え前と
ビット単位で同一（`tests/test_volume_nan.py` が PCM の MD5 と実レンダで確かめる。
test16 / test17 の実レンダでもデコード後の音声 MD5 が一致）。**音声側で `t` を使う式を
足すときも `_VOLUME_T_EXPR` を通すこと。** これは `volume` の式の話で、標本ごとに評価する
`aeval`（mute・duck_under の hold）は初期化時に式を評価しないので対象外。pts の無いフレームで
`t` が NaN になる件は `asetpts=N/SR/TB` で手当てする（§5「`mute`」）。

### 4.9 `volume` の式は音声フレーム1枚に1回しか評価されない

`eval=frame` の「frame」は音声フレーム（デコーダの 1024〜4096 サンプル。44.1kHz で最大約 93ms）。
立ち上がりのフェード `clip(u/a,0,1)` は最初の1枚が丸ごと `u=0`（無音）になり、
切り出した語録の頭が最大 93ms 欠けた（「あっ」の立ち上がりが消える、など）。
回避策は **時間で変わる音量の前に `asetnsamples=n=256:p=0` を入れて約 5ms に刻む**こと
（`filters/audio.py` の `_VOLUME_EXPR_FRAMING`。定数の音量には入れない）。
回帰は `tests/test_volume_nan.py` の `test_volume_expr_fade_in_does_not_swallow_first_frame`。

### 4.10 動画のつなぎ目に黒いフレームが1枚入る（enable の開始と映像の終わり）

`time()` で動画を順に並べると、境目の1枚がどちらの映像も無い**黒フレーム**になりえた
（実測: 章ごとの mp4 を5本つないだ完成版の境目4か所）。原因は4つあり、全部に手当てがある:

1. **開始時刻の端数**: `time()` の連結で `804.9000000000001` のような端数が乗る。
2. **`t` の 1ulp 誤差**: overlay の `t` は「pts × タイムベースの double 値」なので、格子上の
   フレームの `t` が開始より小さく出る（30fps の 111 枚目は `111×(1/30)=3.6999999999999997`。
   49fps などでは整数秒でも起きる）。
3. **`tpad` と `enable` の丸めの食い違い**: `tpad=start_duration` はクローンの枚数を
   「µs に切り捨てた開始 × fps」の四捨五入（半分は切り上げ）にするので、中身の1枚目は
   **開始に最も近いフレーム**に届く。`enable` を開始時刻ちょうどで開けると、開始が格子から
   外れているとき（207.339 秒 → 中身は 207.333 秒）その1枚目が窓の外に落ちる。
4. **音声の方が長い動画**: AAC は 1024 サンプル単位なので、scriptvedit 自身が書き出す mp4 も
   含めて音声が映像より数十 ms 長い。Object の尺は長い方の stream で決まるので、次の Object は
   映像の終わりより後ろから始まる。

回避策（`filters/video.py`）:
- `enable` の開始は **`_t_enable_from`**: `_tpad_first_frame`（tpad と同じ有理数計算）で求めた
  フレームの **1µs 手前**。終了は `_t_ceil`、tpad の `start_duration` は `_t_floor`
  （ffmpeg 自身が µs へ切り捨てて読む）。どれも小数6桁までしか書かない。
  `round(x, 6)` にしないこと（2/30 秒を切り上げて開始フレームを落とす）。
- 映像が Object 自身の尺より先に終わる動画は **`_video_tail_hold`** の分だけ最後のフレームを
  保持する（`tpad` の `stop_mode=clone`。1フレーム足して必ず覆う）。保持は Object 自身の尺
  （長い方の stream）までで、`time(d)` で素材より長く伸ばした分は保持しない。
  `__cache__` の生成物・存在しない素材・`loop()` 付きは対象外（probe しない）。
  **例外は `stills()` / `frames()` の生成物**（`cache.py` の `_is_hold_artifact_path`。
  `__cache__/artifacts/stills/`・`frames/`・`blender/`（`puppet_clip()`・`blender()`））: 絵の列なので `time(d)` で伸ばした分も最後の絵を
  保持する。素材の尺は `Object._generated_length`（生成コマンドを組んだ時点で確定）から取り、
  probe しないので dry_run と実レンダで同じ文字列になる。Effect を焼く経路
  （checkpoint / compute）は一時 Object に尺が届かないので、`_hold_source_filters` が
  `tpad=stop=-1:stop_mode=clone` を時間系の前処理の直後に入れる（`-t` が尺を切る）。
  **判定は Object の属性ではなくパス**で行う（焼いた後は source が checkpoint へ差し替わる）。
  時間系の live Effect（speed / freeze_frame）と焼ける Effect を併用すると、チェックポイントは
  素材の尺ぶんしか焼かれない（`_checkpoint_bake_duration`）ので、`_video_tail_hold` は
  差し替え前の元素材（`Object._audio_source`）のパスも見て、`_resolved_length`
  （焼いた尺に live Effect を畳んだ値）より長い分を保持する。そのベイク尺は
  `_generated_length` があれば probe せずそれを使う（生成済みの .mov を probe すると
  46/30 秒が 1.533333 に丸まり、チェックポイントの鍵が cold / warm で食い違う）。
- **保持は開始の `tpad` と同じ `tpad` に書く**。2段に分けると、前段の `tpad` が下流へ伝える
  終端の時刻を詰め物の分ずらさないので、後段のクローンが過去の時刻に出て overlay に
  捨てられる（FFmpeg 8 実測: 0.412 秒開始の 0.2 秒素材のクローンが pts 0.2 秒）。

回帰は `tests/test_enable_float_fuzz.py`（音声の方が長い素材を並べる実レンダを含む）。

### 4.11 文字まわりの3つの罠（subtitles の alpha・glow の画素形式・drawtext の `%`）

- **`subtitles` フィルタは既定でアルファを触らない。** テキスト Object の入力は完全に透明な
  キャンバス（`color=c=black@0.0`）なので、`alpha=1` が無いと RGB だけ描かれてアルファが 0 の
  まま残り、overlay しても何も映らない（`subtitles()` / `karaoke()` が丸ごと映らなかった）。
  `text.py` の `_build_text_filters` は必ず `:alpha=1` を付ける。
- **`gblur` / `blend` はパックドの rgba を受け取れない。** `format=rgba,split→gblur→blend` と
  書くと形式は折衝まかせになり、下流が YUV 系を好む経路（live の overlay 直結。焼かれない
  `text()` など）では blend が yuva で動く。`all_mode=screen` が色差（無彩色で 0.5）にも掛かって
  白がマゼンタに化ける。`_fx_glow` の入口は **`format=gbrap`**（プレーナ RGB）で固定してある。
  チェックポイントへ焼く経路は出力が bgra なので元から gbrap に折衝されており、出力はバイト一致
  （キャッシュ鍵は据え置き）。**split → blend を組む Effect を足すときは入口を gbrap にすること。**
- **drawtext の inline `text=` に `\%` と書くと "Stray %" で文字列全体が描かれない。** AVOption の
  解釈でバックスラッシュが1段はがれるので、文字の `%` は `\\%`、バックスラッシュは `\\\\`
  （`text.py` の `_escape_counter_literal`。`textfile=` の中身は1段でよい）。
- `counter()` の値の進行度だけは `_u_expr(start, 尺 - 1フレーム - 1µs)`（`_counter_progress`）で、
  最後のコマで 1 に達する（通常の u は (N-1)/N までしか行かず `to` に届かなかった）。
  詰めるのは u の分母だけで、`_UStr` が運ぶ表示秒・経過秒は Object の尺そのもの
  （1 フレーム以下の尺で返す `"1"` も `_UStr`。素の str だと easing の秒の式が落ちる）。
  **出力コマ数は 総尺×fps の四捨五入**なので、総尺が格子に乗らない動画の末尾（30fps の
  `time(1.01)` は 30 コマ）では最後の1コマが出ない。そのときは分母を「最後に出力されるコマ」
  まで詰める（食い違いが1フレーム以内のときだけ。意図して途中を切った場合は詰めない）。
  位置・アルファの u は他と同じ定義のまま。`%{eif}` は 32ビットの int しか印字できないので、
  桁区切り・小数・32ビット超は「桁数と符号ごとの drawtext を enable で切り替える」
  （`_build_counter_filters`）。回帰は `tests/test_text_fixes.py`（画素で確認）。

### 4.12 `movie=` の RGB 画像をグレーにした枝の colorspace=gbr が下流へ伝わる

`mask` / `mask_wipe` のマスク（RGB の PNG）を `format=gray` にした枝には「colorspace=gbr」の
タグが残り、blend → alphamerge → overlay と下流のフレームへ伝わる。透明な下地へ重ねる
レイヤーキャッシュ（`cache='make'` の既定品質。VP9 yuva420p）ではエンコーダが
`SRGB color space requires profile 1 or 3` で落ちた（焼かれない `text()` に mask_wipe を
掛けたレイヤーで実測。画素は元から既定の行列で変換されていて、誤っていたのはタグだけ）。
回避策は **グレーにした直後に `setparams=colorspace=unknown`**（`filters/video.py` の `_MASK_GRAY`）。
マスクの寸法合わせは deprecated の `scale2ref` ではなく **`scale=rw:rh`**（第2入力が寸法の基準。
基準側は出力されないので、アルファは `alphaextract,split` で2本に分ける）。全フレームの画素が
scale2ref と一致する（`tests/test_mask_scale_ref.py`）。**`movie=` の画像を別の枝へ混ぜる
Effect を足すときも同じ手当てを入れること。**

### 4.13 geq は式を画素ごとに評価する（時間だけの不透明度で 1080p が毎秒6コマ前後）

`geq` は 1 コマで全画素 × r/g/b/a の式を評価する。fade / opacity の不透明度のように
**時間だけで決まる式**まで geq に落とすと、式が単純でも 1080p で毎秒6コマ前後、点の多い
`keyframes_sec` では更に遅い（実測: 1080p・10 秒に 56 点で 85 秒。113 秒の見本で 771 秒）。
回避策は **`sendcmd` の `[expr]` で式をコマごとに1回だけ評価し、`colorchannelmixer` の `aa` へ
送る**こと（`filters/video.py` の `_alpha_mul_filters`。同じ素材の書き出し全体が 8 / 56 / 128 点で
4.1 / 4.3 / 4.3 秒）。経路は native fade（入りと出の単純なランプ）> 定数 > コマごとの評価 > geq
（X / Y・random・中身を辿れない Expr の派生だけ）の順に選ぶ（`_alpha_path`）。

- **宛先はインスタンス名** `colorchannelmixer@<label_prefix>e<番号>`（グラフ中で一意。型名で
  送ると全 colorchannelmixer に届く）。引数は3段のエスケープで、式の区切り `\,` を `\\,` にする。
- **点の数に完全には依らない。** `[expr]` はコマごとに式の文字列を構文解析し直すので、手間は
  式の長さに比例する（16x16・18000 コマで 8 点 2.9 秒、128 点 12.7 秒。1 コマ約 0.5ms 増える。
  1080p では1コマの処理に埋もれて +5% 前後）。`keyframes_sec` は経過秒 `clip(T-開始,0,表示秒)` を
  区間ごとに何度も書く（128 点で約250回）ので、短くなるときは経過秒を先頭で1回だけ
  `if(gte(st(0,経過秒),0),clip(式,0,1),0)` に置き、式の中は `ld(0)`（u は `ld(0)/表示秒`）で読む
  （`_per_frame_alpha_cmd`。毎回書く形とコマごとの値はビット単位で同じなので短い方を使う。
  st を先に評価させるため if の条件に置く。u を1回しか使わない式は毎回書く形のまま）。
- **掛けるのは gbrap**（`format=rgba` の後ろに `format=gbrap`）。packed の rgba / bgra のまま
  overlay へ渡すと、手前の自動変換（→ yuva420p）が**アルファ 128〜254 を1階調上げる**
  （FFmpeg 8.0 実測。gbrap → yuva420p は全 256 値で正確）。geq の出力も gbrap だった。
  native fade・定数の opacity・チェックポイント（bgra の FFV1）を本レンダで重ねる経路には
  この1階調が元からある。
- 画素は geq と最大1階調違う（geq は切り捨て、colorchannelmixer は四捨五入。送る値は小数6桁）
  ので、チェックポイント・compute の鍵に版（`cache.py` の `_ALPHA_CMD_VER`）を混ぜる。
  経路が変わらない op（native fade・定数の opacity・geq のままの op）には付けない。
  **レイヤーキャッシュ（`cache='auto'` / `'use'`）と `from_project` の webm の鍵には意図して入れない**
  （旧 geq 経路で焼いた生成物は、レイヤー .py を変えるまで命中し続ける）。差は不透明度で 1/255
  （fade と opacity の連鎖で 2/255）以内で、既定品質の VP9 の量子化より小さい。どちらの鍵も
  レイヤーの中身（ops）を見ずに決まるので op ごとの条件付きの版を入れられず、無条件に上げると
  関係の無いレイヤー・サブプロジェクト（Web や重い合成を含む）まで作り直しになる
  （「同一出力なら同一鍵」に反する）。出力の差が見て分かる変更なら、`from_project` の
  `audio_graph` のような局所の版を足すこと。
- **式の最大・ランプ判定を格子だけで見ない。** `scale` の pad 見積もり（100 等分の格子）と
  native fade の判定は、多点 keyframes の細い山・谷（10 秒の 4.02〜4.08 秒など）を取りこぼし、
  前者は pad 不足の EINVAL、後者は谷が消えた。描くコマ（`_frame_us`）と式の頂点でも確かめる。
- **ただし全コマを eval_at で評価しない。** eval_at は if の両方の枝を評価するので、多点
  keyframes では手間が「コマ数 × 点の数」になる（60fps・128 点の scale で、600 秒の Object は
  フィルタを組むたびに 17 秒、3600 秒は 107 秒止まった。チェックポイントのコマンドを組むたび・
  `p.audit()` の内部の dry_run でも同じだけ掛かる）。`expr_scan.py` の2つを使う:
  `_pl_pieces` は区分線形の式（keyframes / keyframes_sec / ramp / phase / lerp / clip / min / max /
  abs / 比較と if）を u の区分ごとの1次式へ展開する。区分の内側は1次式なので、区分の端（頂点）と
  端の前後のコマ（`_frame_us_near`）だけで全コマと同じ最大になり（`_expr_frame_max`）、native fade
  は候補ランプとの差を全区間で確かめる。`_compile_u_eval` は eval_at と同じ値を返し、if は
  選んだ枝だけを評価する（ffmpeg と同じ。選ばれない枝の 0 除算などで例外を投げない）。
  区分線形でない式（イージング・振動系）だけ全コマを評価する。実測（60fps・128 点・3600 秒）:
  区分線形 0.01 秒、`ease_in_out_sine` 0.6 秒、`ease_out_back` 1.1 秒（コマ数に比例、点の数には
  対数）。丸めで clip の折れ点と lt の境目が 1ulp ずれてできる幅 1e-12 以下の区分は隣へ含める
  （そこだけの値＝不連続点の手前の片側極限を頂点として拾うと、丸めの向きで pad が変わる）。
  pad の大きさは topleft 等の配置にも効くので、どのコマも取らない片側極限で pad を広げない。
- 回帰は `tests/test_alpha_per_frame.py`（経路・鍵・画素・st/ld の値の一致・本レンダ・時間の上限）・
  `tests/test_scale_pad_keyframes.py`・`tests/test_expr_scan.py`（eval_at との一致・区分線形の
  展開・全コマとの一致・評価回数と時間の上限）。

### 4.14 カメラの perspective・world の合成（scene の size・zoom。§5「カメラ」）

- **perspective に t は無い**。時刻は入力のコマ番号 `in`（1 始まり。`enable` で切っている間も進む）から
  「場面の頭からのコマ数 `in-1+F`」で求める（F = 枝の最初のコマ K − 場面の頭のコマ。並列チャンクの K は
  チャンクの頭との大きい方）。`enable` の式の `n` は枝の頭で 0（k = n + F）。どちらも FFmpeg 8.0 で実測。
- **添字は連続座標 − 0.5**（画素 i の中心が i + 0.5）。`sense=source` は出力の添字 (0,0)・(w,0)・(0,h)・(w,h) を
  入力の添字 (x0,y0)…(x3,y3) へ写す。world 全体を正面から映す4隅は (0,0)…(w,h) の恒等で、cubic でも画素が
  変わらないが、`enable` で切る（`camera._identity_runs`。有無で全コマ一致を `tests/test_camera.py` が見る）。
- **範囲外は縁の画素の複製**なので、見る範囲が world を出るときだけ透明な 2px を pad してから写し、crop で戻す。
- **補間はまっすぐな α のままだと縁が黒ずむ**ので、`premultiply=inplace=1` → perspective → crop → scale →
  `unpremultiply=inplace=1` の順に挟む。world は `color=black@0.0 … ,format=gbrap` で、メンバーは
  `overlay=…:format=gbrp`（gbrap の主入力へまっすぐな α で重なる）。
- **gbrp の overlay は位置を偶数へ丸めない**（yuv420 の overlay は「(int)x & ~1」で丸める）。world のメンバーの
  x / y の式は `_even_xy`（`2*floor(trunc(式)/2)`）で同じ丸めにする（場面へ入れても 1px ずれない）。
- **画面へ重ねる前に `scale=flags=area,format=yuva420p`**（`_SCENE_TO_YUVA`）。overlay の自動の変換（bicubic の
  色差の間引き）に任せると、透明な world の黒が縁の色差へ混ざり、場面なしより最大 8 階調ずれた。
- **α を持つ下地（連番 PNG・alpha=True）への overlay はスライスの並列で色差の境目が 1〜2 階調揺れる**
  （同じ入力のコマが別の値になる。カメラに依らない FFmpeg 8 の挙動）。画素を厳密に比べるテストは
  `-filter_complex_threads 1` で走らせる（`tests/test_camera.py` の `work`）。
- **傾き（scene M6）も同じ4隅の写しの延長**: 画面の点から world へは光線と傾いた面の交点で、出力の隅の添字 + 0.5 − pad を
  画面の (σu, σv) にして交点を求め、− 0.5 + pad で添字へ戻す（`camera._plane_coef`。sense=source の4隅は射影変換を
  ちょうど決めるので、面の写像と画素まで同じ。FFmpeg 8.0 で印の重心が `point_to_screen` と 0.1px 以内）。傾けば見る範囲は
  台形なので **pad と crop を必ず付ける**（world の外は透明）。角度が動く間の隅は三角関数の入った式になるので、
  `st` / `ld` で「進行度 → イージング → 幅・角度（ラジアン6桁）→ 奥行きの倍率 t → 隅」の順に置き、先に評価させる値は
  `if(isnan(st(…)),0,…)` の条件に入れ子で置く（`+` の両辺の評価順は決まっていない。§4.13 と同じ考え方）。
  角度が動かない間（傾けたままの寄り・流し）は隅が幅の1次式なので M1 と同じ形の式。傾きの無い状態は M1 と同じ浮動小数の
  計算を通る（`tilt=(0, 0)` だけの Project はコマンドがバイト一致）。

## 5. 設計規約（コードを変更するときに守ること）

### bakeable / live

Effect は2種類ある。

- **bakeable** … 中間ファイル（チェックポイント）へ焼き込みキャッシュできる。
  `state.py` の `_BAKEABLE_EFFECTS` に名前を登録すると
  キャッシュ対象になる。Transform は全て bakeable。
- **live** … 毎レンダで ffmpeg フィルタとして適用する。`speed` / `reverse` /
  `freeze_frame` / `repeat`（`_TIME_LIVE_EFFECTS` の4つ。`repeat` は `obj * n` の
  内部 Effect）は時間軸を変えるためチェックポイントの尺基準と衝突する。
  `move` / `shake` は overlay 座標の変調なので焼けない。

判定は `cache.py` の `_is_bakeable`。**新しい Effect が本当に「焼いても同じ絵に
なる」ものかを確かめてから登録すること。** 時間依存の尺変更を伴うものは live のまま。
**明示された例外が1つある**: `trim` は尺を変えるが `_BAKEABLE_EFFECTS` に入っている
（`cache.py` の `_fold_time_effects` がベイク尺の計算に反映する前提）。
ただし live な時間 Effect の後の `trim` を前へ移して焼く並びは計画時エラーにする。
終端フレーム Effect は `compute()` 内・`policy="off"` で処理できないため明示拒否する。

`morph_to` / `explode_to` / `assemble_from` / `fly_to` は終端フレーム生成 Effect
（`_TERMINAL_FRAME_EFFECTS`）で、bakeable な ops の末尾に1つだけ置ける。
`fly_to` の本体は `morph_flight.py`（`morph.py` の色の道具を使うので、`morph.py` から
`morph_flight` を import しない。循環になる。キーの集合 `FLY_PARAM_KEYS` だけを
`morph.py` に置き、`morph_flight` が import 時にシグネチャと突き合わせる）。
描き方を変えたら `cache.py` の `_FLIGHT_VER` を上げ、`tests/golden/flyto/` の金型を作り直す。
`morph_to` の方式は `morph.py` の `_morph_method`（`method` を書かなければ既定の sdf）の
1か所で決める（構築時の検証・`p.audit()`・フレームの生成が呼ぶ）。**書いたキーから方式を
推し量らない**（transport のキーだけを渡したら transport にする自動切り替えは refactor M3 で
消した）。方式に合わないキーは構築時に `_split_method_params` が ValueError で止め、
もう一方の方式を `method=` に書くよう案内する。

**焼く枚数は「閉区間の enable 窓を覆う枚数」にする**（`checkpoint.py`）。overlay の窓は
`between(t, 開始, 開始+尺)` の閉区間で、尺がフレームの整数倍だと「開始 + 尺」ちょうどの
フレームも窓に入る。足りないと EOF（`eof_action=pass`）で背景が1フレーム見える。

- 動画チェックポイントは `_bake_frame_count` = `ceil(fps*尺 + 0.5)` 枚。`-t` には
  枚数/fps を書く（`_bake_t_arg`）。**`-t` に表示尺そのままを書かないこと**: FFmpeg 8 の
  出力の `-t` は「枚数 = t*fps の四捨五入」で切るので（実測: `-t 1.0` → 30 枚、
  `1.016667` → 31 枚、`1.036667` → 31 枚）、`time(1)` の静止画 + Effect が 30 枚になり、
  焼かない場合（31 枚）より1枚短かった。増える1枚は u=1 で評価される。
  枚数の決め方を変えたら `cache.py` の `_CHECKPOINT_TAIL_VER` を上げる。
- 終端フレーム生成 Effect は `ceil(fps*尺) + 1` 枚（`_terminal_frame_plan`）。内訳は
  「最初のコマの複製（`at`）＋ 生成するコマ（`dur`。省略は残り全部）＋ 最後の
  コマの複製」で、PIL が作るのは生成するコマだけ。複製は `tpad` の `start` / `stop`
  （枚数指定）で行う。時間指定は書く名前が `at` / `dur`、Effect.params のキーが
  `delay` / `duration`（`state.py` の `_TERMINAL_TIMING_ARGS` が対応、キーは
  `_TERMINAL_TIMING_KEYS`。鍵に入るのはキーのほう）で、フレーム生成（`morph.py`）へ渡さない。
  `delay` / `duration` を `**kwargs` に書いた呼び出しは未知のキーで止める（morph の依存が
  無い環境でも。`effects/terminal.py` の `_reject_unknown_terminal_keys`）。
  **`at` / `dur` を指定した計画では、
  生成するコマを必ず2枚以上にする**（進行度 0 と 1）。1枚だと唯一のコマ（進行度 0 ＝元の絵）が
  最後のコマとして複製され、到達点に一度もならない（`dur` が1コマ以下・`at` が
  尺の終わりぎりぎりで起きた）。
- **窓は閉区間なので、順に並べた境目の1枚は前後どちらの Object も映る。** 焼いた Effect も
  これに揃った（以前は焼いた動画が1枚短く、境目は後ろの Object だけだった。live の Effect と
  静止画は元からこの挙動）。後ろが前を覆わない並びでは前の絵が1枚重なって見える。
  README の「表示の窓と境目の1枚」に利用者向けの説明がある。
  **但し書き**: enable の t は「コマ × av_q2d(1/fps)」の浮動小数なので、境目が double で格子に乗らないとき
  （10fps の 0.7 秒: 7 × 0.1 = 0.7000000000000001 > 0.7）は「開始 + 尺」のコマが窓の外になり、前の Object の
  最後のコマは映らない（後ろの Object だけ）。時刻表（`wheremap._last_frame`）もこの比べ方で数える。
  並列チャンクの枝刈りも enable と同じ fps 丸め・閉区間で判定し、境界の1枚を落とさない。
- **`compute()` はこの対象外**（生成物の `length()` が1フレーム伸びると、`time()` の
  既定尺と後続の並びが動くため）。

粒子（`explode_to` / `assemble_from`）の `expand` は既定 `None`（自動）。余白は実際の
軌道から求め、上限に Project の画面寸法を使う（`project.py` が `expand_limit` を渡す）。
**出力が画面寸法で変わるのはこの場合だけなので、鍵（`_particle_cache_path`）にも
`expand` を省略したときだけ `pframe=` を入れる。** `morph.py` の描画結果を変えたら
`_MORPH_RENDER_VER` を上げる。

**終端フレーム生成 Effect が足す余白は対称・偶数にし、anchor からは引く。**
粒子の `expand` と sdf モーフの整列の余白は焼いた動画のキャンバスを広げるが、実レンダでしか
決まらないので `pad_size` では伝えられない。`filters/video.py` の `_terminal_inner_dims` が
「余白を除いた元の絵の箱」（`Object._terminal_bake` の入力画像。morph は2枚の共通キャンバス）を
定数で返し、`_plan_placement` が辺・角の anchor を `(w-元の幅)/2` で補正する
（余白を片側だけに足したり、焼いた後の寸法を別の決め方にすると位置がずれる）。
入力がキャッシュ生成物（前処理を焼いた中間物）のときは dry_run で寸法が取れず従来の式になる
（`_get_media_dimensions` の方針。実レンダでは補正が入る）。自動の余白を奇数にすると
overlay の位置が1画素ずれ、4:2:0 出力で元の絵の色差が半画素にじむので偶数にそろえる。

### 中間生成物は映像専用（音声は常に元素材から取る）

チェックポイント（`checkpoint.py` の `_build_checkpoint_video_cmd`）と
`compute()`（`objects.py` の `_build_compute_video_cmd`）は **`-an` を付けて映像だけを焼く**。

理由: 中間物に音声を残すと `Object.has_audio` の probe 先が中間物になり、
**キャッシュの有無で音声の有無が変わって dry_run と実レンダのコマンドが食い違う**
（cold は probe 失敗で `-an`、warm は probe 成功で `-map [a0] -c:a aac`）。
さらにチェックポイントの `-vf` は音声を加工しないので、`trim` を焼いたオブジェクトでは
「映像は 2s から・音声は 0s から」の中間物に `atrim=start=2` が二重に掛かって A/V がずれる。

代わりに `Object.audio_source`（差し替え前の元素材）を保持し、
`_build_ffmpeg_cmd` が**音声専用入力を末尾に1本追加**する（`audiograph._audio_inputs`）。
入力本数が増えるので、FFMETADATA のストリーム index は
`1 + len(sorted_objects)` ではなく**実際の入力総数**で数えること（チャプターが壊れる）。

### 音声グラフは `audiograph.py` の1か所で組む

`_build_ffmpeg_cmd` の音声チェーンは `audiograph.py`（project を第1引数に取る自由関数。import は
project → audiograph の一方向で SCC の外）にあり、`_build_ffmpeg_cmd` は `_audio_inputs`（音声専用入力）と
`_build_audio_graph`（filter_complex の部品と -map する出力ラベル）を呼ぶだけ。本レンダ・並列レンダと区間結合の
音声レグ（`_audio_only_render`）・正規化の測定パス（`_loudness_measure_render`）がここを通る。中は段ごとの関数:
`_duck_plans`（検出用枝の計画）→ `_object_chains`（Object ごとの loop → 前処理 → 音声 Effect → adelay → mute →
`_MIX_AUDIO_FORMAT`。ラベル `[aK]`）→ `_duck_graph`（`[duckK]` へ置き換え）→ `_mix_labels`（amix）→
`_normalize_tail`（測定フィルタか正規化 → aresample → alimiter）。loop の補助（`_build_aloop_filter`・
`_loop_body_bounds`・`_loop_trim_duration`）も同じ所。**部品の文字列と並び順はコマンドの一部**なので、
段を足すときも既存の段の出力を変えないこと。系列の測定（`p.audit(source=)`。`project._stem_measure_dir` に
書き出し先のフォルダを置いた間だけ）は `_duck_graph` の後で `_mix_labels`・`_normalize_tail` の代わりに
`_stem_taps` を置き、出力ラベルのリスト（BGM 役 `[stem_bed]`・前景 `[stem_fg]`）を返す（§5「音の実測」）。

### 音声の素材選択と表示尺は別にトリムする

`audiograph._object_chains` は素材選択の `atrim` があっても、音声前処理の末尾で `.time()` の
表示尺へトリムする。前処理を `_fold_time_effects(..., audio=True)` で無限長から畳み、
上限が表示尺以内と確定するときだけ追加を省く（同一出力なら同一コマンド）。
`atempo` の実サンプル数は理論尺を超えることがあるため上限を未確定へ戻し、後続の
`atrim` があれば再確定する。素材の probe に依存させず cold/warm を揃え、
並列音声レグ・ラウドネス測定も同じ関数を通す。

### 音声は混ぜる前に 48kHz・ステレオへ揃える

`amix` / `sidechaincompress` / `acrossfade` の出力のチャンネル配置とサンプリング周波数は
**先頭入力に従う**（実測: モノラル 24kHz の TTS が先頭だと全体が 24kHz・モノラルになり、
ステレオの BGM が L/R 平均に潰れる）。入力の並びは priority 順＋生成順なので書き手は気づけない。

- `audiograph._object_chains` は各音声入力の加工チェーンの**末尾**に `filters/audio.py` の
  `_MIX_AUDIO_FORMAT`（`aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo`）を
  必ず付ける。加工の無い入力も `[N:a]aformat…[aK]` のラベル付きチェーンにし、生入力参照
  （`[N:a]` を amix へ直接・`-map N:a`）は作らない。並列レンダの音声レグも同じ関数を通る。
- **末尾であること**: `aloop` / `arepeat` の size は素材の実サンプルレートで見積もるので、
  先頭で 48kHz に変えると size が不足しうる。
- `audio_sequence` / `video_sequence` の `acrossfade` 入力にも付ける。出力の中身が変わるので
  鍵にも `afmt=` を入れた（`video_sequence` は音声を連結するときだけ）。`from_project` は
  音声のあるサブプロジェクトだけ `audio_graph=4` に上げ、映像だけなら `2` のまま据え置く
  （音声グラフに出力が左右されないので、上げると同一出力なのに webm を作り直す）。
  **混ぜ方を変えたら、音声を焼いた生成物の鍵も上げること**
  （上げないと旧形式で焼いたキャッシュが命中し続けて直らない）。
- モノラル → ステレオの自動変換は各チャンネル約 -3dB（パンの法則）。仕様として README に明記済み。
  入力がすべてモノラルのプロジェクトは、以前のモノラル出力より再生音量が約 3dB 下がる
  （`normalize_audio()` を使えば目標値どおり）。これも README に明記済み。
- **`duck_under` の検出用枝は形式統一の前から取る**（`[N:a]…,asplit[apreK][dside_src…];`
  `[apreK]aformat…[aK]`）。揃えた後から取ると、モノラルのナレーションが各チャンネル -3dB で
  検出され（`sidechaincompress` の既定 `link=average`）、既定値で下げ幅が約 2.6dB 浅くなる。
  相手1つなら `_SIDECHAIN_FORMAT`（周波数だけ揃える）、複数なら `_SIDECHAIN_MIX_FORMAT`
  （48kHz モノラルへダウンミックス）を通してから `amix`。複数を揃えずに合算すると
  結果が先頭の相手の形式に従い、並び順で検出レベルが 3dB 変わる（実測）。
- **`duck_under(hold=ms)` は検出用の枝を保持つきの包絡へ置き換える**（`filters/audio.py` の
  `_sidechain_hold_filter`。`aeval` の `st()` / `ld()` はサンプルをまたいで残る）。
  sidechaincompress に保持は無く、release だけでは読点ごとに BGM が戻る。包絡は相手が1つでも
  48kHz モノラル（`_SIDECHAIN_MIX_FORMAT`）で作り、**`apad` の後**に置く（相手が止んだ後の
  無音の間も保持を数えるため）。`hold=0` のグラフは従来と同一。回帰は `tests/test_duck_hold.py`。
- **下げる本線は apad で延ばし、長さは本線の写しで決める**（`[aK]asplit[dlenK][dmainK]` →
  `[dmainK]apad` → `sidechaincompress` → `[dlenK]volume=0` を先頭にした `amix=inputs=2:duration=first:normalize=0`）。
  FFmpeg 8 の `sidechaincompress` は本線の EOF を受けた時点で、検出用枝のまだ届いていない分の本線を
  捨てて終わる。相手が本線の終わりの後も鳴っている（検出用枝が素材の読み込みを待つ）と、下げた音の
  最後が実行ごとに不定に欠けた（実測 0〜1.1 秒。本線が 48kHz の素材で途中にリサンプラが無いと出やすい）。
  `amix` は先頭入力の残りを出し切ってから終わるので長さは本線どおり、0 を足すだけなので値は
  欠けなかった回とビット単位で同じ。**本線をそのまま `sidechaincompress` へ渡す形に戻さないこと。**
  `from_project` は duck_under を含むサブプロジェクトだけ `audio_graph=5`。回帰は `tests/test_duck_tail.py`。
- 48000 は `normalize_audio()` の `sample_rate` 既定値・libopus の固定値と同じ。

### `normalize_audio()` は測定パス → 一定の増幅だけ（`loudness.py`）

`normalize_audio(target=-14, *, true_peak=-1.5, limiter=True, sample_rate=48000)`。
測定値を渡さない1パスの `loudnorm`（旧 `mode="dynamic"`。短期ラウドネスを目標へ寄せ続け、
声の無い区間の BGM が膨らみ声が入ると沈む。実測で区間差 15.8dB → 1.4dB）は audio M4 で
消し、`mode`・`lra` も引数ごと消した（渡すと TypeError。受けて置き換える口は作らない）。
正規化は次の2段だけ:

1. **測定パス**: `_build_ffmpeg_cmd` を `_loudness_measure_render=True` で呼び（音声グラフは `audiograph.py`）、
   本レンダと同じ音声グラフの末尾に `loudnorm=print_format=json` を付けて
   音声だけ・全編・`-f null` で流す（並列レンダの音声レグと同じ再利用の仕方。
   **音声グラフを別に組み直さないこと**。duck_under 等の変更が測定側にだけ漏れる）。
   `-loglevel info -nostats` を明示し、`_run_ffmpeg(echo=False)` の戻り値
   （stderr の末尾200行）から JSON を読む。
2. **本レンダ**: `volume=<target − 測定値>dB` → `aresample` → `alimiter`。
   リミッターは既存どおり sample rate 確定の**後**（リサンプルの補間が新しいピークを
   作るため）。`limiter=False` は true peak が内部上限を超えない所で増幅を止めて警告する。

- 測定は `render()` の `_ensure_checkpoints` の**後**（入力の source を本レンダと揃える）、
  本レンダ・並列レンダの前に `_ensure_linear_gain` が行い、`project._linear_gain_db` に置く。
  音声レグ（`parallel._build_audio_leg_cmd`）も同じ値を使う。
- **部分レンダでも全編を測る**（測定コマンドは `_render_window` を見ず `-t 総尺`）。
  窓だけ測ると BGM だけの窓が +20dB 以上持ち上がる。
- 音声を出さない出力（gif / webp / 連番PNG / サムネイル / 絵コンテ）と音声 Object の無い
  プロジェクトは測らない（判定は `_needs_measurement`。`audiograph._normalize_tail` が正規化チェーンを
  組む条件と同じにしてある）。
- 測定結果の鍵は**測定コマンドそのもの**（入力は `_src_signature`）。映像だけの Object は
  測定コマンドに入れない。`target` / `true_peak` / `limiter` / `sample_rate` は測定コマンドに
  現れないので、変えても測り直さない（同一出力なら同一鍵の逆で、同一測定なら同一鍵）。
- `from_project` の署名は audio M4 の前の `mode="linear"` と同じ文字列（`true_peak`・`limiter`・
  `sample_rate`・`mode='linear'` の順。`objects.py`）。旧 linear の webm は命中し、旧 dynamic の
  webm は署名が違うので外れる（`audio_graph` は上げていない）。
- ピークの多い素材を大きく持ち上げると、リミッターが削る分だけ統合ラウドネスが目標より
  低くなる（実測: TTS の声＋BGM を +8.8dB、ピークを最大 5dB 抑えて -14.46 LUFS）。
  **補正の再測定はしていない**（仕様は「target − 測定値」の一定増幅）。

### 音の実測（`p.audit(source=)`。`loudness.py`・`audit.py` の `_audit_audio_measured`）

- **render の外**（`p.audit(source=…)` を呼んだときだけ）で測る。dry_run の収集経路には載せない。source なしの
  `p.audit()`・`render(strict=True)` は系列の JSON を読まず ffmpeg も起動しない（JSON の有無で指摘が変わらない。
  `tests/test_audio_measure.py` が測定の関数を差し替えて見張る）。正規化の測定パスと JSON は変えていない。
- `audit_project(project, *, transparent=False, source=None)` が計画の点検の後・`_finish`（levels）の前に
  `_audit_audio_measured(project, source, findings)` を呼ぶ: ①`loudness._measure_source`（source の音声に
  `loudnorm=print_format=json`。毎回・鍵なし。無い → FileNotFoundError、音声が無い → ValueError）
  ②`loudness._ensure_stems`（系列。BGM 役か前景が無ければ測らず None）。
- **系列の測定は `_build_stem_measure_cmd`**: `_build_loudness_measure_cmd` と同じく音声を持つ Object だけにして
  `_build_ffmpeg_cmd` を `_stem_measure_dir` を置いて呼ぶ（音声グラフを組み直さない）。`audiograph._stem_taps` が
  duck の後の枝を `filters.audio._is_bed` で2組に分け、組ごとに（2本以上なら `amix=normalize=0` →）
  `ebur128=metadata=1:framelog=quiet,ametadata=mode=print:key=lavfi.r128.M:file=<フォルダ>/<組>.txt`。
  両方を -map して `-vn -f null -t 総尺 -`。正規化の前を測る。
- **鍵**（`_stems_key`）: 書き出し先を固定の印 `<STEMS_DIR>` にして組んだコマンド（`-i` の直後は `_src_signature`）＋
  `_STEMS_VER`。しきい値は入れない。dry_run の後でも render の後でも、素材の置き場所が違っても同じ鍵。
  JSON は `__cache__/artifacts/loudness/stems_<鍵>.json`（`{"ver", "dt": 0.1, "bed": [M…], "fg": [M…]}`。
  コマ番号 = pts_time / 0.1 の四捨五入、書き出されないコマは null）。作り直しに全編の音声パスが要るので命中
  ガードを置き（`_read_stems` が形・版を検証、壊れていれば測り直す）、命中したら `cache._touch_hit`。
  書き込みは `_atomic_write_text`、作業フォルダ `__cache__/work/stems_<鍵>/` は読んだ後に消す。
  入力（チェックポイントなど render で作る生成物）が無ければ RuntimeError で「先に render する」と案内する。
  **測り方（グラフの分け方・ebur128 の設定・JSON の形）を変えたら `_STEMS_VER` を上げる。**
- 判定（`audit._stem_balance`）: 先頭 0.4 秒を除くコマで、R = 前景 M の P95、前景が鳴る ＝ M ≥ R − 20、
  BGM が鳴る ＝ M ≥ R − 50。両方鳴るコマの差の中央値 < `bgm_under_voice`（既定 6）で bgm-under-voice（区間は
  `_weakest_window`: 両方鳴るコマが 20 以上の 10 秒の窓のうち差の中央値が最小。総尺が 10 秒以下なら全体）。
  LRA > `lra_max`（既定 10）で loudness-range。audio-balance は必ず1件。

### `loop(crossfade=…)` は減衰を避けて周を重ねる（`filters/audio.py` の `_loop_crossfade_graph`）

引数なしの `loop()`（`crossfade=0`）は従来どおり `aloop` 1つで、グラフ・params（`{"until": …}`）とも
変えていない（test58 / test116 のスナップショットが守る）。`crossfade > 0` のときだけ、音声チェーンの
先頭に部分グラフを置いてその出力をチェーンの入力にする（`audiograph._object_chains` の `src_label`）:

- 使う区間 S = 元素材 [head, 減衰の始まり)、長さ L、周期 P = L − X。出力は「A = S[0, P)」の後に
  「Q = fadein(A) + fadeout(S[P, L)) を P まで apad」を `aloop` で無限に続けたもの（`concat`）。
  1周ずつ adelay して amix する形にしないこと（`aloop` が2周期分を抱え、形が周の数で変わる）。
- **先に `aresample=48000` → `asetpts=N/SR/TB` してから区間をサンプル数で書く**（`atrim` の
  `start_sample` / `end_sample`、`afade` の `ns`、`apad` の `whole_len`、`aloop` の `size`）。素材の
  周波数を probe しないので size の見積もり不足（§5「48kHz・ステレオへ揃える」）が起きない。
  `afade` は標本ごとに利得を計算するので、§4.9 の音声フレームの粒度の問題は無い。
- `tail="auto"` の減衰の始まりは `audio.py` の `_measure_loop_decay`（8kHz モノラル s16 へデコードし、
  0.5 秒窓の二乗和を整数で比べる。numpy に依存しない）。**測定は dry_run でも行う**
  （`normalize_audio()` のような表記 `<MEASURED_…>` にしない）。値は素材の内容だけで
  決まる決定的な関数なので、cold / warm で main が変わらず、検証（区間がつなぎの2倍以下なら
  ValueError）も dry_run で効く。結果 JSON（`__cache__/artifacts/loop_decay/<鍵>.json`。鍵は
  `_src_signature` と測り方の定数・`_LOOP_DECAY_VER`）は命中ガードつき（原子的に書き、壊れていれば
  測り直す）。**測り方を変えたら `_LOOP_DECAY_VER` を上げる。**
- **`__cache__` の生成物には `tail="auto"` を使わせない**（cold の dry_run ではまだ無く、測れないので
  cold / warm でコマンドが食い違う）。`tail=秒` の長さは生成物なら `Object._generated_length`、
  素材なら probe（`audiograph._build_aloop_filter` と同じく `obj.audio_source` を見る。区間は `audiograph._loop_body_bounds`）。
- `p.audit()` の `bgm-loop`（info）は crossfade なしの loop だけに出す。
- 回帰は `tests/test_loop_crossfade.py`（部分グラフの出力と期待値の標本単位の一致・実レンダの
  20ms ごとの音量・cold / warm・エラー）と test136 のスナップショット。

### `mute` はタイムラインの秒で、adelay の後の aeval（`filters/audio.py` の `_mute_regions` / `_build_mute_filters`）

- 時刻（数値・アンカー名・Cue）は `audio.py` の `mute()` が `timeline._require_when` で検証して params に
  そのまま持ち、`_mute_regions(project, obj)` が `_abs_seconds` で解く（解いた後の end ≤ start・鳴る窓に
  掛からない区間は ValueError）。**フィルタ・計画の点検（audit）・viz はこの1関数を呼ぶ**（解き方を
  ほかに書かない）。区間は値で並べ替えるので、書き方・積む順・`@` に依らず同じ式（数は小数6桁）。
- 音声チェーンの **adelay の後・形式統一の前**に `asetpts=N/SR/TB` → `aeval='val(ch)*(式)':c=same` を置く
  （式の t はタイムラインの秒）。mute の無い Object には何も足さない（`_build_mute_filters` は空）。
  本レンダ・並列レンダと区間結合の音声レグ・正規化の測定パスが同じ `_build_ffmpeg_cmd`（→ `audiograph.py`）を通る。
- **volume（eval=frame）にしない**: 256 サンプルに刻んでも 10ms のランプが2段の段差になりクリックが出る
  （§4.9）。aeval は標本ごとに評価するので、式は「ランプを含む効く範囲の端」で時間を割った
  `if(lt(t, 境目))` の二分木にし、各小区間には効く区間の項だけの `min` を置く（区間 200 個でも浅い）。
- **asetpts を外さない**: loop(crossfade=, head>0) の部分グラフの後の adelay は頭の無音のフレームに pts を
  付けず、aeval の t が NaN になる（end=None の区間で 0 × NaN の標本が出て AAC が Invalid argument。
  FFmpeg 8 実測）。aeval は初期化時に式を評価しないので §4.8 の `_VOLUME_T_EXPR` は要らない。
- 音の鳴る区間（`_sounding_intervals`。mute(db=None) の無音を引く）・BGM 役（`_is_bed`。duck_under・loop・
  mute）・`_audio_window` も `filters/audio.py` に置く（audit.py から移した。点検とレビューが共用する）。
- mute の式の形を変えたら、`from_project` の `audio_graph` を上げる（mute を含むサブプロジェクトだけ）。
  回帰は `tests/test_mute.py`（形・点検・viz・実レンダの PCM）と test140 のスナップショット。

### 絵の列は1本の動画にまとめる（`stillseq.py` の `stills()` / `frames()`）

全面 PNG を1枚ずつ Object にすると、どの入力も 0 秒から流れて出番まで捨てられるので
手間が「枚数 × 尺」に比例する（実測: 100枚×6秒で ffmpeg のメモリ 31GB。入力 300〜600 本で
コマンド長が WinError 206）。`stills()` は concat demuxer、`frames()` は標準入力の生 RGBA から
**qtrle（argb）の .mov を1本**作り、Object を1個返す（同じ 100枚×6秒が 68 秒・1.2GB・4.6MB）。

- **符号化は qtrle 固定**（FFV1 にしない）。可逆で alpha を持ち、前のコマと同じ画素を飛ばすので
  同じ絵の続く区間がほぼ 0 バイト（実測 3600 コマ: qtrle 1.0MB / FFV1 353MB / VP9 4.4MB だが
  書き出し 40 倍遅く非可逆）。キーフレームは先頭だけ（`-g` を大きく。-g 300 で 5 倍に膨らむ）。
  .mov のタイムベースは 1/fps で割り切れる（§4.7 の丸めが起きない）。
- **ffconcat の各 `file` に `option framerate` を書く**。無いと画像のタイムベースが 1/25 になり、
  30fps で切り替わりが1コマずれる（実測 200 か所中 27 か所）。`duration` は µs へ丸めた
  開始時刻の差で書く（1件ずつ丸めた尺を足させない）。
- **切り替わりは「境目の累積秒」を最も近いフレームへ丸める**（`_stills_schedule`。秒は 10 進の
  有理数で足す）。1枚ずつ丸めて足すと誤差が積もる。丸めた結果は `obj.starts` /
  `obj.frame_counts`。鍵には秒ではなくフレーム数を入れる（同一出力なら同一鍵）。
- リスト（.ffconcat）は絶対パスを含むので、生成の直前に毎回書く（鍵は内容由来で、素材の
  置き場所が変わっても同じ。古いリストを命中させない）。動画本体は命中ガードあり
  （再生成に全コマの描画が要る。原子的に書き、0 バイトは命中扱いにしない）。
- **`stills()` の生成コマンドには `-reinit_filter 0` が要る**。画素形式の違う画像（RGB の PNG と
  RGBA の PNG、パレット、グレースケール）が混ざると、既定では形式が変わるたびにフィルタグラフが
  作り直され、fps フィルタの抱えていた前の絵のコマが捨てられる。`-frames:v` は末尾に再掲した
  最後の絵で埋まるので枚数は合い、exit 0 のまま絵の消えた動画が出来る（FFmpeg 8.0 実測:
  RGB + RGBA の 3 コマずつが 6 コマとも2枚目）。符号化の違う画像（PNG + JPEG）はデコーダが
  最初の画像のもので固定されて落ちるので、検証で拒否する（`_check_same_codec`。先頭バイトで判定）。
- **コマ数を確かめてから確定する**（`_commit_verified`。ffprobe の `nb_frames`）。ffmpeg は入力の
  途中で絵が落ちても exit 0 で終わることがあり、短い動画が一度確定すると命中し続ける。
  `frames()` で「ffmpeg が先に落ちた」と見なすのは**標準入力への書き込みの失敗だけ**
  （`draw` の呼び出しごと `except OSError` で包むと、`draw` の中の FileNotFoundError を握りつぶす）。
- `stills()` の画像の指紋は `_src_signature` ではなく **`_file_fingerprint` を直接**使う（全画像の
  実在を検証で要求しているので常に内容で見られる。`__cache__` 配下の自作ページ PNG を
  パス署名にすると、書き直しても古い動画が命中する）。fps は有理数の表記（`_fps_text`）で
  鍵とコマンドの両方に入れ、画像と同じ寸法の `size` は指定なしと同じ扱い（同一出力なら同一鍵）。
- **`frames()` の鍵は呼び出し側の `key` だけ**（+ コマ数・fps・size）。`draw` のコード指紋は
  混ぜない: バイトコード指紋（plugins.py の方式）は内側の lambda / 内包表記がメモリアドレスつきで
  現れ、レイヤーは Plan / Render で2回 exec されるので鍵が2回で食い違う。
- 最後のコマの保持は §4.10 を参照（判定はパス）。

### キャッシュ鍵（フィンガープリント）

- **素材は内容ハッシュ**（sha256 先頭16桁、`cache.py` `_file_fingerprint`）。
  パスにも mtime にも依存せず、同一バイト列なら別マシンでも鍵が変わらない。
  ただし環境ごとに生成内容が変わる素材は、その内容差が下流の鍵へ伝播する。
  高速化は最外側の1レンダ内だけメモ化し、ネストしたサブプロジェクトとは共有する。
  `_begin_render_pass` で `_FFP_MEMO` を破棄し、同じ size/mtime の差し替えも次回検出する。
  **ディスクキャッシュ（`__cache__/ffp.json`）は撤廃した**
  — (パス, サイズ, mtime) を参照キーに永続化すると、mtime を保持するコピー
  （`cp -p` / `rsync -t` / `tar -x` / `unzip -o`）で同サイズの別内容に差し替えたとき
  古いハッシュを返し「変更したのに再生成されない」。復活させないこと。
- **ソース署名は `_src_signature` に一本化**（`cache.py`）。キャッシュ生成物
  （`__cache__` 配下）は**パス署名**、素材は**内容指紋**。鍵本体もバケット（`_src_bucket`）も
  同じ方針にすること。片方だけ内容指紋にすると、上流キャッシュ生成物を持つ
  下流アーティファクト（morph/particle/checkpoint）のパスが `__cache__` の有無で変わり、
  dry_run と実レンダのパスが食い違う（＝実レンダ後にスナップショットが落ちる）。
- **パラメータは `_op_fingerprint_str`**（`cache.py`）。
- **例外: Blender の版は X.Y で止める**（`blender()`・`puppet_clip()` の鍵。`blender._blender_identity()` が
  `--version` の1行目をプロセスにつき実行ファイルごとに1回だけ読む。dry_run でも）。実行ファイルの内容指紋・
  修正版 X.Y.Z は入れない（修正版の入れ替えで数時間の描画を捨てない）。そのため同じ鍵でも別の機械・別の修正版では
  画素が違いうる（docstring に明記）。ドライバ・svb・ワーカーの内容指紋も入れないので、描き方を変えたら
  `_BLENDER_VER` / `_PUPPET_VERSION` を上げる。
- **生パスを鍵に混ぜないこと**（リポジトリの置き場所でキャッシュ鍵が変わり移植性が壊れる）。
  パスを取るパラメータは `cache.py` の `_OP_PATH_PARAMS` で除外し、代わりに内容指紋
  （`lut_ffp` / `mask_ffp` / `tgt_ffp` / `asm_ffp`）を混ぜる。プラグインは
  ビルダー関数のコード指紋 `plugin_ffp` を混ぜる。
  素材が読めない場合のみ `_norm_src_path`（cwd相対・`/`区切りへ正規化）へフォールバックする。
- `policy` は鍵に含めない（意図的）。`quality="fast"` は、その op が実際に
  `~` の軽い代替処理を使って出力が変わる場合だけ含める。未対応 op の raw な
  品質ヒントを鍵へ混ぜると、同一出力なのにキャッシュだけ分裂するため禁止。
  **この「同一出力なら同一鍵」は品質ヒント以外にも適用される。**
  効かない条件のパラメータを無条件に鍵へ混ぜないこと（例: `audio_viz` の `color` は
  `kind="waves"` でしかフィルタに現れないので、鍵にも waves のときだけ入れる）。
- **`*_cache_path` 系に呼び出し側の raw hint を渡さない。** 鍵に使う品質は
  関数内で ops / op から再導出する（以前は使われない `quality` 引数が生えていて、
  シグネチャを見ると効くように誤解できた）。
- **レイヤーキャッシュの `anchors.json` は `_resolve_anchors` の結果を切り出す。**
  `layercache.py` の `_get_layer_data` が独自にタイムラインを走査するのではなく、
  正規リゾルバが解決した `self._anchors` から `_anchor_defined_in`（所有レイヤー）で
  そのレイヤー分だけを取る。**アンカー解決のロジックを二重実装しないこと**
  （旧実装は名前つきの Object の `X.start`/`X.end`・`@`・`>>`・`until` を落として空の
  メタを書いていた）。
- **部分レンダの `cache='make'` は計画時に拒否する。** 部分的な web 素材を全編用に保存しない。
  Object の priority 上書きでレイヤー外との重なり順が変わる場合もキャッシュを拒否する。
  外部アンカーの参照名と解決値は Plan から `external_anchors` メタへ控え、鮮度に含める。
  音声の控え（`audio_sources`）の無い旧形式のメタは陳腐扱い（`_layer_cache_is_fresh`）。
  再生時に記録済みの素材を probe して控えを補う救済は refactor M3 で消した（戻さない）。
- **`from_project` の解決済みレイヤー param は子の鍵に入れ、生成物の署名を親の依存へ渡す。**
  `video_sequence` は入力 Object の `_generated_length` と確定済み音声有無を優先し、
  未生成時の probe と生成後の丸めで計画を変えない。
- **レイヤーキャッシュのパスは必ず `Project._layer_cache_paths_for(spec)` 経由で取る。**
  `_layer_cache_paths(filename, project)` を直呼びすると `spec` の `cache_quality` が落ち、
  品質は鍵と拡張子の両方に効くので**静かに別物のパス**を指す。

### `~` 品質ヒントの契約

> **現状これは未実装の拡張点。** `cache.py` の `_FAST_HINT_OPS` は空集合で、
> 軽い代替処理を持つ op は1つも無い。`~` を付けても出力もキャッシュ鍵も変わらない。
> 以下は「実装するときに何を守るか」の定義。

- Effect / Transform / AudioEffect で共通。内容を削除・無効化する演算子ではない。
- 軽い代替処理を持つ op はそれを使い、持たない op は通常と同一の処理を行う。
- 未対応ヒントは正常動作なので、エラーや実行時警告を出さない。報告は
  `p.audit()`（品質lint。`quality-hint-ignored` として info 級で列挙）に集約する。
  厳格運用は `p.audit(strict=True)`（warning があれば RuntimeError）。
- 明示的な映像・音声削除はそれぞれ `delete()` / `adelete()` を使う。
- 対応 op を増やすときは実処理、`cache.py` の `_FAST_HINT_OPS`、マニフェスト、
  出力差とキャッシュ鍵のテストを同時に更新する。

### キャッシュ書き込みは原子的に

`ffmpeg.py` の `_run_ffmpeg_to_cache` を使う。`_unique_tmp_path` が返す
同一ディレクトリ・同一拡張子の PID + UUID 付き一時パスへ書いて
成功時に `os.replace` する。**最終パスへ直接書かない**（中断すると壊れたファイルが
キャッシュとして残り、次回以降ずっと使われてしまう）。コマンド中に cache_path が
現れなければ `ValueError` で即失敗する（置換漏れの検出）。

**`__cache__` 配下は ffmpeg 出力だけでなくテキストも必ず `_atomic_write_*` 経由**
（`text.py` の `_ensure_textfile` と karaoke の ASS、`chapters.py` の
`_write_chapters_metadata` 等）。
ファイル名が内容ハッシュなので、切り詰められた残骸が一度でも残ると以後どのレンダでも
再生成されず黙って使われ続ける。「存在すればスキップ」ガードも置かない
（残骸を永久に温存する）。
**`_atomic_write_text` は改行を変換せず LF で書く**（`newline="\n"`）。Windows 既定の
CRLF で書くと FFmpeg 8 の drawtext が textfile の `\r\n` を改行2回として描き、
複数行 `text()` の行間が倍になる（実測）。`_ensure_textfile` は内容中の CR も LF へ
正規化してから鍵と本文を作る。ASS・FFMETADATA・concat リスト・anchors.json・
チャプター目次も LF で問題ない（`tests/test_text_newlines.py` がバイトで検証）。

**この「ガードを置かない」規則が当てはまるのは、再生成がタダ（内容から一意に
書き直せる）な成果物だけ。** `tts.py` のように**再生成に外部エンジンやネットワークが
要る**キャッシュは、命中ガードを置いてよい。その条件は2つ:
① 書き込みが原子的であること、② 0バイト等の明らかな残骸を命中扱いにしないこと。
`loudness.py` の測定結果 JSON（再生成に音声の全編パスが要る）も同じ扱いで、
`_read_measurement` が形を検証し、壊れていれば測り直す（self-heal）。

同じ理由で、VOICEVOX の鍵に混ぜるエンジン署名（接続先 + `/version`）は
`<cache_dir>/engine_sig.json` に控え、**エンジンに届かない間だけ**その控えで鍵を作る
（キャッシュに当たれば使い、合成が要るときだけ ConnectionError）。届けば必ず実測が勝ち、
控えも上書きする。`tts_marks()` の `<鍵>.marks.json`（合成に使った audio_query の控え。
wav と同じ鍵なので、エンジンの版が変われば使われない）も同じ扱いで、`_read_marks_query` が
形を検証し、壊れていれば問い合わせ直す。**合成と時刻計算のクエリは `_voicevox_query` の
1か所で作る**（別々に組むと、調整が片方にだけ漏れて語の時刻が wav とずれる）。
ffp.json（撤廃済み）の罠は「古い永続値が実測より優先される」ことで、
これは「実測できない間だけ最後の実測値を使う」逆向きの使い方なので、罠には当たらない。
**控えを実測より優先する使い方に変えないこと。**

### Object を `__init__` を通さずに作るときは `Object._bare()` を使い、新しい属性は `_init_fields` に足す

`__init__` は media_type の判定・web の検証・現在の Project への自動登録までするので、
text 系（`text.py` の `_new_text_object`）・キャッシュ再生レイヤー（`layercache.py` の
`_load_cached_layer`）・フィルタを組む一時 Object（`checkpoint.py` と `objects.py` の
compute のコマンド）は `__init__` を通さない。これらは
**`Object._bare(source, media_type, *, has_video, has_audio)` で作る**（Project に登録しない。
登録は呼ぶ側）。**src の中で `Object.__new__` を呼ぶのは `_bare` の中だけ**にする。

- **Object に属性を足すときは `Object._init_fields()` に足す**（`__init__` と `_bare` の両方が
  ここを通るので、初期値を書くのは1か所で済む）。**クラス属性の既定は増やさない**
  （`_audio_source` などの今あるクラス属性は動かさない）。以前は手組みの各所へ `__init__` と
  同じ初期値を書く約束だった。1か所でも書き漏らすと、足りない属性が呼び出し側の
  `getattr(..., None)` に救われて長く潜伏し、誰かが直接属性アクセスを1行足した瞬間に
  その経路（text / progress_bar / キャッシュ再生レイヤー）だけ AttributeError になる。
- `has_video` / `has_audio` は既定値を持たない keyword 専用（呼ぶ側が必ず決める）。text と
  レイヤーキャッシュの Object は `has_audio=False` と明示する。未判定の None にすると、
  `has_audio` を読んだときに素材を probe しに行く（text は合成 ID の probe が失敗して警告が出る。
  `__cache__` の生成物を source に持つ Object では、未生成の間は probe しないので cold / warm が
  食い違いうる）。一時 Object のように読まれないものは None（未判定）を渡す。
- 名札の属性（`_scope`・`_scene`・`_info`・`_site`・`_kind`）は `__init__` と text 系だけが
  `Object._stamp_context()` で文脈から置き直す（`_bare` の一時 Object は `_init_fields` の既定のまま）。
- `tests/test_object_bare.py` が、`vars(Object._bare(…))` と `vars(Object(画像))` の属性の
  名前が同じこと、src の中で `__new__` を参照するのが `_bare` の中だけであること
  （ソースの走査。Object 以外のクラスが自分の `__new__` の中で呼ぶ `super().__new__`、つまり
  `expr.py` の str / float の派生は除く）、`has_video` / `has_audio` を省くと TypeError に
  なることを見張る。

### text 系（drawtext）は焼けない。文字を画像にするのは `text_image()`（`textimage.py`）

`media_type == "text"`（text / typewriter / counter / subtitles / progress_bar）は実体ファイルを
持たず、`_plan_object_checkpoints` はベイク対象外として None を返す。ベイクでしか実現できない
終端フレーム Effect（`_TERMINAL_FRAME_EFFECTS`）と `compute()` は、**黙って無視せず ValueError で
`text_image()` を案内する**（構築時の `Object._append_effect` と計画時の両方。文言は
`objects.py` の `_text_terminal_effect_message` の1か所）。

`text_image()` の規則:

- **PNG は構築時（レイヤー exec 中）に描く**。dry_run でも描く（`asset()` の取り込みと同じ扱い。
  source が常に実在するので寸法を probe でき、dry_run と実レンダでコマンドが食い違わない）。
  `formula()` のように実レンダ直前まで遅らせない。
- 鍵は「折り返し後の配置・書式・フォントファイルの**内容指紋**・Pillow の版・`_TEXT_IMAGE_VER`」。
  配置に現れない引数（折り返しが起きない `max_width`、1行のときの `line_spacing`、
  `border=0` のときの `border_color` など）は鍵に入らない（同一出力なら同一鍵）。
  字の無い区間（空文字・改行だけ）は書式を登録しない。太さは `_variation_coords` が
  **軸の値**へ正規化してから鍵に入れる（`weight="Bold"` と `weight=700` は同じ鍵。
  既定の軸の値と同じ指定は指定なしと同じ鍵）。
  描き方を変えたら `_TEXT_IMAGE_VER` を上げる。
- **スナップショット（`tests/projects.py` の `_SPECS`）には載せない。** 鍵がフォントファイルの
  内容指紋と Pillow の版を含み、PNG のパスも、それを入力にした morph / particle /
  checkpoint の鍵も環境ごとに変わるため。コマンドの形は `tests/test_text_image.py` の
  dry_run テスト（PNG が画像入力になる・粒子の生成物へ差し替わる・繰り返して同じ出力）で、
  エラーケースは `tests/test_errors.py` の `check_text_*` で守る。
- 行頭禁則の追い出しは `_KINSOKU_MAX_PULL` 単位まで。禁則字でない単位に届かなければ
  送らずに元の位置で折る（上限が無いと「！！！！！」で1行1字の行を量産する）。
  半角の語は全部の字が禁則字のときだけ禁則扱い（`.env` は語）。長音・リーダは禁則に入れない。
- 豆腐の判定は **cmap が正**（`_cmap_lookup`。format 4 / 12 を自前で読む）。画素が
  `.notdef` と同じかどうかは cmap を読めないフォントだけのフォールバック
  （MS ゴシックの `□` U+25A1 は cmap に在るのに絵が `.notdef` と同じで、画素だけだと誤判定する）。
- 命中判定は「存在すれば」ではなく `_cached_png_ok`（PNG として開けて・寸法が合い・`verify()` が通る）。
  切り詰められた残骸は書き直される。書き込みは `_write_png_atomic`。
- レイアウトは `ImageFont.Layout.BASIC` に固定（raqm の有無で字送りが変わると同じ鍵で違う絵になる）。
- 色つきの字を透明な RGBA へ `ImageDraw.text` で直接描かない（縁の画素の RGB が黒へ寄る）。
  色ごとの L マスクへ描いてから `_tint` で着色して重ねる。
- 可変フォントの wght は fvar を自前で読んでタグで探す（PIL の `get_variation_axes()` は
  表示名しか返さない）。
- `p.audit()` への申告は `Object._text_image`（dict）。チェックポイントが resize / scale を焼くと
  op が Object から外れるので、`_apply_checkpoint_final_state` が焼く前の op を
  `Object._pre_checkpoint_ops` に控え、audit はそこから画面上の倍率を求める。

### 図解アニメ（`framekit.py` とその上の図）

`regex_view` / `slots` / `text_transition` / `odometer` / `framed_text` / `flow_graph` / `flow_tree` / `globe` / `annotate` /
`glint` / `timeline` / `chart` は、
Python で描いたコマを `framekit.build`（中身は `frames()`）へ渡して透過の .mov を1本作り、
Object を1個返す。鍵・描画・時刻・文字・金型テストの規則は `framekit.py` の1か所に置く
（内部モジュール。`from scriptvedit import *` には入らない）。

- **鍵は「kind・図の版・`_FRAMEKIT_VER`・`norm(params)`・偶数へ切り上げる前の寸法・
  `fonts=` に渡した Sprite の署名・files の内容指紋」**（フォントを使うときだけ、その内容指紋と
  Pillow の版も）。`draw` のコードは鍵に入らないので、**描き方を変えたら版を上げる**（下の表）。
  `draw` の中で作る文字や `fonts=` に渡さない文字は params に入れる（入れないと古い図が命中する）。
  配置の結果（座標）のように params から決まる値は鍵に入れない（同一出力なら同一鍵）。
- `fk.build(parts=[…])` は図の中の要素の申告（`obj.part()` へ渡すだけ。鍵・画素は変わらない）。build は
  名札の自動の葉の種類（`obj._kind`）を kind に置く。
- **絵は金型テスト（`tests/golden/<種類>/`）で守る**。作り直しは絵を目視してから
  `pytest tests/<その図のテスト> -k golden --golden-update`。`--golden-update` は版定数が金型と
  同じまま絵だけ変わったものを**書き換えずに失敗させる**（版を上げずに小さな変化が積もらない
  ように）。金型と別のフォントの環境では skip する（理由に「フォント」を含む）。
- **生成物の `_origin_sources` は .mov 自身を先頭に持つ**（`stillseq._finalize_hold_object`。
  stills / frames / framekit.build の共通）。外から来る params（環境変数・`p.param()`）で鍵が
  変わっても、`cache='auto'` のレイヤーキャッシュが作り直される。
- **座標は SVG と同じ連続座標**（画素 (i, j) は [i, i+1)×[j, j+1)）で、縁は画素の正方形が図形に
  入る面積（箱フィルタの被覆率）。cv2 の LINE_AA / fillPoly は使わない（幅が合わず、端数の
  位置に反応しない。実測は framekit の docstring）。
- **blit の変換（端数位置・回転・縮小は INTER_AREA → INTER_LINEAR）は `framekit.warp_patch` の
  1か所**。text_transition の字（縁取りと塗りの2ch）も同じ関数で写す。図のモジュール
  （`fx_*.py`）は framekit の私有関数（`fk._*`）を呼ばない。共有したい処理は framekit の
  公開関数にする（`tests/test_framekit.py` が見張る）。選択肢の検証は `validate._require_choice`。
- 文字を描く図は `text=fk.text_meta(...)` で `p.audit()` へ申告する（一番小さい字の大きさ・装飾）。
- **図が共有する次の小物は framekit のものを使い、fx_* に同じものを書き直さない**
  （挙げていない小物（ease_out_cubic など）は図のモジュールにあってよい）: 秒の検証
  `fk.sec(fn, name, v, *, none=False)`（0 以上の有限の数。上限なし。none=True だけ None を通す）・
  長さの検証 `fk.dur(fn, name, v, *, zero=False)`（0 より大きく 3600 以下。zero=True は 0 も通す。
  None は受けない。既定の長さは図の側が決める）、描画役を持つ図の draw `fk.renderer_draw(make,
  n_frames, fps_frac)`（最初の呼び出しで make()、`renderer.frame(i/fps 秒)` を返し、最後のコマの
  後に手放す）、板つきの字 `fk.plate(fn, content, *, fill=None, width=None, **fmt)`（既定の板は
  `_PLATE`。字の色は板の明るさで決まる。chart の今の値の札もこれ）、折れ線を弧長で切る
  `fk.cut_path`、`fk.clamp01`・`fk.ease_io`（ease_in_out_cubic）、絵のぼかし `fk.blur(src, sigma)`
  （事前乗算のまま4チャンネルを同じガウスで。端は複製。σ=0 は恒等の写し。annotate の focus の blur）、
  札の置き場所 `fk.place_callouts(points, sprites, obstacles, bounds, *, gap=14)`（標準ライブラリだけ・決定的。
  側は右から反時計回りの8つの順に試し、（はみ出し・ほかの点と先の札に重なる数・obstacles に触れる数・順番）の
  辞書順の最小。先の点が優先。置き方を変えたら `_FRAMEKIT_VER` を上げる。geomap の札）。秒と長さの検証は
  `validate._require_number`。
- 依存は numpy・opencv-python・Pillow（extra は `figures`。`framekit.need()` が遅延 import）。
  dry_run は `draw` を呼ばない。
- スナップショット（test117〜128・132〜135・137・142〜144）では、図の版を上げると frames の .mov の鍵ハッシュ
  だけが変わる。**`_FRAMEKIT_VER` を上げたら全部の図のスナップショットを、差分を目視してから
  作り直す**（鍵にフォントか Pillow の版が入る図は `_FIGURE_FONT_DEPENDENT_TESTS` で畳まれる
  ので通るが、test127・128・132〜135 は畳まない）。
- 地図のデータは **Natural Earth の2つを同梱している**: globe の land の **1:110m の陸**
  （`src/scriptvedit/data/ne_110m_land_1440.png`。`land=True` が既定。`False` で陸なし、`None` は
  ValueError）と、geomap の basemap の **1:50m の陸と国境（admin 0 の境界線）**
  （`src/scriptvedit/data/ne_50m_land_borders.svgeo`。`basemap=True` が既定）。この2つが同梱の素材・データ
  （`assets/` と `data/`）の「全部自作・第三者素材ゼロ」の**例外**（どちらもパブリックドメイン。自作の大陸は
  不正確な地図が実データに見え、同梱しないと既定が陸の無い地球・下地の無い地図になるため。ユーザーの承認済み。
  1:50m は docs/plan/README.md §8.2）。県・州の形（admin 1）は同梱せず `fetch naturalearth` で取る。素材ではなくライブラリとして同梱している
  formula() 用の KaTeX（`templates/vendor/katex/`。MIT。同ディレクトリのライセンスに従う）は
  この原則の外。`data/licenses/` も素材ではなく、同梱のワーカー `blender_runtime.py` と blender() のドライバ・svb
  （`templates/blender/driver.py`・`svb.py`。GPL-3.0-or-later。純粋な計算の `svb_geo.py` とコアは MIT のまま）のライセンス文なので、この原則の外。出典・利用条件・元データの SHA-256 は同じフォルダの `NOTICE.md` と PNG の
  tEXt（1:50m は .svgeo のヘッダ）。作り直しは `scripts/make_land_mask.py`（1:110m）と `scripts/make_geo_data.py`
  （1:50m。どちらもネットに出る。手元の zip を渡して `--check` で再現の確認）。
  作り直したら `NOTICE.md` の SHA-256 も直す（`tests/test_fx_globe.py`・`tests/test_fx_geomap.py` が突き合わせる）。
  package-data の書き漏れは editable install のテストでは分からないので、CI の build ジョブが
  wheel の中身とインストール先から読めることを確かめる。
- globe の既定の見た目（陸の点 0.55・拠点の点の堀と光の輪・ortho の `atmosphere=0.25`・plate の
  `view="auto"`）は見本動画で拠点の点が陸に埋もれたのを受けて決めた。`view="auto"` の選んだ経度は
  鍵に入る（手で同じ経度を書いたのと同じ鍵。選び方を変えても、選ぶ経度が変われば鍵が変わる）。
  堀と光の輪（`_disc_cov`）は `_fade_line` と同じく、円の数 × 窓の画素を `_WINDOW_CHUNK` ずつに
  分けて計算する（**点の数に比例してメモリを確保しない**。globe は 20 万点まで受けるので、
  全部の円の窓を一度に作ると 2 万点で 1 コマ 1.5GB になった）。`points(halo=False)` は芯だけ
  （既定の `halo=True` は鍵に入れない）。

| 図 | モジュール | 版定数 | 金型 |
|---|---|---|---|
| 共通部品 | `framekit.py` | `_FRAMEKIT_VER`（全部の図の鍵に入る） | `tests/golden/framekit/` |
| regex_view | `fx_regex.py`（照合は `regex_vm.py`） | `_REGEX_VIEW_VER`・`_REGEX_VM_VER` | `tests/golden/regex/` |
| slots | `fx_slots.py` | `_SLOTS_VER` | `tests/golden/slots/` |
| text_transition / odometer | `fx_textmove.py` | `_TEXTMOVE_VER` | `tests/golden/textmove/`（字は同梱の自作フォント `svtm_block.ttf`。作り直しは同じ所の `make_font.py`、fonttools が要る） |
| framed_text（枠つきの字: 線が先・字が後） | `fx_framedtext.py` | `_FRAMED_TEXT_VER` | `tests/golden/framedtext/`（字は同梱の自作フォント `svtm_block.ttf`） |
| flow_graph / flow_tree | `fx_flow.py` | `_FLOW_VER` | `tests/golden/flow/` |
| globe | `fx_globe.py` | `_GLOBE_VER` | `tests/golden/globe/` |
| geomap（地図: 地域の塗り・経路・札・凡例・zoom） | `fx_geomap.py` | `_GEOMAP_VER` | `tests/golden/geomap/`（字は同梱の自作フォント `svtm_block.ttf`） |
| annotate（画像の矩形に囲み・下線・照らし・寄り・札・隠す） | `fx_annotate.py` | `_ANNOTATE_VER` | `tests/golden/annotate/` |
| glint（ロゴなどの画像に光の帯が一度走る） | `fx_glint.py` | `_GLINT_VER` | `tests/golden/glint/` |
| timeline | `fx_timeline.py` | `_TIMELINE_VER` | `tests/golden/timeline/` |
| chart（データのグラフ: 線・階段・面・ローソク足・棒） | `fx_chart.py` | `_CHART_VER` | `tests/golden/chart/` |
| fly_to（終端フレーム Effect。framekit は使わない。§5「bakeable / live」） | `morph_flight.py` | `cache.py` の `_FLIGHT_VER` | `tests/golden/flyto/` |

`regex_trace` / `regex_count` / `regex_view` の規則:

- `regex_vm.py` は **scriptvedit 内 import ゼロの葉**（標準ライブラリだけ）。照合は再帰を使わない
  （後戻り点は明示のスタック、捕獲と取り分は undo ログ。再帰版は空白 1000 個で C のスタックが
  溢れた）。命令の組み方・event の記録の仕方を変えたら `_REGEX_VM_VER` を上げる（regex_view の
  鍵に入る。event の列そのものは鍵に入れない）。
- `re` との一致は `tests/test_regex_vm.py` の差分ファジング（3.10 / 3.11+ の両方）で守る。
  sre の既知の癖（3.10 の印の戻し忘れ、3.11+ のグループに付けた min≥2 の所有量指定子）は
  ファジングの文法から外し、そのテストの docstring の表に書いてある。
- `fx_regex.py` は framekit.build の上。描き方を変えたら `_REGEX_VIEW_VER` を上げ、絵を目視してから
  `pytest tests/test_fx_regex.py -k golden --golden-update` で `tests/golden/regex/` を作り直す。
  スナップショット（test117〜119）は図の寸法がフォントのメトリクスで変わらないよう `size=` を
  固定し、frames の鍵ハッシュだけを `_FIGURE_FONT_DEPENDENT_TESTS` で畳む。
- regex_view の描き直しは「帯（細帯）ごとの署名が同じなら前の画素を使い回す」。**描くのは署名に
  入れた値（丸めた座標）だけ**にし、tape の動く印は上端・下端の範囲で触れる細帯を全部描き直す
  （印を足すときは範囲を控えめに取る）。順に描いたコマと、そのコマだけを新しい図で描いたコマが
  画素まで同じことを `test_sequential_and_fresh_frames_match` が確かめる。
- regex_count の外挿は、上限のある量指定子の「上限の手前の増え方」で当てると黙って数倍ずれる。
  当てはめの n は式の中の有限の回数・幅の最大（`_Program.reach`）より先に置き、`{m,n}` 型が
  あれば当てはめの外の大きな n でも検算する（この安全域を外さないこと）。

`flow_graph` / `flow_tree`（`fx_flow.py`）の規則:

- 鍵は「ノード・辺・layout の引数・出来事（呼んだ順）・色・寸法」と、文字があるときだけ
  フォント。**配置の結果（座標）は鍵に入れない**ので、配置の手順（BFS・重心法・radial の角度・
  点の塊の散らし方）や描き方を変えたら `_FLOW_VER` を上げ、絵を目視してから
  `pytest tests/test_fx_flow.py -k golden --golden-update` で `tests/golden/flow/` を作り直す。
- 毎コマの描画は uint8 の上で「触れた画素だけ」重ねる（float の全面キャンバス＋to_rgba8 は
  1080p で毎コマ約 30ms かかり、葉 3000＋パケット 200 で 40ms に収まらない）。framekit の
  polyline / to_rgba8 は辺の層（cut の進み具合ごとに使い回す）にだけ使う。
- 経路（BFS・Dijkstra）と配置は自前（networkx は import しない。版で結果が変わらないように）。
- **描く線とパケットの道は同じ折れ線（`_edge_pts`）から作る**。扇（細く薄い辺）も各辺の
  折れ線を往復して描く。別々に作ると `curve=` を渡したときにパケットが辺から外れる（実際に
  扇だけ直線で描いていて 67px 外れた）。
- 点の文字の置き場所は `_refine_labels` が辺・ノードとの重なりで選び直す（layered の第一候補は
  `_layered` の中、余白を測る前に決める）。鍵には配置の結果と同じく入らないので、選び方を
  変えたら `_FLOW_VER` を上げる。
- パケットの札（send の label）は**ノードの枠・点・ノードの文字・先に出た札に重ねない**。
  `_place_packet_labels` が build の描くコマの秒（`Fraction(i) / fps`）ごとに札の矩形を出し、
  重なるコマを隠す区間にする（描くときは `_plabel_alpha` で区間の中を α 0、前後
  `_PLABEL_FADE` 秒で薄れる・現れる）。重なりを辺との交差と同じ秤の「量」で比べて側を1つに
  保つだけだと、着く先の文字や出たばかりの box を覆った（見本 s13）ので、量ではなく隠す。
  採点と描画は同じ `_plabel_side` / `_plabel_at` で同じ秒の位置を出す（別々に書くと、
  隠すと決めたコマと描いたコマがずれて、重なりが漏れる）。
- 札の側（`_plabel_side` の側の列）はコマごとに選び直さない（ぱたぱた入れ替わる）。変えて
  よいのは途中のノードの先で1回と、止まる所で1回（`_PLABEL_REST_SIDES` = パケットより後ろの
  左右）だけで、変わる所のコマを必ず隠す。止まった札を中央のまま残すと、止まる先のノードに
  掛かって隠れ続けた。
- 図全体の `curve` は `_curve_caps` が辺の集まるノードで弱める（辺ごとの 'curve' は弱めない）。
  上限は隣の辺との角の間で決まり、辺の本数ではない（片側へ開く layered の扇は 3 本でも約 0.16 に
  なる。文書に「何本ならそのまま」と書くときは均等に散った radial の場合だと明記する）。
- 札の置き方も curve の弱め方も鍵に入らないので、変えたら `_FLOW_VER` を上げる。

`slots` / `text_transition` の規則:

- slots のあふれの札は `row(overflow_label=)`（既定 'total' = 入った数の合計）。描かなかった数
  だけの「+N」を既定に戻さない（400 を入れて「+190」と出て、数として誤解された）。札の書式は
  あふれる行だけ鍵に入る。
- text_transition の入れ替わる組は `swing`（行の字の高さの倍。既定 1）より遠くへ振らない。
  `_route_moves` の重なりの採点で、縦にだけ動く間に横へ箱を広げないこと（隣の字と接した箱を
  縦にすり抜けるだけで重なりに数え、深く振れる候補ほど得をして、字の 2.5 倍振れていた）。
- 描画の作業領域（`_Renderer`。1080p で約 100MB）は build の draw が最後のコマで手放す
  （Object は p.objects に残り続けるので、持ったままだと図の数だけ積み上がる）。

- globe も最後のコマを描いた後に renderer を手放す。再描画時だけ作り直し、画素・鍵は変えない。
- `globe` の `obj.figure.frame(幅km, aspect=16/9)`（map M2。`fx_globe._Frame`）: 地球の中心（`figure.center`）を
  真ん中にした幅 `figure.radius × 幅km ÷ 6371` px・縦横比 aspect の矩形 (x0, y0, x1, y1)。ortho だけ（plate は
  ValueError）。figure の口なので鍵・画素は変えない。`sc.zoom((地球, 枠))` でこの枠へ寄せた画と
  `geomap(view=(figure.view, 幅km))` の最初のコマが同じ画素に点が来る（geomap の正射が同じ式）。

`annotate`（`fx_annotate.py`。スクリーンショットの引用の演出）の規則:

- **矩形はどれも元の画像の px の `(x0, y0, x1, y1)`**（`(x, y, w, h)` ではない。
  取り違えは右下が左上より左上になるので ValueError で案内する）か、`annotate(rects=)` の名前
  （`Annotate._resolve_rect` が解く。知らない名前は近い名前つきの ValueError。`figure.rect` も名前を
  受け、`figure.rects` が名前 → 矩形）。線の太さ・あき・角は画面の px。
- **dur=0 はカット**（box・underline・focus・zoom・label。`fk.dur(zero=True)`）: `_started` /
  `_progress` が dur=0 だけ「t ≥ at」で分ける（dur > 0 は今までどおり「t > at」と (t − at) / dur）。
  at のコマから終わった状態。focus / zoom の区間の重なり（`_overlaps`）は dur=0 を点として見る
  （同じ秒の点どうし・区間の始まりの点も重なり）。
- zoom の `land` は `validate._require_span(fn, at, land, dur, 1.0)` で始まりへ解く（at と land の両方を
  書いて dur が既定の 1.0 なら dur を書いていない扱い）。鍵には解いた at が入る。
- underline は矩形の並びを1行ずつの印へ展開する（行 i は dur × 幅 i ÷ 幅の合計、前の行の終わりに始まる。
  1行だけの並びは展開しない）。描画は1行の下線のまま。
- **札（label）**: `fk.plate` の Sprite は label() を呼んだときに作り、spec の札に `_sp` で持って
  `fk.build(fonts=)` へ渡す（Sprite.sig と字のフォントが鍵に入る）。鍵の `labels` は札があるときだけ
  入れ、字と書式は入れずに `sig` と置き方（矩形・時刻・side・align・inside・look・gap・size）を入れる
  （札の無い図の鍵は札を入れる前と同じ）。置く側は build の `_place_labels` が `_label_side` で1回だけ
  決め（指定の側 → 同じ側の内外の逆 → 反対の側の外。出ている間のうち、出始めのコマ・寄りの区間の
  コマ・寄り終えた直後のコマで確かめる）、どれも収まらなければ警告してキャンバスの内へ寄せる。
  札どうしの重なりも警告。置き方の計算（`_label_pos` ほか）は標準ライブラリだけで、描画・側の決定・
  part の申告が共用する。切り出しが止まっているコマは整数の位置（`floor(x + 0.5)`）、寄りの間は端数。
  stripe は板の外へ round(0.35×size) px の黄と黒の縞（`fk.rect` の塗り → `fk.hatch`）の上に板を
  置いた絵を描画役が1回作る。札は印の上に描き、署名に位置と不透明度を入れる。
  申告は `fk.text_meta`（札の Sprite）と札ごとの part（`label1`…。at は現れ終わる秒、出ている間に
  切り出しが動かない札だけ rect にキャンバスの px の箱。一度も描かれない札は
  申告しない（出始めが図の尺以降なら警告）。鍵の字は描かれなくても入る）。決め方・描き方を変えたら `_ANNOTATE_VER`。
- **照らし（focus。旧 dim）**: 穴の形は2つの数 ρ（角を楕円の弧で丸める率）・e（左右を見えている範囲の
  外まで延ばす率）で持つ（rect = (0, 0)・ellipse = (1, 0)・band = (0, 1)。`_FOCUS_SHAPES`）。
  `_focus_at` が focus から focus へ矩形・pad・暗さ・ρ・e・feather を補間する。描画（`_focus_layer`）は
  ρ = feather = 0 なら dim の頃と同じ「範囲 − 穴∩範囲」の正確な被覆率（e で延ばした帯もこの経路）、
  それ以外は `_focus_weight`（画素の中心の符号つき距離: 辺は正確・楕円の角は放射方向の近似。
  feather > 0 は smoothstep(d / feather)、0 は clip(d + 0.5)）を、穴を feather（0 なら 1px）+ 1px 広げた箱の中だけ
  計算して範囲の被覆率に掛ける。穴の中の重みは厳密に 0（focus なしと同じ画素）。
  **鍵の中の名前は dim の頃のまま**（`dims`・`amount`。`"t"`）で、`rho`・`e`・`feather` は 0 でない
  ときだけ入れる（矩形・鋭い縁の focus は dim の頃と同じ鍵・同じ画素。版は上げていない）。
  dim の名前は残していない（`a.dim` は AttributeError、`amount=` は TypeError）。
- **focus の blur**（σ px。キャンバスの px）: 暗くする前に `_blur_mix` が、重み w（穴の中 0、外 1。
  範囲の被覆率は掛けない。鋭い縁は 1 − 穴の被覆率、それ以外は `_focus_weight`）でぼかしの段
  （σ × 1/3・2/3・1。`_BLUR_LEVELS`）を混ぜる: w ∈ [(n−1)/3, n/3] は段 n−1 と段 n の線形の補間（段 0 は
  `_base`）。`base + f·(段 − base)` の形で、w = 0 の画素は1ビットも変えない。w = 1 の箱の外はいちばん強い
  段をそのまま写し、補間は穴のまわりの箱の中だけ。段の層（`_blurred`）は `_base` と別の
  `fk.layer_cache` に (切り出し, σ, 段) で持つ: 見えている範囲の画素の外 ceil(3σ) px まで、画像が丸ごと
  掛かる画素だけ（`_full_span`）を `fk.warp_patch` で `_base` と同じ変換で写し、見えている範囲に足りない所は
  写した端の画素を複製して埋める → `fk.blur` → 紙の縁の帯（画像が丸ごと掛からない画素）の α をぼかさない
  画像の α へ戻す（`_edge_alpha`。紙の輪郭はぼかさない） → 見えている範囲の被覆率で切る → 枠を同じ線で
  描く（紙の端が余白へにじまず、縁が画素の途中にあっても範囲の内側の α は blur なしと同じ、枠の芯は
  blur なしと同じ画素）。**縁の半透明の画素を写しに入れて複製しないこと**（紙の縁から内側へ約 3σ の幅で
  α が下がった）。σ は 6 桁に
  丸めた値で描く（順に描いても単独で描いても同じ画素）。暗くする部分は blur なしと同じ式。`_focus_at` は
  blur も補間し（照らしていない所からは σ × 進み具合、focus(None) で減る）、dim=0 で blur > 0 を通す
  （両方 0 は ValueError）。鍵の `blur` は 0 でないときだけ（blur=0 の focus は前と同じ鍵・同じ画素）。
- **hide**（`annotate(hide=)`）: `_Renderer.__init__` が取り込みの最初（縮める前・端を複製して広げる前）に、
  どの矩形も元の画像から作った絵（`_hide_patch`: 矩形の左上の画素から数えた 14px の升目の平均 →
  σ 14/3 の GaussianBlur。範囲の外の画素は混ぜない）を、並べ替えた順に貼る（積む順に依らない）。
  hide の無い図は取り込みの手順も画素も前と同じ。鍵の `hide` はあるときだけ、並べ替えた数値。
- Effect にせず framekit の上のファクトリにした: ffmpeg の drawbox は縁がにじまず角丸も時刻で
  伸びる線も描けず、crop は整数の画素でしか動かない（寄りがふらつく）。印を寄りに追従させるには
  画像の座標で描く必要がある。場面のカメラ（場面の画全体を寄せる。印は持たない）・`spotlight`
  （diagram の SVG の円）・`mask`（アルファの切り抜き）とは受け持ちが重ならない。
- 画像は「切り出しの全部を覆う範囲」だけを取り込み、一番寄った倍率が 1 未満なら **2^-n（≥ その倍率）
  へ面積平均で縮める**（倍率がちょうど 2^-n なので位置がずれない。端は複製して 2^n の倍数へ広げる）。
  描く変換は `fk.blit`（`pivot=(0, 0)`・`clip=` で見えている範囲に切る）。
- 自動の尺（`build()` の duration 省略）は **終わりの秒以降の最初のコマまで**描く
  （`n_frames_for(終わり)` だと最後のコマが i/fps < 終わりの絵になり、`time()` で残る最後のコマが
  引き終わる手前の下線になった）。
- 何も変わらないコマは前のコマ（uint8）をそのまま返す（状態の署名で比べる）。止まっている区間は
  ほぼ 0ms。renderer は最後のコマで手放す。
- 矩形が見えている範囲に掛からない印は描かない（寄った先の外の印が余白に浮かない）。掛かる印は
  見えている範囲を margin だけ広げた所で切る。
- 鍵: 画像の内容指紋（`files=`）・枠・余白・切り出し・frame（描くときだけ太さも）・印（積んだ順）・
  focus と zoom（時刻順に並べ替える。積む順は鍵に入らない）・hide（あるときだけ。並べ替える）・
  札（あるときだけ。積んだ順）。名前は
  解いた数値、land は解いた at、underline の並びは展開した印で入る。描き方を変えたら `_ANNOTATE_VER` を上げる。

`glint`（`fx_glint.py`。企業ロゴなどのライトスイープ）の規則:

- API は小さく保つ: `sweep` / `enter` / `exit` と `build` だけ（annotate と同じ組み立て役の形）。
  何回も光らせるのは sweep を積む。カードの板・影・札は持たない（別の Object を重ねる）。
- Effect にせず framekit の上のファクトリにした: 画素ごとの帯を ffmpeg で描くと geq になり遅い（§4.13）。
  「地の色の画素には当てない」「縁の地の色を抜く」は画像の中身を読んで決める処理でもある。
- **光はスクリーンで掛ける**（事前乗算で `cp + L·光の色·(a − cp)`）。加算にしない: 透明な画素
  （a=0）は透明のまま、白は白のまま、255 を超えない（白の多いロゴでは光がほとんど見えないのは仕様）。
  受け皿 `q = 重み·(a − cp)` は画素の値に線形なので、絵と同じ warp で写してから掛けても縁で
  食い違わない（cv2.resize の INTER_AREA は 4 チャンネルまでなので、絵と q を別々に写す）。
- 地の扱い（`matte`）: 'auto' は透明な画素（α < 128）が 0.5% 以上なら 'alpha'、無ければ 'plate'。
  **不透過の画像の既定を 'plate'（角丸の板）にしたのは、白地の黒い字を暗いカードへ抜くと
  読めなくなるため**（見本で確認）。plate の光の重みは「縁の色の中央値（地の色）からの差」の
  smoothstep。'key' の縁は「地の色といちばん近い内側の色の混ざり」へ射影して抜く（color-to-alpha
  だけだと縁の色が鮮やかすぎ、暗いカードで縁が暗く縁取られた）。鍵には解決した matte を入れる
  （'auto' と同じ値の明示は同じ鍵）。radius は plate のときだけ鍵に入る。
- 帯の道のりは「光を当てる画素の外接矩形」の角の射影（透明な余白を通る時間を作らない）。帯の外は
  0 なので通り始めと通り終わりに光がぱっと出ない。光は帯が触れる列だけ計算する（1080p で約 15ms）。
- 拡大縮小（enter / exit の scale）は `fk.warp_patch`。一番縮めた倍率が 1 未満なら 2^-n へ面積平均で
  先に縮めて持つ。等倍の絵は1回だけ写し、光も出入りも無いコマは前のコマを返す。
- sweep を積む順は鍵に入らない（光どうしもスクリーンで重ねるので順に依らない）。描き方を変えたら
  `_GLINT_VER` を上げて `tests/golden/glint/` を作り直す。

`timeline`（`fx_timeline.py`。年表・時刻の帯・期間の横棒）の規則:

- API は小さく保つ（ユーザーの方針）。要素は `mark` / `span` / `bracket` の3つ（と年の物差しの `cursor`）だけで、数字が回る
  見出しなどは既存の図（`odometer`）を `obj.figure.x` / `axis_y` の位置へ重ねて作る。引数を足す前に
  組み合わせで書けないかを考える。
- 札の置き場所は build のときに全部の要素込みで決める（`_layout` → `_unknot` → `_order` →
  `_place`。後から出る札で前の札が動かない）。配置の結果は鍵に入らないので、置き方を変えたら
  `_TIMELINE_VER` を上げて `tests/golden/timeline/` を作り直す。
- 札の箱が別の札の柱に掛かるなら、その札より軸から遠くに置く（呼んだ順のまま置くと、後から
  呼んだ印の札が先の札の下へ入れず、柱が札を貫いた。時刻の帯の 23:00 の札）。互いの柱に掛かる
  2枚は柱の側へ寄せてほどく。同じ値の札のように避けられないときだけ警告する。
- 目盛りの字を横切る柱は切る（`_stem_pieces`）。動いていないコマは前のコマを返す（`_Renderer.frame`）。
- 年の物差し `cursor`（smallfigs M1。1つの図に1つ）は要素の列に入れない（`_cursor` に持ち、配置の札の段とは
  別。`_resolve` が場面の `"cursor"` に載せ、板の下端を `bot_ext` に足す）。**鍵の `"cursor"` は使ったときだけ**
  （使わない図の鍵・画素は入れる前と同じ。`_TIMELINE_VER` は据え置き）。label は解いた書式で入れる
  （True と同じ書式の明示は同じ鍵）。板の字はコマごとに `fk.plate` で作るので、`fonts=` には `fk.font_ref` を渡す。
- 丸の位置と板の字は `_cursor_at` の1か所で決める（描画・`figure.cursor(t)`・`figure.cursor_value(t)` が共用）。
  動く間の値は `_Axis.value_at(x, 向き)`（`x()` の逆。省いた区間の隙間では入った側の端）。署名は
  （丸の x を `_CURSOR_X_DIGITS` 桁へ丸めた値・不透明度・板の字）で、描くのもその丸めた x（順に描いたコマと
  単独のコマが画素まで同じ）。板の左端は整数の画素。
- 板の幅は「出る字の数字を 8 に置き換えた板」と「出る字そのものの板」の最大で固定する。出る字は止まる値の字と、
  動きごとに build が描くコマ（i / fps 秒。`renderer_draw` と同じ秒）の字（`_cursor_scene`。手間はコマの数に
  比例し px に依らない。描く字を全部測るので、月の名前のように止まる値より桁の多い字が途中に出る書式・
  8 より広い数字のフォント・`'{v}'` のように桁の定まらない書式でも描く途中で板に収まらないことは無い。
  幅は fps で変わりうる（fps は frames の鍵に入る））。幅・縦の位置の決め方を変えたら `_TIMELINE_VER` を上げる。

`chart`（`fx_chart.py`。データのグラフ: 線・階段・面・ローソク足・棒）の規則:

- API は小さく保つ: 要素は `series` / `rule` / `mark` / `span` / `zoom` の5つ（mark / span は timeline と
  同じ考え方。数字が回る見出しなどは odometer を `obj.figure.x` / `y` / `head(t)` の位置へ重ねる）。
- 線の先は x に比例して進む（`t_at(x)`）。mark / span の `at=None` は「最初の系列の線の先が着く秒」で、
  build のときに決める（鍵には None のまま入る。系列の値と at・dur が鍵にあるので同一出力なら同一鍵）。
- **線は塊（16 点）ごとの被覆率の層を最大値で足す**（`_line_draw` / `_poly_cov`）。描き終えた塊は層に
  残し、毎コマは伸びている塊だけを描き足す。塊の切り方は描いた履歴に依らないので、順に描いたコマと
  そのコマだけを描いたコマが画素まで同じ（`test_sequential_and_fresh_frames_match…` が見張る）。
  面の塗りは列ごとの縦の被覆率（polygon は頂点が多いと遅い）。
- uint8 への変換は「格子・軸・目盛りと出終わった帯・基準線の層」の変換を使い回し、上に描いた範囲
  （細い線は触れた画素だけ）を変換して上書きする（`_to_u8`。to_rgba8 は画素ごとの変換なので
  全体を変換したのと同じ画素）。上に描くものを足すときは `_d`（範囲を控える）を忘れないこと。
  控え忘れた所は前の層の画素のまま残る。
- 今の値の札（`series(readout=)`。鍵の中のキーは `tag`）の上下のずらしは、全コマぶんを先に決めて
  前後 0.2 秒でならす（`_tag_track`。
  コマごとに選び直すとぱたぱた入れ替わる）。ならす値に枠への切り詰めを入れない（寄りで線の先が枠の
  外へ出たとき、前のコマの札まで引きずられた）。
- 背景の型（mode='background'）は字を出さず、半分の解像度で描いてぼかし、横に長いキャンバスを
  毎秒 drift px で整数の画素ずつずらして切り出す。流れる間は毎コマ絵が変わるので生成物は大きい。
- 配置の手順（目盛りの間引き・札の段・札のずらし）も鍵に入らないので、変えたら `_CHART_VER` を上げて
  `tests/golden/chart/` を作り直す。
- **対数の軸（`y_scale="log"`。smallfigs M3）は値を桁の空間へ写すのを `_Renderer.py` の1か所でする**
  （場面の値・範囲は元の値のまま持つ）。桁の空間で補間するのは `view`（寄りの途中の範囲）と `head`（線の先の
  点の間）で、どちらも `_log_lerp`。点と点の間の線は写した点を結ぶ直線なので、線の先は描いた線の上に乗る。
  **線形の軸の式は1文字も変えない**（`self.log` の分岐の外は前と同じ浮動小数の計算。既存の図の画素・鍵は
  同じ）。鍵の `"y_scale"` は log のときだけ（`_CHART_VER` は据え置き）。目盛りは `_log_ticks`（10 の累乗を
  s 桁おき・1-2-5・線形の順。2〜9 倍の細い線は場面の `yminor` を `_minor_lines` が描く）。系列の種類と
  値の正は構築時に止める（`series`・`rule`・`zoom`・`y`・`y_ticks`。1e-300〜1e300 の外も。10 の累乗へ広げた
  範囲が float を溢れないように）。**字のけたは log のときだけ別の関数**（`_log_tick_text`・`_log_value_text`・
  `_fmt_fields(v, log=True)` の `_clean_log`）。0.001 未満（`_LOG_EXP_BELOW`）と 1e15 以上（`_LOG_EXP_ABOVE`。
  float の整数は 2^53 を超えると正確でない）は `_exp_text` の指数の表記。`{ja}`・`{short}` も仮数が 1e15 以上なら
  値ごと指数の表記（`_UNIT_EXP_ABOVE`）: 線形の `_decimals` の 6 けた・札の 3 けた・`round(v, 9)` を
  log に通すと 1e-7 の字が 0 になる。0.001 未満は指数の表記（`_exp_text`）。線形の軸の字は前のまま。
- 書式の `{ja}`・`{short}` は `_fmt_fields` が `{v}` と一緒に当てる（`_y_text`・`_value_text`・
  `_check_format` の見本）。使わない書式の字は前と同じ。今の値の札の幅（`_tag_box`）は、書式が `{ja}`・
  `{short}` を使うときだけ `_unit_samples`（範囲に入る各単位の「8,888＋単位」）も測る。
- `figure.head(t)`（T29。カメラの追従の口）は build の場面から作った `_Renderer` の `head_xy` を呼ぶ
  （位置を求めるだけで層は作らない。描画と同じ `view`・`head`・`py` を通るので、配置を再実装しない）。

`framed_text`（`fx_framedtext.py`。枠つきの字: 決め言葉の囲み・西暦の札・判）の規則:

- API は小さく保つ（関数1つ。組み立て役は持たない）。出口の動き・角丸・角度は持たない（消すのは Object への
  `fade()`、傾けるのは `rotate`）。年号札・判に専用の図は作らない（`lines="b"`・`draw=0, fade=0`）。
- キャンバス = 字の Sprite（`fk.label`）+ 2×gap + 2×line_width（lines に依らない）。線の帯は外周の内側
  line_width（整数の画素）、字の箱は帯の内側で帯と重ならない。
- 線は「線の中心の道筋」（`_paths`。'box' は左上と右下から周を半分ずつ、'tb'・'b' はキャンバスの左右の端から端）を
  `fk.cut_path` で切り、線分ごとに幅 line_width の塗りの矩形（`fk.rect`。角の側の端は line_width/2 延ばし、
  伸びる先は延ばさない。長さ 0 は描かない）を不透明の色で1枚の層に描き、層を線の色の α で重ねる
  （半透明の色でも角が二重に濃くならない）。引き終えた枠は `fk.rect(width=)` の枠と同じ画素。
- 字は uint8 のまま字の箱へ写す（不透明度 1 は Sprite の画素そのもの。途中は α だけを四捨五入で掛け、
  α が 0 になる画素は色も 0）。最後のコマの字は text_image と同じ画素。
- コマ数は「draw + fade 以降の最初のコマ」まで（annotate.build と同じ式。`n_frames_for` だと最後のコマが
  未完成）。draw=0, fade=0 は1コマ。動かないコマは前のコマを返す（署名は線の進み具合と字の不透明度）。
- コマの秒は i / fps の float なので、draw + fade（線は draw）に 1e-9 秒の内で届いたコマは完成形にそろえる
  （`_progress`。そろえないと 24fps・draw=0.08・fade=0.17 などで最後のコマの不透明度が 1 に届かない）。
  line_color=None の色は `Sprite.meta["color"]`（label が解いた基本書式の色）から取り、字の色の既定を二重に持たない。
- 鍵: Sprite（字の絵の署名・フォント）・lines・line_width・解いた線の色（None と字と同じ色の明示は同じ鍵）・
  gap・draw・fade・寸法。part 'text'（rect = 字の箱、at = draw + fade）と text_meta は鍵に入らない。
  描き方を変えたら `_FRAMED_TEXT_VER` を上げて `tests/golden/framedtext/` を作り直す。

`geomap`（`fx_geomap.py`。地図: 範囲を切った地域の塗り・経路・札・凡例・zoom。map M1・M2）の規則:

- API は計画の形のまま（docs/plan/area_map.md §3）: `geomap(view, *, size, basemap, colors, font, weight,
  label_size)`・`shapes(path, *, key, borders)`・`region(name, at, *, color, dur, legend)`・
  `route(pts, at, *, dur, draw, head, legend, color, width)`・`label(coord, text, at, *, until)`・
  `legend(corner, at)`・`zoom(view, at=None, *, land, dur, easing)`。`route` の `color`・`width` は計画に無かったが、
  凡例で経路を見分けるのに要るので足した。図の中の秒は float だけ（T2）。zoom の at・land・dur は
  `validate._require_span`（annotate.zoom と同じ書き方。両方を書いたときは既定の dur=1.0 を書いていない扱い）。
- 投影は `_Proj` の1か所: 中心で縮尺を合わせた Web メルカトル（緯度 ±85° で切る）と中心の正射を
  `w = smoothstep(ln(幅/1500) / ln(4000/1500))`（`_blend_w`）で混ぜる。正射は globe の ortho と同じ式なので、
  `globe.figure.frame(幅km)` の枠へカメラで寄せた画と `geomap(view=(中心, 幅km))` の最初のコマが同じ画素に点が
  来る（`tests/test_fx_geomap.py` が見張る）。`figure.xy`・札の置き場所・描画が同じ `_Proj` を通る。
  w > 0 では裏側（中心から 90° より遠い）の点を地平線の上の同じ方位の点へ寄せてから写す（`_Proj._retract`。
  多角形は地平線で切った形になり、`figure.xy`・`xy_vis` は None）。環・線は最初の点だけ中心から ±180° に
  折り返して後は前の点から続け（`_Proj.arr`。starts を渡すと折れ線の並びごと）、w = 0 のときだけ経度 360°
  ずらした写しも描く（`_hits` の period。w > 0 は写しを作らない）。経度・緯度で 1° より長い辺は読み込みのときに
  一次補間で切っておく（`_densify`。混ぜた投影で長い辺が曲がる）。
- `(南, 西, 北, 東)` の縮尺は、w = 0 ならメルカトルで4隅がちょうど収まる値、w > 0 なら縁の 32 等分の点が
  収まる最大の R を二分法で（`_fit_R`）。中心は M1 と同じ（経度の真ん中・M の真ん中）。
- 視点ごとの形（`_Renderer._geom`。全部の環を starts / lens で1本の配列に並べて numpy で）: 球の帽子で遠い環を
  除く（`_near_caps`。控えめ）→ 投影 → 画面に掛からない環を除く（`_hits`）→ 多角形は画面の外 16px の箱へ寄せる
  （`_clamp_rings`。辺を箱の4本の線で切ってから寄せるので、箱の中の巻き数＝被覆率は変わらない）・線は画面
  （＋8px）に掛かるひと続きに切る（`_runs_many`）→ Douglas–Peucker（`_simplify_many`。全部の区間を1段ずつ
  まとめて分ける。結果は再帰と同じ）。許容は「R を √2 の累乗へ切り上げた段で 0.5px」（`_tol`）。
  読み込みと連結は `fk.memo`（内容の SHA-256）。dry_run では走らない。
- 塗り（陸・地域）は `_fill_cov`（`_fill_cov_flat`）: 辺を画素の格子で切った小片の符号つき面積を累積する正確な
  被覆率（`fk.polygon` は頂点の多い形で重い。cv2 の fillPoly は使わない）。環の向きは外側を反時計回り・穴を
  時計回り（経度・緯度で）にそろえ、巻き数の和の絶対値を 1 で切る。窓の左の外は縁へ寄せて数える。
- 線（海岸線・国境・shapes の境界・経路の軸）は `_stroke_into`: 全部の線分を 4px 以下の小片に切り、小片の近くの
  画素の帯の両縁の面積（framekit の線と同じ箱フィルタの台形。`_edge_cov`）を全面の通し番号の層へ最大で集め
  （`np.maximum.at`）、`_take` で (通し番号, 被覆率) にして色の α を1回だけ掛けて重ねる（重なった線が二重に
  濃くならない。fk.polyline は線分ごとの Python の処理で、県境つきの zoom の毎コマには重い）。国境の種類が
  International 以外は破線（折れ線ごとの弧長。端は平ら）。経路の矢じりは fk.polygon の α を同じ層へ最大で足す。
- 地図の層は平面の並び (4, H, W)（チャンネルごとの numpy の2次元の演算は窓の大きさに依らず画素ごとに同じ値。
  cv2.transform・blendLinear のような積和は SIMD の端の扱いで窓によって最後のけたが変わりうるので使わない）:
  下地（海・陸・海岸線・国境）は視点ごとに1回。地域の塗りは「同じ塗り（小数 6 けたの事前乗算の色）の地域の組」
  ごとの合併の被覆率 c（`_group_cov`。組のメンバーで鍵、視点ごとに1回）の和 Σ c·P を下地へ over で重ねる
  （被覆率の和が 1 を超える画素は割ってそろえる。隣り合う地域の境目に下地がにじまない）→ shapes の境界の線。
  同じ視点で塗りだけが変わったときは、出入りした組の箱だけを下地から重ね直す（`_map_layer` → `_compose`）。
  広い窓は行の帯に分けて thread で並べる（`_pool`・`_bands`。numpy の演算は GIL を手放す）。陸・国境・shapes の
  形と線も別々の層に集めて並べて求め、順に重ねる（結果は並べ方に依らない）。海が不透明（panel の α = 255）の
  地図は α の平面を 1 のまま触らず、8bit へは `cv2.convertScaleAbs` で変える（α は 255）。透明な海は fk.to_rgba8。
- コマの署名（視点・塗り・経路の進み・札の不透明度とずれ・凡例の行の現れ方）が前と同じなら前のコマを返す。
  層は状態だけで決まるので、順に描いたコマと単独で描いたコマは画素まで同じ（zoom 中も。テストが見張る）。
- zoom: 視点は `_view_at`（時刻の順に重ならない動き。dur > 0 は at < t < at+dur の間を補間し、land のコマ以降は
  寄った先の (中心, R) そのもの。dur=0 は t ≥ at で切り替え）。補間（`_interp_view`）は R が等比、中心は 1/R の
  変化に比例してメルカトルの (M(φ), λ) で動く（縮尺だけの寄りは中心が動かない）。鍵の `"zooms"` は zoom が
  あるときだけ（時刻の順。中心・R・at・dur・イージングの式）。zoom の無い地図の鍵は M1 と同じ形。
- trace の先端は大円の上で道のり（ラジアン）の割合 e の点（`_route_point`）。折れ線は画面で約 4px ごとに
  切った大円（`_route_geom`。視点ごとに求め直す）で、先端だけ正確な点を足す（±0.5px を
  `tests/test_fx_geomap.py` が見張る）。矢じりは先端から head 戻った点への向き。描いた長さが head より短い間は
  矢じりを縮める。軸と矢じりの被覆率は最大で1枚にまとめてから α（色の α と fade の進み具合）を掛けて重ねる
  （`_route_layer`）。
- 札は build のときに、止まっている視点（最初の視点と各 zoom の着いた先）ごとに `fk.place_callouts`（その視点の
  経路の折れ線と凡例の板を避ける。bounds はキャンバスの内側 8px）で決め（`GeoMap._place_labels`）、板の左上を
  整数の画素へ丸める（引き出し線は丸めた板の最も近い辺の中点へ）。点がキャンバスの外・裏側の視点では出さない。
  動く間は動き出す前の置き場所のまま点についてずれ（端数の位置）、min(0.25, dur) 秒で消え、着いてから 0.25 秒で
  現れる（`_zoom_label_alpha`）。配置の結果は鍵に入らないので、置き方を変えたら `_GEOMAP_VER` を上げる。
  札は part `label1`…（rect は板の箱で zoom の無い地図だけ（T4）、at は現れ終わる秒）、凡例は part `legend`。
  図の尺の中で一度も描かれない札・凡例と、どの視点でもキャンバスの外の札は申告せず警告する（annotate と同じ）。
- 凡例の行は現れる秒の順（同じ秒は呼んだ順。`GeoMap._legend_rows`）。板の高さは出ている行（現れ方 a）に合わせ、
  下の縁 = 一番下の出ている行の上端 + 行の高さ × a + 余白。上の隅は上の縁が動かず、下の隅は下の縁を隅に付けた
  まま上へ伸ばす（出ている行が上へずれる）。凡例の箱（`figure.legend_box`・part の rect・札が避ける箱）は全部の
  行が出たときの大きさ。
- 鍵: 寸法・中心と R・下地（'bundled' / GeoJSON の内容の SHA-256 の先頭 16 桁。中身は files= の内容指紋）・
  shapes（SHA-256 の先頭 16 桁・key・borders）・要素（呼んだ順。色は解いた RGBA。None の引数は入れない）・
  zoom（あるときだけ）・使う図の色・札の大きさ（札か凡例があるときだけ）・legend・字の絵の署名。パスは入らない。
  `legend()` の無い地図は要素の `legend=` の字を入れず、`borders=False` でどの region からも引かない shapes は
  params・files・描画役のどれにも渡さない（`GeoMap._used`。同一出力なら同一鍵）。
  描き方を変えたら `_GEOMAP_VER` を上げて `tests/golden/geomap/` を作り直す。
- 同梱の下地 `data/ne_50m_land_borders.svgeo` は自前の形式（`scripts/make_geo_data.py` の docstring。座標は
  1e-4 度の差分の整数を zlib）。読むのは `_read_svgeo`。作り直したら `NOTICE.md` の SHA-256 も直す
  （`tests/test_fx_geomap.py` が突き合わせる）。`.gitattributes` で `*.svgeo` は binary。
- `fetch naturalearth`（`geofetch.py`。scriptvedit 内 import ゼロ・標準ライブラリだけ）: 公式の配布元
  （naciscdn.org）から zip を1回取り、.shp / .dbf を読んで範囲（--bbox。西 > 東 は日付変更線をまたぐ）に箱が
  掛かる地物を GeoJSON に書く（形は切らない。座標は小数 6 桁。LF・原子的）。横に `<名前>.source.json`
  （URL・zip の SHA-256・利用条件・出典・範囲）。テストはネットに出ない（手で作った .shp / .dbf を --src で渡す。
  `tests/test_geofetch.py`）。

### Blender のシーン（`blender()`。`blender.py`・`templates/blender/`。map M4）

- **口**: `blender(script, *, duration, args=None, data=(), samples=64, seed=0, alpha=False)`。寸法・fps は Project。
  script は `build(scene, args, data)` を持つ .py（任意コード）、args は JSON の dict（tuple は list になる）、data は
  ファイル・フォルダ・op の無い画像か絵の列の生成物の Object（最後のコマを生成時に PNG にして渡す。**data の Object は
  消費してタイムラインから外す**。video_sequence と同じ）。ドライバへは絶対パスで渡す。formula() の Object は PNG が
  本レンダの直前に作られ、消費すると `_ensure_formula_objects` が辿らないので、`_generate_blender` が作る。ドライバは
  **script のフォルダを sys.path に足さない**（隣のモジュールは鍵にもレイヤーの依存にも入らない。使うファイルは data で渡す）。
- **鍵**: `_sig_key(["blender", _BLENDER_VER, script の内容指紋, data の署名（フォルダは「相対名:内容指紋」の並び、
  絵の列の生成物の Object は `last:` + `_src_signature`、画像の Object はファイルと同じ `_src_signature`）,
  args（ドライバへ渡す JSON の値を sort_keys の正規の JSON にした文字列。norm の丸めは使わない）, コマ数, fps, 寸法, samples, seed, alpha, 版 X.Y])`。生のパス・
  GPU / CPU は入れない。**ドライバ・svb・svb_geo を変えたら `_BLENDER_VER` を上げる**（内容指紋は鍵に入らない）。
  版は X.Y で止める（§5「キャッシュ鍵」の例外）。
- **生成物と命中**: `__cache__/artifacts/blender/<鍵>.mp4`（h264 yuv444p crf 10。alpha は VP9 lossless の .webm）と
  `<鍵>.track.json`（`{"version", "size", "fps", "frames", "points": {名前: {"x", "y", "vis"}}}`。x・y は出力 px の連続座標）。
  命中は `_finalize_hold_object(hit=)` で「動画が 0 バイトでない ∧ `_read_track` が形・版・寸法・fps・コマ数まで合う」、
  命中したら両方を `cache._touch_hit`。書く順は track（`_atomic_write_text`）→ 動画（一時パス → `_commit_verified`）。
- **作業フォルダ** `__cache__/work/blender_<鍵>/`（frames/・track/・data/・tmp/・job.json・blender.log・lock）。lock は OS の
  ロック（Windows は `msvcrt.locking`、POSIX は `fcntl.flock`。取れなければ RuntimeError。**Windows で `os.kill(pid, 0)` は
  プロセスを終了させるので使わない**）。成功したときだけ消し、失敗・中断では残して、次回は描き終えたコマ（PNG の署名と
  IEND）を飛ばして再開する。Blender は1回の起動で全コマを描き（timeout なし）、子の TEMP・TMP・TMPDIR は tmp/ へ向ける
  （`_run_blender`。puppet_clip と共有）。
- **track の中身はレイヤーの実行中に読ませない**（Plan pass では未生成。読むのは生成の後の図・点検）。
- **ドライバ**（`templates/blender/driver.py`）は工場出荷の物を消して build を呼び、build の後で Cycles の CPU・samples・
  seed・解像度・fps（分子が 32767 を超えれば割る）・コマ範囲・透過・PNG 8bit・Standard の色を上書きする。1コマずつ一時名へ
  描いて `os.replace`、track の行 `track/<f>.json` を書き、`svb: frame f/N rendered|skipped` を出す。`svb.py`（地形・真上の
  カメラ・太陽・追従の点）と driver.py は bpy を使うので **GPL-3.0-or-later**（`blender_runtime.py` と同じ扱い）、
  bpy を使わない `svb_geo.py`（視点・メルカトルの km 座標・GSI の DEM の復号）は MIT。ドライバは 5.3 と Ubuntu の apt の版の
  両方にある API だけを使う。座標は fx_geomap と同じ式で、`camera_top(view)` の z = 0 の点は geomap(view) の figure.xy と
  同じ画素に来る（`tests/test_svb_geo.py` が Blender なしで、`tests/test_blender_scene.py` の実レンダが本物で見張る）。
- 発光の材質（emission_sampling が AUTO）はプロセスごとに画素が最大で百階調を超えて揺れる（5.3.1 の実測 18〜136。
  再開したコマが通しと揃わない）。揃えるなら
  `emission_sampling = "NONE"`（svb・blender() の docstring）。
- 回帰は `tests/test_blender_scene.py`（代役の Blender `tests/fake_blender/` で dry_run の形・cold / warm・鍵・命中・再開・
  残骸・ロック・data。`--realrender-all` で本物の Blender の動画と track・geomap との 2px・再開の画素）と
  `tests/test_svb_geo.py`、雛形は `python -m scriptvedit new <path> --template region3d`（自作の起伏。`tests/test_new_project.py`）。

### 区間結合（`render(video_segments=)`）とレンダの内容鍵（`render_key()`）

長い動画を「映像は区間ごとに別の Project で書き出し、音声は1本の Project でまとめる」ときの
最終段が `segments.py`（`project` を第1引数に取る自由関数。parallel.py の
`_build_audio_leg_cmd` / `_build_concat_mux_cmd` をそのまま使う。import は
segments → parallel の一方向で、逆向きにしない）。

- **映像 Object があれば ValueError**。映像は区間の mp4 がすべてで、Project には音声 Object と
  marker だけを置く。出力は h264 の `.mp4` だけ、start / end・draft・alpha・parallel とは併用不可。
  区間は実在する素材扱い（dry_run でも無ければ FileNotFoundError）。
- **実レンダで区間を probe し、寸法・pix_fmt・codec が区間どうしで一致、fps が Project と一致、
  コマ数の合計が1本レンダの出力と同じ枚数**（`filters/video.py` の `_output_frame_count`:
  µs に切り捨てた総尺 × fps の四捨五入。`parallel._parallel_chunk_bounds` と同じ数え方。
  総尺は音声側の尺）でなければ ValueError。`-c copy` で結合するので再エンコードせず、
  区間は同じ設定で書き出されている必要がある（SPS が違うと mp4 の avcC が先頭のものになる）。
  dry_run は probe しない。
- 音声は並列レンダと同じ音声レグ（`_build_ffmpeg_cmd` の音声専用経路。音声グラフは `audiograph.py`）で、
  `normalize_audio()` の増幅も `_ensure_linear_gain` 経由の同じ値。測定パスは
  cache 側に載る。チャプターは mux 時に付与。出力は `_unique_tmp_path` → `os.replace`。
- **区間・チャンクの取り込みの3つの手当て**（`parallel.py` の `_write_concat_list` /
  `_build_concat_mux_cmd`。並列レンダのチャンクの結合と共通。外さないこと）:
  - **concat リストの各ファイルに `duration`（コマ数 / fps）を書く**。書かないと concat demuxer は
    各 mp4 の編集リストの尺で次のファイルの開始を決める。ffmpeg の mp4 は movie timescale が
    既定 1000 で、編集リストの尺がミリ秒へ切り捨てられることがある（FFmpeg 8.0 実測: 37 コマ・
    30fps = 1.233333 秒 → 1.233008 秒。切り捨てるかは x264 の判断で絵に依る）ので、後ろの
    ファイルが 0.3ms ずつ前へずれた（区間結合でも、並列レンダのチャンクでも実際に起きていた）。
    duration は µs へ丸めた累積の開始時刻の差で書く（誤差が積もらない）。区間結合はコマ数を
    probe した値、並列レンダは境界から取る。
  - **mux は `-copyts` と `-avoid_negative_ts disabled`**。ffmpeg は入力ごとに「入力の開始時刻」
    （全ストリームの最小）を引くので、音声つきの区間を concat すると AAC の priming（-0.021333 秒）に
    引きずられて映像が +0.021 秒遅れた（-map しない音声でも効く）。-copyts だけだと Matroska の既定が
    全体を +0.021 秒ずらすので disabled も付ける。並列の .mkv 出力は音声レグを .mka にして、
    AAC の初期遅延を CodecDelay として保持する（FFmpeg 8.1 は AAC にも保存する。
    .m4a 経由の stream copy では initial_padding が失われ、頭に 1024 サンプル余分に残った）。
    mp4 / mov と区間結合の音声レグは従来どおり .m4a。
  - **mp4 / mov の出力は `-movie_timescale`**（`_mux_movie_timescale`: fps の分子を 10000 以上まで
    倍にした値＝ffmpeg が 1/fps の映像トラックに選ぶ時間単位）。既定 1000 だと結合した mp4 の
    映像の尺がミリ秒へ切り捨てられる。fps だけで決まる（dry_run と実レンダで同じ）。
    1本レンダ（`_encode_args`）には付けていない（スナップショットが全部変わるため）。
- **音声レグは `__cache__/artifacts/audio_leg/<鍵>.m4a` にキャッシュする**（`_ensure_audio_leg`。
  `_run_ffmpeg_to_cache` で原子的に書き、`_audio_leg_ok` が 0 バイト・音声ストリームの無い残骸を
  命中扱いにしない。再生成に全編の音声レンダが要るので命中ガードを置いてよい側。§5
  「キャッシュ書き込みは原子的に」）。鍵（`_audio_leg_key`）は音声レグのコマンドの `-i` の直後を
  `_src_signature` にし、出力を除いたもの（render_key と同じ作法）。増幅量は dry_run と同じ表記
  `<MEASURED_GAIN>dB` のまま入れ、正規化の `target` / `true_peak` / `limiter` を足す（増幅量は
  これらと測定値で決まり、測定値は音声グラフと素材で決まる。limiter=False の true_peak は増幅の
  上限にだけ効き、コマンドには現れない）。表記のまま組むために、実レンダでも `Project._gain_placeholder_render`
  を立てた間だけ `audiograph._normalize_tail` が表記を許す（組んだコマンドは実行しない）。
  **命中したら測定パスも走らせない**（増幅量が要らない）。外れたときだけ `_ensure_linear_gain` →
  実際の増幅量でコマンドを組んで書く。並列レンダの音声レグはキャッシュしない（チャンクと
  同時に走るので待ち時間にならない）。
- dry_run は `{"main": mux, "cache": {音声レグ: コマンド, 測定 JSON: 測定コマンド}}`
  （音声レグ・測定 JSON の有無は見ない）。concat リストは `__cache__/work/segments_<鍵>/`
  （鍵は区間の `_src_signature` と音声レグの鍵から。**出力パスに依らない**ので render_key も
  出力パスで変わらない）。作業ディレクトリは mux の後に消す（音声レグは残す）。
- 回帰は `tests/test_segments.py`（一体レンダの出力を3本に切って結合し、画素・コマ数・
  音声の PCM・チャプターの一致。音声つきの区間で映像が遅れない・格子に乗らない尺の4区間で
  各コマの pts と尺が一致・音声レグのキャッシュの命中 / 残骸 / 鍵・dry_run の形と cold / warm）と
  `tests/test_parallel_render.py`（格子に乗らない尺のチャンクの pts と尺・mp4 / mkv の音声の開始
  時刻・concat リストの duration）、エラーは `tests/test_errors.py` の `check_segments_*`。

`p.render_key(output_path)` は `render(dry_run=True)` の main と cache の全コマンドを、`-i` の
直後の入力は `_src_signature`（lavfi は除く）、出力パス（main の最後の引数と cache 側のキー）は
除外して文字列のまま並べ、`_sig_key` で 16 桁にしたもの（`cache.py` の `_render_cmds_signature`。
純関数）。cold / warm で同じ、同一出力なら同一鍵、出力パスでは変わらない。
**フィルタ文字列に埋まったパス（drawtext の fontfile・textfile、mask の movie= など）は
書き換えない**（エスケープ規則がフィルタごとに違い安全に取り出せない）ので、フォントや
リポジトリの置き場所が違う別マシンでは同じ Project でも鍵が変わる（docstring に明記）。

### 段階的な書き出し（`render(incremental=True)`。`increment.py`）

場面の頭で全編を区間に切り、区間ごとの内容鍵が同じなら書き出し直さない（base M4。既定ではない）。
`increment.py` は parallel.py・segments.py と同じ「project を第1引数に取る自由関数」で、import は
increment → segments・parallel の一方向（逆向きにしない。wheremap・audit・project が increment を読む）。

- **区切り（`_layout`）**: 全レイヤーの場面の頭を `_tpad_first_frame` で最も近いコマへ（キャッシュ再生した
  レイヤーはメタの場面の f0）。30 コマ（`_SEGMENT_MIN_FRAMES`）未満の区間は前へ足す（最初なら次へ。`_merge_short`）。
  progress_bar・`time()` の無い映像（尺の未確定）があれば全体を1区間（`_whole_reason`。
  Object はそのまま使い、開始も丸めない）。カメラつきの場面も場面の頭で切る（scene M4。下の「カメラの区間」）。
- **映る Object**: enable の閉区間と同じ丸め（`_tpad_first_frame` と `filters/video._enable_last_frame`。時刻表の
  `_last_frame` と共用）で区間のコマに掛かる物を全部（境目の1枚も）。動画の EOF が enable より先でも入れる（害は無い）。
  **場面の終わりまで出る物は境目の1枚で次の区間にも入る**: 中身を直すと次の区間の鍵も変わり、時間に依る物なら
  次の区間の原点を自分の開始まで引き戻す（前の場面の尺でも次の区間が変わる。info `segment-straddler`）。
  境目の1枚だけを静止画に焼いても、その生成物の鍵（パス署名）が元の Object の指定で変わるので直らない。
  覆われているかは見ない。README・describe に書いてある（場面の物を1コマ短くすれば避けられる）。
- **原点 ko**: 区間の頭と、時間に依る Object（"shift"）の開始の早い方をコマへ切り下げた所（`_origin_frame`。
  格子から 1µs 以内はそのコマ。`time()` の足し算の端数 2.0333333333333 を 60 コマへ切り下げない）。
  subtitles / karaoke は字幕ファイルの時刻を入力の pts と比べるので開始を 0 とみなす（原点 0）。
  "shift" の開始は呼ぶ間だけ `round(開始 − ko/fps, 7)`（0.1µs）にし、finally で戻す。
- **切り詰め（原点を引き戻さない）**: `_static_ops`（Transform の値が定数、Effect は `move`・`blend_mode` の定数
  だけ。焼ける Effect はチェックポイントで動画になるので、焼く前の点検と焼いた後の書き出しで結論が変わらない）の
  ① 静止画（"still"）、② `stills()` の列（"stills"。`Object._hold_seq` の paths・starts から区間のコマの項目を
  切り出し、`stillseq._stills_artifact` で作り直す。保持中のコマは最後の項目）、③ 最後のコマを保持中の
  frames・図・puppet_clip（"hold"。`_last_frame_artifact` が最後のコマだけの .mov を `frames/` に作る）。
  写しは `copy.copy`（元の Object は変えない）で、開始は区間に映る最初のコマちょうど、尺は最後のコマの
  半コマ先まで（閉区間の enable が最後のコマを必ず含み次を含まない。保持の tpad も足りる）。②③は
  生成物の fps が Project の fps と同じときだけ（`_hold_seq["fps"]`）。コマの対応は「映る最初のコマ f0 + j」
  （tpad が f0 枚を複製するので、開始が格子から外れていても同じ）。
- **コマンド（`_segment_cmd`）**: 並列チャンクと同じ形（背景 `d=コマ数/fps` を setpts で区間の頭へ送り、
  `_build_overlay_chain` を clip・k0 つきで呼び、戻す）。T8 の合成のループの4つ目の経路。符号化は
  `project._encode_args` の h264（`lossless=True` はテスト用の `-qp 0`）。
- **鍵（`_segment_key`）**: コマンドの `-i` の直後を `_src_signature`、出力パスと `-threads` を除き、コマ数・
  `_SEGMENT_VER` を足す。**区切り・原点・切り詰めの決まりを変えたら `_SEGMENT_VER` を上げる。**
  切り出した列は stills と同じ鍵（項目の内容指紋とコマ数）なので、直した項目の区間だけ鍵が変わる。
- **blend_mode の透明キャンバスの尺は窓の終わり**（`_build_blend_mode_overlay`。表示の終わり＋2コマ。尺の未確定は
  総尺のまま）。総尺を入れていた頃は、上流の尺で blend を含む区間の鍵が変わった（test78 のスナップショットだけが変わった）。
- **実レンダ（`_render_incremental`）**: 数式・web は全部、チェックポイントは `_plan_checkpoints`（計画して最終状態
  だけ当てる）→ 鍵 → 欠けた区間に映る Object の分だけ `_ensure_checkpoints(only=[(Object, 計画)])` で実行
  （`checkpoint._run_checkpoint_plan`。ステップはクロージャに値を固定しているので最終状態の後でも組める）。
  区間は一時パス → `stillseq._commit_verified`（コマ数を確かめて os.replace）。命中は `_segment_ok`（0 バイトでなく
  コマ数が合う）で、切り出した列・最後のコマの .mov も同じ判定（`arts` の値 (コマンド, 生成する関数, コマ数)）。
  命中した区間・書き出した区間が使う切り出した生成物は `cache._touch_hit`（mtime を今に。`cache --gc` 対策）。
  命中した区間に映る Object のチェックポイントは実行も touch もしない（区間に焼き込まれている。gc で消えたら
  書き出し直すときに作る）。例外は2つ: `cache='make'` のレイヤーの Object（レイヤーの webm を最後に焼くので
  区間の命中に依らず実行する）と、音声レグが外れたときの音声つきの Object（音声レグと正規化の測定パスは
  映像入力の添字を保つためにチェックポイントを `-i` に入れるので、gc で消えたまま組むと入力を開けずに落ちた）。
  **鍵は実レンダでも dry_run の規則で取る**（`_plan` が `project._dry_run` を立てた間に `_segment_cmd` を組む）。
  `__cache__` の生成物の寸法は dry_run では不明扱い・実レンダでは在れば probe されるので、立てないと live の
  scale の pad（§4.1）・rotate の expand などで cold / warm の鍵が食い違った。書き出すコマンドは `_render_segment` が
  生成物を作った後に実レンダの規則で組み直す（寸法は入力で決まるので、鍵が同じなら中身も同じ）。
  通常のレンダと同じく最後に audit の1行要約とキャッシュの統計を出す（`Project._print_audit_summary`）。
  音声は `segments._ensure_audio_leg`、結合は `parallel._write_concat_list`・`_build_concat_mux_cmd`（区間結合と同じ）。
  通しの `stills()` の列そのもの（.mov）はレイヤーの実行で作られるので、項目を直すとその1本も作り直す
  （区間で書き出すのは直した区間だけ）。区間の同時書き出しは後回し（`configure(parallel=)` は鍵に効かない）。
- **カメラの区間（scene M4）**: カメラの時刻は場面の頭のコマからの数（perspective の `in-1+F`）なので、`_segment_cmd` は
  Object の開始と同じだけ場面の頭のコマ（`Scene._head_frame`）も原点ぶんずらす（F は変わらない）。区間へ切り詰めた
  メンバー・固定の物の写しは、元と同じ役を `project._cam_roles` の写しに載せて場面の画に入れる（どちらも呼ぶ間だけで、
  finally で戻す）。区間の合成は `_build_overlay_chain(…, cam_window=True)` で、`Camera.filters(F, window=(ka, kb))` が
  隅の式と enable を枝が映すコマの範囲で選ばれる部分だけにする（ka 以前に始まった動きは最後の1つ、kb より後に始まる
  動きは無し。範囲のコマの値は全部の式と同じ浮動小数の計算で、可逆なら1本レンダと画素まで同じ）。こうしないと、
  場面の物が境目の1枚で次の区間に入るとき、その場面のどの動きを直しても次の区間が書き出し直しになる。pad・perspective の
  有無はカメラ全体で決める（範囲で変えると1本レンダと画素が違いうる）。本レンダ・並列チャンク・レイヤーキャッシュは
  `cam_window=False`（今までと同じ文字列）。
- **時刻表**: `wheremap.build` の `segments` は `increment._timetable_segments`（`_plan` の区間 `{f0, f1, id}`）。
  点検の `_Timetable` は区間を読まないので `build(segments=False)`。
- **点検（info）**: `_audit_segments` が `_layout` を読む（場面のある Project だけ）: `segment-whole`・
  `scene-off-grid`（場面ごと）・`segment-straddler`（区間の頭の前から映る "shift" の Object ごと）。
- 回帰は `tests/test_increment.py`（①〜⑦: 可逆の区間と1本レンダの画素・pts・PCM、上流の尺で後ろの鍵が
  変わらず ffmpeg が走らない、列の1項目、progress_bar、同時数、cold / warm、残骸の作り直し）とエラーの
  `check_increment_*`。

### Cue（後で解ける時刻。`timeline.py`）

- **絶対秒へ解く関数は `timeline._abs_seconds(project, value, *, what, partial, allow_negative)` の1つだけ**。
  数値はそのまま、アンカー名は `project._anchors` の値そのまま（int のこともある）、Cue は持ち主の端 + offset
  （Object は `start_time` と `duration`、audio_sequence に消費された音声は連結の開始 + 連結の中の位置
  （`_sequence_slot`）、アンカー名の Cue は `_anchors`）。`_resolve_anchors` は `partial=True`（未確定は None →
  前の値を据え置く）、収束後の読み手（`check_unresolved` の検査・`chapters._resolve_marker_time`・audit）は
  `partial=False`（未定義は候補つき・0 秒より前・循環・タイムラインに無い持ち主は RuntimeError、型違いは
  TypeError）。`allow_negative=True` は `pause.until` の検査だけ（目標がカーソルより前なら間を空けないだけなので、
  0 秒より前も止めない。前からの決まりで、base M3 で until の offset 引数を消して `cue(名前) + 秒` に直しても変わらない）。
  **領域ごとの解決関数や時刻のタプルを作らない**（カメラ・mute も `_require_when` と `_abs_seconds` を呼ぶ）。
  受け口の検証は `timeline._require_when(fn, name, value)`（数値は 0 以上の有限、名前は空でない str、Cue）。
- **秒の型（int / float）は書き方で決まり、同じ時刻なら同じコマンドの文字列にする**（型が違うと `d=3` と
  `d=3.0` のように文字列が変わり、同じ絵なのに render_key・スナップショットが変わる）。Cue を使わない書き方は
  前と同じ式: `@ 数値` は `float(数値)`、`@ "名前"` は `_anchors` の値そのまま、`until("名前")` は
  `Cue(名前, None, 0.0)` で持って「`_anchors` の値 + 0.0」（until に offset 引数は無い。ずらしは
  `until(cue(名前) + 秒)`。base M3 で消した）。Cue はこれに
  合わせる: Cue の offset の既定は **int の 0**（ずらしを書かない Cue を解いた秒は端・アンカーの値の型のまま）、
  `@`・`anchor(名前, at=)` は `timeline._placement_value`（数値とずらしのある Cue は float、名前とずらしの無い
  Cue は値そのまま。`@ "a.end"`・`@ cue("a.end")`・`@ a.end` が同じ、`@ 3`・`@ (a.end + 1)` が同じ）、
  until は `timeline._until_target` が Cue にも数値にも 0.0 を必ず足す（`until(a.end)` と
  `until("a.end")`、`until(cue("a.end") + 1)` と `until(a.end + 1)` が同じ float）。数値の `@ 2` と名前の `@ "a.end"` が同じ秒で型が違うのは前から。
  回帰は `tests/test_cue.py` の `test_same_time_gives_same_commands`（dry_run のコマンドまで比べる）。
- repr（＝ `_sig()`）はアドレスを出さない（`_layer_structure_signature` が until を repr で比べる）。
  Object の Cue は「<名札の ID か #n>.<端>±<秒 小数6桁>」、アンカー名の Cue は「<アンカー名>±<秒>」
  （点の時刻なので端を付けない。`q2.end` のように名前が端を含み、名前つきの Object の `b.end` と
  `cue("b.end")` は同じ repr になる）。`#n` はレイヤーの1回の実行の中で Cue の持ち主になった順
  （`timeline._cue_number`。`Project._exec_layer` が `_cue_no_next` を 0 に戻す。キャッシュ再生で前のレイヤーを
  実行しなくても後のレイヤーの番号が変わらない）。持ち主に名札（`obj.tag`）があれば名札の ID を出す
  （`timeline._owner_label`。名札の ID も実行ごとに同じなので構造の比較を通る）。
- `Cue − Cue` はレイヤーの実行時に秒へ畳むので、同じ持ち主・同じ端だけ（端・持ち主が違えば ValueError。
  尺は `X.duration`）。`float(cue)`・比較は TypeError。図の中の秒（図の `at=`・`sfx(at=)`）に Cue の
  受け口は作らない（語へは `Cue − Cue`）。
- 語の Cue（`Narration.at("語")`）は `tts_marks(同じ引数).time_of("語")` を offset に持ち、`_word` に
  (語, nth, 精度, 文) を控える。narrate に `backend="voicevox"` を明示したときだけ（`Narration._tts`）。
  語の秒は wav と同じ鍵の marks.json から読む（**dry_run もキャッシュに依らない**: 控えが無くエンジンにも
  届かなければ ConnectionError。仮の表記にしない）。持ち主か連結の持ち主に時間を変える op（state.py の
  `_TIME_SHIFT_EFFECTS` / `_TIME_SHIFT_AUDIO_EFFECTS`。audit の sfx の発音区間と同じ集合）があれば解くときに
  ValueError。精度 approx の語は audit の info `cue-approx`（語の記録は `nametags.cues`。実行したレイヤーの語は
  `Project._word_cues`（パスごとに作り直す）、キャッシュ再生したレイヤーの語は `cache='make'` のメタに控えた記録
  （`Project._layer_cache_cues`）。§5「名札と部品」）。
- `audio_sequence` は消費した音声に、連結の中の位置 `_sequence_slot = (連結の Object, 頭からの秒)` を控える
  （字幕の `_timeline_owner`・`_timeline_offset` と同じ値）。**配置の控え（`_timeline_owner`）とは分ける**:
  `_sequence_slot` を読むのは Cue（`_owner_start`・`_check_word_owner`）と循環の検出だけで、
  `_resolve_anchors` の配置は読まない。消費した音声を `time()`・`@` でタイムラインへ戻すと
  `_ensure_registered` が外し、戻した位置に置き、その Cue も戻した位置で解く（同じ控えに置くと、戻した音声が
  連結の位置へ黙って固定された）。
- `_detect_start_after_cycles` は開始時刻の依存を1本の鎖でたどる（`timeline._start_dependency`）:
  `_sequence_slot`・字幕の `_timeline_owner`・`>>`・`@` と `anchor(名前, at=)` の時刻（Object の Cue なら持ち主、
  アンカー名・アンカー名の Cue なら、その名前を定義した anchor()・場面のマーカーか名札の Object
  （audio_sequence に消費された音声の名札も。`timeline._offline_tag_owners`）。
  表は `timeline._anchor_definers`）。名前の先までたどらないと、値が動かない循環（`a @ cue('x')` と
  `anchor('x', at=a.start)`）を固定点反復が初期値（0 秒）のまま「収束した」と受け取る。
- Cue の書き方はどの鍵にも入らない（解いた秒だけがコマンドに出る。型の決まりは上）。レイヤーキャッシュの
  外部アンカーの控えは Cue の名前と `anchor(名前, at=)` の参照も拾う（`timeline._anchor_refs`）。
- **レイヤーの実行中に打った marker は、そのレイヤーの実行ごとに打ち直す**（`chapters.marker` が
  `Project._layer_markers[レイヤー]` にも控え、`_exec_layer` の頭で `chapters._forget_layer_markers` が前の回の分を
  `_markers` から外す）。Plan pass の分を残すと、持ち主が Plan pass の Object の Cue が Render pass で解けない。
  キャッシュ再生したレイヤーは Render pass で実行し直さないので、Plan pass の終わりに
  `chapters._settle_layer_marker_cues` が Object の Cue だけ秒にしておく（名前は再生でもアンカーが戻る）。
  Render pass でも `_check_marker_anchors` の直後に同じ関数で秒にする（部分レンダは、その後で窓の外の
  web Object を `objects` から外す（`_prune_window_invisible_web_objects`）ので、外した後では持ち主が
  見つからず、チャプターを作る所・後の `export_chapters` で解けない）。
  `_layer_markers` は `_reset_runtime_state` で空にしない（空にすると `_markers` に残った分を外せなくなる）。
- 場面: `Scene.__enter__` が `proj._scenes` に登録し、文脈のスタック（`context.py` の `push_scope` /
  `pop_scope`。レイヤーの実行の頭で `swap_scope([])` し、from_project の子へ持ち込まない）に積む。
  `__exit__` は例外でも文脈を戻す。場面の頭と終わりはアンカー「ID.start」「ID.end」（ID は `Scene.__init__` で
  名札と同じく文脈＋名前。`timeline._tag_id`）で、`scene.start` / `end` / `at` はその名前の Cue。場面の ID は
  名札の ID と同じ名前空間（`__enter__` が `timeline._register_tag_id` に載せる。同じ文脈の名札の葉・場面の名前と
  重なれば ValueError）。古い `scene:名前` を引くと、未定義のアンカーの RuntimeError に今の名前の候補が付く
  （`timeline._anchor_hint`。エラーの文だけで、古い名前を解く分岐は作らない）。
  duration の省略は `_ScenePad(target_duration=None)`: `_resolve_anchors` が場面の終わり（順次カーソル）を
  µs へ丸め、次のコマの格子へ切り上げた所（`project._scene_grid_end`。fps は `_fps_fraction`）まで詰め、カーソルを
  その格子の秒にそろえる。明示の duration と場面の頭は動かさない。回帰は `tests/test_scene_anchors.py`。

### 名札と部品（`obj.tag` / `with tag` / `obj.part`。`nametags.py`）

- **属性は `Object._init_fields` に置く**（クラス属性にしない）: `_tag`（明示の名札の ID）・`_scope`（作ったときの
  文脈の列。`context.current_scope()` の tuple）・`_scene`（その一番内側の Scene か None。カメラが読む。T27）・
  `_info`（文脈から継いだ info。`obj.tag` の値が勝つ）・`_site`（作った行）・`_parts`（`obj.part` の表）・
  `_serial`（Project へ登録した連番）・`_kind`（自動の葉の種類）。`Object.__init__` と text 系
  （`text.py` の `_new_text_object`）は `Object._stamp_context()` で文脈・行・種類を置き、
  `objects._register_object` で登録して連番を振る（キャッシュ再生の Object も連番だけ振る）。
  `_bare` の一時 Object（チェックポイント・compute のコマンド用）は既定のまま。
- **`_kind` は作ったときの media_type**（図は `framekit.build` が kind に置き直す）。チェックポイント・web の
  差し替えで media_type が変わっても自動の葉が変わらないように、作ったときに控える。
- **ID = 文脈＋葉**。文脈は `with scene(...)`（Scene）と `with tag(名前, **info):`（`timeline._TagScope`）の
  入れ子で、同じ文脈のスタック（`context.py` の `_scope`）に積む。葉は空でない str で `/`・`:` を含まない
  （`timeline._require_tag_name`）。明示の葉の重複は `timeline._register_tag_id` が ValueError で止める
  （場面の名前も同じ表に載る）
  （アンカーと同じ2段: 同じレイヤーの1回の実行は `Project._layer_tag_sites`（`_exec_layer` が空にする）、別の
  レイヤーは `Project._tag_defined_in`）。通れば「ID.start」「ID.end」を `_register_anchor_owner` に載せ、
  `_resolve_anchors` が `timeline._item_anchor_bases`（名札の ID）を張る。
  循環の検出の表（`_anchor_definers`）も同じ関数を読む。別の名前への付け替えは ValueError（古いアンカーを
  残さないため）。`with tag` の文脈はアンカーを張らない。場面の名前も ID の段になるので、`Scene.__init__` が
  同じ `_require_tag_name`（`what="場面の名前"`）で検証する（`scene("s/x")` が `scene("s")` の中の `with tag("x")`
  と同じ ID を作らないように）。場面のアンカーも「ID.start」「ID.end」（§5「Cue」の場面）。
- **タイムラインに無い名札の Object**: `_register_tag_owner` はパスごとの `Project._tag_owners`（ID → Object。
  Plan / Render のパスの頭で空にする）にも控える。audio_sequence に消費された音声（`_sequence_slot` を持つ）の
  名札は、`_resolve_anchors` が反復の中で `timeline._offline_tag_owners` から「ID.start」「ID.end」を
  `_abs_seconds(Cue(持ち主, 端), partial=True)` で張り（Cue の `y.start` / `y.end` と同じ値。end は尺が
  決まっているときだけ）、`_detect_start_after_cycles` も同じ持ち主を `_anchor_definers` に載せて連結まで
  たどる。transition・video_sequence・morph_to などに消費された Object の名札と、尺の決まらない end は
  時刻が決まらず、参照すると `_anchor_time` が `_tag_anchor_reason` で原因を言う RuntimeError。
- **info は平らに渡す**: `obj.tag` / `with tag` / `obj.part` の `**info` にキー `'info'` は ValueError
  （`timeline._require_info(…, flat=True)`。`info={…}` と書くと行の info の中に `'info'` が入れ子になり、
  読む側（点検の block など）に黙って届かない）。`scene(…, info={…})` だけは dict で受ける。
- **自動の葉は `nametags` が数える**（作ったときには数えない。`nametags._number`）: 同じ文脈・種類の Object を
  `_serial` の順に 1 から（「文脈/種類#n」）。**明示の名札の Object も番号を1つ使う**（名乗らないだけ）ので、
  名札を付け足してもほかの自動の ID は動かない。自動の ID が明示の名札と同じになるときだけ、その文脈・種類の
  数より後ろの番号を使う（行の ID を重ねない）。種類は図なら framekit の kind。控えの無い古いメタのレイヤーは
  数に入らないので、同じ文脈・種類の後ろの自動の ID がずれる（`cache='make'` で作り直すと戻る）。
- **`nametags.py` は project を第1引数に取る自由関数**（SCC の外。import は cache・context・expr・objects・
  timeline への一方向。ここを import するのは layercache.py・audit.py と時刻表だけ）。
  - `rows(project)` は Object ごとに `{id, auto, sig, scene, site, info, kind, start, duration, parts}` を
    作った順に返す。`object_rows(project)` は `(Object か None, 再生の Object か None, 行)` の組（時刻表・
    点検が行から Object へ戻る。自動の ID を自前で数え直さない）。`cues(project)` は語の Cue の記録
    `{ref, word, nth, precision, text, t}`（ref は持ち主の行の ID。p.audit() の cue-approx と時刻表が読む。
    ID だけを引き、署名・尺は求めない）。
  - `sig` は `_sig_key([種類, 素材の署名, op の署名…])`。素材は `_src_signature`（text 系は合成 source）、
    op は鍵と同じ `_op_fingerprint_str` だが、params の中の Object（duck_under の相手）・入れ子の Expr・既定の
    repr（アドレス入り）の値だけを、`_OpView` で「種類:素材の署名」・`to_ffmpeg('u')` などに替えて渡す
    （`nametags._op_sig`。`Object.__repr__` は素材の絶対パスと op の params を含み、Expr の repr はアドレス
    なので、そのままでは組むたび・置き場所で sig が変わった）。**鍵の関数は変えない**。**焼く前の値**
    （web は `_web_source`、チェックポイントは `_audio_source` と `_pre_checkpoint_ops`）で作る（dry_run の
    前後・cold / warm・組むたび・置き場所を変えても同じ。policy は `_op_fingerprint_str` に入らない）。
  - `duration` はレンダが使う尺（`Project._resolve_obj_duration`。enable の窓と同じ値。time() の無い動画・
    音声は素材の長さ、静止画・字は既定の 5 秒）。length() の probe のため、その間だけ project を現在の
    Project にする（`nametags._shown_duration`）。
  - site はレイヤーのフォルダからの相対「パス:行」で、外のファイルは basename（`timeline._site_label`。
    **絶対パスを行に出さない**）。部品の ID は「行の id:name」。
- **レイヤーキャッシュ**: `cache='make'` のメタ（anchors.json）に `nametags`（`nametags.layer_rows`。生の行。
  自動の葉は数えず `ctx`・`kind` を持ち、尺はレンダの尺）と `cues`（`nametags.layer_cues`。語・nth・精度・文・
  解いた秒・持ち主のそのレイヤーの行の添字）を控える（`layercache._nametag_meta`）。再生（`_load_cached_layer`）は
  `Project._layer_cache_rows[id(再生の Object)]` と `Project._layer_cache_cues[id(再生の Object)]` に戻し、
  `object_rows` が再生の Object の位置（連番）に行を出し、`cues` が添字をそのレイヤーの行の ID へ引く（自動の葉は
  同じ規則で数え直すので、実行したときと同じ行）。控えは1行でも壊れていればそのレイヤーの分を全部出さない
  （添字がずれるため）。**鮮度には使わない**（出力に効かないので、控えの無い古いメタも陳腐にしない。
  そのレイヤーの行・語を出さないだけ）。
- **どの鍵にも入れない**: 名札・info・site・部品・文脈・`_kind`・`_serial`。`tests/test_nametags.py` が
  「有無で dry_run の出力と render_key が同じ」（`fk.build(parts=)` も）を見張る。ただしレイヤー .py の中身が
  鍵に入るもの（`p.layer(cache=)` のレイヤーキャッシュと、`Object.from_project` の子のレイヤー。後者は
  生成物の webm のパスが変わるので、親の dry_run の出力と render_key も変わる）は、名札を書き足すと（ほかの
  編集と同じく）作り直しになる。
- `obj.part(name, rect=None, *, at=None, until=None, text=None, size=None, spoken=None, skim=False, **info)`
  （T4）: 表 `obj._parts` に引数名そのままの dict で控える（rect は数の tuple、at・until は float、info は
  JSON に通した写し）。型の検証は `objects._part_row`（§3 のエラーは ValueError、型違いは TypeError）。
  自作の図からは `fk.build(parts=[obj.part() のキーワード引数の dict, …])` が Object を作った後に
  `obj.part(**d)` を順に呼ぶだけ（params・鍵に入れない）。chart などの図の build() は parts を
  受けないので、戻り値の Object に `obj.part()` を呼ぶ（annotate は札を `label1`… の part として申告する）。
- viz（`p.inspect()`）は Object ごとに名札の ID を添える（`viz._tag_labels` が `nametags.object_rows` を読む。review W）。

### カメラ（scene の world・zoom・screen。`camera.py`・`timeline.py`・`filters/video.py`）

- **書き方**: `scene(name, duration=None, *, size=None, info=None)` と `sc.zoom(target, at=None, *, land=None,
  dur=1.0, easing="ease_in_out_cubic", margin=0, tilt=None)`・`sc.screen(obj, on=None, anchor="center")`（T12。`sc.look`・
  `sc.box`・`sc.pin` は無い。`sc.follow`（M5）は後の段）。size も zoom も無い scene は今までと同じグラフ
  （`_cam_roles` が空なら合成のループは1バイトも変わらない。スナップショットと並列レンダの控えが見張る）。
- **メンバー**: with の中で作った映像の Object（`obj._scope` の一番内側のカメラつきの場面。`timeline._camera_scene_of`）。
  drawtext 系（media_type "text"）と `sc.screen(obj)`（`Object._on_screen`）は画面に固定。
- **解く所は1つ**: `timeline._resolve_camera_scenes(project)` を Render pass の終わり（`_resolve_anchors`・構造の検証の
  後、チェックポイントの前）で呼ぶ。数値の at / land は場面の頭を足してから `_abs_seconds`、アンカー名・Cue は
  `_abs_seconds` で解き、`validate._require_span` で (at, dur)（T2・T19・T28）。コマは `_tpad_first_frame` で
  丸めた「場面の頭からのコマ数」。的の箱は `filters/video._member_box`（`_placed_base_dims` = 素材の probe か
  `Object._generated_dims`。`__cache__` の生成物は probe しない）で、焼く前に決めるので cold / warm で同じ。
  結果は場面の `_cam`（`camera.Camera`）・`_head_frame` と `project._cam_roles`（id → (場面, "member"/"fixed")）。
- **`camera.py` は Project を持たない**（import は expr・state・validate だけ。SCC の外）。`Camera(world, screen, fps)` の
  `view_at`・`tilt_at`・`point_to_screen`・`rect_to_screen`・`moves`・`min_zoom` / `max_zoom`・`zoom_at`・`check_depth`・
  `filters(F, window=None)`（window は段階的な書き出しの区間だけ）。式は小数3桁の座標（動く間の係数は6桁、角度はラジアン6桁）、時刻は整数のコマ、進行度は `st(0,…)` を
  if の条件に置いてイージングが `ld(0)` で読む。
- **傾き（scene M6）**: 状態は (cx, cy, vw, yaw, pitch)（角度は度。`view_at` は (cx, cy, vw)、`tilt_at` は角度）。
  `zoom(tilt=)` は `camera._require_tilt`（2つの数・|値| ≤ 45。None は前の動きの値のまま）、奥行き（画面の4隅が中心の
  3 倍まで）は解いた後の `Camera.check_depth`（画面の縦横比で決まるので書き出すとき。角度が動く動きは進行度を刻む）。
  vw は「的の4隅を写した点が全部画面に入る最小」（`_state_of`）、`point_to_screen` は射影、`rect_to_screen` は4隅の
  外接矩形、`zoom_at` は画面の4隅のうち最大の倍率（world → 画面のヤコビアンの大きい方の特異値＝手前の隅）。
  傾きの無い状態はどれも M1 と同じ式・同じ浮動小数（`_plane_coef` が (σu, σv) をそのまま返す）。構造の比較は tilt を
  書いた動きだけ `("tilt", 値)` を足す。
- **配置の計画は1つ（T7・T24）**: `filters/video._plan_placement(obj, canvas, start, dur, pad_size, dims)` →
  `_Placement`（`exprs()` は旧 `_build_move_exprs` と同じ文字列、`constant`・`xy_at(t)`・`box_at(t)`）。
  時刻表・点検 M4 もこれを読む（配置を再実装しない）。
- **合成のループは1つ（T8）**: `filters/video._build_overlay_chain(project, objs, input_map, base, *, clip=None, k0=0,
  cam_window=False)` を本レンダ・並列チャンク・レイヤーキャッシュ・段階的な書き出しの区間の4経路が通る（`cam_window` は
  区間だけ True。§5「段階的な書き出し」のカメラの区間）。カメラつきの場面は一番上のメンバーの位置で
  `_scene_branch`（`[scwN]` の world → メンバー → `[scN]` → `[scvN]`）を1枚重ね、その場面の固定の物のうち
  それより下に並ぶものを直後へ回す。背景の setpts とチャンクの枝刈りは呼ぶ側。
- **重ねる先の寸法 `_canvas_dims(obj)`**（メンバーは world、ほかは画面）を blur_background_fill・プラグインの
  `width` / `height`・粒子の expand の上限と、チェックポイント・compute の `pctx`・粒子の `pframe` に使う
  （world ＝ 画面なら今までと同じ鍵）。焼く経路の一時 Object は文脈を持たないので、本物の Object の値を
  `canvas=` で渡す。`compute()` は焼いた寸法を `Object._compute_canvas` に控え、world ≠ 画面の `screen()` を拒む。
- **生成物の寸法 `Object._generated_dims`**（T6・T30。`_init_fields` に置く）は `stillseq._finalize_hold_object(dims=)`・
  `media._finalize_generated_object(dims=)`・`text_image` が置く。compute は None に戻す。
- **構造の比較**: `_layer_structure_signature` の場面の終わりのマーカー（`_ScenePad.scene`）にカメラの指定
  （`Scene._camera_sig`。的はレイヤーの中の添字）を入れる。カメラの無い場面でも `screen(on=)` があれば入れる
  （`Scene._has_screen_on`。on・anchor も解くので比べる）。
- **エラー**（ValueError）: 入れ子・blend_mode のメンバー・場面の外の物がメンバーの重なり順の間・動きの重なり・
  world の上限（各辺 8192・2000万画素）・world ≠ 画面で compute 済みの `screen()`・箱の決まらない的。`screen(on=)`（scene M3）: move・shake との併用・drawtext 系への on・
  on の無い anchor（center 以外）・on のメンバーがその場面のメンバーでない・メンバーの点を world へ写せない
  （寸法を式で変える Effect など）・寸法の決まらない物。`tests/test_errors.py` の `check_scene_*` / `check_camera_*`。
- **動きの Cue（scene M2）**: `sc.zoom` の戻り値（`timeline._ZoomSpec`）の `.start` / `.end` は、渡された Cue・アンカー名か
  `cue("場面の ID.start") + 秒` から作る Cue（`_ZoomSpec._span_cues`。持ち主の種類は増やさない。T2）。
  名前・Cue で書いた動き（`_ZoomSpec._uses_cue`）は、`_resolve_camera_scenes` もコマ（k0・k1）を**同じ Cue を
  `_abs_seconds` で解いて**決める（`@ mv.end` の物と着地のコマが食い違わない）。数値だけの動きは M1 と同じ式のまま
  （数値だけの Project の出力を変えない。`@ mv.end` と着地は 1ulp が半コマの境に当たるときだけ1コマ食い違いうる）。名前・Cue で書いた動きは mv の Cue を使わなくても新しい式なので、同じ稀な場合だけ M1 とコマが違いうる。循環は `_detect_start_after_cycles` が普通の Cue と同じに捕まえる。
- **カットの直後の動き（scene M3）**: `dur=0` のカットと同じコマから動き出す動きは重なりにしない（ken_burns の置き換え
  `sc.zoom((obj, 矩形1), dur=0)` → `sc.zoom((obj, 矩形2), at=0, dur=…)`）。カットどうし・動きの後のカットを
  同じコマに置くのは今までどおり ValueError。
- **`screen(on=, anchor=)`（scene M3）**: `Scene.screen` が `Object._screen_on = (on, anchor)` を置き（`_init_fields`）、
  `_resolve_camera_scenes` の `_place_screen_on` が点を world へ（`(メンバー, 点)` は `_member_box` の箱と倍率）、
  obj の最初のコマ（`_tpad_first_frame`）の `Camera.point_to_screen` で画面へ写し、`filters/video._anchored_xy`
  （寸法は `_placed_base_dims` と Effect の pad_size / current_dims。probe は素材だけで、焼く前に決める）で anchor が
  点に最も近く来る整数の左上を `Object._screen_xy` に置く。カメラの無い場面も world＝画面の恒等のカメラで解く。
  `_plan_placement` がそれを定数の位置にし、**yuv420 の overlay は位置を偶数へ丸めるので、奇数の軸は
  `_Placement.pre_filters()`（`format=rgba,pad=iw+1:…`）で透明な 1px を左・上へ足して1小さい偶数へ重ねる**
  （on の無い Object は空なので出力は変わらない）。move・shake とは併用不可（解くときにも検査）。傾いた場面でも
  同じ口（`point_to_screen` が射影になるだけ）。
- **`camera-upscale`（scene M3。`audit._audit_camera`）**: メンバーが見えている間のコマの倍率の最大
  （`Camera.max_zoom_between`。区間の端と動きの端だけを見る）× メンバー自身の定数の scale（焼いた op は
  `_pre_checkpoint_ops`）が 1.5 を超え、倍率 > 1 のとき warning（メンバーごとに1件）。カメラの計算は点検の側に書かない
  （傾いたカメラの `Camera.zoom_at` は手前の隅の倍率。傾きが変わる動きは区間に入るコマを全部見る）。
- **レイヤーキャッシュ（scene M4）**: カメラつきの場面を含むレイヤーも `cache=` で焼ける。`_build_layer_cache_cmd` は
  同じ `_build_overlay_chain` で場面の画ごと焼き、再生（`_load_cached_layer`）はレイヤーを実行しないので場面も
  `_cam_roles` も無く、カメラを掛け直さない。動きの at・land に書いたアンカー名（Cue の名前も）は
  `_validate_cache_specs` が外部アンカーとして控える（別のレイヤーの時刻が動けば作り直す）。メタの `scenes`
  （`wheremap.layer_scenes`）は world・zoom・moves（Project のコマ）も控え、行の `where` は `screen`（画面に固定の物か）も
  控えるので、時刻表は再生でも同じ場面の行・矩形・screen を出す。再生の画は透過の中間ファイルを経るぶん、カメラの無い
  レイヤーキャッシュと同じだけ色の変換の丸めが乗る（lossless の FFV1 で最大 8〜9・平均 0.3 階調）。
- **ken_burns は消した（scene M3）**。消した名前をレイヤーで呼ぶと、`Project._exec_layer_body` が `state._REMOVED_NAMES`
  の案内（sc.zoom の書き方）を足した NameError にする（古い名前を受ける口ではない）。
- 回帰は `tests/test_camera.py`（数値・コマンドの形・鍵・cold / warm・実レンダの画素①〜⑧・VOICEVOX の語への着地の見本）・
  `tests/test_camera_screen.py`（screen(on=) の画素 ±0.5px・anchor・cold / warm・camera-upscale の前後・カットの直後の動き・
  ken_burns の案内）・`tests/test_camera_tilt.py`（傾きの①〜⑩: (0, 0) のバイト一致・止めと動く間の印の重心 ±0.1px・的の
  4隅・world の外の α・傾いた面の screen(on=)・部分 / 並列 / cold / warm・手前の隅の camera-upscale）・`tests/test_cue.py` の
  `test_camera_move_cue_*`（語を動かす・同じ時刻の書き方・repr）と test141・test145（screen(on=)）・test146（傾き）・
  test47（カメラでのパン&ズーム）のスナップショット。エラーは `check_camera_tilt_*`。
  scene M4 は `tests/test_camera_cache.py`（レイヤーキャッシュの再生と作り直しのコマ・時刻表の moves と矩形・外部アンカー・
  段階的な書き出しの区間と1本レンダの画素一致・真ん中の場面の寄りを直すとその区間だけ・cold / warm）。

### 時刻表（`p.timetable()`。`wheremap.py`。review W）

- `p.timetable(path=None)` は毎回 `render("__timetable__.mp4", dry_run=True)`（render_key と同じ入り方）の後に
  `wheremap.build(project)` を呼び、形式 `scriptvedit.timetable/1` の dict を返す（path は `_atomic_write_text`・LF）。
  列は T23（docs/plan/area_review.md §3）。**名札・部品・時刻表はどの鍵にも入れない**（コマンド・スナップショット・
  並列レンダの控え・図の画素は1バイトも変わらない。`tests/test_timetable.py` が render_key を見張る）。
- `wheremap.py` は project を第1引数に取る自由関数（SCC の外。import するのは project.py・layercache.py・audit.py）。
  **本体の規則を再実装しない**: 行と ID は `nametags.object_rows`、位置は `_plan_placement` の `_Placement.box_at`、
  寸法は `_placed_base_dims`（生成物は `_generated_dims`。probe しない）と `_effect_ctx(trace=…)`（Effect ごとの
  寸法の移り変わり。trace はフィルタを変えない）、重ねる順 z は `filters/video._overlay_steps`（`_build_overlay_chain`
  と同じ段。合成のループはこの関数の段を順に組む）、カメラは `Camera.rect_to_screen`・`moves`・`min_zoom` / `max_zoom`、
  鳴っている区間は `_sounding_intervals`、区分線形の式の頂点は `expr_scan._pl_pieces`。
- 焼いた Object は浅い複製に焼く前の素材（`_audio_source`。web は `_web_source`）と op（`_pre_checkpoint_ops`）を
  戻して計画する（`_planning_copy`）。終端フレーム Effect は外して「元の絵の箱」、shake は外して振れ幅で広げる。
- **コマの終わりは ffmpeg と同じ浮動小数で比べる**（`_last_frame`）: enable の t は「pts × av_q2d(1/fps)」なので、
  10fps の 0.7 秒の終わりは 7 × 0.1 = 0.7000000000000001 > 0.7 で窓の外（境目の1枚は、境目が double で格子に
  乗るときだけ前後の両方に入る）。有理数で数えるとコマ 7 を入れてしまう。開始は `_tpad_first_frame`。
- 絵の中身の箱（`_Inner`）: scale は「寸法 × 倍率を偶数へ切り捨て、pad の中央」（`_fx_scale` の式を読む）、
  outline は縁の幅だけ広げ、drop_shadow は影の側へ広げる（approx）、ほかで寸法を変える Effect・中身を歪める Effect
  はフレーム全体（approx。部品は Object の矩形へ落とす）。精度 q と部品の写し方は describe の `Project.timetable` の注意。
- `time()` の無い Object は enable が無いので頭から映る（開始が 0 より後でも tpad の `start_mode=clone` の複製で
  最初の絵が頭から映る）。画像・字は全編、動画（素材も stills・frames・図の生成物も）は eof_action=pass で映像の
  終わり（EOF）に消えるので、f1 は映像の最後のコマ（`_obj_frames`・`_video_eof_frame`）。`time(d)` で素材より
  長く伸ばした動画も、素材の映像と `_video_tail_hold` の保持が尽きたコマで消える（§4.10。f1 は enable の終わりとの
  小さい方。stills・frames・blender の生成物は伸ばした分も保持するので enable のまま）。最後のコマは「最後のコマの
  pts × fps の四捨五入」（FFmpeg 8.0 実測。pts は tpad の複製・保持を素材の fps で数え、焼く前の元素材
  （`_audio_source`）の映像の尺とコマの速さ（probe の `video_rate`）から trim・speed を数え上げて求める）。
  ほかの時間系 Effect（reverse・freeze_frame・repeat）・素材の fps が Project と違うのに焼いた物・stills / frames を
  焼いた物は尺を畳んだ近似で、±1 コマの誤差がありうるので rect の q を approx にする。`__cache__` の生成物は probe せず
  `_generated_length`。
- 動く物のキーは区分線形の式の頂点の前後のコマだけ、そうでない式とカメラの動きは 0.2 秒刻み（1 Object 2000 点を
  超えたら、刻む経路は刻みを広げ、頂点の経路は両端とカメラの動きの端を残して等間隔に間引く。`_cap_frames`）。**全コマを評価しない**（keyframes 128 点・3600 秒・60fps で 1 秒以内。テストが見張る）。
- レイヤーキャッシュの `cache='make'` のメタの各行に `where`（`wheremap.layer_where`。rect・moving・sound・部品・
  f0 / f1）を控え、再生した行はそこから出す（コマも実行したときと同じ。控えの無い古いメタは unknown）。メタの `scenes`
  （`wheremap.layer_scenes`。そのレイヤーの範囲に終わりのマーカー `_ScenePad` がある場面の行）も控え、再生では
  `Project._layer_cache_scenes` から、そのレイヤーの位置に差し込む。鍵・鮮度には使わない。再生の行の z はレイヤーの
  動画の z。**layer_where は Object ごとに例外を捕まえて警告し、その行を None（再生では unknown）にする**（時刻表は
  出力に効かないので、検査の失敗でレイヤーキャッシュの書き出しを止めない）。
- 重ねる順の元の並び（priority の安定ソート）は `Project._render_order()` の1か所（本レンダ・並列チャンク・
  `wheremap._z_order` が共有）。`_Inner` は引数の既定値と drop_shadow の広げ方を `filters/video.py` の
  `_scale_value`・`_outline_width`・`_drop_shadow_extent` で本体のフィルタと共用し、scale の「偶数へ切り捨て・pad の
  中央」と outline の「四方へ縁の幅」だけを Python で書いている（`_fx_scale`・`_fx_outline` の docstring に
  「wheremap._Inner も直す」と書いてある。変えたら両方と画素のテストを）。
- `wheremap.concat([(接頭辞, 表), …], segments=None)` は dict だけを読み、ID に「接頭辞/」、コマを前の表の総コマ数、
  z を前の表の映像の Object の数だけずらす。章の終わりちょうどまで映る物は、一体の表では次の章の頭のコマにも入る
  （章の書き出しにはそのコマが無い）ので、そこだけ一体の表と違う。
- `segments` は段階的な書き出しの区間（`increment._timetable_segments`。`render(incremental=True)` を使うかに
  依らず、いつも計画から埋める。id は区間の鍵）。concat は各表の segments もコマをずらしてつなぐ（`segments=` で
  差し替えられる）。`source.window` は常に None（全編）。当たり判定
  `wheremap.hit` は review R3 で足す。エラーは `tests/test_errors.py` の `check_timetable_*`。

### 検査系（viz.py / p.inspect()）は本体の規則を再実装しない

`viz.py` は `Project._plan_object_checkpoints()` と
`Project._layer_cache_paths_for()` を**そのまま呼ぶ**。
かつて viz 側がチェックポイント計画を手写ししていたため、本体だけが持つ
「`media_type == "text"` はベイク対象外」のガードが viz に無く、
`p.inspect()` が実在しないチェックポイントを予告していた。

`_plan_object_checkpoints()` は **純粋な計画**（steps の `build_cmd()` を呼ばない限り
ffmpeg も PIL も走らない）なので検査から呼んで安全。**ここに副作用
（ディレクトリ作成・probe 以外の I/O）を足すと `p.inspect()` が副作用を持つ。**
契約は `tests/test_viz.py` が固定している。

### 点検（`p.audit()`。`audit.py`）の指摘の形と字の項目

- **指摘は `_finding(重さ, code, 文, obj=…, **extra)` で作る**（extra は None でないものだけ載る。
  任意のキーは `start`・`end`・`ref`・`part`・`rect`・`data` だけ）。obj を渡した指摘には、
  `audit_project` の最後の `_finish` が見えている区間（`start_time` とレンダの尺）と `ref`
  （`nametags.object_ids`。自動の ID を数え直さない）を足し、`configure(audit=)` の `levels` を当てる
  （'off' は除く。全 code に効く）。**code を足したら `_CODES` と `manifest_data.py` の
  `Project.audit` の表に足す**（`tests/test_audit_readability.py` が見張る）。表示の1行は
  `format_finding`（`format_report` と strict の2か所が使う）。
- `configure(audit=)` の検証と足し込みは `audit._merge_rules` の1か所（キーは `levels` と、規則を入れた
  段が `_DEFAULT_RULES` に足した数だけ。今は `min_show`・`unread_cps`・`unread_min_chars`・`text_gap`・
  `bgm_under_voice`・`lra_max`）。値は `Project._audit_rules` に置き、
  出力にも鍵にも入れない（属性 `audit` に setattr すると `p.audit()` を潰すので configure が先に取り出す）。
- **字の項目は `_text_items` の1か所で作る**（text・subtitles の .srt / .vtt の行・karaoke の行
  （`_text_spec["cues"]`）・text_image・`obj.part(text=)`）。読み上げる字の印は `_text_spec["spoken"]`
  （subtitles・karaoke・narrate の字幕が作った後に置く。合成ソースの ID には入れない）と part の
  `spoken`。寸法は構築時の値だけを読み、`_get_media_dimensions` を呼ばない（cold / warm で食い違う）。
  項目は `_merged_text` で1回だけまとめ（`_merge_items`）、時刻の規則（`_audit_brief`・`_audit_unread`）が
  共用する。unread-too-fast の同時の組は、単独で出た項目を入れない（同じ字を二重に知らせない）。
  part の size の text-too-small（`_audit_part_sizes`）は text_image と同じ `_text_image_scale` の縦の倍率を
  掛ける（装飾の規則は当てない）。字の申告（`_text_image`）を持つ Object では、申告の `size_min` 以上の
  part は出さない（annotate の札のように同じ字が `_audit_text_images` と二重に出ないように）。
- **画面の矩形と動きの区間は時刻表から読む（M4）**: `audit_project` の頭で `_Timetable(project)` が
  `wheremap.build(project)` を1回呼ぶ（公開の `p.timetable()` は内部で dry_run するので呼ばない）。Object の行は
  名札の ID（`nametags.object_ids`）で引き、部品の行は `obj._parts` と同じ順。矩形は精度 q が exact で1つの箱に
  決まるもの（`_exact_rect`）だけ確定: `part(rect=…)` の部品の行の rect（rect の無い部品の行は Object の矩形
  なので使わない）と、text_image() の Object の行の rect（図（framekit.build。`obj.figure` を持つ）の字の申告には
  付けない。キャンバス全体は字の箱ではない）。確定した項目の size は画面の上の字の高さ（部品は
  写した矩形と元の矩形の高さの比、text_image は `_text_image_scale` の縦の倍率を掛ける）。**配置・寸法を
  点検の側で計算しない**（恒等の判定 `_identity_rect` は M4 で消した）。`_audit_rects` が text-outside-safe・
  text-crowded を、まとめる前の項目（`_merged_text` の1つ目）で見る。label-during-move（`_audit_moves`）は、
  読み上げない字（skim・spoken・推定の spoken・6 字未満を除く）の見え始めが、行の `moving` か、カメラつきの
  場面のメンバー（`_Timetable.scene_row`。画面に固定の物・drawtext 系・行の `screen` を除く）なら場面の `moves` の
  区間（コマ f / fps 秒）の両端から 0.1 秒以上内側にあれば1件。カメラのメンバーの text_image・part の
  text-too-small には場面で一番引いた倍率（`scenes[].zoom` の最小。`_camera_zoom`）を掛ける。時刻表は生成物を
  probe しないので cold / warm で同じ指摘になる。表は最初に行を引いたときに1回だけ作り（`_Timetable._load`。
  part・text_image の字・動きを見る項目・カメラのメンバーが無ければ作らない）、計算が失敗したら警告して空の表に
  する（矩形・動き・カメラの倍率の規則だけ飛ぶ。点検・strict のレンダを止めない）。layer-cache-uninspected は再生した Object の印
  `Object._cache_replay`（`layercache._load_cached_layer` が置くレイヤーのファイル名）を読む。

### pad でキャンバスを広げたら `pad_size` を更新する

overlay の中央配置は `(W-pad_size[0])/2` で計算される
（`filters/video.py` の `_plan_placement`）。キャンバスを広げる Effect が
`pad_size` を更新しないと配置がずれる。既存例は3つで、更新の仕方が違う:

| Effect | 更新の仕方 |
|---|---|
| `_fx_scale` | 初期設定（pad サイズを決める） |
| `drop_shadow` / `outline` | **加算**（既存の pad_size に足す） |
| `blur_background_fill` | **上書き**（キャンバス固定なので `(cw, ch)` を入れる） |

`rounded` は pad を出さないので `pad_size` を触らない（`format=rgba` + `geq` で
アルファを削るだけ）。**手本にしないこと。**
プラグインからは `ctx["expand_pad"](dw, dh)` / `ctx["set_pad"](w, h)` を使う。
コアの寸法変更 Effect の後の `scale` は入力寸法を `_FxCtx.current_dims` で追跡する（元の `base_dims` で計算しない）。
寸法変更後も FFmpeg 8 用の pad/copy を保ち、出力が変わる連鎖だけ鍵の版を更新する。

### その他

- **u 正規化**: エフェクト進行度は `clip((t-start)/dur, 0, 1)` で 0..1 に正規化する
  （`filters/video.py` の `_u_expr`。時間変数は通常フィルタ（scale / rotate / overlay 等）が
  小文字 `t`、geq / blend 等の framesync 系だけ大文字 `T`（小文字 `t` が未定義）で、
  プラグインの `ctx["u"]` / `ctx["u_T"]` がそれぞれに当たる。コア Effect もプラグインも
  この1関数から式を得るので、定義が乖離しない）。
- **音声側の u 正規化だけは `_u_expr` を通らない**（`filters/audio.py` が
  `clip(if(isnan(t),0,t)/{dur},0,1)` を直書きする。NaN の包みは §4.8）。adelay 前のオブジェクトローカル時間なので
  `start` を引かないのが正しいが、**定義箇所が2つある**ことは意識しておくこと。
- **u の式は `_UStr`（`expr.py`。str の派生）で渡す。** 秒で書く式（`elapsed()` / `remaining()` /
  `ramp()` / `keyframes_sec()`。ノードは `_TimeVar`）は u だけでは組めないので、`_UStr` が
  表示秒 `dur` と経過秒の式 `sec`（`clip(t-start,0,dur)`。u×dur へ戻さない）を一緒に運ぶ。
  `_u_expr` と音声側の直書きはどちらも `_UStr` を返す。**u の式を自前で組んで `to_ffmpeg` へ
  渡す箇所を足すときは `_UStr(式, dur)` に包むこと**（素の str だと秒のノードは記号
  `sec(…)` を返し、ffmpeg が Unknown function で止まる。黙って別の値にはならない）。
  数値評価（`eval_at`）は `_UValue(u, dur)` を渡す（scale の pad 見積もり・native fade の判定・
  morph の blend）。素の float だと秒のノードは ValueError。
- **終端 Effect が消費した数式も生成する。** `_ensure_formula_objects` は表示対象に加え
  morph / assemble / fly の画像依存をたどる（非表示でも生成責務は消えない）。
- **生成物の尺は `Object._generated_length`**（`media.py` の `_finalize_generated_object` が置く
  合成尺。`from_project` も設定する）。`length()` はこれがあれば生成物を probe しない: Plan pass では未生成で probe できず
  （`video_sequence(...).time()` が初回レンダで落ちていた）、Render pass では在るので、probe に
  頼ると cold / warm で尺が数 ms 食い違い Plan/Render の構造差になる。
  **source を差し替える処理はこの値も差し替えること**: `compute(duration=d)` は d へ
  （静止画なら None へ）置き直す。古い合成尺が残ると `length()` が黙って元の尺を返す。
  `video_sequence` が入れる `duration` は仮の値（`Object._duration_provisional`）で、
  `_fill_auto_durations` がレイヤー実行後に `length()` で1回だけ入れ直す（後から足した
  speed / trim / compute に追従。`time(d)` / `show(d)` / スライス / `* n` で明示したら外れる）。
- **`_resolve_obj_duration`**（`project.py`）は `obj.length()` ベース。
  trim / atempo を反映した加工後の尺を返す（チェックポイントのベイクと同一基準）。
  0 は返さない（`clip((t-start)/0,…)` のゼロ除算で ffmpeg が EINVAL になるため、
  fallback=5 へ落とす）。ただし fallback が使われるのは
  ①未生成の予定パス ②dry_run ③probe 成功だが尺 0/None ④image/text の4系統だけで、
  **非 dry_run で `length()` が例外を投げた場合は fallback へ落とさず RuntimeError**。
- **Expr パラメータは NaN / ±Infinity を構築時に拒否する**（`expr.py` の `Const`）。
  定数側の `validate._require_number` と同じ方針を Expr 経路にも通してある。
  弾かないと `nan` がフィルタ式に埋まり、ffmpeg が
  `A luminance or RGB expression is mandatory` のような原因の分からないエラーを返す。
- **素材参照は `asset()` / `here()` を使う**（`src/scriptvedit/assets.py`）。cwd 依存にしない。
  - `asset("images/bg.jpg")` の解決順は
    `<project>/assets/` → `<project>/assets/_imported/` →
    **共有素材ライブラリ**（環境変数 `SCRIPTVEDIT_ASSETS`。`os.pathsep` 区切りで複数可。Windows `;` / POSIX `:`）。
    共有ライブラリで見つかった素材は `assets/_imported/<relpath>` へ**コピーしてから**
    そのコピー先のパスを返す。同一 checkout は以後そのコピーだけで動くが、
    `_imported/` は通常 gitignore 対象なので fresh clone には共有ライブラリ設定か
    素材の別途持ち込みが必要。コピーは dry_run でも
    常に行う（戻り値が ffmpeg コマンドに埋まるため、dry_run と本レンダでパスが
    食い違うとスナップショットが壊れる）。キャッシュ鍵は内容ハッシュなので
    パスが変わっても再レンダは起きない。取り込み済みと共有ライブラリの内容が違う
    場合は警告して取り込み済みを優先（黙って上書きしない）。
    存在しなければ近い名前を提案して `FileNotFoundError`。
  - `<project>/assets` 自体の発見順は **cwd から上方向** → 実行中レイヤーファイルから
    上方向 → パッケージ位置から上方向（環境変数による上書きは無い）。
    **利用者プロジェクトの `assets/` が最優先**（順序を逆にすると editable install では
    リポジトリ同梱の assets/ が常に勝ち、利用者自身の assets/ が永久に無視される）。
    結果はキャッシュしない。
  - 新規プロジェクトは `python -m scriptvedit new <path> [--template explainer]` で
    雛形生成（`src/scriptvedit/scaffold.py`）。既定の minimal 雛形は生成直後に
    `python main.py` でレンダできる。explainer 雛形は `formula()` を使うので
    Playwright + Chromium が要る（`pip install "scriptvedit[web]" && playwright install chromium`）。
  - `here("scene.html")` … 実行中のレイヤーファイルと同じディレクトリ。
  - `p.layer("bg.py")` も cwd 非依存に解決される。

### 環境変数（全8つ。これ以外は無い）

| 変数 | 効果 |
|---|---|
| `SCRIPTVEDIT_ASSETS` | 共有素材ライブラリ（`os.pathsep` 区切りで複数可） |
| `SCRIPTVEDIT_FONT` | 既定フォントの上書き |
| `SCRIPTVEDIT_NO_PLUGINS` | `plugins/` の自動読込を無効化 |
| `SCRIPTVEDIT_TTS_BACKEND` | TTS バックエンドの明示指定 |
| `SCRIPTVEDIT_PARAM_*` | `p.param()` の値を環境から与える |
| `SCRIPTVEDIT_VERBOSE` | **ffmpeg コマンド全文を表示**（`project.py` の `_verbose`） |
| `SCRIPTVEDIT_REALRENDER` | 実レンダテストの有効化（`tests/conftest.py`） |
| `SCRIPTVEDIT_BLENDER` | Blender の実行ファイル（`blender()`・`puppet_clip()`。無ければ PATH の `blender`。指した先が無ければ PATH へ落ちず「無し」） |

`SCRIPTVEDIT_VERBOSE=1` はレンダの失敗を調べるとき真っ先に使う（FFmpegError の
メッセージ自身がこれを案内する）。**ただし印字されるのは実行「直前」の形**で、
`_run_ffmpeg` がこの後に `_normalize_ffmpeg_cmd`（`-hide_banner` 等の付与）と
`_externalize_long_filters`（4000字超を `-/filter_complex <一時ファイル>` へ差し替え）を
掛ける。実際に起動されたコマンドそのものは **`FFmpegError.cmd`** が保持している。

### 出力形式マトリクス（`_resolve_output_format` / `_encode_args`）

| kind | 拡張子 | alpha | 音声 | 並列レンダ |
|---|---|---|---|---|
| `h264` | .mp4 | 不可（指定すると ValueError） | あり | **可** |
| `webm` | .webm | 可 | あり | 不可 |
| `gif` | .gif | 不可 | なし | 不可 |
| `webp` | .webp | 可 | なし | 不可 |
| `pngseq` | `%0Nd.png` | **常に透過**（`alpha` 指定に関係なく背景は `black@0`。`background_color` は無視） | なし | 不可（単一パスへ確定できないので原子的出力もしない） |
| `storyboard` | .png | 不可 | なし | 不可（select フィルタで間引く） |

並列レンダの適用条件は「`kind == "h264"` かつ 非 alpha かつ 部分レンダなし かつ
フレーム数が十分」（`parallel.py`）。**`dry_run` では `parallel` は完全に無視される**ので、
並列レンダのコマンドはスナップショット（`tests/test_snapshot.py`）には出ない。代わりに
**並列レンダのコマンドの控え**（`tests/test_parallel_cmds.py`。§3）が、dry_run した後の
Project から組んだチャンク2つと音声レグのコマンドを `tests/snapshots/parallel/*.json` と
突き合わせて守る（空の `__cache__` と生成物を作った後の両方で。合成のループ・overlay の
組み立てに手を入れるときは、スナップショットとこの控えの両方がバイト一致のまま通ること）。

### 信頼境界（どこからが信頼できない入力か）

**レイヤー .py とプラグインは任意コード実行と等価。**

- `plugins/` は **import しただけで実行される**（cwd の `plugins/`、およびレイヤーファイルと
  同階層の `plugins/`）。他人のプロジェクトを clone して `from scriptvedit import *` した
  瞬間にそのコードが走る。無効化は `SCRIPTVEDIT_NO_PLUGINS`。
- レイヤー .py は `exec(compile(...))` される。
- したがって **scriptvedit は「自分が書いた（または信頼する）スクリプトを実行する道具」**であって、
  未知のプロジェクトを安全に開くサンドボックスではない。

一方、**素材やパラメータの側には防御がある**（壊さないこと）:
`diagram()` の SVG 属性 whitelist、web Object の `name` を単一ディレクトリ名成分に限る検査
（`__cache__/webclip/<name>_frames` を rmtree するため）、`cache --clear` / `--gc` の
`_guard_cache_dir`（パス要素に `__cache__` が無ければ ValueError）、
drawtext / subtitles のパス・文字列エスケープ（filtergraph インジェクション対策）。

## 6. 機能を追加するときの判断フロー

1. **まず `python -m scriptvedit describe` で既存機能を確認する。**
   40 の Effect と 101 の Expr が既にある。車輪の再発明を避ける。
2. **その動画プロジェクト固有の一発ネタ → `plugins/*.py` に `@effect_plugin`。**
   コアを汚さない。`plugins/` は自動読込され、`from scriptvedit import *` で使える。
   雛形は `describe` の `usage.plugin_template` にある。参考実装:
   `plugins/example_neon.py` / `example_scanline.py` / `example_photo_frame.py`。

   ```python
   from scriptvedit import effect_plugin

   @effect_plugin("my_glow", bakeable=True, category="視覚効果",
                  params={"radius": {"type": "number", "default": 10,
                                     "min": 0, "max": 200, "desc": "ぼかし半径"}})
   def build_my_glow(params, ctx):
       """自作グロー（この1行目が要約としてマニフェストに載る）"""
       return [f"gblur=sigma={params['radius']}"]
   ```

   `ctx` の実集合は18キー（正は `plugins.py` の `_plugin_ctx`）:
   `u` / `u_T` / `start` / `dur` / `fps` / `width` / `height` / `base_w` / `base_h` /
   `label` / `obj` / `effect` / `project` / `parse_color` / `escape_path` /
   `pad_size` / `expand_pad` / `set_pad`。ビルダーは ffmpeg フィルタ文字列の `list` を返す。

   **注意**: `ctx["pad_size"]` は ctx 構築時点のスナップショット。ビルダー内で
   `ctx["expand_pad"]()` / `ctx["set_pad"]()` を呼んでも `ctx["pad_size"]` は更新されない。
   更新後の値を前提にフィルタを組むプラグインは壊れる。
3. **汎用的な機能 → `src/scriptvedit/effects/` 等のコアへ。**
   映像 Effect の実処理は `filters/video.py` に `_fx_<名前>(e, eff_idx, ctx)` を
   足し、`_FX_BUILDERS` に登録する（`ctx` は `_FxCtx`: `filters` へ append し、
   キャンバスを広げるなら `ctx.pad_size` を更新する。プラグインと同じ契約）。
   フィルタ生成以外の段で処理する Effect は `_FX_HANDLED_ELSEWHERE`（overlay 合成 /
   前処理 / 終端フレーム生成など「他の段で処理される Effect」の全集合）へ入れる。
   **どちらの表にも無い名前は `ValueError`** になる（黙って捨てると、フィルタの
   出ない空コマンドがそのままスナップショットに焼かれ以後永久に緑になるため）。
   網羅性は `tests/test_fx_dispatch.py` が manifest の全 Effect を実構築した
   内部 Effect 名で検証する。
   必ず `tests/` にスナップショット + エラーケースを追加する:
   **レイヤーは `tests/layers/testNN_*.py`、プロジェクト定義は `tests/projects.py` の
   `_SPECS`（＝構成の単一の正）へ `ProjectSpec` を足す。**
   `test_snapshot.py` は `_SPECS` を parametrize するだけなので個別登録は要らない。
   エラーケースは `tests/test_errors.py` に `check_*` を書き、末尾の `ALL_TESTS` へ登録する
   （未登録はメタテストが落とす）。
   **ffmpeg のフィルタで描けない図（コマごとに Python で描く図解アニメ）は
   `framekit.build` の上に作る**（§5「図解アニメ」。鍵・dry_run・最後のコマの保持・
   金型テストを受け継ぐ）。テストは図ごとのファイル（`tests/test_fx_<名前>.py`。
   画素・決定性・鍵・エラーケース・金型）に置く。
4. **マニフェストへの掲載は自動。** 網羅性テストが載せ忘れを検出するので、
   `manifest.py` を手で書き足す必要は基本的にない。
   手書きが要るのは `**kwargs` 経由の引数・単位・choices・notes・constraints と、
   組み立て役を返すファクトリの登録（`_BUILDER_CLASSES`: factory 名 →「モジュール.クラス名」。
   登録したクラスの公開メソッドが factory の項の `methods` に載る。公開の `build()` を持つ
   クラスの登録漏れは `tests/test_api_surface.py` が落とす）だけで、
   それらの置き場は **`manifest_data.py`**（`manifest.py` ではない）。
   引数の名前・並びを変えたら `tests/snapshots/api_surface.txt` を作り直す（§3）。

## 7. コーディング規約

- **UTF-8 / CRLF**。
- **コメント・docstring・コミットメッセージは日本語。**
- コミットには `Co-Authored-By: Claude <noreply@anthropic.com>` 相当を含める。
- Expr の中で Python の `math.sin` 等を使わない。scriptvedit の `sin`/`cos`/`lerp`/`clip`
  （Expr を返す）を使う。
- **Expr は比較演算子・`%`・`//`・ビット演算を持たない。**
  `lt` / `gt` / `lte` / `gte` / `eq_` / `neq` / `mod` / `and_` / `or_` / `not_` / `if_` を使う
  （`u < 0.5` は TypeError。エラーメッセージが代替 API を案内する）。
- **名前の決まり**（新しく作る口と改名はこれに従う。describe の constraints
  `time_arg_names` / `zoom_land` / `rect_xyxy` と同じ内容。topic「命名」の制約は全体の
  describe と `--kind` に載り、1つの項を引く `--name` には付けない）:
  - 部品の中の秒: `at`＝出来事の始まり、`dur`＝出来事1つの長さ、`land`＝動きの終わり
    （`at` の代わりに書く。at = land − dur）、`until`＝出ている物・続く状態が終わる秒、
    `duration`＝Object・図の全体の尺。`t` は「t 秒の値を返す関数」の引数だけ
    （`figure.rect(r, t)`）。
  - 寄り・流しの着地（動きの終わりの秒）は `land=`（寄りの口で共通の名前。新しく作るカメラ・
    地図の `zoom` も同じ）。`chart.zoom` は `at` だけを受け、`land` を持たない（`annotate.zoom` は `land` を受ける）。
    `at` と `land` は片方でよい:
    `at` だけ → [at, at+dur]、`land` だけ → [land−dur, land]、両方 → dur = land − at
    （`dur` を既定以外で書いて食い違えば ValueError。land − dur が負でも ValueError）。
    規則は `validate._require_span(fn, at, land, dur, default_dur)` → (at, dur) の1か所に置く
    （両方 None は受けず、省いたときの扱いは呼ぶ側が決める）。
    寄りに `until=` は使わず、`early=`・`end=` という名前は作らない。
  - タイムラインの時刻は `start` / `end`（`render(start=, end=)` など）。
  - 図の中の `at` は秒の float だけを受ける（アンカー名などの後で解ける時刻は受けない）。
  - 新しく作る口は、的・対象の次の引数が `at`（位置でも渡せる）で、`land`・`dur`・`until` は
    keyword 専用。既存の図の引数の並びは動かさず、既存の図に足すメソッドもその図の並びに従う
    （slots・flow・`globe.turn` は時刻が先頭なので、slots に足すメソッドも `at` が先頭。
    annotate は2番目）。
  - 矩形の組は `(x0, y0, x1, y1)`。名前つきの `x / y / w / h`（`crop()`・`pad()`）はそのまま
    （例外だった `ken_burns` の `(x, y, w, h)` は scene M3 で消した）。
  - 図の出来事の時刻は `at`（annotate・glint・globe・flow_graph / flow_tree・slots・timeline・
    chart）、回す区間は `globe.spin(at, until, …)`、終端 Effect（morph_to・explode_to・
    assemble_from・fly_to）の時間指定は `at`・`dur`、`freeze_frame(at, dur)`。図の spec の中の
    キー（鍵に入る `"t"`・`"t0"` など）と Effect.params のキー（`delay`・`duration`）は書く名前と
    別に持つ（書く名前を変えても鍵が変わらない）。古い名前は必ずエラーで止める（受けて
    置き換える分岐は作らない。`**kwargs` で受ける口は未知のキーとして弾く）。

## 8. やってはいけないこと

- **勝手に `git push` しない。** push は明示的に指示されたときだけ行う。
- **差分を目視確認せずに `--snapshot-update` しない。**
- **後方互換のための互換シムを増やさない。** このプロジェクトは後方互換不要の方針。
  古い API を残すのではなく、呼び出し側を新しい形に直す。
- `p.objects.append()` でオブジェクトを手動追加しない（レイヤー再実行で消える）。
