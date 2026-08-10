# modal-gameforge-00-hub

AI × Blender × Godot **编排层** —— **ComfyUI 式一次性流水线**。

> **不要 `modal deploy`。**  
> 一律 `modal run`：跑完容器销毁，不占常驻 GPU。

## 流水线节点（本仓内串联）

```text
create_job
  → concept (PNG)
  → mesh_glb (GLB 代理人体)
  → pbr_textures (albedo/normal/roughness/metallic)
  → tts_vo (Edge-TTS 真语音)
  → npc_brain (Godot 可执行 JSON)
  → pack_zip
```

与业务仓对接时（同样是 **modal run 链式**，不是 deploy 互调）：

```text
01-vision / 01-t2i   可替换 concept
01-vision / 04-i2m   可替换 mesh
03-audio  / 01-tts   可替换 vo
04-npc    / 01-brain 可替换 actions
```

## 一键跑通

```bash
# 在本仓库根目录
pip install modal
modal token set --token-id ... --token-secret ...   # 仅首次

modal run apps/01-api/app.py --prompt "中式盔甲村庄守卫，游戏角色概念，全身"
```

产物默认写到：

```text
out/<job_id>/
  meta.json
  outputs/concept.png
  outputs/mesh.glb
  outputs/textures/*.png
  outputs/audio/vo.mp3
  outputs/npc/actions.json
  outputs/gameforge_pack.zip
  RUN_SUMMARY.json
```

## 仓内模块

| 序号 | 路径 | 说明 |
|------|------|------|
| 01 | `apps/01-api` | **主 pipeline**（`modal run`） |
| 02 | `apps/02-contracts` | 资产路径 / NPC JSON 契约 |
| 03 | `apps/03-blender` | 可选 mesh→glb 工具（one-shot） |

## 共享 Volume

- `gameforge-assets`：`jobs/<job_id>/...`

## 明确不做的事

- ❌ `modal deploy` 常驻服务  
- ❌ `keep_warm` / `min_containers`  
- ❌ 为了「有个 URL」挂着 GPU

## Docs site

GitHub Pages（Actions 部署）: https://xiaoqianran.github.io/modal-gameforge-00-hub/
