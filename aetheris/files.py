"""File selection inside the project root: sandbox, ignore rules, size and binary filters."""

import os
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

import pathspec

MAX_FILE_BYTES = 1024 * 1024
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

MANIFESTS = ("package.json", "pubspec.yaml", "requirements.txt", "pyproject.toml")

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
EXCLUDED_FILE_NAMES = frozenset({"package-lock.json", "pnpm-lock.yaml", "yarn.lock", ".DS_Store"})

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


TEST_DIRS = frozenset({"tests", "test", "__tests__", "fixtures", "testdata"})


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


def read_text(root: Path, rel: str) -> str | None:
    """File content, or None when it is missing, too large or binary."""
    try:
        path = resolve_in_root(root, rel)
        if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:1024]:
        return None
    return data.decode("utf-8", errors="replace")


def _is_candidate(path: Path) -> bool:
    name = path.name
    if name in EXCLUDED_FILE_NAMES or name.endswith(EXCLUDED_FILE_SUFFIXES):
        return False
    if path.suffix.lower() in BINARY_SUFFIXES:
        return False
    try:
        return path.is_file() and path.stat().st_size <= MAX_FILE_BYTES
    except OSError:
        return False


def _ignore_spec(lines: list[str]) -> pathspec.PathSpec | None:
    try:
        return pathspec.PathSpec.from_lines("gitignore", lines)
    except ValueError:  # such as a lone `!`: git skips the line and keeps the others
        return None


def _load_gitignore(directory: Path) -> pathspec.PathSpec | None:
    gitignore = directory / ".gitignore"
    try:
        lines = gitignore.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    return _ignore_spec(lines) or _ignore_spec([line for line in lines if _ignore_spec([line])])


def _walk(root: Path, start: Path, limit: int, out: dict[str, None]) -> bool:
    """Collect candidate files under start into out. Return True when the limit cut the walk."""
    specs: list[tuple[Path, pathspec.PathSpec]] = []
    ancestor = start
    chain = [ancestor]
    while ancestor != root:
        ancestor = ancestor.parent
        chain.append(ancestor)
    for directory in reversed(chain):
        spec = _load_gitignore(directory)
        if spec:
            specs.append((directory, spec))

    def ignored(path: Path, is_dir: bool, active: list[tuple[Path, pathspec.PathSpec]]) -> bool:
        for base, spec in active:
            rel = path.relative_to(base).as_posix() + ("/" if is_dir else "")
            if spec.match_file(rel):
                return True
        return False

    stack: list[tuple[Path, list[tuple[Path, pathspec.PathSpec]]]] = [(start, specs)]
    while stack:
        directory, active = stack.pop()
        spec = _load_gitignore(directory) if directory != start else None
        if spec:
            active = active + [(directory, spec)]
        try:
            entries = sorted(os.scandir(directory), key=lambda e: e.name)
        except OSError:
            continue
        subdirs: list[Path] = []
        for entry in entries:
            path = Path(entry.path)
            if entry.is_dir(follow_symlinks=False):
                # A Windows junction is no symlink, but it can lead out of the root too.
                if (
                    entry.is_junction()
                    or entry.name in EXCLUDED_DIRS
                    or ignored(path, True, active)
                ):
                    continue
                subdirs.append(path)
                continue
            try:
                if not entry.is_file() or ignored(path, False, active):
                    continue
                # The folder is already resolved: only a link can lead out of the root.
                real = path.resolve() if entry.is_symlink() else path
                real.relative_to(root)
            except (OSError, ValueError):  # a link loop, or a target outside the project
                continue
            rel = to_rel(root, path)
            if rel in out or not _is_candidate(real):
                continue
            if len(out) >= limit:
                return True
            out[rel] = None
        for sub in reversed(subdirs):
            stack.append((sub, active))
    return False


def select_files(
    root: Path, paths: list[str] | None = None, limit: int = MAX_FILES
) -> FileSelection:
    """Files to inspect. paths=None means the whole repo. Raises PathOutsideRootError."""
    out: dict[str, None] = {}  # an ordered set: the paths can overlap
    truncated = False
    for raw in ["."] if paths is None else paths:
        resolved = resolve_in_root(root, raw)
        if os.path.isdir(resolved):
            truncated = _walk(root, resolved, limit, out)
        elif _is_candidate(resolved) and (rel := to_rel(root, resolved)) not in out:
            truncated = len(out) >= limit
            if not truncated:
                out[rel] = None
        if truncated:
            break
    return FileSelection(files=list(out), truncated=truncated)
