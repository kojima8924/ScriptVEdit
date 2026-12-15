# -*- coding: utf-8 -*-
"""チャプターマーカー/投稿用メタデータ（p.marker / export_chapters / export_metadata）。

audit.py と同じ方式で、Project インスタンスを第1引数に受ける自由関数を
提供する（Project は import しない＝循環 import を起こさない）。
project.py 側には manifest 掲載用の薄い委譲メソッドだけを残す。
"""

import os
import json
import hashlib

from scriptvedit.ffmpeg import _atomic_write_text
from scriptvedit.state import _ARTIFACT_DIR, _ENGINE_VER
from scriptvedit.timeline import Cue, _abs_seconds, _require_when


def marker(project, time, label):
    """タイムライン上のマーカーを記録（mp4チャプター/YouTube目次用）

    time は秒（数値）・アンカー名の文字列（例 "q2.start" / "導入.start"）・Cue
    （例 cue("答え") - 1.0）。アンカー名と Cue はレンダ時（タイムライン解決の後）に
    時刻へ解決する。存在しない名前は、そのレンダで近い候補つきの RuntimeError になる。

    レイヤーの実行中に打った marker（Object の Cue も使える）は、そのレイヤーの実行ごとに
    打ち直す（_forget_layer_markers。Plan / Render の2回の実行で重ならず、前の回の
    Object を持ち主にした Cue が残らない）。"""
    _require_when("marker", "time", time)
    if isinstance(time, (int, float)):
        time = float(time)
    entry = (time, str(label))
    project._markers.append(entry)
    layer = getattr(project, "_current_layer_file", None)
    if layer is not None:
        project._layer_markers.setdefault(layer, []).append(entry)
    return project


def _forget_layer_markers(project, filename):
    """レイヤーの実行の頭で、そのレイヤーが前の実行で打った marker を外す（打ち直すため）。

    project._markers の並び（main.py の分・ほかのレイヤーの分）は変えない。
    キャッシュ再生したレイヤーは実行し直さないので、Plan pass で打った分が残る
    （Object の Cue は _settle_layer_marker_cues が秒にしてある）。
    """
    old = project._layer_markers.pop(filename, None)
    if old:
        drop = {id(entry) for entry in old}
        project._markers[:] = [m for m in project._markers if id(m) not in drop]


def _settle_layer_marker_cues(project):
    """レイヤーで打った marker の Object の Cue を秒（float）にする。

    呼ぶのは2か所で、どちらもタイムラインを解いた直後:
    - Plan pass の終わり: キャッシュ再生したレイヤーは Render pass で実行し直さないので、
      Plan pass の Object（Cue の持ち主）がタイムラインに残らず、Render pass では解けない。
      Plan と Render のタイムラインは同じ（構造の検査が見張る）なので、Plan の秒で控える。
    - Render pass の _check_marker_anchors の後: 部分レンダは、この後で窓の外の web Object を
      objects から外す（project.py の _prune_window_invisible_web_objects）。外した後では
      持ち主が見つからず、チャプターを作る所・後の export_chapters で解けない。
    実行し直したレイヤーは、次の実行の頭で _forget_layer_markers が外して打ち直す
    （その回の Object の Cue になる）ので、秒で控えても次のレンダの動きは変わらない。
    名前・アンカー名の Cue はキャッシュ再生でもアンカーが戻るのでそのまま持つ。
    """
    for entries in project._layer_markers.values():
        for i, entry in enumerate(entries):
            t, label = entry
            if not isinstance(t, Cue) or isinstance(t._owner, str):
                continue
            settled = (_resolve_marker_time(project, t, label), label)
            entries[i] = settled
            for j, m in enumerate(project._markers):
                if m is entry:
                    project._markers[j] = settled
                    break


def _resolve_marker_time(project, t, label):
    """マーカーの time を秒（float）へ解決する（数値はそのまま、アンカー名・Cue は
    timeline._abs_seconds。未定義の名前は候補つきの RuntimeError）"""
    if isinstance(t, float):
        return t
    return float(_abs_seconds(project, t, what=f"marker({t!r}, {label!r})"))


def _check_marker_anchors(project):
    """アンカー名・Cue で指定したマーカーがすべて解決できることを検証する。

    レンダパスのタイムライン解決（_resolve_anchors）の直後に呼ぶ。
    チャプターの書き出しより前に、候補つきの RuntimeError で止めるため。
    """
    for t, label in project._markers:
        _resolve_marker_time(project, t, label)


def _ensure_marker_anchors_resolved(project):
    """レンダ前に export_* が呼ばれたとき、アンカー名・Cue のマーカーを解決できるようにする。

    アンカーはレンダ時にしか解決されないため、まだ一度もレンダしていない
    （objects 未解決で layer 登録だけがある）ときは audit() と同じく
    dry_run でタイムラインを解決してから読む。
    """
    if all(isinstance(t, float) for t, _ in project._markers):
        return
    if not project.objects and getattr(project, "_layer_specs", None):
        project.render("__chapters__.mp4", dry_run=True)


def _sorted_markers(project):
    """重複除去 + 時刻昇順のマーカー列を返す（アンカー名は解決済みの秒）"""
    seen = set()
    uniq = []
    for t, label in project._markers:
        t = _resolve_marker_time(project, t, label)
        key = (t, label)
        if key in seen:
            continue
        seen.add(key)
        uniq.append((t, label))
    uniq.sort(key=lambda m: m[0])
    return uniq


