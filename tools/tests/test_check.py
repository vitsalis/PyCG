import importlib.util
import sys
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "tools_check", Path(__file__).resolve().parents[2] / "tools" / "check.py"
)
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)


@pytest.mark.parametrize(
    ("changed", "names"),
    [
        ([], ["lint"]),
        (["README.md", "docs/design.md", "docs/format.md"], ["lint"]),
        (["crates/analysis/src/lib.rs"], ["lint", "rust"]),
        (["Cargo.toml", "Cargo.lock", "clippy.toml"], ["lint", "rust"]),
        (["tests/cases/calls/a/expected.json"], ["lint", "rust"]),
        (["tests/known_failures.txt"], ["lint", "rust"]),
        (["tools/generate_stubs.py"], ["lint", "tools"]),
        (["tools/tests/test_check.py"], ["lint", "tools"]),
        (["tests/triage.py"], ["lint", "tools"]),
        (["evaluation/tests/test_benchmark_validator.py"], ["lint", "micro"]),
        (
            ["evaluation/micro-benchmark/snippets/classes/call/main.py"],
            ["lint", "rust", "micro"],
        ),
        (["evaluation/micro-benchmark/validate.py"], ["lint", "micro", "evaluation"]),
        (["evaluation/common/gate.py"], ["lint", "evaluation"]),
        (["AGENTS.md"], ["lint", "evaluation"]),
        (["pyproject.toml"], ["lint", "tools", "evaluation"]),
        (["uv.lock"], ["lint", "tools", "evaluation"]),
        (["Makefile", ".github/workflows/ci.yml"], ["lint"]),
        (
            [
                "crates/pycg/src/main.rs",
                "tools/check.py",
                "evaluation/micro-benchmark/README.md",
                "evaluation/README.md",
            ],
            ["lint", "rust", "tools", "micro", "evaluation"],
        ),
    ],
)
def test_a_change_runs_the_checks_of_what_it_touches(changed, names):
    assert check.scoped(changed) == names


@pytest.mark.parametrize(
    "path",
    [
        "crates/analysis/src/lib.rs",
        "Cargo.toml",
        "Cargo.lock",
        "rust-toolchain.toml",
        "evaluation/micro-benchmark/snippets/a/b/callgraph.json",
        "evaluation/metrics.json",
        "tools/check.py",
        "tests/known_failures.txt",
        "Makefile",
        ".github/workflows/ci.yml",
    ],
)
def test_a_change_that_can_move_the_metrics_runs_the_evaluation(path):
    needed, lines = check.detect_eval(["README.md", path], "origin/main")
    assert needed and lines[1:] == [f"- `{path}`"]


@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        "docs/design.md",
        "AGENTS.md",
        "tests/cases/calls/a/expected.json",
        "tests/known_failures.txt.orig",
        "pycg-notes.md",
        "Makefile.local",
        "tools/tests/test_check.py",
        "tools/data/unicode.py",
        "evaluation/comparison/measure.py",
        "evaluation/comparison/results/run.json",
        "evaluation/dypybench/recall.py",
        "evaluation/dypybench/projects.toml",
        "clippy.toml",
        "pyproject.toml",
        "uv.lock",
    ],
)
def test_another_change_skips_the_evaluation(path):
    needed, lines = check.detect_eval([path], "origin/main")
    assert not needed and lines[0].startswith("### Evaluation: skipped")


def test_an_excluded_change_with_one_that_can_move_the_metrics_runs_the_evaluation():
    changed = ["tools/tests/test_check.py", "tools/check.py"]
    needed, lines = check.detect_eval(changed, "origin/main")
    assert needed and lines[1:] == ["- `tools/check.py`"]


def test_an_unreadable_diff_runs_the_evaluation():
    needed, lines = check.detect_eval(None, "origin/nowhere")
    assert needed and "unreadable" in lines[0]


def test_an_unknown_base_leaves_the_diff_unreadable():
    assert check.changed_files("refs/heads/no-such-branch-of-pycg") is None


def test_the_diff_has_the_changes_and_the_untracked_files(monkeypatch):
    answers = {
        ("merge-base", "base", "HEAD"): ["abc"],
        ("diff", "--no-renames", "--name-only", "abc"): ["crates/a.rs", "b.md"],
        ("ls-files", "--others", "--exclude-standard"): ["new.py", "b.md"],
    }
    monkeypatch.setattr(check, "git", lambda *args: answers[args])
    assert check.changed_files("base") == ["b.md", "crates/a.rs", "new.py"]
    answers[("ls-files", "--others", "--exclude-standard")] = None
    assert check.changed_files("base") is None


@pytest.mark.parametrize(
    "path",
    [
        "crates/analysis/src/lib.rs",
        "Cargo.toml",
        "Cargo.lock",
        "rust-toolchain.toml",
        "clippy.toml",
        "tests/cases/calls/a/expected.json",
        "tests/known_failures.txt",
        "evaluation/micro-benchmark/snippets/a/b/callgraph.json",
        "Makefile",
        ".github/workflows/ci.yml",
    ],
)
def test_a_change_that_the_rust_job_reads_runs_it(path):
    needed, lines = check.detect_rust(["README.md", path], "origin/main")
    assert needed and lines[1:] == [f"- `{path}`"]


@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        "docs/design.md",
        "AGENTS.md",
        "tests/triage.py",
        "tests/known_failures.txt.orig",
        "Makefile.local",
        "tools/check.py",
        "evaluation/common/gate.py",
        "evaluation/micro-benchmark/validate.py",
        "evaluation/metrics.json",
        "pyproject.toml",
        "uv.lock",
    ],
)
def test_another_change_skips_the_rust_job(path):
    needed, lines = check.detect_rust([path], "origin/main")
    assert not needed and lines[0].startswith("### Rust: skipped")


def test_the_rust_job_reads_every_trigger_of_the_rust_check():
    assert set(check.TRIGGERS["rust"]) <= set(check.RUST_PATHS)


def test_an_unreadable_diff_runs_the_rust_job():
    needed, lines = check.detect_rust(None, "origin/nowhere")
    assert needed and "unreadable" in lines[0]


def test_detect_appends_its_outputs(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(check, "changed_files", lambda base: ["docs/design.md"])
    outputs = tmp_path / "outputs"
    outputs.write_text("other=1\n")
    assert check.main(["--base", "x", "--detect", str(outputs)]) == 0
    assert outputs.read_text() == "other=1\neval=false\nrust=false\n"
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("### Evaluation: skipped")
    assert out[1].startswith("### Rust: skipped")


def test_detect_decides_each_job_on_its_own_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "changed_files", lambda base: ["tools/check.py"])
    outputs = tmp_path / "outputs"
    assert check.main(["--base", "x", "--detect", str(outputs)]) == 0
    assert outputs.read_text() == "eval=true\nrust=false\n"


def test_a_failed_check_prints_its_output_and_fails_the_run(monkeypatch, capsys):
    monkeypatch.setattr(check, "changed_files", lambda base: [])
    monkeypatch.setattr(
        check, "CHECKS", {"lint": (sys.executable, "-c", "print('bad'); exit(1)")}
    )
    assert check.main(["--base", "x"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("lint         FAIL") and "bad" in out
