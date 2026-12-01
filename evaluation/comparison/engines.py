#!/usr/bin/env python3
import argparse
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

COMPARISON = Path(__file__).resolve().parent
EVALUATION = COMPARISON.parent
ENGINE_PYTHON = "python"
ENGINE_RUST = "rust"
ENGINE_NOW = "now"
BENCHMARKS = ("micro", "macro")
SETS = (*BENCHMARKS, "scale")
STATUS_FINISHED = "ok"
STATUS_SKIPPED = "skipped"
MEASURES = ("outcome", "seconds", "peak_rss_mib", "graph_sha256")
DESCRIPTION = """Puts the Rust engine next to the last Python engine
(evaluation/comparison/README.md, "The Rust engine against the Python
engine").

    python3 -I evaluation/comparison/engines.py --python DIR... --rust DIR... \\
        [--now DIR...] [--write engines.json]

A DIR is a result of the runner: micro/runs.json and macro/runs.json with
their call graphs, and scale/PACKAGE.record.json. These three sets are what
the engines are compared on: what else a DIR holds (a tool's runs on the
DyPyBench set) is not read. --python and --rust take
the results of the two engines of one commit, which give byte-identical call
graphs; --now takes the results of the engine of this checkout, whose
graphs are not expected to be theirs. A DIR that does not exist holds no
result.

Fails when the results of an engine are of more than one commit, when the
Python and the Rust engine are not of the same commit, when two engines are
not measured on the same items, and when the call graphs of the Python and
the Rust engine differ on an item that both finish. Otherwise prints a row
per set and engine (the items that the engine finishes, then the summed
seconds and the largest peak MiB over the items that every engine
finishes), and --write writes the measures of every item."""


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


scale = load("scale_measure", EVALUATION / "scale" / "measure.py")
run = scale.run


class EnginesError(Exception):
    pass


def measures_of_run(directory, key, record):
    finished = record["status"] == STATUS_FINISHED
    graph = run.graph_file(directory, key)
    return {
        "outcome": scale.OUTCOME_FINISHED if finished else record["status"],
        "seconds": record.get("seconds"),
        "peak_rss_mib": record.get("peak_rss_mib"),
        "graph_sha256": hashlib.sha256(graph.read_bytes()).hexdigest()
        if finished
        else None,
    }


def results_of(directories):
    items, commits, limits = {}, set(), {}
    for directory in map(Path, directories):
        for benchmark in BENCHMARKS:
            path = directory / benchmark / "runs.json"
            if not path.is_file():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            commits.add(data["tool"]["commit"])
            limits.setdefault(benchmark, set()).add(
                (data["timeout"], data["memory_limit_mib"])
            )
            for key, record in data["runs"].items():
                assert key.startswith(f"{benchmark}/"), (path, key)
                assert key not in items, (directory, key)
                if record["status"] != STATUS_SKIPPED:
                    items[key] = measures_of_run(directory, key, record)
        for package, record in scale.records_in(directory).items():
            key = f"scale/{package}"
            assert key not in items, (directory, key)
            commits.add(record["tool"]["commit"])
            limits.setdefault("scale", set()).add(
                (record["timeout"], record["memory_cap_mib"])
            )
            items[key] = {measure: record[measure] for measure in MEASURES}
    return items, commits, limits


def compared(directories_by_engine):
    engines, items_by_engine = {}, {}
    for engine, directories in directories_by_engine.items():
        shown = ", ".join(map(str, directories))
        items, commits, limits = results_of(directories)
        if not items:
            raise EnginesError(f"{engine}: no result in {shown}")
        if len(commits) != 1:
            raise EnginesError(
                f"{engine}: the results in {shown} are of {len(commits)} commits"
            )
        engines[engine] = {"commit": commits.pop(), "limits": {}}
        for name, found in limits.items():
            if len(found) != 1:
                raise EnginesError(
                    f"{engine}: the {name} results in {shown} were measured "
                    f"under {len(found)} different limits"
                )
            timeout_seconds, memory_mib = found.pop()
            engines[engine]["limits"][name] = {
                "timeout_seconds": timeout_seconds,
                "memory_mib": memory_mib,
            }
        items_by_engine[engine] = items
    if engines[ENGINE_PYTHON]["commit"] != engines[ENGINE_RUST]["commit"]:
        raise EnginesError(
            f"the Python engine is of commit {engines[ENGINE_PYTHON]['commit']} "
            f"and the Rust engine of {engines[ENGINE_RUST]['commit']}: their "
            "graphs are the same only at one commit"
        )
    python, rust = items_by_engine[ENGINE_PYTHON], items_by_engine[ENGINE_RUST]
    for engine, items in items_by_engine.items():
        only_one = sorted(items.keys() ^ python.keys())
        if only_one:
            raise EnginesError(
                f"{engine} and {ENGINE_PYTHON} are not measured on the same "
                f"items: {len(only_one)} are of one alone, {only_one[0]} first"
            )
    differing = [
        key
        for key in sorted(python)
        if None not in (python[key]["graph_sha256"], rust[key]["graph_sha256"])
        and python[key]["graph_sha256"] != rust[key]["graph_sha256"]
    ]
    if differing:
        raise EnginesError(
            "the call graphs of the Python and the Rust engine differ on "
            f"{len(differing)} items: {', '.join(differing)}"
        )
    return {
        "engines": engines,
        "items": {
            key: {engine: items[key] for engine, items in items_by_engine.items()}
            for key in sorted(python)
        },
    }


def finished(measures):
    return measures["outcome"] == scale.OUTCOME_FINISHED


TABLE_HEADINGS = "| Set | Engine | Finished | Seconds | Peak MiB |"


def table(data):
    lines = [TABLE_HEADINGS, "|---|---|---|---|---|"]
    for name in SETS:
        items = [
            item for key, item in data["items"].items() if key.startswith(f"{name}/")
        ]
        if not items:
            continue
        by_every_engine = [item for item in items if all(map(finished, item.values()))]
        for engine, version in data["engines"].items():
            count = sum(finished(item[engine]) for item in items)
            seconds = sum(item[engine]["seconds"] for item in by_every_engine)
            peaks = [item[engine]["peak_rss_mib"] for item in by_every_engine]
            lines.append(
                f"| {name} | {engine} at {version['commit'][:10]} "
                f"| {count} of {len(items)} | {seconds:,.1f} "
                f"| {f'{max(peaks):,.0f}' if peaks else '-'} |"
            )
        lines.append(f"| {name} | every engine | {len(by_every_engine)} | | |")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=DESCRIPTION, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--python", type=Path, nargs="+", required=True)
    parser.add_argument("--rust", type=Path, nargs="+", required=True)
    parser.add_argument("--now", type=Path, nargs="+")
    parser.add_argument("--write", type=Path)
    args = parser.parse_args(argv)
    directories_by_engine = {ENGINE_PYTHON: args.python, ENGINE_RUST: args.rust}
    if args.now:
        directories_by_engine[ENGINE_NOW] = args.now
    try:
        data = compared(directories_by_engine)
    except (EnginesError, OSError) as error:
        print(f"engines.py: {error}", file=sys.stderr)
        return 1
    print(table(data))
    print(
        "the call graphs of the Python and the Rust engine at "
        f"{data['engines'][ENGINE_PYTHON]['commit'][:10]} are byte-identical "
        "on every item that both finish"
    )
    if args.write:
        args.write.write_text(run.dumps(data) + "\n", encoding="utf-8")
        print(f"written: {args.write}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
