"""Headless Blender jobs for mesh cleanup & GLB export.

Modal App: gf-00-03-blender
Requires custom image with Blender — scaffold ships a pure-Python glb packer
fallback using trimesh when Blender binary is not yet baked.
"""
from __future__ import annotations

import io
import json
import tempfile
from pathlib import Path

import modal

APP_NAME = "gf-00-03-blender"
app = modal.App(APP_NAME)
vol = modal.Volume.from_name("gameforge-assets", create_if_missing=True)

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("libgl1", "libglib2.0-0")
    .pip_install("trimesh", "numpy", "pillow", "pygltflib")
)


@app.cls(image=image, volumes={"/assets": vol}, timeout=600, cpu=2, memory=4096)
class BlenderJob:
    @modal.method()
    def mesh_to_glb(self, mesh_bytes: bytes, source_fmt: str = "obj") -> bytes:
        """Convert mesh bytes to glb via trimesh (Blender optional upgrade path)."""
        import trimesh

        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / f"in.{source_fmt}"
            src.write_bytes(mesh_bytes)
            mesh = trimesh.load(src, force="mesh")
            if isinstance(mesh, trimesh.Scene):
                mesh = trimesh.util.concatenate(tuple(mesh.geometry.values()))
            # Y-up, meters convention note in metadata
            out = Path(td) / "out.glb"
            mesh.export(out, file_type="glb")
            return out.read_bytes()

    @modal.method()
    def write_job_glb(self, job_id: str, mesh_bytes: bytes, source_fmt: str = "obj") -> dict:
        glb = self.mesh_to_glb.local(mesh_bytes, source_fmt)
        out = Path("/assets") / "jobs" / job_id / "outputs" / "mesh.glb"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(glb)
        meta_path = Path("/assets") / "jobs" / job_id / "meta.json"
        if meta_path.exists():
            meta = json.loads(meta_path.read_text())
            meta.setdefault("artifacts", {})["outputs/mesh.glb"] = str(out)
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2))
        vol.commit()
        return {"ok": True, "path": str(out), "bytes": len(glb)}


@app.local_entrypoint()
def main():
    print("gf-00-03-blender ready — call BlenderJob.mesh_to_glb / write_job_glb")
