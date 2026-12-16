# 領域の方針: 場面（構図の単位）とカメラ
全体の方針は README.md、領域をまたぐ決まりは README.md の §5 が正。

結論: `scene()` を「1枚の画」に広げ、`sc.zoom()` で寄る・流す・引く・傾ける。場面のメンバーだけを本レンダのグラフの中で透明な world へ重ね、perspective（eval=frame）の4隅で切り出して画面へ重ねる。中間ファイルは作らない。

## 1. ねらい
- 図・年表・スクリーンショットの組を1つの画として動かす。「止め → 緩急つきの動き → 止め」が1行で書け、動きの終わりを語の X 秒前に置ける。
- 他の道具に無い点は README §1 の柱 B。加えて、カメラを直してもメンバーのチェックポイントは作り直さない。

## 2. 書き方
```python
with scene("資料", 12) as sc:
    paper = Object(asset("paper.png")).show(12)
    tl = timeline(...).build().show(12) <= move(x=0.5, y=0.8)
    say = narrate("売上は十二倍になった。", backend="voicevox")
    sc.zoom(paper, at=1.5, dur=3)  # 止め → 3秒で寄る → 止め
    sc.zoom((paper, (200, 300, 1100, 520)), at=5, tilt=(-18, 8))  # 寄りながら傾ける（M6）
    mv = sc.zoom(None, land=say.at("十二倍") - 0.7, dur=1.2, tilt=(0, 0))  # 語の0.7秒前に引き終える
    lab = text_image("12倍", size=44).show(3) @ mv.end
    sc.screen(lab, on=(tl, (900, 40)))
with scene("年表", 20, size=(5760, 1080)) as sc:  # 横長の world を流す
    sc.zoom((0, 0, 1920, 1080), dur=0)
    sc.zoom((3840, 0, 5760, 1080), at=2, dur=14, easing=None)
```

## 3. ふるまいの決まり
- 形: `sc.zoom(target, at=None, *, land=None, dur=1.0, easing="ease_in_out_cubic", margin=0, tilt=None)`。戻り値の `.start` / `.end` は Cue（M2）。with を出た後も呼べる。
- メンバー: with の中で作った映像の Object。drawtext 系（text・字幕・counter）と `sc.screen(obj)` した物は画面に固定。zoom も size も無い scene は今と同じグラフ。
- world: size 省略は画面と同じ。各辺 8192・2000万画素まで。メンバーの move は world への比率。1.5倍を超えて寄る場面だけ大きくし、図を world の px で描く。
- 的: None（world 全体）／world の矩形 `(x0, y0, x1, y1)`／メンバー／`(メンバー, その px の矩形)`。margin を足し、画面の縦横比でそれを含む最小の範囲を映す。メンバーを的にできるのは、move が定数で、寸法が宣言で決まり（素材・text_image・stills / frames / 図）、式で寸法を変える Effect が無い物（他は ValueError）。
- 時刻（T19）: at と land は片方でよい（at だけ → [at, at+dur]、land だけ → [land−dur, land]、両方 → dur = land − at で、dur を既定以外にして食い違えば ValueError）。数値は場面の頭からの秒。アンカー名・Cue も受ける。全部省略は直前の動きの直後。dur=0 はカット。重なりは ValueError。1場面32個まで。`_tpad_first_frame` の計算でコマへ丸める。場面の尺を過ぎて映るメンバーには最後の画を保つ。
- 補間: 幅は等比、中心は幅の変化に比例。幅が同じ（流し）なら線形。最初の画は world 全体・正面。
- 重なり: 場面の画は一番上のメンバーの重なり順に1枚で入る。with の中の固定の物はその上に作った順。with の外の物がメンバーの間に入れば ValueError。
- `screen(obj, on=None, anchor="center")`: 画面に固定。on（world の点か `(メンバー, 点)`）があれば、obj の出る時刻にその点が映る位置（整数）へ anchor を合わせる（追従しない。move と併用不可）。
- 傾き `tilt=(yaw, pitch)`（M6）: 度。None は前の値、(0, 0) は正面。向きは CSS の rotateY / rotateX と同じ（yaw > 0 で右の辺、pitch > 0 で上の辺が奥へ）。
  - 軸は的の中心を通り、的の中心は画面の中心に映る。見える幅は「的の4隅を写した点が全部画面に入る最小」。
  - 画角は横30°で固定。上限は |yaw|・|pitch| ≤ 45°、かつ画面の4隅の奥行きが中心の3倍以下。超えたら ValueError。
  - 動く間の yaw・pitch は進行度に線形。world の外は透明。固定の物は傾かない。`screen(on=)` は傾いた面の点を射影変換で写す。奥の側は縮んで細かい字がちらつく（文書に「実用は30°まで」）。
