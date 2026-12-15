"""Isolated execution via Docker (rootless user inside a locked-down container).

The BACKEND talks to the Docker daemon; agents never do. An agent can only
ask the broker to run an allowlisted command, which is executed as:

    docker run --rm -i --network none --user 10001:10001 --read-only
        --tmpfs /tmp:rw,nosuid,nodev,size=128m --cpus N --memory M --memory-swap M
        --pids-limit P --cap-drop ALL --security-opt no-new-privileges
        --ulimit fsize=<quota> --ulimit nofile=512 -v <own workspace>:/workspace
        nemesis-sandbox <runner spec>

No host environment variables are passed (the runner builds a minimal env),
no Docker socket is mounted and no other host path is visible. If Docker is
missing, the image is missing, the feature is disabled, or the isolation
self-test fails, every sandbox capability reports itself unavailable — there
is no fallback to host execution.
"""

from __future__ import annotations

import base64
import json
import logging
import shutil
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nemesis.core.config import get_settings

logger = logging.getLogger("nemesis.sandbox")

SANDBOX_UID = 10001
_PROBE = r"""
import json, os, socket
r = {"uid": os.getuid(), "gid": os.getgid()}
try:
    s = socket.socket(); s.settimeout(2); s.connect(("1.1.1.1", 53)); r["network"] = True
except OSError:
    r["network"] = False
try:
    open("/etc/nemesis-probe", "w"); r["rootfs_writable"] = True
except OSError:
    r["rootfs_writable"] = False
try:
    open("/workspace/.nemesis-probe", "w").write("ok"); os.remove("/workspace/.nemesis-probe"); r["workspace_writable"] = True
except OSError:
    r["workspace_writable"] = False
r["docker_socket_visible"] = os.path.exists("/var/run/docker.sock") or os.path.exists("/run/docker.sock")
r["env_keys"] = sorted(os.environ)
r["host_home_visible"] = os.path.exists("/home/user") or os.path.exists("/root/.ssh")
print(json.dumps(r))
"""


class SandboxUnavailable(Exception):
    pass


@dataclass
class RunResult:
    exit_code: int | None
    stdout: str = ""
    stderr: str = ""
    wall_ms: int = 0
    timed_out: bool = False
    cancelled: bool = False
    cpu_user_s: float | None = None
    cpu_system_s: float | None = None
    max_rss_kb: int | None = None
    container: str = ""
    limits: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and not self.cancelled

    def as_dict(self) -> dict[str, Any]:
        return {
            "exit_code": self.exit_code, "stdout": self.stdout, "stderr": self.stderr, "runtime_ms": self.wall_ms,
            "timed_out": self.timed_out, "cancelled": self.cancelled,
            "status": "cancelled" if self.cancelled else ("timeout" if self.timed_out else (
                "succeeded" if self.exit_code == 0 else "failed")),
            "resource_usage": {"cpu_user_s": self.cpu_user_s, "cpu_system_s": self.cpu_system_s,
                               "max_rss_kb": self.max_rss_kb, "limits": self.limits},
        }


def _docker() -> str | None:
    return shutil.which(get_settings().sandbox_docker_bin)


def _limits(quota_bytes: int | None) -> dict[str, Any]:
    s = get_settings()
    return {"cpus": s.sandbox_cpus, "memory_mb": s.sandbox_memory_mb, "pids": s.sandbox_pids_limit,
            "network": "none", "user": SANDBOX_UID, "read_only_root": True,
            "file_size_limit_bytes": quota_bytes}


