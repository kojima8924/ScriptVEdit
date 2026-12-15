# -*- coding: utf-8 -*-
"""chart（データのグラフ: 線・階段・面・ローソク足・棒）の回帰テスト。

src/scriptvedit/fx_chart.py。確かめること:

  (a) 軸: 数値・日時・時刻（'HH:MM'）の写し、種類の混在・タイムゾーンの検査、範囲の自動と手動
  (b) 配置: 印と帯の札が重ならず、印の線が札を貫かない・今の値の札が枠と右の余白に収まり、
      基準線の札・ほかの系列の札と重ならない・目盛りの字が重ならない（間引き）
  (c) 動き: 線が左から伸びる・欠けた区間を線でつながない・step は次の点で値が飛ぶ・
      棒が立ち上がる・ローソク足の陽線と陰線の色・寄る（zoom）・印の既定の秒は線の先が着く秒
  (d) 決定性: 同じ入力なら鍵と画素が同じ・順に描いたコマと単独で描いたコマが同じ・
      動かないコマは前のコマを返す
  (e) 鍵: 値で変わる・効かない値（背景の書式・使わない色）では割れない・生のパスを含まない
  (f) 文字の申告（p.audit()）・obj.figure の情報・describe の choices
  (g) エラー（種類違い・範囲外・選択肢・並び・OHLC・zoom の重なり・尺）
  (h) 金型4枚（tests/golden/chart/。版 _CHART_VER と突き合わせる）: 1日の値動き（階段・基準線・
      印・帯・今の値の札）・ローソク足・棒（値の札）・背景の型
  (i) 重さ（1080p の1コマ）・dry_run のコマンド・実レンダ（ffmpeg を通した画素と最後のコマの保持）
  (j) 対数の軸（y_scale='log'）と書式 {ja}・{short}、figure.head(t)（smallfigs M3）: 10 の累乗の
      目盛りが等間隔・何桁おきかと補助線・1 桁ほどの範囲は 1-2-5 か線形・線の先が描いた線の上
      （±0.5px）・寄りの途中の範囲が桁の空間で線形・{ja}・{short} の例・札の幅の見積もり・鍵は
      使ったときだけ変わる・順に描いたコマと単独のコマの一致・エラー・金型2枚（字は同梱の自作
      フォント svtm_block.ttf なので環境に依らず見張る）

ジェイコムの例のような値は形だけの仮のデータ（数値の正確さは問わない）。
numpy・opencv-python・Pillow が無い環境では skip する（理由に語を入れる）。
文字を使う項目は、既定のフォントが無ければ skip する（理由に「フォント」を入れる）。
"""
import json
import shutil
import subprocess
import math
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

import scriptvedit as sv
from scriptvedit.context import _exec_stack, activate, current_project

from framekit_golden import assert_golden

np = pytest.importorskip("numpy", reason="numpy が無い環境")
pytest.importorskip("cv2", reason="opencv-python（numpy と一緒に入る図の依存）が無い環境")
pytest.importorskip("PIL", reason="Pillow が無い環境")

from scriptvedit import framekit as fk  # noqa: E402
from scriptvedit import fx_chart  # noqa: E402
from scriptvedit.fx_chart import _CHART_VER, _Renderer, chart  # noqa: E402

WHITE = (255, 255, 255)
ACCENT = (0xE0, 0x24, 0x1B)


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """各テストを tmp_path で動かす（__cache__ をテストごとに空から始める）"""
    old_current = current_project()
    old_stack = list(_exec_stack)
    activate(None)
    _exec_stack[:] = []
    monkeypatch.chdir(tmp_path)
    try:
        yield
    finally:
        activate(old_current)
        _exec_stack[:] = old_stack


def _proj(w=480, h=270, fps=30):
    """dry_run の Project（build は生成しない。fk.draw_frame でコマを直接描く）"""
    p = sv.Project()
    p.configure(width=w, height=h, fps=fps)
    p._dry_run = True
    return p


def _need_font():
    """既定の日本語フォント（text() と同じ探索）が無い環境では skip する"""
    from scriptvedit.text import _resolve_font
    try:
        _resolve_font(None)
    except (FileNotFoundError, OSError):
        pytest.skip("既定のフォントが無い環境")


def _frame_at(obj, t, fps=30):
    last = int(round(obj.figure.duration * fps)) - 1
    return fk.draw_frame(obj, min(int(round(t * fps)), last))


def _near(img, rgb, tol=40, amin=200):
    d = np.abs(img[..., :3].astype(int) - np.array(rgb)).max(axis=2)
    return (d < tol) & (img[..., 3] > amin)


def _small(**kw):
    """480x270 向けの小さい既定（金型と画素のテスト用）"""
    base = dict(size=(480, 270), padding=10, label_size=16, tick_size=14)
    base.update(kw)
    return base


def _day_rows():
    """1日の値動き（形だけの仮のデータ。万円。9:31〜9:44 と昼休みは欠ける）"""
    rows = [("9:00", 67.2), ("9:05", 66.4), ("9:10", 65.1), ("9:15", 65.6), ("9:20", 64.9),
            ("9:26", 64.2), ("9:27", 61.0), ("9:28", 57.2), ("9:30", 57.2), ("9:31", None)]
    v = 57.2
    for k, m in enumerate(range(45, 60 * 2 + 1, 15)):
        v = min(77.2, v + (1.6 if k % 3 else -0.4))
        rows.append((f"{9 + m // 60}:{m % 60:02d}", round(v, 1)))
    rows.append(("11:01", None))
    for k, m in enumerate(range(12 * 60 + 30, 15 * 60 + 1, 15)):
        v = min(77.2, v + (0.9 if k % 4 else -0.6))
        rows.append((f"{m // 60}:{m % 60:02d}", round(v, 1)))
    return rows


def _day_chart(mode="main", **kw):
    c = chart(y_format="{v}万", mode=mode, **_small(**kw))
    c.series(_day_rows(), kind="step", at=0.2, dur=3.0, readout="{v:.1f}万円", glow=True)
    c.rule(61, "公開価格 61万円")
    c.rule(57.2, "ストップ安 57.2万円", color="accent")
    c.rule(77.2, "ストップ高 77.2万円")
    c.mark("9:27", "9:27 誤発注", color="accent", text_color="accent")
    c.span("9:31", "9:45", "売買停止")
    return c


