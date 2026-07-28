#!/usr/bin/env python3
"""Mock onboarding agent.

It has already run KYC/AML and prepared the subscription package. Regulation
requires a human to authorize before execution, so it submits the action and
blocks. It executes only if a human approves.

    python scripts/mock_agent.py                  # clean package -> expect approval
    python scripts/mock_agent.py --scenario mismatch   # flawed package -> expect denial

Standard library only.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config  # noqa: E402

BOLD, DIM, GREEN, RED, YELLOW, RESET = "\033[1m", "\033[2m", "\033[32m", "\033[31m", "\033[33m", "\033[0m"


def call(method: str, path: str, payload: dict | None = None) -> dict:
    request = urllib.request.Request(
        config.API_BASE + path,
        method=method,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.API_KEY}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        body = error.read().decode()
        raise SystemExit(f"{RED}HTTP {error.code} from {path}{RESET}\n{body}")
    except urllib.error.URLError as error:
        raise SystemExit(
            f"{RED}Cannot reach {config.API_BASE}{RESET}\n"
            f"  {error.reason}\n  Is the API running? Try: docker compose up"
        )


def load_scenario(name: str) -> dict:
    if not config.SCENARIO_PATH.exists():
        raise SystemExit(f"{RED}No scenarios found at {config.SCENARIO_PATH}{RESET}\n  Run: python scripts/seed.py")
    scenarios = json.loads(config.SCENARIO_PATH.read_text())
    if name not in scenarios:
        raise SystemExit(f"{RED}Unknown scenario {name!r}{RESET}\n  Available: {', '.join(scenarios)}")
    return scenarios[name]


def main() -> int:
    parser = argparse.ArgumentParser(description="Submit a proposed action and block on the human decision.")
    parser.add_argument("--scenario", default="clean", help="clean (default) or mismatch")
    parser.add_argument("--poll-seconds", type=float, default=2.0)
    args = parser.parse_args()

    scenario = load_scenario(args.scenario)
    action = scenario["action"]

    print(f"\n{BOLD}onboarding-agent v{scenario['agent']['agent_version']}{RESET}")
    print(f"{DIM}KYC complete. AML screen clear. Subscription package prepared.{RESET}")
    print(f"{DIM}Regulation requires human authorization before execution. Submitting.{RESET}\n")
    print(f"  {action['summary']}")
    print(f"  {DIM}evidence: {', '.join(item['type'] for item in scenario['evidence'])}{RESET}\n")

    created = call(
        "POST",
        "/approval-requests",
        {"agent": scenario["agent"], "action": action, "evidence": scenario["evidence"]},
    )
    request_id = created["id"]

    if created["status"] == "auto_approved":
        print(f"{YELLOW}No policy matched. No human required.{RESET}")
        print(f"  audit record: {created['audit_record_id']}")
        return 0

    print(f"{BOLD}{request_id}{RESET} → {created['status']}")
    print(f"  policy   {created['policy']['policy_id']} v{created['policy']['version']}")
    print(f"  requires {created['required_role']}")
    print(f"  expires  {created['expires_at']}\n")
    print(f"{YELLOW}Blocked on human decision.{RESET} Review at http://localhost:8080/")
    print(f"{DIM}The agent will not execute until someone decides.{RESET}\n")

    waited = 0
    while True:
        current = call("GET", f"/approval-requests/{request_id}")
        status = current["status"]
        if status != "pending":
            break
        print(f"\r  {DIM}waiting… {waited}s{RESET}", end="", flush=True)
        time.sleep(args.poll_seconds)
        waited += int(args.poll_seconds)

    print("\r" + " " * 40 + "\r", end="")
    decision = current.get("decision") or {}
    approver = decision.get("decided_by") or {}

    if status == "approved":
        print(f"{GREEN}{BOLD}APPROVED{RESET} by {approver.get('name')} ({approver.get('role')})")
        if decision.get("comment"):
            print(f"  {DIM}\"{decision['comment']}\"{RESET}")
        print(f"  audit record: {BOLD}{current['audit_record_id']}{RESET}\n")
        print(f"{GREEN}▶ Executing subscription{RESET} — {action['params']['investor_name']}, "
              f"${action['params']['amount_usd']:,} into {action['params']['fund_id']}")
        print(f"{DIM}  (demo: no funds move. This is where the real execution call would go.){RESET}\n")
        return 0

    if status == "denied":
        print(f"{RED}{BOLD}DENIED{RESET} by {approver.get('name')} ({approver.get('role')})")
        print(f"  {DIM}\"{decision.get('comment')}\"{RESET}")
        print(f"  audit record: {BOLD}{current['audit_record_id']}{RESET}\n")
        print(f"{RED}■ Not executing.{RESET} The agent stops here.\n")
        return 1

    print(f"{YELLOW}{BOLD}EXPIRED{RESET} at {current['expires_at']} with no decision.")
    print(f"{YELLOW}■ Not executing.{RESET}\n")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
