"""GameForge Hub — ComfyUI-style one-shot pipeline (NO deploy).

Usage (ephemeral, pay-per-run only):
  modal run apps/01-api/app.py --prompt "村庄守卫，中式盔甲"
  modal run apps/01-api/app.py --prompt "treasure chest" --npc-id chest_spirit

All steps run in ONE Modal App invocation chain via .remote().
Containers die when the run finishes. No keep_warm, no always-on GPU.
"""
from __future__ import annotations

import io
import json
import math
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import modal

APP_NAME = "gf-00-hub-pipeline"
VOLUME_NAME = "gameforge-assets"

app = modal.App(APP_NAME)
vol = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)

# Lightweight CPU image — hub orchestration + real TTS + mesh/texture packs
image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("libgl1", "libglib2.0-0")
    .pip_install(
        "pydantic>=2",
        "Pillow",
        "numpy",
        "trimesh",
        "edge-tts",
        "httpx",
    )
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _job_root(job_id: str) -> Path:
    return Path("/assets") / "jobs" / job_id


def _write_meta(job_id: str, **fields: Any) -> dict:
    root = _job_root(job_id)
    meta_path = root / "meta.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    else:
        meta = {"job_id": job_id, "artifacts": {}, "steps_done": []}
    meta.update(fields)
    meta["updated_at"] = _now()
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def _add_artifact(job_id: str, rel: str, data: bytes) -> str:
    path = _job_root(job_id) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    meta = _write_meta(job_id)
    arts = meta.setdefault("artifacts", {})
    arts[rel] = rel
    _write_meta(job_id, artifacts=arts)
    return rel


# ─────────────────────── pipeline nodes (like ComfyUI) ───────────────────────


