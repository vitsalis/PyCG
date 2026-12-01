import importlib.util
from pathlib import Path
from textwrap import dedent

import pytest

EVALUATION = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


recall = load("dypybench_recall", EVALUATION / "dypybench" / "recall.py")
ANNOTATIONS = [
    ("def factory():\n    x: (lambda: 0)\n    return lambda: 1\n", "factory", 1),
    ("def f(o):\n    o.x: (lambda: 0) = 1\n    return lambda: 1\n", "f", 1),
    ("def f(d):\n    d[(lambda: 0)()]: int = 1\n", "f", 1),
    ("def f():\n    x: int = (lambda: 0)\n", "f", 1),
    ("def f(a=lambda: 0, *, b=lambda: 1):\n    pass\n", "<module>", 2),
    (
        "from __future__ import annotations\n"
        "x: (lambda: 0) = 1\n"
        "def f(a: (lambda: 0)) -> (lambda: 1):\n    pass\n",
        "<module>",
        0,
    ),
    ("from __future__ import annotations\nclass C:\n    x: (lambda: 0)\n", "C", 0),
    ("x: (lambda: 0) = 1\n", "<module>", 1),
    ("o = None\no.x: (lambda: 0)\n", "<module>", 1),
    ("class C:\n    x: (lambda: 0)\n", "C", 1),
    (
        "def f(a: (lambda: 0), *b: (lambda: 1)) -> (lambda: 2):\n    pass\n",
        "<module>",
        3,
    ),
    ("def outer():\n    def inner(a: (lambda: 0)):\n        pass\n", "outer", 1),
]


def write(root, files):
    for relpath, text in files.items():
        path = Path(root) / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dedent(text))


def source(tmp_path, files, source_root=""):
    clone = tmp_path / "clone"
    write(clone, files)
    return recall.Source(list(files), clone, source_root)


def mapper(tmp_path, files, source_root="", root=""):
    return recall.Mapper(source(tmp_path, files, source_root), 7, root)


P = ".DyPyBench.temp.project7."


MODULE = {
    "pkg/__init__.py": "from .mod import helper as exported\n",
    "pkg/mod.py": """\
        import os

        def helper():
            return os.getcwd()

        def outer():
            def inner():
                return 1
            return inner

        class C:
            def m(self):
                def nested():
                    return 2
                return nested

            def helper(self):
                pass

        def twice():
            def wrapper():
                pass

        def again():
            def wrapper():
                pass
        """,
}


@pytest.mark.parametrize(
    "caller, expected",
    [
        (P + "pkg.mod", ("pkg.mod", "caller: module")),
        (P + "pkg.__init__", ("pkg", "caller: module")),
        (P + "pkg.mod.helper", ("pkg.mod.helper", "caller: function")),
        (P + "pkg.mod.inner", ("pkg.mod.outer.inner", "caller: function")),
        (P + "pkg.mod.C.m", ("pkg.mod.C.m", "caller: method")),
        (P + "pkg.mod.C.helper", ("pkg.mod.C.helper", "caller: method")),
        (P + "pkg.mod.C.nested", ("pkg.mod.C.m.nested", "caller: method")),
        (P + "pkg.mod.wrapper", (None, "caller: several functions")),
        (P + "pkg.mod.missing", (None, "caller: not a function of the file")),
        (P + "pkg.mod.helper.x", (None, "caller: not a function of the file")),
        (P + "pkg.other.f", (None, "caller: file not in the commit")),
        (
            ".DyPyBench.temp.project8.pkg.mod.helper",
            (None, "caller: no project prefix"),
        ),
        ("pkg.mod.helper", (None, "caller: no project prefix")),
    ],
)
def test_callers_are_mapped_through_the_files_of_the_project(
    tmp_path, caller, expected
):
    assert mapper(tmp_path, MODULE).caller(caller) == expected


