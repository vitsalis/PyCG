import importlib.util
import json
import sys
from pathlib import Path

import pytest

EVALUATION = Path(__file__).resolve().parents[1]
COMPARISON = EVALUATION / "comparison"
README = COMPARISON / "README.md"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


measure = load("comparison_measure", COMPARISON / "measure.py")
table = load("comparison_table", COMPARISON / "table.py")
fakes = load("evaluation_fakes", EVALUATION / "tests" / "evaluation_fakes.py")
run = measure.run

COMMIT_2021 = "046479ebcbc27a3ff7a7fa45cc08336726fb0bc9"
ENGINE_2021 = """
import json
import os
import sys


class CallGraphGenerator:
    def __init__(self, entry_points, package, max_iter, operation):
        self.arguments = [entry_points, package, max_iter, operation]

    def analyze(self):
        package = self.arguments[1]
        behaviour = open(os.path.join(package, "BEHAVIOUR")).read().strip()
        if behaviour == "crash":
            raise KeyError("a name")
        seen = {
            "arguments": self.arguments,
            "environment": dict(os.environ),
            "isolated": [sys.flags.no_site, sys.flags.safe_path],
        }
        with open(os.path.join(package, "seen.json"), "w") as file:
            json.dump(seen, file)

    def output(self):
        return {"main.b": [], "main": ["main.b", "main.a", "main.a"], "main.a": []}
"""


def checkout_2021(tmp_path):
    checkout = tmp_path / "tree-2021"
    (checkout / "pycg" / "utils").mkdir(parents=True)
    (checkout / "pycg" / "__init__.py").write_text("")
    (checkout / "pycg" / "utils" / "__init__.py").write_text(
        "from . import constants\n"
    )
    (checkout / "pycg" / "utils" / "constants.py").write_text(
        'CALL_GRAPH_OP = "call-graph"\n'
    )
    (checkout / "pycg" / "pycg.py").write_text(ENGINE_2021)
    return checkout


def tool_2021(tmp_path):
    return run.Tool(
        "pycg-2021",
        checkout_2021(tmp_path),
        sys.executable,
        COMPARISON / "original.py",
    )


def tools_file(tmp_path, text):
    path = tmp_path / "tools.toml"
    path.write_text(text)
    return path


def test_each_tool_has_the_keys_of_its_source():
    tools = measure.load_tools()
    assert list(tools)[:2] == ["pycg", "pycg-2021"]
    assert tools["pycg"].source == measure.SOURCE_REPOSITORY
    assert tools["pycg"].analyse == run.ANALYSE
    assert tools["pycg-2021"].source == measure.SOURCE_COMMIT
    assert tools["pycg-2021"].commit == COMMIT_2021
    for tool in tools.values():
        with_value = {
            key for key in ("commit", "directory", "pin") if getattr(tool, key)
        }
        assert with_value == set(measure.KEYS_BY_SOURCE[tool.source]), tool.name


@pytest.mark.parametrize(
    "table_of_the_tool",
    [
        'image = "i"\npython = "/python3"\nanalyse = "evaluation/common/analyse.py"\n',
        'image = "i"\npython = "/python3"\nanalyse = "evaluation/common/analyse.py"\n'
        'source = "repository"\ncommit = "' + COMMIT_2021 + '"\n',
        'image = "i"\npython = "/python3"\nanalyse = "evaluation/common/analyse.py"\n'
        'source = "commit"\ncommit = "046479e"\n',
        'image = "i"\npython = "/python3"\nanalyse = "evaluation/common/analyse.py"\n'
        'source = "image"\ndirectory = "opt/tool"\npin = "tool==1"\n',
        'image = "i"\npython = "python3"\nanalyse = "evaluation/common/analyse.py"\n'
        'source = "repository"\n',
        'image = "i"\npython = "/python3"\nanalyse = "evaluation/common/none.py"\n'
        'source = "repository"\n',
        "",
    ],
)
def test_a_tool_without_exactly_the_keys_of_its_source_is_an_invalid_state(
    tmp_path, table_of_the_tool
):
    path = tools_file(tmp_path, "[tool]\n" + table_of_the_tool)
    with pytest.raises(AssertionError):
        measure.load_tools(path)


