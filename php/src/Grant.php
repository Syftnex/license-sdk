<?php

declare(strict_types=1);

namespace Syftnex\Sle;

final class FeatureDecision
{
    public function __construct(
        public readonly bool $allowed,
        public readonly string $reason,
        public readonly string $feature = '',
    ) {
    }
}

/** Result of getLimit(). allowance === null with policy "unlimited" is the
 *  explicit unlimited value; 0 means no usage. reason
 *  distinguishes a usable grace/trial allowance from an expired/offline
 *  one (allowance forced to 0 when not usable). */
final class Limit
{
    public function __construct(
        public readonly string $feature,
        public readonly string $unit = '',
        public readonly string $policy = 'hard', // hard|billable_excess|unlimited
        public readonly int|float|null $allowance = 0,
        public readonly int $revision = 0,
        public readonly bool $known = true,
        public readonly string $reason = SleException::OK,
    ) {
    }

    public function unlimited(): bool
    {
        // Allowance is null only for a currently usable unlimited limit;
        // an expired/offline unlimited limit reports allowance 0.
        return $this->allowance === null;
    }
}

final class UpdateDecision
{
    public function __construct(
        public readonly bool $allowed,
        public readonly string $reason,
        public readonly string $version = '',
        public readonly string $channel = 'stable',
    ) {
    }
}

/**
 * A verified signed grant. Payload stays a stdClass so empty
 * objects ({}) are never confused with empty lists ([]) during canonical
 * re-encoding for signature verification.
 */
final class Grant
{
    private const CLOCK_SKEW_SECONDS = 300;

    /** @param array<string,mixed> $signed raw signed-grant structure as received */
    public function __construct(
        public readonly \stdClass $payload,
        public readonly string $keyId = '',
        public readonly array $signed = [],
    ) {
    }

    public function licenseId(): ?string
    {
        return $this->payload->license_id ?? null;
    }

    public function productCode(): ?string
    {
        return $this->payload->product_code ?? $this->payload->product ?? null;
    }

    public function tenantId(): ?string
    {
        return $this->payload->tenant_id ?? null;
    }

    public function deployment(): ?string
    {
        return $this->payload->deployment ?? null;
    }

    public function installationId(): ?string
    {
        return $this->payload->installation_id ?? null;
    }

    public function revision(): int
    {
        return (int) ($this->payload->revision ?? 0);
    }

    public function status(): string
    {
        return (string) ($this->payload->status ?? $this->payload->state ?? 'active');
    }

    /** @return string[] enabled feature codes (backend sends a {code:true} map) */
    public function features(): array
    {
        $raw = $this->payload->features ?? new \stdClass();
        if (is_array($raw)) {
            return array_values($raw);
        }
        $enabled = [];
        foreach (get_object_vars($raw) as $code => $on) {
            if ($on) {
                $enabled[] = $code;
            }
        }
        return $enabled;
    }

    /** @return string[] every feature code the grant knows about */
    public function knownFeatures(): array
    {
        $raw = $this->payload->features ?? new \stdClass();
        return is_array($raw) ? array_values($raw) : array_keys(get_object_vars($raw));
    }

    public function issuedAt(): ?\DateTimeImmutable
    {
        return self::parseTime($this->payload->issued_at ?? null);
    }

    public function expiresAt(): ?\DateTimeImmutable
    {
        return self::parseTime($this->payload->expires_at ?? null);
    }

    public function graceUntil(): ?\DateTimeImmutable
    {
        return self::parseTime($this->payload->grace_until ?? null);
    }

    public function offlineUntil(): ?\DateTimeImmutable
    {
        return self::parseTime($this->payload->offline_until ?? null);
    }

    public function updatesUntil(): ?\DateTimeImmutable
    {
        return self::parseTime($this->payload->updates_until ?? null);
    }

    public static function parseTime(mixed $value): ?\DateTimeImmutable
    {
        if ($value === null || $value === '') {
            return null;
        }
        if ($value instanceof \DateTimeImmutable) {
            return $value;
        }
        return new \DateTimeImmutable((string) $value);
    }

