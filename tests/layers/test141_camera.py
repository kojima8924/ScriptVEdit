from scriptvedit import *

# カメラつきの場面（scene の size と zoom）: world は画面の2倍。メンバー（横長の帯・バッジ）は
# 透明な world へ重ね、zoom 2つ（バッジへ寄る → world 全体へ引く。land で着地を書く）で画面へ映す。
# 点の模様は sc.screen で画面に固定し、字幕（text。drawtext 系）は書かなくても固定される
# （どちらも場面の画の上に作った順で重なる）。
with scene("資料", 4, size=(2560, 1440)) as sc:
    band = Object(asset("images/banner_wide.png")).show(4) <= move(x=0.35, y=0.3)
    badge = Object(asset("images/shape_badge.png")).show(4) <= move(x=0.72, y=0.62)
    dots = Object(asset("images/shape_dots.png")).show(4) <= move(x=0.04, y=0.05, anchor="topleft")
    sc.screen(dots)
    cap = text("字幕は動かない", x=0.5, y=0.9, size=36, color="white")
    cap.time(4)
    sc.zoom(badge, at=0.5, dur=1.5, margin=40)
    sc.zoom(None, land=3.5, dur=1)
