import importlib.util
import os
import sys
from pathlib import Path

LIBRARY = "lib"
CODE_FLAVORS = frozenset({"function", "method", "staticmethod", "classmethod"})
DROPPED_NOT_DEFINED = "an end that the files do not define"
DROPPED_FLAVOR = "the target is not code: {flavor}"


def load_child():
    path = Path(__file__).resolve().with_name("child.py")
    spec = importlib.util.spec_from_file_location("comparison_child", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def hash_of_namespace_and_name(node):
    return hash((node.namespace, node.name))


def uses_of(request):
    sys.path.insert(0, os.path.join(request["checkout"], LIBRARY))
    from pyan.analyzer import CallGraphVisitor
    from pyan.node import Node

    Node.__hash__ = hash_of_namespace_and_name
    visitor = CallGraphVisitor(request["files"], root=request["package"])
    return [
        {
            "caller": source.get_name(),
            "caller_defined": bool(source.defined),
            "callee": target.get_name(),
            "callee_defined": bool(target.defined),
            "callee_flavor": target.flavor.value,
        }
        for source, targets in visitor.uses_edges.items()
        for target in targets
    ]


def convert(uses, request):
    graph, dropped = {}, {}
    for use in uses:
        assert isinstance(use["caller"], str) and isinstance(use["callee"], str), use
        if not (use["caller_defined"] and use["callee_defined"]):
            reason = DROPPED_NOT_DEFINED
        elif use["callee_flavor"] not in CODE_FLAVORS:
            reason = DROPPED_FLAVOR.format(flavor=use["callee_flavor"])
        else:
            graph.setdefault(use["caller"], set()).add(use["callee"])
            continue
        dropped[reason] = dropped.get(reason, 0) + 1
    graph = {caller: sorted(callees) for caller, callees in sorted(graph.items())}
    return graph, {"dropped": dict(sorted(dropped.items()))}


if __name__ == "__main__":
    raise SystemExit(load_child().main(sys.argv, uses_of, convert))
