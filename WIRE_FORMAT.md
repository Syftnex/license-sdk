# Wire format

The grant structure, endpoints and error codes shared by the Python
and PHP libraries. `examples/grant.example.json` is a signed example
grant for development and tests.

## Signed grant

```json
{
  "algorithm": "Ed25519",
  "key_id": "sle-2026-01",
  "payload": {
    "license_id": "lic_…", "tenant_id": "ten_…", "product": "example-product",
    "deployment": "self_hosted", "installation_id": "inst_… | null",
    "revision": 3, "state": "active",
    "features": {"reports": true},
    "limits": {"active_users": {"unit": "users", "policy": "hard",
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
  floats keep `.0` — PHP uses `JSON_PRESERVE_ZERO_FRACTION` at every
  `json_encode` site: canonical encoding, array-payload conversion, the
  on-disk grant cache and request bodies, so `45.0` never degrades to `45`).
  Both SDKs reproduce these bytes; allowances must stay in
  plain-decimal range (no scientific-notation magnitudes).
- `state`: `active | trial | grace | expired | suspended | revoked`.
  SDKs also derive expiry/grace/offline state from the dates, so a stale
  grant cannot outlive `offline_until` / `grace_until`. Dates win
  over the `grace`/`expired` label. A grant issued during grace whose
  `offline_until` was clamped to the already-past `expires_at` (offline
  deadline earlier than issue, LIC-05) stays usable until `grace_until`,
  which is then the controlling bound; an offline deadline genuinely inside
  the grace window (after `expires_at`) still requires a sync once it
  passes, as does one on an active/perpetual grant. `has_feature` /
  `get_limit` distinguish these: grace → allowed, reason `grace_period`,
  real allowance; past grace → `license_expired`, allowance `0`; past a
  genuine offline deadline → `offline_window_expired`, allowance `0`.
  Perpetual grants (`expires_at: null`) keep runtime rights when
  `updates_until` passes; only `can_update` reports `maintenance_expired`.
  A failed `sync` returns the stale grant only while it is usable
  (active/trial/grace); it never revives an expired/offline-expired grant.
- `features` is a `{code: true}` map; unknown codes deny new operations.
- `limits[code].policy`: `hard | billable_excess | unlimited`;
  `allowance: null` + `unlimited` is explicit unlimited, `0` is no usage.
- Optional payload fields the SDKs honour if present: `update_channel`
  (`stable|beta|alpha`, default `stable`), `max_eligible_version`,
  `support_until`.
- Key rotation: SDKs hold a versioned trusted set `{key_id: key}`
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
| `for_tenant` (cloud) | `POST /v1/licenses/sync` `{product_code, tenant_id, installation_id: null, current_revision}` with the product service credential as `Authorization: Bearer` (also sent as `X-Installation-Credential`, same value) | `{grant}` (tenant-scoped signed grant, `deployment: "cloud"`, `installation_id: null`) or `{unchanged: true}` on a later sync; denial is `{code, message, request_id}` with 401/403/404 |

Errors are `{code, message, request_id}` with 401/403/404/409/422/429 . SDKs retry only transient failures (network, 429, 5xx) with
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

## Cloud grant contract

`for_tenant` requests a cloud grant scoped to a server-verified tenant
using a product service credential. The request is the `for_tenant` row
above: the
tenant form of `POST /v1/licenses/sync` (distinguished by a non-null
`tenant_id` and `installation_id: null`), product service credential as
Bearer, success `{grant}` / `{unchanged: true}`, denial as the standard
error body. The SDK verifies the returned grant's signature and its
product/tenant binding locally (a grant for another tenant is rejected as
`binding_mismatch`) and keeps it separate from any self-hosted installation
grant on the same client. `current_revision` is the context's current grant
revision, or `null` on the first call.
