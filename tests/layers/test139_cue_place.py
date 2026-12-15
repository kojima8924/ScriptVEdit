from scriptvedit import *

# Cue（後で解ける時刻）で置く: obj.at(秒)・obj.end ± 秒で @ と show_until・anchor(名前, at=)・
# 語の Cue（say.at("語")）。tts と tts_marks は tests/projects.py の控え（_mock_tts_with_marks）で代役する
bg = Object(asset("images/shape_badge.png"))
bg.time(3, name="head") <= move(x=0.5, y=0.5, anchor="center")

# bg の頭から 1.5 秒（2.5 秒まで）
dot = Object(asset("images/shape_dots.png"))
dot.show(1) @ bg.at(1.5)
dot <= move(x=0.25, y=0.3, anchor="center")

# bg の終わりの 0.5 秒前から、終わりの 1 秒後まで（2.5〜4 秒）
tail = Object(asset("images/shape_starburst.png"))
tail.show_until(bg.end + 1.0) @ (bg.end - 0.5)
tail <= move(x=0.75, y=0.3, anchor="center")

# 別のレイヤーへ渡す時刻（bg の頭から 2 秒）
anchor("mid", at=bg.at(2.0))

# 語りは bg の後（3 秒から）。印は語「え」が読まれる 0.25 秒前に出す
say = narrate("あいう、えお。", backend="voicevox", speaker=3, subtitle=False)
mark = Object(asset("images/shape_figure.png"))
mark.show(0.5) @ (say.at("え") - 0.25)
mark <= move(x=0.5, y=0.8, anchor="center")
