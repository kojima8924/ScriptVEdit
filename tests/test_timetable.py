# -*- coding: utf-8 -*-
"""時刻表（p.timetable()・wheremap.py。review W）のテスト。

確かめること（docs/plan/area_review.md §7 の W）:
  * 色の箱（anchor × move の式 × scale × outline × 開始の端数）の実レンダで、画素の外接矩形が
    時刻表の矩形と exact ±1px・approx ±3px。shake は振れ幅で広げた矩形に収まる
  * カメラの寄りの前後（傾きも）でも ±3px
  * 境目の1枚に前後の両方（表のコマと画素の両方）
  * cold・warm・実レンダの後で表が同じ（チェックポイントで焼く Object・絵の列の生成物を含む）
  * 名札と part を変えても render_key が変わらない（時刻表を書き出しても）
  * keyframes 128 点・3600 秒で wheremap.build が 1 秒以内
  * concat した表が一体の表と一致
  * 点検（audit._text_items の rect。M4 は時刻表から読む）の矩形が、画面と同じ寸法で中央に置いた
    絵の列の部品では元の画素の座標（小数1桁）と同じ
  * 絶対パスが出ない。レイヤーキャッシュの再生でも同じ行（控えの where）
  * viz（p.inspect()）に名札の ID が出る
エラーは tests/test_errors.py の check_timetable_*。
"""
import glob
import json
import os
import shutil
import time

import pytest

from scriptvedit import Object, Project, wheremap
from scriptvedit.context import _exec_stack, activate, current_project

W, H, FPS = 320, 180, 10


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


# 箱の色（R, G, B）。1つの Object に1色
_COLORS = {
    "red": (230, 40, 40), "green": (40, 200, 60), "blue": (50, 80, 230),
    "yellow": (230, 210, 40), "cyan": (40, 210, 220), "magenta": (220, 50, 200),
    "orange": (240, 140, 30), "white": (240, 240, 240), "purple": (130, 60, 200),
}


@pytest.fixture
def work(tmp_path, monkeypatch):
    """素材・生成物・レイヤーをテスト専用ディレクトリへ閉じ込める（__cache__ も tmp の下）"""
    _need_ffmpeg()
    image = pytest.importorskip("PIL.Image", reason="Pillow が無い環境")
    monkeypatch.chdir(tmp_path)
    for name, rgb in _COLORS.items():
        image.new("RGBA", (40, 30), rgb + (255,)).save(f"{name}.png")
    image.new("RGBA", (W, H), (200, 200, 200, 255)).save("full.png")
    return tmp_path


def _layer(name, body):
    path = os.path.abspath(name)
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("from scriptvedit import *\n" + body)
    return path


def _project(*layers, fps=FPS, size=(W, H), cache=None):
    p = Project()
    p.configure(width=size[0], height=size[1], fps=fps, background_color="black")
    for i, path in enumerate(layers):
        p.layer(path, priority=i, cache=(cache or {}).get(i, "off"))
    return p


def _frames(prefix):
    from PIL import Image
    files = sorted(glob.glob(f"{prefix}_*.png"))
    assert files, f"連番 PNG がありません: {prefix}"
    return [Image.open(f).convert("RGBA") for f in files]


def _alpha_bbox(im, thr=0):
    """α > thr の画素の外接矩形 (x0, y0, x1, y1)（右下は含まない。無ければ None）"""
    a = im.getchannel("A").point(lambda v: 255 if v > thr else 0)
    return a.getbbox()


def _color_bbox(im, rgb, tol=70):
    """色 rgb に近い不透明な画素の外接矩形（境目の1枚で2つを見分ける）"""
    from PIL import Image
    px = im.load()
    w, h = im.size
    mask = Image.new("L", (w, h), 0)
    mp = mask.load()
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a > 128 and abs(r - rgb[0]) + abs(g - rgb[1]) + abs(b - rgb[2]) <= tol:
                mp[x, y] = 255
    return mask.getbbox()


def _rect_at(rect, f):
    """矩形のキーをコマ f で線形に補間した値"""
    keys = rect["keys"]
    if f <= keys[0][0]:
        return keys[0][1:]
    for a, b in zip(keys, keys[1:]):
        if a[0] <= f <= b[0]:
            r = (f - a[0]) / float(b[0] - a[0]) if b[0] != a[0] else 0.0
            return [a[j] + (b[j] - a[j]) * r for j in range(1, 5)]
    return keys[-1][1:]


