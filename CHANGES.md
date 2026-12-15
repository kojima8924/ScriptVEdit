# 壊す互換の記録（CHANGES）

scriptvedit は後方互換を守らない（古い API を残すための受け口は作らず、古い書き方は
必ずエラーで止める。黙って別の絵にはしない）。利用側のスクリプトに直しが要る変更は、
下の表に1行ずつ載せる。

## 書き方

- 1行 = 1つの変更。列は「変える前 | 変えた後 | 利用側の直し方 | 段」。
- 段は、その変更を入れた開発の段の名前（`refactor M2`・`base M3` など。段の一覧は
  `docs/plan/README.md` の §4）。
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