- 数秒を超える流しはカメラで書く（annotate の zoom は中間ファイルが大きい）。
- エラー: blend_mode のメンバー、カメラつき scene の入れ子、world の上限、world ≠ 画面で compute 済みの物の `screen()`。
- audit: 足すのは `camera-upscale`（warning: メンバーの画素が画面で 1.5 倍を超えて引き伸ばされる。カメラの倍率（world 1px が画面の何 px か）× メンバー自身の定数の scale が 1.5 を超え、かつカメラが寄っている（倍率 > 1）とき。world の px で描いた図なら「world 1px が画面 1.5px を超える」と同じ。傾きがあれば手前の隅。M3 で細かくした定義は §14）だけ。
- 時刻表（T23）: `scenes[]` に world・`zoom: [最小, 最大]`（倍率）・`moves: [[f0, f1], …]`（Project のコマ。カットは f0 = f1）。画面に固定の物は objects の行の `screen` が true。

## 4. 中の作り
```
color=black@0:s=world:r=fps:d=n/fps,format=gbrap,setpts=PTS+K/fps/TB[scwN]
[scwN][objI]overlay=…:format=gbrp:eof_action=pass:enable=…[vI]  ← メンバーぶん
[vJ]pad=Ww+4:Hw+4:2:2:color=black@0,premultiply=inplace=1,
 perspective=x0=…:y3=…:sense=source:interpolation=cubic:eval=frame:enable=…,
 crop=Ww:Hw:2:2,scale=W:H,unpremultiply=inplace=1[scN]
[base][scN]overlay=0:0:eof_action=pass:enable=窓[scvN]
```
- N は一番上のメンバーの入力番号。pad と crop は見る範囲が world を出る場面だけ（傾きがあれば必ず）、scale は world ≠ 画面のときだけ。範囲の外は縁の画素の複製なので、透明な 2px で外は全部透明になる。
- 4隅: sense=source は出力の添字 (0,0)・(w,0)・(0,h)・(w,h) を入力の添字 (x0,y0)…(x3,y3) へ写す射影変換。添字 = 連続座標 − 0.5 なので `隅 = S(出力の隅の添字 + 0.5 − pad) − 0.5 + pad`（S: world 寸法の格子の連続座標 → world）。
- 時刻: perspective に t は無い。場面の頭からのコマ数 `in-1+F`（in は 1 始まりで enable の間も進む。F = 枝の最初のコマ K − 場面の頭のコマ。並列の K はチャンクの頭との大きい方）で、進行度 `clip((in-1+F-k0)/(k1-k0),0,1)` を `expr._UStr` で包む。world 全体を正面から見る止めは enable で切る（恒等は画素一致）。
- 傾きの計算: 状態は (mx, my, w, yaw, pitch)（mx・my は的の中心）。w は的の中心の奥行きで画面の幅に映る world の幅。F = 1/(2·tan 15°) ≈ 1.866。cy・sy・cp・sp は yaw・pitch の cos・sin。
  - e1 = (cy, 0, sy)、e2 = (sy·sp, cp, −cy·sp)、n = (−sy·cp, sp, cy·cp)。
  - 画面 → world: (σu, σv) = (u/W−0.5, (v/H−0.5)·H/W)、t = F·n_z/(n_x·σu+n_y·σv+n_z·F)（奥行きの倍率）、q = (t·σu, t·σv, (t−1)·F)、(X, Y) = (mx+w·q·e1, my+w·q·e2)。
  - world → 画面: (a, b) = ((X−mx)/w, (Y−my)/w)、P = a·e1+b·e2+(0, 0, F)、画面 = (W/2+W·F·P_x/P_z, H/2+W·F·P_y/P_z)。
  - 的に合わせる幅: 的の4隅の中心からの差 (a, b) で p = a·e1+b·e2、w = max(2|p_x|−p_z/F, 2·(W/H)·|p_y|−p_z/F)。
  - 式は st / ld で 進行度 → w・中心・角度 → t の順。先に評価させる形は CLAUDE.md §4.13 の「if の条件に置く」入れ子。傾きの無い場面は M1 と同じ文字列。
  - FFmpeg 8.0 の試し: 45°/45° までの止めと動く式が上の計算と 0.06px 以内、時間は傾きなしと同じ、world の外は α=0。