def _by_id(table):
    return {o["id"]: o for o in table["objects"]}


def _close(pred, got, tol):
    return all(abs(p - g) <= tol for p, g in zip(pred, got))


# =============================================================================
# 画素の外接矩形
# =============================================================================

# (名札, 色, 書き方, 尺, 精度)。順に並べる（開始の端数は尺 0.77 の後の Object が持つ）
_BOX_CASES = [
    ("tl", "red", "<= move(x=0.1, y=0.2, anchor='topleft')", 1, "exact"),
    ("sc", "green", "<= scale(1.5) & move(x=0.5, y=0.5)", 0.77, "exact"),
    ("ol", "blue", "<= outline(width=3, color='#3250e6') & move(x=0.8, y=0.3, anchor='right')", 1,
     "exact"),
    ("bo", "yellow", "<= scale(1.3) & outline(width=2, color='#e6d228') "
     "& move(x=0.3, y=0.9, anchor='bottom')", 0.63, "exact"),
    ("mv", "cyan", "<= move(x=lambda u: lerp(0.1, 0.8, u), y=lambda u: lerp(0.8, 0.2, u))", 1.5,
     "approx"),
    ("sx", "magenta", "<= scale(lambda u: lerp(0.5, 2.0, u)) & move(x=0.3, y=0.3, anchor='topleft')",
     1.2, "approx"),
    ("kf", "orange", "<= move(x=keyframes((0, 0.2), (0.3, 0.7), (0.6, 0.4), (1, 0.6)), y=0.5, "
     "anchor='left')", 1.3, "approx"),
    ("fd", "white", "<= scale(1.2) & fade(lambda u: 1 - u * 0.3) & move(x=0.6, y=0.6, anchor='top')",
     0.9, "exact"),
]


def _boxes_body(cases):
    return "".join(f"Object('{c}.png').time({d}).tag('{tag}') {ops}\n"
                   for tag, c, ops, d, _q in cases)


def test_box_rects_match_pixels(work):
    """色の箱の実レンダの画素の外接矩形が、時刻表の矩形と exact ±1px・approx ±3px（コマも）"""
    p = _project(_layer("boxes.py", _boxes_body(_BOX_CASES)))
    table = p.timetable()
    rows = _by_id(table)
    for tag, _c, _ops, _d, q in _BOX_CASES:
        assert rows[tag]["rect"]["q"] == q, (tag, rows[tag]["rect"])
    # 隙間なく続く（境目が格子に乗れば、その1枚は前後の両方。tl → sc は 1 秒ちょうど）
    ordered = [rows[c[0]] for c in _BOX_CASES]
    for a, b in zip(ordered, ordered[1:]):
        assert b["f0"] in (a["f1"], a["f1"] + 1), (a["id"], a["f1"], b["id"], b["f0"])
    assert rows["tl"]["f1"] == rows["sc"]["f0"] == 10
    p.render("out.png")
    frames = _frames("out")
    assert len(frames) == table["source"]["frames"]
    checked = 0
    for f, im in enumerate(frames):
        live = [r for r in ordered if r["f0"] <= f <= r["f1"]]
        if len(live) != 1:
            continue
        r = live[0]
        tol = 1 if r["rect"]["q"] == "exact" else 3
        got = _alpha_bbox(im)
        assert got is not None, (r["id"], f)
        pred = _rect_at(r["rect"], f)
        assert _close(pred, got, tol), (r["id"], f, pred, got)
        checked += 1
    assert checked >= 60
    # 開始の端数: 尺 0.77 の後の Object（ol）は 1.77 秒（コマ 18）から
    assert rows["ol"]["f0"] == 18


def test_shake_is_widened_by_amplitude(work):
    """shake は振れ幅で広げた矩形（approx）に画素が収まる"""
    p = _project(_layer("shake.py", "Object('red.png').time(1).tag('s') "
                        "<= shake(amplitude=0.03, frequency=3) & move(x=0.5, y=0.5)\n"))
    row = _by_id(p.timetable())["s"]
    assert row["rect"]["q"] == "approx" and row["moving"] == []
    p.render("out.png")
    x0, y0, x1, y1 = row["rect"]["keys"][0][1:]
    for im in _frames("out"):
        bb = _alpha_bbox(im)
        assert bb[0] >= x0 - 1 and bb[1] >= y0 - 1 and bb[2] <= x1 + 1 and bb[3] <= y1 + 1


