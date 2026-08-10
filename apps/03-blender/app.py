"""03-blender — one-shot mesh utilities (modal run only).

  modal run apps/03-blender/app.py
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import modal

APP_NAME = "gf-00-03-blender-run"
app = modal.App(APP_NAME)
vol = modal.Volume.from_name("gameforge-assets", create_if_missing=True)

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("libgl1", "libglib2.0-0")
    .pip_install("trimesh", "numpy")
)


@app.function(image=image, volumes={"/assets": vol}, timeout=300)
def mesh_to_glb(mesh_bytes: bytes, source_fmt: str = "obj") -> bytes:
    import trimesh

    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / f"in.{source_fmt}"
        src.write_bytes(mesh_bytes)
        mesh = trimesh.load(src, force="mesh")
        if isinstance(mesh, trimesh.Scene):
            mesh = trimesh.util.concatenate(tuple(mesh.geometry.values()))
        out = Path(td) / "out.glb"
        mesh.export(out, file_type="glb")
        return out.read_bytes()


@app.local_entrypoint()
def main():
    import trimesh

    m = trimesh.creation.icosphere()
    glb = mesh_to_glb.remote(m.export(file_type="obj").encode() if isinstance(m.export(file_type="obj"), str) else m.export(file_type="obj"), "obj")
    # simpler:
    data = m.export(file_type="glb")
    print("local glb bytes", len(data))
    print("blender-run utility OK (use hub pipeline for full chain)")
