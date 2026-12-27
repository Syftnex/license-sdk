#!/usr/bin/env python3
"""Print the CHANGELOG.md section for one version (release notes source).

Usage:
    python3 scripts/changelog_section.py 1.0.3
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    version = sys.argv[1].lstrip("v")
    changelog = (ROOT / "CHANGELOG.md").read_text()
    pattern = re.compile(
        rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)",
        re.M | re.S,
    )
    match = pattern.search(changelog)
    if not match or not match.group(1).strip():
        print(f"FAIL no changelog notes for {version}", file=sys.stderr)
        return 1
    print(match.group(1).strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
