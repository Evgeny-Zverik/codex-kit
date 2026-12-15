#!/usr/bin/env python3
"""External working-memory, AST outline, test-impact, dead-end & handoff manager for coding agents."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

TMP_DIR = Path("/tmp")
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


def _git(args: list[str], cwd: Path) -> str:
    try:
        res = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=5,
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


def _cwd_key(cwd: Path) -> str:
    root = _worktree_root(cwd)
    digest = hashlib.sha1(str(root).encode("utf-8")).hexdigest()[:8]
    name = re.sub(r"[^a-zA-Z0-9]+", "-", root.name).strip("-").lower() or "worktree"
    return f"{name[:32]}-{digest}"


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
            entries[line[3:].strip()] = line[:2]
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


def cmd_init(args: argparse.Namespace) -> int:
    cwd = Path.cwd().resolve()
    root = _worktree_root(cwd)
    slug = _slugify(args.slug) if args.slug and args.slug != "auto" else _cwd_key(cwd)
    md_path, meta_path = _paths(slug)
    _ptr_path(cwd).write_text(slug, encoding="utf-8")

    branch = _git(["branch", "--show-current"], root) or "detached"
    head = _git(["rev-parse", "--short", "HEAD"], root) or "none"
    baseline = _parse_porcelain(_git(["status", "--porcelain"], root))

    meta = {
        "slug": slug,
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


def cmd_dead_end(args: argparse.Namespace) -> int:
    slug, text = _pop_slug_and_text(args.args)
    md_path, _ = _paths(slug)
    print("Recorded dead-end:", _append_to_section(md_path, "## Тупики", None, text, full_header="## Тупики / не повторять"))
    return 0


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


def cmd_impact(args: argparse.Namespace) -> int:
    cwd = Path.cwd().resolve()
    root = _worktree_root(cwd)
    slug = _resolve_slug(args.slug, cwd)
    md_path, _ = _paths(slug)

    tracked = _git(["ls-files"], root).splitlines()
    test_candidates = [
        f
        for f in tracked
        if Path(f).name not in IGNORED_TEST_NAMES
        and ("__tests__/" in f or "/tests/" in f or f.startswith("tests/") or ".test." in f or ".spec." in f or Path(f).name.startswith("test_"))
        and f.endswith((".py", ".ts", ".tsx", ".js", ".jsx"))
    ]

    overall_ranked: dict[str, int] = {}
    for raw_target in args.files:
        p = Path(raw_target)
        full = (cwd / p).resolve() if not p.is_absolute() else p.resolve()
        try:
            rel = str(full.relative_to(root))
        except ValueError:
            rel = str(p)

        is_py = rel.endswith(".py")
        stem = Path(rel).stem
        if stem in {"index", "page", "route", "layout"} and Path(rel).parent.name:
            stem = Path(rel).parent.name
        stem_low = stem.lower()
        stem_norm = re.sub(r"[^a-z0-9]+", "_", stem_low).strip("_")
        target_tokens = [t for t in _norm_tokens(stem_low) if t not in GENERIC_STEMS]

        line_info = ""
        if full.is_file():
            lc = sum(1 for _ in full.open("rb"))
            warn = " [LARGE >250 lines: run `anchor.py outline` first!]" if lc > 250 else ""
            line_info = f" ({lc} lines{warn})"
        print(f"Target: {rel}{line_info}")

        scores: dict[str, int] = {}
        compatible = [t for t in test_candidates if t.endswith(".py") == is_py]

        # 1) Exact & token filename scoring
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

        # 2) Precise import / module reference match (no loose short substrings!)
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
            search_dirs = ["backend/tests"] if is_py and (root / "backend/tests").exists() else (["frontend"] if not is_py and (root / "frontend").exists() else ["."])
            hits = _git(["grep", "-l", "-E", pat, "--", *search_dirs], root).splitlines()
            for h in hits:
                if h in compatible:
                    scores[h] = scores.get(h, 0) + 55

        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], len(kv[0]), kv[0]))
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
        # Only top-level or single-indent declarations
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

    anchor_text = md_path.read_text(encoding="utf-8")
    # Strip the embedded lessons block so handoff stays ultra-compact
    cleaned_lines: list[str] = []
    skip_lessons = False
    for line in anchor_text.splitlines():
        if line.startswith("## Известные грабли"):
            skip_lessons = True
            continue
        if skip_lessons and line.startswith("## "):
            skip_lessons = False
        if not skip_lessons:
            cleaned_lines.append(line)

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
        return [], [], []
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    cwd = Path(meta.get("cwd", "."))
    baseline: dict[str, str] = meta.get("baseline_dirty", {})
    current = _parse_porcelain(_git(["status", "--porcelain"], cwd))

    touched = sorted(p for p, st in current.items() if p not in baseline or baseline[p] != st)
    preserved = sorted(p for p in current if p in baseline and baseline[p] == current[p])
    reverted = sorted(p for p in baseline if p not in current)
    return touched, preserved, reverted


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

    if unchecked:
        print("\nANCHOR VERIFY FAILED — unchecked items remain:", file=sys.stderr)
        for item in unchecked:
            print(f"  {item}", file=sys.stderr)
        return 1

    print("ANCHOR VERIFIED: all requirements, edge cases, and checks are marked [x].")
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Harness Anchor v3: working memory, AST outline, test impact & handoff")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("slug", nargs="?", default=None)
    p_init.add_argument("--goal", required=True)
    p_init.add_argument("--req", action="append")
    p_init.add_argument("--edge", action="append")
    p_init.add_argument("--verify", action="append")
    p_init.set_defaults(func=cmd_init)

    for name, fn in (("add-req", cmd_add_req), ("add-fact", cmd_add_fact), ("dead-end", cmd_dead_end), ("add-verify", cmd_add_verify)):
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

    for name, fn in (("status", cmd_status), ("verify", cmd_verify), ("clean", cmd_clean)):
        p = sub.add_parser(name)
        p.add_argument("slug", nargs="?", default=None)
        p.set_defaults(func=fn)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
