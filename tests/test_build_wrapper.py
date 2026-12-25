"""Check CFFI wrapper configuration and linking without a SQLite build."""

import os
import re
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from alphabet import build_wrapper


ROOT = Path(__file__).resolve().parents[1]


def test_wrapper_paths(tmp_path, monkeypatch):
    config = build_wrapper.Config()
    config.repo_inc = tmp_path
    config.repo_libimport = tmp_path
    (tmp_path / "sqlite3.lib").write_bytes(b"import library")
    includes = config.get_include_dirs()
    assert includes.index(str(config.c_src)) < includes.index(str(tmp_path))
    monkeypatch.setattr(sys, "platform", "win32")
    assert config.get_libraries("other.LIB") == ["sqlite3", "other"]
    monkeypatch.setattr(sys, "platform", "linux")
    assert config.get_libraries() == [":libsqlite3.so.0"]


@pytest.mark.skipif(sys.platform != "linux", reason="requires Linux staging")
def test_linux_restage_replaces_old_links(tmp_path):
    config = build_wrapper.Config()
    config.repo_libimport = tmp_path / "out/lib/import"
    config.repo_libimport.parent.mkdir(parents=True)
    config.prefix = tmp_path / "package"
    config.prefix.mkdir()
    source = config.repo_libimport.parent / "libsqlite3.so"
    source.write_bytes(b"new build")
    previous = tmp_path / "previous.so"
    previous.write_bytes(b"previous build")
    (config.prefix / "libsqlite3.so").symlink_to(previous)
    (config.prefix / "libsqlite3.so.0").symlink_to("libsqlite3.so")

    config.copy_bin()
    assert previous.read_bytes() == b"previous build"
    source.unlink()
    moved = config.prefix.rename(tmp_path / "moved")
    runtime = moved / "libsqlite3.so.0"
    assert runtime.read_bytes() == b"new build"
    assert (moved / "libsqlite3.so").samefile(runtime)


