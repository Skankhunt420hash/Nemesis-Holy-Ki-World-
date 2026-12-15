"""Workspace, terminal, coding, testing and git capabilities (sandboxed).

All handlers are *isolated* (they manage their own short transactions) and
operate on the calling agent's own workspace only; the workspace is resolved
from the execution context, never from model-provided arguments.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, field_validator

from nemesis.artifacts import service as artifacts
from nemesis.capabilities.broker import CapabilityCancelled, CapabilityFailure
from nemesis.capabilities.catalog import StaticPlugin
from nemesis.capabilities.runtime import CapabilityContext, CapabilityDefinition, _In
from nemesis.core.config import get_settings
from nemesis.core.database import session_scope
from nemesis.domain.enums import ArtifactKind
from nemesis.sandbox import docker
from nemesis.sandbox import workspaces as wsvc

ALLOWED_EXECUTABLES = {"python", "python3", "pytest", "node", "npm", "npx", "tsc", "git", "ls", "cat", "echo",
                       "mkdir", "cp", "mv", "rm", "wc", "head", "tail", "diff", "sort", "grep"}
GIT_SUBCOMMANDS = {"init", "status", "add", "commit", "log", "diff", "show", "branch", "checkout", "switch",
                   "restore", "rev-parse", "tag", "reset", "mv", "rm", "ls-files"}
NPM_SUBCOMMANDS = {"test", "run", "init", "pkg", "ls", "--version", "-v"}
NPX_ALLOWED = {"tsc"}


def _available() -> tuple[bool, str]:
    return docker.availability()


def _workspace(ctx: CapabilityContext, name: str | None):
    with session_scope() as s:
        ws = wsvc.get_for_agent(s, ctx.agent_id, name=name or "main")
        return ws.id, wsvc.host_path(ws), ws.quota_bytes


def _check_cancel(ctx: CapabilityContext) -> None:
    if ctx.cancelled():
        raise CapabilityCancelled("Execution cancelled")


def _run(ctx: CapabilityContext, argv: list[str], *, workspace: str | None, cwd: str = "", timeout: int | None = None,
         stdin: bytes | None = None) -> dict[str, Any]:
    _check_cancel(ctx)
    ws_id, path, quota = _workspace(ctx, workspace)
    cwd_parts = wsvc.clean_rel(cwd) if cwd else []
    s = get_settings()
    t = min(timeout or s.sandbox_default_timeout_seconds, s.sandbox_max_timeout_seconds, ctx.remaining(10_000) or 1)
    with session_scope() as sess:
        before = wsvc.snapshot(sess.get(wsvc.Workspace, ws_id))
    try:
        result = docker.run(path, argv, timeout=t, stdin=stdin, cwd="/".join(["/workspace", *cwd_parts]),
                            quota_bytes=quota, cancel=ctx.cancel)
    except docker.SandboxUnavailable as exc:
        raise CapabilityFailure(f"Sandbox unavailable: {exc}", code="sandbox_unavailable") from exc
    with session_scope() as sess:
        ws = sess.get(wsvc.Workspace, ws_id)
        after = wsvc.snapshot(ws)
        used = wsvc.refresh_usage(sess, ws)
    if result.cancelled:
        raise CapabilityCancelled("Sandbox command cancelled; container was killed")
    out = result.as_dict()
    out["argv"] = argv
    out["changed_files"] = wsvc.changed_files(before, after)[:100]
    out["workspace_used_bytes"] = used
    out["resource_usage"]["sandbox_container"] = result.container
    if used > quota:
        out["warning"] = "workspace quota exceeded; further writes are refused"
    return out


# ------------------------------------------------------------------ inputs


class WsIn(_In):
    workspace: str | None = Field(default=None, max_length=60, description="workspace name (default: main)")


class CreateWorkspaceIn(_In):
    name: str = Field(min_length=1, max_length=60)


def _create(ctx: CapabilityContext, args: CreateWorkspaceIn) -> dict[str, Any]:
    with session_scope() as s:
        ws = wsvc.get_or_create(s, ctx.agent_id, args.name)
        return wsvc.serialize(ws)


class WriteFileIn(WsIn):
    path: str = Field(min_length=1, max_length=400)
    content: str = Field(max_length=500_000)


def _write(ctx: CapabilityContext, args: WriteFileIn) -> dict[str, Any]:
    with session_scope() as s:
        ws = wsvc.get_for_agent(s, ctx.agent_id, name=args.workspace)
        return wsvc.write_file(s, ws, args.path, args.content)


class ReadFileIn(WsIn):
    path: str = Field(min_length=1, max_length=400)
    max_chars: int = Field(default=20_000, ge=100, le=200_000)


def _read(ctx: CapabilityContext, args: ReadFileIn) -> dict[str, Any]:
    with session_scope() as s:
        ws = wsvc.get_for_agent(s, ctx.agent_id, name=args.workspace)
        return wsvc.read_file(ws, args.path, args.max_chars)


class ListIn(WsIn):
    path: str = Field(default="", max_length=400)


def _list(ctx: CapabilityContext, args: ListIn) -> dict[str, Any]:
    with session_scope() as s:
        ws = wsvc.get_for_agent(s, ctx.agent_id, name=args.workspace)
        return {"workspace": ws.slug, "files": wsvc.list_files(ws, args.path)}


class MkdirIn(WsIn):
    path: str = Field(min_length=1, max_length=400)


def _mkdir(ctx: CapabilityContext, args: MkdirIn) -> dict[str, Any]:
    with session_scope() as s:
        ws = wsvc.get_for_agent(s, ctx.agent_id, name=args.workspace)
        return wsvc.mkdir(ws, args.path)


def _delete(ctx: CapabilityContext, args: MkdirIn) -> dict[str, Any]:
    with session_scope() as s:
        ws = wsvc.get_for_agent(s, ctx.agent_id, name=args.workspace)
        return wsvc.delete_file(s, ws, args.path)


TEMPLATES: dict[str, dict[str, str]] = {
    "python": {
        "pyproject.toml": '[project]\nname = "{name}"\nversion = "0.1.0"\nrequires-python = ">=3.11"\n\n'
                          '[tool.pytest.ini_options]\ntestpaths = ["tests"]\npythonpath = ["src"]\n',
        "src/{pkg}/__init__.py": '"""{name}."""\n\n__version__ = "0.1.0"\n',
        "tests/test_import.py": "import {pkg}\n\n\ndef test_version():\n    assert {pkg}.__version__ == \"0.1.0\"\n",
        "README.md": "# {name}\n\nCreated in a NEMESIS sandbox workspace.\n\nRun tests: `python -m pytest -q`\n",
        ".gitignore": "__pycache__/\n.pytest_cache/\n.deps/\n",
    },
    "node": {
        "package.json": '{{\n  "name": "{name}",\n  "version": "0.1.0",\n  "type": "module",\n  "scripts": {{"test": "node --test"}}\n}}\n',
        "index.js": "export function hello(name) {{\n  return `Hello, ${{name}}`;\n}}\n",
        "test/index.test.js": "import test from 'node:test';\nimport assert from 'node:assert/strict';\nimport {{ hello }} from '../index.js';\n\n"
                              "test('hello', () => assert.equal(hello('NEMESIS'), 'Hello, NEMESIS'));\n",
        ".gitignore": "node_modules/\n",
    },
    "typescript": {
        "package.json": '{{\n  "name": "{name}",\n  "version": "0.1.0",\n  "type": "module",\n  "scripts": {{"build": "tsc", "test": "tsc && node --test dist/"}}\n}}\n',
        "tsconfig.json": '{{\n  "compilerOptions": {{"target": "ES2022", "module": "NodeNext", "moduleResolution": "NodeNext", '
                         '"outDir": "dist", "rootDir": "src", "strict": true, "types": []}},\n  "include": ["src"]\n}}\n',
        "src/index.ts": "export function add(a: number, b: number): number {{\n  return a + b;\n}}\n",
        "src/index.test.ts": "// @ts-nocheck\nimport test from 'node:test';\nimport assert from 'node:assert/strict';\n"
                             "import {{ add }} from './index.js';\n\ntest('add', () => assert.equal(add(2, 3), 5));\n",
        ".gitignore": "dist/\nnode_modules/\n",
    },
    "web": {
        "index.html": '<!doctype html>\n<html lang="en">\n<head><meta charset="utf-8"><title>{name}</title>'
                      '<link rel="stylesheet" href="style.css"></head>\n<body><h1>{name}</h1><script src="script.js"></script></body>\n</html>\n',
        "style.css": "body {{ font-family: system-ui, sans-serif; margin: 2rem; }}\n",
        "script.js": "document.title = document.title + ' ready';\n",
    },
}


class InitProjectIn(WsIn):
    template: Literal["python", "node", "typescript", "web"]
    name: str = Field(min_length=2, max_length=40, pattern=r"^[a-z][a-z0-9-]*$")
    directory: str = Field(default="", max_length=200)


def _init_project(ctx: CapabilityContext, args: InitProjectIn) -> dict[str, Any]:
    pkg = args.name.replace("-", "_")
    base = args.directory or args.name
    written = []
    with session_scope() as s:
        ws = wsvc.get_for_agent(s, ctx.agent_id, name=args.workspace)
        for rel, body in TEMPLATES[args.template].items():
            path = f"{base}/{rel.format(pkg=pkg)}"
            wsvc.write_file(s, ws, path, body.format(name=args.name, pkg=pkg))
            written.append(path)
    git = _run(ctx, ["git", "init", "-q"], workspace=args.workspace, cwd=base, timeout=30)
    return {"template": args.template, "directory": base, "files": written, "git_init_exit_code": git["exit_code"],
            "resource_usage": git["resource_usage"]}


class TerminalIn(WsIn):
    argv: list[str] = Field(min_length=1, max_length=40)
    cwd: str = Field(default="", max_length=200)
    timeout_seconds: int | None = Field(default=None, ge=1, le=3600)

    @field_validator("argv")
    @classmethod
    def _allowlisted(cls, argv: list[str]) -> list[str]:
        exe = argv[0]
        if exe not in ALLOWED_EXECUTABLES:
            raise ValueError(f"executable '{exe}' is not allowlisted ({', '.join(sorted(ALLOWED_EXECUTABLES))})")
        if any(len(a) > 20_000 or "\x00" in a for a in argv):
            raise ValueError("argument too long or contains NUL")
        if exe == "git" and (len(argv) < 2 or argv[1] not in GIT_SUBCOMMANDS):
            raise ValueError(f"git subcommand not allowed (allowed: {', '.join(sorted(GIT_SUBCOMMANDS))})")
        if exe == "git" and any(a.startswith(("-c", "--exec-path", "--upload-pack", "--config")) for a in argv[1:]):
            raise ValueError("git configuration overrides are not allowed")
        if exe == "npm" and (len(argv) < 2 or argv[1] not in NPM_SUBCOMMANDS):
            raise ValueError("npm subcommand not allowed (dependency installation goes through deps.install)")
        if exe == "npx" and (len(argv) < 2 or argv[1] not in NPX_ALLOWED):
            raise ValueError("npx may only run preinstalled tools (tsc)")
        return argv


def _terminal(ctx: CapabilityContext, args: TerminalIn) -> dict[str, Any]:
    return _run(ctx, args.argv, workspace=args.workspace, cwd=args.cwd, timeout=args.timeout_seconds)


class RunPythonIn(WsIn):
    code: str | None = Field(default=None, max_length=100_000)
    path: str | None = Field(default=None, max_length=400)
    cwd: str = Field(default="", max_length=200)
    timeout_seconds: int | None = Field(default=None, ge=1, le=3600)


def _run_python(ctx: CapabilityContext, args: RunPythonIn) -> dict[str, Any]:
    if bool(args.code) == bool(args.path):
        raise CapabilityFailure("Provide exactly one of 'code' or 'path'", code="invalid_arguments")
    if args.path:
        wsvc.clean_rel(args.path)
        return _run(ctx, ["python", args.path], workspace=args.workspace, cwd=args.cwd, timeout=args.timeout_seconds)
    return _run(ctx, ["python", "-"], workspace=args.workspace, cwd=args.cwd, timeout=args.timeout_seconds,
                stdin=args.code.encode())


class RunTestsIn(WsIn):
    framework: Literal["pytest", "node", "npm"] = "pytest"
    path: str = Field(default="", max_length=300)
    cwd: str = Field(default="", max_length=200)
    timeout_seconds: int | None = Field(default=None, ge=1, le=3600)


def _run_tests(ctx: CapabilityContext, args: RunTestsIn) -> dict[str, Any]:
    if args.path:
        wsvc.clean_rel(args.path)
    argv = {"pytest": ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"] + ([args.path] if args.path else []),
            "node": ["node", "--test"] + ([args.path] if args.path else []),
            "npm": ["npm", "test", "--silent"]}[args.framework]
    out = _run(ctx, argv, workspace=args.workspace, cwd=args.cwd, timeout=args.timeout_seconds)
    out["framework"] = args.framework
    out["tests_passed"] = out["exit_code"] == 0
    m = re.search(r"(\d+) passed", out["stdout"])
    f = re.search(r"(\d+) failed", out["stdout"])
    out["summary"] = {"passed": int(m.group(1)) if m else None, "failed": int(f.group(1)) if f else None}
    return out


class GitCommitIn(WsIn):
    message: str = Field(min_length=3, max_length=500)
    cwd: str = Field(default="", max_length=200)


def _git_commit(ctx: CapabilityContext, args: GitCommitIn) -> dict[str, Any]:
    add = _run(ctx, ["git", "add", "-A"], workspace=args.workspace, cwd=args.cwd, timeout=60)
    if add["exit_code"] != 0:
        return {"committed": False, "step": "add", **add}
    commit = _run(ctx, ["git", "commit", "-q", "-m", args.message], workspace=args.workspace, cwd=args.cwd, timeout=60)
    head = _run(ctx, ["git", "rev-parse", "HEAD"], workspace=args.workspace, cwd=args.cwd, timeout=30)
    return {"committed": commit["exit_code"] == 0, "commit": head["stdout"].strip() if head["exit_code"] == 0 else None,
            "stdout": commit["stdout"], "stderr": commit["stderr"], "exit_code": commit["exit_code"],
            "resource_usage": commit["resource_usage"]}


class ExportIn(WsIn):
    path: str = Field(default="", max_length=300)
    name: str = Field(default="workspace-export.zip", max_length=120)


def _export(ctx: CapabilityContext, args: ExportIn) -> dict[str, Any]:
    with session_scope() as s:
        ws = wsvc.get_for_agent(s, ctx.agent_id, name=args.workspace)
        data = wsvc.export_zip(ws, args.path)
        name = args.name if args.name.endswith(".zip") else args.name + ".zip"
        a = artifacts.store_bytes(s, data, name=name, kind=ArtifactKind.PROJECT_ARCHIVE, agent_id=ctx.agent_id,
                                  creator_type="agent", mime_type="application/zip", project_type="workspace",
                                  project_id=str(ws.id),
                                  provenance={"capability": "workspace.export", "workspace": ws.slug, "path": args.path,
                                              "execution_id": str(ctx.execution_id)})
        return {"artifact_id": str(a.id), "artifact_ids": [str(a.id)], "size_bytes": a.size_bytes, "sha256": a.sha256}


# -------------------------------------------------------- dependency installs

_PKG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_VER = re.compile(r"^[0-9][0-9A-Za-z.+!-]{0,40}$")


class DepsIn(WsIn):
    package: str = Field(pattern=_PKG.pattern)
    version: str = Field(pattern=_VER.pattern)


def wheelhouse() -> Path:
    p = wsvc.ws_root() / "_wheelhouse"
    p.mkdir(parents=True, exist_ok=True)
    return p


def install_package(ctx: CapabilityContext, package: str, version: str, workspace: str | None) -> dict[str, Any]:
    """Download a BINARY wheel from PyPI on the backend (no build scripts run on the host),
    then install it into /workspace/.deps inside the sandbox (no network in the sandbox)."""
    _check_cancel(ctx)
    target = wheelhouse() / f"{package.lower()}-{version}"
    target.mkdir(parents=True, exist_ok=True)
    pip = shutil.which("pip3") or shutil.which("pip")
    if pip is None:
        raise CapabilityFailure("pip not available on the backend host", code="dependency_source_unavailable")
    dl = subprocess.run([pip, "download", "--only-binary", ":all:", "--no-deps", "--dest", str(target),
                         "--index-url", "https://pypi.org/simple", f"{package}=={version}"],
                        capture_output=True, text=True, timeout=180)
    if dl.returncode != 0:
        raise CapabilityFailure(f"Download from PyPI failed: {dl.stderr.strip()[-300:]}", code="dependency_download_failed")
    ws_id, path, quota = _workspace(ctx, workspace)
    try:
        res = docker.run(path, ["python", "-m", "pip", "install", "--no-index", "--no-deps", "--find-links", "/wheelhouse",
                                "--target", "/workspace/.deps", "--disable-pip-version-check", "--no-compile",
                                f"{package}=={version}"], timeout=180, ro_mounts=[(target, "/wheelhouse")],
                         quota_bytes=quota, cancel=ctx.cancel)
    except docker.SandboxUnavailable as exc:
        raise CapabilityFailure(f"Sandbox unavailable: {exc}", code="sandbox_unavailable") from exc
    with session_scope() as s:
        wsvc.refresh_usage(s, s.get(wsvc.Workspace, ws_id))
    out = res.as_dict()
    out.update({"package": package, "version": version, "source": "https://pypi.org (binary wheel only, --no-deps)",
                "installed_to": "/workspace/.deps", "installed": res.ok})
    return out


def _deps_install(ctx: CapabilityContext, args: DepsIn) -> dict[str, Any]:
    allow = {p.lower() for p in get_settings().sandbox_package_allowlist}
    if args.package.lower() not in allow:
        raise CapabilityFailure(f"Package '{args.package}' is not on the owner's reviewed allowlist; use "
                                f"deps.request_install to ask for owner authorization", code="package_not_allowlisted")
    return install_package(ctx, args.package, args.version, args.workspace)


def _deps_request(ctx: CapabilityContext, args: DepsIn) -> dict[str, Any]:
    # Only reached after the owner approved this exact request (restricted scope).
    return install_package(ctx, args.package, args.version, args.workspace)


def _sandbox_def(cid: str, name: str, desc: str, model: type, handler: Any, perms: tuple[str, ...], *,
                 category: str, timeout: int = 120, sandbox: bool = True, restricted: str = "",
                 risk: str = "medium", network: bool = False) -> CapabilityDefinition:
    return CapabilityDefinition(
        cid, name, desc, "1.0", model, handler, cid, {"type": "object"}, category=category, agent_permissions=perms,
        handler_ref=f"{__name__}.{handler.__name__}", isolated=True, requires_sandbox=sandbox, timeout_seconds=timeout,
        supports_cancellation=sandbox, availability_check=_available if sandbox else None, risk_level=risk, restricted_scope=restricted,
        requires_network=network, dependencies=("docker", "nemesis-sandbox image") if sandbox else (),
        resource_requirements={"sandbox": "docker", "network": "none"}, trust_status="internal_trusted",
        provenance={"origin": "nemesis-core", "phase": "03"},
        compatibility={"languages_verified": ["python 3.13", "javascript (node 22)", "typescript 7", "html/css (static)"]})


PLUGIN = StaticPlugin("nemesis.sandbox", "1.0", (
    _sandbox_def("workspace.create", "Create workspace", "Create (or reuse) a named isolated workspace.",
                 CreateWorkspaceIn, _create, ("workspace.files",), category="filesystem", sandbox=False, risk="low"),
    _sandbox_def("workspace.write_file", "Write file", "Create or overwrite a file in your own workspace (relative path).",
                 WriteFileIn, _write, ("workspace.files",), category="filesystem", sandbox=False, risk="low"),
    _sandbox_def("workspace.read_file", "Read file", "Read a text file from your own workspace.", ReadFileIn, _read,
                 ("workspace.files",), category="filesystem", sandbox=False, risk="low"),
    _sandbox_def("workspace.list_files", "List files", "List files in your own workspace.", ListIn, _list,
                 ("workspace.files",), category="filesystem", sandbox=False, risk="low"),
    _sandbox_def("workspace.mkdir", "Create directory", "Create a directory in your own workspace.", MkdirIn, _mkdir,
                 ("workspace.files",), category="filesystem", sandbox=False, risk="low"),
    _sandbox_def("workspace.delete_file", "Delete file", "Delete a file in your own workspace.", MkdirIn, _delete,
                 ("workspace.files",), category="filesystem", sandbox=False, risk="low"),
    _sandbox_def("workspace.init_project", "Initialize project", "Create a python/node/typescript/web project skeleton "
                 "with git.", InitProjectIn, _init_project, ("workspace.files", "git.local"), category="software_building"),
    _sandbox_def("workspace.export", "Export workspace", "Export files of your workspace as a zip artifact.", ExportIn,
                 _export, ("workspace.files", "artifact.write_own"), category="filesystem", sandbox=False, risk="low"),
    _sandbox_def("terminal.run", "Run sandboxed command", "Run an allowlisted command (python, node, tsc, git, npm test, "
                 "...) in your isolated workspace (no network).", TerminalIn, _terminal, ("sandbox.execute",),
                 category="terminal", timeout=600, risk="medium"),
    _sandbox_def("code.run_python", "Run Python", "Run Python code or a script in the sandbox.", RunPythonIn,
                 _run_python, ("sandbox.execute",), category="coding", timeout=600),
    _sandbox_def("code.run_tests", "Run tests", "Run pytest / node --test / npm test in the sandbox.", RunTestsIn,
                 _run_tests, ("sandbox.execute",), category="testing", timeout=600),
    _sandbox_def("git.commit", "Git commit", "Stage all changes and commit in your workspace repository.", GitCommitIn,
                 _git_commit, ("git.local",), category="software_building", timeout=180, risk="low"),
    _sandbox_def("deps.install", "Install reviewed package", "Install an owner-allowlisted PyPI package (binary wheel) "
                 "into your workspace (.deps).", DepsIn, _deps_install, ("sandbox.execute",), category="software_building",
                 timeout=420, network=True),
    _sandbox_def("deps.request_install", "Request package installation", "Ask the owner to authorize installing a "
                 "package that is not on the reviewed allowlist.", DepsIn, _deps_request, ("sandbox.execute",),
                 category="software_building", timeout=420, restricted="deps.install_unreviewed", network=True,
                 risk="high"),
))


def sandbox_status() -> dict[str, Any]:
    st = docker.self_test()
    return {k: v for k, v in st.items() if k != "checked_at"} | {"image": get_settings().sandbox_image}

