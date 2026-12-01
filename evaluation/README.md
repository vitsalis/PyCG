# Evaluation

PyCG claims that its call graphs hold the calls that a program makes, and
few others. The evaluation checks that claim against what Python does when
the code runs.

Every change then shows whether it makes PyCG better or worse, and on which
kind of code.

## The sets

```mermaid
flowchart LR
    micro["Micro-benchmark"] --> scores["Precision and recall"]
    macro["Macro-benchmark"] --> scores
    traces["Dynamic traces"] -->|"check the ground truths of"| macro
    scale["Scale set"] --> cost["Time, peak memory, finished or not"]
    dypybench["DyPyBench set"] --> recall["Recall of each compared tool"]
```

| Set | What it is | Why it exists |
|---|---|---|
| Micro-benchmark | Small programs, one language feature each, grouped by kind of feature, each with the call graph that Python gives when it runs | A case that fails names the feature that PyCG gets wrong, which a large program cannot do. It grew from the benchmark of PyCG's 2021 paper. |
| Macro-benchmark | 60 real packages at pinned releases, each with a hand-written call graph of its source, built site by site from the source and, where the package's tests run, checked against its trace | Real code, where the features mix and most calls cross modules and classes. It shows how well PyCG does on the packages that people analyse, on calls inside the package and into code outside it. |
| Dynamic traces | For each macro-benchmark package whose tests run, the calls that the package made while its own test suite ran: a lower bound of its call graph | A hand-written ground truth can miss a call; a trace records calls that really happen, so every traced call must be in the ground truth. |
| Scale set | 20 large packages, pinned by release or commit, with no ground truth and no score | It shows whether PyCG finishes on large packages, and in how much time and memory under a memory cap. The benchmarks' packages are small enough to analyse in seconds, so they cannot show that. |
| DyPyBench set | 47 projects of the DyPyBench benchmark (Bouzenia et al., 2024), pinned by commit, with the calls that DyPyBench traced while their test suites ran | A check from outside: other researchers chose the projects and recorded the calls. It gives the recall of each tool of the comparison against calls that happened. It is measured for reporting and never developed on, and no gate reads it. |

The directory of each set has a README with how it was built.
[benchmark-rules.md](benchmark-rules.md) holds the rules by which the
ground truths are written, audited and extended.

## How a change is measured

```mermaid
flowchart LR
    change["A change and its base"] --> runs["Micro-benchmark and macro-benchmark runs of each"]
    runs --> scores["Six measures of each"]
    scores --> gate{"Is any measure more than 0.01 below the base's?"}
    gate -->|"no"| pass["Pass"]
    gate -->|"yes"| fail["Fail"]
```

The six measures are the precision and recall of the first three rows of
the results below.

| Measure | Definition |
|---|---|
| Precision | The share of PyCG's edges that are in the ground truth |
| Recall | The share of the ground truth's edges that PyCG finds |
| Inside | Macro-benchmark edges whose callee is in the analysed package |
| Outside | Macro-benchmark edges to builtins, the standard library and other packages, whose names depend on how a tool models code that it does not analyse |

The macro-benchmark's values sum the counts over the 60 packages. The
fourth row of the results, not gated, sums the outside counts without the
packages whose ground truths declare open path or receiver sets (einops,
fabric, jsonpickle): at those sites the ground truth is a lower bound
([benchmark-rules.md](benchmark-rules.md), "Scoring").

## Results

Measured by CI on main at commit f30b608a:

| Set | Precision | Recall |
|---|---|---|
| Micro-benchmark, all edges | 0.953 | 0.951 |
| Macro-benchmark, inside the package | 0.936 | 0.884 |
| Macro-benchmark, outside the package | 0.946 | 0.818 |
| Macro-benchmark, outside the package, without packages with open sets | 0.958 | 0.896 |

On the scale set, PyCG finishes all 20 packages, each in under 2 minutes
and 6 GiB ([scale/README.md](scale/README.md)).

## Comparison with other tools

[comparison/README.md](comparison/README.md) puts other call graph
generators through the same sets, runner, scorer and limits, measures
every tool's recall on the DyPyBench set
([dypybench/README.md](dypybench/README.md)), and puts the Rust engine
next to the last Python engine. No gate reads it. Its README has
[the results](comparison/README.md#results) of PyCG, PyCG 2021, pyan3 and
JARVIS, measured on 2026-12-01.
