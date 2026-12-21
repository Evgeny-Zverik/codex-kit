#!/usr/bin/env python3
"""Harness Anchor v4: external working memory, AST outline, test-impact, cold review brief, diff gate, dead-end log, handoff & 1-command updater."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

TMP_DIR = Path("/tmp")
DEFAULT_KIT_REPO = "https://github.com/Evgeny-Zverik/codex-kit.git"
HARNESS_MARKER_START = "<!-- codex-kit:harness-anchor:start -->"
HARNESS_MARKER_END = "<!-- codex-kit:harness-anchor:end -->"

CHECKBOX_RE = re.compile(r"^(\s*-\s*\[)([ xX])(\]\s+)([A-Za-z]+\d+)?(.*)$")
RANGE_ID_RE = re.compile(r"^([A-Za-z]+)(\d+)(?:\.\.|-)\1?(\d+)$")
SINGLE_ID_RE = re.compile(r"^[A-Za-z]+\d+$")
MAX_LESSONS = 25

GENERIC_STEMS = {
    "index", "page", "route", "layout", "main", "base", "init", "utils", "helpers",
    "common", "shared", "types", "models", "schemas", "config", "deps", "client",
    "server", "admin", "users", "user", "company", "table", "button", "dialog",
    "modal", "card", "form", "list", "item", "view", "panel", "data", "api", "app",
}
IGNORED_TEST_NAMES = {"conftest.py", "__init__.py", "setup.ts", "setup.js", "vitest.setup.ts"}
CODE_SUFFIXES = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")

PY_DEBUG_RE = re.compile(r"^\s*(?:breakpoint\s*\(\s*\)|(?:import\s+i?pdb\s*;\s*)?i?pdb\.set_trace\s*\(\s*\))(?:\s*#.*)?$")
JS_DEBUG_RE = re.compile(r"^\s*debugger\s*;?(?:\s*//.*)?$")
SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("OpenAI/Anthropic key", re.compile(r"\bsk-(?:proj-|ant-|live-)[A-Za-z0-9_-]{20,}")),
    ("GitHub PAT", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}")),
    ("GitLab token", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Private PEM key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
]


def _git(args: list[str], cwd: Path, timeout: int = 5) -> str:
    try:
        res = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return res.stdout.rstrip("\n") if res.returncode == 0 else ""
    except Exception:
        return ""


def _worktree_root(cwd: Path) -> Path:
    top = _git(["rev-parse", "--show-toplevel"], cwd)
    return Path(top).resolve() if top else cwd.resolve()


def _common_repo_root(cwd: Path) -> Path:
    """Resolves the primary repository root shared across all linked git worktrees."""
    wt = _worktree_root(cwd)
    common = _git(["rev-parse", "--git-common-dir"], wt)
    if not common:
        return wt
    common_path = (wt / common).resolve() if not Path(common).is_absolute() else Path(common).resolve()
    if common_path.name == ".git":
        return common_path.parent
    return wt


def _session_id() -> str:
    return (
        os.environ.get("CODEX_THREAD_ID")
        or os.environ.get("CLAUDE_SESSION_ID")
        or os.environ.get("HARNESS_SESSION_ID")
        or ""
    ).strip()


def _cwd_key(cwd: Path, session_id: str | None = None) -> str:
    root = _worktree_root(cwd)
    sid = _session_id() if session_id is None else session_id.strip()
    seed = f"{root}::session::{sid}" if sid else str(root)
    digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8]
    name = re.sub(r"[^a-zA-Z0-9]+", "-", root.name).strip("-").lower() or "worktree"
    return f"{name[:28]}-s-{digest}" if sid else f"{name[:32]}-{digest}"


def _ptr_path(cwd: Path) -> Path:
    return TMP_DIR / f"harness-anchor-ptr-{_cwd_key(cwd)}"


def _slugify(raw: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw.strip()).strip("-").lower()
    if not slug:
        raise SystemExit("Error: empty task slug.")
    return slug[:64]


def _resolve_slug(explicit_slug: str | None, cwd: Path | None = None) -> str:
    base = (cwd or Path.cwd()).resolve()
    if explicit_slug and explicit_slug != "auto":
        return _slugify(explicit_slug)
    ptr = _ptr_path(base)
    if ptr.exists():
        saved = ptr.read_text(encoding="utf-8").strip()
        if saved and (TMP_DIR / f"harness-anchor-{saved}.md").exists():
            return saved
    return _cwd_key(base)


def _paths(slug: str) -> tuple[Path, Path]:
    clean = _slugify(slug)
    return TMP_DIR / f"harness-anchor-{clean}.md", TMP_DIR / f"harness-anchor-{clean}.json"


def _parse_porcelain(raw: str) -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in raw.splitlines():
        if len(line) >= 4:
            path_part = line[3:].strip()
            if " -> " in path_part:
                path_part = path_part.split(" -> ", 1)[1].strip()
            entries[path_part.strip('"')] = line[:2]
    return entries


def _lessons_file(cwd: Path) -> Path:
    return _common_repo_root(cwd) / ".agents" / "lessons.md"


def _handoff_file(cwd: Path) -> Path:
    return _worktree_root(cwd) / ".agents" / "handoff.md"


def _read_lessons(cwd: Path) -> list[str]:
    candidates = [_lessons_file(cwd), _worktree_root(cwd) / ".agents" / "lessons.md"]
    seen: set[str] = set()
    items: list[str] = []
    for lf in candidates:
        if not lf.exists():
            continue
        for line in lf.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s.startswith("- ") and s not in seen:
                seen.add(s)
                items.append(s)
    return items[-MAX_LESSONS:]


def _is_test_file(rel: str) -> bool:
    name = Path(rel).name
    return (
        "__tests__/" in rel
        or "/tests/" in rel
        or rel.startswith("tests/")
        or ".test." in name
        or ".spec." in name
        or name.startswith("test_")
        or name.endswith("_test.py")
    )


def cmd_init(args: argparse.Namespace) -> int:
    cwd = Path.cwd().resolve()
    root = _worktree_root(cwd)
    slug = _slugify(args.slug) if args.slug and args.slug != "auto" else _cwd_key(cwd)
    md_path, meta_path = _paths(slug)
    if not args.no_ptr:
        _ptr_path(cwd).write_text(slug, encoding="utf-8")

    branch = _git(["branch", "--show-current"], root) or "detached"
    head = _git(["rev-parse", "--short", "HEAD"], root) or "none"
    baseline = _parse_porcelain(_git(["status", "--porcelain"], root))

    meta = {
        "slug": slug,
        "session_id": _session_id(),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "cwd": str(root),
        "common_root": str(_common_repo_root(cwd)),
        "branch": branch,
        "head": head,
        "baseline_dirty": baseline,
        "last_stop_blocked_hash": "",
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    reqs = args.req or ["Выполнить основную задачу пользователя"]
    edges = args.edge or [
        "Роли и права (админ / клиент / сотрудник / кандидат / служебный вход)",
        "Среда и устройства (десктоп, мобильный 390px, WebView/клавиатура, путь без 2-го устройства/QR)",
        "Сбой, повтор, идемпотентность и сохранение контрактов существующих тестов",
    ]
    verifies = args.verify or [
        "Целевые тесты (тихий запуск) / lint / typecheck затронутых модулей",
        "Сверка git status и git diff со снимком до начала работы",
    ]

    pre_dirty = ", ".join(sorted(baseline.keys())[:12]) if baseline else "чисто"
    if len(baseline) > 12:
        pre_dirty += f" (+{len(baseline) - 12} ещё)"

    lessons = _read_lessons(cwd)
    lesson_block = ["", "## Известные грабли проекта (общие для всех worktree)", *lessons] if lessons else []

    handoff = _handoff_file(cwd)
    handoff_block: list[str] = []
    if handoff.exists() and (time.time() - handoff.stat().st_mtime) < 7 * 86400:
        handoff_block = ["", f"- Предыдущая передача смены найдена: `{handoff}` (прочитай при продолжении ветки)"]

    lines = [
        f"# Anchor: {slug}",
        f"- Цель: {args.goal.strip()}",
        f"- База: ветка `{branch}` (`{head}`), каталог `{root}`",
        f"- Чужие/исходные правки до старта (НЕ затирать): {pre_dirty}",
        *handoff_block,
        *lesson_block,
        "",
        "## Требования и уточнения (дописывай КАЖДОЕ новое условие из чата!)",
        *[f"- [ ] R{i}: {r.strip()}" for i, r in enumerate(reqs, 1)],
        "",
        "## Факты из кода и контракты тестов (файл:строка — инвариант)",
        "- (записывай сюда найденные места, чтобы не перечитывать файлы заново)",
        "",
        "## Тупики / не повторять",
        "- (фиксируй отвергнутые или сломавшие тесты подходы через `anchor.py dead-end`)",
        "",
        "## Риски и крайние сценарии",
        *[f"- [ ] E{i}: {e.strip()}" for i, e in enumerate(edges, 1)],
        "",
        "## Проверки перед ответом",
        *[f"- [ ] V{i}: {v.strip()}" for i, v in enumerate(verifies, 1)],
        "",
    ]
    md_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Created anchor: {md_path} (lessons loaded: {len(lessons)})")
    return 0


def _ensure_section(lines: list[str], header_prefix: str, full_header: str, before_prefix: str = "## Риски") -> list[str]:
    if any(l.startswith(header_prefix) for l in lines):
        return lines
    idx = next((i for i, l in enumerate(lines) if l.startswith(before_prefix)), len(lines))
    return [*lines[:idx], full_header, "", *lines[idx:]]


def _append_to_section(md_path: Path, header_prefix: str, item_prefix: str | None, text: str, full_header: str = "") -> str:
    if not md_path.exists():
        raise SystemExit(f"Error: anchor not found: {md_path} (run `anchor.py init --goal ...` first)")
    lines = md_path.read_text(encoding="utf-8").splitlines()
    if full_header:
        lines = _ensure_section(lines, header_prefix, full_header)
    sec_idx = next((i for i, l in enumerate(lines) if l.startswith(header_prefix)), None)
    if sec_idx is None:
        raise SystemExit(f"Error: section '{header_prefix}' not found in {md_path}")

    if not item_prefix:
        end_tmp = next((i for i in range(sec_idx + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
        lines = [
            l
            for i, l in enumerate(lines)
            if not (sec_idx < i < end_tmp and (l.strip().startswith("- (записывай") or l.strip().startswith("- (фиксируй")))
        ]
        sec_idx = next(i for i, l in enumerate(lines) if l.startswith(header_prefix))

    end_idx = next((i for i in range(sec_idx + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    insert_at = end_idx
    while insert_at > sec_idx + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1

    if item_prefix:
        for existing in lines[sec_idx + 1 : end_idx]:
            if text.strip() in existing:
                return existing.strip()
        count = sum(
            1
            for l in lines[sec_idx + 1 : end_idx]
            if re.match(rf"^\s*-\s*\[[ xX]\]\s+{re.escape(item_prefix)}\d+:", l)
        )
        entry = f"- [ ] {item_prefix}{count + 1}: {text.strip()}"
    else:
        entry = f"- {text.strip()}"

    lines.insert(insert_at, entry)
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return entry


def _pop_slug_and_text(items: list[str]) -> tuple[str, str]:
    cwd = Path.cwd().resolve()
    if len(items) == 1:
        return _resolve_slug(None, cwd), items[0]
    candidate_md, _ = _paths(items[0])
    if candidate_md.exists():
        return _slugify(items[0]), " ".join(items[1:])
    return _resolve_slug(None, cwd), " ".join(items)


def cmd_add_req(args: argparse.Namespace) -> int:
    slug, text = _pop_slug_and_text(args.args)
    md_path, _ = _paths(slug)
    print("Added:", _append_to_section(md_path, "## Требования", "R", text))
    return 0


def cmd_add_fact(args: argparse.Namespace) -> int:
    slug, text = _pop_slug_and_text(args.args)
    md_path, _ = _paths(slug)
    print("Added:", _append_to_section(md_path, "## Факты", None, text))
    return 0


def _load_meta(meta_path: Path) -> dict:
    if meta_path.exists():
        try:
            loaded = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                return loaded
        except Exception:
            pass
    return {}


def _outline_file(path: Path, show_all: bool = False) -> str:
    limit = 9999 if show_all else 24
    rows = _outline_python(path, limit) if path.suffix == ".py" else _outline_ts(path, limit)
    return "\n".join(rows)


def _diff_fingerprint(root: Path) -> str:
    """Computes a deterministic fingerprint of working-tree tracked + untracked changes."""
    h = hashlib.sha1()
    status = _git(["status", "--porcelain"], root)
    h.update(status.encode("utf-8", errors="replace"))
    h.update(b"\n--DIFF--\n")
    diff_out = _git(["diff", "HEAD"], root)
    h.update(diff_out.encode("utf-8", errors="replace"))
    for rel, code in sorted(_parse_porcelain(status).items()):
        if code == "??":
            fp = root / rel
            if fp.is_file():
                try:
                    st = fp.stat()
                    h.update(f"\n??:{rel}:{st.st_size}:{int(st.st_mtime)}".encode("utf-8", errors="replace"))
                except OSError:
                    pass
    return h.hexdigest()[:12]


def _instinct_path(root: Path) -> Path:
    digest = hashlib.sha1(str(root).encode("utf-8")).hexdigest()[:10]
    return TMP_DIR / f"harness-anchor-instincts-{digest}.json"


def _record_dead_end_instinct(root: Path, text: str) -> int:
    norm = re.sub(r"\W+", " ", text.lower()).strip()
    key = hashlib.sha1(norm.encode("utf-8")).hexdigest()[:10]
    p = _instinct_path(root)
    data: dict[str, dict] = {}
    if p.exists():
        try:
            loaded = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}
    entry = data.get(key) or {"text": text[:160], "hits": 0}
    entry["hits"] = int(entry.get("hits", 0)) + 1
    entry["last"] = int(time.time())
    data[key] = entry
    try:
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    return int(entry["hits"])


def cmd_dead_end(args: argparse.Namespace) -> int:
    slug, text = _pop_slug_and_text(args.args)
    md_path, meta_path = _paths(slug)
    print("Recorded dead-end:", _append_to_section(md_path, "## Тупики", None, text, full_header="## Тупики / не повторять"))
    hits = _record_dead_end_instinct(_anchor_repo_root(meta_path), text)
    if hits >= 2:
        print(f"[instinct x{hits}] Этот тупик уже встречался — закрепи правило в проекте: anchor.py learn \"{text[:120]}\"")
    return 0


def cmd_run_verify(args: argparse.Namespace) -> int:
    """Runs a verification command and records exit code + diff fingerprint as non-spoofable proof."""
    slug = _resolve_slug(args.slug)
    md_path, meta_path = _paths(slug)
    if not md_path.exists() or not meta_path.exists():
        raise SystemExit(f"Error: active anchor not found ({md_path}). Run `anchor.py init --goal ...` first.")
    cmd_str = " ".join(args.command).strip()
    if not cmd_str:
        raise SystemExit("Error: empty command.")
    root = _anchor_repo_root(meta_path)
    diff_sha = _diff_fingerprint(root)
    proc = subprocess.run(cmd_str, shell=True, cwd=str(root), capture_output=True, text=True, check=False)
    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()
    tail = "\n".join(combined[-6:]) if combined else "(no output)"
    summary = (combined[-1].strip()[:140] if combined else "ok")
    meta = _load_meta(meta_path)
    meta["last_verify"] = {
        "cmd": cmd_str,
        "exit_code": proc.returncode,
        "diff_sha": diff_sha,
        "at": datetime.now().isoformat(timespec="seconds"),
        "summary": summary,
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    if proc.returncode == 0:
        print(f"RUN-VERIFY PASSED (exit 0, diff {diff_sha}): {cmd_str}")
        print(tail)
        return 0
    print(f"RUN-VERIFY FAILED (exit {proc.returncode}, diff {diff_sha}): {cmd_str}", file=sys.stderr)
    print("\n".join(combined[-20:]) if combined else "(no output)", file=sys.stderr)
    return proc.returncode


def cmd_add_verify(args: argparse.Namespace) -> int:
    slug, text = _pop_slug_and_text(args.args)
    md_path, _ = _paths(slug)
    print("Added:", _append_to_section(md_path, "## Проверки", "V", text))
    return 0


def _expand_ids(tokens: list[str]) -> list[str]:
    expanded: list[str] = []
    for tok in tokens:
        for part in tok.split(","):
            part = part.strip()
            if not part:
                continue
            rm = RANGE_ID_RE.fullmatch(part)
            if rm:
                prefix, start, end = rm.group(1).upper(), int(rm.group(2)), int(rm.group(3))
                step = 1 if end >= start else -1
                for n in range(start, end + step, step):
                    expanded.append(f"{prefix}{n}")
            elif SINGLE_ID_RE.fullmatch(part):
                expanded.append(part.upper())
            else:
                return []
    return expanded


def cmd_done(args: argparse.Namespace) -> int:
    """Supports single or batch IDs + ranges:
    `anchor.py done R1 R2 E1..E3 V1 --proof "pytest passed"`
    or backward-compatible `anchor.py done [slug] R1 "proof text"`."""
    cwd = Path.cwd().resolve()
    parts = list(args.args)
    if not parts:
        raise SystemExit("Usage: anchor.py done [slug] <ID...> [--proof '...'] [proof]")

    slug: str | None = None
    if not SINGLE_ID_RE.fullmatch(parts[0]) and not RANGE_ID_RE.fullmatch(parts[0]):
        cand_md, _ = _paths(parts[0])
        if cand_md.exists():
            slug = _slugify(parts.pop(0))

    resolved_slug = _resolve_slug(slug, cwd)
    md_path, _ = _paths(resolved_slug)
    if not md_path.exists():
        raise SystemExit(f"Error: anchor not found: {md_path}")

    id_tokens: list[str] = []
    trailing_proof: list[str] = []
    for i, tok in enumerate(parts):
        if not trailing_proof and _expand_ids([tok]):
            id_tokens.append(tok)
        else:
            trailing_proof = parts[i:]
            break

    targets = set(_expand_ids(id_tokens))
    if not targets:
        raise SystemExit("Usage: anchor.py done [slug] <ID...> [--proof '...']")

    proof_raw = (args.proof or " ".join(trailing_proof)).strip()
    proof = f" ({proof_raw})" if proof_raw else ""

    matched: set[str] = set()
    out: list[str] = []
    for line in md_path.read_text(encoding="utf-8").splitlines():
        m = CHECKBOX_RE.match(line)
        tag = (m.group(4) or "").upper() if m else ""
        if m and tag in targets:
            base_text = re.sub(r"\s+\([^()]+\)\s*$", "", m.group(5)) if proof else m.group(5)
            out.append(f"{m.group(1)}x{m.group(3)}{m.group(4)}{base_text}{proof}")
            matched.add(tag)
        else:
            out.append(line)

    missing = sorted(targets - matched)
    if missing:
        raise SystemExit(f"Error: checkbox ID(s) not found in {md_path.name}: {', '.join(missing)}")
    md_path.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"Marked {', '.join(sorted(matched))} as done in {md_path.name}.")
    return 0


def _norm_tokens(name: str) -> list[str]:
    clean = re.sub(r"\.(test|spec)$", "", name.lower())
    clean = re.sub(r"^test_|_test$", "", clean)
    return [t for t in re.split(r"[^a-z0-9]+", clean) if t]


def _rank_tests_for_files(root: Path, rel_files: list[str], min_score: int = 55) -> dict[str, int]:
    tracked = _git(["ls-files"], root).splitlines()
    test_candidates = [
        f
        for f in tracked
        if Path(f).name not in IGNORED_TEST_NAMES
        and _is_test_file(f)
        and f.endswith((".py", ".ts", ".tsx", ".js", ".jsx"))
    ]
    overall: dict[str, int] = {}
    for rel in rel_files:
        if _is_test_file(rel) or not rel.endswith(CODE_SUFFIXES):
            continue
        is_py = rel.endswith(".py")
        stem = Path(rel).stem
        if stem in {"index", "page", "route", "layout"} and Path(rel).parent.name:
            stem = Path(rel).parent.name
        stem_low = stem.lower()
        stem_norm = re.sub(r"[^a-z0-9]+", "_", stem_low).strip("_")
        target_tokens = [t for t in _norm_tokens(stem_low) if t not in GENERIC_STEMS]

        scores: dict[str, int] = {}
        compatible = [t for t in test_candidates if t.endswith(".py") == is_py]
        for cand in compatible:
            cname = Path(cand).stem.lower()
            cnorm = re.sub(r"\.(test|spec)$", "", cname)
            cnorm = re.sub(r"^test_|_test$", "", cnorm)
            cnorm_u = re.sub(r"[^a-z0-9]+", "_", cnorm).strip("_")
            if cnorm_u == stem_norm:
                scores[cand] = max(scores.get(cand, 0), 140)
            elif stem_norm and len(stem_norm) >= 4 and stem_low not in GENERIC_STEMS and stem_norm in cnorm_u:
                scores[cand] = max(scores.get(cand, 0), 80)
            elif len(target_tokens) >= 2:
                ctoks = set(_norm_tokens(cname))
                overlap = [t for t in target_tokens if t in ctoks]
                if len(overlap) == len(target_tokens):
                    scores[cand] = max(scores.get(cand, 0), 75)
                elif len(overlap) >= 1 and any(len(t) >= 5 or t in {"hh", "avito", "crm", "pwa"} for t in overlap):
                    scores[cand] = max(scores.get(cand, 0), 45)

        import_patterns: list[str] = []
        if is_py and "app/" in rel:
            mod_part = rel.split("app/", 1)[1].removesuffix(".py").replace("/", ".")
            import_patterns.append(f"app.{mod_part}")
            parent_pkg = "app." + ".".join(mod_part.split(".")[:-1]) if "." in mod_part else "app"
            if stem_low not in GENERIC_STEMS:
                import_patterns.append(f"{parent_pkg}.*{stem}")
        elif not is_py and len(stem) >= 5 and stem_low not in GENERIC_STEMS:
            parent_dir = Path(rel).parent.name
            import_patterns.append(f"{parent_dir}/{stem}" if parent_dir else stem)

        for pat in import_patterns:
            search_dirs = (
                ["backend/tests"]
                if is_py and (root / "backend/tests").exists()
                else (["frontend"] if not is_py and (root / "frontend").exists() else ["."])
            )
            hits = _git(["grep", "-l", "-E", pat, "--", *search_dirs], root).splitlines()
            for h in hits:
                if h in compatible:
                    scores[h] = scores.get(h, 0) + 55

        for cand, sc in scores.items():
            if sc >= min_score:
                overall[cand] = max(overall.get(cand, 0), sc)
    return overall


def cmd_impact(args: argparse.Namespace) -> int:
    cwd = Path.cwd().resolve()
    root = _worktree_root(cwd)
    slug = _resolve_slug(args.slug, cwd)
    md_path, _ = _paths(slug)

    overall_ranked: dict[str, int] = {}
    for raw_target in args.files:
        p = Path(raw_target)
        full = (cwd / p).resolve() if not p.is_absolute() else p.resolve()
        try:
            rel = str(full.relative_to(root))
        except ValueError:
            rel = str(p)

        line_info = ""
        if full.is_file():
            lc = sum(1 for _ in full.open("rb"))
            warn = " [LARGE >250 lines: run `anchor.py outline` first!]" if lc > 250 else ""
            line_info = f" ({lc} lines{warn})"
        print(f"Target: {rel}{line_info}")

        per_file = _rank_tests_for_files(root, [rel], min_score=40)
        ranked = sorted(per_file.items(), key=lambda kv: (-kv[1], len(kv[0]), kv[0]))
        strong = [(f, sc) for f, sc in ranked if sc >= 55][:5] or ranked[:3]
        if strong:
            for m, sc in strong:
                print(f"  -> [{sc:3d}] {m}")
                overall_ranked[m] = max(overall_ranked.get(m, 0), sc)
        else:
            print("  -> (no direct test file matched)")

    if overall_ranked:
        top_tests = [f for f, _ in sorted(overall_ranked.items(), key=lambda kv: (-kv[1], len(kv[0]), kv[0]))[:5]]
        py_tests = [t for t in top_tests if t.endswith(".py")]
        fe_tests = [t for t in top_tests if not t.endswith(".py")]
        cmds: list[str] = []
        if py_tests:
            rel_py = [t.removeprefix("backend/") for t in py_tests]
            cmds.append(f"cd backend && ../.venv/bin/python -m pytest -q --tb=short --disable-warnings {' '.join(rel_py)}")
        if fe_tests:
            rel_fe = [t.removeprefix("frontend/") for t in fe_tests]
            cmds.append(f"cd frontend && npx vitest run {' '.join(rel_fe)}")
        for c in cmds:
            print(f"Quiet run: {c}")
        if md_path.exists():
            added = _append_to_section(md_path, "## Проверки", "V", f"Прогнать целевые тесты: {', '.join(top_tests)}")
            print(f"Anchor updated: {added}")
    return 0


def _outline_python(path: Path, limit: int) -> list[str]:
    src = path.read_text(encoding="utf-8", errors="replace")
    total = len(src.splitlines())
    try:
        tree = ast.parse(src, filename=str(path))
    except SyntaxError as exc:
        return [f"{path} ({total} lines) — SyntaxError: {exc}"]

    out = [f"=== {path} ({total} lines) ==="]
    items: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            end = getattr(node, "end_lineno", node.lineno)
            items.append(f"  L{node.lineno:4d}-L{end:<4d} class {node.name}")
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    send = getattr(sub, "end_lineno", sub.lineno)
                    kind = "async def" if isinstance(sub, ast.AsyncFunctionDef) else "def"
                    args = ", ".join(a.arg for a in sub.args.args[:5])
                    if len(sub.args.args) > 5:
                        args += ", ..."
                    items.append(f"    L{sub.lineno:4d}-L{send:<4d} .{sub.name}({args}) [{kind}]")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = getattr(node, "end_lineno", node.lineno)
            route = ""
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
                    method = dec.func.attr.upper()
                    if method in {"GET", "POST", "PUT", "DELETE", "PATCH"} and dec.args and isinstance(dec.args[0], ast.Constant):
                        route = f" [@{method} {dec.args[0].value}]"
            kind = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
            args = ", ".join(a.arg for a in node.args.args[:5])
            if len(node.args.args) > 5:
                args += ", ..."
            items.append(f"  L{node.lineno:4d}-L{end:<4d} {kind} {node.name}({args}){route}")
    if len(items) > limit:
        out.extend(items[:limit])
        out.append(f"  ... (+{len(items) - limit} more symbols; pass --all to show everything)")
    else:
        out.extend(items)
    return out


TS_DECL_RE = re.compile(
    r"^\s*(export\s+default\s+function|export\s+async\s+function|export\s+function|async\s+function|function|export\s+class|class|export\s+type|export\s+interface|export\s+const)\s+([A-Za-z0-9_]+)"
)


def _outline_ts(path: Path, limit: int) -> list[str]:
    raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    total = len(raw_lines)
    out = [f"=== {path} ({total} lines) ==="]
    hits: list[tuple[int, str, str]] = []
    for idx, line in enumerate(raw_lines, 1):
        if len(line) - len(line.lstrip(" ")) > 2:
            continue
        m = TS_DECL_RE.match(line)
        if m:
            kw = re.sub(r"\s+", " ", m.group(1).strip())
            name = m.group(2)
            hits.append((idx, kw, name))

    items: list[str] = []
    for i, (lineno, kw, name) in enumerate(hits):
        next_line = hits[i + 1][0] - 1 if i + 1 < len(hits) else total
        span = f"L{lineno:4d}-L{next_line:<4d}" if "function" in kw or "class" in kw else f"L{lineno:4d}      "
        items.append(f"  {span} {kw} {name}")

    if len(items) > limit:
        out.extend(items[:limit])
        out.append(f"  ... (+{len(items) - limit} more symbols; pass --all to show everything)")
    else:
        out.extend(items)
    return out


def cmd_outline(args: argparse.Namespace) -> int:
    limit = 9999 if args.all else 55
    for raw in args.files:
        p = Path(raw)
        if not p.is_file():
            print(f"File not found: {raw}", file=sys.stderr)
            continue
        if p.suffix == ".py":
            lines = _outline_python(p, limit)
        else:
            lines = _outline_ts(p, limit)
        print("\n".join(lines))
    return 0


def _strip_lessons_section(anchor_text: str) -> list[str]:
    cleaned: list[str] = []
    skip_lessons = False
    for line in anchor_text.splitlines():
        if line.startswith("## Известные грабли"):
            skip_lessons = True
            continue
        if skip_lessons and line.startswith("## "):
            skip_lessons = False
        if not skip_lessons:
            cleaned.append(line)
    return cleaned


def cmd_handoff(args: argparse.Namespace) -> int:
    cwd = Path.cwd().resolve()
    slug = _resolve_slug(args.slug, cwd)
    md_path, meta_path = _paths(slug)
    if not md_path.exists():
        raise SystemExit(f"Error: active anchor not found ({md_path}).")

    hf = _handoff_file(cwd)
    hf.parent.mkdir(parents=True, exist_ok=True)
    touched, _, _ = _git_delta(meta_path)
    branch = _git(["branch", "--show-current"], _worktree_root(cwd)) or "detached"
    head = _git(["rev-parse", "--short", "HEAD"], _worktree_root(cwd)) or "none"

    cleaned_lines = _strip_lessons_section(md_path.read_text(encoding="utf-8"))
    next_step = f"\n## Следующий шаг для нового чата\n- {args.next.strip()}\n" if args.next else ""
    payload = (
        f"# Handoff ({datetime.now().strftime('%Y-%m-%d %H:%M')}) · ветка `{branch}` (`{head}`)\n"
        f"- Изменённые файлы в задаче: {', '.join(touched) if touched else '(нет незакоммиченных)'}\n\n"
        + "\n".join(cleaned_lines).strip()
        + "\n"
        + next_step
    )
    hf.write_text(payload, encoding="utf-8")
    print(f"Saved session handoff to {hf} ({len(payload.splitlines())} lines). Open a fresh chat and say 'продолжай по handoff'.")
    return 0


def cmd_learn(args: argparse.Namespace) -> int:
    cwd = Path.cwd().resolve()
    lf = _lessons_file(cwd)
    lf.parent.mkdir(parents=True, exist_ok=True)
    text = re.sub(r"\s+", " ", " ".join(args.text).strip()).lstrip("- ").strip()
    if not text:
        raise SystemExit("Error: empty lesson text.")
    date_tag = datetime.now().strftime("%Y-%m-%d")
    entry = f"- [{date_tag}] {text}"

    existing = _read_lessons(cwd)
    if any(text.lower() in l.lower() for l in existing):
        print(f"Lesson already recorded in {lf}")
        return 0

    kept = (existing + [entry])[-MAX_LESSONS:]
    header = "# Известные грабли и инварианты проекта (лимит 25 строк, общий для всех git-worktree)\n\n"
    lf.write_text(header + "\n".join(kept) + "\n", encoding="utf-8")
    print(f"Saved shared lesson to {lf} ({len(kept)}/{MAX_LESSONS}): {entry}")
    return 0


def _git_delta(meta_path: Path) -> tuple[list[str], list[str], list[str]]:
    if not meta_path.exists():
        cwd = _worktree_root(Path.cwd())
        current = _parse_porcelain(_git(["status", "--porcelain"], cwd))
        return sorted(current.keys()), [], []
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    cwd = Path(meta.get("cwd", "."))
    baseline: dict[str, str] = meta.get("baseline_dirty", {})
    current = _parse_porcelain(_git(["status", "--porcelain"], cwd))

    touched = sorted(p for p, st in current.items() if p not in baseline or baseline[p] != st)
    preserved = sorted(p for p in current if p in baseline and baseline[p] == current[p])
    reverted = sorted(p for p in baseline if p not in current)
    return touched, preserved, reverted


def _anchor_repo_root(meta_path: Path) -> Path:
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            raw = meta.get("cwd")
            if isinstance(raw, str) and raw and Path(raw).exists():
                return Path(raw).resolve()
        except Exception:
            pass
    return _worktree_root(Path.cwd().resolve())


def _has_real_conflict_markers(lines: list[str]) -> int | None:
    """Returns 1-based line number of conflict start only when a true <<<<<<< / ======= / >>>>>>> block exists."""
    state = 0
    start_line: int | None = None
    for idx, line in enumerate(lines, 1):
        if state == 0 and line.startswith("<<<<<<< "):
            state = 1
            start_line = idx
        elif state == 1 and (line == "=======" or line.startswith("======= ")):
            state = 2
        elif state == 2 and line.startswith(">>>>>>> "):
            return start_line
    return None


def _added_lines_with_lineno(root: Path, rel: str, status_code: str) -> list[tuple[int, str]]:
    """Extracts newly added lines (lineno, content) from git diff or untracked file."""
    full = root / rel
    if not full.is_file():
        return []
    if status_code == "??":
        raw_lines = full.read_text(encoding="utf-8", errors="replace").splitlines()
        return list(enumerate(raw_lines, 1))

    diff = _git(["diff", "-U0", "HEAD", "--", rel], root)
    if not diff:
        diff = _git(["diff", "-U0", "--", rel], root)
    added: list[tuple[int, str]] = []
    cur_line = 0
    hunk_re = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
    for dline in diff.splitlines():
        hm = hunk_re.match(dline)
        if hm:
            cur_line = int(hm.group(1))
            continue
        if dline.startswith("+") and not dline.startswith("+++"):
            added.append((cur_line, dline[1:]))
            cur_line += 1
        elif not dline.startswith("-"):
            cur_line += 1
    return added


def _run_diff_checks(md_path: Path | None, meta_path: Path) -> tuple[list[str], list[str]]:
    """Deterministic 0-token static gate on task-touched files. Returns (errors, advisories)."""
    errors: list[str] = []
    advisories: list[str] = []

    root = _anchor_repo_root(meta_path)
    caller_wt = _worktree_root(Path.cwd().resolve())
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            recorded_wt = Path(meta.get("cwd", "")).resolve() if meta.get("cwd") else root
            recorded_common = Path(meta.get("common_root", "")).resolve() if meta.get("common_root") else recorded_wt
            caller_common = _common_repo_root(caller_wt)
            if caller_common == recorded_common and caller_wt != recorded_wt:
                errors.append(
                    f"WORKTREE MISMATCH: якорь открыт в `{recorded_wt}`, но текущая команда вызвана из соседнего worktree `{caller_wt}`!"
                )
        except Exception:
            pass

    touched, _, _ = _git_delta(meta_path)
    status_map = _parse_porcelain(_git(["status", "--porcelain"], root))

    for rel in touched:
        full = root / rel
        if not full.is_file():
            continue
        try:
            if full.stat().st_size > 2_000_000:
                continue
            raw_bytes = full.read_bytes()
            if b"\x00" in raw_bytes[:4096]:
                continue
            src = raw_bytes.decode("utf-8", errors="replace")
        except Exception:
            continue

        lines = src.splitlines()

        # 1) Merge conflict markers
        c_line = _has_real_conflict_markers(lines)
        if c_line is not None:
            errors.append(f"{rel}:{c_line} — оставлены маркеры git-конфликта (<<<<<<< / ======= / >>>>>>>)")

        # 2) Python AST syntax check
        if rel.endswith(".py"):
            try:
                ast.parse(src, filename=rel)
            except SyntaxError as exc:
                errors.append(f"{rel}:{exc.lineno or 1} — Python SyntaxError: {exc.msg}")

        # 3) Added lines checks: debug statements & high-confidence secrets
        st_code = status_map.get(rel, " M")
        added_lines = _added_lines_with_lineno(root, rel, st_code)
        is_test = _is_test_file(rel)

        for lineno, content in added_lines:
            if not is_test:
                if rel.endswith(".py") and PY_DEBUG_RE.match(content):
                    errors.append(f"{rel}:{lineno} — забытый отладочный вызов `{content.strip()}`")
                elif rel.endswith((".ts", ".tsx", ".js", ".jsx", ".mjs")) and JS_DEBUG_RE.match(content):
                    errors.append(f"{rel}:{lineno} — забытый `debugger` в коде")

            for label, pat in SECRET_PATTERNS:
                if pat.search(content):
                    errors.append(f"{rel}:{lineno} — похож на зашитый секрет ({label}); вынеси в env!")

    # 4) Advisory: check if touched production files have high-confidence matching tests
    if touched and md_path and md_path.exists():
        matched_tests = _rank_tests_for_files(root, touched, min_score=80)
        if matched_tests:
            anchor_txt = md_path.read_text(encoding="utf-8")
            proof_chunks = [
                pm.group(1).lower()
                for l in anchor_txt.splitlines()
                if re.match(r"^\s*-\s*\[[xX]\]\s+V\d+:", l)
                and (pm := re.search(r"\(([^()]+)\)\s*$", l))
            ]
            proof_keywords = ("pytest", "vitest", "passed", "test", "тест", "прогнан", "зелен", "зелён", "smoke")
            has_test_proof = any(any(k in pc for k in proof_keywords) for pc in proof_chunks)
            if not has_test_proof:
                top = ", ".join(sorted(matched_tests.keys())[:4])
                advisories.append(
                    f"Для изменённых файлов найдены профильные тесты ({top}), но в закрытых V* не видно упоминания прогона pytest/vitest."
                )

    return errors, advisories


def cmd_check_diff(args: argparse.Namespace) -> int:
    slug = _resolve_slug(args.slug)
    md_path, meta_path = _paths(slug)
    errors, advisories = _run_diff_checks(md_path if md_path.exists() else None, meta_path)
    touched, _, _ = _git_delta(meta_path)
    print(f"Checked task-touched files ({len(touched)}): {', '.join(touched) if touched else '(none)'}")
    for adv in advisories:
        print(f"ADVISORY: {adv}")
    if errors:
        print("\nDIFF GATE FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print("DIFF GATE OK: syntax, conflict markers, debug traps, secrets & worktree boundary clean.")
    return 0


def cmd_review_brief(args: argparse.Namespace) -> int:
    """Builds a self-contained, zero-chat-bias prompt for a fresh read-only Evaluator subagent."""
    slug = _resolve_slug(args.slug)
    md_path, meta_path = _paths(slug)
    if not md_path.exists():
        raise SystemExit(f"Error: active anchor not found ({md_path}). Run `anchor.py init --goal ...` first.")

    root = _anchor_repo_root(meta_path)
    touched, _, reverted = _git_delta(meta_path)
    cleaned_anchor = "\n".join(_strip_lessons_section(md_path.read_text(encoding="utf-8"))).strip()

    status_map = _parse_porcelain(_git(["status", "--porcelain"], root))
    tracked_touched = [f for f in touched if status_map.get(f) != "??"]
    untracked_touched = [f for f in touched if status_map.get(f) == "??"]

    stat_out = _git(["diff", "--stat", "HEAD", "--", *tracked_touched], root) if tracked_touched else ""
    diff_chunks: list[str] = []
    if tracked_touched:
        raw_diff = _git(["diff", "-U3", "HEAD", "--", *tracked_touched], root)
        if raw_diff:
            diff_chunks.extend(raw_diff.splitlines())

    for rel in untracked_touched:
        full = root / rel
        if full.is_file() and full.stat().st_size < 200_000:
            preview = full.read_text(encoding="utf-8", errors="replace").splitlines()[:60]
            diff_chunks.append(f"--- /dev/null\n+++ b/{rel} (new untracked file, showing up to 60 lines)")
            diff_chunks.extend(f"+{l}" for l in preview)

    max_lines = max(40, args.max_diff_lines)
    truncated_note = ""
    if len(diff_chunks) > max_lines:
        omitted = len(diff_chunks) - max_lines
        diff_chunks = diff_chunks[:max_lines]
        truncated_note = f"\n... [diff обрезан на {omitted} строк; открой затронутые файлы напрямую read-only в `{root}`]"

    reverted_warn = (
        f"\nВНИМАНИЕ: исходно грязные файлы до старта задачи изменили статус: {', '.join(reverted)}\n"
        if reverted
        else ""
    )

    if args.for_tests:
        lines = cleaned_anchor.splitlines()
        req_lines = [l for l in lines if re.match(r"^\s*-\s*(Цель:|\[[ xX]\]\s*[RE]\d+:)", l) or l.strip().startswith("## ")]
        outlines: list[str] = []
        for rel in touched:
            fp = root / rel
            if fp.is_file() and fp.suffix in {".py", ".ts", ".tsx", ".js", ".jsx"}:
                try:
                    out_txt = _outline_file(fp, show_all=False)
                    if out_txt:
                        outlines.append(f"### {rel}\n```text\n{out_txt}\n```")
                except Exception:
                    pass
        brief = (
            "# Бриф для независимого автора тестов (Shift-style, без подглядывания в реализацию)\n\n"
            "Ты — независимый инженер по тестам. Ты НЕ видел дифф реализации и НЕ должен на него опираться.\n"
            "Напиши независимые тесты по требованиям `R*`, крайним случаям `E*` и публичным сигнатурам ниже.\n\n"
            f"## Рабочий каталог\n`{root}`\n"
            f"- Затронутые файлы ({len(touched)}): {', '.join(touched) if touched else '(нет)'}\n\n"
            "## Цель, требования R* и риски E*\n"
            f"{chr(10).join(req_lines) if req_lines else cleaned_anchor}\n\n"
            "## Публичные сигнатуры (AST-карта, без тела функций)\n"
            f"{chr(10).join(outlines) if outlines else '(не удалось извлечь сигнатуры)'}\n\n"
            "## Формат ответа\n"
            "- Список конкретных тест-кейсов (позитивные, граничные, роли/сбои/повторы) и готовый файл теста.\n"
        )
        if args.out:
            out_path = Path(args.out).expanduser().resolve()
            out_path.write_text(brief, encoding="utf-8")
            print(f"Saved independent test brief to {out_path} ({len(brief.splitlines())} lines).")
        else:
            print(brief)
        return 0

    brief = (
        "# Бриф для независимого холодного ревьюера (Read-Only Subagent Evaluator)\n\n"
        "Ты — независимый ревьюер кода (read-only). Ты НЕ писал этот код и не видел переписку автора.\n"
        "Твоя задача — без авторской предвзятости проверить реализацию по требованиям `R*` и рискам `E*` ниже.\n\n"
        "## Что искать в первую очередь\n"
        "1. Пропущенные пункты или неточные условия из `R*`.\n"
        "2. Роли, права и сессии (включая служебный вход / имперсонацию — не портятся ли чужие статусы/данные).\n"
        "3. Гонки, таймауты внешних API, повторные клики (идемпотентность), мобильный экран `390px` / WebView.\n"
        "4. Сломанные импорты, типы, граничные `null/undefined` и нарушение контрактов существующих тестов.\n\n"
        f"## Рабочий каталог\n`{root}`\n"
        f"- Затронутые файлы задачи ({len(touched)}): {', '.join(touched) if touched else '(нет незакоммиченных изменений)'}\n"
        f"{reverted_warn}\n"
        "## Якорь требований и инвариантов\n"
        f"{cleaned_anchor}\n\n"
        "## Сводка git diff --stat\n"
        f"```text\n{stat_out or '(нет diff по отслеживаемым файлам)'}\n```\n\n"
        "## Патч изменений\n"
        f"```diff\n{chr(10).join(diff_chunks) if diff_chunks else '(пусто)'}{truncated_note}\n```\n\n"
        "## Формат твоего ответа (строго <= 20 строк, без воды и комплиментов)\n"
        "- Первая строка: `ВЕРДИКТ: OK` или `ВЕРДИКТ: BLOCK`\n"
        "- Далее только конкретные находки: `файл:строка — что сломается и при каком условии`.\n"
    )

    if args.out:
        out_path = Path(args.out).expanduser().resolve()
        out_path.write_text(brief, encoding="utf-8")
        print(f"Saved cold-review brief to {out_path} ({len(brief.splitlines())} lines).")
    else:
        print(brief)
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    slug = _resolve_slug(args.slug)
    md_path, meta_path = _paths(slug)
    if not md_path.exists():
        raise SystemExit(f"Error: active anchor not found ({md_path}). Run `anchor.py init --goal ...`.")
    print(md_path.read_text(encoding="utf-8").rstrip())
    touched, preserved, reverted = _git_delta(meta_path)
    print("\n--- Git Delta vs Task Start ---")
    print("Changed/added in this task:", ", ".join(touched) if touched else "(none)")
    print("Pre-existing dirty preserved:", ", ".join(preserved) if preserved else "(none)")
    if reverted:
        print("WARNING - pre-existing dirty files no longer dirty:", ", ".join(reverted))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    slug = _resolve_slug(args.slug)
    md_path, meta_path = _paths(slug)
    if not md_path.exists():
        raise SystemExit(f"Error: active anchor not found ({md_path}).")
    unchecked: list[str] = []
    for line in md_path.read_text(encoding="utf-8").splitlines():
        m = CHECKBOX_RE.match(line)
        if m and m.group(2) == " ":
            unchecked.append(line.strip())

    touched, _, reverted = _git_delta(meta_path)
    print(f"Anchor: {md_path}")
    print("Files touched in this task:", ", ".join(touched) if touched else "(none)")
    if reverted:
        print("WARNING: pre-existing dirty files were altered/cleaned:", ", ".join(reverted))

    diff_errors: list[str] = []
    diff_advisories: list[str] = []
    if not args.skip_diff_check:
        diff_errors, diff_advisories = _run_diff_checks(md_path, meta_path)
        for adv in diff_advisories:
            print(f"ADVISORY: {adv}")

    # Deterministic proof freshness check (Completely-style: done is earned, not asserted)
    if meta_path.exists():
        try:
            meta = _load_meta(meta_path)
            lv = meta.get("last_verify")
            if isinstance(lv, dict):
                cur_sha = _diff_fingerprint(_anchor_repo_root(meta_path))
                if lv.get("exit_code") != 0:
                    diff_errors.append(f"Последний run-verify упал (exit {lv.get('exit_code')}): {lv.get('cmd')}")
                elif lv.get("diff_sha") != cur_sha and not getattr(args, "allow_stale_verify", False):
                    diff_errors.append(
                        f"Протухшее подтверждение: код изменился после run-verify ({lv.get('diff_sha')} -> {cur_sha}). "
                        f"Перезапусти: anchor.py run-verify \"{lv.get('cmd')}\""
                    )
                else:
                    print(f"Verified run-verify: {lv.get('cmd')} (exit 0, diff {lv.get('diff_sha')})")
        except Exception:
            pass

    if unchecked or diff_errors:
        if unchecked:
            print("\nANCHOR VERIFY FAILED — unchecked items remain:", file=sys.stderr)
            for item in unchecked:
                print(f"  {item}", file=sys.stderr)
        if diff_errors:
            print("\nANCHOR VERIFY FAILED — deterministic diff gate errors:", file=sys.stderr)
            for err in diff_errors:
                print(f"  - {err}", file=sys.stderr)
        return 1

    print("ANCHOR VERIFIED: all requirements, edge cases, checks [x] and static diff gate clean.")
    return 0


def cmd_clean(args: argparse.Namespace) -> int:
    cwd = Path.cwd().resolve()
    slug = _resolve_slug(args.slug, cwd)
    md_path, meta_path = _paths(slug)
    ptr = _ptr_path(cwd)
    for p in (md_path, meta_path):
        if p.exists():
            p.unlink()
    if ptr.exists() and ptr.read_text(encoding="utf-8").strip() == slug:
        ptr.unlink()
    print(f"Cleaned anchor '{slug}'.")
    return 0


def _replace_marker_block(existing: str, snippet: str) -> str:
    snippet_clean = snippet.strip()
    if HARNESS_MARKER_START in existing and HARNESS_MARKER_END in existing:
        start_idx = existing.index(HARNESS_MARKER_START)
        end_idx = existing.index(HARNESS_MARKER_END) + len(HARNESS_MARKER_END)
        return existing[:start_idx] + snippet_clean + existing[end_idx:]
    sep = "" if not existing.strip() else ("\n" if existing.endswith("\n\n") else ("\n\n" if not existing.endswith("\n") else "\n"))
    return existing + sep + snippet_clean + "\n"


def _run_installed_smoke(anchor_bin: Path, plugin_scripts_dir: Path) -> None:
    smoke_dir = Path(tempfile.mkdtemp(prefix="harness-update-smoke-"))
    try:
        subprocess.run(
            [sys.executable, str(anchor_bin), "init", "--goal", "Update smoke", "--req", "Verify v4"],
            cwd=str(smoke_dir),
            check=True,
            capture_output=True,
            text=True,
        )
        pre_hook = plugin_scripts_dir / "hook_pre_compact.py"
        if pre_hook.is_file():
            res = subprocess.run(
                [sys.executable, str(pre_hook)],
                input=json.dumps({"cwd": str(smoke_dir)}),
                capture_output=True,
                text=True,
                check=True,
            )
            if "HARNESS-ANCHOR" not in res.stdout:
                raise RuntimeError("PreCompact hook smoke test did not emit HARNESS-ANCHOR")

        ups_hook = plugin_scripts_dir / "hook_user_prompt_submit.py"
        if ups_hook.is_file():
            res_ups = subprocess.run(
                [sys.executable, str(ups_hook)],
                input=json.dumps({"cwd": str(smoke_dir)}),
                capture_output=True,
                text=True,
                check=True,
            )
            if "UserPromptSubmit" not in res_ups.stdout or "Update smoke" not in res_ups.stdout:
                raise RuntimeError(f"UserPromptSubmit smoke test did not emit active anchor: {res_ups.stdout}")
            res_ups_other = subprocess.run(
                [sys.executable, str(ups_hook)],
                input=json.dumps({"cwd": str(smoke_dir), "session_id": "other-chat-session"}),
                capture_output=True,
                text=True,
                check=True,
            )
            if "Update smoke" in res_ups_other.stdout:
                raise RuntimeError(f"UserPromptSubmit leaked anchor into another session: {res_ups_other.stdout}")

        stop_hook = plugin_scripts_dir / "hook_stop.py"
        if stop_hook.is_file():
            res_block = subprocess.run(
                [sys.executable, str(stop_hook)],
                input=json.dumps({"cwd": str(smoke_dir), "last_assistant_message": "Готово."}),
                capture_output=True,
                text=True,
                check=True,
            )
            if '"decision": "block"' not in res_block.stdout:
                raise RuntimeError("Stop hook smoke test failed to block unchecked R1")
            res_other_sess = subprocess.run(
                [sys.executable, str(stop_hook)],
                input=json.dumps({"cwd": str(smoke_dir), "session_id": "other-chat-session", "last_assistant_message": "Готово."}),
                capture_output=True,
                text=True,
                check=True,
            )
            if res_other_sess.stdout.strip():
                raise RuntimeError(f"Stop hook leaked anchor into another session: {res_other_sess.stdout}")

        pre_tool = plugin_scripts_dir / "hook_pre_tool_use.py"
        if pre_tool.is_file():
            res_allow = subprocess.run(
                [sys.executable, str(pre_tool)],
                input=json.dumps(
                    {
                        "cwd": str(smoke_dir),
                        "workspace_cwd": str(smoke_dir),
                        "hook_event_name": "PreToolUse",
                        "tool_name": "Write",
                        "tool_input": {"file_path": str(smoke_dir / "ok.txt")},
                    }
                ),
                capture_output=True,
                text=True,
                check=True,
            )
            if res_allow.stdout.strip():
                raise RuntimeError(f"PreToolUse hook unexpectedly blocked local file: {res_allow.stdout}")

        subprocess.run(
            [sys.executable, str(anchor_bin), "done", "R1", "E1..E3", "V1..V2", "--proof", "smoke passed"],
            cwd=str(smoke_dir),
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            [sys.executable, str(anchor_bin), "verify"],
            cwd=str(smoke_dir),
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            [sys.executable, str(anchor_bin), "clean"],
            cwd=str(smoke_dir),
            check=True,
            capture_output=True,
            text=True,
        )
    finally:
        shutil.rmtree(smoke_dir, ignore_errors=True)


def cmd_doctor(args: argparse.Namespace) -> int:
    """AgentShield-style health check of the installed harness-anchor + harness-guard setup."""
    home = Path(os.environ.get("HOME", str(Path.home()))).resolve()
    codex_dir = home / ".codex"
    skill_dir = codex_dir / "skills" / "harness-anchor"
    mkt_plugin = home / ".local" / "share" / "codex-harness-guard" / "marketplace" / "plugin"
    cache_root = codex_dir / "plugins" / "cache" / "local-harness-guard" / "harness-guard"
    cfg_path = codex_dir / "config.toml"

    issues: list[str] = []
    warnings: list[str] = []
    ok: list[str] = []

    # 1) Global skill files
    if (skill_dir / "SKILL.md").is_file() and (skill_dir / "scripts" / "anchor.py").is_file():
        ok.append(f"skill: {skill_dir}")
    else:
        issues.append(f"Missing global skill files in {skill_dir}")

    # 2) Marketplace vs ALL cached plugin versions (SHA-256 parity)
    def _sha256(p: Path) -> str:
        return hashlib.sha256(p.read_bytes()).hexdigest()

    if not mkt_plugin.is_dir():
        issues.append(f"Missing marketplace plugin at {mkt_plugin}")
    else:
        check_rels = [
            Path(".codex-plugin/plugin.json"),
            Path("hooks/hooks.codex.json"),
            *[Path("scripts") / p.name for p in sorted((mkt_plugin / "scripts").glob("*.py"))],
        ]
        try:
            mkt_ver = json.loads((mkt_plugin / ".codex-plugin/plugin.json").read_text(encoding="utf-8")).get("version")
        except Exception as exc:
            mkt_ver = None
            issues.append(f"Invalid marketplace plugin.json: {exc}")
        ok.append(f"marketplace plugin: v{mkt_ver} ({len(check_rels)} files)")

        if not cache_root.is_dir():
            issues.append(f"Missing plugin cache dir: {cache_root}")
        else:
            ver_dirs = sorted(d for d in cache_root.iterdir() if d.is_dir() and not d.is_symlink())
            if not ver_dirs:
                issues.append(f"No cached versions inside {cache_root}")
            for vd in ver_dirs:
                mismatches = []
                for rel in check_rels:
                    src = mkt_plugin / rel
                    dst = vd / rel
                    if not dst.is_file() or _sha256(src) != _sha256(dst):
                        mismatches.append(str(rel))
                if mismatches:
                    issues.append(f"Cache drift in {vd.name}: {', '.join(mismatches)} (run `anchor.py update`)")
                else:
                    ok.append(f"cache {vd.name}: in sync (SHA-256 match)")

    # 3) config.toml validity + dead hooks.json state entries
    if cfg_path.is_file():
        try:
            import tomllib
            raw_cfg = cfg_path.read_text(encoding="utf-8")
            tomllib.loads(raw_cfg)
            ok.append("config.toml: valid TOML")
            legacy_hooks = codex_dir / "hooks.json"
            if not legacy_hooks.exists() and '.codex/hooks.json:' in raw_cfg:
                warnings.append("config.toml has stale [hooks.state.\".../.codex/hooks.json:...\"] entries (file absent)")
        except Exception as exc:
            issues.append(f"config.toml invalid TOML: {exc}")
    else:
        warnings.append(f"config.toml not found at {cfg_path}")

    # 4) Stale /tmp anchors > 24h
    stale = [
        p for p in TMP_DIR.glob("harness-anchor-*.md")
        if (time.time() - p.stat().st_mtime) > 24 * 3600
    ]
    if stale:
        warnings.append(f"{len(stale)} stale anchor(s) in /tmp older than 24h")
    else:
        ok.append("/tmp anchors: no stale files > 24h")

    # 5) Smoke-test cached hooks
    if mkt_plugin.is_dir():
        smoke_dir = mkt_plugin / "scripts"
        if cache_root.is_dir():
            ver_dirs = sorted(d for d in cache_root.iterdir() if d.is_dir())
            if ver_dirs and (ver_dirs[-1] / "scripts").is_dir():
                smoke_dir = ver_dirs[-1] / "scripts"
        try:
            _run_installed_smoke(skill_dir / "scripts" / "anchor.py", smoke_dir)
            ok.append(f"hooks smoke test ({smoke_dir}): PASSED")
        except Exception as exc:
            issues.append(f"Hooks smoke test failed ({smoke_dir}): {exc}")

    for line in ok:
        print(f"  [OK]   {line}")
    for line in warnings:
        print(f"  [WARN] {line}")
    for line in issues:
        print(f"  [FAIL] {line}", file=sys.stderr)

    if issues:
        print(f"\nDOCTOR FAILED: {len(issues)} issue(s), {len(warnings)} warning(s).", file=sys.stderr)
        return 1
    print(f"\nDOCTOR HEALTHY: {len(ok)} checks passed, {len(warnings)} warning(s).")
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    """1-command self-updater from Evgeny-Zverik/codex-kit (or --source-dir) with backup & smoke test."""
    home = Path(os.environ.get("HOME", str(Path.home()))).resolve()
    codex_dir = home / ".codex"
    skill_dst = codex_dir / "skills" / "harness-anchor"
    guard_dst = home / ".local" / "share" / "codex-harness-guard" / "marketplace"
    agents_md = codex_dir / "AGENTS.md"

    temp_clone: Path | None = None
    try:
        if args.source_dir:
            src_root = Path(args.source_dir).expanduser().resolve()
        else:
            temp_clone = Path(tempfile.mkdtemp(prefix="codex-kit-update-"))
            clone_res = subprocess.run(
                ["git", "clone", "--depth", "1", "--branch", args.branch, args.repo, str(temp_clone)],
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
            if clone_res.returncode != 0:
                raise SystemExit(f"Error cloning {args.repo}:\n{clone_res.stderr.strip()}")
            src_root = temp_clone

        skill_src = src_root / "skills" / "harness-anchor"
        guard_src = src_root / "plugins" / "codex-harness-guard" / "marketplace"
        snippet_src = src_root / "snippets" / "AGENTS.harness-anchor.md"
        for req_path in (skill_src, guard_src, snippet_src):
            if not req_path.exists():
                raise SystemExit(f"Error: expected path missing in codex-kit source: {req_path}")

        rev = _git(["rev-parse", "--short", "HEAD"], src_root) or "local"
        if args.dry_run:
            print(f"[DRY-RUN] Ready to update from {src_root} ({rev}):")
            print(f"  - Skill  -> {skill_dst}")
            print(f"  - Guard  -> {guard_dst}")
            print(f"  - Rules  -> {agents_md} (markers {HARNESS_MARKER_START}..end)")
            return 0

        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_dir = codex_dir / "backups" / f"codex-kit-update-{ts}"
        backup_dir.mkdir(parents=True, exist_ok=True)
        if agents_md.is_file():
            shutil.copy2(agents_md, backup_dir / "AGENTS.md")
        if skill_dst.is_dir():
            shutil.copytree(skill_dst, backup_dir / "harness-anchor.prev")
        if guard_dst.is_dir():
            shutil.copytree(guard_dst, backup_dir / "marketplace.prev")

        # 1) Update global skill
        skill_dst.parent.mkdir(parents=True, exist_ok=True)
        if skill_dst.exists():
            shutil.rmtree(skill_dst)
        shutil.copytree(skill_src, skill_dst)
        (skill_dst / "scripts" / "anchor.py").chmod(0o755)

        # Optional: keep project-local mirror in lockstep if present
        updated_local_mirror = ""
        if not args.global_only:
            wt = _worktree_root(Path.cwd().resolve())
            local_mirror = wt / ".agents" / "skills" / "harness-anchor"
            if (local_mirror / "scripts" / "anchor.py").is_file() and local_mirror.resolve() != skill_dst.resolve():
                shutil.rmtree(local_mirror)
                shutil.copytree(skill_src, local_mirror)
                (local_mirror / "scripts" / "anchor.py").chmod(0o755)
                updated_local_mirror = str(local_mirror)

        # 2) Update local plugin hooks
        guard_dst.parent.mkdir(parents=True, exist_ok=True)
        if guard_dst.exists():
            shutil.rmtree(guard_dst)
        shutil.copytree(guard_src, guard_dst)
        scripts_dir = guard_dst / "plugin" / "scripts"
        for py_hook in scripts_dir.glob("*.py"):
            py_hook.chmod(0o755)

        # 2b) Sync Codex plugin cache so Codex never keeps executing stale hooks after update
        synced_caches: list[Path] = []
        plugin_src_dir = guard_dst / "plugin"
        cache_root = codex_dir / "plugins" / "cache" / "local-harness-guard" / "harness-guard"
        plugin_version = "1.0.0"
        manifest_path = plugin_src_dir / ".codex-plugin" / "plugin.json"
        if manifest_path.is_file():
            try:
                plugin_version = str(json.loads(manifest_path.read_text(encoding="utf-8")).get("version") or "1.0.0").strip()
            except Exception:
                pass
        cache_targets: list[Path] = []
        if cache_root.is_dir():
            for existing_ver in sorted(cache_root.iterdir()):
                if existing_ver.is_dir() and not existing_ver.is_symlink():
                    cache_targets.append(existing_ver)
        new_ver_dir = cache_root / plugin_version
        if new_ver_dir not in cache_targets:
            cache_targets.append(new_ver_dir)
        for target_dir in cache_targets:
            target_dir.parent.mkdir(parents=True, exist_ok=True)
            if target_dir.exists():
                shutil.rmtree(target_dir)
            shutil.copytree(plugin_src_dir, target_dir)
            for py_hook in (target_dir / "scripts").glob("*.py"):
                py_hook.chmod(0o755)
            synced_caches.append(target_dir)

        hooks_changed = False
        prev_hooks_cfg = backup_dir / "marketplace.prev" / "plugin" / "hooks" / "hooks.codex.json"
        cur_hooks_cfg = plugin_src_dir / "hooks" / "hooks.codex.json"
        if cur_hooks_cfg.is_file():
            hooks_changed = (not prev_hooks_cfg.is_file()) or (
                prev_hooks_cfg.read_bytes() != cur_hooks_cfg.read_bytes()
            )

        # 3) Remove legacy duplicate ~/.codex/hooks.json entries for codex-harness-guard (prevents double-firing with plugin)
        cleaned_dup_hooks = ""
        legacy_hooks_file = codex_dir / "hooks.json"
        if legacy_hooks_file.is_file():
            try:
                raw_hooks = legacy_hooks_file.read_text(encoding="utf-8")
                if "codex-harness-guard" in raw_hooks:
                    shutil.copy2(legacy_hooks_file, backup_dir / "hooks.json.dup")
                    hdata = json.loads(raw_hooks)
                    hooks_map = hdata.get("hooks") if isinstance(hdata, dict) else None
                    if isinstance(hooks_map, dict):
                        new_map: dict[str, list] = {}
                        for ev, groups in hooks_map.items():
                            if not isinstance(groups, list):
                                new_map[ev] = groups
                                continue
                            kept_groups = []
                            for grp in groups:
                                if not isinstance(grp, dict) or not isinstance(grp.get("hooks"), list):
                                    kept_groups.append(grp)
                                    continue
                                kept_h = [
                                    h for h in grp["hooks"]
                                    if not (isinstance(h, dict) and "codex-harness-guard" in str(h.get("command", "")))
                                ]
                                if kept_h:
                                    kept_groups.append({**grp, "hooks": kept_h})
                            if kept_groups:
                                new_map[ev] = kept_groups
                        if new_map:
                            hdata["hooks"] = new_map
                            legacy_hooks_file.write_text(json.dumps(hdata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                            cleaned_dup_hooks = f"stripped duplicate entries from {legacy_hooks_file}"
                        else:
                            legacy_hooks_file.unlink()
                            cleaned_dup_hooks = f"removed duplicate {legacy_hooks_file}"
            except Exception:
                pass

        # 4) Update marker block in ~/.codex/AGENTS.md without disturbing designer or personal rules
        snippet_txt = snippet_src.read_text(encoding="utf-8")
        existing_agents = agents_md.read_text(encoding="utf-8") if agents_md.is_file() else ""
        agents_md.parent.mkdir(parents=True, exist_ok=True)
        agents_md.write_text(_replace_marker_block(existing_agents, snippet_txt), encoding="utf-8")

        # 5) Smoke test installed artifacts (test the synced plugin cache when present, not only marketplace)
        smoke_scripts_dir = (new_ver_dir / "scripts") if (new_ver_dir / "scripts").is_dir() else scripts_dir
        _run_installed_smoke(skill_dst / "scripts" / "anchor.py", smoke_scripts_dir)

        print(f"Updated harness-anchor + harness-guard ({plugin_version}) to {rev}!")
        print(f"  Backup : {backup_dir}")
        print(f"  Skill  : {skill_dst}")
        if updated_local_mirror:
            print(f"  Mirror : {updated_local_mirror}")
        print(f"  Hooks  : {guard_dst}")
        for sc in synced_caches:
            print(f"  Cache  : {sc}")
        if cleaned_dup_hooks:
            print(f"  Dedup  : {cleaned_dup_hooks}")
        print(f"  AGENTS : {agents_md}")
        if hooks_changed:
            print("  ВАЖНО  : Обновлён hooks.codex.json — при следующем ходе подтвердите Trust в Codex.")
        print("Перезапустите приложение Codex (и при запросе доверия к обновлённым хукам нажмите «Разрешить / Trust»).")
        return 0
    finally:
        if temp_clone and temp_clone.exists():
            shutil.rmtree(temp_clone, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Harness Anchor v4: working memory, AST outline, test impact, cold review brief, diff gate & updater"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("slug", nargs="?", default=None)
    p_init.add_argument("--goal", required=True)
    p_init.add_argument("--req", action="append")
    p_init.add_argument("--edge", action="append")
    p_init.add_argument("--verify", action="append")
    p_init.add_argument("--no-ptr", action="store_true", help="Do not overwrite current worktree default pointer")
    p_init.set_defaults(func=cmd_init)

    for name, fn in (
        ("add-req", cmd_add_req),
        ("add-fact", cmd_add_fact),
        ("dead-end", cmd_dead_end),
        ("add-verify", cmd_add_verify),
    ):
        p = sub.add_parser(name)
        p.add_argument("args", nargs="+")
        p.set_defaults(func=fn)

    p_done = sub.add_parser("done")
    p_done.add_argument("args", nargs="+")
    p_done.add_argument("--proof", default="")
    p_done.set_defaults(func=cmd_done)

    p_imp = sub.add_parser("impact")
    p_imp.add_argument("files", nargs="+")
    p_imp.add_argument("--slug", default=None)
    p_imp.set_defaults(func=cmd_impact)

    p_out = sub.add_parser("outline")
    p_out.add_argument("files", nargs="+")
    p_out.add_argument("--all", action="store_true")
    p_out.set_defaults(func=cmd_outline)

    p_ho = sub.add_parser("handoff")
    p_ho.add_argument("slug", nargs="?", default=None)
    p_ho.add_argument("--next", default="")
    p_ho.set_defaults(func=cmd_handoff)

    p_learn = sub.add_parser("learn")
    p_learn.add_argument("text", nargs="+")
    p_learn.set_defaults(func=cmd_learn)

    p_cd = sub.add_parser("check-diff")
    p_cd.add_argument("slug", nargs="?", default=None)
    p_cd.set_defaults(func=cmd_check_diff)

    p_rb = sub.add_parser("review-brief")
    p_rb.add_argument("slug", nargs="?", default=None)
    p_rb.add_argument("--max-diff-lines", type=int, default=260)
    p_rb.add_argument("--out", default="")
    p_rb.add_argument("--for-tests", action="store_true", help="Emit goal, R*/E* and AST outlines only (no patch body)")
    p_rb.set_defaults(func=cmd_review_brief)

    p_rv = sub.add_parser("run-verify")
    p_rv.add_argument("--slug", default=None)
    p_rv.add_argument("command", nargs="+")
    p_rv.set_defaults(func=cmd_run_verify)

    p_dr = sub.add_parser("doctor")
    p_dr.set_defaults(func=cmd_doctor)

    p_up = sub.add_parser("update")
    p_up.add_argument("--repo", default=DEFAULT_KIT_REPO)
    p_up.add_argument("--branch", default="main")
    p_up.add_argument("--source-dir", default="")
    p_up.add_argument("--global-only", action="store_true")
    p_up.add_argument("--dry-run", action="store_true")
    p_up.set_defaults(func=cmd_update)

    p_st = sub.add_parser("status")
    p_st.add_argument("slug", nargs="?", default=None)
    p_st.set_defaults(func=cmd_status)

    p_ve = sub.add_parser("verify")
    p_ve.add_argument("slug", nargs="?", default=None)
    p_ve.add_argument("--skip-diff-check", action="store_true")
    p_ve.add_argument("--allow-stale-verify", action="store_true")
    p_ve.set_defaults(func=cmd_verify)

    p_cl = sub.add_parser("clean")
    p_cl.add_argument("slug", nargs="?", default=None)
    p_cl.set_defaults(func=cmd_clean)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
