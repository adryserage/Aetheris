"""Which package names belong to a private registry, so that they are never sent to a public one.

Reads the settings of the project and those of the machine. Only the address of a registry and the
presence of a token are used: no value ever goes to a message, an error or the cache. In doubt (a
file that cannot be read, a variable without a value), a registry counts as private.
"""

import configparser
import os
import re
import shutil
import sys
import tomllib
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from aetheris.checks.base import CheckContext, split_lines
from aetheris.checks.vulnerabilities import package_name
from aetheris.files import MAX_FILE_BYTES

PUBLIC_REGISTRIES = {
    "npm": ("registry.npmjs.org", "registry.yarnpkg.com"),
    "PyPI": ("pypi.org/simple", "pypi.python.org/simple"),
}
ETC = Path("/etc")
MAX_PARENTS = 64  # a path sent in hosted mode can have a million folders
MAX_INCLUDES = 100  # requirements files read for one manifest
_BAD_SETTINGS = (
    OSError,
    ValueError,
    AttributeError,
    TypeError,
    RecursionError,
    yaml.YAMLError,
    configparser.Error,
)


def folders_of(rel: str, most: int | None = None) -> Iterator[str]:
    """The folders of a file, from its own up to the root of the project ("").

    most: how many to give before the root, for a path that no disk limits.
    """
    folder = rel.rpartition("/")[0]
    while folder and most != 0:
        yield folder
        folder = folder.rpartition("/")[0]
        most = None if most is None else most - 1
    yield ""


def text_of(ctx: CheckContext, rel: str) -> str | None:
    """A file without its byte order mark, or None: out of the project, too large or binary."""
    text = ctx.read(rel) if ctx.has_file(rel) else None
    return text if text is None else text.removeprefix("\ufeff")


class _Yaml(yaml.SafeLoader):
    """Every value is a text: a scope named `on` is not the boolean True. `<<` still merges."""

    yaml_implicit_resolvers = {"<": yaml.SafeLoader.yaml_implicit_resolvers["<"]}


def _as_text(loader: yaml.SafeLoader, node: yaml.ScalarNode) -> object:
    return loader.construct_scalar(node)


for _tag in ("null", "bool", "int", "float", "timestamp"):  # those written `!!bool on`
    _Yaml.add_constructor(f"tag:yaml.org,2002:{_tag}", _as_text)


def load_yaml(text: str) -> Any:
    return yaml.load(text, _Yaml)


def join(folder: str, name: str) -> str:
    return f"{folder}/{name}" if folder else name


@dataclass
class Private:
    """What must not be looked up."""

    ecosystems: set[str] = field(default_factory=set)  # every name of these
    scopes: set[str] = field(default_factory=set)  # of npm, such as @company
    names: set[str] = field(default_factory=set)  # of PyPI, tied to an index or a source
    all_scopes: bool = False  # a token for npmjs.org: any scope can hold private packages

    def holds(self, ecosystem: str, name: str) -> bool:
        if ecosystem in self.ecosystems:
            return True
        if ecosystem == "PyPI":
            return name in self.names
        scope, slash, _ = name.partition("/")
        return bool(slash) and (self.all_scopes or scope.lower() in self.scopes)

    def add(self, other: "Private") -> None:
        self.ecosystems |= other.ecosystems
        self.scopes |= other.scopes
        self.names |= other.names
        self.all_scopes |= other.all_scopes

    def registry(self, ecosystem: str, address: object, scope: str = "") -> None:
        """Everything of the ecosystem, or of the scope, comes from this address."""
        if _is_public(ecosystem, address):
            return
        if scope:
            self.scopes.add("@" + scope.lower().removeprefix("@"))
        else:
            self.ecosystems.add(ecosystem)


def _is_public(ecosystem: str, address: object) -> bool:
    if not isinstance(address, str):
        return False
    address = re.sub(r"\$\{(\w+)\}", lambda m: os.environ.get(m[1], m[0]), address.strip())
    try:
        parts = urlsplit(address)
    except ValueError:
        return False
    place = (parts.netloc.lower() + parts.path).rstrip("/")
    return parts.scheme in ("http", "https") and place in PUBLIC_REGISTRIES[ecosystem]


