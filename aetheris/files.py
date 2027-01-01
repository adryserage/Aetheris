"""File selection inside the project root: sandbox, ignore rules, size and binary filters."""

import codecs
import os
import re
import stat
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from pathspec.patterns.gitignore.spec import GitIgnoreSpecPattern

MAX_FILE_BYTES = 1024 * 1024
MAX_LOCKFILE_BYTES = 32 * 1024 * 1024
MAX_FILES = 500

LANGUAGES: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".html": "javascript",  # inline scripts only, see code_text
    ".htm": "javascript",
    ".java": "java",
    ".kt": "kotlin",
    ".go": "go",
    ".rs": "rust",
    ".dart": "dart",
    ".cs": "csharp",
    ".php": "php",
    ".rb": "ruby",
    ".swift": "swift",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".hpp": "cpp",
}

MANIFESTS = (
    "package.json",
    "pubspec.yaml",
    "requirements.txt",
    "pyproject.toml",
    "composer.json",
)
LOCKFILES = frozenset(
    {
        "npm-shrinkwrap.json",
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "bun.lock",
        "pubspec.lock",
        "uv.lock",
        "poetry.lock",
        "pdm.lock",
        "composer.lock",
    }
)

EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        "env",
        ".tox",
        ".nox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".dart_tool",
        ".next",
        ".nuxt",
        ".idea",
        ".vscode",
        "dist",
        "build",
        "htmlcov",
        "coverage",
        "site-packages",
        "vendor",
    }
)

EXCLUDED_FILE_SUFFIXES = (".min.js", ".min.css", ".map", ".lock", ".egg", ".whl")
EXCLUDED_FILE_NAMES = frozenset({".DS_Store"})

BINARY_SUFFIXES = frozenset(
    {
        ".pyc",
        ".pyo",
        ".so",
        ".dll",
        ".exe",
        ".bin",
        ".o",
        ".a",
        ".lib",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".ico",
        ".webp",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".bz2",
        ".7z",
        ".rar",
        ".mp3",
        ".mp4",
        ".avi",
        ".mov",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".otf",
        ".sqlite",
        ".db",
    }
)


class PathOutsideRootError(ValueError):
    """A requested path resolves outside the project root."""


@dataclass(frozen=True)
class FileSelection:
    files: list[str]
    truncated: bool
    lockfiles: list[str]  # apart: only the dependency checks read them


def project_root() -> Path:
    """AETHERIS_ROOT if set, else the working directory, symlinks resolved."""
    return Path(os.environ.get("AETHERIS_ROOT") or os.getcwd()).resolve()


def _shared_git_dir(top: Path) -> Path | None:
    """The git folder a checkout shares with its worktrees, or None when top is not a checkout."""
    dot = top / ".git"
    try:
        if dot.is_dir():
            return dot.resolve()
        prefix, _, target = dot.read_text(encoding="utf-8").strip().partition(": ")
        if prefix != "gitdir":
            return None
        own = (top / target).resolve()
        shared = (own / (own / "commondir").read_text(encoding="utf-8").strip()).resolve()
        # The repository must know this worktree too: a .git file alone proves nothing.
        listed = (own / (own / "gitdir").read_text(encoding="utf-8").strip()).resolve()
        registered = own.parent == shared / "worktrees" and listed == dot.resolve()
    except (OSError, ValueError):
        return None
    return shared if registered else None


def review_root(requested: str | None = None) -> Path:
    """The project root, or the top of a checkout it holds or shares its repository with.

    A root narrowed to a subfolder keeps its limit. A plain folder is refused even inside the
    root: git could take committed files laid out as a repository for one, and run its config.
    """
    root = project_root()
    if requested is None:
        return root
    if "\0" in requested:
        raise PathOutsideRootError("root contains a NUL byte")
    wanted = (root / requested).resolve()
    if not os.path.isdir(wanted):  # unlike Path.is_dir, never raises on an overlong name
        raise PathOutsideRootError(f"root is not a directory: {requested}")
    if wanted == root:
        return root
    shared = _shared_git_dir(wanted)
    if shared and (
        wanted.is_relative_to(root)
        or shared.is_relative_to(root)
        or shared == _shared_git_dir(root)
    ):
        return wanted
    raise PathOutsideRootError(
        f"root is not the top folder of a git worktree of this project: {requested}"
    )


def resolve_in_root(root: Path, rel: str) -> Path:
    """Resolve rel against root and reject anything that escapes it."""
    if "\0" in rel:
        raise PathOutsideRootError("path contains a NUL byte")
    candidate = (root / rel).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        raise PathOutsideRootError(
            f"path escapes the project root: {rel} "
            "(for a git worktree of this project, pass its top folder as root)"
        ) from None
    return candidate