- 新 camera.py（import は expr・state・validate・context・warn だけ。イージングは `state._NAMED_EASINGS`。Project を持たない）: `Camera(world, screen, fps)` の `point_to_screen(x, y, f)`・`rect_to_screen(rect, f)`（傾けば外接矩形）・`moves()`・`min_zoom()` / `max_zoom()`・`filters(F)`。
- Scene（timeline.py）: base M1 の `proj._scenes` と、base M2 が `_init_fields` で置く `obj._scope`・`obj._scene` を読む（T27）。`project._resolve_scenes()`（`_resolve_anchors` の直後、`_ensure_checkpoints` の前）が `proj._scenes` を回り、数値に場面の頭を足してから `timeline._abs_seconds` で秒へ解き（T28）、`validate._require_span` で at・dur を決め（T19）、箱・挟まりを確かめて Camera へ数値で渡す。`_layer_structure_signature` にカメラの指定を入れる。
- 合成のループ（T8）: filters/video.py に `_build_overlay_chain(project, objs, input_map, base, *, clip=None, k0=0)` → (parts, out_label)。3経路のループの共通部分（尺 → 可視区間（clip との積）→ `_build_video_overlay_parts`）を移し、カメラつきの場面のメンバーは飛ばして、一番上のメンバーの位置で `_scene_branch()` を出す（メンバーの overlay は `overlay_format="gbrp"`）。背景の setpts とチャンクの枝刈りは呼ぶ側に残す。カメラが無ければ3経路ともバイト一致。
- 配置の計画（T7・T24）: `_build_move_exprs` を `_plan_placement(obj, canvas)` → `_Placement` に替える: `exprs()`（今と同じ文字列）・`constant`・`xy_at(t)`（式と同じ trunc）・`box_at(t)`。寸法は `_placed_dims(obj)`（`_get_base_dimensions` の生成物の枝を `_generated_dims` に替え、`_build_effect_filters` の pad_size / current_dims を読む。式で変わる scale は None。probe しない）。時刻表と点検 M4 もこれを読む。
- `_canvas_dims(obj)`（メンバーは world、他は画面）を blur_background_fill・プラグインの width / height・粒子の expand_limit へ。

## 5. 鍵・dry_run・キャッシュ・版定数
- 生成物は増えない。カメラは main のフィルタにだけ現れる（座標は小数3桁、角度はラジアン6桁、時刻は整数のコマ）。
- 同一出力なら同一鍵: チェックポイント・compute の pctx と粒子の pframe を `_canvas_dims` の値にする。world＝画面なら今の鍵と同じ、違えば分かれる。
- cold / warm: キャッシュを見る分岐を作らない。箱は素材の probe と `_generated_dims` だけで、焼く前に計算する。
- CLAUDE.md §4.1・§4.2・§4.10・§4.13 を守る。§4 に「perspective の時刻は in・添字は半画素・範囲外は縁の複製・premultiply・world の中は gbrp」を足す。
- 段階的な書き出し: 時刻が場面の頭のコマからの数なので、前の場面の尺で区間の鍵が動かない。

## 6. 壊す互換
- `scene()` に size が増える。カメラなしの出力と鍵は不変。
- ken_burns は M3 で消す（README §7）。置き換えは `sc.zoom((obj, 矩形), dur=0)` → `sc.zoom((obj, 矩形2), at=…, dur=…)`。消す所は Effect の定義・`_fx_ken_burns`・鍵の分岐（cache.py）・manifest・test47 ほか。図の zoom は残す。

