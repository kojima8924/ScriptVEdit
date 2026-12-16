# 領域の方針: 資料の照らしと札（annotate の拡張）
全体の方針は README.md、領域をまたぐ決まりは README.md の §5（裁定 T1〜T30）が正。

結論: annotate は「平らな紙を照らす・隠す・札を添える」までを持つ。メソッドは 4 → 5（`dim` を `focus` に改名して広げ、`label` を足す）。傾きは場面のカメラが持つ（T9。決定済み）。判の部品・字の検出・控えファイルは作らない。

## 1. ねらい
- 新しさ: 画像の画素座標（か名前）で指した矩形に、囲み・下線・照らし（縁のぼかし・楕円・帯・ピント）・札が付き、寄っても付いてくる。
- 利用者に起きること: 「行だけ残して暗く」「光の帯」「ピント送り」「引用の上に札」「氏名を隠す」が annotate 1個で書ける。
- 傾いた紙面（原文に線 → 傾けて訳）は、平らな annotate をカメラが傾けて見る。

## 2. 書き方
```python
t0 = say.start - 1.0  # 図の 0 秒（Cue）
R = {"quote": (212, 380, 1180, 470), "name": (40, 90, 300, 150)}
a = annotate("shots/doc.png", rects=R, hide=["name"])  # 氏名を隠す
a.focus("quote", at=1.0, shape="band", feather=40)  # 行の帯の外を暗く
a.underline([L1, L2], at=say.at("語") - t0)  # 2行を順に。Cue − Cue = 秒
a.label("quote", "2019年の声明", at=1.2)
a.zoom("quote", land=say.at("声明") - t0 - 0.7, dur=2.5)  # 語の 0.7 秒前に着地
doc = a.build() @ t0
```
```python
a.focus("body", at=0, dur=0, dim=0, blur=10, shape="band", feather=260)
a.focus("title", at=0.5, dur=2, dim=0, blur=10, shape="band", feather=260)  # ピント送り
a.label(None, "AI生成", look="stripe", inside=True, align="end")  # None = 見えている範囲
```
```python
with scene("原文", 10) as sc:  # 傾きはカメラ（scene M6 の後）
    doc = a.build().show(10)
    mv = sc.zoom((doc, doc.figure.rect("quote", 0)), land=say.at("原文") - 0.5, dur=2, tilt=(24, 0))
    tr = text_image("訳: …", size=44).show(4) @ mv.end
    sc.screen(tr, on=(doc, (700, 480)))  # 立った札
```

## 3. ふるまいの決まり
- **時刻**（T1・T2）: 図の先頭からの秒で float だけ（`t` → `at` は refactor M2 で済み）。`dur=0` はカット: `at` 以降の最初のコマから終わった状態（5つのメソッドに共通）。
- **zoom(rect, at=None, \*, land=None, dur=1.0, easing="ease_in_out_cubic")**: `land` は寄り終える秒。`land` だけなら at = land − dur（負は ValueError）。`at` と `land` の両方なら dur = land − at（負、または dur を 1.0 以外にして食い違えば ValueError）。どちらも無ければ at=0。`land` は zoom だけ。
- **矩形**: 4つ組か `rects=` の辞書の名前。知らない名前は近い名前つきの ValueError。underline は矩形の並びも受け、1行ずつの下線へ展開する（行 i は dur × 幅 i ÷ 幅の合計の秒で、前の行の終わりに始まる）。`figure.rect(名前か矩形, t)` と `figure.rects`（名前 → 元の画像の px）を出す。
- **focus(rect, at=0, \*, dim=0.6, blur=0, shape="rect", feather=0, pad=8, dur=0.3)**
  - 形は2つの数で持つ。ρ = 角を楕円の弧（半径 ρ·w/2, ρ·h/2）で丸める率、e = 左右の端を見えている範囲の外まで延ばす率。rect = (0, 0)、ellipse = (1, 0)、band = (0, 1)。
  - focus から focus へは全部の値（矩形・pad・ρ・e・feather・dim・blur）を補間する。`focus(None)` は効き目だけ戻す。区間の重なりは ValueError。
  - 重み w（穴の中 0、外 1）: 縁から外への距離 d で、feather > 0 は smoothstep(d / feather)、0 は画素の被覆率。d は辺では正確、角では放射方向の近似。
  - 合成: blur > 0 ならぼかした絵（σ×1/3・2/3・1 の3段）を w で混ぜ、黒を dim·w で重ねる。穴の中は変えない。`dim=0` かつ `blur=0` は ValueError。
  - feather・blur・pad は図のキャンバスの px（図の中の寄りで変わらない）。