def test_boundary_frame_has_both(work):
    """境目の1枚は前後の両方の行に入り、画素にも両方が映る。

    enable の終わりは浮動小数で比べる（10fps の 0.7 秒は 7 × 0.1 > 0.7 なのでコマ 7 は前の窓の外。
    表もそのとおりに出す）。"""
    p = _project(_layer("seq.py",
                        "Object('red.png').time(1).tag('a') <= move(x=0.25, y=0.5)\n"
                        "Object('blue.png').time(0.7).tag('b') <= move(x=0.75, y=0.5)\n"
                        "Object('green.png').time(1).tag('c') <= move(x=0.5, y=0.2)\n"))
    rows = _by_id(p.timetable())
    a, b, c = rows["a"], rows["b"], rows["c"]
    assert a["f1"] == b["f0"] == 10
    assert b["f1"] == 16 and c["f0"] == 17
    p.render("out.png")
    frames = _frames("out")
    assert _color_bbox(frames[16], _COLORS["blue"]) is not None
    assert _color_bbox(frames[17], _COLORS["blue"]) is None
    im = frames[10]
    ra, rb = _color_bbox(im, _COLORS["red"]), _color_bbox(im, _COLORS["blue"])
    assert ra is not None and rb is not None
    assert _close(_rect_at(a["rect"], 10), ra, 2) and _close(_rect_at(b["rect"], 10), rb, 2)


@pytest.mark.parametrize("tilt", [None, (20, 10)])
def test_camera_before_and_after_zoom(work, tilt):
    """カメラの寄りの前後（傾きも）で、メンバーの画素の外接矩形が ±3px"""
    tilt_arg = "" if tilt is None else f", tilt={tilt!r}"
    p = _project(_layer("cam.py", (
        "with scene('s', 3, size=(640, 360)) as sc:\n"
        "    Object('red.png').show(3).tag('m') <= move(x=0.4, y=0.45)\n"
        "    Object('blue.png').show(3).tag('n') <= move(x=0.7, y=0.7)\n"
        f"    sc.zoom((200, 120, 420, 260), 1, dur=1{tilt_arg})\n")))
    table = p.timetable()
    rows = _by_id(table)
    sc = table["scenes"][0]
    assert sc["world"] == [640, 360] and sc["moves"] == [[10, 20]]
    assert sc["zoom"][0] == 0.5
    for tag in ("s/m", "s/n"):
        assert rows[tag]["rect"]["q"] == "approx"
        assert rows[tag]["moving"] == [[10, 20]]
    p.render("out.png")
    frames = _frames("out")
    for f in (0, 5, 9, 21, 25, 29):
        for tag, color in (("s/m", "red"), ("s/n", "blue")):
            got = _color_bbox(frames[f], _COLORS[color], tol=120)
            pred = _rect_at(rows[tag]["rect"], f)
            if got is None:   # 寄った先の外
                assert pred[2] <= 0 or pred[0] >= W or pred[3] <= 0 or pred[1] >= H, (tag, f)
                continue
            # 画面の外へ出た分は切れる
            pred = [max(0, pred[0]), max(0, pred[1]), min(W, pred[2]), min(H, pred[3])]
            assert _close(pred, got, 3), (tilt, tag, f, pred, got)


# =============================================================================
# 表の一致（cold / warm / 実レンダの後・鍵・concat・点検 M3）
# =============================================================================

def test_cold_warm_and_after_render_are_the_same(work):
    """焼く Object・絵の列の生成物・字を含む表が、cold・warm（実レンダの後）で同じ"""
    body = ("with scene('a', info={'src': 'x.md:1'}):\n"
            "    Object('red.png').time(1).tag('baked') <= scale(lambda u: lerp(1, 1.5, u)) "
            "& fade(lambda u: u) & move(x=0.3, y=0.4)\n"
            "    s = stills([('full.png', 0.5), ('full.png', 0.5)]).time(1)\n"
            "    s.part('top', (0, 0, 320, 90), at=0.2, until=0.8)\n"
            "    text('やあ', size=20).time(1)\n"
            "Object('green.png').time(1) <= rotate_to(lambda u: u) & move(x=0.5, y=0.5)\n")
    path = _layer("cw.py", body)
    cold = _project(path).timetable()
    _project(path).render("out.mp4")
    warm = _project(path).timetable()
    assert json.dumps(cold, sort_keys=True) == json.dumps(warm, sort_keys=True)
    rows = _by_id(cold)
    assert rows["a/baked"]["rect"]["q"] == "approx"
    stills_row = rows["a/video#1"]
    # 生成物は宣言した寸法（_generated_dims）で、画面と同じなら全面
    assert stills_row["rect"] == {"q": "exact", "keys": [[stills_row["f0"], 0.0, 0.0, 320.0, 180.0]]}
    part = stills_row["parts"][0]
    assert part["rect"]["keys"][0][1:] == [0.0, 0.0, 320.0, 90.0]
    assert part["f0"] == stills_row["f0"] + 2 and part["f1"] == stills_row["f0"] + 8
    assert rows["a/text#1"]["rect"] == {"q": "unknown", "keys": []}
    assert rows["image#1"]["rect"]["q"] == "approx"


