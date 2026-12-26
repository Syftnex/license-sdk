<?php

declare(strict_types=1);

/** Plain test runner (no PHPUnit dependency): php tests/run.php */

require __DIR__ . '/../src/SleException.php';
require __DIR__ . '/../src/Grant.php';
require __DIR__ . '/../src/Client.php';
require __DIR__ . '/../src/LicenseContext.php';

use Syftnex\Sle\Client;
use Syftnex\Sle\Grant;
use Syftnex\Sle\SleException;

$failures = 0;
function check(string $name, bool $condition): void
{
    global $failures;
    echo ($condition ? "ok   " : "FAIL ") . $name . "\n";
    if (!$condition) {
        $failures++;
    }
}

$example = json_decode(file_get_contents(__DIR__ . '/../../examples/grant.example.json'));
$publicKeys = (array) $example->public_keys;
$signed = (array) $example->signed_grant;
$now = new DateTimeImmutable('2026-12-27T12:00:00Z');

// Shared example grant verifies identically in both SDKs.
$grant = Grant::verify($signed, $publicKeys, now: $now);
check('example grant verifies', $grant->revision() === 3);
check('has_feature payroll', $grant->hasFeature('payroll', $now)->allowed);
check('unknown feature denied',
    $grant->hasFeature('loans', $now)->reason === SleException::UNKNOWN_FEATURE);
check('limit allowance/unit/policy',
    $grant->getLimit('active_employees')->allowance == 45
    && $grant->getLimit('active_employees')->unit === 'employees');
check('unlimited limit', $grant->getLimit('storage_gb')->unlimited());
check('zero limit', $grant->getLimit('biometric_devices')->allowance == 0);

// Tampering is rejected.
$tampered = $signed;
$tampered['payload'] = clone $signed['payload'];
$tampered['payload']->features = clone $signed['payload']->features;
$tampered['payload']->features->loans = true;
try {
    Grant::verify($tampered, $publicKeys, now: $now);
    check('tampered grant rejected', false);
} catch (SleException $e) {
    check('tampered grant rejected', $e->errorCode === SleException::INVALID_SIGNATURE);
}

// Client flow against a fake transport.
$requests = [];
$transport = function (string $method, string $url, array $headers, ?array $body, float $timeout)
    use (&$requests, $signed) {
    $requests[] = ['url' => $url, 'headers' => $headers, 'body' => $body];
    if (str_ends_with($url, '/licenses/activate')) {
        return [200, [], ['installation_id' => 'inst-1',
            'installation_credential' => 'cred-1', 'grant' => $signed, 'retry' => false]];
    }
    if (str_ends_with($url, '/usage')) {
        return [200, [], ['duplicate' => false]];
    }
    if (str_ends_with($url, '/licenses/deactivate')) {
        return [200, [], ['released' => true]];
    }
    return [404, [], ['code' => 'not_found', 'message' => 'nope']];
};
$client = new Client('https://license.syftnex.com', 'example-product', $publicKeys, [
    'transport' => $transport,
    'clock' => static fn () => new DateTimeImmutable('2026-12-27T12:00:00Z'),
    'sleep' => static fn (float $s) => null,
]);
$result = $client->activate('act-secret', 'inst-1', '1.2.0', 'hr.example.com');
check('activate returns credential', $result->installationCredential === 'cred-1');
check('client has_feature', $client->hasFeature('attendance')->allowed);
check('activate sent idempotency key', isset($requests[0]['headers']['Idempotency-Key']));
$usage = $client->reportUsage('active_employees', 45, '2026-12-27');
check('report_usage accepted', $usage->accepted && !$usage->duplicate);
check('can_update within maintenance', $client->canUpdate('1.3.0')->allowed);
check('can_update channel mismatch',
    $client->canUpdate('1.3.0', channel: 'beta')->reason === SleException::CHANNEL_MISMATCH);
check('deactivate releases', $client->deactivate()->released);
check('grant cleared after deactivate',
    $client->hasFeature('payroll')->reason === SleException::NO_GRANT);