- **hide**（`annotate(hide=[矩形か名前, …])`）: 元の画像の px で 14px の升目の平均 → σ 14/3 のぼかし。時刻は無く、寄っても外れない。画像の外は ValueError。
- **label(rect, text, at=0, \*, side="top", align="start", inside=False, look="plate", size=36, gap=8, dur=0.25, until=None, \*\*fmt)**
  - 大きさは一定で、位置だけ矩形を追う（図の中の寄りの間も消さない）。`rect=None` は見えている範囲。focus は掛からない。
  - side は top / bottom / left / right、align は辺に沿って start / center / end。矩形の縁から外へ（`inside=True` は内へ）gap px。
  - `look`: plate は `fk.plate`（T11・T20）。stripe は板の外へ 0.35×size 張り出した黄 `#f2c200` と黒の 45° の縞（`fk.hatch`。線 0.3×size・間隔 0.6×size）。fmt は `fk.label` の書式。
  - 置く側は build で1回決める: 出ている間の全コマでキャンバスに収まる最初の候補（指定の側の外 → 同じ側の内 → 反対の側の外）。無ければ警告して内へ寄せる。札どうしの重なりも警告。
  - 出方は box と同じ。矩形が見えている範囲に掛からないコマは描かない。切り出しが止まっているコマは整数の位置。
  - 申告（T4・T10）: `fk.text_meta` と、札ごとの `parts`（name は積んだ順の `label1`…、`at` は現れ終わる秒、`until`、`text`、`size`、`spoken=False`。`rect` は出ている間に切り出しが動かない札だけキャンバスの px、動く札は None）。
- **描く順**: 画像（hide 済み）→ focus（ぼかし → 暗く）→ 画像の枠 → box・underline → label。
- **カメラの下で**（T9・T12）: 図の中の札は紙と一緒に拡大され、傾く。立ったままの札は別の Object を `sc.screen(obj, on=(doc, 点))` で、動きの着地の後に出す。的は `(doc, doc.figure.rect(名前, t))`。カメラで寄る資料は `annotate(size=)` を大きく作る。
- **寄りの重さ**: 図の中の寄りは、動く間の .mov が1コマ約 1.4〜2.0MB（実測）。図の zoom は数秒まで、長い流しはカメラ、と README に書く。

## 4. 中の作り
前提: refactor M2（`at`・`fk.sec`・`fk.dur`・`fk.renderer_draw`・`fk.plate`）、base M1（Cue）・M2（part と `fk.build(parts=)`。T21）、`validate._require_span`（T19）。
- `framekit.py`
  - `plate` は refactor M2 が作った物を使う（T20: `fk.plate(fn, content, *, fill=None, width=None, **fmt)` → Sprite。既定の板は `_PLATE`、太さの既定なし）。この領域では作らない。
  - `blur(src, sigma)`（M3）: 事前乗算のまま。端は複製。
- `fx_annotate.py`
  - `annotate()` に `rects=`・`hide=`。`Annotate._resolve_rect` が名前と並びを解いて `_rect` へ渡す。
  - 長さは `fk.dur(…, zero=True)`。`_progress(t, t0, dur)`（dur=0 は t ≥ t0 で 1）で `_crop_at`・`_dim_at`・`_mark_state` の割り算を置き換える。dur > 0 の分岐（`t <= 開始` は前の状態）と式は今のまま、dur=0 だけ `t < 開始` で分ける（今は ZeroDivisionError）。
  - `zoom` の `land` は `validate._require_span(fn, at, land, dur, 1.0)` → (at, dur) で始まりへ解いてから今の検証へ（T19）。
  - `dim` → `focus`。`_dim_at` は (矩形, pad, dim, ρ, e, feather, blur) を返す。
  - `label`: Sprite は呼んだ時点で作り、spec と別に持って `fk.build(fonts=)` へ渡す。鍵の dict には Sprite を入れず（`fk.norm` が TypeError）、札ごとに `Sprite.sig` と置き方（矩形・時刻・side・align・inside・look・gap）を入れる。`_label_side`（build のとき）と `_label_pos(spec, lab, t)` は標準ライブラリだけで書き、描画と申告が共用する。
  - `_Renderer.__init__` が hide を取り込みの最初（縮める前）に、どの矩形も元の画像から作って貼る（順に依らない）。
  - `_Renderer._dim` → `_focus_layer`。ρ = e = feather = blur = 0 は今の被覆率の外積のまま（同じ画素）。
  - ぼかしは `_base` と別の層: 見えている範囲の外 3σ まで画像を写す → `fk.blur` → 見えている範囲で切る → 枠（紙の端が余白へにじまず、枠線がぼけない）。`fk.layer_cache` に (crop, σ) で持つ。
  - `frame(t)` の署名に focus の全部と札の位置・不透明度を、`_end_time` に札の終わりを足す。