def test_a_tool_of_an_image_has_its_directory_and_its_pin(tmp_path):
    path = tools_file(
        tmp_path,
        '[other]\nimage = "pycg-eval-other"\npython = "/usr/local/bin/python3"\n'
        'analyse = "evaluation/comparison/original.py"\nsource = "image"\n'
        'directory = "/opt/tool/lib"\npin = "other==1.0"\n',
    )
    tool = measure.load_tools(path)["other"]
    assert (tool.directory, tool.pin) == ("/opt/tool/lib", "other==1.0")
    assert tool.commit is None


def test_field_prints_a_value_and_an_empty_line_for_a_key_of_another_source(capsys):
    assert measure.main(["field", "pycg-2021", "commit"]) == 0
    assert measure.main(["field", "pycg", "commit"]) == 0
    assert measure.main(["field", "pycg", "image"]) == 0
    assert capsys.readouterr().out == f"{COMMIT_2021}\n\npycg-eval-runner\n"


def test_the_2021_analysis_runs_isolated_with_hash_seed_zero(tmp_path):
    job = fakes.project(tmp_path, "ok")
    graph_path = tmp_path / "out" / "graph.json"

    record = run.run_job(tool_2021(tmp_path), job, graph_path, timeout_seconds=60)

    assert record["status"] == "ok"
    assert record["peak_rss_mib"] > 0 and record["seconds"] >= 0
    assert json.loads(graph_path.read_text()) == {
        "main": ["main.a", "main.b"],
        "main.a": [],
        "main.b": [],
    }
    seen = json.loads((job.package / "seen.json").read_text())
    assert seen["arguments"] == [
        [str(job.entry_points[0].resolve())],
        str(job.package.resolve()),
        -1,
        "call-graph",
    ]
    assert seen["environment"].pop("PYTHONHASHSEED") == "0"
    assert set(seen["environment"]) - {"LC_CTYPE"} == set()
    assert seen["isolated"] == [1, True]
    assert not (job.package / "main.py.ran").exists()


def test_an_error_of_the_2021_analysis_is_a_crash_with_its_place(tmp_path):
    job = fakes.project(tmp_path, "crash")
    graph_path = tmp_path / "graph.json"

    record = run.run_job(tool_2021(tmp_path), job, graph_path, timeout_seconds=60)

    assert record["status"] == "crash"
    assert record["error"] == "KeyError: 'a name'"
    assert record["where"].startswith("pycg/pycg.py:") and "analyze" in record["where"]
    assert not graph_path.exists()


def compared(source, **keys):
    values = {"commit": None, "directory": None, "pin": None} | keys
    return measure.Compared(
        "tool", "image", sys.executable, COMPARISON / "original.py", source, **values
    )


def test_a_tool_of_a_commit_runs_only_from_a_checkout_of_that_commit(
    tmp_path, monkeypatch
):
    tool = compared(measure.SOURCE_COMMIT, commit=COMMIT_2021)
    version = {"commit": COMMIT_2021, "describe": "tag", "dirty": False}
    monkeypatch.setattr(run, "git_version", lambda path: version)
    runner_tool, pin = measure.runner_tool_and_pin(tool, tmp_path)
    assert runner_tool == run.Tool("tool", tmp_path.resolve(), *tool[2:4])
    assert pin == COMMIT_2021
    monkeypatch.setattr(run, "git_version", lambda path: version | {"commit": "f" * 40})
    with pytest.raises(measure.MeasureError, match="not at the commit of tool"):
        measure.runner_tool_and_pin(tool, tmp_path)


def test_the_tool_of_the_repository_runs_only_from_this_checkout(tmp_path):
    tool = compared(measure.SOURCE_REPOSITORY)
    with pytest.raises(measure.MeasureError, match="is this repository"):
        measure.runner_tool_and_pin(tool, tmp_path)


