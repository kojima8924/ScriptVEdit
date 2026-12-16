from scriptvedit import *

# sc.screen(obj, on=…, anchor=…)（scene M3）: world（画面の2倍）の帯へ寄る途中で出るバッジを、帯の中の点
# （帯の px）へ下辺の中点（anchor="bottom"）で付ける。点の模様は world の点へ中心で付ける（奇数の位置は
# 透明な 1px を足して偶数の位置へ重ねる）。どちらも出た時に点が映る位置に止まり、寄りには付いて行かない
with scene("資料", 4, size=(2560, 1440)) as sc:
    band = Object(asset("images/banner_wide.png")).show(4) <= move(x=0.4, y=0.4)
    sc.zoom(band, at=0.5, dur=2, margin=40)
    badge = Object(asset("images/shape_badge.png")).show(2) <= scale(0.25)
    badge @ 1.3
    sc.screen(badge, on=(band, (300, 80)), anchor="bottom")
    dots = Object(asset("images/shape_dots.png")).show(4) <= scale(0.5)
    sc.screen(dots, on=(1801, 1001))
