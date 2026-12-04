#!/usr/bin/env python3
"""Command line interface for the Luz project control plane.

A running project is given as its project directory or as its state root (the ``raw`` of its session in the output root).
The ``init`` and ``scaffold`` commands use an explicit project destination."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from project_paths import command_project

from project_core import (
    ProjectError,
    approve_stage,
    configure_layout,
    create_project,
    deliver_root,
    is_legacy,
    load_matrix,
    load_project,
    output_root,
    resolve_state_root,
    project_status,
    register_artifact,
    render_project,
    stage_route,
    set_stage_status,
    validate_project,
    gate_stage,
    stage_context,
)


def _print(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _path(value: str) -> Path:
    return Path(value).expanduser()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Luz 完整项目生命周期控制台")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="创建项目：会话（状态根与汇总页）在输出根，项目目录只有成果")
    init.add_argument("name")
    init.add_argument("--project-dir", required=True, help="项目目录路径，沿用指定名称，不存在时创建")
    init.add_argument("--output-root", help="Luz-Project 的输出根（默认 E:/Skill输出/Luz-Project，或环境变量 LUZ_PROJECT_OUTPUT）")
    init.add_argument("--repository")
    init.add_argument("--summary", help="写入新 README 的一句话项目简介")
    init.add_argument("--workflow", choices=["commercial", "legacy"], default="commercial", help="默认商业流程；已有项目按自身流程继续")
    init.add_argument("--ui-mode", choices=["component-reuse", "source-locked"], default="component-reuse",
                      help="新项目 UI 模式，写入 project.json；默认 component-reuse，source-locked 需显式指定")

    scaffold = sub.add_parser("scaffold", help="按目录标准创建项目骨架和基础文件")
    scaffold.add_argument("name", help="写入 README 的项目名称")
    scaffold.add_argument("--project-dir", required=True, help="骨架的目标新目录")
    scaffold.add_argument("--summary", help="写入 README 的一句话项目简介")

    status = sub.add_parser("status", help="查看项目状态")
    status.add_argument("project")

    progress = sub.add_parser("progress", help="查看当前业务阶段、功能进展和人员，或刷新进度页")
    progress.add_argument("project", help="项目目录、项目会话或状态根")
    progress.add_argument("--write", action="store_true", help="创建或刷新进度页并保留已填写的功能进展")

    route = sub.add_parser("route", help="查看当前或指定阶段的路由")
    route.add_argument("project")
    route.add_argument("stage", nargs="?")

    stage = sub.add_parser("stage", help="更新阶段状态")
    stage.add_argument("project")
    stage.add_argument("stage")
    stage.add_argument("status", nargs="?", choices=["pending", "pending-review", "in-progress", "approved", "blocked", "rejected", "superseded", "completed"])
    stage.add_argument("--status", dest="status_flag", choices=["pending", "pending-review", "in-progress", "approved", "blocked", "rejected", "superseded", "completed"])

    artifact = sub.add_parser("artifact", help="登记阶段产物")
    artifact.add_argument("project")
    artifact.add_argument("stage")
    artifact.add_argument("path", nargs="?")
    artifact.add_argument("--path", dest="path_flag")
    artifact.add_argument("--kind", default="html")
    artifact.add_argument("--source-id", action="append", default=[])

    approve = sub.add_parser("approve", help="商业项目前三次确认整批文件（不加 --doc）；逐文件阶段使用 --doc。记录实际确认人和原话")
    approve.add_argument("project")
    approve.add_argument("stage")
    approve.add_argument("--doc", help="docs 下的相对路径，如 docs/01-需求对接/01-需求说明书.pdf（用 project.py next 看当前该审哪一个）")
    approve.add_argument("--note", help="用户的原话（审批依据）")
    approve.add_argument("--approver", help="实际审批的用户")
    approve.add_argument("--pre-authorized", action="store_true", help="只在 approval_policy.mode 是用户显式设置的 blanket 时可用：记整体预先授权，备注须以“用户整体预先授权”开头")
    confirm = sub.add_parser("confirm", help="用户复核一个预先授权的文件（等价于 approve --doc，不用写阶段）")
    confirm.add_argument("project")
    confirm.add_argument("--doc", required=True)
    confirm.add_argument("--note", required=True)
    confirm.add_argument("--approver", required=True)
    nxt = sub.add_parser("next", help="当前应完成的内部步骤、整组待确认文件或后期动作门")
    nxt.add_argument("project")
    nxt.add_argument("--json", action="store_true", dest="as_json")
    checklist = sub.add_parser("checklist", help="一个阶段的完整路径清单：每一步已完成/未做/被什么阻断，以及现在该执行的命令")
    checklist.add_argument("project")
    checklist.add_argument("stage", nargs="?")
    checklist.add_argument("--json", action="store_true", dest="as_json")
    step = sub.add_parser("step", help="记录无法由工具看到的内部步骤：rules（读了哪些规则卡、采用什么）、specialist（专家技能产出与自检结论）")
    step.add_argument("project")
    step.add_argument("stage")
    step.add_argument("step", choices=["rules", "specialist"])
    step.add_argument("--note", required=True)
    step.add_argument("--by", default="")
    review = sub.add_parser("review", help="add 登记当前文件的意见、done 登记处理结果、list 查看；未处理的意见会阻止整批确认")
    review.add_argument("project")
    review.add_argument("action", choices=["add", "done", "list"])
    review.add_argument("--doc")
    review.add_argument("--text")
    review.add_argument("--id")
    review.add_argument("--by", default="")
    review.add_argument("--resolution", default="")
    review.add_argument("--unchanged", action="store_true", help="done：文件没有变化也标记处理完（意见撤回或无需修改），须在 --resolution 写明原因")
    action = sub.add_parser("action", help="动作门：用户明确授权不是文件的对外动作（release 的 production-release、handover 的 final-acceptance）")
    action.add_argument("project")
    action.add_argument("stage")
    action.add_argument("action")
    action.add_argument("--note", required=True)
    action.add_argument("--approver", required=True)
    status_cmd = sub.add_parser("action-status", help="只读：动作门（release 的 production-release、handover 的 final-acceptance）是否已被用户授权、授权是否仍然有效（绑定的文件哈希与现在一致）；退出码 0=已授权，1=未授权")
    status_cmd.add_argument("project")
    status_cmd.add_argument("stage")
    status_cmd.add_argument("action")
    status_cmd.add_argument("--json", action="store_true", dest="as_json")
    expiry = sub.add_parser("crawl-expiry-waived", help="只读：该阶段的 Crawl 记录是否不再受七天期限约束（阶段已完成：文件都由用户批准，客户输入和动作门都已通过）；退出码 0=豁免，1=不豁免（阶段在进行或被变更重开）")
    expiry.add_argument("project")
    expiry.add_argument("stage")
    expiry.add_argument("--json", action="store_true", dest="as_json")
    upgrade = sub.add_parser("approvals-upgrade", help="把旧项目的阶段级批准拆成逐文件记录；默认只预演，加 --apply 才写（写前备份 APPROVALS.json 与 project.json）")
    upgrade.add_argument("project")
    upgrade.add_argument("--apply", action="store_true")

    render = sub.add_parser("render", help="重新生成会话的汇总页")
    render.add_argument("project")

    check = sub.add_parser("check", help="检查状态根、项目目录（只放成果）、会话和产物")
    check.add_argument("project")
    check.add_argument("--strict", action="store_true")

    layout = sub.add_parser("layout", help="检查目录或登记用户指定的项目工程调研索引")
    layout.add_argument("project")
    layout.add_argument("--research-note", choices=["keep", "default"],
                        help="keep 登记已存在的 docs/research.md，default 恢复默认检查")
    layout.add_argument("--note", help="keep 的依据，如用户要求或原件位置")

    matrix = sub.add_parser("matrix", help="输出完整开发矩阵")
    matrix.add_argument("project", nargs="?", help="按此项目实际保存的流程列出矩阵")
    matrix.add_argument("--workflow", choices=["commercial", "legacy"], default="commercial")
    for command in ("build", "templates"):
        batch = sub.add_parser(command, help="商业项目按批准批次生成正式文件或选择真实模板")
        batch.add_argument("project")
        batch.add_argument("stage", choices=["scope", "design", "demo", "baseline"])
        if command == "build":
            batch.add_argument("--data", required=True)
    matrix.add_argument("--json", action="store_true", dest="as_json")
    gate = sub.add_parser("gate", help="检查当前阶段的前置审批和检索证据")
    gate.add_argument("project")
    gate.add_argument("stage")
    recover_crawl = sub.add_parser("recover-crawl", help="恢复既有逐文件项目缺失的 Crawl 归档绑定")
    recover_crawl.add_argument("project")
    recover_crawl.add_argument("--change", required=True, help="已确认并重开需求阶段的范围变更编号")
    recover_crawl.add_argument("--note", required=True, help="用户明确授权恢复归档的原话")
    context = sub.add_parser("context", help="输出已批准的具体交接文件与项目上下文")
    context.add_argument("project")
    context.add_argument("stage")
    context.add_argument("--skill")
    document = sub.add_parser("document", help="根据真实阶段数据生成评审 HTML（架构为三个 Tab）")
    document.add_argument("project")
    document.add_argument("stage")
    document.add_argument("--file", required=True)

    adopt = sub.add_parser("adopt", help="把既有仓库就地接入为 Luz 项目（仓库做项目目录，不改代码目录；文档按 --move 迁移）")
    adopt.add_argument("--workflow", choices=["auto", "commercial", "legacy"], default="auto", help="默认从现有资料目录识别，空仓库及标准三组目录进入商业流程")
    adopt.add_argument("project")
    adopt.add_argument("--output-root", help="Luz-Project 的输出根")
    adopt.add_argument("--name")
    adopt.add_argument("--summary", help="写入补建 README 的一句话项目简介")
    adopt.add_argument("--move", action="append", default=[], metavar="旧=新", help="相对项目根的路径迁移，可重复；已跟踪文件用 git mv")
    adopt.add_argument("--alias", action="append", default=[], metavar="标准目录=实际目录", help="例如 test=tests、infra=config、raw/logs=logs")
    relink = sub.add_parser("relink", help="按接入时记录的迁移（或 --move 旧=新）修复 Markdown 链接和文档路径提及")
    relink.add_argument("project")
    relink.add_argument("--move", action="append", default=[], metavar="旧=新")
    migrate = sub.add_parser("migrate", help="把旧项目迁到新布局并升级到当前矩阵；默认只预演，加 --apply 才执行")
    migrate.add_argument("project")
    migrate.add_argument("--apply", action="store_true", help="执行迁移（默认只列出会搬什么、会改什么）")
    migrate.add_argument("--output-root", help="Luz-Project 的输出根（旧项目的新会话建在这里）")
    session = sub.add_parser("session", help="登记或列出其他技能为本项目产出的会话（汇总页的会话索引）")
    session.add_argument("project")
    session.add_argument("action", choices=["add", "list"])
    session.add_argument("--skill")
    session.add_argument("--path")
    session.add_argument("--stage", default="")
    session.add_argument("--note", default="")
    trace = sub.add_parser("trace", help="功能 → 架构 → 使用说明 → 验收项 → 变更 的追溯与缺口")
    trace.add_argument("project")

    link = sub.add_parser("link", help="登记功能在架构/设计/开发中的落点（供 trace 使用）")
    link.add_argument("project")
    link.add_argument("feature")
    link.add_argument("--arch", default="")
    link.add_argument("--design", default="")
    link.add_argument("--dev", default="")

    client = sub.add_parser("client", help="客户文档：方案 PDF、业务逻辑确认表、验收清单、使用说明（经 Luz-Design 版式与检查）")
    client.add_argument("project")
    client.add_argument("action", choices=["theme", "requirements-draft", "requirements", "proposal-draft", "proposal", "intake-form", "intake-import", "intake-status", "intake-defer", "intake-proceed", "acceptance-plan", "acceptance", "acceptance-import", "acceptance-waive", "manual-draft", "manual", "estimate", "quote"],
                        help="estimate：人日与报价开关（默认都不写；打开必须带谁要求、何时、原话）；quote：记录人工提供的报价（数字必须是用户或客户提供的，agent 不得自拟）")
    client.add_argument("value", nargs="?", help="theme 名、导入的 xlsx 路径、defer/waive 的键或编号")
    client.add_argument("--force", action="store_true", help="来源未变化时也重新生成")
    client.add_argument("--all-questions", action="store_true", help="确认表包含问题库的全部问题")
    client.add_argument("--owner")
    client.add_argument("--due")
    client.add_argument("--by")
    client.add_argument("--note", help="intake-defer、acceptance-waive 的说明；estimate 关闭开关时写明原因")
    est = client.add_argument_group("estimate / quote", "预算、人日与报价：默认只给功能清单。用户或客户明确要求写人日或报价才打开开关，数字只来自人工提供的报价单，agent 不得自拟、暂估或套用示例值。")
    est.add_argument("--workdays", choices=["on", "off"], help="estimate：功能清单是否加工时（人天）列（features.json 每个功能要有 hours 和 hours_basis）")
    est.add_argument("--quote", choices=["on", "off"], help="estimate：是否加报价清单工作表（需要同时 --workdays on，并等人工报价）")
    est.add_argument("--requested-by", help="estimate on：谁要求的（具体的人，不能是智能体、技能、工具、系统、示例）")
    est.add_argument("--requested-at", help="estimate on：何时要求的，YYYY-MM-DD")
    est.add_argument("--request-note", help="estimate on 或 quote：要求的原话")
    est.add_argument("--source", choices=["客户", "内部"], default="内部", help="estimate：这次开关变更记入变更台账时的来源（客户提出的才进客户台账）")
    est.add_argument("--unit-price", type=float, help="quote：人天单价（元每人天），必须是用户或客户提供的数字，配 --evidence 写明原话或出处")
    est.add_argument("--from-file", help="quote：人工提供的报价单（xlsx、json、csv），从中读人天单价，文件留在 uploads/ 并记哈希")
    est.add_argument("--provided-by", help="quote：提供这个数字的人（姓名或角色，不能是智能体、技能、工具、系统、示例、暂估）")
    est.add_argument("--provided-at", help="quote：提供的日期，默认今天")
    est.add_argument("--evidence", help="quote：提供数字的原话或来源（不能是暂估、示例、默认值）；用 --from-file 时默认是报价单在 uploads/ 的路径")

    change = sub.add_parser("change", help="全局需求变更台账（客户新增需求/修改规则/补充细节都先登记）")
    change.add_argument("project")
    change.add_argument("action", choices=["add", "update", "list", "render", "snapshot"])
    change.add_argument("id", nargs="?")
    change.add_argument("--type", choices=["新增", "修改", "删除", "补充"])
    change.add_argument("--category", default="需求", choices=["需求", "规则", "界面", "流程", "技术", "范围", "其他"])
    change.add_argument("--title")
    change.add_argument("--detail", help="变更后的逻辑或补充的细节，必须具体")
    change.add_argument("--source", default="客户", choices=["客户", "内部", "测试发现", "政策法规"])
    change.add_argument("--requester", default="")
    change.add_argument("--refs", default="", help="关联功能/需求 ID，逗号分隔")
    change.add_argument("--affects", default="", help="影响的阶段 ID，逗号分隔；update 时替换原有的，已确认的变更会重开新补进的已批准阶段（--no-reopen 只记录）")
    change.add_argument("--impact", default="")
    change.add_argument("--status", choices=["待确认", "已确认", "已实施", "已驳回"])
    change.add_argument("--confirmed-by")
    change.add_argument("--feature-ops", help="JSON 文件：[{op:add|update|remove, feature:{...}}]，确认时应用到功能清单")
    change.add_argument("--no-reopen", action="store_true", help="确认变更时不重开已批准阶段（仅限不影响已批准内容）")
    change.add_argument("--all-confirmed", action="store_true", help="update：把所有已确认变更标为已实施")
    change.add_argument("--note", help="过程记录（审批编号、阶段名、出处等），写进 note 字段，不进客户台账；detail 只写客户看得懂的逻辑")
    change.add_argument("--client-visible", choices=["是", "否", "默认"], help="是否进入交给客户的台账与交付快照；默认：来源为客户且分类为需求、规则、范围的可见，其余（内部、技术、界面等）不可见；add/update 都可设置，“默认”清除显式设置")
    return parser


def run_client(args: argparse.Namespace) -> object:
    import client_flow as cf

    root = resolve_state_root(_path(args.project))
    act = args.action
    from project_paths import commercial_at
    if commercial_at(root) and (act.startswith(("requirements", "proposal", "intake"))):
        raise ProjectError("商业项目前期资料使用 project.py build <项目> <批次> --data <事实.json>")
    if act == "estimate":
        import client_estimate as ce

        flag = {"on": True, "off": False, None: None}
        if args.workdays is None and args.quote is None:
            return ce.status(root)
        return ce.set_estimate(root, workdays=flag[args.workdays], quote=flag[args.quote], requested_by=args.requested_by or "", requested_at=args.requested_at or "",
                               request_note=args.request_note or "", note=args.note or "", source=args.source)
    if act == "quote":
        import client_estimate as ce

        return ce.write_quote(root, unit_price=args.unit_price, from_file=args.from_file, provided_by=args.provided_by or "", evidence=args.evidence or "",
                              provided_at=args.provided_at or "", request_note=args.request_note or "", note=args.note or "")
    if act == "theme":
        return cf.set_theme(root, args.value or "")
    if act == "requirements-draft":
        return [str(p) for p in cf.requirements_draft(root)]
    if act == "requirements":
        return [str(p) for p in cf.build_requirements(root, force=args.force)]
    if act == "proposal-draft":
        return [str(p) for p in cf.proposal_draft(root)]
    if act == "proposal":
        return [str(p) for p in cf.build_proposal(root, force=args.force)]
    if act == "intake-form":
        return str(cf.build_intake_form(root, force=args.force, include_all=args.all_questions))
    if act == "intake-import":
        return cf.import_intake(root, _path(args.value))
    if act == "intake-status":
        return cf.intake_status(root)
    if act == "intake-defer":
        cf.defer_intake(root, args.value, args.owner or "", args.due or "", args.note or "")
        return cf.intake_status(root)
    if act == "intake-proceed":
        return cf.authorize_intake_deferral(root, args.value or "", args.by or "", args.note or "")
    if act == "acceptance-plan":
        cf.generate_acceptance(root)
        return cf.acceptance_status(root)
    if act == "acceptance":
        cf.generate_acceptance(root)
        return {"checklist": str(cf.build_acceptance_xlsx(root)), "status": cf.acceptance_status(root)}
    if act == "acceptance-import":
        return cf.import_acceptance(root, _path(args.value))
    if act == "acceptance-waive":
        cf.waive_acceptance(root, args.value, args.by or "", args.note or "")
        return cf.acceptance_status(root)
    if act == "manual-draft":
        return str(cf.manual_draft(root))
    return str(cf.build_manual(root, force=args.force))


def run_change(args: argparse.Namespace) -> object:
    import client_flow as cf

    root = resolve_state_root(_path(args.project))
    if args.no_reopen and __import__("project_paths").commercial_at(root):
        raise ProjectError("商业项目不能跳过变更回退")
    split = lambda value: [x.strip() for x in value.split(",") if x.strip()]
    visible_flag = lambda value: {"是": True, "否": False, "默认": "default" if args.action == "update" else None}.get(value)
    if args.action == "add":
        ops = json.loads(_path(args.feature_ops).read_text(encoding="utf-8-sig")) if args.feature_ops else None
        if not (args.type and args.title and args.detail):
            raise ProjectError("change add 需要 --type --title --detail")
        return cf.add_change(root, type=args.type, category=args.category, title=args.title, detail=args.detail, source=args.source, requester=args.requester,
                             refs=split(args.refs), affects=split(args.affects), impact=args.impact, status=args.status or "待确认", feature_ops=ops,
                             reopen=not args.no_reopen, confirmed_by=args.confirmed_by, client_visible=visible_flag(args.client_visible), note=args.note or "")
    if args.action == "update":
        if args.all_confirmed:
            return [cf.update_change(root, c["id"], status="已实施", note=args.note or "") ["id"] for c in cf._ledger(root)["changes"] if c["status"] == "已确认"]
        if not args.id:
            raise ProjectError("change update 需要 变更编号，以及 --status 或 --client-visible / --detail / --impact / --confirmed-by / --affects / --note 之一")
        return cf.update_change(root, args.id, status=args.status, confirmed_by=args.confirmed_by, note=args.note or "", reopen=not args.no_reopen,
                                client_visible=visible_flag(args.client_visible), detail=args.detail, impact=args.impact if args.impact else None,
                                affects=split(args.affects) or None)
    if args.action == "render":
        path = cf.render_ledger(root)
        if not path:
            return "台账为空或未选定主题，未生成"
        ledger = cf._ledger(root)["changes"]
        return {"path": str(path), "client_visible": sum(1 for c in ledger if cf.is_client_visible(c)), "internal_only": sum(1 for c in ledger if not cf.is_client_visible(c)), "warnings": cf.ledger_warnings(root)}
    if args.action == "snapshot":
        return str(cf.snapshot_ledger(root))
    return cf._ledger(root)["changes"]


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command in {"build", "templates", "approve", "confirm", "action", "review", "change", "step", "stage", "artifact", "client", "document", "link", "session", "render"}:
            import commercial_workflow as cw
            root = resolve_state_root(_path(args.project))
            if cw.active(root):
                with cw.write_lock(root):
                    return execute(args)
        return execute(args)
    except (ProjectError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


def execute(args: argparse.Namespace) -> int:
    import commercial_workflow as cw
    try:
        if args.command == "init":
            state = create_project(args.name, _path(args.project_dir), _path(args.output_root) if args.output_root else output_root(),
                                   args.repository, ui_mode=args.ui_mode, workflow=cw.WORKFLOW if args.workflow == "commercial" else "legacy",
                                   summary=args.summary)
            _print({"project": str(deliver_root(state)), "state_root": str(state), "session": str(state.parent), "summary": str(state.parent / f"{state.parent.name}.html"),
                    "next": f'project.py next "{command_project(state)}"'})
        elif args.command in {"build", "templates"}:
            import approval_docs
            root = resolve_state_root(_path(args.project))
            if not cw.active(root, args.stage):
                raise ProjectError("此命令仅用于商业项目的四个前期批次")
            if args.command == "templates":
                from commercial_documents import select_templates
                holds = approval_docs.hold_errors(approval_docs.Ctx(root), args.stage)
                if holds:
                    raise ProjectError("上游尚未确认：" + "；".join(holds[:2]))
                _print(select_templates(deliver_root(root), root, args.stage))
            else:
                _print(cw.build(root, args.stage, _path(args.data)))
        elif args.command == "scaffold":
            from project_scaffold import create_scaffold
            folder = create_scaffold(args.name, _path(args.project_dir), summary=args.summary)
            _print({"project": str(folder), "readme": str(folder / "README.md")})
        elif args.command == "status":
            _print(project_status(_path(args.project)))
        elif args.command == "progress":
            from project_progress import project_progress
            print(project_progress(_path(args.project), write=args.write), end="\n" if args.write else "")
        elif args.command == "route":
            _print(stage_route(_path(args.project), args.stage))
        elif args.command == "gate":
            errors = gate_stage(_path(args.project), args.stage)
            _print({"ok": not errors, "errors": errors})
            return 1 if errors else 0
        elif args.command == "context":
            _print(stage_context(_path(args.project), args.stage, args.skill))
        elif args.command == "document":
            from stage_documents import write_document
            payload = json.loads(_path(args.file).read_text(encoding="utf-8-sig"))
            _print({"path": str(write_document(_path(args.project), args.stage, payload))})
        elif args.command == "stage":
            status = args.status or args.status_flag
            if not status:
                raise ProjectError("stage 需要 status 或 --status")
            _print(set_stage_status(_path(args.project), args.stage, status))
        elif args.command == "artifact":
            path = args.path or args.path_flag
            if not path:
                raise ProjectError("artifact 需要 path 或 --path")
            _print(register_artifact(_path(args.project), args.stage, _path(path), args.kind, args.source_id))
        elif args.command in {"approve", "confirm"}:
            import approval_docs
            project = _path(args.project)
            if args.command == "approve" and cw.active(project, args.stage) and args.pre_authorized:
                raise ProjectError("商业批次只接受用户对完整本批的实际确认")
            if args.command == "confirm":
                found = next((d for d in approval_docs.all_documents(resolve_state_root(project)) if d["path"] == approval_docs.rel(args.doc) or d["path"].endswith("/" + approval_docs.rel(args.doc))), None)
                if found is None:
                    raise ProjectError(f"不是需要审批的 docs 文件: {args.doc}")
                _print(approval_docs.approve_document(project, found["stage"], found["path"], args.note, args.approver))
            elif args.doc:
                if not (args.note and args.approver):
                    raise ProjectError("approve --doc 需要 --note（用户原话）和 --approver")
                _print(approval_docs.approve_document(project, args.stage, args.doc, args.note, args.approver, mode="pre-authorized" if args.pre_authorized else "user"))
            else:
                _print(approve_stage(project, args.stage, args.note or "", args.approver or ""))
        elif args.command == "next":
            import flow_steps
            report = flow_steps.next_report(_path(args.project))
            print(json.dumps(report, ensure_ascii=False, indent=2, default=str) if args.as_json else flow_steps.format_next(report))
        elif args.command == "checklist":
            import flow_steps
            root = resolve_state_root(_path(args.project))
            stage = args.stage or load_project(root).get("current_stage")
            if not args.stage:
                report = flow_steps.next_report(root)
                stage = report.get("stage") or stage
            data = flow_steps.checklist(root, stage, project=str(command_project(root)))
            print(json.dumps(data, ensure_ascii=False, indent=2, default=str) if args.as_json else flow_steps.format_checklist(data))
        elif args.command == "step":
            import flow_steps
            _print(flow_steps.record_step(_path(args.project), args.stage, args.step, args.note, args.by))
        elif args.command == "review":
            import approval_docs
            project = _path(args.project)
            if args.action == "add":
                if not (args.doc and args.text):
                    raise ProjectError("review add 需要 --doc 和 --text（用户的原话）")
                _print(approval_docs.review_add(project, args.doc, args.text, args.by))
            elif args.action == "done":
                if not args.id:
                    raise ProjectError("review done 需要 --id")
                _print(approval_docs.review_done(project, args.id, args.resolution, unchanged=args.unchanged))
            else:
                _print(approval_docs.review_list(project, args.doc))
        elif args.command == "action":
            import approval_docs
            _print(approval_docs.record_action(_path(args.project), args.stage, args.action, args.note, args.approver))
        elif args.command == "action-status":
            import approval_docs
            status = approval_docs.action_status(_path(args.project), args.stage, args.action)
            if args.as_json:
                _print(status)
            elif status["granted"]:
                print(f"已授权：{args.stage} / {args.action}　授权人：{status['approver']}　时间：{status['time']}　记录：{status['record']}")
                print(f"用户原话：{status['note']}")
                print("绑定的文件（现在的哈希与授权时一致）：" + "、".join(status["bound_files"]))
            else:
                print(f"未授权：{args.stage} / {args.action}　原因：{status['reason']}")
            return 0 if status["granted"] else 1
        elif args.command == "crawl-expiry-waived":
            import approval_docs
            waived, reason = approval_docs.crawl_expiry_status(_path(args.project), args.stage)
            if args.as_json:
                _print({"stage": args.stage, "waived": waived, "reason": reason})
            else:
                print(("豁免" if waived else "不豁免") + f"：{args.stage}　{reason}")
            return 0 if waived else 1
        elif args.command == "recover-crawl":
            from project_core import recover_crawl_binding
            _print(recover_crawl_binding(_path(args.project), args.change, args.note))
        elif args.command == "approvals-upgrade":
            import approval_docs
            _print(approval_docs.approvals_upgrade(_path(args.project), apply=args.apply))
        elif args.command == "render":
            _print({"rendered": [str(path) for path in render_project(_path(args.project))]})
        elif args.command == "layout":
            result = configure_layout(_path(args.project), args.research_note, args.note)
            _print(result)
            return 0 if result["ok"] else 1
        elif args.command == "check":
            errors = validate_project(_path(args.project), args.strict)
            notes = ["项目是旧布局（状态与过程文件还在项目目录里）：运行 project.py migrate <项目> 预演迁移，确认后加 --apply"] if not errors and is_legacy(_path(args.project)) else []
            from client_data import estimate_state
            try:
                notes += estimate_state(resolve_state_root(_path(args.project))).notes
            except ProjectError:
                pass
            _print({"ok": not errors, "errors": errors, **({"notes": notes} if notes else {})})
            return 1 if errors else 0
        elif args.command == "adopt":
            from project_core import adopt_project
            pair = lambda v: tuple(x.strip() for x in v.split("=", 1))
            _print(adopt_project(_path(args.project), args.name, moves=[pair(v) for v in args.move], aliases=dict(pair(v) for v in args.alias),
                                 output=_path(args.output_root) if args.output_root else None, workflow=args.workflow, summary=args.summary))
        elif args.command == "relink":
            from project_core import relink_after_moves
            pairs = [tuple(x.strip() for x in v.split("=", 1)) for v in args.move] or [tuple(x) for x in load_project(_path(args.project)).get("adopted", {}).get("pairs", [])]
            _print(relink_after_moves(_path(args.project), pairs))
        elif args.command == "migrate":
            from project_core import migrate_project
            _print(migrate_project(_path(args.project), apply=args.apply, output=_path(args.output_root) if args.output_root else None))
        elif args.command == "session":
            import project_summary
            if args.action == "add":
                _print(project_summary.register_session(_path(args.project), args.skill or "", args.path or "", args.stage, args.note))
            else:
                _print(project_summary.sessions(resolve_state_root(_path(args.project))))
        elif args.command == "trace":
            import client_flow
            result = client_flow.trace(resolve_state_root(_path(args.project)))
            _print(result)
            return 1 if result["gaps"] else 0
        elif args.command == "link":
            import client_flow
            split = lambda v: [x.strip() for x in v.split(",") if x.strip()]
            _print(client_flow.link_feature(resolve_state_root(_path(args.project)), args.feature, arch=split(args.arch), design=split(args.design), dev=split(args.dev)))
        elif args.command == "client":
            _print(run_client(args))
        elif args.command == "change":
            _print(run_change(args))
        elif args.command == "matrix":
            from project_core import commercial_matrix, matrix_for
            matrix_value = matrix_for(_path(args.project)) if args.project else (commercial_matrix() if args.workflow == "commercial" else load_matrix())
            if args.as_json:
                _print(matrix_value)
            else:
                for stage in matrix_value.get("stages", []):
                    print(f'{stage["id"]}\t{stage.get("name", "")}\towner={stage.get("owner", "")}\tnext={stage.get("next") or "-"}')
        return 0
    except (ProjectError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

