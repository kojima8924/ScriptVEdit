# scriptvedit 開発方針（2026-12）

この文書は、次の開発の全体の方針である。仕様の一歩手前まで書く。
実装する人（別のモデルを含む）は、この README と、領域ごとの文書（`area_*.md`）だけを見て作る。

- 領域をまたぐ決まりは **この README の §5 が正**。領域の文書と食い違えば §5 に合わせる。
- 後方互換は守らない。唯一無二の機能と、道具としての進歩を優先する（§2）。
- 段（§4）ごとに実装・検証・コミットする（P0 の refactor M0 から入れている）。

## 1. 目指す所

**「語りに着地し、変わった所だけ作り直し、指した所がコードに届く」動画の道具にする。**

scriptvedit の動画は、コードから決まった手順で作られる。普通の動画編集ソフトには無いこの性質を、
次の5本の柱で使い切る。どれも、タイムラインを手で並べる道具にも、コードで動画を作る他のライブラリにも無い。

| 柱 | 何ができるようになるか | 領域の文書 |
|---|---|---|
| A. 語への着地（Cue） | 図の印・カメラの寄り・無音を「語りのこの語の 0.7 秒前」に置ける。語りの文を直すと、絵も寄りも無音も語に付いて動く | `area_base.md` |
| B. 構図全体のカメラ | 図・年表・スクリーンショットの組を1枚の画として寄る・流す・傾ける。中間ファイルを作らず、端数の画素で動き、字幕は書かなくても動かない | `area_scene.md` |
| C. 名札と時刻表 | 「何分何秒の、画面のどこに、コードのどの部品が映っているか」を、書き出す前の計画から JSON で出せる | `area_base.md`・`area_review.md` |
| D. 変わった所だけ書き出す | 場面ごとに内容の鍵を取り、変わった場面だけ書き出してつなぐ。make のように使える | `area_base.md` |
| E. 指して直すレビュー | スマホで動画を見ながらタップして指摘を書く。指摘は名札に付き、書き出し直しても迷子にならず、直す前と後を並べて見比べられる | `area_review.md` |

柱を支える追加は次のとおり。

| 追加 | 中身 | 領域の文書 |
|---|---|---|
| 資料の照らしと札 | annotate に、縁をぼかした照らし（楕円・帯）・ピント・札・モザイク・名前つきの矩形 | `area_doc.md` |
| 地図と立体 | 範囲を切った平面の地図（地域の塗り・経路・札・凡例・寄り）。地球 → 地図 → Blender で描いた立体の地域へ、同じ地点が同じ画素でつながる | `area_map.md` |
| 時間と数の小さな図 | 戻れる年の物差し、線が先で字が後に出る枠、対数の軸と「1,750億」の書式、ずらしの表 | `area_smallfigs.md` |
| 音 | 音量の谷（無音・段）をタイムラインと語の時刻で書く `mute`。BGM と語りを本レンダと同じ音声グラフで別々に測る点検 | `area_audio.md` |
| 点検 | 読み上げない字の速さ・短すぎる表示・画面の外・字どうしの近さを、書き出す前に時刻と名札つきで指摘 | `area_audit.md` |
| 整地 | Object の初期化を1か所へ、図の時刻の引数を `at` へ、別名を消す、並列レンダのコマンドを控えで守る | `area_refactor.md` |

## 2. 原則

1. **後方互換より進歩。** 古い API を残すための受け口は作らない。古い書き方は必ずエラーで止める（黙って別の絵にしない）。変えたものは `CHANGES.md` の表に、入れた段で足す。
2. **API は小さく保つ。** 引数や図の種類を足す前に、既存の部品の組み合わせで書けないかを確かめる。作らないものを文書に書く。
3. **本体は汎用の道具。** AI が無くても使える。利用側のシリーズ名・題材、個人のパスは、コード・文書・コミットに書かない。
4. **CLAUDE.md の約束を守る。** dry_run はキャッシュの状態に依らない（cold / warm 一致）。同一出力なら同一鍵。鍵に生のパスを混ぜない。キャッシュは原子的に書く。描き方を変えたら版定数を上げて金型を作り直す。FFmpeg 8 の手当て（§4）を外さない。SCC を増やさない。検査系は本体の規則を再実装しない。
5. **足した機能は、使わない限り何も変えない。** 既存のスナップショット・鍵・金型は、その機能を使わないプロジェクトでは1件も変わらない。変わるなら、その段の文書に理由と範囲を書く。
6. **見える到達点で区切る。** どの段も、終わったら見本の動画かコマンドの出力で確かめられる。
7. **同梱する素材は自作が原則。** 外のデータは同梱せず、取ってくる道具と出典の控えを用意する（例外は §8 で決める）。

