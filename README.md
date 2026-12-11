# PressCheck Studio

印前制作检查 + 位图转矢量的本地工具。首版把「出血线检查」后面的常用交付前检查一并补齐，并提供一个可参数化的位图转 SVG 引擎。所有处理都在本机完成，文件不会上传到云端。

> 状态：可运行的中文版工具。31 项自动化测试通过；支持最大 500MB 文件，插件可用国内镜像一键安装。不是 PDF/X 认证工具，也不能替代印厂 RIP 与打样。

> 架构原则：Python 负责流程编排与规则检查，Ghostscript 负责色彩/PDF 重写，pikepdf 负责页面框，veraPDF 负责标准验证。Python 不是单独的印刷引擎，而是把专业开源引擎串起来的胶水。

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
- 自动识别图片类型：黑白线条、色块图形、连续色调照片。
- 低清照片增强：自动放大、轻度降噪与锐化后再描摹；界面并排显示原图与结果。
- 自动把透明像素合成到指定底色，避免透明区域被误判为黑色。
- 输出标准 SVG，可在 Illustrator、Inkscape、浏览器中打开和二次编辑。
- 同时提供 JSON 响应与 `/api/vectorize/file` 文件下载接口。

> 适合图标、线条稿、扁平插画与海报色块；低清照片可先增强再矢量化，路径能无限放大不失真，但原图不存在的真实细节无法凭空恢复。连续色调照片如需保留全部细节，应使用高分辨率位图嵌入。

### C. 数码印刷交付

- 图片转印刷 PDF：按 300DPI 计算成品尺寸，添加 3mm 出血，写入 TrimBox / BleedBox。
- 可选 CMYK 转换：检测到 Ghostscript 后一键转换；明确标注是否为 PDF/X 认证。
- 数码机交付结论：把出血、字体、图片精度、RGB、PDF/X 意图翻译成“能否上机”的中文判断。

> 照片不要强行矢量化。照片走“图片转印刷 PDF”保留 300DPI 位图；Logo、线条稿、色块图才走矢量。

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
3. 应用会自动启动内置服务并打开窗口，全程离线运行。单文件最大 500MB。
4. 如需补充插件，双击 `安装插件.bat`，选择清华、华为或阿里云镜像即可。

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
     -F preset=auto \
     -F enhance=1 \
     -F max_side=1600 \
     http://127.0.0.1:8000/api/vectorize
```

`preset=auto` 会自动识别图片类型；`enhance=1` 会对低清照片先放大、降噪与锐化。返回的 `metadata` 含识别结果、是否增强、处理说明、源图/描摹尺寸、路径数与耗时。

插件一键安装（默认清华镜像）：

```bash
curl -F plugin_id=fonttools \
     -F mirror=https://pypi.tuna.tsinghua.edu.cn/simple \
     http://127.0.0.1:8000/api/plugins/install
```

命令行工具安装命令查询：

```bash
curl "http://127.0.0.1:8000/api/plugins/install-info?plugin_id=qpdf"
```

直接下载 SVG 文件：

```bash
curl -F file=@examples/logo_sample.png \
     -F preset=bw \
     -o logo.svg \
     http://127.0.0.1:8000/api/vectorize/file
```

前端还可把完整检查报告导出为 JSON 文件。

可选描摹引擎：在 `/api/vectorize` 与 `/api/vectorize/file` 传 `engine=potrace` 或 `engine=autotrace`（需本机安装对应 CLI），并用 `threshold` 调整二值化阈值。

文档操作插件：

```bash
# 旋转 PDF 指定页
curl -F file=@examples/bleed_ok.pdf -F angle=90 -F pages=1 \
     -o rotated.pdf http://127.0.0.1:8000/api/pdf/rotate

# 位图无损封装为 PDF
curl -F file=@examples/logo_sample.png \
     -o image.pdf http://127.0.0.1:8000/api/image/to-pdf