def _candle_rows():
    out = []
    d = date(2005, 11, 28)
    v = 80.0
    k = 0
    while d <= date(2005, 12, 16):
        if d.weekday() < 5:
            o = v
            c = o + (2.5 if k % 3 == 0 else -1.8) - (6 if d == date(2005, 12, 8) else 0)
            out.append((d, o, max(o, c) + 1.2, min(o, c) - 0.9, c))
            v = c
            k += 1
        d += timedelta(days=1)
    return out


# --- (a) 軸 -----------------------------------------------------------------------

def test_x_kinds_map_linearly():
    _proj()
    c = chart(**_small()).series([(k, k % 3) for k in range(40)])     # 点の多い線は端まで
    sc = c._resolve(3.0)
    px0, _y0, px1, _y1 = sc["plot"]
    x0, x1 = sc["series"][0]["x0"], sc["series"][0]["x1"]
    assert (x0, x1) == (pytest.approx(px0), pytest.approx(px1))
    _proj()
    c = chart(**_small()).series([(0, 1), (10, 2)])                  # 点の少ない線は端から離す
    sc = c._resolve(3.0)
    assert sc["plot"][0] < sc["series"][0]["x0"] and sc["series"][0]["x1"] < sc["plot"][2]
    _proj()
    c = chart(**_small()).series([("9:00", 1), ("10:00", 2), ("11:00", 3)])
    sc = c._resolve(3.0)
    xs = [p[0] for p in sc["series"][0]["points"]]
    assert xs[1] == pytest.approx((xs[0] + xs[2]) / 2)
    _proj()
    c = chart(**_small()).series([(date(2005, 12, 1), 1), ("2005-12-03", 2),
                                   (datetime(2005, 12, 5), 3)])
    sc = c._resolve(3.0)
    xs = [p[0] for p in sc["series"][0]["points"]]
    assert xs[1] == pytest.approx((xs[0] + xs[2]) / 2)


def test_x_kind_mixing_and_timezone_are_errors():
    _proj()
    c = chart(**_small()).series([("9:00", 1), ("9:30", 2)])
    with pytest.raises(TypeError, match="時刻"):
        c.mark(datetime(2005, 12, 8, 9, 27))
    jst = timezone(timedelta(hours=9))
    c = chart(**_small()).series([(datetime(2005, 12, 8, 9, tzinfo=jst), 1),
                                   (datetime(2005, 12, 8, 10, tzinfo=jst), 2)])
    with pytest.raises(ValueError, match="タイムゾーン"):
        c.mark(datetime(2005, 12, 8, 9, 30))


def test_auto_range_is_nice_and_includes_rules_and_zero_for_bars():
    _need_font()
    _proj()
    c = chart(**_small()).series([(0, 57.2), (1, 77.2)]).rule(50)
    lo, hi = c._resolve(3.0)["base"]
    assert lo <= 50 and hi >= 77.2
    assert lo == pytest.approx(round(lo)) and hi == pytest.approx(round(hi))
    _proj()
    c = chart(**_small()).series([(2019, 113), (2020, 321)], kind="bar")
    assert c._resolve(3.0)["base"][0] == 0
    _proj()
    c = chart(y=(50, 90), **_small()).series([(0, 60), (1, 70)])
    assert c._resolve(3.0)["base"] == (50, 90)


# --- (b) 配置 -----------------------------------------------------------------------

def test_band_labels_do_not_overlap_and_stems_do_not_pierce():
    _need_font()
    _proj(1920, 1080)
    c = chart()
    c.series([(x, 50 + (x % 7)) for x in range(0, 101)], dur=4)
    names = ["短い", "少し長めの札", "とても長い札の文字列", "札", "中くらいの札"]
    for k in range(12):
        c.mark(4 + k * 8.1, names[k % 5])
    c.span(30, 40, "区間の帯")
    sc = c._resolve(6.0)
    boxes = [(m["pos"][0], m["pos"][1], m["pos"][0] + m["sp"].w, m["pos"][1] + m["sp"].h, m)
             for m in sc["marks"] + sc["spans"] if m["sp"] is not None]
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            assert not fx_chart._overlap(boxes[i][:4], boxes[j][:4]), (i, j)
    py0 = sc["plot"][1]
    for m in sc["marks"]:
        # 印の線（枠の上端から札の下まで）は、ほかの札を貫かない
        for b in boxes:
            if b[4] is m:
                continue
            if b[0] < m["x"] < b[2]:
                assert not (b[3] > m["top"] and b[1] < py0), (m["x"], b[:4])
        assert m["pos"][1] + m["sp"].h <= py0


def test_tag_stays_in_plot_and_avoids_rule_labels_and_other_tags():
    _need_font()
    _proj(1920, 1080)
    c = chart(y_format="{v}万")
    rows = [(x, 60 + 16 * x / 100) for x in range(0, 101)]
    c.series(rows, dur=3, readout="{v:.1f}万円")
    c.series([(x, 61 + 15 * x / 100) for x in range(0, 101)], dur=3, readout="{v:.1f}万円",
             color="accent")
    c.rule(76, "ストップ高 76万円")
    sc = c._resolve(4.0)
    r = _Renderer(sc)
    track = r._tag_track()
    tw, th = sc["tag_box"]
    px0, py0, px1, py1 = sc["plot"]
    W = sc["size"][0]
    for f in range(0, sc["n_frames"], 3):
        t = f / 30
        view, _tr = r.view(t)
        rule_boxes = [b for b in (r._rule_label_box(ru, view) for ru in sc["rules"]) if b]
        tags = []
        for i in (0, 1):
            h, _q = r.head(sc["series"][i], t)
            if h is None:
                continue
            hy = r.py(h[1], view)
            y0 = min(max(hy - th / 2 + track[i][f], py0), py1 - th)
            box = (h[0] + fx_chart._TAG_GAP, y0, h[0] + fx_chart._TAG_GAP + tw, y0 + th)
            assert box[2] <= W and py0 <= box[1] and box[3] <= py1
            tags.append(box)
        # ならした後（動いている途中を除く）は重ならない
        settled = all(abs(track[i][f] - track[i][min(f + 6, len(track[i]) - 1)]) < 1
                      and abs(track[i][f] - track[i][max(f - 6, 0)]) < 1 for i in (0, 1))
        if settled and len(tags) == 2:
            assert not fx_chart._overlap(tags[0], tags[1]), f
            for b in rule_boxes:
                assert not any(fx_chart._overlap(tb, b) for tb in tags), f


