# Paper Web Review — 离线交互式论文审阅与批注工作台

[English](./README.md) | **简体中文**

一个零服务器、100% 离线、单文件便携的学术论文 HTML5 审阅工作台生成器。支持将 **Markdown**、**LaTeX**、**Word (`.docx`)** 或 **Paper IR JSON** 格式的学术论文（单语或中英双语）一键编译为可直接在浏览器中阅读、对照、修改、分类批注并回流给 AI 修订的交互式网页。

---

## 核心功能亮点

- **多源格式即插即用**：
  - **Markdown (`.md`)**：自动识别单语（中/英），或成对传入 `--input paper_en.md --zh paper_zh.md` 生成中英对照版。
  - **LaTeX (`.tex` / `sections/`)**：支持单文件或模块化章节目录 + `.bib` 参考文献 + `key_numbers.tex` 宏替换 + `zh_translation.json` 中文对照。
  - **Word (`.docx`)**：支持单语或中英双语导入，自动解析三线表、提取内嵌图片、**转换原生 OMML 公式**（支持分式/上下标/根式/积分求和/矩阵、粗体与黑板粗体 `\mathbf`/`\boldsymbol`/`\mathbb`/`\mathcal`、Unicode 数学字母 `𝑥`/`𝛽`/`ℝ`/`⊤`、自动合并拆分正体 `\mathrm` 并安全转义 `%`/`_`/`$`）、**识别既有修订痕迹**（`<w:ins>`/`<w:del>`/`<w:moveFrom>`/`<w:moveTo>`、嵌套修订去重、公式与表格修订，支持 `--docx-revisions track|accept|reject`）以及**导入 Word 既有批注**（覆盖正文、关键词、跨段与**表格单元格批注**，保留 `Word · 作者`、线程回复、已解决状态及批注内 OMML 公式）。
  - **旧版 HTML 无损升级**：传入旧版审阅 `.html` 即可无损套用新版主题与批注交互，完整保留正文、公式与 Base64 插图。
- **内置版本管理（`Marked` + `Clean` 双输出 + 增量历史链 + 本地快照）**：
  - 每次修订传入 `--baseline <上一版_Clean.html>` 默认**同时生成两个文件**：带修订对比的 **Marked 版**（核验本轮改动）和零痕迹、独立 `storageKey` 的 **Clean 版**（作为下一轮阅读、批注与修订的基准）。
  - 侧栏 **Version / 版本管理** 卡片支持一键下拉切换**任意历史版本**作为对比基准（例如在 v3 中自由切换看 `v3 vs v2` 或 `v3 vs v1`），并支持随时**保存/恢复本地审阅快照**。
- **单文件便携分享与隐私安全护栏**：
  - 默认将本地插图（PNG/JPG/SVG/WEBP）编码为 Base64 内嵌进单个 `.html` 文件，微信/邮件发送给合作者不丢图（可加 `--no-embed-images` 切换外链）。
  - 导出 HTML 的 `sourceInfo` **仅保留纯文件名**，不泄露本机目录路径与系统用户名；内置只读 `data/raw/` 防覆盖护栏与 DOM XSS 清洗器（导入外部 `.json` 备份时自动过滤 `<script>` / `on*=` / `javascript:`）。
- **原生离线公式渲染（正文、修订对比与行内编辑全覆盖）**：
  - 检测到系统装有 `pandoc` 时自动批量将 LaTeX 数学公式编译为浏览器原生离线 MathML（无 CDN 依赖；未安装 Pandoc 时自动安全降级）。
  - 修订对比与行内编辑均按原子公式分词，优先复用正文/基线缓存中的原生 MathML，新键入公式则走离线轻量 LaTeX→HTML 格式化器，避免显示裸 `$...$` 源码。
- **多模式与护眼阅读**：
  - 双语支持 **双栏对照 / 逐段对照 / 仅英文 / 仅中文** 4 种视图；单语自动采用整洁 A4 单栏排版。
  - 侧栏一键切换 **☀ 明亮 / 📜 护眼米黄 / 🌙 暗色** 三套主题；点击打印或导出 PDF 时自动恢复纯白纸面。
