---
name: translucent-ink-illustrations
description: >-
  Generate or batch-generate true semi-transparent ink, watercolor, ink-wash, or
  colored-pencil illustrations with variable brushstroke opacity that naturally adapt
  to any colored or textured background (paper, kraft, wood, linen, grid, ceramic, photos).
  Works with or without an API key: use local Color-to-Alpha conversion for existing
  white-background art or small sets (under 20 images), and use the resumable Google
  Gemini API batch script for large sets (20+ images).
---

# 真实墨迹半透插画生成 Skill

本 Skill 用于**生成具备真实笔触浓度变化（非统一不透明度、非死白抠图）的半透明 PNG 插画**。核心分为两步：

1. **纯净白底出图**：用任意生图工具（AI 助手自带生图、ChatGPT、Midjourney、或大批量时的 Google Gemini API）在纯白底（`#FFFFFF`）上生成指定画风的独立主体插画。
2. **纸底反推真透明通道（Color-to-Alpha）**：通过本地 Python 脚本 [scripts/extract_ink_alpha.py](./scripts/extract_ink_alpha.py) 从纯白纸底逐像素反推真实颜料浓度与 Alpha 通道——单笔浅处通透、交叉叠色处厚实、留白纸底完全透明，贴在任意材质表面都能自然融合，无需调整混合模式。

本方案**不挑生图模型**，也适用于**任意手绘/颜料类画风**（水彩、水墨、彩铅、钢笔淡彩、马克笔、素描等）。

---

## 第一步：开工前向用户确认（按实际情况分流，不要上来就要 API Key）

在开始生成前，先简明询问以下信息，并根据用户的实际数量自动选择最轻量的路线：

1. **这次是「已有白底图转半透」，还是「需要新生成」？如果新生成，大概需要多少张？**
   - **路线 A｜已有纯白底图**：**不需要 API Key**，直接用 `scripts/extract_ink_alpha.py` 批量转成真半透明 PNG。
   - **路线 B｜少量生成（约 20 张以下）**：**默认不需要 API Key**！直接用当前 AI 助手自带的生图工具（或用户手头常用的 ChatGPT / Midjourney / 即梦等）按 [references/algorithm-and-prompts.md](./references/algorithm-and-prompts.md) 的纯白底提示词出图，再用 `scripts/extract_ink_alpha.py` 转成真半透 PNG。
   - **路线 C｜大批量生成（20 张以上，例如几十到几百张）**：此时再提醒用户——对话式或内置生图连续出几十张容易遇到**断流、超时或限流**，建议配置 Google Gemini 官方 API Key（`GEMINI_API_KEY`），走 `scripts/generate_batch.py` 配合断点续传与分批冷却稳定跑完。
2. **是否提供风格参考图（完全可选）**
   - 明确询问用户：**是否提供 1–3 张风格参考图**来锁定笔触、线条与颗粒感？**可以提供，也可以完全不提供。**
   - 若用户不提供参考图：建议先仅用文字提示词生成 1–2 张样图确认画风；满意后，再拿这 1–2 张自产样图作为后续批次的风格参考锚点，整套画风即可高度统一。
3. **画风与主题清单**
   - 目标画风（水彩、水墨、彩铅、钢笔淡彩等）与需要生成的主题清单（可参考 [examples/subjects.example.json](./examples/subjects.example.json)）。
4. **暗部封实偏好（默认不开启，向用户说明即可）**
   - 默认模式（`--opaque-threshold 0`，即**不开启暗部封实**）：哪怕深棕色、重墨勾线也会保留一点点自然微透感（约 5%–15%），贴在牛皮纸、原木、亚麻布上会微微透出材质纹理，通常最有真实手绘质感。
   - 若用户希望深棕色/深黑勾线等浓重暗部**100% 完全不透明、彻底盖住底纹/格线**，可向用户说明支持开启可选的「暗部封实参数」（如 `--opaque-threshold 0.15`），而且保留白底原图后随时可以重跑参数微调，无需重新生图。

