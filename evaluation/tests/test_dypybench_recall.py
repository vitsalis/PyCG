import hashlib
import importlib.util
import io
import json
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path
from textwrap import dedent

import pytest

EVALUATION = Path(__file__).resolve().parents[1]
DYPYBENCH = EVALUATION / "dypybench"
README = DYPYBENCH / "README.md"
COMMIT = "c0ffee" + "0" * 34
P = ".DyPyBench.temp.project7."
Q = ".DyPyBench.temp.project9."
TRACES = {
    7: {
        P + "pkg.mod": ["builtins.len", "pkg.mod.helper", "<Mock id=1>"],
        P + "pkg.mod.helper": ["str.join", "collections.abc.Mapping.get"],
    },
    9: {Q + "src.mod.f": ["mod.g", "os.getcwd"]},
    13: {"a": ["b"]},
}
SOURCES = {
    "demo": {
        "LICENSE": "MIT\n",
        "pkg/__init__.py": "",
        "pkg/mod.py": """\
            import os

            def helper():
                return ", ".join(os.environ.get("A", ""))

            class C:
                size = len(helper())
            """,
        "tests/test_mod.py": "import pkg.mod\n",
    },
    "broken": {
        "COPYING": "GPL\n",
        "src/mod.py": "import os\n\ndef g():\n    pass\n\ndef f():\n    g()\n",
    },
}
FAKE_CHILD = """
import json
import sys
from pathlib import Path

request = json.loads(Path(sys.argv[1]).read_text())
parts = Path(request["package"]).parts
project = parts[parts.index("projects") + 1]
graph = json.loads((Path(request["checkout"]) / "graphs.json").read_text())[project]
result = {"status": "ok", "seconds": 0.25, "peak_rss_mib": 1.0}
if graph == "crash":
    result |= {"status": "crash", "error": "KeyError: a name", "where": "a.py:1 in f"}
else:
    seen = {"entry_points": request["entry_points"], "package": request["package"]}
    (Path(request["checkout"]) / f"seen-{project}.json").write_text(json.dumps(seen))
    Path(request["graph"]).write_text(json.dumps(graph))
Path(request["result"]).write_text(json.dumps(result))
"""


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


recall = load("dypybench_recall", DYPYBENCH / "recall.py")
table = load("comparison_table", EVALUATION / "comparison" / "table.py")
inputs, measure, run = recall.inputs, recall.measure, recall.run


def traces_zip(traces):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for number, trace in traces.items():
            name = inputs.TRACE_MEMBER.format(number=number)
            archive.writestr(
                zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), json.dumps(trace)
            )
    return buffer.getvalue()


def git_archive(name, files):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for relative, text in files.items():
            data = dedent(text).encode()
            member = tarfile.TarInfo(f"{name}-{COMMIT}/{relative}")
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
        member = tarfile.TarInfo(f"{name}-{COMMIT}/README.md")
        archive.addfile(member, io.BytesIO(b""))
    return buffer.getvalue()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def place(tmp_path, numbers=None):
    zipped = traces_zip(TRACES)
    licence = b"MIT License\n"
    archives = {name: git_archive(name, files) for name, files in SOURCES.items()}
    tmp_path.mkdir(parents=True, exist_ok=True)
    projects = tmp_path / "projects.toml"
    projects.write_text(
        "".join(
            f'[{name}]\nversion = "{COMMIT}"\nkind = "git archive"\n'
            f'file = "{name}-{COMMIT}.tar.gz"\n'
            f'url = "https://example.org/{name}.tar.gz"\n'
            f'sha256 = "{sha256(archives[name])}"\nlicence = "MIT"\n'
            f'root = "{root}"\npackages = ["{package}"]\n\n'
            for name, root, package in (
                ("demo", ".", "pkg"),
                ("broken", "src", "mod.py"),
            )
        )
    )
    traces = tmp_path / "traces.toml"
    traces.write_text(
        'repository = "https://github.com/owner/traces"\n'
        f'commit = "{COMMIT}"\nlicence = "MIT"\n'
        f'archive = "experiments/traces.zip"\nsha256 = "{sha256(zipped)}"\n'
        f"size = {len(zipped)}\n"
        f'licence_file = "LICENSE"\nlicence_sha256 = "{sha256(licence)}"\n'
        f"licence_size = {len(licence)}\n\n[numbers]\n"
        + "".join(
            f"{name} = {number}\n"
            for name, number in (numbers or {"demo": 7, "broken": 9}).items()
        )
    )
    raw = f"https://raw.githubusercontent.com/owner/traces/{COMMIT}/"
    served = {f"https://example.org/{name}.tar.gz": a for name, a in archives.items()}
    served |= {raw + "experiments/traces.zip": zipped, raw + "LICENSE": licence}
    return inputs.Place(projects, traces, tmp_path / "inputs"), served


