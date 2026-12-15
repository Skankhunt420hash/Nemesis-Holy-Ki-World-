"""Capabilities backed by external integrations.

* ``openhands.submit_task`` / ``openclaw.invoke_tool`` execute work OUTSIDE
  NEMESIS → restricted scope ``external.execution``: every agent use needs a
  per-use owner authorization.
* ``media.generate_image`` runs an owner-configured ComfyUI workflow and stores
  the REAL output files as artifacts. Unavailable unless a ComfyUI integration
  is enabled and live-verified — no placeholder images are ever produced.
"""

from __future__ import annotations

import copy
import time
import uuid
from typing import Any

from pydantic import Field
from sqlalchemy.orm import Session

from nemesis.artifacts import service as artifacts
from nemesis.capabilities.broker import CapabilityCancelled, CapabilityFailure
from nemesis.capabilities.catalog import StaticPlugin
from nemesis.capabilities.runtime import CapabilityContext, CapabilityDefinition, _In
from nemesis.core.database import session_scope
from nemesis.domain.enums import ArtifactKind
from nemesis.domain.models import MediaJob
from nemesis.integrations import service
from nemesis.integrations.adapters import OPENCLAW_DENIED_TOOLS

PROV = {"origin": "nemesis-core", "phase": "03"}


def _available(kind: str, extra: Any = None):
    def check() -> tuple[bool, str]:
        with session_scope() as s:
            row = service.active(s, kind)
            if row is None:
                return False, f"no enabled, live-verified {kind} integration is configured"
            if extra is not None:
                return extra(row)
            return True, ""
    return check


class OpenHandsTaskIn(_In):
    task: str = Field(min_length=10, max_length=8000)


def _openhands(ctx: CapabilityContext, args: OpenHandsTaskIn) -> dict[str, Any]:
    with session_scope() as s:
        row = service.active(s, "openhands")
        if row is None:
            raise CapabilityFailure("OpenHands integration is not available", code="unavailable")
        ad = service.adapter(row)
        working_dir = (row.config or {}).get("working_dir") or f"nemesis/{ctx.agent_id.hex}"
    try:
        started = ad.start_task(args.task, working_dir)
    except Exception as exc:
        raise CapabilityFailure(f"OpenHands: {exc}"[:400], code="integration_failed") from exc
    return {**started, "working_dir": working_dir,
            "note": "the task runs inside OpenHands' own runtime; NEMESIS records only what the API reports"}


class OpenClawIn(_In):
    tool: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_.:-]+$")
    action: str | None = Field(default=None, max_length=80)
    args: dict[str, Any] = Field(default_factory=dict)


def _openclaw(ctx: CapabilityContext, args: OpenClawIn) -> dict[str, Any]:
    if args.tool in OPENCLAW_DENIED_TOOLS:
        raise CapabilityFailure(f"OpenClaw tool '{args.tool}' is never invoked by NEMESIS", code="permission_denied")
    with session_scope() as s:
        row = service.active(s, "openclaw")
        if row is None:
            raise CapabilityFailure("OpenClaw integration is not available", code="unavailable")
        allowed = (row.config or {}).get("allowed_tools")
        if allowed is not None and args.tool not in allowed:
            raise CapabilityFailure("Tool is not in the owner's OpenClaw allowlist", code="permission_denied")
        ad = service.adapter(row)
    status, body, err, ms = ad.invoke(args.tool, args.args, action=args.action)
    if not isinstance(body, dict):
        raise CapabilityFailure(f"OpenClaw gateway error: {err or status}"[:300], code="integration_failed")
    if not body.get("ok"):
        e = body.get("error") or {}
        raise CapabilityFailure(f"OpenClaw: {e.get('type', 'error')}: {e.get('message', '')}"[:400],
                                code="integration_failed")
    return {"tool": args.tool, "latency_ms": ms, "result": body.get("result"),
            "trust": "untrusted external output"}


class ImageIn(_In):
    prompt: str = Field(min_length=3, max_length=2000)


def _comfy_ready(row: Any) -> tuple[bool, str]:
    cfg = row.config or {}
    if not isinstance(cfg.get("workflow"), dict) or not cfg.get("prompt_node"):
        return False, "ComfyUI integration has no workflow template (config.workflow + prompt_node)"
    return True, ""


