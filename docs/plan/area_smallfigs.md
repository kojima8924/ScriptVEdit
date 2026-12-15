# 領域の方針: 時間と数の小さな図（年の物差し・決め言葉の枠・対数の軸・ずらしの表）
全体の方針は README.md、領域をまたぐ決まりは裁定 T1〜T30（README.md の §5 と同じ番号）が正。

結論: **新しい図は `framed_text` だけ**。年の物差しは `Timeline.cursor`、桁は `chart(y_scale="log")`、ずらしは既存の slots の行と set・mark・link（`Slots.rotate` は M4 の見本で見送り）。年号札・換字・判に専用の図は作らない（年号札は `framed_text(lines="b")`、判は `framed_text(draw=0, fade=0)` ＋ `rotate`）。共有部品は `fk.plate`・`fk.cut_path`（T11）。

## 1. ねらい
- **戻れる物差し**: 年が戻ると印が戻り、板の数字も数え下がる。高さ 110px に入る。
- **線が先・字が後**: 既存の部品では書けない。最後のコマは text_image と同じ画素。
- **対数の軸では動きも対数**: 線の先・今の値の札・zoom が桁の空間で進む。目盛りは「1,750億」。
- **ずらしの表**: シーザーも、字ごとにずらしが変わるヴィジュネルも、既存の slots で書ける（帯は滑らせない）。

## 2. 書き方
```python
def ruler():
    return timeline(1940, 2030, ticks=10, size=(1920, 110), padding=6, tick_size=26)
r = ruler().cursor([(0, 1956), (4.0, 1986), (9.0, 1969)], fade=0).build(duration=12)
```
```python
kp = framed_text("止められたはずだった", size=84)  # 決め言葉
yr = framed_text("1956", lines="b", size=96)  # 西暦の札
stamp = framed_text("FAKE", size=120, color="#e0241b", line_width=10, draw=0, fade=0)
stamp <= rotate(deg=-12, expand=True)  # 判（最初から出ている）
c = chart(y_scale="log", y_format="{ja}")
c.series([(1958, 1e3), (2012, 6e7), (2020, 1.75e11)], dur=5, readout=True, values=True)
```
```python
s = slots(cell=56)
s.row("plain", 26, values=list(AZ), index=False)
s.row("cipher", 26, values=list(AZ[3:] + AZ[:3]), index=False)  # 3つずらした行
s.mark(2.2, "plain", 8).link(2.4, ("plain", 8), ("cipher", 8))
```

## 3. ふるまいの決まり
時刻は図の先頭からの秒（float だけ。語へは `Cue − Cue`。T2）。名前は `at`・`dur`（T1）、検証は `fk.sec`・`fk.dur`（0 を許す長さは `zero=True`。T11）。

