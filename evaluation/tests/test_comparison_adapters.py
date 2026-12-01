import ast
import importlib.util
import json
import re
import sys
from pathlib import Path

EVALUATION = Path(__file__).resolve().parents[1]
REPOSITORY = EVALUATION.parent
COMPARISON = EVALUATION / "comparison"
CONTAINER = EVALUATION / "container"
MAKEFILE = REPOSITORY / "Makefile"
DOCKERFILE = CONTAINER / "Dockerfile.comparison"
PYTHON_OF_JARVIS = (3, 13)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


measure = load("comparison_measure", COMPARISON / "measure.py")
labels = load("evaluation_labels", EVALUATION / "common" / "labels.py")
table = load("comparison_table", COMPARISON / "table.py")
pyan = load("comparison_pyan", COMPARISON / "pyan.py")
jarvis = load("comparison_jarvis", COMPARISON / "jarvis.py")
child = load("comparison_child", COMPARISON / "child.py")
run = measure.run

PYAN_FAKE_ANALYZER = """
import json
import os
import sys

from pyan.node import Flavor, Node


class CallGraphVisitor:
    def __init__(self, filenames, root=None):
        behaviour = open(os.path.join(root, "BEHAVIOUR")).read().strip()
        if behaviour == "crash":
            raise RecursionError("maximum recursion depth exceeded")
        seen = {
            "filenames": filenames,
            "root": root,
            "environment": dict(os.environ),
            "isolated": [sys.flags.no_site, sys.flags.safe_path],
            "hash_is_of_the_name": [
                hash(Node("main", "f", flavor, True)) == hash(("main", "f"))
                for flavor in (Flavor.FUNCTION, Flavor.UNKNOWN)
            ],
        }
        with open(os.path.join(root, "seen.json"), "w") as file:
            json.dump(seen, file)
        module = Node("", "main", Flavor.MODULE, True)
        function = Node("main", "f", Flavor.FUNCTION, True)
        method = Node("main.A", "m", Flavor.METHOD, True)
        self.uses_edges = {
            module: {
                function,
                Node("main", "A", Flavor.CLASS, True),
                Node("main.A", "__init__", Flavor.METHOD, True),
                Node(None, "g", Flavor.UNKNOWN, False),
            },
            function: {method, Node("", "os", Flavor.MODULE, True)},
            method: {Node("os", "getcwd", Flavor.IMPORTEDITEM, False)},
            Node("other", "h", Flavor.FUNCTION, False): {function},
        }
"""
PYAN_FAKE_NODE = """
from enum import Enum


class Flavor(Enum):
    UNKNOWN = "???"
    IMPORTEDITEM = "import"
    MODULE = "module"
    CLASS = "class"
    FUNCTION = "function"
    METHOD = "method"


class Node:
    def __init__(self, namespace, name, flavor, defined):
        self.namespace, self.name = namespace, name
        self.flavor, self.defined = flavor, defined

    def get_name(self):
        if self.namespace is None:
            return "*." + self.name
        return self.namespace + "." + self.name if self.namespace else self.name
"""
JARVIS_FAKE_COMMAND_LINE = """
import json
import os
import sys


def main():
    arguments = sys.argv[1:]
    root = arguments[arguments.index("--package") + 1]
    behaviour = open(os.path.join(root, "BEHAVIOUR")).read().strip()
    if behaviour == "crash":
        raise KeyError("a name")
    seen = {
        "arguments": arguments,
        "environment": dict(os.environ),
        "isolated": [sys.flags.no_site, sys.flags.safe_path],
        "metadata_loaded": "importlib.metadata" in sys.modules,
    }
    with open(os.path.join(root, "seen.json"), "w") as file:
        json.dump(seen, file)
    graph = {
        "main": ["main.f", "main.A", "<builtin>.print", "package"],
        "main.f": ["<str>.join", "main.A.__init__", "<map>", "<RETURN>.g"],
        "<list>.sort": [],
    }
    with open(arguments[arguments.index("-o") + 1], "w") as file:
        json.dump(graph, file)
"""


