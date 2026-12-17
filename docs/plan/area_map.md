# 領域の方針: 地図（平面）と Blender 連携の立体の地域
全体の方針は README.md、領域をまたぐ決まりは README.md の §5 が正。

結論: 平面は新しい図 `geomap()`。立体は汎用の `blender()` と、追従の札の図 `labels()`。geomap は P3、Blender は P5（T17）。地球 → 地図 → 立体のつなぎ目は、3者が同じ「中心＋幅 km」を持つことで合わせる。

## 1. ねらい
- 1本のスクリプトで地球 → 地図 → 立体がつながり、つなぎ目で同じ地点が同じ画素に来る。
- geomap: 範囲を切った地域の塗り・経路・札・凡例が語りの秒で出入りする（globe の plate は別物で、残す）。
- blender(): 数時間の描画は鍵つきで1回だけ。3D の点の画面座標の表（track）を出し、札は本体が端数位置に描く（札の直しで描き直さない）。

## 2. 書き方
```python
say = narrate("播磨の国を治めた。", backend="voicevox")
t0 = say.start - 1.0  # 図の頭（Cue）。語へは Cue − Cue（T2。持ち主はどれも say.audio、T26）
m = geomap(view=(30, 128, 46, 146))
m.shapes(asset("geo/admin1.geojson"), key="iso_3166_2")
m.region("JP-28", at=say.at("播磨") - t0, color="accent", legend="領地")
m.route(pts, at=4, dur=4)
m.zoom((33.5, 133, 35.5, 136.5), land=11, dur=1.0)
m.build().tag("map") @ t0
```
```python
# 地球 → 地図: 幅 6000km の枠へ画素で寄せ、同じ視点の geomap を fade で重ねる
with scene("earth", 3, size=(3300, 3300)) as sc:
    earth = globe(size=3300, view=P).build().show(3)
    sc.zoom((earth, earth.figure.frame(6000)), land=2.5, dur=2.0)  # (メンバー, 矩形)
m = geomap(view=(P, 6000)); m.zoom(E, at=0.9, dur=2.0)
m.build().show(6) @ (cue("earth.end") - 0.5) <= fade(…)
```
```python
shot = blender(here("region.py"), duration=8, args={"view": E},
               data=[asset("geo/dem.png"), ground]).show(8)  # ground は札なしの geomap
lb = labels(shot); lb.label("peak", "山頂 1,377m", at=5)
lb.build().show(8) @ shot.start
```

## 3. ふるまいの決まり
**geomap**
- 形: `geomap(view, *, size=None, basemap=True)`（size 省略は Project の寸法。色とフォントの引数は globe と同じ。labels も）・`shapes(path, *, key, borders=True)`・`region(name, at=0, *, color, dur=0.5, legend=None)`・`route(pts, at=0, *, dur=1.0, draw="trace", head=None, legend=None)`・`label(coord, text, at=0, *, until=None)`・`legend(corner="br", at=0)`・`zoom(view, at=None, *, land=None, dur=1.0, easing=…)`。
- 時刻（T1・T2・T19）: 図の頭からの float だけ。的の次が `at`（位置でも可）、`land`・`dur`・`until` は keyword 専用。zoom の `at` と `land` は片方だけでよく（`at` だけ → [at, at+dur]、`land` だけ → [land−dur, land]、両方 → dur = land − at。`dur` を既定以外で書いて食い違えば ValueError）、`validate._require_span` で解く（`sc.zoom` と同じ関数）。
- 点は `(緯度, 経度)`。視点は `(南, 西, 北, 東)` か `(中心, 幅km)`。幅 km = 画面の幅 px ÷ 地球の半径 px × 6371。
- 投影: 中心で縮尺を合わせた Web メルカトル（緯度 ±85° で切る）と中心の正射を、`w = smoothstep(ln(幅/1500) / ln(4000/1500))` で混ぜる（w=0 がメルカトル）。幅は 8000km まで（超えたら ValueError）。
- 下地: `basemap=True` は同梱の陸（§9）、GeoJSON のパスはその陸、False は無し。shapes は GeoJSON だけ。構築時に視点の合併で切り、縮尺の段（√2 倍ごと）に 0.5px の許容で単純化する。
- region: `key` の属性で引く（無ければ近い名前つきの ValueError）。同じ名前を後で呼ぶと塗り替え、`color=None` で消す。route: 点の間は大円。trace は道のりに比例して進み、fade は丸ごと出す。矢じりは `head=`。
- label: 点・引き出し線・板つきの字（refactor M2 が作る `fk.plate`。T20）。置き場所は build のとき、止まっている視点ごとに `fk.place_callouts` で決める。
- legend は `legend=` を付けた要素から、現れる秒の順（同じ秒は呼んだ順。M2 で変更。「M2 で決めた細部」）。重なりは下から 下地→塗り→境界→経路→点→札→凡例。
- zoom は縮尺を変える（線・字は画面で一定。画素で寄るのはカメラ）。動く間、札の字は消える。
- `figure.xy(coord, t=0)`・`figure.view`（最初の `(中心, 幅km)`）・`figure.view_at(t)`。globe には `figure.frame(幅km, aspect=16/9)` だけ足す: 中心 `figure.center`、幅 `figure.radius × 幅km ÷ 6371` px の矩形（plate は ValueError）。

