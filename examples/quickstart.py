"""Minimal self-hosted integration sketch.

Replace the placeholders with your product code, trusted public keys and
the one-time activation secret from the customer portal.
"""

import os
import uuid
from pathlib import Path

from syftnex_sle import SleClient, SleError

STATE_DIR = Path("/var/lib/your-product")
UUID_FILE = STATE_DIR / "instance-uuid"


def persisted_uuid() -> str:
    if UUID_FILE.exists():
        return UUID_FILE.read_text().strip()
    value = str(uuid.uuid4())
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    UUID_FILE.write_text(value)
    return value


def main() -> None:
    client = SleClient(
        "https://license.syftnex.com",
        "your-product-code",
        public_keys={"sle-2026-01": "<base64 Ed25519 public key>"},
        cache_path=str(STATE_DIR / "license-state.json"),
    )
    try:
        if client.grant() is None:
            client.activate(
                os.environ["SLE_ACTIVATION_SECRET"],
                instance_uuid=persisted_uuid(),
                app_version="1.2.0",
                host="app.example.com",
            )
        client.sync()
    except SleError as error:
        print(f"license error {error.code}: {error.recovery}")
        return

    decision = client.has_feature("reports")
    print("reports:", decision.allowed, decision.reason)
    print("active_users limit:", client.get_limit("active_users").allowance)


if __name__ == "__main__":
    main()