def is_in_root(root: Path, rel: str) -> bool:
    try:
        return bool(resolve_in_root(root, rel))
    except PathOutsideRootError:
        return False


def check_label(raw: str) -> str:
    """A path the client sent with a file's content: only a label, never opened.

    It must be relative, without `..`, a NUL byte or a drive letter. Returns it normalized.
    """
    parts = raw.replace("\\", "/").split("/")
    if "\0" in raw:
        raise ValueError("path contains a NUL byte")
    if raw.startswith(("/", "\\")) or (len(raw) > 1 and raw[1] == ":"):
        raise ValueError(f"path must be relative: {raw[:200]}")
    if ".." in parts:
        raise ValueError(f"path must not contain '..': {raw[:200]}")
    label = "/".join(part for part in parts if part not in ("", "."))
    if not label:
        raise ValueError("path is empty")
    return label


def printable(text: str) -> str:
    """Text that JSON can carry: a file name that is not UTF-8 would break the whole answer."""
    return text.encode("utf-8", errors="replace").decode("utf-8")


def to_rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def language_of(rel: str) -> str | None:
    return LANGUAGES.get(Path(rel).suffix.lower())


_SCRIPT_TYPES = frozenset(
    {"", "module", "text/javascript", "application/javascript", "text/ecmascript"}
    | {"application/ecmascript", "application/x-javascript", "text/jsx", "text/babel"}
)


class _InlineScripts(HTMLParser):
    """Collects the (start, end) positions of the JavaScript written inside a page."""

    def __init__(self, content: str) -> None:
        super().__init__(convert_charrefs=False)
        self._line_starts = [0] + [m.end() for m in re.finditer("\n", content)]
        self._inside = False
        self.spans: list[tuple[int, int]] = []
        self.feed(content)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        kind = (values.get("type") or "").split(";")[0].strip().lower()
        # A browser ignores the content of a script that has a src.
        self._inside = tag == "script" and "src" not in values and kind in _SCRIPT_TYPES

    def handle_endtag(self, tag: str) -> None:
        self._inside = False

    def handle_data(self, data: str) -> None:
        if self._inside:
            line, column = self.getpos()
            start = self._line_starts[line - 1] + column
            self.spans.append((start, start + len(data)))


def is_html(rel: str) -> bool:
    return Path(rel).suffix.lower() in (".html", ".htm")


def code_text(rel: str, content: str) -> str:
    """The code of a file: all of it, or only the inline scripts of an HTML page.

    The markup becomes spaces, so line numbers stay those of the page.
    """
    if not is_html(rel):
        return content
    parts: list[str] = []
    done = 0
    for start, end in _InlineScripts(content).spans:
        parts += [re.sub(r"\S", " ", content[done:start]), content[start:end]]
        done = end
    return "".join(parts) + re.sub(r"\S", " ", content[done:])


TEST_DIRS = frozenset({"tests", "test", "__tests__", "fixtures", "testdata", "essais"})


def is_test_file(rel: str) -> bool:
    """A file of a test suite: a test directory, or a test file name in any language."""
    path = Path(rel)
    if any(part.lower() in TEST_DIRS for part in path.parts[:-1]):
        return True
    name = path.name
    stem = name.split(".", 1)[0]
    return (
        name == "conftest.py"
        or stem.startswith("test_")
        or stem.endswith(("_test", "_spec", "Test", "Tests"))
        or ".test." in name
        or ".spec." in name
    )


def is_manifest(rel: str) -> bool:
    return Path(rel).name in MANIFESTS


def is_lockfile(rel: str) -> bool:
    return Path(rel).name in LOCKFILES


def decode(data: bytes) -> str:
    """The text of a file, without its byte order mark. Windows PowerShell writes UTF-16."""
    is_utf16 = data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    return data.decode("utf-16" if is_utf16 else "utf-8-sig", errors="replace")


def read_text(root: Path, rel: str, limit: int = MAX_FILE_BYTES) -> str | None:
    """File content, or None when it is missing, too large or binary."""
    try:
        path = resolve_in_root(root, rel)
        if not path.is_file() or path.stat().st_size > limit:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    text = decode(data)
    return None if "\0" in text[:1024] else text


def _is_candidate(path: str) -> bool:
    name = os.path.basename(path)
    if name in LOCKFILES:  # whatever its size: the check says when it is too large
        return os.path.isfile(path)
    if name in EXCLUDED_FILE_NAMES or name.endswith(EXCLUDED_FILE_SUFFIXES):
        return False
    if os.path.splitext(name)[1].lower() in BINARY_SUFFIXES:
        return False
    try:
        found = os.stat(path)
    except OSError:
        return False
    return stat.S_ISREG(found.st_mode) and found.st_size <= MAX_FILE_BYTES


