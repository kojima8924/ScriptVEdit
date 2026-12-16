# 同梱データの出典と利用条件（src/scriptvedit/data/）

scriptvedit の同梱の素材・データ（`assets/` とこの `data/`）は全部自作（[ASSETS.md](../../../ASSETS.md)）だが、
このフォルダの地図のデータだけは**第三者のデータ（パブリックドメイン）**で、その原則の例外。例外は
同じ Natural Earth の2つだけ: **1:110m の陸**（`ne_110m_land_1440.png`。globe の陸）と
**1:50m の陸と国境**（`ne_50m_land_borders.svgeo`。geomap の下地）。
（素材ではなくライブラリとして同梱している `formula()` 用の KaTeX（`templates/vendor/katex/`。MIT）は
この原則の外で、同じディレクトリの README にあるライセンスに従う。`licenses/` は同梱のワーカーの
ライセンス文で、これも素材ではない。）

## ne_110m_land_1440.png

`globe()` の陸地の既定（`land=True`）。正距円筒（経度 -180〜180 → x、緯度 90〜-90 → y）の
1440×720・1bit の白黒マスク（白が陸）。11,867 バイト。

- 出典: Natural Earth — Land（1:110m physical vectors, `ne_110m_land`, v4.1.0）
  <https://www.naturalearthdata.com/downloads/110m-physical-vectors/110m-land/>
- 取得元（Natural Earth 公式の配布 CDN）: <https://naciscdn.org/naturalearth/110m/physical/ne_110m_land.zip>
- 元データ（zip）の SHA-256: `1926c621afd6ac67c3f36639bb1236134a48d82226dc675d3e3df53d02d2a3de`
- 利用条件: パブリックドメイン（<https://www.naturalearthdata.com/about/terms-of-use/>）

  > All versions of Natural Earth raster + vector map data found on this website are in the
  > public domain. You may use the maps in any manner, including modifying the content and
  > design, electronic dissemination, and offset printing.

- クレジット（任意。推奨の表記）: **Made with Natural Earth.**
- 加工: `scripts/make_land_mask.py` が .shp の多角形（外側の環を塗り、穴を抜く）を
  1440×720 に塗って 1bit にした。手で描き足した所は無い。
- 再現の確かめ方: `python scripts/make_land_mask.py --zip ne_110m_land.zip --check`
  （同じ手順で作ったマスクと、この PNG の画素・tEXt を比べる）
- この PNG 自身の SHA-256: `6a8417322b91503cd396618aa741211eb9a120124bc5a7a46ba7384dc997aa61`
- 出典・利用条件・元データの SHA-256 は PNG の tEXt（`Source` / `License` / `SourceSHA256`）にも
  書いてある（ファイルだけを持ち出しても分かるように）。

### 同梱した理由

自作で大陸の形を描くと、不正確な地図が実データに見えてしまう。同梱しないと利用者ごとに
`make_land_mask.py` を走らせる（ネットに出る）手間がかかり、`globe()` の既定も
「陸の無い地球」になっていた。パブリックドメインなので、MIT のコードと一緒に配っても
条件はぶつからない（ユーザーの承認のうえで同梱した。2026-10-03）。

動画に地図を出すときは、字幕の出典の欄などに「地図: Natural Earth」と添えることを勧める
（義務ではない）。

## ne_50m_land_borders.svgeo

`geomap()` の下地の既定（`basemap=True`）。陸の多角形（1,420 件・60,669 点）と国境の線（390 件・
19,859 点。種類 `FEATURECLA` の名前つき）を、座標を 1e-4 度に丸めた差分の整数にして zlib で縮めた
自前の形式（scripts/make_geo_data.py の docstring に形式を書いた）。337,794 バイト。

- 出典:
  - Natural Earth — Land（1:50m physical vectors, `ne_50m_land`, v4.1.0）
    <https://www.naturalearthdata.com/downloads/50m-physical-vectors/50m-land/>
  - Natural Earth — Admin 0 – Boundary Lines（1:50m cultural vectors,
    `ne_50m_admin_0_boundary_lines_land`, v5.1.0）
    <https://www.naturalearthdata.com/downloads/50m-cultural-vectors/50m-admin-0-boundary-lines/>
- 取得元（Natural Earth 公式の配布 CDN）:
  - <https://naciscdn.org/naturalearth/50m/physical/ne_50m_land.zip>
  - <https://naciscdn.org/naturalearth/50m/cultural/ne_50m_admin_0_boundary_lines_land.zip>
- 元データ（zip）の SHA-256:
  - `ne_50m_land.zip`: `0b8e670cf80dce9cbebe2a193bc44ba5602758c22e1fa603980553646d7ff162`
  - `ne_50m_admin_0_boundary_lines_land.zip`: `02f369ae10578c4ce33fc4a08f8cdd69ea11eb39b44d7923e88eb7199aaff8ea`
- 利用条件: パブリックドメイン（<https://www.naturalearthdata.com/about/terms-of-use/>。上の 1:110m と同じ）
- クレジット（任意。推奨の表記）: **Made with Natural Earth.**
- 加工: `scripts/make_geo_data.py` が .shp の多角形と線を読み（`scriptvedit.geofetch`。標準ライブラリだけ）、
  座標を 1e-4 度に丸めた。間引き・手で描き足した所は無い（単純化は geomap が描くときに行う）。
- 再現の確かめ方: `python scripts/make_geo_data.py --land ne_50m_land.zip --borders ne_50m_admin_0_boundary_lines_land.zip --check`
  （同じ手順で作った中身とヘッダを、このファイルを展開したものと比べる）
- このファイル自身の SHA-256: `15c66745e46c3c12ec2479ad849f2619bfc05a3013631e8abea082a4a4be718e`
- 出典・利用条件・元データの SHA-256 はファイルの先頭のヘッダ（1行の JSON。`source` / `license` /
  `source_sha256`）にも書いてある。
- 国境の線は Natural Earth の「事実上の」線で、係争地の扱いは Natural Earth の方針に従う（種類が
  係争中・未確定・管理ラインの線は geomap が破線で描く）。

### 1:50m を同梱した理由

県や州の塗り・経路を載せる地図（geomap）の下地は、1:110m だと海岸線が粗く、国境も無い。利用者ごとに
ネットへ出て取る手間をなくすため、1:50m の陸と国境を同梱した（ユーザーの承認のうえで。2026-12-10。
docs/plan/README.md §8.2）。県・州の形（admin 1）は大きいので同梱せず、`python -m scriptvedit fetch
naturalearth admin_1_states_provinces --bbox … --out …` で必要な範囲だけを取る。
