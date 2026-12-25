"""Check CFFI wrapper configuration and linking without a SQLite build."""

import os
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
    (tmp_path / "sqlite3.lib").touch()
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
    library = tmp_path / "out/lib" / name
    library.parent.mkdir(parents=True)
    env = dict(os.environ, CC="gcc", LDSHARED="gcc -shared")
    env.pop("LD_LIBRARY_PATH", None)

    def build(*flags):
        subprocess.run(
            ["gcc", "-shared", "-fPIC", "-DCTD_TEST", "-DCTD_BUILD_LIB",
             f"-Wl,-soname,{soname}", *flags, src / "ctd.c", "-o", library],
            check=True, timeout=30,
        )
        return subprocess.run(
            [sys.executable, builder], cwd=tmp_path.parent, env=env,
            capture_output=True, text=True, timeout=60,
        )

    result = build()
    assert result.returncode == 0, result.stderr
    runtime = builder.parent / "libsqlite3.so.0"
    assert runtime.read_bytes() == library.read_bytes()
    assert (builder.parent / "libsqlite3.so").samefile(runtime)
    other = tmp_path / "other"
    other.mkdir()
    shutil.copy2(runtime, other / soname)
    library.unlink()
    subprocess.run(
        [sys.executable, "-c", "from _cffi_wrapper import lib; assert lib.ctd_add(20, 22) == 42"],
        cwd=builder.parent, env=env, check=True, timeout=15,
    )
    result = subprocess.run([sys.executable, builder], env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode != 0 and "Missing SQLite test library" in result.stderr

    result = build("-Dctd_numeric_epsilon=missing_epsilon")
    assert result.returncode != 0 and "ctd_numeric_epsilon" in result.stderr

    env["LD_LIBRARY_PATH"] = str(other)
    result = build("-Dctd_numeric_epsilon=missing_epsilon")
    assert result.returncode != 0 and "Expected the staged libsqlite3.so.0" in result.stderr