**blender / labels**
- `blender(script, *, duration, args=None, data=(), samples=64, seed=0, alpha=False)`。寸法・fps は Project。ドライバが build の後で 解像度・fps・コマ範囲・種・色変換（Standard）を上書きする。
- script は `build(scene, args, data)` を持つ .py。`data` は ファイル・フォルダ・図の Object（最後のコマを PNG で渡す。`__cache__` の生成物は実在を求めない）。中では `svb.terrain(data[0], view=, image=data[1])`・`svb.camera_top(view, frame=1)`（1コマ目は地図と同じ画）・`svb.track(名前, (緯度, 経度, 標高), occlude=False)`。座標は視点の中心で縮尺を合わせたメルカトル。
- 出力は `__cache__/artifacts/blender/<鍵>.mp4`（`alpha=True` は VP9 の .webm）と `<鍵>.track.json`。`time(d)` で伸ばすと最後のコマを保持。
- track: `{"version", "size", "fps", "frames", "points": {名前: {"x": […], "y": […], "vis": […]}}}`（出力 px）。vis は カメラの後ろ・枠の外・（occlude の点は）物の陰で 0。
- **track の中身はレイヤーに見せない**（Plan では未生成で、`project._verify_plan_structure` が落ちる）。labels は draw の中で読む。点の名前の誤りは生成時の ValueError（dry_run では出ない）。
- `labels(shot)`・`label(name, text, at=0, *, until=None)`。尺と寸法は shot と同じ。vis=0 は 0.15 秒で薄れる。札の側は、全点が 0.25px/コマ未満の止めごとに選ぶ。**shot と同じレイヤー・寸法・配置で重ねる**（組で動かすなら同じ scene のメンバー）。食い違いは audit の warning `labels-misplaced`（T15。`ref` は labels の ID。timetable の2行の `rect`・`moving` を比べる）。

## 4. 中の作り
- `fx_geomap.py`（framekit だけに依存）: `_project`・`_clip_hemi`（3D の半空間で切る）・`_simplify`・`_Renderer`（`fk.renderer_draw`）。読み込みと単純化は `fk.memo`。
- **`fk.place_callouts(points, sprites, obstacles, bounds, *, gap=14)`**（新。標準ライブラリだけ・決定的）: points は画面 px の点、sprites は同じ数の札（寸法だけ読む）、obstacles は避ける矩形と折れ線の列、bounds は収める矩形。点ごとに `{"side", "box", "leader"}` を返す。先の点が優先で、後の札は先の札の箱も避ける。側は 右・右上・上・左上・左・左下・下・右下 の順に試し、（はみ出す 0/1、ほかの点・札に重なる数、obstacles に触れる数、順番）の辞書順の最小（全部 0 で打ち切り）。引き出し線は点から箱の最も近い辺の中点まで。置き方を変えたら `_FRAMEKIT_VER` を上げる。
- 字: 申告は `text=fk.text_meta(…)`、表示秒は `fk.build(parts=[dict(name=, at=, until=, text=, rect=)])`（T4・T10・T21。parts= は base M2 が入れる。rect は zoom の無い geomap の札だけ）。秒の検証は `fk.sec`・`fk.dur`。
- `fx_labels.py`。`blender.py`（SCC の外）: `blender()`・`_blender_identity()`・`_read_track()`・命中の判定（blender() の中の閉包 hit。`_finalize_hold_object(hit=)` へ渡す）。新しい属性 `_track_path` は map M4 が `Object._init_fields` に足す。
- **`stillseq._finalize_hold_object(…, *, hit=None, extra_cmds=None)`**（T11・T30）: `hit` は引数なしの関数（None は今の判定）。順は今のまま plan → dry_run（`cmd` と `extra_cmds` の「パス → コマンド」を `_pending_compute_cmds` へ。hit は呼ばない）→ `hit()` が真なら生成しない → `generate()`。stills / frames は渡さず不変。`_generated_dims`（T6。属性は scene M1 が置く、T30）は Project の寸法。
- `cache.py`: `_STILLS_KIND`・`_FRAMES_KIND` を名前つきの定数にし、`_HOLD_ARTIFACT_KINDS` に `"blender"` を足す（`stillseq.py` は組の分解をやめる）。
- `templates/blender/driver.py`・`svb.py`: 1コマずつ一時名へ描いて `os.replace`、座標を1行ずつ書く。
- `geofetch.py` と CLI `fetch <種類> --bbox … --out …`: `naturalearth`（.shp と .dbf を標準ライブラリで読む。dbf は新しく書く）・`gsi-dem`・`gsi-photo`。横に `<名前>.source.json`（URL・SHA-256・利用条件・出典）。

## 5. 鍵・dry_run・キャッシュ・版定数
- blender の鍵: `_BLENDER_VER`（ドライバ・svb を変えたら上げる。内容指紋は入れない）・script と data の `_src_signature`（フォルダは相対名と内容指紋の並び）・args（ドライバへ渡す JSON の値を sort_keys の正規の JSON にした文字列。M4 で `fk.norm` から変えた: norm の丸めは 1e-07 と 2e-07、3 と 3.0 を同じ鍵にして誤命中する）・コマ数・fps・寸法・samples・seed・alpha・Blender の版（X.Y）。生のパス・GPU/CPU の別は入れない。
- 版は `blender --version` をプロセスに1回だけ調べる（dry_run でも。無ければ none）。X.Y で止めるのは約束の例外（修正版で数時間を捨てない）。CLAUDE.md に書く。
- dry_run（T14。CLAUDE.md §3 の表に「blender() の動画と track」の名前で1行）: Blender も draw も呼ばず、存在も見ない。cache 側に `track.json → ["<BLENDER>", 鍵]` と `動画 → 符号化の ffmpeg`（入力は `__cache__/work/blender_<鍵>/` の連番）を載せる。尺は `_generated_length`。
- 命中ガードを置く側: 動画は `_unique_tmp_path` → `_commit_verified`、track は `_atomic_write_text`。命中は「動画が 0 バイトでない ∧ track の形とコマ数が合う」で、両方の mtime を `cache._touch_hit`（T14・T28。base M4 が作る）で更新する。作業フォルダは鍵つきで、描き終えたコマは飛ばして再開する（ロックつき）。
- labels の鍵: track の `_src_signature`（パス署名。`files=` には渡さない）＋札＋フォント（`_LABELS_VER`）。geomap は `files=` に GeoJSON（`_GEOMAP_VER`）。配置・単純化・投影の混ぜ方は鍵に入らないので、変えたら版を上げる。金型は `tests/golden/geomap/`・`labels/`。
- 実行ファイルは環境変数 `SCRIPTVEDIT_BLENDER`（表に1行足す）→ PATH。無ければ実レンダは RuntimeError、dry_run は通る。`_SPECS` には載せない。script は任意コード。