def test_tag_offset_moves_smoothly():
    """札のずらしはコマごとに跳ばない（前後の平均でならす）"""
    _need_font()
    _proj(1920, 1080)
    c = chart(y=(0, 100))
    c.series([(x, 60) for x in range(0, 50)], dur=3, readout=True)
    c.series([(x, 40 + 40 * x / 49) for x in range(0, 50)], dur=3, readout=True)   # 途中で交わる
    r = _Renderer(c._resolve(4.0))
    tr = r._tag_track()
    steps = [abs(a - b) for a, b in zip(tr[1], tr[1][1:])]
    assert max(tr[1]) - min(tr[1]) > 10            # ずれている
    assert max(steps) < (max(tr[1]) - min(tr[1])) / 3


def test_x_tick_labels_are_thinned_and_do_not_overlap():
    _need_font()
    _proj()
    c = chart(**_small())
    c.series([(f"{h}:{m:02d}", 1 + (h + m) % 5) for h in range(9, 15) for m in (0, 30)])
    sc = c._resolve(3.0)
    labels = [(pos[0], pos[0] + sp.w) for _x, sp, pos, _s in sc["xticks"]]
    assert 2 <= len(labels) <= fx_chart._AUTO_TICKS_MAX
    for a, b in zip(labels, labels[1:]):
        assert a[1] + 4 <= b[0]
    texts = [s for *_r, s in sc["xticks"]]
    assert all(":" in s for s in texts)


def test_y_tick_labels_do_not_overlap():
    _need_font()
    _proj()
    c = chart(**_small()).series([(0, 0), (1, 1234)])
    sc = c._resolve(3.0)
    ticks = sc["yticks"][fx_chart._vkey(sc["base"])]
    r = _Renderer(sc)
    ys = sorted(r.py(v, sc["base"]) for v, _sp, _s in ticks)
    h = ticks[0][1].h
    assert all(b - a >= h for a, b in zip(ys, ys[1:]))
    assert "1,000" in [s for _v, _sp, s in ticks]


# --- (c) 動き -----------------------------------------------------------------------

def test_line_grows_from_the_left():
    _proj()
    c = chart(**_small(), y_ticks=[])
    c.series([(0, 1), (10, 2)], at=0.0, dur=1.0, color="accent")
    obj = c.build()
    rights = []
    for i in range(0, 31, 3):
        xs = np.flatnonzero(_near(fk.draw_frame(obj, i), ACCENT).any(axis=0))
        rights.append(xs.max() if len(xs) else -1)
    assert rights == sorted(rights) and rights[0] < rights[-1]
    assert rights[-1] == pytest.approx(obj.figure.x(10), abs=8)


def test_gap_is_not_connected_and_step_jumps():
    _proj()
    c = chart(y=(0, 10), y_ticks=[], x_ticks=[], **_small())
    c.series([(0, 2), (3, 2), (4, None), (6, 8), (10, 8)], kind="step", dur=0.5,
             color="accent")
    obj = c.build()
    img = fk.draw_frame(obj, 29)
    mask = _near(img, ACCENT)
    gap = mask[:, int(obj.figure.x(4.3)):int(obj.figure.x(5.7))]
    assert not gap.any()                              # 欠けた区間は描かない
    y2, y8 = int(round(obj.figure.y(2))), int(round(obj.figure.y(8)))
    assert mask[y2, int(obj.figure.x(3.8))]           # step は None の x まで前の値を保つ
    assert mask[y8, int(obj.figure.x(7))]


def test_bars_rise_and_candles_use_up_and_down_colors():
    _proj()
    c = chart(y=(0, 10), y_ticks=[], x_ticks=[], **_small())
    c.series([(1, 8), (2, 4)], kind="bar", at=0.0, dur=1.0, color="accent")
    obj = c.build()
    x = int(obj.figure.x(1))
    tops = []
    for i in (2, 5, 9, 20):
        col = np.flatnonzero(_near(fk.draw_frame(obj, i), ACCENT)[:, x])
        tops.append(col.min() if len(col) else 10 ** 6)
    assert tops == sorted(tops, reverse=True) and tops[0] > tops[-1]
    assert tops[-1] == pytest.approx(obj.figure.y(8), abs=2)

    _proj()
    c = chart(y=(0, 10), y_ticks=[], x_ticks=[], **_small())
    c.series([(1, 2, 7, 1, 6), (2, 6, 7, 2, 3)], kind="candle", dur=0.5, color="accent",
             down="#2050ff")
    obj = c.build()
    img = fk.draw_frame(obj, 29)
    ym = int(obj.figure.y(4.5))
    assert _near(img, ACCENT)[ym, int(obj.figure.x(1))]          # 陽線
    assert _near(img, (0x20, 0x50, 0xFF))[ym, int(obj.figure.x(2))]   # 陰線


def test_zoom_changes_the_vertical_range_smoothly():
    _proj()
    c = chart(y=(0, 100), x_ticks=[], **_small())
    c.series([(0, 40), (1, 60)], dur=0.3)
    c.zoom((30, 70), at=1.0, dur=1.0)
    sc = c._resolve(3.0)
    r = _Renderer(sc)
    assert r.view(0.9)[0] == (0, 100)
    mid = r.view(1.5)[0]
    assert 0 < mid[0] < 30 and 70 < mid[1] < 100
    assert r.view(2.1)[0] == (30, 70)
    los = [r.view(1.0 + k / 30)[0][0] for k in range(31)]
    assert los == sorted(los)


def test_mark_and_span_default_at_is_when_the_line_reaches_them():
    _proj()
    c = chart(**_small())
    c.series([("9:00", 1), ("11:00", 2)], at=1.0, dur=4.0)
    c.mark("10:00")
    c.span("10:30", "10:45")
    assert c.t_at("10:00") == pytest.approx(3.0)
    sc = c._resolve(6.0)
    assert sc["marks"][0]["at"] == pytest.approx(3.0)
    assert sc["spans"][0]["at"] == pytest.approx(4.0)
    obj = c.build()
    assert obj.figure.t_at("10:00") == pytest.approx(3.0)


