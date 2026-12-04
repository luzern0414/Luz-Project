# 项目目录与数据文件

## 项目目录标准

项目根目录名称由用户或现有仓库决定。项目内的阶段资料、工程记录、源码和运行配置按下列结构管理。既有仓库用路径别名登记实际源码、测试和部署位置。

新建和既有项目都使用下列四类 `docs/` 目录。新项目用 `project.py scaffold` 创建[项目骨架](../templates/项目骨架/README.md)，既有项目按[换用现行目录](#既有项目换用现行目录)整理。正式产出按[模板目录索引](../templates/README.md)选用现行母版。启用阶段矩阵的初始化目录见[现行工具目录](#现行工具目录)。

```text
项目名/
├─ .gitignore             仓库忽略清单
├─ .env.example           环境变量名称和填法示例
├─ README.md              项目介绍、核心功能和启动入口
├─ src/                   产品代码，按需分端或分模块
├─ config/                应用及组件的配置来源
├─ data/                  seeds 存种子数据，local 存本地运行数据
├─ test/                  测试代码，fixtures 存测试专用样本
├─ log/                   本地运行日志
├─ assets/                项目素材
├─ scripts/               项目脚本
├─ infra/                 migrations 存数据库迁移，deploy 存部署配置
└─ docs/
   ├─ 01-原始文件/         原始对接信息、收到的原件与现场记录
   ├─ 02-对接资料/         双方往来、确认、签署与交付文件
   ├─ 03-开发文档/         开发、测试、部署与运维说明
   └─ 04-工程记录/         执行证据、文档修订与其他变更记录
```

源码按项目选用的框架划分。测试按需增加 `unit/`、`integration/` 和 `e2e/`。骨架以可提交的空目录占位文件保留未开始使用的路径。

开发说明、测试方案、部署与运维手册在 `03` 维护。测试证据、构建摘要、运维记录和文档修订在 `04` 归档。留档的 JSON 与日志写项目、版本、步骤和结果，引用项目相对路径。已有 README 和 Git 管理文件沿用原位置。新项目在根目录写 README.md。 [工程记录与交付](../../Luz-Design/docs/workflow/project-records.md)

项目当前进展写在 `docs/04-工程记录/开发/项目进度.md`。以项目阶段、对接资料、分工和验收记录为依据，说明当前业务功能的交付进度和有关人员。 [进度查看与维护](project-progress.md)

### 创建骨架

```powershell
py -X utf8 D:\Codes\Luz-Project\scripts\project.py scaffold "智慧健身管理系统" --project-dir "D:\Codes\018-智慧健身管理系统" --summary "为健身门店提供会员管理、课程预约与到店核销。"
```

选择项目的新目录。命令建立目录并写入 README 的项目名称和已提供的一句话简介。

### 项目 README

仓库根目录的 `README.md` 面向第一次接手的开发者。开头一句说清使用对象和核心任务。接着介绍主要场景与实际成果，列出核心功能及使用角色，挑一条完整的业务流程说明发起、办理和结果。有可公开的界面或演示时放在项目介绍附近。 [中文 README 模板](../templates/项目骨架/README.md)

README 可在快捷导航和主要章节使用少量与内容相符的 Emoji。保留中文名称和已有链接锚点，项目名称、启动命令、路径和文件名沿用原格式。 [GitHub Markdown 语法](https://docs.github.com/en/get-started/writing-on-github/getting-started-with-writing-and-formatting-on-github/basic-writing-and-formatting-syntax#using-emoji)

技术架构写各端、服务、数据与外部依赖的实际职责。快速开始按环境与版本、取代码、装依赖、配置与迁移、启动与验证展开。每条命令标明工作目录和适用环境。验证给出本地地址或入口，以及一项开发者可复现的操作和预期结果。

目录树只列实际存在的主要入口。功能、接口、测试与运维材料用仓库相对链接。协作一节登记实际的检查命令、评审方式和维护渠道。有许可证时链接原文件。开发交接前按 README 走一遍启动过程，核对链接与已实现功能，并清除模板占位符。入口、架构或启动命令变更时随代码更新 README。

`scaffold` 和 `init` 建立项目 README，`adopt` 在仓库缺少 README 时补建。三种入口均可用 `--summary` 填写一句话简介。已有 README 由维护者按模板增补，保留原有项目事实和有效入口。

章节顺序参考 GreaterWMS 的功能演示、应用场景、架构介绍和分端启动。 [GreaterWMS README](https://github.com/GreaterWMS/GreaterWMS#readme)

### 仓库、配置与数据库

| 项目 | 维护入口 |
|---|---|
| Git 协作 | 分支、提交、评审和共享范围记录在项目 README。骨架的 `.gitignore` 将原始文件、商务文件、本地日志、秘密值与运行数据排除在默认提交范围外。见[项目 README 的 Git 约定](../templates/项目骨架/README.md#git-协作)与[忽略清单](../templates/项目骨架/.gitignore)。 |
| 配置与日志 | 产品的非秘密配置集中在 `config/`，从 `config/config.toml` 登记维护来源。仓库的 `.env.example` 说明需注入的变量，环境实值按项目部署方式提供。配置模型、日志策略和实际检查由 Luz-Dev 维护。见[README 配置示例](../templates/项目骨架/README.md#配置)与[配置入口](../../Luz-Dev/references/configuration-entry.md)。 |
| 数据库 | 迁移源码集中在 `infra/migrations/`。项目记录数据库、迁移工具、执行入口与验证位置。表结构随版本迁移，数据库的实现与验证细则见[技术底座](tech-baseline.md)与[Luz-Dev 工程规则](../../Luz-Dev/references/engineering-rules.md)。登记结构见[迁移说明模板](../templates/项目骨架/docs/04-工程记录/开发/数据库迁移.md)。 |
| 运行数据 | 应用运行数据保存在 `data/local/`，本地运行日志保存在 `log/`。已有项目可沿用 `data/logs/` 或 `data/<环境>/logs/`。数据库备份、真实数据和客户资料按项目授权单独保管。公开样本使用合成或脱敏数据。 |

### 01-原始文件

归档客户发来的原始需求、客户与现场资料、既有系统文件与样例数据、照片与录音、会议原始记录、收到的回填和反馈。文件可命名为 `01-客户需求.docx`、`02-现场设备照片.zip`、`03-业务逻辑回填.xlsx`。保留原件字节和原扩展名，按收件顺序编号，在状态根登记原文件名、来源、收到时间与项目内路径。新增材料用下一个序号，压缩包作为一份原件保留。归档登记把原件与对外整理版本对应起来。

### 02-对接资料

对接文件按[对接资料模板](../templates/02-对接资料/README.md)的固定编号命名。只有系统方案、功能需求清单和项目验收清单时，分别使用 `02-系统方案.pdf`、`04-功能需求清单.xlsx` 和 `11-项目验收清单.xlsx`。项目没有合作协议书时，`08` 留空，`09-需求变更确认表.xlsx` 仍为 `09`。非模板文件直接使用名称，如 `现场踏勘纪要.docx`。

盘点双方实际收发和确认的文件。方案内的附件随主件。当前对接件、确认件或签署件放在本目录，编制源稿、历史文件和审批凭据放在状态根。归档更名时记录原名与新路径，同步索引和引用。修订内容写进 `04-工程记录/变更/`。

### 03-开发文档

商业项目在第二次确认时生成 `01-功能说明.html`、`02-技术方案.html`、`03-前端开发说明.html` 和 `04-后端开发说明.html`，第三次走查使用 `05-交互原型.html`。多端原型由同一入口串联，专项技术材料从对应说明链接。`06-测试方案`、`07-上线方案` 和 `08-运维手册` 保留各自的固定序号。实现报告、验收测试评审、发布评审等独立文档直接按名称归档。见[开发文档模板](../templates/03-开发文档/README.md)。

### 04-工程记录

按 `开发/`、`测试/`、`发布/`、`运维/` 和 `变更/` 分类。文档修改或优化写到 `变更/`，记录原版本、新版本、修改原因、实际变化、影响及核对结果。开发变更可登记在 `开发/`，其复测证据放到 `测试/`，并用变更编号关联。见[记录模板](../templates/04-工程记录/README.md)。

### 编号与归档

- `01-原始文件` 按接收顺序编号。以下固定规则用于 `02-对接资料` 和 `03-开发文档`，两组各自使用模板目录中的对应表。
- **采用有编号的模板，文件名保留 `NN-文种` 和模板固定的两位序号。** 扩展名按实际交付格式使用。期次、签署版等辨识信息放在文种后。模板未使用时留空该序号，后续号码保持原位。
- **非模板文件使用 `文种.扩展名`，不加序号。** 目录排序、矩阵阶段、收发次序和既有外发编号都不改变模板的编号归属。原有文件名和原审批路径按历史证据登记。
- 按来源与用途放置。客户发来的需求原件在 `01`，双方确认的系统需求说明在 `02`，实现权限、状态和异常规则的功能文档在 `03`。现场记录属于 `01`，给客户的硬件选型清单属于 `02`，接线与维护步骤属于 `03`。
- 用文件路径、功能编号或版本在状态根记录资料间的对应关系。项目目录归档原件、对接材料和开发文档，状态根保存制作源稿、历史版本、工具状态、证据及审批记录。对外归档前核对文件版本及共享范围。

### 项目实例

- Gym 的设备表、现场安装原始记录与对客使用指南按各自用途归档。管理员启用设备的步骤写进使用指南，实际接线和部署步骤写进开发资料。
- ERP 的原始回填、报价书、合作协议书和验收清单按各自用途归档。功能清单用于双方核对范围，验收清单记录业务场景的验证结果。

### 既有项目换用现行目录

接手续做或整理既有项目时，把项目资料归到现行的四类目录。已批准的旧成稿和原审批一起归档，供回查历史决定。已有源码、配置、运行入口及文档链接先盘点后迁，技术栈的固定路径用路径别名登记其职责，避免搬动仍在运行的入口。

| 现行目录 | 既有内容的归档判定 |
|---|---|
| `docs/01-原始文件/` | 客户来件、原始回填、会议原始记录和现场采集材料。按来源原样归档，登记原名称、接收时间与摘要。 |
| `docs/02-对接资料/` | 现行对接件、对外确认、签署及交付文件。未完成事项从已确认事实和最新业务材料按现行模板生成。 |
| `docs/03-开发文档/` | 当前开发、测试、部署、运维的说明、方案与原型。后续正式说明用当前模板与实际实现事实编制。 |
| `docs/04-工程记录/` | 文档修订、变更和开发、测试、发布、运维的执行记录。目录迁移和续接可在 `变更/` 写明结论与核验记录。 |

1. 先读取实际项目根、状态根、审批台账、目录内容和运行入口。将 `01-原始资料`、`03-开发资料` 及旧十二阶段的文档目录视为迁移来源，逐件判定用途。旧需求对接、产品开发和验收交付目录里的文件按性质分配，避免整目录机械改名。
2. 旧成稿、原模板凭据和已批准版本原样留在受控历史归档。登记原路径、归档位置、SHA-256、对应事项和审批编号。原审批原话、人员、时间、哈希和有效性应可回查。后续成品根据当前事实与模板制作，历史凭据供核验已确认的事实及决定。
3. 按原顺序核对逐文件、整批或阶段审批。有效批准的事项标为已完成，直接跳过。尚未完成的事项按现行规则生成和审批，从第一项未完成事项继续。目录迁移、模板变化或历史文件归档不触发重新审批。实际业务范围或验收条件变化时，把影响记入新的变更事项。
4. 预演并核验迁移清单，再更新导航及有效引用。旧路径和旧矩阵供查找、核验历史凭据。工具仍按旧路径读写时，保留可回退备份，先核对现行产物位置和第一待办，再修复适用的路径映射。变更后逐项读回原批准和归档凭据，并验证下一项待办的输出路径。保持原审批身份、历史文件与哈希完整。

## 现行工具目录

现行的文档交付路径见[项目目录标准](#项目目录标准)。哪些文档在哪次确认点产生见[商业项目路线](commercial-project.md)。下方和历史矩阵中的旧路径供定位旧成果与审批凭据，整理时执行[既有项目换用现行目录](#既有项目换用现行目录)。

一个项目有两个根。**项目目录**放产品实现、软件源代码和正式交付物。**状态根**是项目会话的 `raw\`，放制作源稿、审批和工具状态。项目会话沿用项目目录名，根上只有 `raw\` 和同名汇总页。独立技能任务仍使用带序号的会话目录。

```
E:\Skill输出\Luz-Project\<项目目录名>\       会话（项目总览）
  <项目目录名>.html                              汇总页：成果清单（项目内路径）、各阶段状态与审批、各技能会话索引、过程文件
  raw\                                            状态根（LUZ_PROJECT_ROOT 和 project context 指这里）
    project.json  MANIFEST.json  APPROVALS.json   状态、审批（project.json 为准，deliver_root 记项目目录；approval_policy 记审批模型 document 与模式 user|blanket；APPROVALS.json 里逐文件记录 scope=document，内部完成 scope=stage，动作门 scope=action）
    config\     paths.json documents.json keys.example.json    目录对应、文档主题和 estimate 开关（人日与报价，默认都关）、密钥引用清单（密钥只写引用）；init 就有
    data\
      client\   features.json proposal.json architecture.json requirements.json intake.json intake-extra.json manual.json
                trace-links.json build.json ledger-snapshot.json                   客户文档的事实来源
      changes.json  artifacts.json  baseline.json  sessions.json                   变更台账、产物登记、对技术底座的表态（stack、frontend、modules）、其他技能的会话
      steps.json  review-notes.json            内部步骤记录（规则卡采用、专家产出）、用户对文件的修改意见
      acceptance\ checklist.json               验收清单（事实，Ops 读取；交付阶段生成时才建）
      stages\   各阶段文档的事实 JSON
      ops\      checks.json 与 Ops 机器结果
    00-design\  实际使用的 Design 模板选择、快照与输出哈希；init 为机器状态汇总页生成首条记录
    00-crawl\   Crawl 前置检索记录与结论页（project.json 的 crawl.evidence_index 指这里；爬取的原始内容在 Skill输出\Luz-Crawl 的任务里，crawl.task_root 指它）
    reviews\    需求、调研、方案、客户信息、交付阶段的评审页（内部记录，用户不审阅）
    uploads\    客户上传的原始资料
    client-docs\  客户文档的 Word 源文件、构建中间件、页面总览图
    architecture\frontend-spec\  架构阶段的随附产物（界面功能说明、入口表、原型逻辑，登记在 architecture 阶段下，见 dev-documents.md）
    backup\     迁移时搬来的旧索引页与备份；approvals-upgrade 写之前的 APPROVALS.json、project.json 备份
D:\Codes\<项目目录名>\                             项目目录（deliver_root）
  docs\
    01-需求对接\   客户需求、方案、确认和变更
    02-产品开发\   开发阶段的设计、实现与评审
    03-验收交付\   客户验收、使用与运行资料
    04-工程记录\   开发、测试、发布、运维、变更
  src\ test\ assets\ infra\ scripts\                 产品的实现、测试、素材、部署与迁移（有东西要写时才建）
  data\schema users roles business fixtures seeds imports exports snapshots   开发与测试用的业务数据（有内容时才建）
  config\       产品自己的配置：project environments urls features validation.json（有内容要写的阶段才建）
  README.md  .gitignore  .env.example
```

完整文件名、条件和阶段由 [开发矩阵](development-matrix.json) 登记。原型文件按前端名称命名。每份文件的用途、内容结构和生成入口见 [客户文档](client-documents.md) 与 [开发文档](dev-documents.md)。

### 现行工具的校验规则

1. **项目交付目录**。产品代码随工程结构维护，正式资料和项目工程记录放在 docs。README 与 Git 管理文件沿用原位置。raw、检索记录、客户上传件、评审页、project.json、MANIFEST.json、APPROVALS.json、内部台账与工作流 JSON、工具 config、描述文件和生成脚本、构建中间件、备份与临时文件都在状态根。`project.py check` 调用 `check_output_layout.py project` 把混入的这些报成错误。

   用户明确指定在 `docs/research.md` 交付工程调研索引时，保留该普通文件，运行 `project.py layout <项目> --research-note keep --note "<原始要求或原件出处>"` 登记。登记只作用于当前项目的这个路径。正式文档继续从三组资料目录交接。调研正文归档、检索过程和正式阶段的来源回执保存在状态根。用 `project.py layout <项目>` 回读，用 `--research-note default` 恢复默认目录检查。
2. **一个事实一个来源**：功能清单、规则、台账、验收项都只在状态根的 `data/` 里有一份 JSON；PDF、Excel、HTML 都是派生物，不手改。
3. **阶段交付与工程记录**。阶段文档按[编号与归档](#编号与归档)核对固定编号或无编号的名称。工程记录在 `04-工程记录` 按工作类型分类，内部评审页留在状态根 `reviews\`。旧矩阵中的文件名用来检索历史审批和版本凭据。
4. **路径怎么写、怎么找**：成果（docs、src、test、assets、infra、scripts、`data` 下的 schema/seeds/fixtures 等业务数据、产品自己的 config）写进项目目录；其余（project.json、`data` 下的 client/stages/ops/acceptance 与 changes/artifacts/baseline/sessions.json、`config` 下的 paths/documents/keys.example.json、00-crawl、reviews、uploads、client-docs）写进状态根。登记的产物路径相对它所在的根（`docs/01-需求对接/01-需求说明书.pdf`、`reviews/01-需求评审.html`），工具按这条规则找回文件；project.json 里其他技能读取的路径（`crawl.evidence_index`）相对状态根。
5. **给一个路径找状态根**：该路径下有 project.json，它就是状态根（旧项目的项目根也适用）；否则当作项目目录，状态根是 `E:\Skill输出\Luz-Project\<该目录名>\raw`（环境变量 `LUZ_PROJECT_OUTPUT` 改输出根）。`project.py` 接收项目路径的命令（init 以外）两种写法都能用。成果写到 `deliver = project.json 的 deliver_root，没有则状态根`，再写到 `deliver\docs\…`。
6. **目录初始化**。`scaffold` 和从新目录开始的商业项目 `init` 使用完整项目骨架。在已有目录执行 `init` 或 `adopt` 时沿用已有工程入口，补齐相应的阶段资料目录。矩阵状态根初始化 `config/`、`data/client/`、`data/stages/`、`data/ops/` 和真实汇总页的模板记录。`00-crawl/`、`reviews/`、`uploads/`、`client-docs/`、`data/acceptance/` 随使用建立。状态根的 `config/` 只有 `paths.json`、`documents.json`、`keys.example.json`。项目 `.gitignore` 处理本地配置、数据、日志、依赖和构建输出，`adopt`、`migrate` 补充基础忽略项。
7. **派生物带来源哈希**：`data/client/build.json` 记录每份客户文档构建时的来源哈希，来源变化即“已过期”，重新生成后才能再审批。
8. **批准后的来源不能悄悄改**：阶段批准时记录跟踪文件的哈希（requirements：requirements；proposal：features/proposal/architecture；client-intake：intake；architecture：`data/baseline.json` 的 stack 与 modules 两段（记作 `data/baseline.json#stack,modules`，frontend 段属于 design，不在内）；handover：manual/checklist/changes）；之后变化必须经变更台账重开阶段。被审批绑定哈希的文件（登记的数据文件与评审页、跟踪的客户数据）迁移时不改内容。
   旧布局的 `00-design` 记录与快照也原样移入状态根。迁移前核验原模板与产物，迁移后只为实际移动且字节相同的输出保存独立凭据；读取时核对原记录哈希、准确旧新路径、模板和产物字节。该凭据不允许新生成沿用旧位置的选择，重新生成仍需准确 `select`。
9. **config 不放秘密值**，`data/` 里只放开发/测试/脱敏数据，线上数据在业务服务里。
10. **汇总页**在会话根，文件名为 `<项目目录名>.html`，由 `project.py render`、init、adopt、migrate 和审批生成。顶部列出“当前待审文件”和按顺序的文件及状态。各阶段内部检查、审批记录、`project.py session` 登记的各技能会话和过程文件折叠在末尾。旧模型继续使用成果清单和阶段审批表。项目目录的导航沿用 README.md。
11. **旧状态根**。`project.json` 仍在项目目录且缺少 `deliver_root` 时，可用 `project.py migrate <项目>` 预演状态与过程文件的迁移。工具输出需与[换用现行目录规则](#既有项目换用现行目录)核对。迁移审批、检索或模板依据时保留原记录、原文件及可核验的路径映射。预演默认只读。