**Timeline.cursor(stops, \*, dur=1.0, fade=0.3, label=True, color="accent")**
- stops は `[(at, 値), …]`（`(at, 値, dur)` で個別の長さ）。先頭は at に現れる（fade 秒で濃くなる。0 で即）。2つ目以降は at から dur 秒、前の値から ease_in_out_cubic で動く。着地で合わせるなら at に「着地 − dur」を書く（`land` は持たない）。
- ValueError: 空・at が昇順でない・動きが重なる（現れ終わる前も）・値が軸の外か省いた区間の中・2回目の呼び出し。
- 印は軸の上の塗りの丸（`_DOT_R`）。板は `fk.plate`（`fill=` color、字は tick_size・図の weight。T20）で、**目盛りの字の行に縦の中心を合わせて重ねる**。`_resolve` の `bot_ext` に板の下端を入れる（実測: tick_size 26・32 は字の行と同じ高さ、44 は板が 4px 高い）。mark の札は 110px に入らない（182px 要る）。
- 動きはキャンバスの x で補間し、板の字は「その x の値」を毎コマ書式に当てる（True は数値で `{v:.0f}`、日時は目盛りの書式。文字列は書式、None は板なし）。省いた区間の隙間では、入った側の端の値。
- 板の寸法は固定: 止まる値の字の数字を 8 に置き換えた板の最大の幅 w で、各コマは `fk.plate(fn, 字, fill=color, width=w)`（字は中央。T20）。端では内側へ寄せる。
- `figure.cursor(t)` → (x, y) px、`figure.cursor_value(t)` → 値。尺の既定は最後の動きの終わり + 1 秒。cursor だけで build できる。
- 長い章は「動き1回 = 図1本」にし、`time(d)` で最後のコマを残す（語りを直しても作り直さない。1本を10分出すと約 15GB を ffmpeg へ流す）。
- **M1 の実装で決めた細部**:
  - 先頭の stop に dur（3つ目）を書くと ValueError（現れるだけなので、長さは `fade=`）。at は狭義の昇順（同じ at も ValueError）。動きの重なりは「前の動きの終わり（先頭は at + fade）より前に次の at」。
  - fade は ease_out_cubic で濃くなる（mark の fade と同じ）。現れる前のコマには丸も板も描かない。`figure.cursor(t)` は現れる前は最初の値の位置を返す。
  - 板の幅は「止まる値の字」と「動く間に build が描くコマ（i / fps 秒）の字」の数字を 8 に置き換えた板、とその字そのものの板の最大（月の名前の「12月」のように止まる値より桁の多い字が途中に出る書式・8 より広い数字のフォント・'{v}' のように桁の定まらない書式でも、描く途中で板に収まらないことは無い）。手間は描くコマの数に比例し、物差しの px に依らない（初めは動きの x を 0.25px ごとに当たっていたが、端から端を 60 回動かすと 0.8 秒かかったので改めた）。
  - 板の縦: 目盛りの字の行（`ay + _TICK_LEN + _TICK_TEXT_GAP` から目盛りの字の高さ）の中心に板の中心。目盛りが無いときは字の行の上端に板の上端。横は丸の x を中心に、`padding` の内へ寄せる。板の左端は整数の画素（止まった板の字をにじませない）。
  - 署名と描く位置は丸の x を 4 桁へ丸めた値（`_CURSOR_X_DIGITS`）・不透明度・板の字。止まった後は前のコマを返す。
  - label の書式は改行を受けない（板は1行で寸法を固定するため）。`label=False` は TypeError。
  - 申告（`p.audit()`）には最初の値の板（字の大きさ tick_size・下地あり）を足す（cursor の無い図の申告は前と同じ）。part は付けない（T4・T10）。
  - 日時の軸の `label=True` は目盛りに当てた書式（`_Axis.tick_fmt`）。`cursor_value(t)` は日時の軸で datetime。

