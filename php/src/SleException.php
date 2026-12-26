<?php

declare(strict_types=1);

namespace Syftnex\Sle;

/**
 * SDK failure with a stable machine-readable code (SRS SDK-01 / API-02).
 * The code strings are part of the wire contract shared with the Python SDK;
 * do not rename them.
 */
class SleException extends \RuntimeException
{
    public const OK = 'ok';
    public const GRACE_PERIOD = 'grace_period';
    public const TRIAL = 'trial';
    public const NO_GRANT = 'no_grant';
    public const UNKNOWN_FEATURE = 'unknown_feature';
    public const FEATURE_NOT_INCLUDED = 'feature_not_included';
    public const MISSING_ENTITLEMENT = 'missing_entitlement';
    public const INVALID_SIGNATURE = 'invalid_signature';
    public const UNKNOWN_KEY = 'unknown_key';
    public const BINDING_MISMATCH = 'binding_mismatch';
    public const OLDER_REVISION = 'older_revision';
    public const OFFLINE_WINDOW_EXPIRED = 'offline_window_expired';
    public const LICENSE_EXPIRED = 'license_expired';
    public const LICENSE_SUSPENDED = 'suspended';
    public const LICENSE_REVOKED = 'revoked';
    public const CAPACITY_EXHAUSTED = 'capacity_exhausted';
    public const SERVICE_UNAVAILABLE = 'service_unavailable';
    public const INVALID_REQUEST = 'invalid_request';
    public const UNAUTHORIZED = 'unauthorized';
    public const FORBIDDEN = 'forbidden';
    public const NOT_FOUND = 'not_found';
    public const CONFLICT = 'conflict';
    public const USAGE_CONFLICT = 'usage_conflict';
    public const RATE_LIMITED = 'rate_limited';
    public const MAINTENANCE_EXPIRED = 'maintenance_expired';
    public const CHANNEL_MISMATCH = 'channel_mismatch';
    public const VERSION_NOT_ELIGIBLE = 'version_not_eligible';
    public const PRODUCT_MISMATCH = 'product_mismatch';
    public const PENDING_RELEASE = 'pending_release';

    private const RECOVERY = [
        self::SERVICE_UNAVAILABLE => 'Check connectivity and retry sync; the last verified grant remains usable within its offline window.',
        self::INVALID_SIGNATURE => 'Do not trust this grant. Re-sync from SLE; if it persists, contact Syftnex support.',
        self::UNKNOWN_KEY => 'Update the SDK trusted public-key set, then re-sync.',
        self::OFFLINE_WINDOW_EXPIRED => 'Reconnect to SLE and sync to refresh the grant.',
        self::LICENSE_EXPIRED => 'Renew the license in the Syftnex portal, then sync.',
        self::LICENSE_SUSPENDED => 'Contact Syftnex support; access is suspended.',
        self::LICENSE_REVOKED => 'Contact Syftnex support; this license was revoked.',
        self::MISSING_ENTITLEMENT => 'This plan does not include the requested feature; upgrade in the Syftnex portal.',
        self::CAPACITY_EXHAUSTED => 'Release an existing installation or buy additional installation capacity.',
        self::USAGE_CONFLICT => 'A different value was already recorded for this source ID; reconcile before resubmitting under a new source ID.',
        self::MAINTENANCE_EXPIRED => 'Renew maintenance/update coverage to install newer releases; the installed version keeps running.',
        self::PENDING_RELEASE => 'Deactivation is queued and will complete on the next successful sync.',
    ];

    public function __construct(
        public readonly string $errorCode,
        string $message = '',
        public readonly ?int $status = null,
        public readonly ?string $requestId = null,
        public readonly bool $retryable = false,
    ) {
        parent::__construct($errorCode . ': ' . ($message !== '' ? $message : $errorCode));
    }

    /** Safe recovery action to show an operator (SRS SDK-01). */
    public function recovery(): string
    {
        return self::RECOVERY[$this->errorCode]
            ?? 'Contact Syftnex support with the request ID if shown.';
    }
}

class GrantVerificationException extends SleException
{
}
