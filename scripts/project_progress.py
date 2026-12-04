"""Render project status and business function progress in one Markdown page."""

from __future__ import annotations

import os
import re
from html import escape, unescape
from pathlib import Path
from tempfile import NamedTemporaryFile

import approval_docs as ad
import client_flow as cf
import project_core as pc
from project_paths import ProjectError, ProjectNotFound, deliver_root, resolve_state_root


PROGRESS_PATH = Path("docs/04-工程记录/开发/项目进度.md")
TEMPLATE = Path(__file__).resolve().parents[1] / "templates/04-工程记录/开发/项目进度.md"
BEGIN = "<!-- project-progress:begin -->"
END = "<!-- project-progress:end -->"
FUNCTION_SECTION = "## 业务功能进度"
SUMMARY_FIELDS = ("当前阶段", "当前状态", "合同状态", "项目负责人", "客户对接人")
FIELD = re.compile(r"^- \*\*([^*]+)\*\*\s+(.+)$")

BUSINESS_STAGES = {
    "requirements": ("需求确认", "需求确认中"),
    "scope": ("需求确认", "需求与方案确认中"),
    "research": ("方案准备", "准备中"),
    "proposal": ("方案确认", "方案确认中"),
    "client-intake": ("业务确认", "待确认"),
    "design": ("方案确认", "方案确认中"),
    "demo": ("方案确认", "方案确认中"),
    "architecture": ("实施准备", "准备中"),
    "technical-plan": ("实施准备", "准备中"),
    "baseline": ("实施准备", "准备中"),
    "implementation": ("项目实施", "实施中"),
    "verification": ("交付核验", "核验中"),
    "release": ("上线交付", "待上线"),
    "operations": ("运行交接", "交接中"),
    "handover": ("客户验收", "待验收"),
}


def acceptance_items(state: Path) -> list[dict]:
    relative = "data/acceptance/checklist.json"
    checklist = pc._read_json(state / relative, {"items": []})
    items = checklist.get("items") if isinstance(checklist, dict) else None
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise ProjectError(f"{relative} 的 items 应是对象列表")
    return items


def acceptance_status(items: list[dict]) -> str:
    if not items:
        return "待验收"
    statuses = {str(item.get("status", "pending")) for item in items}
    if "failed" in statuses:
        return "待复验"
    if statuses - {"passed", "waived", "pending"}:
        return "待核实"
    if "pending" in statuses:
        return "验收中" if "passed" in statuses else "待验收"
    if any(
        item.get("status") == "passed"
        and not all(str(item.get(key) or "").strip() for key in ("signed_by", "signed_at"))
        for item in items
    ):
        return "待验收签字"
    return "待最终确认"


def business_status(state: Path) -> tuple[str, str]:
    manifest = ad.refresh(state, save=False)
    project_status = manifest.get("status")
    if project_status == "completed":
        return "项目交付", "已完成"
    current = manifest.get("current_stage")
    stage, status = BUSINESS_STAGES.get(current, ("待核实", "待核实"))
    if project_status == "archived":
        return stage, "已归档"
    stage_status = next(
        (row.get("status") for row in manifest.get("stages", []) if row.get("id") == current),
        None,
    )
    if project_status == "blocked" or stage_status == "blocked":
        return stage, "待处理"
    if current == "handover":
        return stage, acceptance_status(acceptance_items(state))
    return stage, {
        "pending": "待开始",
        "pending-review": "待确认",
        "rejected": "待重新确认",
        "superseded": "待重新确认",
    }.get(stage_status, status)


