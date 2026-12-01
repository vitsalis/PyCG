# DyPyBench set

The macro-benchmark's ground truths are written by the people who develop
PyCG, on packages that PyCG is developed on. The DyPyBench set is a check
from outside: projects chosen by other researchers, with the calls that
their test suites made, recorded by those researchers.

Each tool of the [comparison](../comparison/README.md) is measured on it for
recall: the share of the traced calls that the tool's call graph has.

| | |
|---|---|
| Source | [DyPyBench](https://github.com/sola-st/DyPyBench) at commit `bccfda78e3b7e4d8a65dfa58d1b0cd3bd35c127d`, under the MIT licence |
| Paper | Islem Bouzenia, Bajaj Piyush Krishan and Michael Pradel, "DyPyBench: A Benchmark of Executable Python Software", FSE 2024 |
| Traces | `experiments/DynaPyt_callgraphs.zip` of that commit: 91,547 bytes, SHA-256 `1b0c7d5551464ccd5bbd54864c7b45b89b1cd775cef374fd5330be5fa84b0c44` |
| Projects | 47 of DyPyBench's 50, each pinned by the URL and the SHA-256 of the archive of one commit |
| Ground truth | None: a trace is a lower bound, so only recall is measured |
| Gate | None reads the set, and no change of PyCG is judged by it |

## Measured, never developed on

The set is worth something only as long as nobody tunes a tool to it. Nobody
reads the edges that a tool misses on it to change PyCG, its stubs, a
benchmark or the scorer, and no change gives a result on this set as its
reason. PyCG is measured on it for reporting, beside the other tools.

## What a trace shows

DyPyBench ran the test suite of each project under
[DynaPyt](https://github.com/sola-st/DynaPyt), which recorded each call as a
pair of names: the function that made the call and the function that was
called. The zip holds one such dynamic call graph per project.

| A trace shows | A trace does not show |
|---|---|
| Calls that happened: every traced edge is an edge of the project's call graph | Calls that the tests did not run: an edge outside the trace may exist, so precision cannot be measured |
| The callee by its runtime name, `module.__qualname__` | The call site, the receiver or the arguments |

The traces are small. The 47 projects have 9,403 distinct traced edges, from
3 (pypdf) to 1,438 (PythonRobotics) per project: a sample of what the tests
execute, not all of it.

## Projects

DyPyBench lists its projects by repository, without a commit. Its
installation script takes each at the last commit of its default branch up
to 2023-01-18, and the set pins that commit, taken at the end of that day
(UTC).

The set has 47 projects. Three of DyPyBench's 50 are left out, one of them
with a trace: DyPyBench's own set of traced projects has 48.

| Project | Why it is left out |
|---|---|
| akshare | No commit to recover: its repository has no commit before 2023-01-18 (its oldest is of 2025-03-31) |
| python-diskcache | The zip holds no trace of it |
| python-patterns | Its tree at the pinned commit has no licence file, and the repository fetches no tree without one. Its trace has 92 edges, of which the mapping gives 72 and sets 20 apart |

A tool analyses every `.py` file of the analysed packages, with the
directory that holds them as the root. Traced, mapped and inside are the
counts of the mapping below.

| Project | Commit | Analysed packages | Licence | Traced | Mapped | Inside |
|---|---|---|---|---|---|---|
| grab | 2d170c31a3 | `grab` | MIT | 367 | 331 | 126 |
| PythonRobotics | 15ab19688b | `AerialNavigation`, `ArmNavigation`, `Bipedal`, `Control`, `Localization`, `Mapping`, `PathPlanning`, `PathTracking`, `SLAM`, `utils` | MIT | 1,438 | 1,248 | 325 |
| flask-api | fdba680df6 | `flask_api` | BSD-2-Clause | 169 | 143 | 44 |
| schedule | 3eac646a8d | `schedule` | MIT | 105 | 83 | 29 |
| Pillow | bf0abdca27 | `PIL` (in `src/`) | HPND | 321 | 284 | 179 |
| supervisor | a7cb60d58b | `supervisor` | BSD-3-Clause-Modification | 26 | 25 | 7 |
| streamparse | aabd9d057f | `streamparse` | Apache-2.0 | 287 | 271 | 99 |
| dh-virtualenv | 9bd6d3fac3 | `dh_virtualenv` | GPL-2.0-or-later | 94 | 58 | 8 |
| pdoc | 0550275026 | `pdoc` | Unlicense | 279 | 259 | 62 |
| click | 725e3e4a8d | `click` (in `src/`) | BSD-3-Clause | 384 | 329 | 122 |
| delegator.py | 194aa92543 | `delegator.py` | MIT | 19 | 19 | 5 |
| uvicorn | 2351d5ff2b | `uvicorn` | BSD-3-Clause | 17 | 17 | 1 |
| pydub | 996cec42e9 | `pydub` | MIT | 123 | 111 | 33 |
| pyjwt | 0a99cc2427 | `jwt` | MIT | 146 | 127 | 53 |
| cerberus | 8765b31744 | `cerberus` | ISC | 59 | 57 | 16 |
| errbot | 1389003642 | `errbot`, `tools` | GPL-3.0-or-later | 300 | 267 | 61 |
| black | 7e6d3fac19 | `black`, `blackd`, `blib2to3` (in `src/`) | MIT | 100 | 93 | 39 |
| thefuck | ceeaeab94b | `thefuck` | MIT | 57 | 53 | 23 |
| python-future | af1db970b0 | `_dummy_thread`, `_markupbase`, `_thread`, `builtins`, `copyreg`, `future`, `html`, `http`, `libfuturize`, `libpasteurize`, `past`, `queue`, `reprlib`, `socketserver`, `tkinter`, `winreg`, `xmlrpc` (in `src/`) | MIT | 127 | 117 | 18 |
| python-decouple | 9cc2f7e3b2 | `decouple.py` | MIT | 81 | 54 | 15 |
| arrow | 74a759b884 | `arrow` | Apache-2.0 | 16 | 16 | 3 |
| pudb | cd27015ae2 | `pudb` | MIT | 186 | 164 | 40 |
| seaborn | a47b97e4b9 | `seaborn` | BSD-3-Clause | 203 | 173 | 55 |
| pyfilesystem2 | 8ed9dc495d | `fs` | MIT | 159 | 133 | 58 |
| wtforms | 96021e2574 | `wtforms` (in `src/`) | BSD-3-Clause | 539 | 384 | 158 |
| funcy | 5f23815f22 | `funcy` | BSD-3-Clause | 756 | 611 | 253 |
| graphene | 52143473ef | `graphene` | MIT | 193 | 171 | 69 |
| geopy | 5e6e88839f | `geopy` | MIT | 205 | 188 | 82 |
| pyquery | ca860115ee | `pyquery` | BSD-3-Clause | 51 | 50 | 17 |
| requests | 61c324da43 | `requests` | Apache-2.0 | 492 | 435 | 142 |
| blinker | c074cdd063 | `blinker` | MIT | 95 | 70 | 36 |
| zerorpc-python | be578354c0 | `zerorpc` | MIT | 135 | 122 | 42 |
| elasticsearch-dsl-py | 5874ff6bd5 | `elasticsearch_dsl` | Apache-2.0 | 525 | 454 | 227 |
| marshmallow | b80adb0b09 | `marshmallow` (in `src/`) | MIT | 56 | 54 | 19 |
| pypdf | 3560550eee | `pypdf` | BSD-3-Clause | 3 | 3 | 1 |
| lektor | 74bce90961 | `lektor` | BSD-3-Clause | 143 | 134 | 19 |
| celery | e54780f800 | `celery` | BSD-3-Clause | 92 | 86 | 17 |
| furl | 774846234f | `furl` | Unlicense | 131 | 124 | 57 |
| moviepy | 6b8523079f | `moviepy` | MIT | 171 | 159 | 68 |
| webassets | 6370997d54 | `webassets` (in `src/`) | BSD-2-Clause | 207 | 186 | 67 |
| html2text | d51fb1dfb6 | `html2text` | GPL-3.0 | 76 | 71 | 36 |
| gunicorn | 48eda22a4b | `gunicorn` | MIT | 26 | 25 | 1 |
| mezzanine | e719286e06 | `mezzanine` | BSD-2-Clause | 62 | 58 | 8 |
| code2flow | c2c22afe5e | `code2flow` | MIT | 81 | 80 | 21 |
| pickledb | fd3776366d | `pickledb.py` | BSD-3-Clause | 26 | 26 | 16 |
| pyvips | f45a63fbf0 | `pyvips` | MIT | 238 | 179 | 91 |
| structlog | bcfc7f9e60 | `structlog` (in `src/`) | MIT OR Apache-2.0 | 37 | 33 | 11 |
| All 47 | | | | 9,403 | 8,135 | 2,879 |

The licence of each project is read from the licence files of its pinned
archive.

| Project | How its commit differs from the rule |
|---|---|
| Pillow, black, marshmallow, pypdf | The default branch got a commit on 2023-01-18 itself: the commit at the end of the day is used |
| cerberus | Pinned on its branch `main`: today's default branch lacks files that the trace's callers are in, and the rule on `main` gives a commit that has them |

## How a tool is measured

1. The tool analyses each project once, under the limits of the comparison.
2. The names of the project's trace are mapped to the benchmark's names, as
   the next section says. An edge whose names do not map is set apart, with
   its reason: it is in no count of any tool.
3. A mapped edge is found when the tool's call graph has it. Both sides are
   compared in the comparison's normalised names, and two names of one
   function outside the project count as one callee
   (`common/same_function.json`), as in every score of the evaluation.
4. Recall is the found share of the mapped edges, summed over the projects
   that the tool finishes. Inside counts the edges whose callee is a
   definition of the project; all counts every mapped edge.

A project that a tool does not finish (a crash, the time limit, the memory
cap) is left out of that tool's recall: nothing is counted as missed. The
result gives the number of projects that the tool finished, out of 47.

## How names are mapped

DynaPyt and the benchmark name the same function differently:

| | DynaPyt writes | The benchmark writes |
|---|---|---|
| Caller | `.DyPyBench.temp.project<N>.`, the path of the file with dots, then the function's name after the name of its nearest enclosing class: `file.C.f`, also for a function nested in a method | The module, then the qualified name: `module.C.m.f` |
| Callee | The runtime `module.__qualname__`: `pkg.mod.outer.<locals>.inner`, and a class for a call that makes an object | The function that runs: `pkg.mod.outer.inner`, and `pkg.mod.C.__init__` for a call of `C` |

The mapping reads only the syntax of the project's files. Each traced edge
takes one caller rule and one callee rule; a callee inside the project also
takes a module rule. The counts are over the 47 projects.

| Rule | What it maps | Edges |
|---|---|---|
| `caller: module` | A call at the top level of a file: the module | 1,024 |
| `caller: function` | `file.f`: the one function `f` of the file outside any class | 3,004 |
| `caller: method` | `file.C.f`: the one function `f` whose nearest enclosing class is `C` | 4,137 |
| `inside: function` | A function of the project, by its module and its qualified name without `<locals>` and the names of comprehensions | 2,559 |
| `inside: lambda` | `<lambda>`: the only lambda of its scope, `<lambda1>` | 42 |
| `inside: re-export` | A name that a module imports from another module of the project, followed to its definition | 0 |
| `inside: class, own __init__` | A class: its own `__init__`, with the proof below | 256 |
| `inside: class, inherited __init__` | A class: the first `__init__` of its method resolution order, with the proof below | 52 |
| `outside: builtins` | `builtins.f` becomes `<builtin>.f` | 1,892 |
| `outside: builtin type` | `str.join`, a method of a builtin type written without a module, becomes `<builtin>.str.join` | 1,246 |
| `outside: as written` | Any other name, without `<locals>` | 2,118 |
| `module: source root` | The callee's module is a file under the root, found as Python imports it: a package before a module file | 2,909 |
| `module: repository root` | The callee's module is a file named from the top of the tree | 0 |

The caller's file is the longest prefix of the name that is a file of the
tree, followed by at most a class and a function. A lambda counts in its
scope only where code creates it, as the compiler of the traced Python
(3.10) does: no annotation under `from __future__ import annotations`, a
variable annotation only at the level of a module or a class, the
annotations of a function where it is defined, default values always.

Of the 9,403 traced edges, 1,238 (13.2 %) are set apart. The other 8,165
map to 8,135 distinct edges, since two traced names can be one function.

| Reason | An edge is set apart when | Edges |
|---|---|---|
| `caller: no project prefix` | The caller is not `.DyPyBench.temp.project<N>.` of this trace | 0 |
| `caller: file not in the commit` | No file of the tree has the caller's path | 0 |
| `caller: not a function of the file` | No function of the file has that name and class | 3 |
| `caller: several functions` | Several functions of the file have that name and class | 92 |
| `caller: file does not parse` | The caller's file does not parse | 0 |
| `caller: outside the analysis root` | The caller's file is outside the root | 0 |
| `callee: not a name` | The callee is the text of an object (a mock, a string), not a name | 450 |
| `callee: no module` | The trace gives a function or a method without its module (`open`, `Pattern.match`) | 228 |
| `callee: not a definition` | The callee's module is the project's, and the name is not defined there | 7 |
| `callee: one of several lambdas` | `<lambda>` in a scope with several lambdas | 27 |
| `class: not at the top level` | Condition 1 of the proof fails | 34 |
| `class: name not bound once` | Condition 2 fails | 14 |
| `class: decorator` | Condition 3 fails | 19 |
| `class: keyword` | Condition 4 fails | 59 |
| `class: base not proved` | Condition 5 fails | 65 |
| `class: __new__ or __init_subclass__` | Condition 6 fails | 38 |
| `class: __init__ not one def` | Condition 7 fails | 1 |
| `class: scope declaration` | Condition 8 fails | 0 |
| `class: attribute set` | Condition 9 fails | 7 |
| `class: namespace access` | Condition 10 fails | 15 |
| `class: __set_name__ in the project` | Condition 11 fails | 42 |
| `callee: no method resolution order` | The bases cannot be ordered, or a class inherits from itself | 0 |
| `callee: constructor not in the project` | A known base other than `object` and `abc.ABC` comes before every `__init__` of the project in the order: the constructor may be the builtin's | 49 |
| `callee: class without __init__` | No class of the order before `object` has an `__init__`: the benchmark has no edge for such a call | 50 |
| `callee: file does not parse` | The callee's file does not parse | 0 |
| `callee: outside the analysis root` | The callee's file is in the tree and outside the root | 38 |

### The proof of a constructor

A traced call of a class says that an object was made, not which function
ran. It maps to the first `__init__` of the class's method resolution order
only when the class and every class of its hierarchy (its bases, theirs, and
so on) meet every condition below. Then `type.__call__` makes the object
with the `__new__` of a known base and runs that `__init__`.

1. **At the top level.** The class is defined by a `class` statement at the
   top level of its module, not inside a class or a function, and no base is
   read as `Outer.Inner`.
2. **Bound once.** The class's name, and every name that its bases, its
   metaclass or its decorators read, is bound exactly once at the top level
   of its module, by one `class` statement or one import that is a statement
   of the module itself: no assignment, `del`, loop, `with`, `except` or
   `match` target, walrus, `def`, second import or class, `global`
   declaration, and no `*` import that may bind it. A name that nothing
   binds is the builtin. An imported name is resolved by the same rule in
   the module that it comes from. No module of the hierarchy writes an
   attribute named as the last name of one of these names, on any object.
3. **Decorator.** The class has no decorator, except
   `functools.total_ordering`, which returns the class and adds only the
   comparisons that it lacks.
4. **Keyword.** The class has no keyword other than one `metaclass=` that
   names a plain metaclass, and no `**`. Plain: `type`, `abc.ABCMeta`, or a
   class of the project that meets conditions 1 and 2, has no decorator and
   no keyword, whose bases are all plain metaclasses, that binds none of
   `mro`, `__call__`, `__new__`, `__init__`, `__prepare__` and
   `__init_subclass__`, and whose module meets conditions 9 and 10.
5. **Base.** Every base is a class of the project that meets these
   conditions, or a known base: `object`, `abc.ABC`, `BaseException`,
   `Exception`, `ValueError`, `RuntimeError`, `OSError` and its alias
   `IOError`, `dict`, `list`, `tuple`. Their `__new__` makes an object of
   exactly the class called and they define no `__init_subclass__`; a test
   checks their method resolution orders against Python.
6. **`__new__`.** No class of the hierarchy binds `__new__` or
   `__init_subclass__`.
7. **`__init__`.** A class of the hierarchy binds `__init__` at most once,
   by an undecorated `def` that is a statement of its body.
8. **Scope declaration.** The body of a class of the hierarchy has no
   `global` or `nonlocal` statement.
9. **Attribute set.** The module of a class of the hierarchy sets or deletes
   none of `__init__`, `__new__`, `__call__`, `__class__`, `__bases__`,
   `__mro__` and `__init_subclass__` on any object, and calls `setattr` or
   `delattr` with none of them as a literal name, by any name that the
   module binds to these functions.
10. **Namespace access.** That module does not use the names `locals`,
    `vars`, `globals`, `exec` or `eval`, as a name or as an attribute.
11. **`__set_name__`.** No file of the project defines or sets
    `__set_name__`, which the creation of a class calls on the values of its
    body.

The reason of an edge that is set apart is the first condition, in this
order, that the class fails by itself; if it fails none, the reason of its
first base that fails, base by base in the order of its `class` statement.

The method resolution order is C3 over the hierarchy, the known bases with
their own orders. `abc.ABC` is passed over, as it has no `__init__`.

### What the mapping assumes

| Assumption or limit | Consequence |
|---|---|
| Closed classes: no other code changes a class after its `class` statement (a function that receives the class and sets its attributes, `setattr` with a computed name, a decorator applied by hand, the `__set_name__` of a library, code that writes another frame's namespace) | A project that breaks it gets a wrong mapping for the classes concerned, for every tool alike |
| Condition 10 sees the five names as they are written | A namespace function behind an import alias (`from builtins import locals as namespace`) is not seen: the class stays mapped |
| Condition 2 sees the last name that a class statement writes | A rebinding behind an import alias, or of a prefix of a dotted name (`base.inner = other` before `class Child(base.inner.Base)`), is not seen: the class stays mapped |
| DynaPyt gives a call inside a lambda to the function around it, and a call in a default value to the function that has the parameter | The benchmark gives the first to the lambda and the second to the enclosing scope: such an edge counts as missed for every tool |

So recall is over the mapped edges, given the mapping. The share of edges
set apart does not bound the errors among the mapped edges, and treating
every tool alike does not prove an equal bias: a wrong mapping can cost one
tool more than another.

## Overlap with the other sets

Seven projects of the set are also in another set of the evaluation.

| Project | Other set | Same source? |
|---|---|---|
| marshmallow, funcy, structlog | Macro-benchmark, with a hand-written ground truth | No: the macro-benchmark pins a later release of each (4.4.0, 2.1, 26.1.0), and this set a commit of 2023 or before |
| cerberus, python-future, graphene, elasticsearch-dsl-py | Scale set, with no ground truth and no score | Yes: the same archive, by the same SHA-256 |

PyCG is developed against the ground truths of the first three, on later
code of the same projects, so its recall on them here is not a result on
unseen projects. On the other four, only PyCG's time and memory were
measured before.

## Where the inputs are

The build of the image `pycg-eval-dypybench` downloads the 47 archives, the
zip and DyPyBench's licence file, checks each against its SHA-256, and keeps
of a project only its `.py` files and its licence and notice files. Nothing
fetched is installed, imported or run, and no tool has network when it
analyses a project. GitHub makes the archive of a commit when it is asked
for, and does not promise the same bytes for ever: a build that fails on an
archive's SHA-256 says so, and the archive is then pinned again from the
same commit.
