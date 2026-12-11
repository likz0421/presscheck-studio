# Windows 桌面版

这个目录把 PressCheck Studio 打成 Windows 免安装便携应用：Electron 负责窗口，内置 Windows x64 Python 3.11 与全部后端依赖。

## 直接使用

下载发布页的 `PressCheckStudio_win_x64_portable.zip`，解压后双击 `PressCheck Studio.exe`。

## 从源码构建

在 Windows x64 机器上执行：

```bash
python desktop/prepare_windows_resources.py
cd desktop
npm install
npm run build:win
```

产物在 `desktop/dist/win-unpacked/`。

在 Linux 沙箱中也可以构建 `dir` 目标（不需要 Wine），但无法直接运行 Windows exe：

```bash
python3 desktop/prepare_windows_resources.py
cd desktop
npm install
npx electron-builder --win --dir --x64
```

## 目录说明

- `main.js`：Electron 启动器，自动启动内置 Python API 并打开应用窗口。
- `resources/python/`：Windows 嵌入式 Python 3.11 与 site-packages。
- `resources/backend/app/`：从仓库 `app/` 复制的后端代码与静态页面，必须保留 `app/` 包结构，启动器使用 `uvicorn app.main:app`。
- `build/icon.ico`：应用图标。
- `使用说明.txt`：随便携包分发的用户说明。
