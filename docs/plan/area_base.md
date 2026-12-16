# 領域の方針: 土台: 語への着地（Cue）・名札と部品・段階的な書き出し
全体の方針は README.md、領域をまたぐ決まりは README.md の §5 が正。

## 1. ねらい
結論: 足す公開名は `cue()`（値の型 Cue）・`tag`・`part`・`render(incremental=True)`。時刻表はレビューの領域の W が作り、ここは名札・語・区間の列を決める。
- **Cue** =「Object・語り・場面・アンカーの頭（終わり）から何秒」という、後で解ける時刻。配置・カメラの着地・無音が同じ値を受け、語りの文を直すと全部が付いて動く。
- **名札** = Object の `文脈/葉` の ID・作った行・info。アンカー名を兼ね、レビュー・点検・時刻表が同じ ID を引く。**part** は列・図の中の要素の申告。
- **incremental** = 場面ごとに鍵を取り、変わった場面だけ書き出してつなぐ。

## 2. 書き方
```python
with scene("sales", info={"src": "s.md:120"}):
    say = narrate("売上は三年で十二倍になった。", backend="voicevox")
    t0, w = say.start - 1.0, say.at("十二倍")  # どちらも Cue
    doc = annotate(asset("report.png"))
    doc.zoom(R, land=w - t0 - 0.7, dur=2.5)  # Cue − Cue = 秒。語の 0.7 秒前に着地
    (doc.build().tag("report") @ t0).until(say.end + 0.8)
    anchor("十二倍", at=w)  # 他のレイヤーへ
bgm2 @ (cue("sales.start") - 0.8)  # 別レイヤー
col = stills(items, total=T).tag("図の列")
col.part("1-03/表", (120, 200, 900, 640), at=col.starts[3], until=col.starts[4])
p.render("out.mp4", incremental=True)
```

## 3. ふるまいの決まり
**Cue（M1）**
- 作り方: `X.start`・`X.end`・`X.at(秒)`（X は Object・Narration・Scene。Narration の Cue の持ち主は `say.audio`、T26）、`say.at("語", nth=0)`、`cue("アンカー名")`。別のレイヤーへは名前（`anchor(名前, at=cue)`）でだけ渡る。
- `Cue ± 秒 → Cue`。`Cue − Cue → float` は同じ持ち主・同じ端だけ（違えば ValueError。`X.duration` を案内）。`float(cue)`・比較は TypeError。
- 受ける口は T2 の一覧と `show_until`（数値・アンカー名・Cue）。図の中の秒（図の `at=`・`sfx(at=)`）は float だけ。
- 解くのは `timeline._abs_seconds` だけ。未定義（近い名前の候補つき）・0 秒より前・循環は RuntimeError、型違いは TypeError。例外は `pause.until` の目標で、カーソルより前（0 秒より前を含む）なら間を空けないだけ（前からの決まり。M3 で offset を `cue(名前) + 秒` に直しても挙動を変えない）。循環の検査は名前（`@ '名前'`・`cue()`・`anchor(名前, at=)`・名札・場面）の先の定義までたどる。
- `say.at("語")` は `say.audio.at(tts_marks(同じ引数).time_of("語"))` の糖衣（自前の合成音声は後者）。narrate に `backend="voicevox"` を明示したときだけ（自動選択はエンジンの有無で変わる）。時間を変える AudioEffect・スライスつきの音声は、解くときに ValueError。精度 approx の語は audit の info `cue-approx`。

**名前の整理（M3）**
- 消すものと置き換えは §6。
- `scene(名前, duration=None, …)`: 省略は、場面の終わり（順次カーソル）を µs へ丸め、次のコマの格子へ切り上げた所まで詰める。明示の duration と場面の頭は動かさない。他のレイヤーは場面のアンカーで合わせる。
- M3 で決めた細部: 場面の ID は Scene を作ったときの文脈＋名前（`with tag('t'):` の中の場面 u は `t/u.start`）で、`__enter__` が名札と同じ表（`_register_tag_id`。別のレイヤーの同名も ValueError）に載せる。省略の詰めは fps を `_fps_fraction` で読み、カーソルを格子の秒そのものにそろえる（µs へは四捨五入で丸める）。古い `scene:名前` は解かず、未定義のアンカーの RuntimeError に今の名前の候補を付けるだけ（`_anchor_hint`。until の未定義の検査も同じ）。until の秒はどの書き方でも 0.0 を足した float（前の `until("a.end", 1)` の int だけが変わる）。

