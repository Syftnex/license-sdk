<?php

declare(strict_types=1);

/**
 * Minimal self-hosted integration sketch.
 *
 * Replace the placeholders with your product code, trusted public keys
 * and the one-time activation secret from the customer portal.
 */

require __DIR__ . '/../vendor/autoload.php';

use Syftnex\Sle\Client;
use Syftnex\Sle\SleException;

$stateDir = '/var/lib/your-product';
$uuidFile = $stateDir . '/instance-uuid';
if (!file_exists($uuidFile)) {
    @mkdir($stateDir, 0700, true);
    file_put_contents($uuidFile, bin2hex(random_bytes(16)));
}
$instanceUuid = trim((string) file_get_contents($uuidFile));

$client = new Client(
    'https://license.syftnex.com',
    'your-product-code',
    ['sle-2026-01' => '<base64 Ed25519 public key>'],
    ['cachePath' => $stateDir . '/license-state.json'],
);

try {
    if ($client->grant() === null) {
        $client->activate(
            (string) getenv('SLE_ACTIVATION_SECRET'),
            appVersion: '1.2.0',
            host: 'app.example.com',
            instanceUuid: $instanceUuid,
        );
    }
    $client->sync();
} catch (SleException $error) {
    echo "license error {$error->errorCode}: {$error->recovery()}\n";
    exit(1);
}

$decision = $client->hasFeature('reports');
echo 'reports: ' . ($decision->allowed ? 'allowed' : 'denied')
    . " ({$decision->reason})\n";
echo 'active_users limit: ' . $client->getLimit('active_users')->allowance . "\n";