## 7. テストと受け入れ条件
- 共通: README §6.2 の検査。エラーは `check_scene_*`（カメラの zoom・screen・的は `check_camera_*`。§12）。
- M1: スナップショット1件（zoom 2つ・screen・字幕）。cold / warm の dry_run が一致。text_image を的にした main が dry_run と実レンダで同じ。world ≠ 画面で blur_background_fill を焼いたメンバーの鍵が分かれる。実レンダ（PNG 連番）: ①world＝画面の全体の止めが場面なしと各チャンネル差 2 以内 ②2倍の world の2倍寄りで印の重心 ±0.1px ③land 以降は同じ絵・直前は違う ④字幕と screen の物はカメラの有無で同じ画素 ⑤enable の有無で全コマ一致 ⑥白地に白い物の縁が 250 以上 ⑦部分レンダ＝全編の同じコマ ⑧並列＝1本レンダ（既存の画素テストの許し方）。
- M2: 語りの文を変えると、着地のコマと `@ mv.end` の物が同じだけ動く。
- M3: `screen(on=)` の基準点が ±0.5px。`camera-upscale` が 1.5倍の前後で出る / 出ない。
- M6: ①tilt が (0, 0) だけなら M1 とバイト一致 ②(25,0)・(0,30)・(−20,15)・(45,±45) の止めで印3つの重心が `point_to_screen` ±0.1px（world＝画面と2倍）③的の4隅が画面の中で1つは辺から 0.5px 以内、的の中心は画面の中心 ±0.1px ④(0,0) → (30,20) を30コマで動かし7コマで ±0.1px、着地の後は同じ絵 ⑤world いっぱいの白で外は α=0、縁から 3px 内側は α=255・RGB 250 以上 ⑥`screen(on=)` の札が傾いた面の点 ±0.5px、固定の物は傾きの有無で同じ画素 ⑦`rect_to_screen` が外接矩形 ⑧45° 超・奥行き3倍超は ValueError ⑨並列・部分レンダ・cold / warm が一致 ⑩`camera-upscale` が手前の隅で決まる。見本: 原文に線 → 傾けて訳。
- M4: キャッシュの再生と作り直しで同じコマ。時刻表の moves が再生でも出る。
- 時間は手元で測る（実測: メンバー3つで場面なし 2.2ms・world＝画面 17ms・4K 62ms / コマ）。

## 8. 段階
- M1（大。P2。refactor M1・base M1〜M3 の後） world・zoom（`timeline._abs_seconds` を通す）・字幕の自動固定・`screen(obj)`・T7・T8・canvas の鍵・`_generated_dims`（`_init_fields` に足す。T30）・並列 / 部分レンダ。到達点: 年表とスクリーンショットの組を止め → 寄り → 引き、字幕は動かない動画。
- M2（小。P2） 戻り値の `.start` / `.end`（Cue）と、語への着地の見本。
- M3（中。P3） `screen(on=)`・`camera-upscale`・ken_burns を消す。**実装済み**（細部は §14）。
- M6 tilt（中。P3、M3 の後） `tilt=`・射影の `point_to_screen`・pad と crop。**実装済み**（細部は §14 の M6）。
- M4（中。P4） レイヤーキャッシュ（場面の枝ごと焼き、再生では掛け直さない。メタに moves を控える）、時刻表へ出す口、段階的な書き出しとのつなぎ。**実装済み**（細部は §14 の M4）。
- M5（中。P5） `sc.follow(member, fn, at=None, *, until=None)`: 中心が fn（メンバーの頭からの秒 → メンバーの px の (x, y)。chart の `figure.head(t)`・timeline の `figure.cursor(t)`）を追う（T29）。折れ線の式の部品（effects/paths.py）を葉へ出すのもこの段。

## 9. やらないこと・後回し・決めてもらうこと
- やらない: README §10 のほか、画面の一部に映す場面、画角の引数、Blender の track を追うカメラ（Plan で未生成。札の追従は labels）。
- 後回し: 動く間も付いて行く札、場面まるごとの fade。
- 決めたこと（2026-12-16、M6 の見本を見て。裁量を任されて決めた）: 画角30°・上限45°のままにする。30° は原文が読めるままはっきり傾き、45° は奥の字が詰まるが絵は崩れない（§14 の所見）。

## 10. 採らなかった案と理由
- annotate の tilt: 動く間の中間ファイルが大きく、透視の実装が2つになる（T9）。
- 止めは world を通さず直接重ねる: 境目で色がずれうる。

## 11. 他の領域との取り決めと、未解決
- 取り決め: T1・T2・T12（着地は land。`sc.look`・`sc.box`・`sc.pin` は無い）／T3（場面は1クラス）／T5・T10（moves は時刻表へ。`label-during-move` は点検 M4）／T6〜T8（M1 が入れる。`_on_screen`・`_generated_dims` は M1 が `_init_fields` に足す。`_scope`・`_scene` は base M2 が置く）／T9（doc M4 は M6 の後。立った札は `sc.screen(on=)`）／T19（時刻の決め方）／T23・T24（時刻表の列・配置の計画）／T27・T28（場面の一覧・`_abs_seconds`）。
- 未解決: 無し（旧1 は T28、旧2 は T30（scene M1 が置き点検 M3 は読む）、旧3 は T23、旧4 は T29 で決着）。

