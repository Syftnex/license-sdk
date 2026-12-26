<?php

declare(strict_types=1);

namespace Syftnex\Sle;

final class ActivationResult
{
    public function __construct(
        public readonly string $installationId,
        public readonly string $installationCredential,
        public readonly Grant $grant,
    ) {
    }
}

final class SyncResult
{
    public function __construct(
        public readonly ?Grant $grant,
        public readonly bool $changed,
        public readonly bool $stale = false, // last verified grant kept after a failure
        public readonly string $reason = SleException::OK,
    ) {
    }
}

final class UsageResult
{
    public function __construct(
        public readonly string $sourceId,
        public readonly bool $accepted,
        public readonly bool $duplicate = false,
    ) {
    }
}

final class DeactivationResult
{
    public function __construct(
        public readonly bool $released,
        public readonly bool $pending = false,
        public readonly string $reason = SleException::OK,
    ) {
    }
}

/**
 * Syftnex License Engine client:
 * activate, forTenant, hasFeature, getLimit, sync, reportUsage, canUpdate,
 * deactivate (snake_case aliases included for contract parity).
 *
 * Only product backends may use this client. forTenant() takes
 * tenant context the server has already verified, never a raw workspace ID
 * from the browser.
 *
 * Options: credential, installationId, deployment, cachePath, transport
 * (callable(string $method, string $url, array $headers, ?array $body,
 * float $timeout): array{0:int,1:array,2:array}), timeout, maxRetries,
 * clock (callable(): DateTimeImmutable), sleep (callable(float): void).
 */
class Client
{
    private const STATUS_CODES = [
        400 => SleException::INVALID_REQUEST, 401 => SleException::UNAUTHORIZED,
        403 => SleException::FORBIDDEN, 404 => SleException::NOT_FOUND,
        409 => SleException::CONFLICT, 422 => SleException::INVALID_REQUEST,
        429 => SleException::RATE_LIMITED,
    ];
    private const CHANNEL_RANK = ['stable' => 0, 'beta' => 1, 'alpha' => 2];

    private string $baseUrl;
    /** @var array<string,string> */
    private array $publicKeys;
    private ?string $credential;
    private ?string $installationId; // server-issued, from activate
    private ?string $instanceUuid; // client-generated binding
    private ?string $deployment;
    private ?string $cachePath;
    /** @var callable */
    private $transport;
    private float $timeout;
    private int $maxRetries;
    /** @var callable */
    private $clock;
    /** @var callable */
    private $sleep;
    private ?Grant $grant = null;
    private ?string $tenantId = null;
    private bool $pendingDeactivate = false;

    /** @param array<string,string> $publicKeys versioned trusted Ed25519 key set */
    public function __construct(
        string $baseUrl,
        private readonly string $productCode,
        array $publicKeys,
        array $options = [],
    ) {
        $this->baseUrl = rtrim($baseUrl, '/');
        $this->publicKeys = $publicKeys;
        $this->credential = $options['credential'] ?? null;
        $this->installationId = $options['installationId'] ?? null;
        $this->instanceUuid = $options['instanceUuid'] ?? $this->installationId;
        $this->deployment = $options['deployment'] ?? null;
        $this->cachePath = $options['cachePath'] ?? null;
        $this->transport = $options['transport'] ?? self::defaultTransport(...);
        $this->timeout = (float) ($options['timeout'] ?? 10.0);
        $this->maxRetries = max(1, (int) ($options['maxRetries'] ?? 3));
        $this->clock = $options['clock']
            ?? static fn () => new \DateTimeImmutable('now', new \DateTimeZone('UTC'));
        $this->sleep = $options['sleep']
            ?? static fn (float $seconds) => usleep((int) ($seconds * 1_000_000));
        if ($this->cachePath !== null) {
            $this->loadState();
        }
    }

    public function grant(): ?Grant
    {
        return $this->grant;
    }

    public function credential(): ?string
    {
        return $this->credential;
    }

