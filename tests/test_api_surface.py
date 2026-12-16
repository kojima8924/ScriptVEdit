# -*- coding: utf-8 -*-
"""公開 API の表面（describe の名前とシグネチャ）の控えと、組み立て役のメソッドの掲載

tests/snapshots/api_surface.txt は describe() から作る。1行 = 「kind<TAB>名前<TAB>シグネチャ」で、
名前順（同じ名前は kind・シグネチャの順）。メソッドは kind を method にして、名前を
「持ち主.メソッド名」にして並べる:
  - 組み立て役を返すファクトリ（manifest_data._BUILDER_CLASSES）の項の methods
    … 「factory 名.メソッド名」（annotate.box）
  - クラスの項（objects）の methods … 「クラス名.メソッド名」（Group.time・Pause.until）
**kwargs で受ける引数（シグネチャに出ず、describe の params にだけあるもの。値は
manifest_data の補助テーブル）は、kind を kwarg、名前を「項の名前.引数名」、3列目を
「引数名=既定値」にして並べる（morph_to.at・Project.configure.width）。
引数の名前・並び・既定値を変えるとここの差分に出る（利用側の直しが要る変更は
CHANGES.md の表にも足す）。

    pytest tests/test_api_surface.py                    # 検証
    pytest tests/test_api_surface.py --snapshot-update  # 作り直し（差分を目で見てから）

入れないもの:
  - plugins … 登録済みのプラグイン（plugins/ の自動読込・テストが登録したもの）で変わる
  - クラスの項の methods のうち、次のもの（_class_method_rows）:
      - scriptvedit で定義していないもの … 例外クラスが組み込みの BaseException から継ぐ
        with_traceback・3.11 からの add_note は Python の版で変わる（CI は 3.10 と 3.13）
      - 同じ名前の行がほかの項にあるもの … Object・Project のメソッドは object_methods・
        project_methods の項に、Expr のチェーンメソッドは expr の項に「Expr.smooth」の
        名前で入る
      - 項のある基底クラスから継いだもの … Const・Var が Expr から継ぐメソッドは、Expr の
        行だけにする（Const・Var が自分で定義した eval_at・to_ffmpeg は入る）
"""
import ast
import difflib
import inspect
import os
import warnings

import pytest

import scriptvedit as sv
from scriptvedit import asset, describe
from scriptvedit.manifest import _manifest_builder_class
from scriptvedit.manifest_data import _BUILDER_CLASSES, _MANIFEST_ENTRY_SECTIONS

from test_snapshot import _snapshot_update_requested

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS_DIR)
SURFACE_PATH = os.path.join(TESTS_DIR, "snapshots", "api_surface.txt")
PKG_DIR = os.path.join(ROOT, "src", "scriptvedit")

_SURFACE_SECTIONS = tuple(s for s in _MANIFEST_ENTRY_SECTIONS if s != "plugins")


def _method_owner(cls, method_name):
    """メソッドを定義したクラス（MRO で最初にその名前を持つもの）"""
    for klass in inspect.getmro(cls):
        if method_name in vars(klass):
            return klass
    return None


def _class_method_rows(m):
    """クラスの項（objects）の methods を「クラス名.メソッド名」の行にする

    入れないもの（理由はこのモジュールの docstring）: scriptvedit で定義していないもの・
    同じ名前の行がほかの項にあるもの・項のある基底クラスから継いだもの。
    """
    listed = {e["name"] for s in _SURFACE_SECTIONS if s != "objects" for e in m[s]}
    classes = {e["name"]: getattr(sv, e["name"]) for e in m["objects"]}
    entry_classes = set(classes.values())
    rows = []
    for entry in m["objects"]:
        cls = classes[entry["name"]]
        for meth in entry.get("methods", []):
            name = f"{entry['name']}.{meth['name']}"
            owner = _method_owner(cls, meth["name"])
            if owner is None or owner.__module__.split(".")[0] != "scriptvedit":
                continue
            if name in listed:
                continue
            if owner is not cls and owner in entry_classes:
                continue
            rows.append((name, "method", meth["signature"]))
    return rows


