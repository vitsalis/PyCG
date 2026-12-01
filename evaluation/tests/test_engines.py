import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

EVALUATION = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


engines = load("comparison_engines", EVALUATION / "comparison" / "engines.py")
TAG = "a" * 40
HEAD = "b" * 40
GRAPH = '{"main": ["main.f"]}'
OTHER_GRAPH = '{"main": []}'
FINISHED = engines.scale.OUTCOME_FINISHED


def sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


def benchmark_result(directory, commit, benchmark, runs, graph=GRAPH, memory_mib=None):
    directory.mkdir(parents=True, exist_ok=True)
    recorded = {}
    for name, (status, seconds, peak) in runs.items():
        key = f"{benchmark}/{name}"
        recorded[key] = {"status": status}
        if status == "ok":
            recorded[key] |= {"seconds": seconds, "peak_rss_mib": peak}
            path = directory / f"{key}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(graph)
    data = {
        "tool": {"commit": commit},
        "timeout": 1800,
        "memory_limit_mib": memory_mib,
        "runs": recorded,
    }
    (directory / benchmark).mkdir(exist_ok=True)
    (directory / benchmark / "runs.json").write_text(json.dumps(data))
    return directory


def scale_result(directory, commit, records, graph=GRAPH, memory_mib=16384):
    for package, (outcome, seconds, peak) in records.items():
        record = {
            "package": package,
            "tool": {"commit": commit},
            "timeout": 1800,
            "memory_cap_mib": memory_mib,
            "outcome": outcome,
            "seconds": seconds,
            "peak_rss_mib": peak,
            "graph_sha256": sha256(graph) if outcome == FINISHED else None,
        }
        path = engines.scale.record_path(directory, "", package)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record))
    return directory


MICRO = {"kind/a": ("ok", 0.5, 20.0), "kind/b": ("ok", 0.25, 30.0)}
SLOW = {"big": (FINISHED, 100.0, 900.0), "bigger": ("killed by the cap", None, 16400.0)}
FAST = {"big": (FINISHED, 10.0, 400.0), "bigger": (FINISHED, 50.0, 5000.0)}


def three_engines(tmp_path, graph_of_rust=GRAPH):
    python = [
        benchmark_result(tmp_path / "pycg-tag", TAG, "micro", MICRO),
        scale_result(tmp_path / "scale-tag", TAG, SLOW),
    ]
    quick = {name: ("ok", 0.05, 10.0) for name in MICRO}
    rust = [
        benchmark_result(tmp_path / "rust-tag", TAG, "micro", quick, graph_of_rust),
        scale_result(tmp_path / "scale-rust-tag", TAG, FAST, graph_of_rust),
    ]
    now = tmp_path / "tools" / "pycg"
    benchmark_result(now, HEAD, "micro", quick, OTHER_GRAPH, 16384)
    scale_result(now, HEAD, FAST, OTHER_GRAPH)
    runs_of_another_set = {"runs": {"dypybench/project": {"status": "ok"}}}
    (now / "dypybench").mkdir()
    (now / "dypybench" / "runs.json").write_text(json.dumps(runs_of_another_set))
    return {"python": python, "rust": rust, "now": [now]}


def test_the_engines_are_compared_on_every_item_with_their_commits_and_limits(tmp_path):
    data = engines.compared(three_engines(tmp_path))

    assert data["engines"] == {
        "python": {
            "commit": TAG,
            "limits": {
                "micro": {"timeout_seconds": 1800, "memory_mib": None},
                "scale": {"timeout_seconds": 1800, "memory_mib": 16384},
            },
        },
        "rust": {
            "commit": TAG,
            "limits": {
                "micro": {"timeout_seconds": 1800, "memory_mib": None},
                "scale": {"timeout_seconds": 1800, "memory_mib": 16384},
            },
        },
        "now": {
            "commit": HEAD,
            "limits": {
                "micro": {"timeout_seconds": 1800, "memory_mib": 16384},
                "scale": {"timeout_seconds": 1800, "memory_mib": 16384},
            },
        },
    }
    assert list(data["items"]) == [
        "micro/kind/a",
        "micro/kind/b",
        "scale/big",
        "scale/bigger",
    ]
    assert data["items"]["micro/kind/a"] == {
        "python": {
            "outcome": FINISHED,
            "seconds": 0.5,
            "peak_rss_mib": 20.0,
            "graph_sha256": sha256(GRAPH),
        },
        "rust": {
            "outcome": FINISHED,
            "seconds": 0.05,
            "peak_rss_mib": 10.0,
            "graph_sha256": sha256(GRAPH),
        },
        "now": {
            "outcome": FINISHED,
            "seconds": 0.05,
            "peak_rss_mib": 10.0,
            "graph_sha256": sha256(OTHER_GRAPH),
        },
    }
    assert data["items"]["scale/bigger"]["python"] == {
        "outcome": "killed by the cap",
        "seconds": None,
        "peak_rss_mib": 16400.0,
        "graph_sha256": None,
    }
    assert engines.table(data).splitlines() == [
        "| Set | Engine | Finished | Seconds | Peak MiB |",
        "|---|---|---|---|---|",
        "| micro | python at aaaaaaaaaa | 2 of 2 | 0.8 | 30 |",
        "| micro | rust at aaaaaaaaaa | 2 of 2 | 0.1 | 10 |",
        "| micro | now at bbbbbbbbbb | 2 of 2 | 0.1 | 10 |",
        "| micro | every engine | 2 | | |",
        "| scale | python at aaaaaaaaaa | 1 of 2 | 100.0 | 900 |",
        "| scale | rust at aaaaaaaaaa | 2 of 2 | 10.0 | 400 |",
        "| scale | now at bbbbbbbbbb | 2 of 2 | 10.0 | 400 |",
        "| scale | every engine | 1 | | |",
    ]