**名札と part（M2）**
- ID = 文脈（scene と `with tag(名前, **info):` の入れ子を `/` でつなぐ）＋葉。`obj.tag(名前, **info)` の葉は同じ文脈で一意（重複は ValueError）で、アンカー `ID.start`・`ID.end` になる。葉は `/`・`:` を含まない空でない str。
- 名札の無い Object の葉は自動の `種類#n`（種類は図なら framekit の kind、ほかは media_type。n は同じ文脈・種類で作った順）。**手掛かりで、正ではない**。行の `auto` と内容の署名 `sig` で、明示の ID → 文脈＋種類＋sig → 時刻 の順に照合する。M2 で決めた細部: n は 1 から数え、明示の名札の Object も番号を1つ使う（名乗らないだけ。名札を付け足してもほかの自動の ID は動かない）。レイヤーをまたいで同じ文脈なら続けて数える。自動の ID が明示の名札と同じになるときだけ、その文脈・種類の数より後ろの番号を使う。控えの無い古いメタのレイヤーは数に入らない（後ろの自動の ID がずれる）。種類は作ったときの media_type を `obj._kind` に控える（チェックポイント・web の差し替えで変えない。図は build が kind に置く）。1つの Object に名札は1つ（別の名前への付け替えは ValueError、同じ名前は info を足すだけ）。`with tag` の文脈はアンカーを張らない。場面の名前は名札の葉と同じ規則で検証する（M3 で名札と同じ名前空間に入れ、重複も検査する）。audio_sequence に消費された音声の名札のアンカーは連結の中の位置（Cue の `y.start` / `y.end` と同じ）。ほかに消費された Object の名札は時刻が決まらず、参照すると原因を言う RuntimeError。
- site（利用者のコードの行。レイヤーのフォルダからの相対、外なら basename）は自動。info は JSON にできる値で、外の文脈から継ぎ、内側が勝つ。`tag` / `with tag` / `part` の info はキーを平らに渡す（キー `info` は ValueError。`info={…}` と書くと入れ子になって読む側に届かない）。
- `obj.part(…)` の署名は T4。同じ Object を返し、表 `obj._parts` に控える。rect の None は全面／時刻だけ、at・until（見えている秒）の省略は全区間。字の引数の意味は点検の領域が決める。ValueError: name が空・`:` を含む・同じ Object で重複、rect の右下が左上以下、at < 0、until ≤ at、text が str でない（型違い（数でない座標・秒・size、bool でない spoken・skim）は TypeError）。`fk.build(parts=)` もこの段が入れ、`obj.part()` へ渡すだけ。
- 時刻表の列（T5。ここが決める分）: objects の行 = `id`・`auto`・`sig`・`scene`・`site`・`info`・`kind`・`z`（0 が一番下）・`f0` / `f1`（映る最初と最後のコマ。enable と同じ丸め）・`parts`（`{id, name, f0, f1, rect, text, size, spoken, skim, info}`）。最上位 = `scenes`（`{id, f0, f1, info}`。world・zoom・moves は場面の領域）・`cues`（`{ref, word, nth, f, precision}`）・`markers`（`{f, label}`）・`segments`（`{f0, f1, id}`。id は区間の鍵。M4 までは空）。

