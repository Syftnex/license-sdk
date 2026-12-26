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
$client = new Client('https://license.syftnex.com', 'hr-payroll', $publicKeys, [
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

echo $failures === 0 ? "ALL PASS\n" : "{$failures} FAILURES\n";
exit($failures === 0 ? 0 : 1);