def test_tags_and_parts_do_not_change_render_key(work):
    """名札と part の有無・中身で render_key が変わらず、時刻表を書き出しても変わらない"""
    plain = _layer("k1.py", "Object('red.png').time(1) <= move(x=0.3, y=0.4)\n")
    tagged = _layer("k2.py", "Object('red.png').time(1).tag('a', k=1).part('p', (0, 0, 10, 10)) "
                    "<= move(x=0.3, y=0.4)\n")
    p1, p2 = _project(plain), _project(tagged)
    k1 = p1.render_key("o.mp4")
    p2.timetable("tt.json")
    assert p2.render_key("o.mp4") == k1
    assert p1.render_key("o.mp4") == k1


def test_concat_matches_the_whole(work):
    """章ごとの表を concat したものが、一体の Project の表（章を with tag で包む）と一致。

    章の終わりちょうどまで映る物は、一体の表では次の章の頭のコマ（境目の1枚）にも入るが、
    章の書き出しにはそのコマが無いので、章の終わりに間を置いて比べる。"""
    c1 = ("Object('red.png').time(1).tag('a') <= move(x=0.3, y=0.4)\n"
          "Object('blue.png').time(0.5) <= move(x=lambda u: lerp(0.2, 0.6, u), y=0.5)\n"
          "pause.time(0.5)\n")
    c2 = ("with scene('s', 2):\n"
          "    Object('green.png').time(1.5).part('q', (0, 0, 20, 15), at=0.5)\n")

    def wrap(name, body):
        return "with tag(%r):\n" % name + "".join("    " + ln + "\n" for ln in body.splitlines())
    whole = _project(_layer("whole.py", wrap("c1", c1) + wrap("c2", c2)))
    whole.marker(2.5, "ここ")
    t_whole = whole.timetable()
    t1 = _project(_layer("c1.py", c1)).timetable()
    p2 = _project(_layer("c2.py", c2))
    p2.marker(0.5, "ここ")
    t2 = p2.timetable()
    joined = wheremap.concat([("c1", t1), ("c2", t2)])
    for o in t_whole["objects"]:
        o["site"] = None
    for o in joined["objects"]:
        o["site"] = None
    # segments（段階的な書き出しの区間）は Project ごとの区切りなので比べない（一体の表は場面の頭で切り、
    # 30 コマ未満の区間を前へ足す。ここは 10fps で 2 秒ずつなので一体の表は1区間）
    assert [(g["f0"], g["f1"]) for g in t_whole["segments"]] == [(0, 39)]
    assert [(g["f0"], g["f1"]) for g in joined["segments"]] == [(0, 19), (20, 39)]
    joined["segments"] = t_whole["segments"] = []
    assert json.dumps(joined, sort_keys=True) == json.dumps(t_whole, sort_keys=True)
    seg = wheremap.concat([("c1", t1), ("c2", t2)], segments=[{"f0": 0, "f1": 9, "id": "x"}])
    assert seg["segments"] == [{"f0": 0, "f1": 9, "id": "x"}]


def test_audit_rect_equals_source_coords_when_identity(work):
    """点検の矩形（_text_items の rect。M4 は時刻表の exact の矩形を読む）が、画面と同じ寸法で
    中央に置いた絵の列の部品では元の画素の座標（時刻表の小数1桁へ丸めた値）と同じ。
    時刻表の部品の矩形もその値（M3 の恒等の判定と同じ値になる）"""
    from scriptvedit import audit as audit_mod
    p = _project(_layer("id.py", (
        "s = stills([('full.png', 1)]).time(1).tag('page')\n"
        "s.part('見出し', (12.5, 20, 300, 64.25), text='見出し', size=40)\n"
        "s <= fade(lambda u: u)\n")))
    table = p.timetable()
    part = _by_id(table)["page"]["parts"][0]
    items, _sp = audit_mod._text_items(p, [o for o in p.objects if isinstance(o, Object)])
    rects = [it["rect"] for it in items if it.get("part") == "見出し"]
    want = tuple(round(v, 1) for v in (12.5, 20, 300, 64.25))
    assert rects == [want]
    assert part["rect"]["q"] == "exact"
    assert part["rect"]["keys"] == [[part["f0"], *want]]