def _entry_callable(name):
    """describe の項の名前（morph_to・Project.configure）から、その callable を引く"""
    obj = sv
    for part in name.split("."):
        obj = getattr(obj, part)
    return obj


def _kwarg_rows(m):
    """**kwargs で受ける引数を「項の名前.引数名」の行にする（morph_to の at など）

    シグネチャに **kwargs があり、describe の params にシグネチャに無い名前があるものだけ。
    その名前と既定値は manifest_data の補助テーブル（_MANIFEST_PARAM_META）が正なので、
    改名したら補助テーブルも直す（直さないと、ここの差分にも describe にも出ない）。
    """
    rows = []
    for section in _SURFACE_SECTIONS:
        for entry in m[section]:
            if "**" not in entry["signature"] or not entry.get("params"):
                continue
            named = set(inspect.signature(_entry_callable(entry["name"])).parameters)
            for pname, meta in entry["params"].items():
                if pname in named:
                    continue
                sig = pname if meta.get("required") else f"{pname}={meta.get('default')!r}"
                rows.append((f"{entry['name']}.{pname}", "kwarg", sig))
    return rows


def api_surface_lines(manifest=None):
    """describe から api_surface.txt の行（改行なし）を名前順に作る"""
    m = manifest if manifest is not None else describe()
    rows = []
    for section in _SURFACE_SECTIONS:
        for entry in m[section]:
            rows.append((entry["name"], entry["kind"], entry["signature"]))
            if section == "factories":
                for meth in entry.get("methods", []):
                    rows.append((f"{entry['name']}.{meth['name']}", "method",
                                 meth["signature"]))
    rows.extend(_class_method_rows(m))
    rows.extend(_kwarg_rows(m))
    rows.sort()
    return [f"{kind}\t{name}\t{sig}" for name, kind, sig in rows]


def _load_surface():
    if not os.path.exists(SURFACE_PATH):
        return None
    with open(SURFACE_PATH, encoding="utf-8") as f:
        return f.read().splitlines()


