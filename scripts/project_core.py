"""Core project control-plane helpers for the :mod:`luz-project` skill.

The module deliberately uses only the Python standard library.  ``project.json``
is the canonical project state; the ``MANIFEST.json`` and ``APPROVALS.json`` next
to it are human and tooling friendly mirrors/ledgers.  A project has two roots
(project_paths.py): the *state root* holds those files and everything the tools
keep, the *deliver root* is the project directory with the results only.  Every
function here takes either path and works on the state root.
"""

from __future__ import annotations

import html
import json
import re
import hashlib
import os
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import sleep
from typing import Any, Iterable
from urllib.parse import quote, unquote, urlsplit

from estimate_policy import default_estimate
from check_output_layout import FIXED_DOCUMENT_NUMBERING, STANDARD_DOC_LAYOUT, document_name_problem

from project_paths import (  # noqa: F401  (re-exported: the other skills read these names from here)
    DEFAULT_OUTPUT_ROOT,
    DELIVER_DIRS,
    ProjectError,
    commercial_at,
    fixed_numbering_at,
    deliver_root,
    is_legacy,
    kind_of,
    legacy_at,
    locate,
    output_root,
    relative_to_project,
    resolve_state_root,
    session_dir,
    standard_docs_at,
    state_name,
    summary_path,
)


ROOT = Path(__file__).resolve().parents[1]
MATRIX_FILE = ROOT / "references" / "development-matrix.json"

# Historical document folders. New commercial projects use the scaffold; the state root contains tool data and configuration.
DELIVER_MADE = ("docs/01-需求对接", "docs/02-产品开发", "docs/03-验收交付")
STATE_DIRS = ("data", "data/stages", "config")
# Added in schema 1.1 (client documents, change ledger, acceptance checklist); older projects get them from ``migrate``. Only the folder every project
# uses at once is made up front: data/acceptance appears when the checklist is first written (project-structure.md rule 3, no empty folders in advance).
V11_DIRS = ("data/client",)
SCHEMA_VERSION = "1.2"          # 1.2: two roots (project_paths.py); 1.1 projects have none and keep everything in the project root
# What the project directory's .gitignore starts with: secrets, dependencies, build output, local data.
GITIGNORE_LINES = (".env", ".env.*", "!.env.example", "config/*.local.*", "config/secrets*", "node_modules/", ".venv/", "__pycache__/",
                   "dist/", "build/", "coverage/", "data/users/*", "data/imports/*", "data/exports/*", "data/snapshots/*")
# The part of that list an existing repository can take without surprises (adopt and migrate append the missing lines only).
GITIGNORE_SAFE = (".env", ".env.*", "!.env.example", "node_modules/", "dist/", "build/")
PATHS = {"src": "src", "frontend": "src/frontend", "backend": "src/backend", "shared": "src/shared", "test": "test", "unit": "test/unit", "integration": "test/integration",
         "e2e": "test/e2e", "docs": "docs", "assets": "assets", "infra": "infra", "migrations": "infra/migrations"}       # config/paths.json: where the folders of the project directory are
# Folders of the state root (``raw/<name>`` in a project of the old layout; state_name() gives the right one).
EVIDENCE_DIR = "00-crawl"       # Crawl preflight records: <caller>-<stage>.json and .html; project.json points at the folder
UPLOADS_DIR = "uploads"         # the client's original material
# docs/ has three delivery folders and no folder below them: the PDF and XLSX of the client in 需求对接 and
# 验收交付, the HTML of the development stages in 产品开发. The review pages of the other stages (for your approval and for developers) are internal:
# they live in the state root's reviews/.
REVIEW_DIR = "reviews"
DOC_FOLDERS = {
    "docs/01-需求对接": ((".pdf", ".xlsx"), "需求对接阶段交给客户的 PDF 和 XLSX"),
    "docs/02-产品开发": ((".html",), "开发阶段（架构、前端、后端、实现、测试、发布、运维）的 HTML"),
    "docs/03-验收交付": ((".pdf", ".xlsx"), "交付给客户的 PDF 和 XLSX"),
}
REQUIREMENT_STAGES = ("requirements", "research", "proposal", "client-intake")
DEVELOPMENT_STAGES = ("architecture", "design", "technical-plan", "implementation", "verification", "release", "operations")
DOC_DIRS = {**{stage: "docs/01-需求对接" for stage in REQUIREMENT_STAGES}, **{stage: "docs/02-产品开发" for stage in DEVELOPMENT_STAGES}, "handover": "docs/03-验收交付"}


def expected_doc_folder(stage: str, suffix: str, project: Path | str | None = None) -> str | None:
    """Where a file of this stage and type belongs. The client's PDF and XLSX go to 需求对接 (requirement stages) or 验收交付 (handover and what the
    development stages hand over); the HTML of a development stage goes to 产品开发; the review pages of the other stages go to the state root's
    reviews (``raw/reviews`` in a project of the old layout, which ``project`` tells)."""
    html = suffix.lower() == ".html"
    reviews = state_name(project, REVIEW_DIR) if project is not None else REVIEW_DIR
    if project is not None and commercial_at(project):
        import commercial_workflow as cw
        _, client, development = cw.folders_for(standard_docs_at(project))
        if stage in cw.BATCHES:
            return _stage_defs(project)[stage]["docs_dir"]
        return (reviews if stage == "handover" else development) if html else client
    if project is not None and standard_docs_at(project):
        _, client, development = document_folders(project)
        if stage in REQUIREMENT_STAGES or stage == "handover":
            return reviews if html else client
        if stage in DEVELOPMENT_STAGES:
            return development if html else client
    if stage in REQUIREMENT_STAGES:
        return reviews if html else "docs/01-需求对接"
    if stage == "handover":
        return reviews if html else "docs/03-验收交付"
    if stage in DEVELOPMENT_STAGES:
        return "docs/02-产品开发" if html else "docs/03-验收交付"
    return None


_ORIGINAL = "docs/02-产品开发/00-需求与方案"
_FLAT_V1 = "docs/02-产品开发"
# Where the files of the older layouts go (``migrate`` moves them): the first layout had 00-需求与方案/ and 原型/ below 02-产品开发 and the
# evidence pages in 03-验收交付; the second was flat but put every HTML in 02-产品开发. Folders that are not listed are never guessed.
LAYOUT_MOVES = (
    (f"{_ORIGINAL}/01-需求对接.html", f"{REVIEW_DIR}/01-需求评审.html"),
    (f"{_ORIGINAL}/02-调研结论.html", f"{REVIEW_DIR}/02-调研结论.html"),
    (f"{_ORIGINAL}/03-方案评审.html", f"{REVIEW_DIR}/03-方案评审.html"),
    (f"{_ORIGINAL}/04-业务逻辑确认评审.html", f"{REVIEW_DIR}/04-业务逻辑确认评审.html"),
    (f"{_FLAT_V1}/03-后端设计规范.html", "docs/02-产品开发/05-后端设计规范.html"),
    (f"{_FLAT_V1}/04-实现报告.html", "docs/02-产品开发/06-实现报告.html"),
    (f"{_FLAT_V1}/原型/01-小程序原型.html", "docs/02-产品开发/03-小程序原型.html"),
    (f"{_FLAT_V1}/原型/02-后台原型.html", "docs/02-产品开发/04-后台原型.html"),
    ("docs/03-验收交付/verification-report.html", "docs/02-产品开发/07-验收测试评审.html"),
    ("docs/03-验收交付/release-report.html", "docs/02-产品开发/08-发布评审.html"),
    ("docs/03-验收交付/operations-report.html", "docs/02-产品开发/09-运维评审.html"),
    ("docs/03-验收交付/handover-review.html", f"{REVIEW_DIR}/05-交付评审.html"),
    (f"{_FLAT_V1}/01-需求对接.html", f"{REVIEW_DIR}/01-需求评审.html"),
    (f"{_FLAT_V1}/02-调研结论.html", f"{REVIEW_DIR}/02-调研结论.html"),
    (f"{_FLAT_V1}/03-方案评审.html", f"{REVIEW_DIR}/03-方案评审.html"),
    (f"{_FLAT_V1}/04-业务逻辑确认评审.html", f"{REVIEW_DIR}/04-业务逻辑确认评审.html"),
    (f"{_FLAT_V1}/05-系统架构.html", "docs/02-产品开发/01-系统架构.html"),
    (f"{_FLAT_V1}/06-前端界面设计.html", "docs/02-产品开发/02-前端界面设计.html"),
    (f"{_FLAT_V1}/07-小程序原型.html", "docs/02-产品开发/03-小程序原型.html"),
    (f"{_FLAT_V1}/08-后台原型.html", "docs/02-产品开发/04-后台原型.html"),
    (f"{_FLAT_V1}/09-后端设计规范.html", "docs/02-产品开发/05-后端设计规范.html"),
    (f"{_FLAT_V1}/10-实现报告.html", "docs/02-产品开发/06-实现报告.html"),
    (f"{_FLAT_V1}/11-验收测试评审.html", "docs/02-产品开发/07-验收测试评审.html"),
    (f"{_FLAT_V1}/12-发布评审.html", "docs/02-产品开发/08-发布评审.html"),
    (f"{_FLAT_V1}/13-运维评审.html", "docs/02-产品开发/09-运维评审.html"),
    (f"{_FLAT_V1}/14-交付评审.html", f"{REVIEW_DIR}/05-交付评审.html"),
    # the layout that put the review pages next to the client files (07 to 10 in 需求对接) and the handover review in 验收交付
    ("docs/01-需求对接/07-需求评审.html", f"{REVIEW_DIR}/01-需求评审.html"),
    ("docs/01-需求对接/08-调研结论.html", f"{REVIEW_DIR}/02-调研结论.html"),
    ("docs/01-需求对接/09-方案评审.html", f"{REVIEW_DIR}/03-方案评审.html"),
    ("docs/01-需求对接/10-业务逻辑确认评审.html", f"{REVIEW_DIR}/04-业务逻辑确认评审.html"),
    ("docs/03-验收交付/交付评审.html", f"{REVIEW_DIR}/05-交付评审.html"),
    # the client files got a number in front of them when the requirements document became the first one
    ("docs/01-需求对接/05-需求变更台账.xlsx", "docs/01-需求对接/06-需求变更台账.xlsx"),
    ("docs/01-需求对接/04-业务逻辑确认表-回填.xlsx", "docs/01-需求对接/05-业务逻辑确认表-回填.xlsx"),
    ("docs/01-需求对接/04-业务逻辑确认表.xlsx", "docs/01-需求对接/05-业务逻辑确认表.xlsx"),
    ("docs/01-需求对接/03-功能清单.xlsx", "docs/01-需求对接/04-功能清单.xlsx"),
    ("docs/01-需求对接/02-系统架构图.pdf", "docs/01-需求对接/03-系统架构图.pdf"),
    ("docs/01-需求对接/01-方案说明书.pdf", "docs/01-需求对接/02-方案说明书.pdf"),
    # the handover files had no number in front of them
    ("docs/03-验收交付/使用说明.pdf", "docs/03-验收交付/01-使用说明.pdf"),
    ("docs/03-验收交付/验收清单.xlsx", "docs/03-验收交付/02-验收清单.xlsx"),
    ("docs/03-验收交付/需求变更台账-交付快照.xlsx", "docs/03-验收交付/03-需求变更台账-交付快照.xlsx"),
    ("docs/03-验收交付/验收测试报告.pdf", "docs/03-验收交付/04-验收测试报告.pdf"),
    ("docs/03-验收交付/发布说明.pdf", "docs/03-验收交付/05-发布说明.pdf"),
    ("docs/03-验收交付/运维手册.pdf", "docs/03-验收交付/06-运维手册.pdf"),
    ("docs/03-验收交付/用户协议.pdf", "docs/03-验收交付/07-用户协议.pdf"),
    ("docs/03-验收交付/隐私政策.pdf", "docs/03-验收交付/08-隐私政策.pdf"),
)
# Client originals (a client's own Word, PDF, spreadsheets) are inputs, not deliverables: they live in uploads/ of the state root.
CLIENT_ORIGINALS_DIR = "docs/01-需求对接/00-客户原始资料"
STAGE_STATUSES = {
    "pending",
    "pending-review",
    "in-progress",
    "approved",
    "blocked",
    "rejected",
    "superseded",
    "completed",
}
SECRET_PATTERNS = (
    re.compile(r"sk-(?:proj-)?[A-Za-z0-9_-]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(?:access[_-]?token|auth[_-]?token|bearer|cookie)\s*[:=]\s*[\"']?[A-Za-z0-9._~+/=-]{16,}"),
    re.compile(r"(?i)\b(?:api[_-]?key|client[_-]?secret|password)\s*[:=]\s*[\"']?(?!\$\{|[A-Z][A-Z0-9_]+\b)[A-Za-z0-9._~+/=-]{10,}"),
)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _json_default(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"not JSON serializable: {type(value)!r}")


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(payload, ensure_ascii=False, indent=2, default=_json_default) + "\n"
    temporary_path = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False) as handle:
            temporary_path = Path(handle.name)
            handle.write(content)
        # On Windows, readers and file scanners may briefly prevent replacement.
        for delay in (0.02, 0.05, 0.10, 0.20, None):
            try:
                os.replace(temporary_path, path)
                return
            except PermissionError as error:
                if delay is None or getattr(error, "winerror", None) not in {5, 32, 33}:
                    raise
                sleep(delay)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ProjectError(f"JSON 无法解析: {path}: {exc}") from exc


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _slug(name: str) -> str:
    value = unicodedata.normalize("NFKC", str(name)).strip()
    value = re.sub(r"[^\w\-\u3400-\u9fff]+", "-", value, flags=re.UNICODE)
    value = re.sub(r"-{2,}", "-", value).strip("-")
    return value or "project"