def _dict(value: object) -> dict[Any, Any]:
    if value is None or value == "":  # YAML: a key with nothing after it
        return {}
    if not isinstance(value, dict):
        raise TypeError("not a table")
    return value


def _list(value: object) -> list[Any]:
    return value if isinstance(value, list) else [] if value is None else [value]


# --- npm, Yarn, pnpm and Bun ----------------------------------------------------------------


def _npm_setting(private: Private, key: str, value: str) -> None:
    """One `key = value` of a .npmrc."""
    scope, colon, name = key.rpartition(":")
    if name == "registry" and (scope.startswith("@") or not colon):
        private.registry("npm", value, scope)


def _npmrc(private: Private, text: str) -> None:
    for line in split_lines(text):
        key, _, value = line.strip().partition("=")
        key = key.strip().strip("\"'").removesuffix("[]")
        value = re.split(r"\s[;#]", value)[0].strip().strip("\"'")
        _npm_setting(private, key, value)


def _has_npm_token(text: str) -> bool:
    return bool(
        re.search(
            r"^[ \t]*(?://registry\.npmjs\.org/\S*:)?_(?:authToken|auth|password)\s*=", text, re.M
        )
    )


_YARNRC = re.compile(r"^[ \t]*[\"']?(?:(@[^:\s\"']+):)?registry[\"']?[ \t]+(\S+)", re.M)


def _yarnrc(private: Private, text: str) -> None:
    for scope, address in _YARNRC.findall(text):
        private.registry("npm", address.strip("\"'"), scope)


_TOKENS = {"npmAuthToken", "npmAuthIdent"}


def _yarnrc_yml(private: Private, text: str) -> None:
    data = _dict(load_yaml(text))
    if "npmRegistryServer" in data:
        private.registry("npm", data["npmRegistryServer"])
    hosts = _dict(data.get("npmRegistries")).items()
    of_npm = [found for host, found in hosts if "registry.npmjs.org" in str(host)]
    private.all_scopes |= any(_TOKENS & set(_dict(found)) for found in (data, *of_npm))
    for scope, found in _dict(data.get("npmScopes")).items():
        if _TOKENS & set(_dict(found)):
            private.registry("npm", None, str(scope))
        elif "npmRegistryServer" in _dict(found):
            private.registry("npm", found["npmRegistryServer"], str(scope))


def _bunfig(private: Private, text: str) -> None:
    install = _dict(tomllib.loads(text).get("install"))

    def address(value: object) -> object:
        return value.get("url") if isinstance(value, dict) else value

    if "registry" in install:
        private.registry("npm", address(install["registry"]))
    for scope, value in _dict(install.get("scopes")).items():
        private.registry("npm", address(value), scope)


def _pnpm_workspace(private: Private, text: str) -> None:
    data = _dict(load_yaml(text))
    if "registry" in data:
        private.registry("npm", data["registry"])
    for scope, address in _dict(data.get("registries")).items():
        private.registry("npm", address, "" if scope == "default" else str(scope))


# --- pip, uv, PDM and Poetry ----------------------------------------------------------------

_INDEX_KEYS = ("index-url", "extra-index-url", "find-links")


def _is_set(value: object) -> bool:
    return str(value).strip().lower() not in ("", "0", "false", "no", "off")


def _pip_conf(private: Private, text: str) -> None:
    config = configparser.RawConfigParser(strict=False)
    config.read_string(text)
    for section in config.sections():
        for key, value in config.items(section):
            key = key.replace("_", "-")
            if key in _INDEX_KEYS:
                for address in value.split():
                    private.registry("PyPI", address)
            elif key == "no-index" and _is_set(value):
                private.registry("PyPI", None)


def _uv_settings(private: Private, settings: object) -> None:
    """The content of uv.toml, or [tool.uv] of a pyproject.toml."""
    table = _dict(settings)
    for found in (table, _dict(table.get("pip"))):
        for key in _INDEX_KEYS:
            for address in _list(found.get(key)):
                private.registry("PyPI", address)
        if found.get("no-index"):
            private.registry("PyPI", None)
    for index in _list(table.get("index")):
        if _dict(index).get("explicit") is not True:  # else only for the names of `sources`
            private.registry("PyPI", index.get("url"))
    private.names |= {package_name("PyPI", name) for name in _dict(table.get("sources"))}


