<?php

declare(strict_types=1);

namespace Syftnex\Sle;

/** Tenant-scoped view returned by Client::forTenant(). Its grant is kept
 *  separate from the client's own (self-hosted) binding. */
final class LicenseContext
{
    private ?Grant $grant = null;

    public function __construct(
        private readonly Client $client,
        public readonly string $tenantId,
        private readonly ?string $credential = null,
    ) {
    }

    public function grant(): ?Grant
    {
        return $this->grant;
    }

    public function sync(): SyncResult
    {
        $payload = $this->client->rawRequest('POST', '/v1/licenses/sync', [
            'product_code' => $this->client->productCode(),
            'tenant_id' => $this->tenantId,
            'installation_id' => null,
            'current_revision' => $this->grant?->revision(),
        ], $this->credential);
        $signed = Client::extractSignedGrant($payload);
        if ($signed === null) {
            if (!empty($payload['unchanged']) && $this->grant !== null) {
                return new SyncResult($this->grant, false);
            }
            throw new SleException(SleException::SERVICE_UNAVAILABLE,
                'sync response missing signed grant');
        }
        $grant = Grant::verify(
            $signed, $this->client->publicKeys(),
            expectedProduct: $this->client->productCode(),
            expectedTenant: $this->tenantId,
            now: $this->client->now(),
        );
        if ($this->grant !== null && $grant->revision() < $this->grant->revision()) {
            throw new SleException(SleException::OLDER_REVISION,
                'grant revision went backwards; keeping current grant');
        }
        $changed = $this->grant === null || $grant->revision() !== $this->grant->revision();
        $this->grant = $grant;
        return new SyncResult($grant, $changed);
    }

    public function hasFeature(string $feature): FeatureDecision
    {
        if ($this->grant === null) {
            return new FeatureDecision(false, SleException::NO_GRANT, $feature);
        }
        return $this->grant->hasFeature($feature, $this->client->now());
    }

    public function getLimit(string $feature): Limit
    {
        if ($this->grant === null) {
            return new Limit($feature, allowance: 0, known: false);
        }
        return $this->grant->getLimit($feature);
    }

    public function reportUsage(
        string $meterCode, int|float $quantity, string $sourceId, ...$args,
    ): UsageResult {
        $args['tenantId'] ??= $this->tenantId;
        $args['credential'] ??= $this->credential;
        return $this->client->reportUsage($meterCode, $quantity, $sourceId, ...$args);
    }

    public function canUpdate(?string $version = null, ...$args): UpdateDecision
    {
        if ($this->grant === null) {
            return new UpdateDecision(false, SleException::NO_GRANT, (string) $version);
        }
        if (($args['productCode'] ?? null) !== null
            && $args['productCode'] !== $this->client->productCode()) {
            return new UpdateDecision(
                false, SleException::PRODUCT_MISMATCH, (string) $version);
        }
        return Client::canUpdateFor(
            $this->grant, (string) $version, $args['releaseDate'] ?? null,
            $args['channel'] ?? 'stable', $this->client->now());
    }

    public function deactivate(): DeactivationResult
    {
        throw new SleException(SleException::INVALID_REQUEST,
            'deactivate applies to a self-hosted installation, not a cloud tenant context');
    }
}