def test_no_absolute_paths_and_written_json(work):
    """表と書き出した JSON に絶対パスが出ない（site はレイヤーのフォルダからの相対）。JSON は LF"""
    p = _project(_layer("abs.py", "Object('red.png').time(1).tag('a', src='a.md:1')\n"
                        "Object(here('blue.png')).time(1)\n"))
    table = p.timetable("out/tt.json")
    with open("out/tt.json", "rb") as f:
        raw = f.read()
    assert b"\r\n" not in raw
    assert json.loads(raw.decode("utf-8")) == table
    text = raw.decode("utf-8")
    # POSIX の根「/」は形式名（"scriptvedit.timetable/1"）にも含まれるので、根を探すのは Windows のドライブだけ
    roots = (os.path.abspath(os.sep),) if os.name == "nt" else ()
    for needle in (str(work), str(work).replace("\\", "/"), *roots):
        assert needle not in text
    assert [o["site"] for o in table["objects"]] == ["abs.py:2", "abs.py:3"]


def test_keyframes_128_points_3600_sec_is_fast(work):
    """keyframes 128 点・3600 秒・60fps で、wheremap.build が 1 秒以内（全コマを評価しない）"""
    pts = ", ".join(f"({i / 127:.6f}, {0.2 + 0.6 * ((i * 37) % 128) / 127:.4f})" for i in range(128))
    p = _project(_layer("kf.py", (
        f"Object('red.png').time(3600).tag('k') <= scale(keyframes({pts})) "
        f"& move(x=keyframes({pts}), y=0.5)\n")), fps=60)
    p.render("o.mp4", dry_run=True)
    t0 = time.perf_counter()
    table = wheremap.build(p)
    elapsed = time.perf_counter() - t0
    row = _by_id(table)["k"]
    assert row["rect"]["q"] == "approx" and len(row["rect"]["keys"]) > 100
    # 手元は約 0.3 秒。共有の CI の機械は揺れる（1.02 秒で落ちた）ので上限に余裕を持たせる
    assert elapsed < 3.0, elapsed


def test_audio_sound_spans_and_no_rect(work):
    """音声 Object は rect・z が None で、sound に鳴っている区間（コマ）"""
    from scriptvedit import asset
    se = asset("audio/効果音.mp3").replace("\\", "/")
    p = _project(_layer("au.py", f"Object('red.png').time(1)\nObject({se!r}).tag('se') @ 0.5\n"))
    row = _by_id(p.timetable())["se"]
    assert row["rect"] is None and row["z"] is None
    assert row["sound"] and row["sound"][0][0] == 5


def test_layer_cache_replay_rows_keep_rects(work, monkeypatch):
    """cache='make' のメタに where を控え、再生（use）の行も同じ矩形・部品を出す"""
    import scriptvedit.project as svp
    la = _layer("cached.py", ("stills([('red.png', 0.2), ('blue.png', 0.3)])\n"
                              "with scene('s', info={'k': 1}):\n"
                              "    Object('red.png').time(1).tag('a').part('p', (0, 0, 20, 15)) "
                              "<= move(x=0.3, y=0.4)\n"
                              "    Object('blue.png').time(1) <= move(x=lambda u: u, y=0.5)\n"))
    lb = _layer("live.py", "with scene('t'):\n    Object('green.png').time(2)\n")
    p = _project(la, lb, cache={0: "make"})
    live = p.timetable()

    def fake(cmd, cache_path, **kwargs):
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        with open(cache_path, "wb") as f:
            f.write(b"")
    monkeypatch.setattr(svp, "_run_ffmpeg_to_cache", fake)
    p._render_layer_to_cache(0)
    p2 = _project(la, lb, cache={0: "use"})
    replay = p2.timetable()
    a, b = _by_id(live), _by_id(replay)
    for key in ("s/a", "s/image#2", "video#1"):
        for col in ("rect", "moving", "parts", "f0", "f1", "sig"):
            assert a[key][col] == b[key][col], (key, col)
    # time() の無い絵の列は生成物の尺で消える（再生でも実行したときと同じコマ）
    assert (b["video#1"]["f0"], b["video#1"]["f1"]) == (0, 4)
    # 再生の行の z はレイヤーの動画の z（行ごとではない）
    assert b["s/a"]["z"] == b["s/image#2"]["z"]
    # 再生したレイヤーの場面も scenes に出る（実行したときと同じ行・同じ並び）
    assert [sc["id"] for sc in replay["scenes"]] == ["s", "t"]
    assert replay["scenes"] == live["scenes"]