## 12. M1 で決めた細部（実装の記録）
- 解く所は `timeline._resolve_camera_scenes(project)`（Render pass の終わり。チェックポイントの前）。結果は場面の `_cam`・`_head_frame` と `project._cam_roles`。`camera.py` の import は expr・state・validate だけ（context・warn は要らなかった）。
- M1 の `screen` は `screen(obj)` だけ（`on=`・`anchor=` は M3 で足す）。`zoom` の戻り値は控え（`_ZoomSpec`）で、`.start` / `.end` は M2。
- world の中の overlay（gbrp）は位置を偶数へ丸めないので、画面と同じ「(int)x & ~1」を式に書く（`_even_xy`）。world＝画面の止めが場面なしと一致する条件。
- 画面へ重ねる前に `scale=flags=area,format=yuva420p`。自動の変換（bicubic）の色差の間引きが透明な黒を縁へ混ぜ、8 階調ずれた。
- world の枝のコマは、メンバーの表示のコマ（enable と同じ丸め）の前後1コマまで。並列チャンクではチャンクの区間との積（K はチャンクの頭との大きい方）。
- 恒等の判定は、止めの4隅を小数3桁にした文字列が (0,0)…(w,h) と同じこと。`enable` の式は枝の頭で 0 の `n` で書く。
- 動く間の隅は「C0 + D·(wB/wA)^e」（流しは「C0 + D·e」）の1次式に畳む（中心が幅に比例するので、隅は幅の1次式）。
- 的が world を出る（大きいメンバー・margin）場面だけ pad と crop が付く。
- 連番 PNG・alpha=True の下地への overlay はスライスの並列で 1〜2 階調揺れる（カメラに依らない）。画素のテストは `-filter_complex_threads 1`。
- §4 の `_placed_dims(obj)` は `filters/video.py` の `_placed_base_dims(obj)`（Transform 後・Effect 前の寸法。生成物は `_generated_dims`、`__cache__` の生成物は probe しない）として足し、Effect 後の箱は `_member_box` が `_effect_ctx` の pad_size / current_dims から求める。本レンダの overlay が使う `_get_base_dimensions` は替えていない（カメラの無い Project の出力を変えないため）。時刻表・点検 M4 はこの名前を読む。
- メンバーの中の矩形の的（`sc.zoom((obj, (x0, y0, x1, y1)))`）は、scale 以外で寸法を変える Effect（outline・drop_shadow・rotate_to・ken_burns・blur_background_fill・プラグインの expand_pad / set_pad）があれば ValueError（絵が箱のどこにあるかが決まらない）。判定は `_effect_ctx(…, resized=)` が Effect ごとに pad_size / current_dims の変化を見る。メンバーそのものの的は縁を含んだ箱で受ける。
- エラーのテストは場面の検証を `check_scene_*`、カメラ（zoom・screen・的）の検証を `check_camera_*` とする（どちらも `tests/test_errors.py` の `ALL_TESTS` へ）。

## 13. M2 で決めた細部（実装の記録）
- 動き（`_ZoomSpec`）は場面と直前の動きを持ち、`.start` / `.end` を呼ばれるたびに作る（`_span_cues`）: at だけ → (at, at + dur)、land だけ → (land − dur, land)、両方 → (at, land)、両方なし → 直前の動きの `.end`（最初なら場面の頭）から dur。数値は `cue("場面の ID.start") + 秒`、アンカー名は `cue(名前)`、Cue はそのまま。数値の land から引いた始まりは `_require_span` と同じ `_span_diff` の丸め。
- `_resolve_camera_scenes` の k0・k1 は、at・land を名前か Cue で書いた動き（`_ZoomSpec._uses_cue`。両方なしは直前の動きに従う）だけ、この Cue を `_abs_seconds` で解いて `_tpad_first_frame` で丸める（`obj @ mv.end` の物の enable と着地のコマが同じ秒から決まる。浮動小数の誤差で頭より前に出ないよう 0 で止める）。数値だけで書いた動きは M1 と同じ式「(場面の頭 + at) + dur」のままにした（数値だけの Project の出力を1バイトも変えないため）。M1 でも at・land に名前・Cue を書けたので、名前・Cue で書いた動きは mv.start / mv.end を一度も使わなくても新しい式（M1 は「頭 + (t − 頭)」と「頭 + _span_diff(land, dur)」、今は「t」と「t − dur」）になり、浮動小数の 1ulp が半コマの境に当たるときだけ M1 とコマが違いうる（利用側の章の鍵は全一致で確かめた）。厳密に保つには mv.start / mv.end が実際に参照されたかで分ける必要があるが、Plan と Render の構造に関わるので分けない。そのため数値だけの動きでは、`@ mv.end`（場面の頭 + (at + dur) を解く）と着地のコマが、浮動小数の 1ulp が半コマの境にちょうど当たるときだけ1コマ食い違いうる（語・名前に着ける動きでは食い違わない）。at・land・dur の検査（`_cam_rel`・`_require_span`）は前と同じ順で先に行う。
- 同じ持ち主・同じ端どうしの `mv.end − mv.start` は動きの長さ（秒）。at と land を別の持ち主の Cue で書いた動きも使える（それぞれを解く）。ただしその `mv.end − mv.start` は ValueError（持ち主が違う Cue どうしの差。Cue の決まりのまま）。
- 循環（`lab @ mv.end` の mv が `at=lab.start`、`anchor('k', at=mv.end)` の mv が `cue('k')` から）は、`_start_dependency` が普通の Cue と同じにたどって RuntimeError（`check_camera_move_cue_cycle*`）。
- テスト: 偽のエンジンで語を動かすもの・同じ時刻の書き方・repr は `tests/test_cue.py` の `test_camera_move_cue_*`。実エンジンの見本（語の 0.7 秒前に寄り終える）は `tests/test_camera.py` の `test_zoom_lands_before_word_with_voicevox`（`__cache__/tts` の控えがあればエンジン停止でも通り、どちらも無ければ「VOICEVOX が無い環境」で skip）。api_surface.txt は変わらない（`Scene.zoom` のシグネチャは同じで、戻り値のクラスは表面に載せない）。