def _image(ctx: CapabilityContext, args: ImageIn) -> dict[str, Any]:
    with session_scope() as s:
        row = service.active(s, "comfyui")
        if row is None:
            raise CapabilityFailure("ComfyUI integration is not available", code="unavailable")
        cfg = dict(row.config or {})
        ad = service.adapter(row)
        job = MediaJob(integration_id=row.id, agent_id=ctx.agent_id, workflow=str(cfg.get("prompt_node")),
                       inputs={"prompt": args.prompt})
        s.add(job)
        s.flush()
        job_id, integration_id = job.id, row.id
    workflow = copy.deepcopy(cfg["workflow"])
    node = workflow.get(str(cfg["prompt_node"]))
    if not isinstance(node, dict):
        raise CapabilityFailure("prompt_node is not in the workflow", code="invalid_config")
    node.setdefault("inputs", {})[cfg.get("prompt_field", "text")] = args.prompt
    try:
        prompt_id = ad.submit(workflow, client_id=f"nemesis-{job_id.hex[:12]}")
    except Exception as exc:
        _job_update(job_id, status="failed", error=str(exc)[:900])
        raise CapabilityFailure(f"ComfyUI: {exc}"[:400], code="integration_failed") from exc
    _job_update(job_id, status="running", remote_id=prompt_id)
    entry = None
    while entry is None:
        if ctx.cancelled():
            ad.interrupt()
            _job_update(job_id, status="cancelled")
            raise CapabilityCancelled("Image generation cancelled (ComfyUI interrupted)")
        time.sleep(2)
        entry = ad.history(prompt_id)
        if entry and not (entry.get("status") or {}).get("completed", True):
            entry = None
    files = []
    for out in (entry.get("outputs") or {}).values():
        for img in out.get("images") or []:
            files.append(img)
    if not files:
        _job_update(job_id, status="failed", error="workflow produced no images")
        raise CapabilityFailure("ComfyUI workflow produced no images", code="no_output")
    ids = []
    with session_scope() as s:
        for f in files[:8]:
            data = ad.view(f["filename"], f.get("subfolder", ""), f.get("type", "output"))
            a = artifacts.store_bytes(s, data, name=f["filename"], kind=ArtifactKind.IMAGE, agent_id=ctx.agent_id,
                                      creator_type="agent", project_type="media_job", project_id=job_id,
                                      provenance={"integration_id": str(integration_id), "comfyui_prompt_id": prompt_id,
                                                  "prompt": args.prompt[:500], "generator": "ComfyUI (real output)"})
            ids.append(str(a.id))
        j = s.get(MediaJob, job_id)
        j.status, j.artifact_ids = "succeeded", ids
    return {"media_job_id": str(job_id), "artifact_ids": ids, "comfyui_prompt_id": prompt_id}


def _job_update(job_id: uuid.UUID, **values: Any) -> None:
    with session_scope() as s:
        j = s.get(MediaJob, job_id)
        for k, v in values.items():
            setattr(j, k, v)


PLUGIN = StaticPlugin("nemesis.integrations", "1.0", (
    CapabilityDefinition("openhands.submit_task", "Delegate to OpenHands", "Start a software task in an owner-"
                         "configured OpenHands agent-server. External execution: needs owner authorization per use.",
                         "1.0", OpenHandsTaskIn, _openhands, "openhands.submit_task", {"type": "object"},
                         category="software_building", agent_permissions=("internal.self",),
                         restricted_scope="external.execution", isolated=True, requires_network=True,
                         timeout_seconds=120, availability_check=_available("openhands"), risk_level="high",
                         license="MIT (OpenHands)", provenance={**PROV, "integration": "openhands"},
                         handler_ref=f"{__name__}._openhands", installation_status="external_service"),
    CapabilityDefinition("openclaw.invoke_tool", "Invoke OpenClaw tool", "Invoke one allow-listed tool on an owner-"
                         "configured OpenClaw gateway. External execution: needs owner authorization per use.", "1.0",
                         OpenClawIn, _openclaw, "openclaw.invoke_tool", {"type": "object"}, category="automation",
                         agent_permissions=("internal.self",), restricted_scope="external.execution", isolated=True,
                         requires_network=True, timeout_seconds=120, availability_check=_available("openclaw"),
                         risk_level="high", license="MIT (OpenClaw)", provenance={**PROV, "integration": "openclaw"},
                         handler_ref=f"{__name__}._openclaw", installation_status="external_service"),
    CapabilityDefinition("media.generate_image", "Generate image", "Generate images with the owner's ComfyUI "
                         "workflow; real output files are stored as artifacts.", "1.0", ImageIn, _image,
                         "media.generate_image", {"type": "object"}, category="image_generation",
                         agent_permissions=("media.generate", "artifact.write_own"), isolated=True,
                         requires_network=True, timeout_seconds=900, supports_cancellation=True,
                         availability_check=_available("comfyui", _comfy_ready), risk_level="medium",
                         license="GPL-3.0 (ComfyUI); model licences vary", provenance={**PROV, "integration": "comfyui"},
                         handler_ref=f"{__name__}._image", installation_status="external_service",
                         resource_requirements={"gpu": "recommended", "integration": "comfyui"}),
))
