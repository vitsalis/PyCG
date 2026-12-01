import ast
import importlib
import importlib.util
import json
import os
import re
import sys
import warnings
from pathlib import Path

SOURCE = "src"
LIBRARY = "lib"
NATIVE = "jarvis.json"
BUILTIN_TYPE_NAMES = {"<str>": "str", "<list>": "list", "<int>": "int", "<map>": "dict"}
BUILTIN_TYPE = re.compile(r"^(<str>|<list>|<int>|<map>)(?=\.|$)")
BENCHMARK_NAME_PART = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_]*|<lambda[0-9]+>|<builtin>|<\*\*Py\w+\*\*>)$"
)
DROPPED_CLASS = "the callee is a class of the files"


def load_child():
    path = Path(__file__).resolve().with_name("child.py")
    spec = importlib.util.spec_from_file_location("comparison_child", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def native_of(request):
    checkout = request["checkout"]
    sys.path[:0] = [os.path.join(checkout, SOURCE), os.path.join(checkout, LIBRARY)]
    native = Path(request["result"]).with_name(NATIVE)
    sys.argv = [
        "jarvis_cli.py",
        *request["entry_points"],
        "--package",
        request["package"],
        "-o",
        str(native),
    ]
    importlib.import_module("importlib.metadata")
    importlib.import_module("jarvis_cli").main()
    return json.loads(native.read_text(encoding="utf-8"))


def benchmark_name(written):
    renamed = BUILTIN_TYPE.sub(
        lambda match: f"<builtin>.{BUILTIN_TYPE_NAMES[match[1]]}", written
    )
    is_benchmark_name = all(
        BENCHMARK_NAME_PART.match(part) for part in renamed.split(".")
    )
    return renamed, is_benchmark_name


def module_name(path, root):
    parts = list(Path(path).resolve().relative_to(Path(root).resolve()).parts)
    parts[-1] = parts[-1].removesuffix(".py")
    if parts[-1] == "__init__" and len(parts) > 1:
        parts.pop()
    return ".".join(parts)


def add_definitions(node, scope, classes, others):
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = f"{scope}.{child.name}"
            (classes if isinstance(child, ast.ClassDef) else others).add(name)
            add_definitions(child, name, classes, others)
        else:
            add_definitions(child, scope, classes, others)


def classes_of(files, root):
    classes, others = set(), set()
    for path in files:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(Path(path).read_bytes())
        except SyntaxError:
            continue
        module = module_name(path, root)
        others.add(module)
        add_definitions(tree, module, classes, others)
    return classes - others


def convert(native, request):
    classes = classes_of(request["files"], request["package"])
    graph, dropped, renamed, unmapped = {}, 0, 0, 0
    for caller, callees in native.items():
        assert isinstance(callees, list), caller
        assert all(isinstance(callee, str) for callee in callees), caller
        source, source_is_benchmark_name = benchmark_name(caller)
        graph.setdefault(source, set())
        for callee in callees:
            target, target_is_benchmark_name = benchmark_name(callee)
            if target in classes:
                dropped += 1
                continue
            renamed += source != caller or target != callee
            unmapped += not (source_is_benchmark_name and target_is_benchmark_name)
            graph[source].add(target)
    graph = {caller: sorted(callees) for caller, callees in sorted(graph.items())}
    counts = {
        "dropped": {DROPPED_CLASS: dropped} if dropped else {},
        "renamed": renamed,
        "unmapped": unmapped,
    }
    return graph, counts


if __name__ == "__main__":
    raise SystemExit(load_child().main(sys.argv, native_of, convert))
