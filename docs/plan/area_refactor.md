# 領域の方針: 本体のリファクタリングと、壊してよい互換の整理
全体の方針は README.md、領域をまたぐ決まりは README.md の §5（裁定 T1〜T30）が正。

結論: 機能の前の整地（P0）に **M0〜M3 の小さな4段**を入れ、M4（音声グラフの移動）は P4 に置く。どの段も出力を変えない。合成のループと配置の計画は、使う機能の段が作る（T7・T8）。

## 1. ねらい
- **利用者**: 図の出来事の時刻が全部 `at`。別名が消え、古い書き方は必ずエラーで止まる。describe に図の組み立て役のメソッド（box・spin など）が載る。
- **実装者**: 名札・場面・点検が Object へ属性を足す。今は足すたびに3か所（`Object.__init__`・text.py・layercache.py）へ同じ初期値を書く約束。先に1か所にする。図が使う時刻の検証・描画役の持ち方・板つきの字も先に1つにする。
- **他に無い点**: 並列レンダのコマンドを控えで守る。

## 2. 書き方
```python
a.box(r, at=1.0, dur=0.25)   # 旧 t=
g.spin(at=0, until=4, deg_per_sec=6)   # 旧 spin(t0, t1, …)
obj <= morph_to(dst, at=0.5, dur=1.2)  # 旧 delay= / duration=
```
```python
at = fk.sec(fn, "at", at)
dur = fk.dur(fn, "dur", dur)   # カットも受ける口だけ zero=True
sp = fk.plate(fn, "1995", size=28)   # 板つきの字の Sprite
draw = fk.renderer_draw(lambda: _Renderer(spec), n_frames, fps_frac)
return fk.build(fn, …, draw=draw, n_frames=n_frames, size=size)

obj = Object._bare(src, "text", has_video=True, has_audio=False)
```

## 3. ふるまいの決まり
**名前の決まり**（T1。M0 で CLAUDE.md §7 と describe の constraints へ）
- 部品の中の秒: `at`＝出来事の始まり、`dur`＝出来事1つの長さ、`land`＝動きの終わり（`at` の代わりに書く。at = land − dur）、`until`＝出ている物・続く状態が終わる秒、`duration`＝Object・図の全体の尺。`t` は「t 秒の値を返す関数」の引数だけ（`figure.rect(r, t)`）。
- 寄り・流しの着地は `land=`（カメラ・annotate・geomap の zoom で共通）。`at`・`land` は片方でよい（`at` だけ → [at, at+dur]、`land` だけ → [land−dur, land]、両方 → dur = land − at。`dur` を既定以外で書いて食い違えば ValueError。T19）。規則は `validate._require_span(fn, at, land, dur, default_dur)` → (at, dur) の1か所。land − dur が負なら ValueError。寄りに `until=` は使わず、`early=`・`end=` は作らない。
- タイムラインの時刻は `start` / `end`（`render(start=)`・`mute(start, end)`）。図の中の `at` は float だけ（T2。語へは Cue − Cue で渡す）。
- 新しく作る口の時刻は、的・対象の次の引数が `at`（位置でも可）、`land`・`dur`・`until` は keyword 専用（T19）。既存の図の位置は動かさない（slots・flow・`globe.turn` は先頭、annotate は2番目）。
- 矩形の組は `(x0, y0, x1, y1)`。名前つきの `x / y / w / h`（crop・pad）はそのまま。

**framekit の共有部品**（T11。M2 が作る5つ。`fk.blur` は doc M3、`fk.place_callouts` は map M1）
- `fk.sec(fn, name, v, *, none=False)`: 0 以上の有限の数を float で返す（`none=True` は None を通す）。上限なし。
- `fk.dur(fn, name, v, *, zero=False)`: 0 より大きく 3600 以下。`zero=True` は 0 も通す（今の slots の `dur`、annotate のカット）。None は受けない。
- どちらも検証は `validate._require_number`。今通る値は全部通る。
- `fk.renderer_draw(make, n_frames, fps_frac)`: `draw(i)` を返す。最初の呼び出しで `make()`、`renderer.frame(float(Fraction(i) / fps_frac))` を返し、最後のコマの後は手放す（次は作り直す）。
- `fk.plate(fn, content, *, fill=None, width=None, **fmt)`（T20）: 板つきの字の Sprite（今の chart の `_make_text` の板の枝）。`**fmt` は `fk.label` の書式（size・color・font など）。`fk.label` へ background=fill・角 round(size × 0.28)・余白 (round(size × 0.38), round(size × 0.14))。color 省略は chart の `_pill_text` と同じ（板の輝度が 140 超なら字は (20, 22, 26)、ほかは白）。`fill=None` は (20, 22, 26, 255)（今の chart の板。半透明は `fill=` で）。`width=` は板の幅を固定して字を中央に置く。weight に既定は付けない（可変でないフォントで ValueError）。値は定数 `_PLATE` 1か所。`canvas=`・`align=`・`background=`・`font=`・`font_index=` の引数は作らない。
- `fk.cut_path(pts, length)`: 今の `framekit._cut_path` の公開。

