#!/usr/bin/env python3
"""Self-test. Runs offline, needs no server.

A signature is only worth something if two independent parties serialize the same
record to the same bytes, so the canonicalizer is checked against the RFC 8785
test vectors rather than against itself.

Source is deliberately pure ASCII: every non-ASCII and control character in the
test vectors is written as an escape sequence, so the file survives any editor.

    python scripts/selftest.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.canonical import canonicalize  # noqa: E402
from app.policy import evaluate, load_policies  # noqa: E402
from app.signing import sign_record, verify_record  # noqa: E402

GREEN, RED, RESET = "\033[32m", "\033[31m", "\033[0m"

failures = 0


def check(name: str, got, want) -> None:
    global failures
    if got == want:
        print(f"  {GREEN}pass{RESET}  {name}")
    else:
        failures += 1
        print(f"  {RED}FAIL{RESET}  {name}")
        print(f"          got  {got!r}")
        print(f"          want {want!r}")


def test_canonicalization() -> None:
    print("RFC 8785 canonicalization")

    # Section 3.2.3, Figure 5/6: number formatting and minimal string escaping.
    # The string value is: EURO SIGN, '$', U+000F, LF, A, ', B, '"', '\', '\', '"', '/'
    check(
        "numbers and string escapes",
        canonicalize(
            {
                "numbers": [333333333.33333329, 1e30, 4.50, 2e-3, 0.000000000000000000000000001],
                "string": "\u20ac$\u000f\nA'B\"\\\\\"/",
                "literals": [None, True, False],
            }
        ),
        '{"literals":[null,true,false],'
        '"numbers":[333333333.3333333,1e+30,4.5,0.002,1e-27],'
        '"string":"\u20ac$\\u000f\\nA\'B\\"\\\\\\\\\\"/"}',
    )

    # Section 3.2.3, Figure 7/8: keys sort by UTF-16 code unit, not code point.
    # U+1F600 is the discriminator -- encoded as the surrogate pair D83D DE00 it
    # sorts before U+FB33, which a naive code-point sort gets backwards.
    check(
        "key order by UTF-16 code unit",
        canonicalize(
            {
                "\u20ac": "Euro Sign",
                "\r": "Carriage Return",
                "\ufb33": "Hebrew Letter Dalet With Dagesh",
                "1": "One",
                "\U0001f600": "Emoji: Grinning Face",
                "\u0080": "Control",
                "\u00f6": "Latin Small Letter O With Diaeresis",
            }
        ),
        '{"\\r":"Carriage Return","1":"One","\u0080":"Control",'
        '"\u00f6":"Latin Small Letter O With Diaeresis","\u20ac":"Euro Sign",'
        '"\U0001f600":"Emoji: Grinning Face","\ufb33":"Hebrew Letter Dalet With Dagesh"}',
    )

    # The bytes that get signed must not depend on how the dict was built.
    check(
        "input key order is irrelevant",
        canonicalize({"b": 1, "a": {"z": [1, 2], "y": None}}),
        canonicalize({"a": {"y": None, "z": [1, 2]}, "b": 1}),
    )


def test_policy() -> None:
    print("\nPolicy evaluation")
    policies = load_policies()

    def matched(action_type: str, **params):
        policy = evaluate(policies, {"type": action_type, "summary": "", "params": params})
        return policy.policy_id if policy else None

    check(
        "$250,000 subscription needs approval",
        matched("investor.subscription.execute", amount_usd=250000),
        "pol-subscription-100k",
    )
    check(
        "$100,000 sits on the threshold",
        matched("investor.subscription.execute", amount_usd=100000),
        "pol-subscription-100k",
    )
    check(
        "$99,999 falls below it",
        matched("investor.subscription.execute", amount_usd=99999),
        None,
    )
    check("any wire matches", matched("funds.wire.initiate", amount_usd=1), "pol-wire-any")
    check("kyc override matches", matched("investor.kyc.override"), "pol-kyc-override-cco")
    check("unknown action type matches nothing", matched("something.unlisted"), None)
    check("missing field does not match", matched("investor.subscription.execute"), None)


def test_signing() -> None:
    print("\nSigning and tamper detection")
    record = sign_record(
        {
            "audit_record_id": "aud_selftest",
            "decision": "approved",
            "action": {"type": "investor.subscription.execute", "params": {"amount_usd": 250000}},
            "decided_by": {"user_id": "usr_maya", "name": "Maya Ortiz", "role": "compliance_officer"},
            "prev_record_sha256": None,
        }
    )
    check("as issued, verifies", verify_record(record).ok, True)

    check(
        "altered amount is caught",
        verify_record(
            {**record, "action": {"type": "investor.subscription.execute", "params": {"amount_usd": 25000000}}}
        ).ok,
        False,
    )
    check(
        "reassigned approver is caught",
        verify_record(
            {**record, "decided_by": {"user_id": "usr_maya", "name": "Someone Else", "role": "compliance_officer"}}
        ).ok,
        False,
    )
    check(
        "rewritten chain pointer is caught",
        verify_record({**record, "prev_record_sha256": "00" * 32}).ok,
        False,
    )
    check("unsigned record does not verify", verify_record({"a": 1}).ok, False)


def main() -> int:
    test_canonicalization()
    test_policy()
    test_signing()
    print()
    if failures:
        print(f"{RED}{failures} check(s) failed.{RESET}")
        return 1
    print(f"{GREEN}All checks passed.{RESET}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