def _uv_toml(private: Private, text: str) -> None:
    _uv_settings(private, tomllib.loads(text))


def _pdm_toml(private: Private, text: str) -> None:
    """The settings `pdm config` writes: `pypi.url`, and `pypi.NAME.url` for each other index."""
    index = _dict(tomllib.loads(text).get("pypi"))
    for table in (index, *(value for value in index.values() if isinstance(value, dict))):
        if "url" in table:
            private.registry("PyPI", table["url"])


def _pipfile(private: Private, text: str) -> None:
    for source in _list(tomllib.loads(text).get("source")):
        private.registry("PyPI", _dict(source).get("url"))


def _pyproject(private: Private, text: str) -> None:
    tool = _dict(tomllib.loads(text).get("tool"))
    _uv_settings(private, tool.get("uv"))
    for source in _list(_dict(tool.get("pdm")).get("source")):
        private.registry("PyPI", _dict(source).get("url"))
    for source in _list(_dict(tool.get("poetry")).get("source")):
        is_pypi = str(_dict(source).get("name")).lower() == "pypi" and "url" not in source
        # An explicit source only serves the packages that name it, which are skipped.
        if not is_pypi and source.get("priority") != "explicit":
            private.registry("PyPI", source.get("url"))


_INDEX_OPTION = re.compile(
    r"(?:^|\s)(?:(?:--index-url|--extra-index-url|--find-links)(?:\s*=\s*|\s+)|-[if]\s*=?\s*)(\S+)"
)
_NO_INDEX = re.compile(r"(?:^|\s)--no-index\b")
_INCLUDE = re.compile(r"^(?:(?:--requirement|--constraint)(?:\s*=\s*|\s+)|-[rc]\s*=?\s*)(.+)$")


def requirement_lines(text: str) -> list[str]:
    """The lines as pip reads them: joined after a `\\`, without the comments."""
    joined = re.sub(r"\\\n", "", "\n".join(split_lines(text)))
    return [
        line for raw in joined.split("\n") if (line := re.sub(r"(?:^|\s)#.*$", "", raw).strip())
    ]


def _requirements(private: Private, text: str) -> list[str]:
    """The files it includes."""
    included = []
    for line in requirement_lines(text):
        if not line.startswith("-"):
            continue
        if match := _INCLUDE.match(line):
            included.append(match[1].strip().strip("\"'"))
            continue
        for address in _INDEX_OPTION.findall(line):
            private.registry("PyPI", address.strip("\"'"))
        if _NO_INDEX.search(line):
            private.registry("PyPI", None)
    return included


# --- Where the settings are -----------------------------------------------------------------

_Reader = Callable[[Private, str], object]
_NPM_FILES: dict[str, _Reader] = {
    ".npmrc": _npmrc,
    ".yarnrc": _yarnrc,
    ".yarnrc.yml": _yarnrc_yml,
    "bunfig.toml": _bunfig,
    "pnpm-workspace.yaml": _pnpm_workspace,
}
_PYPI_FILES: dict[str, _Reader] = {
    "pip.conf": _pip_conf,
    "pip.ini": _pip_conf,
    "uv.toml": _uv_toml,
    "pdm.toml": _pdm_toml,
    "Pipfile": _pipfile,
    "pyproject.toml": _pyproject,
}
# The first two are where a project often has its virtual environment.
_VENV_FILES = (".venv/pip.conf", "venv/pip.conf", ".venv/pip.ini", "venv/pip.ini")


def _apply(private: Private, ecosystem: str, reader: _Reader, text: str | None) -> None:
    try:
        if text is None:
            raise ValueError("unreadable")
        reader(private, text)
    except _BAD_SETTINGS:
        private.ecosystems.add(ecosystem)


_PREFIX = re.compile(r"^\s*[\"']?prefix[\"']?\s*=\s*[\"']?([^\"'\n]+)", re.M)