## 3. 新しい言葉

| 言葉 | 意味 |
|---|---|
| Cue | 後で解ける時刻。「Object・語り・場面・アンカーの頭（終わり）から何秒」。`say.at("語")`・`obj.start`・`cue("名前")`。`Cue ± 秒` は Cue、同じ持ち主・同じ端の `Cue − Cue` は秒 |
| 名札（tag） | Object・場面に付ける安定した ID。文脈（場面と `with tag()` の入れ子）＋葉。アンカー名を兼ねる。どの鍵にも入らない |
| 部品（part） | 1本の動画になった物（絵の列・図）の中の要素の申告。名前・矩形・見えている秒・字。点検・当たり判定・時刻表が同じ表を読む |
| 場面（scene） | 複数の Object をまとめる単位。カメラを持てる。段階的な書き出しの区切りになる |
| world | 場面の Object を並べる平面。カメラはその一部を画面へ映す。既定は画面と同じ大きさ |
| 時刻表（timetable） | `p.timetable()` が返す JSON。Object・部品・場面・語・区間の「いつ・どこ・どの名札」 |
| 区間（segment） | 段階的な書き出しの単位。場面の頭で切る。内容の鍵が同じなら作り直さない |
| mute | 音量の谷を書く AudioEffect。区間の間は無音（か指定の dB）まで下がりきっている |
| 実測の点検 | `p.audit(source="out.mp4")`。書き出した後に測る点検（まず音） |
| review.json | レビューのコメントと版の控え。mp4 の横に置く |
| track | Blender が書き出す「3D の点が各コマで画面のどこに来るか」の表。札が読んで追従する |

## 4. 全体の段

P0 から順に進める。P0〜P5 が「機能の見直しと追加」（P5 は立体）、P6 が「スマホ連携の編集」である。
段の中の M は領域の文書の §8 の番号で、1つの M が1つのコミットになる大きさである。

| 段 | 中身 | 大きさ | 終わったら見えるもの |
|---|---|---|---|
| **P0 整地** | refactor M0（物差しと名前の決まり）・M1（`Object._bare`）・M2（図の時刻を `at` へ・framekit の小物）・M3（別名を消す） | 小×4 | 出力は1画素も変わらない。describe に図のメソッドが載る。並列レンダのコマンドが控えで守られる |
| **P1 時刻と名前の土台** | base M1（Cue）→ M2（名札と part）→ M3（名前の整理）。audit M1（指摘の形と設定）。audio M0（末尾が欠ける件の再現）・M1（`mute`） | 中×3、小×3 | 印が語に着き、語りの文を直すと付いて動く短い動画。章の終わりで曲が消え、無音の後に次の章の音が入る |
| **P2 カメラと資料** | scene M1（world・`zoom`・字幕の固定）・M2（Cue への着地）。doc M1（札）・M2（照らしと隠し）・M3（ぼかし）。audit M2（読み上げない字の速さ）・M3（画面の外・字の近さ） | 大×1、中×5、小×1 | 年表とスクリーンショットの組を止め → 寄り → 引き、字幕は動かない動画。行だけ残して暗くし札を添えた資料。速すぎる注記を書き出す前に止める |
| **P3 図** | smallfigs M1（年の物差し）・M2（枠）・M3（対数の軸）。map M1・M2（平面の地図、地球 → 地図）。scene M3（`screen(on=)`・ken_burns を消す）・M6（傾き）。doc M4（傾けて訳・ピント送りの見本） | 中×7、小×2 | 年が戻ると印も戻る物差し。県の塗りが広がり経路と札が出る地図。原文に線を引いてから傾けて訳を出す場面 |
| **P4 見える化と作り直し** | review W（`p.timetable()`）。audit M4。base M4（段階的な書き出し）。scene M4。refactor M4 → audio M3（音の実測）・M4 | 大×1、中×4、小×3 | 時刻表の JSON。場面を1つ直すと、その区間だけ書き出される。語りの下で BGM が何 dB 下かの報告 |
| **P5 立体** | map M3（Blender の実測）・M4（`blender()`）・M5（`labels()`）・M6（地形）・M7（建物）。scene M5（`follow`） | 中×6、小×1 | 地球 → 地図 → 実在の山へ回り込み、札が山頂に付く。線の先端を追う寄り |
| **P6 スマホ連携** | review R0（実機の関門）・R1（画面と束）・R2（版の見比べ）・R3（当たりの候補）・R4（外部の指摘の取り込み）・R5（AI への口） | 中×2、小×4 | スマホでタップして指摘を書き、○✕ を付け、直した後に前後を並べて見る |