## 6. 壊す互換
無い（全部が追加）。

## 7. テストと受け入れ条件
- geomap: 幅 6000km の最初のコマで、同じ地点が globe の枠と 2px 以内。trace の先端 ±0.5px。`land=` のコマ以降は同じ絵。順に描いたコマ＝単独のコマ。県境つきの zoom が 1080p で 1 コマ 150ms 以内（目標）。金型。
- place_callouts（`tests/test_framekit.py`）: 同じ入力で同じ出力。空いた側を選ぶ。全部ふさがれば重なりの最小。bounds に収まる側が先。先の点が優先。
- `_finalize_hold_object`: 既存のスナップショットとテストが不変。`hit` が偽なら作り直し、dry_run では hit を呼ばない。
- blender（通常の CI のジョブ。Blender 無し・代役）: dry_run の形と cold / warm 一致。data の置き場所で鍵が変わらない。エラーケース。代役の Blender（PNG と座標を書く小さな Python）で、cold の実レンダの Plan / Render の一致・中断からの再開・残骸と片方の欠けの作り直し・2回目は起動しない。
- labels: 手書きの track で点が端数まで合う。vis の薄れ。片方だけ動かすと `labels-misplaced`。金型。
- 実物（手元。skip の理由に「Blender」。ci.yml の許可リストに足す）: 札の点が track ±1px。cold / warm の dry_run が一致。地図の最後のコマと立体の1コマ目で、平らな3地点が 2px 以内。
- describe に載り、SCC は 7 のまま。

## 8. 段階
- **M1（P3。中〜大）** geomap（zoom 以外）・`fk.place_callouts`・`fetch naturalearth`。到達点: 県の塗りが広がり、経路2本と札・凡例が出る地図。**実装済み**（下の「M1 で決めた細部」）。
- **M2（P3。中）** zoom・広い所の正射・`globe.figure.frame`。到達点: 地球 → 地図。**実装済み**（下の「M2 で決めた細部」。M1 で控えた凡例の板の高さと塗りの層の速さも入れた）。
- **M3（P5。小）** Blender の実測: `-b` の Cycles、world_to_camera_view の向き、2回描いた差、1コマの秒数、色変換、メモリ不足の終わり方、器（h264 4:4:4・FFV1・VP9）。**実測済み**（下の「M3 で決めた細部」）。
- **M4（P5。中）** blender()・track・`_finalize_hold_object(hit=, extra_cmds=)`・ドライバ・svb・代役のテスト・雛形 `region3d`（`scaffold.py`。自作の起伏）。**実装済み**（下の「M4 で決めた細部」）。
- **M5（P5。中）** labels()・`labels-misplaced`。
- **M6（P5。中）** `fetch gsi-dem / gsi-photo`、地図 → 立体のつなぎ。到達点: 実在の山を回り込み、札が山頂に付く。
- **M7（P5。中×2）** 建物（`svb.buildings`）: OSM の高さつきの輪郭の押し出し → PLATEAU は変換済みの OBJ。屋根に写真の色（低層だけ）。