**Object**
- `Object._bare(source, media_type, *, has_video, has_audio)`: 登録しない素の Object。`has_video` / `has_audio` は既定値の無い keyword 専用。text とレイヤーキャッシュの Object は `has_audio=False` と明示する（未判定にすると has_audio を読んだときに素材を probe しに行く。text は合成 ID の probe が失敗して警告が出る。`__cache__` の生成物を source に持つ Object では cold / warm が食い違いうる）。読まれない一時 Object は None＝未判定。Project への登録は呼ぶ側。
- 新しい属性（`_tag`・`_parts`・`_scene`・`_generated_dims` など）は、足す段が `_init_fields` に足す。クラス属性の既定は増やさない（今あるものは動かさない）。
- project.py に各領域が足すのは委譲の数行だけ（中身は自由関数）。

## 4. 中の作り
**M0 物差しと決まり**
- `tests/test_parallel_cmds.py`: spec 3つ（動画と字・焼く Effect・音声つき）。`render(dry_run=True)` の後の Project で `parallel._build_chunk_ffmpeg_cmd(p, 出力, k0, k1, threads)` を呼び（境界と threads は固定）、`tests/snapshots/parallel/*.json` と比べる。
- describe: `manifest_data.py` に `_BUILDER_CLASSES`（factory 名 →「モジュール.クラス名」。manifest_data.py は純データなので文字列）、`manifest.py` が factory の項に `methods`（名前・シグネチャ・要約）を足す。`tests/snapshots/api_surface.txt` は describe から作る（1行 = `kind␉名前␉シグネチャ`。メソッドは `annotate.box`、クラスの項のメソッドは `Group.time`、`**kwargs` で受ける引数は `morph_to.delay`。名前順）。
- 図の画素の控え: `tests/conftest.py` に `--figure-hash=<path>`。指定があると `framekit.draw_frame` を包み、テストごとに描いた全コマの sha256 を JSON へ書く。金型は閾値つきでフォントが違うと skip するので、同じ PC で段の前後の JSON を比べる（test_framekit と test_fx_* の全部）。
- `check_import_cycles.py` に葉の検査（`context`・`warn`・`regex_vm`）。`CHANGES.md` を作る。

**M1 Object**: `Object._init_fields()`（`__init__` が置く属性のうち source・media_type・`_has_video`・`_has_audio` 以外の初期値の全部。可変の値は毎回作る）と classmethod `_bare()`。`__init__` も `_init_fields()` を呼ぶ。手組み6か所（text.py `_new_text_object`、layercache.py `_load_cached_layer`、checkpoint.py `_build_checkpoint_image_cmd`・`_build_checkpoint_video_cmd`、objects.py `_build_compute_image_cmd`・`_build_compute_video_cmd`）を `_bare` に替える。

**M2 図の口と framekit の小物**
- 改名（§6）。図の spec の中のキー（鍵に入る `"t"`・`"t0"`）と Effect.params のキー（`delay`・`duration`）は据え置く。
- M0 で describe に載った組み立て役のメソッドの docstring の1行目を、それだけで閉じた1文にする（今は `Slots.read` が括弧の途中で切れ、`Glint.enter`・`exit` は2行目が空行でない）。
- framekit に §3 の5つと `clamp01`・`ease_io`（ease_in_out_cubic）。fx_* の `_time`・`_dur`・`_check_time`・`_check_dur`・`_check_at`（regex 以外）・`_clamp01`・`_ease_io` を置き換える（chart・timeline の dur の None の既定は呼ぶ側に残す）。chart の札は `fk.plate` を呼ぶ（fill と weight を明示で渡すので画素は同じ）。
- `renderer_draw` へ移すのは同じ形の5図（annotate・glint・chart・timeline・flow）のうち、figure-hash が一致した図だけ。build の引数は増やさない（`parts=` は base M2）。

**M3 別名**（§6）

**M4 音声グラフ**: `Project._build_ffmpeg_cmd` の音声チェーン（約 300 行）を新しい `audiograph.py` の自由関数（project が第1引数）へ、文字列を変えずに移す。