def job(tmp_path, behaviour):
    directory = tmp_path / f"project-{behaviour}"
    (directory / "package").mkdir(parents=True)
    (directory / "BEHAVIOUR").write_text(behaviour)
    (directory / "main.py").write_text(
        "open(__file__ + '.ran', 'w').close()\n"
        "class A:\n    def __init__(self): pass\n"
        "def f(): pass\n"
    )
    (directory / "package" / "__init__.py").write_text("")
    files = tuple(sorted(directory.rglob("*.py")))
    return run.Job(
        f"micro/demo/{behaviour}", (directory / "main.py",), directory, files
    )


def pyan_tool(tmp_path):
    library = tmp_path / "tool" / pyan.LIBRARY / "pyan"
    library.mkdir(parents=True)
    (library / "__init__.py").write_text("")
    (library / "analyzer.py").write_text(PYAN_FAKE_ANALYZER)
    (library / "node.py").write_text(PYAN_FAKE_NODE)
    return run.Tool("pyan3", tmp_path / "tool", sys.executable, COMPARISON / "pyan.py")


def jarvis_tool(tmp_path):
    source = tmp_path / "tool" / jarvis.SOURCE
    source.mkdir(parents=True)
    (tmp_path / "tool" / jarvis.LIBRARY).mkdir()
    (source / "jarvis_cli.py").write_text(JARVIS_FAKE_COMMAND_LINE)
    return run.Tool(
        "jarvis", tmp_path / "tool", sys.executable, COMPARISON / "jarvis.py"
    )


def assert_ran_isolated_with_hash_seed_zero(seen, analysed):
    assert seen["environment"].pop("PYTHONHASHSEED") == "0"
    assert set(seen["environment"]) - {"LC_CTYPE"} == set()
    assert seen["isolated"] == [1, True]
    assert not (analysed.package / "main.py.ran").exists()


def test_both_tools_run_in_their_images_at_their_pins():
    tools = measure.load_tools()
    for name, pin in (
        ("pyan3", "pyan3==2.9.0"),
        ("jarvis", "8871b86494a1aec0095686ffa543994a7361af88"),
    ):
        tool = tools[name]
        assert tool.source == measure.SOURCE_IMAGE
        assert (tool.pin, tool.python) == (pin, "/usr/local/bin/python3")
        assert tool.analyse == COMPARISON / f"{tool.analyse.stem}.py"


def test_the_makefile_builds_each_image_from_the_pin_of_its_tool():
    makefile = MAKEFILE.read_text(encoding="utf-8")
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")
    for name, tool in measure.load_tools().items():
        if tool.source != measure.SOURCE_IMAGE:
            continue
        assert f"\t$(call tool_image_build,{name})\n" in makefile
        assert re.search(rf"^FROM \S+ AS {name}$", dockerfile, re.MULTILINE)
    assert "-t $(call field_of_tool,$(1),image)" in makefile
    assert "--build-arg PIN=$(call field_of_tool,$(1),pin)" in makefile


def test_the_requirements_of_pyan_hold_its_pin_and_every_wheel_by_hash():
    pin = measure.load_tools()["pyan3"].pin
    for name in ("pyan-requirements.txt", "jarvis-requirements.txt"):
        text = (COMPARISON / name).read_text(encoding="utf-8")
        requirements = [
            line for line in text.splitlines() if line and not line.startswith("#")
        ]
        pinned = [line for line in requirements if not line.startswith(" ")]
        assert all(re.fullmatch(r"[a-z0-9]+==[0-9.]+ \\", line) for line in pinned)
        hashes = [line for line in requirements if line.startswith(" ")]
        assert all(
            re.fullmatch(r"    --hash=sha256:[0-9a-f]{64}( \\)?", line)
            for line in hashes
        )
        assert pinned and len(hashes) >= len(pinned)
        assert (f"{pin} \\" in pinned) == (name == "pyan-requirements.txt")


