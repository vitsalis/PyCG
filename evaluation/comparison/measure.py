#!/usr/bin/env python3
import argparse
import datetime
import functools
import importlib.util
import json
import os
import platform
import shutil
import sys
import tomllib
from pathlib import Path
from typing import NamedTuple

COMPARISON = Path(__file__).resolve().parent
EVALUATION = COMPARISON.parent
TOOLS_PATH = COMPARISON / "tools.toml"
SOURCE_REPOSITORY = "repository"
SOURCE_COMMIT = "commit"
SOURCE_IMAGE = "image"
KEYS_OF_EVERY_SOURCE = ("image", "python", "analyse", "source")
KEYS_BY_SOURCE = {
    SOURCE_REPOSITORY: (),
    SOURCE_COMMIT: ("commit",),
    SOURCE_IMAGE: ("directory", "pin"),
}
COMMIT_HASH_LENGTH = 40
HEXADECIMAL = frozenset("0123456789abcdef")
RUNS_AT_A_TIME = 1
STAMP = "tool.json"
RECORD = "run.json"
RECORDED_PATTERNS = (
    "result.json",
    "micro/runs.json",
    "macro/*.json",
    "dypybench/runs.json",
    "dypybench/recall.json",
)
SAME_FOR_EVERY_TOOL = ("harness", "benchmark_sha256", "limits")
OF_EACH_TOOL = ("pin", "image", "image_id", "date", "machine", "finished")
ITEMS_BY_BENCHMARK = {"micro": "cases", "macro": "projects"}
PROC_CPUINFO = Path("/proc/cpuinfo")
DESCRIPTION = """Measures one tool of the comparison
(evaluation/comparison/README.md) on the micro- and the macro-benchmark, and
gathers the measured tools into the files that are committed.

    python3 -I evaluation/comparison/measure.py field TOOL image
    python3 -I evaluation/comparison/measure.py run TOOL --checkout PATH \\
        --out OUT --memory-mib 16384 --image-id ID
    python3 -I evaluation/comparison/measure.py record OUT RECORD

TOOL is a table of tools.toml. `field` prints one of its values, or an empty
line where its source has none. `run` writes OUT/TOOL/: the call graphs and
runs.json of both benchmarks, result.json and tool.json (the tool's pin and
image, the machine, the date, the limits, the digest of the benchmark and
how many items of each benchmark the tool finished).
`record` writes the directory RECORD, in place of an earlier record there,
from the tools measured in OUT: of each its result.json, the runs.json of
both benchmarks and its macro-benchmark graphs, and one run.json for all."""


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


loop = load("evaluation_loop", EVALUATION / "common" / "loop.py")
run, score = loop.run, loop.score
gate = load("evaluation_gate", EVALUATION / "common" / "gate.py")
scale = load("scale_measure", EVALUATION / "scale" / "measure.py")


class MeasureError(Exception):
    pass


class Compared(NamedTuple):
    name: str
    image: str
    python: str
    analyse: Path
    source: str
    commit: str | None
    directory: str | None
    pin: str | None


def load_tools(path=TOOLS_PATH):
    tables = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    assert tables, f"{path} names no tool"
    tools = {}
    for name, table in tables.items():
        assert table.get("source") in KEYS_BY_SOURCE, (name, table.get("source"))
        keys = KEYS_OF_EVERY_SOURCE + KEYS_BY_SOURCE[table["source"]]
        assert sorted(table) == sorted(keys), (name, sorted(table), sorted(keys))
        assert all(isinstance(value, str) and value for value in table.values()), name
        tool = Compared(
            name,
            table["image"],
            table["python"],
            (EVALUATION.parent / table["analyse"]).resolve(),
            table["source"],
            table.get("commit"),
            table.get("directory"),
            table.get("pin"),
        )
        assert tool.analyse.is_file(), (name, tool.analyse)
        assert os.path.isabs(tool.python), (name, tool.python)
        if tool.source == SOURCE_COMMIT:
            assert len(tool.commit) == COMMIT_HASH_LENGTH, (name, tool.commit)
            assert set(tool.commit) <= HEXADECIMAL, (name, tool.commit)
        if tool.source == SOURCE_IMAGE:
            assert os.path.isabs(tool.directory), (name, tool.directory)
        tools[name] = tool
    return tools


