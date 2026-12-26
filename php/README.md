# syftnex/sle (PHP SDK)

SLE client for compatible Syftnex CRM deployments. PHP ≥ 8.1 with ext-sodium
(Ed25519 verification) and ext-json. Confirm the CRM runtime before pinning a
package version (SRS §12).

```php
use Syftnex\Sle\Client;

$client = new Client(
    'https://license.syftnex.com', 'crm',
    ['sle-2026-01' => '<base64 Ed25519 public key>'],
    ['cachePath' => '/var/lib/crm/sle-state.json'], // grant + credential, 0600
);

// Self-hosted: once, with the one-time activation secret from the portal.
$client->activate($secret, appVersion: '1.2.0', host: 'crm.example.com',
                  instanceUuid: $persistedUuid);

// Everywhere: gate routes, jobs, exports and integrations.
if ($client->hasFeature('pipelines')->allowed) { /* … */ }
$limit = $client->getLimit('active_seats');   // allowance / unit / policy
$client->sync();                              // e.g. daily + manual action
$client->reportUsage('active_seats', 12, '2026-12-27');
$client->canUpdate('1.3.0', releaseDate: $releaseDate);
$client->deactivate();

// Cloud: tenant context must be server-verified, never a raw browser ID.
$ctx = $client->forTenant($tenantId, $productCredential);
$ctx->hasFeature('pipelines');
```

Snake-case aliases (`has_feature`, `get_limit`, …) match the SRS operation
names. Decisions carry a stable `reason` code; failures throw `SleException`
with `errorCode` and a safe `recovery()` action. See `../WIRE_FORMAT.md`.
Tests: `php tests/run.php`.

License: Apache License 2.0 — see [LICENSE](LICENSE).
