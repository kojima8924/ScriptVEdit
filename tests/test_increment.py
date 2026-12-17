# -*- coding: utf-8 -*-
"""段階的な書き出し render(incremental=True)（increment.py。base M4）のテスト

docs/plan/area_base.md §7 の incremental の受け入れ条件:
  ① 場面3つ以上（またぐ静止画・通しの stills() の列・保持中の図・境目の1枚・フェード・焼いた
     Effect）で、_render_segment(…, lossless=True) のコマ・コマ数が1本レンダ（同じ -qp 0）と一致し、
     段階的な書き出しの出力の pts・音声の PCM が1本レンダと一致する
  ② 前の場面の尺を +1コマ・+0.5秒にしても、後ろの区間の鍵が変わらず ffmpeg が走らない
  ③ 列の1項目を直すと、書き出す区間はその区間だけ
  ④ progress_bar があれば1区間（点検の info segment-whole）
  ⑤ 同時数（configure(parallel=)）を変えても鍵が同じ（-threads は鍵に入らない）
  ⑥ dry_run が cold / warm で一致
  ⑦ 0 バイト・コマ数違いの区間を作り直す
ほかに: 時刻表の segments・点検の scene-off-grid / segment-straddler・命中で mtime を更新・
blend_mode の透明キャンバスの尺（窓の終わり）。
エラーケースは tests/test_errors.py の check_increment_*。
"""
import os
import shutil
import subprocess
import time

import pytest

import scriptvedit as sv
import scriptvedit.ffmpeg as _ffmpeg
from scriptvedit import increment as inc
from scriptvedit.cache import _touch_hit
from scriptvedit.context import _exec_stack, activate, current_project

_HAS_FFMPEG = (shutil.which("ffmpeg") is not None
               and shutil.which("ffprobe") is not None)
_ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
_W, _H, _FPS = 160, 90, 30


@pytest.fixture(autouse=True)
def _restore_project_globals():
    old_current = current_project()
    old_stack = list(_exec_stack)
    activate(None)
    _exec_stack[:] = []
    try:
        yield
    finally:
        activate(old_current)
        _exec_stack[:] = old_stack


@pytest.fixture
def work(tmp_path, monkeypatch):
    """作業ディレクトリを tmp_path へ移す（__cache__ は cwd 相対。リポジトリのキャッシュに触らない）"""
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _need_ffmpeg():
    if not _HAS_FFMPEG:
        pytest.skip("ffmpeg/ffprobe が無い環境")


def _asset(rel):
    return os.path.join(_ASSETS, rel).replace("\\", "/")


def _clip(tmp):
    """音声の無い短い動画（lavfi の testsrc2 から作る自作の素材。リポジトリに入れない大きな素材に頼らない）"""
    path = os.path.join(str(tmp), "clip_noaudio.mp4")
    if not os.path.exists(path):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                        "-i", f"testsrc2=size=320x180:rate={_FPS}:duration=6",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", path], check=True)
    return path.replace("\\", "/")