// --- AT-05: canonical float form must match Python json.dumps exactly. ---
check('canonical 45.0/0.5/int',
    Grant::canonicalJson((object) ['allowance' => 45.0, 'quantity' => 0.5, 'n' => 45])
        === '{"allowance":45.0,"n":45,"quantity":0.5}');

// Array conversion round-trip: caller decoded with assoc=true, floats must
// survive verify()'s internal re-encode (45.0 must not degrade to 45).
$assoc = json_decode(json_encode($signed, JSON_PRESERVE_ZERO_FRACTION), true);
check('assoc round-trip keeps float',
    is_float($assoc['payload']['limits']['active_employees']['allowance']));
check('assoc round-trip grant verifies',
    Grant::verify($assoc, $publicKeys, now: $now)->revision() === 3);
$shallow = $signed;
$shallow['payload'] = (array) $signed['payload'];
check('shallow array payload verifies',
    Grant::verify($shallow, $publicKeys, now: $now)->revision() === 3);

// Test-only signer (RFC 8032 seed, same throwaway key as the example grant)
// so state variants can be minted; the SDK itself never signs.
$keypair = sodium_crypto_sign_seed_keypair(hex2bin(
    '9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60'));
check('test seed matches example key',
    bin2hex(sodium_crypto_sign_publickey($keypair))
        === 'd75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a');
$secret = sodium_crypto_sign_secretkey($keypair);
function resign(array $signed, string $secret, callable $mutate): array
{
    $payload = json_decode(json_encode($signed['payload'], JSON_PRESERVE_ZERO_FRACTION));
    $mutate($payload);
    return [
        'algorithm' => 'Ed25519',
        'key_id' => 'sle-test-1',
        'payload' => $payload,
        'signature' => base64_encode(
            sodium_crypto_sign_detached(Grant::canonicalJson($payload), $secret)),
    ];
}

$graceSigned = resign($signed, $secret, function ($p) {
    // Issued during grace; offline_until clamped to the past expires_at,
    // earlier than issued_at (LIC-05/AT-06).
    $p->state = 'grace';
    $p->expires_at = '2026-12-26T12:00:00Z';
    $p->grace_until = '2027-01-10T12:00:00Z';
    $p->offline_until = '2026-12-26T12:00:00Z';
});
$grace = Grant::verify($graceSigned, $publicKeys, now: $now);
check('grace grant not rejected as offline-expired',
    $grace->stateAt($now) === SleException::GRACE_PERIOD
    && $grace->hasFeature('payroll', $now)->allowed
    && $grace->hasFeature('payroll', $now)->reason === SleException::GRACE_PERIOD);
check('grace limit usable with reason',
    $grace->getLimit('active_employees', $now)->allowance == 45
    && $grace->getLimit('active_employees', $now)->reason === SleException::GRACE_PERIOD);

$genuineOffline = Grant::verify(resign($signed, $secret, function ($p) {
    // Offline deadline genuinely inside the grace window, already passed.
    $p->state = 'grace';
    $p->issued_at = '2026-12-17T12:00:00Z';
    $p->expires_at = '2026-12-26T12:00:00Z';
    $p->grace_until = '2027-01-10T12:00:00Z';
    $p->offline_until = '2026-12-27T00:00:00Z';
}), $publicKeys, now: $now);
check('grace past genuine offline deadline denied',
    $genuineOffline->hasFeature('payroll', $now)->reason
        === SleException::OFFLINE_WINDOW_EXPIRED
    && $genuineOffline->getLimit('active_employees', $now)->allowance == 0
    && $genuineOffline->getLimit('active_employees', $now)->reason
        === SleException::OFFLINE_WINDOW_EXPIRED);