- 選択肢は `validate._require_choice`、警告は `warn._warn`。SCC は増えない。
- 文書: docstring、README・CLAUDE.md §5 の annotate の節、`manifest_data.py`、`CHANGES.md`。

## 5. 鍵・dry_run・キャッシュ・版定数
- **版は上げない**（`_ANNOTATE_VER`・`_FRAMEKIT_VER`）。旧来の入力は画素も params も同じ。鍵の中の名前は据え置き（`dims`・`amount`・`"t"`）、新しいキー（`hide`・`labels`・focus の ρ / e / feather / blur）は既定と違うときだけ入れる。
- 入れた後で、描き方や鍵に入らない決め方（札の側・ぼかしの段・距離の近似・縞の寸法）を変えたら `_ANNOTATE_VER`、板の既定なら `_FRAMEKIT_VER` を上げる。
- 同一出力なら同一鍵: 名前は解いた数値、shape は (ρ, e)、`land` は解いた始まり、underline の並びは展開した印、hide は並べ替え。札の決まった側と part は入れない。
- dry_run は draw を呼ばず、cold / warm で同じ。
- 金型に focus（楕円・帯・blur）・hide・label（plate・stripe）を足す。スナップショットに札つきの1件（番号は実装時。`_FIGURE_FONT_DEPENDENT_TESTS`）。skip の理由に「フォント」。

## 6. 壊す互換
- `a.dim(r, amount=x)` → `a.focus(r, dim=x)`（M2。`CHANGES.md` に足す）。`t=` → `at=` は refactor M2（P0）。
- 利用側に annotate の呼び出しは無い。自前の部品の載せ替え（静止画 = `dur=0` で積む、隠す = `hide=`、出典 = `label(None, …)`）は利用側の作業。

## 7. テストと受け入れ条件
テストは `tests/test_fx_annotate.py`（エラーは `test_range_errors`）。
- 既存の金型4枚と annotate のテストが、版も金型も変えずに通る（直すのは dim → focus だけ）。chart の金型も通る（`fk.plate`）。
- dur=0: at のコマが終わった状態で、1つ前は前の状態（5つのメソッド）。
- zoom: `land=3, dur=1` と `at=2, dur=1` が同じ鍵。land のコマ以降は同じ絵で直前は違う。land < dur・食い違う3つ組は ValueError。
- focus: ①どの形でも穴の中の画素が focus なしと一致（移りの途中も）②rect と band で、d = feather/2 の暗さが dim/2 ± 2/255、d ≥ feather で dim ③ellipse の縁が真の楕円から 1px 以内で、外へ単調 ④blur つきで余白の α が 0 のまま、枠線が blur なしと一致。
- hide: 矩形の外は不変。中の 1px の市松が消える。寄っても同じ範囲が隠れる。
- label: 全コマでキャンバス内。zoom の間 `figure.rect` からの相対位置が一定。`obj._text_image` と `obj._parts` に字が届く（止まった札は rect つき、動く札は None）。
- 順に描いたコマと単独で描いたコマが画素まで一致（ぼかし・札を含む）。
- 鍵: 名前と数値・積む順・既定値の明示・underline の並びと1行ずつ、で同じ。字を変えると変わる。cold / warm の dry_run が一致。
- エラー: 知らない名前・区間の重なり・dim=0 かつ blur=0・空の字・画像の外の hide・知らない選択肢。
- 重さ: 1600×900 で、ぼかしつきの寄りのコマが中央値 400ms 以下（手元で測る）。
- `api_surface.txt` の差分が dim → focus・label・`land`・`rects`・`hide` だけ。
- M4: 名前つき矩形を的にしたカメラの寄りの着地で、矩形の中心が画面の中心 ±1px。見本のコマを目で見る。

