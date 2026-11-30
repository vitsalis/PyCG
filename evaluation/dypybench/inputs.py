#!/usr/bin/env python3
import hashlib
import importlib.util
import io
import json
import re
import sys
import tomllib
import zipfile
from pathlib import Path, PurePosixPath
from typing import NamedTuple

DYPYBENCH = Path(__file__).resolve().parent
EVALUATION = DYPYBENCH.parent
PROJECTS_PATH = DYPYBENCH / "projects.toml"
TRACES_PATH = DYPYBENCH / "traces.toml"
INPUTS = DYPYBENCH / "inputs"
PROJECTS_DIRECTORY = "projects"
TRACES_DIRECTORY = "traces"
GITHUB = "https://github.com/"
GITHUB_RAW = "https://raw.githubusercontent.com/"
TRACE_MEMBER = "DynaPyt_output/dynapyt_{number}.json"
KEYS = (
    "repository",
    "commit",
    "licence",
    "archive",
    "sha256",
    "size",
    "licence_file",
    "licence_sha256",
    "licence_size",
    "numbers",
)
SOURCE_SUFFIX = ".py"
_SHA256 = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
USAGE = """usage: python3 -I evaluation/dypybench/inputs.py fetch DESTINATION

Fetches the inputs of the DyPyBench set (evaluation/dypybench/README.md)
into DESTINATION: each project of projects.toml into
DESTINATION/projects/<name>, as container/fetch.py fetches the scale set
(checked against its SHA-256, only its Python sources and its licence
files, refused without a licence file), and the zip of the traces and the
licence file of traces.toml into DESTINATION/traces, each checked against
its SHA-256 and its size. It runs in the build of the image
pycg-eval-dypybench (evaluation/container/Dockerfile.dypybench)."""


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


scale_projects = load("scale_projects", EVALUATION / "scale" / "projects.py")
container = load("container_fetch", EVALUATION / "container" / "fetch.py")


class Pinned(NamedTuple):
    path: str
    sha256: str
    size: int

    @property
    def name(self):
        return PurePosixPath(self.path).name


class Traces(NamedTuple):
    repository: str
    commit: str
    licence: str
    archive: Pinned
    licence_file: Pinned
    numbers: dict

    def url(self, pinned):
        assert self.repository.startswith(GITHUB), self.repository
        slug = self.repository.removeprefix(GITHUB)
        return f"{GITHUB_RAW}{slug}/{self.commit}/{pinned.path}"


def _pinned(path, sha256, size):
    relative = PurePosixPath(path)
    assert relative.parts and not relative.is_absolute(), path
    assert ".." not in relative.parts and "\\" not in path, path
    assert _SHA256.fullmatch(sha256), sha256
    assert isinstance(size, int) and size > 0, size
    return Pinned(path, sha256, size)


def load_traces(path):
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    assert sorted(data) == sorted(KEYS), (path, sorted(data))
    assert _COMMIT.fullmatch(data["commit"]), data["commit"]
    numbers = data["numbers"]
    assert numbers, f"{path} names no project"
    assert all(isinstance(n, int) and n > 0 for n in numbers.values()), numbers
    assert len(set(numbers.values())) == len(numbers), "two projects of one trace"
    return Traces(
        data["repository"],
        data["commit"],
        data["licence"],
        _pinned(data["archive"], data["sha256"], data["size"]),
        _pinned(data["licence_file"], data["licence_sha256"], data["licence_size"]),
        dict(numbers),
    )


class Place(NamedTuple):
    projects: Path
    traces: Path
    inputs: Path


COMMITTED = Place(PROJECTS_PATH, TRACES_PATH, INPUTS)


def load_projects(place=COMMITTED):
    sources = Path(place.inputs) / PROJECTS_DIRECTORY
    return scale_projects.load_projects(place.projects, sources)


def source_files(project):
    files = []
    for package in project.packages:
        if package.is_file():
            assert package.suffix == SOURCE_SUFFIX, package
            files.append(package)
        else:
            files += sorted(
                path.resolve()
                for path in package.rglob(f"*{SOURCE_SUFFIX}")
                if path.is_file()
            )
    return files


def package_names(project):
    return tuple(
        ".".join(package.relative_to(project.root).with_suffix("").parts)
        for package in project.packages
    )


def tree_files(project):
    return sorted(
        path.relative_to(project.directory).as_posix()
        for path in project.directory.rglob(f"*{SOURCE_SUFFIX}")
        if path.is_file() and not path.is_symlink()
    )


def checked(data, pinned, where):
    digest = hashlib.sha256(data).hexdigest()
    if (digest, len(data)) != (pinned.sha256, pinned.size):
        raise ValueError(
            f"{where} has {len(data)} bytes and the SHA-256 {digest}, not "
            f"{pinned.size} bytes and {pinned.sha256}"
        )
    return data


def read_traces(place=COMMITTED):
    traces = load_traces(place.traces)
    path = Path(place.inputs) / TRACES_DIRECTORY / traces.archive.name
    data = checked(path.read_bytes(), traces.archive, path)
    found = {}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name, number in traces.numbers.items():
            member = TRACE_MEMBER.format(number=number)
            trace = json.loads(archive.read(member))
            assert isinstance(trace, dict), (path, member)
            found[name] = trace
    return found


def fetch(destination, place=COMMITTED):
    traces = load_traces(place.traces)
    destination = Path(destination)
    refused = container.fetch_scale(destination / PROJECTS_DIRECTORY, place.projects)
    directory = destination / TRACES_DIRECTORY
    directory.mkdir(parents=True)
    for pinned in (traces.archive, traces.licence_file):
        url = traces.url(pinned)
        try:
            data = checked(container.download_https(url), pinned, url)
        except (container.FetchError, ValueError, OSError) as error:
            print(f"{pinned.name}: refused: {error}", file=sys.stderr)
            refused += 1
            continue
        (directory / pinned.name).write_bytes(data)
        print(f"{pinned.name}: fetched at sha256:{pinned.sha256}")
    return refused


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2 or argv[0] != "fetch":
        print(USAGE, file=sys.stderr)
        return 2
    return 1 if fetch(argv[1]) else 0


if __name__ == "__main__":
    sys.exit(main())
