# -*- coding: utf-8 -*-
"""pytest 共通設定

- `tests/layers/` はレイヤー定義ファイル（testNN_*.py）とテスト用プラグインの置き場であり、
  pytest のテストモジュールではないため収集対象から外す。
- スナップショットの再生成用のオプション `--snapshot-update` を提供する（tests/snapshots の
  *.json・parallel/*.json（並列レンダの控え）・api_surface.txt（公開 API の表面）。読むのは
  tests/test_snapshot.py・test_parallel_cmds.py・test_api_surface.py）。
- 図解アニメの金型（tests/golden/）の作り直し用オプション `--golden-update` を提供する
  （tests/framekit_golden.py）。
- 実 FFmpeg レンダ（重い）は既定で**収集から外す**。`--realrender`（選抜）/
  `--realrender-all`（全件）/ 環境変数 `SCRIPTVEDIT_REALRENDER` で有効化する
  （tests/test_real_render.py）。skip ではなく deselect にしているのは、
  CI の「想定外 skip 検知」を大量の常設 skip で薄めないため。
- 図の画素の控え `--figure-hash=<path>`（_FigureHashRecorder）。指定したときだけ
  framekit.draw_frame を包み、テスト（nodeid）ごとに描いたコマの sha256 を JSON へ書く。
  金型（tests/golden）は閾値つきで、フォントの違う環境では skip するので、図に触れる段の
  前後で同じ PC の JSON を比べて「画素が1つも変わっていない」ことを確かめる
  （JSON はリポジトリの外へ書く。tests/test_fx_*.py の展開はシェルに任せるので、
  展開しない PowerShell・cmd では Git Bash などで走らせる）:

      pytest tests/test_framekit.py tests/test_fx_*.py --figure-hash=<リポジトリの外>/before.json
      （段を入れてから）
      pytest tests/test_framekit.py tests/test_fx_*.py --figure-hash=<リポジトリの外>/after.json

  テストの失敗・収集の失敗（ファイルが見つからない等）・記録が0件のときは JSON を書かずに
  （同じパスの古い JSON は消す）終了コードを0以外にする。空の JSON どうしが一致して
  「画素が同じ」に見えるのを防ぐため。
"""
import functools
import hashlib
import json
import os

import pytest

# リポジトリ直下（pytest_configure がここへ chdir する）
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# レイヤー定義（DSLスクリプト）は pytest のテストではない
collect_ignore = ["layers"]


def pytest_addoption(parser):
    parser.addoption(
        "--snapshot-update", action="store_true", default=False,
        help="スナップショット（tests/snapshots の *.json・parallel/*.json・"
             "api_surface.txt）を現在の出力で再生成する（test_snapshot.py・"
             "test_parallel_cmds.py・test_api_surface.py。差分を目で見てから）")
    parser.addoption(
        "--realrender", action="store_true", default=False,
        help="実FFmpegレンダの選抜（dry_runで踏めない経路）を実行する")
    parser.addoption(
        "--realrender-all", action="store_true", default=False,
        help="実FFmpegレンダを全プロジェクトで実行する（非常に重い）")
    parser.addoption(
        "--golden-update", action="store_true", default=False,
        help="図解アニメの金型(tests/golden/<kind>/*.png と .json)を現在の描画で作り直す"
             "（tests/framekit_golden.py の assert_golden。版定数が金型と同じまま絵が"
             "変わったものは書き換えずに失敗させる）")
    parser.addoption(
        "--figure-hash", default=None, metavar="PATH",
        help="図の画素の控え: framekit.draw_frame が描いたコマの sha256（配列の形と"
             "バイト）を、テスト（nodeid）ごとに呼んだ順に集めて PATH の JSON へ書く"
             "（PATH はリポジトリの外の .json。同じ PC で段の前後の JSON を比べる。"
             "失敗・記録0件のときは書かずに終了コードを0以外にする）")


def _real_render_mode(config):
    """"off" / "selection" / "all" を決める（オプション優先、次に環境変数）"""
    if config.getoption("--realrender-all"):
        return "all"
    if config.getoption("--realrender"):
        return "selection"
    env = os.environ.get("SCRIPTVEDIT_REALRENDER", "").strip().lower()
    if env in ("all", "full"):
        return "all"
    if env in ("1", "true", "yes", "on", "selection"):
        return "selection"
    return "off"


def _figure_hash_path(config):
    """--figure-hash の値を絶対パスにして検査する（指定が無ければ None）

    相対パスは chdir の前の起動したディレクトリで解く。.json 以外と、リポジトリの中の
    パスは受けない（`--figure-hash tests/test_framekit.py …` と = を落とすと、次の
    テストファイルが値になり、セッションの終わりに JSON で上書きされるため。
    比べるための使い捨ての JSON をリポジトリへ置かないためでもある）。
    """
    raw = config.getoption("--figure-hash")
    if not raw:
        return None
    path = os.path.abspath(raw)
    if not path.lower().endswith(".json"):
        raise pytest.UsageError(
            f"--figure-hash には書き出す .json のパスを渡してください: {raw}"
            "（= を付けずに書くと、次の引数が値になります）")
    root = os.path.normcase(_ROOT)
    try:
        inside = os.path.commonpath([os.path.normcase(path), root]) == root
    except ValueError:              # Windows で別のドライブ
        inside = False
    if inside:
        raise pytest.UsageError(
            f"--figure-hash の JSON はリポジトリの外へ書いてください（一時フォルダなど）: {raw}")
    return path


