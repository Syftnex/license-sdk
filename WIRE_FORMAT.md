# SLE SDK wire format (SRS §12, §15)

One wire format, error vocabulary and example grant set for both SDKs.
`examples/grant.example.json` is the shared example (test key only).

## Signed grant

```json
{
  "algorithm": "Ed25519",
  "key_id": "sle-2026-01",
  "payload": {
    "license_id": "lic_…", "tenant_id": "ten_…", "product": "hr-payroll",
    "deployment": "self_hosted", "installation_id": "inst_… | null",
    "revision": 3, "state": "active",
    "features": {"payroll": true},
    "limits": {"active_employees": {"unit": "employees", "policy": "hard",
               "allowance": 45.0, "ceiling": null, "quantity": 45.0}},
    "issued_at": "…Z", "offline_until": "…Z", "expires_at": "…Z | null",
    "grace_until": "…Z | null", "updates_until": "…Z | null"
  },
  "signature": "<base64 Ed25519 signature>"
}
```

- Signature covers the canonical JSON of `payload` exactly as the backend
  computes it: `json.dumps(payload, sort_keys=True, separators=(",", ":"))`
  (sorted keys, no whitespace, ASCII-escaped strings, unescaped slashes,
  floats keep `.0`). Both SDKs reproduce these bytes; allowances must stay in
  plain-decimal range (no scientific-notation magnitudes).
- `state`: `active | trial | grace | expired | suspended | revoked`.
  SDKs also derive expiry/grace/offline state from the dates, so a stale
  grant cannot outlive `offline_until` / `grace_until` (SRS §11).
- `features` is a `{code: true}` map; unknown codes deny new operations.
- `limits[code].policy`: `hard | billable_excess | unlimited`;
  `allowance: null` + `unlimited` is explicit unlimited, `0` is no usage.
- Optional payload fields the SDKs honour if present: `update_channel`
  (`stable|beta|alpha`, default `stable`), `max_eligible_version`,
  `support_until`.
- Key rotation (SDK-02): SDKs hold a versioned trusted set `{key_id: key}`
  (raw/base64/base64url/hex/PEM). Keep the previous key in the set across the
  offline interval. `refresh_public_keys()` / `refreshPublicKeys()` merges
  `GET /v1/signing-keys`; pinning keys in product config is preferred.

## Endpoints used

| Operation | Request | Success response |
| --- | --- | --- |
| `activate` | `POST /v1/licenses/activate` `{activation_secret, product_code, instance_uuid, host, app_version}` + `Idempotency-Key` | `{installation_id, installation_credential, grant, retry}` — a same-binding retry returns `retry: true` and **no credential**; SDK keeps the stored one |
| `sync` (self-hosted) | `POST /v1/licenses/sync`, header `X-Installation-Credential`, no body | `{state, revision, grant, restricted}` |
| `deactivate` | `POST /v1/licenses/deactivate`, header `X-Installation-Credential` | `{ok, already_released}` (repeat returns the original outcome) |
| `report_usage` | `POST /v1/usage` `{license_id, meter_code, source_ref, quantity, interval_start, interval_end}` + credential header | `201 {id, state, duplicate}`; conflicting value under the same `source_ref` → `409 usage_conflict` |
| `for_tenant` (cloud) | `POST /v1/licenses/sync` `{product_code, tenant_id, current_revision}` with the product service credential | `{grant}` or `{unchanged: true}` — **proposed**: the backend does not expose a cloud tenant-grant endpoint yet (see below) |

Errors are `{code, message, request_id}` with 401/403/404/409/422/429 per
API-02. SDKs retry only transient failures (network, 429, 5xx) with
exponential backoff + jitter, never permanent failures in a tight loop.

## Error / reason codes (stable, shared)

`ok`, `grace_period`, `trial`, `no_grant`, `unknown_feature`,
`feature_not_included`, `missing_entitlement`, `invalid_signature`,
`unknown_key`, `binding_mismatch`, `older_revision`,
`offline_window_expired`, `license_expired`, `suspended`, `revoked`,
`capacity_exhausted`, `service_unavailable`, `invalid_request`,
`unauthorized`, `forbidden`, `not_found`, `conflict`, `usage_conflict`,
`rate_limited`, `maintenance_expired`, `channel_mismatch`,
`version_not_eligible`, `product_mismatch`, `pending_release`.
Server codes not in this list (e.g. `invalid_activation_secret`,
`instance_bound_elsewhere`, `unknown_meter`) pass through unchanged.

## Open backend gap

SRS §12 requires `for_tenant` (cloud grant scoped to a server-verified
tenant) and §15 requires product-service credentials, but the backend
currently only syncs by installation credential. The SDKs implement
`for_tenant` against the proposed tenant form of `POST /v1/licenses/sync`
above; it needs a backend endpoint + product credential before cloud HR can
use it. Everything else matches the implemented backend routes.