def test_a_tool_of_an_image_runs_only_from_its_directory(tmp_path):
    directory = tmp_path / "opt" / "tool"
    tool = compared(measure.SOURCE_IMAGE, directory=str(directory), pin="tool==1.0")
    with pytest.raises(measure.MeasureError, match="runs in its image"):
        measure.runner_tool_and_pin(tool, directory)
    directory.mkdir(parents=True)
    runner_tool, pin = measure.runner_tool_and_pin(tool, directory)
    assert (runner_tool.checkout, pin) == (directory.resolve(), "tool==1.0")
    with pytest.raises(measure.MeasureError, match="of its image, not in"):
        measure.runner_tool_and_pin(tool, tmp_path)


def test_a_container_without_room_above_the_cap_is_refused(tmp_path):
    cgroup_memory_max = tmp_path / "memory.max"
    cgroup_memory_max.write_text(f"{6144 << 20}\n")
    with pytest.raises(measure.MeasureError, match="leaves 0 MiB above the cap"):
        measure.measure(
            compared(measure.SOURCE_REPOSITORY),
            tmp_path,
            tmp_path / "out",
            6144,
            60,
            "sha256:0",
            cgroup_memory_max=cgroup_memory_max,
        )


def test_a_checkout_with_changes_is_not_measured(tmp_path, monkeypatch):
    version = {"commit": "a" * 40, "describe": "a", "dirty": True}
    monkeypatch.setattr(run, "git_version", lambda path: version)
    with pytest.raises(measure.MeasureError, match="has changes"):
        measure.measure(
            compared(measure.SOURCE_REPOSITORY),
            run.REPOSITORY,
            tmp_path / "out",
            1024,
            60,
            "sha256:0",
            cgroup_memory_max=tmp_path / "none",
        )


def test_a_tool_is_measured_one_run_at_a_time_under_the_limits(tmp_path, monkeypatch):
    tool = compared(measure.SOURCE_COMMIT, commit=COMMIT_2021)
    version = {"commit": COMMIT_2021, "describe": "tag", "dirty": False}
    monkeypatch.setattr(run, "git_version", lambda path: version)
    given = {}
    scores_of_the_tool = {
        "micro": {"cases": {"a": {"status": "ok"}, "b": {"status": "skipped"}}},
        "macro": {"projects": {"p": {"status": "timeout"}}},
    }

    def scores_of_no_run(runner_tool, out, **limits):
        given.update(limits, tool=runner_tool)
        (Path(out) / runner_tool.name).mkdir(parents=True)
        return scores_of_the_tool

    monkeypatch.setattr(measure.loop, "measure", scores_of_no_run)
    out = tmp_path / "out"
    scores = measure.measure(
        tool, tmp_path, out, 1024, 60, "sha256:1", cgroup_memory_max=tmp_path / "none"
    )
    assert scores == scores_of_the_tool
    assert given["tool"].analyse == tool.analyse
    assert (given["memory_limit_mib"], given["timeout_seconds"]) == (1024, 60)
    assert given["micro_workers"] == 1 and not given["allow_dirty"]
    stamp = json.loads((out / "tool" / measure.STAMP).read_text())
    assert stamp["limits"] == {
        "timeout_seconds": 60,
        "memory_mib": 1024,
        "runs_at_a_time": 1,
    }
    assert (stamp["pin"], stamp["harness"]) == (COMMIT_2021, COMMIT_2021)
    assert (stamp["image"], stamp["image_id"]) == ("image", "sha256:1")
    assert stamp["benchmark_sha256"] == measure.gate.benchmark_digest(run.REPOSITORY)
    assert stamp["machine"]["cpus"] >= 1
    assert stamp["finished"] == {"micro": [1, 2], "macro": [0, 1]}