# SVG 转 PDF
curl -F file=@logo.svg -o vector.pdf http://127.0.0.1:8000/api/svg/to-pdf
```

其他接口：`GET /health`、`GET /api/engines`、`GET /api/plugins`、`GET /docs`。

## GitHub 印前开源生态接入清单

我没有把网上每个仓库都机械塞进仓库，而是用 `GET /api/plugins` 建立了**可发现、可检测、可调用**的插件中心：内置插件直接可用；外部 CLI 安装后自动增强；生态项目列为可追溯参考。

### 内置 Python 插件

| 项目 | 许可证 | 接进来的能力 |
| --- | --- | --- |
| [pikepdf](https://github.com/pikepdf/pikepdf) | MPL-2.0 | 页面框、PDF 结构 |
| [PyMuPDF](https://github.com/pymupdf/PyMuPDF) | AGPL-3.0 / 商业 | 字体、图片、注释、内容流 |
| [VTracer](https://github.com/visioncortex/vtracer) | MIT OR Apache-2.0 | 彩色/黑白位图转 SVG |
| [Pillow](https://github.com/python-pillow/Pillow) | HPND | 解码、透明合成、缩放 |
| [fontTools](https://github.com/fonttools/fonttools) | MIT | 嵌入字体深度解析、.notdef、glyph 数、unitsPerEm |
| [pypdf](https://github.com/py-pdf/pypdf) | BSD-3-Clause | PDF 页面旋转 |
| [img2pdf](https://github.com/dorianj/img2pdf) | BSD-3-Clause | 位图无损转 PDF |
| [svglib](https://github.com/courtney-barnes/svglib) | BSD-3-Clause | SVG 转 PDF |
| [FastAPI](https://github.com/fastapi/fastapi) / [Uvicorn](https://github.com/encode/uvicorn) | MIT / BSD | API 与本地服务 |

### 外部 CLI 适配器（检测到安装后自动生效）

| 项目 | 许可证 | 自动增强 |
| --- | --- | --- |
| [qpdf](https://github.com/qpdf/qpdf) | Apache-2.0 | `qpdf --check` 结构检查并入报告 |
| [veraPDF](https://github.com/veraPDF/veraPDF-library) | GPL-3.0 / MPL-2.0 | PDF/A、PDF/UA 验证并入报告 |
| [pdfcpu](https://github.com/pdfcpu/pdfcpu) | Apache-2.0 | `pdfcpu validate` 并入报告 |
| [Ghostscript](https://github.com/ArtifexSoftware/ghostpdl) | AGPL-3.0 | PDF/X、CMYK 转换后端 |
| [Potrace](https://github.com/potrace/potrace) | GPL-2.0+ | `engine=potrace` 黑白描摹 |
| [AutoTrace](https://github.com/autotrace/autotrace) | GPL-2.0+ | `engine=autotrace` 描摹 |
| [Inkscape](https://github.com/inkscape/inkscape) | GPL-2.0+ | SVG 转 PDF/EPS |
| [Poppler](https://gitlab.freedesktop.org/poppler/poppler) | GPL-2.0+ | pdfinfo / pdftoppm / pdfimages |
| [MuPDF](https://github.com/ArtifexSoftware/mupdf) | AGPL-3.0 / 商业 | mutool clean / 渲染 |
| [Tesseract](https://github.com/tesseract-ocr/tesseract) | Apache-2.0 | OCR 辅助检查 |
| [ImageMagick](https://github.com/ImageMagick/ImageMagick) | ImageMagick License | 图像转换与色彩处理 |

### 生态参考项目（不随项目分发）

[Mangoprint Prepress PDF](https://github.com/crispin81/Mangoprint-Prepress-PDF)、[prepress-preflight](https://github.com/darshd9941/prepress-preflight)、[pdf-preflight](https://github.com/yob/pdf-preflight)、[cyanpdf](https://github.com/rodlie/cyanpdf)、[Rustybara](https://github.com/Addy-A/rustybara)、[Imprimo Imposition](https://github.com/imprimo-imposition/imprimo)、[MCP Print](https://github.com/kcgdz/mcp-print)、[f-impose](https://github.com/gfrancine/f-impose)、[PrivaSVG](https://github.com/HaidarESBER/privasvg)、[Prepress Adobe Scripts](https://github.com/hanggrian/prepress-adobe-scripts)、[presscheck](https://github.com/mlahr/presscheck)、[Imposify](https://github.com/brad-arnett/imposify)、[pdfImposing](https://github.com/ArthurVardevanyan/pdfImposing)、[PDFQA](https://gitlab.com/activ_studio/pdfqa)、[PDFValidator](https://github.com/MattGyverLee/PDFValidator)。

本项目采用 **AGPL-3.0-or-later**。GPL 工具（Potrace、AutoTrace、Inkscape 等）不随包捆绑，只作为用户自行安装的外部进程接入，避免许可证冲突。

## 当前检查边界

第三批已经补齐：

- 出血线、页面框、PDF/X 输出意图
- 字体嵌入、Type3、小字号、fontTools 字体表深度解析
- 图片有效 DPI、RGB 图像/RGB 绘制指令
- 注释、页面尺寸一致性、安全边距、细线宽
- 专色、叠印、显式 CMYK 总墨量与高黑场
- qpdf / veraPDF / pdfcpu 外部验证器自动增强
- PDF 页面旋转、位图转 PDF、SVG 转 PDF

**后续路线图**：

- 透明对象、图像蒙版、链接与书签的更细分类
- 裁切标记自动识别
- Ghostscript PDF/X 转换与 Inkscape SVG→EPS 的 UI 按钮
- 批量队列、HTML 报告、CI 门禁
- 基于图像像素的精确总墨量统计
- 把生态参考项目中的修复能力做成可插拔动作

矢量化适合 **Logo、图标、线条稿、扁平插画**；连续色调照片建议保留高分辨率位图。

## 项目结构

```text
app/
  main.py          FastAPI 入口与静态页面
  preflight.py     PDF 印前检查引擎
  vectorize.py     VTracer/Potrace/AutoTrace 位图转 SVG 引擎
  operations.py    pypdf/img2pdf/svglib 文档操作插件
  plugins/         开源插件注册中心与外部 CLI 适配器
  schemas.py       API 响应模型
  config.py        阈值配置
  static/          单页界面（含插件中心）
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