_MATRIX_CACHE: dict[str, Any] = {}


def client_document_files(project=None) -> dict[str, tuple[str, str, str | None]]:
    """The relative output paths and stages of Project's client document writers."""
    files = {}
    stages = _load_matrix()["stages"] if commercial_at(project) else matrix_for(project)["stages"]
    for stage in stages:
        if stage["id"] not in {"requirements", "proposal", "client-intake", "handover"}:
            continue
        for document in stage["documents"]:
            folder, name = document["path"].rsplit("/", 1)
            kind = document["kind"] if document["id"] == "user-manual" else document["id"]
            files[kind] = (folder, name, None if document.get("living") else stage["id"])
    if project is not None and commercial_at(project):
        import commercial_workflow as cw
        for item in _stage_defs(project)["handover"]["documents"]:
            kind = item["kind"] if item["id"] == "user-manual" else item["id"]
            files[kind] = (*item["path"].rsplit("/", 1), "handover")
        files["feature-list-xlsx"] = (cw.CLIENT, "04-功能需求清单.xlsx", "baseline")
        files["change-ledger"] = ("client-docs", "需求变更台账.xlsx", None)
    return files


def _load_matrix() -> dict[str, Any]:
    """The development matrix, read again only when the file changed (it is asked for hundreds of times by one command). Callers read it and do not change it;
    ``load_matrix`` hands out a copy."""
    try:
        stat = MATRIX_FILE.stat()
        key = (str(MATRIX_FILE), stat.st_mtime_ns, stat.st_size)
    except OSError:
        key = None
    if key is not None and _MATRIX_CACHE.get("key") == key:
        return _MATRIX_CACHE["value"]
    matrix = _read_json(MATRIX_FILE)
    if not isinstance(matrix, dict) or not isinstance(matrix.get("stages"), list):
        raise ProjectError(f"开发矩阵无效: {MATRIX_FILE}")
    if key is not None:
        _MATRIX_CACHE.update({"key": key, "value": matrix})
    return matrix


def load_matrix() -> dict[str, Any]:
    """Return a copy of the development matrix for callers and the CLI."""
    return json.loads(json.dumps(_load_matrix(), ensure_ascii=False))


def commercial_matrix(standard=True, fixed=None):
    import commercial_workflow as cw
    legacy = _load_matrix()
    if _MATRIX_CACHE.get("commercial_source") is not legacy:
        _MATRIX_CACHE.update(commercial={}, commercial_source=legacy)
    versions = _MATRIX_CACHE["commercial"]
    key = (standard, standard if fixed is None else fixed)
    if key not in versions:
        versions[key] = cw.matrix(legacy, *key)
    return versions[key]


def matrix_for(project):
    if commercial_at(project):
        return commercial_matrix(standard_docs_at(project), fixed_numbering_at(project))
    legacy = _load_matrix()
    if project is None or not standard_docs_at(project):
        return legacy
    if _MATRIX_CACHE.get("standard_legacy_source") is not legacy:
        from copy import deepcopy

        matrix = deepcopy(legacy)
        for stage in matrix["stages"]:
            for key in ("docs_dir", "client_dir"):
                if stage.get(key):
                    stage[key] = standard_document_path(stage[key])
            for entry in (*stage.get("documents", []), *stage.get("deliverables", [])):
                if entry.get("path"):
                    entry["path"] = standard_document_path(entry["path"])
        _MATRIX_CACHE.update(standard_legacy=matrix, standard_legacy_source=legacy)
    return _MATRIX_CACHE["standard_legacy"]


def document_folders(project: Path | str) -> tuple[str, ...]:
    if commercial_at(project) or standard_docs_at(project):
        from commercial_workflow import folders_for

        return folders_for(standard_docs_at(project))
    return DELIVER_MADE


def standard_document_path(path: str) -> str:
    """Map a historical matrix path while retaining the existing approval order."""
    from commercial_workflow import CLIENT, DEVELOPMENT

    folder, _, filename = path.rpartition("/")
    if path in DELIVER_MADE:
        return DEVELOPMENT if path == DELIVER_MADE[1] else CLIENT
    if folder == DELIVER_MADE[0]:
        if filename == "05-业务逻辑确认表-回填.xlsx":
            return f"uploads/{filename}"
        return f"{CLIENT}/{filename}"
    if folder == DELIVER_MADE[1]:
        return f"{DEVELOPMENT}/{filename}"
    if folder == DELIVER_MADE[2]:
        number, separator, title = filename.partition("-")
        if separator and number.isdecimal():
            return f"{CLIENT}/{int(number) + 6:02d}-{title}"
    return path


def _stage_defs(project=None) -> dict[str, dict[str, Any]]:
    return {str(item["id"]): item for item in matrix_for(project)["stages"]}


def _project_root(project: Path | str) -> Path:
    """The state root of a project given as its state root, its session directory or its project directory (project_paths.resolve_state_root)."""
    return resolve_state_root(project)


def _manifest_path(project: Path) -> Path:
    return project / "project.json"


def load_project(project: Path | str) -> dict[str, Any]:
    root = _project_root(project)
    manifest = _read_json(_manifest_path(root))
    if not isinstance(manifest, dict):
        raise ProjectError(f"不是 Luz 项目目录（缺少 project.json）: {root}")
    return manifest


def _save_manifest(project: Path, manifest: dict[str, Any]) -> None:
    manifest["updated_at"] = now_iso()
    _write_json(_manifest_path(project), manifest)
    _write_json(project / "MANIFEST.json", manifest)
    # data/project.json is intentionally a mirror so data exports can be moved
    # independently while retaining the project identity.
    _write_json(project / "data" / "project.json", manifest)


def _design_prototypes(root: Path | None) -> list[dict[str, Any]]:
    """The prototypes the design document of the project declares: one per ``prototype`` block, named after the front end (the tab title)."""
    if root is None:
        return []
    spec = _read_json(root / "data" / "stages" / "design.json", None)
    found: list[dict[str, Any]] = []
    for tab in (spec.get("tabs") if isinstance(spec, dict) else None) or []:
        for section in (tab.get("sections") or []) if isinstance(tab, dict) else []:
            for block in (section.get("blocks") or []) if isinstance(section, dict) else []:
                if isinstance(block, dict) and block.get("type") == "prototype" and str(block.get("file", "")).strip():
                    file = str(block["file"]).replace(chr(92), "/").strip()
                    if standard_docs_at(root):
                        file = standard_document_path(file)
                    name = str(tab.get("title") or block.get("title") or Path(file).stem)
                    number = re.match(r"(\d+)-", Path(file).name)
                    found.append({"id": f"prototype-{number.group(1) if number else len(found) + 1}", "name": f"{name}可交互原型", "audience": "dev", "format": "html", "kind": "prototype",
                                  "required": True, "path": file, "frontend": name})
    return found


def stage_deliverables(root: Path | None, item: dict[str, Any]) -> list[dict[str, Any]]:
    """The deliverables of a stage. Those of the matrix, except that the design stage lists one prototype per front end of the project's own design
    document (data/stages/design.json: a phone page and a back office give 03-手机原型 and 04-后台原型, a mini program gives 03-小程序原型);
    without that document the matrix default stands. Paths are relative to the root they belong to (docs/... to the project directory, reviews/...
    to the state root); a project of the old layout keeps its review pages under raw/."""
    base = [dict(d) for d in item.get("deliverables", [])]
    found = _design_prototypes(root) if item.get("id") == "design" and not item.get("approval") == "user-batch" else []
    if found:
        first = next((i for i, d in enumerate(base) if d.get("kind") == "prototype"), len(base))
        base = [d for d in base[:first] if d.get("kind") != "prototype"] + found + [d for d in base[first:] if d.get("kind") != "prototype"]
    if root is not None and legacy_at(root):
        for d in base:
            if str(d.get("path", "")).startswith(REVIEW_DIR + "/"):
                d["path"] = "raw/" + str(d["path"])
    return base