def _npm_prefixes(env: Mapping[str, str], home: Path) -> Iterator[Path]:
    """Where npm is installed: `npm config set --global` writes in `etc/npmrc` there."""
    found = [
        value for name, value in env.items() if name.lower() in ("npm_config_prefix", "prefix")
    ]
    try:
        with (home / ".npmrc").open(encoding="utf-8", errors="replace") as file:
            found += _PREFIX.findall(file.read(MAX_FILE_BYTES))
    except OSError:
        pass
    for value in found:
        value = re.sub(r"\$\{(\w+)\}", lambda m: env.get(m[1], m[0]), value.strip())
        if value:
            yield home / value[2:] if value.startswith("~/") else Path(value)
    if folder := env.get("APPDATA"):  # Windows
        yield Path(folder) / "npm"
    if node := shutil.which("node", path=env.get("PATH")):
        yield Path(os.path.realpath(node)).parent.parent


def _machine_files(env: Mapping[str, str]) -> Iterator[tuple[str, _Reader, Path]]:
    try:
        home = Path.home()
    except RuntimeError:  # no home folder
        home = ETC
    config = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
    shared = [Path(p) for p in (env.get("XDG_CONFIG_DIRS") or str(ETC / "xdg")).split(os.pathsep)]
    folders = [config, *shared]
    pnpm = [config / "pnpm"]
    if sys.platform == "darwin":
        pnpm.append(home / "Library" / "Preferences" / "pnpm")
    npm = [home / ".npmrc", ETC / "npmrc"]
    npm += [prefix / "etc" / "npmrc" for prefix in _npm_prefixes(env, home)]
    npm += _named(env, "npm_config_userconfig", "npm_config_globalconfig")
    npm += [folder / "rc" for folder in pnpm]
    yield from (("npm", _npmrc, path) for path in npm)
    yield from (("npm", _pnpm_workspace, folder / "config.yaml") for folder in pnpm)
    yield "npm", _yarnrc, home / ".yarnrc"
    yield "npm", _yarnrc_yml, home / ".yarnrc.yml"
    yield "npm", _bunfig, home / ".bunfig.toml"
    yield "npm", _bunfig, config / ".bunfig.toml"
    yield from (("PyPI", _pip_conf, path) for path in _pip_files(env, home, folders))
    yield from (("PyPI", _uv_toml, path) for path in _uv_files(env, folders))
    yield from (("PyPI", _pdm_toml, path) for path in _pdm_files(env, home, folders))


def _named(env: Mapping[str, str], *variables: str) -> list[Path]:
    """The files these variables name, in capitals or not."""
    return [Path(value) for name, value in env.items() if value and name.lower() in variables]


def _windows(env: Mapping[str, str]) -> list[Path]:
    return [Path(folder) for name in ("APPDATA", "PROGRAMDATA") if (folder := env.get(name))]


_MAC = Path("Library") / "Application Support"


def _pip_files(env: Mapping[str, str], home: Path, folders: list[Path]) -> list[Path]:
    pip = [home / ".pip" / "pip.conf", ETC / "pip.conf"]
    pip += [folder / "pip" / "pip.conf" for folder in folders]
    pip += [folder / "pip" / "pip.ini" for folder in _windows(env)]
    if sys.platform == "darwin":
        pip.append(home / _MAC / "pip" / "pip.conf")
    if sys.platform == "win32":
        pip.append(home / "pip" / "pip.ini")
    for variable in ("VIRTUAL_ENV", "CONDA_PREFIX"):
        if folder := env.get(variable):
            pip += [Path(folder) / "pip.conf", Path(folder) / "pip.ini"]
    return pip + _named(env, "pip_config_file")


def _uv_files(env: Mapping[str, str], folders: list[Path]) -> list[Path]:
    uv = [folder / "uv" / "uv.toml" for folder in (*folders, ETC, *_windows(env))]
    return uv + _named(env, "uv_config_file")


def _pdm_files(env: Mapping[str, str], home: Path, folders: list[Path]) -> list[Path]:
    pdm = [folder / "pdm" / "config.toml" for folder in folders]
    if sys.platform == "darwin":
        pdm += [folder / _MAC / "pdm" / "config.toml" for folder in (home, Path("/"))]
    if sys.platform == "win32":
        pdm.append(home / "AppData" / "Local" / "pdm" / "pdm" / "config.toml")
        pdm.append(Path(env.get("PROGRAMDATA") or home) / "pdm" / "pdm" / "config.toml")
    return pdm + _named(env, "pdm_config_file")


