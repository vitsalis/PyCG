import ast
import json
import os
import resource
import sys
import time
import traceback
import warnings
from pathlib import Path

HASH_SEED = "0"
INTERPRETER_FLAGS_ISOLATED = ("-S", "-s", "-P", "-B")
STATUS = Path("/proc/self/status")
RU_MAXRSS_UNITS_PER_MIB = 1 << 20 if sys.platform == "darwin" else 1 << 10
KIB_PER_MIB = 1 << 10
DROPPED_MODULE = "the callee is a module of the files"


def peak_rss_mib():
    if sys.platform.startswith("linux"):
        for line in STATUS.read_text().splitlines():
            name, _, value = line.partition(":")
            if name == "VmHWM":
                return round(int(value.split()[0]) / KIB_PER_MIB, 1)
        raise AssertionError(f"{STATUS} has no VmHWM")
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / RU_MAXRSS_UNITS_PER_MIB, 1)


def where(error, checkout):
    frames = traceback.extract_tb(error.__traceback__)
    if not frames:
        return ""
    inside = [f for f in frames if f.filename.startswith(checkout + os.sep)]
    frame = (inside or frames)[-1]
    path = os.path.relpath(frame.filename, checkout) if inside else frame.filename
    return f"{path}:{frame.lineno} in {frame.name}"


def module_name(path, root):
    parts = list(Path(path).resolve().relative_to(Path(root).resolve()).parts)
    parts[-1] = parts[-1].removesuffix(".py")
    if parts[-1] == "__init__" and len(parts) > 1:
        parts.pop()
    return ".".join(parts)


def add_definitions(node, scope, classes, functions):
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = f"{scope}.{child.name}"
            (classes if isinstance(child, ast.ClassDef) else functions).add(name)
            add_definitions(child, name, classes, functions)
        else:
            add_definitions(child, scope, classes, functions)


def definitions(files, root):
    modules, classes, functions = set(), set(), set()
    for path in files:
        module = module_name(path, root)
        modules.add(module)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(Path(path).read_bytes())
        except SyntaxError:
            continue
        add_definitions(tree, module, classes, functions)
    return modules, classes, functions


def without_module_callees(graph, files, root):
    modules, _, functions = definitions(files, root)
    modules_alone = modules - functions
    kept = {
        caller: [callee for callee in callees if callee not in modules_alone]
        for caller, callees in graph.items()
    }
    dropped = sum(len(graph[caller]) - len(kept[caller]) for caller in graph)
    return kept, dropped


def graph_text(graph):
    return json.dumps(graph, indent=1, sort_keys=True) + "\n"


def main(argv, native_of, convert):
    if os.environ.get("PYTHONHASHSEED") != HASH_SEED:
        os.execve(
            sys.executable,
            [sys.executable, *INTERPRETER_FLAGS_ISOLATED, *argv],
            {"PYTHONHASHSEED": HASH_SEED},
        )
    request = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    start = time.perf_counter()
    try:
        native = native_of(request)
        result = {"status": "ok"}
    except (Exception, SystemExit) as error:
        native = None
        message = str(error).splitlines()[0] if str(error) else ""
        result = {
            "status": "crash",
            "error": f"{type(error).__name__}: {message}",
            "where": where(error, os.path.abspath(request["checkout"])),
        }
    result["seconds"] = round(time.perf_counter() - start, 3)
    if native is not None:
        graph, counts = convert(native, request)
        graph, to_modules = without_module_callees(
            graph, request["files"], request["package"]
        )
        if to_modules:
            counts["dropped"] = counts.get("dropped", {}) | {DROPPED_MODULE: to_modules}
        result |= counts
        Path(request["graph"]).write_text(graph_text(graph), encoding="utf-8")
    result["peak_rss_mib"] = peak_rss_mib()
    Path(request["result"]).write_text(json.dumps(result) + "\n", encoding="utf-8")
    return 0