### M1 で決めた細部（実装済み）
- 同梱の下地は `data/ne_50m_land_borders.svgeo`（陸 1,420 件・60,669 点、国境 390 件・19,859 点。約 330KB）。GeoJSON ではなく自前の軽い形式（座標を 1e-4 度に丸めた差分の整数を zlib。ヘッダに出典・利用条件・元データの SHA-256）。作り直しは `scripts/make_geo_data.py`（`--check` は展開した中身とヘッダを比べる。zlib の版で圧縮の結果が変わっても通る）。`.gitattributes` で `*.svgeo` は binary。国境の種類（International 以外）は破線。
- 投影は `fx_geomap._Proj` の1か所（M1 はメルカトルだけ。M2 の混ぜの重みはここに足し、画素が変わるので `_GEOMAP_VER` を上げる）。`(南, 西, 北, 東)` は範囲が収まる最大の縮尺、中心の緯度は M(南) と M(北) の真ん中。
- 「構築時に視点の合併で切り、単純化」は、描画役が最初のコマで行う形にした（dry_run では投影・単純化を走らせない。鍵に入らないので結果は同じ）。単純化は Douglas–Peucker、許容は R を √2 の累乗へ切り上げた段で 0.5px。多角形の切り取りはせず、塗りの被覆率（`_fill_cov`。格子で切った小片の符号つき面積の累積）が窓の外の辺を縁へ寄せて数える。線は画面に掛かる線分のひと続きだけを描く。
- `route` に `color="accent"`・`width=3` を足した（凡例で経路を見分けるため。§3 の形に無かった）。trace は大円の道のり（ラジアン）の割合で、ease_in_out_cubic。
- 色: 海 `panel`（全面）・陸 `dim`・海岸線と国境と境界 `line`・札と凡例の字 `fg`。札は `fk.plate`、凡例の字は `fk.label`（縁取り）。凡例の行はその要素が出る秒から現れ、同じ種類（塗り・経路）・字・色の要素は1行にまとめる（塗りと経路は見本の形が違うので別の行）。
- 経路の軸と矢じりは不透明の色で触れる範囲の層に描き、最後に α（色の α と fade の進み具合）を掛けて重ねる（重なる所が二重に濃くならない。`_GEOMAP_VER` 2）。
- 鍵: `legend()` を呼ばない地図では `legend=` の字を鍵に入れない。`borders=False` でどの region からも引かない shapes は鍵（params・files）にも描画役にも渡さない（同一出力なら同一鍵）。
- 図の尺の中で一度も描かれない札・凡例は part に申告せず、警告する（annotate と同じ）。
- 札の置き場所は build のとき1回（M1 は視点が1つ）。`place_callouts` の点の半径は 3px、斜めの側は gap/√2 ずつ離す。geomap は板の左上を整数の画素へ丸め、bounds はキャンバスの内側 8px。
- 重さ（1920×1080・同梱の下地・実物の県境（fetch naturalearth の admin 1）つき）: 最初のコマで下地と境界の層を作るのに約 1.6 秒、その後の動くコマは中央値 約 130ms、塗りが毎コマ変わる間は最大 150〜160ms（目標 150ms の境目）。塗りの層を変わるたびに全部の地域で描き直すのが重さの大半。
- M2 の前に片付ける課題: ① 塗りの層の描き直しを変わった地域だけにする（zoom で毎コマ層を作り直す M2 では、層作り（線の層と単純化）の速さも課題になる）② 凡例の板は最後の行数の大きさで最初から出るので、序盤は板の下半分が空く。板の高さを出ている行の数に合わせて伸ばす（描き方が変わるので `_GEOMAP_VER` を上げ、金型を作り直す）。
- `fetch naturalearth <名前> --bbox … --out …`（`--scale`・`--src`・`--where`・`--fields`・`--sha256`）。形は切らず、箱が範囲に掛かる地物を丸ごと残す。`<名前>.source.json` に URL・zip の SHA-256・利用条件・出典・範囲。

### M2 で決めた細部（実装済み）
- 投影の混ぜは `_Proj` の重み w（`_blend_w`。§3 の式どおり）。点は (1 − w)·メルカトル + w·正射。正射は globe の
  ortho と同じ式（北が上）で、幅 6000km の最初のコマと `globe.figure.frame(6000)` の枠は丸めの誤差（1e-9px）しか
  違わない（§7 の 2px）。w > 0 では裏側の点を地平線の上の同じ方位の点へ寄せてから写す（`_clip_hemi` の代わり。
  多角形は地平線で切れた形になり、寄せた点は画面の外か地平線の上）。メルカトルの経度 360° の写しは w = 0 のときだけ。
  経度・緯度で 1° より長い辺は読み込みのときに一次補間で切る（混ぜた投影で長い辺が曲がるため。メルカトルの直線は
  そのまま）。幅を 1500km・2400km・4000km の前後でごくわずかに変えても画素は 2 階調以内（テスト）。
  ただし混ぜの重みは連続でも、単純化（Douglas–Peucker）の残す点の選び方は投影のゆがみで入れ替わりうる
  （どれも誤差 0.5px 以内）。幅を 0.05% ずつ変えると混ぜ・正射の幅で数画素が大きく（最大 99 階調）変わり、
  単純化の段の境目（R を √2 の累乗へ切り上げる所）では縁の画素がまとめて入れ替わる。zoom 中に縁がわずかに
  ちらつきうる。誤差の範囲なので許す（必要なら zoom の間の単純化の段を固定する）。
- `(南, 西, 北, 東)` は w > 0 のとき縁の 32 等分の点が収まる最大の R を二分法で（`_fit_R`）。中心は M1 のまま
  （混ぜた投影では上下の余りは真ん中に寄らない）。
- zoom の書き方は annotate.zoom と同じ（`zoom(view, at=None, *, land=None, dur=1.0, easing=…)`。両方を省くと at=0、
  両方を書くと既定の dur を書いていない扱い）。R は等比、中心は 1/R の変化に比例してメルカトルの (M(φ), λ) で
  動く（`_interp_view`。scene の sc.zoom の「幅は等比、中心は幅の変化に比例」と同じ考え方。縮尺だけの寄りは中心が
  動かない）。land のコマ以降は寄った先の (中心, R) そのもので、寄った先を view にした zoom の無い地図と画素まで
  同じ（テスト）。重なる zoom は ValueError（annotate と同じ判定）。鍵の `"zooms"` は zoom があるときだけ（時刻の順）。
- 札の置き場所は止まっている視点（最初の視点と各 zoom の着いた先）ごとに place_callouts で決める。点がキャンバスの
  外か裏側の視点では出さない（M1 では外の点の札も置いていた）。動く間は動き出す前の置き場所のまま点について動き
  （端数の位置）、min(0.25, dur) 秒で消え、着いてから 0.25 秒で現れる。zoom のある地図の札の part は rect を持たない（T4）。
  `figure.labels` の各札に `"views"`（止まっている視点ごとの置き場所。出さない視点は None）を足した。
