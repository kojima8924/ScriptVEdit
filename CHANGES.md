# 壊す互換の記録（CHANGES）

scriptvedit は後方互換を守らない（古い API を残すための受け口は作らず、古い書き方は
必ずエラーで止める。黙って別の絵にはしない）。利用側のスクリプトに直しが要る変更は、
下の表に1行ずつ載せる。

## 書き方

- 1行 = 1つの変更。列は「変える前 | 変えた後 | 利用側の直し方 | 段」。
- 段は、その変更を入れた開発の段の名前（`refactor M2`・`base M3` など。段の一覧は
  `docs/plan/README.md` の §4）。開発の段の外から取り込んだ変更（別の枝のコミットの merge）は「取り込み（コミット）」と書く。
- **段を入れるコミットで、その段の行を足す**（後からまとめて書かない）。行は段の順に
  下へ足していき、前の行は書き換えない。
- 利用側の直し方は、書き換えの形（`t=` → `at=` など）か「なし（作り直されるだけ）」を書く。
  出力（スナップショット・キャッシュの鍵・図の金型）が変わる変更は、そのことも書く。
- 何も壊さない段は行を足さない（例: refactor M0 は物差しを足しただけで、表は空のまま）。
- 引数の名前・並び・既定値の変更は `tests/snapshots/api_surface.txt` の差分にも出る。
  その差分と、ここの行が食い違わないようにする。

## 表

