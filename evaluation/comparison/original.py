import json
import os
import resource
import sys
import time
import traceback
from pathlib import Path

HASH_SEED = "0"
INTERPRETER_FLAGS_ISOLATED = ("-S", "-s", "-P", "-B")
STATUS = Path("/proc/self/status")
RU_MAXRSS_UNITS_PER_MIB = 1 << 20 if sys.platform == "darwin" else 1 << 10
KIB_PER_MIB = 1 << 10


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


def analyse(request):
    checkout = os.path.abspath(request["checkout"])
    sys.path.insert(0, checkout)
    start = time.perf_counter()
    try:
        from pycg import utils
        from pycg.pycg import CallGraphGenerator

        generator = CallGraphGenerator(
            request["entry_points"],
            request["package"],
            -1,
            utils.constants.CALL_GRAPH_OP,
        )
        generator.analyze()
        output = generator.output()
        graph = {
            caller: sorted(set(callees)) for caller, callees in sorted(output.items())
        }
        result = {"status": "ok"}
    except (Exception, SystemExit) as error:
        graph = None
        message = str(error).splitlines()[0] if str(error) else ""
        result = {
            "status": "crash",
            "error": f"{type(error).__name__}: {message}",
            "where": where(error, checkout),
        }
    result["seconds"] = round(time.perf_counter() - start, 3)
    result["peak_rss_mib"] = peak_rss_mib()
    return result, graph


def main(argv):
    if os.environ.get("PYTHONHASHSEED") != HASH_SEED:
        os.execve(
            sys.executable,
            [sys.executable, *INTERPRETER_FLAGS_ISOLATED, *argv],
            {"PYTHONHASHSEED": HASH_SEED},
        )
    request = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    result, graph = analyse(request)
    if graph is not None:
        text = json.dumps(graph, indent=1, sort_keys=True) + "\n"
        Path(request["graph"]).write_text(text, encoding="utf-8")
    Path(request["result"]).write_text(json.dumps(result) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