**framed_text(content, \*, lines="box", line_width=3, line_color=None, gap=(48, 20), draw=0.35, fade=0.2, \*\*fmt)**
- content と fmt は text_image と同じ（`fk.label`）。line_color の None は字の色（`fk.label` が解いた基本書式の色 `Sprite.meta["color"]`。color を省いたときの既定を framed_text に二重に持たない）。line_width は 1〜64 の整数。
- キャンバス = 字の Sprite + 2×gap + 2×line_width（lines に依らず同じ）。線の帯は外周の内側 line_width（整数の画素。角は直角）。
- 線の長さ = 全長 × ease_out_cubic(t / draw)。字の不透明度 = clamp((t − draw) / fade)。
- **`draw=0` は線が最初から全部、`fade=0` は t ≥ draw で字が α 1。両方 0 は1コマの図**（`time(d)` で保持）。負は ValueError。
- コマ数は「draw + fade 以降の最初のコマ」まで（`annotate.build` と同じ式。`n_frames_for` だと最後のコマが未完成）。
- lines: `'box'`（左上から上辺 → 右辺、右下から下辺 → 左辺。周を半分ずつ）/ `'tb'`（上は左から、下は右から）/ `'b'`（下線が左から）。
- 消すのは Object への `fade()`。`figure` は box・text_box・size・duration。
- **M2 の実装で決めた細部**:
  - 'tb'・'b' の線の道筋はキャンバスの左右の端から端（角が無いので延ばさない。全長はキャンバスの幅）。'box' の道筋は帯の中心（外周から line_width/2）の長方形で、全長はその周。各道筋は自分の全長 × 進み具合で切る（'box' の2本・'tb' の2本は同時に同じ割合で伸びる）。
  - 角の延ばしは「始点が角」と「切った点が角の頂点に着いた」ときだけ。角を通り過ぎるまで角の外側の正方形の半分は空き、次の線分の始点の延ばしで埋まる。
  - 字は uint8 のまま字の箱へ写す（字の箱と線の帯は重ならない）。不透明度 1 は Sprite の画素そのもの、途中は α だけを四捨五入で掛け、α が 0 になる画素は色も 0。
  - gap は 0〜2000 の整数か (横, 縦)。draw・fade は `fk.dur(zero=True)`（0〜3600）。キャンバスの一辺は 8192px まで。line_color はパレットの名前（'accent' など）も受け、解いた (r, g, b, a) を鍵に入れる。線の色の誤りは字を描く前に止める。
  - 字の書式（**fmt）は `fk.label` に全部そのまま渡す（canvas・background も可）。describe の kwarg は text_image の項を写す（manifest_data.py）。
  - `figure.box` は線の外周 (0, 0, W, H)、`figure.duration` は描いたコマの秒（コマ数 / fps）。