前提の関係（主なもの）:

- P1 の Cue は、カメラの着地（P2）・`mute`（P1）・annotate の語への着地（P2）の前提。
- P1 の名札と part は、点検の指摘の `ref`（P2）・時刻表（P4）・レビュー（P6）の前提。
- P2 のカメラ M1 が「配置の計画」と「合成のループ」を1つにまとめる（§5 の T7・T8・T24）。時刻表（P4）はそれを読む。
- P4 の段階的な書き出しは、レビューの「変わった所だけ書き出し直す」（P6）の前提。
- P5 は Blender の導入（利用者の操作）が前提。最初の段（map M3）で、1コマの秒数と背景モードで動く描画エンジンを実測してから先へ進む。Blender を別プロセスで呼ぶ切り絵の `puppet_clip()`（`blender.py`）は既にあり、`blender()` はその起動の部分を使い回す（重なりと食い違いは area_map.md の §12）。
- P6（レビュー）は P5 の立体に依らない。前提は P1 の名札・P2 のカメラ・P4 の時刻表と段階的な書き出しだけである。

利用側の動画プロジェクトは、段が1つ終わるごとに、自前で持っている仕組みを本体のものへ載せ替えられる（§9）。

## 5. 領域をまたぐ取り決め（これが正）

領域の文書は、ここの番号（T1〜T30）を引く。

### T1 時刻の引数の名前
- 部品の中の秒: `at`＝出来事の始まり、`dur`＝出来事1つの長さ、`land`＝動きの終わり、`until`＝出ている物・続く状態が終わる秒、`duration`＝Object・図の全体の尺。`t` は「t 秒の値を返す関数」の引数だけ。
- 寄り・流しの着地は `land=`（カメラの `sc.zoom`・annotate の zoom・地図の zoom で共通）。`early=`・`end=` という名前は作らない。細部は T19。
- タイムラインの時刻は `start` / `end`（`mute(start, end)`・`render(start=)`）。

### T2 Cue
- タイムライン上の口（`@`・`until`・`pause.until`・`p.marker`・`anchor(名前, at=)`・カメラの `at` / `land`・`mute` の `start` / `end`）は、数値・アンカー名・Cue を受ける。
- 図の中の秒（annotate・地図・timeline・chart・labels などの `at=`）は float だけ。語へは `Cue − Cue` で渡す。図に Cue の受け口は作らない。
- 絶対秒へ解く関数は `timeline.py` に1つだけ（T28）。領域ごとの解決関数や、時刻のタプルは作らない。
- `mute` は Cue の後に入れ、最初から3つの形を受ける。

### T3 名札
- `obj.tag(名前, **info)`: 明示の葉は同じ文脈で一意（重複は ValueError）。アンカー `ID.start` / `ID.end` を兼ねる。`with tag(名前, **info):` は文脈。
- 場面は1クラス: `scene(名前, duration=None, *, size=None, info=None)`。duration 省略は終わりをコマの格子へ詰める。
- `time(name=)`・`scene:名前`・`until` の `offset` は、base M3（名前の整理）でやめる。