    public function now(): \DateTimeImmutable
    {
        return ($this->clock)();
    }

    // -- state ---------------------------------------------------------------

    private function loadState(): void
    {
        $raw = @file_get_contents((string) $this->cachePath);
        if ($raw === false) {
            return;
        }
        $state = json_decode($raw);
        if (!$state instanceof \stdClass) {
            return;
        }
        $this->credential ??= $state->credential ?? null;
        $this->installationId ??= $state->installation_id ?? null;
        $this->instanceUuid ??= $state->instance_uuid ?? null;
        $this->tenantId = $state->tenant_id ?? null;
        $this->pendingDeactivate = (bool) ($state->pending_deactivate ?? false);
        if (isset($state->signed_grant)) {
            try {
                // Never trust an unverifiable cached grant.
                $this->grant = $this->verify((array) $state->signed_grant, $this->tenantId);
            } catch (SleException) {
                $this->grant = null;
            }
        }
    }

    private function saveState(): void
    {
        if ($this->cachePath === null) {
            return;
        }
        $state = [
            'credential' => $this->credential,
            'installation_id' => $this->installationId,
            'instance_uuid' => $this->instanceUuid,
            'tenant_id' => $this->tenantId,
            'pending_deactivate' => $this->pendingDeactivate,
            'signed_grant' => $this->grant?->signed,
        ];
        $dir = dirname($this->cachePath);
        if (!is_dir($dir)) {
            mkdir($dir, 0700, true);
        }
        $tmp = $this->cachePath . '.tmp-' . getmypid();
        // Preserve zero fraction: the cached signed grant's 45.0 must not
        // degrade to 45 on disk, or it fails verification after a restart
        // and is dropped as untrusted (AT-05).
        file_put_contents($tmp, json_encode($state, JSON_PRESERVE_ZERO_FRACTION));
        chmod($tmp, 0600); // restrict to the product service identity
        rename($tmp, $this->cachePath);
    }

    private function verify(array $signed, ?string $expectedTenant): Grant
    {
        return Grant::verify(
            $signed, $this->publicKeys,
            expectedProduct: $this->productCode,
            expectedTenant: $expectedTenant,
            expectedInstallation: $this->installationId,
            expectedDeployment: $this->deployment,
            now: $this->now(),
        );
    }

    // -- HTTP ------------------------------------------------------------------

    /** @return array{0:int,1:array,2:array} */
    private static function defaultTransport(
        string $method, string $url, array $headers, ?array $body, float $timeout,
    ): array {
        $lines = [];
        foreach ($headers as $name => $value) {
            $lines[] = "{$name}: {$value}";
        }
        $context = stream_context_create(['http' => [
            'method' => $method,
            'header' => implode("\r\n", $lines),
            // Preserve zero fraction so float quantities (45.0) go on the
            // wire as Python's json.dumps writes them.
            'content' => $body === null ? ''
                : json_encode($body, JSON_PRESERVE_ZERO_FRACTION),
            'timeout' => $timeout,
            'ignore_errors' => true,
        ]]);
        $raw = @file_get_contents($url, false, $context);
        if ($raw === false || !isset($http_response_header[0])) {
            throw new SleException(
                SleException::SERVICE_UNAVAILABLE, 'SLE unreachable', retryable: true);
        }
        preg_match('/\s(\d{3})\s/', $http_response_header[0], $m);
        $decoded = json_decode($raw);
        return [(int) ($m[1] ?? 0), [], is_object($decoded) ? (array) $decoded : []];
    }