def test_the_machine_is_its_processors_and_its_memory(tmp_path):
    cpuinfo, meminfo = tmp_path / "cpuinfo", tmp_path / "meminfo"
    cpuinfo.write_text(
        "processor\t: 0\nmodel name\t: A Processor\n\n"
        "processor\t: 1\nmodel name\t: A Processor\n"
    )
    meminfo.write_text("MemTotal:        8104236 kB\nMemFree:          234120 kB\n")
    found = measure.machine(cpuinfo, meminfo)
    assert (found["processors"], found["memory_mib"]) == (["A Processor"], 7914)
    absent = measure.machine(tmp_path / "none", tmp_path / "none")
    assert (absent["processors"], absent["memory_mib"]) == ([], None)


LIMITS = {"timeout_seconds": 1800, "memory_mib": 16384, "runs_at_a_time": 1}


def counts(tp, fp, fn):
    return {"tool": tp + fp, "truth": tp + fn, "tp": tp, "fp": fp, "fn": fn}


SCALE_PACKAGES = ("big", "bigger")
FINISHED = measure.scale.OUTCOME_FINISHED
SCALE_FINISHED = {package: (FINISHED, 1.0, 10.0) for package in SCALE_PACKAGES}


def scale_record(name, package, outcome, seconds, peak, limits):
    return {
        "package": package,
        "tool": {"name": name, "harness": "c" * 40, "image_id": "sha256:1"},
        "timeout": limits["timeout_seconds"],
        "memory_cap_mib": limits["memory_mib"],
        "outcome": outcome,
        "seconds": seconds,
        "peak_rss_mib": peak,
    }


def measured(out, name, micro, macro, limits=LIMITS, scale=SCALE_FINISHED):
    tool_dir = Path(out) / name
    (tool_dir / "micro" / "kind").mkdir(parents=True)
    (tool_dir / "macro").mkdir()
    cases, projects, runs, failed = {}, {}, {}, []
    for case, scored in micro.items():
        if scored == "skipped":
            cases[case] = {"status": "skipped"}
            continue
        status, tp, fp, fn = scored
        row = {"tp": tp, "fp": fp, "fn": fn}
        cases[case] = {"status": status, "raw": row, "normalised": row}
        (tool_dir / "micro" / f"{case}.json").write_text("{}")
        if status != "ok":
            failed.append({"run": f"micro/{case}", "status": status})
    for package, (status, seconds, peak, inside, outside) in macro.items():
        scored = {"inside": counts(*inside), "outside": counts(*outside)}
        projects[package] = {"status": status, "raw": scored, "normalised": scored}
        runs[f"macro/{package}"] = {"status": status}
        if status == "ok":
            runs[f"macro/{package}"] |= {"seconds": seconds, "peak_rss_mib": peak}
            (tool_dir / "macro" / f"{package}.json").write_text('{"a": ["b"]}')
        else:
            failed.append({"run": f"macro/{package}", "status": status})
    result = {
        "scorer": {"table": "0" * 64},
        "micro": {"cases": cases},
        "macro": {"projects": projects},
        "macro_runs": {"runs": runs},
        "failed": failed,
    }
    (tool_dir / "result.json").write_text(json.dumps(result))
    (tool_dir / "micro" / "runs.json").write_text('{"runs": {}}')
    (tool_dir / "macro" / "runs.json").write_text(json.dumps({"runs": runs}))
    stamp = {
        "name": name,
        "pin": f"pin of {name}",
        "image": "image",
        "image_id": "sha256:1",
        "date": "2026-01-01",
        "machine": {"cpus": 4},
        "harness": "c" * 40,
        "benchmark_sha256": "d" * 64,
        "limits": limits,
        "finished": measure.finished(result),
    }
    (tool_dir / measure.STAMP).write_text(json.dumps(stamp))
    recall = {
        "tool": {"image_id": "sha256:1"},
        "harness": "c" * 40,
        "limits": limits,
        "set": 2,
        "projects": {"one": {}, "two": {}},
        "finished": {
            "projects": 1,
            "mapped": {"inside": 4, "all": 10},
            "found": {"inside": 1, "all": 5},
        },
    }
    (tool_dir / "dypybench").mkdir()
    (tool_dir / "dypybench" / "runs.json").write_text('{"runs": {}}')
    (tool_dir / "dypybench" / "recall.json").write_text(json.dumps(recall))
    for package, measures in scale.items():
        path = measure.scale.record_path(out, name, package)
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(scale_record(name, package, *measures, limits)))
    (Path(out) / measure.ENGINES_RECORD).write_text('{"engines": {}}')