## 8. 段階（README §4 の P2・P3）
- **M1（中。P2）** label（refactor M2 の `fk.plate`）・`parts` の申告・`land`・`dur=0`・名前つき矩形・underline の並び。到達点: 引用に札が出て、語の 0.7 秒前に寄り終える資料。
- **M2（中。P2）** focus（改名・shape・feather）と hide。M1 と独立。到達点: 行だけ残して暗く、楕円、光の帯、氏名を隠す。
- **M3（中。P2）** `fk.blur` と focus の blur。M2 の後。到達点: 平らな紙のピント送り。
- **M4（小。P3。見本と文書だけ）** scene M3・M6（傾き）と小さな図 M2（`framed_text`）の後。見本: 原文に線 → 傾けて訳、斜めの紙面でピント送り、長い流し、判（`framed_text` ＋ `rotate`）。**実装済み**（下の §8.4。本体のコードは変えていない）。

### 8.1 M1 で実装して決めた細部（実装は `fx_annotate.py`）
- **dur=0**: `_started(t, t0, dur)` と `_progress(t, t0, dur)` の2つで分ける。dur > 0 は今までどおり（`t > t0`・`(t − t0) / dur`）、dur=0 だけ `t ≥ t0 − 1e-9`（コマの時刻と書いた秒の浮動小数の誤差の分だけ手前も含む）。dim / zoom の区間の重なり（`_overlaps`）は dur=0 を点として見て、同じ秒の点どうし・区間の始まりの点も ValueError（どちらを先に効かせるかが決まらない）。
- **land**: `at` と `land` の両方を書いて `dur` が既定の 1.0（数の 1.0 と等しい）なら、`_require_span` へ dur=None で渡す（明示の `dur=1.0` も同じ扱い）。どちらも無ければ at=0。
- **名前つき矩形**: `annotate(rects=)` は書いた順の dict に検証して持つ（鍵には入れない）。名前はメソッドの rect・`crop=`・`figure.rect` で受け、`figure.rects` は {名前: float の tuple}。知らない名前の文には、ある名前の一覧と `state._suggest_hint` の近い名前を付ける。
- **underline の並び**: 要素がどれも str・list・tuple の並びを並びと見なす（4つの数は1つの矩形）。行 i の始まりは前の行の始まり + 前の行の dur（`t = t + d` で足す。1行ずつ書いたときと同じ浮動小数）。1つだけの並びは展開しない（dur × 幅 ÷ 幅の 1 ulp の差で鍵を割らない）。until は全部の行に同じで、各行の at より後でなければ ValueError。
- **札の置き方**: 候補は「指定の側・指定の内外 → 同じ側の内外の逆 → 反対の側の外」（inside=False なら §3 のとおり。inside=True は内 → 外 → 反対の外）。確かめるコマは、出ている間のうち出始めの数コマ・寄りの区間（前後 1〜2 コマ込み）のコマだけ（切り出しはそれ以外で動かないので、全コマで確かめたのと同じ）。どれも収まらなければ最初の候補の位置をキャンバスの内へ切り詰める（コマごと）。重なりの警告は、両方が出ていて描くコマで箱が交わったとき、組ごとに1回。
- **align と inside**: inside=True で align が start / end のときは、辺に沿っても gap px 離す（角に gap の余白）。外のときは辺の端にそろえる。
- **整数の位置**: 切り出しが止まっているコマ（`_crop_moving` が偽。dur=0 のカットも止まっている扱い）は `floor(x + 0.5)`。寄りの間は端数のまま（相対位置が一定）。
- **stripe**: 張り出しは `round(0.35 × size)` px の整数（板の Sprite を整数の位置に置くため）。縞の帯は角丸にしない（`fk.hatch` は矩形で切る）。帯は黄の塗りに黒の `fk.hatch`（angle=45・線 0.3×size・間隔 0.6×size）で、板（既定の `_PLATE`）をその上に置いた絵を描画役が1回だけ作る。
- **鍵の `labels`**: 札ごとに `sig`（Sprite.sig）・`rect`（解いた数値か None）・`t`・`dur`・`until`・`side`・`align`・`inside`・`look`・`gap`・`size`。札は積んだ順（描く順と part の名前に効く）。札の無い図の params にはキーを作らない。
- **part**: `at` は現れ終わる秒（`t + dur`。until がそれ以前なら `t`）。rect は「出ている間（until + 0.25 秒か図の終わりまで）に寄りの区間が掛からない・カットが中に無い」札だけ、現れ終わる秒の箱（整数）。一度も描かれない札（矩形がずっと見えている範囲の外・出始めが図の尺以降）は part も `fk.text_meta` も申告しない（後者は警告。鍵の `labels` には入る）。
- **見本**: 1600×1000 の文書の画像・size=(1280, 720) で、引用に下線と札、見えている範囲の右下に stripe、`zoom("quote", land=語の秒 − 0.7, dur=1.2)`。生成（エンコード込み）約 3.9 秒、.mov の各コマが draw_frame と一致。
- スナップショットは test142（`tests/layers/test142_annotate_label.py`。同梱フォントの ASCII の札。`_FIGURE_FONT_DEPENDENT_TESTS`）。金型は `label_plate`・`label_stripe`（同梱フォント）。

