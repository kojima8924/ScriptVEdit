# -*- coding: utf-8 -*-
"""カメラつきの場面のレイヤーキャッシュと段階的な書き出し（scene M4）のテスト

docs/plan/area_scene.md §7 の M4:
  - カメラつきの場面を含むレイヤーを cache='make' で焼いて再生したコマが、作り直し（キャッシュなし）
    と同じ（可逆の FFV1 のレイヤーキャッシュ・-filter_complex_threads 1。差は色の変換の丸めの分だけ）
  - 時刻表の場面の world・zoom・moves と、メンバーの矩形・画面に固定の物の screen がキャッシュの
    再生でも出る
  - 動きの at・land に書いた別のレイヤーのアンカー名はレイヤーキャッシュの外部アンカーに控え、
    それが動けば作り直す
  - 段階的な書き出し（render(incremental=True)）はカメラつきの場面も場面の頭で区間に切り、
    区間ごとの可逆の書き出しが1本レンダ（-qp 0）とコマまで同じ。真ん中の場面の寄りを直すと、
    書き出し直すのはその区間だけ。前の場面の尺を変えても後ろの区間の鍵が変わらない
  - dry_run は cold / warm で同じ
"""
import json
import os
import shutil
import subprocess

import pytest

import scriptvedit as sv
import scriptvedit.ffmpeg as _ffmpeg
from scriptvedit import increment as inc
from scriptvedit.layercache import _layer_cache_is_fresh
from scriptvedit.context import _exec_stack, activate, current_project

_ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
W, H, FPS = 320, 180, 10
WORLD = (640, 360)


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


def _need_ffmpeg():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg / ffprobe が無い環境")


def _asset(rel):
    return os.path.join(_ASSETS, rel).replace("\\", "/")


@pytest.fixture
def spawned(monkeypatch):
    """ffmpeg の起動を数え（出力パスの列）、フィルタを1スレッドで走らせる。

    α を持つ下地への overlay は FFmpeg 8 のスライスの並列で色差の境目が 1〜2 階調揺れる
    （CLAUDE.md §4.14）ので、画素を厳密に比べるために -filter_complex_threads 1 を足す。
    """
    calls = []
    orig = _ffmpeg._spawn_ffmpeg

    def spy(cmd, timeout, **kw):
        cmd = list(cmd)
        if os.path.basename(str(cmd[0])).lower().startswith("ffmpeg"):
            cmd[1:1] = ["-filter_complex_threads", "1"]
        calls.append(str(cmd[-1]))
        return orig(cmd, timeout, **kw)
    monkeypatch.setattr(_ffmpeg, "_spawn_ffmpeg", spy)
    return calls


@pytest.fixture
def work(tmp_path, monkeypatch, spawned):
    """作業ディレクトリを tmp_path へ移し（__cache__ は cwd 相対）、印の画像を描く"""
    _need_ffmpeg()
    image = pytest.importorskip("PIL.Image", reason="Pillow が無い環境")
    draw = pytest.importorskip("PIL.ImageDraw", reason="Pillow が無い環境")
    monkeypatch.chdir(tmp_path)
    big = image.new("RGBA", (200, 120), (40, 90, 200, 255))
    draw.Draw(big).rectangle((100, 0, 199, 119), fill=(220, 120, 30, 255))
    draw.Draw(big).rectangle((20, 20, 60, 50), fill=(250, 250, 250, 255))
    big.save("big.png")
    image.new("RGBA", (20, 20), (255, 255, 255, 255)).save("mark.png")
    tag = image.new("RGBA", (40, 16), (0, 0, 0, 0))
    draw.Draw(tag).rectangle((0, 0, 39, 15), fill=(240, 30, 60, 255))
    tag.save("tag.png")
    return tmp_path


def _write(name, body):
    path = os.path.abspath(name)
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("from scriptvedit import *\n" + body)
    return path


def _scene_src(name, *, zoom_dur=2.0, video=None, at=1.0):
    """カメラつきの場面1つ（2倍の world。静止画のメンバー2つ・画面に固定の札・寄りと引き）"""
    member = ""
    if video:
        member = (f"    v = Object({video!r})\n"
                 f"    v.show(4) <= resize(sx=0.4, sy=0.4)\n"
                 f"    v <= move(x=0.75, y=0.7)\n"
                 )
    return (f"with scene({name!r}, 4, size={WORLD!r}) as sc:\n"
            f"    a = Object('big.png').show(4) <= move(x=0.3, y=0.4)\n"
            f"    m = Object('mark.png').show(4) <= move(x=0.6, y=0.6)\n"
            f"{member}"
            f"    t = Object('tag.png').show(4) <= move(x=0.2, y=0.1)\n"
            f"    sc.screen(t)\n"
            f"    sc.zoom(a, at={at!r}, dur={zoom_dur!r})\n"
            f"    sc.zoom(None, at=3.0, dur=0.5)\n")


