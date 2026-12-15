from scriptvedit import *

# 別のレイヤーから名前で引く: pause.until(Cue)・@ (cue("名前") ± 秒)
pause.until(cue("mid") + 0.5)
late = Object(asset("images/shape_portrait.png"))
late.time(1) <= move(x=0.5, y=0.5, anchor="center")

peek = Object(asset("images/shape_dots.png"))
peek.show(0.5) @ (cue("head.end") + 0.25)
peek <= move(x=0.85, y=0.85, anchor="center")