def test_inspect_shows_tag_ids(work):
    """p.inspect() のテキストと HTML に名札の ID が出る"""
    p = _project(_layer("vz.py", "with scene('s'):\n"
                        "    Object('red.png').time(1).tag('見出し')\n"
                        "    Object('blue.png').time(1)\n"))
    p.render("o.mp4", dry_run=True)
    text = p.inspect()
    assert "s/見出し" in text and "s/image#2" in text
    html_path = p.inspect("v.html")
    with open(html_path, encoding="utf-8") as f:
        assert "s/見出し" in f.read()


def test_stills_without_time_end_with_the_artifact(work):
    """time() の無い生成物は enable が無く生成物の終わり（EOF）で消える。表もそのコマで終わる。

    開始が 0 より後でも enable が無いので、tpad の複製（start_mode=clone）で最初の絵が頭から映る（f0 は 0）。"""
    p = _project(_layer("st.py", "stills([('red.png', 0.3), ('blue.png', 0.4)]).tag('s') "
                        "<= move(x=0.2, y=0.3)\n"
                        "Object('green.png').time(1.5) <= move(x=0.5, y=0.5)\n"),
                 _layer("st2.py", "stills([('cyan.png', 0.3), ('yellow.png', 0.4)]).tag('u') "
                        "<= move(x=0.8, y=0.7)\n"
                        "pause.time(0.25)\n"))
    p2 = _project(_layer("st3.py", "Object('green.png').time(1.5)\n"),
                  _layer("st4.py", "stills([('cyan.png', 0.3), ('yellow.png', 0.4)]).tag('v') @ 0.25\n"))
    rows = _by_id(p.timetable())
    assert (rows["s"]["f0"], rows["s"]["f1"]) == (0, 6)
    assert (rows["u"]["f0"], rows["u"]["f1"]) == (0, 6)
    v = _by_id(p2.timetable())["v"]
    assert (v["f0"], v["f1"]) == (0, 9)
    p.render("out.png")
    frames = _frames("out")
    assert len(frames) == 15
    assert _color_bbox(frames[6], _COLORS["blue"]) is not None
    assert _color_bbox(frames[7], _COLORS["blue"]) is None
    assert _color_bbox(frames[6], _COLORS["yellow"]) is not None
    assert _color_bbox(frames[7], _COLORS["yellow"]) is None
    p2.render("o2.png")
    frames = _frames("o2")
    assert _color_bbox(frames[0], _COLORS["cyan"]) is not None
    assert _color_bbox(frames[9], _COLORS["yellow"]) is not None
    assert _color_bbox(frames[10], _COLORS["yellow"]) is None


def _make_clip(name, rgb, video_sec, audio_sec=None, fps=FPS):
    """lavfi で単色の mp4 を作る（audio_sec があれば、それだけの長さの音声つき。fps は素材のコマの速さ）"""
    import subprocess
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
           "-i", f"color=c=0x{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}:s=40x30:r={fps}:d={video_sec}"]
    if audio_sec is not None:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={audio_sec}",
                "-c:a", "aac", "-map", "0:v", "-map", "1:a"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", name]
    subprocess.run(cmd, check=True)