# The rules of a .gitignore, the last one first: (rule, does it only apply to folders,
# is it about what a folder holds, such as `sub/**`).
_Rules = list[tuple[GitIgnoreSpecPattern, bool, bool]]
# (length of the folder's path, its rules), from the root down.
_Specs = tuple[tuple[int, _Rules], ...]


def _load_gitignore(directory: str) -> _Rules:
    try:
        with open(
            os.path.join(directory, ".gitignore"), encoding="utf-8-sig", errors="replace"
        ) as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    rules: _Rules = []
    for line in lines:
        text = line if line.endswith("\\ ") else line.rstrip(" ")
        body = text.removesuffix("/")
        try:
            rule = GitIgnoreSpecPattern(body)
        except ValueError:  # such as a lone `!`: git skips the line and keeps the others
            continue
        if rule.include is not None:  # neither blank nor a comment
            rules.insert(0, (rule, body != text, body.endswith("**")))
    return rules


def _ignored(rel: str, specs: _Specs) -> bool:
    """As git does: the last rule for the path decides, in the closest .gitignore that has one.

    A folder's path ends with "/". A rule for a folder also matches the paths inside it, up to a
    "/", but says nothing about them: the walk asked about the folder before it went in.
    """
    for prefix, rules in reversed(specs):
        path = rel[prefix:].removesuffix("/")
        for rule, only_folders, about_content in rules:
            if only_folders and not rel.endswith("/"):
                continue
            found = rule.match_file(path)
            if found and (path[found.match.end() - 1] != "/" or about_content):
                return bool(rule.include)
    return False


def _add(rel: str, limit: int, out: dict[str, None], locks: dict[str, None]) -> bool:
    """Keep a candidate file. False when there are already too many of its kind."""
    kept = locks if is_lockfile(rel) else out
    if len(kept) >= limit and rel not in kept:
        return False
    kept[rel] = None
    return True


def _add_rules(specs: _Specs, top: str, folder: str) -> _Specs:
    rules = _load_gitignore(top + folder)
    return (*specs, (len(folder), rules)) if rules else specs


def _real_path(entry: os.DirEntry[str], root: Path) -> str | None:
    """None outside root. The folder is already resolved: only a link can lead there."""
    if not entry.is_symlink():
        return entry.path
    real = os.path.realpath(entry.path)
    return real if Path(real).is_relative_to(root) else None


def _walk(root: Path, start: str, limit: int, out: dict[str, None], locks: dict[str, None]) -> bool:
    """Collect candidate files under start into out and locks. Return True when the limit cut the walk.

    start and the paths below are relative to root, with "/", and a folder ends with "/".
    Strings and not Path objects: those took most of the time of a walk.
    """
    top = os.path.join(root, "")
    specs: _Specs = ()
    folder = ""
    for name in start.split("/")[:-1]:
        specs = _add_rules(specs, top, folder)
        folder += name + "/"
        if _ignored(folder, specs):
            return False
    stack = [(start, specs)]
    while stack:
        folder, specs = stack.pop()
        specs = _add_rules(specs, top, folder)
        try:
            entries = sorted(os.scandir(top + folder), key=lambda e: e.name)
        except OSError:
            continue
        subdirs: list[tuple[str, _Specs]] = []
        for entry in entries:
            rel = folder + entry.name
            if entry.is_dir(follow_symlinks=False):
                # A Windows junction is no symlink, but it can lead out of the root too.
                if not (
                    entry.is_junction() or entry.name in EXCLUDED_DIRS or _ignored(rel + "/", specs)
                ):
                    subdirs.append((rel + "/", specs))
                continue
            if rel in out or _ignored(rel, specs):
                continue
            real = _real_path(entry, root)
            if real and _is_candidate(real) and not _add(rel, limit, out, locks):
                return True
        stack.extend(reversed(subdirs))
    return False


def select_files(
    root: Path, paths: list[str] | None = None, limit: int = MAX_FILES
) -> FileSelection:
    """Files to inspect. paths=None means the whole repo. Raises PathOutsideRootError."""
    out: dict[str, None] = {}  # an ordered set: the paths can overlap
    locks: dict[str, None] = {}
    truncated = False
    for raw in ["."] if paths is None else paths:
        resolved = resolve_in_root(root, raw)
        if os.path.isdir(resolved):
            start = "" if resolved == root else to_rel(root, resolved) + "/"
            truncated = _walk(root, start, limit, out, locks)
        elif _is_candidate(str(resolved)):
            truncated = not _add(to_rel(root, resolved), limit, out, locks)
        if truncated:
            break
    return FileSelection(files=list(out), truncated=truncated, lockfiles=list(locks))
