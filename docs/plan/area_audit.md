# 領域の方針: 読みやすさと見やすさの点検（p.audit の拡張）
全体の方針は README.md、領域をまたぐ決まりは README.md の §5 が正。

T の番号は裁定の番号（T1〜T30。README §5 と同じ）。

## 1. ねらい
**結論**: p.audit を「字の項目（文・見える区間・あれば矩形）」を読む点検にし、「読み上げない字の速さ」を汎用の規則として入れる。指摘に時刻と名札を付ける。部品の申告 `obj.part()` と時刻表はこの領域では定義せず、読む側に立つ（T4・T5）。書き出した後の実測の入口 `p.audit(source=)` は音の領域が作る（T15）。
- 新しい所: 自分で描いた全面の絵（stills / frames）の中の字も part の申告で点検に乗り、札1枚ごとに「何分何秒・どの字・何字/秒」を決定的に言える。指摘はレビューのコメントと同じ鍵（名札の ID・部品名・秒）を持つ。
- 利用者: 「20字の注記が 1.8 秒で消える」を、書き出す前に strict が止める。

## 2. 書き方
```python
page = stills(items).tag("図の列")
page.part("注", (1200, 980, 1860, 1030), at=8.0, until=12.5,
          text="出典: 統計年報", size=30, skim=True)   # 流し読みでよい字
page.part("字幕", (260, 900, 1660, 980), at=8.0, until=15.5,
          text="字幕の文。", size=56, spoken=True)      # 読み上げる字
p.configure(audit={"unread_cps": 8, "levels": {"text-too-brief": "off"}})
findings = p.audit(quiet=True)   # 各件に start・end・ref・part・data
```
図を作る側（任意。T10。口は base M2 が足す。T21）: `fk.build(..., parts=[dict(name="札1", at=2, until=6, text="…", size=32)])`。`fk.text_meta` は今のまま。

## 3. ふるまいの決まり
**字の項目**（文・字の高さ・タイムラインの区間・読み上げるか・skim・持ち主・あれば画面の矩形）の出どころ:
1. `text()`: 文は `_text_spec["content"]`、区間は Object の区間。typewriter・counter・progress_bar は外す。
2. `karaoke()` は行ごと（構築時に控える `(t0, t1, 文)`）、`subtitles()` は .srt / .vtt の時刻行ごと。外から渡した .ass と読めないファイルは項目にしない（「読み上げる字がある」印だけ残る）。
3. `text_image()`: `_text_image["content"]` と `size_min`、Object の区間。
4. `obj._parts` の `text` を持つ行（T4）。区間は at〜until（省略は全区間。フェードは引かない）。字の高さは `size` に `_text_image_scale(obj)` の縦の倍率を掛ける。

- 図（`_figure_draw` を持つ Object）の `text_meta` は今どおり大きさ・装飾の規則だけ。項目になるのは `parts=` の字だけ。
- 区間は解決済みの `start_time` と `_resolve_obj_duration`。`_has_time_shift` の Object の part、from_project・web の中、再生したレイヤーキャッシュの中は見ない（判定不能は報告しない）。
- **画面の矩形**（M3）: 「`_generated_dims`（T6）が画面と同じで、配置・寸法の op が無い Object」の part だけ確定。ほかは不明で、矩形の規則を出さない。
- **読み上げる字**: `spoken=True`、narrate の字幕、subtitles、karaoke。`spoken=None` は、見えている間に重なる読み上げる字をつないだ文との一致度（`difflib.SequenceMatcher(autojunk=False)` の3字以上の一致ブロックの和 ÷ 自分の字数）が 0.5 以上なら読み上げる字（**指摘を減らす向きだけ**）。
- **字数**: Unicode 区分 Z・P・C を除き、ASCII の英数字は 0.5 字。除いた後が同じ文の項目は1つにし、見えている秒は区間の和（2コマ以下の切れ目はつなぐ）。6字未満は時刻の規則（速さ・最短・動きの途中）から外す。
- **行を足す字**: 前方一致する短い項目が、長い項目の出る2コマ前まで見えていれば、読み始めを短い方の出た時へ早め、一番長い姿で1件にする。
- **同時に出る字**: 見え始めの差 0.5 秒以内の項目（skim を除く）を、消えるのが早い順に足し、「k 番目までの字数の和 ÷ k 番目の見えている秒」の最大を見る（2つ以上のとき）。

