from scriptvedit import *

# mute（タイムラインの区間で下げる）: loop(crossfade) + duck_under と併用し、3つの形で書く
# （数値の段・Cue とアンカー名の区間・end=None で止める）。アンカーは別のレイヤー（test140_mute_marks.py）
narr = Object(asset("audio/効果音.mp3"))
narr.time(2)
bgm = Object(asset("audio/bgm_loop.mp3"))
bgm.time(12) <= loop(crossfade=1.5, tail=24, head=0.5) & avolume(0.6) & duck_under(narr, ratio=6)
# 声の終わりの 1 秒後から章2 の頭まで無音（頭で戻る）
bgm <= mute(narr.end + 1.0, "ch2", fade=1.5, back=0)
# 段: この間だけ 6 dB 下げる
bgm <= mute(8.0, 9.5, db=-6, fade=0.5, back=0.5)
# 語の 0.5 秒前に無音。戻さない
bgm <= mute(cue("答え") - 0.5, fade=1)
