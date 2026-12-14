# -*- coding: utf-8 -*-
"""scripts/check_import_cycles.py の葉の検査（_LEAF_MODULES: context・warn・regex_vm）

CI は `python scripts/check_import_cycles.py` を本物のパッケージに当てるだけなので、
「いまの葉がきれい」ことしか分からない。ここでは小さな偽のパッケージを作り、葉に足した
import（絶対・相対・関数の中・パッケージ本体）を検査が実際に落とすことを確かめる。
"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_checker():
    """パス指定で読み込む（scripts/ はパッケージではない）"""
    path = os.path.join(ROOT, "scripts", "check_import_cycles.py")
    spec = importlib.util.spec_from_file_location("check_import_cycles", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_leaf_modules_of_the_package_import_nothing():
    """本物のパッケージの葉は scriptvedit 内を1つも import していないこと"""
    checker = _load_checker()
    assert checker._LEAF_MODULES == (
        "scriptvedit.context", "scriptvedit.warn", "scriptvedit.regex_vm")
    assert checker.leaf_violations() == {}


def test_leaf_check_catches_added_imports(tmp_path):
    """葉に足した import（相対・関数の中・パッケージ本体を含む）を違反として返すこと"""
    checker = _load_checker()
    pkg = tmp_path / "scriptvedit"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "state.py").write_text("X = 1\n", encoding="utf-8")
    (pkg / "context.py").write_text("import os\n", encoding="utf-8")
    (pkg / "warn.py").write_text(
        "def _probe():\n    from . import state\n    return state\n", encoding="utf-8")
    (pkg / "regex_vm.py").write_text(
        "from scriptvedit.state import X\n", encoding="utf-8")
    assert checker.leaf_violations(str(pkg)) == {
        "scriptvedit.warn": ["scriptvedit", "scriptvedit.state"],
        "scriptvedit.regex_vm": ["scriptvedit.state"],
    }
    # 葉のファイルが無いことも違反（名前を変えたのに検査が空振りし続けないように）
    (pkg / "context.py").unlink()
    assert checker.leaf_violations(str(pkg))["scriptvedit.context"] == [
        "（モジュールが見つからない）"]