# --- (d) 決定性 -----------------------------------------------------------------------

def test_same_input_same_key_and_pixels():
    _need_font()
    _proj()
    o1 = _day_chart().build()
    _proj()
    o2 = _day_chart().build()
    assert o1.source == o2.source
    for i in (0, 30, 60, 100):
        assert np.array_equal(fk.draw_frame(o1, i), fk.draw_frame(o2, i))


@pytest.mark.parametrize("mode", ["main", "background"])
def test_sequential_and_fresh_frames_match_and_settled_frames_are_reused(mode):
    _need_font()
    _proj()
    c = _day_chart(mode=mode)
    c.zoom((55, 66), at=1.2, dur=0.6)
    c.series([(f"{h}:00", 60 + h) for h in range(9, 16)], kind="area", at=0.5, dur=1.5,
             color="accent")
    scene = c._resolve(4.5)
    seq = _Renderer(scene)
    idx = list(range(0, 130, 7))
    outs = [seq.frame(i / 30) for i in idx]
    for k, i in enumerate(idx):
        assert np.array_equal(outs[k], _Renderer(scene).frame(i / 30)), i
    if mode == "main":
        a = seq.frame(4.0)
        b = seq.frame(4.2)
        assert a is b                                # 動かないコマは前のコマを返す


# --- (e) 鍵 -------------------------------------------------------------------------

def test_key_changes_with_data_and_ignores_values_that_do_not_change_the_picture():
    _need_font()

    def src(mode="main", rows=None, **kw):
        _proj()
        c = chart(mode=mode, **_small(**kw))
        c.series(rows or [(0, 1), (1, 2), (2, 1.5)], dur=1.0)
        return c.build().source

    base = src()
    assert src(rows=[(0, 1), (1, 2), (2, 1.6)]) != base
    assert src(colors={"accent": "#123456"}) == base         # 使わない色
    assert src(colors={"dim": "#123456"}) != base            # 格子の色
    bg = src("background")
    assert bg != base
    assert src("background", y_format="{v}万", label_size=40) == bg   # 背景は字を描かない
    assert src("background", drift=0) != bg


def test_key_has_no_raw_paths():
    _need_font()
    _proj()
    params = _day_chart()._params(5.0)
    text = json.dumps(params, ensure_ascii=False)
    assert ":\\\\" not in text and "/Fonts" not in text


# --- (f) 申告・情報・describe -----------------------------------------------------------

def test_text_meta_and_figure_info():
    _need_font()
    _proj()
    obj = _day_chart().build()
    meta = obj._text_image
    assert meta["content"].startswith("chart")
    assert meta["size_min"] == 14
    fig = obj.figure
    assert fig.mode == "main" and fig.size == (480, 270)
    px0, py0, px1, py1 = fig.plot
    assert px0 < fig.x("9:00") + 1e-6 and fig.x("15:00") <= px1 + 1e-6
    assert py0 <= fig.y(70) <= py1
    assert fig.duration == pytest.approx(0.2 + 3.0 + 1.0)
    _proj()
    bg = _day_chart("background").build()
    assert bg._text_image is None and bg.figure.mode == "background"


def _audit(tmp_path, body):
    layer = tmp_path / "chart_audit.py"
    layer.write_text("from scriptvedit import *\n" + body, encoding="utf-8")
    p = sv.Project()
    p.configure(width=1920, height=1080, fps=30, background_color="black")
    p.layer(str(layer), priority=1)
    return [f for f in p.audit(quiet=True) if "chart" in f["message"]]


def test_audit_reads_text_meta(tmp_path):
    """既定（札 36px・目盛り 32px・縁取り 3px か下地）なら warning は出ない。小さすぎる字は出る"""
    _need_font()
    ok = _audit(tmp_path, "c = chart(y_format='{v}万')\n"
                          "c.series([('9:00', 61), ('10:00', 65)], readout='{v:.1f}万円')\n"
                          "c.rule(61, '公開価格')\nc.mark('9:30', '誤発注')\n"
                          "c.build().time()\n")
    assert ok, "申告が読まれていない"
    assert not [f for f in ok if f["severity"] == "warning"]
    small = _audit(tmp_path, "c = chart(tick_size=20)\nc.series([(0, 1), (1, 2)])\n"
                             "c.build().time()\n")
    assert any(f["code"] == "text-too-small" and f["severity"] == "warning" for f in small)


def test_describe_lists_chart_and_choices_match():
    m = sv.describe(name="chart")
    entry = [e for e in m["factories"] if e["name"] == "chart"][0]
    assert entry["category"] != "その他"
    assert entry["params"]["mode"]["choices"] == list(fx_chart._MODES)
    assert entry["params"]["y_scale"]["choices"] == list(fx_chart._Y_SCALES)
    for word in ("series", "rule", "mark", "span", "zoom", "head", "{ja}"):
        assert word in entry["details"], word


# --- (g) エラー ----------------------------------------------------------------------

