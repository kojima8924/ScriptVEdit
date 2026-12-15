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