def test_caller_names_are_relative_to_the_analysis_root(tmp_path):
    files = {"src/pkg/__init__.py": "", "src/pkg/mod.py": "def f():\n    pass\n"}
    repository = mapper(tmp_path, files, source_root="src")
    assert repository.caller(P + "src.pkg.mod.f") == (
        "src.pkg.mod.f",
        "caller: function",
    )
    in_source = recall.Mapper(repository.source, 7, "src")
    assert in_source.caller(P + "src.pkg.mod.f") == ("pkg.mod.f", "caller: function")


def test_a_caller_outside_the_analysis_root_is_set_apart(tmp_path):
    files = {"src/pkg/__init__.py": "", "tests/test_a.py": "def test():\n    pass\n"}
    m = mapper(tmp_path, files, source_root="src", root="src")
    assert m.caller(P + "tests.test_a.test") == (
        None,
        "caller: outside the analysis root",
    )


def test_a_caller_in_a_file_that_does_not_parse_is_set_apart(tmp_path):
    m = mapper(tmp_path, {"old.py": "print 'python 2'\n"})
    assert m.caller(P + "old.f") == (None, "caller: file does not parse")
    assert m.caller(P + "old") == ("old", "caller: module")


CLASSES = {
    "pkg/__init__.py": "from pkg.base import Base\n",
    "pkg/base.py": """\
        class Base:
            def __init__(self):
                pass
        """,
    "pkg/mod.py": """\
        import dataclasses
        import pkg.base
        from . import base
        from .base import Base as Renamed

        class Own:
            def __init__(self):
                pass

        class Child(Renamed):
            pass

        class Grandchild(Child):
            pass

        class ThroughModule(base.Base):
            pass

        class ThroughImport(pkg.base.Base):
            pass

        class Plain:
            pass

        class Error(Exception):
            pass

        @dataclasses.dataclass
        class Data:
            x: int

        def f():
            return lambda: 1

        def g():
            a = lambda: 1
            b = lambda: 2
            return a, b

        def h():
            return [lambda: 3 for _ in range(2)]
        """,
}


@pytest.mark.parametrize(
    "callee, expected",
    [
        ("pkg.mod.f", ("pkg.mod.f", "inside: function", True)),
        ("pkg.mod.Own", ("pkg.mod.Own.__init__", "inside: class, own __init__", True)),
        (
            "pkg.mod.Child",
            ("pkg.base.Base.__init__", "inside: class, inherited __init__", True),
        ),
        (
            "pkg.mod.Grandchild",
            ("pkg.base.Base.__init__", "inside: class, inherited __init__", True),
        ),
        (
            "pkg.mod.ThroughModule",
            ("pkg.base.Base.__init__", "inside: class, inherited __init__", True),
        ),
        (
            "pkg.mod.ThroughImport",
            ("pkg.base.Base.__init__", "inside: class, inherited __init__", True),
        ),
        ("pkg.mod.Plain", (None, "callee: class without __init__", True)),
        ("pkg.mod.Error", (None, "callee: constructor not in the project", True)),
        ("pkg.mod.Data", (None, "class: decorator", True)),
        (
            "pkg.mod.f.<locals>.<lambda>",
            ("pkg.mod.f.<lambda1>", "inside: lambda", True),
        ),
        ("pkg.mod.g.<locals>.<lambda>", (None, "callee: one of several lambdas", True)),
        (
            "pkg.mod.h.<locals>.<listcomp>.<lambda>",
            ("pkg.mod.h.<lambda1>", "inside: lambda", True),
        ),
        ("pkg.Base", ("pkg.base.Base.__init__", "inside: class, own __init__", True)),
        ("pkg.mod.namedtuple_made", (None, "callee: not a definition", True)),
        ("pkg.mod.f.missing", (None, "callee: not a definition", True)),
    ],
)
def test_callees_inside_the_project(tmp_path, callee, expected):
    assert mapper(tmp_path, CLASSES).callee(callee) == expected


