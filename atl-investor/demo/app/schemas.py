"""Wire schemas, matching spec.md §1."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AgentInfo(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    agent_id: str
    agent_version: str
    model: str


class ActionInfo(BaseModel):
    type: str
    summary: str
    params: dict[str, Any] = Field(default_factory=dict)


class EvidenceItem(BaseModel):
    type: str
    uri: str
    sha256: str
    note: str | None = None


class CreateApprovalRequest(BaseModel):
    agent: AgentInfo
    action: ActionInfo
    evidence: list[EvidenceItem] = Field(default_factory=list)


class Approver(BaseModel):
    user_id: str
    name: str
    role: str


class DecideRequest(BaseModel):
    decision: Literal["approve", "deny"]
    approver: Approver
    comment: str | None = None