- 凡例（M1 の課題②）: 行は現れる秒の順（同じ秒は呼んだ順。M1 は呼んだ順）にし、板の高さを出ている行の現れ方に
  合わせて伸ばす。上の隅は上の縁が動かず下へ、下の隅は下の縁を隅に付けたまま上へ（出ている行が上へずれる）。
  呼んだ順のまま行の位置を固定すると、後の行が先に出たとき板の上が空いた（見本で確認）。
- 速さ（M1 の課題①と zoom）: 線は fk.polyline をやめ、全部の線分を 4px の小片にしてまとめて被覆率を求める
  `_stroke_into`（帯の両縁の箱フィルタ。framekit の線と同じ考え方）。多角形は画面の外 16px の箱へ寄せてから
  単純化（`_clamp_rings`。箱の中の被覆率は変わらない）、単純化は全部の環をまとめて（`_simplify_many`）。
  地域の塗りは同じ色の組ごとの合併の被覆率の和を over で重ねる形にし（境目に下地がにじまない）、同じ視点で塗りが
  変わったときは出入りした組の箱だけを下地から重ね直す。層は (4, H, W) の平面で、広い窓は行の帯に分けて thread で
  並べ、陸・国境・shapes の線も並べて求める（numpy の演算は GIL を手放す。結果は並べ方に依らない）。不透明の海の
  地図は α の平面を触らず、8bit へは convertScaleAbs。
  実測（1920×1080・同梱の陸と国境・実物の県境 JP＋KR 64 地物・14 地域を2色で塗る・経路・札・凡例、20 論理コアの
  手元）: zoom で視点が動くコマは中央値 120ms 前後（最大 150ms 前後）、合成の 47 区画のテストで中央値 130ms 前後。
  最初のコマ 0.2〜0.3 秒（M1 は 1.8 秒）、塗りだけが変わるコマ 20〜50ms（M1 は 130〜160ms）。
  コアの少ない機械では thread の分が効かず、1コマ 200ms 前後になる（並べない形での実測は 180〜230ms）。

### M3 で決めた細部（実測。Blender 5.3.1・Windows・20 スレッドの CPU・NVIDIA の GPU）
測り方: `blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python <script> -- <JSON>`。
数値は手元の1台のもので、M4 の見積もりと決め事の根拠にする。

- **エンジン**: Cycles の CPU は `-b` で動く。GPU（CUDA / OptiX）は、ドライバが Cycles の要件より古いと**エラーにならず黙って CPU で描く**
  （rc 0。`cycles.device="GPU"` を書いても `has_active_device()` が False）。GPU で描いた画素は測れていない。EEVEE（`BLENDER_EEVEE`）も `-b` で
  動く（Vulkan、無ければ OpenGL へ自動で落ちる。両者の画素差は最大 1）が、GPU の無い環境（CI）は未確認。→ M4 は **Cycles の CPU に固定**する
  （GPU と EEVEE は受けない。鍵にデバイスを入れない前提が測れていないため）。
- **点の画面座標**: `world_to_camera_view` は x が左 0・右 1、**y が下 0・上 1**、z は前方の軸の深さ（後ろで負）。出力 px は
  `px = x·W`、`py = (1 − y)·H`（W・H は出力の寸法。画素の中心が添字 + 0.5 の連続座標。framekit と同じ）。止まったカメラも、親・Track To・
  レンズのキーで動くカメラ（`frame_set(f)` の後に呼ぶ）も、描いた点の重心と 0.09px 以内（1920×1080・1000×1000・縦長・shift・正射・VERTICAL）。
  **カメラの後ろの点でも x・y は 0〜1 の値を返す**ので、vis は `clip_start < z < clip_end ∧ 0 ≤ x ≤ 1 ∧ 0 ≤ y ≤ 1` で決め、occlude の点は
  さらに `scene.ray_cast`（評価済みの depsgraph・カメラから点へ）が「点の手前 ε より前で当たらない」こと（ε = 1e-3 × 点までの距離。
  316 点で描いた絵との食い違い 9 件。うち 8 件は点の中心が尾根の 1〜3cm 陰で、頭だけ見えていたもの。中心で決めるのを仕様にする）。
  式が崩れるのは border の crop だけ（percentage・pixel_aspect・crop なしの border は出力の寸法を使えば合う）。→ ドライバは build の後で
  `resolution_percentage=100`・`pixel_aspect_x = pixel_aspect_y = 1`・`use_border=False`・`use_crop_to_border=False`・`eevee.use_overscan=False` を上書きする。
- **決定性**: 同じ機械では Cycles の CPU（既定の OIDN のノイズ除去・適応サンプリング・dither 1.0 のままでも）・EEVEE とも、2回描いた画素が
  完全に一致し、スレッド数（`-t 1` と既定）・`use_persistent_data` にも依らない。範囲の途中から別のプロセスで描いたコマも通しで描いたコマと
  一致する（コマ単位の再開が成り立つ）。**PNG のバイトは一致しない**（スタンプを全部切っても `cycles.ViewLayer.*_time` の tEXt が残る）。
  別の CPU（AVX-512 のカーネル）・別の版の OIDN では未確認。→ PNG のバイトの指紋は鍵・命中・検証に使わない。鍵に版の X.Y だけを入れるのは
  §5 どおりだが、「機械が違えば画素が違いうる」ことを docstring に書く。