def two_tools(out):
    measured(
        out,
        "pycg",
        {"kind/a": ("ok", 3, 1, 0), "kind/b": ("ok", 5, 0, 0), "kind/new": "skipped"},
        {
            "small": ("ok", 1.25, 100.4, (8, 2, 2), (3, 1, 0)),
            "large": ("ok", 30.0, 2000.0, (1, 0, 1), (1, 0, 3)),
        },
        scale={
            "big": (FINISHED, 2.0, 100.4),
            "bigger": (FINISHED, 60.0, 6000.0),
        },
    )
    measured(
        out,
        "pycg-2021",
        {
            "kind/a": ("ok", 1, 1, 2),
            "kind/b": ("timeout", 0, 0, 5),
            "kind/new": ("ok", 9, 9, 9),
        },
        {
            "small": ("ok", 10.5, 300.0, (5, 5, 5), (1, 3, 2)),
            "large": ("memory", None, None, (0, 0, 2), (0, 0, 4)),
        },
        scale={
            "big": (FINISHED, 20.5, 300.0),
            "bigger": ("timeout", None, 9000.0),
        },
    )
    return measure.load_tools()


def test_the_record_holds_the_scores_the_macro_graphs_and_one_run_file(tmp_path):
    out, destination = tmp_path / "out", tmp_path / "record"
    tools = two_tools(out)

    data = measure.record(out, destination, tools, SCALE_PACKAGES)

    recorded = sorted(
        path.relative_to(destination).as_posix() for path in destination.rglob("*.json")
    )
    assert recorded == [
        "engines.json",
        "pycg-2021/dypybench/recall.json",
        "pycg-2021/dypybench/runs.json",
        "pycg-2021/macro/runs.json",
        "pycg-2021/macro/small.json",
        "pycg-2021/micro/runs.json",
        "pycg-2021/result.json",
        "pycg-2021/scale.json",
        "pycg/dypybench/recall.json",
        "pycg/dypybench/runs.json",
        "pycg/macro/large.json",
        "pycg/macro/runs.json",
        "pycg/macro/small.json",
        "pycg/micro/runs.json",
        "pycg/result.json",
        "pycg/scale.json",
        "run.json",
    ]
    scale = json.loads((destination / "pycg-2021" / measure.SCALE_RECORD).read_text())
    assert list(scale) == list(SCALE_PACKAGES)
    assert scale["bigger"] == scale_record(
        "pycg-2021", "bigger", "timeout", None, 9000.0, LIMITS
    )
    assert data == json.loads((destination / measure.RECORD).read_text())
    assert data["harness"] == "c" * 40 and data["benchmark_sha256"] == "d" * 64
    assert data["limits"] == LIMITS
    here = run.git_version(run.REPOSITORY)
    assert data["recorder"] == {"commit": here["commit"], "dirty": here["dirty"]}
    assert data["converter"] == data["harness"]
    assert list(data["tools"]) == ["pycg", "pycg-2021"]
    assert data["tools"]["pycg-2021"] == {
        "pin": "pin of pycg-2021",
        "image": "image",
        "image_id": "sha256:1",
        "date": "2026-01-01",
        "machine": {"cpus": 4},
        "finished": {"micro": [2, 3], "macro": [1, 2]},
    }


def test_a_record_replaces_an_earlier_record_and_nothing_else(tmp_path):
    out, destination = tmp_path / "out", tmp_path / "record"
    tools = two_tools(out)
    measure.record(out, destination, tools, SCALE_PACKAGES)
    (destination / "left-over.json").write_text("{}")
    measure.record(out, destination, tools, SCALE_PACKAGES)
    assert not (destination / "left-over.json").exists()
    (destination / measure.RECORD).unlink()
    with pytest.raises(measure.MeasureError, match="not an earlier record"):
        measure.record(out, destination, tools, SCALE_PACKAGES)