### T4 部品の定義は1つ
`obj.part(name, rect=None, *, at=None, until=None, text=None, size=None, spoken=None, skim=False, **info)`
- rect は Object の元の画素 `(x0, y0, x1, y1)`。at・until は Object の頭からの秒。ID は `<Object の ID>:<name>`。
- 図からは `fk.build(parts=[同じ形の dict, …])`（T21）。複数形の `parts([...])` や `start=` / `end=` / `span=` の形は作らない。

### T5 「どこに何が映っているか」の書き出しは1つ
公開名は `p.timetable(path=None)`（形式名 `scriptvedit.timetable/1`）。計算は新しい `wheremap.py`。入れる段は review の W。点検・レビュー・カメラは、矩形と動きの区間をここからだけ読む。列は T23。

### T6 生成物の寸法
`Object._generated_dims`（偶数へ切り上げた後の実寸）。`stillseq._finalize_hold_object`・`textimage.py`・`media._finalize_generated_object` が置く。最初に置く段は scene M1（T30）。

### T7 配置の計画は1つ
`filters/video.py::_build_move_exprs` を「配置の計画（数値）」と「式（文字列）」に分けるのは1回だけ。カメラ M1 が行い、時刻表と点検 M4 が同じ計画を読む（名前は T24）。分けた後もスナップショットはバイト一致。

### T8 合成のループ
`compose.py` は作らない。カメラ M1 が `filters/video.py` に `_build_overlay_chain` を作り、本レンダ・並列チャンク・レイヤーキャッシュの3経路が通る。ラベル名と setpts の順は変えない（P0 の並列レンダの控えが見張る）。

### T9 傾きはカメラが持つ
annotate に傾きは作らない。`perspective_warp` に時間の式も通さない。カメラの `zoom` に `tilt=(yaw, pitch)` を足す（scene M6）。ピント送りは、annotate の `focus(blur=)`（紙の面でぼかす）とカメラの傾きの組み合わせで作る。

### T10 字の申告
`fk.text_meta` は残す。字の表示秒を点検に乗せたい図だけ `fk.build(parts=[…])`。`fk.text_part`・`motion=` は作らない。カメラの動きの区間は時刻表の `scenes[].moves` から読む。`label-during-move` は点検 M4。

### T11 framekit の共有部品
`fk.sec`・`fk.dur(…, zero=False)`・`fk.renderer_draw`・`fk.plate`（T20）・`fk.blur`・`fk.place_callouts`・`fk.cut_path`。新しい生成物の Object 化は `stillseq._finalize_hold_object(…, hit=None, extra_cmds=None)`。`fk.at_sec`・`fk.dur_sec`・`fk.callout`・`fk.label_plate`・`cache._artifact_action` という名前は使わない。

### T12 カメラの API の名前
`sc.zoom(target, at=None, *, land=None, dur=1.0, easing=…, margin=0)`・`sc.screen(obj, on=None, anchor="center")`・（後の段で）`sc.follow(...)`。`sc.look`・`sc.box`・`sc.pin` は無い。的は `None`／world の矩形／メンバー／`(メンバー, その px の矩形)`。

### T13 refactor の段の番号
M0 物差しと名前の決まり／M1 `Object._bare`／M2 図の時刻の口を `at` へ＋framekit の小物／M3 別名を消す／M4 音声グラフを `audiograph.py` へ。

### T14 dry_run の収集経路と命中の扱い
新しい収集経路（段階的な書き出しの区間・blender）は番号でなく名前で呼ぶ。命中で mtime を更新する処理は `cache._touch_hit`（T28）。

### T15 指摘（audit）の形
`{severity, code, message}` に、あるものだけ `start`・`end`・`ref`（名札の ID）・`part`・`rect`・`data`。`configure(audit={"levels": …})` は全 code に効く。書き出した後の実測は `p.audit(source=)` の入口1つ（音の領域が作る）。

