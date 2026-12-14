# 核心原理与多画风提示词模板

## 1. 为什么不让 AI 直接画「透明背景 PNG」？

绝大多数图像生成模型原生输出的是不透明 RGB 图像。如果你直接要求「透明背景 PNG」：
- 要么模型会在背后画一层**假的灰白棋盘格**；
- 要么用传统抠图工具把主体硬切出来——主体内部依然是**100% 不透明死白底**，水彩边缘还会发灰泛白，贴到牛皮纸、方格纸或木纹上非常生硬。

## 2. 真·墨迹半透明的核心原理（Color-to-Alpha）

透明水彩、水墨、彩铅在白纸上作画时，画面已经忠实呈现了笔触厚薄：
- **单笔淡黄**（颜料薄）：比如 `RGB(252, 245, 210)`，三通道最小值 `210` 说明混着 `82%` 白纸 → 抽走白纸后**不透明度仅 `18%`**（清透）；
- **两笔黄色交叉处**（颜料厚）：比如 `RGB(242, 200, 120)`，三通道最小值降到 `120`，只剩 `47%` 白纸 → 抽走白纸后**不透明度自动变为 `53%`**（厚实）；
- **深棕/墨黑勾线**：比如 `RGB(55, 42, 32)`，最小值 `32`，白纸只占 `12%` → **不透明度达 `88%`**（扎实清晰）；
- **纯白留白纸底**：`RGB(255, 255, 255)`，最小值 `255` → **不透明度 `0%`**（完全透明）。

算法只需两步：
1. **纸底白点校准**：采样四角把微黄/微灰纸底（如 `#FCFBF8`）归一化为纯白 `(1, 1, 1)`。
2. **逐像素反推透明通道与纯颜料色**：
   $$\alpha = 1 - \min(R, G, B), \qquad C_{\text{pigment}} = \frac{C - (1 - \alpha)}{\alpha}$$

> **可选暗部封实（`--opaque-threshold`，默认 `0.0` 关闭）**：默认公式下，深棕色等重墨也会保留约 5%–15% 的自然微透感（贴在木纹、牛皮纸、亚麻布上会隐约透出一点点材质纤维，通常最有手作感）。如果某些场景希望暗部 **100% 完全实心盖住底纹**，可开启 `--opaque-threshold 0.15`（把 `min(R,G,B) <= 0.15` 的暗部平滑映射到 100% 不透明，同时保持浅色水渍柔和过渡且在纯白底上色彩无偏差）。

---

## 3. 通用提示词结构（关键约束）

无论你用哪个 AI 工具（Gemini、ChatGPT、Midjourney、即梦等），只要目标是提取真半透，提示词都建议加上这段纯白底约束：

```text
Standalone isolated illustration on a pure flat solid #FFFFFF white background.
No paper texture, no beige backdrop, no painted background shape, no floor plane,
no cast shadow frame, no border, no text, no watermark, no label.
Center the complete subject with generous ~12% white breathing margin on all sides;
do not crop any edge of the motif.
```

> 关键点：不要在提示词里要求「水彩纸纹理背景」，否则背景充满颗粒噪点会影响干净提取。**纸纹和材质肌理应该由最终承载插画的真实表面提供**，插画本身只保留颜料笔触与边缘颗粒。

---

## 4. 多画风风格片段模板（可自由替换）

把任意一段风格描述拼在上面的纯白底约束之后，再接上具体主体描述即可：

### A. 钢笔淡彩 / 透明水彩（柔和日常风）
```text
Hand-painted delicate ink-and-watercolor illustration with fine warm-sepia pen
outlines and translucent layered watercolor washes. Softly muted natural pigments,
visible gentle brush grain, airy edges, light watercolor pooling, minimal clean
silhouette.
```

### B. 传统写意水墨 / 淡彩国画
```text
Traditional East Asian sumi-e ink wash painting with delicate light mineral-color
accents. Expressive wet-on-wet ink diffusion, dry-brush flying-white (feibai)
strokes, varying ink density from deep charcoal to misty pale gray, poetic minimal
composition.
```

### C. 柔和彩铅手绘（绘本风）
```text
Soft hand-drawn colored pencil illustration with delicate grainy pencil strokes,
light cross-hatching, airy translucent color layering, gentle warm palette, clean
isolated object with natural breathing whitespace.
```

### D. 建筑速写 / 钢笔马克笔淡彩
```text
Loose architectural urban sketch using crisp fine-liner ink strokes paired with
transparent alcohol marker washes. Expressive hand-drawn line weight variation,
light pastel marker shading with soft feathered edges.
```

### E. 复古植物科学手绘（细笔水彩）
```text
Vintage botanical watercolor and fine-nib ink illustration. Delicate stippling and
crisp organic contours, translucent botanical washes in muted olive, ochre, and
dusty rose, clean specimen composition on pure white.
```