| code | 条件（既定） | 重さ | 段 |
|---|---|---|---|
| unread-too-fast | 読み上げない字が 20 字以上で 8 字/秒超（単独・同時） | warning（skim は info） | M2 |
| text-too-brief | 読み上げない字（skim を除く）が 1.0 秒未満 | info | M1 |
| text-outside-safe | 確定の矩形が画面の外 / 各辺 2.5% の内側から出る | warning / info | M3 |
| text-crowded | 確定の矩形どうしが 0.3 秒以上同時に見え、あき < max(12px×高さ/1080, 0.5×小さい方の size)。重なりも | warning（差 1px 以内は info） | M3 |
| layer-cache-uninspected | 再生したレイヤーキャッシュがある（レイヤーごとに1件） | info | M3 |
| label-during-move | 読み上げない字（skim を除く）が、動きの途中に出る | info | M4 |

- 数は利用側の検査で実績のある値（最短の 1.0 秒だけ仮）。
- unread-too-fast の warning は、`spoken=False` の項目か、読み上げる字が1つ以上ある Project だけ。ほかは info（字幕を `text()` で出し声を別に置いた動画を止めない）。
- text-crowded は、両方が読み上げる字の組と、同じ `block`（part の info）の組を比べない。
- **label-during-move**（T10）: 項目の見え始めが、①持ち主の Object の行の `moving`、②持ち主が場面のメンバー（`obj._scene`。T27）ならその場面の `scenes[].moves`、のどれかの区間の内側（両端から 0.1 秒以上）にあれば1件。画面に固定の物（drawtext 系など）にカメラの動きは当てない。図の中だけの動きは見ない。`data` に動きの区間と出た秒。
- **M4 の矩形**: 恒等の判定をやめ、時刻表の行の精度が exact のものだけ `parts[].rect`（text_image は行の rect）を確定の矩形にする。カメラのメンバーの字の大きさには、場面で一番引いた倍率（`scenes[].zoom` の最小。T23）を掛ける。
- 既存の規則は変えない。part の size にも text-too-small を当てる（装飾の規則は当てない）。
- `configure(audit=)`: キーは `levels`（code → 'warning' / 'info' / 'off'。全 code に効く。T15）・`unread_cps`（8）・`unread_min_chars`（20）・`min_show`（1.0）・`text_gap`（12）。呼ぶたびにキーごとに足し込み、`audit=None` で既定へ戻す。不明なキー・code、正の有限数でない値は ValueError。
- **指摘の形**（T15）: `{severity, code, message}` に、あるものだけ `start`・`end`（タイムラインの秒）、`ref`（名札の ID。base の名札の段より前は付けない）、`part`（部品名）、`rect`（画面の px）、`data`（字数・秒・字/秒・基準）。Object に付く既存の指摘にも `start`・`end`・`ref` を足す。
- 表示は `⚠ [code] 03:12.4–03:14.0 文`。message は今どおり表示名で始まる（明示の名札があればその ID。自動の `種類#n` は `ref` にだけ入れる）。strict の一覧も同じ形。

## 4. 中の作り
- `audit.py`
  - `_finding(severity, code, message, **extra)`。`_obj_extra(project, obj)` が `start`・`end`・`ref` を作る。
  - `_CODES`（code → 既定の重さの表。全領域の code を載せる）。`_DEFAULT_RULES`（数の既定。音の領域もここへ足す）。`_rules(project)` は既定に `project._audit_rules` を重ねる。
  - `_text_items(project, objects)`: 項目を作る唯一の場所。`_read_cues(path)`: .srt / .vtt の時刻行（`時:分:秒[,.]ミリ -->`）と続く行を読む（`<…>`・`{…}` を除く。失敗は空）。
  - `_audit_brief`（M1）・`_audit_unread`（M2）・`_audit_rects`（M3。矩形は M4 から時刻表の `_exact_rect`）・`_audit_moves`（M4）。
  - `audit_project` の末尾で `levels` を当てる（'off' は除く。実測の指摘も通る）。入口（`p.audit()`・strict・レンダ後の要約）は変えない。`format_finding(f)`（1行）を `format_report` と strict の2か所が使う。
