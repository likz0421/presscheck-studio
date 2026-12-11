"""准备 Windows 便携包所需的 Python 运行时、依赖与后端代码。

在任意平台运行：
    python desktop/prepare_windows_resources.py

然后构建：
    cd desktop
    npm install
    npm run build:win
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parent
RESOURCES = ROOT / "resources"
PYTHON_DIR = RESOURCES / "python"
WHEELS_DIR = RESOURCES / "wheels"
BACKEND_DIR = RESOURCES / "backend"
PYTHON_ZIP = RESOURCES / "python-embed.zip"
PYTHON_URL = "https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip"
REQUIREMENTS = ROOT / "requirements-windows.txt"


def ensure_python_runtime() -> None:
    if not (PYTHON_DIR / "python.exe").exists():
        PYTHON_DIR.mkdir(parents=True, exist_ok=True)
        print("downloading embedded Python...")
        urllib.request.urlretrieve(PYTHON_URL, PYTHON_ZIP)
        with zipfile.ZipFile(PYTHON_ZIP) as archive:
            archive.extractall(PYTHON_DIR)

    # 每次都重写，避免旧包残留错误的路径配置。
    pth = PYTHON_DIR / "python311._pth"
    pth.write_text(
        "python311.zip\n.\nLib\\site-packages\n..\\backend\nimport site\n",
        encoding="utf-8",
    )


def copy_backend() -> None:
    """必须保留 app/ 包结构，启动器使用 uvicorn app.main:app。"""
    if BACKEND_DIR.exists():
        shutil.rmtree(BACKEND_DIR)
    BACKEND_DIR.mkdir(parents=True, exist_ok=True)
    app_target = BACKEND_DIR / "app"
    shutil.copytree(REPO_ROOT / "app", app_target)
    shutil.copy2(REPO_ROOT / "requirements.txt", BACKEND_DIR / "requirements.txt")
    for cache in app_target.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)


def download_wheels() -> None:
    if WHEELS_DIR.exists():
        shutil.rmtree(WHEELS_DIR)
    WHEELS_DIR.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "pip",
        "download",
        "--dest",
        str(WHEELS_DIR),
        "--platform",
        "win_amd64",
        "--python-version",
        "311",
        "--implementation",
        "cp",
        "--abi",
        "cp311",
        "--only-binary=:all:",
        "-r",
        str(REQUIREMENTS),
    ]
    print("downloading Windows wheels...")
    subprocess.run(command, check=True)


def install_wheels() -> None:
    site = PYTHON_DIR / "Lib" / "site-packages"
    if site.exists():
        shutil.rmtree(site)
    site.mkdir(parents=True, exist_ok=True)
    for wheel in sorted(WHEELS_DIR.glob("*.whl")):
        with zipfile.ZipFile(wheel) as archive:
            archive.extractall(site)
    print(f"installed {len(list(WHEELS_DIR.glob('*.whl')))} wheels into {site}")


def main() -> None:
    RESOURCES.mkdir(parents=True, exist_ok=True)
    ensure_python_runtime()
    copy_backend()
    download_wheels()
    install_wheels()
    print("Windows desktop resources are ready.")


if __name__ == "__main__":
    main()