def test_video_without_time_ends_with_the_material(work):
    """time() の無い素材の動画（mp4）も enable が無く、映像の終わり（EOF）で消える。表もそのコマで終わる。

    開始が 0 より後でも tpad の複製で最初の絵が頭から映る（f0 は 0）。映像より音声の長い素材は、
    映像の終わりで消える（time() が無いと _video_tail_hold は保持を出さない）。"""
    _make_clip("red.mp4", _COLORS["red"], 1.2, audio_sec=1.6)
    _make_clip("blue.mp4", _COLORS["blue"], 0.8)
    p = _project(_layer("bg.py", "Object('full.png').time(3)\n"),
                 _layer("v1.py", "pause.time(0.5)\nObject('red.mp4').tag('r') <= move(x=0.2, y=0.3)\n"),
                 _layer("v2.py", "Object('blue.mp4').tag('b') <= move(x=0.7, y=0.6)\n"))
    rows = _by_id(p.timetable())
    assert (rows["r"]["f0"], rows["r"]["f1"]) == (0, 16)
    assert (rows["b"]["f0"], rows["b"]["f1"]) == (0, 7)
    assert rows["r"]["sound"] and rows["r"]["sound"][-1][1] >= 20
    p.render("out.png")
    frames = _frames("out")
    assert len(frames) == 30
    for f in (0, 16):
        assert _color_bbox(frames[f], _COLORS["red"]) is not None, f
    assert _color_bbox(frames[17], _COLORS["red"]) is None
    assert _color_bbox(frames[25], _COLORS["red"]) is None
    assert _color_bbox(frames[7], _COLORS["blue"]) is not None
    assert _color_bbox(frames[8], _COLORS["blue"]) is None
    # 表の矩形が映っているコマの画素と合う
    for tag, c in (("r", "red"), ("b", "blue")):
        row = rows[tag]
        got = _color_bbox(frames[row["f1"]], _COLORS[c])
        assert _close(_rect_at(row["rect"], row["f1"]), got, 1), (tag, got)


def test_time_longer_than_material_ends_with_the_video(work):
    """time(d) で素材より長く伸ばした動画は、enable の終わりではなく映像（と保持）の終わりで消える。

    保持（_video_tail_hold）は長い方の stream の終わりまでで、伸ばした分は保持しない（§4.10）。
    映像 1.2 秒の mp4 に time(2.0)・0.5 秒に置く: 音声なしは 16 まで、音声 1.6 秒つきは 21 まで
    （enable の終わりは 25）。time(1.0) なら enable の 15 まで。"""
    _make_clip("red.mp4", _COLORS["red"], 1.2)
    _make_clip("blue.mp4", _COLORS["blue"], 1.2, audio_sec=1.6)
    _make_clip("green.mp4", _COLORS["green"], 1.2, audio_sec=1.6)
    p = _project(_layer("bg.py", "Object('full.png').time(3)\n"),
                 _layer("t1.py", "Object('red.mp4').time(2.0).tag('r') @ 0.5 <= move(x=0.2, y=0.3)\n"),
                 _layer("t2.py", "Object('blue.mp4').time(2.0).tag('b') @ 0.5 <= move(x=0.7, y=0.3)\n"),
                 _layer("t3.py", "Object('green.mp4').time(1.0).tag('g') @ 0.5 <= move(x=0.5, y=0.7)\n"))
    rows = _by_id(p.timetable())
    assert (rows["r"]["f0"], rows["r"]["f1"]) == (5, 16)
    assert (rows["b"]["f0"], rows["b"]["f1"]) == (5, 21)
    assert (rows["g"]["f0"], rows["g"]["f1"]) == (5, 15)
    assert all(rows[t]["rect"]["q"] == "exact" for t in "rbg")
    p.render("out.png")
    frames = _frames("out")
    for tag, c in (("r", "red"), ("b", "blue"), ("g", "green")):
        f0, f1 = rows[tag]["f0"], rows[tag]["f1"]
        assert _color_bbox(frames[f0 - 1], _COLORS[c]) is None, tag
        assert _color_bbox(frames[f1], _COLORS[c]) is not None, tag
        assert _color_bbox(frames[f1 + 1], _COLORS[c]) is None, tag


def test_baked_video_without_time_ends_with_the_video_stream(work):
    """チェックポイントへ焼いた（fade）time() の無い動画も、元素材の映像の終わりで消える。

    source が __cache__ に差し替わっても、差し替え前の元素材（_audio_source）を probe する。
    映像 1.2・音声 1.6 秒の mp4 は、音声の長さ（20）ではなく映像の 16 まで。"""
    _make_clip("red.mp4", _COLORS["red"], 1.2, audio_sec=1.6)
    p = _project(_layer("bg.py", "Object('full.png').time(3)\n"),
                 _layer("v.py", "pause.time(0.5)\nObject('red.mp4').tag('r') "
                        "<= move(x=0.3, y=0.4) & fade(alpha=1)\n"))
    row = _by_id(p.timetable())["r"]
    assert (row["f0"], row["f1"]) == (0, 16)
    assert row["rect"]["q"] == "exact"
    p.render("out.png")
    frames = _frames("out")
    assert _color_bbox(frames[16], _COLORS["red"]) is not None
    assert _color_bbox(frames[17], _COLORS["red"]) is None


