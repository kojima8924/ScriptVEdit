from scriptvedit import *

# scale Effect: 0.5倍→1.5倍（lambda u: lerp で倍率を動かす）+ move
img = Object(asset("images/shape_badge.png"))
img <= resize(sx=0.3, sy=0.3)
img.time(2) <= scale(lambda u: lerp(0.5, 1.5, u)) & move(x=0.5, y=0.5, anchor="center")
