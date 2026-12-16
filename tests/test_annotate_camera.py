# -*- coding: utf-8 -*-
"""資料（annotate）をカメラで寄る見本の検証（area_doc.md §7 の M4）。

annotate の rects の名前つき矩形を `doc.figure.rect(名前, 0)` で図のキャンバスの px にし、
`sc.zoom((doc, 矩形))` の的にする。着地のコマ（とその後のコマ）で、矩形の中心に描いた印の重心が
画面の中心 ±1px に映ることを実レンダの画素で確かめる（傾き tilt の有無の両方）。
図は画像を枠に縮めて置き（倍率 0.8）、メンバーは world の中央から外して置く（figure.rect の
キャンバスの px への写しと、メンバーの配置の両方を通す）。
画素は -filter_complex_threads 1 で書き出す（test_camera.py の work。CLAUDE.md §4.14）。
"""
import pytest

from test_camera import (  # noqa: F401  （fixture の work・_restore_project_globals を使う）
    _png_frames, _project, _restore_project_globals, work)


W, H = 320, 180
# 元の画像の px の名前つき矩形（中心 (310, 185)）
QUOTE = (250, 165, 370, 205)


@pytest.fixture
def doc(work):
    """500x300 の灰色の紙。QUOTE の中心に 8x8 の赤い印、矩形の縁に濃い灰の線"""
    pytest.importorskip("numpy", reason="numpy が無い環境")
    pytest.importorskip("cv2", reason="numpy・opencv が無い環境")
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (500, 300), (200, 200, 200, 255))
    d = ImageDraw.Draw(im)
    d.rectangle(QUOTE, outline=(90, 90, 90, 255), width=2)
    cx, cy = (QUOTE[0] + QUOTE[2]) // 2, (QUOTE[1] + QUOTE[3]) // 2
    d.rectangle((cx - 4, cy - 4, cx + 3, cy + 3), fill=(255, 0, 0, 255))
    im.save("doc.png")
    return work


def _red_centroid(rgba, size=(W, H)):
    """赤さ（R − G を α で掛けた値。灰色の紙と枠は 0）の重心"""
    w = size[0]
    sx = sy = s = 0.0
    for i in range(0, len(rgba), 4):
        v = (rgba[i] - rgba[i + 1]) * rgba[i + 3] / 255.0
        if v > 0:
            px = (i // 4) % w
            py = (i // 4) // w
            sx += v * (px + 0.5)
            sy += v * (py + 0.5)
            s += v
    assert s > 0, "印が映っていません"
    return sx / s, sy / s


@pytest.mark.parametrize("tilt", [None, (20, 8)])
def test_named_rect_target_lands_at_screen_center(doc, tilt):
    """名前つき矩形を的にした寄りの着地で、矩形の中心が画面の中心 ±1px（着地の後のコマも）"""
    tilt_arg = "" if tilt is None else f", tilt={tilt!r}"
    p = _project(
        "with scene('s', 1.5, size=(640, 360)) as sc:\n"
        "    a = annotate('doc.png', size=(400, 240), rects={'quote': " + repr(QUOTE) + "})\n"
        "    doc = a.build().show(1.5) <= move(x=0.3, y=0.34)\n"
        "    sc.zoom((doc, doc.figure.rect('quote', 0)), at=0.2, dur=0.6, margin=30"
        + tilt_arg + ")\n")
    p.render("out.png")
    cam = p._scenes[0]._cam
    assert cam.moves() == [[2, 8]]
    frames = _png_frames("out")
    for k in (8, 9, len(frames) - 1):
        cx, cy = _red_centroid(frames[k])
        assert abs(cx - W / 2) <= 1 and abs(cy - H / 2) <= 1, (k, (cx, cy))
    # 寄る前のコマは画面の中心から外れている（的に寄ったことの確かめ）
    cx, cy = _red_centroid(frames[0])
    assert abs(cx - W / 2) > 10 or abs(cy - H / 2) > 10, (cx, cy)