def runner_tool_and_pin(tool, checkout):
    checkout = Path(checkout).resolve()
    version = run.git_version(checkout)
    if tool.source == SOURCE_REPOSITORY:
        if checkout != run.REPOSITORY:
            raise MeasureError(
                f"{tool.name} is this repository, {run.REPOSITORY}, not {checkout}"
            )
        if not (checkout / run.analyse.PROGRAM).is_file():
            raise MeasureError(
                f"{checkout} has no {run.analyse.PROGRAM}: run cargo build --release"
            )
        pin = version["commit"]
    elif tool.source == SOURCE_COMMIT:
        if version["commit"] != tool.commit:
            raise MeasureError(
                f"{checkout} is at {version['commit']}, not at the commit of "
                f"{tool.name}, {tool.commit}"
            )
        pin = tool.commit
    else:
        if checkout != Path(tool.directory).resolve():
            raise MeasureError(
                f"{tool.name} is in {tool.directory} of its image, not in {checkout}"
            )
        if not checkout.is_dir():
            raise MeasureError(
                f"no {checkout}: {tool.name} runs in its image, {tool.image}"
            )
        pin = tool.pin
    return run.Tool(tool.name, checkout, tool.python, tool.analyse), pin


def machine(cpuinfo=PROC_CPUINFO, meminfo=scale.PROC_MEMINFO):
    models = set()
    if Path(cpuinfo).is_file():
        for line in Path(cpuinfo).read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition(":")
            if name.strip() == "model name":
                models.add(value.strip())
    memory_kib = None
    if Path(meminfo).is_file():
        for line in Path(meminfo).read_text(encoding="ascii").splitlines():
            fields = line.split()
            if fields[0] == "MemTotal:":
                assert fields[2:] == ["kB"], line
                memory_kib = int(fields[1])
    return {
        "architecture": platform.machine(),
        "processors": sorted(models),
        "cpus": os.cpu_count(),
        "memory_mib": None if memory_kib is None else memory_kib // scale.KIB_PER_MIB,
        "system": platform.platform(),
    }


def finished(scores):
    counts = {}
    for benchmark, items in ITEMS_BY_BENCHMARK.items():
        statuses = [item["status"] for item in scores[benchmark][items].values()]
        counts[benchmark] = [statuses.count("ok"), len(statuses)]
    return counts


def measure(
    tool,
    checkout,
    out,
    memory_mib,
    timeout_seconds,
    image_id,
    cgroup_memory_max=scale.CGROUP_MEMORY_MAX,
    progress=functools.partial(print, flush=True),
):
    try:
        scale.check_headroom(memory_mib, cgroup_memory_max)
    except scale.MeasureError as error:
        raise MeasureError(str(error)) from error
    harness = run.git_version(run.REPOSITORY)
    if harness["commit"] is None:
        raise MeasureError(f"{run.REPOSITORY} is not a git checkout")
    if harness["dirty"]:
        raise MeasureError(f"{run.REPOSITORY} has changes; commit them")
    runner_tool, pin = runner_tool_and_pin(tool, checkout)
    try:
        scores = loop.measure(
            runner_tool,
            out,
            timeout_seconds=timeout_seconds,
            allow_dirty=tool.source == SOURCE_IMAGE,
            progress=progress,
            micro_workers=RUNS_AT_A_TIME,
            memory_limit_mib=memory_mib,
        )
    except run.DirtyCheckout as error:
        raise MeasureError(f"{error}; commit it") from error
    stamp = {
        "name": tool.name,
        "pin": pin,
        "image": tool.image,
        "image_id": image_id,
        "date": datetime.datetime.now(datetime.UTC).date().isoformat(),
        "machine": machine(),
        "harness": harness["commit"],
        "benchmark_sha256": gate.benchmark_digest(run.REPOSITORY),
        "limits": {
            "timeout_seconds": timeout_seconds,
            "memory_mib": memory_mib,
            "runs_at_a_time": RUNS_AT_A_TIME,
        },
        "finished": finished(scores),
    }
    path = Path(out) / tool.name / STAMP
    path.write_text(json.dumps(stamp, indent=1) + "\n", encoding="utf-8")
    return scores