## 14. M3・M6・M4 で決めた細部（実装の記録）
- `screen(obj, on=None, anchor="center")` は `Object._screen_on = (on, anchor)`（`_init_fields`）に控え、`_resolve_camera_scenes` の `_place_screen_on` が解いて `Object._screen_xy`（画面の整数の左上）に置く。点は world の点か `(メンバー, その px の点)`（`_member_box` の箱と倍率で world へ。倍率の決まらないメンバー（scale 以外で寸法を変える Effect）は ValueError）。写すのは obj の最初のコマ（`_tpad_first_frame`。enable と同じ丸め）の `Camera.point_to_screen`。
- 「位置（整数）」は anchor の点が写した点に最も近く来る整数の左上（`floor(点 − 距離 + 0.5)`。anchor の点は各軸 0.5px 以内）。寸法は `filters/video._anchored_xy` が `_placed_base_dims` と Effect の pad_size / current_dims から求める（probe は素材だけ、焼く前。cold / warm で同じ）。
- 画面の overlay（yuv420）は位置を偶数へ丸める。奇数の軸は `_Placement.pre_filters()` が `format=rgba,pad=iw+1:…` で透明な 1px を左・上へ足し、1 小さい偶数の位置へ重ねる（絵の画素はちょうど左上に来る）。on の無い Object は空なので、on を使わない Project のコマンドは変わらない。
- move に加えて shake も併用不可にした（どちらも位置を動かす。screen() と解くときの両方で検査）。drawtext 系は寸法が決まらないので on を使えない（text_image を案内）。on の無い anchor は ValueError。on の無い screen() を後から呼ぶと点を外す（最後の呼び出しが勝つ）。
- カメラの無い場面（size も zoom も無い）でも on を解く（world＝画面の恒等の `Camera`。world の枝は作らない）。場面がカメラつきの場面の中にあれば、その場面のカメラで写す。構造の比較（`_layer_structure_signature`）には、カメラの無い場面でも on があれば `Scene._camera_sig`（on・anchor を含む）を入れる。
- 札は obj の最初のコマで点に合わせた位置に止まり、カメラの動きに付いて行かない（§3「追従しない」）。動く点に付いて動く札は M5（follow）以後で扱う。
- `camera-upscale` は「メンバーが見えている間のコマの倍率の最大（`Camera.max_zoom_between`。区間の端と動きの端だけを見る。はみ出すイージングの行き過ぎは数えない）× メンバー自身の定数の scale（焼いた op は `_pre_checkpoint_ops`）」が 1.5 を超え、かつカメラの倍率 > 1 のときメンバーごとに1件（warning。1.5 ちょうどは出ない）。world の px で描いた図（scale なし）なら「world 1px が画面 1.5px を超える」と同じ（§3 もこの定義に合わせた）。写真のように素材の画素より寄る置き換え（test47 は 3.2 倍）でも出るので、文は「寄りを浅くするか levels で info にする」も案内する。表示名は scale を焼いたメンバーでも焼く前の素材名（`_camera_obj_label`）。M6 は `Camera.zoom_at` を手前の隅の倍率にする。
- ken_burns の置き換え `sc.zoom((obj, 矩形), dur=0)` → `sc.zoom((obj, 矩形2), at=0, dur=…)` が書けるように、カットの直後に同じコマから動き出す動きは重なりにしない（カットどうし・動きの後のカットを同じコマに置くのは ValueError のまま）。test47 はこの書き方へ置き換えた（ken_burns と違い見る範囲を画面いっぱいに映す）。
- 消した名前をレイヤーで呼ぶと `Project._exec_layer_body` が `state._REMOVED_NAMES` の案内を足した NameError にする（ken_burns だけ。古い名前を受ける口ではない）。
- テスト: `tests/test_camera_screen.py`（画素 ±0.5px: world＝画面・2倍の world の止め・動く寄りの途中のコマ。同じ点に描いたメンバーの印と ±0.15px。奇数の位置の画素・anchor・cold / warm・camera-upscale の 1.4 / 1.5 / 1.6 倍と scale・見えていない間の寄り・カットの直後の動き・ken_burns の案内）、エラーは `check_camera_screen_on_*`・`check_ken_burns_removed`、スナップショット test145（screen(on=)）と test47（置き換え）。

