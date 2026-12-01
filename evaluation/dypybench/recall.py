#!/usr/bin/env python3
import argparse
import ast
import builtins
import datetime
import hashlib
import importlib.util
import re
import sys
import warnings
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import NamedTuple

DYPYBENCH = Path(__file__).resolve().parent
EVALUATION = DYPYBENCH.parent
BENCHMARK = "dypybench"
RECALL = "recall.json"
RUNS = "runs.json"
TRACE_PREFIX = re.compile(r"^\.DyPyBench\.temp\.project(\d+)\.(.+)$")
CALLER_NAMES_AFTER_ITS_FILE_MAX = 2
DESCRIPTION = """Measures the recall of one tool of the comparison against
the traces of the DyPyBench set (evaluation/dypybench/README.md).

    python3 -I evaluation/dypybench/recall.py map
    python3 -I evaluation/dypybench/recall.py run TOOL --checkout PATH \\
        --out OUT --memory-mib 16384 --image-id ID [--project NAME ...]

`map` runs no tool: it maps the names of each trace to the benchmark's and
prints, as JSON, the traced, mapped and set-apart edges of each project and
of the set, with the count of each rule and of each reason. `run` runs TOOL,
a table of evaluation/comparison/tools.toml, on each project (or only on
each NAME), one run at a time under the limits, and writes
OUT/TOOL/dypybench/: a call graph per project that finished, runs.json and
recall.json (per project its run, its counts and the mapped edges that the
graph has; the sums over the projects that finished). The inputs come from
`make eval-dypybench-inputs`."""


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


measure = load("comparison_measure", EVALUATION / "comparison" / "measure.py")
run, score, scale = measure.run, measure.score, measure.scale
inputs = load("dypybench_inputs", DYPYBENCH / "inputs.py")


def _parts(relpath):
    return tuple(PurePosixPath(relpath).with_suffix("").parts)


class Source:
    def __init__(self, files, root, source_root=""):
        self.files = sorted(files)
        self.root = Path(root)
        self.source_root = source_root
        self.present = frozenset(self.files)
        self.keys = {".".join(_parts(f)): f for f in self.files}
        self._scopes = {}

    def caller_file(self, dotted):
        parts = dotted.split(".")
        for end in range(
            len(parts), max(len(parts) - CALLER_NAMES_AFTER_ITS_FILE_MAX - 1, 0), -1
        ):
            relpath = self.keys.get(".".join(parts[:end]))
            if relpath is not None:
                return relpath, parts[end:]
        return None

    def module_file(self, name):
        path = name.replace(".", "/")
        for directory, rule in (
            (self.source_root, "source root"),
            ("", "repository root"),
        ):
            prefix = f"{directory}/" if directory else ""
            for candidate in (f"{prefix}{path}/__init__.py", f"{prefix}{path}.py"):
                if candidate in self.present:
                    return candidate, rule
        return None, None

    def import_name(self, relpath):
        for directory in (self.source_root, ""):
            if _under(relpath, directory):
                inner = (
                    relpath[len(directory.rstrip("/")) + 1 :] if directory else relpath
                )
                return ".".join(_module_parts(inner))
        return ".".join(_module_parts(relpath))

    def scopes(self, relpath):
        if relpath not in self._scopes:
            self._scopes[relpath] = _scope_tree(self.root / relpath)
        return self._scopes[relpath]


def _module_parts(relpath):
    parts = _parts(relpath)
    return parts[:-1] if parts[-1] == "__init__" and len(parts) > 1 else parts


def _under(relpath, directory):
    return not directory or relpath.startswith(directory.rstrip("/") + "/")


def _relative_module(relpath, directory):
    if not _under(relpath, directory):
        return None
    inner = relpath[len(directory.rstrip("/")) + 1 :] if directory else relpath
    if inner == "__init__.py":
        return None
    return ".".join(_module_parts(inner))


class Scope:
    def __init__(self, kind, name, nearest_class=None, node=None):
        self.kind = kind
        self.name = name
        self.nearest_class = nearest_class
        self.node = node
        self.children = {}
        self.lambdas = []
        self.functions = []

    def add(self, scope):
        self.children.setdefault(scope.name, []).append(scope)


def _scope_tree(path):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(Path(path).read_bytes())
    except SyntaxError, ValueError:
        return None
    module = Scope("module", "", node=tree)
    module.postponed = _postponed(tree)
    _walk(tree, module, module, (), None)
    for scope in _all_scopes(module):
        scope.lambdas.sort(key=lambda s: (s.node.lineno, s.node.col_offset))
        for number, lam in enumerate(scope.lambdas, 1):
            lam.name = f"<lambda{number}>"
    return module


def _all_scopes(scope):
    yield scope
    for group in scope.children.values():
        for child in group:
            yield from _all_scopes(child)
    for lam in scope.lambdas:
        yield from _all_scopes(lam)


def _postponed(tree):
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            if any(alias.name == "annotations" for alias in node.names):
                return True
    return False