def _pages(tmp, n=5, edit=None):
    """字幕ページの代わりの透過 PNG（Pillow で描く）。edit の番号のページだけ描き変える"""
    pytest.importorskip("PIL", reason="Pillow が無い環境")
    from PIL import Image, ImageDraw
    out = []
    for i in range(n):
        path = os.path.join(str(tmp), f"pg{i}.png")
        im = Image.new("RGBA", (64, 36), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle((2 + 4 * i, 4, 30 + 4 * i, 30), fill=(250, (50 * i) % 256, 90, 255))
        if edit == i:
            d.ellipse((40, 4, 60, 30), fill=(20, 240, 240, 255))
        im.save(path)
        out.append(path.replace("\\", "/"))
    return out


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(text)
    return str(path)


def _build(tmp, *, d1=2.0, edit=None, extra=""):
    """場面3つ（s1・s2・s3）の Project。

    s1: 静止画（場面の終わりまで＝境目の1枚）。s2: フェード（焼く）と resize した動画（焼く。s3 の頭の
    1コマに映る＝境目の1枚）。s3: 静止画。別のレイヤー: 通しの stills() の列（s1 の尺に合わせて
    後ろの項目をずらす）、frames() の図（0.5 秒描いた後、保持したまま s2・s3 の頭まで映る）、s1 と s2 を
    またぐ静止画（resize を焼いた画像のチェックポイント）。音声は BGM 1本。
    """
    pages = _pages(tmp, edit=edit)
    shift = d1 - 2.0
    items = [(q, round(i * 1.2 + (shift if i >= 2 else 0.0), 6)) for i, q in enumerate(pages)]
    total = 7.0 + shift
    main = _write(os.path.join(str(tmp), "main_layer.py"), f"""from scriptvedit import *
with scene("s1", duration={d1!r}):
    a = Object({_asset('images/shape_figure.png')!r})
    a.time({d1!r}) <= move(x=0.3, y=0.5)
with scene("s2"):
    b = Object({_asset('images/shape_badge.png')!r})
    b.time(2.0) <= fade(lambda u: u)
    c = Object({_clip(tmp)!r})
    c.time(1.0) <= resize(sx=0.3, sy=0.3)
with scene("s3"):
    e = Object({_asset('images/shape_dots.png')!r})
    e.time(2.0)
{extra}""")
    col = _write(os.path.join(str(tmp), "col_layer.py"), f"""from scriptvedit import *
import numpy as np
col = stills({items!r}, total={total!r})
col.time({total!r}) <= move(x=0.75, y=0.3)
def draw(i):
    img = np.zeros((24, 32, 4), np.uint8)
    img[4:20, 2 + i:12 + i] = (255, 255, 0, 255)
    return img
fig = frames(draw, 15, key="inc-hold", size=(32, 24))
fig.time(4.0) <= move(x=0.2, y=0.2)
fig @ (1.0 + {shift!r})
""")
    span = _write(os.path.join(str(tmp), "span_layer.py"), f"""from scriptvedit import *
pause.time(1.5 + {shift!r})
s = Object({_asset('images/shape_starburst.png')!r})
s <= resize(sx=0.2, sy=0.2)
s.time(1.5) <= move(x=0.85, y=0.8)
""")
    aud = _write(os.path.join(str(tmp), "aud_layer.py"), f"""from scriptvedit import *
m = Object({_asset('audio/bgm_loop.mp3')!r})
m.time(6.5)
""")
    p = sv.Project()
    p.configure(width=_W, height=_H, fps=_FPS, background_color="#203040")
    p.layer(main, priority=1)
    p.layer(col, priority=2)
    p.layer(span, priority=3)
    p.layer(aud, priority=0)
    return p


def _plan(p):
    """dry_run で解いてから区間の計画を返す"""
    p.render("x.mp4", dry_run=True)
    return inc._plan(p)


def _frames(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo",
                          "-pix_fmt", "yuv420p", "-"], capture_output=True, check=True).stdout
    n = _W * _H * 3 // 2
    return [raw[i:i + n] for i in range(0, len(raw), n)]


def _pts(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "packet=pts_time", "-of", "csv=p=0", path],
                         capture_output=True, text=True, check=True).stdout.split()
    return sorted(float(x) for x in out)


def _pcm(path):
    return subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a", "-f", "s16le", "-"],
                          capture_output=True, check=True).stdout


@pytest.fixture
def spawned(monkeypatch):
    """ffmpeg の起動を数える（出力パスの列）"""
    calls = []
    orig = _ffmpeg._spawn_ffmpeg

    def spy(cmd, timeout, **kw):
        calls.append(str(cmd[-1]))
        return orig(cmd, timeout, **kw)
    monkeypatch.setattr(_ffmpeg, "_spawn_ffmpeg", spy)
    return calls


def _vseg_runs(calls):
    return [c for c in calls if os.path.basename(os.path.dirname(c)) == "vseg"]


# --- ① 1本レンダとの一致 ----------------------------------------------------------------