def run(workspace: Path | None, argv: list[str], *, timeout: float, stdin: bytes | None = None,
        cwd: str = "/workspace", ro_mounts: list[tuple[Path, str]] | None = None, quota_bytes: int | None = None,
        cancel: Callable[[], bool] | None = None, max_output: int = 65_536) -> RunResult:
    """Run ``argv`` in a fresh isolated container. Raises SandboxUnavailable."""
    s = get_settings()
    docker = _docker()
    if docker is None:
        raise SandboxUnavailable("docker CLI not found")
    timeout = max(1.0, min(float(timeout), float(s.sandbox_max_timeout_seconds)))
    name = f"nemesis-sbx-{uuid.uuid4().hex[:16]}"
    spec = {"argv": argv, "timeout": timeout, "max_output": max_output, "cwd": cwd, "stdin": stdin is not None}
    cmd = [docker, "run", "--rm", "-i", "--name", name, "--label", "nemesis.sandbox=1",
           "--network", "none", "--user", f"{SANDBOX_UID}:{SANDBOX_UID}", "--read-only",
           "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m", "--cpus", str(s.sandbox_cpus),
           "--memory", f"{s.sandbox_memory_mb}m", "--memory-swap", f"{s.sandbox_memory_mb}m",
           "--pids-limit", str(s.sandbox_pids_limit), "--cap-drop", "ALL",
           "--security-opt", "no-new-privileges", "--ulimit", "nofile=512:512"]
    if quota_bytes:
        cmd += ["--ulimit", f"fsize={quota_bytes}:{quota_bytes}"]
    if workspace is not None:
        cmd += ["-v", f"{workspace}:/workspace:rw"]
    else:
        cmd += ["--tmpfs", "/workspace:rw,nosuid,nodev,size=64m,uid=10001,gid=10001"]
    for host, target in ro_mounts or []:
        cmd += ["-v", f"{host}:{target}:ro"]
    cmd += ["-w", "/workspace", s.sandbox_image, base64.b64encode(json.dumps(spec).encode()).decode()]
    started = time.monotonic()
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    box: dict[str, bytes] = {}

    def pump() -> None:
        out, err = proc.communicate(stdin or b"")
        box["out"], box["err"] = out, err

    t = threading.Thread(target=pump, daemon=True)
    t.start()
    cancelled = killed_for_timeout = False
    hard_deadline = started + timeout + 20  # runner enforces `timeout`; this covers container start/stop
    while t.is_alive():
        t.join(0.25)
        if not t.is_alive():
            break
        if cancel is not None and cancel():
            cancelled = True
        elif time.monotonic() > hard_deadline:
            killed_for_timeout = True
        if cancelled or killed_for_timeout:
            subprocess.run([docker, "kill", name], capture_output=True, timeout=30)
            t.join(30)
            break
    wall_ms = int((time.monotonic() - started) * 1000)
    out = box.get("out", b"").decode("utf-8", errors="replace").strip()
    err = box.get("err", b"").decode("utf-8", errors="replace").strip()
    limits = _limits(quota_bytes)
    if cancelled or killed_for_timeout:
        return RunResult(exit_code=None, wall_ms=wall_ms, cancelled=cancelled, timed_out=killed_for_timeout,
                         stderr="terminated by NEMESIS (container killed)", container=name, limits=limits)
    try:
        data = json.loads(out.splitlines()[-1]) if out else None
    except (json.JSONDecodeError, IndexError):
        data = None
    if not isinstance(data, dict) or "exit_code" not in data:
        if "Unable to find image" in err or "No such image" in err or "Cannot connect to the Docker daemon" in err:
            raise SandboxUnavailable(err[:300])
        return RunResult(exit_code=proc.returncode or 1, stderr=(err or out)[:4000], wall_ms=wall_ms,
                         container=name, limits=limits)
    return RunResult(exit_code=data.get("exit_code"), stdout=data.get("stdout", ""), stderr=data.get("stderr", ""),
                     wall_ms=data.get("wall_ms", wall_ms), timed_out=bool(data.get("timed_out")),
                     cpu_user_s=data.get("cpu_user_s"), cpu_system_s=data.get("cpu_system_s"),
                     max_rss_kb=data.get("max_rss_kb"), container=name, limits=limits)


# ------------------------------------------------------------------ self-test

_status: dict[str, Any] = {"checked_at": 0.0, "ok": False, "reason": "not checked"}
_status_lock = threading.Lock()
STATUS_TTL = 300.0


def self_test(force: bool = False) -> dict[str, Any]:
    """Verify the isolation properties for real (cached for STATUS_TTL seconds)."""
    s = get_settings()
    with _status_lock:
        if not force and time.monotonic() - _status["checked_at"] < STATUS_TTL:
            return dict(_status)
        result: dict[str, Any] = {"checked_at": time.monotonic(), "ok": False, "image": s.sandbox_image}
        try:
            if not s.sandbox_enabled:
                raise SandboxUnavailable("sandbox disabled by configuration (NEMESIS_SANDBOX_ENABLED=false)")
            docker = _docker()
            if docker is None:
                raise SandboxUnavailable("docker CLI not found on the backend host")
            ver = subprocess.run([docker, "version", "--format", "{{.Server.Version}}"], capture_output=True, text=True,
                                 timeout=15)
            if ver.returncode != 0:
                raise SandboxUnavailable(f"docker daemon not reachable: {ver.stderr.strip()[:200]}")
            result["docker_version"] = ver.stdout.strip()
            img = subprocess.run([docker, "image", "inspect", s.sandbox_image, "--format", "{{.Id}}"],
                                 capture_output=True, text=True, timeout=15)
            if img.returncode != 0:
                raise SandboxUnavailable(f"sandbox image {s.sandbox_image} not built (run: make sandbox-image)")
            result["image_id"] = img.stdout.strip()[:80]
            probe = run(None, ["python", "-I", "-c", _PROBE], timeout=30)
            facts = json.loads(probe.stdout.strip().splitlines()[-1]) if probe.ok and probe.stdout.strip() else None
            if facts is None:
                raise SandboxUnavailable(f"isolation probe failed: {probe.stderr[:200]}")
            result["probe"] = facts
            problems = []
            if facts["uid"] == 0:
                problems.append("runs as root")
            if facts["network"]:
                problems.append("network reachable")
            if facts["rootfs_writable"]:
                problems.append("root filesystem writable")
            if not facts["workspace_writable"]:
                problems.append("workspace not writable")
            if facts["docker_socket_visible"]:
                problems.append("docker socket visible")
            if facts["host_home_visible"]:
                problems.append("host paths visible")
            leaked = [k for k in facts["env_keys"] if "SECRET" in k or "TOKEN" in k or "KEY" in k or "PASSWORD" in k
                      or k.startswith("NEMESIS_")]
            if leaked:
                problems.append(f"environment leaks {leaked}")
            if problems:
                raise SandboxUnavailable("isolation self-test failed: " + "; ".join(problems))
            result["ok"], result["reason"] = True, "isolation verified"
        except SandboxUnavailable as exc:
            result["reason"] = str(exc)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            result["reason"] = f"self-test error: {type(exc).__name__}: {exc}"[:300]
        _status.clear()
        _status.update(result)
        return dict(_status)


def availability() -> tuple[bool, str]:
    status = self_test()
    return bool(status["ok"]), str(status.get("reason", ""))


def reset_status() -> None:
    with _status_lock:
        _status.update({"checked_at": 0.0, "ok": False, "reason": "not checked"})