**他の段が行う整理**（refactor は作らない）
- 合成のループ（T8）: カメラ M1 が `filters/video.py::_build_overlay_chain` を作り、本レンダ・並列チャンク・レイヤーキャッシュが通る。ラベル名と setpts の順を変えず、M0 の並列の控えとスナップショットがバイト一致。
- 配置の計画（T7・T24）: `_build_move_exprs` を分けるのはカメラ M1 の1回だけ（`_plan_placement(obj, canvas)` → `_Placement`。`xy_at(t)`・`box_at(t)`）。timetable と点検 M4 はこれを読む。
- 新しい生成物の Object 化（T11・T30）: `stillseq._finalize_hold_object(hit=, extra_cmds=)`。命中の mtime は base M4 の `cache._touch_hit`（T28）。`_generated_dims` を最初に置くのはカメラ M1（T30）。

## 5. 鍵・dry_run・キャッシュ・版定数
- どの段も版定数・鍵・スナップショット・金型を変えない。通らない変更は段から外す。
- cold / warm: M1 は has_audio を明示のまま移す。並列の控えは cold / warm の両方で比べる。
- 同一出力なら同一鍵: 改名は内部のキーを据え置くので、利用側の章の鍵は変わらない。
- SCC は 7 のまま（audiograph は project からだけ import される）。FFmpeg 8 の手当て（CLAUDE.md §4）は文字列ごと動かす。
- CLAUDE.md の直し: 手組みの節 →「`Object._bare()` を使い、属性は `_init_fields` に足す」。並列レンダの節 → 控えで守る。§7 に名前の決まり。

## 6. 壊す互換
下の表は実施する（T16）。

| 変える前 | 変えた後 | 利用側の直し方 | 段 |
|---|---|---|---|
| annotate・glint・globe・flow・slots の `t` | `at` | keyword の `t=` を `at=` へ（位置で渡す所はそのまま） | M2 |
| `globe.spin(t0, t1, …)` | `spin(at, until, …)` | 名前で渡す所だけ | M2 |
| 終端 Effect の `delay`・`duration`、`freeze_frame(at, duration)` | `at`・`dur` | 名前の置き換え | M2 |
| chart の `series(tag=)`（今の値の札） | `series(readout=)`（鍵の中のキーは据え置き。T25） | 名前の置き換え | M2 |
| Effect `zoom` | 削除（scale の別名） | `scale(…)` | M3 |
| `clamp`、wipe の `top` / `bottom`、blend_mode の `add` / `plus` | 削除 | `clip`、`up` / `down`、`addition` | M3 |
| morph_to の method の自動切り替え（morph.py `_resolve_method`。audit.py の呼び出しも直す。T30） | 削除 | `method="transport"` を書く | M3 |
| `audio_sources` の無い古いレイヤーキャッシュの救済（layercache.py） | 古いもの（陳腐）として扱う（cache='auto' はレイヤーを実行し直し、cache='use' は警告して続ける。作り直すのは cache='make'） | なし | M3 |

- `ken_burns` はカメラ M1 の後、`normalize_audio` の dynamic は音 M4 で消す（T16）。
- `manifest_version` は M2 で 2.0。案内用の受け口は作らない。
- 各領域が壊すもの（T3 の `time(name=)`・`until` の `offset` など）も `CHANGES.md` の同じ表に、入れた段で足す。
- 利用側が頼る私有名（`expr._UValue`・formula の3関数）と Object への後付けの属性は動かさない。

## 7. テストと受け入れ条件
どの段も:
- `pytest tests/test_snapshot.py tests/test_parallel_cmds.py tests/test_fx_dispatch.py` と `pytest tests -k golden` が update なしで通り、figure-hash の JSON が段の前後で同じ。
- 未使用 import と循環の検査が通る。段の終わりに `pytest tests/` と `--realrender` の選抜。

段ごと:
- M0: describe の差分は `methods` と constraints の追加だけ。
- M1: src の中で `__new__` を参照するのが `_bare` の中だけ（`Object.__new__(Object)` の手組みが残らない。例外は expr.py の str / float の派生の `super().__new__`。`tests/test_object_bare.py` がソースを走査）。`vars(Object._bare(…))` と `vars(Object(画像))` のキーが同じ。
- M2: `api_surface.txt` の差分が §6 の M2 の行と同じ。fx_* に上の小物の定義が無い。`fk.dur` は 0 で ValueError・`zero=True` で 0.0・負と 3600 超は ValueError。`fk.plate` の Sprite が今の chart の札と画素まで同じ（明るい板・暗い板）。`renderer_draw` は最後のコマの後に `make` を呼び直す。利用側の動画プロジェクトの進行中の1本で、直す前に控えた全章の鍵が直した後も同じ。
- M3: 消した名前はエラー（`tests/test_errors.py`）。test36 は scale の書き方に直し、スナップショットは変更なし。Effect の件数（CLAUDE.md・test_issue17_docs）を直す。
- M4: スナップショット全件・並列の控え・音声のテストが変更なしで通る。

