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

**PyCG 2021 is not the 2021 release unchanged.** It is the 2021 analysis as
commit `046479e` holds it: the 2021 code ported to run on Python 3.12 to
3.15, with the small fixes that the port needed. `git diff 8d5dc408 046479e
-- pycg` shows every line of the engine that the port changed. The
benchmarks hold syntax up to Python 3.14, and the port is what lets the 2021
analysis run on an interpreter that reads it.

## What is the same for every tool

| Choice | What every tool gets |
|---|---|
| Sets | The micro-benchmark and the macro-benchmark of the evaluation, with their ground truths |
| Entry points | Micro-benchmark: the case's `main.py`. Macro-benchmark: every `.py` file of the analysed packages. The root is the directory that PyCG gets |
| Runner | One watcher starts every tool, without network, measures its time and peak memory and enforces the limits |
| Time limit | 1,800 s for one run, the time limit of the evaluation's runs |
| Memory cap | 16,384 MiB for one run: the resident memory of the tool's processes, sampled by the watcher. The container has 512 MiB more, which the harness needs to outlive a tool that the cap kills |
| Concurrency | One run at a time |
| Scorer | The evaluation's scorer counts the edges of every item, by its own rules |

The time limit and the memory cap are choices of the comparison, not
measurements. Each result records the limits it was measured under, and
tools measured under different limits are never recorded together.

## Runs that do not finish

A tool does not finish an item (a case of the micro-benchmark, a package
of the macro-benchmark) when its run crashes, passes the time limit or
passes the memory cap, or when the item's syntax is newer than the tool's
Python reads. Each tool runs on the newest Python it supports.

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

## How each tool is invoked

A tool runs at its pin by its documented invocation. It is never changed to
do better on a set.

| Tool | Invocation | Adapted |
|---|---|---|
| `pycg` | `pycg --package ROOT ENTRY...` | Nothing: the scorer reads its document |
| `pycg-2021` | `CallGraphGenerator(ENTRIES, ROOT, -1, "call-graph")`, then `output()`: what its command line does for `pycg --package ROOT ENTRY...`, a fixed point without a bound on its iterations | Python's hash seed is 0, so that every run gives the same graph. Its output is already a map from a caller to its callees |
