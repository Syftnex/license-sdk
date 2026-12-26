# syftnex/sle

PHP client for the Syftnex License Engine. Requires PHP 8.1 or later with
ext-sodium and ext-json.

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

For cloud deployments, request a tenant-scoped context using a tenant ID
your server has already verified:

```php
$ctx = $client->forTenant($tenantId, $productCredential);
$ctx->hasFeature('reports');
```

Feature and limit checks return a decision with a stable `reason` code.
Failures throw `SleException` with an `errorCode` and a `recovery()`
message suitable for showing to an operator. See the
[wire format](../WIRE_FORMAT.md) for the grant structure, endpoints and
error codes.

## License

Apache License 2.0. See [LICENSE](LICENSE).
