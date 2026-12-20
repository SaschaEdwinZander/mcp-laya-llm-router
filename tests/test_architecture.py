"""Mechanical architecture tests enforcing `*_api` / `*_impl` hexagonal boundaries."""

from __future__ import annotations

import ast
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src" / "laya_mcp"
INFRA_PACKAGES = frozenset({"httpx", "yaml", "mcp", "starlette", "uvicorn"})
DISALLOWED_NAMING_TOKENS = ("port", "adapter", "ingoing", "outgoing")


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


def _feature_packages(suffix: str) -> list[Path]:
    return sorted(p for p in SRC_DIR.iterdir() if p.is_dir() and p.name.endswith(suffix))


def test_api_packages_never_depend_on_impl_app_or_infra() -> None:
    api_pkgs = _feature_packages("_api")
    assert api_pkgs, "Expected *_api feature packages under src/laya_mcp/"

    for pkg in api_pkgs:
        for py_file in sorted(pkg.glob("*.py")):
            for mod in _extract_imported_modules(py_file):
                assert "_impl" not in mod, (
                    f"{py_file.relative_to(SRC_DIR)} must not import impl module {mod!r}"
                )
                assert mod != "laya_mcp.app", (
                    f"{py_file.relative_to(SRC_DIR)} must not import composition root 'laya_mcp.app'"
                )
                assert _top_level_package(mod) not in INFRA_PACKAGES, (
                    f"{py_file.relative_to(SRC_DIR)} must not import infra package {mod!r}"
                )


def test_api_classes_do_not_carry_api_suffix() -> None:
    for pkg in _feature_packages("_api"):
        for py_file in sorted(pkg.glob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    assert not node.name.endswith("Api"), (
                        f"Class {node.name!r} in {py_file.relative_to(SRC_DIR)} "
                        "must not have an 'Api' suffix"
                    )


def test_impl_packages_use_impl_file_suffix_and_never_import_other_impls_or_app() -> None:
    impl_pkgs = _feature_packages("_impl")
    assert impl_pkgs, "Expected *_impl feature packages under src/laya_mcp/"

    for pkg in impl_pkgs:
        py_files = [p for p in sorted(pkg.glob("*.py")) if p.name != "__init__.py"]
        assert py_files, f"Expected at least one *_impl.py module in {pkg.name}/"

        for py_file in py_files:
            assert py_file.stem.endswith("_impl"), (
                f"{py_file.relative_to(SRC_DIR)} must end with '_impl.py'"
            )
            for mod in _extract_imported_modules(py_file):
                assert mod != "laya_mcp.app", (
                    f"{py_file.relative_to(SRC_DIR)} must not import composition root 'laya_mcp.app'"
                )
                if mod.startswith("laya_mcp."):
                    subpkg = mod.split(".", maxsplit=2)[1]
                    if subpkg.endswith("_impl"):
                        assert subpkg == pkg.name, (
                            f"{py_file.relative_to(SRC_DIR)} must not import {mod!r}; "
                            f"depend on *_api packages instead"
                        )


def test_standalone_feature_packages_never_import_impl_or_app() -> None:
    standalone_pkgs = sorted(
        p
        for p in SRC_DIR.iterdir()
        if p.is_dir()
        and p.name != "__pycache__"
        and not p.name.endswith("_api")
        and not p.name.endswith("_impl")
    )
    assert standalone_pkgs, "Expected standalone package (e.g. mcp/) under src/laya_mcp/"

    for pkg in standalone_pkgs:
        for py_file in sorted(pkg.glob("*.py")):
            for mod in _extract_imported_modules(py_file):
                assert mod != "laya_mcp.app", (
                    f"{py_file.relative_to(SRC_DIR)} must not import composition root 'laya_mcp.app'"
                )
                assert "_impl" not in mod, (
                    f"{py_file.relative_to(SRC_DIR)} must not import {mod!r}; "
                    "depend on *_api packages instead"
                )


def test_routing_impl_is_free_of_infrastructure_libraries() -> None:
    routing_impl_pkg = SRC_DIR / "routing_impl"
    for py_file in sorted(routing_impl_pkg.glob("*.py")):
        imports = _extract_imported_modules(py_file)
        forbidden = sorted(mod for mod in imports if _top_level_package(mod) in INFRA_PACKAGES)
        assert not forbidden, (
            f"{py_file.relative_to(SRC_DIR)} must not import infra libraries: {forbidden}"
        )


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
