import importlib
import importlib.util
import json
import os
import re
import sys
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


child = load_child()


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


def classes_of(files, root):
    modules, classes, functions = child.definitions(files, root)
    return classes - modules - functions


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
    raise SystemExit(child.main(sys.argv, native_of, convert))