### M6（傾き）
- 状態は (cx, cy, vw, yaw, pitch)（角度は度）。`view_at` は今までどおり (cx, cy, vw)、角度は `tilt_at(k)`。`view_of(rect, margin, tilt=(0, 0))`。傾きの無い状態はどれも M1 と同じ式・同じ浮動小数を通す（`camera._plane_coef` が (σu, σv) をそのまま返す）ので、`tilt=(0, 0)`・None だけの Project のコマンドはバイト一致（`tests/test_camera_tilt.py` と既存のスナップショット・並列レンダの控え）。
- 検証は2段: 形と角度（2つの数・有限・|値| ≤ 45）は `zoom()` を呼んだとき（`camera._require_tilt`。TypeError / ValueError）、奥行き（画面の4隅が中心の 3 倍まで）は画面の縦横比で決まるので解いた後（`Camera.check_depth`。dry_run でも ValueError）。角度が動く動きは進行度を 64 に刻んで見る。16:9 では (45, 45) でも約 1.93 倍で効かず、縦長の画面で効く（9:16 の (45, 45) は約 17 倍、(30, 45) は 3.4 倍）。
- フィルタ: 傾いた状態が1つでもあれば pad と crop を必ず付ける。perspective の隅は、角度が動かない動き（傾けたままの寄り・流し）では幅の1次式（M1 と同じ形で、係数 σu・σv を傾いた面の係数に替えるだけ）。角度が動く動きだけ三角関数の式にし、st / ld の registers を「ld(0) 進行度・ld(1) イージング後・ld(2) 幅・ld(3) yaw・ld(4) pitch（ラジアン6桁）・ld(5) 奥行きの倍率 t」とし、先に評価させる値を `if(isnan(st(…)),0,…)` の条件へ入れ子で置く（`+` の両辺の評価順は決まっていない）。止めの4隅は Python で数にする（小数3桁）。
- 実測（手元の FFmpeg 8）: 止めの (25,0)・(0,30)・(−20,15)・(45,±45) で、world＝画面の 8px・2倍の world の 16px の印の重心が `point_to_screen` と最大 0.083px（world＝画面）・0.046px（2倍）。印が大きいと面の射影の非線形で重心が写した中心からずれる（20px で 0.1px に近づく）ので、テストの印は小さくした。
- `point_to_screen` は world の点がカメラの後ろ（P_z ≤ 0）なら ValueError。`rect_to_screen` は傾いていれば4隅を写した点の外接矩形（傾きが無ければ今までの2点）。
- `camera-upscale` の倍率（`Camera.zoom_at`）は、傾いていれば画面の4隅のうち最大の倍率（world → 画面の写像のヤコビアンの大きい方の特異値。手前の隅）。中心の倍率 1.4 の寄りを yaw 30° にすると手前の隅は約 1.68 倍で warning になる。`max_zoom_between` は傾きが変わる動きでは区間に入るコマを全部見る（手前の隅の倍率は両端の間に収まるとは限らない）。`min_zoom` / `max_zoom` も同じ倍率。
- 構造の比較（`Scene._camera_sig`）には tilt を書いた動きだけ `("tilt", 値)` を足す（書かない場面の構造は M3 と同じ）。
- `screen(on=)` は同じ口のまま（`point_to_screen` が射影になるだけ）。札は出た最初のコマの傾いた面の点に合い、動きには付いて行かない。
- 見本（1280×720・world 2560×1440。原文の紙面に annotate で下線 → 寄ったまま yaw −20 / −30 / −45・pitch 8 へ傾ける → 訳の text_image を傾いた面の点へ `screen(on=)`）の所見: 画角 30° は望遠寄りで線の収束が穏やかなので、20° は控えめでも立体に見え、30° ははっきり傾いていて原文も読める。45° は奥の側の字が横に約 0.7 倍（20° の見本と比べて）に詰まり読みにくくなるが、破綻はしない。上限 45°・既定の画角 30° のままでよく、文書の「実用は 30° まで」が妥当（§9 でこのままと決めた）。
- テスト: `tests/test_camera_tilt.py`（§7 の M6 の ①〜⑩。⑧のエラーは `tests/test_errors.py` の `check_camera_tilt_errors`・`check_camera_tilt_depth_errors`）、スナップショット test146（正面の寄り → 寄ったまま傾ける → 傾けたまま流す → 正面へ戻しながら引く・傾いた面の screen(on=)）。api_surface.txt は `Scene.zoom` の `tilt=None` だけが増えた。