**chart(y_scale="log")**
- 系列は line・step だけ（area・bar・candle は ValueError）。値・rule・zoom・`y=` は正。
- 自動の範囲: 下は 10 の累乗へ切り捨て、上は切り上げ（余白 8% は足さない）。
- 目盛り: 10 の累乗を s 桁おき。s は「間隔が字の高さの 1.6 倍以上（`_y_step` と同じ基準）かつ 8 本以下」になる最小。範囲が1桁未満なら 1-2-5 の列、2本に満たなければ線形の目盛り。s=1 で1桁が 48px 以上なら 2〜9 倍に字なしの細い線。`y_ticks` はリストか None。
- 線の先の値（点の間）と zoom の範囲は log の空間で補間する。`figure.y(v)` も対数。
- `figure.head(t)` → (x, y)（Object の px。対数の軸・zoom を通した線の先。timeline の `figure.cursor(t)` と同じ形。カメラの追従の口。T29）。
- 今の値の札は `series(readout=)`（旧 `tag=`。改名は refactor M2、鍵の中のキーは据え置き。T25）。
- `{ja}`・`{short}`（y_format・readout・values。線形でも可）: 有効3桁へ四捨五入してから単位を1つ選ぶ（万・億・兆・京 / K・M・B・T）。仮数が 1000 以上は桁区切りの整数、未満は末尾の 0 を落とした小数。例: 9999 → 1万、12345 → 1.23万、6e7 → 6,000万、1.75e11 → 1,750億、1.2e12 → 1.2兆 / 60M・175B・1.2T。札の幅の見積もり（`_tag_box`）に、範囲に入る各単位の「8,888＋単位」を足す。
- **M3 の実装で決めた細部**:
  - 書き方は `chart(..., y_scale="linear"|"log")`（keyword。`y=` の次）。選択肢の誤りは ValueError。log の y_ticks は値のリストか None（間隔は ValueError）、リストの値・`y=`・`zoom` の下端・rule・系列の値（None の欠けは可）は正（0 以下は「正の値で」の ValueError）。系列の種類は `series()` で弾く（line / step だけ）。
  - 値を桁の空間へ写すのは `_Renderer.py` の1か所（場面の値・範囲は元の値のまま）。補間は `view`（寄りの途中の範囲）と `head`（線の先の点の間。step は前のまま）が `_log_lerp` で行う。線は写した点を結ぶ直線なので、線の先は描いた線の上に乗る。線形の軸の計算式は変えていない（既存の図は同じ画素・同じ鍵。`_CHART_VER` は据え置き）。計画の `_YScale` クラスは作らず、`self.log` の分岐と `_log_lerp` にした（クラスにすると線形の式を通す形が変わり、浮動小数の丸めで画素が変わりうるため）。
  - 自動の範囲: 指数は `floor(log10(下) + 1e-9)`・`ceil(log10(上) − 1e-9)`、同じなら上を1桁足す。値が無ければ (1, 10)。
  - 目盛り（`_log_ticks`）: s 桁おきは「指数が s の倍数」の所（1万・100万・1億…のように桁の区切りにそろう）。範囲の中の 10 の累乗が 2 本未満なら 1-2-5 の列、それも 2 本未満なら線形（`_y_step`）。どの s も条件を満たさなければ s = 範囲の中の 10 の累乗の数（1本）。補助線（2〜9 倍）は場面の `yminor`（範囲ごと）を `_base_layer` の先頭の `_minor_lines` が太さ 1px・格子の不透明度 × 0.3 で描き、寄りの途中は目盛りと同じに前後を入れ替える。y_ticks を指定したときは補助線なし。目盛りの字のけたは目盛りごと（0.001 と 1,000 を同じけたにしない）。
  - `{ja}`・`{short}` は `_fmt_fields` が `{v}` と一緒に渡す（y_format・readout・values と書式の検証の見本）。0 は「0」、負は「-」を前に付ける。単位を選ぶのは有効3桁へ丸めた値（9999 → 1万）。小数のけたは 12 まで。`{ja:.1f}` のような数の書式は ValueError（字なので）。
  - 札の幅の見積もりの「8,888＋単位」は、書式が `{ja}`・`{short}` を使うときだけ足す（使わない図の札の幅は前と同じ）。単位の境目（1・千・万・百万・億・十億・兆・京）のうち、値の範囲（最大は丸めで上がる分 0.5% を含める）に掛かるものごと。負の値があれば「-8,888＋単位」も。
  - `figure.head(t)` は最初の系列。build の場面から作った `_Renderer` の `head_xy`（層は作らない）。描き始める前は最初の点、欠けた区間の中は直前の点、終わった後は最後の点。寄りで枠の外へ出た線の先もそのままの px を返す。背景の型は流れた分（`floor(drift × t)`）を引く。線形の軸・棒・ローソク足でも使える。`figure.y(v)` は log なら対数（0 以下は ValueError）。
  - 小さい値の字（修正の1回目で直した）: 対数の軸は正の値をいくらでも小さく受けるので、線形の字の作り方（`_decimals` の 6 けたの上限・札のけたの上限 3・`_clean` / `_value_text` の `round(v, 9)`）のままだと 1e-7 の目盛りが「0.000000」、1.5e-4 の札が「0.000」になった。log のときだけ別の関数にする: 目盛りの既定の字 `_log_tick_text`（0.001 以上は値ごとのけた、未満は `_exp_text` の「1e-7」）、値の札の既定の字 `_log_value_text`（1 以上は系列のけた、1 未満は有効 3 桁以上、0.001 未満は「1.5e-4」）、書式の `{v}` は `_clean_log`（有効 9 桁）。札の幅の見積もり（`_tag_box`）は log のとき範囲に入る桁ごとの 1 倍・9.99 倍の値の字も測る（補間した線の先は元の点にない桁を通る）。`{ja}`・`{short}` は線形と共通のまま（小数のけたは 12 まで）。値・範囲の上下は 1e-300〜1e300（外は ValueError。`10.0 ** 309` の OverflowError を構築時に止める）。線形の軸の字は変えない。
  - 大きい値の字（修正の2回目で直した）: float の整数は 2^53 を超えると正確でなく、1e38 の目盛りが「99,999,999,999,999,997,748,…」になり、桁区切りの字の幅で 1e31 を超える系列は 1080p でも枠の幅が足りず build が止まった。`_LOG_EXP_ABOVE = 1e15` 以上は目盛り・既定の札とも `_exp_text` の指数の表記（1e20・1.23e26）。`{ja}`・`{short}` は一番大きい単位で割った仮数が 1e15 以上（`{ja}` は 1e31 以上、`{short}` は 1e27 以上）なら単位を付けず値ごと有効 3 桁の指数の表記（`_UNIT_EXP_ABOVE`。札の幅の見積もり `_unit_samples` も「8.88e88」の形を測る）。`{v}` は数のまま渡す（書式の指定 `{v:.3g}` が効くように）ので、1e16 未満の整数は int（有効 9 桁の整数は 1e16 未満なら float で正確）、1e16 以上は Python の表記「1e+20」で、README に書いた。
  - 金型は `tests/golden/chart/log.png`（線・今の値の札・基準線）と `log_zoom.png`（階段・寄りの途中）。字は `{short}` と ASCII だけなので同梱の自作フォント `svtm_block.ttf` で描き、環境に依らず見張る。