def test_tools_measured_under_different_limits_are_not_recorded_together(tmp_path):
    out = tmp_path / "out"
    tools = two_tools(out)
    stamp_path = out / "pycg-2021" / measure.STAMP
    stamp = json.loads(stamp_path.read_text())
    stamp["limits"] = LIMITS | {"memory_mib": 5632}
    stamp_path.write_text(json.dumps(stamp))
    with pytest.raises(measure.MeasureError, match="pycg-2021: .* another limits"):
        measure.record(out, tmp_path / "record", tools, SCALE_PACKAGES)


def test_a_tool_is_recorded_only_with_every_package_of_the_scale_set(tmp_path):
    out = tmp_path / "out"
    tools = two_tools(out)
    measure.scale.record_path(out, "pycg-2021", "bigger").unlink()
    with pytest.raises(
        measure.MeasureError,
        match="pycg-2021 is not measured on bigger of the scale set: run "
        "make eval-tools-scale TOOL=pycg-2021 NAME=bigger",
    ):
        measure.record(out, tmp_path / "record", tools, SCALE_PACKAGES)


@pytest.mark.parametrize(
    "measured_otherwise",
    [
        {"timeout": 60},
        {"memory_cap_mib": 5632},
        {"tool": {"harness": "e" * 40, "image_id": "sha256:1"}},
        {"tool": {"harness": "c" * 40, "image_id": "sha256:2"}},
    ],
)
def test_a_scale_record_of_another_commit_image_or_limits_is_not_recorded(
    tmp_path, measured_otherwise
):
    out = tmp_path / "out"
    tools = two_tools(out)
    path = measure.scale.record_path(out, "pycg", "big")
    path.write_text(json.dumps(json.loads(path.read_text()) | measured_otherwise))
    with pytest.raises(
        measure.MeasureError, match="pycg: big of the scale set and the benchmarks"
    ):
        measure.record(out, tmp_path / "record", tools, SCALE_PACKAGES)


def test_the_tools_are_not_recorded_without_the_engines(tmp_path):
    out = tmp_path / "out"
    tools = two_tools(out)
    (out / measure.ENGINES_RECORD).unlink()
    with pytest.raises(measure.MeasureError, match="run make eval-engines-record"):
        measure.record(out, tmp_path / "record", tools, SCALE_PACKAGES)


def test_a_record_names_the_commit_that_measured_and_the_one_that_records(
    tmp_path, monkeypatch
):
    out = tmp_path / "out"
    tools = two_tools(out)
    later = {"commit": "f" * 40, "describe": "later", "dirty": False}
    monkeypatch.setattr(run, "git_version", lambda path: later)
    data = measure.record(out, tmp_path / "record", tools, SCALE_PACKAGES)
    assert data["harness"] == "c" * 40
    assert data["recorder"] == {"commit": "f" * 40, "dirty": False}
    monkeypatch.setattr(run, "git_version", lambda path: later | {"commit": None})
    with pytest.raises(measure.MeasureError, match="is not a git checkout"):
        measure.record(out, tmp_path / "record", tools, SCALE_PACKAGES)


def converted_by(out, name, commit):
    stamp_path = out / name / measure.STAMP
    stamp = json.loads(stamp_path.read_text())
    stamp_path.write_text(json.dumps(stamp | {measure.CONVERTER: commit}))


def test_a_record_names_the_commit_whose_rules_converted_the_graphs(tmp_path):
    out = tmp_path / "out"
    tools = two_tools(out)
    converted_by(out, "pycg", "e" * 40)
    with pytest.raises(measure.MeasureError, match="pycg-2021: .* another converter"):
        measure.record(out, tmp_path / "record", tools, SCALE_PACKAGES)
    converted_by(out, "pycg-2021", "e" * 40)
    data = measure.record(out, tmp_path / "record", tools, SCALE_PACKAGES)
    assert (data["harness"], data["converter"]) == ("c" * 40, "e" * 40)