class _FigureHashRecorder:
    """--figure-hash: framekit.draw_frame を包み、描いたコマの sha256 をテストごとに集める。

    記録は {nodeid: ["<コマ番号>:<sha256>", …]}（呼んだ順）。sha256 は配列の形と dtype と
    バイト列から取る（draw_frame は uint8 の HxWx4 を返す）。テストの外（収集中の
    モジュールの本体など）で描いたコマは "<収集>" に入れる。セッションの終わりに、キーを
    並べ替えた JSON を書く（一時ファイルから os.replace）。
    テストの失敗・収集の失敗・記録が0件のときは書かずに、同じパスの古い JSON を消し、
    終了コードを0以外にする（比べたときに古い結果や空どうしの一致を取り違えないように）。
    """

    def __init__(self, path):
        self.path = path
        self.records = {}
        self.current = None
        self.message = None

    def install(self):
        """framekit.draw_frame を差し替える（テストのモジュールを収集する前に呼ぶ）。

        テストは fk.draw_frame（呼ぶときに属性を引く）でも
        from scriptvedit.framekit import draw_frame（import したときに名前を束縛する）でも
        書けるので、どちらでも包んだ関数に届くよう、収集より前に差し替える。
        """
        import scriptvedit.framekit as fk

        original = fk.draw_frame

        @functools.wraps(original)
        def draw_frame(obj, i):
            img = original(obj, i)
            import numpy as np
            arr = np.ascontiguousarray(img)
            h = hashlib.sha256()
            h.update(f"{tuple(int(n) for n in arr.shape)}|{arr.dtype.str}|".encode("ascii"))
            h.update(arr.tobytes())
            key = self.current if self.current is not None else "<収集>"
            self.records.setdefault(key, []).append(f"{int(i)}:{h.hexdigest()}")
            return img

        fk.draw_frame = draw_frame

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_protocol(self, item, nextitem):
        # setup（fixture の中で描くコマ）・call・teardown をそのテストの記録にする
        self.current = item.nodeid
        yield
        self.current = None

    def pytest_sessionfinish(self, session, exitstatus):
        problem = None
        if int(exitstatus) != 0:
            problem = (f"テストが通らずに終わりました（終了コード {int(exitstatus)}。失敗・"
                       f"収集の失敗・中断）")
        elif not self.records:
            problem = ("描いたコマが1つも記録されませんでした（図のテストが選ばれていないか、"
                       "全部 skip された）")
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
        if problem is not None:
            try:
                os.remove(self.path)        # 古い結果を今回の結果と取り違えないように
            except FileNotFoundError:
                pass
            self.message = f"--figure-hash: {problem}。{self.path} は書きません"
            return
        data = {key: self.records[key] for key in sorted(self.records)}
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = f"{self.path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
        os.replace(tmp, self.path)
        frames = sum(len(v) for v in self.records.values())
        self.message = (f"--figure-hash: {len(self.records)} 件のテストの {frames} コマを "
                        f"{self.path} へ書きました")

    def pytest_terminal_summary(self, terminalreporter):
        if self.message:
            terminalreporter.write_line(self.message)


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "realrender: 実FFmpegレンダを伴う重いテスト（既定では収集しない）")
    config._realrender_mode = _real_render_mode(config)
    # --figure-hash の相対パスは、chdir の前に起動したディレクトリで解く
    figure_hash = _figure_hash_path(config)
    # 実行ディレクトリに依存せず、キャッシュ(__cache__)はリポジトリルートに置く
    os.chdir(_ROOT)
    if figure_hash:
        # scriptvedit の import（cwd の plugins/ の自動読込を含む）は chdir の後で行う
        recorder = _FigureHashRecorder(figure_hash)
        recorder.install()
        config.pluginmanager.register(recorder, "figure_hash_recorder")


def pytest_collection_modifyitems(config, items):
    """実レンダテストのうち、今回のモードで対象外のものを deselect する"""
    mode = getattr(config, "_realrender_mode", "off")
    if mode == "all":
        return
    try:
        from projects import REAL_RENDER_SELECTION
    except ImportError:            # tests/ が sys.path に無い異例のケース
        REAL_RENDER_SELECTION = []
    keep, drop = [], []
    for item in items:
        if item.get_closest_marker("realrender") is None:
            keep.append(item)
        elif mode == "selection" and any(
                f"[{name}]" in item.name for name in REAL_RENDER_SELECTION):
            keep.append(item)
        else:
            drop.append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = keep