$expiredSigned = resign($signed, $secret, function ($p) {
    $p->state = 'expired';
    $p->expires_at = '2026-12-07T12:00:00Z';
    $p->grace_until = '2026-12-22T12:00:00Z';
    $p->offline_until = '2027-01-03T12:00:00Z';
});
$expired = Grant::verify($expiredSigned, $publicKeys, now: $now);
check('expired distinct from offline-expired',
    $expired->hasFeature('payroll', $now)->reason === SleException::LICENSE_EXPIRED
    && $expired->getLimit('active_employees', $now)->allowance == 0
    && $expired->getLimit('active_employees', $now)->reason
        === SleException::LICENSE_EXPIRED
    && !$expired->getLimit('storage_gb', $now)->unlimited());

$perpetualSigned = resign($signed, $secret, function ($p) {
    $p->expires_at = null;
    $p->grace_until = null;
    $p->updates_until = '2026-12-01T12:00:00Z'; // maintenance expired
});

// Client-level grace sync (stale), renewal, expiry, perpetual maintenance.
$mode = 'ok';
$returnGrant = $graceSigned;
$stateTransport = function (string $method, string $url, array $headers, ?array $body, float $timeout)
    use (&$mode, &$returnGrant) {
    if ($mode === 'fail') {
        throw new SleException(SleException::SERVICE_UNAVAILABLE, 'down', retryable: true);
    }
    if (str_ends_with($url, '/licenses/activate')) {
        return [200, [], ['installation_id' => 'inst-1',
            'installation_credential' => 'cred-1', 'grant' => $returnGrant,
            'retry' => false]];
    }
    return [200, [], ['grant' => $returnGrant]];
};
$mkClient = fn (callable $t, array $extra = []) => new Client(
    'https://license.syftnex.com', 'example-product', $publicKeys, $extra + [
        'transport' => $t,
        'clock' => static fn () => new DateTimeImmutable('2026-12-27T12:00:00Z'),
        'sleep' => static fn (float $s) => null,
    ]);

$graceClient = $mkClient($stateTransport);
$graceClient->activate('act-secret', 'inst-1');
check('client grace feature/limit',
    $graceClient->hasFeature('payroll')->reason === SleException::GRACE_PERIOD
    && $graceClient->getLimit('active_employees')->allowance == 45);
$mode = 'fail';
$stale = $graceClient->sync();
check('failed sync keeps usable grace grant',
    $stale->stale && $graceClient->hasFeature('payroll')->allowed);
$mode = 'ok';
$returnGrant = resign($signed, $secret, function ($p) {
    $p->revision = 4; // renewed back to active
});
check('renewal sync replaces grace',
    $graceClient->sync()->changed
    && $graceClient->hasFeature('payroll')->reason === SleException::OK);

$returnGrant = $expiredSigned;
$expiredClient = $mkClient($stateTransport);
$expiredClient->activate('act-secret', 'inst-1');
$mode = 'fail';
try {
    $expiredClient->sync();
    check('expired grant not revived by failed sync', false);
} catch (SleException $e) {
    check('expired grant not revived by failed sync', true);
}
check('expired client feature/limit reasons',
    $expiredClient->hasFeature('payroll')->reason === SleException::LICENSE_EXPIRED
    && $expiredClient->getLimit('active_employees')->allowance == 0);
$mode = 'ok';

$returnGrant = $perpetualSigned;
$perpetualClient = $mkClient($stateTransport);
$perpetualClient->activate('act-secret', 'inst-1');
check('perpetual runtime ok, maintenance expired',
    $perpetualClient->hasFeature('payroll')->allowed
    && $perpetualClient->getLimit('active_employees')->allowance == 45
    && $perpetualClient->canUpdate('2.0.0')->reason
        === SleException::MAINTENANCE_EXPIRED);

// Cached grant after restart: 45.0 must survive on disk (AT-05).
$cachePath = sys_get_temp_dir() . '/sle-test-state-' . getmypid() . '.json';
$returnGrant = $signed;
$cacheClient = $mkClient($stateTransport, ['cachePath' => $cachePath]);
$cacheClient->activate('act-secret', 'inst-1');
check('cache file preserves 45.0',
    str_contains((string) file_get_contents($cachePath), '"allowance":45.0'));
