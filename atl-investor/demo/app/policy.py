"""Declarative policy evaluator.

Reads policies.yaml. Top-down, first match wins. No match means no human is
required — that outcome is still written to the audit log, so "nobody approved
this" is a recorded fact rather than an absence of one.
"""

from dataclasses import dataclass
from typing import Any

import yaml

from . import config

SUPPORTED_OPS = {
    ">=": lambda left, right: left >= right,
    ">": lambda left, right: left > right,
    "==": lambda left, right: left == right,
    "<": lambda left, right: left < right,
}


@dataclass(frozen=True)
class Policy:
    policy_id: str
    version: int
    description: str
    action_type: str
    when: dict | None
    role: str
    approvals: int
    timeout_hours: int

    def reference(self) -> dict:
        return {"policy_id": self.policy_id, "version": self.version}


class PolicyError(ValueError):
    """Raised at load time. A malformed policy file must not start the server."""


def _require(mapping: dict, key: str, where: str):
    if key not in mapping:
        raise PolicyError(f"{where}: missing required field {key!r}")
    return mapping[key]


def parse_policies(raw: Any) -> list[Policy]:
    if not isinstance(raw, list):
        raise PolicyError("policy file must contain a list of policies")

    policies: list[Policy] = []
    seen: set[str] = set()
    for index, entry in enumerate(raw):
        where = f"policy #{index + 1}"
        if not isinstance(entry, dict):
            raise PolicyError(f"{where}: expected a mapping")

        policy_id = _require(entry, "policy_id", where)
        if policy_id in seen:
            raise PolicyError(f"{where}: duplicate policy_id {policy_id!r}")
        seen.add(policy_id)

        condition = entry.get("when")
        if condition is not None:
            if not isinstance(condition, dict):
                raise PolicyError(f"{where}: 'when' must be a mapping or null")
            operator = _require(condition, "op", where)
            if operator not in SUPPORTED_OPS:
                raise PolicyError(
                    f"{where}: unsupported op {operator!r}; supported: {', '.join(SUPPORTED_OPS)}"
                )
            _require(condition, "field", where)
            _require(condition, "value", where)

        require_block = _require(entry, "require", where)
        approvals = require_block.get("approvals", 1)
        if approvals != 1:
            raise PolicyError(
                f"{where}: approvals={approvals} — this build decides with a single approver"
            )

        timeout_block = entry.get("timeout") or {}
        then = timeout_block.get("then", "expire")
        if then != "expire":
            raise PolicyError(f"{where}: unsupported timeout action {then!r}; only 'expire' is built")

        policies.append(
            Policy(
                policy_id=policy_id,
                version=int(entry.get("version", 1)),
                description=entry.get("description", ""),
                action_type=_require(entry, "action_type", where),
                when=condition,
                role=_require(require_block, "role", where),
                approvals=1,
                timeout_hours=int(timeout_block.get("after_hours", 24)),
            )
        )
    return policies


def load_policies(path=None) -> list[Policy]:
    path = path or config.POLICY_PATH
    if not path.exists():
        raise PolicyError(f"policy file not found: {path}")
    return parse_policies(yaml.safe_load(path.read_text()))


def resolve_field(action: dict, dotted_path: str):
    """Walk a dotted path into the action object. Missing path -> None."""
    current: Any = action
    for segment in dotted_path.split("."):
        if not isinstance(current, dict) or segment not in current:
            return None
        current = current[segment]
    return current


def matches(policy: Policy, action: dict) -> bool:
    if policy.action_type != action.get("type"):
        return False
    if policy.when is None:
        return True

    actual = resolve_field(action, policy.when["field"])
    if actual is None:
        return False

    expected = policy.when["value"]
    compare = SUPPORTED_OPS[policy.when["op"]]
    try:
        return bool(compare(actual, expected))
    except TypeError:
        # Comparing a string against a number is a policy authoring bug, not a match.
        return False


def evaluate(policies: list[Policy], action: dict) -> Policy | None:
    for policy in policies:
        if matches(policy, action):
            return policy
    return None