@pytest.mark.parametrize("make,exc,match", [
    (lambda: chart().series([]), ValueError, "空"),
    (lambda: chart().series([(1, 1), (0, 2)]), ValueError, "増える順"),
    (lambda: chart().series([(0, 1), ("9:00", 2)]), TypeError, "数値"),
    (lambda: chart().series([(0, 1)], kind="pie"), ValueError, "line"),
    (lambda: chart().series([(0, None), (1, None)]), ValueError, "値が1つも"),
    (lambda: chart().series([(0, 1, 2)]), ValueError, r"\(x, y\)"),
    (lambda: chart().series([(0, 5, 4, 3, 4)], kind="candle"), ValueError, "安値"),
    (lambda: chart().series([(0, 1)], kind="bar", glow=True), ValueError, "glow"),
    (lambda: chart().series([(0, 1)], down="red"), ValueError, "down"),
    pytest.param(lambda: chart().series([(0, 1)], readout="{w}"), ValueError, "readout",
                 id="<lambda>-ValueError-tag"),
    (lambda: chart().series([(0, 1)], color="accnt"), ValueError, "accent"),
    (lambda: chart().series([(0, float("inf"))]), ValueError, "NaN"),
    (lambda: chart().series([("25:99", 1)]), ValueError, "HH:MM"),
    (lambda: chart().series([("2005-13-01", 1)]), ValueError, "ISO"),
    (lambda: chart().series([(0, 1)], at=-1), ValueError, "at"),
    (lambda: chart().series([(0, 1)], dur=0), ValueError, "dur"),
    (lambda: chart(mode="bg"), ValueError, "background"),
    (lambda: chart(drift=10), ValueError, "background"),
    (lambda: chart(y=(5, 5)), ValueError, "上端"),
    (lambda: chart(x=(0, 10)).series([(0, 1), (11, 2)]).build(), ValueError, "範囲の外"),
    (lambda: chart().span(3, 3), ValueError, "a より後"),
    (lambda: chart().mark(1, "  "), ValueError, "空でない"),
    (lambda: chart().rule(1, dash="yes"), TypeError, "dash"),
    (lambda: chart().series([(0, 1), (1, 2)]).zoom((0, 1), at=1, dur=1)
     .zoom((0, 2), at=1.5).build(), ValueError, "重なって"),
    (lambda: chart().series([(0, 1), (1, 2)], dur=3).build(duration=2), ValueError, "duration"),
    (lambda: chart().rule(1).build(), ValueError, "系列"),
    (lambda: chart().t_at(1), ValueError, "系列"),
    (lambda: chart(y_format="{x}"), ValueError, "y_format"),
    (lambda: chart(y_scale="ln"), ValueError, "y_scale"),
    (lambda: chart(y_scale="log").series([(0, 1)], kind="area"), ValueError, "line / step"),
    (lambda: chart(y_scale="log").series([(0, 1)], kind="bar"), ValueError, "line / step"),
    (lambda: chart(y_scale="log").series([(0, 1, 2, 0.5, 1.5)], kind="candle"), ValueError,
     "line / step"),
    (lambda: chart(y_scale="log").series([(0, 1), (1, 0)]), ValueError, "正の値"),
    (lambda: chart(y_scale="log").series([(0, 1), (1, -5)]), ValueError, "正の値"),
    (lambda: chart(y_scale="log").rule(0), ValueError, "正の値"),
    (lambda: chart(y_scale="log").zoom((0, 10), at=1), ValueError, "正の値"),
    (lambda: chart(y_scale="log", y=(0, 100)), ValueError, "正の値"),
    (lambda: chart(y_scale="log", y_ticks=10), ValueError, "リスト"),
    (lambda: chart(y_scale="log", y_ticks=[10, -1]), ValueError, "正の値"),
    (lambda: chart(y_format="{ja:d}"), ValueError, "y_format"),
])
def test_errors(make, exc, match):
    _proj()
    with pytest.raises(exc, match=match):
        make()


# --- (h) 金型 -------------------------------------------------------------------------

def _golden_day():
    _proj(640, 360)
    return _day_chart(size=(640, 360)).build(), 3.0


def _golden_candle():
    _proj()
    c = chart(y_format="{v}万", **_small())
    c.series(_candle_rows(), kind="candle", at=0.0, dur=1.5, readout="{v:.1f}万円")
    c.mark(date(2005, 12, 8), "12/8", color="accent", text_color="accent", dash=True)
    return c.build(), 2.0


def _golden_bars():
    _proj()
    c = chart(x_format="{v}年", **_small())
    c.series([(2019, 113), (2020, 160), (2021, 205), (2022, 248), (2023, 321)], kind="bar",
             at=0.0, dur=1.0, values="{v}件")
    return c.build(), 0.75


def _golden_background():
    _proj()
    c = _day_chart("background")
    return c.build(duration=6.0), 4.0


@pytest.mark.parametrize("name,make", [("day", _golden_day), ("candle", _golden_candle),
                                       ("bars", _golden_bars),
                                       ("background", _golden_background)])
def test_golden(request, name, make):
    _need_font()
    obj, t = make()
    ffp = fk.font_ref("test").ffp
    assert_golden(request, "chart", name, _frame_at(obj, t), ver=_CHART_VER, font_ffp=ffp)


# --- (i) 重さ・dry_run・実レンダ ------------------------------------------------------

def test_frame_cost_is_small():
    """1080p の動いているコマの描画（平均）。CI の揺れを見て閾値は緩める"""
    _need_font()
    _proj(1920, 1080)
    c = chart(y_format="{v}万")
    c.series(_day_rows() * 1, kind="step", at=0.2, dur=3.0, readout="{v:.1f}万円", glow=True)
    c.rule(61, "公開価格 61万円")
    c.mark("9:27", "9:27 誤発注", color="accent")
    r = _Renderer(c._resolve(4.0))
    r.frame(0.0)
    t0 = time.perf_counter()
    n = 0
    for i in range(1, 110):
        r.frame(i / 30)
        n += 1
    mean_ms = (time.perf_counter() - t0) * 1000.0 / n
    assert mean_ms < 120.0, mean_ms


def test_dry_run_command_uses_the_frames_movie(tmp_path):
    """レイヤーの中で作った chart は frames の .mov を入力にした Object になる（dry_run は描かない）"""
    _need_font()
    layer = tmp_path / "chart_dry.py"
    layer.write_text(
        "from scriptvedit import *\n"
        "c = chart(size=(320, 180), padding=8, label_size=14, tick_size=12)\n"
        "c.series([(0, 1), (1, 3), (2, 2)], dur=1.0)\n"
        "c.build().time()\n", encoding="utf-8")
    p = sv.Project()
    p.configure(width=320, height=180, fps=30, background_color="black")
    p.layer(str(layer), priority=0)
    out = p.render(str(tmp_path / "x.mp4"), dry_run=True)
    text = json.dumps(out, ensure_ascii=False)
    assert "artifacts/frames/" in text.replace("\\\\", "/") and ".mov" in text
    assert not list((tmp_path / "__cache__" / "artifacts" / "frames").glob("*.mov")) \
        if (tmp_path / "__cache__").exists() else True


def _need_ffmpeg():
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("ffmpeg / ffprobe が無い環境")


def _decode(path, t, w, h):
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{t:.4f}", "-i", path, "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(out, np.uint8).reshape(h, w, 3)


