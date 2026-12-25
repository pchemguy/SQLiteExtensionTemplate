"""Identify the native library used by this process without loading a second copy."""

import ctypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from types import ModuleType


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def _windows_sqlite() -> Path | None:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel.GetModuleHandleW
    handle.argtypes = [ctypes.c_wchar_p]
    handle.restype = ctypes.c_void_p
    dll = handle("sqlite3.dll")
    if not dll:
        return None
    filename = kernel.GetModuleFileNameW
    filename.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32]
    filename.restype = ctypes.c_uint32
    buf = ctypes.create_unicode_buffer(32768)
    if not 0 < filename(dll, buf, len(buf)) < len(buf):
        raise ctypes.WinError(ctypes.get_last_error())
    return Path(buf.value).resolve()


def _linux_provider(module: Path, symbol: str) -> Path:
    # Look up the symbol in this extension's dependency tree. Merely finding
    # the expected file in the process does not rule out a split runtime.
    class DlInfo(ctypes.Structure):
        _fields_ = [("filename", ctypes.c_char_p), ("base", ctypes.c_void_p),
                    ("name", ctypes.c_char_p), ("address", ctypes.c_void_p)]

    handle = ctypes.CDLL(str(module), mode=os.RTLD_NOLOAD)
    dladdr = ctypes.CDLL(None).dladdr
    dladdr.argtypes = [ctypes.c_void_p, ctypes.POINTER(DlInfo)]
    dladdr.restype = ctypes.c_int
    info = DlInfo()
    try:
        address = getattr(handle, symbol)
    except AttributeError:
        raise RuntimeError(f"Cannot resolve {symbol} from {module}") from None
    if not dladdr(address, ctypes.byref(info)) or not info.filename:
        raise RuntimeError(f"Cannot identify the provider of {symbol} in {module}")
    return Path(os.fsdecode(info.filename)).resolve()


def _provider(module: Path, symbol: str) -> Path:
    if sys.platform == "linux":
        return _linux_provider(module, symbol)
    if sys.platform == "win32":
        dll = _windows_sqlite()
        if dll:
            return dll
    raise RuntimeError(f"Cannot identify a shared SQLite runtime for {module}")


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load CFFI extension at {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not hasattr(module, "ffi") or not hasattr(module, "lib"):
        raise ImportError(f"Missing CFFI interface in {path}")
    return module


def verify_candidate(extension: Path, runtime: Path, symbol: str) -> None:
    """Verify an unpublished candidate in a fresh interpreter."""
    _load(extension, "_cffi_wrapper")
    actual = _provider(extension, symbol)
    if not actual.samefile(runtime):
        raise ImportError(f"Expected the staged {runtime.name} at {runtime}, loaded {actual}")
    record = {"runtime": runtime.name, "sha256": digest(runtime),
              "extension_sha256": digest(extension), "symbol": symbol}
    extension.with_name(extension.name + ".json").write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8"
    )


def checked_wrapper(extension: Path, *, check_sql: bool) -> ModuleType:
    """Check both consumers against the digest recorded at build time."""
    manifest = extension.with_name(extension.name + ".json")
    record = json.loads(manifest.read_text(encoding="utf-8"))
    expected = extension.with_name(record["runtime"])
    if record["extension_sha256"] != digest(extension):
        raise RuntimeError(f"Wrapper does not match {manifest}: {extension}")

    def check(label: str, observed: Path) -> None:
        actual = digest(observed)
        if actual != record["sha256"]:
            raise RuntimeError(
                f"{label} SQLite mismatch. Expected {expected} ({record['sha256']}), "
                f"observed {observed} ({actual})."
            )

    check("Packaged", expected)
    if check_sql:
        import _sqlite3

        if not getattr(_sqlite3, "__file__", None):
            raise RuntimeError(
                f"Python embeds SQLite. Expected {expected}. Run SQL and C API tests separately."
            )
        sql = Path(_sqlite3.__file__).resolve()
        try:
            provider = _provider(sql, "sqlite3_libversion")
        except RuntimeError as exc:
            raise RuntimeError(
                f"Expected {expected}. {exc}. For embedded SQLite, run SQL and C API tests separately."
            ) from exc
        if provider == sql:
            raise RuntimeError(
                f"Python embeds SQLite in {sql}. Expected {expected}. "
                "Run SQL and C API tests separately."
            )
        check("Python SQL", provider)
    elif sys.platform == "win32" and (loaded := _windows_sqlite()):
        # Fail before the loader can report a cascade of missing imports.
        check("Preloaded", loaded)

    module = _load(extension, "alphabet._cffi_wrapper")
    check("CFFI", _provider(extension, record["symbol"]))
    return module


if __name__ == "__main__":
    verify_candidate(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
