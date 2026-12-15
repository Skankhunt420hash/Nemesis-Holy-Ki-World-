"""Isolated agent workspaces.

Each workspace is a directory ``<workspace_root>/<agent-hex>/<slug>`` that is
mounted (alone) into sandbox containers at ``/workspace``. Host-side file
operations by the backend never follow symlinks: every path component is
opened relative to its parent directory descriptor with ``O_NOFOLLOW``, so a
symlink planted by sandboxed code cannot redirect a backend read or write to
another agent's files or to host files.
"""

from __future__ import annotations

import errno
import io
import os
import re
import stat
import uuid
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from nemesis.artifacts.service import resolve_dir
from nemesis.audit.service import audit
from nemesis.core.config import get_settings
from nemesis.core.errors import AppError, LimitExceededError, NotFoundError
from nemesis.core.time import utcnow
from nemesis.domain.models import Workspace
from nemesis.events.service import record_event
from nemesis.sandbox.docker import SANDBOX_UID

MAX_FILE_BYTES = 1_000_000
_SLUG = re.compile(r"[^a-z0-9-]+")
SKIP_EXPORT = {".deps", "__pycache__", "node_modules", ".pytest_cache"}


def ws_root() -> Path:
    p = resolve_dir(get_settings().workspace_root)
    p.mkdir(parents=True, exist_ok=True)
    return p


def slugify(name: str) -> str:
    slug = _SLUG.sub("-", name.lower()).strip("-")[:60]
    return slug or "main"


def host_path(ws: Workspace) -> Path:
    base = ws_root().resolve()
    p = (base / ws.storage_ref).resolve()
    if base not in p.parents:
        raise AppError("Invalid workspace reference", code="invalid_workspace")
    return p


def _prepare_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chown(path, SANDBOX_UID, SANDBOX_UID)
    except PermissionError:  # backend not running as root: make it writable for the sandbox user
        os.chmod(path, 0o777)


def get_or_create(session: Session, agent_id: uuid.UUID, name: str = "main", *, purpose: str = "agent",
                  actor_user_id: uuid.UUID | None = None) -> Workspace:
    slug = slugify(name)
    ws = session.scalar(select(Workspace).where(Workspace.agent_id == agent_id, Workspace.slug == slug))
    if ws is not None:
        if ws.status != "active":
            raise AppError("Workspace is archived", code="workspace_archived")
        return ws
    if session.query(Workspace).filter(Workspace.agent_id == agent_id).count() >= 20:
        raise LimitExceededError("An agent can have at most 20 workspaces", code="workspace_limit")
    ws = Workspace(agent_id=agent_id, name=name[:120], slug=slug, purpose=purpose,
                   storage_ref=f"{agent_id.hex}/{slug}", quota_bytes=get_settings().workspace_quota_mb * 1024 * 1024)
    session.add(ws)
    session.flush()
    _prepare_dir(ws_root() / agent_id.hex)
    _prepare_dir(host_path(ws))
    audit(session, action="workspace.create", actor_type="user" if actor_user_id else "agent", actor_user_id=actor_user_id,
          target_type="workspace", target_id=ws.id, details={"agent_id": str(agent_id), "slug": slug})
    record_event(session, "workspace.created", agent_id=agent_id, payload={"workspace_id": str(ws.id), "slug": slug})
    return ws


def get_for_agent(session: Session, agent_id: uuid.UUID, workspace_id: uuid.UUID | None = None,
                  name: str | None = None) -> Workspace:
    if workspace_id is not None:
        ws = session.get(Workspace, workspace_id)
        if ws is None or ws.agent_id != agent_id:  # cross-agent access is indistinguishable from "missing"
            raise NotFoundError("Workspace not found")
        return ws
    return get_or_create(session, agent_id, name or "main")


def list_for_agent(session: Session, agent_id: uuid.UUID) -> list[Workspace]:
    return list(session.scalars(select(Workspace).where(Workspace.agent_id == agent_id).order_by(Workspace.created_at)))


# ------------------------------------------------------------- safe file ops


def clean_rel(path: str) -> list[str]:
    if not isinstance(path, str) or "\x00" in path:
        raise AppError("Invalid path", code="invalid_path")
    p = PurePosixPath(path.replace("\\", "/"))
    if p.is_absolute():
        raise AppError("Absolute paths are not allowed; use a path relative to the workspace", code="invalid_path")
    parts = [x for x in p.parts if x not in ("", ".")]
    if any(x == ".." for x in parts):
        raise AppError("Path traversal ('..') is not allowed", code="path_traversal")
    if len(parts) > 20 or any(len(x) > 120 for x in parts):
        raise AppError("Path too long", code="invalid_path")
    return parts


_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)


