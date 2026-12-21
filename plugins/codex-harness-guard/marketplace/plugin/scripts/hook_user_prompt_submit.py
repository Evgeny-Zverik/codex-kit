#!/usr/bin/env python3
"""Codex UserPromptSubmit hook: lightweight session-isolated harness-anchor reminder.
- Never overwrites an existing anchor.
- Never dumps full SKILL.md or bloat into context on simple questions.
- Works both inside git worktrees and outside git repositories.
- Fails open silently on any error.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

TMP_DIR = Path("/tmp")
MAX_AGE_SEC = 12 * 3600
OPEN_CHECKBOX_RE = re.compile(r"^\s*-\s*\[ \]\s+", re.MULTILINE)
GOAL_RE = re.compile(r"^\s*-\s*(?:\*\*)?Цель:(?:\*\*)?\s*(.+)$", re.MULTILINE)


def _hook_cwd(payload: dict) -> Path:
    raw = payload.get("cwd")
    if isinstance(raw, str) and raw.strip():
        return Path(raw).resolve()
    for r in payload.get("workspace_roots") or []:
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


def _anchor_key(wt: Path, session_id: str) -> str:
    seed = f"{wt}::session::{session_id}" if session_id else str(wt)
    digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8]
    name = re.sub(r"[^a-zA-Z0-9]+", "-", wt.name).strip("-").lower() or "worktree"
    return f"{name[:28]}-s-{digest}" if session_id else f"{name[:32]}-{digest}"


def _find_anchor(cwd: Path, session_id: str) -> Path | None:
    root = _worktree_root(cwd)
    key = _anchor_key(root, session_id)
    ptr = TMP_DIR / f"harness-anchor-ptr-{key}"
    slug = ptr.read_text(encoding="utf-8").strip() if ptr.exists() else key
    md = TMP_DIR / f"harness-anchor-{slug}.md"
    if md.exists():
        return md

    # Strict session isolation: never attach another chat's anchor from the same folder
    if session_id:
        legacy_key = _anchor_key(root, "")
        legacy_ptr = TMP_DIR / f"harness-anchor-ptr-{legacy_key}"
        legacy_slug = legacy_ptr.read_text(encoding="utf-8").strip() if legacy_ptr.exists() else legacy_key
        legacy_md = TMP_DIR / f"harness-anchor-{legacy_slug}.md"
        legacy_meta = TMP_DIR / f"harness-anchor-{legacy_slug}.json"
        if legacy_md.exists() and legacy_meta.exists():
            try:
                meta = json.loads(legacy_meta.read_text(encoding="utf-8"))
                if meta.get("session_id") == session_id:
                    return legacy_md
            except Exception:
                pass
    return None


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict) or payload.get("entrypoint") == "sdk-ts":
            return 0
        session_id = str(payload.get("session_id") or os.environ.get("CODEX_THREAD_ID") or "").strip()
        cwd = _hook_cwd(payload)
        md_path = _find_anchor(cwd, session_id)
        if md_path and (time.time() - md_path.stat().st_mtime) <= MAX_AGE_SEC:
            txt = md_path.read_text(encoding="utf-8")
            open_cnt = len(OPEN_CHECKBOX_RE.findall(txt))
            m_goal = GOAL_RE.search(txt)
            goal = (m_goal.group(1).strip()[:100] if m_goal else "активная задача")
            msg = (
                f"[harness-anchor] Активный якорь сессии: «{goal}» (незакрыто: {open_cnt}). "
                "Не перезаписывай через init — добавляй уточнения через anchor.py add-req, перед финалом сделай verify."
            )
        else:
            msg = (
                "[harness-anchor] Якорь сессии ещё не создан. "
                "Если задача включает правку кода, UI или >= 3 шагов — до первой правки выполни "
                "anchor.py init --goal \"...\" --req \"...\" (для простого вопроса в 1 шаг якорь и перечитывание SKILL.md не требуются)."
            )
        out = {
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": msg,
            }
        }
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