def test_a_reexported_function_maps_to_its_definition(tmp_path):
    m = mapper(tmp_path, MODULE)
    assert m.callee("pkg.exported") == ("pkg.mod.helper", "inside: re-export", True)


def test_nested_functions_lose_locals(tmp_path):
    m = mapper(tmp_path, MODULE)
    assert m.callee("pkg.mod.outer.<locals>.inner") == (
        "pkg.mod.outer.inner",
        "inside: function",
        True,
    )


@pytest.mark.parametrize(
    "callee, expected",
    [
        ("builtins.len", ("<builtin>.len", "outside: builtins", False)),
        ("str.join", ("<builtin>.str.join", "outside: builtin type", False)),
        (
            "Exception.__init__",
            ("<builtin>.Exception.__init__", "outside: builtin type", False),
        ),
        ("os.path.join", ("os.path.join", "outside: as written", False)),
        (
            "contextlib.contextmanager.<locals>.helper",
            ("contextlib.contextmanager.helper", "outside: as written", False),
        ),
        ("PIL.Image.open", ("PIL.Image.open", "outside: as written", False)),
        ("BufferedReader.read", (None, "callee: no module", False)),
        ("run_local_topology", (None, "callee: no module", False)),
        ("<MagicMock name='run' id='1402'>", (None, "callee: not a name", False)),
        ("#00ff00", (None, "callee: not a name", False)),
        ("('1', '3')", (None, "callee: not a name", False)),
        (" hello", (None, "callee: not a name", False)),
    ],
)
def test_callees_outside_the_project(tmp_path, callee, expected):
    assert mapper(tmp_path, MODULE).callee(callee) == expected


def test_a_src_layout_maps_runtime_names_under_the_source_root(tmp_path):
    files = {
        "src/pkg/__init__.py": "",
        "src/pkg/mod.py": "def f():\n    pass\n",
        "tests/pkg/__init__.py": "",
        "tests/pkg/mod.py": "def f():\n    pass\n",
    }
    m = mapper(tmp_path, files, source_root="src")
    assert m.callee("pkg.mod.f") == ("src.pkg.mod.f", "inside: function", True)
    in_source = recall.Mapper(m.source, 7, "src")
    assert in_source.callee("pkg.mod.f") == ("pkg.mod.f", "inside: function", True)


def test_a_module_is_found_through_directories_without_packages(tmp_path):
    files = {"Planning/AStar/a_star.py": "def plan(): pass\n"}
    m = mapper(tmp_path, files)
    assert m.callee("Planning.AStar.a_star.plan") == (
        "Planning.AStar.a_star.plan",
        "inside: function",
        True,
    )
    assert m.module_rules["Planning.AStar.a_star.plan"] == "module: source root"
    assert m.callee("a_star.plan")[1] == "outside: as written"


def test_a_module_outside_the_source_root_is_found_from_the_repository_root(
    tmp_path,
):
    files = {"src/pkg/__init__.py": "", "tests/helpers.py": "def make(): pass\n"}
    m = mapper(tmp_path, files, source_root="src")
    assert m.callee("tests.helpers.make") == (
        "tests.helpers.make",
        "inside: function",
        True,
    )
    assert m.module_rules["tests.helpers.make"] == "module: repository root"


def test_a_file_whose_import_name_differs_is_not_the_module(tmp_path):
    files = {"src/black/__init__.py": "", "tests/data/collections.py": "x = 1\n"}
    m = mapper(tmp_path, files, source_root="src")
    assert m.callee("collections.abc.Mapping.get") == (
        "collections.abc.Mapping.get",
        "outside: as written",
        False,
    )


def test_a_project_package_named_builtins_does_not_shadow_the_builtins(tmp_path):
    files = {"src/builtins/__init__.py": "def len(x): pass\n"}
    m = mapper(tmp_path, files, source_root="src")
    assert m.callee("builtins.len") == ("<builtin>.len", "outside: builtins", False)