- **闭环「批注 → AI 修改」工作流**：
  - 开启**修改与批注模式**后，双击任意段落即可直接编辑（**点击行内公式可展开为 `$...$` 源码直接修改**，保留纯分段/换行修改，切换操作或关闭页面前拦截未保存草稿），支持词/字级 **Track Changes 修订对比**。
  - **跨版本自动修订对比（`--baseline`）**：AI 修订并生成新版网页时传入 `--baseline <上一版.html>`，网页自动将“相对上一版的版本变更”与“本轮新修改/新批注”分层管理——打开 **显示修订对比** 即可一眼查看所有改动，支持单段 **`↶ 还原为上一版`**，且 **`✨ 一键复制给 AI 修订`** 仅导出本轮新增意见，不会重复发送旧修订。
  - 划选任意句子或点击段落按钮即可添加带分类标签的批注：**语言润色 / 逻辑质疑 / 数据核对 / 格式调整 / 其他**。
  - 右侧可折叠**审阅面板**支持按标签/待处理状态筛选、点击跳转并高亮定位；所有修改自动存入浏览器 `localStorage`（若多个本地 `file://` 版本共享的存储空间达到上限，页面会弹出红色告警并保留内存中的修改，提醒立即导出 `.json` 备份）。
  - 点击 **`✨ 一键复制给 AI 修订`** 即可把全部直接修改与待处理批注（附带段落 ID `bid` 与引文片段）复制到剪贴板，粘贴给任意 AI 编程助手即可逐条精准回写源稿。
  - 同时支持导出/导入 `.md` 报告与 `.json` 备份，并配套 `sync_review_notes.py` 解析为结构化修订清单。

---

## 目录结构

```text
paper-web-review/
├── SKILL.md                     # 跨 Agent 标准技能规范（Antigravity / Codex / Claude Code 通用）
├── README.md                    # 英文说明文档
├── README_ZH.md                 # 中文说明文档（本文件）
├── requirements.txt             # 依赖说明（核心功能仅需 Python 3.10+ 标准库）
├── scripts/
│   ├── build_review_page.py     # 命令行入口：论文源文件 -> 离线审阅 HTML5
│   └── sync_review_notes.py     # 命令行入口：Revisions_Backup.json -> AI 修订任务清单
├── src/
│   ├── config.py                # 批注标签体系与只读数据防覆盖护栏
│   ├── schema.py                # 统一论文中间表示（PaperDocument IR）
│   ├── math_renderer.py         # Pandoc 离线 MathML 渲染器（带安全降级）
│   ├── versioning.py            # 多版本增量历史链与跨版本修订对比引擎
│   ├── html_builder.py          # HTML5 模板装配、Base64 嵌图与旧版 HTML 无损升级
│   ├── review_sync.py           # v1/v2 审阅备份 JSON 解析器
│   └── adapters/
│       ├── markdown_adapter.py  # Markdown 单语/双语适配器
│       ├── latex_adapter.py     # LaTeX + BibTeX + 宏 + 中文 JSON 适配器
│       ├── docx_adapter.py      # Word (.docx) 单语/双语适配器（含 OMML/修订/批注）
│       ├── docx_xml_utils.py    # OOXML 修订痕迹、comments.xml 批注与公式提取器
│       ├── omml_converter.py    # 纯递归 OMML -> LaTeX 数学公式转换器
│       └── json_adapter.py      # Paper IR JSON 适配器
├── templates/
│   ├── shell.html               # HTML5 主框架
│   ├── paper_review.css         # 明亮/护眼/暗色主题、双栏排版与打印样式
│   └── paper_review.js          # 在线编辑、LCS Diff、分类批注、一键复制给 AI
├── examples/
│   ├── dummy_paper_en.md        # 通用合成示例论文（英文）
│   ├── dummy_paper_zh.md        # 通用合成示例论文（中文）
│   └── dummy_fig.svg            # 示例矢量插图
└── tests/
    └── test_paper_web_review.py # 端到端自动化单元测试
```

---

## 环境依赖