**incremental（M4）**
- 区切り = 全レイヤーの場面の頭を最も近いコマへ丸めた所。30 コマ未満の区間は前へ足す。
- 区間には、そこに映る Object を全部入れる（境目の1枚も）。原点 = 区間の頭と、時間に依る Object の開始の、早い方をコマへ切り下げた所。
- 区間へ切り詰める物: ①op が定数だけの静止画。②`stills()` の列（項目の時刻表 `obj.starts` を区間で切り出した列に差し替える。章を通した列でも、直した区間しか鍵が変わらない）。③最後のコマを保持中（区間の頭が開始＋`_generated_length` 以降）で op が定数だけの stills / frames の生成物（静止画として扱う）。
- 総尺が式に入る Object（progress_bar・duration 未確定）があれば全体を1区間（audit の info `segment-whole`）。カメラつきの場面も場面の頭で切る（scene M4 で入れた。区間の中の場面の頭のコマを原点ぶんずらし、カメラの式はその区間に映るコマで選ばれる動きだけ。細部は area_scene.md §14 の M4）。
- 上流の尺で後ろの鍵が変わらない条件は、場面の頭が格子に乗り、またぐ動く Object が無いこと。外れると audit の info `scene-off-grid`・`segment-straddler`。
- h264 の .mp4・非 alpha だけ。`start` / `end`・`video_segments`・`parallel` と併用不可。音声は全編1本の音声レグ。1本レンダとの差: 可逆の符号化（x264 `-qp 0`）なら画素まで同じ。非可逆（既定の h264）は区間ごとの符号化の誤差だけ違い、コマ数・pts・音声の PCM は同じ。
- M4 で決めた細部: 場面の頭は `_tpad_first_frame`（tpad・enable・時刻表の場面の f0 と同じ丸め）でコマへ。キャッシュ再生したレイヤーの場面はメタの控えの f0。30 コマ未満の区間は前へ足し、最初の区間だけは次へ足す。原点の「切り下げ」は、開始が格子から 1µs 以内ならそのコマ（`time()` の足し算の端数 2.0333333333333 を 60 コマへ切り下げない）。subtitles / karaoke は字幕のファイルの時刻を入力の pts と比べるので開始を 0 とみなす（原点 0）。「op が定数だけ」は、Transform の値が定数で Effect が `move`・`blend_mode` の定数だけ（焼ける Effect は焼くと動画になるので、焼く前の点検と焼いた後の書き出しで結論が変わらない）。切り詰めた写しは開始を区間に映る最初のコマちょうど、尺を最後のコマの半コマ先まで（閉区間の enable が最後のコマを含み次を含まない）。③の「静止画として扱う」は、最後のコマだけの qtrle の .mov（`frames/` の下。保持の対象）を作って①と同じに切り詰める。②③は生成物の fps が Project の fps と同じときだけ。区間の同時書き出しはしない（§9）ので `-threads` は付けず、鍵からも除く。時刻表の segments はいつも計画から埋める（`render(incremental=True)` を使うかに依らない）。点検の3つは場面のある Project だけ。非可逆の符号化の誤差は1本レンダ自身の非可逆と可逆の差と同じ大きさ（最大は数十階調、平均は 1 階調未満）。場面の終わりまで出る物は境目の1枚で次の区間にも入る（中身を直すと次の区間も、時間に依る物なら前の場面の尺でも次の区間も書き出し直す。境目の1枚だけを静止画に焼いても生成物の鍵が元の指定で変わるので直らず、文書に書くだけにした）。鍵は実レンダでも dry_run の規則（生成物の寸法は不明扱い）で取る。命中した区間に映る物のチェックポイントは実行も touch もしない（`cache='make'` のレイヤーの物と、音声レグが外れたときの音声つきの物は実行する。音声レグと linear の測定は映像入力の添字を保つためにチェックポイントを `-i` に入れる）。§6 の blend のキャンバスの尺は「表示の窓の終わり（表示の終わり＋2コマ。`_visible_window` と同じ余白）」（尺の未確定は総尺のまま）。