def test_segments_match_single_render(work):
    """① 区間ごとの可逆の書き出しが1本レンダ（-qp 0）とコマまで同じ。段階的な書き出しの出力は
    コマ数・pts・音声の PCM が1本レンダと同じで、映像の差は非可逆の符号化の誤差だけ"""
    _need_ffmpeg()
    pytest.importorskip("numpy", reason="numpy が無い環境")
    import numpy as np
    p = _build(work)
    p._encoder_args = ["-qp", "0"]   # 1本レンダも可逆（区間の lossless=True と同じ符号化）
    p.render("full.mp4")
    full = _frames("full.mp4")
    lay = inc._plan(p)
    assert len(lay.segments) >= 3
    kinds = {m.kind for s in lay.segments for m in s.members}
    assert {"shift", "still", "stills", "hold"} <= kinds
    # 境目の1枚: s2 の動画（s3 の頭のコマまで映る）が最後の区間に入り、原点を引き戻す
    last = lay.segments[-1]
    assert any(m.kind == "shift" and m.f0 < last.k0 for m in last.members)
    assert last.ko < last.k0
    for s in lay.segments:
        out = f"seg_{s.k0}.mp4"
        inc._render_segment(p, s, out, lossless=True)
        got = _frames(out)
        assert len(got) == s.frames
        assert got == full[s.k0:s.k1], f"区間 [{s.k0}, {s.k1}) のコマが1本レンダと違う"
    q = _build(work)
    q.render("inc.mp4", incremental=True)
    inc_frames = _frames("inc.mp4")
    assert len(inc_frames) == len(full)
    assert _pts("inc.mp4") == _pts("full.mp4")
    assert _pcm("inc.mp4") == _pcm("full.mp4")
    diff = [np.abs(np.frombuffer(a, np.uint8).astype(int) - np.frombuffer(b, np.uint8).astype(int))
            for a, b in zip(inc_frames, full)]
    assert float(np.mean([d.mean() for d in diff])) < 1.0   # 非可逆の符号化の誤差だけ


# --- ② ③ 鍵が変わらない・直した区間だけ書き出す ------------------------------------------

def test_upstream_length_keeps_later_keys(work):
    """② 前の場面の尺を +1コマ・+0.5秒にしても、後ろの区間の鍵が変わらない"""
    base = [s.key for s in _plan(_build(work)).segments]
    for d1 in (2.0 + 1 / _FPS, 2.5):
        keys = [s.key for s in _plan(_build(work, d1=d1)).segments]
        assert len(keys) == len(base)
        assert keys[0] != base[0]          # 尺を変えた場面の区間は変わる
        assert keys[1:] == base[1:], f"d1={d1}"


def test_upstream_length_runs_no_ffmpeg_for_later_segments(work, spawned):
    """② 実際に書き出し直すと、後ろの区間の ffmpeg は走らない（書き出す区間は前の1つだけ）"""
    _need_ffmpeg()
    _build(work).render("o.mp4", incremental=True)
    spawned.clear()
    p = _build(work, d1=2.5)
    p.render("o.mp4", incremental=True)
    lay = inc._plan(p)
    runs = _vseg_runs(spawned)
    assert len(runs) == 1 and os.path.basename(runs[0]).startswith(lay.segments[0].key)


def test_editing_one_item_writes_only_its_segment(work, spawned):
    """③ 通しの stills() の列の1項目（s2 に出る3枚目）を直すと、書き出す区間は s2 の区間だけ"""
    _need_ffmpeg()
    before = [s.key for s in _plan(_build(work)).segments]
    after = [s.key for s in _plan(_build(work, edit=2)).segments]
    assert [a == b for a, b in zip(before, after)] == [True, False, True]
    _build(work).render("o.mp4", incremental=True)
    spawned.clear()
    _build(work, edit=2).render("o.mp4", incremental=True)
    runs = _vseg_runs(spawned)
    assert len(runs) == 1 and os.path.basename(runs[0]).startswith(after[1])


# --- ④ ⑤ ⑥ ⑦ -----------------------------------------------------------------------------

def test_progress_bar_makes_one_segment(work):
    """④ progress_bar（総尺が式に入る）があれば全体を1区間にし、点検の info segment-whole を出す"""
    p = _build(work, extra="progress_bar()\n")
    lay = _plan(p)
    assert len(lay.segments) == 1 and lay.whole and "progress_bar" in lay.whole
    seg = lay.segments[0]
    assert (seg.k0, seg.ko, seg.k1) == (0, 0, lay.total)
    codes = [f["code"] for f in p.audit(quiet=True)]
    assert "segment-whole" in codes