def _annotations(function, postponed):
    if postponed:
        return []
    args = function.args
    every = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
    found = [a.annotation for a in every if a is not None and a.annotation]
    return found + ([function.returns] if function.returns else [])


def _walk(node, scope, module, path, nearest_class):
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = child.args
            parts = [*child.decorator_list, *args.defaults, *args.kw_defaults]
            parts += _annotations(child, module.postponed)
            for part in parts:
                if part is not None:
                    _walk_one(part, scope, module, path, nearest_class)
            function = Scope("function", child.name, nearest_class, child)
            scope.add(function)
            module.functions.append(((*path, function), function))
            for statement in child.body:
                _walk_one(statement, function, module, (*path, function), nearest_class)
        elif isinstance(child, ast.ClassDef):
            for part in [*child.decorator_list, *child.bases, *child.keywords]:
                _walk_one(part, scope, module, path, nearest_class)
            cls = Scope("class", child.name, nearest_class, child)
            scope.add(cls)
            for statement in child.body:
                _walk_one(statement, cls, module, (*path, cls), child.name)
        elif isinstance(child, ast.AnnAssign):
            parts = [child.target, child.value]
            if not module.postponed and scope.kind in ("module", "class"):
                parts.append(child.annotation)
            for part in parts:
                if part is not None:
                    _walk_one(part, scope, module, path, nearest_class)
        elif isinstance(child, ast.Lambda):
            _walk_one(child.args, scope, module, path, nearest_class)
            lam = Scope("lambda", "<lambda>", nearest_class, child)
            scope.lambdas.append(lam)
            _walk_one(child.body, lam, module, (*path, lam), nearest_class)
        else:
            _walk(child, scope, module, path, nearest_class)


def _walk_one(node, scope, module, path, nearest_class):
    _walk(ast.Module(body=[node], type_ignores=[]), scope, module, path, nearest_class)


def qualname(path):
    return ".".join(scope.name for scope in path)


_QUALNAME_ONLY = {"<locals>", "<listcomp>", "<dictcomp>", "<setcomp>", "<genexpr>"}
_RUNTIME_NAME = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*(\.([A-Za-z_][A-Za-z0-9_]*|<[a-z]+>))*$"
)
_BUILTIN_TYPES = frozenset(
    name for name, value in vars(builtins).items() if isinstance(value, type)
)

CONSTRUCTOR_PROOF = (
    "class: not at the top level",
    "class: name not bound once",
    "class: decorator",
    "class: keyword",
    "class: base not proved",
    "class: __new__ or __init_subclass__",
    "class: __init__ not one def",
    "class: scope declaration",
    "class: attribute set",
    "class: namespace access",
    "class: __set_name__ in the project",
    "callee: no method resolution order",
    "callee: constructor not in the project",
    "callee: class without __init__",
)
SET_APART = (
    "caller: no project prefix",
    "caller: file not in the commit",
    "caller: not a function of the file",
    "caller: several functions",
    "caller: file does not parse",
    "caller: outside the analysis root",
    "callee: not a name",
    "callee: no module",
    "callee: not a definition",
    "callee: one of several lambdas",
    *CONSTRUCTOR_PROOF,
    "callee: file does not parse",
    "callee: outside the analysis root",
)
RULES = (
    "caller: module",
    "caller: function",
    "caller: method",
    "inside: function",
    "inside: lambda",
    "inside: re-export",
    "inside: class, own __init__",
    "inside: class, inherited __init__",
    "outside: builtins",
    "outside: builtin type",
    "outside: as written",
    "module: source root",
    "module: repository root",
)
NOT_ONCE = object()
WRITTEN_ATTRIBUTES = frozenset(
    {
        "__init__",
        "__new__",
        "__call__",
        "__class__",
        "__bases__",
        "__mro__",
        "__init_subclass__",
    }
)
METACLASS_MEMBERS = frozenset(
    {"mro", "__call__", "__new__", "__init__", "__prepare__", "__init_subclass__"}
)
NAMESPACES = frozenset({"locals", "vars", "globals", "exec", "eval"})
NOT_BOUND = "class: name not bound once"
SETTERS = frozenset({"setattr", "delattr", "__setattr__", "__delattr__"})
PLAIN_METACLASSES = frozenset({"builtins.type", "abc.ABCMeta"})
_EXCEPTION = ("builtins.Exception", "builtins.BaseException", "builtins.object")
KNOWN_BASES = {
    "builtins.object": ("builtins.object",),
    "builtins.BaseException": ("builtins.BaseException", "builtins.object"),
    "builtins.Exception": _EXCEPTION,
    "builtins.ValueError": ("builtins.ValueError", *_EXCEPTION),
    "builtins.RuntimeError": ("builtins.RuntimeError", *_EXCEPTION),
    "builtins.OSError": ("builtins.OSError", *_EXCEPTION),
    "builtins.IOError": ("builtins.OSError", *_EXCEPTION),
    "builtins.dict": ("builtins.dict", "builtins.object"),
    "builtins.list": ("builtins.list", "builtins.object"),
    "builtins.tuple": ("builtins.tuple", "builtins.object"),
    "abc.ABC": ("abc.ABC", "builtins.object"),
}
WITHOUT_INIT = frozenset({"abc.ABC"})
HARMLESS_DECORATORS = frozenset({"functools.total_ordering"})