@pytest.mark.skipif(sys.platform != "linux" or not shutil.which("gcc"), reason="requires Linux/GCC")
@pytest.mark.parametrize("name", ["libsqlite3.so.0", "libsqlite3.so"])
@pytest.mark.parametrize("soname", ["libsqlite3.so.0", "libsqlite3.so"])
def test_linux_wrapper(tmp_path, name, soname):
    """Use CTD alone to exercise discovery, compilation, linking and import."""
    src = tmp_path / "src"
    src.mkdir()
    for file in ("ctd.c", "ctd.h", "ctd_api.h"):
        shutil.copyfile(ROOT / "src" / file, src / file)
    builder = tmp_path / "alphabet/src/alphabet/build_wrapper.py"
    builder.parent.mkdir(parents=True)
    shutil.copyfile(build_wrapper.__file__, builder)
    shutil.copyfile(Path(build_wrapper.__file__).with_name("_runtime.py"), builder.with_name("_runtime.py"))
    (builder.parent / "ctd.h").write_text("#error stale package header")
    (tmp_path / "_cffi_wrapper.py").write_text("raise RuntimeError('wrong extension')")

    library = tmp_path / "out/lib" / name
    library.parent.mkdir(parents=True)
    env = dict(os.environ, CC="gcc", LDSHARED="gcc -shared", PYTHONSAFEPATH="1")
    env["PYTHONPATH"] = os.pathsep.join([str(tmp_path), env.get("PYTHONPATH", "")]).rstrip(os.pathsep)
    env.pop("LD_LIBRARY_PATH", None)

    def build(*flags):
        core = ["-DSQLITE_CORE"] if name == soname else []
        subprocess.run(
            ["gcc", "-shared", "-fPIC", "-DCTD_TEST", "-DCTD_BUILD_LIB",
             *core, "-fvisibility=hidden",
             f"-Wl,-soname,{soname}", *flags, src / "ctd.c", "-o", library],
            check=True, timeout=30,
        )
        return subprocess.run(
            [sys.executable, builder], cwd=tmp_path.parent, env=env,
            capture_output=True, text=True, timeout=60,
        )

    result = build()
    assert result.returncode == 0, result.stderr
    symbols = subprocess.check_output(["nm", "-D", "--defined-only", library], text=True).split()
    data = re.findall(r"^CTD_TEST_DATA_DEF .* (ctd_\w+)(?:\[\])? =", (src / "ctd.c").read_text(), re.M)
    assert len(data) == 8 and set(data) <= set(symbols)
    runtime = builder.parent / "libsqlite3.so.0"
    assert runtime.read_bytes() == library.read_bytes()
    assert (builder.parent / "libsqlite3.so").samefile(runtime)
    other = tmp_path / "other"
    other.mkdir()
    shutil.copy2(runtime, other / soname)
    library.unlink()
    def snapshot():
        return {file.name: (file.readlink() if file.is_symlink() else file.read_bytes())
                for file in builder.parent.iterdir() if file.is_file()}

    good = snapshot()

    def assert_working():
        assert snapshot() == good
        subprocess.run(
            [sys.executable, "-c", "from _cffi_wrapper import lib; assert lib.ctd_add(20, 22) == 42"],
            cwd=tmp_path, env=dict(env, PYTHONPATH=str(builder.parent) + os.pathsep + env["PYTHONPATH"],
                                  LD_LIBRARY_PATH=""), check=True, timeout=15,
        )

    assert_working()
    result = subprocess.run([sys.executable, builder], env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode != 0 and "Missing SQLite test library" in result.stderr

    assert_working()
    if name == soname:
        env["CC"] = "false"
        failed = build()
        assert failed.returncode != 0
        assert_working()
        env["CC"] = "gcc"
    result = build("-Dctd_numeric_epsilon=missing_epsilon")
    assert result.returncode != 0 and "ctd_numeric_epsilon" in result.stderr

    assert_working()
    env["LD_LIBRARY_PATH"] = str(other)
    result = build("-Dctd_numeric_epsilon=missing_epsilon")
    assert result.returncode != 0 and "Expected the staged libsqlite3.so.0" in result.stderr
    assert_working()


@pytest.mark.parametrize("missing", ["sqlite3.lib", "sqlite3.dll"])
@pytest.mark.parametrize("state", ["missing-dir", "unrelated", "empty"])
def test_windows_inputs_fail_closed(tmp_path, monkeypatch, missing, state):
    config = build_wrapper.Config()
    config.repo_bin = tmp_path / "bin"
    config.repo_libimport = tmp_path / "lib/import"
    config.prefix = tmp_path / "package"
    config.prefix.mkdir()
    old = config.prefix / "sqlite3.dll"
    old.write_bytes(b"old")
    directory = config.repo_bin if missing.endswith("dll") else config.repo_libimport
    if state != "missing-dir":
        directory.mkdir(parents=True)
        (directory / ("another" + Path(missing).suffix)).write_bytes(b"other")
        if state == "empty":
            (directory / missing).touch()
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(FileNotFoundError, match=missing):
        if missing.endswith("dll"):
            config.copy_bin()
        else:
            config.get_libraries()
    assert old.read_bytes() == b"old"


@pytest.mark.parametrize("missing", ["sqlite3.h", "sqlite3ext.h"])
def test_require_staged_sqlite_headers(tmp_path, monkeypatch, missing):
    config = build_wrapper.Config()
    config.repo_inc = tmp_path / "include"
    config.repo_inc.mkdir()
    for name in ("sqlite3.h", "sqlite3ext.h"):
        (tmp_path / name).write_text("system fallback")
        if name != missing:
            (config.repo_inc / name).write_text("staged")
    monkeypatch.setenv("CPATH", str(tmp_path))
    config.wrapper_c_components = ["ctd"]
    assert str(config.prefix) not in config.get_include_dirs()
    config.wrapper_c_components.append("alphabet")
    with pytest.raises(FileNotFoundError, match=missing):
        config.get_include_dirs()


def test_publication_failure_restores_old_set(tmp_path, monkeypatch):
    new = tmp_path / "candidate"
    new.mkdir()
    for name in ("extension", "manifest", "runtime"):
        (tmp_path / name).write_bytes(b"old")
        (new / name).write_bytes(b"new")
    original = Path.replace

    def replace(path, dest):
        if path == new / "runtime":
            raise PermissionError("locked")
        return original(path, dest)

    monkeypatch.setattr(Path, "replace", replace)
    with pytest.raises(PermissionError, match="locked"):
        build_wrapper.publish(new, tmp_path)
    assert all((tmp_path / name).read_bytes() == b"old"
               for name in ("extension", "manifest", "runtime"))
    assert not list(tmp_path.glob(".cffi-backup-*"))
