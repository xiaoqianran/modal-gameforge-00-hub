"""Cross-repo asset & NPC contracts for GameForge.

Godot / Blender / all modal-gameforge-* repos MUST follow these shapes.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


# ---------- Asset layout ----------
# jobs/{job_id}/
#   meta.json
#   inputs/
#   outputs/
#     concept.png
#     mesh.glb
#     textures/{albedo,normal,roughness,metallic}.png
#     anim/{clip}.json
#     audio/{vo,sfx,bgm}.wav
#     npc/actions.json


class JobMeta(BaseModel):
    job_id: str
    pipeline: str = "vertical_slice"
    status: Literal["queued", "running", "done", "error"] = "queued"
    steps: list[str] = Field(default_factory=list)
    error: str | None = None
    artifacts: dict[str, str] = Field(default_factory=dict)
    created_at: str | None = None
    updated_at: str | None = None


class TextureSet(BaseModel):
    albedo: str | None = None
    normal: str | None = None
    roughness: str | None = None
    metallic: str | None = None


class MeshArtifact(BaseModel):
    glb: str
    unit: Literal["m"] = "m"
    up_axis: Literal["Y"] = "Y"
    textures: TextureSet = Field(default_factory=TextureSet)


# ---------- Godot NPC actions (whitelist) ----------
ActionType = Literal[
    "say",
    "look_at",
    "move_to",
    "play_anim",
    "set_quest_flag",
    "wait",
    "emote",
]


class NpcAction(BaseModel):
    type: ActionType
    # flexible payload fields
    text: str | None = None
    target: str | None = None
    pos: list[float] | None = None
    speed: float | None = None
    name: str | None = None
    oneshot: bool | None = None
    key: str | None = None
    value: Any | None = None
    seconds: float | None = None
    emotion: str | None = None


class NpcTurn(BaseModel):
    """Single structured brain output for Godot interpreter."""

    npc_id: str
    say: str = ""
    emotion: str = "neutral"
    actions: list[NpcAction] = Field(default_factory=list)
    memory_writes: list[dict[str, Any]] = Field(default_factory=list)
    quest_updates: list[dict[str, Any]] = Field(default_factory=list)


class VerticalSliceRequest(BaseModel):
    prompt: str = Field(..., description="Character / prop concept prompt")
    npc_id: str = "npc_01"
    persona: str = "A friendly village guard"
    line: str | None = Field(
        default=None, description="Optional fixed VO line; else brain generates"
    )
    seed: int | None = 42
    tts_voice: str = "zh-CN-YunxiNeural"


class VerticalSliceResult(BaseModel):
    job_id: str
    concept_url: str | None = None
    mesh_url: str | None = None
    voice_url: str | None = None
    npc: NpcTurn | None = None
    meta: JobMeta
