# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ScriptVEdit contributors
#
# この Blender 内部ドライバに限り GNU GPL version 3 またはそれ以降で配布する。
# 無保証。ライセンス全文: data/licenses/GPL-3.0.txt
# ホスト側 blender.py と既存 ScriptVEdit コアは MIT のまま。
"""blender() のドライバ（Blender の中だけで実行する。通常の Python から import しない）。

起動: blender --background --factory-startup --disable-autoexec --python-exit-code 1
      --python driver.py -- <job.json の絶対パス>

job.json（版 1。パスはすべて絶対パス）:
    {"version": 1, "script": …, "args": {…}, "data": [ … ], "size": [W, H], "fps": [分子, 分母],
     "frames": N, "samples": int, "seed": int, "alpha": bool, "frames_dir": …, "track_dir": …}

出力:
    frames_dir/{f:06d}.png（f = 1..N。8bit の PNG、alpha なら RGBA・無ければ RGB）
    track_dir/{f:06d}.json（{"frame": f, "points": {名前: [x, y, vis]}}。x, y は出力 px の連続座標で
    小数 3 桁、vis は 0/1）
    標準出力の行 "svb: frame f/N rendered" / "svb: frame f/N skipped"

1コマずつ一時名へ描いて os.replace する。最終名の PNG が在り PNG として完全（署名と IEND）なら
描かずに飛ばす（中断からの再開）。track の行は毎回計算し直して書く。
"""
import json
import math
import os
import runpy
import sys

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

JOB_VERSION = 1
_FPS_INT_MAX = 32767
_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_PNG_END = b"IEND\xaeB`\x82"
_OCCLUDE_EPS = 1e-3


def _png_complete(path):
    """PNG の署名 8 バイトで始まり、IEND の chunk で終わるか"""
    try:
        size = os.path.getsize(path)
        if size < len(_PNG_SIG) + 12:
            return False
        with open(path, "rb") as f:
            head = f.read(len(_PNG_SIG))
            f.seek(-len(_PNG_END), os.SEEK_END)
            tail = f.read()
    except OSError:
        return False
    return head == _PNG_SIG and tail == _PNG_END


def _write_text(path, text):
    tmp = os.path.join(os.path.dirname(path), "." + os.path.basename(path) + ".partial")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def _load_job(path):
    with open(path, encoding="utf-8") as f:
        job = json.load(f)
    if job.get("version") != JOB_VERSION:
        raise RuntimeError(f"svb: job.json の版 {job.get('version')!r} はこのドライバ（版 {JOB_VERSION}）"
                           f"では読めません")
    return job


def _clear_scene():
    """工場出荷のシーンの物（Cube・Light・Camera）を全部消す"""
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for coll in (bpy.data.meshes, bpy.data.lights, bpy.data.cameras):
        for blk in list(coll):
            if blk.users == 0:
                coll.remove(blk)


