"""Exercise both hooks from a local cache without downloads, NMake or CFFI."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.name != "nt", reason="requires Windows CMD")


@pytest.mark.parametrize("alphabet", ["0", "1"])
@pytest.mark.parametrize("test_exports", ["0", "1"])
def test_project_hooks(tmp_path, alphabet, test_exports):
    jim = ROOT / "out/build/jimsh0.exe"
    tcl = str(jim) if jim.is_file() else shutil.which("tclsh")
    if not tcl:
        pytest.skip("requires SQLite's bootstrap Jim or tclsh")

    target = tmp_path / "tsrc"
    target.mkdir()
    cache = tmp_path / "cache"
    shutil.copytree(ROOT / "src", cache / "SQLiteExtensionTemplate/src")
    for name in ("sqlite_ext_alphabet.bat", "sqlite_ext_ctd.bat"):
        shutil.copyfile(ROOT / name, tmp_path / name)
    (tmp_path / "download_file.bat").write_text('@if exist "%~2" exit /b 0\n@exit /b 1\n')
    (tmp_path / "run.bat").write_bytes(
        b"@echo off\r\nsetlocal EnableDelayedExpansion\r\n"
        b"call :BUILD_OPTIONS || exit /b 1\r\n"
        b"call :EXTRA_SRC_THIRD || exit /b 1\r\n"
        b"echo sources=%EXTRA_SRC%\r\necho flags=%OPT_XTRA%\r\nexit /b 0\r\n"
        + (ROOT / "sqlite_msbuild.bat").read_bytes()
    )
    result = subprocess.run(
        [os.environ["COMSPEC"], "/d", "/c", "run.bat"],
        cwd=tmp_path,
        env=dict(os.environ, NO_COLOR="1", CACHEDIR=str(cache), TSRC=str(target),
                 TOOLDIR=str(ROOT / "tool"), TCLSH_CMD=tcl, SQLITE_EXTRA="0",
                 SQLITE_ENABLE_ALPHABET=alphabet, USE_TEST=test_exports),
        capture_output=True, text=True, timeout=30, check=True,
    )
    lines = result.stdout.splitlines()
    sources = next(s for s in lines if s.startswith("sources=")).split('""')[1::2]
    flags = next(s for s in lines if s.startswith("flags=")).split()
    enabled = alphabet == "1"
    expected = ["misc_ext_init.c", "alphabet.c", "ctd.c"] if enabled else ["ctd.c"]
    assert sources == [str(target / name) for name in expected]
    assert flags.count("-DSQLITE_EXTRA_AUTOEXT=sqlite3ExtraAutoExtInit") == enabled
    assert flags.count("-DSQLITE_ENABLE_ALPHABET") == enabled
    assert "-DSQLITE_ENABLE_CTD" not in flags
    for component in ("ALPHABET", "CTD"):
        export = test_exports == "1" and (component == "CTD" or enabled)
        for suffix in ("TEST", "BUILD_LIB"):
            assert flags.count(f"-D{component}_{suffix}") == export
    registry = target / "misc_ext_init.c"
    assert registry.exists() == enabled
    if enabled:
        text = registry.read_text()
        assert text.count("rc = sqlite3AlphabetInit(db);") == 1
        assert "ctd" not in text.lower()
    components = ["ctd", "alphabet"] if enabled else ["ctd"]
    for name in components:
        bundled = (target / f"{name}.c").read_text(encoding="utf-8")
        assert f"#define {name.upper()}_API_H" in bundled
