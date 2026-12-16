"""File-based approval service shared by every interface (OR-07).

A request is `approvals/<id>.request.json`. A decision is `approvals/<id>.decision.json`,
created with exclusive-create so the first decision wins.
"""

from __future__ import annotations

from pathlib import Path

from .audit import AuditLog, utcnow_iso
from .schemas import ApprovalDecision, ApprovalRequest, DecisionKind, GateReason


class AlreadyDecided(Exception):
    pass


class UnknownApproval(Exception):
    pass


class InvalidDecision(ValueError):
    pass


class ApprovalService:
    def __init__(self, run_dir: Path | str, audit: AuditLog | None = None):
        self.run_dir = Path(run_dir)
        self.run_id = self.run_dir.name
        self.dir = self.run_dir / "approvals"
        self.audit = audit or AuditLog(self.run_dir / "audit.jsonl")

    def _req_path(self, rid: str) -> Path:
        return self.dir / f"{rid}.request.json"

    def _dec_path(self, rid: str) -> Path:
        return self.dir / f"{rid}.decision.json"

    def create(
        self,
        *,
        stage: str,
        reason: GateReason,
        summary: str,
        artifact_paths: list[str] | None = None,
        task_id: str | None = None,
    ) -> ApprovalRequest:
        self.dir.mkdir(parents=True, exist_ok=True)
        n = len(list(self.dir.glob("*.request.json"))) + 1
        req = ApprovalRequest(
            id=f"{self.run_id}-apr-{n:04d}",
            run_id=self.run_id,
            stage=stage,
            task_id=task_id,
            reason=reason,
            summary=summary,
            artifact_paths=artifact_paths or [],
            created_at=utcnow_iso(),
        )
        self._req_path(req.id).write_text(req.model_dump_json(indent=2), encoding="utf-8")
        self.audit.log(
            "approval_requested", request_id=req.id, stage=stage, reason=reason, summary=summary
        )
        return req

    def get(self, request_id: str) -> ApprovalRequest:
        path = self._req_path(request_id)
        if not path.exists():
            raise UnknownApproval(f"no approval request '{request_id}' in run '{self.run_id}'")
        return ApprovalRequest.model_validate_json(path.read_text(encoding="utf-8"))

    def get_decision(self, request_id: str) -> ApprovalDecision | None:
        path = self._dec_path(request_id)
        if not path.exists():
            return None
        return ApprovalDecision.model_validate_json(path.read_text(encoding="utf-8"))

    def decide(
        self,
        request_id: str,
        decision: DecisionKind,
        *,
        comment: str = "",
        decided_by: str = "cli",
        automatic: bool = False,
    ) -> ApprovalDecision:
        req = self.get(request_id)
        if decision not in req.options:
            raise InvalidDecision(f"'{decision}' is not allowed; choose from {req.options}")
        record = ApprovalDecision(
            request_id=request_id,
            decision=decision,
            comment=comment,
            decided_by=decided_by,
            decided_at=utcnow_iso(),
            automatic=automatic,
        )
        try:
            with self._dec_path(request_id).open("x", encoding="utf-8") as fh:
                fh.write(record.model_dump_json(indent=2))
        except FileExistsError as exc:
            raise AlreadyDecided(f"'{request_id}' already has a decision") from exc
        self.audit.log(
            "approval_decision",
            request_id=request_id,
            reason=req.reason,
            decision=decision,
            decided_by=decided_by,
            automatic=automatic,
            comment=comment,
        )
        return record

    def record_automatic(
        self, *, stage: str, reason: GateReason, summary: str, task_id: str | None = None
    ) -> ApprovalDecision:
        req = self.create(stage=stage, reason=reason, summary=summary, task_id=task_id)
        return self.decide(
            req.id,
            "approve",
            comment="auto-approved by policy",
            decided_by="policy",
            automatic=True,
        )

    def pending(self) -> list[ApprovalRequest]:
        if not self.dir.exists():
            return []
        out = []
        for path in sorted(self.dir.glob("*.request.json")):
            rid = path.name.removesuffix(".request.json")
            if not self._dec_path(rid).exists():
                out.append(ApprovalRequest.model_validate_json(path.read_text(encoding="utf-8")))
        return out


def find_request(runs_dir: Path | str, request_id: str) -> ApprovalService:
    """Locate the run that owns a request id (ids start with the run id)."""
    root = Path(runs_dir)
    if root.exists():
        for run in sorted(root.iterdir()):
            if (run / "approvals" / f"{request_id}.request.json").exists():
                return ApprovalService(run)
    raise UnknownApproval(f"no approval request '{request_id}' under {root}")
