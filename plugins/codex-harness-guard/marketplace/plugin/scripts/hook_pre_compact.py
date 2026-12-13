#!/usr/bin/env python3
"""Codex PreCompact hook: injects the active worktree's harness-anchor ledger across compaction."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TMP_DIR = Path("/tmp") if sys.platform != "win32" else Path(tempfile.gettempdir())
MAX_AGE_SEC = 12 * 3600
MAX_CHARS = 3200


def _hook_cwd(payload: dict) -> Path:
    raw = payload.get("cwd")
    if isinstance(raw, str) and raw.strip():
        return Path(raw).resolve()
    roots = payload.get("workspace_roots")
    if isinstance(roots, list):
        for r in roots:
            if isinstance(r, str) and r.strip():
                return Path(r).resolve()
    return Path.cwd().resolve()


def _worktree_root(cwd: Path) -> Path:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return Path(res.stdout.strip()).resolve()
    except Exception:
        pass
    return cwd


def _find_anchor(cwd: Path) -> Path | None:
    root = _worktree_root(cwd)
    digest = hashlib.sha1(str(root).encode("utf-8")).hexdigest()[:8]
    name = re.sub(r"[^a-zA-Z0-9]+", "-", root.name).strip("-").lower() or "worktree"
    key = f"{name[:32]}-{digest}"
    ptr = TMP_DIR / f"harness-anchor-ptr-{key}"
    if ptr.exists():
        slug = ptr.read_text(encoding="utf-8").strip()
        candidate = TMP_DIR / f"harness-anchor-{slug}.md"
        if candidate.exists():
            return candidate
    direct = TMP_DIR / f"harness-anchor-{key}.md"
    return direct if direct.exists() else None


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict) or payload.get("entrypoint") == "sdk-ts":
            return 0
        cwd = _hook_cwd(payload)
        md_path = _find_anchor(cwd)
        if not md_path or (time.time() - md_path.stat().st_mtime) > MAX_AGE_SEC:
            return 0
        text = md_path.read_text(encoding="utf-8").strip()
        if not text:
            return 0
        out = (
            f"[HARNESS-ANCHOR · АКТИВНАЯ ПАМЯТЬ ЗАДАЧИ ({md_path}) — ОБЯЗАТЕЛЬНО СОХРАНИТЬ ПОСЛЕ СЖАТИЯ]:\n"
            f"{text[:MAX_CHARS]}\n"
        )
        sys.stdout.write(out)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