**ずらしの表（M4。`Slots.rotate` は作らない）**
- シーザーは、平文の行と値を k ずらして入れた暗号の行を並べ、mark と link で1字ずつ示す（set を左から順に掛けて表を書き換える見せ方もできる）。ヴィジュネルは鍵・平文・暗号の3行で、列ごとに mark・link（札に +k）・set。k を数えて進むことは、`index_base=0` の行の上の針（read）で見せる。手順は README の slots の節。
- 任意の換字表も、値を入れた行と link・set で書く。

## 4. 中の作り
- **`framekit.py`**（refactor M2 が作った物を使う。T20）
  - `plate(fn, content, *, fill=None, width=None, **fmt)` → Sprite（fx_chart.py `_make_text` の板の枝を画素を変えずに公開）。`fill=None` は定数 `_PLATE`。`width=` は板の幅を固定して字を中央に。太さの既定は付けない（可変でないフォントで ValueError: textimage.py `_variation_coords`）。`canvas=`・`align=` は無い。
  - `cut_path(pts, length)`: `_cut_path`（1818行）の公開。始点から弧長 length までの折れ線。fx_timeline.py の `_cut` は長さ 0 で点1つを返す別物なので置き換えない。
- **`fx_timeline.py`**: `_Axis.value_at(x)`（`x()` の逆）。`_end_time` に最後の動き。`_resolve` が stops の x・板の寸法と y を scene に載せる。`_Renderer.frame` の署名に（印の x・板の字・不透明度）、`_draw` の最後に丸 → 板。`_params` に `"cursor"`（あるときだけ）。fonts に `fk.font_ref`。
- **`fx_chart.py`**: 札の板は refactor M2 が `fk.plate` に置き換え済み。新 `figure.head(t)`（`_Renderer.head` と `py` から。対数は `_YScale` を通す）。新 `_YScale`（値 → 位置・逆・補間）を `_Renderer.py`・`view`・`head` の点の間・build の `y_of`・`_y_range`・`_y_ticks` に通す。新 `_log_ticks`、補助線は `_base_layer`。kind は `series()` で弾く。書式は `_check_format` の fields と `_value_text`・`_y_text`、新 `_ja_text`・`_short_text`。
- **新 `fx_framedtext.py`**: import は framekit・stillseq（`_resolve_fps`・`_fps_fraction`）・validate（SCC の外）。線の中心の道筋を `fk.cut_path` で切り、各線分を幅 line_width の塗りの矩形（`fk.rect`。角の側の端は line_width/2 延ばし、伸びる先は延ばさない）として不透明の色で1枚の層に描き、層を線の色の α で重ねる（完成形は `fk.rect(width=)` の枠と同じ画素）。長さ 0 は描かない。描画役は `fk.renderer_draw`、動かないコマは前のコマを返す。コマの秒は i / fps の float なので、draw + fade（線は draw）に 1e-9 秒の内で届いたコマは完成形 (線 1, 字 1) にそろえる（`_progress`。そろえないと 24fps・draw=0.08・fade=0.17 のような組で最後のコマの不透明度が 0.9999999999999999 になる）。`fk.build(kind="framed_text", fonts=[Sprite], text=fk.text_meta(…), parts=[dict(name="text", rect=text_box, at=draw + fade, text=Sprite.meta["content"], size=size)])`（T4・T10）。`__init__.py` に再エクスポート。
- 文書: CLAUDE.md §5 の図の表、README（西暦の札・判・物差し・換字）、`manifest_data.py` の notes と choices。