## 8. 段階
| 段 | 大きさ | いつ（T17） |
|---|---|---|
| M0 物差しと名前の決まり | 小 | P0 の最初 |
| M1 `Object._bare` | 小 | P0（base M2 が属性を足す前） |
| M2 図の口と framekit の小物 | 小〜中 | P0（図を広げる段の前） |
| M3 別名を消す | 小 | P0 |
| M4 音声グラフ | 中 | P4（音 M1 の後、音 M3 の直前）。**実装済み**（下の「M4 で決めた細部」） |

M1〜M3 は互いに独立（M0 の後）。

### M4 で決めた細部（実装済み）
- `audiograph.py`（project を第1引数に取る自由関数。import は project → audiograph の一方向、SCC の外）。`_build_ffmpeg_cmd` は `_audio_inputs`（音声を出す Object と、元素材から取る音声専用の入力）と `_build_audio_graph`（filter_complex の部品と -map する出力ラベル）を呼ぶだけ。部品は映像チェーンの部品の後ろへそのまま足す（並び順も文字列の一部）。
- 中は段ごとの関数: `_duck_plans` → `_object_chains` → `_duck_graph` → `_mix_labels` → `_normalize_tail`。音の M3 の系列の測定は `_mix_labels` の代わりに組を分けて測る段を差し込めば済む形にした。
- loop の補助（Project のメソッドだった `_build_aloop_filter`・`_loop_body_bounds`・`_loop_trim_duration`）も音声チェーンからだけ呼ばれるので移した（別名は残さない）。`_loop_trim_duration` の `max` は project.py と同じ `expr.max`。チャプター・draft・出力形式の引数（`_encode_args`・`_aac_audio_args`）は project.py に残した。
- 確かめ方: 全スナップショットの spec（140）の dry_run の main・cache、並列のチャンク2つ・音声レグ・linear の測定パスのコマンドを移す前後で JSON に書き出し、バイト一致。project.py は 2686 行 → 2341 行。

## 9. やらないこと・後回し・ユーザに決めてもらうこと
やらない: compose.py、`cache._artifact_action`、manifest の説明の二重書き消し、cmap の読み取りの統合、属性の代入の見張り、`__slots__`、図の自動の尺の統一、`_Renderer` の基底クラス、pytest-xdist。

ユーザに決めてもらうこと: なし（`series(tag=)` の改名は T25、`fk.plate` の既定の板は T20 で決まった）。

## 10. 採らなかった案と理由（短く）
- 「先は M0 だけ」: 手組みと `t` / `at` の混在が増す。
- 「触る図だけ改名」: glint に `t` が残る。
- 「`appear="at"` も直す」: 値は鍵に入る。

## 11. 他の領域との取り決め（裁定の番号を引く）と、未解決
取り決め:
- **T1・T2・T19**: 時刻の名前は §3。`fk.sec` に Cue の受け口は作らない。
- **T3・T4・T6・T27**: 名札・part・`_scope`・`_scene`・`_generated_dims` の属性は、足す段が `_init_fields` に足す。
- **T7・T8・T13・T17・T24**: §4「他の段が行う整理」と §8。
- **T10・T11・T20・T21**: `fk.text_meta` は残す。`fk.plate`・`fk.cut_path` は refactor M2 が作る。`fk.build(parts=)` は base M2。`fk.text_part`・`fk.at_sec`・`fk.dur_sec`・`fk.build(make=)`・`fk.callout`・`fk.label_plate` は無い。
- **T16**: annotate の `t` → `at` は refactor M2（P0）が済ませる。doc M1 は改名済みが前提。
- **T25**: chart の `series(tag=)` → `series(readout=)` は M2（§6）。
- **T29**: `_piecewise_tree` は scene M5 が移す。

- **T19**: `validate._require_span` は refactor M2 が作る。
- **T11・T30**: `_finalize_hold_object` に `hit=`・`extra_cmds=` を足すのは map M4。

未解決: 無し。
