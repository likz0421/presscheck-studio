# PressCheck Studio

印前制作检查 + 位图转矢量的本地工具。首版把「出血线检查」后面的常用交付前检查一并补齐，并提供一个可参数化的位图转 SVG 引擎。所有处理都在本机完成，文件不会上传到云端。

> 状态：可运行的 MVP。17 项自动化测试通过；API 已用真实 PDF/PNG 样本联调。不是 PDF/X 认证工具，也不能替代印厂 RIP 与打样。

## 功能

### A. 印前检查（PDF）

| 检查项 | 说明 | 默认阈值 |
| --- | --- | --- |
| 出血线 | 读取 `BleedBox` 与 `TrimBox`，计算四边实际出血 | ≥ 3mm |
| 页面框层级 | 检查 `TrimBox ⊂ BleedBox ⊂ MediaBox`，并提示缺失的 `TrimBox` | 0.5pt 容差 |
| PDF/X 输出意图 | 检查 `/OutputIntents` 中是否含 `GTS_PDFX` | 要求存在 |
| 字体嵌入 | 检查 `FontFile/FontFile2/FontFile3`，标记 Type3 字体 | 要求嵌入 |
| 图片有效分辨率 | 按图片放置尺寸反算真实 DPI，而不是只看源图像素 | ≥ 300 DPI |
| 色彩模式 | 标记 RGB 图像与 RGB 绘制指令 | 警告 |
| 注释与交互元素 | 检查链接、批注、表单等残留 | 警告 |
| 页面尺寸一致性 | 比较多页 PDF 的 `MediaBox` 尺寸 | 警告 |
| 安全边距 | 检查文字、小图形是否侵入裁切线内的安全区 | 3mm |
| 小字号 | 检查文本字号下限 | ≥ 6pt |
| 细线宽 | 检查矢量线宽下限 | ≥ 0.25pt |
| 专色 | 检测 `Separation` / `DeviceN` 色彩空间 | 警告 |
| 叠印 | 检测 `/Overprint true` 与内容流叠印指令 | 警告 |
| 总墨量与黑场 | 解析显式 CMYK 填色，检查总墨量上限与高黑场 | ≤ 300% |

> 总墨量与黑场检查只解析内容流中的显式 CMYK 绘制指令，不统计图像像素，属于启发式提示。

报告示例字段：`summary.passed / score / errors / warnings / infos`，每项检查含 `id/title/status/severity/page/message/details/fix`。

### B. 位图转矢量（SVG）

- 默认引擎 **VTracer**（Rust + Python binding，MIT / Apache-2.0）。
- 预设：`color`、`bw`、`poster`、`photo`。
- 可调：曲线模式、杂点过滤、颜色精度、层合并阈值、拐角阈值、路径精度、透明底色、最大边长。
- 自动把透明像素合成到指定底色，避免透明区域被误判为黑色。
- 输出标准 SVG，可在 Illustrator、Inkscape、浏览器中打开和二次编辑。
- 同时提供 JSON 响应与 `/api/vectorize/file` 文件下载接口。

> 适合 Logo、图标、线条稿、扁平插画；连续色调照片建议保留高分辨率位图，不建议强行矢量化。

## 快速开始

需要 Python 3.10+。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt

uvicorn app.main:app --reload
```

打开 <http://127.0.0.1:8000>。

重新生成演示文件：

```bash
python examples/generate_samples.py
```

运行测试：

```bash
pytest -q
```

## Windows 桌面版

不想装 Python 或配置环境时，直接下载 [GitHub Releases](https://github.com/likz0421/presscheck-studio/releases) 中的 `PressCheckStudio_win_x64_portable.zip`：

1. 解压到任意目录。
2. 双击 `PressCheck Studio.exe`。
3. 应用会自动启动内置服务并打开窗口，全程离线运行。

桌面版源码在 `desktop/`，包含 Electron 外壳、嵌入式 Python 运行时准备脚本与构建配置。

## API

### 印前检查

```bash
curl -F file=@examples/problem.pdf \
     -F bleed_mm=3 \
     -F min_dpi=300 \
     -F safe_margin_mm=3 \
     -F min_font_pt=6 \
     -F min_stroke_pt=0.25 \
     -F max_total_ink=300 \
     http://127.0.0.1:8000/api/preflight
```

返回结构包含：

```json
{
  "filename": "problem.pdf",
  "pages": 1,
  "summary": { "passed": false, "score": 25, "errors": 5, "warnings": 0 },
  "checks": [
    { "id": "bleed", "status": "fail", "severity": "error", "page": 1, "message": "..." }
  ],
  "page_boxes": [
    { "page": 1, "media": [...], "trim": [...], "bleed": null, "size_mm": {...} }
  ]
}
```

### 位图转矢量

```bash
curl -F file=@examples/logo_sample.png \
     -F preset=color \
     -F max_side=1600 \
     http://127.0.0.1:8000/api/vectorize
