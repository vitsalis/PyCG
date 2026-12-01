# Comparison

The evaluation measures PyCG against what Python does. The comparison puts
other static call graph generators for Python through the same sets, the
same runner, the same scorer and the same limits, so that their values can
be read next to PyCG's.

No gate reads the comparison: it is for reporting, and a change of PyCG is
still judged by the evaluation alone.

## The tools

| Tool | What runs | Pin | Runs on |
|---|---|---|---|
| `pycg` | PyCG, the program of this repository | The commit that is measured | The harness's image, as in the evaluation |
| `pycg-2021` | PyCG 2021: the analysis of PyCG's 2021 paper, in Python | Commit `046479ebcbc27a3ff7a7fa45cc08336726fb0bc9` of this repository | CPython 3.14 of the harness's image |
| `pyan3` | pyan3 2.9.0 (`github.com/Technologicat/pyan`), the wheel of PyPI | `pyan3==2.9.0`, with the SHA-256 of every wheel in `pyan-requirements.txt` | CPython 3.15 of its own image |
| `jarvis` | JARVIS: the directory `Jarvis/tool/Jarvis` of `github.com/pythonJaRvis/pythonJaRvis.github.io` | Commit `8871b86494a1aec0095686ffa543994a7361af88` of that repository | CPython 3.13 of its own image |

**PyCG 2021 is not the 2021 release unchanged.** It is the 2021 analysis as
commit `046479e` holds it: the 2021 code ported to run on Python 3.12 to
3.15, with the small fixes that the port needed. `git diff 8d5dc408 046479e
-- pycg` shows every line of the engine that the port changed. The
benchmarks hold syntax up to Python 3.14, and the port is what lets the 2021
analysis run on an interpreter that reads it.

**pyan3 and JARVIS are not in this repository.** The build of each tool's
image fetches it: pip checks every wheel against its hash, and git checks
the commit. Neither tool's code is copied here or redistributed, and the
child scripts hold none of it. Each runs on the newest Python it supports.
pyan3 2.9.0 declares Python below 3.16. JARVIS uses `ast.Num`, which Python
3.14 removed. Each image also holds the harness's Python, which runs the
watcher.

| Tool | Licence | How it is used |
|---|---|---|
| `pyan3` | GPL-2.0-or-later, as its wheel declares | Through its Python interface, inside its own image |
| `jarvis` | Apache-2.0 by the header of 23 of the tool's 27 Python files. Its repository has no licence file for the tool at the pin | Through its command line, inside its own image |

## What is the same for every tool

| Choice | What every tool gets |
|---|---|
| Sets | The micro-benchmark and the macro-benchmark of the evaluation, with their ground truths, the [DyPyBench set](../dypybench/README.md), with its traces, and the [scale set](../scale/README.md): 20 large packages without a ground truth, on which only finishing, time and memory are measured |
| Entry points | Micro-benchmark: the case's `main.py`. Macro-benchmark, DyPyBench set and scale set: every `.py` file of the analysed packages. The root is the directory that PyCG gets |
| Runner | One watcher starts every tool, without network, measures its time and peak memory and enforces the limits |
| Time limit | 1,800 s for one run, the time limit of the evaluation's runs |
| Memory cap | 16,384 MiB for one run: the resident memory of the tool's processes, sampled by the watcher. The container has 512 MiB more, which the harness needs to outlive a tool that the cap kills |
| Concurrency | One run at a time |
| Scorer | The evaluation's scorer counts the edges of every item, by its own rules |

The time limit and the memory cap are choices of the comparison, not
measurements. Each result records the limits it was measured under, and
tools measured under different limits are never recorded together.

The recorded results name two commits: the one whose harness measured,
the same for every tool, and the one that gathered the measurements into
the record. They differ when a later commit records what an earlier one
measured.

## Runs that do not finish

A tool does not finish an item (a case of the micro-benchmark, a package
of the macro-benchmark or of the scale set) when its run crashes, passes
the time limit or passes the memory cap, or when the item's syntax is
newer than the tool's Python reads. Each tool runs on the newest Python it
supports.

An item that a tool does not finish is left out of that tool's precision
and recall: none of the item's ground-truth edges counts as missed, and
none of the tool's edges counts. Each tool's precision and recall are
summed over the items it finishes, and the table gives that number beside
them, as in "52 of 60".