def test_a_package_comes_before_a_module_file_of_its_name(tmp_path):
    files = {"pkg/__init__.py": "def f(): pass\n", "pkg.py": "def g(): pass\n"}
    m = mapper(tmp_path, files)
    assert m.callee("pkg.f") == ("pkg.f", "inside: function", True)
    assert m.callee("pkg.g") == (None, "callee: not a definition", True)


def test_a_module_inside_a_package_is_not_found_by_its_short_name(tmp_path):
    files = {"pkg/__init__.py": "", "pkg/json.py": "def loads(): pass\n"}
    m = mapper(tmp_path, files)
    assert m.callee("json.loads") == ("json.loads", "outside: as written", False)


def test_a_callee_outside_the_analysis_root_is_set_apart(tmp_path):
    files = {"src/pkg/__init__.py": "", "tests/helpers.py": "def make(): pass\n"}
    m = mapper(tmp_path, files, source_root="src", root="src")
    assert m.callee("tests.helpers.make") == (
        None,
        "callee: outside the analysis root",
        True,
    )


def test_edges_that_do_not_map_are_set_apart_by_reason_and_never_as_edges(tmp_path):
    trace = {
        P + "pkg.mod.helper": [
            "os.getcwd",
            "os.getcwd",
            "pkg.mod.outer",
            "<Mock id=1>",
        ],
        P + "pkg.mod.wrapper": ["pkg.mod.helper"],
        P + "pkg.gone.f": ["pkg.mod.helper"],
    }
    result = recall.map_trace(trace, mapper(tmp_path, MODULE))
    assert result["edges"] == 5
    assert result["inside"] == {("pkg.mod.helper", "pkg.mod.outer")}
    assert result["outside"] == {("pkg.mod.helper", "os.getcwd")}
    assert result["set_apart"] == {
        "callee: not a name": 1,
        "caller: several functions": 1,
        "caller: file not in the commit": 1,
    }
    assert result["rules"]["caller: function"] == 2


DIAMOND = {
    "pkg/__init__.py": "",
    "pkg/d.py": """\
        class A:
            def __init__(self):
                pass

        class B(A):
            pass

        class C(A):
            def __init__(self):
                pass

        class D(B, C):
            pass

        class X(A, C):  # C3 cannot order A before C, its subclass
            pass

        class O(object):
            pass
        """,
}


def test_a_constructor_follows_the_method_resolution_order(tmp_path):
    m = mapper(tmp_path, DIAMOND)
    assert m.callee("pkg.d.D") == (
        "pkg.d.C.__init__",
        "inside: class, inherited __init__",
        True,
    )
    assert m.callee("pkg.d.O") == (None, "callee: class without __init__", True)


def test_a_class_without_a_method_resolution_order_is_set_apart(tmp_path):
    m = mapper(tmp_path, DIAMOND)
    assert m.callee("pkg.d.X") == (None, "callee: no method resolution order", True)


def test_an_outside_base_leaves_the_order_unknown_even_after_a_project_init(
    tmp_path,
):
    files = {
        "pkg/__init__.py": "",
        "pkg/m.py": """\
            import json

            class Base:
                def __init__(self):
                    pass

            class Mixed(Base, json.JSONDecoder):
                pass
            """,
    }
    m = mapper(tmp_path, files)
    assert m.callee("pkg.m.Mixed") == (None, "class: base not proved", True)


@pytest.mark.parametrize(("source", "scope", "lambdas"), ANNOTATIONS)
def test_only_an_annotation_that_runs_creates_a_lambda(
    tmp_path, source, scope, lambdas
):
    path = tmp_path / "m.py"
    path.write_text(source)
    tree = recall._scope_tree(path)
    found = tree if scope == "<module>" else tree.children[scope][0]
    assert len(found.lambdas) == lambdas


def test_a_lambda_beside_an_annotation_that_does_not_run_is_unique(tmp_path):
    files = {"pkg/m.py": "def factory():\n    x: (lambda: 0)\n    return lambda: 1\n"}
    m = mapper(tmp_path, files)
    assert m.callee("pkg.m.factory.<locals>.<lambda>") == (
        "pkg.m.factory.<lambda1>",
        "inside: lambda",
        True,
    )