- `project.py`・`state.py`: `_CONFIGURE_KEYS` に `audit`。値は `project._audit_rules`。
- `text.py`・`audio.py`: subtitles・karaoke・narrate の字幕に、作った後で `_text_spec["spoken"] = True`。karaoke は `_text_spec["cues"]` に行を控える。どちらも合成ソースの ID に入れない。
- `framekit.py`（base M2 が足す。T21。点検は読むだけ）: `build(parts=None)` は Object を作った後に `obj.part(**d)` を順に呼ぶだけ（dry_run でも呼ぶ。params に入れない）。
- `layercache.py` `_load_cached_layer`: 再生した Object に印 `_cache_replay`。
- M4: `wheremap.build(project)`（時刻表の行を作る自由関数）を、解決済みの Project に対して `audit_project` の頭で1回呼ぶ。公開の `p.timetable()`（内部で dry_run する）は呼ばない。`_identity_rect` は消し、配置は自分で計算しない（位置が要れば `_Placement.xy_at` / `box_at`。T5・T7・T24）。
- `manifest_data.py`・README・`CHANGES.md`: code の表と `configure(audit=)`。

## 5. 鍵・dry_run・キャッシュ・版定数
- **鍵に入れない**: part・`spoken`・`cues`・audit の設定は絵に効かない。チェックポイント・stills / frames の鍵・from_project の署名・render_key は変わらない（テストで固定）。版定数・金型・スナップショットは動かず、新しい生成物も収集経路も無い。
- **cold / warm・入口の一致**: 寸法は構築時の値（`_generated_dims`・`_text_image["width"]`）だけ。`_get_media_dimensions` を呼ばない（dry_run では生成物が None、実レンダの後は probe が効き、入口で指摘が食い違う）。字幕ファイルは素材で、キャッシュの有無に依らない。
- **手組みの Object**: 新しい属性は refactor M1 の `Object._init_fields` に足す。
- **検査系は再実装しない**: 区間は解決済みの値、矩形は時刻表（M4。M3 の恒等の判定は消した）だけ。SCC は増えない。

## 6. 壊す互換
- やめる API は無い。指摘の表示に時刻が付く。
- **新しい warning**（P2）: unread-too-fast・text-outside-safe（画面の外）・text-crowded。strict の利用側は直すか `levels` で下げる。

## 7. テストと受け入れ条件
README §6.2 の検査に加えて:
- 既存のテストで直すのは `format_report` の文だけ。
- tests/test_audit_readability.py: 規則ごとに「出る・出ない・境目」（20 字・8 字/秒ちょうどは出ない）。英数字 0.5 字。行を足す3段で1件。同時の2項目で1件。一致度 0.5 の境目。読み上げる字の無い Project と skim は info。.srt と karaoke の行が読み上げる字の相手になる。壊れた .srt で落ちない。
- 矩形（M3）: 画面と同じ寸法の stills の part で safe・crowded が出る。`move`・`scale` つき、寸法の違う stills では出ない。
- `levels` の 'off'・格上げが既存の code にも効く。出した code が全部 `_CODES` にある。指摘に start・end・ref・data。
- cold・warm・実レンダ後の `p.audit()` と strict の指摘が一致（layer-cache-uninspected を除く）。
- part・`configure(audit=)` の有無で dry_run の出力と render_key が同じ。`fk.build(parts=)` の有無で図の鍵が同じ。
- 項目 2000 個で `audit_project` が 10 秒以内。
- M4: 恒等の場合の指摘が M3 と同じ。定数の move・scale つきの stills の part で safe・crowded が出て、動く Object では出ない。label-during-move は、式の move の中ほどで出る part に出て、端から 0.1 秒未満・動きの後・字幕・skim には出ない。カメラの zoom の途中に出るメンバーの part に出る。
- エラーは `check_audit_configure_*`（tests/test_errors.py）。