- **1コマの秒数**（1920×1080・25 万頂点の起伏・太陽光）: 起動 0.6 秒。Cycles の CPU は samples 16 で約 4 秒（続けて描くと熱で +5% の
  約 4.05 秒で頭打ち）、64 で約 15〜16 秒、`-t 1` の 16 で約 78 秒。`use_persistent_data` は速くならない。EEVEE は温まって約 1.8 秒（アニメの
  1コマ 0.46 秒）、シェーダのキャッシュが冷えた1回目は 4〜9 秒。→ samples 64 の 1080p は 30fps の1分で約 7.5 時間。**中断からの再開は必須**。
  起動が軽いので、プロセスの分け方は再開の単純さを優先してよい。
- **色**: 既定は AgX・dither 1.0（同じ板の中が ±1〜2 揺れる）。`view_transform="Standard"`・`look="None"`・`exposure=0`・`gamma=1`・
  `dither_intensity=0` にすると、放射（強さ 1）の sRGB の色が 8bit で round(v·255) どおり（16bit も差 0.65 以内）。透過の PNG の α は
  **まっすぐ**（事前乗算でない）。→ ドライバはこの5つを必ず上書きする。
- **失敗の終わり方**: `--python-exit-code 1` は `--python` より**前**に置く（後ろでは効かず、例外・存在しない .py・書けない出力先が rc 0）。
  `sys.exit(n)` は n。メモリ不足は Python の例外ではなく**プロセスの異常終了**（0xC0000005 / 0xE06D7363。stderr に `Malloc returns null`）で、
  `%TEMP%` に `blender.crash.txt`（固定名・上書き）と、大きな解像度ではタイルの exr（`blender_*\cycles-tile-buffer-*.exr`。数 GB）を残す。
  打ち切ったときも exr が残る。子の `TEMP`・`TMP` をジョブごとのフォルダへ向けると、exr・`blender_*`・crash.txt がそこへ出る。
  **相対パスの `render.filepath` は（.blend の無いシーンで）ドライブの根に解決される**。→ ドライバは flag を前に置き、全コマの実在と大きさを
  自分で確かめ、子の TEMP を作業フォルダの中へ向け、渡すパスはすべて絶対パスにする。異常終了の文は stderr の末尾と crash.txt から作る。
  （この測定で `puppet_clip()` の作業フォルダが相対パスのまま渡されていて、5.3 ではコマが `C:\__cache__\…` に書かれて落ちることが分かり、
  絶対パスにして直した。）
- **書き込み**: PNG は一時名を経ず**最終名へ直に書く**（書いている間は 0 バイトのファイルが見える。4000×4000 で約 22 秒）。→ ドライバは
  `animation=True` を使わず、1コマずつ一時名へ `write_still` して `os.replace` し、同じループで track の行を書く。再開は「最終名が在り、
  PNG として読める」コマを飛ばす。
- **器**（1080p。Cycles の雑音の残る絵と EEVEE の絵。scriptvedit の Object として重ね、同じ PNG 列を `stills()` で重ねた出力と比べた）:

  | 器 | 1コマの大きさ（Cycles / EEVEE） | 読む ms/コマ | 重ねた出力の差 | α |
  |---|---|---|---|---|
  | h264 yuv444p crf 10 | 0.31MB / 0.02MB | 4.8 / 1.1 | 小（RGB の差 平均 1.6） | 無い |
  | VP9 lossless | — （12 コマで 10.4MB） | — | 0 | 保つ |
  | VP9 yuva420p crf 20 | 0.08MB / 0.01MB | 5.6 / 2.6 | 最大 79・平均 1.2 | 保つ（最大 32 の誤差） |
  | FFV1 bgra | 2.2MB / 0.7MB | 14.8 / 5.0 | 0 | 保つ |
  | qtrle argb | 6.3MB / 4.2MB | 2.9 / 4.6 | 0 | 保つ |

  qtrle は動く立体では前のコマとの差を省けず、30 秒で 4〜6GB になる（`puppet_clip()` の器を流用しない）。どの器も 1本レンダ・並列・
  レイヤーキャッシュを通り、PNG の色のタグ（gbr / sRGB）で §4.12 のエラーは出ない。→ **`alpha=False` は h264 yuv444p（crf 10）の .mp4、
  `alpha=True` は VP9 lossless の .webm**（読むときは §4.5 どおり libvpx-vp9）。
- **その他**: `--` の後の引数はそのまま `sys.argv` に入る（空白・JSON・日本語も1つのまま）。Blender の引数を `--` の後に書くと黙って無視される。
  `render.fps` は int で上限 32767（60000/1001 は黙って丸まる）→ 分子が上限を超える fps は `fps = 分子 / k`・`fps_base = 分母 / k` に割って書く
  （30000/1001・24000/1001 はそのままで 100 万コマ目まで時刻の差 0）。連番の `######` は 100 万コマ目から 7 桁。進み具合の行は
  `--log render --log-level info` で `Fra: N | … | Sample k/64` が出る（既定は `Saved:` の行だけ）。版は `--version` の1行目（0.2 秒）。
  CI の `blender-puppet` ジョブは Ubuntu の apt の Blender なので、ドライバは 5.3 と apt の版の両方で動く API だけを使う（M4 で確かめる）。