## 5. 鍵・dry_run・キャッシュ・版定数
- どれも `framekit.build` を通る（dry_run・原子的な書き込み・cold / warm 一致）。
- **既存の画素を変えない**ので今の版定数（framekit・chart・timeline・slots）は据え置く。変わるならその図の版を上げる。
- 同一出力なら同一鍵: `cursor`・`y_scale` は使うときだけ params に入る。framed_text の line_color は解いた色を入れる。板の位置・目盛りの間引きは鍵に入れず、変えたら版を上げる。part は鍵に入らない。
- 新しい版定数は `_FRAMED_TEXT_VER`（金型 `tests/golden/framedtext/`）。

## 6. 壊す互換
無い（足すだけ）。

## 7. テストと受け入れ条件
- 既存の金型・スナップショットが update なしで通り、cursor・log を使わない図の鍵が変わらない。
- framekit（tests/test_framekit.py）: `fk.plate` が今の `_make_text` の板と画素まで同じ。`width=` で幅が固定。`fk.cut_path` の長さ 0・途中・全長超。
- cursor: §2 の 1920×110 の例が通る。印の x が `figure.cursor(t)` と一致。戻る動きで字が減る。省いた区間を渡る。板の寸法が全コマで同じ。収まらない高さは要る px を言う ValueError。順に描いたコマと単独のコマが画素まで同じ。
- framed_text: t = draw/2 で線の長さが全長の 0.875（±1px）・字は α 0。最後のコマの text_box の切り出しが `fk.label` の Sprite と一致し、枠は `fk.rect(width=)` と一致。lines 3種。`draw=0, fade=0` は1コマで完成形と同じ画素。`draw=0` だけ・`fade=0` だけも通る。part が1件付く。
- chart: 10 の累乗の目盛りが等間隔。線の先（`figure.head(t)`）が描いた線の上（±0.5px）。zoom の途中の範囲が log の空間で線形。`{ja}`・`{short}` は §3 の例どおり。
- 金型（skip の理由に「フォント」）。スナップショットに framed_text を1件（番号は入れる順。`_FIGURE_FONT_DEPENDENT_TESTS`）。§3 のエラーは `tests/test_errors.py`。describe の件数。
- 段ごとに見本を書き出し、コマを目で確かめる。

## 8. 段階（全体の P3。どれも独立）
前提: refactor M2（`fk.sec`・`fk.dur`・`fk.renderer_draw`・`fk.plate`・`fk.cut_path`・図の `at`・`series(readout=)`）、base M2（`fk.build(parts=)`。T21）。
- **M1 中**: `Timeline.cursor`（実装済み。金型 `tests/golden/timeline/cursor*.png`。字は数字だけなので同梱の自作フォント `svtm_block.ttf` で描き、環境に依らず見張る）
- **M2 小**: `framed_text`（実装済み。金型 `tests/golden/framedtext/` の4枚。字は同梱の自作フォント `svtm_block.ttf` の ASCII で、環境に依らず見張る。スナップショット test143）
- **M3 中**: chart の対数の軸と書式、`figure.head(t)`（T29）（実装済み。金型 `tests/golden/chart/log*.png` の2枚。字は同梱の自作フォント `svtm_block.ttf` で、環境に依らず見張る）
- **M4**: `Slots.rotate` は**見送り**（T17。見本で決めた。§10）。既存の部品で書くシーザー／ヴィジュネルの手順を README の slots の節に書いた

## 9. やらないこと・後回し・決めてもらうこと
やらない: 年号札・換字・判の専用の図、和暦への変換、筆順のデータ、framed_text の出口の動きと角丸、cursor の2本目、x の対数、log の面・棒・ローソク足。

