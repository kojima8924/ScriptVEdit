from scriptvedit import *

# 傾き（scene M6）: 原文の紙面（帯）へ正面で寄り、寄ったまま傾ける（角度が動く間の隅は st / ld で
# 進行度 → 幅・角度 → 奥行きの倍率の順に置く式）→ 傾きを保って帯の右へ流す（角度が動かない間の隅は
# 幅の1次式）→ 正面へ戻しながら world 全体へ引く。訳の札は傾いた面の点へ下辺の中点で付ける
with scene("訳", 6, size=(2560, 1440)) as sc:
    band = Object(asset("images/banner_wide.png")).show(6) <= move(x=0.4, y=0.4)
    sc.zoom(band, at=0.3, dur=1, margin=40)
    sc.zoom(band, at=1.5, dur=1.2, margin=40, tilt=(-18, 8))
    sc.zoom((band, (700, 100, 1500, 560)), at=3, dur=1, easing=None)
    sc.zoom(None, land=5.8, dur=1, tilt=(0, 0))
    lab = Object(asset("images/shape_badge.png")).show(1.5) <= scale(0.25)
    lab @ 2.8
    sc.screen(lab, on=(band, (1100, 120)), anchor="bottom")