def test_a_relative_import_in_a_namespace_package_finds_its_module(tmp_path):
    files = {
        "ns/base.py": "class Base:\n    def __init__(self):\n        pass\n",
        "ns/mod.py": "from .base import Base\n\nclass Child(Base):\n    pass\n",
    }
    m = mapper(tmp_path, files)
    assert m.callee("ns.mod.Child") == (
        "ns.base.Base.__init__",
        "inside: class, inherited __init__",
        True,
    )


def classes(tmp_path, text, extra=None):
    files = {"pkg/__init__.py": "", "pkg/m.py": text, **(extra or {})}
    return mapper(tmp_path, files)


PRELUDE = """\
import abc
import functools
import json
from abc import ABCMeta

class Left:
    def __init__(self):
        pass

class Right:
    def __init__(self):
        pass

class Base(Left):
    pass

"""
LEFT = ("pkg.m.Left.__init__", "inside: class, inherited __init__")


def child(tmp_path, text, extra=None, callee="pkg.m.Child"):
    found = classes(tmp_path, PRELUDE + dedent(text), extra).callee(callee)
    assert found[2] is True
    return found[:2]


def apart(reason):
    return (None, f"class: {reason}")


@pytest.mark.parametrize(
    ("text", "callee", "expected"),
    [
        ("class Child(Base):\n    pass\n", "pkg.m.Child", LEFT),
        (
            "class Outer:\n    class Child(Left):\n        pass\n",
            "pkg.m.Outer.Child",
            apart("not at the top level"),
        ),
        (
            "def f():\n    class Child(Left):\n        pass\n    return Child\n",
            "pkg.m.f.<locals>.Child",
            apart("not at the top level"),
        ),
        (
            "class Outer:\n    class Base(Right):\n        pass\n\n"
            "    class Child(Base):\n        pass\n",
            "pkg.m.Outer.Child",
            apart("not at the top level"),
        ),
        (
            "class Outer:\n    class Inner(Left):\n        pass\n\n"
            "class Child(Outer.Inner):\n    pass\n",
            "pkg.m.Child",
            apart("not at the top level"),
        ),
    ],
)
def test_only_a_class_at_the_top_level_of_its_module_is_proved(
    tmp_path, text, callee, expected
):
    assert child(tmp_path, text, callee=callee) == expected


@pytest.mark.parametrize(
    "change",
    [
        "Child.__init__ = Right.__init__",
        "del Child.__init__",
        "Child.__bases__ = (Right,)",
        "Base.__new__ = staticmethod(Right)",
        "def later():\n    delattr(Base, '__init__')",
        "Alias = Child\nAlias.__init__ = Right.__init__",
        "import builtins\nbuiltins.setattr(Child, '__init__', Right.__init__)",
        "from builtins import setattr as put\nput(Child, '__init__', None)",
        "put = setattr\nput(Child, '__init__', None)",
        "object.__setattr__(Child, '__init__', None)",
        "Child.__init__: object = None",
        "Child.__init__ += ()",
        "def patch(cls):\n    cls.__call__ = None",
    ],
)
def test_a_module_that_sets_a_special_attribute_is_not_proved(tmp_path, change):
    text = f"class Child(Base):\n    pass\n\n{change}\n"
    assert child(tmp_path, text) == apart("attribute set")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Base = Right\n\n@json.loads\nclass Child(Base):\n    pass\n",
            "name not bound once",
        ),
        (
            "class Middle(Left, flag=1):\n    pass\n\n@json.loads\n"
            "class Child(Middle):\n    pass\n",
            "decorator",
        ),
        (
            "class Middle(Left, flag=1):\n    pass\n\nclass Child(Middle):\n    pass\n",
            "keyword",
        ),
        (
            "@json.loads\nclass One(Left):\n    pass\n\n"
            "class Two(Right, flag=1):\n    pass\n\n"
            "class Child(One, Two):\n    pass\n",
            "decorator",
        ),
        (
            "@json.loads\nclass One(Left):\n    pass\n\n"
            "class Two(Right, flag=1):\n    pass\n\n"
            "class Child(Two, One):\n    pass\n",
            "keyword",
        ),
    ],
)
def test_the_reason_is_the_first_condition_of_the_class_then_of_its_bases(
    tmp_path, text, expected
):
    assert child(tmp_path, text) == apart(expected)


