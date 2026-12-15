# -*- coding: utf-8 -*-
"""Object._bare() と Object._init_fields() の回帰テスト（refactor M1）

__init__ を通さずに作る Object（text 系・キャッシュ再生レイヤー・チェックポイントと
compute のフィルタを組む一時 Object）は、以前は各所で属性を手で置いていた。__init__ が
足した属性を1か所でも書き漏らすと、呼び出し側の getattr の既定に救われて長く潜伏し、
直接の属性アクセスを1行足した瞬間にその経路だけ AttributeError になる。
今は Object._bare() だけが Object.__new__ を呼び、属性の初期値は _init_fields() の
1か所に書く。ここではその約束を見張る:

  (a) vars(Object._bare(...)) と vars(Object(画像)) の属性の名前の集合が同じ
      （__init__ に直接属性を足して _init_fields に足し忘れると落ちる）
  (b) src の中で __new__ を参照するのは Object._bare の中だけ（ソースの走査。
      Object 以外のクラスが自分の __new__ の中で呼ぶ super().__new__、つまり
      expr.py の str / float の派生は除く）
  (c) has_video / has_audio は keyword 専用で既定値が無い（省くと TypeError）
  (d) _bare は Project に登録しない。可変の初期値は Object ごとに新しく作る
  (e) チェックポイントと compute のコマンドを組む一時 Object も (a) と同じ属性を持つ
"""
import ast
import inspect
import os
import warnings

import pytest

import scriptvedit as sv
from scriptvedit import checkpoint as checkpoint_mod
from scriptvedit import objects as objects_mod
from scriptvedit.context import _exec_stack, activate, current_project
from scriptvedit.objects import Object

_SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "src", "scriptvedit")

# _bare が引数から置く属性（_init_fields が置かないもの）
_BARE_ARGS = {"source", "media_type", "_has_video", "_has_audio"}

# __init__ が作ったときの文脈・行・種類から置き直す属性（Object._stamp_context。名札。base M2）。
# _bare の一時 Object は _init_fields の既定のまま（名札の行を持たない）
_STAMPED = {"_scope", "_scene", "_info", "_site", "_kind"}


@pytest.fixture(autouse=True)
def _restore_project_globals():
    """各テスト後に Project の暗黙登録先と実行スタックを戻す"""
    old_current = current_project()
    old_stack = list(_exec_stack)
    activate(None)
    _exec_stack[:] = []
    try:
        yield
    finally:
        activate(old_current)
        _exec_stack[:] = old_stack


def _image():
    return sv.asset("images/shape_badge.png")


def _bare_image():
    return Object._bare(_image(), "image", has_video=True, has_audio=False)


# --- (a) 属性の名前と初期値 --------------------------------------------------------

def test_bare_has_the_same_attribute_names_as_init():
    """vars(Object._bare(...)) と vars(Object(画像)) の属性の名前の集合が同じ"""
    reference = Object(_image())   # Project が無いので登録されない
    assert set(vars(_bare_image())) == set(vars(reference))
    assert _BARE_ARGS <= set(vars(reference))


@pytest.mark.parametrize("make", [
    lambda: Object("clip.mp4"),
    lambda: Object("voice.wav"),
    lambda: Object("scene.html", duration=1.5, size=(320, 180)),
], ids=["video", "audio", "web"])
def test_init_sets_the_same_attribute_names_for_every_media_type(make):
    """どの素材の種類でも __init__ が置く属性の名前は同じ（_bare と比べる相手が1つで済む）"""
    assert set(vars(make())) == set(vars(_bare_image()))


def test_bare_sets_the_init_values_and_the_given_arguments():
    """_init_fields の値は __init__ と同じ。source・media_type・has_video・has_audio は渡した値。

    __init__ が文脈から置き直す名札の属性（_STAMPED）は、_bare では _init_fields の既定のまま。
    """
    reference = vars(Object(_image()))
    bare = Object._bare("text://x", "text", has_video=None, has_audio=None)
    for name, value in vars(bare).items():
        if name not in _BARE_ARGS | _STAMPED:
            assert value == reference[name], name
    assert (bare._scope, bare._scene, bare._info, bare._site, bare._kind) == ((), None, {}, None, None)
    assert reference["_kind"] == "image" and reference["_site"].startswith("test_object_bare.py:")
    assert (bare.source, bare.media_type) == ("text://x", "text")
    assert (bare._has_video, bare._has_audio) == (None, None)
    # None は未判定の印: has_video は True 扱い（has_audio は読むと probe する）
    assert bare.has_video is True


# --- (b) __new__ を呼ぶのは _bare の中だけ ------------------------------------------

def _new_references(root):
    """root の下の .py の `X.__new__` を (ファイル, 行, 囲むクラス・関数の名前, X) で返す"""
    found = []

    def walk(node, scope, rel):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                walk(child, scope + [child.name], rel)
                continue
            if isinstance(child, ast.Attribute) and child.attr == "__new__":
                found.append((rel, child.lineno, ".".join(scope),
                              ast.unparse(child.value)))
            walk(child, scope, rel)

    for dirpath, _dirs, files in os.walk(root):
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = os.path.join(dirpath, name)
            with open(path, encoding="utf-8") as f:
                source = f.read()
            # 走査に関係のない文字列のエスケープの警告（3.12 からは SyntaxWarning）を出さない
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(source, filename=path)
            walk(tree, [], os.path.relpath(path, root).replace(os.sep, "/"))
    return found


