from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import project_core as pc
import project_progress as pp
from check_output_layout import check_project
from test_completed_stage_revalidation import completed, crawl_record


CLI = Path(__file__).with_name("project.py")
PROGRESS = Path("docs/04-工程记录/开发/项目进度.md")


def progress(project, *flags):
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(CLI), "progress", str(project), *flags],
        capture_output=True, encoding="utf-8", check=False,
    )


def test_preview_of_an_unverified_project_offers_a_blank_business_tracker(tmp_path):
    repo = tmp_path / "普通 项目"
    draft = repo / "docs/商务/合作协议书（草稿）.docx"
    draft.parent.mkdir(parents=True)
    draft.write_bytes(b"draft")

    result = progress(repo)

    assert result.returncode == 0, result.stderr
    assert "- **当前阶段** 待核实" in result.stdout
    assert "- **当前状态** 待核实" in result.stdout
    assert "## 业务功能进度" in result.stdout
    assert draft.name not in result.stdout
    assert "文档更新" not in result.stdout
    assert not (repo / PROGRESS).exists()
    assert not (repo / "project.json").exists()


def test_refresh_preserves_current_business_status_in_a_plain_repository(tmp_path):
    target = tmp_path / PROGRESS
    target.parent.mkdir(parents=True)
    target.write_text(
        "# 项目进度\n\n- **当前阶段** 合同签署\n- **当前状态** 财务 & 采购审阅中\n- **合同状态** 待签署\n",
        encoding="utf-8",
    )

    first = progress(tmp_path, "--write")
    assert first.returncode == 0, first.stderr
    before = target.read_bytes()
    assert "- **当前阶段** 合同签署" in before.decode()
    assert "- **当前状态** 财务 &amp; 采购审阅中" in before.decode()
    assert "- **合同状态** 待签署" in before.decode()
    assert "## 业务功能进度" in before.decode()
    updated_at = target.stat().st_mtime_ns
    second = progress(tmp_path, "--write")
    assert second.returncode == 0, second.stderr
    assert target.read_bytes() == before
    assert target.stat().st_mtime_ns == updated_at
    assert not check_project(tmp_path)[0]


def test_refresh_refuses_an_incomplete_summary_without_changing_notes(tmp_path):
    target = tmp_path / PROGRESS
    target.parent.mkdir(parents=True)
    before = b"# Project\n\n<!-- project-progress:begin -->\n\nUser notes\n"
    target.write_bytes(before)

    result = progress(tmp_path, "--write")

    assert result.returncode == 2
    assert "标记" in result.stderr
    assert target.read_bytes() == before