def fetched(tmp_path, monkeypatch, served_instead=None, numbers=None):
    where, served = place(tmp_path, numbers)
    served |= served_instead or {}
    monkeypatch.setattr(inputs.container, "download_https", served.__getitem__)
    return where, inputs.fetch(where.inputs, where)


def compared(tmp_path, graphs):
    directory = tmp_path / "opt" / "tool"
    directory.mkdir(parents=True)
    (directory / "graphs.json").write_text(json.dumps(graphs))
    child = tmp_path / "child.py"
    child.write_text(FAKE_CHILD)
    return measure.Compared(
        "tool",
        "image",
        sys.executable,
        child,
        measure.SOURCE_IMAGE,
        None,
        str(directory),
        "tool==1.0",
    )


def measured(tmp_path, monkeypatch, graphs, only=()):
    where, refused = fetched(tmp_path / "set", monkeypatch)
    assert refused == 0
    version = {"commit": "a" * 40, "describe": "a", "dirty": False}
    monkeypatch.setattr(run, "git_version", lambda path: version)
    tool = compared(tmp_path, graphs)
    out = tmp_path / "out"
    data = recall.measure_recall(
        tool,
        tool.directory,
        out,
        1024,
        60,
        "sha256:1",
        only,
        where,
        cgroup_memory_max=tmp_path / "none",
        progress=None,
    )
    return data, out / "tool", Path(tool.directory)


def test_the_committed_set_has_a_trace_and_a_licence_per_project():
    projects = inputs.load_projects()
    traces = inputs.load_traces(inputs.TRACES_PATH)
    assert projects.keys() == traces.numbers.keys()
    assert (traces.numbers["grab"], traces.numbers["structlog"]) == (1, 58)
    for name, project in projects.items():
        assert project.kind == "git archive", name
        assert project.url.endswith(f"/tar.gz/{project.version}"), name
        assert project.licence not in ("", "unknown", "none"), name
    assert traces.url(traces.archive) == (
        "https://raw.githubusercontent.com/sola-st/DyPyBench/"
        f"{traces.commit}/experiments/DynaPyt_callgraphs.zip"
    )


def test_the_overlap_with_the_other_sets_is_the_one_that_the_readme_states():
    projects = inputs.load_projects()
    scale = inputs.scale_projects.load_projects()
    macro = tomllib.loads(
        (EVALUATION / "macro-benchmark" / "projects.toml").read_text(encoding="utf-8")
    )
    in_scale = sorted(projects.keys() & scale.keys())
    in_macro = sorted(projects.keys() & macro.keys())
    assert in_scale == ["cerberus", "elasticsearch-dsl-py", "graphene", "python-future"]
    assert in_macro == ["funcy", "marshmallow", "structlog"]
    assert all(projects[name].sha256 == scale[name].sha256 for name in in_scale)
    assert all(projects[name].version != macro[name]["commit"] for name in in_macro)
    readme = " ".join(README.read_text(encoding="utf-8").split())
    for name in in_scale + in_macro:
        assert name in readme.split("## Overlap with the other sets")[1], name


def test_the_readme_gives_every_reason_and_rule_and_the_size_of_the_set():
    readme = README.read_text(encoding="utf-8")
    for key in recall.SET_APART + recall.RULES:
        assert f"| `{key}` |" in readme, key
    assert f"The set has {len(inputs.load_projects())} projects" in " ".join(
        readme.split()
    )


def test_the_inputs_are_the_python_sources_the_licences_and_the_zip(
    tmp_path, monkeypatch, capsys
):
    where, refused = fetched(tmp_path, monkeypatch)
    assert refused == 0
    kept = sorted(
        path.relative_to(where.inputs).as_posix()
        for path in where.inputs.rglob("*")
        if path.is_file()
    )
    assert kept == [
        "projects/broken/COPYING",
        "projects/broken/src/mod.py",
        "projects/demo/LICENSE",
        "projects/demo/pkg/__init__.py",
        "projects/demo/pkg/mod.py",
        "projects/demo/tests/test_mod.py",
        "traces/LICENSE",
        "traces/traces.zip",
    ]
    assert "traces.zip: fetched at sha256:" in capsys.readouterr().out
    assert inputs.read_traces(where) == {"demo": TRACES[7], "broken": TRACES[9]}


def test_a_zip_that_is_not_its_pin_is_refused_and_not_kept(
    tmp_path, monkeypatch, capsys
):
    where, served = place(tmp_path)
    url = next(url for url in served if url.endswith("traces.zip"))
    where, refused = fetched(tmp_path, monkeypatch, {url: served[url] + b"x"})
    assert refused == 1
    assert "traces.zip: refused" in capsys.readouterr().err
    assert not (where.inputs / "traces" / "traces.zip").exists()