    private function request(
        string $method, string $path, ?array $body = null,
        ?string $idempotencyKey = null, ?string $credential = null, bool $retry = true,
    ): array {
        $headers = [
            'Content-Type' => 'application/json',
            'Accept' => 'application/json',
            'User-Agent' => 'syftnex-sle-php/1.0',
        ];
        $token = $credential ?? $this->credential;
        if ($token !== null && $token !== '') {
            $headers['Authorization'] = 'Bearer ' . $token;
            $headers['X-Installation-Credential'] = $token;
        }
        if ($idempotencyKey !== null) {
            $headers['Idempotency-Key'] = $idempotencyKey;
        }
        $attempts = $retry ? $this->maxRetries : 1;
        $lastError = null;
        for ($attempt = 0; $attempt < $attempts; $attempt++) {
            $status = null;
            $payload = [];
            try {
                [$status, , $payload] = ($this->transport)(
                    $method, $this->baseUrl . $path, $headers, $body, $this->timeout);
            } catch (SleException $e) {
                $lastError = $e;
            }
            if ($status !== null && $status >= 200 && $status < 300) {
                return $payload;
            }
            $error = $status === null ? $lastError : self::errorFrom($status, $payload);
            $lastError = $error;
            // Never retry permanent failures in a tight loop (SDK-01): only
            // unavailable / throttled / server errors, with backoff + jitter.
            if (!$error->retryable || $attempt === $attempts - 1) {
                throw $error;
            }
            ($this->sleep)(min(30.0, (2 ** $attempt) * 0.5) + mt_rand(0, 250) / 1000);
        }
        throw $lastError;
    }

    private static function errorFrom(int $status, array $payload): SleException
    {
        $detail = isset($payload['error']) && is_object($payload['error'])
            ? (array) $payload['error'] : $payload;
        $code = $detail['code'] ?? self::STATUS_CODES[$status]
            ?? SleException::SERVICE_UNAVAILABLE;
        if ($status >= 500 && !isset($detail['code'])) {
            $code = SleException::SERVICE_UNAVAILABLE;
        }
        $message = $detail['message'] ?? $detail['detail'] ?? "SLE returned HTTP {$status}";
        return new SleException(
            (string) $code,
            is_string($message) ? $message : "SLE returned HTTP {$status}",
            status: $status,
            requestId: isset($detail['request_id']) ? (string) $detail['request_id']
                : (isset($payload['request_id']) ? (string) $payload['request_id'] : null),
            retryable: $status === 429 || $status >= 500,
        );
    }

    private static function signedGrantFrom(array $payload): ?array
    {
        if (isset($payload['payload']) && isset($payload['signature'])) {
            return $payload; // response body is the signed grant itself
        }
        foreach (['signed_grant', 'grant'] as $key) {
            $value = $payload[$key] ?? null;
            if (is_object($value)) {
                $value = (array) $value;
            }
            if (is_array($value) && (isset($value['payload']) || isset($value['grant']))) {
                return $value;
            }
        }
        return null;
    }

    /** Merge SLE's published keys (GET /v1/signing-keys) for rotation. Prefer
     *  pinning keys in product config; fetching trusts TLS to the SLE host. */
    public function refreshPublicKeys(): array
    {
        $payload = $this->request('GET', '/v1/signing-keys', null, credential: '');
        foreach ($payload['keys'] ?? [] as $entry) {
            $entry = is_object($entry) ? (array) $entry : $entry;
            if (($entry['algorithm'] ?? 'Ed25519') === 'Ed25519' && !empty($entry['public_key'])) {
                $this->publicKeys[$entry['key_id']] = $entry['public_key'];
            }
        }
        return $this->publicKeys;
    }

    /** Verify before replacing the local copy; reject older revisions. */
    private function acceptGrant(array $signed, ?string $tenantId): array
    {
        $grant = $this->verify($signed, $tenantId);
        if ($this->grant !== null && $grant->revision() < $this->grant->revision()) {
            throw new SleException(SleException::OLDER_REVISION,
                "grant revision {$grant->revision()} is older than current "
                . "{$this->grant->revision()}; keeping current grant");
        }
        $changed = $this->grant === null
            || $grant->revision() !== $this->grant->revision()
            || $grant->signed !== $this->grant->signed;
        $this->grant = $grant;
        $this->tenantId = $tenantId ?? $grant->tenantId();
        $this->saveState();
        return [$grant, $changed];
    }