### T16 壊す互換
§7 の表のとおり実施する。

### T17 全体の段
§4 の表のとおり。P1 の中の順は base M1（Cue）→ M2（名札と part）→ M3（名前の整理）→ audit M1、audio M0・M1。

### T18 文書の言葉
利用側のシリーズ名・番組名・放送局名・題材、個人のパスを書かない。

### T19 at・land・dur の決め方
- `at` だけ → [at, at+dur]。`land` だけ → [land−dur, land]。両方 → dur = land − at（`dur` を既定以外で書いて食い違えば ValueError）。
- 規則は `validate.py` の1関数（`_require_span(fn, at, land, dur, default_dur)` → (at, dur)。作る段は refactor M2）。annotate の zoom・地図の zoom が呼ぶ。カメラは Cue を秒に解いた後で同じ関数を当てる。
- `at` と `land` の両方を省いたときの扱いは呼ぶ側が決める（annotate・地図は 0 秒、カメラは直前の動きの終わり）。`_require_span` は両方 None を受けない。
- 新しく作る口の時刻は「的・対象の次の引数が `at`（位置でも可）、`land`・`dur`・`until` は keyword 専用」。既存の図に足すメソッドは、その図の並びに従う（slots は `at` が先頭）。
- 地図の下地の引数は `basemap=`（寄りの `land=` と紛れないように）。

### T20 fk.plate は1つ
- 作る段は refactor M2（chart の今の値の札の作りを、画素を変えずに公開する）。
- `fk.plate(fn, content, *, fill=None, width=None, **fmt)` → Sprite。`fill=None` は framekit の定数 `_PLATE`（今の chart の板と同じ値）。`width=` は板の幅を固定して字を中央に置く。太さの既定は付けない。

### T21 fk.build(parts=) を入れる段
base M2。点検 M2 は読む側。

### T22 音の鳴っている区間
`filters/audio.py::_sounding_intervals`（audio M1 が audit.py から別名なしで移す）。

### T23 時刻表の列
- 最上位: `format`・`source`（width・height・fps・frames・window）・`objects`・`scenes`・`cues`・`markers`・`segments`（`[{f0, f1, id}]`）。
- objects の行: id・auto・sig・scene・`screen`（場面の中で画面に固定なら true）・site・info・kind・z・f0・f1・`rect`（{q, keys}）・`moving`・`sound`・`parts`（`[{id, name, f0, f1, rect, text, size, spoken, skim, info}]`）。
- scenes の行: id・info・f0・f1・world・`zoom`（[最小, 最大] の倍率）・`moves`（`[[f0, f1], …]`）。
- `segments` は、段階的な書き出し（base M4）が入るまでは空のリスト。

### T24 配置の計画の名前
`filters/video.py::_plan_placement(obj, canvas)` が `_Placement` を返す。数値は `_Placement.xy_at(t)`、箱は `_Placement.box_at(t)`。

### T25 chart の series(tag=) の改名
名札の `obj.tag()` と紛れるので `series(readout=)` に改名する（refactor M2。鍵の中のキーは据え置き）。

### T26 Cue の持ち主
語りの `say.start`・`say.end`・`say.at(…)` の持ち主は、どれも `say.audio`。引き算が秒になるのは、同じ持ち主・同じ端の Cue どうし（`say.start` と `say.at(…)` は同じ端）。端が違えば ValueError（尺は `X.duration` で取る）。

### T27 場面の一覧とメンバーの印
base M1 が `proj._scenes`（Scene の一覧）、base M2 が `obj._scope`（文脈の列）と `obj._scene`（一番内側の Scene か None）を置く。カメラはこれを読む。

### T28 他の領域が呼ぶ名前
`timeline._abs_seconds(project, value)`・`timeline._require_when(fn, name, value)`・`cache._touch_hit(*paths)`（作るのは base M4）。カメラの数値（場面の頭からの秒）は、カメラの側で場面の頭を足してから渡す。

### T29 追従（scene M5 follow）の口
chart に `figure.head(t)` → (x, y) を足す（smallfigs M3。timeline の `figure.cursor(t)` と同じ形）。`sc.follow(member, fn, …)` の fn は「t → メンバーの px の (x, y)」。Blender の track は受けない。折れ線の式の部品を葉へ出すのは scene M5。