def test_refresh_keeps_the_team_and_feature_delivery_details(tmp_path, monkeypatch):
    state = tmp_path / "state"
    repo = tmp_path / "repo"
    target = repo / PROGRESS
    target.parent.mkdir(parents=True)
    pc._write_json(state / "project.json", {"deliver_root": str(repo)})
    row = "| 门店结账 | 待确认 | 已核对优惠后的应收金额 | 林悦 | 周敏（验收） | 确认多种优惠能否同时使用 |"
    target.write_text(
        "# 项目进度\n\n- **当前阶段** 实施准备\n- **当前状态** 准备中\n"
        "- **项目负责人** 林悦\n- **客户对接人** 周敏\n\n"
        "## 业务功能进度\n\n"
        "| 业务功能 | 当前状态 | 具体进展 | 负责人 | 协作或验收人 | 待办或确认事项 |\n"
        "|---|---|---|---|---|---|\n" + row + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(pp.ad, "refresh", lambda *args, **kwargs: {
        "status": "active", "current_stage": "implementation", "stages": [],
    })

    pp.project_progress(state, write=True)
    output = pp.project_progress(state)

    assert "**当前阶段** 项目实施" in output
    assert "**项目负责人** 林悦" in output
    assert "**客户对接人** 周敏" in output
    assert row in output
    assert not check_project(repo)[0]


def test_legacy_notes_are_neither_shown_in_preview_nor_lost_on_refresh(tmp_path):
    target = tmp_path / PROGRESS
    target.parent.mkdir(parents=True)
    legacy = (
        "# 项目进度\n\n## 功能开发\n\nFN-001 正在联调\n\n"
        "<!-- project-progress:begin -->\n\nGit 文档更新 abc123\n\n<!-- project-progress:end -->\n"
    ).encode()
    target.write_bytes(legacy)

    preview = progress(tmp_path)
    write = progress(tmp_path, "--write")

    assert preview.returncode == 0, preview.stderr
    assert "FN-001" not in preview.stdout
    assert "abc123" not in preview.stdout
    assert write.returncode == 2
    assert "旧记录" in write.stderr
    assert target.read_bytes() == legacy


def test_same_directory_name_does_not_read_or_update_another_project(tmp_path, monkeypatch):
    repo = tmp_path / "other" / "同名项目"
    repo.mkdir(parents=True)
    out = tmp_path / "out"
    monkeypatch.setenv("LUZ_PROJECT_OUTPUT", str(out))
    state = out / repo.name / "raw"
    pc._write_json(state / "project.json", {"deliver_root": str(tmp_path / "original" / repo.name)})

    result = progress(repo, "--write")

    assert result.returncode == 2
    assert "同名会话" in result.stderr
    assert not (repo / PROGRESS).exists()


def test_displays_current_effective_stage_without_rewriting_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("LUZ_PROJECT_OUTPUT", str(tmp_path / "out"))
    state = completed(tmp_path)
    manifest = state / "project.json"
    before = manifest.read_bytes()
    assert json.loads(before)["current_stage"] == "research"
    crawl_record(state, "requirements").unlink()

    result = progress(state)

    assert result.returncode == 0, result.stderr
    assert "**当前阶段** 需求确认" in result.stdout
    assert "requirements" not in result.stdout
    assert manifest.read_bytes() == before
    assert not (pc.deliver_root(state) / PROGRESS).exists()


@pytest.mark.parametrize(("check", "expected"), [
    ({"status": "pending"}, "待验收"),
    ({"status": "failed"}, "待复验"),
    ({"status": "passed"}, "待验收签字"),
    ({"status": "passed", "signed_by": " ", "signed_at": "2026-11-26"}, "待验收签字"),
    ({"status": "passed", "signed_by": "客户", "signed_at": "2026-11-26"}, "待最终确认"),
])
def test_customer_acceptance_shows_only_current_business_outcome(tmp_path, monkeypatch, check, expected):
    state = tmp_path / "state"
    repo = tmp_path / "repo"
    repo.mkdir()
    pc._write_json(state / "project.json", {"deliver_root": str(repo)})
    pc._write_json(state / "data/acceptance/checklist.json", {"items": [
        {"id": "ACC-001", "feature_id": "FN-001", **check},
    ]})
    pc._write_json(state / "data/ops/checks.json", [{"id": "functional", "status": "failed"}])
    monkeypatch.setattr(pp.ad, "refresh", lambda *args, **kwargs: {
        "name": "门店试点", "status": "active", "current_stage": "handover", "stages": [],
    })

    text = pp.project_progress(state)

    assert "- **当前阶段** 客户验收" in text
    assert f"- **当前状态** {expected}" in text
    for detail in ("FN-001", "ACC-001", "functional", "checks.json", "handover", "Git"):
        assert detail not in text


def test_uses_business_names_and_confirmed_results_for_initial_function_rows(tmp_path, monkeypatch):
    state = tmp_path / "state"
    repo = tmp_path / "repo"
    repo.mkdir()
    pc._write_json(state / "project.json", {"deliver_root": str(repo)})
    pc._write_json(state / "data/client/features.json", {"features": [
        {"id": "FN-001", "name": "门店结账", "tier": "基础"},
        {"id": "FN-002", "name": "交班核对", "tier": "可选"},
    ]})
    pc._write_json(state / "data/client/intake.json", {"feature_choices": {"FN-002": "不需要"}})
    pc._write_json(state / "data/acceptance/checklist.json", {"items": [
        {"id": "ACC-001", "feature_id": "FN-001", "status": "failed"},
    ]})
    monkeypatch.setattr(pp.ad, "refresh", lambda *args, **kwargs: {
        "status": "active", "current_stage": "handover", "stages": [],
    })

    text = pp.project_progress(state)

    assert "| 门店结账 | 待复验 |" in text
    assert "| 待明确 | 待明确 |" in text
    for unwanted in ("交班核对", "FN-001", "ACC-001", "handover"):
        assert unwanted not in text