def test_concurrency_does_not_change_keys(work):
    """⑤ 同時数（configure(parallel=)）を変えても鍵が同じ。-threads は鍵に入らない"""
    keys = []
    for n in (1, 4):
        p = _build(work)
        p.configure(parallel=n)
        keys.append([s.key for s in _plan(p).segments])
    assert keys[0] == keys[1]
    seg = _plan(_build(work)).segments[0]
    with_threads = seg.cmd[:-1] + ["-threads", "8", seg.cmd[-1]]
    assert inc._segment_key(with_threads, seg.frames) == inc._segment_key(seg.cmd, seg.frames)
    other = list(seg.cmd)
    other[-1] = "elsewhere.mp4"   # 出力パスも鍵に入らない
    assert inc._segment_key(other, seg.frames) == seg.key


def test_dry_run_is_cold_warm_stable(work):
    """⑥ dry_run の main・cache が cold / warm（実レンダの後）で同じ。cache に区間・切り出した列・
    最後のコマ・音声レグが載る"""
    _need_ffmpeg()
    cold = _build(work).render("o.mp4", dry_run=True, incremental=True)
    _build(work).render("o.mp4", incremental=True)
    warm = _build(work).render("o.mp4", dry_run=True, incremental=True)
    assert cold == warm
    dirs = {part for k in cold["cache"] for part in os.path.normpath(k).split(os.sep)[:-1]}
    assert {"vseg", "stills", "frames", "audio_leg", "checkpoint"} <= dirs
    assert "concat" in cold["main"] and cold["main"][-1] == "o.mp4"
    # 区間を書き出さない普通の dry_run は変わらない（区間は incremental=True のときだけ載る）
    plain = _build(work).render("o.mp4", dry_run=True)
    assert not any("vseg" in k for k in plain["cache"])


def _build_live_scale(tmp):
    """場面2つ。どちらも静止画に焼く fade と live の scale（-scale。§4.1 の pad が寸法で決まる）"""
    lay = _write(os.path.join(str(tmp), "ls.py"), f"""from scriptvedit import *
with scene("s1", duration=2.0):
    a = Object({_asset('images/shape_figure.png')!r})
    a.time(2.0) <= fade(lambda u: u) & -scale(lambda u: 1 + 0.2 * u)
with scene("s2", duration=2.0):
    b = Object({_asset('images/shape_badge.png')!r})
    b.time(2.0) <= fade(lambda u: u) & -scale(lambda u: 1 + 0.2 * u)
""")
    p = sv.Project()
    p.configure(width=_W, height=_H, fps=_FPS)
    p.layer(lay)
    return p


def test_cold_warm_real_render_keys_match(work, spawned):
    """⑥ 実レンダの鍵も cold / warm で同じ（チェックポイントの寸法を dry_run と同じく不明扱いで鍵を
    取る）。dry_run の vseg のキー＝1回目の実レンダが書いた区間＝時刻表の id で、無変更の2回目は
    区間の ffmpeg を走らせない"""
    _need_ffmpeg()
    dry = _build_live_scale(work).render("o.mp4", dry_run=True, incremental=True)
    dry_keys = sorted(os.path.basename(k).split(".")[0] for k in dry["cache"]
                      if os.path.basename(os.path.dirname(k)) == "vseg")
    assert len(dry_keys) == 2
    assert any("pad=" in " ".join(v) for v in dry["cache"].values())   # 生成物は寸法不明
    spawned.clear()
    _build_live_scale(work).render("o.mp4", incremental=True)
    written = sorted(os.path.basename(r).split(".")[0] for r in _vseg_runs(spawned))
    assert written == dry_keys
    spawned.clear()
    p = _build_live_scale(work)
    p.render("o.mp4", incremental=True)
    assert _vseg_runs(spawned) == []
    assert sorted(s["id"] for s in p.timetable()["segments"]) == dry_keys


def test_make_layer_gets_checkpoints_when_segments_hit(work):
    """cache='make' のレイヤーは、区間がすべて命中してもチェックポイントを作る（gc で消えた後でも
    レイヤーキャッシュの webm を焼ける）"""
    _need_ffmpeg()
    _build_live_scale(work).render("o.mp4", incremental=True)
    shutil.rmtree(os.path.join(str(work), "__cache__", "artifacts", "checkpoint"),
                  ignore_errors=True)
    p = _build_live_scale(work)
    p._layer_specs[0]["cache"] = "make"
    p.render("o.mp4", incremental=True)
    assert os.listdir(os.path.join(str(work), "__cache__", "artifacts", "checkpoint"))


