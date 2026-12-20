"""Mechanical architecture tests enforcing vertical hexagonal `api`/`impl` boundaries."""

from __future__ import annotations

import ast
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src" / "laya_mcp"
INFRA_PACKAGES = frozenset({"httpx", "yaml", "mcp", "starlette", "uvicorn"})
DISALLOWED_NAMING_TOKENS = ("port", "adapter", "ingoing", "outgoing")
FEATURE_PACKAGES = ("config", "engine", "mcp", "routing", "skills")


def _extract_imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            modules.add(node.module)
    return modules


def _top_level_package(module: str) -> str:
    return module.split(".", maxsplit=1)[0]


def test_api_modules_never_depend_on_impl_or_infra() -> None:
    api_files = sorted(SRC_DIR.glob("*/api.py"))
    assert api_files, "Expected vertical feature api.py modules under src/laya_mcp/"

    for api_file in api_files:
        imports = _extract_imported_modules(api_file)
        for mod in imports:
            assert not mod.endswith(".impl") and ".impl." not in mod, (
                f"{api_file.relative_to(SRC_DIR)} must not import impl module {mod!r}"
            )
            assert mod != "laya_mcp.app", (
                f"{api_file.relative_to(SRC_DIR)} must not import composition root 'laya_mcp.app'"
            )
            assert _top_level_package(mod) not in INFRA_PACKAGES, (
                f"{api_file.relative_to(SRC_DIR)} must not import infrastructure package {mod!r}"
            )


def test_impl_modules_never_import_other_feature_impls_or_app() -> None:
    for feature in FEATURE_PACKAGES:
        impl_file = SRC_DIR / feature / "impl.py"
        assert impl_file.is_file(), f"Missing {impl_file.relative_to(SRC_DIR)}"

        for mod in _extract_imported_modules(impl_file):
            assert mod != "laya_mcp.app", (
                f"{feature}/impl.py must not import composition root 'laya_mcp.app'"
            )
            for other in FEATURE_PACKAGES:
                if other == feature:
                    continue
                assert not mod.startswith(f"laya_mcp.{other}.impl"), (
                    f"{feature}/impl.py must not import {mod!r}; depend on laya_mcp.{other}.api"
                )
                assert mod != f"laya_mcp.{other}", (
                    f"{feature}/impl.py must import laya_mcp.{other}.api explicitly, not {mod!r}"
                )


def test_routing_core_impl_is_free_of_infrastructure_libraries() -> None:
    routing_impl = SRC_DIR / "routing" / "impl.py"
    imports = _extract_imported_modules(routing_impl)
    forbidden = sorted(mod for mod in imports if _top_level_package(mod) in INFRA_PACKAGES)
    assert not forbidden, f"routing/impl.py must not import infra libraries: {forbidden}"


def test_no_disallowed_hexagonal_jargon_in_module_or_class_names() -> None:
    for py_file in sorted(SRC_DIR.rglob("*.py")):
        rel_parts = [part.lower() for part in py_file.relative_to(SRC_DIR).parts]
        for part in rel_parts:
            for token in DISALLOWED_NAMING_TOKENS:
                assert token not in part, (
                    f"File path {py_file.relative_to(SRC_DIR)} contains disallowed token {token!r}"
                )

        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                lowered = node.name.lower()
                for token in DISALLOWED_NAMING_TOKENS:
                    assert token not in lowered, (
                        f"Class {node.name!r} in {py_file.relative_to(SRC_DIR)} "
                        f"contains disallowed token {token!r}"
                    )