### 8.2 M2 で実装して決めた細部（実装は `fx_annotate.py`）
- **focus の形**: `_FOCUS_SHAPES` が shape → (ρ, e)。角の楕円の半径 ρ·w/2・ρ·h/2 の w・h は、pad で広げて e で延ばした後の穴の幅・高さ。e の延ばし先は左右それぞれ「穴の端と見えている範囲の端の外側の方」から feather + 2 px 外（e=1 で左右の縁が見えている範囲に掛からない）。
- **重み**: ρ = feather = 0（rect と band の鋭い縁）は dim の頃の「範囲 − 穴∩範囲」の正確な被覆率（band は e で延ばした矩形をそのまま使う。rect は dim と同じ画素）。それ以外は `_focus_weight` が画素の中心の符号つき距離 d から w を出す: feather > 0 は smoothstep(clip(d / feather, 0, 1))、feather=0（楕円の鋭い縁）は clip(d + 0.5, 0, 1)。d は辺では辺に垂直な距離、ρ > 0 の角は楕円の中心からの放射方向の近似 |p − c|·(1 − 1/r)（r は楕円で正規化した半径。0 の位置が真の楕円と一致し、外へ単調）、ρ = 0 の角は角の点からの距離。w は穴を feather（0 なら 1px）+ 1px 広げた箱の中だけ計算し、外は 1。穴の中の w は厳密に 0（focus なしと同じ画素）。
- **補間**: focus から focus へは矩形・pad・暗さ・ρ・e・feather を同じ smoothstep の進み具合で線形に補間する（rect → band は左右の端が見えている範囲の外へ伸び、ellipse → band は角の丸みが減りながら伸びる）。照らしていない所からは形・縁を次の focus の値にして暗さだけを増やし、focus(None) は暗さだけを減らす（減らし終えたら形も 0 に戻す）。
- **dim=0**: M2 では ValueError（「0 より大きく。戻すときは focus(None)」）。M3 で blur > 0 なら許す。
- **鍵**: `dims` の中の各 focus は dim の頃のキー（rect・t・dur・amount・pad）のままで、`rho`・`e`・`feather` は 0 でないときだけ足す（shape は解いた (ρ, e) で入るので、`shape="rect"` の明示は既定と同じ鍵）。focus(None) は dim(None) の頃と同じ形。`hide` はあるときだけ、並べ替えた数値の並び（`hide=[]` は無いのと同じ）。
- **古い名前**: `a.dim` は作らない（AttributeError）。`focus(amount=)` は TypeError。
- **hide**: 矩形に掛かる整数の画素の範囲（floor / ceil）を元の画像から取り、事前乗算の float で、範囲の左上の画素から数えた 14px の升目ごとの平均（端の升目は中の画素だけの平均）→ `cv2.GaussianBlur`（σ = 14/3・カーネルは σ から自動・端は複製。範囲の外の画素は混ぜない）。どの矩形も元の画像から作り、並べ替えた順に、取り込みの範囲へ貼る（重なっても積む順に依らない）。貼るのは端を複製して 2^n の倍数へ広げる前・面積平均で縮める前。hide の無い図は取り込みの手順を変えていない（画素も同じ）。受け口は矩形（か rects の名前）の並びで、4つの数をそのまま渡すと「並びで包む」案内の ValueError、文字列1つは TypeError、画像の外（±0.5px を超える）は ValueError。
- **金型**: `focus_ellipse`（楕円・鋭い縁）・`focus_band`（帯・feather 24）・`focus_mid`（feather つきの矩形から楕円へ移る途中）・`hide`（見出しの左と本文の右を隠して寄る途中）。どれもフォントを使わない。
- **見本**: 1600×1000 の文書の画像・size=(1280, 720) で、氏名の行を hide、1行の band → 語の ellipse（pad 14）→ 別の行の band（feather 60・dim 0.75。光の帯）→ その行へ zoom。生成（エンコード込み）約 4.4 秒、描画の中央値約 29ms・最大約 170ms（寄りのコマ）、.mov のコマが draw_frame と一致。楕円は pad 込みの矩形に内接するので、語の角まで明るく残すには pad を大きめにする。