def _build_audio_cp(tmp, vol):
    """場面3つ。s2 の音声つきの動画に fade を焼く（チェックポイント）。BGM は別のレイヤー"""
    main = _write(os.path.join(str(tmp), "main_layer.py"), f"""from scriptvedit import *
with scene("s1", duration=2.0):
    a = Object({_asset('images/shape_figure.png')!r})
    a.time(2.0)
with scene("s2", duration=2.0):
    c = Object({_asset('video/clip_with_audio.mp4')!r})
    c.time(1.5) <= fade(lambda u: u)
with scene("s3", duration=2.0):
    e = Object({_asset('images/shape_dots.png')!r})
    e.time(2.0)
""")
    aud = _write(os.path.join(str(tmp), "aud_layer.py"), f"""from scriptvedit import *
m = Object({_asset('audio/bgm_loop.mp3')!r})
m.time(5.0) <= avolume({vol!r})
""")
    p = sv.Project()
    p.configure(width=160, height=90, fps=30)
    p.layer(main, priority=1)
    p.layer(aud, priority=0)
    return p


def test_audio_leg_rebuild_recreates_checkpoints(work):
    """区間がすべて命中しても、音声レグを作り直すときは音声つきの Object のチェックポイントを作る
    （音声レグは映像入力の添字を保つためにチェックポイントを -i に入れる。gc で消えた後に BGM の
    音量だけ直しても入力を開けずに落ちない）"""
    _need_ffmpeg()
    for rel in ("video/clip_with_audio.mp4", "audio/bgm_loop.mp3"):
        if not os.path.exists(_asset(rel)):
            pytest.skip(f"素材 {rel} が無い環境")
    _build_audio_cp(work, 0.5).render("o.mp4", incremental=True)
    cp_dir = os.path.join(str(work), "__cache__", "artifacts", "checkpoint")
    assert os.listdir(cp_dir)
    shutil.rmtree(cp_dir)
    p = _build_audio_cp(work, 0.3)
    p.render("o2.mp4", incremental=True)
    assert os.listdir(cp_dir)
    assert len(_frames("o2.mp4")) == 180

def test_bad_segments_are_rebuilt(work, spawned):
    """⑦ 0 バイト・コマ数の違う区間は使わずに作り直す。命中は ffmpeg を走らせず mtime を更新する"""
    _need_ffmpeg()
    p = _build(work)
    p.render("o.mp4", incremental=True)
    lay = inc._plan(p)
    s1, s2, s3 = lay.segments[:3]
    assert s1.frames != s2.frames
    with open(s2.path, "wb"):
        pass                                  # 0 バイトの残骸
    # コマ数の違う残骸: s1 を2回つないだ物を s3 の場所に置く
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", s1.path, "-i", s1.path, "-filter_complex",
                    "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]", s3.path], check=True)
    assert not inc._segment_ok(s3.path, s3.frames)
    old = time.time() - 30 * 86400
    os.utime(s1.path, (old, old))
    spawned.clear()
    _build(work).render("o.mp4", incremental=True)
    runs = sorted(os.path.basename(r).split(".")[0] for r in _vseg_runs(spawned))
    assert runs == sorted([s2.key, s3.key])
    assert inc._segment_ok(s2.path, s2.frames) and inc._segment_ok(s3.path, s3.frames)
    assert os.path.getmtime(s1.path) > old + 86400   # 命中したので mtime を今にした


def test_bad_cut_artifacts_are_rebuilt(work):
    """⑦ 切り出した stills() の列・最後のコマの .mov も、コマ数の違う残骸は作り直す。命中した区間が
    使う切り出した生成物は mtime を今にする"""
    _need_ffmpeg()
    p = _build(work)
    p.render("o.mp4", incremental=True)
    lay = inc._plan(p)
    arts = {path: n for s in lay.segments for path, (_c, _g, n) in s.arts.items()}
    stills = [a for a, n in arts.items() if n > 1]
    assert stills and all(inc._segment_ok(a, n) for a, n in arts.items())
    seg = next(s for s in lay.segments if stills[0] in s.arts)
    # 列を1コマだけの .mov（コマ数違い）に置き換え、その区間を作り直させる
    one = next(a for a, n in arts.items() if n == 1)
    shutil.copyfile(one, stills[0])
    os.remove(seg.path)
    old = time.time() - 30 * 86400
    hit = next(s for s in lay.segments if s is not seg and s.arts)
    for a in hit.arts:
        os.utime(a, (old, old))
    _build(work).render("o.mp4", incremental=True)
    assert inc._segment_ok(stills[0], arts[stills[0]])
    assert all(os.path.getmtime(a) > old + 86400 for a in hit.arts)


