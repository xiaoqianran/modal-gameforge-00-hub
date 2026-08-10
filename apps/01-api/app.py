"""GameForge Hub API — pipeline orchestration.

Modal App: gf-00-01-api
Deploy: modal deploy app.py
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import modal

APP_NAME = "gf-00-01-api"
VOLUME_NAME = "gameforge-assets"

app = modal.App(APP_NAME)
vol = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)

image = (
    modal.Image.debian_slim(python_version="3.11")
    .pip_install("fastapi[standard]", "pydantic>=2", "httpx", "python-multipart")
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _job_dir(job_id: str) -> Path:
    return Path("/assets") / "jobs" / job_id


@app.function(image=image, volumes={"/assets": vol}, timeout=60)
def create_job(pipeline: str = "vertical_slice", steps: list[str] | None = None) -> dict:
    job_id = uuid.uuid4().hex[:12]
    root = _job_dir(job_id)
    (root / "inputs").mkdir(parents=True, exist_ok=True)
    (root / "outputs").mkdir(parents=True, exist_ok=True)
    meta = {
        "job_id": job_id,
        "pipeline": pipeline,
        "status": "queued",
        "steps": steps
        or [
            "01/01-t2i",
            "01/04-i2m",
            "01/03-pbr",
            "03/01-tts",
            "04/01-brain",
        ],
        "error": None,
        "artifacts": {},
        "created_at": _now(),
        "updated_at": _now(),
    }
    (root / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    vol.commit()
    return meta


@app.function(image=image, volumes={"/assets": vol}, timeout=30)
def get_job(job_id: str) -> dict:
    meta_path = _job_dir(job_id) / "meta.json"
    if not meta_path.exists():
        return {"error": "not_found", "job_id": job_id}
    return json.loads(meta_path.read_text())


@app.function(image=image, volumes={"/assets": vol}, timeout=30)
def patch_job(job_id: str, **fields: Any) -> dict:
    meta_path = _job_dir(job_id) / "meta.json"
    if not meta_path.exists():
        return {"error": "not_found", "job_id": job_id}
    meta = json.loads(meta_path.read_text())
    meta.update(fields)
    meta["updated_at"] = _now()
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    vol.commit()
    return meta


@app.function(image=image, volumes={"/assets": vol}, timeout=60)
def save_artifact(job_id: str, rel_path: str, data: bytes) -> dict:
    root = _job_dir(job_id)
    if not root.exists():
        return {"error": "not_found", "job_id": job_id}
    out = root / rel_path
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    meta = json.loads((root / "meta.json").read_text())
    arts = meta.setdefault("artifacts", {})
    arts[rel_path] = str(out)
    meta["updated_at"] = _now()
    (root / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    vol.commit()
    return {"ok": True, "path": rel_path, "job_id": job_id}


@app.function(image=image, volumes={"/assets": vol}, timeout=120)
@modal.asgi_app()
def api():
    from fastapi import FastAPI, HTTPException
    from pydantic import BaseModel, Field

    web = FastAPI(title="GameForge Hub", version="0.1.0")

    class CreateBody(BaseModel):
        pipeline: str = "vertical_slice"
        prompt: str | None = None
        steps: list[str] | None = None

    class VerticalSliceBody(BaseModel):
        prompt: str
        npc_id: str = "npc_01"
        persona: str = "A friendly village guard who speaks concise Chinese."
        line: str | None = None
        seed: int | None = 42
        tts_voice: str = "zh-CN-YunxiNeural"
        # Remote function refs (override after deploy)
        run_remote: bool = Field(
            default=False,
            description="If true, call deployed sibling apps by name (when wired).",
        )

    @web.get("/health")
    def health():
        return {"ok": True, "app": APP_NAME}

    @web.post("/jobs")
    def jobs_create(body: CreateBody):
        return create_job.local(body.pipeline, body.steps)

    @web.get("/jobs/{job_id}")
    def jobs_get(job_id: str):
        meta = get_job.local(job_id)
        if meta.get("error") == "not_found":
            raise HTTPException(404, "job not found")
        return meta

    @web.post("/pipelines/vertical_slice")
    def vertical_slice(body: VerticalSliceBody):
        """Create a job and record the intended vertical slice.

        Full remote chaining is wired as sibling Modal apps are deployed.
        This endpoint always creates job + meta so Godot/tools can poll.
        """
        meta = create_job.local(
            "vertical_slice",
            [
                "01/01-t2i",
                "01/04-i2m",
                "01/03-pbr",
                "03/01-tts",
                "04/01-brain",
            ],
        )
        job_id = meta["job_id"]
        root = _job_dir(job_id)
        (root / "inputs" / "request.json").write_text(
            body.model_dump_json(indent=2), encoding="utf-8"
        )
        meta = patch_job.local(job_id, status="queued", prompt=body.prompt)
        vol.commit()

        # Local lightweight NPC stub so clients have a schema sample immediately
        npc = {
            "npc_id": body.npc_id,
            "say": body.line or f"你好，我是{body.npc_id}。",
            "emotion": "neutral",
            "actions": [
                {"type": "look_at", "target": "player"},
                {"type": "say", "text": body.line or f"你好，我是{body.npc_id}。"},
                {"type": "play_anim", "name": "idle", "oneshot": False},
            ],
            "memory_writes": [],
            "quest_updates": [],
        }
        npc_path = root / "outputs" / "npc" / "actions.json"
        npc_path.parent.mkdir(parents=True, exist_ok=True)
        npc_path.write_text(json.dumps(npc, ensure_ascii=False, indent=2))
        meta = patch_job.local(
            job_id,
            artifacts={**meta.get("artifacts", {}), "outputs/npc/actions.json": str(npc_path)},
        )
        vol.commit()
        return {
            "job_id": job_id,
            "status": meta["status"],
            "message": "Job created. Deploy sibling apps and set run_remote to chain GPU steps.",
            "npc_preview": npc,
            "meta": meta,
            "next": {
                "t2i": "modal run ../modal-gameforge-01-vision/apps/01-t2i/app.py --prompt '...'",
                "poll": f"/jobs/{job_id}",
            },
        }

    return web


@app.local_entrypoint()
def main():
    meta = create_job.remote()
    print(json.dumps(meta, ensure_ascii=False, indent=2))