### T30 その他
- 動く間の札: annotate の札は消さずに矩形を追い、地図の札は zoom の間は字を消す（図ごとの決まり）。
- 段階的な書き出しで、最後のコマを保持中の図が場面の境目をまたぐときは、静止画と同じに区間へ切り詰める（base M4）。
- `Object._generated_dims` は `_init_fields` に足す（クラス属性にはしない）。
- refactor M3 で `morph._resolve_method` を消すとき、`audit.py` の呼び出しも直す。
- `stills()` の署名は `stills(items, *, total=None, size=None, fps=None)`。例はこれに合わせる。
- `_finalize_hold_object` に `hit=`・`extra_cmds=` を足すのは map M4。

## 6. 進め方

### 6.1 1つの段（M）の回し方
1. **読む**: この README、その領域の文書、関わる CLAUDE.md の節。
2. **作る**: 領域の文書の §4（中の作り）と §3（ふるまい）のとおり。迷ったら API を小さい側に倒す。
3. **確かめる**: 領域の文書の §7（受け入れ条件）を全部。加えて下の「どの段にも課す検査」。
4. **見る**: 見本の動画を書き出し、コマを抜いて目で確かめる（図・カメラ・地図・資料の段）。
5. **文書を合わせる**: README・CLAUDE.md・describe（`manifest_data.py`）・`CHANGES.md` を同じコミットで直す。
6. **1つの M ＝ 1つのコミット**。push は指示があったときだけ。

### 6.2 どの段にも課す検査
- `pytest tests/test_snapshot.py tests/test_parallel_cmds.py tests/test_fx_dispatch.py` が update なしで通る（その段が変えると決めたものを除く。変える差分は目で見てから更新する）。
- `pytest tests -k golden` が update なしで通る。`pytest tests/test_framekit.py tests/test_fx_*.py --figure-hash=<path>` の JSON（描いた全コマの sha256）が、その段が触らない図では前後で同じ（同じ PC で比べる）。
- `scripts/check_unused_imports.py`・`scripts/check_import_cycles.py`（SCC の上限 7。葉のモジュールの検査を含む）が通る。
- dry_run の出力が、cold・warm・実レンダの後で同じ（新しい生成物を足した段は、専用のテストで固定する）。
- 足した機能を使わないプロジェクトの `render_key()` が、段の前後で同じ。
- 段の終わりに `pytest tests/` の全件と `--realrender` の選抜。
- 新しい `pytest.skip` の理由には、CI の許可リストの語（ffmpeg・フォント・Pillow・VOICEVOX・Blender など）を入れる。

### 6.3 実装と検証の分け方
- 実装する役と、検証する役を分ける。検証する役は、実装した役の報告を信じず、受け入れ条件を自分で走らせる。
- 検証で特に見る点: 同一出力なら同一鍵か。cold / warm で食い違わないか。スナップショットの差分は意図したものだけか。FFmpeg 8 の手当てを外していないか。
- 並行して動かす役には「git stash / checkout / restore / reset をしない」と必ず伝える。

## 7. 壊す互換（まとめ）

細部は各領域の文書の §6 にある。入れた段で `CHANGES.md` に足す。

