#!/usr/bin/env python3
"""Codex PreToolUse hook: Worktree Boundary Guard.
Prevents accidental file edits/writes/mutations in a sibling/main git worktree when working inside an isolated worktree."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

TMP_DIR = Path("/tmp")
CACHE_TTL_SEC = 30

PATCH_FILE_RE = re.compile(
    r"^(?:\*\*\*\s+(?:Update|Add|Delete)\s+File:\s+|\*\*\*\s+Move\s+to:\s+|\+\+\+\s+(?:b/)?)(.+)$"
)
MUTATING_SHELL_RE = re.compile(
    r"""(?x)
    \bapply_patch\b
    | \bsed\s+(?:-[A-Za-z]*i|--in-place)\b
    | \bperl\s+-[A-Za-z]*i\b
    | \b(?:rm|mv|mkdir|touch|tee|truncate)\b
    | \bgit\s+(?:checkout|switch|restore|reset|clean|merge|rebase|cherry-pick|commit|stash|am|apply)\b
    | \.(?:write_text|write_bytes)\s*\(
    | \bshutil\.(?:copy|copy2|copytree|move|rmtree)\s*\(
    """
)
# Redirection > or >> that is not ->, =>, >=, 2>&1, 1>&2, or >/dev/null
REDIRECT_OUT_RE = re.compile(r"(?<![-=>&\d])>>?\s*(?!/dev/null\b)(?![&\s]*\d\b)(\S+)")
CD_OR_GIT_C_RE = re.compile(r"(?:\bcd\s+|\bgit\s+-C\s+)(['\"]?[^'\"\s;&|]+['\"]?)")


def _resolve_loose(raw: str | Path, base: Path | None = None) -> Path:
    p = Path(str(raw).strip().strip("'\""))
    if not p.is_absolute():
        p = (base or Path.cwd()) / p
    parts_tail: list[str] = []
    cur = Path(os.path.abspath(str(p)))
    while not cur.exists() and cur.parent != cur:
        parts_tail.append(cur.name)
        cur = cur.parent
    try:
        resolved = cur.resolve()
    except Exception:
        resolved = cur
    for part in reversed(parts_tail):
        resolved = resolved / part
    return Path(os.path.normpath(str(resolved)))


def _repo_worktrees(owner_dir: Path) -> list[Path]:
    key = hashlib.sha1(str(owner_dir).encode("utf-8")).hexdigest()[:10]
    cache_file = TMP_DIR / f"harness-wt-cache-{key}.json"
    now = time.time()
    if cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if now - float(cached.get("ts", 0)) <= CACHE_TTL_SEC:
                return [Path(p) for p in cached.get("worktrees", [])]
        except Exception:
            pass

    try:
        res = subprocess.run(
            ["git", "worktree", "list", "--porcelain"],
            cwd=str(owner_dir),
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if res.returncode != 0:
            return []
        wts = [
            _resolve_loose(line[9:].strip())
            for line in res.stdout.splitlines()
            if line.startswith("worktree ")
        ]
        cache_file.write_text(
            json.dumps({"ts": now, "worktrees": [str(w) for w in wts]}),
            encoding="utf-8",
        )
        return wts
    except Exception:
        return []


def _match_worktree(target: Path, worktrees: list[Path]) -> Path | None:
    matches = [wt for wt in worktrees if target == wt or wt in target.parents]
    if not matches:
        return None
    return max(matches, key=lambda w: len(str(w)))


def _is_allowed_shared_file(target: Path, wt: Path) -> bool:
    try:
        rel = target.relative_to(wt).as_posix()
    except ValueError:
        return False
    return rel == ".git" or rel.startswith(".git/") or rel == ".agents/lessons.md"


def _block(target: Path, other_wt: Path, own_wt: Path) -> int:
    try:
        rel = target.relative_to(other_wt)
        suggested = own_wt / rel
    except ValueError:
        suggested = own_wt
    reason = (
        f"harness-guard (Worktree Boundary Guard): заблокирована попытка изменить соседний worktree `{other_wt}` "
        f"(цель: `{target}`) из вашей текущей сессии в `{own_wt}`. "
        f"Редактируйте файл внутри своего worktree: `{suggested}`."
    )
    sys.stdout.write(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))
    return 0


def _extract_patch_targets(tool_input: object, eff_cwd: Path) -> list[Path]:
    raw_patch = ""
    if isinstance(tool_input, str):
        raw_patch = tool_input
    elif isinstance(tool_input, dict):
        for k in ("patch", "input", "cmd", "command", "content"):
            val = tool_input.get(k)
            if isinstance(val, str) and ("*** " in val or "+++ " in val):
                raw_patch = val
                break
    targets: list[Path] = []
    for line in raw_patch.splitlines():
        m = PATCH_FILE_RE.match(line.strip())
        if m:
            raw_p = m.group(1).strip()
            if raw_p and raw_p != "/dev/null":
                targets.append(_resolve_loose(raw_p, eff_cwd))
    return targets


def _shell_mutates_other_wt(cmd: str, eff_cwd: Path, own_wt: Path, worktrees: list[Path]) -> tuple[Path, Path] | None:
    if "harness-anchor/scripts/anchor.py" in cmd:
        return None

    has_redirect = bool(REDIRECT_OUT_RE.search(cmd))
    is_mutating = bool(MUTATING_SHELL_RE.search(cmd)) or has_redirect
    has_cp = bool(re.search(r"\bcp\s+", cmd))
    if not (is_mutating or has_cp):
        return None

    # 1) Effective working directory itself is in a sibling worktree while running mutating command
    if is_mutating:
        cwd_wt = _match_worktree(eff_cwd, worktrees)
        if cwd_wt and cwd_wt != own_wt:
            return eff_cwd, cwd_wt

        for m in CD_OR_GIT_C_RE.finditer(cmd):
            cand = _resolve_loose(m.group(1), eff_cwd)
            c_wt = _match_worktree(cand, worktrees)
            if c_wt and c_wt != own_wt:
                return cand, c_wt

    # 2) Redirect targets (> /path/in/other_wt/file)
    for rm in REDIRECT_OUT_RE.finditer(cmd):
        target = _resolve_loose(rm.group(1), eff_cwd)
        t_wt = _match_worktree(target, worktrees)
        if t_wt and t_wt != own_wt and not _is_allowed_shared_file(target, t_wt):
            return target, t_wt

    # 3) Explicit path tokens referencing sibling worktrees
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        tokens = cmd.split()

    # If pure `cp` (without other mutating verbs), only check destination (last non-flag token)
    if has_cp and not is_mutating:
        non_flags = [t for t in tokens if not t.startswith("-")]
        check_tokens = non_flags[-1:] if len(non_flags) >= 3 else []
    else:
        check_tokens = [t for t in tokens if "/" in t and not t.startswith("-")]

    for tok in check_tokens:
        clean_tok = tok.lstrip(">").strip()
        if not clean_tok or "://" in clean_tok:
            continue
        cand = _resolve_loose(clean_tok, eff_cwd)
        c_wt = _match_worktree(cand, worktrees)
        if c_wt and c_wt != own_wt and not _is_allowed_shared_file(cand, c_wt):
            return cand, c_wt

    return None


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict) or payload.get("entrypoint") == "sdk-ts":
            return 0
        if payload.get("tool_target_is_remote") is True:
            return 0

        ws_raw = payload.get("workspace_cwd") or payload.get("cwd")
        if not isinstance(ws_raw, str) or not ws_raw.strip():
            return 0
        owner_dir = _resolve_loose(ws_raw)
        if not owner_dir.exists():
            return 0

        worktrees = _repo_worktrees(owner_dir)
        if len(worktrees) <= 1:
            return 0

        own_wt = _match_worktree(owner_dir, worktrees)
        if own_wt is None:
            return 0

        cwd_raw = payload.get("cwd")
        eff_cwd = _resolve_loose(cwd_raw, owner_dir) if isinstance(cwd_raw, str) and cwd_raw.strip() else owner_dir

        tool_name = str(payload.get("tool_name") or "")
        tool_input = payload.get("tool_input")

        # Case 1: Structured file edit/write tools
        if tool_name in {"Write", "Edit", "MultiEdit", "NotebookEdit"} and isinstance(tool_input, dict):
            fp = tool_input.get("file_path") or tool_input.get("path") or tool_input.get("notebook_path")
            if isinstance(fp, str) and fp.strip():
                target = _resolve_loose(fp, eff_cwd)
                t_wt = _match_worktree(target, worktrees)
                if t_wt and t_wt != own_wt and not _is_allowed_shared_file(target, t_wt):
                    return _block(target, t_wt, own_wt)

        # Case 2: apply_patch tool
        if tool_name == "apply_patch" or (
            isinstance(tool_input, (str, dict)) and "*** " in json.dumps(tool_input, ensure_ascii=False)
        ):
            for target in _extract_patch_targets(tool_input, eff_cwd):
                t_wt = _match_worktree(target, worktrees)
                if t_wt and t_wt != own_wt and not _is_allowed_shared_file(target, t_wt):
                    return _block(target, t_wt, own_wt)

        # Case 3: Shell commands
        if tool_name in {"Bash", "exec_command", "shell"} and isinstance(tool_input, dict):
            cmd = tool_input.get("command") or tool_input.get("cmd") or ""
            sub_wd = tool_input.get("workdir") or tool_input.get("cwd")
            cmd_cwd = _resolve_loose(sub_wd, eff_cwd) if isinstance(sub_wd, str) and sub_wd.strip() else eff_cwd
            if isinstance(cmd, str) and cmd.strip():
                # Also catch shell-invoked `apply_patch << 'EOF' ...`
                if "*** " in cmd or "+++ " in cmd:
                    for target in _extract_patch_targets(cmd, cmd_cwd):
                        t_wt = _match_worktree(target, worktrees)
                        if t_wt and t_wt != own_wt and not _is_allowed_shared_file(target, t_wt):
                            return _block(target, t_wt, own_wt)
                hit = _shell_mutates_other_wt(cmd, cmd_cwd, own_wt, worktrees)
                if hit:
                    return _block(hit[0], hit[1], own_wt)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
