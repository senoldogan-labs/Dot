"""How two smoke modules are made, which no run of them shows until it goes wrong (item 558): a module of hosted tests
asks for no key as it is read, which every run does (the offline ones too, and a Keychain that does not answer made
that a collection error and stopped the run), and the tests that start a headless Chrome carry the ``browser`` mark, so
that ``-m "not browser"`` starts none."""

import ast
import importlib
import importlib.util
import inspect
from pathlib import Path
from types import ModuleType

import pytest

_SMOKE: Path = Path(__file__).resolve().parents[1] / "smoke"


def _read(name: str) -> ModuleType:
    """The smoke module ``name`` as pytest reads it before it selects a test."""
    spec = importlib.util.spec_from_file_location(f"_smoke_probe_{name}", _SMOKE / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "test",
    [
        "test_every_task_can_be_passed_and_cannot_be_passed_by_doing_nothing",
        "test_the_site_tasks_are_served_for_the_attempt_and_count_the_numbers_of_a_long_run",
    ],
)
def test_the_tests_that_play_a_task_in_chrome_are_marked_browser(test: str) -> None:
    marks: list[pytest.Mark] = getattr(_read("test_evals_runner"), test).pytestmark
    assert "browser" in {mark.name for mark in marks}


def _function_parameters(function: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[tuple[str, str], ...]:
    arguments: ast.arguments = function.args
    parameters: list[tuple[str, str]] = []
    parameters.extend((argument.arg, "POSITIONAL_ONLY") for argument in arguments.posonlyargs)
    parameters.extend((argument.arg, "POSITIONAL_OR_KEYWORD") for argument in arguments.args)
    if arguments.vararg is not None:
        parameters.append((arguments.vararg.arg, "VAR_POSITIONAL"))
    parameters.extend((argument.arg, "KEYWORD_ONLY") for argument in arguments.kwonlyargs)
    if arguments.kwarg is not None:
        parameters.append((arguments.kwarg.arg, "VAR_KEYWORD"))
    return tuple(parameters)


def _imported_dotagent_object(node: ast.expr, imported: dict[str, object]) -> object | None:
    if isinstance(node, ast.Name):
        return imported.get(node.id)
    if isinstance(node, ast.Attribute):
        parent: object | None = _imported_dotagent_object(node.value, imported)
        return getattr(parent, node.attr, None) if parent is not None else None
    if isinstance(node, ast.Subscript):
        return _imported_dotagent_object(node.value, imported)
    return None


def _dotagent_imports(tree: ast.Module) -> dict[str, object]:
    imported: dict[str, object] = {}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and (node.module == "dotagent" or node.module.startswith("dotagent."))
        ):
            try:
                module: ModuleType = importlib.import_module(node.module)
            except ImportError:
                continue
            for alias in node.names:
                value: object | None = getattr(module, alias.name, None)
                if value is None and node.module == "dotagent":
                    try:
                        value = importlib.import_module(f"dotagent.{alias.name}")
                    except ImportError:
                        continue
                if value is not None:
                    imported[alias.asname or alias.name] = value
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if not alias.name.startswith("dotagent."):
                    continue
                try:
                    value = importlib.import_module(alias.name)
                except ImportError:
                    continue
                name: str = alias.asname or alias.name.split(".")[0]
                imported[name] = value if alias.asname else importlib.import_module(name)
    return imported


def _smoke_source(path: Path, smoke_root: Path, module: str, level: int) -> Path | None:
    if module.startswith("tests.smoke."):
        module = module.removeprefix("tests.smoke.")
    if level:
        parent = path.parent.relative_to(smoke_root).parts
        parent = parent[: max(0, len(parent) - level + 1)]
        parts = (*parent, *module.split(".")) if module else parent
    else:
        parts = tuple(module.split("."))
    source = smoke_root.joinpath(*parts).with_suffix(".py")
    return source if source.is_file() else None


def _ast_signature(function: ast.FunctionDef | ast.AsyncFunctionDef) -> inspect.Signature:
    arguments: ast.arguments = function.args
    positional = [*arguments.posonlyargs, *arguments.args]
    required = len(positional) - len(arguments.defaults)
    parameters: list[inspect.Parameter] = []
    for index, argument in enumerate(positional):
        default = inspect.Parameter.empty if index < required else object()
        kind = (
            inspect.Parameter.POSITIONAL_ONLY
            if index < len(arguments.posonlyargs)
            else inspect.Parameter.POSITIONAL_OR_KEYWORD
        )
        parameters.append(inspect.Parameter(argument.arg, kind, default=default))
    if arguments.vararg is not None:
        parameters.append(inspect.Parameter(arguments.vararg.arg, inspect.Parameter.VAR_POSITIONAL))
    for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True):
        parameters.append(
            inspect.Parameter(
                argument.arg,
                inspect.Parameter.KEYWORD_ONLY,
                default=inspect.Parameter.empty if default is None else object(),
            )
        )
    if arguments.kwarg is not None:
        parameters.append(inspect.Parameter(arguments.kwarg.arg, inspect.Parameter.VAR_KEYWORD))
    return inspect.Signature(parameters)