def test_the_images_hold_the_python_of_the_harness_image():
    def default_of(path, argument):
        found = re.findall(
            rf"^ARG {argument}=(\S+)$", path.read_text(encoding="utf-8"), re.MULTILINE
        )
        assert len(found) == 1, (path, argument)
        return found[0]

    harness = default_of(DOCKERFILE, "HARNESS_IMAGE")
    assert harness == default_of(CONTAINER / "Dockerfile.inputs", "PYTHON_IMAGE")
    for argument in ("HARNESS_IMAGE", "PYAN_IMAGE", "JARVIS_IMAGE"):
        assert re.fullmatch(
            r"python:3\.\d+-slim@sha256:[0-9a-f]{64}", default_of(DOCKERFILE, argument)
        )


def test_what_fetches_a_tool_is_protected():
    for path in (
        DOCKERFILE,
        COMPARISON / "pyan-requirements.txt",
        COMPARISON / "jarvis-requirements.txt",
    ):
        assert path.is_file()
        assert labels.protected(path.relative_to(REPOSITORY).as_posix())


def test_the_children_of_jarvis_keep_to_the_syntax_of_its_python():
    for name in ("child.py", "jarvis.py"):
        source = (COMPARISON / name).read_text(encoding="utf-8")
        ast.parse(source, feature_version=PYTHON_OF_JARVIS)
        assert not re.search(r"^\s*except [^(:]+,", source, re.MULTILINE), name


def test_pyan_gets_the_files_and_the_root_and_hashes_a_node_by_its_name(tmp_path):
    analysed = job(tmp_path, "ok")
    graph_path = tmp_path / "out" / "graph.json"

    record = run.run_job(pyan_tool(tmp_path), analysed, graph_path, timeout_seconds=60)

    assert record["status"] == "ok"
    assert record["peak_rss_mib"] > 0 and record["seconds"] >= 0
    assert json.loads(graph_path.read_text()) == {
        "main": ["main.A.__init__", "main.f"],
        "main.f": ["main.A.m"],
    }
    assert record["dropped"] == {
        "an end that the files do not define": 3,
        "the target is not code: class": 1,
        "the target is not code: module": 1,
    }
    seen = json.loads((analysed.package / "seen.json").read_text())
    assert seen["filenames"] == [
        str(analysed.package.resolve() / "main.py"),
        str(analysed.package.resolve() / "package" / "__init__.py"),
    ]
    assert seen["root"] == str(analysed.package.resolve())
    assert seen["hash_is_of_the_name"] == [True, True]
    assert_ran_isolated_with_hash_seed_zero(seen, analysed)


def test_an_error_of_pyan_is_a_crash_with_its_place(tmp_path):
    analysed = job(tmp_path, "crash")
    graph_path = tmp_path / "graph.json"

    record = run.run_job(pyan_tool(tmp_path), analysed, graph_path, timeout_seconds=60)

    assert record["status"] == "crash"
    assert record["error"] == "RecursionError: maximum recursion depth exceeded"
    assert record["where"].startswith("lib/pyan/analyzer.py:")
    assert "dropped" not in record
    assert not graph_path.exists()


def test_jarvis_runs_its_command_line_and_its_names_become_the_benchmarks(tmp_path):
    analysed = job(tmp_path, "ok")
    graph_path = tmp_path / "out" / "graph.json"

    record = run.run_job(
        jarvis_tool(tmp_path), analysed, graph_path, timeout_seconds=60
    )

    assert record["status"] == "ok"
    assert record["peak_rss_mib"] > 0 and record["seconds"] >= 0
    assert json.loads(graph_path.read_text()) == {
        "<builtin>.list.sort": [],
        "main": ["<builtin>.print", "main.f"],
        "main.f": [
            "<RETURN>.g",
            "<builtin>.dict",
            "<builtin>.str.join",
            "main.A.__init__",
        ],
    }
    assert record["dropped"] == {
        "the callee is a class of the files": 1,
        "the callee is a module of the files": 1,
    }
    assert (record["renamed"], record["unmapped"]) == (2, 1)
    seen = json.loads((analysed.package / "seen.json").read_text())
    assert seen["arguments"][:3] == [
        str(analysed.package.resolve() / "main.py"),
        "--package",
        str(analysed.package.resolve()),
    ]
    assert seen["arguments"][3] == "-o" and len(seen["arguments"]) == 5
    assert seen["metadata_loaded"] is True
    assert_ran_isolated_with_hash_seed_zero(seen, analysed)


