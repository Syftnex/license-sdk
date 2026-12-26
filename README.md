# Syftnex License Engine SDKs

Python (`python/`, for HR) and PHP (`php/`, for CRM) packages implementing
the SRS §12 contract: `activate`, `for_tenant`/`forTenant`, `has_feature`,
`get_limit`, `sync`, `report_usage`, `can_update`, `deactivate`, with local
Ed25519 signed-grant verification.

Shared wire format, endpoints and error codes: [WIRE_FORMAT.md](WIRE_FORMAT.md).
Shared example grant: [examples/grant.example.json](examples/grant.example.json)
(test key only — never trust it in production).

Tests: Python `cd python/tests && python3 -m unittest discover -v`
(stdlib only; also runs under pytest). PHP `php php/tests/run.php`
(needs ext-sodium).

## Install

GitHub Packages does not host Python (PyPI) or PHP (Composer) packages —
its registries are npm, RubyGems, Maven, Gradle, NuGet and Docker — so the
SDKs are published as GitHub Release assets on this repository (download with an account that has access, e.g. `gh release download`).

Python (HR):

```bash
pip install "git+https://github.com/Syftnex/syftnex-sle-sdk.git@v1.0.1#subdirectory=python"
# or from the downloaded wheel:
pip install syftnex_sle-1.0.1-py3-none-any.whl
```

PHP (CRM): download `syftnex-sle-php-1.0.1.zip` from the release, then use it
as a Composer artifact repository:

```json
{
  "repositories": [{ "type": "artifact", "url": "packages/" }],
  "require": { "syftnex/sle": "1.0.1" }
}
```

Place the zip in `packages/` and run `composer update syftnex/sle`.

## License

Apache License 2.0 — see [LICENSE](LICENSE).
