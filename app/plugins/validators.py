"""可选外部 CLI 验证器：安装后才运行，不安装不影响核心检查。"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from ..schemas import CheckResult
from .registry import get_plugin, run_cli


def _result(
    plugin_id: str,
    title: str,
    status: str,
    severity: str,
    message: str,
    *,
    details: dict,
    fix: str | None = None,
) -> CheckResult:
    return CheckResult(
        id=f"plugin_{plugin_id}",
        title=title,
        status=status,
        severity=severity,
        page=None,
        message=message,
        details=details,
        fix=fix,
    )


def _available(plugin_id: str) -> bool:
    plugin = get_plugin(plugin_id)
    return bool(plugin and plugin.command and shutil.which(plugin.command))


def _snippet(text: str, limit: int = 6000) -> str:
    text = (text or "").strip()
    return text[:limit] + ("\n..." if len(text) > limit else "")


def run_qpdf(path: Path) -> CheckResult:
    completed = run_cli("qpdf", ["--check", str(path)], timeout=45)
    output = _snippet(completed.stdout + "\n" + completed.stderr)
    if completed.returncode == 0:
        return _result(
            "qpdf", "qpdf 结构检查", "pass", "info",
            "qpdf --check 未发现结构性问题。",
            details={"returncode": 0, "output": output},
        )
    status = "warn" if completed.returncode == 2 else "fail"
    severity = "warning" if completed.returncode == 2 else "error"
    return _result(
        "qpdf", "qpdf 结构检查", status, severity,
        f"qpdf --check 返回 {completed.returncode}，请查看输出。",
        details={"returncode": completed.returncode, "output": output},
        fix="可使用 qpdf --linearize 或 mutool clean 重建 PDF 结构后再检查。",
    )


def run_pdfcpu(path: Path) -> CheckResult:
    completed = run_cli("pdfcpu", ["validate", str(path)], timeout=45)
    output = _snippet(completed.stdout + "\n" + completed.stderr)
    if completed.returncode == 0:
        return _result(
            "pdfcpu", "pdfcpu 验证", "pass", "info",
            "pdfcpu validate 通过。",
            details={"returncode": 0, "output": output},
        )
    return _result(
        "pdfcpu", "pdfcpu 验证", "warn", "warning",
        f"pdfcpu validate 返回 {completed.returncode}。",
        details={"returncode": completed.returncode, "output": output},
        fix="按 pdfcpu 输出修复 PDF 结构或兼容性问题。",
    )


def run_verapdf(path: Path) -> CheckResult:
    completed = run_cli("verapdf", ["--format", "json", str(path)], timeout=90)
    output = _snippet(completed.stdout + "\n" + completed.stderr)
    failed = None
    try:
        payload = json.loads(completed.stdout)
        summary = payload.get("validationReport", {}).get("summary", {})
        failed = summary.get("failedChecks")
    except Exception:
        pass
    if completed.returncode == 0 and (failed in (None, 0)):
        return _result(
            "verapdf", "veraPDF 标准验证", "pass", "info",
            "veraPDF 未报告失败检查。",
            details={"returncode": 0, "failed_checks": failed, "output": output},
        )
    return _result(
        "verapdf", "veraPDF 标准验证", "warn", "warning",
        f"veraPDF 返回 {completed.returncode}，失败检查数：{failed if failed is not None else '未知'}。",
        details={
            "returncode": completed.returncode,
            "failed_checks": failed,
            "output": output,
        },
        fix="根据 veraPDF 报告修复 PDF/A 或 PDF/UA 问题。",
    )


def run_available_validators(data: bytes, filename: str) -> list[CheckResult]:
    """写入临时文件并运行已安装的外部验证器。"""
    if not (_available("qpdf") or _available("pdfcpu") or _available("verapdf")):
        return []
    checks: list[CheckResult] = []
    suffix = Path(filename).suffix or ".pdf"
    with tempfile.TemporaryDirectory(prefix="presscheck-") as tmp:
        path = Path(tmp) / f"input{suffix}"
        path.write_bytes(data)
        if _available("qpdf"):
            try:
                checks.append(run_qpdf(path))
            except Exception as exc:
                checks.append(
                    _result(
                        "qpdf", "qpdf 结构检查", "warn", "warning",
                        f"qpdf 执行失败：{exc}",
                        details={"error": str(exc)},
                    )
                )
        if _available("pdfcpu"):
            try:
                checks.append(run_pdfcpu(path))
            except Exception as exc:
                checks.append(
                    _result(
                        "pdfcpu", "pdfcpu 验证", "warn", "warning",
                        f"pdfcpu 执行失败：{exc}",
                        details={"error": str(exc)},
                    )
                )
        if _available("verapdf"):
            try:
                checks.append(run_verapdf(path))
            except Exception as exc:
                checks.append(
                    _result(
                        "verapdf", "veraPDF 标准验证", "warn", "warning",
                        f"veraPDF 执行失败：{exc}",
                        details={"error": str(exc)},
                    )
                )
    return checks