def test_touch_hit_ignores_missing(work):
    """cache._touch_hit は無いファイルを黙って飛ばす"""
    path = os.path.join(str(work), "a.bin")
    with open(path, "wb") as f:
        f.write(b"x")
    os.utime(path, (1000, 1000))
    _touch_hit(path, os.path.join(str(work), "none.bin"))
    assert os.path.getmtime(path) > 1000


# --- 時刻表・点検 --------------------------------------------------------------------------

def test_timetable_segments_come_from_the_plan(work):
    """時刻表の segments は increment._plan の区間（f0・f1 はコマ、id は区間の鍵）"""
    p = _build(work)
    table = p.timetable()
    lay = inc._plan(p)
    assert table["segments"] == [{"f0": s.k0, "f1": s.k1 - 1, "id": s.key} for s in lay.segments]
    assert table["segments"][0]["f0"] == 0
    assert table["segments"][-1]["f1"] == table["source"]["frames"] - 1


def test_short_segments_join_the_previous(work):
    """30 コマ未満の区間は前の区間へ足す（最初の区間なら次へ）"""
    assert inc._merge_short([0, 10, 50, 60, 100]) == [(0, 60), (60, 100)]
    assert inc._merge_short([0, 40, 50]) == [(0, 50)]
    assert inc._merge_short([0, 100]) == [(0, 100)]


def test_audit_reports_off_grid_and_straddler(work):
    """点検: 場面の頭がコマの格子に乗っていない → scene-off-grid、区間の頭をまたぐ時間に依る
    Object → segment-straddler（どちらも info）。場面の無い Project には出ない"""
    # d1=2.517: s2 の頭（2.517 秒）は格子に乗らない。s2 の動画の終わり（5.517 秒）は s3 の頭の
    # コマ（166 = 5.533 秒）より前のコマ 165 で終わるので、s3 の区間をまたがない
    p = _build(work, d1=2.517)
    codes = {f["code"]: f for f in p.audit(quiet=True)}
    assert codes["scene-off-grid"]["severity"] == "info"
    assert codes["scene-off-grid"]["data"]["scene"] == "s2"
    assert "segment-straddler" not in codes
    # d1=2.0: s2 の動画（4〜5 秒）は s3 の頭のコマ（150 = 5 秒）に境目の1枚で映り、s3 の区間をまたぐ
    codes = {f["code"]: f for f in _build(work).audit(quiet=True)}
    assert "scene-off-grid" not in codes
    straddler = codes["segment-straddler"]
    assert straddler["severity"] == "info" and "clip_noaudio.mp4" in straddler["message"]
    plain = os.path.join(str(work), "plain.py")
    _write(plain, "from scriptvedit import *\n"
                  f"Object({_clip(work)!r}).time(2)\n")
    q = sv.Project()
    q.configure(width=_W, height=_H, fps=_FPS)
    q.layer(plain)
    assert not {"segment-whole", "scene-off-grid", "segment-straddler"} & {
        f["code"] for f in q.audit(quiet=True)}


def test_blend_canvas_ends_at_the_window(work):
    """blend_mode の透明キャンバスの尺は表示の窓の終わり（表示の終わり＋2コマ）。総尺に依らない"""
    lay_path = os.path.join(str(work), "bl.py")
    _write(lay_path, "from scriptvedit import *\n"
                     f"Object({_asset('images/shape_dots.png')!r}).time(4)\n"
                     f"pause.time(1)\n"
                     f"Object({_asset('images/shape_figure.png')!r}).time(1) <= blend_mode('screen')\n")
    p = sv.Project()
    p.configure(width=_W, height=_H, fps=_FPS)
    p.layer(lay_path)
    main = " ".join(p.render("o.mp4", dry_run=True)["main"])
    assert "color=c=black@0.0:s=160x90:r=30:d=6.066667[bm2c]" in main
