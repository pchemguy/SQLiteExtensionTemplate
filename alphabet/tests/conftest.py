from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from importlib.util import find_spec
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from .cffi_types import CffiValue


_wrapper = pytest.StashKey[ModuleType]()


def pytest_collection_finish(session: pytest.Session) -> None:
    """Check one process once, after deselection and before any C tests run."""
    if session.config.option.collectonly:
        return
    fixtures = {name for item in session.items for name in getattr(item, "fixturenames", ())}
    if "wrapper_module" not in fixtures:
        return

    package_dir = Path(__file__).resolve().parents[1] / "src" / "alphabet"
    package = find_spec("alphabet")
    if not package or not package.origin or Path(package.origin).resolve().parent != package_dir:
        raise pytest.UsageError(f"C API tests require the local Alphabet package at {package_dir}")
    from alphabet._runtime import checked_wrapper

    spec = find_spec("alphabet._cffi_wrapper")
    if not spec or not spec.origin or Path(spec.origin).resolve().parent != package_dir:
        raise pytest.UsageError(f"Build the local CFFI wrapper in {package_dir} first")
    try:
        session.stash[_wrapper] = checked_wrapper(
            Path(spec.origin), check_sql=bool({"db", "connection"} & fixtures)
        )
    except (ImportError, OSError, RuntimeError, ValueError, KeyError) as exc:
        raise pytest.UsageError(
            f"Native build verification failed: {exc}\n"
            "Rebuild with build_wrapper.py and start pytest with the matching SQLite library."
        ) from exc


@pytest.fixture(scope="session")
def wrapper_module(request: pytest.FixtureRequest) -> ModuleType:
    return request.session.stash[_wrapper]


@pytest.fixture
def ffi(wrapper_module: ModuleType) -> Any:
    return wrapper_module.ffi


@pytest.fixture
def lib(wrapper_module: ModuleType) -> Any:
    return wrapper_module.lib


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    """Provide an isolated SQLite connection using the test SQLite build."""
    connection = sqlite3.connect(":memory:")
    try:
        yield connection
    finally:
        connection.close()


@pytest.fixture
def connection() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(":memory:")
    try:
        yield connection
    finally:
        connection.close()


@pytest.fixture
def scalar(
    connection: sqlite3.Connection,
) -> Callable[[str, tuple[Any, ...]], Any]:
    def execute(
        sql: str,
        parameters: tuple[Any, ...] = (),
    ) -> Any:
        row = connection.execute(sql, parameters).fetchone()
        assert row is not None
        return row[0]

    return execute


@pytest.fixture
def assert_sql_error(
    connection: sqlite3.Connection,
) -> Callable[[str, str, tuple[Any, ...]], None]:
    def execute(
        expected: str,
        sql: str,
        parameters: tuple[Any, ...] = (),
    ) -> None:
        with pytest.raises(sqlite3.OperationalError) as error:
            connection.execute(sql, parameters).fetchall()

        assert str(error.value) == expected

    return execute


########## CTD ##########

@pytest.fixture
def reset_globals(lib: CffiValue) -> Iterator[None]:
    """Expose mutable-global isolation explicitly to tests that need it."""
    lib.ctd_globals_reset()
    yield
    lib.ctd_globals_reset()


@pytest.fixture
def counter_handle(ffi: CffiValue, lib: CffiValue) -> Iterator[object]:
    """Provide one owned opaque counter and release it after the test."""
    handle = lib.ctd_counter_create(10)
    assert handle != ffi.NULL
    yield handle
    lib.ctd_free(handle)


@pytest.fixture
def allocated_sequence(ffi: CffiValue, lib: CffiValue) -> Iterator[tuple[object, int]]:
    """Provide a CTD-owned array to tests that do not exercise deallocation."""
    count = 4
    values = lib.ctd_alloc_sequence_i32(-2, count)
    assert values != ffi.NULL
    yield values, count
    lib.ctd_free(values)
