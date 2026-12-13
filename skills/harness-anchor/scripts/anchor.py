#!/usr/bin/env python3
"""External working-memory, test-impact & git-baseline manager for AI coding agents."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

TMP_DIR = Path("/tmp") if sys.platform != "win32" else Path(tempfile.gettempdir())
CHECKBOX_RE = re.compile(r"^(\s*-\s*\[)([ xX])(\]\s+)([A-Za-z]+\d+)?(.*)$")
MAX_LESSONS = 25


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
    return _worktree_root(cwd) / ".agents" / "lessons.md"


def _read_lessons(cwd: Path) -> list[str]:
    lf = _lessons_file(cwd)
    if not lf.exists():
        return []
    items = [
        line.strip()
        for line in lf.read_text(encoding="utf-8").splitlines()
        if line.strip().startswith("- ")
    ]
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
        "Целевые тесты / lint / typecheck затронутых модулей",
        "Сверка git status и git diff со снимком до начала работы",
    ]

    pre_dirty = ", ".join(sorted(baseline.keys())[:12]) if baseline else "чисто"
    if len(baseline) > 12:
        pre_dirty += f" (+{len(baseline) - 12} ещё)"

    lessons = _read_lessons(root)
    lesson_block = ["", "## Известные грабли проекта (.agents/lessons.md)", *lessons] if lessons else []

    lines = [
        f"# Anchor: {slug}",
        f"- Цель: {args.goal.strip()}",
        f"- База: ветка `{branch}` (`{head}`), каталог `{root}`",
        f"- Чужие/исходные правки до старта (НЕ затирать): {pre_dirty}",
        *lesson_block,
        "",
        "## Требования и уточнения (дописывай КАЖДОЕ новое условие из чата!)",
        *[f"- [ ] R{i}: {r.strip()}" for i, r in enumerate(reqs, 1)],
        "",
        "## Факты из кода и контракты тестов (файл:строка — инвариант)",
        "- (записывай сюда найденные места, чтобы не перечитывать файлы заново)",
        "",
        "## Риски и крайние сценарии",
        *[f"- [ ] E{i}: {e.strip()}" for i, e in enumerate(edges, 1)],
        "",
        "## Проверки перед ответом",
        *[f"- [ ] V{i}: {v.strip()}" for i, v in enumerate(verifies, 1)],
        "",
    ]
    md_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Created anchor: {md_path} (worktree bound: `anchor.py status` works without slug)")
    return 0


def _append_to_section(md_path: Path, header_prefix: str, item_prefix: str | None, text: str) -> str:
    if not md_path.exists():
        raise SystemExit(f"Error: anchor not found: {md_path} (run `anchor.py init --goal ...` first)")
    lines = md_path.read_text(encoding="utf-8").splitlines()
    sec_idx = next((i for i, l in enumerate(lines) if l.startswith(header_prefix)), None)
    if sec_idx is None:
        raise SystemExit(f"Error: section '{header_prefix}' not found in {md_path}")

    if not item_prefix:
        end_tmp = next((i for i in range(sec_idx + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
        lines = [
            l
            for i, l in enumerate(lines)
            if not (sec_idx < i < end_tmp and l.strip().startswith("- (записывай сюда"))
        ]
        sec_idx = next(i for i, l in enumerate(lines) if l.startswith(header_prefix))

    end_idx = next((i for i in range(sec_idx + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    insert_at = end_idx
    while insert_at > sec_idx + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1

    if item_prefix:
        # Deduplicate identical check text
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


def cmd_add_verify(args: argparse.Namespace) -> int:
    slug, text = _pop_slug_and_text(args.args)
    md_path, _ = _paths(slug)
    print("Added:", _append_to_section(md_path, "## Проверки", "V", text))
    return 0


def cmd_done(args: argparse.Namespace) -> int:
    cwd = Path.cwd().resolve()
    parts = args.args
    if not parts:
        raise SystemExit("Usage: anchor.py done [slug] <ID> [proof]")
    if re.fullmatch(r"[A-Za-z]+\d+", parts[0]):
        slug = _resolve_slug(None, cwd)
        target = parts[0].upper()
        proof_raw = " ".join(parts[1:]).strip()
    else:
        if len(parts) < 2:
            raise SystemExit("Usage: anchor.py done [slug] <ID> [proof]")
        slug = _resolve_slug(parts[0], cwd)
        target = parts[1].upper()
        proof_raw = " ".join(parts[2:]).strip()

    md_path, _ = _paths(slug)
    if not md_path.exists():
        raise SystemExit(f"Error: anchor not found: {md_path}")
    proof = f" ({proof_raw})" if proof_raw else ""
    updated = False
    out: list[str] = []
    for line in md_path.read_text(encoding="utf-8").splitlines():
        m = CHECKBOX_RE.match(line)
        if m and (m.group(4) or "").upper() == target:
            out.append(f"{m.group(1)}x{m.group(3)}{m.group(4)}{m.group(5)}{proof}")
            updated = True
        else:
            out.append(line)
    if not updated:
        raise SystemExit(f"Error: checkbox '{target}' not found in {md_path}")
    md_path.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"Marked {target} as done in {md_path.name}.")
    return 0


def cmd_impact(args: argparse.Namespace) -> int:
    cwd = Path.cwd().resolve()
    root = _worktree_root(cwd)
    slug = _resolve_slug(args.slug, cwd)
    md_path, _ = _paths(slug)

    tracked = _git(["ls-files"], root).splitlines()
    test_candidates = [
        f
        for f in tracked
        if ("__tests__/" in f or "/tests/" in f or f.startswith("tests/") or ".test." in f or ".spec." in f or "/test_" in f)
    ]

    found_tests: set[str] = set()
    for raw_target in args.files:
        p = Path(raw_target)
        full = (cwd / p).resolve() if not p.is_absolute() else p.resolve()
        try:
            rel = str(full.relative_to(root))
        except ValueError:
            rel = str(p)
        stem = Path(rel).stem
        if stem in {"index", "page", "route", "layout"} and Path(rel).parent.name:
            stem = Path(rel).parent.name

        line_info = ""
        if full.is_file():
            lc = sum(1 for _ in full.open("rb"))
            warn = " [LARGE >250 lines: use grep + narrow line slices!]" if lc > 250 else ""
            line_info = f" ({lc} lines{warn})"
        print(f"Target: {rel}{line_info}")

        # 1) Name match
        direct = [t for t in test_candidates if stem.lower() in Path(t).name.lower()]
        # 2) Reference match via git grep
        grepped: list[str] = []
        if len(stem) >= 3:
            search_paths = [p for p in ("backend/tests", "frontend") if (root / p).exists()] or ["."]
            hits = _git(["grep", "-l", stem, "--", *search_paths], root)
            grepped = [h for h in hits.splitlines() if h in test_candidates]

        matched = sorted(set(direct + grepped))[:8]
        if matched:
            for m in matched:
                print(f"  -> test: {m}")
                found_tests.add(m)
        else:
            print("  -> (no direct test file matched)")

    if found_tests and md_path.exists():
        short_list = ", ".join(sorted(found_tests)[:5])
        added = _append_to_section(md_path, "## Проверки", "V", f"Прогнать связанные тесты: {short_list}")
        print(f"Anchor updated: {added}")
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

    existing: list[str] = []
    if lf.exists():
        existing = [l.strip() for l in lf.read_text(encoding="utf-8").splitlines() if l.strip().startswith("- ")]
    if any(text.lower() in l.lower() for l in existing):
        print(f"Lesson already recorded in {lf}")
        return 0

    kept = (existing + [entry])[-MAX_LESSONS:]
    header = "# Известные грабли и инварианты проекта (лимит 25 строк, читается через anchor.py init)\n\n"
    lf.write_text(header + "\n".join(kept) + "\n", encoding="utf-8")
    print(f"Saved lesson to {lf} ({len(kept)}/{MAX_LESSONS}): {entry}")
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
    parser = argparse.ArgumentParser(description="Harness Anchor external memory & impact manager")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("slug", nargs="?", default=None)
    p_init.add_argument("--goal", required=True)
    p_init.add_argument("--req", action="append")
    p_init.add_argument("--edge", action="append")
    p_init.add_argument("--verify", action="append")
    p_init.set_defaults(func=cmd_init)

    for name, fn in (("add-req", cmd_add_req), ("add-fact", cmd_add_fact), ("add-verify", cmd_add_verify)):
        p = sub.add_parser(name)
        p.add_argument("args", nargs="+")
        p.set_defaults(func=fn)

    p_done = sub.add_parser("done")
    p_done.add_argument("args", nargs="+")
    p_done.set_defaults(func=cmd_done)

    p_imp = sub.add_parser("impact")
    p_imp.add_argument("files", nargs="+")
    p_imp.add_argument("--slug", default=None)
    p_imp.set_defaults(func=cmd_impact)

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