- **必需**：Python `3.10+`（Markdown / LaTeX / JSON / 旧版 HTML 升级全部仅依赖 Python 标准库，零外部包即可运行）。
- **推荐（可选）**：[Pandoc](https://pandoc.org/)（用于将 `$...$` / `$$...$$` 编译为离线原生 MathML 公式）。
- **按需（可选）**：`pip install python-docx`（仅在需要导入 `.docx` Word 论文时安装）。

---

## 安装与跨 Agent 使用

本项目完全遵循开放的 **Agent Skills** 规范，可在 **Antigravity、Codex、Claude Code、Cursor** 等支持 `SKILL.md` 的 AI 助手中直接使用：

### 方式 1：使用 `skills` CLI 一键安装
```bash
npx skills add MarineSed/paper-web-review
```

### 方式 2：手动 `git clone` 到对应 Agent 的技能目录
```bash
# Antigravity
git clone https://github.com/MarineSed/paper-web-review.git ~/.gemini/config/skills/paper-web-review

# Codex
git clone https://github.com/MarineSed/paper-web-review.git ~/.codex/skills/paper-web-review

# Claude Code
git clone https://github.com/MarineSed/paper-web-review.git ~/.claude/skills/paper-web-review

# 或放进单篇论文仓库的项目级目录，与合作者共享
git clone https://github.com/MarineSed/paper-web-review.git .agents/skills/paper-web-review
```

安装后在任意论文项目中直接对 AI 说：
- *“把这篇论文生成中英对照审阅网页，方便我批注修改。”*
- *“用 `paper-web-review` 把这份 `.docx` 转成离线审阅网页。”*
- *“根据我复制的批注 / 导出的 `Revisions_Backup.json` 修改原稿并重新生成网页。”*

---

## 命令行快速上手

### 1. 生成可双击打开预览的示例网页（中英双语）
```bash
python scripts/build_review_page.py \
  --input examples/dummy_paper_en.md \
  --zh examples/dummy_paper_zh.md \
  --out examples/demo_bilingual_preview.html
```
运行后直接在文件管理器中双击打开 `examples/demo_bilingual_preview.html` 即可在浏览器中体验全部功能（无需启动服务器；`examples/*_preview.html` 已被 `.gitignore` 忽略，不会污染 Git 仓库）。

### 2. 单语 Markdown 与跨版本双输出（`Marked` + `Clean`）
```bash
python scripts/build_review_page.py \
  --input draft_v2.md \
  --baseline outputs/draft_v1_Clean.html \
  --version-label "v2 (一修)" \
  --storage-key draft_v2 \
  --out outputs/draft_v2_Marked.html
```
> 传入 `--baseline` 时默认**同时生成两个文件**：带修订对比与批注的 **Marked 版**（`draft_v2_Marked.html`）以及接受全部修改、无痕迹且独立 `localStorage` 键的 **Clean 版**（`draft_v2_Clean.html`，可用 `--clean-out` 自定义路径或 `--no-clean` 关闭）。**下次阅读、批注与修订时，请始终以 Clean 版作为基准。** 修订对比与行内编辑均内置原生 MathML 公式复用渲染与轻量离线 LaTeX→HTML 回退，不再显示原始 `$...$` 源码。

### 3. 模块化 LaTeX 论文（支持 BibTeX、数值宏与中英对照 JSON）
```bash
python scripts/build_review_page.py \
  --input manuscript/sections \
  --bib manuscript/references.bib \
  --macros manuscript/data_contract/key_numbers.tex \
  --zh-json manuscript/data_contract/zh_translation.json \
  --assets manuscript \
  --out outputs/manuscript_review.html
```

### 4. Word (`.docx`) 论文（单语或中英双语）
```bash
# 单语 Word
python scripts/build_review_page.py --input draft.docx --out outputs/draft_review.html

# 双语 Word
python scripts/build_review_page.py \
  --input manuscript_en.docx \
  --zh manuscript_zh.docx \
  --out outputs/bilingual_docx_review.html
```

### 5. 将网页导出的 JSON 备份转为 AI 修订清单
```bash
python scripts/sync_review_notes.py \
  --input Revisions_Backup.json \
  --out outputs/revision_tasks.md
```

---

## 网页端批注操作指南

1. **切换阅读视图与护眼主题**：在左侧栏按需切换双栏/逐段/单语视图，以及明亮/护眼/暗色主题。
2. **开启审阅模式**：点击左侧橙色按钮 **「开启修改与批注模式」**。
3. **直接修改段落**：双击任意段落（或点击悬浮的 `✎ 修改`），点击公式可展开编辑 `$...$`，修改后按 `Ctrl + Enter` 保存；打开 **「显示修订对比」** 可查看红删绿增的词/字级 Diff。
4. **划词分类批注**：用鼠标拖选任意句子，点击弹出的 `+ 对选中文本添加批注`，选择标签（如 `逻辑质疑` / `语言润色`）并提交。
5. **一键回流给 AI**：审阅完毕后，点击 **`✨ 一键复制给 AI 修订`** 粘贴到 AI 对话框，或点击 **「导出备份 (.json)」** 归档留存。

---

## 运行自动化测试

```bash
python -m unittest discover -s tests -v
```
> **说明**：单元测试（共 19 项自动化用例，覆盖全部输入适配器、OMML + Pandoc 往返、Word 嵌套修订与表格批注、`Marked` + `Clean` 双输出、行内编辑保存与公式编辑防护、去路径隐私脱敏与只读防覆盖护栏）产物写在系统临时目录中并在结束后自动清理，不会残留文件。如果想生成可双击查看的演示网页，请运行上方 **命令行快速上手 第 1 步**。
