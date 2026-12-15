"""Static checks and sandbox harness for forged tools.

Forged tools are untrusted code. They ALWAYS run inside the isolated sandbox
container (no network, read-only root, non-root, resource limits); the static
check below is defence in depth and a quality gate, not the security boundary.

Tool contract: a module defining ``run(args: dict) -> dict`` that only uses
pure-computation standard-library modules.
"""

from __future__ import annotations

import ast
import json
import math
import re
import secrets
from typing import Any

MAX_SOURCE_CHARS = 60_000

ALLOWED_IMPORTS = frozenset({
    "math", "statistics", "json", "csv", "io", "re", "datetime", "decimal", "fractions", "collections",
    "itertools", "functools", "string", "textwrap", "typing", "dataclasses", "heapq", "bisect", "operator",
    "unicodedata", "hashlib", "base64", "html", "enum", "copy", "random", "uuid", "__future__",
})
FORBIDDEN_CALLS = frozenset({
    "eval", "exec", "compile", "__import__", "open", "input", "globals", "locals", "vars", "setattr", "delattr",
    "breakpoint", "memoryview", "exit", "quit", "help", "getattr",
})


def static_check(source: str, entries: tuple[str, ...] = ("run",)) -> dict[str, Any]:
    """Return {"ok": bool, "issues": [...], "imports": [...], "functions": [...]}."""
    issues: list[str] = []
    imports: set[str] = set()
    functions: list[str] = []
    if len(source) > MAX_SOURCE_CHARS:
        return {"ok": False, "issues": [f"source exceeds {MAX_SOURCE_CHARS} characters"], "imports": [], "functions": []}
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return {"ok": False, "issues": [f"syntax error line {exc.lineno}: {exc.msg}"], "imports": [], "functions": []}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                issues.append("relative imports are not allowed")
            imports.add((node.module or "").split(".")[0])
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS:
            issues.append(f"line {node.lineno}: call to '{node.func.id}' is not allowed")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr.endswith("__"):
            issues.append(f"line {node.lineno}: dunder attribute access '{node.attr}' is not allowed")
        elif isinstance(node, ast.Name) and node.id.startswith("__") and node.id not in ("__name__",):
            issues.append(f"line {node.lineno}: name '{node.id}' is not allowed")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            pass
    for name in sorted(imports - ALLOWED_IMPORTS):
        issues.append(f"import of '{name}' is not allowed (pure-computation standard library only)")
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            functions.append(node.name)
    for entry in entries:
        if entry not in functions:
            issues.append(f"module must define a top-level function '{entry}(...)'")
    return {"ok": not issues, "issues": issues[:50], "imports": sorted(imports), "functions": functions}


CODE_FENCE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.S)


def extract_code(text: str) -> str:
    """Take the largest fenced code block from model output (or the raw text)."""
    blocks = CODE_FENCE.findall(text or "")
    if blocks:
        return max(blocks, key=len).strip() + "\n"
    return (text or "").strip() + "\n"


# The harness runs INSIDE the sandbox: python -I -c HARNESS, spec on stdin.
HARNESS = r'''
import json, sys, time, traceback, io
spec = json.loads(sys.stdin.read())
nonce = spec.pop("nonce")
real_stdout = sys.stdout
out = {"load_error": None, "results": []}
captured = io.StringIO()
sys.stdout = captured
try:
    ns = {"__name__": "nemesis_tool"}
    exec(compile(spec["source"], "tool.py", "exec"), ns)
    loaded = True
except BaseException:
    out["load_error"] = traceback.format_exc(limit=4)[-2000:]
    loaded = False
if loaded:
    for call in spec["calls"]:
        t = time.perf_counter()
        try:
            fn = ns.get(call["fn"])
            if not callable(fn):
                raise TypeError("tool does not define " + call["fn"] + "()")
            r = fn(*call["args"])
            json.dumps(r)
            out["results"].append({"ok": True, "output": r, "ms": round((time.perf_counter() - t) * 1000, 2)})
        except BaseException as e:
            out["results"].append({"ok": False, "error": (type(e).__name__ + ": " + str(e))[:600],
                                   "ms": round((time.perf_counter() - t) * 1000, 2)})
sys.stdout = real_stdout
out["tool_stdout"] = captured.getvalue()[-2000:]
real_stdout.write("\n@@" + nonce + "@@" + json.dumps(out, default=str))
real_stdout.flush()
'''


def harness_spec(source: str, calls: list[dict[str, Any]]) -> tuple[bytes, str]:
    """``calls``: [{"fn": "run", "args": [...]}, ...] executed in order in ONE container."""
    nonce = secrets.token_hex(16)
    return json.dumps({"source": source, "calls": calls, "nonce": nonce}).encode(), nonce


def parse_harness_output(stdout: str, nonce: str) -> dict[str, Any] | None:
    marker = f"@@{nonce}@@"
    idx = stdout.rfind(marker)
    if idx < 0:
        return None
    try:
        return json.loads(stdout[idx + len(marker):])
    except ValueError:
        return None


def matches(expected: Any, actual: Any, tol: float = 1e-6, path: str = "") -> list[str]:
    """Compare expected ⊆ actual (dict keys may be a subset); floats with tolerance."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{path or 'output'}: expected object, got {type(actual).__name__}"]
        diffs: list[str] = []
        for k, v in expected.items():
            if k not in actual:
                diffs.append(f"{path}.{k}: missing")
            else:
                diffs += matches(v, actual[k], tol, f"{path}.{k}")
        return diffs
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return [f"{path}: expected list of {len(expected)}, got {actual!r}"[:200]]
        out: list[str] = []
        for i, (e, a) in enumerate(zip(expected, actual)):
            out += matches(e, a, tol, f"{path}[{i}]")
        return out
    if isinstance(expected, bool) or expected is None or isinstance(expected, str):
        return [] if expected == actual else [f"{path}: expected {expected!r}, got {actual!r}"[:200]]
    if isinstance(expected, (int, float)):
        if isinstance(actual, bool) or not isinstance(actual, (int, float)):
            return [f"{path}: expected number {expected!r}, got {actual!r}"[:200]]
        if math.isclose(float(expected), float(actual), rel_tol=tol, abs_tol=tol):
            return []
        return [f"{path}: expected {expected!r}, got {actual!r}"[:200]]
    return [] if expected == actual else [f"{path}: mismatch"]