```

返回 `svg` 字符串与 `metadata`（引擎、预设、源图/描摹尺寸、路径数、耗时）。前端用 Blob 直接预览与下载。

直接下载 SVG 文件：

```bash
curl -F file=@examples/logo_sample.png \
     -F preset=bw \
     -o logo.svg \
     http://127.0.0.1:8000/api/vectorize/file
```

前端还可把完整检查报告导出为 JSON 文件。

其他接口：`GET /health`、`GET /api/engines`、`GET /docs`。

## 开源项目构成

没有把网上所有相关项目机械堆进仓库，而是按「许可证可分发、能力互补、可维护」做了选型。以下项目是本项目的基础或设计参考：

| 项目 | 用途 | 许可证 | 集成方式 |
| --- | --- | --- | --- |
| [PyMuPDF](https://github.com/pymupdf/PyMuPDF) | 读取字体、图片放置、注释、内容流 | AGPL-3.0 / 商业 | 直接依赖 |
| [pikepdf](https://github.com/pikepdf/pikepdf) | 读取页面框与 PDF 低层对象 | MPL-2.0 | 直接依赖 |
| [VTracer](https://github.com/visioncortex/vtracer) | 彩色/黑白位图转 SVG | MIT OR Apache-2.0 | 默认矢量化引擎 |
| [Pillow](https://python-pillow.org/) | 图片解码、透明背景合成、缩放 | HPND | 直接依赖 |
| [FastAPI](https://github.com/fastapi/fastapi) / [Uvicorn](https://github.com/encode/uvicorn) | API 与本地服务 | MIT / BSD | 直接依赖 |
| [ReportLab](https://bitbucket.org/pychart/reportlab) | 生成测试 PDF 样本 | BSD | 开发依赖 |
| [PDFQA](https://gitlab.com/activ_studio/pdfqa) | 出血、DPI、字体、页面框检查思路参考 | 见原项目 | 设计参考，未捆绑 |
| [PDFValidator](https://github.com/MattGyverLee/PDFValidator) | 20+ 项印前检查清单参考 | 见原项目 | 设计参考，未捆绑 |
| [veraPDF](https://www.verapdf.org/) | PDF/A、PDF/UA 标准验证 | GPL-3.0+ / MPL-2.0 | 后续可插拔接入 |
| [Potrace](http://potrace.sourceforge.net/) | 经典黑白描摹引擎 | GPL | 外部可选 CLI，不随项目分发 |
| [Inkscape](https://inkscape.org/) / [Scribus](https://www.scribus.net/) | 桌面端描摹与排版工作流参考 | GPL 等 | 工作流参考 |

本项目自身采用 **AGPL-3.0-or-later**，与 PyMuPDF 的 AGPL 分发要求保持一致。Potrace 作为 GPL 工具未打包进本仓库；如果用户需要，可自行安装后通过外部进程接入。

## 当前检查边界

第二批已经补齐的常见交付前检查：

- 出血线与页面框、PDF/X 输出意图
- 字体嵌入、Type3 字体、小字号
- 图片有效 DPI、RGB 图像/RGB 绘制指令
- 注释与交互元素、页面尺寸一致性
- 安全边距、细线宽
- 专色、叠印、总墨量与黑场

**尚未实现**，建议作为后续路线图：

- 透明对象、图像蒙版、链接与书签的更细分类
- 裁切标记自动识别
- veraPDF 标准验证插件化接入
- SVG 之外输出 PDF/EPS/DXF（可借 Inkscape / Ghostscript CLI）
- 批量队列、HTML 报告、CI 门禁
- 基于图像像素的精确总墨量统计

矢量化适合 **Logo、图标、线条稿、扁平插画**；连续色调照片建议保留高分辨率位图。

## 项目结构

```text
app/
  main.py          FastAPI 入口与静态页面
  preflight.py     PDF 印前检查引擎
  vectorize.py     VTracer 位图转 SVG 引擎
  schemas.py       API 响应模型
  config.py        阈值配置
  static/          单页界面
tests/              pytest 测试与可复现样本夹具
examples/           演示 PDF/PNG 与生成脚本
desktop/            Windows 便携桌面版 Electron 外壳与构建脚本
```

## GitHub 仓库

本项目已发布到 [github.com/likz0421/presscheck-studio](https://github.com/likz0421/presscheck-studio)。

本地克隆：

```bash
git clone https://github.com/likz0421/presscheck-studio.git
cd presscheck-studio
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```