So a tool is not charged for the items it gives up on: read its precision
and recall together with its finished count. The recorded results keep the
status, the counts, the time and the peak memory of every item, so that
another rule (a run that does not finish as an empty call graph, say) can
be computed from them without a run.

## How the table counts

| Choice | Why |
|---|---|
| Precision and recall | Over the items that the tool finishes (above) |
| Names | Edges are compared in normalised names: the 2021 names of the builtin types, the class-body callers and the generator type are renamed to the benchmark's. The gate compares raw names, so PyCG's values here can differ from the evaluation's |
| Time and memory | The mean over the macro-benchmark packages that every tool of the table finishes, so that every tool is timed on the same packages |
| Large packages | The packages of the scale set that the tool finishes, of the 20, then the mean time and peak memory over the packages that every tool of the table finishes. A tool is recorded only when it was measured on all 20, at the commit, in the image and under the limits of its benchmark runs |
| DyPyBench | Recall only, as a trace cannot show precision: the share of the mapped traced edges that the tool's graph has, on the edges whose callee is inside the project and on all of them, over the projects that the tool finishes, out of 47 |

## How each tool is invoked

A tool runs at its pin by its documented invocation. It is never changed to
do better on a set.

| Tool | Invocation | Adapted |
|---|---|---|
| `pycg` | `pycg --package ROOT ENTRY...` | Nothing: the scorer reads its document |
| `pycg-2021` | `CallGraphGenerator(ENTRIES, ROOT, -1, "call-graph")`, then `output()`: what its command line does for `pycg --package ROOT ENTRY...`, a fixed point without a bound on its iterations | Python's hash seed is 0, so that every run gives the same graph. Its output is already a map from a caller to its callees |
| `pyan3` | `CallGraphVisitor(FILES, root=ROOT)`: what its command line does for `pyan3 FILES --root ROOT`, with the defaults of every option | The files it gets, one change of its node type, and its "uses" edges become call edges ([pyan3](#pyan3)) |
| `jarvis` | `jarvis_cli.py ENTRY... --package ROOT -o OUT`: its command line with its defaults, so without `--precision` and without `--decy` | One import before it starts, the names of the builtin types, and its edges to classes ([JARVIS](#jarvis)) |

The child script of pyan3 and of JARVIS counts the edges it drops, by
class, in the `dropped` of the run's record in `runs.json`; after the
table, `table.py` prints their sums per tool and benchmark. The sums are
of the micro- and the macro-benchmark only: the counts of the DyPyBench
set stay in its `runs.json` and those of the scale set in `scale.json`,
per run. The seconds of a run are the tool's own: converting its output is
not timed.

Both tools give edges to classes, and no ground truth has a class of the
analysed files as a callee: for a call of a class it names the `__init__`
that runs. These edges are dropped for both tools. Kept, each would count
against the tool's precision, so the choice favours the two tools.

## pyan3

pyan3 reads only the files it is given and follows no import. It gets every
`.py` file of the item: on the macro-benchmark the entry points, on the
micro-benchmark every `.py` file of the case.

pyan3 gives "uses" edges between nodes of several kinds, some of them not
defined in the files. Its command line draws only the defined nodes. The
child script keeps a uses edge as a call edge when the command line draws
both ends and the target is code:

| A uses edge | What becomes of it | Class in `dropped` |
|---|---|---|
| Both ends defined in the files; the target is a function, a method, a static method or a class method | A call edge, both names as written. pyan3's full names are the benchmark's: `pkg.mod.Class.method`, and a package's `__init__.py` is the package | |
| An end that the files do not define: a target that pyan3 did not resolve (`*.name`), or anything outside the files | Dropped. pyan3 has no node for code outside the files, so it gives no edge to a callee outside the package | `an end that the files do not define` |
| Both ends defined; the target is a class, a module, a name, an attribute, an imported item or a scope | Dropped: the target is not a function. For a call of a class of the files pyan3 also gives the edge to its `__init__`, which is kept | `the target is not code: KIND`, with pyan3's word for the kind |

What is not changed:

- A caller that is a class stays the class. The scorer's normalised names
  move it to the scope that runs the class body.
- A use that is not a call (a function passed as an argument, `x = f`) is
  an edge: pyan3 does not tell the two apart.
- pyan3 has no node for a lambda or a comprehension: it folds them into the
  enclosing function.

**One change of pyan3's node type.** pyan3's `Node` has no hash of its own,
so it hashes by its address, and a set of nodes iterates in an order that
differs from process to process. Where an import can resolve to two nodes
of the same name, pyan3 takes the first of such a set, so two runs can give
different graphs. Before the analysis starts, the child script gives `Node`
the hash of its namespace and name, two fields that pyan3 sets once;
equality stays identity. With Python's hash seed at 0 every run then gives
the same graph. No rule of pyan3's inference changes; where it has such a
choice, the node it takes can differ from a run without the change.

## JARVIS

JARVIS gets the entry points and the root that PyCG gets. Without
`--entry_point`, every function of the given modules is an entry. Its
output is a map from a caller to its callees, in the names of PyCG 2021,
which are the benchmark's but for the builtin types:

| JARVIS writes | What becomes of it | Counted as |
|---|---|---|
| `<str>.m`, `<list>.m`, `<int>.m`; a bare `<list>` | `<builtin>.str.m`, `<builtin>.list.m`, `<builtin>.int.m`; `<builtin>.list` | `renamed` |
| `<map>.m`; a bare `<map>` (JARVIS's name for a dict) | `<builtin>.dict.m`; `<builtin>.dict` | `renamed` |
| A name that still holds a marker of the tool (`<RETURN>`, `<**INVALID**>`, a builtin type that is not the first part) | Kept as written. It matches no name of a ground truth, so its edge counts against JARVIS's precision | `unmapped` |
| An edge to a class of the files that is not also the name of a function or a module. JARVIS links the scope that defines a class to the class (`main` to `main.A` for a `class A` of `main.py`) | Dropped, as pyan3's edges to classes are (above) | `dropped`, class `the callee is a class of the files` |
| Every other name: a module, `pkg.mod.Class.method`, a lambda `<lambdaN>`, `<builtin>.name` | Kept as written | |

Without `--decy` JARVIS reads no code outside the package. Its output still
names callees outside it: the builtins, and what a module imports and calls
by name (`itertools.chain`). A method of a value that JARVIS cannot resolve
is written as its bare name (`append`), which matches nothing.

**One import before JARVIS starts.** JARVIS puts an import hook of its own
first, one that gives modules empty sources, and then calls
`importlib.invalidate_caches()`. On Python 3.10 and later that call imports
`importlib.metadata`, through the hook, and fails. The child script imports
`importlib.metadata` before it starts JARVIS, so that the module is already
loaded, as it is on the Python 3.8 of JARVIS's own instructions.

## The Rust engine against the Python engine

PyCG's engine was written in Python until the tag `python-engine-final`,
the last commit that holds it. That commit also holds the Rust engine as a
port of the same analysis, with the same cap of 5,000 objects per node, so
the two give byte-identical call graphs there and differ only in time and
memory. The engine of today has a cap of 1,000 and later changes of the
analysis: its call graphs are not expected to be theirs, and its time and
memory are those of another analysis.

| Engine | What runs | Measured by |
|---|---|---|
| `python` | The Python engine at `python-engine-final`, on CPython 3.14 of the harness's image | The harness of the tag, in a worktree of it |
| `rust` | The Rust engine at `python-engine-final` | The harness of the tag, in a worktree of it |
| `now` | The engine of the commit that is measured | The comparison: its results of `pycg`, above |

| Choice | Value |
|---|---|
| Sets | The micro-benchmark, the macro-benchmark and the scale set, and not the DyPyBench set, on which the engines of the tag are not measured. The cases, packages and pins of the tag are those of today: the benchmarks' programs and the scale set did not change since |
| Concurrency | One run at a time |
| Time limit | 1,800 s for one run: the tag's runner has the time limit of today's |
| Memory cap, scale set | The cap of the comparison, 16,384 MiB, for the three engines |
| Memory cap, benchmarks | None at the tag, whose runs share a container of 6 GiB; the cap of the comparison for `now` |

A measurement of the two engines of the tag fails unless their call graphs
are byte-identical on every item that both finish, and the three engines
are recorded only when they are measured on the same items. The recorded
results hold, for each engine, its commit and the limits of each set, and
for each item and engine the outcome, the time, the peak memory and the
SHA-256 of the call graph.
