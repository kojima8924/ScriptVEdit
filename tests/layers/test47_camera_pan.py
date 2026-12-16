from scriptvedit import *

# 矩形から矩形へのパン&ズーム（消した ken_burns の置き換え。scene M3）: 場面のカメラで書く。
# dur=0 のカットで始めの範囲（画像全体）を映し、同じコマから3秒かけて中の矩形へ寄る。
# 矩形は画像の px の (x0, y0, x1, y1)（ken_burns の (x, y, w, h) ではない）
with scene("tiles", 3) as sc:
    img = Object(asset("images/bg_pattern_tiles.jpg")).show(3)
    sc.zoom((img, (0, 0, 800, 450)), dur=0)
    sc.zoom((img, (200, 150, 600, 375)), at=0, dur=3, easing="ease_in_out_quad")
