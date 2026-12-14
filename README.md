# 真实墨迹半透插画 · 生成与批处理 Skill

一套通用、轻量的 **「真·半透明墨迹/水彩插画」**生成方案与 Agent Skill。

它生成的透明 PNG 不是死白底抠图，也不是整体调低透明度——而是**逐像素按笔触浓淡呈现真实透明变化**：单笔浅处通透、交叉叠色处厚实、留白纸底完全透明，直接贴在牛皮纸、方格手账纸、木纹、亚麻布、粗陶或彩纸上，不用调软件混合模式就能像直接画上去一样自然融合。

- **不挑生图模型**：核心转半透是本地纯数学脚本，**ChatGPT、Midjourney、即梦、Gemini、SD 或手绘扫描的白底图全部通用**。
- **不强制上来就配 API Key**：少量试做（20 张以下）或已有白底图，**零 API Key 即可直接用**；只有一次批量跑几十到几百张怕断流时，才建议配 Google Gemini API Key 走批处理脚本。
- **支持任意手绘/颜料风格**：水彩、水墨、彩铅、钢笔淡彩、马克笔、素描均可，不含任何参考图与业务耦合。

---

## 目录说明

```text
translucent-ink-illustrations/
├── SKILL.md                           # Agent Skill 主指令（供 AI 助手自动加载）
├── README.md                          # 本说明文档
├── scripts/
│   ├── extract_ink_alpha.py           # 核心转换脚本：纯白底图 → 真笔触半透 PNG（无需 API Key）
│   └── generate_batch.py              # 大批量生图脚本：Google Gemini API（断点续传、防断流重试）
├── references/
│   ├── algorithm-and-prompts.md       # 核心原理（含叠色变浓解释）+ 多画风提示词模板
│   └── pitfalls-and-tips.md           # 避坑指南：断流应对、API Key 说明、暗部封实与算法边界
└── examples/
    └── subjects.example.json          # 通用主题清单示例
```

---

## 用法一：装进 AI 助手作为 Skill 使用（推荐）

直接克隆到对应 AI 助手的 Skills 目录（不熟悉命令行的读者也可以点页面右上角 **Code → Download ZIP** 下载解压后放进去）：

```bash
# Antigravity / 通用标准（全局生效）
git clone https://github.com/alexyu1991/translucent-ink-illustrations.git ~/.agents/skills/translucent-ink-illustrations

# Claude Code（全局生效）
git clone https://github.com/alexyu1991/translucent-ink-illustrations.git ~/.claude/skills/translucent-ink-illustrations
```

或手动把整个 `translucent-ink-illustrations` 文件夹放进对应目录：

- **Antigravity / 通用规范**：项目下 `.agents/skills/translucent-ink-illustrations/` 或全局 `~/.gemini/config/skills/`
- **Claude Code**：`.claude/skills/translucent-ink-illustrations/` 或 `~/.claude/skills/`
- **Cursor / Codex**：对应项目的 skills 目录

然后直接对 AI 说：
> 「用 translucent-ink-illustrations 这个 skill，帮我做几张淡彩水彩风格的半透明插画。」

AI 会先按你的实际情况确认：**需要多少张（20 张以下免 API Key；大批量再引导配 Google API Key）**、**是否提供风格参考图（完全可选）**、想要的画风，以及是否需要开启暗部封实。

---

## 用法二：直接命令行运行脚本

仅需 Python 3.9+ 和 `Pillow`（无其他第三方依赖）：

```bash
pip3 install pillow
```

### 场景 1（免 API Key）：把任意纯白底插画转成「真半透 PNG」

不管图片是用 ChatGPT、Midjourney、即梦还是自己画的，只要背景是干净纯白，直接运行：

```bash
# 单张转换（默认不开启暗部封实，保留真实水彩自然微透感）
python3 scripts/extract_ink_alpha.py raw.png translucent.png

# 批量转换整个文件夹 + 输出 4 材质质检预览条
python3 scripts/extract_ink_alpha.py ./raw_folder ./png_folder --size 1024 --padding 0.11 --preview-dir ./preview

# 可选：如果希望深棕色/深黑勾线等暗部 100% 完全不透明，追加 --opaque-threshold（默认 0.0 关闭）
python3 scripts/extract_ink_alpha.py ./raw_folder ./png_folder --opaque-threshold 0.15
```

> 提示：如果你只用 **ChatGPT 网页版**、不想在本地装 Python，也可以先把纯白底图生成出来，再把 `scripts/extract_ink_alpha.py` 发给 ChatGPT，让它直接运行并吐出透明 PNG。

### 场景 2（20 张以上大批量）：用 Google Gemini API 防断流批量生成

连续生成几十到几百张图时，对话框/内置工具容易在几十张左右断流，建议用 Google Gemini 官方 API + 批处理脚本：

```bash
# 1. 到 https://aistudio.google.com/apikey 获取 Key 并注入环境变量
export GEMINI_API_KEY="你的_Google_API_Key"

# 2. 先试跑 3 张确认画风（可不传 --ref，也可传 1–3 张风格参考图）
python3 scripts/generate_batch.py \
  --manifest examples/subjects.example.json \
  --output-dir ./my_illustrations \
  --limit 3 \
  --preview-sheet

# 3. 确认满意后去掉 --limit 全量跑完（中途断网直接重跑同命令即可断点续传）
python3 scripts/generate_batch.py \
  --manifest examples/subjects.example.json \
  --output-dir ./my_illustrations
```
