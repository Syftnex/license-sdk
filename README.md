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