def test_real_render_line_and_hold(tmp_path):
    """ffmpeg を通した出力でも線が左から伸びて赤くなり、尺より長い表示で最後のコマが残る"""
    _need_ffmpeg()
    layer = tmp_path / "chart_real.py"
    layer.write_text(
        "from scriptvedit import *\n"
        "c = chart(y=(0, 10), x_ticks=[], y_ticks=[], size=(320, 180), padding=10)\n"
        "c.series([(0, 5), (10, 5)], at=0.2, dur=0.6, color='accent', width=8)\n"
        "obj = c.build()\n"
        "obj.time(obj.figure.duration + 1.0)\n", encoding="utf-8")
    p = sv.Project()
    p.configure(width=320, height=180, fps=30, background_color="black")
    p.layer(str(layer), priority=0)
    out = str(tmp_path / "chart.mp4")
    p.render(out)
    _proj(320, 180)
    ref = chart(y=(0, 10), x_ticks=[], y_ticks=[], size=(320, 180), padding=10)
    ref.series([(0, 5), (10, 5)], at=0.2, dur=0.6, color="accent", width=8)
    fig = ref.build().figure
    y, x = int(round(fig.y(5))), int(fig.x(8))
    first = _decode(out, 0.05, 320, 180)
    assert int(first[y, x][0]) < 60                          # まだ伸びていない
    late = _decode(out, 1.2, 320, 180)
    r, g, b = (int(v) for v in late[y, x])
    assert r > 170 and g < 90 and b < 90                     # 伸びたあとは赤（accent）
    held = _decode(out, 2.4, 320, 180)                       # 尺（1.8 秒）より後
    assert int(held[y, x][0]) > 170


# --- (j) 対数の軸・{ja}・{short}・figure.head ------------------------------------------

# 字は数字と ASCII だけなので、同梱の自作フォントで描く（既定のフォントの無い環境でも skip しない）
_BLOCK = str(Path(__file__).parent / "golden" / "textmove" / "svtm_block.ttf")
_GROWTH = [(1958, 1e3), (1970, 4e4), (1980, 2e5), (2000, 3e6), (2012, 6e7), (2020, 1.75e11)]


def _log_chart(**kw):
    base = dict(y_scale="log", y_format="{short}", font=_BLOCK)
    base.update(kw)
    return chart(**_small(**base))


def test_ja_and_short_match_the_examples():
    """{ja}・{short} は §3 の例どおり（有効3桁へ丸めてから単位を1つ選ぶ）"""
    ja = fx_chart._ja_text
    sh = fx_chart._short_text
    assert [ja(v) for v in (9999, 12345, 6e7, 1.75e11, 1.2e12)] == \
        ["1万", "1.23万", "6,000万", "1,750億", "1.2兆"]
    assert [sh(v) for v in (6e7, 1.75e11, 1.2e12)] == ["60M", "175B", "1.2T"]
    assert ja(999) == "999" and ja(1e3) == "1,000" and ja(0) == "0" and ja(-12345) == "-1.23万"
    assert ja(3e16) == "3京" and sh(9999) == "10K" and sh(0.00123) == "0.00123"
    assert fx_chart._value_text("{ja}円", None, 0, 6e7) == "6,000万円"
    assert fx_chart._value_text(True, "{short}", 0, 1.75e11) == "175B"


def test_ja_works_on_the_linear_axis():
    _need_font()
    _proj()
    c = chart(y_format="{ja}", **_small())
    c.series([(0, 0), (1, 3e8)], dur=1.0, readout=True)
    scene = c._resolve(2.0)
    texts = [s for _t, _sp, s in scene["yticks"][fx_chart._vkey(scene["base"])]]
    assert texts == ["0", "2億", "4億"]
    assert "y_scale" not in c._params(2.0)


def test_log_auto_range_and_power_ticks_are_evenly_spaced():
    _proj()
    c = _log_chart()
    c.series(_GROWTH, dur=2.0)
    scene = c._resolve(3.0)
    assert scene["base"] == (1e3, 1e12)              # 10 の累乗へ切り捨て・切り上げ（余白なし）
    ticks = [t for t, _sp, _s in scene["yticks"][fx_chart._vkey(scene["base"])]]
    exps = [round(math.log10(t), 9) for t in ticks]
    assert all(e == int(e) for e in exps), ticks      # 10 の累乗だけ
    assert 2 <= len(ticks) <= 8
    s = int(exps[1] - exps[0])
    assert all(int(e) % s == 0 for e in exps)        # s 桁おき（s の倍数の指数）
    r = _Renderer(scene)
    ys = [r.py(t, scene["base"]) for t in ticks]
    gaps = [a - b for a, b in zip(ys, ys[1:])]
    assert max(gaps) - min(gaps) < 1e-6, gaps         # 等間隔
    tick_h = c._text("0", c._tick_size, c._pal["muted"]).h
    assert min(gaps) >= tick_h * 1.6 - 1e-6           # 字が重ならない間隔
    # 描いた格子も等間隔（枠の中の列で、格子の色の行）
    img = fk.draw_frame(c.build(), 5)
    col = int((scene["plot"][0] + scene["plot"][2]) / 2)
    for y in ys[1:]:
        assert img[int(round(y)) - 1:int(round(y)) + 1, col, 3].max() > 0, y
    texts = [s for _t, _sp, s in scene["yticks"][fx_chart._vkey(scene["base"])]]
    assert texts == [fx_chart._short_text(t) for t in ticks]


def test_log_ticks_step_minor_lines_and_short_ranges():
    lt = fx_chart._log_ticks
    # 広い枠で 3 桁: 1 桁おき・1 桁が 48px 以上なので 2〜9 倍の補助線
    major, minor = lt(1.0, 1000.0, 600, 30)
    assert major == [1.0, 10.0, 100.0, 1000.0]
    assert len(minor) == 3 * 8 and minor[0] == 2.0 and minor[-1] == 900.0
    # 狭い枠で 12 桁: 何桁かおき・8 本以下・補助線なし
    major, minor = lt(1.0, 1e12, 200, 20)
    assert len(major) <= 8 and minor == []
    k = [round(math.log10(v)) for v in major]
    assert len({b - a for a, b in zip(k, k[1:])}) == 1 and k[1] - k[0] >= 2
    # 1 桁ほど: 1-2-5 の列。それも 2 本に満たなければ線形の目盛り
    assert lt(1.0, 9.0, 300, 20) == ([1.0, 2.0, 5.0], [])
    major, minor = lt(55.0, 66.0, 300, 20)
    step = fx_chart._y_step(55.0, 66.0, 300, 20)
    assert major == [round(k * step, 10) for k in range(math.ceil(55 / step), math.floor(66 / step) + 1)]
    assert len(major) >= 2 and minor == []


