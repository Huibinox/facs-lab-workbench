"""Shared, network-drive-safe JSON persistence used by Workbench modules."""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

try:  # Windows deployment
    import msvcrt  # type: ignore
except ImportError:  # Linux/macOS test and development environments
    msvcrt = None
    try:
        import fcntl  # type: ignore
    except ImportError:  # pragma: no cover
        fcntl = None

_CACHE = {}
_CACHE_LOCK = threading.Lock()


def atomic_json(path, data):
    """Durably write UTF-8 JSON, then atomically replace the destination."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=path.stem + "-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
        invalidate(path)
    finally:
        Path(name).unlink(missing_ok=True)


def invalidate(path):
    key = os.path.normcase(str(Path(path)))
    with _CACHE_LOCK:
        _CACHE.pop(key, None)


def cached_json(path, default, locked_read):
    """Read an atomically-written JSON file, caching by size and nanosecond mtime."""
    path = Path(path)
    key = os.path.normcase(str(path))
    try:
        stat = path.stat()
    except FileNotFoundError:
        return copy.deepcopy(default)
    except OSError:
        return locked_read()
    signature = (stat.st_size, stat.st_mtime_ns)
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
    if hit and hit[0] == signature:
        return copy.deepcopy(hit[1])
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return locked_read()
    with _CACHE_LOCK:
        _CACHE[key] = (signature, data)
    return copy.deepcopy(data)


@contextmanager
def file_lock(path, timeout=4):
    """Cross-process exclusive lock; byte-range locking on Windows, flock in tests."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        deadline = time.monotonic() + timeout
        while True:
            try:
                handle.seek(0)
                if msvcrt is not None:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                elif fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (OSError, BlockingIOError):
                if time.monotonic() >= deadline:
                    raise OSError("共享目录忙，请稍后重试。")
                time.sleep(0.05)
        try:
            yield
        finally:
            handle.seek(0)
            if msvcrt is not None:
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            elif fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def directory_lock(path, timeout=8):
    """Exclusive mkdir lock for append-only event folders on shared drives."""
    path = Path(path)
    deadline = time.monotonic() + timeout
    while True:
        try:
            path.mkdir(parents=False)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise OSError("共享目录忙或遗留写入锁，请稍后重试。")
            time.sleep(0.12)
    try:
        yield
    finally:
        path.rmdir()