@app.function(image=image, volumes={"/assets": vol}, timeout=120)
def node_create_job(prompt: str, npc_id: str, persona: str) -> dict:
    """Node: Create job folder + request.json + meta.json"""
    job_id = uuid.uuid4().hex[:12]
    root = _job_root(job_id)
    (root / "inputs").mkdir(parents=True, exist_ok=True)
    (root / "outputs").mkdir(parents=True, exist_ok=True)
    req = {
        "prompt": prompt,
        "npc_id": npc_id,
        "persona": persona,
        "pipeline": "hub_vertical_slice_v1",
        "mode": "one_shot_modal_run",
    }
    (root / "inputs" / "request.json").write_text(
        json.dumps(req, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    meta = {
        "job_id": job_id,
        "pipeline": "hub_vertical_slice_v1",
        "status": "running",
        "prompt": prompt,
        "npc_id": npc_id,
        "steps": [
            "create_job",
            "concept",
            "mesh_glb",
            "pbr_textures",
            "tts_vo",
            "npc_brain",
            "pack_zip",
        ],
        "steps_done": ["create_job"],
        "artifacts": {"inputs/request.json": "inputs/request.json"},
        "error": None,
        "created_at": _now(),
        "updated_at": _now(),
    }
    (root / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    vol.commit()
    return meta


@app.function(image=image, volumes={"/assets": vol}, timeout=180)
def node_concept(job_id: str, prompt: str, seed: int = 42) -> dict:
    """Node: Concept image (hub-local procedural card — no GPU deploy).

    Vision repo (01/01-t2i FLUX) can replace this node later via modal run chain.
    """
    from PIL import Image, ImageDraw, ImageFont
    import hashlib

    h = int(hashlib.sha256(f"{prompt}:{seed}".encode()).hexdigest()[:8], 16)
    # deterministic palette from seed/prompt
    bg = ((h >> 16) & 0x7F) + 40, ((h >> 8) & 0x7F) + 40, (h & 0x7F) + 60
    accent = ((h >> 8) & 0xFF), ((h >> 16) & 0xFF), (h & 0xFF)

    img = Image.new("RGB", (1024, 1024), bg)
    d = ImageDraw.Draw(img)
    # soft vignette circles
    for i in range(8):
        r = 80 + i * 55
        d.ellipse([512 - r, 420 - r, 512 + r, 420 + r], outline=accent, width=3)
    # character silhouette placeholder
    d.ellipse([412, 220, 612, 420], fill=accent)  # head
    d.rounded_rectangle([380, 400, 644, 780], radius=40, fill=tuple(min(255, c + 30) for c in accent))
    d.rectangle([430, 780, 500, 960], fill=(40, 40, 50))
    d.rectangle([524, 780, 594, 960], fill=(40, 40, 50))
    # title banner
    d.rectangle([64, 64, 960, 160], fill=(20, 20, 28))
    text = (prompt[:48] + "…") if len(prompt) > 48 else prompt
    try:
        font = ImageFont.load_default()
    except Exception:
        font = None
    d.text((80, 100), f"GameForge Concept | {text}", fill=(240, 240, 245), font=font)
    d.text((80, 980), f"job={job_id}  seed={seed}  (hub procedural · swap→FLUX 01/01)", fill=(200, 200, 210), font=font)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    rel = _add_artifact(job_id, "outputs/concept.png", buf.getvalue())
    meta = _write_meta(job_id)
    steps = list(meta.get("steps_done") or [])
    if "concept" not in steps:
        steps.append("concept")
    meta = _write_meta(job_id, steps_done=steps)
    vol.commit()
    return {"ok": True, "artifact": rel, "bytes": len(buf.getvalue())}


@app.function(image=image, volumes={"/assets": vol}, timeout=180)
def node_mesh_glb(job_id: str, prompt: str) -> dict:
    """Node: Proxy character mesh → GLB (trimesh). Replace with 01/04 TripoSR later."""
    import numpy as np
    import trimesh

    # simple humanoid proxy from primitives
    head = trimesh.creation.icosphere(subdivisions=2, radius=0.12)
    head.apply_translation([0, 1.65, 0])
    torso = trimesh.creation.cylinder(radius=0.18, height=0.55)
    torso.apply_translation([0, 1.25, 0])
    hips = trimesh.creation.cylinder(radius=0.16, height=0.2)
    hips.apply_translation([0, 0.95, 0])
    leg_l = trimesh.creation.cylinder(radius=0.07, height=0.55)
    leg_l.apply_translation([-0.08, 0.55, 0])
    leg_r = trimesh.creation.cylinder(radius=0.07, height=0.55)
    leg_r.apply_translation([0.08, 0.55, 0])
    arm_l = trimesh.creation.cylinder(radius=0.05, height=0.45)
    arm_l.apply_transform(
        trimesh.transformations.rotation_matrix(math.radians(90), [0, 0, 1])
    )
    arm_l.apply_translation([-0.35, 1.35, 0])
    arm_r = trimesh.creation.cylinder(radius=0.05, height=0.45)
    arm_r.apply_transform(
        trimesh.transformations.rotation_matrix(math.radians(-90), [0, 0, 1])
    )
    arm_r.apply_translation([0.35, 1.35, 0])

    mesh = trimesh.util.concatenate([head, torso, hips, leg_l, leg_r, arm_l, arm_r])
    mesh.visual.vertex_colors = [180, 160, 140, 255]
    # metadata for Godot
    mesh.metadata["gameforge"] = {
        "prompt": prompt,
        "unit": "m",
        "up": "Y",
        "source": "hub_proxy_mesh",
    }

    glb_bytes = mesh.export(file_type="glb")
    if not isinstance(glb_bytes, (bytes, bytearray)):
        # some trimesh versions return scene
        buf = io.BytesIO()
        mesh.export(buf, file_type="glb")
        glb_bytes = buf.getvalue()
    rel = _add_artifact(job_id, "outputs/mesh.glb", bytes(glb_bytes))
    meta = _write_meta(job_id)
    steps = list(meta.get("steps_done") or [])
    if "mesh_glb" not in steps:
        steps.append("mesh_glb")
    _write_meta(job_id, steps_done=steps)
    vol.commit()
    return {"ok": True, "artifact": rel, "bytes": len(glb_bytes), "verts": int(len(mesh.vertices))}


@app.function(image=image, volumes={"/assets": vol}, timeout=180)
def node_pbr_textures(job_id: str, prompt: str, seed: int = 42) -> dict:
    """Node: 4 PBR maps (procedural). Replace with 01/03 later."""
    from PIL import Image, ImageDraw
    import hashlib

    h = int(hashlib.sha256(f"{prompt}:{seed}:pbr".encode()).hexdigest()[:8], 16)
    size = 512
    maps = {}

    # albedo
    base = ((h >> 16) & 0xFF), ((h >> 8) & 0xFF), (h & 0xFF)
    albedo = Image.new("RGB", (size, size), base)
    d = ImageDraw.Draw(albedo)
    for y in range(0, size, 32):
        for x in range(0, size, 32):
            if (x // 32 + y // 32) % 2 == 0:
                d.rectangle([x, y, x + 31, y + 31], fill=tuple(min(255, c + 25) for c in base))
    maps["albedo"] = albedo

    # normal (flat-ish purple)
    normal = Image.new("RGB", (size, size), (128, 128, 255))
    dn = ImageDraw.Draw(normal)
    for i in range(0, size, 64):
        dn.line([(i, 0), (i, size)], fill=(140, 120, 255), width=2)
        dn.line([(0, i), (size, i)], fill=(120, 140, 255), width=2)
    maps["normal"] = normal

    # roughness grayscale
    rough = Image.new("L", (size, size), 160)
    maps["roughness"] = rough.convert("RGB")

    # metallic
    metal = Image.new("L", (size, size), 30)
    maps["metallic"] = metal.convert("RGB")

    written = {}
    for name, im in maps.items():
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        rel = _add_artifact(job_id, f"outputs/textures/{name}.png", buf.getvalue())
        written[name] = rel

    meta = _write_meta(job_id)
    steps = list(meta.get("steps_done") or [])
    if "pbr_textures" not in steps:
        steps.append("pbr_textures")
    _write_meta(job_id, steps_done=steps)
    vol.commit()
    return {"ok": True, "artifacts": written}


@app.function(image=image, volumes={"/assets": vol}, timeout=300)
def node_tts(job_id: str, text: str, voice: str = "zh-CN-YunxiNeural") -> dict:
    """Node: Real neural TTS via edge-tts (CPU, one-shot)."""
    import asyncio
    import edge_tts

    async def _synth() -> bytes:
        communicate = edge_tts.Communicate(text, voice=voice)
        buf = io.BytesIO()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                buf.write(chunk["data"])
        return buf.getvalue()

    data = asyncio.run(_synth())
    if not data:
        raise RuntimeError("edge-tts returned empty audio")
    rel = _add_artifact(job_id, "outputs/audio/vo.mp3", data)
    meta = _write_meta(job_id)
    steps = list(meta.get("steps_done") or [])
    if "tts_vo" not in steps:
        steps.append("tts_vo")
    _write_meta(job_id, steps_done=steps, vo_text=text, vo_voice=voice)
    vol.commit()
    return {"ok": True, "artifact": rel, "bytes": len(data), "text": text}


@app.function(image=image, volumes={"/assets": vol}, timeout=120)
def node_npc_brain(
    job_id: str,
    npc_id: str,
    persona: str,
    player_text: str,
    prompt: str,
) -> dict:
    """Node: Structured NPC actions for Godot (contract-compatible)."""
    # Deterministic, schema-valid brain (swap → Qwen 04/01 with modal run later)
    say = player_text.strip() or f"我是守护「{prompt[:12]}」之人。"
    if len(say) > 40:
        say = say[:39] + "…"
    turn = {
        "npc_id": npc_id,
        "say": say,
        "emotion": "alert" if "危险" in player_text or "敌" in player_text else "neutral",
        "actions": [
            {"type": "look_at", "target": "player"},
            {"type": "say", "text": say},
            {"type": "play_anim", "name": "talk", "oneshot": True},
            {"type": "emote", "emotion": "neutral"},
        ],
        "memory_writes": [
            {"key": "last_player_line", "value": player_text},
            {"key": "concept_prompt", "value": prompt},
        ],
        "quest_updates": [],
        "engine": "hub_rule_brain_v1",
        "persona": persona,
    }
    raw = json.dumps(turn, ensure_ascii=False, indent=2).encode("utf-8")
    rel = _add_artifact(job_id, "outputs/npc/actions.json", raw)
    meta = _write_meta(job_id)
    steps = list(meta.get("steps_done") or [])
    if "npc_brain" not in steps:
        steps.append("npc_brain")
    _write_meta(job_id, steps_done=steps)
    vol.commit()
    return {"ok": True, "artifact": rel, "npc": turn}


@app.function(image=image, volumes={"/assets": vol}, timeout=180)
def node_pack_zip(job_id: str) -> dict:
    """Node: Pack all outputs into one zip for download."""
    root = _job_root(job_id)
    if not root.exists():
        raise FileNotFoundError(job_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in root.rglob("*"):
            if p.is_file():
                zf.write(p, arcname=str(p.relative_to(root)))
    data = buf.getvalue()
    rel = _add_artifact(job_id, "outputs/gameforge_pack.zip", data)
    meta = _write_meta(job_id, status="done")
    steps = list(meta.get("steps_done") or [])
    if "pack_zip" not in steps:
        steps.append("pack_zip")
    meta = _write_meta(job_id, steps_done=steps, status="done")
    vol.commit()
    return {"ok": True, "artifact": rel, "bytes": len(data), "meta": meta}


@app.function(image=image, volumes={"/assets": vol}, timeout=120)
def node_read_bytes(job_id: str, rel: str) -> bytes:
    path = _job_root(job_id) / rel
    if not path.exists():
        raise FileNotFoundError(rel)
    return path.read_bytes()


@app.function(image=image, volumes={"/assets": vol}, timeout=600)
def run_vertical_slice(
    prompt: str,
    npc_id: str = "guard_01",
    persona: str = "谨慎但友善的村庄守卫，中文简短对话",
    line: str | None = None,
    seed: int = 42,
    voice: str = "zh-CN-YunxiNeural",
) -> dict:
    """Full chain in one function (still one-shot containers per node via .local).

    Using .local keeps everything in this container for reliability & speed.
    Nodes remain separately invokable for Comfy-like rewiring later.
    """
    meta = node_create_job.local(prompt, npc_id, persona)
    job_id = meta["job_id"]
    results: dict[str, Any] = {"job_id": job_id, "nodes": {}}

    results["nodes"]["concept"] = node_concept.local(job_id, prompt, seed)
    results["nodes"]["mesh_glb"] = node_mesh_glb.local(job_id, prompt)
    results["nodes"]["pbr_textures"] = node_pbr_textures.local(job_id, prompt, seed)

    vo_text = line or f"旅人，我是{npc_id}。此路通往村庄，望你一路平安。"
    results["nodes"]["tts_vo"] = node_tts.local(job_id, vo_text, voice)
    results["nodes"]["npc_brain"] = node_npc_brain.local(
        job_id, npc_id, persona, vo_text, prompt
    )
    results["nodes"]["pack_zip"] = node_pack_zip.local(job_id)

    final = json.loads((_job_root(job_id) / "meta.json").read_text(encoding="utf-8"))
    results["meta"] = final
    results["status"] = final.get("status")
    vol.commit()
    return results


@app.local_entrypoint()
def main(
    prompt: str = "中式盔甲村庄守卫，游戏角色概念，全身",
    npc_id: str = "guard_01",
    persona: str = "谨慎但友善的村庄守卫，中文简短对话",
    line: str = "",
    seed: int = 42,
    voice: str = "zh-CN-YunxiNeural",
    out_dir: str = "/workspace/modal-gameforge/modal-gameforge-00-hub/out",
):
    """One-shot pipeline entry. Example:
    modal run apps/01-api/app.py --prompt "火焰法师"
    """
    print("=== GameForge Hub pipeline (one-shot, no deploy) ===")
    print(f"prompt={prompt!r} npc_id={npc_id} seed={seed}")
    result = run_vertical_slice.remote(
        prompt=prompt,
        npc_id=npc_id,
        persona=persona,
        line=line or None,
        seed=seed,
        voice=voice,
    )
    job_id = result["job_id"]
    print(json.dumps({k: result[k] for k in ("job_id", "status")}, ensure_ascii=False, indent=2))
    print("nodes:", {k: v.get("ok") for k, v in result.get("nodes", {}).items()})

    # pull pack + key artifacts to local out/
    out = Path(out_dir) / job_id
    out.mkdir(parents=True, exist_ok=True)
    for rel in [
        "meta.json",
        "outputs/concept.png",
        "outputs/mesh.glb",
        "outputs/audio/vo.mp3",
        "outputs/npc/actions.json",
        "outputs/gameforge_pack.zip",
        "outputs/textures/albedo.png",
    ]:
        try:
            data = node_read_bytes.remote(job_id, rel)
            dest = out / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            print(f"  saved {dest} ({len(data)} bytes)")
        except Exception as e:
            print(f"  skip {rel}: {e}")

    summary = {
        "job_id": job_id,
        "status": result.get("status"),
        "local_out": str(out),
        "steps_done": result.get("meta", {}).get("steps_done"),
        "artifacts": result.get("meta", {}).get("artifacts"),
    }
    (out / "RUN_SUMMARY.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("=== DONE ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if result.get("status") != "done":
        raise SystemExit(1)