    /**
     * Effective state at $now: active|trial|grace_period|expired|suspended|
     * revoked|offline_window_expired. A failed sync never extends validity.
     *
     * Dates win over the grace/expired label: a grant issued during grace
     * (LIC-05) stays usable until grace_until even when its offline_until
     * was clamped to the already-past expires_at (offline deadline earlier
     * than issue); grace_until is then the controlling bound. An offline
     * deadline genuinely inside the grace window (after expires_at) still
     * requires a sync once it passes, as does one on an active/perpetual
     * grant.
     */
    public function stateAt(\DateTimeImmutable $now): string
    {
        $status = $this->status();
        if ($status === 'suspended' || $status === 'revoked') {
            return $status;
        }
        $expires = $this->expiresAt();
        $offline = $this->offlineUntil();
        if ($expires !== null && $now > $expires) {
            $grace = $this->graceUntil();
            if ($grace === null || $now > $grace) {
                return 'expired';
            }
            if ($offline !== null && $offline > $expires && $now > $offline) {
                return SleException::OFFLINE_WINDOW_EXPIRED;
            }
            return SleException::GRACE_PERIOD;
        }
        if ($status === 'expired') {
            return 'expired';
        }
        if ($offline !== null && $now > $offline) {
            return SleException::OFFLINE_WINDOW_EXPIRED;
        }
        return $status === 'trial' ? SleException::TRIAL : 'active';
    }

    public function usableAt(\DateTimeImmutable $now): bool
    {
        return in_array($this->stateAt($now),
            ['active', SleException::TRIAL, SleException::GRACE_PERIOD], true);
    }

    public function hasFeature(string $feature, \DateTimeImmutable $now): FeatureDecision
    {
        $state = $this->stateAt($now);
        $deny = [
            'suspended' => SleException::LICENSE_SUSPENDED,
            'revoked' => SleException::LICENSE_REVOKED,
            'expired' => SleException::LICENSE_EXPIRED,
            SleException::OFFLINE_WINDOW_EXPIRED => SleException::OFFLINE_WINDOW_EXPIRED,
        ];
        if (isset($deny[$state])) {
            return new FeatureDecision(false, $deny[$state], $feature);
        }
        $limits = $this->payload->limits ?? new \stdClass();
        $known = array_merge($this->knownFeatures(), array_keys(get_object_vars($limits)));
        if (!in_array($feature, $known, true)) {
            // Unknown keys deny new operations.
            return new FeatureDecision(false, SleException::UNKNOWN_FEATURE, $feature);
        }
        if (!in_array($feature, $this->features(), true)) {
            return new FeatureDecision(false, SleException::FEATURE_NOT_INCLUDED, $feature);
        }
        $reason = in_array($state, [SleException::GRACE_PERIOD, SleException::TRIAL], true)
            ? $state : SleException::OK;
        return new FeatureDecision(true, $reason, $feature);
    }

    /**
     * Entitlement limit. With $now (the client always passes its clock) an
     * expired/offline/suspended/revoked grant reports allowance 0 with the
     * denying reason; a grace grant reports its real allowance with reason
     * grace_period.
     */
    public function getLimit(string $feature, ?\DateTimeImmutable $now = null): Limit
    {
        $limits = $this->payload->limits ?? new \stdClass();
        $entry = $limits->{$feature} ?? null;
        if (!is_object($entry)) {
            return new Limit($feature, allowance: 0, revision: $this->revision(), known: false);
        }
        $policy = (string) ($entry->policy ?? 'hard');
        $allowance = $entry->allowance ?? null;
        if ($policy === 'unlimited') {
            $allowance = null;
        }
        $reason = SleException::OK;
        if ($now !== null) {
            $state = $this->stateAt($now);
            if ($state === SleException::GRACE_PERIOD || $state === SleException::TRIAL) {
                $reason = $state;
            } elseif ($state !== 'active') {
                $reason = match ($state) {
                    'expired' => SleException::LICENSE_EXPIRED,
                    'suspended' => SleException::LICENSE_SUSPENDED,
                    'revoked' => SleException::LICENSE_REVOKED,
                    default => $state,
                };
                $allowance = 0;
            }
        }
        return new Limit(
            $feature,
            unit: (string) ($entry->unit ?? ''),
            policy: $policy,
            allowance: $allowance === null ? null : $allowance + 0,
            revision: $this->revision(),
            known: true,
            reason: $reason,
        );
    }