def test_nothing_measured_is_not_recorded(tmp_path):
    with pytest.raises(measure.MeasureError, match="no measured tool"):
        measure.record(
            tmp_path, tmp_path / "record", measure.load_tools(), SCALE_PACKAGES
        )


def test_the_table_scores_each_tool_over_the_items_it_finished(tmp_path):
    out, destination = tmp_path / "out", tmp_path / "record"
    measure.record(out, destination, two_tools(out), SCALE_PACKAGES)

    text = table.text(table.load(destination))

    caption_lines = text.split("\n\n")[0].splitlines()
    assert all(len(line) <= table.LINE_WIDTH for line in caption_lines)
    assert not any(line.endswith("-") for line in caption_lines)
    caption = " ".join(caption_lines)
    assert "at commit cccccccccc, each run under 1,800 s and 16,384 MiB" in caption
    assert "at a time" not in caption
    assert "its precision and recall are over those alone" in caption
    assert "the median over the 1 packages of the macro-benchmark that" in caption
    assert "DyPyBench: the projects of the DyPyBench set that the tool" in caption
    assert "every tool of the table finishes only 1 of them" in caption
    assert text.split("\n\n")[1].splitlines() == [
        "| Tool | Micro finished | Micro P | Micro R | Macro finished | Inside P "
        "| Inside R | Outside P | Outside R | Seconds | Peak MiB "
        "| Large finished "
        "| DyPyBench finished | DyPyBench inside R | DyPyBench all R |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        "| `pycg` | 2 of 3 | 0.889 | 1.000 | 2 of 2 | 0.818 | 0.750 | 0.800 | 0.571 "
        "| 1.25 | 100.4 | 2 of 2 | 1 of 2 | 0.250 | 0.500 |",
        "| `pycg-2021` | 2 of 3 | 0.500 | 0.476 | 1 of 2 | 0.500 | 0.500 | 0.250 "
        "| 0.333 | 10.50 | 300.0 | 1 of 2 | 1 of 2 | 0.250 | 0.500 |",
    ]
    assert table.every_tool_text(table.load(destination)).splitlines() == [
        "| Tool | Inside P | Inside R | Largest seconds | Largest peak MiB |",
        "|---|---|---|---|---|",
        "| `pycg` | 0.800 | 0.800 | 1.25 (small) | 100 (small) |",
        "| `pycg-2021` | 0.500 | 0.500 | 10.50 (small) | 300 (small) |",
    ]


def test_a_tool_that_finishes_nothing_has_no_precision_and_no_recall(tmp_path):
    out, destination = tmp_path / "out", tmp_path / "record"
    crashed = {package: ("crash", 0.1, 10.0) for package in SCALE_PACKAGES}
    measured(out, "pycg", {"kind/a": ("crash", 0, 0, 4)}, {}, scale=crashed)
    measure.record(out, destination, measure.load_tools(), SCALE_PACKAGES)
    rows = table.text(table.load(destination)).splitlines()
    assert rows[-1] == (
        "| `pycg` | 0 of 1 | - | - | 0 of 0 | - | - | - | - | - | - "
        "| 0 of 2 | 1 of 2 | 0.250 | 0.500 |"
    )
    assert table.every_tool_text(table.load(destination)).splitlines()[-1] == (
        "| `pycg` | - | - | - | - |"
    )


def test_a_record_whose_finished_counts_are_not_those_of_its_scores_is_invalid(
    tmp_path,
):
    out, destination = tmp_path / "out", tmp_path / "record"
    measure.record(out, destination, two_tools(out), SCALE_PACKAGES)
    run_path = destination / measure.RECORD
    data = json.loads(run_path.read_text())
    data["tools"]["pycg-2021"]["finished"]["macro"] = [2, 2]
    run_path.write_text(json.dumps(data))
    with pytest.raises(AssertionError, match="pycg-2021"):
        table.load(destination)