def _fps_pair(num, den):
    """render.fps（int、上限 32767）と fps_base。分子が上限を超えるなら分子・分母を k で割る"""
    if num <= _FPS_INT_MAX:
        return num, float(den)
    k = -(-num // _FPS_INT_MAX)
    while num % k:
        k += 1
    return num // k, den / k


def _apply_settings(scene, job):
    """build の後で必ず上書きする設定（解像度・fps・コマ範囲・種・色変換・出力の形式）"""
    r = scene.render
    W, H = job["size"]
    r.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = int(job["samples"])
    scene.cycles.seed = int(job["seed"])
    if hasattr(scene.cycles, "use_animated_seed"):
        scene.cycles.use_animated_seed = False
    r.resolution_x = int(W)
    r.resolution_y = int(H)
    r.resolution_percentage = 100
    r.pixel_aspect_x = 1.0
    r.pixel_aspect_y = 1.0
    r.use_border = False
    r.use_crop_to_border = False
    fps, base = _fps_pair(int(job["fps"][0]), int(job["fps"][1]))
    r.fps = fps
    r.fps_base = base
    scene.frame_start = 1
    scene.frame_end = int(job["frames"])
    r.film_transparent = bool(job["alpha"])
    r.use_stamp = False
    r.use_file_extension = True
    img = r.image_settings
    if hasattr(img, "media_type"):
        img.media_type = "IMAGE"
    img.file_format = "PNG"
    img.color_depth = "8"
    img.color_mode = "RGBA" if job["alpha"] else "RGB"
    img.compression = 15
    if hasattr(img, "color_management"):
        img.color_management = "FOLLOW_SCENE"
    # 表示の装置も sRGB に固定する（'Display P3' などのままだと Standard・露出 0 でも PNG の色が変わる）
    scene.display_settings.display_device = "sRGB"
    vs = scene.view_settings
    vs.view_transform = "Standard"
    vs.look = "None"
    vs.exposure = 0.0
    vs.gamma = 1.0
    vs.use_curve_mapping = False
    if hasattr(vs, "use_white_balance"):      # 4.3 以降
        vs.use_white_balance = False
    r.dither_intensity = 0.0


def _set_if_differs(obj, attr, value):
    """値が違うときだけ書く（同じ値を書いても依存グラフが評価し直すので、重い形を毎コマ作り直さない）"""
    if getattr(obj, attr) != value:
        setattr(obj, attr, value)


def _match_render_visibility(scene):
    """occlude の判定（ビューポートの依存グラフの scene.ray_cast）を描画の可視性・形に揃える。

    hide_viewport・目の印（hide_get）・コレクションの表示・モディファイアの show_viewport と
    細分の段（levels）はビューポートだけの設定で描画には効かないので、描画の値（hide_render・
    show_render・render_levels）へ揃えても出力は変わらない。コマごとに呼ぶ（可視性のキーに追従する）。
    """
    for coll in bpy.data.collections:
        _set_if_differs(coll, "hide_viewport", coll.hide_render)

    def _show_layer(lc):
        _set_if_differs(lc, "hide_viewport", False)
        for child in lc.children:
            _show_layer(child)

    for view_layer in scene.view_layers:
        _show_layer(view_layer.layer_collection)
    view_layer = bpy.context.view_layer
    for ob in scene.objects:
        _set_if_differs(ob, "hide_viewport", ob.hide_render)
        try:
            if ob.hide_get(view_layer=view_layer):
                ob.hide_set(False, view_layer=view_layer)
        except RuntimeError:
            pass                       # その view layer に無い物
        for mod in ob.modifiers:
            _set_if_differs(mod, "show_viewport", mod.show_render)
            if hasattr(mod, "levels") and hasattr(mod, "render_levels"):
                _set_if_differs(mod, "levels", mod.render_levels)


def _occluded(scene, depsgraph, origin, direction, dist):
    """origin から direction へ dist の手前までに、カメラに写る物があるか。

    カメラに写らない物（visible_camera=False）に当たったら、その先から光線を続ける。
    """
    remaining = dist - _OCCLUDE_EPS * dist
    for _ in range(64):
        if remaining <= 0.0:
            return False
        hit, loc, _normal, _index, ob, _mw = scene.ray_cast(
            depsgraph, origin, direction, distance=remaining)
        if not hit:
            return False
        if ob is None or getattr(ob, "visible_camera", True):
            return True
        step = (loc - origin).length + _OCCLUDE_EPS * dist
        origin = origin + direction * step
        remaining -= step
    return True


def _track_row(scene, depsgraph, cam, tracks, W, H):
    """追従の点ごとの [x, y, vis]（出力 px の連続座標。小数 3 桁）"""
    cd = cam.data
    mw = cam.matrix_world
    cam_loc = mw.translation.copy()
    fwd = (mw.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized()
    ortho = cd.type == "ORTHO"
    out = {}
    for name, (co, occlude) in tracks.items():
        p = Vector(co)
        u, v, z = world_to_camera_view(scene, cam, p)
        x = round(u * W, 3)
        y = round((1.0 - v) * H, 3)
        vis = cd.clip_start < z < cd.clip_end and 0.0 <= u <= 1.0 and 0.0 <= v <= 1.0
        if vis and occlude:
            if ortho:
                # 正射: 光線の始点はカメラの面の上の点（点をカメラの面へ写した所）
                depth = (p - cam_loc).dot(fwd)
                origin = p - fwd * depth
                direction = fwd
                dist = depth
            else:
                d = p - cam_loc
                dist = d.length
                origin = cam_loc
                direction = d.normalized()
            if dist > 0.0:
                vis = not _occluded(scene, depsgraph, origin, direction, dist)
        if not (math.isfinite(x) and math.isfinite(y)):
            x, y, vis = 0.0, 0.0, False
        out[name] = [x, y, 1 if vis else 0]
    return out


def main(argv):
    if "--" not in argv:
        raise RuntimeError("svb: 引数に -- <job.json> がありません")
    rest = argv[argv.index("--") + 1:]
    if len(rest) != 1:
        raise RuntimeError(f"svb: -- の後は job.json のパス1つだけにしてください: {rest!r}")
    job = _load_job(rest[0])
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    # script のフォルダは sys.path に足さない（隣のモジュールは鍵にもレイヤーの依存にも入らず、
    # 直しても古い動画が命中するため。使うファイルは data で渡す）
    script = os.path.abspath(job["script"])
    import svb

    scene = bpy.context.scene
    _clear_scene()
    _apply_settings(scene, job)       # build の中で寸法・fps を読めるように先にも当てる
    svb._begin(job["size"])

    ns = runpy.run_path(script, run_name="__svb_script__")
    build = ns.get("build")
    if not callable(build):
        raise RuntimeError(f"svb: script に build(scene, args, data) がありません: {script}")
    build(scene, dict(job["args"]), list(job["data"]))
    if scene.camera is None:
        raise RuntimeError("svb: build の後でシーンにカメラがありません"
                           "（svb.camera_top か scene.camera = … でカメラを置いてください）")
    _apply_settings(scene, job)

    W, H = (int(v) for v in job["size"])
    N = int(job["frames"])
    frames_dir = os.path.abspath(job["frames_dir"])
    track_dir = os.path.abspath(job["track_dir"])
    os.makedirs(frames_dir, exist_ok=True)
    os.makedirs(track_dir, exist_ok=True)
    tracks = svb._tracks()

    for f in range(1, N + 1):
        scene.frame_set(f)
        _match_render_visibility(scene)
        depsgraph = bpy.context.evaluated_depsgraph_get()
        row = _track_row(scene, depsgraph, scene.camera, tracks, W, H)
        final = os.path.join(frames_dir, f"{f:06d}.png")
        if _png_complete(final):
            state = "skipped"
        else:
            tmp = os.path.join(frames_dir, f".{f:06d}.partial.png")
            if os.path.exists(tmp):
                os.remove(tmp)
            scene.render.filepath = tmp
            bpy.ops.render.render(write_still=True)
            if not _png_complete(tmp):
                raise RuntimeError(f"svb: コマ {f} の PNG が書かれませんでした: {tmp}")
            os.replace(tmp, final)
            state = "rendered"
        _write_text(os.path.join(track_dir, f"{f:06d}.json"),
                    json.dumps({"frame": f, "points": row}, ensure_ascii=False,
                               separators=(",", ":")))
        print(f"svb: frame {f}/{N} {state}", flush=True)


main(sys.argv)