def _fmt_timestamp(sec):
    """秒 → H:MM:SS または M:SS（YouTube目次形式）"""
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def export_chapters(project, path):
    """YouTube用のチャプター目次テキスト（0:00 ラベル形式）を出力する"""
    _ensure_marker_anchors_resolved(project)
    markers = _sorted_markers(project)
    lines = []
    # YouTube仕様上、先頭は 0:00 が必要。無ければ補う
    if not markers or markers[0][0] > 0.001:
        lines.append("0:00 イントロ")
    for t, label in markers:
        lines.append(f"{_fmt_timestamp(t)} {label}")
    # tmp→os.replace の原子的書き込みは ffmpeg.py の共通ヘルパに集約
    _atomic_write_text(path, "\n".join(lines) + "\n")
    return path


def export_metadata(project, path=None, *, title=None, description=None,
                    tags=None):
    """YouTube投稿用メタデータ（チャプター+タイトル+説明+タグ）を1ファイルに出力する。

    title省略時は self.param("title") があればそれを使う（無ければNone）。
    path省略時は "metadata.json"（カレントディレクトリ）に書き出す。
    拡張子で出力形式を切替: .json ならJSON（構造化データ）、
    .txt ならYouTube概要欄にそのまま貼れるプレーンテキスト
    （タイトル→説明→チャプター目次→#タグ の順）。

    戻り値: 書き出したパス。
    """
    if title is None:
        title = project.param("title", None)
    _ensure_marker_anchors_resolved(project)
    markers = _sorted_markers(project)
    chapter_lines = []
    if not markers or markers[0][0] > 0.001:
        chapter_lines.append("0:00 イントロ")
    for t, label in markers:
        chapter_lines.append(f"{_fmt_timestamp(t)} {label}")
    # json の chapters も chapter_lines と同一ソースから生成する
    # （先頭0:00章の欠落を防ぐ）
    chapters = [{"time": t, "label": label} for t, label in markers]
    if not markers or markers[0][0] > 0.001:
        chapters.insert(0, {"time": 0.0, "label": "イントロ"})
    if isinstance(tags, str):
        tag_list = [tags] if tags else []
    else:
        tag_list = [str(t) for t in tags] if tags else []

    if path is None:
        path = "metadata.json"
    ext = os.path.splitext(path)[1].lower()
    if ext == ".txt":
        lines = []
        if title:
            lines.append(title)
            lines.append("")
        if description:
            lines.append(description)
            lines.append("")
        if chapter_lines:
            lines.extend(chapter_lines)
            lines.append("")
        if tag_list:
            lines.append(" ".join(f"#{t}" for t in tag_list))
        content = "\n".join(lines).rstrip("\n") + "\n"
    else:
        data = {
            "title": title,
            "description": description,
            "tags": tag_list,
            "chapters": chapters,
            "chapters_text": "\n".join(chapter_lines),
        }
        content = json.dumps(data, ensure_ascii=False, indent=2)
    # tmp→os.replace の原子的書き込みは ffmpeg.py の共通ヘルパに集約
    _atomic_write_text(path, content)
    return path


def _chapters_metadata_path(project):
    """FFMETADATAチャプターファイルのキャッシュパス（内容由来の鍵）"""
    total = project.duration if project.duration is not None else 0
    sig = "||".join(f"{t}:{label}" for t, label in _sorted_markers(project))
    sig += f"||dur={total}||ev={_ENGINE_VER}"
    key = hashlib.sha256(sig.encode()).hexdigest()[:16]
    return os.path.join(_ARTIFACT_DIR, "chapters", f"{key}.txt")


def _write_chapters_metadata(project, path):
    """FFMETADATA1形式のチャプターファイルを書き出す（絶対時刻）。

    部分レンダ(render(start,end))では出力側 -ss/-t により FFmpeg が
    チャプター時刻を自動でシフト/クランプするため（実測: ffmpeg 8.0）、
    ここでは常に絶対時刻で書き出す。手動で window 減算すると二重シフトになり、
    窓開始時にアクティブなチャプターも失われるため行わない。"""
    markers = _sorted_markers(project)
    total = project.duration if project.duration is not None else (
        markers[-1][0] + 1 if markers else 1)
    lines = [";FFMETADATA1"]
    for i, (t, label) in enumerate(markers):
        start_ms = int(t * 1000)
        end_ms = int((markers[i + 1][0] if i + 1 < len(markers) else total) * 1000)
        if end_ms <= start_ms:
            end_ms = start_ms + 1
        safe = label.replace("\\", "\\\\").replace("=", "\\=").replace(";", "\\;").replace("#", "\\#").replace("\r", " ").replace("\n", " ")
        lines.append("[CHAPTER]")
        lines.append("TIMEBASE=1/1000")
        lines.append(f"START={start_ms}")
        lines.append(f"END={end_ms}")
        lines.append(f"title={safe}")
    # 書き込み先は __cache__ 配下の content-addressed なパス（_chapters_metadata_path）。
    # 直書きすると中断時に切り詰められた残骸がそのまま「生成済み」と見なされるため、
    # 必ず tmp→os.replace の原子的書き込み経由にする（並列レンダからの同時到達も無害化）
    _atomic_write_text(path, "\n".join(lines) + "\n")