def _project(layers, *, bg="#203040"):
    p = sv.Project()
    p.configure(width=W, height=H, fps=FPS, background_color=bg)
    for i, (path, kw) in enumerate(layers):
        p.layer(path, priority=i + 1, **kw)
    return p


def _yuv_frames(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo",
                          "-pix_fmt", "yuv420p", "-"], capture_output=True, check=True).stdout
    n = W * H * 3 // 2
    return [raw[i:i + n] for i in range(0, len(raw), n)]


def _mean_diff(a, b):
    tot = sum(sum(abs(x - y) for x, y in zip(fa, fb)) for fa, fb in zip(a, b))
    return tot / sum(len(fa) for fa in a)


def _max_diff(a, b):
    return max(max(abs(x - y) for x, y in zip(fa, fb)) for fa, fb in zip(a, b))


# --- レイヤーキャッシュ ------------------------------------------------------------------

def _cache_layers(cache, *, at=1.0):
    lay = _write("cam_layer.py", _scene_src("s1", at=at) + _scene_src("s2", zoom_dur=1.5))
    return [(lay, {"cache": cache, "cache_quality": "lossless"})]


def test_layer_cache_replay_matches_live(work, spawned):
    """cache='make' で焼いたカメラつきの場面のレイヤーを再生したコマが、キャッシュなしと同じ
    （差は色の変換の丸めの分だけ）。再生ではレイヤーを実行せず、カメラも掛け直さない"""
    live = _project(_cache_layers("off"))
    live._encoder_args = ["-qp", "0"]
    live.render("live.mp4")
    made = _project(_cache_layers("make"))
    made._encoder_args = ["-qp", "0"]
    made.render("made.mp4")
    assert any(c.endswith(".mkv") for c in spawned), "レイヤーキャッシュを焼いていない"
    spawned.clear()
    used = _project(_cache_layers("use"))
    used._encoder_args = ["-qp", "0"]
    used.render("used.mp4")
    # 再生ではカメラの場面を解かない（レイヤーを実行しないので場面が無い）
    assert used._cam_roles == {}
    assert not any(c.endswith(".mkv") for c in spawned)
    a, b, c = _yuv_frames("live.mp4"), _yuv_frames("made.mp4"), _yuv_frames("used.mp4")
    assert len(a) == len(b) == len(c) == 80
    assert a == b
    # 透過の FFV1（bgra）へ書いて yuv420p へ戻す色の変換の丸めの分だけ。カメラの無いレイヤー
    # キャッシュと同じ大きさ（実測: 同じ物をカメラなしで焼くと最大 8・平均 0.30 階調、カメラつきで
    # 最大 9・平均 0.34 階調。差は鮮やかな赤の札の縁の色差）
    assert _max_diff(a, c) <= 12
    assert _mean_diff(a, c) < 0.6


def test_layer_cache_timetable_has_moves_on_replay(work):
    """時刻表の場面の world・zoom・moves と、メンバーの矩形・固定の物の screen が再生でも同じ"""
    live = _project(_cache_layers("make"))
    live.render("live.mp4")
    t_live = live.timetable()
    used = _project(_cache_layers("use"))
    used.render("x.mp4", dry_run=True)
    t_used = used.timetable()
    assert [s["moves"] for s in t_used["scenes"]] == [[[10, 30], [30, 35]], [[50, 65], [70, 75]]]
    assert t_used["scenes"] == t_live["scenes"]
    for s in t_used["scenes"]:
        assert s["world"] == list(WORLD) and s["zoom"][1] > 1
    strip = ("z",)
    for o_live, o_used in zip(t_live["objects"], t_used["objects"]):
        assert {k: v for k, v in o_live.items() if k not in strip} == \
            {k: v for k, v in o_used.items() if k not in strip}
    assert sum(o["screen"] for o in t_used["objects"]) == 2
    moving = [o for o in t_used["objects"] if o["moving"]]
    assert moving and all(o["rect"]["q"] == "approx" for o in moving)


def test_layer_cache_external_anchor_in_zoom(work):
    """動きの at に書いた別のレイヤーのアンカー名は外部アンカーに控え、動けば作り直す"""
    def layers(t):
        clock = _write("clock.py", f"pause.time({t!r})\nanchor('go')\n")
        lay = _write("cam_layer.py",
                     _scene_src("s1", at="go") + "pause.time(1)\n")
        return [(clock, {}), (lay, {"cache": "auto", "cache_quality": "lossless"})]
    first = _project(layers(1.0))
    first._layer_specs[1]["cache"] = "make"
    first.render("o.mp4")
    _webm, meta_path = first._layer_cache_paths_for(first._layer_specs[1])
    with open(meta_path, encoding="utf-8") as f:
        assert json.load(f)["external_anchors"] == {"go": 1.0}
    same = _project(layers(1.0))
    same.render("o.mp4", dry_run=True)
    assert _layer_cache_is_fresh(same, same._layer_specs[1])
    moved = _project(layers(0.5))
    moved.render("o.mp4", dry_run=True)
    assert not _layer_cache_is_fresh(moved, moved._layer_specs[1])