    /**
     * Canonical JSON identical to the SLE backend / Python SDK:
     * json.dumps(payload, sort_keys=True, separators=(",", ":")) — sorted
     * keys, no whitespace, ASCII-escaped strings, unescaped slashes.
     */
    public static function canonicalJson(mixed $value): string
    {
        if ($value instanceof \stdClass) {
            $vars = get_object_vars($value);
            ksort($vars, SORT_STRING);
            $parts = [];
            foreach ($vars as $key => $item) {
                $parts[] = self::canonicalJson((string) $key) . ':' . self::canonicalJson($item);
            }
            return '{' . implode(',', $parts) . '}';
        }
        if (is_array($value)) {
            if ($value !== [] && !array_is_list($value)) {
                return self::canonicalJson((object) $value);
            }
            return '[' . implode(',', array_map(
                static fn ($item) => self::canonicalJson($item), $value)) . ']';
        }
        // Scalars: JSON_UNESCAPED_SLASHES only; unicode stays \uXXXX-escaped,
        // matching Python ensure_ascii. JSON_PRESERVE_ZERO_FRACTION keeps
        // 45.0 as "45.0" like Python json.dumps; without it PHP writes 45
        // and signature verification of a shared grant fails (AT-05).
        $encoded = json_encode($value,
            JSON_UNESCAPED_SLASHES | JSON_PRESERVE_ZERO_FRACTION);
        if ($encoded === false) {
            throw new GrantVerificationException(
                SleException::INVALID_SIGNATURE, 'grant payload is not encodable');
        }
        return $encoded;
    }

    public static function b64Decode(string $text): string
    {
        $decoded = base64_decode(strtr($text, '-_', '+/'), true);
        if ($decoded === false) {
            throw new GrantVerificationException(
                SleException::INVALID_SIGNATURE, 'malformed base64 in grant');
        }
        return $decoded;
    }

    /** Accept raw 32 bytes, base64/base64url/hex of the raw key, or PEM SPKI. */
    public static function parsePublicKey(string $key): string
    {
        $text = trim($key);
        if (str_contains($text, 'BEGIN PUBLIC KEY')) {
            $body = preg_replace('/-----[^-]+-----|\s+/', '', $text);
            $der = base64_decode((string) $body, true);
            if ($der === false || strlen($der) < 32) {
                throw new GrantVerificationException(
                    SleException::INVALID_SIGNATURE, 'malformed PEM public key');
            }
            return substr($der, -32); // Ed25519 SPKI ends with the raw key
        }
        if (strlen($text) === 64 && ctype_xdigit($text)) {
            return (string) hex2bin($text);
        }
        if (strlen($text) === 32 && !preg_match('/^[A-Za-z0-9+\/_-]+={0,2}$/', $text)) {
            return $text; // raw bytes
        }
        $raw = self::b64Decode($text);
        if (strlen($raw) !== 32) {
            throw new GrantVerificationException(
                SleException::INVALID_SIGNATURE, 'Ed25519 public key must be 32 bytes');
        }
        return $raw;
    }

