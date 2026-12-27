#!/usr/bin/env python3
"""Build the standalone PHP Composer artifact ZIP.

The artifact lets a product install ``syftnex/sle`` from a local Composer
artifact repository without Packagist. Its ``composer.json`` is generated
from ``php/composer.json`` with the release version injected; the checked-in
file stays version-free. The archive is deterministic (sorted entries,
fixed timestamps) so identical inputs produce identical bytes.

Usage:
    python3 scripts/build_php_artifact.py --version 1.0.3 --outdir dist
"""

import argparse
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXED_DATE = (1980, 1, 1, 0, 0, 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--outdir", default="dist")
    args = parser.parse_args()

    composer = json.loads((ROOT / "php/composer.json").read_text())
    if "version" in composer:
        print("FAIL php/composer.json must not hardcode a version")
        return 1
    # Keep "version" directly after "name" for readability.
    artifact = {}
    for key, value in composer.items():
        artifact[key] = value
        if key == "name":
            artifact["version"] = args.version

    outdir = ROOT / args.outdir
    outdir.mkdir(parents=True, exist_ok=True)
    target = outdir / f"syftnex-sle-php-{args.version}.zip"

    entries = {
        "composer.json": json.dumps(artifact, indent=2) + "\n",
        "README.md": (ROOT / "php/README.md").read_text(),
        "LICENSE": (ROOT / "php/LICENSE").read_text(),
        "WIRE_FORMAT.md": (ROOT / "WIRE_FORMAT.md").read_text(),
    }
    for path in sorted((ROOT / "php/src").glob("*.php")):
        entries[f"src/{path.name}"] = path.read_text()

    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, entries[name])

    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
        bad = archive.testzip()
    if bad:
        print(f"FAIL corrupt entry in {target}: {bad}")
        return 1
    try:
        shown = target.relative_to(ROOT)
    except ValueError:
        shown = target
    print(f"ok   {shown} ({target.stat().st_size} bytes)")
    for name in names:
        print(f"     {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
