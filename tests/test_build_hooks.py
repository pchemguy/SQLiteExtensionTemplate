"""Check staging with Tcl or Jim and run optional MSVC and GCC integration builds."""

import os
from pathlib import Path
import shutil
import subprocess
import sys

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
@pytest.mark.parametrize("local", [False, True])
@pytest.mark.parametrize("alphabet", ["0", "1"])
@pytest.mark.parametrize("test_exports", ["0", "1"])
def test_project_hooks(tmp_path, alphabet, test_exports, tcl, local):
    target = tmp_path / "tsrc"
    target.mkdir()
    cache = tmp_path / "cache"
    shutil.copytree(ROOT / "src", cache / "SQLiteExtensionTemplate/src")
    if local:
        shutil.copytree(ROOT / "src", tmp_path / "src")
        (cache / "SQLiteExtensionTemplate/src/ctd_api.h").write_text("#error stale catalogue")
        (cache / "SQLiteExtensionTemplate/src/alphabet.c").write_text("#error stale implementation")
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
@pytest.mark.parametrize("alphabet,test,stock", [("0", "1", "0"), ("1", "1", "0"),
                                                 ("1", "0", "0"), ("1", "1", "1")])
def test_native_ctd(tmp_path, alphabet, test, stock):
    """Build the actual hooks from local files and check test and production DLLs."""
    assert " " not in str(tmp_path), "select a space-free --basetemp"
    root = tmp_path / "native"
    cache = root / "out/cache"
    cache.mkdir(parents=True)
    shutil.copy2(ROOT / "out/cache/sqlite.zip", cache)
    if stock == "1":
        shutil.copy2(ROOT / "out/cache/zlib.tar.gz", cache)
    shutil.copytree(ROOT / "src", root / "src")
    shutil.copytree(ROOT / "tool", root / "tool")
    for name in ("sqlite_msbuild.bat", "msbuild.bat", "download_file.bat", "extract_archive.bat",
                 "sqlite_ext_alphabet.bat", "sqlite_ext_ctd.bat"):
        shutil.copy2(ROOT / name, root)
    env = dict(os.environ, USE_ICU="0", USE_ZLIB=stock, SQLITE_EXTRA=stock, USE_EXTRAS="1",
               USE_TEST=test, SQLITE_ENABLE_ALPHABET=alphabet)
    env.pop("TLIBS", None)
    print(f"MSVC {env.get('VCToolsVersion')} ICU=0 stock={stock} zlib={stock} hooks=1 "
          f"alphabet={alphabet} test={test}")
    subprocess.run([env["COMSPEC"], "/d", "/c", "sqlite_msbuild.bat"],
                   cwd=root, env=env, timeout=360, check=True)
    out = root / "out"
    registry = out / "build/tsrc/misc_ext_init.c"
    assert registry.exists() == (alphabet == "1")
    generated = (out / "build/sqlite3.c").read_bytes()
    assert generated.count(b"Begin EXTRA_SRC file ") == (3 if alphabet == "1" else 1) + int(stock) * 15
    if registry.exists():
        assert "ctd" not in registry.read_text().lower()
    exports = subprocess.check_output(["dumpbin", "/nologo", "/exports", out / "bin/sqlite3.dll"],
                                      text=True, timeout=30)
    definitions = (out / "lib/import/sqlite3.def").read_text().split()
    for name, present in (("sqlite3_open", True), ("ctd_add", test == "1"),
                          ("ctd_numeric_epsilon", test == "1"), ("ctd_global_counter", test == "1"),
                          ("ab_utf8_length", test == "1" and alphabet == "1")):
        assert (name in definitions) == present
        assert (name in exports.split()) == present
    print(subprocess.check_output([out / "bin/sqlite3.exe", "-batch", "-init", "NUL", ":memory:",
                                   "SELECT sqlite_source_id()"], text=True, timeout=30).strip())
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
        run_native_tests(root, env, alphabet == "1")