### 8.3 M3 で実装して決めた細部（実装は `framekit.py` の `blur` と `fx_annotate.py`）
- **fk.blur(src, sigma)**: Sprite・uint8・事前乗算の float・PIL.Image を受け、`cv2.GaussianBlur`（ksize は σ から自動・`BORDER_REPLICATE`）で4チャンネルを同じ重みでぼかした新しい float32 を返す。σ=0 は値の同じ写し。負・NaN は ValueError。色を α で切る処理は入れない（重みが正なので超えるのは丸めの分だけで、`to_rgba8` が 255 で切る。切ると 1700×1000 で 1 回 約 30ms 重い）。
- **段の混ぜ方**: 重み w の画素は、w ∈ [(n−1)/3, n/3] で段 n−1 と段 n の間を線形に補間する（段 0 は `_base`、段 n は σ × n/3）。`base + f·(段 − base)` の形で順に掛けるので w = 0 の画素は1ビットも変わらない。w は範囲の被覆率を掛けない値（鋭い縁は 1 − 穴の被覆率、ρ / feather のある縁は `_focus_weight`）。w = 1 の所（穴のまわりの箱の外）はいちばん強い段をそのまま写し、補間は箱の中だけ（1600×900 で毎コマの補間が 約 120ms → 約 40ms）。
- **段の層**: 見えている範囲の画素の大きさの配列で、`fk.layer_cache` を段ごとに1つ（状態は (切り出し, σ, 段)。σ は 6 桁に丸めた値で描く）。写す範囲は見えている範囲の画素の外 ceil(3σ) px までで、画像が丸ごと掛かる画素（`_full_span`。warp_patch の双線形の標本が画像の外の透明を混ぜない画素）で止め、見えている範囲に足りない所は写した端の画素を複製して埋める（その外は `fk.blur` の端の複製）。縁の半透明の画素を写しに入れると、端の複製で紙の縁から内側へ約 3σ の幅で α が下がる（縁が画素の途中にある全面の切り出しで実際に起きた）。ぼかした後、紙の縁の帯（画像が丸ごと掛からない画素。縁から e/2 + 1 px 以内、e は画面での画像の1画素）の α をぼかさない画像の α へ戻す（`_edge_alpha`。色は事前乗算のまま同じ比。紙の輪郭はぼかさない）ので、縁が画素の途中にあっても範囲の内側の α は blur なしと同じ（差 1 以内。`test_focus_blur_alpha_at_fractional_view_edge`）。写しは `fk.warp_patch` で `_base` の blit と同じ変換（3段で使い回す）。見えている範囲の被覆率は縁の行・列にだけ掛ける。枠は同じ線を層の座標へずらして描く（枠の芯は blur なしと同じ画素。枠の外側の半分と余白は `_base` のまま）。
- **描く順**: 旧来の画素を変えないため、枠は `_base`（と段の層）に入ったまま、ぼかし → 暗くする（枠の内側の半分も暗くなるのは dim の頃から）。§3 の「画像の枠」の位置は、枠の芯がぼけず暗さが blur なしと同じ、で満たす。
- **補間**: blur も focus から focus へ同じ進み具合で補間する。照らしていない所からは σ × 進み具合（暗さと同じく効き目だけが増える）、`focus(None)` は σ も減らす。dim=0 で blur > 0 の focus は暗さ 0 のまま。
- **検証**: blur は 0〜200（`_BLUR_MAX`）。dim=0 かつ blur=0 は「dim と blur のどちらかは 0 より大きく」の ValueError（M2 の「dim は 0 より大きく」を置き換えた）。
- **鍵**: `dims` の各 focus に `blur` を 0 でないときだけ足す（blur=0 の明示は前と同じ鍵）。版は上げていない（blur の無い図は画素も鍵も前と同じ）。
- **金型**: `focus_blur_band`（帯・feather 24・dim 0.35・blur 4）・`focus_pull`（dim=0・blur 5 の帯が見出しから本文の行へ移る途中、寄りの途中）。どちらもフォントを使わない。
- **重さ**（Windows・1600×900・blur 10・帯・feather 120・dim 0.4 で寄るコマ）: 描画の中央値 約 180〜300ms（素材による。最大 約 400〜520ms。ぼかしの3段を毎コマ描き直す。寄りだけのコマは 約 90〜100ms）。寄らずにピントだけ移るコマは段を使い回すので軽い。
- **見本**: 1600×1000 の文書の画像・size=(1280, 720)・frame="line" で、題の帯だけ残して本文を blur 10 でぼかし（dim=0）→ 0.6 秒から 1.2 秒で本文の2行目の帯へピントを移す → 2.4 秒から5行目の帯へ移しながら dim 0.35 で暗くして寄る。紙の端と枠はぼけず、余白は透明のまま。

