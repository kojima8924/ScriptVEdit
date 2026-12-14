from scriptvedit import *

# 動画と字（text 系）を重ねる。並列レンダのチャンクのコマンドの控え
# （tests/test_parallel_cmds.py。総尺 4 秒を 2 秒の所で2つに分ける）にも使う。
# 1つ目の字は全編、動画は 0.5 秒から 3 秒間（3.5 秒まで。区間の境目をまたぐ。start>0 なので
# 動画の入力に settb と tpad が付く。Effect は live の move だけなので、焼かずに
# 素材の mp4 をそのまま入力にする）、2つ目の字は 2.5 秒から（後ろの区間だけに出る）。
title = text("動画と字", x=0.5, y=0.12, size=40, color="white")
title.show(4) <= fade(lambda u: clip(u * 4, 0, 1))

pause.time(0.5)
movie = Object(asset("video/clip_with_audio.mp4"))
movie.show(3) <= move(x=0.5, y=0.55, anchor="center")

pause.time(2.0)
caption = text("後ろの区間の字", x=0.5, y=0.88, size=32, color="yellow")
caption.time(1.5)
