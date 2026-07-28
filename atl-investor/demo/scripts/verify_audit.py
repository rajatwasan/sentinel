#!/usr/bin/env python3
"""Offline verifier.

Fetches an audit record over the API but verifies it against the public key on
disk — the server does not get to vouch for itself. Recomputes the canonical
serialization, the SHA-256 digest, and checks the Ed25519 signature. With
--chain, walks every record and checks each back-pointer.

    python scripts/verify_audit.py aud_m2x8p4
    python scripts/verify_audit.py --chain
"""

import hashlib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config  # noqa: E402
from app.canonical import canonical_bytes  # noqa: E402
from app.db import connect  # noqa: E402
from app.signing import load_public_key_from_file, verify_record  # noqa: E402

GREEN, RED, DIM, BOLD, RESET = "\033[32m", "\033[31m", "\033[2m", "\033[1m", "\033[0m"


def fetch_record(audit_record_id: str) -> dict:
    request = urllib.request.Request(
        f"{config.API_BASE}/audit-records/{audit_record_id}",
        headers={"Authorization": f"Bearer {config.API_KEY}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{RED}HTTP {error.code}{RESET} {error.read().decode()}")
    except urllib.error.URLError as error:
        raise SystemExit(f"{RED}Cannot reach {config.API_BASE}: {error.reason}{RESET}")


def verify_one(record: dict, public_key, key_id: str) -> bool:
    body = {key: value for key, value in record.items() if key != "signature"}
    digest = hashlib.sha256(canonical_bytes(body)).hexdigest()
    result = verify_record(record, public_key)

    print(f"{BOLD}{record['audit_record_id']}{RESET}  {record['decision']}")
    print(f"  {DIM}public key      {key_id}{RESET}")
    print(f"  {DIM}recomputed hash {digest}{RESET}")
    print(f"  {DIM}claimed hash    {record['signature']['signed_sha256']}{RESET}")
    mark = f"{GREEN}PASS{RESET}" if result.ok else f"{RED}FAIL{RESET}"
    print(f"  {mark}  {result.detail}")
    return result.ok


def verify_chain(public_key, key_id: str) -> bool:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM audit_records ORDER BY seq").fetchall()

    if not rows:
        print("No audit records yet.")
        return True

    print(f"Verifying {len(rows)} record(s) against {key_id}\n")
    all_ok = True
    previous_hash = None

    for row in rows:
        record = json.loads(row["record_json"])
        signature_ok = verify_record(record, public_key).ok
        link_ok = record["prev_record_sha256"] == previous_hash
        all_ok = all_ok and signature_ok and link_ok

        signature_mark = f"{GREEN}sig ok{RESET}" if signature_ok else f"{RED}sig BAD{RESET}"
        link_mark = f"{GREEN}link ok{RESET}" if link_ok else f"{RED}link BROKEN{RESET}"
        print(f"  {record['audit_record_id']}  {record['decision']:<14} {signature_mark}  {link_mark}")
        previous_hash = record["signature"]["signed_sha256"]

    print()
    print(f"{GREEN}Chain intact.{RESET}" if all_ok else f"{RED}Chain compromised.{RESET}")
    return all_ok


def main() -> int:
    if not config.PUBLIC_KEY_PATH.exists():
        raise SystemExit(f"{RED}No public key at {config.PUBLIC_KEY_PATH}{RESET} — start the API first.")
    key_id, public_key = load_public_key_from_file(config.PUBLIC_KEY_PATH)

    args = sys.argv[1:]
    if not args:
        raise SystemExit(__doc__)
    if args[0] == "--chain":
        return 0 if verify_chain(public_key, key_id) else 1
    return 0 if verify_one(fetch_record(args[0]), public_key, key_id) else 1


if __name__ == "__main__":
    raise SystemExit(main())