### 8.4 M4 で決めた細部と見本の所見（見本と文書だけ。src は変えていない）
- **検証**（§7 の M4）: `tests/test_annotate_camera.py`。500×300 の紙の画像を `annotate(size=(400, 240), rects={"quote": …})`（倍率 0.8）で作り、world 640×360 の中央から外した所（move(x=0.3, y=0.34)）に置き、`sc.zoom((doc, doc.figure.rect("quote", 0)), at=0.2, dur=0.6, margin=30)` で寄る。矩形の中心に描いた 8×8 の赤い印の重心（R − G を α で掛けた重み）が、着地のコマ・その次・最後のコマで画面（320×180）の中心 ±1px（実測: 傾きなし (160.0, 90.0)、`tilt=(20, 8)` で (159.97, 90.01)）。寄る前のコマは中心から 10px 以上外れていることも見る。realrender でない画素テスト（`test_camera.py` の `work`。`-filter_complex_threads 1`）で、2件で約 1.5 秒。
- **レシピ**: README の annotate の節に「資料の見本（カメラ・framed_text と組む）」（4つの見本から抜いた最小の形と所見の4行）。カメラの節の「数秒を超える流しはカメラ」の行から案内する。README の形を1つのレイヤーにして 1280×720・30fps で書き出せること（警告は判の `text-no-decoration` の1件だけ）を確かめた。
- **的の書き方**: 名前つき矩形は `(図, 図.figure.rect(名前, 0))`。figure.rect は図のキャンバスの px を返すので、カメラの「(メンバー, その画素の矩形)」へそのまま渡せる。図の中で寄らない資料なら t は 0 でよい（図の中で寄る資料は、カメラの着地の秒の figure.rect を渡す）。
- **見本の所見**（1280×720・30fps。scratchpad で書き出してコマを目で見た）:
  - ①原文に線 → 傾けて訳（world 2560×1440、annotate 1600×1000、寄り → `tilt=(-22, 8)`、着地に `screen(on=)` の訳）: 図の下線と帯の照らし（band）は紙と一緒に傾き、訳の板は傾いた面の点に立つ。帯の照らしを傾ける間に入れると引用が浮いて見え、見栄えがよい。7 秒の書き出しで約 11 秒。足りない機能は無い。訳の板が下の行を覆うのは置き方の問題（点を変えるか、帯の照らしで下の行を暗くして目立たなくする）。
  - ②斜めの紙面でピント送り（`tilt=(24, 6)` → `(18, 4)` をゆっくり起こす・`focus(dim=0, blur=10, shape="band")`）: 傾いた紙のぼけも紙と一緒に傾き、紙の輪郭はぼけない。6 秒で約 12 秒（ぼかしの3段を毎コマ描くのは移る間だけ）。所見: focus は矩形を補間するので、ピントの帯が**途中の行を通って**移る（題 → 2行目で、間の1行目が一瞬くっきりする）。写真の「ピント送り」（前の所がぼけ、次の所が締まる。間を通らない）とは違う。今は `dur` を短くするか、行の間隔に合った `feather`（大きいと隣の行までくっきり。120 → 50 にした）で足りる。要るなら「矩形を動かさず、効き目だけ入れ替える」focus の移り方（例: `focus(…, move=False)`）を考える（§9）。
  - ③長い流し（1200×4200 の資料を world 1600×4400 で 8 秒かけて流し、着いた節へ寄って box）: **カメラが向く**。図は止まった絵のまま（.mov 約 2.5MB。box の出る分だけコマがある）で、見る範囲だけが動く。同じ 8 秒の流しを annotate の zoom（size=(1280, 720)）で書くと .mov が約 92MB（1コマ約 0.34MB）、1080p ならさらに大きい。書き出しの時間はカメラが約 36 秒（world の合成と perspective を毎コマ）、annotate の zoom が約 17 秒で、カメラの方が遅いが中間ファイルが小さく、生成物のキャッシュを汚さない。所見: annotate の `size` は各辺 4096 px までなので、4096 を超える縦長の資料は縮めて収める（見本は 1170×4096 へ 0.975 倍）か、印の要らない区間は素の `Object(画像)` をメンバーにする（world は各辺 8192 まで）。流しの的は `figure.area(0)` から「紙の幅いっぱいの 16:9」を作る（数行で書ける。専用の口は要らない）。
  - ④判（`framed_text(draw=0, fade=0, line_width=10)` → `rotate(deg=-12, expand=True)` → `scale(keyframes_sec((0, 1.35), (0.18, 1.0)))` と `fade(ramp(0, 0.12))`）: 押すように縮みながら現れる判が4行で書け、見栄えも足りる。所見: (a) 縁取りの無い字なので `p.audit()` の `text-no-decoration`（warning）が出る（紙の上の判は読めるので誤検知に近い。`configure(audit=)` の levels は code 全体に効くので、判だけを外す口は無い）。(b) 太い字は `font=`（太字のフォントファイル）か可変フォントの `weight=` で、環境の既定フォント（Windows の meiryo.ttc は可変でない）では `weight=` が使えない。(c) 朱肉のかすれ・二重の枠・丸い判は無い。**判の専用部品は作らない**（決定どおり。framed_text ＋ rotate ＋ scale ＋ fade で足りる）。(a) は点検の規則の側の話として §9 に控える。