後回し:
- text_transition の空の状態 `""` と `enter="write"`。`fade()` と `wipe` で近い絵になる。足りなければ作る（`_build_plan`・`_core` の spans_states・`static_frame`・text_meta）。
- 縦書き、縦の物差し、timeline の対数の軸。

決めてもらうこと:
1. 年号札は「西暦に下線」と「`wipe` で出す字」で足りるか。足りなければ write を作る。

## 10. 採らなかった案と理由（短く）
- `'box'` を削る: 要望が「細線の長方形」。3種は同じ描画。
- 既定の形を `'tb'` にする（旧・決めてもらうこと1。M2 で決めた）: 決め言葉・西暦の札・判の3例と長い語を、暗い背景と明るい背景で `'box'`・`'tb'`・`'b'` の完成形と途中のコマに描いて見比べた（見本は `tests/output/framedtext_samples/` に書き出した。リポジトリには入れない。入るのは金型 `tests/golden/framedtext/` の4枚）。どちらも字は読め、線は字に掛からないが、`'tb'` は短い語（「1956」・「FAKE」）で上下の線が字から離れた2本の区切り線に見え、字と枠が1つの札にまとまらない。`'box'` は短い語でも長い語でも字を囲んでつり合い、太い枠の判とも同じ形になる。迷うほどの差ではなく、計画の既定 `'box'` のまま。
- 枠を `fk.polyline` で描く: 継ぎ目が丸く、太い線（判）で角がそろわない。
- cursor の `enter=秒`: 同じ図の mark の `enter`（出方の種類）と意味が割れる。

## 11. 他の領域との取り決め（裁定の番号 T1〜T30 を引く）と、未解決
- **T1・T2・T13**: 新しい口は `at`・`dur`（float）。既存の図の改名は refactor M2。
- **T19**: 新しい口は的の次が `at`（位置でも可）、`dur`・`land` は keyword 専用。既存の図に足すメソッドは、その図の並びに従う（slots は `at` が先頭なので `rotate(at, row, k)`）。
- **T3・T25**: chart の `series(tag=)` は名札 `obj.tag()` と紛れるので `series(readout=)` に改名（refactor M2）。
- **T11・T20**: `fk.plate`・`fk.cut_path` は refactor M2 が作る。
- **T4・T10・T21**: `fk.text_meta` は今のまま。`parts=`（base M2 が入れる）で申告するのは framed_text の字だけ（cursor の板は 6 字未満で点検が見ない）。
- **T29**: カメラの追従（scene M5）の口は chart の `figure.head(t)`（M3）。`figure.track("head")` は作らない。
- **T30**: 段階的な書き出し（base M4）で、最後のコマを保持中の物差しが場面の境目をまたぐときは静止画と同じに区間へ切り詰める。
- **T9**: 判の傾きは `rotate`（framed_text に角度は無い）。
- **T12**: 物差しは場面の外か、中なら `sc.screen(r)` で画面に固定する。

未解決: 無い（旧1 は T20・refactor M2、旧2 は T29、旧3 は T30 で決まった）。
- `Slots.rotate`（帯が滑って端から戻る。旧・決めてもらうこと2。M4 で決めた）: 既存の部品だけでシーザー（ずらした2行＋mark・link、set を左から掛ける、針で3つ数える）とヴィジュネル（3行＋札 +k、針で鍵の数だけ数える）の見本を 1280×720 で書き出して見た。止め絵の2行でも「A の下に D」「右端に A・B・C」でずれと巡回が読め、ヴィジュネルは列ごとにずらしが変わるので帯を何度も滑らせるより針で数える方が分かりやすい。書く手間もシーザーで1行多いだけ。弱いのは端を回る所（針が Z から A へ飛ぶ）だけで語りで補える。得られる絵1つに対して `fx_slots.py` の `anims` を読む全部の所に分岐が要るので見送る。帯や円盤を道具として語る台本が出たら、その台本の見本で考え直す。
