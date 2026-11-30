import importlib.util
import os
import sys
from pathlib import Path


def load_child():
    path = Path(__file__).resolve().with_name("child.py")
    spec = importlib.util.spec_from_file_location("comparison_child", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def output_of(request):
    sys.path.insert(0, os.path.abspath(request["checkout"]))
    from pycg import utils
    from pycg.pycg import CallGraphGenerator

    generator = CallGraphGenerator(
        request["entry_points"],
        request["package"],
        -1,
        utils.constants.CALL_GRAPH_OP,
    )
    generator.analyze()
    return generator.output()


def convert(output, request):
    graph = {caller: sorted(set(callees)) for caller, callees in sorted(output.items())}
    return graph, {}


if __name__ == "__main__":
    raise SystemExit(load_child().main(sys.argv, output_of, convert))
