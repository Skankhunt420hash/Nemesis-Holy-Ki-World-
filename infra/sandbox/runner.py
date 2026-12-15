"""NEMESIS sandbox runner (executes INSIDE the isolated container).

Input: argv[1] = base64(JSON {"argv": [...], "timeout": seconds, "max_output": bytes, "cwd": "/workspace/..."}).
Stdin is forwarded to the child. Output: exactly one JSON document on stdout
with exit status, bounded stdout/stderr, wall time and resource usage.
"""

import base64
import json
import os
import resource
import signal
import subprocess
import sys
import time


def main() -> int:
    spec = json.loads(base64.b64decode(sys.argv[1]))
    argv = spec["argv"]
    timeout = float(spec.get("timeout", 60))
    max_output = int(spec.get("max_output", 65536))
    cwd = spec.get("cwd") or "/workspace"
    if not os.path.realpath(cwd).startswith("/workspace"):
        print(json.dumps({"runner_error": "cwd outside /workspace"}))
        return 2
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONUNBUFFERED": "1", "NODE_OPTIONS": "--max-old-space-size=384", "npm_config_cache": "/tmp/npm-cache",
           "npm_config_offline": "true", "GIT_CONFIG_NOSYSTEM": "0", "TMPDIR": "/tmp"}
    deps = "/workspace/.deps"
    if os.path.isdir(deps):
        env["PYTHONPATH"] = deps
    stdin_data = sys.stdin.buffer.read() if spec.get("stdin") else b""
    started = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True)
    except FileNotFoundError:
        print(json.dumps({"exit_code": 127, "stdout": "", "stderr": f"executable not found: {argv[0]}",
                          "wall_ms": 0, "timed_out": False}))
        return 0
    try:
        out, err = proc.communicate(stdin_data, timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        os.killpg(proc.pid, signal.SIGKILL)
        out, err = proc.communicate()
    wall_ms = int((time.monotonic() - started) * 1000)
    ru = resource.getrusage(resource.RUSAGE_CHILDREN)

    def clip(data: bytes) -> str:
        text = data.decode("utf-8", errors="replace")
        return text if len(text) <= max_output else text[:max_output] + f"\n…[truncated {len(text) - max_output} chars]"

    print(json.dumps({
        "exit_code": proc.returncode, "stdout": clip(out), "stderr": clip(err), "wall_ms": wall_ms,
        "timed_out": timed_out, "cpu_user_s": round(ru.ru_utime, 3), "cpu_system_s": round(ru.ru_stime, 3),
        "max_rss_kb": ru.ru_maxrss,
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
