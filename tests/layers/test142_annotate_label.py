from scriptvedit import *

# annotate の札（doc M1）: 名前つきの矩形（rects=）・板つきの札（label。plate と stripe）・
# 矩形の並びの下線（1行ずつに展開）・dur=0 のカット・land で寄り終える zoom。
# 生成物は frames() と同じ __cache__/artifacts/frames/<鍵>.mov（dry_run では描かない）。
# 札の字は同梱の自作フォントの ASCII（文字の寸法を OS 間で固定する）。
# 鍵にはフォントの内容指紋と Pillow の版が入る（比較ではハッシュだけを畳む）。
FONT = here("../golden/textmove/svtm_block.ttf")
R = {"title": (120, 80, 1450, 300), "body": (120, 340, 1450, 560)}
a = annotate(asset("images/banner_wide.png"), size=(960, 400), rects=R)
a.underline([(120, 340, 1450, 440), (120, 460, 1100, 560)], at=0.3, dur=0.8)
a.box("title", at=0.0, dur=0)                      # カット: 0 秒のコマから出ている
a.label("title", "2019 Statement", at=0.4, font=FONT)
a.label(None, "Sample", look="stripe", inside=True, align="end", size=28, font=FONT)
a.zoom("title", land=2.5, dur=1.0)                 # 2.5 秒に寄り終える（1.5 秒から寄る）
fig = a.build()
fig.time() <= move(x=0.5, y=0.5, anchor="center")
