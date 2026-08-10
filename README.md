# modal-gameforge-00-hub

AI × Blender × Godot **编排层**。统一 job、资产目录约定、跨仓调用入口。

## 仓内模块

| 序号 | 模块 | 职责 |
|------|------|------|
| 01 | `01-api` | Job API / 流水线编排 |
| 02 | `02-contracts` | 资产路径与 NPC JSON 契约 |
| 03 | `03-blender` | Headless Blender 批处理（清理/导出 glb） |

## 四仓协作

```
01-vision  ──┐
02-anim    ──┤
03-audio   ──┼──→ 00-hub 登记/打包 ──→ Godot
04-npc     ──┘
```

## 垂直切片（MVP）

```text
01/01 t2i → 01/04 i2m → 01/03 pbr → 03/01 tts → 04/01 brain → Godot
```

## Deploy

```bash
# 需要 Modal CLI + 已 modal token set
cd apps/01-api && modal deploy app.py
cd ../03-blender && modal deploy app.py
```

## Secrets（建议）

- `huggingface-secret`：`HF_TOKEN`
- 各业务仓若单独鉴权，在 hub 配置 endpoint URL
