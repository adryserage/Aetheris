"""The answers of the public vulnerability databases, kept for 24 hours in the user's cache folder.

A cache that cannot be read or written never fails a review: the lookup goes to the network.
"""

import json
import os
import sqlite3
import sys
import time
from collections.abc import Callable, Iterable, Mapping
from contextlib import closing
from pathlib import Path
from typing import Any, NamedTuple

FRESH_SECONDS = 24 * 3600
KEPT_SECONDS = 30 * 24 * 3600  # an expired answer is still used when the network fails
FILE_NAME = "lookups-2.sqlite3"  # another number when what is stored changes
LOCK_SECONDS = 2
_KEYS_PER_QUERY = 500
FOLDER_VARIABLE = "AETHERIS_CACHE_DIR"

# Hosted mode never writes to disk. It keeps in memory what is public, never the packages it was
# asked about.
PUBLIC_KINDS = ("advisory", "kev", "epss")
MAX_IN_MEMORY = 20_000
_MEMORY: dict[tuple[str, str], tuple[Any, float]] = {}

_BAD_CACHE = (sqlite3.Error, OSError, ValueError, RecursionError)


class Entry(NamedTuple):
    value: Any
    age: float


def cache_folder(env: Mapping[str, str] = os.environ) -> Path | None:
    """AETHERIS_CACHE_DIR, `off` for none, or the cache folder of the platform."""
    chosen = env.get(FOLDER_VARIABLE, "").strip()
    if chosen.lower() == "off":
        return None
    try:
        if chosen:
            return Path(chosen).expanduser().absolute()
        base = env.get("XDG_CACHE_HOME", "")
        if os.path.isabs(base):  # the specification ignores a relative one
            return Path(base) / "aetheris"
        if sys.platform == "win32" and env.get("LOCALAPPDATA"):
            return Path(env["LOCALAPPDATA"]) / "aetheris" / "Cache"
        home = Path.home()
    except RuntimeError:  # no home folder
        return None
    if sys.platform == "darwin":
        return home / "Library" / "Caches" / "aetheris"
    return home / ".cache" / "aetheris"


class Cache:
    """path=None writes nothing to disk: hosted mode, or a cache turned off."""

    def __init__(self, path: Path | None, in_memory: bool = False) -> None:
        self.path = path
        self.in_memory = in_memory

    @classmethod
    def for_project(cls, root: Path | None) -> "Cache":
        """root=None is hosted mode, which never writes to disk. Never inside the project."""
        if root is None:
            return cls(None, in_memory=True)
        folder = cache_folder()
        try:
            if folder is None or folder.resolve().is_relative_to(root.resolve()):
                return cls(None)
        except (OSError, RuntimeError):
            return cls(None)
        return cls(folder / FILE_NAME)

    def _failed(self, exc: Exception) -> None:
        # Not a locked or read-only file, which is an OperationalError: this one is damaged.
        damaged = isinstance(exc, sqlite3.DatabaseError)
        if self.path and damaged and not isinstance(exc, sqlite3.OperationalError):
            try:
                self.path.unlink()
            except OSError:
                pass

    def read(self, kind: str, keys: Iterable[str]) -> dict[str, Entry]:
        found: dict[str, Entry] = {}
        wanted = list(keys)
        if self.in_memory:
            kept = {key: _MEMORY.get((kind, key)) for key in wanted}
            return {k: Entry(e[0], time.time() - e[1]) for k, e in kept.items() if e}
        try:
            if self.path is None or not self.path.is_file():
                return {}
            now = time.time()
            with closing(sqlite3.connect(self.path, timeout=LOCK_SECONDS)) as db:
                for start in range(0, len(wanted), _KEYS_PER_QUERY):
                    part = wanted[start : start + _KEYS_PER_QUERY]
                    rows = db.execute(
                        "SELECT key, value, saved FROM answers WHERE kind = ? AND key IN "
                        f"({','.join('?' * len(part))})",
                        [kind, *part],
                    )
                    for key, value, saved in rows:
                        found[key] = Entry(json.loads(value), now - float(saved))
        except (*_BAD_CACHE, TypeError) as exc:
            self._failed(exc)
            return {}
        return found

    def write(self, kind: str, values: Mapping[str, Any]) -> None:
        now = time.time()
        if self.in_memory and kind in PUBLIC_KINDS:
            if len(_MEMORY) + len(values) > MAX_IN_MEMORY:
                _MEMORY.clear()
            _MEMORY.update({(kind, key): (value, now) for key, value in values.items()})
        if self.path is None or not values:
            return
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=LOCK_SECONDS)) as db, db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS answers (kind TEXT, key TEXT, value TEXT, "
                    "saved REAL, PRIMARY KEY (kind, key)) WITHOUT ROWID"
                )
                db.execute("DELETE FROM answers WHERE saved < ?", (now - KEPT_SECONDS,))
                db.executemany(
                    "INSERT OR REPLACE INTO answers VALUES (?, ?, ?, ?)",
                    [
                        (kind, key, json.dumps(value, separators=(",", ":")), now)
                        for key, value in values.items()
                    ],
                )
        except _BAD_CACHE as exc:
            self._failed(exc)


def _age(seconds: float) -> str:
    hours = max(1, round(seconds / 3600))
    if hours < 48:
        return f"{hours} hour{'s' if hours > 1 else ''}"
    return f"{hours // 24} days"


# Asks the network for some keys: (what it answered, why the rest is missing).
Fetch = Callable[[list[str]], tuple[dict[str, Any], str]]


def lookup(
    cache: Cache,
    kind: str,
    keys: list[str],
    fetch: Fetch,
    without: str,
    errors: list[str],
    is_valid: Callable[[Any], bool] = lambda value: True,
    is_lasting: Callable[[Any], bool] = lambda answer: True,
    use_expired: bool = True,
) -> dict[str, Any]:
    """The answer for each key: a fresh one of the cache, else the network, else an expired one
    (unless use_expired is false).

    without says what a missing answer means, with {left} and {total}. errors gets the failures
    and the age of the expired answers. The cache is a file anyone can edit: an answer in it that
    is not valid is asked again.
    """
    kept = {key: e for key, e in cache.read(kind, keys).items() if is_valid(e.value)}
    values = {key: e.value for key, e in kept.items() if 0 <= e.age < FRESH_SECONDS}
    asked = [key for key in keys if key not in values]
    if not asked:
        return values
    answered, problem = fetch(asked)
    cache.write(kind, {k: answer for k, answer in answered.items() if is_lasting(answer)})
    values |= answered
    ages = _add_expired(values, kept) if use_expired else []
    if problem:
        if ages:
            problem += f"; data up to {_age(max(ages))} old used for {len(ages)} of {len(keys)}"
        if left := len(set(keys) - values.keys()):
            problem += "; " + without.format(left=left, total=len(keys))
        errors.append(problem)
    return values


def _add_expired(values: dict[str, Any], kept: dict[str, Entry]) -> list[float]:
    """Give the missing keys the answer the cache kept. Returns the age of each one used."""
    old = {k: e for k, e in kept.items() if k not in values and e.age < KEPT_SECONDS}
    values |= {key: entry.value for key, entry in old.items()}
    return [entry.age for entry in old.values()]