def run_native_tests(root, env, alphabet):
    """Build from a clean Python source tree and verify both consumers in a child."""
    shutil.copytree(ROOT / "alphabet", root / "alphabet",
                    ignore=shutil.ignore_patterns("__pycache__", ".cffi-*", "_cffi_wrapper*",
                                                 "*.so*", "*.pyd", "*.dll", "*.exe", "*.db"))
    shutil.copy2(ROOT / "pyproject.toml", root)
    package = root / "alphabet/src/alphabet"
    builder = package / "build_wrapper.py"
    if not alphabet:
        for header in (root / "src").glob("alphabet*"):
            header.unlink()
    subprocess.run([sys.executable, builder], cwd=root, env=env, check=True, timeout=120)

    def suite(library, *, wrong=False):
        child = dict(env, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
        if os.name == "nt":
            # Use an already mapped DLL, as happens in a Conda interpreter.
            child["TEST_DLL"] = str(library)
            start = 'import ctypes,os; handle=ctypes.WinDLL(os.environ["TEST_DLL"]); '
        else:
            child["LD_LIBRARY_PATH"] = str(library.parent)
            start = ""
        tests = ["alphabet/tests"] if alphabet else [
            "alphabet/tests/test_globals_status_and_scalars.py",
            "alphabet/tests/test_cffi_usage_patterns.py",
        ]
        probe = start + "import pytest,sys; sys.exit(pytest.main(sys.argv[1:]))"
        result = subprocess.run([sys.executable, "-c", probe, "-q", *tests], cwd=root,
                                env=child, capture_output=True, text=True, timeout=90)
        output = result.stdout + result.stderr
        if wrong:
            assert result.returncode != 0, output
            assert output.count("Native build verification failed") == 1, output
            assert "Python SQL SQLite mismatch" in output and str(library) in output, output
        else:
            assert result.returncode == 0 and "passed" in output, output
            print(output.splitlines()[-1])

    name = "sqlite3.dll" if os.name == "nt" else "libsqlite3.so.0"
    other = root / "runtime-copy" / name
    other.parent.mkdir()
    shutil.copy2(package / name, other)
    suite(other)
    if alphabet:
        for mode, command in [("direct", [str(package / "introspect_wrapper.py")]),
                              ("package", ["-m", "alphabet.introspect_wrapper"])]:
            cwd = root / mode
            cwd.mkdir()
            paths = [str(package.parent), env.get("PYTHONPATH", "")]
            child = dict(env, PYTHONPATH=os.pathsep.join(paths).rstrip(os.pathsep))
            child.pop("PYTHONSAFEPATH", None)
            subprocess.run([sys.executable, *command], cwd=cwd, env=child, check=True, timeout=45)
            assert (cwd / "cffi_model.db").stat().st_size > 0
    if not alphabet:
        return
    # A valid, loadable binary with the same SQL API but a different identity.
    with other.open("ab") as stream:
        stream.write(b"different build")
    suite(other, wrong=True)
    if sys.platform == "linux":
        # Split SONAMEs let the wrapper use its own library next to Python's.
        lib = root / "out/lib"
        subprocess.run(["gcc", "-shared", "-Wl,-soname,libsqlite3.so", "out/build/sqlite3.o",
                        "-lm", "-lz", "-ldl", "-lpthread", "-o", "unversioned.so"],
                       cwd=root, env=env, check=True, timeout=60)
        (root / "unversioned.so").replace(lib / name)
        subprocess.run([sys.executable, builder], cwd=root, env=env, check=True, timeout=120)
        suite(other, wrong=True)
        shutil.copy2(package / name, other)
        suite(other)
        # Exercise C-only verification with a different provider. Remove the
        # unversioned SONAME copy from Python's search path before startup.
        other.unlink()
        shadow = other.with_name("libsqlite3.so")
        shutil.copy2(package / name, shadow)
        with shadow.open("ab") as stream:
            stream.write(b"stale C API")
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "alphabet/tests/test_cffi_usage_patterns.py"], cwd=root,
            env=dict(env, LD_LIBRARY_PATH=str(other.parent), PYTEST_DISABLE_PLUGIN_AUTOLOAD="1"),
            capture_output=True, text=True, timeout=60,
        )
        output = result.stdout + result.stderr
        assert result.returncode != 0 and output.count("CFFI SQLite mismatch") == 1, output
        assert str(shadow) in output, output