$restored = $mkClient($stateTransport, ['cachePath' => $cachePath]);
check('cached grant verifies after restart',
    $restored->hasFeature('payroll')->allowed
    && $restored->getLimit('active_employees')->allowance == 45
    && $restored->credential() === 'cred-1');
unlink($cachePath);

// Activate retry with the same binding consumes no seat (LIC-02).
$seats = [];
$seen = [];
$seatTransport = function (string $method, string $url, array $headers, ?array $body, float $timeout)
    use (&$seats, &$seen, $signed) {
    $seen[] = ['headers' => $headers, 'body' => $body];
    $binding = $body['instance_uuid'];
    if (isset($seats[$binding])) {
        return [200, [], ['installation_id' => $seats[$binding],
            'grant' => $signed, 'retry' => true]]; // no credential re-issued
    }
    $seats[$binding] = 'inst-1';
    return [200, [], ['installation_id' => 'inst-1',
        'installation_credential' => 'cred-1', 'grant' => $signed,
        'retry' => false]];
};
$seatClient = $mkClient($seatTransport);
$first = $seatClient->activate('act-secret', instanceUuid: 'uuid-1');
$retry = $seatClient->activate('act-secret', instanceUuid: 'uuid-1');
check('activate retry consumes no seat',
    count($seats) === 1
    && $retry->installationId === $first->installationId
    && $retry->installationCredential === 'cred-1'
    && $seen[0]['headers']['Idempotency-Key'] === $seen[1]['headers']['Idempotency-Key']);

// Cloud forTenant: success contract, denial, tenant binding mismatch.
$cloudSigned = resign($signed, $secret, function ($p) {
    $p->deployment = 'cloud';
    $p->installation_id = null;
});
$tenantSeen = [];
$tenantTransport = function (string $method, string $url, array $headers, ?array $body, float $timeout)
    use (&$tenantSeen, $cloudSigned) {
    $tenantSeen[] = ['url' => $url, 'headers' => $headers, 'body' => $body];
    return [200, [], ['grant' => $cloudSigned]];
};
$cloudClient = $mkClient($tenantTransport, ['credential' => 'product-cred']);
$context = $cloudClient->forTenant('ten_01JABC');
check('forTenant scopes checks',
    $context->hasFeature('attendance')->allowed
    && $context->getLimit('active_employees')->allowance == 45
    && $cloudClient->grant() === null);
check('forTenant wire contract',
    str_ends_with($tenantSeen[0]['url'], '/licenses/sync')
    && $tenantSeen[0]['body'] === [
        'product_code' => 'example-product', 'tenant_id' => 'ten_01JABC',
        'installation_id' => null, 'current_revision' => null]
    && $tenantSeen[0]['headers']['Authorization'] === 'Bearer product-cred');

$deniedClient = $mkClient(
    static fn () => [403, [], ['code' => 'forbidden',
        'message' => 'tenant not entitled', 'request_id' => 'req-9']],
    ['credential' => 'product-cred']);
try {
    $deniedClient->forTenant('ten_01JABC');
    check('forTenant denied raises forbidden', false);
} catch (SleException $e) {
    check('forTenant denied raises forbidden',
        $e->errorCode === SleException::FORBIDDEN && $e->status === 403
        && $deniedClient->grant() === null
        && $deniedClient->hasFeature('payroll')->reason === SleException::NO_GRANT);
}

$wrongTenantSigned = resign($signed, $secret, function ($p) {
    $p->deployment = 'cloud';
    $p->installation_id = null;
    $p->tenant_id = 'ten_other';
});
$wrongClient = $mkClient(
    static fn () => [200, [], ['grant' => $wrongTenantSigned]],
    ['credential' => 'product-cred']);
try {
    $wrongClient->forTenant('ten_01JABC');
    check('forTenant wrong-tenant grant rejected', false);
} catch (SleException $e) {
    check('forTenant wrong-tenant grant rejected',
        $e->errorCode === SleException::BINDING_MISMATCH);
}

echo $failures === 0 ? "ALL PASS\n" : "{$failures} FAILURES\n";
exit($failures === 0 ? 0 : 1);
