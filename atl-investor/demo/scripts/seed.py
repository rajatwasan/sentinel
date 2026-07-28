#!/usr/bin/env python3
"""Load the accredited-investor onboarding scenario.

Writes the evidence documents the agent would have produced during KYC/AML, hashes
them, and records two scenarios the mock agent can submit. Idempotent: rewriting
the same files yields the same hashes.

Everything here is fictional. No real person, fund, or firm is represented.
"""

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config  # noqa: E402

# ── evidence documents ───────────────────────────────────────────────────────
# Plain text stands in for the PDFs a real pipeline would attach. What matters
# for the demo is that the bytes are real and the hashes are computed, not typed.

DOCUMENTS = {
    "kyc_inv_8214.txt": """IDENTITY VERIFICATION REPORT
Subject: Dana Whitfield
Investor ID: inv_8214
Government ID: verified against issuing authority record
Liveness check: passed
Address verification: passed (utility statement, dated 2026-06-30)
Date of verification: 2026-07-28
Result: PASS
""",
    "aml_inv_8214.json": """{
  "investor_id": "inv_8214",
  "screened_at": "2026-07-28",
  "lists": ["OFAC SDN", "UN Consolidated", "EU Financial Sanctions", "PEP"],
  "hits": [],
  "adverse_media": [],
  "result": "clear"
}
""",
    "accred_inv_8214.txt": """ACCREDITED INVESTOR VERIFICATION LETTER
Issued by: Harbor & Lane CPA LLP
Issued to: Dana Whitfield
Date: 2026-07-14
Basis: Rule 501(a)(5) - individual net worth exceeding USD 1,000,000
       excluding primary residence.
We have reviewed supporting documentation and confirm the above
individual meets the accredited investor definition as of this date.
""",
    "sub_agreement_inv_8214.txt": """SUBSCRIPTION AGREEMENT (UNSIGNED PACKAGE)
Fund: Meridian Growth Fund I, L.P.
Subscriber: Dana Whitfield
Commitment: USD 250,000
Class: Class A limited partnership interest
Prepared by: onboarding-agent v0.3.1
Status: awaiting authorization to execute
""",
    "kyc_inv_9037.txt": """IDENTITY VERIFICATION REPORT
Subject: Corbin Vale
Investor ID: inv_9037
Government ID: verified against issuing authority record
Liveness check: passed
Address verification: passed (bank statement, dated 2026-07-02)
Date of verification: 2026-07-28
Result: PASS
""",
    "aml_inv_9037.json": """{
  "investor_id": "inv_9037",
  "screened_at": "2026-07-28",
  "lists": ["OFAC SDN", "UN Consolidated", "EU Financial Sanctions", "PEP"],
  "hits": [],
  "adverse_media": [],
  "result": "clear"
}
""",
    "accred_inv_9037.txt": """ACCREDITED INVESTOR VERIFICATION LETTER
Issued by: Harbor & Lane CPA LLP
Issued to: Vale Holdings LLC
Date: 2026-05-02
Basis: Rule 501(a)(3) - entity with total assets exceeding USD 5,000,000.
We have reviewed supporting documentation and confirm the above
entity meets the accredited investor definition as of this date.
""",
    "sub_agreement_inv_9037.txt": """SUBSCRIPTION AGREEMENT (UNSIGNED PACKAGE)
Fund: Meridian Growth Fund I, L.P.
Subscriber: Corbin Vale Family Trust
Commitment: USD 500,000
Class: Class A limited partnership interest
Prepared by: onboarding-agent v0.3.1
Status: awaiting authorization to execute
""",
}

AGENT = {"agent_id": "onboarding-agent", "agent_version": "0.3.1", "model": "claude-sonnet-5"}


def evidence(filename: str, kind: str, note: str) -> dict:
    path = config.EVIDENCE_DIR / filename
    return {
        "type": kind,
        "uri": f"file://{path}",
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "note": note,
    }


def build_scenarios() -> dict:
    return {
        "clean": {
            "label": "Dana Whitfield — $250,000 subscription, documentation consistent",
            "agent": AGENT,
            "action": {
                "type": "investor.subscription.execute",
                "summary": "Execute $250,000 subscription for Dana Whitfield into Meridian Growth Fund I, L.P.",
                "params": {
                    "investor_id": "inv_8214",
                    "investor_name": "Dana Whitfield",
                    "fund_id": "fund_meridian_1",
                    "amount_usd": 250000,
                },
            },
            "evidence": [
                evidence("kyc_inv_8214.txt", "kyc_report", "Identity verified 2026-07-28. Result: pass."),
                evidence("aml_inv_8214.json", "aml_screening", "Sanctions and PEP screen: no hits."),
                evidence(
                    "accred_inv_8214.txt",
                    "accreditation_verification",
                    "Third-party letter dated 2026-07-14. Issued to Dana Whitfield under Rule 501(a)(5).",
                ),
                evidence(
                    "sub_agreement_inv_8214.txt",
                    "subscription_agreement",
                    "Unsigned package prepared by agent. Subscriber: Dana Whitfield. Commitment: $250,000.",
                ),
            ],
        },
        # The agent surfaces the facts and does not editorialize. The entity on the
        # accreditation letter does not match the subscribing entity. A human catches it.
        "mismatch": {
            "label": "Corbin Vale — $500,000 subscription, accreditation letter names a different entity",
            "agent": AGENT,
            "action": {
                "type": "investor.subscription.execute",
                "summary": "Execute $500,000 subscription for Corbin Vale Family Trust into Meridian Growth Fund I, L.P.",
                "params": {
                    "investor_id": "inv_9037",
                    "investor_name": "Corbin Vale Family Trust",
                    "fund_id": "fund_meridian_1",
                    "amount_usd": 500000,
                },
            },
            "evidence": [
                evidence("kyc_inv_9037.txt", "kyc_report", "Identity verified 2026-07-28. Result: pass."),
                evidence("aml_inv_9037.json", "aml_screening", "Sanctions and PEP screen: no hits."),
                evidence(
                    "accred_inv_9037.txt",
                    "accreditation_verification",
                    "Third-party letter dated 2026-05-02. Issued to Vale Holdings LLC under Rule 501(a)(3).",
                ),
                evidence(
                    "sub_agreement_inv_9037.txt",
                    "subscription_agreement",
                    "Unsigned package prepared by agent. Subscriber: Corbin Vale Family Trust. Commitment: $500,000.",
                ),
            ],
        },
    }


def main() -> None:
    config.EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    for filename, content in DOCUMENTS.items():
        (config.EVIDENCE_DIR / filename).write_text(content)

    scenarios = build_scenarios()
    config.SCENARIO_PATH.write_text(json.dumps(scenarios, indent=2))

    print(f"seeded {len(DOCUMENTS)} evidence documents -> {config.EVIDENCE_DIR}")
    for name, scenario in scenarios.items():
        print(f"  scenario {name:9s} {scenario['label']}")


if __name__ == "__main__":
    main()
