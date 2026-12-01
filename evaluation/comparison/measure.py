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
SCALE_RECORD = "scale.json"
ENGINES_RECORD = "engines.json"
CONVERTER = "converter"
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
    python3 -I evaluation/comparison/measure.py scale TOOL --checkout PATH \\
        --package rich --out OUT --memory-mib 16384 --image-id ID
    python3 -I evaluation/comparison/measure.py record OUT RECORD

TOOL is a table of tools.toml. `field` prints one of its values, or an empty
line where its source has none. `run` writes OUT/TOOL/: the call graphs and
runs.json of both benchmarks, result.json and tool.json (the tool's pin and
image, the machine, the date, the limits, the digest of the benchmark and
how many items of each benchmark the tool finished).
`scale` measures the tool on one package of the scale set
(evaluation/scale/README.md) and writes OUT/TOOL/scale/: the call graph and
PACKAGE.record.json.
`record` writes the directory RECORD, in place of an earlier record there,
from the tools measured in OUT: of each its result.json, the runs.json of
both benchmarks, its macro-benchmark graphs and scale.json (its records of
the scale set, by package), then one run.json for all and engines.json
(evaluation/comparison/engines.py). run.json names the commit whose harness
measured the tools, `harness`, the commit whose rules the tools' graphs
follow, `converter` (the harness, unless convert.py applied the rules of a
later commit to the measured graphs), and the commit of the checkout that
writes the record, `recorder`: OUT may hold what an earlier commit
measured."""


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


def measure_scale(
    tool,
    checkout,
    project,
    out,
    memory_mib,
    timeout_seconds,
    image_id,
    cgroup_memory_max=scale.CGROUP_MEMORY_MAX,
):
    harness = run.git_version(run.REPOSITORY)
    if harness["commit"] is None:
        raise MeasureError(f"{run.REPOSITORY} is not a git checkout")
    if harness["dirty"]:
        raise MeasureError(f"{run.REPOSITORY} has changes; commit them")
    runner_tool, pin = runner_tool_and_pin(tool, checkout)
    version = run.git_version(runner_tool.checkout)
    if tool.source != SOURCE_IMAGE and version["dirty"]:
        raise MeasureError(f"{runner_tool.checkout} has changes; commit them")
    measured_as = {
        "name": tool.name,
        "pin": pin,
        "image_id": image_id,
        "harness": harness["commit"],
        **version,
    }
    try:
        return scale.measure(
            runner_tool,
            measured_as,
            project,
            out,
            memory_mib,
            timeout_seconds,
            cgroup_memory_max,
        )
    except scale.MeasureError as error:
        raise MeasureError(str(error)) from error


def scale_records(out, stamp, packages):
    name, records = stamp["name"], {}
    stamped = (
        stamp["harness"],
        stamp["image_id"],
        stamp["limits"]["timeout_seconds"],
        stamp["limits"]["memory_mib"],
    )
    for package in packages:
        path = scale.record_path(out, name, package)
        if not path.is_file():
            raise MeasureError(
                f"{name} is not measured on {package} of the scale set: run "
                f"make eval-tools-scale TOOL={name} NAME={package}"
            )
        record = scale.read_record(path)
        assert record["package"] == package, path
        measured_as = (
            record["tool"]["harness"],
            record["tool"]["image_id"],
            record["timeout"],
            record["memory_cap_mib"],
        )
        if measured_as != stamped:
            raise MeasureError(
                f"{name}: {package} of the scale set and the benchmarks were "
                "measured at different commits, images or limits; measure "
                "them again"
            )
        records[package] = record
    return records


def record(out, destination, tools, scale_packages):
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
    for stamp in stamps.values():
        stamp.setdefault(CONVERTER, stamp["harness"])
    for key in (*SAME_FOR_EVERY_TOOL, CONVERTER):
        differing = [name for name, stamp in stamps.items() if stamp[key] != first[key]]
        if differing:
            raise MeasureError(
                f"{', '.join(differing)}: measured with another {key} than "
                f"{first['name']}; measure them again"
            )
    recorder = run.git_version(run.REPOSITORY)
    if recorder["commit"] is None:
        raise MeasureError(f"{run.REPOSITORY} is not a git checkout")
    scale_by_tool = {
        name: scale_records(out, stamp, scale_packages)
        for name, stamp in stamps.items()
    }
    engines = out / ENGINES_RECORD
    if not engines.is_file():
        raise MeasureError(
            f"{out} has no {ENGINES_RECORD}: run make eval-engines-record"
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
        text = json.dumps(scale_by_tool[name], indent=1) + "\n"
        (destination / name / SCALE_RECORD).write_text(text, encoding="utf-8")
    shutil.copyfile(engines, destination / ENGINES_RECORD)
    data = {key: first[key] for key in (*SAME_FOR_EVERY_TOOL, CONVERTER)}
    data["recorder"] = {key: recorder[key] for key in ("commit", "dirty")}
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
    scaling = commands.add_parser("scale", help="measure one tool on a large package")
    scaling.add_argument("tool", choices=tools)
    scaling.add_argument("--checkout", type=Path, required=True)
    scaling.add_argument("--package", required=True)
    scaling.add_argument("--out", type=Path, required=True)
    scaling.add_argument("--memory-mib", type=int, required=True)
    scaling.add_argument("--image-id", required=True)
    scaling.add_argument("--timeout", type=float, default=run.TIMEOUT_SECONDS_DEFAULT)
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
            packages = scale.projects.load_projects()
            data = record(args.out, args.record, tools, packages)
            print(f"recorded {', '.join(data['tools'])}: {args.record}")
            return 0
        if args.command == "scale":
            packages = scale.projects.load_projects()
            if args.package not in packages:
                raise MeasureError(
                    f"{args.package} is not in the scale set: "
                    f"{', '.join(sorted(packages))}"
                )
            result = measure_scale(
                tools[args.tool],
                args.checkout,
                packages[args.package],
                args.out,
                args.memory_mib,
                args.timeout,
                args.image_id,
            )
            print(scale.report(result))
            print(f"record: {scale.record_path(args.out, args.tool, args.package)}")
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