| 変える前 | 変えた後 | 段 |
|---|---|---|
| annotate・glint・globe・flow・slots の時刻 `t` | `at` | P0 |
| `globe.spin(t0, t1, …)` | `spin(at, until, …)` | P0 |
| chart の `series(tag=)`（今の値の札） | `series(readout=)` | P0 |
| 終端 Effect の `delay`・`duration`、`freeze_frame(at, duration)` | `at`・`dur` | P0 |
| Effect `zoom`（scale の別名）、`clamp`、wipe の `top` / `bottom`、blend_mode の `add` / `plus` | 削除（`scale`・`clip`・`up` / `down`・`addition`） | P0 |
| morph_to の method の自動切り替え | 削除（`method=` を書く） | P0 |
| `audio_sources` の無い古いレイヤーキャッシュの救済 | 削除（古いもの（陳腐）として扱う。auto は実行し直し、use は警告。作り直すのは make） | P0 |
| `time(name="x")` | `obj.tag("x").time(…)` | P1 |
| アンカー `scene:名前`・`scene:名前.end` | `名前.start`・`名前.end` | P1 |
| `until`・`pause.until` の `offset` | `until(cue(名前) + 秒)` | P1 |
| marker の未定義の名前の ValueError | RuntimeError（アンカーの解決と同じ） | P1 |
| annotate の `dim(r, amount=x)` | `focus(r, dim=x)` | P2 |
| `ken_burns` | 削除（場面のカメラで書く: `sc.zoom((obj, 矩形1), dur=0)` → `sc.zoom((obj, 矩形2), at=0, dur=…)`。矩形は `(x0, y0, x1, y1)`。カットの直後に同じコマから動ける。実施済み） | P3（scene M3） |
| blend のキャンバスの尺 | 窓の終わりまで（スナップショットを直す） | P4 |
| `normalize_audio` の `mode="dynamic"`・`lra` | 削除（測定 → 一定の増幅だけ。`mode` も引数ごと消した。実施済み） | P4（audio M4） |
| 新しい warning（読み上げない字が速い・画面の外・字が近い） | strict で止まる。`configure(audit={"levels": …})` で下げられる | P2 |

## 8. 決めたことと、決めてもらうこと

### 8.1 方針として決めた（推奨どおり。異論があれば変える）
- 明示の名札は同じ文脈で一意とし、アンカー名を兼ねる。
- world の既定は画面と同じ大きさ。1.5 倍を超えて寄る場面だけ `size=` を大きくする。
- 傾きはカメラが持つ（annotate に持たせると、動く間の中間ファイルが 10 秒で約 0.5GB になる）。
- 線の先端を追う寄りは、カメラの `follow`（P5）で作る。chart だけの専用の寄りは作らない。
- 判（傾いた判・縞の札）は、専用の部品を作らず `framed_text` と `rotate`、annotate の札の `look="stripe"` で作る。見本で足りなければ考え直す。
- 既存の図の時刻は「名前だけ `at` に変え、位置は今のまま」。
- chart の `series(tag=)` は、名札の `tag()` と紛れるので `series(readout=)` に改名する。
- 札の板（`fk.plate`）の既定の見た目は、今の chart の今の値の札と同じにする（太字の既定は付けない）。
- 新しい warning（読み上げない字の速さ・画面の外・字の近さ）は既定で warning。
- 音の実測のしきい値は初期値（語りと BGM の差 6 dB・LRA 10 LU）で入れ、完成した動画を測ってから確定する。
- レビューの配り方は、素の http を tailnet の IP に bind する（HTTPS の証明書は公開ログに機械名が載るので使わない。音声入力はキーボードの機能を使う）。プロキシ越し・公開の経路からの接続は断る。
- 公開済みの動画は、レビューの「送る」で止める（コメントは残る）。
- DOM から矩形を取る道具、PIL の描画を包んで字の箱を集める道具は、今は本体に入れない。

### 8.2 ユーザが決めたこと（2026-12-10）
1. **立体（Blender）はスマホ連携の前に作る。** 段は P5（立体）→ P6（スマホ連携）。Blender の導入と、描画の実測（1コマの秒数・背景モードで動く描画エンジン）を P5 の最初に行う。
2. **段階的な書き出しを本体に入れる。** `render(incremental=True)`（P4。base M4）。
3. **Natural Earth の 1:50m（陸と国境）を同梱する。** 同梱の素材・データの例外は「1:110m の陸」と「1:50m の陸と国境」の2つになる（どちらもパブリックドメイン。出典・利用条件・元データの SHA-256 を `NOTICE.md` と PNG / データの中に控える。作り直しの道具を `scripts/` に置く）。CLAUDE.md §5 の「唯一の例外」の記述は map M1 で直す。

