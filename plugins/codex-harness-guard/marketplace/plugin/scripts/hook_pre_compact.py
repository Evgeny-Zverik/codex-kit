#!/usr/bin/env python3
"""Codex PreCompact hook: injects active worktree harness-anchor ledger + shared repo lessons."""
from __future__ import annotations

import hashlib, json, re, subprocess, sys, time
from pathlib import Path

TMP_DIR = Path("/tmp")
MAX_AGE_SEC = 12 * 3600
MAX_CHARS = 3600

def _git(args: list[str], cwd: Path) -> str:
    try:
        r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=2, check=False)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""

def _hook_cwd(payload: dict) -> Path:
    raw = payload.get("cwd")
    if isinstance(raw, str) and raw.strip():
        return Path(raw).resolve()
    for r in (payload.get("workspace_roots") or []):
        if isinstance(r, str) and r.strip():
            return Path(r).resolve()
    return Path.cwd().resolve()

def _roots(cwd: Path) -> tuple[Path, Path]:
    top = _git(["rev-parse", "--show-toplevel"], cwd)
    wt = Path(top).resolve() if top else cwd
    common = _git(["rev-parse", "--git-common-dir"], wt)
    if common:
        cp = (wt / common).resolve() if not Path(common).is_absolute() else Path(common).resolve()
        if cp.name == ".git":
            return wt, cp.parent
    return wt, wt

def _find_anchor(wt: Path) -> Path | None:
    digest = hashlib.sha1(str(wt).encode("utf-8")).hexdigest()[:8]
    name = re.sub(r"[^a-zA-Z0-9]+", "-", wt.name).strip("-").lower() or "worktree"
    key = f"{name[:32]}-{digest}"
    ptr = TMP_DIR / f"harness-anchor-ptr-{key}"
    slug = ptr.read_text(encoding="utf-8").strip() if ptr.exists() else key
    cand = TMP_DIR / f"harness-anchor-{slug}.md"
    return cand if cand.exists() else None

def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict) or payload.get("entrypoint") == "sdk-ts":
            return 0
        wt, common_root = _roots(_hook_cwd(payload))
        md_path = _find_anchor(wt)
        parts: list[str] = []
        if md_path and (time.time() - md_path.stat().st_mtime) <= MAX_AGE_SEC:
            txt = md_path.read_text(encoding="utf-8").strip()
            if txt:
                parts.append(txt)
        lf = common_root / ".agents/lessons.md"
        if lf.exists() and (not parts or "Известные грабли" not in parts[0]):
            lessons = [l.strip() for l in lf.read_text(encoding="utf-8").splitlines() if l.strip().startswith("- ")]
            if lessons:
                parts.append("## Известные грабли проекта\n" + "\n".join(lessons[-15:]))
        if parts:
            joined = "\n\n".join(parts)[:MAX_CHARS]
            sys.stdout.write(f"[HARNESS-ANCHOR · СОХРАНИТЬ ПОСЛЕ СЖАТИЯ]:\n{joined}\n")
    except Exception:
        pass
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