class Mapper:
    def __init__(self, source, number, root=""):
        self.source = source
        self.number = number
        self.root = root
        self.module_rules = {}
        self._classes = {}
        self._bindings = {}
        self._writes = {}
        self._set_name = None
        self._reach = {}
        self._imports = None

    def benchmark_name(self, relpath, qual):
        module = _relative_module(relpath, self.root)
        if module is None:
            return None
        return f"{module}.{qual}" if qual else module

    def caller(self, name):
        match = TRACE_PREFIX.match(name)
        if not match or int(match[1]) != self.number:
            return None, "caller: no project prefix"
        found = self.source.caller_file(match[2])
        if found is None:
            return None, "caller: file not in the commit"
        relpath, rest = found
        if not rest:
            rule, qual = "caller: module", ""
        else:
            tree = self.source.scopes(relpath)
            if tree is None:
                return None, "caller: file does not parse"
            cls, function = (None, rest[0]) if len(rest) == 1 else rest
            matches = sorted(
                {
                    qualname(path)
                    for path, scope in tree.functions
                    if scope.name == function and scope.nearest_class == cls
                }
            )
            if not matches:
                return None, "caller: not a function of the file"
            if len(matches) > 1:
                return None, "caller: several functions"
            rule = "caller: function" if cls is None else "caller: method"
            qual = matches[0]
        mapped = self.benchmark_name(relpath, qual)
        if mapped is None:
            return None, "caller: outside the analysis root"
        return mapped, rule

    def callee(self, name):
        if not _RUNTIME_NAME.match(name):
            return None, "callee: not a name", False
        parts = name.split(".")
        if parts[0] == "builtins":
            return (*_outside(parts), False)
        for end in range(len(parts) - 1, 0, -1):
            relpath, module_rule = self.source.module_file(".".join(parts[:end]))
            if relpath is not None:
                rest = [p for p in parts[end:] if p not in _QUALNAME_ONLY]
                mapped, rule = self._inside(relpath, rest, set())
                self.module_rules[name] = f"module: {module_rule}"
                return mapped, rule, True
        return (*_outside(parts), False)

    def _inside(self, relpath, rest, seen):
        tree = self.source.scopes(relpath)
        if tree is None:
            return None, "callee: file does not parse"
        if not rest:
            return None, "callee: not a definition"
        path, problem = _find(tree, rest)
        if problem:
            return None, problem
        if path is None:
            return self._reexport(relpath, rest, seen)
        rule = "inside: function"
        last = path[-1]
        if last.kind == "lambda":
            rule = "inside: lambda"
        elif last.kind == "class":
            found = self._constructor(relpath, path)
            if found[0] is None:
                return found
            (relpath, path), rule = found
        mapped = self.benchmark_name(relpath, qualname(path))
        if mapped is None:
            return None, "callee: outside the analysis root"
        return mapped, rule

    def _reexport(self, relpath, rest, seen):
        if (relpath, rest[0]) in seen:
            return None, "callee: not a definition"
        seen.add((relpath, rest[0]))
        target = self._imported(relpath, rest)
        if target is None:
            return None, "callee: not a definition"
        mapped, rule = self._inside(*target, seen)
        if mapped is not None and rule == "inside: function":
            rule = "inside: re-export"
        return mapped, rule

    def _imported(self, relpath, names):
        bound = self._binding(relpath, names[0])
        if bound is None:
            return None
        dotted = [*bound, *names[1:]]
        for end in range(len(dotted), 0, -1):
            found, _ = self.source.module_file(".".join(dotted[:end]))
            if found is not None:
                return found, dotted[end:]
        return None

    def _binding(self, relpath, name):
        tree = self.source.scopes(relpath).node
        package = self.source.import_name(relpath).split(".")
        if not relpath.endswith("__init__.py"):
            package = package[:-1]
        for node in _top_level(tree):
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if (alias.asname or alias.name) == name:
                        base = (
                            package[: len(package) - node.level + 1]
                            if node.level
                            else []
                        )
                        module = (node.module or "").split(".")
                        return [p for p in (*base, *module, alias.name) if p]
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname == name:
                        return alias.name.split(".")
                    if alias.asname is None and alias.name.split(".")[0] == name:
                        return [name]
        return None

    def _constructor(self, relpath, path):
        if len(path) != 1:
            return None, "class: not at the top level"
        order, problem = self._proved(relpath, path[0], frozenset())
        if order is None:
            return None, problem
        for index, entry in enumerate(order):
            if entry in KNOWN_BASES:
                if entry == "builtins.object":
                    return None, "callee: class without __init__"
                if entry in WITHOUT_INIT:
                    continue
                return None, "callee: constructor not in the project"
            scope = self._classes[entry]
            init = [
                s for s in scope.children.get("__init__", []) if s.kind == "function"
            ]
            if init:
                rule = (
                    "inside: class, own __init__"
                    if index == 0
                    else "inside: class, inherited __init__"
                )
                return (entry[0], (scope, init[0])), rule
        return None, "callee: class without __init__"

    def _proved(self, relpath, scope, active):
        key = (relpath, scope.name)
        if key in active:
            return None, "callee: no method resolution order"
        problems, bases = self._class_problems(relpath, scope)
        if problems:
            return None, min(problems, key=CONSTRUCTOR_PROOF.index)
        orders = []
        for kind, found in bases:
            if kind == "class":
                order, problem = self._proved(*found, active | {key})
                if order is None:
                    return None, problem
            else:
                order = list(KNOWN_BASES[found])
            orders.append(order)
        modules, names = {relpath}, set(_last_names(_read_by(scope.node)))
        for kind, found in bases:
            if kind == "class":
                reach = self._reach[(found[0], found[1].name)]
                modules |= reach[0]
                names |= reach[1]
        if any(self._module_writes(module)[0] & names for module in modules):
            return None, NOT_BOUND
        bases = [order[0] for order in orders] or ["builtins.object"]
        merged = _c3_merge([*orders, bases] if orders else [bases])
        if merged is None:
            return None, "callee: no method resolution order"
        self._classes[key] = scope
        self._reach[key] = (frozenset(modules), frozenset(names))
        return [key, *merged], None

    def _class_problems(self, relpath, scope):
        node = scope.node
        problems, bases = set(), []
        if self._bound_once(relpath, scope.name) is not node:
            problems.add(NOT_BOUND)
        for decorator in node.decorator_list:
            kind, found = self._read(relpath, decorator)
            if kind != "outside" or found not in HARMLESS_DECORATORS:
                problems.add("class: decorator")
        for keyword in node.keywords:
            if keyword.arg != "metaclass" or not self._plain_metaclass(
                relpath, keyword.value, frozenset()
            ):
                problems.add("class: keyword")
        for base in node.bases:
            kind, found = self._read(relpath, base)
            if kind is None:
                problems.add(found)
            elif kind == "class" or (kind == "outside" and found in KNOWN_BASES):
                bases.append((kind, found))
            else:
                problems.add("class: base not proved")
        body, _, declarations = _scope_bindings(node.body)
        if "__new__" in body or "__init_subclass__" in body:
            problems.add("class: __new__ or __init_subclass__")
        inits = body.get("__init__", [])
        if inits and not (
            len(inits) == 1
            and isinstance(inits[0], ast.FunctionDef)
            and not inits[0].decorator_list
            and any(inits[0] is statement for statement in node.body)
        ):
            problems.add("class: __init__ not one def")
        if declarations:
            problems.add("class: scope declaration")
        written, namespace = self._module_writes(relpath)
        if written & WRITTEN_ATTRIBUTES:
            problems.add("class: attribute set")
        if namespace:
            problems.add("class: namespace access")
        if self._set_name_in_project():
            problems.add("class: __set_name__ in the project")
        return problems, bases

    def _plain_metaclass(self, relpath, expression, active):
        kind, found = self._read(relpath, expression)
        if kind == "outside":
            return found in PLAIN_METACLASSES
        if kind != "class":
            return False
        owner, scope = found
        key = (owner, scope.name)
        node = scope.node
        if (
            key in active
            or self._bound_once(owner, scope.name) is not node
            or node.decorator_list
            or node.keywords
            or not node.bases
        ):
            return False
        body, _, declarations = _scope_bindings(node.body)
        if METACLASS_MEMBERS & body.keys() or declarations:
            return False
        written, namespace = self._module_writes(owner)
        if written & (WRITTEN_ATTRIBUTES | METACLASS_MEMBERS) or namespace:
            return False
        if written & _last_names(node.bases):
            return False
        return all(
            self._plain_metaclass(owner, base, active | {key}) for base in node.bases
        )

    def _read(self, relpath, expression):
        return self._value(relpath, _dotted(expression), frozenset())

    def _value(self, relpath, names, seen):
        if names is None:
            return None, "class: base not proved"
        node = self._bound_once(relpath, names[0])
        if node is NOT_ONCE:
            return None, "class: name not bound once"
        if node is None:
            if not hasattr(builtins, names[0]):
                return None, "class: name not bound once"
            value = ("outside", f"builtins.{names[0]}")
        elif isinstance(node, ast.ClassDef):
            tree = self.source.scopes(relpath)
            scope = [s for s in tree.children[node.name] if s.node is node][0]
            value = ("class", (relpath, scope))
        elif isinstance(node, ast.Import):
            alias = [a for a in node.names if _import_binds(a) == names[0]][0]
            value = self._module(alias.name if alias.asname else names[0])
        else:
            alias = [a for a in node.names if _from_binds(a) == names[0]][0]
            module = self._absolute(relpath, node.level, node.module)
            value = self._attribute(self._module(module), alias.name, seen)
        for name in names[1:]:
            value = self._attribute(value, name, seen)
        return value

    def _attribute(self, value, name, seen):
        kind, found = value
        if kind == "outside":
            return "outside", f"{found}.{name}"
        if kind is None:
            return value
        if kind == "class":
            nested = any(s.kind == "class" for s in found[1].children.get(name, []))
            reason = "not at the top level" if nested else "base not proved"
            return None, f"class: {reason}"
        submodule = f"{found}.{name}"
        is_submodule = submodule in self._import_names()
        relpath, _ = self.source.module_file(found)
        if relpath is None:
            if is_submodule:
                return "module", submodule
            return None, "class: name not bound once"
        node = self._bound_once(relpath, name)
        if node is None and is_submodule:
            return "module", submodule
        if node in (None, NOT_ONCE) or is_submodule or (relpath, name) in seen:
            return None, "class: name not bound once"
        return self._value(relpath, [name], seen | {(relpath, name)})

    def _module(self, dotted):
        names = self._import_names()
        if dotted in names or any(n.startswith(f"{dotted}.") for n in names):
            return "module", dotted
        return "outside", dotted

    def _import_names(self):
        if self._imports is None:
            self._imports = frozenset(
                name
                for name in map(self.source.import_name, self.source.files)
                if self.source.module_file(name)[0] is not None
            )
        return self._imports

    def _absolute(self, relpath, level, module):
        package = self.source.import_name(relpath).split(".")
        if not relpath.endswith("__init__.py"):
            package = package[:-1]
        base = package[: len(package) - level + 1] if level else []
        return ".".join(p for p in (*base, *(module or "").split(".")) if p)

    def _bound_once(self, relpath, name):
        tree = self.source.scopes(relpath)
        if tree is None:
            return NOT_ONCE
        names, stars, declared = self._module_bindings(relpath)
        if name in declared or any(
            self._star_may_bind(relpath, star, name, frozenset()) for star in stars
        ):
            return NOT_ONCE
        nodes = names.get(name, [])
        if not nodes:
            return None
        node = nodes[0]
        if (
            len(nodes) == 1
            and isinstance(node, (ast.ClassDef, ast.Import, ast.ImportFrom))
            and any(node is statement for statement in tree.node.body)
        ):
            return node
        return NOT_ONCE

    def _star_may_bind(self, relpath, star, name, seen):
        module = self._absolute(relpath, star.level, star.module)
        target, _ = self.source.module_file(module)
        if target is None or target in seen or self.source.scopes(target) is None:
            return True
        exported = _literal_all(self.source.scopes(target).node)
        if exported is not None:
            return exported is NOT_ONCE or name in exported
        if name.startswith("_"):
            return False
        names, stars, declared = self._module_bindings(target)
        if name in names or name in declared:
            return True
        if f"{module}.{name}" in self._import_names():
            return True
        return any(
            self._star_may_bind(target, other, name, seen | {relpath})
            for other in stars
        )

    def _module_bindings(self, relpath):
        if relpath not in self._bindings:
            tree = self.source.scopes(relpath).node
            names, stars, _ = _scope_bindings(tree.body)
            declared = {
                name
                for node in ast.walk(tree)
                if isinstance(node, ast.Global)
                for name in node.names
            }
            self._bindings[relpath] = (names, stars, declared)
        return self._bindings[relpath]

    def _module_writes(self, relpath):
        if relpath not in self._writes:
            tree = self.source.scopes(relpath).node
            spellings = _setter_spellings(tree)
            written, namespace = set(), False
            annotations = {
                id(node.target)
                for node in ast.walk(tree)
                if isinstance(node, ast.AnnAssign) and node.value is None
            }
            for node in ast.walk(tree):
                if isinstance(node, ast.Name):
                    namespace = namespace or node.id in NAMESPACES
                elif isinstance(node, ast.Attribute):
                    namespace = namespace or node.attr in NAMESPACES
                    if isinstance(node.ctx, (ast.Store, ast.Del)) and (
                        id(node) not in annotations
                    ):
                        written.add(node.attr)
                elif isinstance(node, ast.Call):
                    func, arguments = node.func, []
                    if isinstance(func, ast.Name) and func.id in spellings:
                        arguments = node.args[1:2]
                    elif isinstance(func, ast.Attribute) and func.attr in SETTERS:
                        arguments = node.args[:2]
                    written.update(
                        a.value
                        for a in arguments
                        if isinstance(a, ast.Constant) and isinstance(a.value, str)
                    )
            self._writes[relpath] = (frozenset(written), namespace)
        return self._writes[relpath]

    def _set_name_in_project(self):
        if self._set_name is None:
            self._set_name = False
            for relpath in self.source.files:
                tree = self.source.scopes(relpath)
                if tree is not None and any(
                    _names_set_name(node) for node in ast.walk(tree.node)
                ):
                    self._set_name = True
                    break
        return self._set_name


