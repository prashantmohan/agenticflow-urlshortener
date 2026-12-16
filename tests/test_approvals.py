import pytest

from agentflow.approvals import (
    AlreadyDecided,
    ApprovalService,
    InvalidDecision,
    UnknownApproval,
    find_request,
)


def service(tmp_path, run_id="run-a"):
    d = tmp_path / run_id
    d.mkdir(parents=True, exist_ok=True)
    return ApprovalService(d)


def make(svc, **kw):
    args = dict(stage="spec_gate", reason="ambiguity", summary="2 questions")
    args.update(kw)
    return svc.create(**args)


def test_create_and_pending(tmp_path):
    svc = service(tmp_path)
    req = make(svc)
    assert req.id == "run-a-apr-0001"
    assert [r.id for r in svc.pending()] == [req.id]


def test_ids_increment(tmp_path):
    svc = service(tmp_path)
    assert make(svc).id.endswith("0001")
    assert make(svc).id.endswith("0002")


def test_decide_removes_from_pending_and_is_readable(tmp_path):
    svc = service(tmp_path)
    req = make(svc)
    assert svc.get_decision(req.id) is None
    svc.decide(req.id, "approve", comment="use 302", decided_by="alice")
    assert svc.pending() == []
    d = svc.get_decision(req.id)
    assert (d.decision, d.comment) == ("approve", "use 302")
    assert (d.decided_by, d.automatic) == ("alice", False)


def test_first_decision_wins(tmp_path):
    svc = service(tmp_path)
    req = make(svc)
    svc.decide(req.id, "approve", decided_by="cli")
    with pytest.raises(AlreadyDecided):
        svc.decide(req.id, "reject", decided_by="web")
    assert svc.get_decision(req.id).decision == "approve"  # untouched


def test_unknown_request(tmp_path):
    svc = service(tmp_path)
    with pytest.raises(UnknownApproval):
        svc.decide("nope", "approve")
    with pytest.raises(UnknownApproval):
        svc.get("nope")


def test_decision_must_be_one_of_the_offered_options(tmp_path):
    svc = service(tmp_path)
    req = make(svc)
    with pytest.raises(InvalidDecision):
        svc.decide(req.id, "maybe")  # type: ignore[arg-type]
    assert svc.get_decision(req.id) is None  # a rejected decision leaves no file


def test_requests_and_decisions_are_audited(tmp_path):
    svc = service(tmp_path)
    req = make(svc)
    svc.decide(req.id, "reject", comment="no", decided_by="bob")
    events = svc.audit.read()
    assert [e["event"] for e in events] == ["approval_requested", "approval_decision"]
    assert events[1]["decision"] == "reject" and events[1]["decided_by"] == "bob"


def test_automatic_decisions_are_logged_as_automatic(tmp_path):
    svc = service(tmp_path)
    d = svc.record_automatic(stage="executing", reason="risky_change", summary="x")
    assert d.automatic and d.decided_by == "policy"
    last = svc.audit.read()[-1]
    assert last["event"] == "approval_decision" and last["automatic"] is True
    assert svc.pending() == []


def test_find_request_across_runs(tmp_path):
    a = service(tmp_path, "run-a")
    b = service(tmp_path, "run-b")
    make(a)
    rb = make(b)
    found = find_request(tmp_path, rb.id)
    assert found.run_id == "run-b"
    with pytest.raises(UnknownApproval):
        find_request(tmp_path, "run-z-apr-0001")