## 8. 段階
- **M1（小。P1）**: 指摘の形、`_CODES`、`configure(audit=)`、`_text_items`（text 系・字幕・text_image）、text-too-brief、spoken の印。他の領域を待たない（P0 の後）。
  - 実装で決めた細部: base M2 が先に入ったので、`_parts` の字の項目と `ref`（`nametags.object_ids`）も M1 で入れた（M2 は unread-too-fast と part の size の text-too-small）。`configure(audit=)` のキーは規則を入れた段が足す（M1 は `levels`・`min_show`。`unread_cps` などは M2 まで不明なキー）。まとめた項目の skim は全員が skim のときだけ、spoken の推定の分母は区分 Z・P・C を除いた字の数。
- **M2（中。P2）**: unread-too-fast・part の size の text-too-small（`_parts` の字の項目と `ref` は M1 で入った。`fk.build(parts=)` の字は `obj.part()` を通るので同じ項目に流れる）。**base の名札と part（M2）の後**。
  - cold・warm・実レンダ後の `p.audit()` の指摘（code・start・end・ref）の一致は、M1 では `stills()` の生成物を含む Project で確かめた（`tests/test_audit_readability.py` の `test_findings_same_cold_warm_and_after_render`）。compute など他の生成物へ広げるのは M2。
  - 実装で決めた細部（M2）: `configure(audit=)` に `unread_cps`（8）・`unread_min_chars`（20）を足した（`text_gap` は M3 まで不明なキー）。項目は `_merged_text` で1回まとめ、text-too-brief と共用する。単独は「6 字以上・読み上げる字でも推定で読み上げる字でもない」項目の字数 ÷ 見えている秒（区間の和を総尺で切る。skim も見て info）。同時の組は、skim と**単独で出た項目を除いた**項目で、各項目の見え始めから 0.5 秒以内に出る項目を組にし、組の中で最大の字/秒の k の先頭 k 個を1件にする（別の見え始めから同じ組・その部分の組になれば出さない）。「ちょうどは出ない」の比べは `字数 − cps × 秒 > 1e-6`。組の指摘は見え始めの一番早い項目の Object に付け、`start` は組の最初の見え始め、`end` は k 番目の消える秒、`data` に `count`・`texts`。重さは skim を含めば info、spoken=False の項目か読み上げる字のある Project なら warning。part の size の text-too-small は size を持つ part 全部（text の有無は問わない）に、映像を消した Object・web の Object を除いて当てる。ただし字の申告（`_text_image`。text_image と `fk.text_meta` の図）を持つ Object では、size が申告の `size_min` 以上の part は出さない（annotate の札は `text_meta` と `label1`… の part の両方に申告されるので、同じ字が2回出ていた。`size_min` より小さい part だけ部品の指摘になる）。同時の組は互いの部分でなければ別に出る（見え始めが鎖のようにつながる A・B・C では {A,B} と {B,C} が別の指摘になり、B の字は両方に数えうる。組から項目を外すと {B,C} だけが速い場合を見落とすため）。既存の `tests/test_audit.py` の `test_text_overflow_warns` は 30 字を 2 秒出していて 15 字/秒の unread-too-fast（info）が正しく出るので、尺を 4 秒（7.5 字/秒）に直した（text-overflow だけを見るテストのため）。cold・warm・実レンダ後の一致は compute・stills・text を含む Project で確かめた（`test_findings_same_cold_warm_and_after_render_with_compute`）。