def test_a_project_without_a_licence_file_is_refused(tmp_path, monkeypatch, capsys):
    monkeypatch.delitem(SOURCES["demo"], "LICENSE")
    where, refused = fetched(tmp_path, monkeypatch)
    assert refused == 1
    assert "demo: refused: no licence file" in capsys.readouterr().err
    assert not (where.inputs / "projects" / "demo").exists()


def test_a_zip_changed_after_the_fetch_is_not_read(tmp_path, monkeypatch):
    where, _ = fetched(tmp_path, monkeypatch)
    path = where.inputs / "traces" / "traces.zip"
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(ValueError, match="SHA-256"):
        inputs.read_traces(where)


def test_the_entry_points_are_the_files_of_the_packages_and_module_files(
    tmp_path, monkeypatch
):
    where, _ = fetched(tmp_path, monkeypatch)
    projects = inputs.load_projects(where)
    demo, broken = projects["demo"], projects["broken"]
    assert [p.relative_to(demo.root).as_posix() for p in inputs.source_files(demo)] == [
        "pkg/__init__.py",
        "pkg/mod.py",
    ]
    assert inputs.source_files(broken) == [broken.root / "mod.py"]
    assert inputs.package_names(demo) == ("pkg",)
    assert inputs.package_names(broken) == ("mod",)
    assert inputs.tree_files(demo) == [
        "pkg/__init__.py",
        "pkg/mod.py",
        "tests/test_mod.py",
    ]


def test_a_trace_is_mapped_with_the_names_relative_to_the_root(tmp_path, monkeypatch):
    where, _ = fetched(tmp_path, monkeypatch)
    data = recall.mapping(where)
    assert data["projects"]["demo"] == {
        "traced": 5,
        "set_apart": {"callee: not a name": 1},
        "mapped": {"inside": 1, "all": 4},
        "rules": {
            "caller: module": 2,
            "caller: function": 2,
            "inside: function": 1,
            "outside: builtins": 1,
            "outside: builtin type": 1,
            "outside: as written": 1,
            "module: source root": 1,
        },
    }
    assert data["projects"]["broken"]["mapped"] == {"inside": 1, "all": 2}
    assert data["projects"]["broken"]["rules"]["caller: function"] == 2
    assert data["set"] == {
        "projects": 2,
        "traced": 7,
        "set_apart": 1,
        "mapped": {"inside": 2, "all": 6},
        "set_apart_by_reason": {"callee: not a name": 1},
        "rules": {
            "caller: module": 2,
            "caller: function": 4,
            "inside: function": 2,
            "outside: builtins": 1,
            "outside: builtin type": 1,
            "outside: as written": 2,
            "module: source root": 2,
        },
    }


def test_a_set_whose_files_name_other_projects_is_an_invalid_state(
    tmp_path, monkeypatch
):
    where, _ = fetched(tmp_path, monkeypatch, numbers={"demo": 7})
    with pytest.raises(AssertionError, match="name other projects"):
        recall.mapping(where)


def test_inputs_that_are_not_fetched_say_how_to_fetch_them(tmp_path):
    where, _ = place(tmp_path)
    with pytest.raises(measure.MeasureError, match="make eval-dypybench-inputs"):
        recall.mapping(where)


def test_a_tool_is_run_on_each_project_and_scored_over_those_it_finishes(
    tmp_path, monkeypatch
):
    graphs = {
        "demo": {
            "pkg.mod.C": ["<builtin>.len"],
            "pkg.mod": ["pkg.mod.other"],
            "pkg.mod.helper": ["<**PyStr**>.join", "os._Environ.get", "os.getcwd"],
        },
        "broken": "crash",
    }
    data, tool_dir, checkout = measured(tmp_path, monkeypatch, graphs)

    seen = json.loads((checkout / "seen-demo.json").read_text())
    assert [Path(p).name for p in seen["entry_points"]] == ["__init__.py", "mod.py"]
    assert Path(seen["package"]).name == "demo"
    runs = json.loads((tool_dir / "dypybench" / "runs.json").read_text())
    assert runs["benchmark"]["name"] == "dypybench"
    assert (runs["timeout"], runs["memory_limit_mib"], runs["workers"]) == (60, 1024, 1)
    assert {key: r["status"] for key, r in runs["runs"].items()} == {
        "dypybench/broken": "crash",
        "dypybench/demo": "ok",
    }
    assert data == json.loads((tool_dir / "dypybench" / "recall.json").read_text())
    demo, broken = data["projects"]["demo"], data["projects"]["broken"]
    assert (demo["status"], demo["seconds"]) == ("ok", 0.25)
    assert demo["peak_rss_mib"] >= 1.0
    assert demo["mapped"] == {"inside": 1, "all": 4}
    assert demo["found"] == {"inside": 0, "all": 3}
    assert broken["status"] == "crash" and "found" not in broken
    assert (broken["error"], broken["where"]) == ("KeyError: a name", "a.py:1 in f")
    assert broken["mapped"] == {"inside": 1, "all": 2}
    assert data["set"] == 2
    assert data["finished"] == {
        "projects": 1,
        "traced": 5,
        "set_apart": 1,
        "mapped": {"inside": 1, "all": 4},
        "found": {"inside": 0, "all": 3},
    }
    assert data["tool"] == {
        "name": "tool",
        "pin": "tool==1.0",
        "image": "image",
        "image_id": "sha256:1",
    }
    assert data["limits"] == {
        "timeout_seconds": 60,
        "memory_mib": 1024,
        "runs_at_a_time": 1,
    }
    assert (data["harness"], data["traces"]["commit"]) == ("a" * 40, COMMIT)
    assert recall.summary_lines(data) == [
        "tool on DyPyBench: 2 of the set's 2 projects ran, 1 finished",
        "recall over the mapped edges of the finished projects: inside 0.000 (0/1), "
        "all 0.750 (3/4)",
    ]


