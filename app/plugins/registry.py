"""印前开源项目与插件注册表。

分三类：
- builtin：已作为 Python 依赖内置，直接可调用。
- optional：外部 CLI 工具，检测到安装后自动增强能力。
- reference：生态项目，作为设计参考或手动安装入口，不随项目分发。
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, asdict
from importlib import metadata
from typing import Any, Optional

DEFAULT_PIP_MIRROR = os.environ.get(
    "PIP_INDEX_URL", "https://pypi.tuna.tsinghua.edu.cn/simple"
)

PYTHON_DISTRIBUTIONS = {
    "pikepdf": "pikepdf",
    "pymupdf": "pymupdf",
    "vtracer": "vtracer",
    "pillow": "pillow",
    "fonttools": "fonttools",
    "pypdf": "pypdf",
    "img2pdf": "img2pdf",
    "svglib": "svglib",
}

CLI_INSTALL_HINTS = {
    "qpdf": "winget install qpdf",
    "verapdf": "winget search veraPDF（或到 veraPDF 官网下载安装包）",
    "pdfcpu": "winget install pdfcpu",
    "ghostscript": "winget install ArtifexSoftware.Ghostscript",
    "potrace": "winget install potrace",
    "autotrace": "winget search autotrace（或到项目主页下载）",
    "inkscape": "winget install Inkscape.Inkscape",
    "poppler": "winget search poppler（或使用 MiKTeX / TeX Live 自带工具）",
    "mupdf": "winget install MuPDF",
    "tesseract": "winget install UB-Mannheim.TesseractOCR",
    "imagemagick": "winget install ImageMagick.ImageMagick",
}


@dataclass(frozen=True)
class PluginSpec:
    id: str
    name: str
    repo: str
    license: str
    category: str
    capability: str
    integration: str
    kind: str
    module: Optional[str] = None
    command: Optional[str] = None
    version_args: tuple[str, ...] = ("--version",)
    note: str = ""


PLUGINS: tuple[PluginSpec, ...] = (
    PluginSpec(
        "pikepdf", "pikepdf", "https://github.com/pikepdf/pikepdf", "MPL-2.0",
        "PDF 结构", "读取/修复页面框、对象与 PDF 结构", "builtin", "python",
        module="pikepdf", note="出血线与页面框检查的基础。",
    ),
    PluginSpec(
        "pymupdf", "PyMuPDF", "https://github.com/pymupdf/PyMuPDF",
        "AGPL-3.0 / 商业", "PDF 内容", "字体、图片、注释、内容流解析", "builtin", "python",
        module="pymupdf", note="兼容 1.24 的 fitz 模块名。",
    ),
    PluginSpec(
        "vtracer", "VTracer", "https://github.com/visioncortex/vtracer",
        "MIT OR Apache-2.0", "矢量化", "彩色/黑白位图转 SVG", "builtin", "python",
        module="vtracer", note="默认矢量化引擎。",
    ),
    PluginSpec(
        "pillow", "Pillow", "https://github.com/python-pillow/Pillow", "HPND",
        "图像处理", "解码、透明合成、缩放、PBM 生成", "builtin", "python",
        module="PIL",
    ),
    PluginSpec(
        "fonttools", "fontTools", "https://github.com/fonttools/fonttools", "MIT",
        "字体", "嵌入字体表、字形数、unitsPerEm、.notdef 检查", "builtin", "python",
        module="fontTools", note="新增字体深度检查。",
    ),
    PluginSpec(
        "pypdf", "pypdf", "https://github.com/py-pdf/pypdf", "BSD-3-Clause",
        "PDF 操作", "页面旋转、拆分、合并", "builtin", "python",
        module="pypdf", note="新增 /api/pdf/rotate。",
    ),
    PluginSpec(
        "img2pdf", "img2pdf", "https://github.com/dorianj/img2pdf", "BSD-3-Clause",
        "图像转 PDF", "无损把位图封装为 PDF", "builtin", "python",
        module="img2pdf", note="新增 /api/image/to-pdf。",
    ),
    PluginSpec(
        "svglib", "svglib", "https://github.com/courtney-barnes/svglib", "BSD-3-Clause",
        "SVG 转 PDF", "把 SVG 转换为 PDF", "builtin", "python",
        module="svglib", note="新增 /api/svg/to-pdf。",
    ),
    PluginSpec(
        "qpdf", "qpdf", "https://github.com/qpdf/qpdf", "Apache-2.0",
        "PDF 校验", "结构检查、修复、线性化", "optional", "cli",
        command="qpdf", version_args=("--version",),
        note="安装后印前报告自动附带 qpdf --check。",
    ),
    PluginSpec(
        "verapdf", "veraPDF", "https://github.com/veraPDF/veraPDF-library",
        "GPL-3.0 / MPL-2.0", "标准验证", "PDF/A 与 PDF/UA 合规验证", "optional", "cli",
        command="verapdf", version_args=("--version",),
        note="检测到安装后自动执行 PDF/A 验证。",
    ),
    PluginSpec(
        "pdfcpu", "pdfcpu", "https://github.com/pdfcpu/pdfcpu", "Apache-2.0",
        "PDF 工具", "validate、optimize、permissions、watermark", "optional", "cli",
        command="pdfcpu", version_args=("version",),
        note="检测到安装后自动执行 validate。",
    ),
    PluginSpec(
        "ghostscript", "Ghostscript", "https://github.com/ArtifexSoftware/ghostpdl",
        "AGPL-3.0", "输出转换", "PDF/X 转换、色彩转换、PostScript", "optional", "cli",
        command="gs", version_args=("--version",),
        note="外部 PDF/X 输出适配器。",
    ),
    PluginSpec(
        "potrace", "Potrace", "https://github.com/potrace/potrace", "GPL-2.0+",
        "矢量化", "黑白线条描摹", "optional", "cli",
        command="potrace", version_args=("--version",),
        note="可通过 engine=potrace 选择。",
    ),
    PluginSpec(
        "autotrace", "AutoTrace", "https://github.com/autotrace/autotrace", "GPL-2.0+",
        "矢量化", "彩色/黑白描摹", "optional", "cli",
        command="autotrace", version_args=("--version",),
        note="可通过 engine=autotrace 选择。",
    ),
    PluginSpec(
        "inkscape", "Inkscape", "https://github.com/inkscape/inkscape", "GPL-2.0+",
        "格式输出", "SVG 转 PDF/EPS", "optional", "cli",
        command="inkscape", version_args=("--version",),
        note="可把 VTracer 结果转 PDF/EPS。",
    ),
    PluginSpec(
        "poppler", "Poppler", "https://gitlab.freedesktop.org/poppler/poppler", "GPL-2.0+",
        "PDF 渲染", "pdfinfo、pdftoppm、pdfimages", "optional", "cli",
        command="pdftoppm", version_args=("-v",),
        note="官方项目在 GitLab，GitHub 有镜像。",
    ),
    PluginSpec(
        "mupdf", "MuPDF", "https://github.com/ArtifexSoftware/mupdf", "AGPL-3.0 / 商业",
        "PDF 清理", "mutool clean、渲染、修复", "optional", "cli",
        command="mutool", version_args=("-v",),
        note="外部 mutool 适配器。",
    ),
    PluginSpec(
        "tesseract", "Tesseract OCR", "https://github.com/tesseract-ocr/tesseract",
        "Apache-2.0", "OCR", "扫描件文字识别与安全边距辅助检查", "optional", "cli",
        command="tesseract", version_args=("--version",),
        note="可用于扫描件文字检查。",
    ),
    PluginSpec(
        "imagemagick", "ImageMagick", "https://github.com/ImageMagick/ImageMagick",
        "ImageMagick License", "图像处理", "格式转换、色彩处理、缩略图", "optional", "cli",
        command="magick", version_args=("-version",),
        note="识别到 magick 命令即可用。",
    ),
    PluginSpec(
        "mangoprint", "Mangoprint Prepress PDF",
        "https://github.com/crispin81/Mangoprint-Prepress-PDF", "AGPL-3.0",
        "印前检查", "叠印预览、分色、油墨读数、出血、专色", "reference", "reference",
        note="功能完整、理念参考；未捆绑。",
    ),
    PluginSpec(
        "presscheck_py", "prepress-preflight",
        "https://github.com/darshd9941/prepress-preflight", "MIT",
        "印前检查", "PDF 预检、自动修复颜色/出血/黑场", "reference", "reference",
        note="Python CLI，可作为后续修复能力来源。",
    ),
    PluginSpec(
        "pdf_preflight_java", "pdf-preflight",
        "https://github.com/yob/pdf-preflight", "MIT",
        "标准检查", "按 PDF 标准验证 PDF 文件", "reference", "reference",
        note="Java 生态，可作为标准检查插件。",
    ),
    PluginSpec(
        "cyanpdf", "cyanpdf / Cyan Graphics",
        "https://github.com/rodlie/cyanpdf", "AGPL-3.0 / GPL-2.0",
        "PDF/X", "Prepress PDF/X 转换与查看", "reference", "reference",
        note="可作为 PDF/X 转换后端参考。",
    ),
    PluginSpec(
        "rustybara", "Rustybara",
        "https://github.com/Addy-A/rustybara", "GPL-3.0",
        "印前处理", "裁切标记、出血管理、页面栅格化", "reference", "reference",
        note="Rust CLI/GUI，后续可接。",
    ),
    PluginSpec(
        "imprimo", "Imprimo Imposition",
        "https://github.com/imprimo-imposition/imprimo", "GPL-3.0",
        "拼版", "名片、册子、海报拼版、PDF/X 与预检", "reference", "reference",
        note="功能完整拼版工具，未捆绑。",
    ),
    PluginSpec(
        "mcp_print", "MCP Print",
        "https://github.com/kcgdz/mcp-print", "MIT",
        "色彩与专色", "Pantone、CMYK/RGB、ICC、墨量估算、条码覆盖", "reference", "reference",
        note="可经 MCP 接入的印刷色彩服务。",
    ),
    PluginSpec(
        "f_impose", "f-impose",
        "https://github.com/gfrancine/f-impose", "MPL-2.0",
        "拼版", "浏览器端 PDF 拼版", "reference", "reference",
        note="MPL-2.0，与本项目兼容。",
    ),
    PluginSpec(
        "privasvg", "PrivaSVG",
        "https://github.com/HaidarESBER/privasvg", "Apache-2.0",
        "矢量化", "浏览器端 WASM 位图转 SVG、背景去除", "reference", "reference",
        note="Apache-2.0，前端矢量化参考。",
    ),
    PluginSpec(
        "adobe_scripts", "Prepress Adobe Scripts",
        "https://github.com/hanggrian/prepress-adobe-scripts", "Apache-2.0",
        "Adobe 脚本", "Illustrator/Photoshop 商业印刷脚本", "reference", "reference",
        note="适合作为桌面端 Adobe 自动化脚本集。",
    ),
    PluginSpec(
        "presscheck_ci", "presscheck",
        "https://github.com/mlahr/presscheck", "AGPL-3.0",
        "CI 预检", "CI 友好的出版 PDF 预检", "reference", "reference",
        note="AGPL-3.0，与本项目许可证一致。",
    ),
    PluginSpec(
        "imposify", "Imposify",
        "https://github.com/brad-arnett/imposify", "MIT",
        "拼版", "免费 PDF 拼版", "reference", "reference",
        note="MIT，便于二次开发。",
    ),
    PluginSpec(
        "pdf_imposing", "pdfImposing",
        "https://github.com/ArthurVardevanyan/pdfImposing", "未标注",
        "拼版", "独立 Python PDF 拼版", "reference", "reference",
        note="许可证未标注，谨慎使用。",
    ),
)


def get_plugin(plugin_id: str) -> PluginSpec | None:
    return next((plugin for plugin in PLUGINS if plugin.id == plugin_id), None)


def _python_version(module: str) -> str:
    distribution_names = {
        "PIL": "pillow",
        "fontTools": "fonttools",
    }
    try:
        return metadata.version(distribution_names.get(module, module))
    except Exception:
        return ""


def _cli_version(command: str, args: tuple[str, ...]) -> str:
    try:
        result = subprocess.run(
            [command, *args],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        text = (result.stdout or result.stderr or "").strip().splitlines()
        return text[0][:160] if text else ""
    except Exception:
        return ""


def plugin_status(plugin: PluginSpec) -> dict[str, Any]:
    data = asdict(plugin)
    if plugin.kind == "python" and plugin.module:
        available = importlib.util.find_spec(plugin.module) is not None
        version = _python_version(plugin.module) if available else ""
    elif plugin.kind == "cli" and plugin.command:
        available = shutil.which(plugin.command) is not None
        version = _cli_version(plugin.command, plugin.version_args) if available else ""
    else:
        available = False
        version = ""
    data.update(
        {
            "available": available,
            "version": version,
            "status": (
                "builtin" if plugin.integration == "builtin" and available
                else "ready" if available
                else "reference" if plugin.integration == "reference"
                else "not-installed"
            ),
        }
    )
    return data


def list_plugins() -> list[dict[str, Any]]:
    return [plugin_status(plugin) for plugin in PLUGINS]


def run_cli(plugin_id: str, args: list[str], timeout: int = 60) -> subprocess.CompletedProcess[str]:
    plugin = get_plugin(plugin_id)
    if plugin is None or plugin.kind != "cli" or not plugin.command:
        raise ValueError(f"插件 {plugin_id} 不是可执行 CLI")
    command = shutil.which(plugin.command)
    if not command:
        raise ValueError(f"插件 {plugin.name} 未安装：请安装 {plugin.command} 后重试")
    return subprocess.run(
        [command, *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def get_install_info(plugin_id: str) -> dict[str, Any]:
    plugin = get_plugin(plugin_id)
    if plugin is None:
        raise ValueError(f"未找到插件：{plugin_id}")
    if plugin.kind == "python":
        distribution = PYTHON_DISTRIBUTIONS.get(plugin_id)
        if not distribution:
            raise ValueError(f"插件 {plugin.name} 暂不支持一键安装")
        return {
            "id": plugin_id,
            "name": plugin.name,
            "kind": "python",
            "installed": plugin_status(plugin)["available"],
            "package": distribution,
            "command": (
                f'"{sys.executable}" -m pip install --index-url '
                f"{DEFAULT_PIP_MIRROR} {distribution}"
            ),
        }
    if plugin.kind == "cli":
        return {
            "id": plugin_id,
            "name": plugin.name,
            "kind": "cli",
            "installed": plugin_status(plugin)["available"],
            "command": CLI_INSTALL_HINTS.get(
                plugin_id, f"请到 {plugin.repo} 查看安装说明"
            ),
        }
    raise ValueError(f"插件 {plugin.name} 仅作为参考项目，不提供安装命令")


def install_python_plugin(
    plugin_id: str,
    mirror: str | None = None,
) -> dict[str, Any]:
    """使用国内镜像安装内置 Python 插件，只允许白名单包名。"""
    info = get_install_info(plugin_id)
    if info["kind"] != "python":
        raise ValueError("该插件不是 Python 插件，请使用提示命令自行安装")
    index_url = (mirror or DEFAULT_PIP_MIRROR).strip()
    if not index_url.startswith(("https://", "http://")):
        raise ValueError("镜像地址必须以 http:// 或 https:// 开头")
    command = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        "--index-url",
        index_url,
        info["package"],
    ]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    except Exception as exc:
        raise ValueError(f"安装失败：{exc}") from exc
    output = (completed.stdout or "") + "\n" + (completed.stderr or "")
    return {
        "id": plugin_id,
        "name": info["name"],
        "success": completed.returncode == 0,
        "returncode": completed.returncode,
        "mirror": index_url,
        "output": output[-4000:],
    }
