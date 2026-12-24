#!/usr/bin/env python3
"""
Extract the release notes of one version from CHANGELOG.md.

Usage: python extract_release_notes.py <version> [path/to/CHANGELOG.md]
Example: python extract_release_notes.py 4.0.0

Exit codes: 0 when the section exists, 1 when the changelog or the section is missing.
"""

import re
import sys
from pathlib import Path


def extract_release_notes(changelog_path: Path, version: str) -> str | None:
    """The notes of the version, or None when the file or the section is missing."""
    if not changelog_path.exists():
        return None

    content = changelog_path.read_text(encoding="utf-8")

    match = re.search(rf"^## \[{re.escape(version)}\]", content, flags=re.MULTILINE)
    if not match:
        return None

    body_start = match.end()
    next_match = re.search(r"^## \[", content[body_start:], flags=re.MULTILINE)
    end_pos = body_start + next_match.start() if next_match else len(content)
    notes = content[match.start() : end_pos]

    # Drop the comparison links at the end of a section: [1.1.0]: https://...
    return re.sub(r"^\[[^\]]+\]:.*$", "", notes, flags=re.MULTILINE).strip()


def main() -> int:
    if len(sys.argv) < 2:
        print(
            "Usage: python extract_release_notes.py <version> [CHANGELOG.md]",
            file=sys.stderr,
        )
        return 1

    version = sys.argv[1]
    changelog_path = (
        Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).parent.parent / "CHANGELOG.md"
    )

    notes = extract_release_notes(changelog_path, version)
    if notes is None:
        print(f"No section [{version}] in {changelog_path}", file=sys.stderr)
        return 1

    # sys.stdout.buffer: emojis fail on a console that is not UTF-8
    sys.stdout.buffer.write(notes.encode("utf-8"))
    sys.stdout.buffer.write(b"\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