def _empty_stage(item: dict[str, Any], current: bool = False, root: Path | None = None) -> dict[str, Any]:
    return {
        "id": item["id"],
        "name": item.get("name", item["id"]),
        "owner": item.get("owner", "luz-project"),
        "contributors": list(item.get("contributors", [])),
        "docs_dir": item.get("docs_dir", DOC_DIRS.get(item["id"], "docs")),
        "required_inputs": list(item.get("required_inputs", [])),
        "outputs": list(item.get("outputs", [])),
        "crawl_focus": item.get("crawl_focus", ""),
        "approval": item.get("approval"),
        "next": item.get("next"),
        "failure_route": item.get("failure_route", item["id"]),
        "status": "in-progress" if current else "pending",
        "artifact_ids": [],
        "approval_id": None,
        "approved_hashes": {},
        "approved_sources": {},
        "client_dir": item.get("client_dir"),
        "deliverables": stage_deliverables(root, item),
        "standard": item.get("standard"),
        "rule_cards": list(item.get("rule_cards", [])),
        "updated_at": now_iso(),
    }


def schema_at_least(manifest: dict[str, Any], version: str) -> bool:
    def key(value: str) -> tuple[int, ...]:
        return tuple(int(x) for x in re.findall(r"\d+", str(value or "0")))
    return key(manifest.get("schema_version", "1.0")) >= key(version)


def _write_initial_file(path: Path, content: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(content, encoding="utf-8")


def _number_of(project_dir: Path) -> int:
    match = re.match(r"^(\d{3,})-", project_dir.name)
    return int(match.group(1)) if match else 1


def _session_for(project_dir: Path, output: Path | str) -> Path:
    """Use the actual project directory name for its session lookup."""
    if not project_dir.name:
        raise ProjectError(f"项目目录需指向文件系统根下的目录: {project_dir}")
    parent = Path(output).expanduser()
    if not parent.is_absolute():
        parent = Path.cwd() / parent
    return parent.resolve() / project_dir.name


def _project_dir(path: Path | str) -> Path:
    folder = Path(path).expanduser()
    if not folder.is_absolute():
        folder = Path.cwd() / folder
    return folder.resolve()


def _new_manifest(name: str, project_dir: Path, stages: list[dict[str, Any]], repository: str | None, approval_model: str = "document") -> dict[str, Any]:
    number = _number_of(project_dir)
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "project_id": f"PROJECT-{number:03d}",
        "name": str(name).strip(),
        "slug": _slug(name),
        "status": "draft",
        "current_stage": stages[0]["id"] if stages else None,
        "repository": repository,
        "deliver_root": str(project_dir),
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "crawl": {
            "task_id": None,
            "task_root": None,
            "evidence_index": EVIDENCE_DIR,
            "reuse_policy": "reuse-within-project",
        },
        "stages": stages,
        "policies": {
            "html_generated": True,
            "require_user_approval": True,
            "secret_values_in_artifacts": False,
            "production_data_in_project": False,
        },
    }
    if approval_model == "document":
        # The user approves the files of docs/ one at a time; "mode": "blanket" is for the user to set explicitly (references/project-mode.md), never a default.
        manifest["approval_policy"] = {"model": "document", "mode": "user"}
    return manifest


def _write_state_files(state: Path, manifest: dict[str, Any]) -> None:
    """The files every project's state root starts with (an existing file is not touched)."""
    for relative in (*STATE_DIRS, *V11_DIRS):
        (state / relative).mkdir(parents=True, exist_ok=True)
    _write_json(state / "project.json", manifest)
    _write_json(state / "MANIFEST.json", manifest)
    _write_json(state / "data" / "project.json", manifest)
    for path, payload in (
        (state / "APPROVALS.json", {"schema_version": "1.0", "approvals": []}),
        (state / "data" / "artifacts.json", []),
        (state / "data" / "ops" / "checks.json", []),
        (state / "data" / "changes.json", {"schema_version": "1.0", "changes": []}),
        (state / "config" / "documents.json", {"theme": None, "estimate": default_estimate(),
                                               "note": "theme：客户文档主题，按本项目行业和受众选择（Luz-Design 的主题表），运行 project.py client theme 设置；"
                                                       "estimate：人日与报价开关，默认都不写，用户明确要求才打开，运行 project.py client estimate 带上谁要求、何时、原话"}),
        (state / "config" / "keys.example.json", {"api_key_env": "", "secret_ref": ""}),
    ):
        if not path.exists():
            _write_json(path, payload)


def create_project(name: str, project_dir: Path | str, output: Path | str, repository: str | None = None,
                   approval_model: str | None = None, *, ui_mode: str = "component-reuse",
                   workflow: str | None = None, summary: str | None = None) -> Path:
    """Create a project: its Luz-Project session ``<output>/<项目目录名>`` (a ``raw`` folder, the state root, and the summary page) and its
    project directory. Default to the commercial workflow. Existing callers explicitly selecting the old
    approval_model keep their matrix. Use workflow='legacy' to request it directly."""
    if not str(name).strip():
        raise ProjectError("项目名称不能为空")
    if ui_mode not in {"component-reuse", "source-locked"}:
        raise ProjectError("ui_mode 只能是 component-reuse 或 source-locked")
    deliver = _project_dir(project_dir)
    if (deliver / "project.json").is_file():
        raise ProjectError(f"{deliver} 是旧布局的项目（有 project.json）：用 project.py migrate 迁移，不要再 init")
    session = _session_for(deliver, output)
    state = session / "raw"
    if (state / "project.json").exists():
        raise ProjectError(f"这个项目已经有会话: {session}")
    import commercial_workflow as cw
    workflow = workflow or ("legacy" if approval_model is not None else cw.WORKFLOW)
    workflow = cw.WORKFLOW if workflow == "commercial" else workflow
    if workflow == cw.WORKFLOW and approval_model not in {None, "document"}:
        raise ProjectError("商业项目按批次和文档确认，不能使用旧阶段审批模型")
    approval_model = approval_model or "document"
    if workflow not in {"legacy", cw.WORKFLOW}:
        raise ProjectError(f"未知项目流程: {workflow}")
    from project_scaffold import TEMPLATE, create_scaffold, render_readme, write_missing_readme
    standard = cw.existing_standard_docs(deliver) if workflow == cw.WORKFLOW else False
    if workflow == cw.WORKFLOW and not deliver.exists():
        create_scaffold(name, deliver, summary=summary)
    else:
        readme = render_readme(name, summary)
        deliver.mkdir(parents=True, exist_ok=True)
        write_missing_readme(deliver, readme)
    state.mkdir(parents=True, exist_ok=True)
    for relative in (cw.folders_for(standard) if workflow == cw.WORKFLOW else DELIVER_MADE):
        (deliver / relative).mkdir(parents=True, exist_ok=True)
    matrix = commercial_matrix(standard) if workflow == cw.WORKFLOW else _load_matrix()
    stages = [_empty_stage(item, current=(index == 0), root=state) for index, item in enumerate(matrix["stages"])]
    manifest = _new_manifest(name, deliver, stages, repository, approval_model)
    if workflow == cw.WORKFLOW:
        manifest["workflow"] = workflow
        if standard:
            manifest["document_layout"] = STANDARD_DOC_LAYOUT
            manifest["document_numbering"] = FIXED_DOCUMENT_NUMBERING
    manifest["ui_mode"] = ui_mode
    if ui_mode == "component-reuse":
        manifest["ui_requirements_version"] = 2
    _write_state_files(state, manifest)
    _write_json(state / "config" / "paths.json", dict(PATHS))
    ignore = (TEMPLATE / ".gitignore").read_text(encoding="utf-8") if standard else "\n".join(GITIGNORE_LINES) + "\n"
    _write_initial_file(deliver / ".gitignore", ignore)
    _write_initial_file(deliver / ".env.example", "# Set values locally; never commit the real .env.\nAPP_ENV=local\nAPI_BASE_URL=\nSERVICE_API_KEY=\n")
    render_project(state)                 # the summary page makes a newly created project immediately reviewable
    return state


def _artifacts_path(project: Path) -> Path:
    return project / "data" / "artifacts.json"


def _load_artifacts(project: Path) -> list[dict[str, Any]]:
    value = _read_json(_artifacts_path(project), [])
    if not isinstance(value, list):
        raise ProjectError(f"artifacts.json 必须是数组: {_artifacts_path(project)}")
    return value


def _save_artifacts(project: Path, artifacts: list[dict[str, Any]]) -> None:
    _write_json(_artifacts_path(project), artifacts)


def _next_id(items: Iterable[dict[str, Any]], prefix: str) -> str:
    highest = 0
    for item in items:
        value = str(item.get("id") or item.get("artifact_id") or "")
        match = re.search(r"(\d+)$", value)
        if match:
            highest = max(highest, int(match.group(1)))
    return f"{prefix}-{highest + 1:03d}"


def artifact_id_errors(manifest: dict[str, Any], artifacts: list[dict[str, Any]]) -> list[str]:
    """An artifact number names exactly one registered file: no number twice in the register, none twice in a stage's list, none in two stages."""
    errors: list[str] = []
    for artifact_id, count in Counter(str(a.get("id")) for a in artifacts).items():
        if count > 1:
            errors.append(f"产物编号重复: {artifact_id} 在 data/artifacts.json 里登记了 {count} 次")
    owners: dict[str, list[str]] = {}
    for stage in manifest.get("stages", []):
        for artifact_id, count in Counter(str(i) for i in stage.get("artifact_ids") or []).items():
            owners.setdefault(artifact_id, []).append(str(stage.get("id")))
            if count > 1:
                errors.append(f"产物编号重复: 阶段 {stage.get('id')} 的 artifact_ids 里 {artifact_id} 登记了 {count} 次（project.py migrate 去掉重复的编号）")
    for artifact_id, stages in owners.items():
        if len(stages) > 1:
            errors.append(f"产物编号重复: {artifact_id} 同时属于阶段 {'、'.join(stages)}")
    return errors


def _next_artifact_id(root: Path, manifest: dict[str, Any], artifacts: list[dict[str, Any]]) -> str:
    """The next ART number. A number an approval, a stage or the register has ever used is not handed out again, even after its file was removed."""
    used: list[dict[str, Any]] = [{"id": str(a.get("id"))} for a in artifacts]
    for stage in manifest.get("stages", []):
        used += [{"id": str(i)} for i in [*(stage.get("artifact_ids") or []), *((stage.get("approved_hashes") or {}).keys())]]
    ledger = _read_json(root / "APPROVALS.json", {})
    for approval in (ledger.get("approvals") if isinstance(ledger, dict) else None) or []:
        used += [{"id": str(i)} for i in (approval.get("artifact_hashes") or {}).keys()]
    return _next_id(used, "ART")


def _safe_relative(root: Path, path: Path | str) -> tuple[Path, str]:
    """The absolute path and the project-relative form of an artifact. A relative path is read as project-relative (docs/... in the project
    directory, everything else in the state root); an absolute one must be inside either root."""
    candidate = locate(root, path).resolve()
    return candidate, relative_to_project(root, candidate)