def test_an_error_of_jarvis_is_a_crash_with_its_place(tmp_path):
    analysed = job(tmp_path, "crash")
    graph_path = tmp_path / "graph.json"

    record = run.run_job(
        jarvis_tool(tmp_path), analysed, graph_path, timeout_seconds=60
    )

    assert record["status"] == "crash"
    assert record["error"] == "KeyError: 'a name'"
    assert record["where"].startswith("src/jarvis_cli.py:")
    assert not graph_path.exists()


def use(caller, callee, flavor, caller_defined=True, callee_defined=True):
    return {
        "caller": caller,
        "caller_defined": caller_defined,
        "callee": callee,
        "callee_defined": callee_defined,
        "callee_flavor": flavor,
    }


def test_a_use_of_pyan_is_a_call_when_both_ends_are_defined_and_the_target_is_code():
    uses = [
        use("m", "m.f", "function"),
        use("m", "m.f", "function"),
        use("m.C", "m.C.method", "method"),
        use("m.f", "m.C.static", "staticmethod"),
        use("m.f", "m.C.make", "classmethod"),
        use("m.f", "m.C", "class"),
        use("m.f", "m.value", "name"),
        use("m.f", "m.value.field", "attribute"),
        use("m.f", "*.unknown", "???", callee_defined=False),
        use("m.f", "os.path", "import", callee_defined=False),
        use("other.g", "m.f", "function", caller_defined=False),
    ]
    graph, counts = pyan.convert(uses, {})
    assert graph == {
        "m": ["m.f"],
        "m.C": ["m.C.method"],
        "m.f": ["m.C.make", "m.C.static"],
    }
    assert counts == {
        "dropped": {
            "an end that the files do not define": 3,
            "the target is not code: attribute": 1,
            "the target is not code: class": 1,
            "the target is not code: name": 1,
        }
    }


def test_a_name_of_jarvis_is_a_benchmark_name_unless_a_marker_of_the_tool_stays():
    assert jarvis.benchmark_name("pkg.mod.Class.method") == (
        "pkg.mod.Class.method",
        True,
    )
    assert jarvis.benchmark_name("<str>.join") == ("<builtin>.str.join", True)
    assert jarvis.benchmark_name("<int>.bit_length") == (
        "<builtin>.int.bit_length",
        True,
    )
    assert jarvis.benchmark_name("<map>.get") == ("<builtin>.dict.get", True)
    assert jarvis.benchmark_name("<list>") == ("<builtin>.list", True)
    assert jarvis.benchmark_name("<builtin>.len") == ("<builtin>.len", True)
    assert jarvis.benchmark_name("m.f.<lambda1>") == ("m.f.<lambda1>", True)
    assert jarvis.benchmark_name("<**PyStr**>.upper") == ("<**PyStr**>.upper", True)
    assert jarvis.benchmark_name("m.<str>.join") == ("m.<str>.join", False)
    assert jarvis.benchmark_name("<RETURN>.f") == ("<RETURN>.f", False)
    assert jarvis.benchmark_name("<**INVALID**>") == ("<**INVALID**>", False)