def _smoke_signature_issues(smoke_root: Path) -> list[str]:
    paths: list[Path] = sorted(smoke_root.rglob("*.py"))
    trees: dict[Path, ast.Module] = {path: ast.parse(path.read_text()) for path in paths}

    issues: list[str] = []
    for path, tree in trees.items():
        relative: str = path.relative_to(smoke_root).as_posix()
        imported: dict[str, object] = _dotagent_imports(tree)
        for node in (item for item in ast.walk(tree) if isinstance(item, ast.ClassDef)):
            for base in node.bases:
                parent: object | None = _imported_dotagent_object(base, imported)
                if not inspect.isclass(parent):
                    continue
                for method in node.body:
                    # Smoke stand-ins intentionally give their constructors a narrower argument list.
                    if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) or method.name == "__init__":
                        continue
                    parent_method: object | None = getattr(parent, method.name, None)
                    if parent_method is None or not callable(parent_method):
                        continue
                    try:
                        expected = tuple(
                            (parameter.name, parameter.kind.name)
                            for parameter in inspect.signature(parent_method).parameters.values()
                        )
                    except (TypeError, ValueError):
                        continue
                    actual = _function_parameters(method)
                    if actual != expected:
                        issues.append(
                            f"{relative}: class {node.name}.{method.name} parameters {actual!r} differ from "
                            f"dotagent {expected!r}"
                        )

        definitions: dict[str, tuple[Path, ast.FunctionDef | ast.AsyncFunctionDef]] = {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                definitions[node.name] = (path, node)
        imported_functions: dict[str, tuple[Path, ast.FunctionDef | ast.AsyncFunctionDef]] = {}
        for node in tree.body:
            if not isinstance(node, ast.ImportFrom) or not node.module:
                continue
            source: Path | None = _smoke_source(path, smoke_root, node.module, node.level)
            if source is None:
                continue
            source_tree: ast.Module = trees[source]
            source_definitions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {
                item.name: item
                for item in source_tree.body
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            for alias in node.names:
                definition: ast.FunctionDef | ast.AsyncFunctionDef | None = source_definitions.get(alias.name)
                if definition is not None:
                    imported_functions[alias.asname or alias.name] = (source, definition)

        for call in (item for item in ast.walk(tree) if isinstance(item, ast.Call) and isinstance(item.func, ast.Name)):
            target: tuple[Path, ast.FunctionDef | ast.AsyncFunctionDef] | None = imported_functions.get(call.func.id)
            if target is None or call.func.id in definitions:
                continue
            if any(isinstance(argument, ast.Starred) for argument in call.args) or any(
                keyword.arg is None for keyword in call.keywords
            ):
                continue
            definition_path, definition = target
            try:
                _ast_signature(definition).bind(
                    *([None] * len(call.args)),
                    **{keyword.arg: None for keyword in call.keywords if keyword.arg is not None},
                )
            except TypeError as error:
                definition_relative: str = definition_path.relative_to(smoke_root).as_posix()
                issues.append(
                    f"{relative}:{call.lineno}: call {ast.unparse(call)} cannot bind to "
                    f"{definition_relative}:{definition.lineno} {definition.name}: {error}"
                )
    return issues


def test_smoke_overrides_and_imported_helpers_keep_their_signatures(tmp_path: Path) -> None:
    fake_smoke: Path = tmp_path / "smoke"
    fake_smoke.mkdir()
    (fake_smoke / "test_owner_gate.py").write_text(
        "from dotagent.agent.manager import RunManager\n"
        "class StaleManager(RunManager):\n"
        "    def _record_end(self, run, status):\n"
        "        pass\n"
        "def _session(login_env, lines, requests):\n"
        "    pass\n"
        "def _flexible(required, optional=None, *args, named, optional_named=None, **kwargs):\n"
        "    pass\n"
    )
    (fake_smoke / "test_vault_no_oracle.py").write_text(
        "from test_owner_gate import _session as owner_session\n"
        "from test_owner_gate import _flexible as flexible\n"
        "owner_session({}, [])\n"
        "flexible({}, named=1)\n"
        "flexible({}, 2, 3, named=4, extra=5)\n"
        "flexible(*values, **options)\n"
    )

    issues: list[str] = _smoke_signature_issues(fake_smoke)
    assert len(issues) == 2, issues
    override: str = next(issue for issue in issues if "class StaleManager._record_end" in issue)
    assert "POSITIONAL_OR_KEYWORD" in override
    assert "pending_questions" in override and "pending_approvals" in override and "wait_noted" in override
    call: str = next(issue for issue in issues if "call owner_session({}, [])" in issue)
    assert "test_vault_no_oracle.py:3" in call
    assert "test_owner_gate.py:5 _session" in call

    assert _smoke_signature_issues(_SMOKE) == []