def test_log_minor_lines_are_drawn():
    _proj(480, 540)
    c = chart(y_scale="log", font=_BLOCK, size=(480, 540), padding=10, label_size=16,
              tick_size=14, y_format="{short}")
    c.series([(0, 1.0), (1, 1000.0)], dur=0.5)
    scene = c._resolve(1.5)
    minor = scene["yminor"][fx_chart._vkey(scene["base"])]
    assert minor
    img = fk.draw_frame(c.build(), 30)
    r = _Renderer(scene)
    col = int(scene["plot"][2]) - 4                  # 線の通らない右端の近く
    y = int(round(r.py(minor[0], scene["base"])))
    assert img[y - 1:y + 2, col, 3].max() > 0
    mid = int(round((r.py(minor[0], scene["base"]) + r.py(minor[1], scene["base"])) / 2))
    assert img[mid, col, 3] == 0                     # 線と線の間は透明


def _line_center(img, x, y_hint, rgb=WHITE, win=14):
    """列 x の、y_hint の近くの線の色の画素の α の重心（行の中心は +0.5）"""
    y0, y1 = int(y_hint) - win, int(y_hint) + win
    col = img[y0:y1, x].astype(float)
    d = np.abs(col[:, :3] - np.array(rgb)).max(axis=1)
    w = np.where(d < 60, col[:, 3], 0.0)
    assert w.sum() > 0, (x, y_hint)
    return y0 + float((w * (np.arange(len(w)) + 0.5)).sum() / w.sum())


@pytest.mark.parametrize("t", [0.55, 0.9, 1.3])
def test_head_is_on_the_drawn_line(t):
    """figure.head(t) は描いた線の上（線の先の手前の2列の線の中心から延ばした所と ±0.5px）"""
    _proj()
    c = _log_chart(x_ticks=[], y_ticks=[])
    c.series(_GROWTH, dur=2.0, width=3)
    obj = c.build()
    fps = 30
    i = int(round(t * fps))
    hx, hy = obj.figure.head(i / fps)
    img = fk.draw_frame(obj, i)
    xa, xb = int(hx) - 18, int(hx) - 10              # 線の先の点（半径 5）より手前
    ya = _line_center(img, xa, obj.figure.head(i / fps)[1] + 0)
    yb = _line_center(img, xb, ya)
    slope = (yb - ya) / (xb - xa)
    y_at_head = yb + slope * (hx - (xb + 0.5))
    assert abs(y_at_head - hy) <= 0.5, (y_at_head, hy)
    # 線の先の値は桁の空間で補間している（値の空間の補間なら線から何十 px も外れる）
    px0, py0, px1, py1 = obj.figure.plot
    assert py0 - 1 <= hy <= py1 + 1


def test_head_before_start_background_and_linear():
    _proj()
    c = _log_chart()
    c.series(_GROWTH, at=0.5, dur=2.0)
    obj = c.build()
    fig = obj.figure
    assert fig.head(0.0) == pytest.approx((fig.x(1958), fig.y(1e3)))     # 描き始める前は最初の点
    assert fig.head(10.0) == pytest.approx((fig.x(2020), fig.y(1.75e11)))
    assert fig.y(1e3) == pytest.approx(fig.plot[3]) and fig.y(1e12) == pytest.approx(fig.plot[1])
    with pytest.raises(ValueError, match="正の値"):
        fig.y(0)
    # 線形の軸でも同じ口（step は次の点で飛ぶ）
    _proj()
    lc = chart(y=(0, 10), **_small(font=_BLOCK))
    lc.series([(0, 2), (10, 8)], dur=1.0)
    lf = lc.build().figure
    assert lf.head(0.5) == pytest.approx((lf.x(5), lf.y(5)))
    # 背景の型は流れた分を引く
    _proj()
    bc = chart(mode="background", y_scale="log", **_small())
    bc.series(_GROWTH, dur=2.0)
    bf = bc.build(duration=4.0).figure
    x0, _y = bf.head(0.0)
    x3, _y = bf.head(3.0)
    assert x3 == pytest.approx(bf.x(2020) - math.floor(14.0 * 3.0))
    assert x0 == pytest.approx(bf.x(1958))


def test_zoom_range_is_linear_in_log_space():
    _proj()
    c = _log_chart()
    c.series(_GROWTH, dur=1.0)
    c.zoom((1e6, 1e12), at=1.0, dur=1.0)
    r = _Renderer(c._resolve(3.0))
    for t in (1.25, 1.5, 1.8):
        (lo, hi), tr = r.view(t)
        u = fk.ease_io(t - 1.0)
        assert tr[2] == pytest.approx(u)
        assert math.log10(lo) == pytest.approx(3 + (6 - 3) * u)
        assert math.log10(hi) == pytest.approx(12.0)
    (lo, hi), tr = r.view(2.5)
    assert tr is None and (lo, hi) == (1e6, 1e12)


def test_readout_box_covers_every_unit_in_range():
    """札の幅は、範囲に入る各単位の「8,888＋単位」も入る"""
    _proj()
    c = _log_chart(y_format=None)
    c.series(_GROWTH, dur=1.0, readout="{short}")
    w, h = c._tag_box()
    wide = c._text("8,888B", c._label_size, (255, 255, 255, 255), plate=True)
    assert w >= wide.w
    samples = fx_chart._unit_samples("{short}", [1e3, 1.75e11])
    assert "8,888K" in samples and "8,888B" in samples and "8,888T" not in samples
    assert fx_chart._unit_samples("{v}", [1e3, 1e9]) == []