def test_a_tool_that_finishes_no_project_has_no_recall(tmp_path, monkeypatch):
    data, _, _ = measured(tmp_path, monkeypatch, {"demo": "crash", "broken": "crash"})
    assert data["finished"] == {
        "projects": 0,
        "traced": 0,
        "set_apart": 0,
        "mapped": {"inside": 0, "all": 0},
        "found": {"inside": 0, "all": 0},
    }
    assert len(recall.summary_lines(data)) == 1


def test_only_the_named_projects_run(tmp_path, monkeypatch):
    graphs = {"broken": {"mod.f": ["mod.g"]}}
    data, tool_dir, _ = measured(tmp_path, monkeypatch, graphs, only=["broken"])
    assert list(data["projects"]) == ["broken"] and data["set"] == 2
    assert data["projects"]["broken"]["found"] == {"inside": 1, "all": 1}
    assert not (tool_dir / "dypybench" / "demo.json").exists()


def test_a_name_that_is_not_a_project_is_refused(tmp_path, monkeypatch):
    with pytest.raises(measure.MeasureError, match="other: not a project"):
        measured(tmp_path, monkeypatch, {}, only=["other"])


def recorded(tool_dir, data):
    run_file = {
        "harness": data["harness"],
        "limits": data["limits"],
        "tools": {"tool": {"image_id": data["tool"]["image_id"]}},
    }
    return table.Results(tool_dir.parent, run_file, {}, ())


def test_the_table_gives_the_recall_and_the_projects_finished(tmp_path, monkeypatch):
    graphs = {
        "demo": {"pkg.mod": ["<builtin>.len", "pkg.mod.helper"]},
        "broken": "crash",
    }
    data, tool_dir, _ = measured(tmp_path, monkeypatch, graphs)
    results = recorded(tool_dir, data)
    cells = [cell(results, "tool") for heading, cell in table.COLUMNS[-3:]]
    assert [heading for heading, _ in table.COLUMNS[-3:]] == [
        "DyPyBench finished",
        "DyPyBench inside R",
        "DyPyBench all R",
    ]
    assert cells == ["1 of 2", "1.000", "0.500"]


def test_the_table_refuses_a_recall_of_other_limits_or_of_a_part_of_the_set(
    tmp_path, monkeypatch
):
    graphs = {"broken": {"mod.f": ["mod.g"]}}
    data, tool_dir, _ = measured(tmp_path, monkeypatch, graphs, only=["broken"])
    results = recorded(tool_dir, data)
    with pytest.raises(AssertionError):
        table.dypybench_finished(results, "tool")
    other = results._replace(run=results.run | {"limits": {"memory_mib": 1}})
    with pytest.raises(AssertionError):
        table.dypybench_finished(other, "tool")


def test_the_build_context_lets_in_the_files_that_the_image_copies():
    container = EVALUATION / "container"
    dockerfile = (container / "Dockerfile.dypybench").read_text(encoding="utf-8")
    ignored = (container / "Dockerfile.dypybench.dockerignore").read_text()
    copied = []
    for instruction in dockerfile.replace("\\\n", " ").splitlines():
        words = instruction.split()
        if words[:1] == ["COPY"] and not words[1].startswith("--from="):
            copied += words[1:-1]
    let_in = [line[1:] for line in ignored.splitlines() if line.startswith("!")]
    assert sorted(copied) == sorted(let_in)
    assert all((EVALUATION.parent / path).is_file() for path in copied)
    loaded = {inputs.scale_projects.__file__, inputs.container.__file__}
    read = {inputs.__file__, str(inputs.PROJECTS_PATH), str(inputs.TRACES_PATH)}
    assert {str(EVALUATION.parent / path) for path in copied} == loaded | read