    // -- section 12 operations ---------------------------------------------------

    /**
     * Exchange a one-time activation key for a credential + signed grant.
     * Retrying the same key/installation binding sends the same idempotency
     * key, so it consumes no additional seat (LIC-02).
     */
    public function activate(
        string $activationKey, ?string $installationId = null,
        string $appVersion = '', ?string $host = null, ?string $instanceUuid = null,
    ): ActivationResult {
        // $instanceUuid is the client-generated binding (persist it;
        // $installationId is accepted as its alias). A retry of the same
        // secret + binding consumes no seat and SLE does not re-issue the
        // credential, so the stored credential is kept (LIC-02).
        $instanceUuid ??= $installationId ?? $this->instanceUuid ?? self::uuid4();
        $this->instanceUuid = $instanceUuid;
        $idempotency = hash('sha256',
            "sle-activate:{$activationKey}:{$instanceUuid}:{$this->productCode}");
        $payload = $this->request('POST', '/v1/licenses/activate', [
            'activation_secret' => $activationKey,
            'product_code' => $this->productCode,
            'instance_uuid' => $instanceUuid,
            'app_version' => $appVersion,
            'host' => $host,
        ], idempotencyKey: $idempotency, credential: '');
        $signed = self::signedGrantFrom($payload);
        $credential = $payload['installation_credential'] ?? $payload['credential']
            ?? $payload['token'] ?? $this->credential;
        if ($signed === null) {
            throw new SleException(SleException::SERVICE_UNAVAILABLE,
                'activation response missing signed grant');
        }
        if ($credential === null) {
            throw new SleException(SleException::UNAUTHORIZED,
                'activation was a retry and SLE did not re-issue the installation '
                . 'credential; release the installation in the portal and activate '
                . 'with a new secret');
        }
        $this->installationId = (string) ($payload['installation_id'] ?? $this->installationId);
        [$grant] = $this->acceptGrant($signed, null);
        $this->credential = (string) $credential;
        $this->pendingDeactivate = false;
        $this->saveState();
        return new ActivationResult($this->installationId, $this->credential, $grant);
    }

    /**
     * Load the cloud grant for a server-verified tenant; returns a scoped
     * context. Wire contract: POST /v1/licenses/sync with
     * {product_code, tenant_id, installation_id: null, current_revision}
     * and the product service credential ($credential here, else the
     * client's) as Authorization: Bearer. Success is
     * {grant: <signed tenant-scoped grant>} (installation_id: null) or
     * {unchanged: true} on a later sync; denial is an error body
     * {code, message, request_id} (401/403/404) thrown as SleException.
     * The returned grant's tenant/product binding is verified locally.
     */
    public function forTenant(string $tenantId, ?string $credential = null): LicenseContext
    {
        if ($tenantId === '') {
            throw new SleException(SleException::INVALID_REQUEST, 'tenant_id is required');
        }
        $context = new LicenseContext($this, $tenantId, $credential);
        $context->sync();
        return $context;
    }

    public function hasFeature(string $feature): FeatureDecision
    {
        if ($this->grant === null) {
            return new FeatureDecision(false, SleException::NO_GRANT, $feature);
        }
        return $this->grant->hasFeature($feature, $this->now());
    }

    public function getLimit(string $feature): Limit
    {
        if ($this->grant === null) {
            return new Limit($feature, allowance: 0, known: false,
                reason: SleException::NO_GRANT);
        }
        return $this->grant->getLimit($feature, $this->now());
    }