def stage_document_path(stage: str, project: Path | str | None = None) -> str:
    """The project-relative path of the developer document of a stage, from its deliverable in the matrix (a project of the old layout keeps its
    review pages under raw/, which ``project`` tells)."""
    for item in matrix_for(project)["stages"]:
        if item["id"] == stage:
            pages = [d for d in item.get("deliverables", []) if d.get("format") == "html"]
            pages.sort(key=lambda d: d.get("audience") != "dev")               # the developer document first, then Luz-Ops' page
            if pages:
                path = str(pages[0]["path"])
                return state_name(project, path) if project is not None and path.startswith(REVIEW_DIR + "/") else path
    raise ProjectError(f"阶段 {stage} 在开发矩阵里没有开发文档")


def evidence_dir(project: Path | str, manifest: dict[str, Any] | None = None) -> str:
    """The folder of the Crawl preflight records, relative to the state root: ``crawl.evidence_index`` of project.json (``00-crawl``; ``raw/00-crawl`` in a
    project of the old layout); the default when the index is missing or is a file."""
    index = str(((manifest or load_project(project)).get("crawl") or {}).get("evidence_index") or "").replace(chr(92), "/").strip("/")
    return index if index and not index.lower().endswith(".json") else state_name(project, EVIDENCE_DIR)


def require_crawl(project: Path | str, stage: str, *, for_draft: bool = False) -> None:
    """A document of a stage is generated only after that stage's Crawl preflight is complete: real search and body reading,
    then the supplement (sources, conclusions, where each is used, adoption decision, uncovered scope) and ``check``.

    ``for_draft`` is reserved for process-JSON scaffolds: these need preparation
    but are themselves inputs to the specialist step. Formal file writers
    always use the default gate, including completed specialist output.
    """
    root = _project_root(project)
    manifest = load_project(root)
    if (manifest.get("approval_policy") or {}).get("model") == "document":
        # Draft data precede specialist completion. Formal files require that
        # completion as well as the prepare steps; neither route skips Crawl.
        import flow_steps
        errors = flow_steps.preparation_errors(root, stage) if for_draft else flow_steps.generation_errors(root, stage)
        if errors:
            raise ProjectError(f"生成 {stage} 阶段的文件前，前面的内部步骤必须先完成（缺哪一步见 project.py checklist <项目> {stage}；含 Luz-Crawl 前置检索 run → 读正文 → conclude → check）: " + "; ".join(errors))
        return
    from project_crawl_gate import crawl_errors
    errors = crawl_errors(root, stage, caller=_stage_record(manifest, stage)["owner"])
    if errors:
        raise ProjectError(f"生成 {stage} 阶段的文档前必须先用 Luz-Crawl 取得足够的信息（run → 读正文 → conclude → check）: " + "; ".join(errors))


def _stage_record(manifest: dict[str, Any], stage: str) -> dict[str, Any]:
    for item in manifest.get("stages", []):
        if item.get("id") == stage:
            return item
    raise ProjectError(f"未知开发阶段: {stage}")


def _invalidate_downstream(manifest: dict[str, Any], stage: str) -> None:
    ids = [item["id"] for item in manifest["stages"]]
    try:
        position = ids.index(stage)
    except ValueError:
        return
    for downstream in ids[position + 1 :]:
        record = _stage_record(manifest, downstream)
        if record.get("artifact_ids") or record.get("approval_id"):
            record["status"] = "superseded"
        elif record.get("status") not in {"blocked", "rejected"}:
            record["status"] = "pending"
        record["approval_id"] = None
        record["approved_hashes"] = {}
        record["approved_sources"] = {}
        record["updated_at"] = now_iso()
    current = _stage_record(manifest, stage)
    current["status"] = "pending-review"
    current["approval_id"] = None
    current["approved_hashes"] = {}
    current["approved_sources"] = {}
    current["updated_at"] = now_iso()
    manifest["current_stage"] = stage
    manifest["status"] = "active"