def test_graphs_that_differ_between_the_python_and_the_rust_engine_fail(
    tmp_path, capsys
):
    directories = three_engines(tmp_path, graph_of_rust=OTHER_GRAPH)
    with pytest.raises(
        engines.EnginesError,
        match="differ on 3 items: micro/kind/a, micro/kind/b, scale/big$",
    ):
        engines.compared(directories)
    written = tmp_path / "engines.json"
    arguments = ["--python", *directories["python"], "--rust", *directories["rust"]]
    assert engines.main([*map(str, arguments), "--write", str(written)]) == 1
    assert "engines.py: the call graphs of the Python and the Rust" in (
        capsys.readouterr().err
    )
    assert not written.exists()


def test_a_skipped_case_is_not_an_item(tmp_path):
    runs = MICRO | {"kind/new": ("skipped", None, None)}
    python = benchmark_result(tmp_path / "python", TAG, "micro", runs)
    rust = benchmark_result(tmp_path / "rust", TAG, "micro", runs)
    data = engines.compared({"python": [python], "rust": [rust]})
    assert list(data["items"]) == ["micro/kind/a", "micro/kind/b"]


def test_engines_that_are_not_measured_on_the_same_items_fail(tmp_path):
    directories = three_engines(tmp_path)
    scale_result(tmp_path / "scale-rust-tag", TAG, {"biggest": (FINISHED, 1.0, 1.0)})
    with pytest.raises(
        engines.EnginesError,
        match="rust and python are not measured on the same items: 1 are of "
        "one alone, scale/biggest first",
    ):
        engines.compared(directories)


def test_results_of_two_commits_are_not_one_engine(tmp_path):
    directories = three_engines(tmp_path)
    scale_result(tmp_path / "scale-tag", HEAD, {"biggest": (FINISHED, 1.0, 1.0)})
    with pytest.raises(engines.EnginesError, match="python: .* are of 2 commits"):
        engines.compared(directories)


def test_the_python_and_the_rust_engine_are_of_one_commit(tmp_path):
    python = scale_result(tmp_path / "python", TAG, FAST)
    rust = scale_result(tmp_path / "rust", HEAD, FAST)
    with pytest.raises(engines.EnginesError, match="only at one commit"):
        engines.compared({"python": [python], "rust": [rust]})


def test_packages_measured_under_two_caps_are_not_one_result(tmp_path):
    python = scale_result(tmp_path / "python", TAG, FAST)
    scale_result(python, TAG, {"biggest": (FINISHED, 1.0, 1.0)}, memory_mib=4096)
    rust = scale_result(tmp_path / "rust", TAG, FAST | {"biggest": (FINISHED, 1, 1)})
    with pytest.raises(
        engines.EnginesError, match="python: the scale results .* 2 different limits"
    ):
        engines.compared({"python": [python], "rust": [rust]})


def test_an_engine_without_a_result_fails(tmp_path, capsys):
    python = scale_result(tmp_path / "python", TAG, FAST)
    absent = tmp_path / "absent"
    with pytest.raises(engines.EnginesError, match="rust: no result in"):
        engines.compared({"python": [python], "rust": [absent]})
    assert engines.main(["--python", str(python), "--rust", str(absent)]) == 1
    assert "engines.py: rust: no result in" in capsys.readouterr().err


def test_the_measures_of_every_item_are_written_and_the_table_printed(tmp_path, capsys):
    directories = three_engines(tmp_path)
    written = tmp_path / "engines.json"
    arguments = ["--python", *directories["python"], "--rust", *directories["rust"]]
    arguments += ["--now", *directories["now"], "--write", written]

    assert engines.main(list(map(str, arguments))) == 0

    assert json.loads(written.read_text()) == engines.compared(directories)
    out = capsys.readouterr().out
    assert "| scale | now at bbbbbbbbbb | 2 of 2 | 10.0 | 400 |" in out
    assert "at aaaaaaaaaa are byte-identical on every item that both finish" in out


def test_the_readme_shows_the_engines_of_the_recorded_results():
    comparison = EVALUATION / "comparison"
    readme = (comparison / "README.md").read_text(encoding="utf-8")
    recorded = comparison / "results" / "engines.json"
    if not recorded.is_file():
        assert engines.TABLE_HEADINGS not in readme
        return
    assert engines.table(json.loads(recorded.read_text())) in readme
