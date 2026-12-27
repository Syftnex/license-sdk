#!/usr/bin/env python3
"""Check that every version and license reference in the repo agrees.

Unified versioning: one semantic version covers both SDKs. The Python
package metadata is the source of truth; the SDK ``__version__`` constant,
the changelog heading and (when given) the release tag must match it.
Composer metadata must stay version-free so Packagist derives versions
from Git tags; the standalone PHP artifact gets its version injected at
build time by ``build_php_artifact.py``.

Usage:
    python3 scripts/check_versions.py [--tag v1.0.3]
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def fail(message):
    print(f"FAIL {message}")
    return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="release tag to validate, e.g. v1.0.3")
    args = parser.parse_args()
    errors = 0

    pyproject = (ROOT / "python/pyproject.toml").read_text()
    match = re.search(r'^version = "([^"]+)"', pyproject, re.M)
    if not match:
        return fail("python/pyproject.toml has no version")
    version = match.group(1)
    if not SEMVER.match(version):
        errors += fail(f"pyproject version {version!r} is not stable semver")
    if 'name = "syftnex-sle"' not in pyproject:
        errors += fail("pyproject package name is not syftnex-sle")
    if 'license = "Apache-2.0"' not in pyproject:
        errors += fail("pyproject license is not Apache-2.0")

    init = (ROOT / "python/src/syftnex_sle/__init__.py").read_text()
    match = re.search(r'^__version__ = "([^"]+)"', init, re.M)
    if not match or match.group(1) != version:
        errors += fail(
            f"syftnex_sle.__version__ {match.group(1) if match else None!r} "
            f"!= pyproject version {version!r}"
        )

    changelog = (ROOT / "CHANGELOG.md").read_text()
    if not re.search(rf"^## \[{re.escape(version)}\]", changelog, re.M):
        errors += fail(f"CHANGELOG.md has no section for {version}")

    if args.tag:
        if not re.fullmatch(r"v" + SEMVER.pattern[1:-1], args.tag):
            errors += fail(f"tag {args.tag!r} is not a stable vX.Y.Z tag")
        elif args.tag != f"v{version}":
            errors += fail(f"tag {args.tag} != v{version} from pyproject")

    root_composer = json.loads((ROOT / "composer.json").read_text())
    php_composer = json.loads((ROOT / "php/composer.json").read_text())
    for label, data in (("composer.json", root_composer),
                        ("php/composer.json", php_composer)):
        if "version" in data:
            errors += fail(f"{label} must not hardcode a version")
        if data.get("name") != "syftnex/sle":
            errors += fail(f"{label} name is not syftnex/sle")
        if data.get("license") != "Apache-2.0":
            errors += fail(f"{label} license is not Apache-2.0")
        if data.get("require", {}).get("php") != ">=8.1":
            errors += fail(f"{label} does not require php >=8.1")
        for ext in ("ext-json", "ext-sodium"):
            if ext not in data.get("require", {}):
                errors += fail(f"{label} does not require {ext}")

    # Shared metadata must not drift between the Packagist (root) package
    # and the standalone artifact package; only autoload paths differ.
    for key in ("name", "description", "type", "license", "keywords",
                "homepage", "support", "authors", "require"):
        if root_composer.get(key) != php_composer.get(key):
            errors += fail(f"composer metadata drift on {key!r}")
    if root_composer["autoload"]["psr-4"] != {"Syftnex\\Sle\\": "php/src/"}:
        errors += fail("root composer PSR-4 mapping is not php/src/")
    if php_composer["autoload"]["psr-4"] != {"Syftnex\\Sle\\": "src/"}:
        errors += fail("php composer PSR-4 mapping is not src/")

    licenses = {
        (ROOT / path).read_bytes()
        for path in ("LICENSE", "python/LICENSE", "php/LICENSE")
    }
    if len(licenses) != 1:
        errors += fail("LICENSE files differ between root, python/ and php/")
    elif b"Apache License" not in licenses.pop():
        errors += fail("LICENSE is not the Apache License text")

    if errors:
        print(f"{errors} check(s) failed")
        return 1
    print(f"ok   version {version} consistent across Python, PHP, "
          f"changelog{', tag ' + args.tag if args.tag else ''}; "
          "license Apache-2.0 everywhere")
    return 0


if __name__ == "__main__":
    sys.exit(main())