def _last_name(expression):
    if isinstance(expression, ast.Attribute):
        return expression.attr
    if isinstance(expression, ast.Name):
        return expression.id
    return None


def _setter_spellings(tree):
    spellings = set(SETTERS)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            spellings.update(
                a.asname for a in node.names if a.asname and a.name in SETTERS
            )
    assignments = [n for n in ast.walk(tree) if isinstance(n, ast.Assign)]
    while True:
        found = {
            target.id
            for node in assignments
            if _last_name(node.value) in spellings
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        if found <= spellings:
            return spellings
        spellings |= found


def _read_by(class_node):
    return [
        *class_node.bases,
        *(keyword.value for keyword in class_node.keywords),
        *class_node.decorator_list,
    ]


def _last_names(expressions):
    return frozenset(names[-1] for names in map(_dotted, expressions) if names)


def _names_set_name(node):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return node.name == "__set_name__"
    if isinstance(node, ast.Name):
        return node.id == "__set_name__" and isinstance(node.ctx, ast.Store)
    if isinstance(node, ast.Attribute):
        return node.attr == "__set_name__" and isinstance(node.ctx, ast.Store)
    return isinstance(node, ast.Constant) and node.value == "__set_name__"


def _import_binds(alias):
    return alias.asname or alias.name.split(".")[0]


def _from_binds(alias):
    return alias.asname or alias.name


def _dotted(expression):
    names = []
    while isinstance(expression, ast.Attribute):
        names.insert(0, expression.attr)
        expression = expression.value
    if not isinstance(expression, ast.Name):
        return None
    return [expression.id, *names]


def _scope_bindings(statements):
    names, stars, declarations = {}, [], []
    pending = list(statements)
    while pending:
        node = pending.pop()
        bound = []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.append(node.name)
            pending.extend(node.decorator_list)
            if isinstance(node, ast.ClassDef):
                pending.extend([*node.bases, *node.keywords])
            else:
                pending.append(node.args)
                pending.extend([node.returns] if node.returns else [])
        elif isinstance(node, ast.Lambda):
            pending.append(node.args)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            declarations.append(node)
        elif isinstance(node, ast.Import):
            bound.extend(_import_binds(alias) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    stars.append(node)
                else:
                    bound.append(_from_binds(alias))
        else:
            if isinstance(node, ast.Name) and isinstance(
                node.ctx, (ast.Store, ast.Del)
            ):
                bound.append(node.id)
            elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
                bound.extend([node.name] if node.name else [])
            elif isinstance(node, ast.MatchMapping) and node.rest:
                bound.append(node.rest)
            pending.extend(ast.iter_child_nodes(node))
        for name in bound:
            names.setdefault(name, []).append(node)
    return names, stars, declarations


def _literal_all(tree):
    uses = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "__all__"]
    if not uses:
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        if (
            len(uses) == 1
            and targets == [uses[0]]
            and isinstance(node.value, (ast.List, ast.Tuple))
            and all(
                isinstance(e, ast.Constant) and isinstance(e.value, str)
                for e in node.value.elts
            )
        ):
            return {e.value for e in node.value.elts}
    return NOT_ONCE


def _c3_merge(sequences):
    pending = [list(s) for s in sequences if s]
    merged = []
    while pending:
        for sequence in pending:
            head = sequence[0]
            if not any(head in s[1:] for s in pending):
                break
        else:
            return None
        merged.append(head)
        pending = [[c for c in s if c != head] for s in pending]
        pending = [s for s in pending if s]
    return merged


def _top_level(tree):
    pending = list(tree.body)
    while pending:
        node = pending.pop(0)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        yield node
        for field in ("body", "orelse", "finalbody", "handlers"):
            pending.extend(getattr(node, field, []) or [])


def _find(tree, parts):
    current = [tree]
    path = []
    for depth, part in enumerate(parts):
        if part == "<lambda>":
            found = [lam for scope in current for lam in scope.lambdas]
            if len(found) > 1:
                return None, "callee: one of several lambdas"
        else:
            found = [s for scope in current for s in scope.children.get(part, [])]
        if not found:
            return (None, None) if depth == 0 else (None, "callee: not a definition")
        functions = [s for s in found if s.kind != "class"]
        chosen = functions[0] if functions else found[0]
        path.append(chosen)
        current = [s for s in found if s.kind == chosen.kind]
    return tuple(path), None


def _outside(parts):
    parts = [p for p in parts if p not in _QUALNAME_ONLY]
    if parts[0] == "builtins" and len(parts) > 1:
        return "<builtin>." + ".".join(parts[1:]), "outside: builtins"
    if len(parts) > 1 and parts[0] in _BUILTIN_TYPES:
        return "<builtin>." + ".".join(parts), "outside: builtin type"
    if len(parts) == 1 or (len(parts) == 2 and parts[0][0].isupper()):
        return None, "callee: no module"
    return ".".join(parts), "outside: as written"


def map_trace(trace, mapper):
    raw = sorted(
        {(caller, callee) for caller, callees in trace.items() for callee in callees}
    )
    inside, outside = set(), set()
    rules, set_apart = Counter(), Counter()
    callers, callees = {}, {}
    for caller, callee in raw:
        if caller not in callers:
            callers[caller] = mapper.caller(caller)
        if callee not in callees:
            callees[callee] = mapper.callee(callee)
        mapped_caller, caller_rule = callers[caller]
        mapped_callee, callee_rule, is_inside = callees[callee]
        if mapped_caller is None:
            set_apart[caller_rule] += 1
            continue
        if mapped_callee is None:
            set_apart[callee_rule] += 1
            continue
        rules[caller_rule] += 1
        rules[callee_rule] += 1
        if is_inside:
            rules[mapper.module_rules[callee]] += 1
        (inside if is_inside else outside).add((mapped_caller, mapped_callee))
    assert set(rules) <= set(RULES), sorted(rules)
    assert set(set_apart) <= set(SET_APART), sorted(set_apart)
    return {
        "edges": len(raw),
        "inside": inside,
        "outside": outside,
        "rules": rules,
        "set_apart": set_apart,
    }


class Mapped(NamedTuple):
    traced: int
    set_apart: Counter
    rules: Counter
    inside: frozenset
    every: frozenset
    names: object


def mapper_of(project, number):
    root = project.root.relative_to(project.directory).as_posix()
    root = "" if root == "." else root
    source = Source(inputs.tree_files(project), project.directory, root)
    return Mapper(source, number, root)


def map_project(project, number, trace):
    mapped = map_trace(trace, mapper_of(project, number))
    edges = mapped["inside"] | mapped["outside"]
    owners = score.class_owners(inputs.source_files(project), project.root)
    names = score.Names(
        owners=owners, nodes={caller for caller, _ in edges}, normalise=True
    ).for_packages(inputs.package_names(project))
    inside = frozenset((caller, names.callee(c)) for caller, c in mapped["inside"])
    every = frozenset((caller, names.callee(c)) for caller, c in edges)
    set_apart = sum(mapped["set_apart"].values())
    assert len(every) <= mapped["edges"] - set_apart, (mapped["edges"], set_apart)
    assert inside <= every
    return Mapped(
        mapped["edges"], mapped["set_apart"], mapped["rules"], inside, every, names
    )


def map_set(place):
    traces = inputs.load_traces(place.traces)
    projects = inputs.load_projects(place)
    assert projects.keys() == traces.numbers.keys(), (
        f"{place.projects} and {place.traces} name other projects"
    )
    missing = [name for name, p in projects.items() if not p.directory.is_dir()]
    if missing:
        raise measure.MeasureError(
            f"{place.inputs} lacks {len(missing)} of the {len(projects)} "
            "projects: run make eval-dypybench-inputs"
        )
    read = inputs.read_traces(place)
    return projects, {
        name: map_project(project, traces.numbers[name], read[name])
        for name, project in projects.items()
    }


def counts(mapped):
    return {
        "traced": mapped.traced,
        "set_apart": {
            reason: mapped.set_apart[reason]
            for reason in SET_APART
            if mapped.set_apart[reason]
        },
        "mapped": {"inside": len(mapped.inside), "all": len(mapped.every)},
    }


def found(mapped, graph):
    names = mapped.names
    static = {
        (names.caller(caller), names.callee(callee))
        for caller, callees in graph.items()
        for callee in callees
    }
    return {"inside": len(mapped.inside & static), "all": len(mapped.every & static)}


def summed(rows, fields):
    total = {
        "projects": len(rows),
        "traced": sum(row["traced"] for row in rows),
        "set_apart": sum(sum(row["set_apart"].values()) for row in rows),
    }
    for field in fields:
        total[field] = {
            edge_set: sum(row[field][edge_set] for row in rows)
            for edge_set in ("inside", "all")
        }
    return total


def mapping(place=inputs.COMMITTED):
    _, mapped = map_set(place)
    rows = {name: counts(m) for name, m in mapped.items()}
    set_apart, rules = Counter(), Counter()
    for name, m in mapped.items():
        rows[name]["rules"] = {rule: m.rules[rule] for rule in RULES if m.rules[rule]}
        set_apart.update(m.set_apart)
        rules.update(m.rules)
    total = summed(list(rows.values()), ("mapped",))
    total["set_apart_by_reason"] = {
        reason: set_apart[reason] for reason in SET_APART if set_apart[reason]
    }
    total["rules"] = {rule: rules[rule] for rule in RULES if rules[rule]}
    return {"set": total, "projects": rows}


def measure_recall(
    tool,
    checkout,
    out,
    memory_mib,
    timeout_seconds,
    image_id,
    only=(),
    place=inputs.COMMITTED,
    cgroup_memory_max=scale.CGROUP_MEMORY_MAX,
    progress=print,
):
    try:
        scale.check_headroom(memory_mib, cgroup_memory_max)
    except scale.MeasureError as error:
        raise measure.MeasureError(str(error)) from error
    harness = run.git_version(run.REPOSITORY)
    if harness["commit"] is None:
        raise measure.MeasureError(f"{run.REPOSITORY} is not a git checkout")
    if harness["dirty"]:
        raise measure.MeasureError(f"{run.REPOSITORY} has changes; commit them")
    runner_tool, pin = measure.runner_tool_and_pin(tool, checkout)
    projects, mapped = map_set(place)
    assert not {RUNS, RECALL} & {f"{name}.json" for name in projects}
    unknown = sorted(set(only) - projects.keys())
    if unknown:
        raise measure.MeasureError(
            f"{', '.join(unknown)}: not a project of {place.projects}"
        )
    chosen = [name for name in projects if not only or name in only]
    jobs = []
    for name in chosen:
        files = tuple(inputs.source_files(projects[name]))
        jobs.append(run.Job(f"{BENCHMARK}/{name}", files, projects[name].root, files))
    try:
        runs = run.run(
            runner_tool,
            BENCHMARK,
            jobs,
            out,
            timeout_seconds,
            progress=progress,
            allow_dirty=tool.source == measure.SOURCE_IMAGE,
            memory_limit_mib=memory_mib,
            workers=measure.RUNS_AT_A_TIME,
        )
    except run.DirtyCheckout as error:
        raise measure.MeasureError(f"{error}; commit it") from error
    tool_dir = Path(out) / tool.name
    rows = {}
    for job in jobs:
        name = job.key.removeprefix(f"{BENCHMARK}/")
        record = runs["runs"][job.key]
        measured = ("seconds", "peak_rss_mib", "error", "where")
        rows[name] = {
            "status": record["status"],
            **{key: record[key] for key in measured if key in record},
            **counts(mapped[name]),
        }
        if record["status"] == "ok":
            graph = score.check.load_graph(run.graph_file(tool_dir, job.key))
            rows[name]["found"] = found(mapped[name], graph)
    traces = inputs.load_traces(place.traces)
    data = {
        "tool": {
            "name": tool.name,
            "pin": pin,
            "image": tool.image,
            "image_id": image_id,
        },
        "date": datetime.datetime.now(datetime.UTC).date().isoformat(),
        "machine": measure.machine(),
        "harness": harness["commit"],
        "traces": {
            "repository": traces.repository,
            "commit": traces.commit,
            "sha256": traces.archive.sha256,
        },
        "projects_sha256": hashlib.sha256(place.projects.read_bytes()).hexdigest(),
        "scorer": score.scorer(),
        "limits": {
            "timeout_seconds": timeout_seconds,
            "memory_mib": memory_mib,
            "runs_at_a_time": measure.RUNS_AT_A_TIME,
        },
        "set": len(projects),
        "finished": summed(
            [row for row in rows.values() if "found" in row], ("mapped", "found")
        ),
        "projects": rows,
    }
    path = tool_dir / BENCHMARK / RECALL
    path.write_text(score.dumps(data) + "\n", encoding="utf-8")
    return data


def ratio(numerator, denominator):
    if denominator == 0:
        return "-"
    return f"{numerator / denominator:.3f} ({numerator:,}/{denominator:,})"


def summary_lines(data):
    finished = data["finished"]
    lines = [
        f"{data['tool']['name']} on DyPyBench: {len(data['projects'])} of the "
        f"set's {data['set']} projects ran, {finished['projects']} finished"
    ]
    if finished["projects"]:
        mapped, hit = finished["mapped"], finished["found"]
        lines.append(
            f"recall over the mapped edges of the finished projects: "
            f"inside {ratio(hit['inside'], mapped['inside'])}, "
            f"all {ratio(hit['all'], mapped['all'])}"
        )
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=DESCRIPTION, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    tools = measure.load_tools()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("map", help="map the traces; no tool runs")
    measuring = commands.add_parser("run", help="measure one tool")
    measuring.add_argument("tool", choices=tools)
    measuring.add_argument("--checkout", type=Path, required=True)
    measuring.add_argument("--out", type=Path, required=True)
    measuring.add_argument("--memory-mib", type=int, required=True)
    measuring.add_argument("--image-id", required=True)
    measuring.add_argument("--timeout", type=float, default=run.TIMEOUT_SECONDS_DEFAULT)
    measuring.add_argument("--project", action="append", default=[])
    args = parser.parse_args(argv)
    try:
        if args.command == "map":
            print(score.dumps(mapping()))
            return 0
        data = measure_recall(
            tools[args.tool],
            args.checkout,
            args.out,
            args.memory_mib,
            args.timeout,
            args.image_id,
            args.project,
        )
    except (measure.MeasureError, OSError, ValueError) as error:
        print(f"recall.py: {error}", file=sys.stderr)
        return 1
    print("\n".join(summary_lines(data)))
    print(f"result: {args.out / args.tool / BENCHMARK / RECALL}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