### M4（レイヤーキャッシュ・時刻表・段階的な書き出し）
- レイヤーキャッシュ: `_resolve_camera_scenes` の `cache=` の拒否を外しただけで、焼くコマンドは前から `_build_overlay_chain` を通っていた（場面の画ごと焼く）。再生（`_load_cached_layer`）ではレイヤーを実行しないので場面も `_cam_roles` も無く、カメラは掛け直さない。焼いた webm に入る動きのコマは別のレイヤーの時刻で動きうるので、`_validate_cache_specs` が動きの at・land に書いたアンカー名（Cue の名前も。`_anchor_refs`）を外部アンカーに控える（数値の at・land は場面の頭からの秒で、場面の頭は前から控えている）。
- 時刻表: メタの `scenes`（`wheremap.layer_scenes`）は前から `_scene_row` で world・zoom・moves を書いていた（カメラつきの場面が無かったので空だった）。足したのは行の `where` の `screen`（`wheremap._screen_fixed`。画面に固定の物か）で、再生した行はそれを読む（控えの無い古いメタは False）。再生でも場面の行・メンバーの矩形（approx）・screen が作り直しと同じ（z は再生の Object の位置）。
- 画の一致: lossless（FFV1 bgra）のレイヤーキャッシュの再生と作り直しの差は、カメラの無いレイヤーキャッシュと同じ色の変換の丸め（同じ物で、カメラなし最大 8・平均 0.30 階調、カメラつき最大 9・平均 0.34 階調。鮮やかな赤の縁の色差）。画面へ重ねる yuva420p → bgra → yuv420p の往復で、カメラ固有の差ではない。
- 段階的な書き出し: `_whole_reason` からカメラつきの場面を外した（`_SEGMENT_VER` は据え置き。カメラの無い Project の鍵は変わらない）。カメラの時刻は場面の頭のコマからの数なので、`_segment_cmd` は呼ぶ間だけ `Scene._head_frame` を原点ぶんずらし（F = K − 頭は変わらない）、区間へ切り詰めた写しを `_cam_roles` の写しに元と同じ役で載せる（finally で戻す）。
- 区間のカメラの式（`Camera.filters(F, window=(ka, kb))`。`_build_overlay_chain(cam_window=True)` は区間だけ）: 場面のメンバーは場面の終わりの境目の1枚で次の区間に入るので、全部の動きの式を入れると、その場面のどの動きを直しても次の区間が書き出し直しになった。window を渡すと、隅の式は ka 以前に始まった最後の動きから（それより前の動きと最初の止めの値は省く）、kb より後に始まる動きは無し、enable の恒等の区間は [ka, kb] へ切る。範囲のコマで選ばれる枝の式は同じ文字列なので値は同じ浮動小数（可逆なら1本レンダと画素まで同じ）。pad と perspective の有無はカメラ全体で決める（範囲で決めると1本レンダと画素が違いうる。world を出る動きを足すと次の区間も変わるのは残る）。本レンダ・並列チャンク・レイヤーキャッシュは window なし（既存のスナップショット・並列レンダの控えは1バイトも変わらない）。
- テスト: `tests/test_camera_cache.py`（再生と作り直しのコマ・時刻表の moves と矩形と screen・外部アンカー・cold / warm、段階的な書き出しの区間ごとの可逆の画素一致（境目の1枚・静止画の切り詰め・動画のメンバー）・真ん中の場面の寄りを直すと書き出すのはその区間だけ・前の場面の尺で後ろの鍵が変わらない・cold / warm）。エラーの `check_camera_layer_cache_rejected` は消した。