---

## 第二步：执行流程

先确认本地已安装 `Pillow`（仅需 Python 3.9+ 和 Pillow，零其他重依赖）：

```bash
python3 -c "from PIL import Image; print('Pillow OK')"
# 若未安装：pip3 install pillow
```

### 路线 A / B：免 API Key（已有白底图 或 20 张以下少量生成）

1. **生成纯净白底图**（如需要新生成）：
   - 按 [references/algorithm-and-prompts.md](./references/algorithm-and-prompts.md) 组装提示词（务必强调纯白 `#FFFFFF` 无纹理背景、无投影底板、无边框文字、四周留白约 12%）。
   - 如果用户提供了风格参考图，将参考图传入当前生图工具并说明「仅参考笔触与质感，不要照搬参考图内容」。
   - 先出 1–2 张样图让用户确认画风，再继续生成剩余几张，统一保存到 `raw/` 目录。
2. **本地提取真半透明 PNG**：
   ```bash
   # 默认模式（不开启暗部封实，保留真实水彩自然微透感）
   python3 scripts/extract_ink_alpha.py ./raw ./png --size 1024 --padding 0.11 --preview-dir ./preview

   # 如用户明确希望浓重深色/勾线 100% 完全不透明，可追加暗部封实参数（例如 0.15）：
   python3 scripts/extract_ink_alpha.py ./raw ./png --size 1024 --padding 0.11 --opaque-threshold 0.15
   ```
3. 查看 `preview/` 中的 4 材质质检条（透明棋盘格、方格纸、牛皮纸、鼠尾草纸），向用户确认半透效果是否满意。

### 路线 C：20 张以上大批量稳定生成（Google Gemini 官方 API）

1. 引导用户到 [Google AI Studio](https://aistudio.google.com/apikey) 获取 API Key，并通过环境变量注入（**绝不把 Key 写进代码或配置文件**）：
   ```bash
   export GEMINI_API_KEY="你的_Google_API_Key"
   ```
2. 准备主题清单 JSON（参考 [examples/subjects.example.json](./examples/subjects.example.json)），先用 `--limit 3` 试跑 3 张确认风格与透明度：
   ```bash
   python3 scripts/generate_batch.py \
     --manifest subjects.json \
     --output-dir ./output \
     --style-prompt "你的画风提示词" \
     --limit 3 \
     --preview-sheet
   # 可选：如用户提供风格参考图，追加 1–3 个 --ref <路径>
   # 可选：如需开启暗部封实，追加 --opaque-threshold 0.15（默认 0.0 关闭）
   ```
3. 确认小样满意后，去掉 `--limit` 跑全量：
   - 脚本内置**防断流机制**：默认开启断点续传（已完成文件自动跳过）、每张间隔 `--delay 2.5` 秒、每 20 张自动冷却 15 秒（`--batch-size 20 --batch-cooldown 15`），遇到 HTTP 429/5xx 或网络断流自动指数退避重试，并写入 `progress.jsonl`。
   - 万一中途中断，**直接重新运行完全相同的命令即可从断点续跑**，不会重复消耗额度。
4. 保留 `output/raw/` 白底原图：后续若想微调浓淡（`--alpha-gamma`）或开关暗部封实（`--opaque-threshold`），直接对 `output/raw/` 重跑 `extract_ink_alpha.py` 即可，几秒完成且零 API 成本。

---

## 延伸参考文档

- 核心原理（含单笔淡色 vs 交叉叠色数学解释）与多画风提示词模板：[references/algorithm-and-prompts.md](./references/algorithm-and-prompts.md)
- 避坑指南：断流防护、Google API Key 配置、零参考图锚点法与算法适用边界：[references/pitfalls-and-tips.md](./references/pitfalls-and-tips.md)
- 批量主题清单示例：[examples/subjects.example.json](./examples/subjects.example.json)
