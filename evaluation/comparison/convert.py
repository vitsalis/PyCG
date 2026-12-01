#!/usr/bin/env python3
import argparse
import hashlib
import importlib.util
import json
import shutil
import sys
from pathlib import Path

COMPARISON = Path(__file__).resolve().parent
EVALUATION = COMPARISON.parent
BENCHMARKS_WITH_RUNS = ("micro", "macro", "dypybench")
DESCRIPTION = """Applies this commit's rule for the adapted tools' graphs
to measured results, and scores them again without a run
(evaluation/comparison/README.md, "Results").

    python3 -I evaluation/comparison/convert.py OUT CONVERTED

OUT holds the tools that `make eval-tools`, `make eval-tools-scale` and
`make eval-tools-dypybench` measured; CONVERTED is written as a copy of it.
In the copy, the graph of every finished run of a tool that has a child
script of its own loses the edges whose callee is a module of the analysed
files, as child.py drops them when the tool runs, and the run's record
counts them as dropped. Then every tool is scored again by the unchanged
scorer: result.json, the found edges of dypybench/recall.json, and the
edges and the SHA-256 of the graph in each record of the scale set. The
status, the seconds and the peak memory of every run stay as measured, and
each tool.json names this commit as the converter."""


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


child = load("comparison_child", COMPARISON / "child.py")
measure = load("comparison_measure", COMPARISON / "measure.py")
recall = load("dypybench_recall", EVALUATION / "dypybench" / "recall.py")
run, score, scale = measure.run, measure.score, measure.scale


class ConvertError(Exception):
    pass


def sources_of(key, sets):
    benchmark, _, name = key.partition("/")
    if benchmark == "micro":
        case = score.SNIPPETS / name
        files, root = sorted(case.rglob("*.py")), case
    elif benchmark == "dypybench":
        project = sets[benchmark][name]
        files, root = recall.inputs.source_files(project), project.root
    else:
        project = sets[benchmark][name]
        files, root = project.source_files(), project.root
    if not files:
        raise ConvertError(
            f"{key} has no Python source here: run make eval-inputs and "
            "make eval-dypybench-inputs"
        )
    return files, root


def convert_graph(tool_dir, key, sets):
    path = run.graph_file(tool_dir, key)
    graph = json.loads(path.read_text(encoding="utf-8"))
    kept, to_modules = child.without_module_callees(graph, *sources_of(key, sets))
    path.write_text(child.graph_text(kept), encoding="utf-8")
    return to_modules


def count_dropped(record, to_modules):
    if to_modules:
        dropped = record.get("dropped", {})
        dropped[child.DROPPED_MODULE] = (
            dropped.get(child.DROPPED_MODULE, 0) + to_modules
        )
        record["dropped"] = dropped


def convert_tool(tool_dir, sets):
    for benchmark in BENCHMARKS_WITH_RUNS:
        path = tool_dir / benchmark / "runs.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        for key, record in data["runs"].items():
            if record["status"] == "ok":
                count_dropped(record, convert_graph(tool_dir, key, sets))
        path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    for path in sorted((tool_dir / "scale").glob("*.record.json")):
        record = scale.read_record(path)
        if record["outcome"] != scale.OUTCOME_FINISHED:
            continue
        key = f"scale/{record['package']}"
        count_dropped(record["run"], convert_graph(tool_dir, key, sets))
        written = run.graph_file(tool_dir, key).read_bytes()
        record["graph_sha256"] = hashlib.sha256(written).hexdigest()
        record["edges"] = scale.edge_count(json.loads(written))
        path.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")


def score_again(tool_dir, stamp, mapped):
    scores = score.tool_results(tool_dir)
    if measure.finished(scores) != stamp["finished"]:
        raise ConvertError(
            f"{tool_dir.name}: the scorer finds other finished items than "
            "the measurement recorded"
        )
    (tool_dir / "result.json").write_text(score.dumps(scores) + "\n", encoding="utf-8")
    path = tool_dir / recall.BENCHMARK / recall.RECALL
    data = json.loads(path.read_text(encoding="utf-8"))
    for name, row in data["projects"].items():
        if recall.counts(mapped[name]) != {
            key: row[key] for key in ("traced", "set_apart", "mapped")
        }:
            raise ConvertError(
                f"{name}: the traces map to other edges here than where "
                f"{tool_dir.name} was measured"
            )
        if row["status"] == "ok":
            key = f"{recall.BENCHMARK}/{name}"
            graph = score.check.load_graph(run.graph_file(tool_dir, key))
            row["found"] = recall.found(mapped[name], graph)
    data["finished"] = recall.summed(
        [row for row in data["projects"].values() if "found" in row],
        ("mapped", "found"),
    )
    path.write_text(score.dumps(data) + "\n", encoding="utf-8")


def convert(out, destination, tools, sets, mapped):
    out, destination = Path(out), Path(destination)
    converter = run.git_version(run.REPOSITORY)
    if converter["commit"] is None:
        raise ConvertError(f"{run.REPOSITORY} is not a git checkout")
    if converter["dirty"]:
        raise ConvertError(f"{run.REPOSITORY} has changes; commit them")
    measured = [name for name in tools if (out / name / measure.STAMP).is_file()]
    if not measured:
        raise ConvertError(f"{out} has no measured tool")
    if destination.exists():
        raise ConvertError(f"{destination} exists")
    for name in measured:
        tool_dir = destination / name
        shutil.copytree(out / name, tool_dir)
        stamp_path = tool_dir / measure.STAMP
        stamp = json.loads(stamp_path.read_text(encoding="utf-8"))
        if tools[name].analyse != run.ANALYSE:
            convert_tool(tool_dir, sets)
        score_again(tool_dir, stamp, mapped)
        stamp[measure.CONVERTER] = converter["commit"]
        stamp_path.write_text(json.dumps(stamp, indent=1) + "\n", encoding="utf-8")
    engines = out / measure.ENGINES_RECORD
    if engines.is_file():
        shutil.copyfile(engines, destination / measure.ENGINES_RECORD)
    return measured


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=DESCRIPTION, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("out", type=Path)
    parser.add_argument("converted", type=Path)
    args = parser.parse_args(argv)
    try:
        dypybench, mapped = recall.map_set(recall.inputs.COMMITTED)
        sets = {
            "macro": run.projects.load_projects(),
            "scale": scale.projects.load_projects(),
            "dypybench": dypybench,
        }
        measured = convert(args.out, args.converted, measure.load_tools(), sets, mapped)
    except (ConvertError, measure.MeasureError, OSError, ValueError) as error:
        print(f"convert.py: {error}", file=sys.stderr)
        return 1
    print(f"converted {', '.join(measured)}: {args.converted}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