def test_layer_cache_dry_run_cold_warm(work):
    """cache='make' のカメラつきの場面のレイヤーの dry_run が cold / warm で同じ"""
    cold = _project(_cache_layers("make")).render("o.mp4", dry_run=True)
    _project(_cache_layers("make")).render("o.mp4")
    warm = _project(_cache_layers("make")).render("o.mp4", dry_run=True)
    assert cold == warm
    webm = [v for k, v in cold["cache"].items() if k.endswith(".mkv")]
    assert len(webm) == 1 and "perspective=" in " ".join(webm[0])


# --- 段階的な書き出し ----------------------------------------------------------------------

def _test_clip():
    """動画のメンバーの素材（音声なし・10 秒）を lavfi の testsrc2 から cwd（tmp_path）へ作る。

    gitignore の大容量素材に頼らない（CI にも無い）。同じ cwd では1回だけ作る。
    """
    path = os.path.abspath("clip.mp4").replace("\\", "/")
    if not os.path.exists(path):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
                        "-i", "testsrc2=size=640x360:rate=30000/1001:duration=10",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", path],
                       check=True, capture_output=True)
    return path


def _inc_layers(*, d1=4.0, zoom2=2.0):
    """場面3つ（どれもカメラつき）。s2 には動画のメンバー（時間に依る）も入れる"""
    src = (_scene_src("s1").replace("scene('s1', 4,", f"scene('s1', {d1!r},")
           + _scene_src("s2", zoom_dur=zoom2, video=_test_clip()) + _scene_src("s3"))
    lay = _write("cam_layer.py", src)
    aud = _write("aud.py", f"Object({_asset('audio/bgm_loop.mp3')!r}).time(11.5)\n")
    return [(lay, {}), (aud, {})]


def test_increment_splits_camera_scenes_and_matches(work):
    """カメラつきの場面を場面の頭で区間に切り、区間ごとの可逆の書き出しが1本レンダとコマまで同じ"""
    p = _project(_inc_layers())
    p._encoder_args = ["-qp", "0"]
    p.render("full.mp4")
    full = _yuv_frames("full.mp4")
    lay = inc._plan(p)
    assert lay.whole is None
    assert [(s.k0, s.k1) for s in lay.segments] == [(0, 40), (40, 80), (80, 120)]
    kinds = {m.kind for s in lay.segments for m in s.members}
    assert {"shift", "still"} <= kinds
    for s in lay.segments:
        out = f"seg_{s.k0}.mp4"
        inc._render_segment(p, s, out, lossless=True)
        got = _yuv_frames(out)
        assert len(got) == s.frames
        assert got == full[s.k0:s.k1], f"区間 [{s.k0}, {s.k1}) のコマが1本レンダと違う"
    # 区間を組んでも場面の頭のコマ・合成の役・開始は元のまま
    assert [sc._head_frame for sc in p._scenes] == [0, 40, 80]
    codes = {f["code"] for f in p.audit(quiet=True)}
    assert "segment-whole" not in codes


def test_increment_edit_middle_zoom_rewrites_only_its_segment(work, spawned):
    """真ん中の場面の寄りを直すと、書き出し直すのはその区間だけ（s2 のメンバーは境目の1枚で s3 の
    区間にも入るが、その1枚で選ばれる動き（引き）は変わらないので s3 の鍵は同じ）。前の場面の尺を
    変えても後ろの区間の鍵は変わらない"""
    def keys(**kw):
        p = _project(_inc_layers(**kw))
        p.render("x.mp4", dry_run=True)
        return [s.key for s in inc._plan(p).segments]
    base = keys()
    edited = keys(zoom2=1.0)
    assert [a == b for a, b in zip(base, edited)] == [True, False, True]
    # s1 の尺を 4.5 → 5.0 秒（s1 のメンバーは 4 秒で終わり、s2 の頭の境目の1枚に入らない）
    short, longer = keys(d1=4.5), keys(d1=5.0)
    assert longer[0] != short[0] and longer[1:] == short[1:]
    _project(_inc_layers()).render("o.mp4", incremental=True)
    spawned.clear()
    _project(_inc_layers(zoom2=1.0)).render("o.mp4", incremental=True)
    runs = [c for c in spawned if os.path.basename(os.path.dirname(c)) == "vseg"]
    assert len(runs) == 1 and os.path.basename(runs[0]).startswith(edited[1])
    assert len(_yuv_frames("o.mp4")) == 120


def test_increment_dry_run_cold_warm(work):
    """カメラつきの場面の段階的な書き出しの dry_run が cold / warm で同じ"""
    cold = _project(_inc_layers()).render("o.mp4", dry_run=True, incremental=True)
    _project(_inc_layers()).render("o.mp4", incremental=True)
    warm = _project(_inc_layers()).render("o.mp4", dry_run=True, incremental=True)
    assert cold == warm
    vseg = [v for k, v in cold["cache"].items() if os.path.basename(os.path.dirname(k)) == "vseg"]
    assert len(vseg) == 3 and all("perspective=" in " ".join(c) for c in vseg)