@pytest.mark.parametrize("body, f0, f1", [
    ("pause.time(0.5)\nObject('red.mp4').tag('r') <= move(x=0.3, y=0.4) & speed(2)\n", 0, 11),
    ("pause.time(0.5)\nObject('red.mp4').tag('r') <= move(x=0.3, y=0.4) & speed(0.5)\n", 0, 27),
    ("pause.time(0.35)\nObject('red.mp4').tag('r') <= move(x=0.3, y=0.4) & speed(1.7)\n", 0, 10),
    ("pause.time(0.5)\nObject('red.mp4')[0.2:1.0].tag('r') <= move(x=0.3, y=0.4)\n", 5, 12),
    ("pause.time(0.5)\nObject('red.mp4')[0.25:1.05].tag('r') <= move(x=0.3, y=0.4) & speed(1.5)\n",
     5, 10),
    ("pause.time(0.37)\nObject('hi.mp4').tag('r') <= move(x=0.3, y=0.4) & speed(1.3)\n", 0, 13),
])
def test_live_time_effect_eof_frame(work, body, f0, f1):
    """trim・speed の動画の EOF のコマは数え上げで正確（素材の fps が Project と違っても）。

    overlay が最後のコマを映す最後のコマは「最後のコマの pts × fps の四捨五入」（FFmpeg 8.0 実測）。"""
    _make_clip("red.mp4", _COLORS["red"], 1.2)
    _make_clip("hi.mp4", _COLORS["red"], 1.2, fps=30)
    p = _project(_layer("bg.py", "Object('full.png').time(3)\n"), _layer("v.py", body))
    row = _by_id(p.timetable())["r"]
    assert (row["f0"], row["f1"], row["rect"]["q"]) == (f0, f1, "exact")
    p.render("out.png")
    frames = _frames("out")
    shown = [i for i, im in enumerate(frames) if _color_bbox(im, _COLORS["red"]) is not None]
    assert (shown[0], shown[-1]) == (f0, f1)


def test_reverse_eof_is_approx(work):
    """reverse の EOF のコマは尺を畳んだ近似なので、q は approx（画素とは ±1 コマ以内）"""
    _make_clip("red.mp4", _COLORS["red"], 1.2)
    p = _project(_layer("bg.py", "Object('full.png').time(3)\n"),
                 _layer("v.py", "pause.time(0.5)\nObject('red.mp4').tag('r') "
                        "<= move(x=0.3, y=0.4) & reverse()\n"))
    row = _by_id(p.timetable())["r"]
    assert row["rect"]["q"] == "approx"
    p.render("out.png")
    frames = _frames("out")
    shown = [i for i, im in enumerate(frames) if _color_bbox(im, _COLORS["red"]) is not None]
    assert abs(shown[-1] - row["f1"]) <= 1


def test_many_vertices_are_capped(work, monkeypatch):
    """区分線形の式の頂点の経路も、1 Object のキーは上限（_MAX_KEYS）まで（両端は残す）"""
    monkeypatch.setattr(wheremap, "_MAX_KEYS", 40)
    pts = ", ".join(f"({i / 127:.6f}, {0.2 + 0.6 * (i % 2):.1f})" for i in range(128))
    p = _project(_layer("cap.py", f"Object('red.png').time(60) <= scale(keyframes({pts})) "
                        f"& move(x=keyframes({pts}), y=0.5)\n"))
    row = _by_id(p.timetable())["image#1"]
    assert row["rect"]["q"] == "approx"
    assert 2 < len(row["rect"]["keys"]) <= 40
    assert row["rect"]["keys"][0][0] == row["f0"] and row["rect"]["keys"][-1][0] == row["f1"]


def test_layer_where_failure_does_not_stop_the_cache(work, monkeypatch):
    """時刻表の控えの計算が失敗しても警告して行を None にし、キャッシュのメタは書ける"""
    def boom(*a, **k):
        raise KeyError("こわれた")
    monkeypatch.setattr(wheremap, "object_where", boom)
    p = _project(_layer("lw.py", "Object('red.png').time(1).tag('a')\n"))
    p.render("o.mp4", dry_run=True)
    with pytest.warns(UserWarning, match="時刻表"):
        out = wheremap.layer_where(p, [o for o in p.objects if isinstance(o, Object)])
    assert out == [None]