def _split_new_references(refs):
    """(Object._bare の中, 許されない所) に分ける。

    許すのは Object._bare の中と、Object 以外のクラスが自分の __new__ の中で呼ぶ
    super().__new__（expr.py の str / float の派生）だけ。
    """
    in_bare = [r for r in refs if r[0] == "objects.py" and r[2] == "Object._bare"]
    others = [r for r in refs if r not in in_bare
              and not (r[3] == "super()" and r[2].endswith(".__new__")
                       and not r[2].startswith("Object."))]
    return in_bare, others


def test_new_reference_scan_catches_hand_built_objects(tmp_path):
    """走査は Object.__new__・cls.__new__・object.__new__(Object) の手組みを拾う"""
    (tmp_path / "objects.py").write_text(
        "class Object:\n"
        "    @classmethod\n"
        "    def _bare(cls, source):\n"
        "        return Object.__new__(cls)\n"
        "    def _copy(self):\n"
        "        return type(self).__new__(type(self))\n"
        "    @classmethod\n"
        "    def _other(cls):\n"
        "        return cls.__new__(cls)\n", encoding="utf-8")
    (tmp_path / "text.py").write_text(
        "def _new_text_object(spec):\n"
        "    obj = Object.__new__(Object)\n"
        "    return obj\n"
        "MAKE = object.__new__\n", encoding="utf-8")
    (tmp_path / "expr.py").write_text(
        "class _UStr(str):\n"
        "    def __new__(cls, u):\n"
        "        return super().__new__(cls, u)\n", encoding="utf-8")
    in_bare, others = _split_new_references(_new_references(str(tmp_path)))
    assert [r[:3] for r in in_bare] == [("objects.py", 4, "Object._bare")]
    assert sorted(r[:3] for r in others) == [
        ("objects.py", 6, "Object._copy"),
        ("objects.py", 9, "Object._other"),
        ("text.py", 2, "_new_text_object"),
        ("text.py", 4, ""),
    ]


def test_object_new_is_called_only_in_bare():
    """src の中で __new__ を参照するのは Object._bare の中だけ

    例外は Object 以外のクラスが自分の __new__ の中で呼ぶ super().__new__
    （expr.py の str / float の派生）。Object.__new__・cls.__new__・
    object.__new__(Object) などで Object を手組みする箇所を足すと落ちる。
    """
    refs = _new_references(_SRC)
    in_bare, others = _split_new_references(refs)
    assert len(in_bare) == 1, refs   # 走査が空振りしていない
    assert others == [], (
        "Object を __init__ を通さずに作るときは Object._bare() を使う"
        f"（__new__ を直接呼ばない）: {others}")


# --- (c) has_video / has_audio は必須の keyword ---------------------------------------

def test_bare_requires_has_video_and_has_audio_keywords():
    """has_video / has_audio を省くと TypeError（位置でも渡せない）"""
    src = _image()
    with pytest.raises(TypeError):
        Object._bare(src, "image")
    with pytest.raises(TypeError):
        Object._bare(src, "image", has_video=True)
    with pytest.raises(TypeError):
        Object._bare(src, "image", has_audio=False)
    with pytest.raises(TypeError):
        Object._bare(src, "image", True, False)
    params = inspect.signature(Object._bare).parameters
    for name in ("has_video", "has_audio"):
        assert params[name].kind is inspect.Parameter.KEYWORD_ONLY, name
        assert params[name].default is inspect.Parameter.empty, name


# --- (d) 登録しない・可変の値を共有しない -------------------------------------------

def test_bare_does_not_register_and_does_not_share_mutable_fields():
    """_bare は現在の Project に登録しない。list・dict の初期値は Object ごとに新しく作る"""
    p = sv.Project()
    assert current_project() is p
    a = _bare_image()
    b = _bare_image()
    assert p.objects == []
    reference = Object(_image())   # __init__ は登録する（比べる相手が正しいことの確かめ）
    assert len(p.objects) == 1 and p.objects[0] is reference
    mutable = [name for name, value in vars(reference).items()
               if isinstance(value, (list, dict))]
    assert "transforms" in mutable and "_web_data" in mutable
    for name in mutable:
        assert getattr(a, name) is not getattr(b, name), name
        assert getattr(a, name) is not getattr(reference, name), name


# --- (e) チェックポイントと compute の一時 Object -------------------------------------

def test_checkpoint_and_compute_temp_objects_are_bare(monkeypatch):
    """フィルタを組む一時 Object（4か所）も __init__ と同じ属性を持ち、登録されない"""
    p = sv.Project()
    p.configure(width=320, height=180, fps=30)
    seen = []

    def spy(obj):
        seen.append(obj)
        return []

    monkeypatch.setattr(checkpoint_mod, "_build_transform_filters", spy)
    monkeypatch.setattr(objects_mod, "_build_transform_filters", spy)
    src = _image()
    transforms = [sv.resize(sx=0.5, sy=0.5)]
    checkpoint_mod._build_checkpoint_image_cmd(src, transforms, "out.png")
    checkpoint_mod._build_checkpoint_video_cmd(
        src, "image", transforms, [], "out.mkv", 1.0, 30)
    obj = Object(src)
    obj.transforms = list(transforms)
    obj._build_compute_image_cmd("out.png")
    obj._build_compute_video_cmd("out.mkv", 1.0)

    names = set(vars(_bare_image()))
    assert len(seen) == 4
    for temp in seen:
        assert type(temp) is Object
        assert set(vars(temp)) == names
        assert temp.source == src
        assert temp.transforms == transforms and temp.transforms is not transforms
        assert all(o is not temp for o in p.objects)
    assert seen[2].transforms is not obj.transforms
    # 動画のコマンドの一時 Object は渡した media_type を持つ（_get_base_dimensions が読む）
    assert seen[1].media_type == "image" and seen[3].media_type == obj.media_type
