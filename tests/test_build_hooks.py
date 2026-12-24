"""Check staging with Tcl or Jim, then exercise the hooks and optional native builds on Windows."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
requires_cmd = pytest.mark.skipif(os.name != "nt", reason="requires Windows CMD")


@pytest.fixture
def tcl():
    jim = ROOT / "out/build/jimsh0.exe"
    tcl = str(jim) if jim.is_file() else shutil.which("tclsh")
    if not tcl:
        pytest.skip("requires SQLite's bootstrap Jim or tclsh")
    return tcl


@pytest.mark.parametrize("name", ["alphabet", "ctd"])
def test_bundle_preserves_staged_headers(tmp_path, tcl, name):
    headers = [f"{name}.h", f"{name}_api.h"]
    root = f"{name}.c"
    for path in [root, *headers]:
        shutil.copyfile(ROOT / "src" / path, tmp_path / path)
    subprocess.run([tcl, ROOT / "tool/bundle_staged.tcl", root, "--headers", *headers],
                   cwd=tmp_path, check=True, timeout=15)
    assert f"#define {name.upper()}_API_H" in (tmp_path / root).read_text(encoding="utf-8")
    for header in headers:
        assert (tmp_path / header).read_bytes() == (ROOT / "src" / header).read_bytes()


@pytest.mark.parametrize("first", ["hook", "dependency"])
def test_header_tree_shares_hook_ownership(tmp_path, tcl, first):
    dest = tmp_path / "tsrc"
    dest.mkdir()
    tree = tmp_path / "vendor"
    tree.mkdir()
    (tree / "detail.h").write_bytes(b"private")
    public = tmp_path / "vendor.h"
    public.write_bytes(b"public")
    tool = [tcl, ROOT / "tool/copy_here.tcl"]
    pair = [*tool, "--header-tree-to", dest, "--owner", "dependency", public, tree]
    hook = [*tool, "--files-to", dest, "--owner", "hook", public]
    one, two = (hook, pair) if first == "hook" else (pair, hook)
    subprocess.run(one, cwd=tmp_path, check=True, timeout=15)
    before = {p: p.read_bytes() for p in dest.rglob("*") if p.is_file()}
    result = subprocess.run(two, cwd=tmp_path, text=True, capture_output=True, timeout=15)
    assert result.returncode and "conflicting staged source owner" in result.stderr
    assert {p: p.read_bytes() for p in dest.rglob("*") if p.is_file()} == before


@requires_cmd
@pytest.mark.parametrize("alphabet", ["0", "1"])
@pytest.mark.parametrize("test_exports", ["0", "1"])
def test_project_hooks(tmp_path, alphabet, test_exports, tcl):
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
        for header in (f"{name}.h", f"{name}_api.h"):
            assert (target / header).read_bytes() == (ROOT / "src" / header).read_bytes()


@requires_cmd
@pytest.mark.skipif(os.environ.get("SQLITE_TEST_PLAIN_BUILD") != "1",
                    reason="set SQLITE_TEST_PLAIN_BUILD=1 in an MSVC developer prompt")
@pytest.mark.parametrize("alphabet,test", [("0", "1"), ("1", "1"), ("1", "0")])
def test_native_ctd(tmp_path, alphabet, test):
    """Build the actual hooks from local files and check test and production DLLs."""
    assert " " not in str(tmp_path), "select a space-free --basetemp"
    root = tmp_path / "native"
    cache = root / "out/cache"
    cache.mkdir(parents=True)
    shutil.copy2(ROOT / "out/cache/sqlite.zip", cache)
    shutil.copytree(ROOT / "src", cache / "SQLiteExtensionTemplate/src")
    shutil.copytree(ROOT / "tool", root / "tool")
    for name in ("sqlite_msbuild.bat", "msbuild.bat", "download_file.bat", "extract_archive.bat",
                 "sqlite_ext_alphabet.bat", "sqlite_ext_ctd.bat"):
        shutil.copy2(ROOT / name, root)
    env = dict(os.environ, USE_ICU="0", USE_ZLIB="0", SQLITE_EXTRA="0", USE_EXTRAS="1",
               USE_TEST=test, SQLITE_ENABLE_ALPHABET=alphabet)
    env.pop("TLIBS", None)
    subprocess.run([env["COMSPEC"], "/d", "/c", "sqlite_msbuild.bat"],
                   cwd=root, env=env, timeout=360, check=True)
    out = root / "out"
    registry = out / "build/tsrc/misc_ext_init.c"
    assert registry.exists() == (alphabet == "1")
    generated = (out / "build/sqlite3.c").read_bytes()
    assert generated.count(b"Begin EXTRA_SRC file ") == (3 if alphabet == "1" else 1)
    if registry.exists():
        assert "ctd" not in registry.read_text().lower()
    exports = subprocess.check_output(["dumpbin", "/nologo", "/exports", out / "bin/sqlite3.dll"],
                                      text=True, timeout=30)
    definitions = (out / "lib/import/sqlite3.def").read_text().split()
    for name, present in (("sqlite3_open", True), ("ctd_add", test == "1"),
                          ("ab_utf8_length", test == "1" and alphabet == "1")):
        assert (name in definitions) == present
        assert (name in exports.split()) == present
    query = ("SELECT sqlite_compileoption_used('EXTRA_AUTOEXT'),"
             "(SELECT count(*) FROM pragma_function_list WHERE name='alpha_string')")
    actual = subprocess.check_output([out / "bin/sqlite3.exe", "-batch", "-init", "NUL", ":memory:", query],
                                     text=True, timeout=30)
    assert actual.strip() == ("1|3" if alphabet == "1" else "0|0")
    if test == "1":
        (root / "caller.c").write_text("int ctd_add(int,int);\nint main(void){return ctd_add(20,22)!=42;}\n")
        for kind, file in (("import", "sqlite3.lib"), ("static", "libsqlite3.lib")):
            client = out / "bin" / f"ctd-{kind}.exe"
            subprocess.run(["cl", "/nologo", "/MT", "caller.c", out / "lib" / kind / file, f"/Fe{client}"],
                           cwd=root, env=env, check=True, timeout=60)
            subprocess.run([client], check=True, timeout=30)