    /** Refresh the grant; on transient failure keep the last verified grant
     *  only within its allowed validity (SDK-01, section 11). */
    public function sync(?string $tenantId = null, ?string $credential = null): SyncResult
    {
        try {
            // Installation sync is credential-only on SLE; a tenant ID selects
            // the cloud product-service form (see WIRE_FORMAT.md).
            $payload = $this->request('POST', '/v1/licenses/sync',
                $tenantId === null ? null : [
                    'product_code' => $this->productCode,
                    'tenant_id' => $tenantId,
                    'installation_id' => null,
                    'current_revision' => $this->grant?->revision(),
                ], credential: $credential);
        } catch (SleException $e) {
            // Stale fallback only while the grant is actually usable
            // (active/trial/grace). Expired or offline-expired grants are
            // not revived by a failed sync; hasFeature/getLimit carry the
            // distinguishing reason.
            if (in_array($e->errorCode,
                    [SleException::SERVICE_UNAVAILABLE, SleException::RATE_LIMITED], true)
                && $this->grant !== null
                && $this->grant->usableAt($this->now())) {
                return new SyncResult($this->grant, false, stale: true, reason: $e->errorCode);
            }
            throw $e;
        }
        $signed = self::signedGrantFrom($payload);
        if ($signed === null) {
            if (!empty($payload['unchanged'])) {
                return new SyncResult($this->grant, false);
            }
            $status = $payload['status'] ?? null;
            if ($status === 'suspended' || $status === 'revoked') {
                throw new SleException(
                    $status === 'suspended'
                        ? SleException::LICENSE_SUSPENDED : SleException::LICENSE_REVOKED,
                    "license is {$status}");
            }
            throw new SleException(SleException::SERVICE_UNAVAILABLE,
                'sync response missing signed grant');
        }
        [$grant, $changed] = $this->acceptGrant($signed, $tenantId ?? $this->tenantId);
        return new SyncResult($grant, $changed);
    }

    /**
     * Send one approved aggregate measurement. Retrying the identical report
     * (same source ID) is safe; a conflicting value under the same ID is
     * flagged as usage_conflict (USE-02).
     */
    public function reportUsage(
        string $meterCode, int|float $quantity, string $sourceId,
        ?string $unit = null, mixed $intervalStart = null, mixed $intervalEnd = null,
        mixed $measuredAt = null, ?string $tenantId = null, ?string $credential = null,
        ?string $licenseId = null,
    ): UsageResult {
        if ($quantity < 0) {
            throw new SleException(SleException::INVALID_REQUEST,
                'usage quantity must not be negative');
        }
        if ($sourceId === '') {
            throw new SleException(SleException::INVALID_REQUEST,
                'source_id is required for usage deduplication');
        }
        $licenseId ??= $this->grant?->licenseId();
        if ($licenseId === null) {
            throw new SleException(SleException::INVALID_REQUEST,
                'license_id is required (activate or sync first)');
        }
        $format = static fn (mixed $v) => Grant::parseTime($v)
            ->setTimezone(new \DateTimeZone('UTC'))->format('Y-m-d\TH:i:s\Z');
        $end = $intervalEnd ?? $measuredAt ?? $this->now();
        $idempotency = hash('sha256',
            "sle-usage:{$this->productCode}:{$meterCode}:{$sourceId}");
        try {
            $payload = $this->request('POST', '/v1/usage', [
                'license_id' => $licenseId,
                'meter_code' => $meterCode,
                'source_ref' => $sourceId,
                'quantity' => (float) $quantity,
                'interval_start' => $format($intervalStart ?? $end),
                'interval_end' => $format($end),
            ], idempotencyKey: $idempotency, credential: $credential);
        } catch (SleException $e) {
            if ($e->status === 409) {
                throw new SleException(SleException::USAGE_CONFLICT, $e->getMessage(),
                    status: 409, requestId: $e->requestId);
            }
            throw $e;
        }
        return new UsageResult($sourceId, true, (bool) ($payload['duplicate'] ?? false));
    }

    /** Maintenance/update eligibility, separate from runtime rights (LIC-06). */
    public function canUpdate(
        ?string $version = null, mixed $releaseDate = null,
        string $channel = 'stable', ?string $productCode = null,
    ): UpdateDecision {
        $version = (string) $version;
        if ($productCode !== null && $productCode !== $this->productCode) {
            return new UpdateDecision(false, SleException::PRODUCT_MISMATCH, $version, $channel);
        }
        if ($this->grant === null) {
            return new UpdateDecision(false, SleException::NO_GRANT, $version, $channel);
        }
        return self::canUpdateFor($this->grant, $version, $releaseDate, $channel, $this->now());
    }