def record(out, destination, tools):
    out, destination = Path(out), Path(destination)
    stamps = {}
    for name in tools:
        path = out / name / STAMP
        if path.is_file():
            stamps[name] = json.loads(path.read_text(encoding="utf-8"))
            assert stamps[name]["name"] == name, path
    if not stamps:
        raise MeasureError(f"{out} has no measured tool: run make eval-tools TOOL=")
    first = next(iter(stamps.values()))
    for key in SAME_FOR_EVERY_TOOL:
        differing = [name for name, stamp in stamps.items() if stamp[key] != first[key]]
        if differing:
            raise MeasureError(
                f"{', '.join(differing)}: measured with another {key} than "
                f"{first['name']}; measure them again"
            )
    if destination.exists():
        if not (destination / RECORD).is_file():
            raise MeasureError(f"{destination} exists and is not an earlier record")
        shutil.rmtree(destination)
    for name in stamps:
        for pattern in RECORDED_PATTERNS:
            found = sorted((out / name).glob(pattern))
            if not found:
                raise MeasureError(f"{out / name} has no {pattern}")
            for path in found:
                copy = destination / path.relative_to(out)
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, copy)
    data = {key: first[key] for key in SAME_FOR_EVERY_TOOL}
    data["tools"] = {
        name: {key: stamp[key] for key in OF_EACH_TOOL}
        for name, stamp in stamps.items()
    }
    text = json.dumps(data, indent=1) + "\n"
    (destination / RECORD).write_text(text, encoding="utf-8")
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=DESCRIPTION, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    tools = load_tools()
    commands = parser.add_subparsers(dest="command", required=True)
    showing = commands.add_parser("field", help="one value of a tool of tools.toml")
    showing.add_argument("tool", choices=tools)
    showing.add_argument("field", choices=Compared._fields[1:])
    measuring = commands.add_parser("run", help="measure one tool")
    measuring.add_argument("tool", choices=tools)
    measuring.add_argument("--checkout", type=Path, required=True)
    measuring.add_argument("--out", type=Path, required=True)
    measuring.add_argument("--memory-mib", type=int, required=True)
    measuring.add_argument("--image-id", required=True)
    measuring.add_argument("--timeout", type=float, default=run.TIMEOUT_SECONDS_DEFAULT)
    recording = commands.add_parser("record", help="gather the measured tools")
    recording.add_argument("out", type=Path)
    recording.add_argument("record", type=Path)
    args = parser.parse_args(argv)
    if args.command == "field":
        value = getattr(tools[args.tool], args.field)
        print("" if value is None else value)
        return 0
    try:
        if args.command == "record":
            data = record(args.out, args.record, tools)
            print(f"recorded {', '.join(data['tools'])}: {args.record}")
            return 0
        scores = measure(
            tools[args.tool],
            args.checkout,
            args.out,
            args.memory_mib,
            args.timeout,
            args.image_id,
        )
    except (MeasureError, OSError) as error:
        print(f"measure.py: {error}", file=sys.stderr)
        return 1
    print("\n".join(loop.summary_lines(scores)))
    for benchmark, (count, total) in finished(scores).items():
        print(f"finished, {benchmark}: {count} of {total}")
    print(f"result: {args.out / args.tool / 'result.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