_NPM_VARIABLES = (
    "npm_config_registry",
    "pnpm_config_registry",
    "yarn_registry",
    "yarn_npm_registry_server",
    "bun_config_registry",
)
_PYPI_VARIABLES = (
    "pip_index_url",
    "pip_extra_index_url",
    "pip_find_links",
    "uv_index_url",
    "uv_default_index",
    "uv_index",
    "uv_extra_index_url",
    "uv_find_links",
    "pdm_pypi_url",
)


def _machine(env: Mapping[str, str]) -> Private:
    private = Private()
    for ecosystem, reader, path in _machine_files(env):
        try:
            if not os.path.lexists(path) or path == Path(os.devnull):
                continue
            with path.open("rb") as file:
                data = file.read(MAX_FILE_BYTES + 1)
            text = data.decode("utf-8-sig") if len(data) <= MAX_FILE_BYTES else None
        except (OSError, ValueError):
            text = None
        _apply(private, ecosystem, reader, text)
    for name, value in env.items():
        name = name.lower()
        if not value.strip():
            continue
        if name in _NPM_VARIABLES:
            private.registry("npm", value)
        elif name.startswith("npm_config_@"):
            _npm_setting(private, name.removeprefix("npm_config_"), value)
        elif name in _PYPI_VARIABLES:
            for address in value.split():  # uv names an index: `name=https://...`
                private.registry("PyPI", re.sub(r"^[\w.\-]+=", "", address))
        elif name in ("pip_no_index", "uv_no_index") and _is_set(value):
            private.registry("PyPI", None)
    private.all_scopes = False  # a person who publishes has a token, whatever the project
    return private


def _repository(root: Path) -> Path:
    """The Git repository that holds the root, or the root itself."""
    return next((folder for folder in (root, *root.parents) if (folder / ".git").exists()), root)


class Registries:
    """The private registries of each manifest of a project.

    The root can be one folder of a repository: the settings above it count too.
    """

    def __init__(self, ctx: CheckContext) -> None:
        assert ctx.root is not None
        root = ctx.root.resolve()
        top = _repository(root)
        self._ctx = CheckContext(root=top, files=[])
        self._prefix = root.relative_to(top).as_posix().removeprefix(".")
        self._machine = _machine(os.environ)
        self._folders: dict[str, Private] = {}

    def of(self, manifest: str) -> Private:
        folder = manifest.rpartition("/")[0]
        if folder not in self._folders:
            private = Private()
            private.add(self._machine)
            for parent in folders_of(join(self._prefix, manifest)):
                self._read_folder(private, parent)
            self._folders[folder] = private
        return self._folders[folder]

    def _there(self, folder: str, names: Iterable[str]) -> Iterator[tuple[str, str]]:
        assert self._ctx.root is not None
        for name in names:
            rel = join(folder, name)
            if os.path.lexists(self._ctx.root / rel):
                yield name, rel

    def _read_folder(self, private: Private, folder: str) -> None:
        for name, rel in self._there(folder, _NPM_FILES):
            text = text_of(self._ctx, rel)
            _apply(private, "npm", _NPM_FILES[name], text)
            private.all_scopes |= name == ".npmrc" and _has_npm_token(text or "")
        for name, rel in self._there(folder, _PYPI_FILES):
            _apply(private, "PyPI", _PYPI_FILES[name], text_of(self._ctx, rel))
        for _, rel in self._there(folder, _VENV_FILES):
            _apply(private, "PyPI", _pip_conf, text_of(self._ctx, rel))
        for _, rel in self._there(folder, ["requirements.txt"]):
            self._read_requirements(private, rel)

    def _read_requirements(self, private: Private, start: str) -> None:
        pending, seen = [start], {start}
        while pending:
            rel = pending.pop()
            text = text_of(self._ctx, rel)
            if text is None or len(seen) > MAX_INCLUDES:
                private.registry("PyPI", None)
                return
            for name in _requirements(private, text):
                if re.match(r"\w+://", name):
                    private.registry("PyPI", None)  # its options are not known
                    continue
                path = os.path.normpath(join(rel.rpartition("/")[0], name)).replace(os.sep, "/")
                if path not in seen:
                    seen.add(path)
                    pending.append(path)