- **M3（中。P2）**: 恒等の矩形・text-outside-safe・text-crowded・layer-cache-uninspected。**scene M1 の後**（`_generated_dims` を置くのは scene M1。点検は読むだけ。T6・T30）。
  - 実装で決めた細部（M3）: 「配置・寸法の op が無い」は許す op の表で決めた（`_identity_rect`。Transform は blur・eq、Effect は色・不透明度・時間・合成の仕方だけを変える `_IDENTITY_EFFECTS`。ほかの op・プラグインが1つでもあれば不明。焼いた op は `_pre_checkpoint_ops`。中心が同じでも `move` は不明）。カメラつきの場面のメンバー（画面に固定の物を除く）・web・映像を消した Object も不明。寸法は `_generated_dims` だけを読み、素材の画像（`Object(画像)`）は画面と同じ寸法でも不明（probe しない）。矩形の規則は字（text）のある part だけで、まとめる前の項目（`_merged_text` は M3 から (項目, まとめた項目, 読み上げる字があるか) を返す）を見る。あきは軸ごとの離れの大きい方（`_rect_gap`。斜めに離れた2つは遠い方の軸。負なら重なり、0 は接する＝あき 0）。「0.3 秒以上同時」は2つの見えている区間の共通部分の和で、ちょうど 0.3 秒は出る。「両方が読み上げる字」は part の `spoken=True` どうし（推定はしない）。block は part の info の `block` だけ（`with tag` の info は見ない）。text-crowded の指摘は見え始めの早い方の Object・部品に付け、`start`・`end` は同時に見える区間、`data` に `gap`・`min_gap`・`overlap`・`seconds`・`parts`・`rects`。text-outside-safe の `data` に `rect`・`screen`・`safe`。`configure(audit=)` に `text_gap`（12）を足した。layer-cache-uninspected は再生した Object の印 `Object._cache_replay`（レイヤーのファイル名。`_init_fields` に足し、`_load_cached_layer` が置く）をレイヤーごとに1件、`data` は `layer`（ファイル名の basename）。
- **M4（小。P4）**: 時刻表（review W）の後。矩形を時刻表から読む・label-during-move・カメラの倍率。**実装済み**。
  - 実装で決めた細部（M4）: 時刻表は `audit_project` の頭の `_Timetable(project)` が `wheremap.build` で1回作り、Object の行は名札の ID（`nametags.object_ids`）で引く（部品の行は `obj._parts` と同じ順）。確定の矩形は精度 exact で keys が1つの箱に決まるもの（`_exact_rect`）だけで、値は時刻表の小数1桁の px（overlay の偶数への丸めも入る。M3 の恒等の場合は同じ値）。`rect` の無い part の行（Object の矩形）は字の箱ではないので使わない。text_image() の項目にも Object の行の矩形が付く（指摘の文は部品名なし）。図（framekit.build。`fk.text_meta` の字の申告で、`obj.figure` を持つ）の項目には付けない（キャンバス全体は字の箱ではなく、画面より大きい図や札の部品と重なって誤った text-outside-safe・text-crowded が出た）。時刻表は最初に行を引いたときに1回だけ作り（`_Timetable._load`。字の矩形・動き・カメラの倍率を見る項目が無ければ作らない。レンダの後の要約でも毎回点検するため）、計算が失敗したら警告して空の表にする（その3つの規則だけ飛ぶ。`wheremap.layer_where` と同じく、出力に効かない検査で点検・strict のレンダを止めない）。確定した項目の size（あきの下限に使う）は画面の上の字の高さ（部品は写した矩形と元の矩形の高さの比、text_image は `_text_image_scale` の縦の倍率）。label-during-move はまとめる前の項目で見る（6 字未満・skim・spoken=True・推定の spoken を除く）。見え始めは項目の最初の区間の始まりの秒、動きの区間はコマ [f0, f1] を f / fps 秒にし、`f0/fps + 0.1 ≤ 見え始め ≤ f1/fps − 0.1`（0.1 ちょうどは出る）。`moving` は矩形が変わるコマの区間なので、1コマの動きが 0.1px の丸めや偶数への丸めの内なら、そのコマは動きに入らない。①行の `moving`（カメラのメンバーはカメラの動きも入る）と②カメラつきの場面（`_camera_scene_of`）の `moves` を見る（メンバーの判定は `_camera_scene_of`・`_is_screen_fixed`・drawtext 系・行の `screen`）。`data` は `at`（出た秒）・`move`（秒の区間）・`frames`・`by`（'move' / 'camera'）。カメラの倍率は camera-upscale と別で、text_image と part の text-too-small だけに掛ける（drawtext 系は画面に固定）。文に「場面で一番引いたカメラの倍率 z を掛けた大きさ」を足す。review W の所見「`wheremap._Inner` が `_fx_scale`・`_fx_outline`・`_fx_drop_shadow` を写している」は、引数の既定値と drop_shadow の広げ方を `filters/video.py` の `_scale_value`・`_outline_width`・`_drop_shadow_extent` へ出して共用した（フィルタの文字列は同じ）。scale の偶数への切り捨てと outline の広げ方は ffmpeg の式なので、`_Inner` の Python の写しと docstring の注記を残した。