def test_the_classes_of_the_files_are_named_as_the_benchmarks_name_them(tmp_path):
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "__init__.py").write_text("class Top:\n    class Inner: pass\n")
    (package / "mod.py").write_text(
        "def f():\n    class Local: pass\n"
        "class Both: pass\n"
        "def Both(): pass\n"
        "if True:\n    class Guarded: pass\n"
    )
    (package / "Top.py").write_text("")
    (tmp_path / "broken.py").write_text("def (:\n")
    files = sorted(tmp_path.rglob("*.py"))
    assert jarvis.classes_of(files, tmp_path) == {
        "pkg.Top.Inner",
        "pkg.mod.f.Local",
        "pkg.mod.Guarded",
    }


def test_an_edge_to_a_module_of_the_files_is_dropped_for_every_adapted_tool(
    tmp_path,
):
    (tmp_path / "pkg" / "sub").mkdir(parents=True)
    (tmp_path / "pkg" / "__init__.py").write_text("def sub(): pass\n")
    (tmp_path / "pkg" / "sub" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "mod.py").write_text("def f(): pass\n")
    (tmp_path / "pkg" / "newer.py").write_text("this does not parse (\n")
    files = sorted(tmp_path.rglob("*.py"))
    graph = {
        "pkg": ["pkg.mod", "pkg.mod.f", "pkg.sub", "os"],
        "pkg.mod": ["pkg", "pkg.newer", "os.path"],
        "pkg.mod.f": [],
    }
    kept, dropped = child.without_module_callees(graph, files, tmp_path)
    assert kept == {
        "pkg": ["pkg.mod.f", "pkg.sub", "os"],
        "pkg.mod": ["os.path"],
        "pkg.mod.f": [],
    }
    assert dropped == 3
    assert child.without_module_callees(kept, files, tmp_path) == (kept, 0)


def test_every_child_script_of_a_tool_goes_through_the_rule_of_child():
    for name, tool in measure.load_tools().items():
        if tool.analyse != run.ANALYSE:
            text = tool.analyse.read_text(encoding="utf-8")
            assert "main(sys.argv, " in text and "child" in text, name


def recorded(directory, dropped_by_tool):
    for tool, by_benchmark in dropped_by_tool.items():
        for benchmark, records in by_benchmark.items():
            path = directory / tool / benchmark / "runs.json"
            path.parent.mkdir(parents=True)
            runs = {f"{benchmark}/{index}": r for index, r in enumerate(records)}
            path.write_text(json.dumps({"runs": runs}))
    run_of_the_record = {"tools": {tool: {} for tool in dropped_by_tool}}
    return table.Results(directory, run_of_the_record, {}, ())


def test_the_dropped_edges_are_summed_per_tool_benchmark_and_class(tmp_path):
    results = recorded(
        tmp_path,
        {
            "pycg": {"micro": [{"status": "ok"}], "macro": [{"status": "ok"}]},
            "pyan3": {
                "micro": [
                    {"status": "ok", "dropped": {"b": 2, "a": 1}},
                    {"status": "ok", "dropped": {"b": 1200}},
                    {"status": "crash"},
                ],
                "macro": [{"status": "ok", "dropped": {}}],
            },
            "jarvis": {
                "micro": [{"status": "skipped"}],
                "macro": [{"status": "ok", "dropped": {"c": 3}}],
            },
        },
    )
    assert table.dropped_text(results).splitlines() == [
        "| Tool | Benchmark | Edges that its child script dropped | Edges |",
        "|---|---|---|---|",
        "| `pyan3` | micro | a | 1 |",
        "| `pyan3` | micro | b | 1,202 |",
        "| `jarvis` | macro | c | 3 |",
    ]
    assert (
        table.dropped(recorded(tmp_path / "none", {"pycg": {"micro": [], "macro": []}}))
        == []
    )


def test_the_readme_shows_the_dropped_edges_of_the_recorded_results():
    readme = (COMPARISON / "README.md").read_text(encoding="utf-8")
    headings = "| " + " | ".join(table.DROPPED_HEADINGS) + " |"
    if not (table.RESULTS / "run.json").is_file():
        assert headings not in readme
        return
    results = table.load()
    assert (table.dropped_text(results) in readme) == bool(table.dropped(results))
