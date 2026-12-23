from importlib.metadata import distribution

PACKAGE = distribution("permission-aware-rag")


def test_the_installed_package_has_no_command() -> None:
    assert not PACKAGE.entry_points


def test_the_installed_package_has_the_mit_license() -> None:
    assert PACKAGE.metadata["License-Expression"] == "MIT"
    assert PACKAGE.metadata.get_all("License-File") == ["LICENSE"]
