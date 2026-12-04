---
name: luz-project
description: 用户要求搭建或规范项目目录、编写项目 README、整理和命名项目资料，或创建和管理完整 Luz 项目时使用。也用于从业务角度查看当前阶段、具体功能的交付进度、人员分工与验收，或维护项目进度 Markdown。
metadata:
  short-description: 编排完整 Luz 项目生命周期与客户文档
---

# Luz 项目

负责项目目录、文件用途、阶段顺序、审批与变更。用户显式调用本技能或给出项目上下文（含 `LUZ_PROJECT_ROOT`）才启用矩阵。

[项目开发与交付规范 PDF](references/handbooks/项目开发与交付规范.pdf)可查职责、商业项目阶段和交接要求。现行归档名称与骨架以[项目目录标准](references/project-structure.md#项目目录标准)为准。执行时读取具体阶段手册。

## 调用协议

新建和既有项目都执行[项目目录标准](references/project-structure.md#项目目录标准)。`docs/` 统一使用 `01-原始文件`、`02-对接资料`、`03-开发文档`、`04-工程记录`。项目根名、README 和 Git 管理文件沿用现有位置。开发、测试、发布、运维和变更记录归入 `04-工程记录` 的对应子目录。

以 [references/runbook.md](references/runbook.md) 为唯一执行手册。各方分工、依据、模板及质量规则见 [技能协作](references/skill-architecture.md)、[阶段检索](../Luz-Crawl/references/evidence-policy.md)、[文档验收](../Luz-Design/docs/workflow/document-evidence.md) 和 `quality_rules.py list --owner luz-project --stage <阶段>`。

1. 运行 `python -X utf8 scripts/project.py matrix`，读手册和 [经验](experience/catalog.md)。搭建新目录用 `project.py scaffold`，启用新项目矩阵用 `project.py init`。接入或接手续做既有项目，先按[既有项目换用现行目录](references/project-structure.md#既有项目换用现行目录)核对文件、审批和待办。旧目录只用于查找和迁移历史材料。
2. `project.py next`、`project.py checklist <项目> <阶段>` 确认当前步骤。取 `project.py context <项目> <阶段> --skill <技能>` 后依次完成规则、阶段依据、领域自检、模板绑定和追溯。遇 `blockers` 先补前置条件。内部步骤不省略。
3. 新商业项目按[三次项目确认](references/commercial-project.md)执行。System 调 Crawl 研究同类系统，同批生成需求与方案。第一次确认后，System 用项目事实和行业参考目录编写[项目功能说明](../Luz-System/references/handoff.md#项目功能说明)，与其他三份开发说明一起由 Project 生成归档。第二次确认后由 Design 制作可操作的 HTML Demo。第三次确认后定稿对接资料 03 至 06。一次出示整批，用户明确通过才用 `project.py approve` 登记原话与版本。需要修改用 `project.py review`。续做时，已有效通过的事项直接跳过，从下一项未完成工作继续。
4. 需求变化先 `project.py change`。受影响的阶段按[变更规则](references/change-control.md)重新确认。生产发布和最终验收是动作门，用 `project.py action` 记录当次授权。项目整体预先授权条件见手册。
5. 预算、人日与报价默认不写。用户或客户明确要求才用 `project.py client <项目> estimate`，记录要求人、日期和原话。没有人工报价时显示“等待人工报价”，agent 不得自拟。
6. 用 `project.py trace`、`project.py render`、`project.py check <项目> --strict` 复核交付。`experience.py note` 写入或确认本次经验。

用户明确要求跨会话持续执行时，按[手册的持续目标与续接](references/runbook.md#持续目标与续接)设定完成条件并保存可恢复记录。

## 项目进度

查看、建立或更新项目进度时，读[项目进度跟踪](references/project-progress.md)。用 `python -X utf8 scripts/project.py progress "<项目>"` 预览，加 `--write` 创建或刷新 `docs/04-工程记录/开发/项目进度.md`。用业务语言写总体状态，并逐项说明功能进展、负责人、协作或验收人员、还需处理的业务事项。

项目已有进度页时，依据当前材料更新受影响的功能行和人员分工。合同与当期事项相关时补充当前合同状态。

## 项目文件

涉及应用界面的项目，从第二批前端开发说明开始采用 [Design 成品要求](../Luz-Design/docs/design/hard-rules.md)。第三批构建在浏览器逐步检查入口、动作和结果页，把 HTML、规则版本与走查记录绑定到本批确认。Ops 验收浏览器界面时保存内置浏览器的实际操作结果。

每个项目根目录的 `README.md` 按[项目 README 写法](references/project-structure.md#项目-readme)介绍用途、核心功能、业务流程和开发入口。按[中文模板](templates/项目骨架/README.md)填写，开发交接前核对启动步骤和仓库内链接。

项目骨架包含源码、配置、数据、测试、运行日志、部署和文档目录。**`02-对接资料` 与 `03-开发文档` 强制使用模板固定编号。** 采用有编号的模板就保留该编号，缺用的模板留空号，非模板文件直接用文种名。整理既有档案同样执行，原文件名只作为历史凭据登记。见[编号与归档](references/project-structure.md#编号与归档)和[模板目录](templates/README.md)。

原有文档归档为历史凭据，即使文件已通过审批也按此处理。历史批准继续证明对应事项已完成。后续正式文档根据当前事实用现行模板生成，归入统一目录；不得把旧文档直接当作本轮产出。

阶段矩阵生成的正式文件及顺序见 `project.py matrix`，内容要求见[客户文档](references/client-documents.md)与[开发文档](references/dev-documents.md)。正式文件从状态根的事实数据生成，沿用 Luz-Design 的版式。

调研、检索和其他通用成文文件按 [Luz-Design 通用文档模板](../Luz-Design/docs/design/documents.md#通用文档模板) 制作。[通用文档模板 PDF](templates/04-工程记录/通用版式/通用文档模板.pdf)供查阅。

修改技能入口、路由或共享合同后，运行 `python -X utf8 scripts/skill_contracts.py`。