def _save_surface(lines):
    os.makedirs(os.path.dirname(SURFACE_PATH), exist_ok=True)
    with open(SURFACE_PATH, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("\n".join(lines) + "\n")


def test_api_surface_matches_snapshot(request):
    """describe の名前とシグネチャが tests/snapshots/api_surface.txt と一致すること"""
    lines = api_surface_lines()
    assert len(lines) == len(set(lines)), "api_surface に同じ行が2つあります"
    if _snapshot_update_requested(request):
        _save_surface(lines)
        pytest.skip("api_surface: スナップショットを再生成しました")
    expected = _load_surface()
    assert expected is not None, (
        "tests/snapshots/api_surface.txt がありません。"
        "`pytest tests/test_api_surface.py --snapshot-update` で作ってください")
    if lines != expected:
        diff = "\n".join(difflib.unified_diff(
            expected, lines, "api_surface.txt", "describe()", lineterm="", n=0))
        pytest.fail("公開 API の表面が tests/snapshots/api_surface.txt と違います"
                    "（意図した変更なら --snapshot-update で作り直す）:\n" + diff[:4000])


def test_api_surface_lines_are_sorted_by_name():
    """行は名前順・タブ区切りの3列で、plugins の項は入らず、メソッドの行の名前が重ならないこと

    describe の項どうしは名前が重なりうる（Effect の repeat と Expr の repeat）ので、
    重なりを調べるのはメソッドの行（ほかの項と同じ名前なら入れない約束）だけ。
    """
    lines = api_surface_lines()
    rows = [line.split("\t") for line in lines]
    assert all(len(r) == 3 for r in rows), "3列でない行があります"
    names = [r[1] for r in rows]
    assert names == sorted(names)
    plugin_names = {e["name"] for e in describe()["plugins"]}
    assert not plugin_names & set(names), "plugins の項が入っています"
    assert any(r[0] == "method" and r[1] == "annotate.box" for r in rows)
    method_names = [r[1] for r in rows if r[0] == "method"]
    other_names = {r[1] for r in rows if r[0] != "method"}
    assert len(method_names) == len(set(method_names)), "同じ名前のメソッドの行が2つあります"
    assert not set(method_names) & other_names, (
        f"ほかの項と同じ名前のメソッドの行があります: {sorted(set(method_names) & other_names)}")
    kwarg_names = [r[1] for r in rows if r[0] == "kwarg"]
    assert len(kwarg_names) == len(set(kwarg_names)), "同じ名前の kwarg の行が2つあります"


def test_kwarg_params_are_in_surface():
    """**kwargs で受ける引数（morph_to の at など）が kwarg の行に入ること

    終端 Effect の at・dur のように、シグネチャに出ない引数の名前を変えたときも
    api_surface の差分に出るようにする。シグネチャに出る引数は入れない。
    """
    rows = {r[1]: r for r in (line.split("\t") for line in api_surface_lines())}
    for name in ("morph_to.at", "morph_to.dur", "explode_to.at",
                 "assemble_from.dur", "Project.configure.width"):
        assert rows.get(name, [None])[0] == "kwarg", f"{name} が kwarg の行にありません"
    assert rows["morph_to.at"][2] == "at=0"
    # Effect.params のキーの名前（delay / duration）は書く名前ではないので載らない
    assert "morph_to.delay" not in rows and "explode_to.duration" not in rows
    # シグネチャに出る引数（fly_to の at・morph_to の blend）は kwarg の行にしない
    assert "fly_to.at" not in rows and "morph_to.blend" not in rows


def test_class_methods_are_in_surface():
    """クラスの項のメソッド（Group.time など）が入り、入れないもの（docstring）は入らないこと

    Group.time の name・until の offset（base M3 で消した）のように、クラスのメソッドの引数を変えたときにも
    api_surface の差分に出るようにする。
    """
    kinds = {r[1]: r[0] for r in (line.split("\t") for line in api_surface_lines())}
    for name in ("Group.time", "Group.until", "Group.show", "Group.stack",
                 "Pause.time", "Pause.until", "AudioView.time", "VideoView.until",
                 "Expr.eval_at", "Const.to_ffmpeg"):
        assert kinds.get(name) == "method", f"{name} が method の行にありません"
    # 組み込みの BaseException から継ぐもの（Python の版で変わる）
    assert "FFmpegError.with_traceback" not in kinds
    assert "PluginError.add_note" not in kinds
    # ほかの項と同じ名前（object_methods・project_methods・expr の行だけにする）
    assert kinds["Object.time"] == "object_method"
    assert kinds["Project.render"] == "project_method"
    assert kinds["Expr.smooth"] == "expr"
    # 項のある基底（Expr）から継いだもの
    assert "Const.smooth" not in kinds and "Var.smooth" not in kinds


def _public_methods(cls):
    return sorted(name for name, _m in inspect.getmembers(cls, predicate=inspect.isroutine)
                  if not name.startswith("_"))


def test_builder_methods_are_all_listed():
    """組み立て役のクラスの公開メソッドが、全部 factory の項の methods に載ること"""
    factories = {e["name"]: e for e in describe()["factories"]}
    for fname in sorted(_BUILDER_CLASSES):
        assert fname in factories, f"{fname} が describe の factories にありません"
        cls = _manifest_builder_class(fname)
        methods = factories[fname].get("methods")
        assert methods, f"{fname}: methods がありません"
        assert [m["name"] for m in methods] == _public_methods(cls), (
            f"{fname}: methods と {cls.__name__} の公開メソッドが食い違っています")
        for m in methods:
            fn = getattr(cls, m["name"])
            assert m["signature"] == m["name"] + str(inspect.signature(fn))
            doc = inspect.getdoc(fn) or ""
            assert m["summary"] and m["summary"] == doc.strip().split("\n")[0].strip(), (
                f"{fname}.{m['name']}: summary は docstring の1行目（空にしない）")
            assert set(m) == {"name", "signature", "summary"}
    # 組み立て役でないファクトリには methods を付けない
    extra = sorted(n for n, e in factories.items() if "methods" in e and n not in _BUILDER_CLASSES)
    assert not extra, f"_BUILDER_CLASSES に無いのに methods が付いた: {extra}"


def _classes_with_public_build():
    """src/scriptvedit の中で、公開の build() を持つ公開クラス（「モジュール.クラス名」）"""
    found = set()
    for root, dirs, files in os.walk(PKG_DIR):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in files:
            if not fn.endswith(".py"):
                continue
            path = os.path.join(root, fn)
            rel = os.path.relpath(path, PKG_DIR)[:-3].replace(os.sep, ".")
            module = "scriptvedit" if rel == "__init__" else (
                "scriptvedit." + rel.removesuffix(".__init__"))
            with open(path, encoding="utf-8") as f:
                source = f.read()
            with warnings.catch_warnings():
                # docstring の無効なエスケープの警告（構文の検査はこのテストの役ではない）
                warnings.simplefilter("ignore", DeprecationWarning)
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(source, filename=path)
            for node in tree.body:
                if (isinstance(node, ast.ClassDef) and not node.name.startswith("_")
                        and any(isinstance(b, ast.FunctionDef) and b.name == "build"
                                for b in node.body)):
                    found.add(f"{module}.{node.name}")
    return found


def test_every_builder_class_is_registered():
    """公開の build() を持つクラスは、どれも _BUILDER_CLASSES に登録されていること"""
    found = _classes_with_public_build()
    assert found, "build() を持つクラスが1つも見つかりません（走査の誤り）"
    missing = sorted(found - set(_BUILDER_CLASSES.values()))
    assert not missing, (
        f"build() を持つのに manifest_data._BUILDER_CLASSES に無いクラス: {missing}"
        "（返すファクトリの名前で登録すると describe にメソッドが載る）")
    stale = sorted(set(_BUILDER_CLASSES.values()) - found)
    assert not stale, f"_BUILDER_CLASSES に build() を持たないクラスがあります: {stale}"


# 組み立て役を返すファクトリの最小の呼び方（_BUILDER_CLASSES と同じ鍵を持つこと）
_FACTORY_CALLS = {
    "annotate": lambda: sv.annotate(asset("images/shape_badge.png"), size=(320, 180)),
    "chart": lambda: sv.chart(),
    "flow_graph": lambda: sv.flow_graph({"a": {}, "b": {}}, [("a", "b")], layout="layered"),
    "flow_tree": lambda: sv.flow_tree([1, 3]),
    "geomap": lambda: sv.geomap(((35.0, 135.0), 2000), size=(320, 180), basemap=False),
    "glint": lambda: sv.glint(asset("images/shape_badge.png")),
    "globe": lambda: sv.globe(),
    "slots": lambda: sv.slots(),
    "timeline": lambda: sv.timeline(0, 10),
}


def test_builder_factories_return_registered_class():
    """_BUILDER_CLASSES の各ファクトリが、登録したクラスの組み立て役を返すこと"""
    pytest.importorskip("numpy", reason="numpy が無い環境")
    pytest.importorskip("cv2", reason="numpy・opencv が無い環境")
    pytest.importorskip("PIL", reason="Pillow が無い環境")
    assert set(_FACTORY_CALLS) == set(_BUILDER_CLASSES), (
        "_FACTORY_CALLS に、登録したファクトリの最小の呼び方を足してください")
    for fname, call in sorted(_FACTORY_CALLS.items()):
        cls = _manifest_builder_class(fname)
        got = call()
        assert isinstance(got, cls), f"{fname}() が {cls.__name__} を返しません: {type(got)}"
