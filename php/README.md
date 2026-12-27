# syftnex/sle

[![Packagist version](https://img.shields.io/packagist/v/syftnex/sle.svg)](https://packagist.org/packages/syftnex/sle)
[![PHP version](https://img.shields.io/packagist/dependency-v/syftnex/sle/php.svg)](https://packagist.org/packages/syftnex/sle)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](https://github.com/Syftnex/license-sdk/blob/main/LICENSE)

PHP client for the Syftnex License Engine. Requires PHP 8.1 or later
with ext-sodium and ext-json.

## Installation

```bash
composer require syftnex/sle
```

## Usage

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

$limit = $client->getLimit('active_users');
$client->sync();
$client->reportUsage('active_users', 45, '2026-12-27');
$client->canUpdate('1.3.0', releaseDate: $releaseDate);
$client->deactivate();
```

For cloud deployments, request a tenant-scoped context using a tenant
ID your server has already verified:

```php
$ctx = $client->forTenant($tenantId, $productCredential);
$ctx->hasFeature('reports');
```

Feature and limit checks return a decision with a stable `reason`
code. Failures throw `SleException` with an `errorCode` and a
`recovery()` message suitable for showing to an operator. See the
[wire format](https://github.com/Syftnex/license-sdk/blob/main/WIRE_FORMAT.md)
for the grant structure, endpoints and error codes, and the
[repository README](https://github.com/Syftnex/license-sdk#readme) for
offline, grace-period and upgrade behaviour.

## License

Apache License 2.0. See
[LICENSE](https://github.com/Syftnex/license-sdk/blob/main/LICENSE).
