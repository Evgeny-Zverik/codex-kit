#!/usr/bin/env python3
"""Codex Stop hook: reminds the agent once if THIS session's active task anchor still has unchecked [ ] items,
while never blocking questions/proposals ('Делаем так?', '?') and never leaking anchors across parallel chats."""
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
MAX_AGE_SEC = 6 * 3600
CHECKBOX_RE = re.compile(r"^\s*-\s*\[ \]\s+([A-Za-z]+\d+:.*)$")
QUESTION_HINTS = (
    "делаем так",
    "уточните",
    "какой вариант",
    "какие пункты",
    "выкладываем",
    "выберите",
    "подтвердите",
    "продолжаем",
    "жду завершения",
    "дожидаюсь",
)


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


def _anchor_key(wt: Path, session_id: str) -> str:
    seed = f"{wt}::session::{session_id}" if session_id else str(wt)
    digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8]
    name = re.sub(r"[^a-zA-Z0-9]+", "-", wt.name).strip("-").lower() or "worktree"
    return f"{name[:28]}-s-{digest}" if session_id else f"{name[:32]}-{digest}"


def _find_anchor_pair(cwd: Path, session_id: str) -> tuple[Path, Path] | None:
    root = _worktree_root(cwd)
    key = _anchor_key(root, session_id)
    ptr = TMP_DIR / f"harness-anchor-ptr-{key}"
    slug = ptr.read_text(encoding="utf-8").strip() if ptr.exists() else key
    md = TMP_DIR / f"harness-anchor-{slug}.md"
    meta = TMP_DIR / f"harness-anchor-{slug}.json"
    if md.exists():
        return md, meta

    # Strict session isolation: when session_id is known, never match another chat's anchor in the same folder
    if session_id:
        legacy_key = _anchor_key(root, "")
        legacy_ptr = TMP_DIR / f"harness-anchor-ptr-{legacy_key}"
        legacy_slug = legacy_ptr.read_text(encoding="utf-8").strip() if legacy_ptr.exists() else legacy_key
        legacy_md = TMP_DIR / f"harness-anchor-{legacy_slug}.md"
        legacy_meta = TMP_DIR / f"harness-anchor-{legacy_slug}.json"
        if legacy_md.exists() and legacy_meta.exists():
            try:
                m = json.loads(legacy_meta.read_text(encoding="utf-8"))
                if m.get("session_id") == session_id:
                    return legacy_md, legacy_meta
            except Exception:
                pass
        return None
    return None


def _is_waiting_for_user(reply: str) -> bool:
    cleaned = re.sub(r"[*_`)\]\s]+$", "", reply.strip())
    if cleaned.endswith("?"):
        return True
    tail = reply.strip()[-350:].lower()
    return any(hint in tail for hint in QUESTION_HINTS)


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict) or payload.get("entrypoint") == "sdk-ts":
            return 0
        if payload.get("stop_hook_active"):
            return 0

        reply = payload.get("last_assistant_message")
        if isinstance(reply, str) and reply.strip() and _is_waiting_for_user(reply):
            return 0

        session_id = str(payload.get("session_id") or os.environ.get("CODEX_THREAD_ID") or "").strip()
        cwd = _hook_cwd(payload)
        pair = _find_anchor_pair(cwd, session_id)
        if not pair:
            return 0
        md_path, meta_path = pair
        if (time.time() - md_path.stat().st_mtime) > MAX_AGE_SEC:
            return 0

        unchecked = [
            m.group(1).strip()
            for line in md_path.read_text(encoding="utf-8").splitlines()
            if (m := CHECKBOX_RE.match(line))
        ]
        if not unchecked:
            return 0

        fingerprint = hashlib.md5("\n".join(unchecked).encode("utf-8")).hexdigest()
        meta: dict = {}
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        if meta.get("last_stop_blocked_hash") == fingerprint:
            return 0

        meta["last_stop_blocked_hash"] = fingerprint
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        preview = "\n".join(f"- [ ] {item}" for item in unchecked[:6])
        if len(unchecked) > 6:
            preview += f"\n- ... (+{len(unchecked) - 6} ещё)"
        reason = (
            f"harness-anchor: в активном якоре ({md_path.name}) остались незакрытые пункты:\n"
            f"{preview}\n"
            "Доделай их, отметь через `anchor.py done <ID>` и выполни `anchor.py verify` (затем `clean`), "
            "либо уточни вопрос пользователю."
        )
        sys.stdout.write(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