## 4. 中の作り
- `context.py`: 文脈のスタック（import は足さない。場面の領域と共用）。レイヤーと from_project の子の実行の頭で退避して空にする。
- `timeline.py`:
  - `Cue(owner, edge, offset)`（owner は Object かアンカー名。Scene は名前で持つ）・`cue()`・`tag()`。`Cue._sig()`＝`__repr__` は `<名札の ID／アンカー名／#作った順>.<端>±<offset 小数6桁>`（アドレスを出さず、Effect の params の中でも Plan / Render の比較を通る）。アンカー名の Cue は点の時刻なので端を付けず `<アンカー名>±<offset>`（`q2.end` のように名前が端を含む）。M1 の `#n` は「レイヤーの1回の実行の中で Cue の持ち主になった順」。
  - offset の既定は int の 0。`@`・`anchor(名前, at=)` の秒の型は `_placement_value`（数値とずらしのある Cue は float、名前とずらしの無い Cue は値そのまま）、until は Cue にも offset（既定 0.0）を足す。同じ時刻を名前・Cue で書いて同じコマンドにするため（同一出力なら同一鍵）。
  - `_abs_seconds(project, v, *, what="時刻", partial=False)`: 数値はそのまま、名前は `project._anchors`、Cue は持ち主の端＋offset。`_resolve_anchors` は `partial=True`（未確定は None。前の値を据え置く）、収束後の読み手（marker・カメラ・mute）は `partial=False`。受け口の検証は `_require_when(fn, name, v)`（数値は 0 以上の有限、名前は空でない str）。
  - `Scene` は duration 省略・`start` / `end` / `at`・`info=`（M2）。`__enter__` が `proj._scenes` に登録する（T27）。`__exit__` は例外でも文脈を戻す。`_AnchorMarker` に `at`。`_ScenePad` は目標が None なら格子へ詰める。
- `objects.py`: 属性 `_tag`・`_scope`（文脈の列）・`_scene`（一番内側の Scene か None。T27）・`_info`・`_site`・`_parts`・`_serial`（M2。`_init_fields` に足し、`__init__` が文脈のスタックから置く。`_serial` は Project へ登録するときの連番。`_bare` の一時 Object には振らない）。M2 で `_kind`（自動の葉の種類。作ったときの media_type、図は kind）も足した（チェックポイント・web の差し替えの後も自動の葉を変えないため）。`_fixed_start` は Cue も持ち、`_until_anchor`・`_until_offset` は1つの `_until` にする。
- `audio.py`: `Narration` に枠 `_tts`（文・明示の backend・引数）。`audio_sequence` は消費した音声に、字幕と同じ値（連結の Object と頭からの秒）を Cue 専用の控え `_sequence_slot` に置く（`_abs_seconds` と循環の検出だけがたどる）。配置の控え `_timeline_owner` には置かない（消費した音声を `time()`・`@` でタイムラインへ戻したとき、戻した位置に置くため。戻したら `_ensure_registered` が外す）。
- `project.py`: `_resolve_anchors` の `@`・until・`_AnchorMarker` と `chapters._resolve_marker_time` を `_abs_seconds` に通す。`_detect_start_after_cycles` に「`@ Cue` の持ち主」の辺。`_layer_structure_signature` は `_until` を `_sig()` で比べる。
- 新 `nametags.py`（M2。project を第1引数の自由関数。SCC の外）: `rows(project)` が名札の行を返す。sig = `_sig_key([種類, 素材の _src_signature（text 系は合成 source）, op の _op_fingerprint_str])`。焼く前の値（`_audio_source`・`_pre_checkpoint_ops`。web は `_web_source`）を使う。op の params の中の Object（duck_under の相手）・入れ子の Expr・アドレス入りの repr の値だけは「種類:素材の署名」・`to_ffmpeg('u')` に替えて渡す（`_op_sig`。鍵の関数は変えない。組むたび・置き場所で sig を変えない）。時刻表・viz・レイヤーキャッシュはこれを呼ぶ。M2 の行は `{id, auto, sig, scene, site, info, kind, start, duration, parts}`（作った順。duration はレンダが使う尺＝`_resolve_obj_duration`。時刻表の f0・f1・z は W が足す）。行と Object の組は `object_rows(project)`（`(Object か None, 再生の Object か None, 行)`）、語の記録は `cues(project)`（`{ref, word, nth, precision, text, t}`。ref は持ち主の行の ID。audit の cue-approx も読む）。viz（`p.inspect()`）につなぐのは review の W（時刻表と同じ段。M2 ではつながない）。
- `layercache.py`: メタに名札の行（開始秒と尺つき）と語の Cue を控え、再生時はそこから行を出す。外部アンカーの控えは Cue の名前も拾う。M2 の控え: `nametags`（生の行。自動の葉は数えず `ctx`・`kind` を持ち、再生のときに数え直す）と `cues`（語・nth・精度・文・解いた秒・持ち主のそのレイヤーの行の添字）。再生では両方を再生の Object ごとに持つ（`Project._layer_cache_rows` / `_layer_cache_cues`）。1つでも壊れた控えはそのレイヤーの分を全部出さない。鮮度には使わない（控えの無い古いメタは行・語を出さないだけ）。
- 新 `increment.py`（M4。同じく自由関数。import は increment → segments・parallel の一方向）:
  - `_plan(project)`: 区切り・原点・映る Object（`_t_enable_from`・`_t_ceil`）・切り詰め・全区間の鍵を、計画だけで決める。
  - `_segment_cmd`: start_time を一時的に原点ぶんずらし、T8 の `_build_overlay_chain` を並列チャンクと同じ形で呼び、finally で戻す。
  - `_render_incremental`: 欠けた区間に映る Object だけ `_ensure_checkpoints(only=)` → 書き出してコマ数を確かめる → segments.py と同じ concat・音声レグ・mux。`_render_segment(…, lossless=True)` はテスト用。