    /**
     * Verify signature, structure and binding of a signed grant.
     *
     * @param array<string,mixed> $signed decoded signed grant (objects preserved)
     * @param array<string,string> $publicKeys versioned trusted key set {key_id: key};
     *        keeping the previous key in the set is what makes rotation across
     *        an offline interval work.
     */
    public static function verify(
        array $signed,
        array $publicKeys,
        ?string $expectedProduct = null,
        ?string $expectedTenant = null,
        ?string $expectedInstallation = null,
        ?string $expectedDeployment = null,
        ?\DateTimeImmutable $now = null,
    ): Grant {
        $payload = $signed['payload'] ?? $signed['grant'] ?? null;
        if (is_array($payload)) {
            // Array-converted payload (e.g. json_decode(..., true) by the
            // caller): preserve zero fraction so 45.0 does not degrade to
            // int 45 before canonical re-encoding (AT-05).
            $payload = json_decode((string) json_encode(
                $payload, JSON_PRESERVE_ZERO_FRACTION));
        }
        if (!$payload instanceof \stdClass) {
            throw new GrantVerificationException(
                SleException::INVALID_SIGNATURE, 'malformed signed grant');
        }
        $keyId = (string) ($signed['key_id'] ?? $payload->key_id ?? '');
        if (($signed['algorithm'] ?? 'Ed25519') !== 'Ed25519') {
            throw new GrantVerificationException(
                SleException::INVALID_SIGNATURE, 'unsupported grant algorithm');
        }
        if (!isset($publicKeys[$keyId])) {
            throw new GrantVerificationException(
                SleException::UNKNOWN_KEY, "untrusted grant key id: {$keyId}");
        }
        $signature = self::b64Decode((string) ($signed['signature'] ?? ''));
        $publicKey = self::parsePublicKey((string) $publicKeys[$keyId]);
        if (strlen($signature) !== SODIUM_CRYPTO_SIGN_BYTES
            || !sodium_crypto_sign_verify_detached(
                $signature, self::canonicalJson($payload), $publicKey)) {
            throw new GrantVerificationException(
                SleException::INVALID_SIGNATURE, 'grant signature verification failed');
        }

        foreach (['license_id', 'tenant_id', 'deployment', 'revision',
                  'features', 'limits', 'issued_at', 'offline_until'] as $name) {
            if (!isset($payload->{$name})) {
                throw new GrantVerificationException(
                    SleException::INVALID_SIGNATURE, "grant missing field: {$name}");
            }
        }
        if (!isset($payload->product_code) && !isset($payload->product)) {
            throw new GrantVerificationException(
                SleException::INVALID_SIGNATURE, 'grant missing field: product');
        }
        if (!is_int($payload->revision) || $payload->revision < 1) {
            throw new GrantVerificationException(
                SleException::INVALID_SIGNATURE, 'grant revision must be a positive integer');
        }
        try {
            $issued = self::parseTime($payload->issued_at);
            self::parseTime($payload->offline_until);
            foreach (['expires_at', 'grace_until', 'updates_until', 'support_until'] as $name) {
                self::parseTime($payload->{$name} ?? null);
            }
        } catch (\Exception $e) {
            throw new GrantVerificationException(
                SleException::INVALID_SIGNATURE, 'grant has invalid timestamp: ' . $e->getMessage());
        }
        $now ??= new \DateTimeImmutable('now', new \DateTimeZone('UTC'));
        if ($issued !== null
            && $issued->getTimestamp() > $now->getTimestamp() + self::CLOCK_SKEW_SECONDS) {
            throw new GrantVerificationException(
                SleException::INVALID_SIGNATURE, 'grant issued in the future');
        }

        $grant = new Grant($payload, $keyId, $signed);
        $bindings = [
            'product' => [$expectedProduct, $grant->productCode()],
            'tenant' => [$expectedTenant, $grant->tenantId()],
            'installation' => [$expectedInstallation, $grant->installationId()],
            'deployment' => [$expectedDeployment, $grant->deployment()],
        ];
        foreach ($bindings as $label => [$expected, $actual]) {
            if ($expected !== null && (string) $expected !== (string) $actual) {
                throw new GrantVerificationException(
                    SleException::BINDING_MISMATCH, "grant {$label} binding mismatch");
            }
        }
        return $grant;
    }
}