- 利用側（README §9）: 全面の絵を組む所で字の箱を `part()` で渡す（字幕は `spoken=True`、出典・一時停止のページは `skim=True`）。

## 9. やらないこと・後回し・決めてもらうこと
- **やらない**: OCR、自動の直し、動画を見る AI の呼び出し、読み上げる字の速さの検査。
- **後回し**: mp4 のコマで測る明るさの比（映像の実測。T15）。変化の間隔・同時に動く数。語りの鳴っている秒との突き合わせ。図の札の一斉の part 化。フェードを引くこと。CLI。
- **決めてもらうこと**: 無い（新しい warning の既定・字の箱を集める道具は README §8.1 で決定済み）。

## 10. 採らなかった案と理由（短く）
- PIL の描画を包んで字の箱を集める道具: Pillow の差し替えは版に弱い。申告の形が先。
- 読み上げる字を推定しない: 指摘を減らす向きにだけ残した（相手は字幕の表示文で、読みの辞書に依らない）。
- drawtext の近似の矩形: 幅の推定が粗く誤報になる。矩形は確定のものだけ。
- あきの規則を全部: 札と塊づくりは描き方に依る。対の規則だけ。
- 語りの時刻で負荷を測る: 基準の根拠が無い。
- 図の字の申告を `text_part`・`motion=` に替える: T10 で取り下げ。

## 11. 他の領域との取り決め（裁定の番号を引く）と、未解決
**取り決め**
- T4・T21: `part()`・`_parts`・`fk.build(parts=)` は base M2（名札と part）が定義し、点検は読むだけ。
- T5・T7: 矩形と動きの区間は時刻表からだけ読む。M3 の恒等の判定は M4 で消す。T6・T30: 寸法は `_generated_dims`（scene M1 が置く）。T24: 配置の数値は `_Placement`。
- T23: 時刻表の列（`parts[]`・`moving`・`scenes[].zoom`・`scenes[].moves`）。T27: メンバーの判定は `obj._scene`。
- T22: 音の鳴っている区間は `filters/audio.py::_sounding_intervals`（audio M1 が移す）。
- T10: `text_meta` は残る。カメラ領域の code は `camera-upscale` だけ。
- T15: 任意のキーは `start`・`end`・`ref`・`part`・`rect`・`data`。音の実測の値も `data` の中。code を足す領域は `_CODES` と manifest の表に足す。
- review: 指摘の取り込みの秒 → コマ、px → 比は review 側。

- base: `_parts` の行は T4 の引数名そのままの dict で、型の検証は `part()` が行う（area_base.md §11）。
- review: `wheremap.build(project)` は、解決済みの Project なら dry_run の外でも同じ値を返す（area_review.md §5）。
- scene: `scenes[].moves` は `[[f0, f1], …]`。画面に固定の物は、objects の行の `screen` が true（T23）。
- 音の M3 が、`configure(audit=)` のキーに `bgm_under_voice`（6）・`lra_max`（10）を足す。

**未解決**: 無し。