@contextmanager
def _dir_fd(root: Path, parts: list[str], create: bool = False) -> Iterator[int]:
    fd = os.open(root, _DIR_FLAGS)
    try:
        for part in parts:
            try:
                nfd = os.open(part, _DIR_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                os.mkdir(part, 0o775, dir_fd=fd)
                try:
                    os.chown(part, SANDBOX_UID, SANDBOX_UID, dir_fd=fd, follow_symlinks=False)
                except PermissionError:
                    pass
                nfd = os.open(part, _DIR_FLAGS, dir_fd=fd)
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise AppError("Path escapes the workspace (symlink or non-directory)", code="unsafe_path") from exc
                raise
            os.close(fd)
            fd = nfd
        yield fd
    finally:
        os.close(fd)


def usage(ws: Workspace) -> int:
    total = 0
    for dirpath, dirnames, filenames in os.walk(host_path(ws), followlinks=False):
        for f in filenames:
            try:
                total += os.lstat(os.path.join(dirpath, f)).st_size
            except OSError:
                pass
    return total


def refresh_usage(session: Session, ws: Workspace) -> int:
    ws.used_bytes = usage(ws)
    ws.last_used_at = utcnow()
    return ws.used_bytes


def write_file(session: Session, ws: Workspace, path: str, content: str | bytes) -> dict[str, Any]:
    parts = clean_rel(path)
    if not parts:
        raise AppError("A file name is required", code="invalid_path")
    data = content.encode("utf-8") if isinstance(content, str) else content
    if len(data) > MAX_FILE_BYTES:
        raise LimitExceededError("File exceeds the 1 MB per-file limit", code="file_too_large")
    if usage(ws) + len(data) > ws.quota_bytes:
        raise LimitExceededError("Workspace storage quota exceeded", code="workspace_quota_exceeded")
    with _dir_fd(host_path(ws), parts[:-1], create=True) as dfd:
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
        try:
            fd = os.open(parts[-1], flags, 0o664, dir_fd=dfd)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise AppError("Refusing to write through a symlink", code="unsafe_path") from exc
            if exc.errno == errno.EISDIR:
                raise AppError("Path is a directory", code="is_directory") from exc
            raise
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        try:
            os.chown(parts[-1], SANDBOX_UID, SANDBOX_UID, dir_fd=dfd, follow_symlinks=False)
        except PermissionError:
            pass
    refresh_usage(session, ws)
    return {"path": "/".join(parts), "bytes": len(data)}


def read_file(ws: Workspace, path: str, max_bytes: int = 200_000) -> dict[str, Any]:
    parts = clean_rel(path)
    if not parts:
        raise AppError("A file name is required", code="invalid_path")
    try:
        with _dir_fd(host_path(ws), parts[:-1]) as dfd:
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0), dir_fd=dfd)
            with os.fdopen(fd, "rb") as fh:
                if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                    raise AppError("Not a regular file", code="not_a_file")
                data = fh.read(max_bytes + 1)
    except FileNotFoundError as exc:
        raise NotFoundError("File not found in workspace") from exc
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise AppError("Refusing to read through a symlink", code="unsafe_path") from exc
        raise
    return {"path": "/".join(parts), "content": data[:max_bytes].decode("utf-8", errors="replace"),
            "truncated": len(data) > max_bytes, "bytes": min(len(data), max_bytes)}


def mkdir(ws: Workspace, path: str) -> dict[str, Any]:
    parts = clean_rel(path)
    with _dir_fd(host_path(ws), parts, create=True):
        pass
    return {"path": "/".join(parts)}


def delete_file(session: Session, ws: Workspace, path: str) -> dict[str, Any]:
    parts = clean_rel(path)
    if not parts:
        raise AppError("Cannot delete the workspace root", code="invalid_path")
    try:
        with _dir_fd(host_path(ws), parts[:-1]) as dfd:
            st = os.stat(parts[-1], dir_fd=dfd, follow_symlinks=False)
            if stat.S_ISDIR(st.st_mode):
                raise AppError("Only files can be deleted (directories are kept)", code="is_directory")
            os.unlink(parts[-1], dir_fd=dfd)
    except FileNotFoundError as exc:
        raise NotFoundError("File not found in workspace") from exc
    refresh_usage(session, ws)
    return {"deleted": "/".join(parts)}


def list_files(ws: Workspace, path: str = "", limit: int = 500) -> list[dict[str, Any]]:
    parts = clean_rel(path) if path else []
    out: list[dict[str, Any]] = []
    base = host_path(ws)
    start = base.joinpath(*parts)
    if start.is_symlink() or not start.is_dir():
        raise NotFoundError("Directory not found in workspace")
    for dirpath, dirnames, filenames in os.walk(start, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_EXPORT and d != ".git")
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            st = os.lstat(full)
            out.append({"path": os.path.relpath(full, base), "bytes": st.st_size,
                        "type": "symlink" if stat.S_ISLNK(st.st_mode) else "file",
                        "modified": int(st.st_mtime)})
            if len(out) >= limit:
                return out
    return out


def snapshot(ws: Workspace) -> dict[str, float]:
    snap: dict[str, float] = {}
    base = host_path(ws)
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in SKIP_EXPORT and d != ".git"]
        for name in filenames:
            full = os.path.join(dirpath, name)
            snap[os.path.relpath(full, base)] = os.lstat(full).st_mtime
    return snap


def changed_files(before: dict[str, float], after: dict[str, float]) -> list[str]:
    return sorted(p for p, m in after.items() if before.get(p) != m)


def export_zip(ws: Workspace, path: str = "") -> bytes:
    """Zip of regular files (symlinks are skipped, never followed)."""
    parts = clean_rel(path) if path else []
    base = host_path(ws)
    start = base.joinpath(*parts)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for dirpath, dirnames, filenames in os.walk(start, followlinks=False):
            dirnames[:] = [d for d in dirnames if d not in SKIP_EXPORT]
            for name in filenames:
                full = os.path.join(dirpath, name)
                st = os.lstat(full)
                if not stat.S_ISREG(st.st_mode):
                    continue
                rel = os.path.relpath(full, base)
                with open(full, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)) as fh:
                    zf.writestr(rel, fh.read())
    return buf.getvalue()


def serialize(ws: Workspace) -> dict[str, Any]:
    return {"id": str(ws.id), "agent_id": str(ws.agent_id), "name": ws.name, "slug": ws.slug, "purpose": ws.purpose,
            "status": ws.status, "quota_bytes": ws.quota_bytes, "used_bytes": ws.used_bytes,
            "last_used_at": ws.last_used_at.isoformat() if ws.last_used_at else None,
            "created_at": ws.created_at.isoformat()}