@pytest.mark.parametrize(
    "measured_otherwise",
    [
        {"timeout": 60},
        {"memory_cap_mib": 5632},
        {"tool": {"image_id": "sha256:2"}},
    ],
)
def test_a_record_whose_scale_runs_are_of_another_image_or_limits_is_invalid(
    tmp_path, measured_otherwise
):
    out, destination = tmp_path / "out", tmp_path / "record"
    measure.record(out, destination, two_tools(out), SCALE_PACKAGES)
    scale_path = destination / "pycg-2021" / measure.SCALE_RECORD
    data = json.loads(scale_path.read_text())
    data["bigger"] |= measured_otherwise
    scale_path.write_text(json.dumps(data))
    with pytest.raises(AssertionError, match="pycg-2021.*bigger"):
        table.text(table.load(destination))


def test_the_table_of_a_directory_without_a_record_is_an_error(tmp_path, capsys):
    assert table.main([str(tmp_path)]) == 1
    assert "has no run.json" in capsys.readouterr().err


def test_the_readme_shows_the_table_of_the_recorded_results():
    readme = README.read_text(encoding="utf-8")
    headings = "| " + " | ".join(heading for heading, _ in table.COLUMNS) + " |"
    if not (table.RESULTS / "run.json").is_file():
        assert headings not in readme
        return
    assert table.text(table.load()) in readme


def test_the_median_is_not_moved_by_one_large_package(tmp_path):
    out, destination = tmp_path / "out", tmp_path / "record"
    no_edges = ((0, 0, 0), (0, 0, 0))
    packages = {
        "a": ("ok", 1.0, 10.0, *no_edges),
        "b": ("ok", 2.0, 30.0, *no_edges),
        "c": ("ok", 300.0, 5000.0, *no_edges),
    }
    measured(out, "pycg", {}, packages)
    measure.record(out, destination, measure.load_tools(), SCALE_PACKAGES)
    results = table.load(destination)
    cells = dict(table.COLUMNS)
    assert cells["Seconds"](results, "pycg") == "2.00"
    assert cells["Peak MiB"](results, "pycg") == "30.0"
    assert table.every_tool_text(results).splitlines()[-1] == (
        "| `pycg` | - | - | 300.00 (c) | 5,000 (c) |"
    )


def test_the_readme_shows_the_packages_that_every_tool_finishes():
    readme = README.read_text(encoding="utf-8")
    headings = " | ".join(heading for heading, _ in table.EVERY_TOOL_COLUMNS)
    if not (table.RESULTS / "run.json").is_file():
        assert headings not in readme
        return
    results = table.load()
    assert table.every_tool_text(results) in readme
    common = len(results.macro_packages_finished_by_every_tool)
    assert f"on the {common} packages of the macro-benchmark that every" in readme


def recorded_cells(results, heading):
    cell = dict(table.COLUMNS)[heading]
    return [cell(results, tool) for tool in results.run["tools"]]


def test_the_readmes_quote_the_recorded_table():
    if not (table.RESULTS / "run.json").is_file():
        return
    results = table.load()
    assert list(results.run["tools"]) == ["pycg", "pycg-2021", "pyan3", "jarvis"]
    root = " ".join((EVALUATION.parent / "README.md").read_text().split())
    for heading in ("Inside P", "Inside R"):
        pycg, pycg_2021, pyan3, jarvis = recorded_cells(results, heading)
        assert f"{pycg} against {pycg_2021}, {pyan3} and {jarvis}" in root
    finished = [cell.split()[0] for cell in recorded_cells(results, "Large finished")]
    assert finished[0] == "20"
    assert f"they finish {finished[1]}, {finished[2]} and {finished[3]}" in root
    by_every_tool = table.scale_packages_finished_by_every_tool(results)
    named = ", ".join(f"`{package}`" for package in by_every_tool[:-1])
    readme = " ".join(README.read_text(encoding="utf-8").split())
    assert (
        f"finishes only {len(by_every_tool)} of the 20 packages, {named} and "
        f"`{by_every_tool[-1]}`" in readme
    )