def initial_function_rows(state: Path, stage: str) -> list[str]:
    spec = pc._read_json(state / "data/client/features.json", {})
    listed = spec.get("features") if isinstance(spec, dict) else None
    if not isinstance(listed, list):
        return []
    features = cf.effective_features(state, {"features": [
        entry for entry in listed if isinstance(entry, dict) and all(entry.get(key) for key in ("id", "name", "tier"))
    ]})
    by_feature: dict[str, list[dict]] = {}
    if stage in {"客户验收", "项目交付"}:
        for item in acceptance_items(state):
            by_feature.setdefault(str(item.get("feature_id")), []).append(item)
    rows = []
    for feature in features:
        items = by_feature.get(str(feature["id"]), [])
        name = escape(" ".join(str(feature["name"]).split())).replace("|", "&#124;")
        status = acceptance_status(items) if items else "待核实"
        passed = sum(item.get("status") == "passed" for item in items)
        failed = sum(item.get("status") == "failed" for item in items)
        if status == "待最终确认":
            status = "验收已签字" if passed else "免验"
        progress = "，".join(text for count, text in (
            (passed, f"已通过 {passed} 项验收"), (failed, f"{failed} 项验收未通过")
        ) if count) or "—"
        rows.append(f"| {name} | {status} | {progress} | 待明确 | 待明确 | — |")
    return rows


def read_fields(text: str) -> tuple[dict[str, str], list[str], bool]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if BEGIN in lines or END in lines:
        if lines.count(BEGIN) != 1 or lines.count(END) != 1 or lines.index(BEGIN) >= lines.index(END):
            raise ProjectError("旧进度页的汇总标记须成对出现且只能有一组")
        # The previous command owned this block. Text outside it can contain authored records.
        lines = lines[:lines.index(BEGIN)] + lines[lines.index(END) + 1:]
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
    table = []
    has_other_records = False
    if FUNCTION_SECTION in lines:
        start = lines.index(FUNCTION_SECTION)
        section = lines[start + 1:]
        table = [line for line in section if line.startswith("|") and line.endswith("|")]
        has_other_records = len(table) != len(section)
        lines = lines[:start]
    fields = {}
    for line in lines:
        match = FIELD.fullmatch(line)
        if match and match[1] in SUMMARY_FIELDS and match[1] not in fields:
            fields[match[1]] = unescape(match[2])
        else:
            has_other_records = True
    return fields, table, has_other_records


def save_progress(target: Path, payload: bytes, before: bytes | None) -> None:
    if payload == before:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(payload)
        if (target.read_bytes() if target.is_file() else None) != before:
            raise ProjectError("项目进度在刷新期间已有修改，请重新运行")
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def project_progress(project: Path, *, write: bool = False) -> str:
    path = project.resolve()
    if not path.is_dir():
        raise ProjectError(f"项目目录不存在: {path}")
    try:
        state = resolve_state_root(path)
    except ProjectNotFound:
        state = None
    repo = deliver_root(state) if state is not None else path
    if not repo.is_dir():
        raise ProjectError(f"项目成果目录不存在: {repo}")
    target = repo / PROGRESS_PATH
    if target.is_symlink() or target.resolve() != target or (target.exists() and not target.is_file()):
        raise ProjectError(f"进度文件须为项目内的普通文件: {target}")

    before = target.read_bytes() if target.is_file() else None
    template = TEMPLATE.read_text(encoding="utf-8-sig")
    source = before.decode("utf-8-sig") if before else template
    fields, table, has_other_records = read_fields(source)
    if write and has_other_records:
        raise ProjectError("进度页含有旧记录，请先保存旧记录，再按业务状态模板整理")
    if state is not None:
        fields["当前阶段"], fields["当前状态"] = business_status(state)

    _, empty_table, _ = read_fields(template)
    if len(table) <= 2 or table == empty_table:
        function_rows = initial_function_rows(state, fields["当前阶段"]) if state is not None else []
        table = empty_table[:2] + function_rows if function_rows else empty_table
    summary = [
        f"- **{label}** {escape(fields.get(label, '待核实'))}"
        for label in SUMMARY_FIELDS if label in fields or label in SUMMARY_FIELDS[:2]
    ]
    text = "\n".join(["# 项目进度", "", *summary, "", FUNCTION_SECTION, "", *table, ""])
    if write:
        encoding = "utf-8-sig" if before and before.startswith(b"\xef\xbb\xbf") else "utf-8"
        if "\r\n" in source:
            text = text.replace("\n", "\r\n")
        save_progress(target, text.encode(encoding), before)
        return str(target)
    return text