@pytest.mark.skipif(sys.platform != "linux" or not os.environ.get("SQLITE_GCC_HARNESS"),
                    reason="set SQLITE_GCC_HARNESS to SQLite-ICU-MinGW/Current/GCC")
@pytest.mark.parametrize("alphabet,test,stock", [("1", "1", "0"), ("1", "1", "1"),
                                                 ("0", "1", "0"), ("1", "0", "0")],
                         ids=["preset", "stock-project", "ctd", "production"])
def test_native_gcc(tmp_path, alphabet, test, stock):
    """Run the upstream driver with only the two template hooks and the cached ZIP."""
    harness = Path(os.environ["SQLITE_GCC_HARNESS"]).resolve()
    root = tmp_path / "native"
    cache = root / "out/cache"
    cache.mkdir(parents=True)
    shutil.copy2(ROOT / "out/cache/sqlite.zip", cache)
    shutil.copy2(harness / "sqlite_build.sh", root)
    shutil.copytree(harness / "tool", root / "tool")
    shutil.copytree(ROOT / "src", root / "src")
    for hook in (ROOT / "tests/gcc").glob("sqlite_ext_*.sh"):
        shutil.copy2(hook, root)
    env = dict(os.environ, USE_EXTRAS="1", SQLITE_ENABLE_ALPHABET=alphabet,
               USE_TEST=test, USE_ICU="0", SQLITE_EXTRA=stock, CC="gcc", JOBS="3")
    env.pop("OUT_DIR", None)
    env.pop("LD_LIBRARY_PATH", None)
    subprocess.run(["gcc", "--version"], check=True, timeout=15)
    print(f"GCC -O0 ICU=0 stock={stock} hooks=1 alphabet={alphabet} test={test}")
    subprocess.run(["bash", "sqlite_build.sh", "--preset", "bare"], cwd=root,
                   env=dict(env, CFLAGS="-O0"), check=True, timeout=480)
    out = root / "out"
    assert (out / "build/tsrc/misc_ext_init.c").exists() == (alphabet == "1")
    query = ("SELECT sqlite_source_id(),sqlite_compileoption_used('EXTRA_AUTOEXT'),"
             "(SELECT count(*) FROM pragma_function_list WHERE name='alpha_string')")
    result = subprocess.check_output([out / "bin/sqlite3", "-batch", "-init", "/dev/null",
                                      ":memory:", query], text=True, timeout=30)
    print(result.strip())
    assert result.strip().endswith("|1|3" if alphabet == "1" else "|0|0")
    symbols = subprocess.check_output(["nm", "-D", "--defined-only", out / "lib/libsqlite3.so.0"],
                                      text=True, timeout=30).split()
    for name in ("ctd_add", "ctd_numeric_epsilon", "ctd_global_counter"):
        assert (name in symbols) == (test == "1")
    assert ("ab_utf8_length" in symbols) == (test == "1" and alphabet == "1")
    if test == "1":
        run_native_tests(root, env, alphabet == "1")

def test_decorated_exports(tcl, tmp_path):
    generator = ROOT / "tool/generate_exports.tcl"
    rows = ("1 _sqlite3_open\n2 _ctd_add@8\n3 _ctd_numeric_epsilon\n"
            "4 _sqlite3AlphabetInit\n5 ctd_add\n6 __imp_sqlite3_open\n")
    run = subprocess.run([tcl, generator], input=rows, text=True, cwd=tmp_path,
                         capture_output=True, timeout=15, check=True)
    assert run.stdout.splitlines() == [
        "EXPORTS", "ctd_add", "ctd_numeric_epsilon", "sqlite3AlphabetInit", "sqlite3_open"
    ]
    run = subprocess.run([tcl, generator], input="1 _ctd_add@8\n", text=True, cwd=tmp_path,
                         capture_output=True, timeout=15)
    assert run.returncode != 0 and "sqlite3_open" in run.stderr