    public static function canUpdateFor(
        Grant $grant, string $version, mixed $releaseDate, string $channel,
        \DateTimeImmutable $now,
    ): UpdateDecision {
        $grantChannel = (string) ($grant->payload->update_channel ?? 'stable');
        if ((self::CHANNEL_RANK[$channel] ?? 99) > (self::CHANNEL_RANK[$grantChannel] ?? 0)) {
            return new UpdateDecision(false, SleException::CHANNEL_MISMATCH, $version, $channel);
        }
        $when = $releaseDate === null ? $now : Grant::parseTime($releaseDate);
        $updatesUntil = $grant->updatesUntil();
        if ($updatesUntil !== null && $when > $updatesUntil) {
            return new UpdateDecision(false, SleException::MAINTENANCE_EXPIRED, $version, $channel);
        }
        $maxVersion = $grant->payload->max_eligible_version ?? null;
        if ($maxVersion !== null && $version !== ''
            && version_compare($version, (string) $maxVersion, '>')) {
            return new UpdateDecision(false, SleException::VERSION_NOT_ELIGIBLE, $version, $channel);
        }
        return new UpdateDecision(true, SleException::OK, $version, $channel);
    }

    /** Release this installation binding. Cached access is cleared only after
     *  SLE acknowledges; offline, the release stays pending. */
    public function deactivate(): DeactivationResult
    {
        $idempotency = hash('sha256', "sle-deactivate:{$this->instanceUuid}");
        try {
            $this->request('POST', '/v1/licenses/deactivate', null,
                idempotencyKey: $idempotency);
        } catch (SleException $e) {
            if (in_array($e->errorCode,
                    [SleException::SERVICE_UNAVAILABLE, SleException::RATE_LIMITED], true)) {
                $this->pendingDeactivate = true;
                $this->saveState();
                return new DeactivationResult(false, pending: true,
                    reason: SleException::PENDING_RELEASE);
            }
            throw $e;
        }
        $this->grant = null;
        $this->credential = null;
        $this->pendingDeactivate = false;
        $this->saveState();
        return new DeactivationResult(true);
    }

    private static function uuid4(): string
    {
        $bytes = random_bytes(16);
        $bytes[6] = chr((ord($bytes[6]) & 0x0f) | 0x40);
        $bytes[8] = chr((ord($bytes[8]) & 0x3f) | 0x80);
        return vsprintf('%s%s-%s-%s-%s-%s%s%s', str_split(bin2hex($bytes), 4));
    }

    // Snake-case aliases matching the Python library.
    public function for_tenant(string $tenantId, ?string $credential = null): LicenseContext
    {
        return $this->forTenant($tenantId, $credential);
    }

    public function has_feature(string $feature): FeatureDecision
    {
        return $this->hasFeature($feature);
    }

    public function get_limit(string $feature): Limit
    {
        return $this->getLimit($feature);
    }

    public function report_usage(string $meterCode, int|float $quantity, string $sourceId, ...$args): UsageResult
    {
        return $this->reportUsage($meterCode, $quantity, $sourceId, ...$args);
    }

    public function can_update(?string $version = null, ...$args): UpdateDecision
    {
        return $this->canUpdate($version, ...$args);
    }

    // Internal accessors for LicenseContext.
    public function productCode(): string
    {
        return $this->productCode;
    }

    public function publicKeys(): array
    {
        return $this->publicKeys;
    }

    public function rawRequest(string $method, string $path, ?array $body, ?string $credential): array
    {
        return $this->request($method, $path, $body, credential: $credential);
    }

    public static function extractSignedGrant(array $payload): ?array
    {
        return self::signedGrantFrom($payload);
    }
}