### M4 で決めた細部（実装済み）
- **§12 の食い違い①〜⑥の決着**（`puppet_clip()` は §5 へ寄せる所と、短い2D の素材なので今のまま残す所に分けた）:
  ① 鍵: puppet も実行ファイル・`blender.py`・`blender_runtime.py` の内容指紋をやめ、`_PUPPET_VERSION` を "2" に上げて
  版 X.Y を入れる（ワーカーを変えたら上げる）。② 実行ファイル: 両方とも環境変数 `SCRIPTVEDIT_BLENDER` → PATH の `blender`
  （`_blender_identity()`。puppet の `blender=`・`renderer_id=` は削除。CHANGES.md）。`SCRIPTVEDIT_BLENDER` があればそれだけを見る
  （指した先が無ければ PATH へ落ちず「無し」。書いた実行ファイルと違う Blender で黙って描かない）。版が読めない実行ファイルも
  実レンダは RuntimeError。③ dry_run の Blender のコマンド: 両方とも `["<BLENDER>", 鍵]`（puppet のパスは連番の型のまま）。
  ④ 作業フォルダ: blender() は鍵つき（`__cache__/work/blender_<鍵>/`）・OS のロック・コマ単位の再開。puppet は一時フォルダのまま
  （数秒の素材なので再開は要らない）。Blender の起動（TEMP の向け先・ログ・異常終了の文）は `_run_blender` で共有する。
  ⑤ 器: blender() は M3 の実測どおり h264 yuv444p crf 10 の .mp4 / VP9 lossless の .webm、寸法は Project。puppet は qtrle の
  .mov と rig の寸法のまま（2D の切り絵は前のコマとの差を省けるので小さい）。⑥ 命中: blender() は `hit=` で track まで確かめる。
  puppet は「0 バイトでない」のまま（track が無い）。
- **data の Object は消費する**（video_sequence と同じくタイムラインから外す。§2 の例の `ground` が画面に重ならない）。
  op の付いた Object は ValueError（加工した絵は compute() などで別に作る）。画像の Object はそのファイル、絵の列の生成物は
  最後のコマ（`_hold_seq["frames"] − 1`）を生成時に `data/<i>.png` へ書いて渡す。鍵の署名は `last:` + `_src_signature`。
- **job.json と track.json の版は 1**（`_TRACK_VER`。ドライバの `JOB_VERSION` と同じ数）。行は `track/<f>.json`
  （`{"frame", "points": {名前: [x, y, vis]}}`）、親が全コマの行を確かめて組む（名前の集合が違えば RuntimeError）。
- **ドライバは build の前にも設定を当てる**（build の中で寸法・fps・コマ数を読める）。build の後でもう一度上書きする。
  ほかに `use_curve_mapping=False`・`use_stamp=False`・`cycles.use_animated_seed=False`・PNG の compression 15・
  `display_settings.display_device='sRGB'`・`view_settings.use_white_balance=False`（4.3 以降。hasattr で守る）を上書きする
  （表示の装置を 'Display P3' にしたままだと Standard・露出 0 でも PNG の色が変わる。5.3.1 の実測 [185,88,77] → [173,93,81]）。
- **occlude の判定は描画の可視性に揃える**: `scene.ray_cast` はビューポートの依存グラフで評価するので、ドライバがコマごとに
  hide_viewport・目の印・コレクションの表示・モディファイアの show_viewport と levels を描画の値（hide_render・show_render・
  render_levels）へ揃え（ビューポートだけの設定なので出力は変わらない）、visible_camera=False の物は通り抜ける。
- **script のフォルダは sys.path に足さない**（隣のモジュールは鍵にもレイヤーの依存にも入らない。使うファイルは data で渡す）。
  data の formula() の Object は、消費すると本レンダの直前の数式の生成が辿らないので、生成時に `_generate_blender` が PNG を作る。
  `render.fps` の分子が 32767 を超えるときは分子を割り切る最小の k で割る（60000/1001 → 30000 / 500.5）。
- **svb**: `camera_top(view)` の基準の視点と撮る視点が違うとき、地面の見える幅は 幅km × cosφ0 ÷ cosφV（svb の単位が km に
  なるのは基準の視点の中心の緯度だけ。これで figure.xy と厳密に一致する）。`terrain_height` は描いた面（間引いた格子）の双一次。
  `sun` の azimuth は北から時計回りの「光が来る方位」。lens が Blender の下限 1mm を下回る低いカメラ（height_km < 見える幅/36）は
  lens を 1mm に止めてセンサー幅を広げる（黙って切り詰めると見える幅がずれた）。occlude の点は点に置いた印の物にも遮られる（docstring）。
- **発光の材質**（Emission。`emission_sampling` が既定の AUTO）があると、同じ機械・同じ設定でもプロセスごとに画素が 18〜136 階調
  揺れる（5.3.1。`-t 1` か `NONE` で一致。点光源・太陽だけなら一致）。M3 の「2回描いた画素が一致」の例外で、再開したコマが
  通しと揃わない。ドライバでは強制せず（照らし方が変わる）、svb・blender() の docstring と CLAUDE.md に書いた。
- **実測**（Blender 5.3.1・Windows・CPU の Cycles）: 1280×720・samples 16 の雛形 region3d（9 万頂点の起伏と 900px の地面の絵）が
  1 コマ約 3.5 秒（起動と地形の組み立てで約 4 秒）、320×180・samples 2 は 1 コマ 0.5 秒未満。平らな3地点の1コマ目の track と
  geomap(view) の figure.xy の差は最大 0.0004px（`tests/test_blender_scene.py` の実レンダ）。発光の球の重心と track の px は
  止めで 0.06〜0.29px、動くカメラで最大 0.41px（x・y とも +0.1〜0.3px 片寄る。原因は未特定。許容 1px の内）。
