#!/usr/bin/env python3
import json
import statistics
import sys
import textwrap
from pathlib import Path
from typing import NamedTuple

COMPARISON = Path(__file__).resolve().parent
RESULTS = COMPARISON / "results"
MODE = "normalised"
LINE_WIDTH = 80
SCALE_OUTCOME_FINISHED = "finished"
USAGE = """usage: python3 -I evaluation/comparison/table.py [RESULTS]

Prints the table of the comparison, a row per tool, from the files that
`make eval-tools-record` writes (default: evaluation/comparison/results).
After it: each tool's precision and recall inside the package, and its
largest time and memory, on the macro-benchmark packages that every tool
finishes; then the edges that the tools' child scripts dropped, if any."""


class Results(NamedTuple):
    directory: Path
    run: dict
    scores: dict
    macro_packages_finished_by_every_tool: tuple


def finished(items):
    return [name for name, item in items.items() if item["status"] == "ok"]


def load(directory=RESULTS):
    directory = Path(directory)
    run = json.loads((directory / "run.json").read_text(encoding="utf-8"))
    scores = {
        tool: json.loads((directory / tool / "result.json").read_text(encoding="utf-8"))
        for tool in run["tools"]
    }
    first = next(iter(scores.values()))
    for tool, scored in scores.items():
        assert scored["scorer"]["table"] == first["scorer"]["table"], tool
        assert scored["micro"]["cases"].keys() == first["micro"]["cases"].keys(), tool
        assert scored["macro"]["projects"].keys() == first["macro"]["projects"].keys()
        for benchmark, items in (("micro", "cases"), ("macro", "projects")):
            counted = [
                len(finished(scored[benchmark][items])),
                len(first[benchmark][items]),
            ]
            assert run["tools"][tool]["finished"][benchmark] == counted, (tool, counted)
    by_every_tool = tuple(
        package
        for package in first["macro"]["projects"]
        if all(
            scored["macro"]["projects"][package]["status"] == "ok"
            for scored in scores.values()
        )
    )
    return Results(directory, run, scores, by_every_tool)


def ratio(numerator, denominator):
    return "-" if denominator == 0 else f"{numerator / denominator:.3f}"


def finished_of(benchmark):
    def cell(results, tool):
        count, total = results.run["tools"][tool]["finished"][benchmark]
        return f"{count} of {total}"

    return cell


def micro_count(results, tool, field):
    cases = results.scores[tool]["micro"]["cases"]
    return sum(cases[case][MODE][field] for case in finished(cases))


def micro_precision(results, tool):
    tp, fp = (micro_count(results, tool, field) for field in ("tp", "fp"))
    return ratio(tp, tp + fp)


def micro_recall(results, tool):
    tp, fn = (micro_count(results, tool, field) for field in ("tp", "fn"))
    return ratio(tp, tp + fn)


def macro_count(results, tool, edge_set, field):
    projects = results.scores[tool]["macro"]["projects"]
    return sum(projects[name][MODE][edge_set][field] for name in finished(projects))


def macro_precision(edge_set):
    def cell(results, tool):
        tp, found = (macro_count(results, tool, edge_set, f) for f in ("tp", "tool"))
        return ratio(tp, found)

    return cell


def macro_recall(edge_set):
    def cell(results, tool):
        tp, truth = (macro_count(results, tool, edge_set, f) for f in ("tp", "truth"))
        return ratio(tp, truth)

    return cell


def macro_median(field, precision):
    def cell(results, tool):
        runs = results.scores[tool]["macro_runs"]["runs"]
        values = [
            runs[f"macro/{package}"][field]
            for package in results.macro_packages_finished_by_every_tool
        ]
        return f"{statistics.median(values):,.{precision}f}" if values else "-"

    return cell


def macro_largest(field, precision):
    def cell(results, tool):
        runs = results.scores[tool]["macro_runs"]["runs"]
        packages = results.macro_packages_finished_by_every_tool
        if not packages:
            return "-"
        package = max(packages, key=lambda name: runs[f"macro/{name}"][field])
        return f"{runs[f'macro/{package}'][field]:,.{precision}f} ({package})"

    return cell


def macro_count_of_every_tool(results, tool, field):
    projects = results.scores[tool]["macro"]["projects"]
    return sum(
        projects[package][MODE]["inside"][field]
        for package in results.macro_packages_finished_by_every_tool
    )


def macro_precision_of_every_tool(results, tool):
    tp, found = (macro_count_of_every_tool(results, tool, f) for f in ("tp", "tool"))
    return ratio(tp, found)


def macro_recall_of_every_tool(results, tool):
    tp, truth = (macro_count_of_every_tool(results, tool, f) for f in ("tp", "truth"))
    return ratio(tp, truth)


def dypybench(results, tool):
    path = results.directory / tool / "dypybench" / "recall.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    recorded = results.run["tools"][tool]
    assert data["limits"] == results.run["limits"], tool
    assert data["harness"] == results.run["harness"], tool
    assert data["tool"]["image_id"] == recorded["image_id"], tool
    assert len(data["projects"]) == data["set"], tool
    return data


def dypybench_finished(results, tool):
    data = dypybench(results, tool)
    return f"{data['finished']['projects']} of {data['set']}"


def dypybench_recall(edge_set):
    def cell(results, tool):
        summed = dypybench(results, tool)["finished"]
        return ratio(summed["found"][edge_set], summed["mapped"][edge_set])

    return cell


