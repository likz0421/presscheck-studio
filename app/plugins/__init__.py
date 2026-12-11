"""PressCheck Studio 印前开源插件注册中心。"""

from .registry import (
    get_install_info,
    get_plugin,
    install_python_plugin,
    list_plugins,
    run_cli,
)
from .validators import run_available_validators

__all__ = [
    "get_plugin",
    "list_plugins",
    "run_cli",
    "get_install_info",
    "install_python_plugin",
    "run_available_validators",
]