| 変える前 | 変えた後 | 利用側の直し方 | 段 |
|---|---|---|---|
| annotate・glint・globe・flow（flow_graph・flow_tree）・slots の時刻 `t` | `at` | keyword の `t=` を `at=` へ（位置で渡す所はそのまま） | refactor M2 |
| `globe.spin(t0, t1, …)` | `spin(at, until, …)` | 名前で渡す所だけ `t0=` → `at=`・`t1=` → `until=` | refactor M2 |
| 終端 Effect（morph_to・explode_to・assemble_from・fly_to）の `delay`・`duration`、`freeze_frame(at, duration)` | `at`・`dur` | 名前の置き換え（`delay=` → `at=`・`duration=` → `dur=`） | refactor M2 |
| chart の `series(tag=)`（今の値の札） | `series(readout=)`（鍵の中のキーは `tag` のまま） | 名前の置き換え | refactor M2 |
| Effect `zoom`（scale の別名） | 削除 | `scale(…)` へ（`zoom(v)` → `scale(v)`、`zoom(from_value=a, to_value=b)` → `scale(lambda u: lerp(a, b, u))`。from_value の既定は 1）。同じ Effect になるので出力・鍵は同じ | refactor M3 |
| `clamp`（clip の別名）、wipe の `top` / `bottom`、blend_mode の `add` / `plus` | 削除 | `clip`、`up` / `down`、`addition` | refactor M3 |
| morph_to の method の自動切り替え（method を書かずに transport のキーを渡すと transport。morph.py の `_resolve_method`。audit.py の呼び出しも直した） | 削除（method を書かなければ既定の sdf。transport のキーだけを渡すと構築時に ValueError） | `method="transport"` を書く（method を書いた呼び出しの出力・鍵は同じ） | refactor M3 |
| `audio_sources` の無い古いレイヤーキャッシュの救済（再生時に記録済みの素材を probe して音声の控えを補う。layercache.py） | 古いものとして扱う（cache='auto' はレイヤーを実行し直し、cache='use' は再生成を促す警告を出して続ける） | なし（`cache="make"` で作り直される） | refactor M3 |
| `p.marker` の未定義のアンカー名（レンダ時に ValueError） | RuntimeError（アンカーの解決と同じ。近い名前の候補と定義済みの一覧つき）。型違いの time（bool・list など）は ValueError → TypeError | `except ValueError` で受けていたら RuntimeError へ（出力・鍵は同じ） | base M1 |
| `until`・`show_until`・`pause.until` の時刻はアンカー名（文字列）だけ。数値・`True`・空白だけの文字列は「未定義のアンカー」の RuntimeError、`None`・`0`・空文字は黙って無視（until なし）、list などは TypeError（unhashable） | 秒（数値）・アンカー名・Cue を受ける（`until(3.0)` は 3 秒まで）。`None`・bool・list などは TypeError、空や空白だけの名前・負や NaN の秒は ValueError。`until(0)` は Object なら 0 尺の RuntimeError、`pause.until(0)` は間を空けない | `until(None)` などで until を外していたら、その呼び出しを消す（アンカー名で書いた呼び出しの出力・鍵は同じ） | base M1 |
| `obj @ ''`・`obj @ '  '`（空や空白だけのアンカー名）は、レンダ時に「@ に指定されたアンカーが未定義です」の RuntimeError | `@` を書いた時点で ValueError（until・show_until・pause.until・p.marker・`anchor(名前, at=)` と同じ受け口の検証） | 名前を直す（空の名前は前から解けない。ほかの書き方の出力・鍵は同じ） | base M1 |
| `@ '名前'` の名前を通って開始時刻が自分に戻る参照（`a @ 'b.start'` と `b @ 'a.start'`、`a @ 'a.start'` など）は、値が動かなければ黙って置かれ（0 秒など）、動き続ければ「タイムライン解決が収束しませんでした」 | 開始時刻の循環の RuntimeError（関係するアイテムの列つき。`>>`・`@ Cue`・`anchor(名前, at=)` と同じ検査） | 参照の向きを直す（循環した時刻は1つに決まらない。循環しないプロジェクトの出力・鍵は同じ） | base M1 |
| fly_to の輸送の計算（`morph_flight._sliced_ot_flow` が float32・BLAS の積和・不安定ソート。`cache._FLIGHT_VER` 2） | float64・固定した積和の順・安定ソート（`_FLIGHT_VER` 3） | なし（fly_to の flight の生成物が作り直される。BLAS の積和の順で粒の対応が入れ替わっていたのを止めたので、粒の軌跡と焼いた動画の余白が変わる。金型 tests/golden/flyto/ と test129・test130 の鍵が変わる） | 取り込み（origin/master 39958fa） |
| framekit の `to_rgba8` は透明な画素の RGB を OpenCV の float の 0 除算に任せていた（版によって inf になり、透明な穴に白い RGB が残った。`_FRAMEKIT_VER` 2） | 8bit で消える画素の RGB を明示して 0 にする（`_FRAMEKIT_VER` 3） | なし（全部の図の frames の .mov の鍵が変わり作り直される。0 除算が 0 を返す OpenCV では画素は同じ） | 取り込み（origin/master 39958fa） |
| 並列レンダの .mkv 出力の音声レグは .m4a（stream copy で AAC の初期遅延が落ち、デコードした音声の頭に 1024 サンプル余分に残った） | .mkv の出力だけ音声レグを .mka にして初期遅延を CodecDelay で保つ（mp4 / mov と区間結合は .m4a のまま） | なし（並列で書いた .mkv の音声の頭が1本レンダと同じになる） | 取り込み（origin/master 39958fa） |
| `obj.time(秒, name="x")`・`group(…).time(秒, name="x")`（アンカー `x.start` / `x.end` を張る。場面の中でも `x`） | 削除（`name` を渡すと TypeError） | `obj.tag("x").time(秒)`（group は先頭のメンバーに `tag`）。場面・`with tag` の中では ID が `場面/x` になるので、参照する名前も `場面/x.end` へ。同じ Object の名前の付け直しは ValueError（名札は1つ） | base M3 |
| 場面のアンカー `scene:名前`・`scene:名前.end`（scene.start / scene.end の Cue もこの名前）。場面の名前どうしの重複だけを見ていた（別のレイヤーの同名は RuntimeError） | `名前.start`・`名前.end`（ID は名札と同じく文脈＋名前）。場面の名前は名札の ID と同じ名前空間で、同じ文脈の名札の葉・場面の名前と重なれば ValueError（別のレイヤーでも）。古い名前を引くと今の名前の候補つきの RuntimeError | `'scene:名前'` → `'名前.start'`、`'scene:名前.end'` → `'名前.end'`。場面と同じ名前の名札は別の名前へ。場面を含むレイヤーキャッシュ（base M3 より前に作ったもの）は `cache='make'` で作り直す | base M3 |
| `until(名前, offset)`・`show_until(名前, offset, *, priority)`・`pause.until(名前, offset)`（Group.until も） | offset を削除（渡すと TypeError）。until の秒はどの書き方でも 0.0 を足した float | `until(cue(名前) + 秒)`・`until(obj.end - 秒)`。前に `until("a.end", 1)` のようにアンカーの値もずらしも整数だった所だけ、秒が int から float になる（絵は同じ。コマンドの文字列と鍵が変わりうる） | base M3 |
| `p.audit()`・`render(strict=True)` の指摘の行は `[code] 文`。名札（`obj.tag`）を付けた Object の指摘の文は表示名（`text('…')`・ファイル名）で始まる | 行は `⚠ [code] 分:秒–分:秒 文`（Object に付く指摘は dict にも `start`・`end`・`ref` が付く）。名札を付けた Object の指摘の文は名札の ID で始まる。読み上げない字が 1 秒未満しか見えないと新しい info `text-too-brief` が出る（warning は増えない） | strict の例外の文・`format_report` の文を照合していたら新しい形へ。`text-too-brief` が要らなければ `configure(audit={"levels": {"text-too-brief": "off"}})`（出力・鍵は同じ） | audit M1 |
| `scriptvedit.audit` の `_is_backdrop`・`_sounding_intervals`・`_audio_window`・`_has_time_shift`（計画の点検の内部の関数。BGM 役 ＝ duck_under か loop を持つ音声） | `scriptvedit.filters.audio` へ移した（別名は残さない）。`_is_backdrop` は `_is_bed` に改名し、BGM 役に mute を持つ音声も入る。`_sounding_intervals` は mute(db=None) の無音の区間を引く | 内部の関数を import していたら `from scriptvedit.filters.audio import _is_bed, _sounding_intervals` へ（mute を使わないプロジェクトの出力・鍵・点検の指摘は同じ） | audio M1 |
| annotate の `dim(rect, at=0, *, amount=0.6, pad=8, dur=0.3)` | `focus(rect, at=0, *, dim=0.6, shape="rect", feather=0, pad=8, dur=0.3)`（`shape` は rect / ellipse / band、`feather` は縁のぼかし px）。`dim` の名前は残さない（`a.dim` は AttributeError、`amount=` は TypeError） | `a.dim(r, amount=x)` → `a.focus(r, dim=x)`（`dim(None, at=)` → `focus(None, at=)`）。矩形・鋭い縁の focus は dim の頃と同じ画素・同じ鍵（作り直されない） | doc M2 |
| `p.audit()` は読み上げない字の速さを見ない。`obj.part(size=)` の字の大きさを見ない | 読み上げない字が 20 字以上で 8 字/秒を超えて見えると新しい `unread-too-fast`（`part(spoken=False)` の字か、読み上げる字（字幕・narrate・`part(spoken=True)`）のある Project では warning。ほかと `part(skim=True)` は info）。`part(size=)` の字にも `text-too-small`（warning / info）。annotate の札（label1…）・`fk.build(parts=)` の字も対象 | strict の利用側は字を減らすか見せる秒を延ばす。流し読みでよい字は `part(skim=True)`、読み上げる字は `part(spoken=True)`。数は `configure(audit={"unread_cps": …, "unread_min_chars": …})`、要らなければ `configure(audit={"levels": {"unread-too-fast": "info"}})` か `'off'`（出力・鍵は同じ） | audit M2 |
| `p.audit()` は `obj.part(rect=)` の字の位置を見ない。レイヤーキャッシュから再生したレイヤーについて何も言わない | 画面と同じ寸法の生成物（stills・frames・図・text_image）で配置・寸法の op が無く、カメラの world のメンバーでない Object の part の矩形を画面の px として、画面の外へ出ると新しい `text-outside-safe`（warning。安全域（各辺 2.5%）から出るだけなら info）、字どうしが 0.3 秒以上同時に見えてあきが max(12px × 高さ/1080, 0.5 × 小さい方の size) より狭い・重なると新しい `text-crowded`（warning。不足 1px 以内は info）。再生したレイヤーごとに `layer-cache-uninspected`（info） | strict の利用側は字を内側へ寄せる・離すか出す時をずらす。同じ塊の字は `part(block=…)`、あきの下限は `configure(audit={"text_gap": …})`、要らなければ `configure(audit={"levels": {"text-crowded": "info"}})` か `'off'`（出力・鍵は同じ） | audit M3 |
| Effect `ken_burns(from_rect, to_rect, easing=None)`（矩形 `(x, y, w, h)` の間を動的な scale と crop でパン&ズームし、出力を矩形の寸法の絵にする） | 削除（import は ImportError、レイヤーの中の呼び出しは sc.zoom の書き方を案内する NameError）。場面のカメラの `dur=0` のカットの直後に同じコマから動き出せるようにした（前は「重なり」の ValueError） | `with scene(名前, 尺) as sc:` の中で `img = Object(…).show(尺)` を作り、`sc.zoom((img, (x0, y0, x1, y1)), dur=0)` → `sc.zoom((img, 矩形2), at=0, dur=尺, easing="ease_in_out_quad")`。矩形は `(x, y, w, h)` → `(x, y, x + w, y + h)`。カメラは見る範囲を画面いっぱいに映す（ken_burns の絵は矩形の寸法で画面の中央）。出力・鍵は変わる（チェックポイントは作らず本レンダの perspective）。見る範囲が画面より小さいと `p.audit()` の `camera-upscale`（warning）が出るので、`render(strict=True)` で止めたくなければ寄りを浅くするか `p.configure(audit={"levels": {"camera-upscale": "info"}})` にする | scene M3 |
| `sc.screen(obj)`・`p.audit()` は寄りの倍率を見ない | `sc.screen(obj, on=None, anchor="center")`（on の点に anchor を合わせて固定する）。カメラつきの場面で、メンバーが見えている間の寄りの倍率 × メンバーの定数の scale が 1.5 を超えると新しい `camera-upscale`（warning） | strict の利用側は `scene(size=)` で world を大きくして図を world の px で描くか、寄りを浅くする。要らなければ `configure(audit={"levels": {"camera-upscale": "off"}})`（on を使わない Project の出力・鍵は同じ） | scene M3 |
| `p.audit()` の `text-outside-safe`・`text-crowded` は画面と同じ寸法で配置・寸法の op が無い Object の部品だけを見る。動きの途中に出る字・カメラで引いた場面のメンバーの字の大きさを見ない | 矩形を時刻表（`p.timetable()` と同じ表）から読み、精度が exact の部品（定数の `move`・`scale`・`resize` つき、寸法の違う絵も）と `text_image` の矩形を見る（新しく warning が出うる）。読み上げない字が持ち主の動き・カメラの `sc.zoom` の途中で出ると新しい `label-during-move`（info）。カメラのメンバーの `text_image`・部品の字の `text-too-small` は場面で一番引いた倍率を掛けた大きさで見る（新しく warning / info が出うる） | strict の利用側は字を内側へ寄せる・離す・大きくするか、`configure(audit={"levels": {code: "info"}})` か `'off'`（出力・鍵は同じ） | audit M4 |
| `blend_mode` の透明キャンバスの尺（`color=…:d=`）は Project の総尺 | 表示の窓の終わり（表示の終わり＋2コマ。尺の未確定の Object だけは総尺のまま）。窓の後はキャンバスが尽きるが、maskedmerge の enable の外なのでベースが素通しになり画素は同じ | なし（blend_mode を使う Project の dry_run のコマンド・`render_key()` が変わる。スナップショットは test78 だけが変わった）。`p.audit()` に info の `segment-whole`・`scene-off-grid`・`segment-straddler` が加わり（場面のある Project だけ。段階的な書き出しの区切りの注意）、時刻表の `segments` が区間で埋まる（前は空） | base M4 |
| カメラつきの場面を含むレイヤーの `cache=` は ValueError。`render(incremental=True)` はカメラつきの場面があると全体を1区間（`p.audit()` の info `segment-whole`） | `cache=` で場面の画ごと焼き、再生ではカメラを掛け直さない（時刻表の場面の moves・矩形・screen はメタの控えから出る）。段階的な書き出しはカメラつきの場面も場面の頭で区間に切る | なし（カメラつきの場面のある Project の段階的な書き出しの dry_run のコマンド・区間の鍵・時刻表の `segments` が変わり、`segment-whole` が出なくなる。カメラの無い Project・`incremental` を使わない書き出しのコマンドは変わらない） | scene M4 |
| `normalize_audio(target, *, true_peak, lra=11, limiter, sample_rate, mode="dynamic")`（既定は1パスの loudnorm。`mode="linear"` で測定 → 一定の増幅） | `normalize_audio(target=-14, *, true_peak=-1.5, limiter=True, sample_rate=48000)`。正規化は測定 → 一定の増幅だけ（旧 linear と同じ）。`mode`・`lra` を渡すと TypeError | `mode="linear"`・`lra=…` を消す（`normalize_audio(-14, mode="linear")` → `normalize_audio(-14)`）。旧 linear の呼び出しは出力・鍵とも同じ（from_project の webm も命中する）。旧 dynamic（mode を書かなかった呼び出し）は音が変わる: main の `loudnorm=I=…` が `volume=<測定した増幅>dB` になり、dry_run の cache 側に測定コマンドが載る（render_key・スナップショット test57・from_project の webm が変わる） | audio M4 |