def scale_records(results, tool):
    path = results.directory / tool / "scale.json"
    records = json.loads(path.read_text(encoding="utf-8"))
    limits = results.run["limits"]
    for package, record in records.items():
        measured_under = (record["timeout"], record["memory_cap_mib"])
        assert measured_under == (limits["timeout_seconds"], limits["memory_mib"]), (
            tool,
            package,
        )
        assert record["tool"]["image_id"] == results.run["tools"][tool]["image_id"], (
            tool,
            package,
        )
    return records


def scale_finished(record):
    return record["outcome"] == SCALE_OUTCOME_FINISHED


def scale_packages_finished_by_every_tool(results):
    by_tool = {tool: scale_records(results, tool) for tool in results.run["tools"]}
    first = next(iter(by_tool.values()))
    for tool, records in by_tool.items():
        assert records.keys() == first.keys(), tool
    return [
        package
        for package in first
        if all(scale_finished(records[package]) for records in by_tool.values())
    ]


def scale_finished_of(results, tool):
    records = scale_records(results, tool).values()
    return f"{sum(map(scale_finished, records))} of {len(records)}"


COLUMNS = (
    ("Tool", lambda results, tool: f"`{tool}`"),
    ("Micro finished", finished_of("micro")),
    ("Micro P", micro_precision),
    ("Micro R", micro_recall),
    ("Macro finished", finished_of("macro")),
    ("Inside P", macro_precision("inside")),
    ("Inside R", macro_recall("inside")),
    ("Outside P", macro_precision("outside")),
    ("Outside R", macro_recall("outside")),
    ("Seconds", macro_median("seconds", 2)),
    ("Peak MiB", macro_median("peak_rss_mib", 1)),
    ("Large finished", scale_finished_of),
    ("DyPyBench finished", dypybench_finished),
    ("DyPyBench inside R", dypybench_recall("inside")),
    ("DyPyBench all R", dypybench_recall("all")),
)


def caption(results):
    limits = results.run["limits"]
    return (
        f"Measured at commit {results.run['harness'][:10]}, each run under "
        f"{limits['timeout_seconds']:,.0f} s and "
        f"{limits['memory_mib']:,} MiB. Finished: the cases of the "
        "micro-benchmark and the packages of the macro-benchmark that the tool "
        "finishes; its precision and recall are over those alone. Inside and "
        "outside: the edges of the macro-benchmark, by where the callee is. "
        "Seconds and peak MiB: the median over the "
        f"{len(results.macro_packages_finished_by_every_tool)} packages of the "
        "macro-benchmark that every tool of the table finishes. Large: the "
        "packages of the scale set that the tool finishes; the set has no "
        "ground truth, and every tool of the table finishes only "
        f"{len(scale_packages_finished_by_every_tool(results))} of them, too "
        "few for a time or a memory. DyPyBench: "
        "the projects of the DyPyBench set that the tool finishes, and its "
        "recall against their traces, on the edges whose callee is inside the "
        "project and on all mapped edges."
    )


def text(results):
    lines = textwrap.wrap(caption(results), LINE_WIDTH, break_on_hyphens=False)
    lines += ["", "| " + " | ".join(heading for heading, _ in COLUMNS) + " |"]
    lines.append("|" + "---|" * len(COLUMNS))
    for tool in results.run["tools"]:
        cells = [cell(results, tool) for _, cell in COLUMNS]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


EVERY_TOOL_COLUMNS = (
    ("Tool", lambda results, tool: f"`{tool}`"),
    ("Inside P", macro_precision_of_every_tool),
    ("Inside R", macro_recall_of_every_tool),
    ("Largest seconds", macro_largest("seconds", 2)),
    ("Largest peak MiB", macro_largest("peak_rss_mib", 0)),
)


def every_tool_text(results):
    lines = ["| " + " | ".join(heading for heading, _ in EVERY_TOOL_COLUMNS) + " |"]
    lines.append("|" + "---|" * len(EVERY_TOOL_COLUMNS))
    for tool in results.run["tools"]:
        cells = [cell(results, tool) for _, cell in EVERY_TOOL_COLUMNS]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


DROPPED_BENCHMARKS = ("micro", "macro")
DROPPED_HEADINGS = ("Tool", "Benchmark", "Edges that its child script dropped", "Edges")


def dropped(results):
    rows = []
    for tool in results.run["tools"]:
        for benchmark in DROPPED_BENCHMARKS:
            path = results.directory / tool / benchmark / "runs.json"
            runs = json.loads(path.read_text(encoding="utf-8"))["runs"]
            counts = {}
            for record in runs.values():
                for reason, count in record.get("dropped", {}).items():
                    counts[reason] = counts.get(reason, 0) + count
            rows += [
                (f"`{tool}`", benchmark, reason, f"{count:,}")
                for reason, count in sorted(counts.items())
            ]
    return rows


def dropped_text(results):
    lines = ["| " + " | ".join(DROPPED_HEADINGS) + " |"]
    lines.append("|" + "---|" * len(DROPPED_HEADINGS))
    lines += ["| " + " | ".join(row) + " |" for row in dropped(results)]
    return "\n".join(lines)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) > 1 or argv[:1] in (["-h"], ["--help"]):
        print(USAGE, file=sys.stderr)
        return 2
    directory = Path(*argv[:1] or [RESULTS])
    if not (directory / "run.json").is_file():
        print(
            f"table.py: {directory} has no run.json: make eval-tools-record writes it",
            file=sys.stderr,
        )
        return 1
    results = load(directory)
    print(text(results))
    print("\n" + every_tool_text(results))
    if dropped(results):
        print("\n" + dropped_text(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