def test_every_condition_of_the_proof_is_a_reason():
    assert set(recall.CONSTRUCTOR_PROOF) <= set(recall.SET_APART)


def test_the_known_bases_are_those_of_python():
    import abc
    import builtins

    for name, order in recall.KNOWN_BASES.items():
        module, _, attribute = name.partition(".")
        value = getattr(builtins if module == "builtins" else abc, attribute)
        assert order == tuple(f"{c.__module__}.{c.__qualname__}" for c in value.__mro__)
        assert set(order) <= set(recall.KNOWN_BASES)
        for cls in value.__mro__[:-1]:
            assert type(cls) in (type, abc.ABCMeta)
            assert "__init_subclass__" not in vars(cls)
    for name in recall.WITHOUT_INIT:
        cls = getattr(abc, name.partition(".")[2])
        assert not {"__init__", "__new__"} & set(vars(cls))


SET_NAME = {
    "pkg/descriptor.py": "class Field:\n    def __set_name__(self, o, n): ...\n"
}


@pytest.mark.parametrize(
    ("text", "extra", "expected"),
    [
        ("class Child(Base, metaclass=ABCMeta):\n    pass\n", None, LEFT),
        ("class Child(Base, metaclass=abc.ABCMeta):\n    pass\n", None, LEFT),
        ("@functools.total_ordering\nclass Child(Base):\n    pass\n", None, LEFT),
        ("class Child(abc.ABC, Base):\n    pass\n", None, LEFT),
        (
            "class Child(Base):\n    def __new__(cls):\n        return None\n",
            None,
            apart("__new__ or __init_subclass__"),
        ),
        (
            "class Child(Base):\n    def __init_subclass__(cls):\n        pass\n",
            None,
            apart("__new__ or __init_subclass__"),
        ),
        (
            "class Child(Base):\n    __init__ = Right.__init__\n",
            None,
            apart("__init__ not one def"),
        ),
        (
            "class Child(Base):\n    @functools.cache\n"
            "    def __init__(self):\n        pass\n",
            None,
            apart("__init__ not one def"),
        ),
        (
            "class Child(Base):\n    global __init__\n\n"
            "    def __init__(self):\n        pass\n",
            None,
            apart("scope declaration"),
        ),
        (
            "class Child(Base):\n    pass\n\nprint(vars(Child))\n",
            None,
            apart("namespace access"),
        ),
        (
            "class Child(Base):\n    pass\n",
            SET_NAME,
            apart("__set_name__ in the project"),
        ),
        (
            "class Meta(type):\n    def __call__(cls):\n        return None\n\n"
            "class Child(Base, metaclass=Meta):\n    pass\n",
            None,
            apart("keyword"),
        ),
        (
            "class Meta(type):\n    pass\n\n"
            "class Child(Base, metaclass=Meta):\n    pass\n",
            None,
            LEFT,
        ),
        (
            "from pkg.other import *\n\nclass Child(Base):\n    pass\n",
            {"pkg/other.py": "Base = object\n"},
            apart("name not bound once"),
        ),
        (
            "from pkg.other import *\n\nclass Child(Base):\n    pass\n",
            {"pkg/other.py": "__all__ = ['unrelated']\nBase = object\n"},
            LEFT,
        ),
    ],
)
def test_each_condition_of_the_proof_sets_a_class_apart(
    tmp_path, text, extra, expected
):
    assert child(tmp_path, text, extra) == expected
