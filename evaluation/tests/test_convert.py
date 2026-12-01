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


convert = load("comparison_convert", EVALUATION / "comparison" / "convert.py")
child, measure, scale = convert.child, convert.measure, convert.scale
GRAPH = {"pkg": ["os.getcwd", "pkg.mod"], "pkg.mod": ["pkg", "pkg.mod.f"]}
CONVERTED = {"pkg": ["os.getcwd"], "pkg.mod": ["pkg.mod.f"]}
MODULE = child.DROPPED_MODULE


@pytest.fixture
def sources(tmp_path, monkeypatch):
    package = tmp_path / "source" / "pkg"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "mod.py").write_text("def f(): pass\n")
    files = sorted(package.rglob("*.py"))
    monkeypatch.setattr(
        convert, "sources_of", lambda key, sets: (files, package.parent)
    )


def measured(tmp_path):
    tool_dir = tmp_path / "out" / "tool"
    for benchmark in convert.BENCHMARKS_WITH_RUNS:
        runs = {
            f"{benchmark}/one": {"status": "ok", "seconds": 1.5, "peak_rss_mib": 20.0},
            f"{benchmark}/two": {
                "status": "ok",
                "seconds": 2.5,
                "peak_rss_mib": 30.0,
                "dropped": {"another class": 4, MODULE: 1},
            },
            f"{benchmark}/slow": {"status": "timeout", "wall_seconds": 1800},
        }
        (tool_dir / benchmark).mkdir(parents=True)
        data = {"tool": {"commit": "a" * 40}, "timeout": 1800, "runs": runs}
        (tool_dir / benchmark / "runs.json").write_text(json.dumps(data))
        (tool_dir / benchmark / "one.json").write_text(child.graph_text(GRAPH))
        (tool_dir / benchmark / "two.json").write_text(child.graph_text(CONVERTED))
    (tool_dir / "scale").mkdir()
    written = child.graph_text(GRAPH)
    (tool_dir / "scale" / "big.json").write_text(written)
    finished = {
        "package": "big",
        "outcome": scale.OUTCOME_FINISHED,
        "seconds": 3.5,
        "peak_rss_mib": 40.0,
        "graph_sha256": hashlib.sha256(written.encode()).hexdigest(),
        "edges": 4,
        "run": {"status": "ok", "seconds": 3.5},
    }
    killed = {"package": "bigger", "outcome": "timeout", "graph_sha256": None}
    for record in (finished, killed):
        path = scale.record_path(tmp_path / "out", "tool", record["package"])
        path.write_text(json.dumps(record))
    return tool_dir


def test_a_measured_graph_loses_its_edges_to_modules_and_keeps_what_was_measured(
    tmp_path, sources
):
    tool_dir = measured(tmp_path)

    convert.convert_tool(tool_dir, {})

    for benchmark in convert.BENCHMARKS_WITH_RUNS:
        graph = (tool_dir / benchmark / "one.json").read_text()
        assert graph == child.graph_text(CONVERTED)
        assert graph == (tool_dir / benchmark / "two.json").read_text()
        data = json.loads((tool_dir / benchmark / "runs.json").read_text())
        assert (data["tool"], data["timeout"]) == ({"commit": "a" * 40}, 1800)
        assert data["runs"] == {
            f"{benchmark}/one": {
                "status": "ok",
                "seconds": 1.5,
                "peak_rss_mib": 20.0,
                "dropped": {MODULE: 2},
            },
            f"{benchmark}/two": {
                "status": "ok",
                "seconds": 2.5,
                "peak_rss_mib": 30.0,
                "dropped": {"another class": 4, MODULE: 1},
            },
            f"{benchmark}/slow": {"status": "timeout", "wall_seconds": 1800},
        }
    written = (tool_dir / "scale" / "big.json").read_bytes()
    assert written == child.graph_text(CONVERTED).encode()
    assert scale.read_record(tool_dir / "scale" / "big.record.json") == {
        "package": "big",
        "outcome": scale.OUTCOME_FINISHED,
        "seconds": 3.5,
        "peak_rss_mib": 40.0,
        "graph_sha256": hashlib.sha256(written).hexdigest(),
        "edges": 2,
        "run": {"status": "ok", "seconds": 3.5, "dropped": {MODULE: 2}},
    }
    assert scale.read_record(tool_dir / "scale" / "bigger.record.json") == {
        "package": "bigger",
        "outcome": "timeout",
        "graph_sha256": None,
    }


def test_a_conversion_needs_the_sources_of_the_item():
    with pytest.raises(convert.ConvertError, match="micro/absent/case has no Python"):
        convert.sources_of("micro/absent/case", {})


def test_a_conversion_is_of_a_clean_checkout_into_a_new_directory(
    tmp_path, monkeypatch
):
    version = {"commit": "f" * 40, "describe": "f", "dirty": True}
    monkeypatch.setattr(convert.run, "git_version", lambda path: version)
    tools = measure.load_tools()
    with pytest.raises(convert.ConvertError, match="has changes"):
        convert.convert(tmp_path / "out", tmp_path / "converted", tools, {}, {})
    monkeypatch.setattr(
        convert.run, "git_version", lambda path: version | {"dirty": False}
    )
    with pytest.raises(convert.ConvertError, match="no measured tool"):
        convert.convert(tmp_path / "out", tmp_path / "converted", tools, {}, {})
    (tmp_path / "out" / "pycg").mkdir(parents=True)
    (tmp_path / "out" / "pycg" / measure.STAMP).write_text("{}")
    with pytest.raises(convert.ConvertError, match="exists"):
        convert.convert(tmp_path / "out", tmp_path, tools, {}, {})
