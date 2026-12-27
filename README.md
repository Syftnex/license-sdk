# Syftnex License SDK

[![CI](https://github.com/Syftnex/license-sdk/actions/workflows/ci.yml/badge.svg)](https://github.com/Syftnex/license-sdk/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/syftnex-sle.svg)](https://pypi.org/project/syftnex-sle/)
[![Packagist version](https://img.shields.io/packagist/v/syftnex/sle.svg)](https://packagist.org/packages/syftnex/sle)
[![Python versions](https://img.shields.io/pypi/pyversions/syftnex-sle.svg)](https://pypi.org/project/syftnex-sle/)
[![PHP version](https://img.shields.io/packagist/dependency-v/syftnex/sle/php.svg)](https://packagist.org/packages/syftnex/sle)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

Client libraries for the Syftnex License Engine (SLE), available for
Python and PHP. A product uses an SDK to activate a self-hosted
installation or load a SaaS tenant's license, then checks features and
limits locally against a signed grant.

Both libraries cover the same operations: activation, feature and limit
checks, grant synchronisation, usage reporting, update eligibility and
deactivation. License grants are signed with Ed25519 and verified
locally, so a product can keep working within its offline window when
the license service is unreachable. The SDKs contain public
verification functionality only; signing keys never leave the SLE
server.

| Package | Registry | Directory | Requirements |
| --- | --- | --- | --- |
| `syftnex-sle` | PyPI | [`python/`](python/) | Python 3.10 or later |
| `syftnex/sle` | Packagist | [`php/`](php/) | PHP 8.1 or later, ext-sodium, ext-json |

Both packages share one version number and are released together from
this repository. See [CHANGELOG.md](CHANGELOG.md) for release history.

## Installation

> Registry installation becomes available with the first published
> release (v1.0.3). Until then, install from the
> [latest GitHub release](https://github.com/Syftnex/license-sdk/releases/latest)
> assets, as shown under [Installing from a release](#installing-from-a-release).

Python:

```bash
pip install syftnex-sle
```

The Python package has no required dependencies. Ed25519 verification
uses the `cryptography` package when installed and falls back to a
bundled verifier otherwise:

```bash
pip install "syftnex-sle[crypto]"
```

PHP:

```bash
composer require syftnex/sle
```

### Installing from a release

Download the asset for your language from the
[latest release](https://github.com/Syftnex/license-sdk/releases/latest)
and verify it against `SHA256SUMS.txt`.

```bash
pip install syftnex_sle-1.0.3-py3-none-any.whl
```

For PHP, place `syftnex-sle-php-1.0.3.zip` in a `packages/` directory
and add it as a Composer artifact repository:

```json
{
  "repositories": [{ "type": "artifact", "url": "packages/" }],
  "require": { "syftnex/sle": "1.0.3" }
}
```

Then run `composer update syftnex/sle`.

## Quick start

Python:

```python
from syftnex_sle import SleClient

client = SleClient(
    "https://license.syftnex.com", "your-product-code",
    public_keys={"sle-2026-01": "<base64 Ed25519 public key>"},
    cache_path="/var/lib/your-product/license-state.json",
)

# Self-hosted installations activate once with the one-time secret
# issued in the customer portal.
client.activate(secret, instance_uuid=persisted_uuid, app_version="1.2.0",
                host="app.example.com")

if client.has_feature("reports").allowed:
    ...
```

PHP:

```php
use Syftnex\Sle\Client;

$client = new Client(
    'https://license.syftnex.com', 'your-product-code',
    ['sle-2026-01' => '<base64 Ed25519 public key>'],
    ['cachePath' => '/var/lib/your-product/license-state.json'],
);

// Self-hosted installations activate once with the one-time secret
// issued in the customer portal.
$client->activate($secret, appVersion: '1.2.0', host: 'app.example.com',
                  instanceUuid: $persistedUuid);

if ($client->hasFeature('reports')->allowed) {
    // ...
}
```

Pin the trusted public keys in your product configuration. The cache
path stores the installation credential and the last verified grant;
keep it on storage only the product service can read.

## Self-hosted activation

Activation exchanges the one-time secret from the customer portal for
an installation credential and a signed grant. Persist a stable
instance UUID per installation and reuse it across restarts: retrying
activation for the same binding returns the existing grant and does
not consume another installation seat.

Call `deactivate()` when an installation is retired
or moved. The binding is released once SLE acknowledges; offline, the
release stays pending and the cached grant is kept until it expires.

## SaaS tenant integration

For cloud deployments, request a tenant-scoped context with a tenant
ID your server has already verified — never a workspace ID taken from
the browser — and the product service credential:

```python
ctx = client.for_tenant(tenant_id, credential=product_credential)
if ctx.has_feature("reports").allowed:
    ...
```

```php
$ctx = $client->forTenant($tenantId, $productCredential);
if ($ctx->hasFeature('reports')->allowed) {
    // ...
}
```

The returned grant is verified locally, including its product and
tenant binding, and is kept separate from any self-hosted installation
grant on the same client.

## Feature and limit checks

Checks run locally against the verified grant and return a decision
with a stable `reason` code:

```python
decision = client.has_feature("reports")
if not decision.allowed:
    log(decision.reason)  # e.g. "feature_not_included", "license_expired"

limit = client.get_limit("active_users")
# limit.allowance, limit.policy ("hard", "billable_excess", "unlimited")
```

Unknown feature codes deny new operations. Apply checks to routes,
jobs, exports and integrations, and enforce hard limits inside your
own transaction so concurrent allocations cannot exceed the allowance.

## Usage reporting

Report aggregate metered usage with a unique source ID per report.
Retrying the same report is safe; a conflicting value under the same
source ID is rejected. Send counts only — never names, emails or other
personal data.

```python
client.report_usage("active_users", 45, source_id="2026-12-27")
```

```php
$client->reportUsage('active_users', 45, '2026-12-27');
```

## Synchronisation, offline use and grace

Call `sync()` periodically (cloud grants refresh frequently;
self-hosted installations typically sync daily and on demand). A new
grant replaces the cached one only after its signature and binding
verify, and an older revision is rejected.

When SLE is unreachable, the last verified grant remains usable until
its offline deadline. After the paid term ends, the configured grace
period keeps the product running while renewal is sorted out; feature
decisions then report reason `grace_period`. Past grace, new paid
operations are blocked (`license_expired`) while historical data stays
readable. A failed sync never revives an expired grant, and a sync
failure never extends a license.

## Upgrade eligibility

Maintenance coverage is separate from runtime rights, including for
perpetual licenses. Check before offering or applying an update:

```python
decision = client.can_update("1.3.0", release_date=release_date)
if not decision.allowed:
    log(decision.reason)  # e.g. "maintenance_expired", "channel_mismatch"
```

```php
$decision = $client->canUpdate('1.3.0', releaseDate: $releaseDate);
```

## Error handling

Failures raise `SleError` (Python) or throw `SleException` (PHP), each
with a stable `code` / `errorCode` and a `recovery` message suitable
for showing to an operator. Transient failures (network, rate limit,
server errors) are retried with backoff; permanent failures are not.
The shared error and reason codes are listed in
[WIRE_FORMAT.md](WIRE_FORMAT.md).

## Documentation

- [Python SDK](python/README.md)
- [PHP SDK](php/README.md)
- [Wire format](WIRE_FORMAT.md) — grant structure, endpoints and error
  codes shared by both libraries
- [Publishing](docs/PUBLISHING.md) — release procedure for maintainers
- [Changelog](CHANGELOG.md)

## Tests

```bash
(cd python/tests && python3 -m unittest discover -v)
php php/tests/run.php
python3 scripts/check_versions.py
```

## License

Apache License 2.0. See [LICENSE](LICENSE).