def register_artifact(
    project: Path | str,
    stage: str,
    artifact: Path | str,
    kind: str,
    source_ids: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Register an artifact and invalidate approvals when its content changes."""
    root = _project_root(project)
    manifest = load_project(root)
    stage_record = _stage_record(manifest, stage)
    path, relative = _safe_relative(root, artifact)
    if commercial_at(root):
        from commercial_workflow import folders_for
        if relative.startswith(folders_for(standard_docs_at(root))[0] + "/"):
            raise ProjectError("客户原件保留在原始文件目录，不登记为项目生成的阶段产物")
    parts = Path(relative).parts
    if fixed_numbering_at(root) and len(parts) == 3 and parts[0] == "docs":
        if problem := document_name_problem(parts[1], path.stem):
            raise ProjectError(f"{relative}：{problem}")
    if not path.is_file():
        raise ProjectError(f"产物不存在: {path}")
    source_list = list(dict.fromkeys(str(item) for item in (source_ids or []) if str(item).strip()))
    artifacts = _load_artifacts(root)
    clashes = artifact_id_errors(manifest, artifacts)
    if clashes:
        raise ProjectError("产物登记表里有重复的编号，先修复再登记（" + "；".join(clashes[:3]) + "）")
    digest = sha256_file(path)
    existing = next((item for item in artifacts if item.get("stage") == stage and item.get("path") == relative), None)
    changed = existing is None or existing.get("sha256") != digest
    if existing is None:
        record = {
            "id": _next_artifact_id(root, manifest, artifacts),
            "project_id": manifest["project_id"],
            "stage": stage,
            "path": relative,
            "kind": str(kind),
            "source_ids": source_list,
            "sha256": digest,
            "version": 1,
            "registered_at": now_iso(),
            "updated_at": now_iso(),
        }
        artifacts.append(record)
        stage_record.setdefault("artifact_ids", []).append(record["id"])
    else:
        record = existing
        if changed:
            record["version"] = int(record.get("version", 1)) + 1
        record.update({"kind": str(kind), "source_ids": source_list, "sha256": digest, "updated_at": now_iso()})
    _save_artifacts(root, artifacts)
    if (manifest.get("approval_policy") or {}).get("model") == "document":
        # what an approval rests on is hashes: a changed file voids its own record and, through ``upstream``, the records after it (approval_docs.py)
        if stage_record.get("status") == "pending":
            stage_record["status"] = "pending-review"
            manifest["status"] = "active"
        stage_record["updated_at"] = now_iso()
        import approval_docs
        approval_docs.refresh(root, manifest)         # saves the manifest
        return dict(record)
    if changed and (stage_record.get("status") in {"approved", "completed"} or stage_record.get("approval_id")):
        _invalidate_downstream(manifest, stage)
    elif stage_record.get("status") == "pending":
        stage_record["status"] = "pending-review"
        manifest["status"] = "active"
        # Preparing a later artifact must not skip the current user's gate.
        if not manifest.get("current_stage"):
            manifest["current_stage"] = stage
    stage_record["updated_at"] = now_iso()
    _save_manifest(root, manifest)
    return dict(record)


def unregister_artifacts(project: Path | str, kinds: Iterable[str], *, delete_files: bool = True) -> list[str]:
    """Drop registered artifacts of the given kinds (and their files); used when a deliverable is retired."""
    root = _project_root(project)
    manifest = load_project(root)
    kinds = set(kinds)
    artifacts = _load_artifacts(root)
    gone = [a for a in artifacts if a.get("kind") in kinds]
    if not gone:
        return []
    keep = [a for a in artifacts if a.get("kind") not in kinds]
    _save_artifacts(root, keep)
    ids = {a["id"] for a in gone}
    for stage in manifest.get("stages", []):
        stage["artifact_ids"] = [i for i in stage.get("artifact_ids", []) if i not in ids]
        stage["approved_hashes"] = {k: v for k, v in (stage.get("approved_hashes") or {}).items() if k not in ids}
    _save_manifest(root, manifest)
    removed = []
    for a in gone:
        path = locate(root, a["path"])
        if delete_files and path.is_file():
            path.unlink()
        removed.append(a["path"])
    return removed


def _load_approvals(project: Path) -> dict[str, Any]:
    value = _read_json(project / "APPROVALS.json", {"schema_version": "1.0", "approvals": []})
    if not isinstance(value, dict) or not isinstance(value.get("approvals"), list):
        raise ProjectError("APPROVALS.json 格式无效")
    return value


def recover_crawl_binding(project: Path | str, change_id: str, note: str) -> dict[str, Any]:
    """Restore a missing legacy binding using the current, verified research stage."""
    import client_flow
    import flow_steps
    from project_crawl_gate import crawl_errors, stage_record as crawl_record_path

    root = _project_root(project)
    manifest = load_project(root)
    if (manifest.get("approval_policy") or {}).get("model") != "document" or manifest.get("current_stage") != "research":
        raise ProjectError("归档恢复仅适用于处于调研阶段的既有逐文件项目")
    if not note.strip():
        raise ProjectError("归档恢复需要记录用户明确授权的原话")
    bound_task = manifest["crawl"].get("task_root")
    if not bound_task or Path(bound_task).exists() or Path(bound_task).is_symlink():
        raise ProjectError("只有原归档路径确实不存在时才可恢复绑定")
    change = next((item for item in client_flow._ledger(root)["changes"] if item.get("id") == change_id), None)
    if (not change or change.get("category") != "范围" or change.get("status") != "已确认"
            or not change.get("confirmed_by") or "requirements" not in change.get("reopened", [])):
        raise ProjectError("归档恢复需要已确认且已重开需求阶段的范围变更")

    stage = "research"
    caller = _stage_record(manifest, stage)["owner"]
    record_path = crawl_record_path(root, manifest, stage)
    errors = crawl_errors(root, stage, caller=caller)
    if errors:
        raise ProjectError("本次调研证据未通过: " + "; ".join(errors))
    record = _read_json(record_path)
    if record.get("research_mode") == "local" or not record.get("task_root"):
        raise ProjectError("归档恢复需要本阶段已完成校验的联网任务")
    errors = flow_steps.internal_errors(root, stage)
    if errors:
        raise ProjectError("归档恢复前需完成调研阶段的内部检查: " + "; ".join(errors))

    new_task = str(Path(record["task_root"]).resolve())
    manifest = load_project(root)
    crawl = manifest["crawl"]
    if crawl.get("task_root") != bound_task or manifest.get("current_stage") != stage or Path(bound_task).exists():
        raise ProjectError("项目阶段或原归档状态已变化，请重新核对归档绑定")
    history = crawl.setdefault("task_history", [])
    if any(item.get("change") == change_id for item in history):
        raise ProjectError("此范围变更已有归档绑定记录")
    entry = {"change": change_id, "previous_task": bound_task, "new_task": new_task, "at": now_iso(),
             "stage": stage, "reason": "missing-archive-recovery", "note": note,
             "evidence_sha256": sha256_file(record_path)}
    history.append(entry)
    crawl["task_root"] = new_task
    crawl["task_id"] = None
    _save_manifest(root, manifest)
    return entry


def _register_evidence(root: Path, stage: str) -> None:
    """Register the evidence record, plus the conclusion and shared task for online research."""
    manifest = load_project(root)
    stage_record = _stage_record(manifest, stage)
    from project_crawl_gate import crawl_errors, stage_record as crawl_record_path
    research_errors = crawl_errors(root, stage, caller=stage_record["owner"])
    if research_errors:
        raise ProjectError("; ".join(research_errors))
    preflight = crawl_record_path(root, manifest, stage)
    record = _read_json(preflight)
    if record.get("research_mode") == "local":
        register_artifact(root, stage, preflight, "research-evidence")
        return
    conclusion = preflight.with_suffix(".html")
    if not conclusion.is_file():
        raise ProjectError("缺少前置检索结论 HTML，请先 conclude")
    task_root = str(Path(record["task_root"]).resolve())
    bound_task = manifest["crawl"].get("task_root")
    if bound_task and str(Path(bound_task).resolve()) != task_root:
        from commercial_workflow import scope_research_change
        change = scope_research_change(root, stage)
        if change is None:
            raise ProjectError("同一项目必须复用绑定的 Crawl 任务，不能换成另一项需求的记录")
        manifest["crawl"].setdefault("task_history", []).append({
            "change": change["id"], "previous_task": bound_task, "new_task": task_root, "at": now_iso()})
    manifest["crawl"]["task_root"] = task_root
    _save_manifest(root, manifest)
    for path in (preflight, conclusion):
        register_artifact(root, stage, path, "research-evidence")


def approve_stage(project: Path | str, stage: str, note: str = "", approver: str = "") -> dict[str, Any]:
    root = _project_root(project)
    manifest = load_project(root)
    stage_record = _stage_record(manifest, stage)
    if (manifest.get("approval_policy") or {}).get("model") == "document":
        import approval_docs
        return approval_docs.approve_stage_level(root, stage, note, approver)
    if not str(note).strip() or not str(approver).strip():
        raise ProjectError("审批说明和审批人不能为空")
    stage_ids = [str(item["id"]) for item in _load_matrix()["stages"]]
    current_index = stage_ids.index(stage)
    prior = {str(item.get("id")): item for item in manifest.get("stages", [])}
    incomplete = [item_id for item_id in stage_ids[:current_index] if prior.get(item_id, {}).get("status") not in {"approved", "completed"}]
    if incomplete:
        raise ProjectError(f"阶段 {stage} 的前置审批尚未完成: {', '.join(incomplete)}")
    _register_evidence(root, stage)
    manifest = load_project(root)
    stage_record = _stage_record(manifest, stage)
    errors = gate_stage(root, stage)
    if errors:
        raise ProjectError("阶段门禁未通过: " + "; ".join(errors))
    artifacts = _load_artifacts(root)
    current = [item for item in artifacts if item.get("stage") == stage]
    if not current:
        raise ProjectError(f"阶段 {stage} 尚无可审批产物")
    if not any(str(item.get("path", "")).endswith(".html") and item.get("kind") != "research-evidence" for item in current):
        raise ProjectError("阶段缺少可审阅的 HTML，不能只审批数据文件")
    import dev_documents
    if dev_documents.has_standard(stage):
        spec = _read_json(root / "data" / "stages" / f"{stage}.json", {})
        errors = dev_documents.validate(stage, spec, root) + dev_documents.source_binding_errors(stage, spec, root)
        if errors or not any(a.get("kind") in {"architecture-spec", "stage-spec"} for a in current):
            raise ProjectError("这份开发文档没有通过 references/dev-documents.md 的标准，不能审批: " + "; ".join(errors or ["没有登记文档数据"]))
    if schema_at_least(manifest, "1.1"):
        import client_flow
        problems = client_flow.stage_checks(root, stage)
        if problems:
            raise ProjectError("客户文档/变更门禁未通过: " + "; ".join(problems))
    hashes: dict[str, str] = {}
    for item in current:
        path = locate(root, str(item["path"]))
        if not path.is_file():
            raise ProjectError(f"阶段产物不存在: {path}")
        digest = sha256_file(path)
        if digest != item.get("sha256"):
            raise ProjectError(f"阶段产物已变化，请重新登记: {item['path']}")
        hashes[str(item["id"])] = digest
    ledger = _load_approvals(root)
    approval = {
        "id": _next_id(ledger["approvals"], "APPROVAL"),
        "project_id": manifest["project_id"],
        "stage": stage,
        "status": "approved",
        "note": str(note).strip(),
        "approver": str(approver).strip(),
        "approved_at": now_iso(),
        "artifact_hashes": hashes,
    }
    ledger["approvals"].append(approval)
    _write_json(root / "APPROVALS.json", ledger)
    stage_record["status"] = "approved"
    stage_record["approval_id"] = approval["id"]
    stage_record["approved_hashes"] = hashes
    if schema_at_least(manifest, "1.1"):
        import client_flow
        stage_record["approved_sources"] = client_flow.tracked_hashes(root, stage)
    stage_record["updated_at"] = now_iso()
    next_stage = _stage_record(manifest, stage).get("next")
    if next_stage:
        manifest["current_stage"] = next_stage
        next_record = _stage_record(manifest, next_stage)
        if next_record.get("status") in {"pending", "superseded"}:
            next_record["status"] = "in-progress"
            next_record["updated_at"] = now_iso()
        manifest["status"] = "active"
    else:
        manifest["current_stage"] = stage
        manifest["status"] = "completed"
        stage_record["status"] = "completed"
    _save_manifest(root, manifest)
    return dict(approval)


def _display(value: Any) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, (list, tuple)):
        return "、".join(_display(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


STATUS_LABELS = {"pending": "待开始", "pending-review": "待审阅", "in-progress": "进行中", "approved": "已批准", "blocked": "已阻断", "rejected": "已退回",
                 "superseded": "已失效", "completed": "已完成", "draft": "草稿", "active": "进行中", "archived": "已归档"}
STAGE_ICONS = {"requirements": "flag", "research": "search", "proposal": "file", "client-intake": "inbox", "architecture": "layers", "design": "pen", "technical-plan": "settings",
               "implementation": "package", "verification": "check", "release": "bolt", "operations": "server", "handover": "book", "project": "grid"}


def doc_theme(project: Path | str | None) -> str:
    """Review pages use the project's document theme; before one is chosen they use the neutral graphite theme."""
    if project is not None:
        value = _read_json(_project_root(project) / "config" / "documents.json", {}) or {}
        if value.get("theme"):
            return str(value["theme"])
    return "b2b-graphite"


def _html_page(
    *,
    project_id: str,
    document_id: str,
    stage: str,
    status: str,
    version: str,
    title: str,
    body: str,
    theme: str = "b2b-graphite",
) -> str:
    """Developer-facing review page, rendered by Luz-Design: icon before the title and each section, theme tokens, one font."""
    attrs = (f'data-project-id="{html.escape(project_id, quote=True)}" data-document-id="{html.escape(document_id, quote=True)}" data-stage="{html.escape(stage, quote=True)}" '
             f'data-status="{html.escape(status, quote=True)}" data-version="{html.escape(version, quote=True)}"')
    import sys

    design = ROOT.parent / "Luz-Design" / "scripts"
    if str(design) not in sys.path:
        sys.path.insert(0, str(design))
    import showcase  # type: ignore

    import reading_style

    return reading_style.apply(showcase.page(title, theme, body, icon=STAGE_ICONS.get(stage, "file"), html_attrs=attrs, formal=True))


def render_project(project: Path | str) -> list[Path]:
    """Write the summary page of the project (``<会话>/<项目目录名>.html``): the results with their place in the project directory, the stages with their
    approvals, the sessions of the other skills. A project of the old layout has no session yet: nothing is written until ``migrate``."""
    root = _project_root(project)
    import project_summary

    page = project_summary.render_summary(root)
    return [page] if page else []


def layout_errors(project: Path | str) -> list[str]:
    """The project directory holds results only: what check_output_layout.py's project check finds (a source or process file, a folder or file in
    docs that does not belong, a document that violates the naming rule). A project of the old layout still has its tool files in the project root:
    only the rules of docs/ apply to it, and the numbering is left for ``migrate``."""
    import check_output_layout

    root = _project_root(project)
    record = load_project(root).get("policies", {}).get("implementation_research_note")
    keep_research_note = (isinstance(record, dict)
                          and record.get("path") == check_output_layout.IMPLEMENTATION_RESEARCH_NOTE.as_posix()
                          and isinstance(record.get("note"), str) and bool(record["note"].strip()))
    errors, _notes = check_output_layout.check_project(
        deliver_root(root), commercial=commercial_at(root) or standard_docs_at(root), standard_docs=standard_docs_at(root),
        fixed_numbering=fixed_numbering_at(root),
        keep_research_note=keep_research_note,
    )
    if is_legacy(root):
        errors = [e for e in errors if e.startswith("docs") and "应以两位序号开头" not in e]
    return [f"目录约定：{e}" for e in errors]


def configure_layout(project: Path | str, research_note: str | None, note: str | None) -> dict[str, Any]:
    from check_output_layout import IMPLEMENTATION_RESEARCH_NOTE, is_local_research_note

    root = _project_root(project)
    manifest = load_project(root)
    policies = manifest.setdefault("policies", {})
    key = "implementation_research_note"
    if research_note == "keep":
        evidence = (note or "").strip()
        if not evidence:
            raise ProjectError("登记工程调研索引须用 --note 记录用户要求或原件出处")
        if not is_local_research_note(deliver_root(root) / IMPLEMENTATION_RESEARCH_NOTE):
            raise ProjectError("工程调研索引须为项目 docs/research.md 下的普通文件")
        previous = policies.get(key)
        if not isinstance(previous, dict) or previous.get("note") != evidence or previous.get("path") != IMPLEMENTATION_RESEARCH_NOTE.as_posix():
            policies[key] = {"path": IMPLEMENTATION_RESEARCH_NOTE.as_posix(), "note": evidence, "recorded_at": now_iso()}
            _save_manifest(root, manifest)
    elif research_note == "default" and key in policies:
        policies.pop(key)
        _save_manifest(root, manifest)
    errors = layout_errors(root)
    return {"ok": not errors, "research_note": policies.get(key), "errors": errors}


def session_errors(project: Path | str) -> list[str]:
    """The session of a project (its folder name, ``raw``, the summary page) by check_output_layout.py's session check."""
    import check_output_layout

    session = session_dir(project)
    if session is None:
        return []
    errors, _notes = check_output_layout.check_session(session, False)
    return [f"会话目录：{e}" for e in errors]


def placement_errors(artifacts: list[dict[str, Any]], project: Path | str | None = None) -> list[str]:
    """A registered document sits in the folder its stage names: a requirement page in the state root's reviews, a development page in 产品开发."""
    errors: list[str] = []
    reviews = state_name(project, REVIEW_DIR) if project is not None else REVIEW_DIR
    for item in artifacts:
        rel = str(item.get("path", "")).replace(chr(92), "/")
        parts = rel.split("/")
        if len(parts) >= 3 and parts[0] == "docs":
            folder = f"{parts[0]}/{parts[1]}"
        elif rel.startswith(reviews + "/"):
            folder = reviews
        else:
            continue
        expected = expected_doc_folder(str(item.get("stage", "")), Path(rel).suffix, project)
        if expected and folder != expected:
            errors.append(f"目录约定：{item.get('stage')} 阶段的 {Path(rel).suffix} 文件放 {expected}，不放 {folder}：{rel}")
    return errors


def _scan_secret(text: str) -> bool:
    return any(pattern.search(text) for pattern in SECRET_PATTERNS)


def _validate_links(path: Path) -> list[str]:
    errors: list[str] = []
    text = path.read_text(encoding="utf-8", errors="replace")
    # Only the static markup carries links: a script or style body holds template strings (src="${P(i)}", href='%23s') that are code, not files.
    text = re.sub(r"(<(script|style)\b[^>]*>).*?(</\2\s*>)", r"\1\3", text, flags=re.I | re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    for _, raw in re.findall(r"(?:href|src)\s*=\s*([\"'])(.*?)\1", text, flags=re.I):
        raw = html.unescape(raw)
        if raw.startswith("#"):
            continue
        parts = urlsplit(raw)
        if parts.scheme or parts.netloc:
            continue
        target = unquote(parts.path)
        if not target:
            continue
        candidate = (path.parent / target).resolve()
        if not candidate.exists():
            errors.append(f"断开的本地链接: {path.relative_to(path.parents[1])} -> {raw}")
    return errors


def stage_primary_document(stage: dict[str, Any]) -> str | None:
    """The page a stage puts up for review: its first HTML deliverable, the developer document before an Ops page (as stage_document_path)."""
    pages = [d for d in stage.get("deliverables") or [] if isinstance(d, dict) and d.get("format") == "html"]
    pages.sort(key=lambda d: d.get("audience") != "dev")
    return str(pages[0]["path"]).replace(chr(92), "/") if pages else None


def deliverable_errors(root: Path, manifest: dict[str, Any], artifacts: list[dict[str, Any]]) -> list[str]:
    """A stage whose review page is registered has put its work up for review: the other HTML it lists as required (the prototypes of the design stage) exist.

    PDF and XLSX deliverables are not checked here: the client documents are gated by approve and by Luz-Ops, and the agreements depend on the product.
    """
    registered = {str(a.get("path", "")).replace(chr(92), "/") for a in artifacts}
    errors: list[str] = []
    for stage in manifest.get("stages") or []:
        primary = stage_primary_document(stage)
        if not primary or primary not in registered:
            continue
        for d in stage.get("deliverables") or []:
            path = str(d.get("path", "")).replace(chr(92), "/")
            if d.get("format") == "html" and d.get("required", True) and path and path != primary and not locate(root, path).is_file():
                errors.append(f"交付物不存在: {path}（阶段 {stage.get('id')} 的「{d.get('name', d.get('id'))}」；该阶段的文档已登记，它列出的交付物要一并存在。清单过期时运行 project.py migrate 按设计文档刷新）")
    return errors


def validate_project(project: Path | str, strict: bool = False) -> list[str]:
    """Return actionable validation errors; an empty list means the project is valid. The project is given as its state root or its project directory."""
    try:
        root = _project_root(project)
    except ProjectError as exc:
        return [str(exc)]
    errors: list[str] = []
    deliver = deliver_root(root)
    if not deliver.is_dir():
        return [f"项目目录不存在: {deliver}"]
    aliases = _aliases(root)
    for relative in STATE_DIRS:
        if not (root / relative).is_dir():
            errors.append(f"缺少目录: {relative}（状态根 {root}）")
    for relative in document_folders(root):
        target = _alias_target(aliases, relative)
        if target is not None and not (deliver / target).is_dir():
            errors.append(f"缺少目录: {relative}" + (f"（别名 {target}）" if target != relative else ""))
    for filename in ("project.json", "MANIFEST.json", "APPROVALS.json", "data/artifacts.json"):
        if not (root / filename).is_file():
            errors.append(f"缺少文件: {filename}（状态根 {root}）")
    try:
        manifest = load_project(root)
    except ProjectError as exc:
        return errors + [str(exc)]
    definitions = _stage_defs(root)
    manifest_stages = manifest.get("stages")
    if not isinstance(manifest_stages, list):
        errors.append("project.json 的 stages 必须是数组")
        manifest_stages = []
    ids = [str(item.get("id")) for item in manifest_stages]
    if len(ids) != len(set(ids)):
        errors.append("stages 含重复稳定 ID")
    if (ids != list(definitions) if commercial_at(root) else set(ids) != set(definitions)):
        errors.append("project.json 的 stages 与 development-matrix 不一致（旧项目请运行 project.py migrate <项目>）")
    if schema_at_least(manifest, "1.1"):
        for relative in V11_DIRS:
            if not (root / relative).is_dir():
                errors.append(f"缺少目录: {relative}")
        import client_flow
        errors.extend(client_flow.tracked_drift(root, manifest))
        errors.extend(client_flow.estimate_errors(root))
    artifacts = []
    try:
        artifacts = _load_artifacts(root)
    except ProjectError as exc:
        errors.append(str(exc))
    artifact_map = {str(item.get("id")): item for item in artifacts}
    errors.extend(artifact_id_errors(manifest, artifacts))
    errors.extend(deliverable_errors(root, manifest, artifacts))
    for item in artifacts:
        path_value = str(item.get("path", ""))
        try:
            path, relative = _safe_relative(root, path_value)
        except ProjectError as exc:
            errors.append(str(exc))
            continue
        if not path.is_file():
            errors.append(f"产物不存在: {relative}")
        elif item.get("sha256") != sha256_file(path):
            errors.append(f"产物哈希漂移: {relative}")
    try:
        approvals = _load_approvals(root).get("approvals", [])
    except ProjectError as exc:
        errors.append(str(exc))
        approvals = []
    if schema_at_least(manifest, "1.1"):
        errors.extend(layout_errors(root))
        errors.extend(session_errors(root))
        errors.extend(placement_errors(artifacts, root))
    expiry_ctx: Any = None                                                  # one approval context for the stages asked about the age of their Crawl record
    for stage in manifest_stages:
        status = str(stage.get("status", "pending"))
        if status not in STAGE_STATUSES:
            errors.append(f"阶段状态无效: {stage.get('id')}={status}")
        if status in {"approved", "completed"} and (manifest.get("approval_policy") or {}).get("model") == "document":
            from project_crawl_gate import crawl_errors
            import approval_docs
            expiry_ctx = expiry_ctx or approval_docs.Ctx(root)
            errors.extend(crawl_errors(root, str(stage["id"]), caller=stage.get("owner", "luz-project"),
                                       waive_expiry=approval_docs.crawl_expiry_waived(root, str(stage["id"]), ctx=expiry_ctx)))      # the files' approvals are checked once below (approval_docs.validation_errors); a complete stage's record does not age out
        elif status in {"approved", "completed"}:
            approval_id = stage.get("approval_id")
            approval = next((a for a in approvals if a.get("id") == approval_id), None)
            if not approval:
                errors.append(f"已批准阶段缺少审批记录: {stage.get('id')}")
            else:
                expected = {a["id"]: a["sha256"] for a in artifacts if a.get("stage") == stage.get("id")}
                if not expected or stage.get("approved_hashes") != expected or approval.get("artifact_hashes") != expected:
                    errors.append(f"审批未覆盖当前阶段全部产物: {stage.get('id')}")
                if approval.get("stage") != stage.get("id") or approval.get("project_id") != manifest.get("project_id") or not approval.get("approver") or not approval.get("note"):
                    errors.append(f"审批身份/阶段/依据无效: {stage.get('id')}")
            from project_crawl_gate import crawl_errors
            errors.extend(crawl_errors(root, str(stage["id"]), caller=stage.get("owner", "luz-project"), waive_expiry=True))      # approved by stage: the record only has to be there, valid, concluded
            for artifact_id, approved_hash in (stage.get("approved_hashes") or {}).items():
                artifact = artifact_map.get(str(artifact_id))
                if not artifact:
                    errors.append(f"审批引用的产物不存在: {artifact_id}")
                elif artifact.get("sha256") != approved_hash:
                    errors.append(f"审批后产物已变化: {artifact.get('path')}")
    if (manifest.get("approval_policy") or {}).get("model") == "document":
        import approval_docs
        errors.extend(approval_docs.validation_errors(root, manifest))
    pages = [*(deliver / "docs").rglob("*.html"), *(root / state_name(root, REVIEW_DIR)).glob("*.html")]
    if is_legacy(root):
        pages.insert(0, root / "README.html")                   # the index page of the old layout
    for html_path in pages:
        if (commercial_at(root) or standard_docs_at(root)) and html_path.is_relative_to(deliver / document_folders(root)[0]):
            continue
        if not html_path.is_file():
            continue
        if any(part in {".git", "__pycache__"} for part in html_path.parts):
            continue
        content = html_path.read_text(encoding="utf-8", errors="replace")
        if _scan_secret(content):
            errors.append(f"HTML 疑似包含秘密值: {relative_to_project(root, html_path)}")
        errors.extend(_validate_links(html_path))
    if strict:
        if str(manifest.get("project_id", "")).startswith("PROJECT-") is False:
            errors.append("project_id 格式无效")
        if manifest.get("policies", {}).get("secret_values_in_artifacts") is True:
            errors.append("项目策略允许秘密值进入产物")
        # Strict mode still allows future stages to be pending; it validates
        # only the completed/approved portion of the graph.
        for stage in manifest_stages:
            if stage.get("status") == "approved" and not stage.get("artifact_ids"):
                errors.append(f"已批准阶段没有产物: {stage.get('id')}")
    return list(dict.fromkeys(errors))


def set_stage_status(project: Path | str, stage: str, status: str) -> dict[str, Any]:
    root = _project_root(project)
    manifest = load_project(root)
    record = _stage_record(manifest, stage)
    if status in {"in-progress", "pending-review"} and commercial_at(root):
        import approval_docs
        holds = approval_docs.hold_errors(approval_docs.Ctx(root), stage)
        if holds:
            raise ProjectError("前置阶段尚未通过：" + "；".join(holds[:2]))
    if status not in STAGE_STATUSES:
        raise ProjectError(f"无效阶段状态: {status}")
    if status in {"approved", "completed"} and not record.get("approval_id"):
        raise ProjectError("approved/completed 必须通过 approve_stage 记录用户审批，不能手工绕过门禁")
    if status in {"approved", "completed"}:
        raise ProjectError("审批状态只由 approve 命令设置；stage 用于启动、阻断或重新打开阶段")
    voided = 0
    if (manifest.get("approval_policy") or {}).get("model") == "document" and status != "blocked":
        import approval_docs
        voided = approval_docs.void_from(root, stage, f"阶段 {stage} 被重新打开（{status}）：该阶段及其后各阶段的文件批准作废")
    if record.get("approval_id") or record.get("status") in {"approved", "completed"} or voided:
        _invalidate_downstream(manifest, stage)
    record["status"] = status
    record["updated_at"] = now_iso()
    manifest["current_stage"] = stage
    manifest["status"] = "blocked" if status == "blocked" else ("active" if status not in {"completed"} else manifest.get("status", "active"))
    _save_manifest(root, manifest)
    return dict(record)


def _bind_architecture_baseline(root: Path, manifest: dict[str, Any]) -> str | None:
    """An architecture stage approved before data/baseline.json (stack, modules) was tracked gets that tracking now, but only when the approved document
    still agrees with the file (validate checks every row of the document against baseline.json): then the hash recorded is that of what was approved."""
    record = next((s for s in manifest.get("stages", []) if s.get("id") == "architecture"), None)
    if not record or record.get("status") not in {"approved", "completed"} or not schema_at_least(manifest, "1.1"):
        return None
    import client_flow

    wanted = client_flow.tracked_hashes(root, "architecture")
    missing = {k: v for k, v in wanted.items() if k not in (record.get("approved_sources") or {})}
    if not missing:
        return None
    import dev_documents

    try:
        spec = _read_json(root / "data" / "stages" / "architecture.json", {})
        errors = dev_documents.validate("architecture", spec, root) + dev_documents.source_binding_errors("architecture", spec, root)
    except Exception as exc:                                                    # a document the current standard cannot even read is not verified
        errors = [f"架构文档无法校验: {exc}"]
    if errors:
        return "架构阶段已批准，但 data/baseline.json 的 stack、modules 与架构文档对不上，没有绑定到审批（先对齐：" + "；".join(errors[:2]) + "）"
    record.setdefault("approved_sources", {}).update(missing)
    return "架构阶段已批准，data/baseline.json 的 stack、modules 两段与架构文档一致，已纳入架构阶段的跟踪（之后改动要走变更台账并重新批准）"


def migrate_project(project: Path | str, *, apply: bool = False, output: Path | str | None = None) -> dict[str, Any]:
    """Preview (default) or carry out the migration of an older project to the current layout and matrix (project_migrate.py)."""
    if commercial_at(project):
        raise ProjectError("商业项目已使用现行目录，无需旧矩阵迁移")
    import project_migrate

    return project_migrate.migrate_project(project, apply=apply, output=output)


def _aliases(root: Path) -> dict[str, str]:
    """Adopted repositories keep their own folder names: config/paths.json ``aliases`` maps a standard folder to the real one."""
    value = _read_json(root / "config" / "paths.json", {}) or {}
    aliases = value.get("aliases") if isinstance(value, dict) else None
    return {str(k): str(v) for k, v in (aliases or {}).items()}


def _alias_target(aliases: dict[str, str], relative: str) -> str | None:
    """The real path to check for a standard folder; None when an aliased ancestor already covers it."""
    for prefix, real in sorted(aliases.items(), key=lambda kv: -len(kv[0])):
        if relative == prefix:
            return real
        if relative.startswith(prefix + "/"):
            return None
    return relative


def _move(root: Path, old: str, new: str, log: list[str], pairs: list[tuple[str, str]] | None = None, state: Path | None = None) -> None:
    """Move ``old`` (relative to the project directory ``root``) to ``new``: inside the project directory when ``new`` is a place for results, else into the
    state root (an old document is source material, not a result). Only moves inside the project directory are recorded in ``pairs`` for the relink."""
    import shutil
    import subprocess

    inside = state is None or kind_of(new) == "deliver"
    if pairs is not None and inside:
        pairs.append((old, new))

    src, dst = root / old, (root if inside else state) / new           # type: ignore[operator]
    if not src.exists():
        raise ProjectError(f"要移动的路径不存在: {old}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir() and dst.is_dir():
        for child in sorted(src.iterdir()):
            _move(root, f"{old}/{child.name}", f"{new}/{child.name}", log, pairs, state)
        if not any(src.iterdir()):
            src.rmdir()
        return
    if dst.exists():
        raise ProjectError(f"目标已存在，不覆盖: {new}")
    tracked = (root / ".git").exists() and subprocess.run(["git", "ls-files", "--error-unmatch", old], cwd=root, capture_output=True).returncode == 0
    if inside and tracked and subprocess.run(["git", "mv", old, new], cwd=root, capture_output=True).returncode == 0:
        log.append(f"git mv {old} -> {new}")
        return
    shutil.move(str(src), str(dst))
    log.append(f"move {old} -> {new}" + ("" if inside else "（状态根）"))


_SKIP_DIRS = {"node_modules", ".git", "dist", "unpackage", "target", ".claude", "__pycache__"}
_LINK = re.compile(r"(\]\()([^)\s]+)(\))")
_DOC_PATH = re.compile(r"(?<![\w/.-])((?:docs|config|src|data|scripts|tests)/[^\s`'\"<>)\]，。；、]+)")


def _map_path(mapping: list[tuple[str, str]], path: str) -> str:
    """Map an old repository-relative path to its new location (longest moved prefix wins)."""
    for old, new in sorted(mapping, key=lambda pair: -len(pair[0])):
        if path == old:
            return new
        if path.startswith(old + "/"):
            return new + path[len(old):]
    return path


def relink_after_moves(project: Path | str, pairs: Iterable[tuple[str, str]]) -> dict[str, Any]:
    """Repair Markdown links and docs/... path mentions in the project directory after files were moved."""
    return _relink(deliver_root(project), pairs)


def _relink(root: Path, pairs: Iterable[tuple[str, str]]) -> dict[str, Any]:
    """The repair itself: relative links are recomputed per Markdown file of ``root`` (the project directory)."""
    from posixpath import dirname, normpath, relpath

    mapping = [(a.replace("\\", "/"), b.replace("\\", "/")) for a, b in pairs]
    reverse = [(b, a) for a, b in mapping]
    changed: list[str] = []
    for path in root.rglob("*.md"):
        rel = path.relative_to(root).as_posix()
        if any(part in _SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        text = path.read_text(encoding="utf-8")
        old_rel = _map_path(reverse, rel)
        old_dir = dirname(old_rel)
        new_dir = dirname(rel)

        def fix_link(match: re.Match[str]) -> str:
            target = match.group(2)
            if re.match(r"^(?:[a-z][a-z0-9+.-]*:|#|/)", target, re.I):
                return match.group(0)
            raw, _, anchor = target.partition("#")
            decoded = unquote(raw)
            if not decoded:
                return match.group(0)
            old_target = normpath(f"{old_dir}/{decoded}" if old_dir else decoded)
            new_target = _map_path(mapping, old_target)
            if new_target == old_target and old_dir == new_dir:
                return match.group(0)
            if not (root / new_target).exists():
                return match.group(0)
            fixed = relpath(new_target, new_dir or ".")
            if fixed == decoded:
                return match.group(0)
            from urllib.parse import quote
            fixed = quote(fixed, safe="/()%") if "%" in raw else fixed
            return f"{match.group(1)}{fixed}{'#' + anchor if anchor else ''}{match.group(3)}"

        def fix_mention(match: re.Match[str]) -> str:
            old = match.group(1)
            new = _map_path(mapping, old.rstrip("/"))
            return new + ("/" if old.endswith("/") else "") if new != old.rstrip("/") else old

        updated = _DOC_PATH.sub(fix_mention, _LINK.sub(fix_link, text))
        if updated != text:
            path.write_text(updated, encoding="utf-8")
            changed.append(rel)
    return {"files_updated": changed}


def ensure_gitignore(root: Path, lines: Iterable[str]) -> list[str]:
    """Append the lines a .gitignore does not have yet (an existing file keeps everything it has); returns what was added."""
    ignore = root / ".gitignore"
    text = ignore.read_text(encoding="utf-8") if ignore.is_file() else ""
    have = {line.strip() for line in text.splitlines()}
    added = [line for line in lines if line not in have]
    if added:
        ignore.write_text((text.rstrip("\n") + "\n" if text.strip() else "") + "# Luz：密钥、依赖与构建输出\n" + "\n".join(added) + "\n", encoding="utf-8")
    return added


def adopt_project(project: Path | str, name: str | None = None, *, moves: Iterable[tuple[str, str]] = (), aliases: dict[str, str] | None = None,
                  output: Path | str | None = None, workflow: str = "auto", summary: str | None = None) -> dict[str, Any]:
    """Turn an existing repository into a Luz project in place: the repository stays the project directory, its state goes to a new session.

    Code folders are never renamed: ``aliases`` records where a standard folder really lives (for example ``test`` -> ``tests``).
    Only explicit ``moves`` relocate files. Auto uses the commercial workflow unless an old document folder
    exists or the requested moves explicitly name the historical layout. No stage is pre-approved.
    """
    deliver = _project_dir(project)
    if not deliver.is_dir():
        raise ProjectError(f"目录不存在: {deliver}")
    if (deliver / "project.json").exists():
        raise ProjectError("这是旧布局的 Luz 项目（存在 project.json）：用 project.py migrate")
    session = _session_for(deliver, output if output is not None else output_root())
    state = session / "raw"
    if (state / "project.json").exists():
        raise ProjectError(f"这个项目已经有会话: {session}")
    import commercial_workflow as cw
    moves = list(moves)
    if workflow == "auto":
        legacy = any((deliver / folder).is_dir() for folder in DELIVER_MADE)
        legacy |= any(any(new.startswith(prefix + "/") for prefix in (*DELIVER_MADE, "uploads")) for _, new in moves)
        workflow = "legacy" if legacy else cw.WORKFLOW
    if workflow == "commercial":
        workflow = cw.WORKFLOW
    if workflow not in {"legacy", cw.WORKFLOW}:
        raise ProjectError(f"未知项目流程: {workflow}")
    standard = cw.existing_standard_docs(deliver, (new for _, new in moves)) if workflow == cw.WORKFLOW else False
    from project_scaffold import render_readme, write_missing_readme
    name = (name or deliver.name).strip()
    readme = render_readme(name, summary)
    log: list[str] = []
    pairs: list[tuple[str, str]] = []
    state.mkdir(parents=True, exist_ok=True)
    for old, new in moves:
        _move(deliver, old.strip("/\\"), new.strip("/\\"), log, pairs, state)
    for old, _ in moves:                                   # folders a move leaves empty are removed, not kept as clutter
        folder = (deliver / old.strip("/\\")).parent
        while folder != deliver and folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
            folder = folder.parent
    aliases = dict(aliases or {})
    for real in aliases.values():
        if not (deliver / real).is_dir():
            raise ProjectError(f"别名指向的目录不存在: {real}")
    for relative in (cw.folders_for(standard) if workflow == cw.WORKFLOW else DELIVER_MADE):
        target = _alias_target(aliases, relative)
        if target is not None:
            (deliver / target).mkdir(parents=True, exist_ok=True)
    matrix = commercial_matrix(standard) if workflow == cw.WORKFLOW else _load_matrix()
    stages = [_empty_stage(item, current=(index == 0), root=state) for index, item in enumerate(matrix["stages"])]
    manifest = _new_manifest(name, deliver, stages, str(deliver), "document")
    if workflow == cw.WORKFLOW:
        manifest.update(workflow=workflow, ui_mode="component-reuse", ui_requirements_version=2)
        if standard:
            manifest["document_layout"] = STANDARD_DOC_LAYOUT
            manifest["document_numbering"] = FIXED_DOCUMENT_NUMBERING
    manifest["adopted"] = {"at": now_iso(), "aliases": aliases, "moves": log, "note": "既有仓库就地接入：不预设任何阶段为已批准，历史文档只是输入材料"}
    _write_state_files(state, manifest)
    _write_json(state / "config" / "paths.json", {"docs": "docs", "aliases": aliases})
    added = ensure_gitignore(deliver, GITIGNORE_SAFE)
    relinked = _relink(deliver, pairs) if pairs else {"files_updated": []}
    write_missing_readme(deliver, readme)
    manifest["adopted"]["pairs"] = [list(p) for p in pairs]
    _save_manifest(state, manifest)
    render_project(state)
    return {"project": str(deliver), "state_root": str(state), "moves": log, "aliases": aliases, "gitignore_added": added, **relinked}


def project_status(project: Path | str) -> dict[str, Any]:
    manifest = load_project(project)
    if commercial_at(project):
        import approval_docs
        manifest = approval_docs.refresh(_project_root(project), save=False)
    result = {
        "project_id": manifest.get("project_id"),
        "name": manifest.get("name"),
        "status": manifest.get("status"),
        "current_stage": manifest.get("current_stage"),
        "approval_policy": manifest.get("approval_policy") or {"model": "stage"},
        "stages": [{"id": s.get("id"), "status": s.get("status"), "approval_id": s.get("approval_id")} for s in manifest.get("stages", [])],
    }
    if (manifest.get("approval_policy") or {}).get("model") == "document":
        import approval_docs
        import flow_steps
        root = _project_root(project)
        ctx = approval_docs.Ctx(root)
        for entry in result["stages"]:
            sid = entry["id"]
            docs = approval_docs.stage_documents_state(ctx, sid)
            entry["documents"] = [{k: d[k] for k in ("document", "state", "label", "mode")} for d in docs]
            sched = flow_steps.checklist(root, sid, ctx=ctx)
            entry["internal_gates"] = {"passed": sum(1 for r in sched["steps"] if r["gate"] != "user" and r["status"] == "done"), "total": sum(1 for r in sched["steps"] if r["gate"] != "user"),
                                       "open": [r["id"] for r in sched["steps"] if r["gate"] != "user" and r["status"] != "done"]}
            entry["complete"] = approval_docs.stage_complete(ctx, sid)
            entry["waiting_review"] = [d["document"] for d in docs if d["state"] == "pending-review"]
        report = flow_steps.next_report(root)
        result["next"] = report.get("documents") or report.get("document", {}).get("path")
    return result


def _doc_states(project: Path | str, stage: str) -> list[dict[str, Any]]:
    """The documents of a stage with their approval state (empty for a project that still approves by stage)."""
    import approval_docs

    root = _project_root(project)
    if not approval_docs.is_document_model(root):
        return [{**d, "state": "—"} for d in approval_docs.documents(root, stage)]
    return [{**d, "state": approval_docs.document_status(approval_docs.Ctx(root), d)["label"]} for d in approval_docs.documents(root, stage)]


def skill_folder(skill: str) -> Path:
    """The folder of a Luz skill next to this one (luz-ops -> Luz-Ops)."""
    return ROOT.parent / ("Luz-" + skill.split("-", 1)[-1].capitalize())


def rule_files(stage: str, project=None) -> list[dict[str, Any]]:
    """The files to read before a stage whose skill has no context.py rule card (Luz-Ops, Luz-Crawl): the matrix lists them (``rule_files``), this gives their paths. A name ending in
    ``/`` is a folder whose files the stage reads as the work calls for (Luz-Ops' test playbooks). ``exists`` is False for a file that is not there."""
    out = []
    for item in _stage_defs(project)[stage].get("rule_files", []):
        path = skill_folder(item["skill"]) / item["file"]
        out.append({"skill": item["skill"], "file": item["file"], "path": str(path), "exists": path.is_dir() if item["file"].endswith("/") else path.is_file(), "for": item["for"]})
    return out


def stage_route(project: Path | str, stage: str | None = None) -> dict[str, Any]:
    """Describe the specialist, inputs, outputs, and next gate for a stage."""
    manifest = load_project(project)
    if stage is None and commercial_at(project):
        import approval_docs
        manifest = approval_docs.refresh(_project_root(project), save=False)
    selected = stage or manifest.get("current_stage")
    record = _stage_record(manifest, str(selected))
    return {
        "project_id": manifest.get("project_id"),
        "stage": record.get("id"),
        "name": record.get("name"),
        "owner": record.get("owner"),
        "contributors": record.get("contributors", []),
        "docs_dir": record.get("docs_dir"),
        "required_inputs": record.get("required_inputs", []),
        "outputs": record.get("outputs", []),
        "crawl_focus": record.get("crawl_focus"),
        "approval": record.get("approval"),
        "next": record.get("next"),
        "failure_route": record.get("failure_route"),
        "status": record.get("status"),
        "standard": record.get("standard"),
        "rule_cards": record.get("rule_cards", []),
        "rule_files": rule_files(str(selected), project),
        "document": next((str(x["path"]) for x in record.get("deliverables", []) if x.get("format") == "html"), None),
        "approval_model": record["approval"] if commercial_at(project) and record.get("approval") in {"user-batch", "internal-baseline"} else (manifest.get("approval_policy") or {}).get("model", "stage"),
        "documents": [{"path": d["path"], "title": d.get("title"), "skill": d.get("skill"), "state": d["state"]} for d in _doc_states(project, str(selected))],
        "internal_records": _stage_defs(project)[str(selected)].get("internal_records", []),
        "steps": [{"id": x["id"], "gate": x["gate"], "skill": x["skill"], "title": x["title"]} for x in _stage_defs(project)[str(selected)].get("steps", [])],
        "action_gates": _stage_defs(project)[str(selected)].get("action_gates", []),
    }


def gate_stage(project: Path | str, stage: str, *, specialist_checks: bool = True) -> list[str]:
    """Check upstream user approvals and immutable artifact snapshots."""
    root = _project_root(project)
    manifest = load_project(root)
    _stage_record(manifest, stage)
    errors = validate_project(root, strict=True)
    from project_crawl_gate import crawl_errors
    owner = _stage_record(manifest, stage)["owner"]
    import approval_docs
    errors.extend(crawl_errors(root, stage, caller=owner, waive_expiry=approval_docs.crawl_expiry_waived(root, stage)))
    ordered = [s["id"] for s in manifest["stages"]]
    stages = {s["id"]: s for s in manifest["stages"]}
    if (manifest.get("approval_policy") or {}).get("model") == "document":
        import approval_docs
        errors.extend(approval_docs.hold_errors(approval_docs.Ctx(root), stage))
    else:
        for earlier in ordered[:ordered.index(stage)]:
            if stages[earlier].get("status") not in {"approved", "completed"}:
                errors.append(f"前置审批未完成: {earlier}")
        # The retained stage-level route approves the same formal documents.
        # Re-registering changed bytes must not replace the writer's actual
        # Design template post-check (including complete UI source binding).
        from project_template_gate import output_errors
        for document in approval_docs.documents(root, stage):
            errors.extend(output_errors(root, stage, document))
    if commercial_at(root):
        from commercial_workflow import design_evidence_errors, scope_evidence_errors
        if stage == "scope":
            errors += scope_evidence_errors(root)
        elif stage == "design":
            errors += design_evidence_errors(approval_docs.Ctx(root))
    if specialist_checks and stage in {"verification", "release", "operations"}:
        import sys
        sys.path.insert(0, str(ROOT.parent / "Luz-Ops" / "scripts"))
        from ops_core import validate_ops
        errors.extend(validate_ops(root, stage, check_project=False))
    return list(dict.fromkeys(errors))


def stage_context(project: Path | str, stage: str, skill: str | None = None) -> dict[str, Any]:
    """Return concrete approved handoff files; never initialize an implicit project. ``state_root`` holds the project's data and process files,
    ``deliver_root`` is the project directory the results go to (``output_root`` is this stage's docs folder in it)."""
    root = _project_root(project)
    manifest = load_project(root)
    record = _stage_record(manifest, stage)
    if skill and skill != record["owner"] and skill not in record.get("contributors", []):
        raise ProjectError(f"{skill} 不是 {stage} 的执行者或协作者")
    ordered = [s["id"] for s in manifest["stages"]]
    predecessors = ordered[:ordered.index(stage)]
    deliver = deliver_root(root)
    # A stage receives only effective user-approved handoff files.  The old
    # implementation exposed every registered upstream artifact, including
    # drafts that a specialist could accidentally treat as facts.
    import approval_docs
    approval_ctx = approval_docs.Ctx(root)
    approved_paths = {
        doc["path"] for doc in approval_docs.all_documents(root)
        if approval_docs.document_status(approval_ctx, doc)["state"] == "approved"
    }
    inputs, pending_inputs = [], []
    for artifact in _load_artifacts(root):
        if artifact.get("stage") not in predecessors:
            continue
        path = str(artifact.get("path", ""))
        target = {**artifact, "absolute_path": str(locate(root, path))}
        if path in approved_paths:
            inputs.append(target)
        else:
            pending_inputs.append(target)
    if commercial_at(root):
        import flow_steps
        valid = set()
        for sid in predecessors:
            if not approval_docs.stage_complete(approval_ctx, sid, allow_pre=False) or flow_steps.internal_errors(root, sid, ctx=approval_ctx):
                break
            valid.add(sid)
        pending_inputs.extend(a for a in inputs if a["stage"] not in valid)
        inputs = [a for a in inputs if a["stage"] in valid]
    session = session_dir(root)
    result = {**stage_route(root, stage), "state_root": str(root), "deliver_root": str(deliver), "session": str(session) if session else None, "mode": "project", "inputs": inputs,
              "pending_inputs": pending_inputs,
              "crawl": manifest["crawl"], "blockers": gate_stage(root, stage), "output_root": str(deliver / record["docs_dir"])}
    if commercial_at(root):
        from commercial_workflow import BATCHES, batch_record, folders_for, original_files
        originals = folders_for(standard_docs_at(root))[0]
        result.update(workflow=manifest["workflow"], originals=str(deliver / originals))
        result["approved_facts"] = []
        for batch in predecessors:
            if batch in valid and batch in BATCHES:
                rel = f"data/commercial/{batch}.json"
                grant, _ = batch_record(approval_ctx, batch)
                if grant:
                    result["approved_facts"].append({"stage": batch, "path": rel, "absolute_path": str(locate(root, rel)),
                                                     "sha256": approval_ctx.hash_of(rel), "approval": grant["id"]})
        if stage == "scope":
            result["input_materials"] = [{"path": p.relative_to(deliver).as_posix(), "absolute_path": str(p), "sha256": sha256_file(p)}
                                         for p in original_files(deliver, originals)]
    if schema_at_least(manifest, "1.1"):
        import client_flow
        result["client"] = client_flow.client_context(root, stage)
        result["client_dir"] = record.get("client_dir")
    return result