def test_log_small_values_are_not_rounded_to_zero():
    """対数の軸の 1e-9〜1 の値: 目盛りの字・既定の札・{v} の札が 0 に丸まらない
    （0.001 未満は指数の表記、0.001〜1 は有効 3 桁以上）"""
    _proj()
    ticks = fx_chart._log_ticks(1e-9, 1.0, 300, 30)[0]
    assert [fx_chart._log_tick_text(t) for t in ticks] == ["1e-8", "1e-6", "1e-4", "0.01", "1"]
    c = _log_chart(y_format=None)
    c.series([(0, 1e-9), (1, 1e-5), (2, 1.0)], dur=1.0, readout=True)
    scene = c._resolve(2.0)
    pairs = [(t, s) for t, _sp, s in scene["yticks"][fx_chart._vkey(scene["base"])]]
    assert scene["base"] == (1e-9, 1.0) and len(pairs) >= 2
    for t, s in pairs:                                # 字を読み戻すと目盛りの値
        assert float(s.replace(",", "")) == pytest.approx(t, rel=1e-9), (t, s)
    vt = fx_chart._value_text
    assert vt(True, None, 0, 1.5e-4, True) == "1.5e-4"
    assert vt(True, None, 0, 1.5e-10, True) == "1.5e-10"
    assert vt(True, None, 0, 0.0015, True) == "0.00150"
    assert vt(True, None, 0, 0.123456, True) == "0.123"
    assert vt(True, None, 0, 1234.0, True) == "1,234"
    assert vt("{v}", None, 0, 1.5e-10, True) == "1.5e-10"
    assert vt(True, "{v}%", 0, 1.5e-4, True) == "0.00015%"
    assert vt("{ja}", None, 0, 1.5e-10, True) == "0.00000000015"
    # 札の幅は桁をまたぐ途中の値（指数の表記）も入る
    w, _h = c._tag_box()
    assert w >= c._text("8.88e-8", c._label_size, (255, 255, 255, 255), plate=True).w
    # 線形の軸の字は前のまま
    assert vt(True, None, 3, 1.5e-4) == "0.000"
    assert vt("{v}", None, 0, 1.5e-10) == "0"


def test_log_large_values_use_exponent_text():
    """対数の軸の 1〜1e38 の値: 1e15 以上の目盛りの字・既定の札は指数の表記で、字を読み戻すと
    10 の累乗に戻る（2^53 を超える float の整数を桁区切りで出さない）。1080p で build できる"""
    _proj(w=1920, h=1080)
    ticks = fx_chart._log_ticks(1.0, 1e38, 600, 30)[0]
    texts = [fx_chart._log_tick_text(t) for t in ticks]
    for t, s in zip(ticks, texts):
        assert float(s.replace(",", "")) == t, (t, s)
        if t >= 1e15:
            assert "e" in s and "," not in s, s
    assert fx_chart._log_tick_text(1e38) == "1e38"
    assert fx_chart._log_tick_text(1e14) == "100,000,000,000,000"
    vt = fx_chart._value_text
    assert vt(True, None, 0, 1.23e26, True) == "1.23e26"
    assert vt(True, None, 0, 9.99e14, True) == "999,000,000,000,000"
    # {ja}・{short}: 仮数が 1e15 以上は値ごと有効 3 桁の指数の表記
    assert fx_chart._short_text(1e38) == "1e38"
    assert fx_chart._short_text(1.2e26) == "120,000,000,000,000T"
    assert fx_chart._short_text(1.23e27) == "1.23e27"
    assert fx_chart._ja_text(1e38) == "1e38"
    assert fx_chart._ja_text(1e30) == "100,000,000,000,000京"
    assert fx_chart._ja_text(2.5e31) == "2.5e31"
    assert vt("{v}", None, 0, 1e15, True) == "1000000000000000"
    assert vt("{v:.3g}", None, 0, 1.234e20, True) == "1.23e+20"
    samples = fx_chart._unit_samples("{short}", [1.0, 1e38])
    assert "8.88e88" in samples
    # 1080p の既定の大きさで build でき、目盛りの字が 10 の累乗に戻る
    c = chart(size=(1920, 1080), y_scale="log", font=_BLOCK)
    c.series([(0, 1.0), (1, 1e15), (2, 1e26), (3, 1e38)], dur=1.0, readout=True)
    scene = c._resolve(2.0)
    pairs = [(t, s) for t, _sp, s in scene["yticks"][fx_chart._vkey(scene["base"])]]
    assert len(pairs) >= 3
    for t, s in pairs:
        assert float(s.replace(",", "")) == pytest.approx(t, rel=1e-12), (t, s)
        assert math.log10(t) == pytest.approx(round(math.log10(t)))
    assert c.build() is not None


def test_log_key_only_when_used():
    _proj()

    def src(**kw):
        _proj()
        c = chart(**_small(font=_BLOCK, **kw))
        c.series([(0, 1), (1, 20), (2, 300)], dur=1.0)
        return c.build().source, c._params(2.0)

    lin, p_lin = src()
    assert "y_scale" not in p_lin
    assert src(y_scale="linear")[0] == lin            # 既定と同じ書き方は同じ鍵
    log, p_log = src(y_scale="log")
    assert log != lin and p_log["y_scale"] == "log"


@pytest.mark.parametrize("mode", ["main", "background"])
def test_log_sequential_and_fresh_frames_match(mode):
    _proj()
    c = _log_chart(mode=mode)
    c.series(_GROWTH, kind="line", at=0.2, dur=2.0, readout=mode == "main" or None, glow=True)
    c.series([(1958, 5e3), (1990, 5e5), (2020, 2e9)], kind="step", at=0.4, dur=1.8,
             color="accent")
    c.rule(1e6, "1M" if mode == "main" else None)
    c.zoom((1e5, 1e12), at=1.4, dur=0.6)
    scene = c._resolve(3.5)
    seq = _Renderer(scene)
    idx = list(range(0, 100, 5))
    outs = [seq.frame(i / 30) for i in idx]
    for k, i in enumerate(idx):
        assert np.array_equal(outs[k], _Renderer(scene).frame(i / 30)), i


def _golden_log():
    _proj()
    c = _log_chart()
    c.series(_GROWTH, dur=2.0, readout=True, glow=True)
    c.rule(1e9, "1B")
    return c.build(), 1.4


def _golden_log_zoom():
    _proj()
    c = _log_chart()
    c.series(_GROWTH, kind="step", dur=1.0, readout=True)
    c.zoom((1e6, 1e12), at=1.2, dur=0.8)
    return c.build(), 1.6


@pytest.mark.parametrize("name,make", [("log", _golden_log), ("log_zoom", _golden_log_zoom)])
def test_golden_log(request, name, make):
    obj, t = make()
    ffp = fk.font_ref("test", _BLOCK).ffp
    assert_golden(request, "chart", name, _frame_at(obj, t), ver=_CHART_VER, font_ffp=ffp)
