"""Smoke test: proves the approved stack installs and imports.

It also stops pytest from exiting with code 5 ("no tests collected"),
which would fail CI before any application code exists.
"""

import importlib

import pytest

APPROVED_PACKAGES = ["pydantic", "dateutil", "streamlit", "sqlite3"]


@pytest.mark.parametrize("module_name", APPROVED_PACKAGES)
def test_approved_dependency_imports(module_name):
    assert importlib.import_module(module_name) is not None


def test_pydantic_is_major_version_2():
    import pydantic

    assert pydantic.VERSION.startswith("2.")
