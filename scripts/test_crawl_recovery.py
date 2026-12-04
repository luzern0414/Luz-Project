from pathlib import Path

import pytest

import client_fixture as fx
import flow_steps
import project_core as pc
from project_crawl_gate import stage_record


@pytest.fixture
def recovery_case(tmp_path, monkeypatch):
    root = fx.new_project("旧归档恢复", tmp_path, model="document")
    fx.crawled(root, "research")
    manifest = pc.load_project(root)
    evidence_path = stage_record(root, manifest, "research")
    old_task = tmp_path / "原研究归档"
    manifest["crawl"]["task_root"] = str(old_task)
    manifest["current_stage"] = "research"
    pc._save_manifest(root, manifest)
    pc._write_json(root / "data/changes.json", {"changes": [{
        "id": "CHG-002", "category": "范围", "status": "已确认", "confirmed_by": "用户",
        "reopened": ["requirements"],
    }]})
    monkeypatch.setattr(flow_steps, "internal_errors", lambda *args: [])
    return root, old_task, evidence_path


def test_recovers_missing_binding_from_current_review_without_approving(recovery_case):
    root, old_task, evidence_path = recovery_case
    approval_bytes = (root / "APPROVALS.json").read_bytes()
    evidence_bytes = evidence_path.read_bytes()
    with pytest.raises(pc.ProjectError, match="必须复用"):
        pc._register_evidence(root, "research")

    entry = pc.recover_crawl_binding(root, "CHG-002", "允许")

    crawl = pc.load_project(root)["crawl"]
    assert entry["previous_task"] == str(old_task)
    assert entry["change"] == "CHG-002"
    assert entry["note"] == "允许"
    assert crawl["task_history"] == [entry]
    assert crawl["task_root"] == str(Path(pc._read_json(evidence_path)["task_root"]).resolve())
    assert (root / "APPROVALS.json").read_bytes() == approval_bytes
    assert evidence_path.read_bytes() == evidence_bytes
    pc._register_evidence(root, "research")


@pytest.mark.parametrize("scenario", ["old_exists", "wrong_change", "damaged_evidence", "unready"])
def test_preserves_existing_binding_when_recovery_cannot_be_verified(recovery_case, monkeypatch, scenario):
    root, old_task, evidence_path = recovery_case
    change = "CHG-002"
    if scenario == "old_exists":
        old_task.mkdir()
    elif scenario == "wrong_change":
        change = "CHG-099"
    elif scenario == "damaged_evidence":
        evidence_path.with_suffix(".html").write_text("changed", encoding="utf-8")
    else:
        monkeypatch.setattr(flow_steps, "internal_errors", lambda *args: ["上游尚未完成"])
    before = (root / "project.json").read_bytes()

    with pytest.raises(pc.ProjectError):
        pc.recover_crawl_binding(root, change, "允许")

    assert (root / "project.json").read_bytes() == before