## 5. 鍵・dry_run・キャッシュ・版定数
- **dry_run はキャッシュに依らない**: 語の時刻は wav と同じ鍵の控え（marks.json）から読み、無ければ `tts()` と同じ ConnectionError（仮の表記は使わない）。incremental は収集経路「段階的な書き出しの区間」を足し、全区間・切り出した列・音声レグ・測定の「パス → コマンド」を有無を見ずに載せる。
- **同一出力なら同一鍵**: 名札・info・site・part・文脈・Cue の書き方はどの鍵にも入れない。区間の鍵 = 原点からの時刻で組んだコマンド（入力は `_src_signature`。出力パスと `-threads` は除く）＋コマ数＋`_SEGMENT_VER`。秒は 0.1µs に丸める。
- **生のパス**: フィルタ文字列の中のパス（fontfile・`movie=`）は render_key と同じく残る（置き場所を変えると作り直し）。
- **原子的**: `__cache__/artifacts/vseg/<鍵>.mp4`。一時パス → コマ数の確かめ → `os.replace`。命中ガードを置き、命中したら `cache._touch_hit(path)` で mtime を更新する（`cache --gc` 対策の共通の関数。この段が作る）。
- 版定数は `_SEGMENT_VER`（区切り・原点・切り詰めを変えたら上げる）。SCC は 7 のまま。

## 6. 壊す互換
- M1: marker の未定義の名前は ValueError → RuntimeError。
- M3: `time(name="x")`（Group も）→ `obj.tag("x").time(…)`（場面の中は `場面/x.end`。M2 の後なので1段で直す。T17 の訂正）。tests に約 60 行と、雛形・describe の例・README。
- M3: `scene:名前`・`scene:名前.end` → `名前.start`・`名前.end`。`until`・`show_until`・`pause.until` の `offset` → `until(cue(名前) + 秒)`。
- M4: blend のキャンバスの尺を窓の終わりにする（スナップショットを直す）。

## 7. テストと受け入れ条件
- Cue: 語りの文を変えると `@ cue` の Object・図の印・他レイヤーの `cue("名前")` が同じ秒だけ動く。数値・名前・Cue で書いた同じ時刻が同じ秒に解ける。§3 のエラーが出る。Plan / Render の構造検査を通り、`repr(cue)` が毎回同じ。エンジン停止・控えありで dry_run が通る。`audio_sequence` に入れた語りの語が正しい秒になる。スナップショット1件（`obj.at(秒)`）。
- 名前の整理: 消した書き方が止まる（`time(name=)`・offset は TypeError、`scene:名前` は候補つきの RuntimeError）。既存スナップショットは不変。背景と語りの2レイヤーを場面のアンカーで合わせ、30 場面でずれない。
- 名札と part: 有無で dry_run の出力と render_key が変わらない。別の場面に Object を足しても既存の ID が変わらない。レイヤーキャッシュの再生でも行が出る。絶対パスが出ない。describe に `cue`・`tag`・`part`。
- incremental: ①場面3つ以上（またぐ静止画・通しの `stills()` の列・保持中の図・境目の1枚・フェード・焼いた Effect）で、`_render_segment(…, lossless=True)` のコマ・コマ数・pts・音声の PCM が1本レンダと一致。②前の場面の尺を +1コマ・+0.5秒にしても、後ろの区間の鍵が変わらず ffmpeg が走らない。③列の1項目を直すと書き出すのはその区間だけ。④progress_bar があれば1区間。⑤同時数を変えても鍵が同じ。⑥dry_run が cold / warm で一致。⑦0 バイト・コマ数違いを作り直す。1本レンダとの比べは可逆の符号化で画素まで一致を見る（非可逆は区間ごとの符号化の誤差だけ違い、コマ数・pts・音声の PCM は同じ。2026-12-16 に「非可逆で最大1階調」から直した。区間ごとに符号化する限り成り立たない）。
- エラーは `tests/test_errors.py` の `check_cue_*`・`check_tag_*`・`check_part_*`・`check_increment_*`。

