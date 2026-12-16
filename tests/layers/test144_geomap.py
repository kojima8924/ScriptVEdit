from scriptvedit import *

# geomap（地図）: 同梱の陸と国境（Natural Earth 1:50m）の上に、手で作った2つの区画の塗り・
# 大円の経路（矢じりつき）・札・凡例を図の頭からの秒で出す。生成物は frames() と同じ
# __cache__/artifacts/frames/<鍵>.mov（dry_run では描かない）。区画の GeoJSON は自作の矩形。
# 字は同梱の自作フォントの ASCII（文字の寸法を OS 間で固定する）。
# 鍵にはフォントの内容指紋と Pillow の版が入る（比較ではハッシュだけを畳む）。
FONT = here("../golden/textmove/svtm_block.ttf")
m = geomap((30, 128, 40, 142), font=FONT, label_size=20)
m.shapes(here("test144_geomap_shapes.geojson"), key="code")
m.region("WEST", at=0.2, color="accent", legend="WEST")
m.region("EAST", at=0.6, color="#2f7de1", dur=0.3, legend="EAST")
m.route([(34.0, 132.5), (36.0, 138.5)], at=0.5, dur=1.0, head=12, color="fg", legend="ROUTE")
m.label((36.0, 138.5), "GOAL", at=1.2, until=2.2)
m.legend("br", at=0.2)
m.build().time(3)
