import tomllib
lazy from pathlib import Path

from tests.conftest import ROOT

PACKAGE = "permission_aware_rag"


def _is_module(path: Path) -> bool:
    if path.is_file():
        return path.suffix == ".py"
    return (path / "__init__.py").is_file()


def _root_modules() -> set[str]:
    names = {
        path.stem if path.is_file() else path.name
        for path in ROOT.iterdir()
        if _is_module(path)
    }
    return {name for name in names if name.isidentifier()}


def test_the_package_may_not_import_any_root_module() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    forbidden = {
        module
        for contract in config["tool"]["importlinter"]["contracts"]
        if contract["type"] == "forbidden" and contract["source_modules"] == [PACKAGE]
        for module in contract["forbidden_modules"]
    }

    assert forbidden == _root_modules(), (
        "add every root module to the forbidden contract in pyproject.toml"
    )
