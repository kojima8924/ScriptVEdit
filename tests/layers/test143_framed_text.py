from scriptvedit import *

# framed_text（枠つきの字）: 線の長方形が先に引かれ、字が後からフェードで現れる決め言葉と、
# 最初から出ている太い枠の判（draw=0, fade=0 の1コマの図を time() で保持し、rotate で傾ける）。
# 生成物は frames() と同じ __cache__/artifacts/frames/<鍵>.mov（dry_run では描かない）。
# 字は同梱の自作フォントの ASCII（文字の寸法を OS 間で固定する）。
# 鍵にはフォントの内容指紋と Pillow の版が入る（比較ではハッシュだけを畳む）。
FONT = here("../golden/textmove/svtm_block.ttf")
kp = framed_text("NEVER AGAIN", size=64, font=FONT)
kp.time(2.5) <= move(x=0.5, y=0.35, anchor="center")
stamp = framed_text("FAKE", size=96, font=FONT, color="#e0241b", line_width=10, draw=0, fade=0)
stamp @ 1.0
stamp.time(1.5) <= rotate(deg=-12, expand=True)
stamp <= move(x=0.5, y=0.7, anchor="center")