## 8. 段階
順は M1 → M2 → M3（P1。T17 の訂正）→ M4（P4）。
- **M1 Cue（中）**: refactor M1 の後。カメラ M2・annotate の語への着地・mute の前提。到達点は「印が語に着き、文を直すと付いて動く」短い実レンダ。
- **M2 名札と part（小〜中）**: `fk.build(parts=)` もここ（T21）。点検 M2・時刻表・レビューの前提。viz（`p.inspect()`）への名札の表示は M2 では行わず、review の W が時刻表と一緒に `nametags.object_rows` からつなぐ。
- **M3 名前の整理（小）**: audio M0・M1 の前。
- **M4 incremental（大）**: カメラ M1（T8）・時刻表（W）・refactor M0（並列レンダの控え）の後。**実装済み**（§3 の「M4 で決めた細部」）。

## 9. やらないこと・後回し・決めてもらうこと
- やらない: 実行中の時刻の予測。場面の頭の切り上げ。Plan の回し直し。台本の記法とページの概念。
- 後回し: edge-tts の語の時刻。区間の同時書き出し。またぐ動画の入力の頭出し。動かない `text()` の切り詰め。場面の終わりまで出る物の境目の1枚（次の区間にも入るので、中身を直すと次の区間も書き出し直す。覆われた境目の1枚を区間から外す等の設計の直し。M4 は文書と点検の info `segment-straddler` だけ）。
- 決まったこと: incremental は本体に入れる（README §8.2）。既定にはせず、`render(incremental=True)` と書いたときだけ使う。

## 10. 採らなかった案と理由（短く）
- 場面をプロジェクト共通の1列に: 「レイヤー間は並行」を変える大改造。
- 図の `build(at=cue)`: 図の時刻は呼んだ時点で検証され、原点は build まで分からない。
- 端の違う `Cue − Cue`: 持ち主の尺を後で変えると古い秒が残る。

## 11. 他の領域との取り決め（裁定の番号を引く）と、未解決
- **T2**: カメラと mute は `_require_when` と `_abs_seconds` だけを呼び、mute は Cue を params に入れたまま持つ。数値を場面の頭からの秒と読むのはカメラの側。カメラの動きの `.start` / `.end` は、渡された Cue か `cue("場面.start") + 秒` から作る（持ち主の種類は増やさない）。
- **T5・T23**: `wheremap.py` は `nametags.rows` を呼ぶ。`segments` は W の時点（M4 の前）では空のリストで、M4 が入った後に `increment._plan` から埋める。
- **T8**: M4 は `_build_overlay_chain` の4つ目の経路。

- **T17 の訂正**: 段は M1 → M2 → M3。`time(name=)` は M3 で `obj.tag()` へ1段で直す。
- **T23**: `segments` は最上位（source の中ではない）。
- **T25**: chart の `series(tag=)` は `series(readout=)` に改名（refactor M2）。
- **T27・T28**: `proj._scenes`・`obj._scope`・`obj._scene` と `_abs_seconds`・`_require_when`・`cache._touch_hit` はここが置く。

- **T4**: `_parts` の行は T4 の引数名そのままの dict（`name`・`rect`・`at`・`until`・`text`・`size`・`spoken`・`skim`・`info`）。型の検証（ValueError）は `part()` が行う。`_parts` を読むのは点検・当たり判定・時刻表で、区間の切り出しは `obj.starts` を使う。

未解決: 無し。