- **雛形 region3d**（`scaffold.py`）: 標準ライブラリだけで、ガウスの山の和となだらかなうねりの標高 PNG（300px・90km）と、高さの色・
  陰影・まだらの地面の絵（900px）を決定的に書く。`blender/region.py`（use_view・terrain・sun・camera_top・回り込むカメラのキー・
  track）と `layers/shot.py`（`blender(…, duration=4, samples=16)`）。生成は約 4 秒。
- **CI**: blender-puppet ジョブ（Ubuntu の apt の Blender）で `test_blender_scene.py`・`test_svb_geo.py`・雛形の実レンダも走らせ、
  wheel に driver.py・svb.py・svb_geo.py と SPDX があることを確かめる。CI の apt の版は 5.0.1（2026-12-17 の実行）で、OS の Python を使うので numpy が無く、
  `svb.terrain` が落ちた。ジョブで `python3-numpy` を入れ、svb は numpy が無ければ分かる文の RuntimeError にした。

## 9. やらないこと・後回し・決めてもらうこと
- やらない: `.blend` だけを渡す形、sprite の追従、geomap の note（text_image で足りる）、アドオンへの依存、壁の色の推定、通常の CI のジョブへの Blender 導入（Blender は blender-puppet ジョブだけ。Ubuntu の apt の版）、draft での samples の引き下げ。
- 後回し: CityGML を直に読む、Copernicus・GlobalBuildingAtlas、係争地の線を選ぶ fetch。
- **決まったこと**（README §8.2）: Natural Earth 1:50m の陸と国境を同梱する（約1〜2MB。M1 で入れる）。立体はスマホ連携の前（P5）。
- **決まったこと**（2026-12-17）: Blender は 5.3（公式のポータブル版。M3 の実測はこの版）。

## 10. 採らなかった案と理由（短く）
- 札を labels に寄せる: geomap の札は zoom の間に消え経路を避けるので図の中に置く。
- blender を GC の対象外に・`cache._artifact_action`: mtime の更新と `hit=` で足る。

## 11. 他の領域との取り決め（裁定の番号を引く）と、未解決
- 裁定の番号は本文の該当の所に書いた（番号は README §5 の T1〜T30）。ほかに T12（`sc.look`・`sc.box`・`sc.pin` は書かない）・T13（refactor M2 の後）。
- 決まったこと（もと未解決）
  - follow と track（T29）: `sc.follow(member, fn, …)` の fn は「t → メンバーの px」。Blender の track は Plan で未生成なので follow は受けない（立体の中の追従は Blender のカメラで作る。§3 の「track をレイヤーに見せない」と矛盾しない）。chart の先端は `figure.head(t)`。
  - `fk.plate` は refactor M2（T20）、mtime の更新は base M4 の `cache._touch_hit`（T28）。
  - `_finalize_hold_object` の `extra_cmds=` は T11 に足された（T30）。
- **未解決**: 無し（§9 の「決めてもらうこと」は別）。

## 12. 既にある物: `puppet_clip()`（Blender の切り絵。2026-11 にリモートで入った）
`puppet_clip(rig, motion=None, *, duration=None, fps=None, size=None, blender="blender", renderer_id=None, samples=8, seed=0, timeout=600)` が `src/scriptvedit/blender.py`（SCC の外）にある。JSON のリグ（画像か単色の部品の親子）と秒のキーを、別プロセスの Blender（`--background --factory-startup --disable-autoexec`、CPU の Cycles・Standard）で連番 PNG に描き、qtrle の `__cache__/artifacts/blender/<鍵>.mov` にまとめて `_finalize_hold_object` で Object にする。bpy を使うワーカー `blender_runtime.py` だけ GPL-3.0-or-later（本体は MIT のまま。docs/blender_puppet.md）。**重なる所**: モジュール名 `blender.py` と生成物のディレクトリ `artifacts/blender/`、§4 で足す予定だった `_HOLD_ARTIFACT_KINDS` の `"blender"`（入っている。ただし `stillseq.py` は名前つきの定数にせず `[:2]` で組を分解している）。**使い回せる所**: Blender の起動・timeout・ログの末尾つきの失敗・全コマの実在の確認 → ffmpeg で符号化 → `_commit_verified`（`_render_batch`）の流れ、実行ファイルを PATH から引く `_renderer_identity`、Blender の無い環境の skip の形とテスト（`tests/test_blender_puppet.py`）、CI の Blender 実レンダのジョブ（ci.yml）。ドライバ・svb も bpy を使うので、置き場所とライセンスの範囲は `blender_runtime.py` と同じ扱いにする。**食い違い**（M4 の初めにどちらへ寄せるか決める）: ① 鍵は Blender の実行ファイルの内容指紋と、`blender.py`・`blender_runtime.py` の内容指紋を入れる（§5 は `_BLENDER_VER` と版 X.Y で、内容指紋は入れない。実装を1字直しても作り直しになる）② 実行ファイルは引数 `blender=` → PATH（§5 は環境変数 `SCRIPTVEDIT_BLENDER` → PATH）③ dry_run の cache 側は「連番の型 → Blender のコマンド」と「.mov → ffmpeg」で、Blender のコマンドに引数の実行ファイル名とワーカーの絶対パスが入る（render_key がマシンで変わる。§5 は `track.json → ["<BLENDER>", 鍵]`）④ 作業フォルダは一時ディレクトリで、中断からの再開とロックが無い ⑤ 器は qtrle の .mov、寸法は rig の canvas か `size=`（§4 は Project の寸法で .mp4 / .webm。器は M3 で実測）⑥ 命中は stills と同じ「0 バイトでない」だけで、track が無い。puppet_clip は部品を2D で動かす口として残し、`blender()` は同じモジュールに足して起動の部分を共有する。
