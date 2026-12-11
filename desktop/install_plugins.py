"""Windows 便携版插件安装器（中文界面，默认使用国内镜像）。"""

from __future__ import annotations

import importlib.util
import subprocess
import sys

MIRRORS = {
    "1": ("清华大学", "https://pypi.tuna.tsinghua.edu.cn/simple"),
    "2": ("华为云", "https://repo.huaweicloud.com/repository/pypi/simple"),
    "3": ("阿里云", "https://mirrors.aliyun.com/pypi/simple"),
    "4": ("官方源", "https://pypi.org/simple"),
}

PLUGINS = {
    "fonttools": ("fontTools", "字体深度解析"),
    "pypdf": ("pypdf", "PDF 页面操作"),
    "img2pdf": ("img2pdf", "位图转 PDF"),
    "svglib": ("svglib", "矢量图转 PDF"),
}


def main() -> None:
    print("印前检查台 · 插件安装器")
    print("=" * 36)
    print("请选择国内安装镜像：")
    for key, (name, url) in MIRRORS.items():
        print(f"  {key}. {name}  {url}")
    choice = input("请输入序号（默认 1）：").strip() or "1"
    mirror = MIRRORS.get(choice, MIRRORS["1"])[1]
    print(f"\n当前镜像：{mirror}\n")

    for plugin_id, (module, description) in PLUGINS.items():
        if importlib.util.find_spec(module):
            print(f"[已安装] {description}")
            continue
        print(f"[安装中] {description} ...")
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "--index-url",
                mirror,
                plugin_id,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            print(f"[完成] {description}")
        else:
            print(f"[失败] {description}")
            print((result.stderr or result.stdout or "")[-800:])

    print("\n全部处理完成。关闭窗口即可返回。")


if __name__ == "__main__":
    main()