### 8.3 見本を見てから決めるもの
年号の札は「西暦に下線」と `wipe` で足りるか、カメラの傾きの画角（30°）と上限（45°）。`framed_text` の既定の形は smallfigs M2 の見本で長方形（`'box'`）に、`Slots.rotate`（ずらしの表）は smallfigs M4 の見本で作らないことに決めた（area_smallfigs.md §10。ずらしは既存の slots で書く）。

## 9. 利用側の動画プロジェクトの載せ替え

利用側は、本体に無かった仕組みを自前で持っている。段が進むごとに、次のように本体へ載せ替えられる。
載せ替えは利用側の作業で、この方針の受け入れ条件には入れない。

| 利用側が自前で持つもの | 本体のもの | 使える段 |
|---|---|---|
| 語に合わせる合図（語の時刻を引いて秒へ直す） | Cue（`say.at("語")`） | P1 |
| BGM の断片と音量の折れ線 | 曲ごとに1 Object ＋ `loop(crossfade=)` ＋ `mute` | P1 |
| 読み上げない字の速さの検査 | `obj.part(..., text=)` の申告と `p.audit()` | P2 |
| スクリーンショットの演出の部品 | annotate（札・照らし・隠す） | P2 |
| 時刻表の書き出し | `p.timetable()` | P4 |
| 章の中の群分け・鍵・古さの判定 | `scene` ＋ `render(incremental=True)` | P4 |

台本の記法、ページの概念、語りのエンジンの選び方、見た目、公開済みの動画の守りは、利用側に残す。

## 10. やらないこと

- 記録映像の質感（粒子・色あせ）、字幕ファイルの書き出し、写真を層に分ける汎用の 2.5D、AI 生成の注記の自動重ね。
- 音の J カット・L カットの糖衣（`@ (cue − 秒)` で書ける）、無音の自動挿入、BGM を声の下へ自動でそろえる機能。
- OCR、指摘の自動の直し、本体からの AI の呼び出し、ネイティブのスマホアプリ。
- 壁の色の推定（立体の建物は、実データの色か、図解の約束の色だけで塗る）。
- 回転するカメラ、視差、寄り先の自動選び、場面への任意の Effect。

## 11. 領域の文書

| 文書 | 領域 |
|---|---|
| `area_refactor.md` | 整地と、壊してよい互換の整理 |
| `area_base.md` | 語への着地（Cue）・名札と部品・段階的な書き出し |
| `area_scene.md` | 場面とカメラ |
| `area_doc.md` | 資料の照らしと札（annotate の拡張） |
| `area_smallfigs.md` | 時間と数の小さな図 |
| `area_map.md` | 地図（平面）と Blender 連携の立体の地域 |
| `area_audio.md` | 音 |
| `area_audit.md` | 点検 |
| `area_review.md` | スマホ連携の編集（レビュー） |

各文書の節は共通である: §1 ねらい、§2 書き方、§3 ふるまいの決まり、§4 中の作り、§5 鍵・dry_run・キャッシュ・版定数、§6 壊す互換、§7 テストと受け入れ条件、§8 段階、§9 やらないこと・後回し・決めてもらうこと、§10 採らなかった案、§11 他の領域との取り決め。

## 付録: 機能の候補の出どころ

- 放送のドキュメンタリー 10 本の作りを、コマと音の実測で検証した（利用側の研究メモ）。当たったのは「構図全体のカメラ（止め → 動き → 止め、語への着地）」と「資料の見せ方（行の帯以外を暗くして札を置く、原文に線を引いてから傾けて訳を出す、ピントを送る）」。地図は歴史の題材で主役になり、年号の札は時代を進める手段として使われていた。曲は「山を合わせる」より「止めて、無音の中で結論を言う」形が主だった。記録映像に質感を後から足す番組と、字幕ファイルを付ける番組は無かった。
- 利用側の2つの連作のレビューで繰り返し出た指摘（年が戻ると迷う、桁の大きさが伝わらない、短い注記が読めない、BGM が鳴りっぱなし）。
- 「地球から地域へ寄り、建物を含む地形を立体で見せたい」「スマホで見ながら指して直したい」という利用者の希望。
