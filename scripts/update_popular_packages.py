"""Write the lists of popular packages that `unverified_package` ships with.

Usage: python scripts/update_popular_packages.py

One name per line, the most downloaded first, in aetheris/data/. npm: the npm-high-impact package
(MIT). PyPI: top-pypi-packages, written once a month. A failed download changes no file.
"""

import io
import re
import sys
import tarfile
from pathlib import Path

import requests

DATA = Path(__file__).resolve().parent.parent / "aetheris" / "data"
NPM = "https://registry.npmjs.org/npm-high-impact/latest"
PYPI = "https://hugovk.dev/top-pypi-packages/top-pypi-packages.min.json"
FEWEST = 10_000  # a shorter list is a broken download


def get(url: str) -> requests.Response:
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    return response


def npm_names() -> tuple[list[str], str]:
    package = get(NPM).json()
    archive = io.BytesIO(get(package["dist"]["tarball"]).content)
    with tarfile.open(fileobj=archive) as files:
        source = files.extractfile("package/lib/top.js")
        assert source is not None
        text = source.read().decode("utf-8")
    return re.findall(r"^  '([^'\s]+)',?$", text, re.M), f"npm-high-impact {package['version']}"


def pypi_names() -> tuple[list[str], str]:
    data = get(PYPI).json()
    names = [re.sub(r"[-_.]+", "-", row["project"]).lower() for row in data["rows"]]
    return names, f"top-pypi-packages of {data['last_update'][:10]}"


def main() -> int:
    lists = {"npm": npm_names(), "pypi": pypi_names()}
    for ecosystem, (names, source) in lists.items():
        if len(names) < FEWEST:
            print(f"{source}: only {len(names)} names, nothing written", file=sys.stderr)
            return 1
    DATA.mkdir(exist_ok=True)
    for ecosystem, (names, source) in lists.items():
        unique = list(dict.fromkeys(names))
        text = "\n".join(unique) + "\n"
        (DATA / f"popular-{ecosystem}.txt").write_text(text, encoding="utf-8", newline="\n")
        print(f"{ecosystem}: {len(unique)} names from {source}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