## 9. やらないこと・後回し・ユーザに決めてもらうこと
- **決定済み**: 傾きはカメラが持つ（T9）。判は専用の部品を作らず、M4 の見本で足りなければ考え直す。DOM から矩形を取る道具は今は本体に入れない（README §8.1）。
- **やらない**: annotate の tilt、`stamp`、字の検出、`perspective_warp` への時間の式、札の衝突回避・引き出し線・矢印、資料を明るくする光、図が Cue を直に受ける口、focus・label の `land`。
- **後回し**: 控えファイル（作るなら画像の内容指紋を控えに入れる）。名前つき矩形の自動の part 化。図の中の寄りの区間を点検へ渡す口。
- **決めてもらうこと**: 無い。
- **M4 の見本で見つけた所見（本体は直していない）**:
  - ピント送りの移り方: focus は矩形を補間するので、帯が途中の行を通って移る。写真のピント送り（間を通らず、前がぼけて次が締まる）が要るなら、矩形を動かさず効き目だけを入れ替える移り方を足す案がある（今は dur を短くすれば足りる。足すときは鍵に新しいキーを既定と違うときだけ入れる）。
  - 判と点検: 縁取りの無い判（framed_text）は `text-no-decoration`（warning）になる。判を外すには、framed_text の線（枠）があるとき・字の色が濃い単色のときを点検の規則で除くか、Object ごとに指摘を外す口が要る（どちらも audit の領域の話）。**判の専用部品は作らない**（見本で足りた。かすれ・二重の枠・丸い判が要る場面が出たら考え直す）。
  - 長い資料: annotate の `size` の上限 4096 px（各辺）。カメラの world は 8192 まで受けるので、4096 を超える縦長の資料を 1:1 で流すには上限を上げるか、素の Object をメンバーにする。上限を上げるなら描画役の配列（1コマ 4 チャンネルの float）の大きさに気をつける。

## 10. 採らなかった案と理由（短く）
- 札の字と書式を鍵の dict に入れる: 既定値の明示で鍵が割れる。`Sprite.sig` で持つ。
- underline の並びを通しで減速: 描画に手が入る。展開なら描画は今のまま。

## 11. 他の領域との取り決め（裁定の番号を引く）と、未解決
- **T1・T2・T19**: zoom の着地は `land=`。図は float だけ。区間の規則は `validate._require_span`。**T4・T10・T21**: 札は `fk.text_meta` と `fk.build(parts=)`（base M2）で申告。
- **T9・T12**: 傾き・長い流し・立った札はカメラ。的は `(メンバー, 矩形)`。**T11・T20**: `fk.plate`（refactor M2 が作る）・`fk.blur`・`fk.dur(zero=True)`。板の見た目は地図・labels・物差し・chart と共用。
- **T30**: 動く間の札は図ごとの決まり（annotate は消さずに追う、地図は字を消す）。
- **T4**: 図の中の寄りで動く札の part は `rect=None`（時刻だけ）でよい。判に使う `framed_text` の `draw=0`・`fade=0` と色つきの線・字は area_smallfigs.md §3 にある。
- 未解決: 無し。
