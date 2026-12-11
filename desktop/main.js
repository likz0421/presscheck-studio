const { app, BrowserWindow, dialog } = require("electron");
const { spawn, execFile } = require("child_process");
const http = require("http");
const net = require("net");
const fs = require("fs");
const path = require("path");

let backendProcess = null;
let mainWindow = null;
let backendLog = "";
let logFilePath = null;

function resourcePath(relativePath) {
  const base = app.isPackaged
    ? process.resourcesPath
    : path.join(__dirname, "resources");
  return path.join(base, relativePath);
}

function log(message) {
  const line = `[${new Date().toISOString()}] ${message}\n`;
  backendLog += line;
  if (logFilePath) {
    try {
      fs.appendFileSync(logFilePath, line, "utf8");
    } catch (_) {
      // 日志写入失败不应阻断启动
    }
  }
}

function setupLogFile() {
  try {
    const dir = app.getPath("userData");
    fs.mkdirSync(dir, { recursive: true });
    logFilePath = path.join(dir, "startup.log");
    fs.writeFileSync(logFilePath, "PressCheck Studio startup log\n", "utf8");
    log(`log file: ${logFilePath}`);
  } catch (error) {
    logFilePath = null;
    log(`cannot create log file: ${error.message}`);
  }
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function findFreePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      server.close(() => resolve(address.port));
    });
  });
}

function healthCheck(port) {
  return new Promise((resolve) => {
    const request = http.get(
      { host: "127.0.0.1", port, path: "/health", timeout: 600 },
      (response) => {
        response.resume();
        resolve(response.statusCode === 200);
      }
    );
    request.on("timeout", () => {
      request.destroy();
      resolve(false);
    });
    request.on("error", () => resolve(false));
  });
}

async function waitForBackend(port) {
  for (let attempt = 0; attempt < 100; attempt += 1) {
    if (backendProcess && backendProcess.exitCode !== null) {
      throw new Error(`后端进程提前退出，退出码 ${backendProcess.exitCode}`);
    }
    if (await healthCheck(port)) {
      return;
    }
    await delay(150);
  }
  throw new Error("等待本地检查服务启动超时");
}

function verifyBundledPython(pythonExe, backendDir) {
  const probe = [
    "import sys",
    "print('python', sys.version.split()[0])",
    "import fastapi, uvicorn, pikepdf, pymupdf, PIL, vtracer",
    "print('deps-ok')",
    "import app.main",
    "print('app-ok')",
  ].join("; ");

  return new Promise((resolve, reject) => {
    execFile(
      pythonExe,
      ["-c", probe],
      {
        cwd: backendDir,
        env: {
          ...process.env,
          PYTHONPATH: backendDir,
          PYTHONUNBUFFERED: "1",
        },
        timeout: 30000,
        windowsHide: true,
      },
      (error, stdout, stderr) => {
        if (stdout) log(stdout.trimEnd());
        if (stderr) log(stderr.trimEnd());
        if (error) {
          reject(new Error(`内置 Python 自检失败：${error.message}`));
        } else {
          resolve();
        }
      }
    );
  });
}

async function startBackend() {
  const port = await findFreePort();
  const pythonExe = resourcePath(path.join("python", "python.exe"));
  const backendDir = resourcePath("backend");

  log(`python: ${pythonExe}`);
  log(`backend: ${backendDir}`);
  log(`port: ${port}`);

  if (!fs.existsSync(pythonExe)) {
    throw new Error(`找不到内置 Python：${pythonExe}`);
  }
  if (!fs.existsSync(path.join(backendDir, "app", "main.py"))) {
    throw new Error(`找不到后端代码：${backendDir}`);
  }

  await verifyBundledPython(pythonExe, backendDir);
  log("bundled python self-check passed");

  backendProcess = spawn(
    pythonExe,
    [
      "-m",
      "uvicorn",
      "app.main:app",
      "--host",
      "127.0.0.1",
      "--port",
      String(port),
      "--log-level",
      "warning",
    ],
    {
      cwd: backendDir,
      env: {
        ...process.env,
        PYTHONPATH: backendDir,
        PYTHONUNBUFFERED: "1",
      },
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    }
  );

  backendProcess.stdout.on("data", (chunk) => log(chunk.toString().trimEnd()));
  backendProcess.stderr.on("data", (chunk) => log(chunk.toString().trimEnd()));

  await waitForBackend(port);
  log("backend health check passed");
  return port;
}

function stopBackend() {
  if (backendProcess && backendProcess.exitCode === null) {
    backendProcess.kill();
  }
}

app.whenReady().then(async () => {
  setupLogFile();
  try {
    const port = await startBackend();
    mainWindow = new BrowserWindow({
      width: 1440,
      height: 960,
      minWidth: 1000,
      minHeight: 700,
      title: "PressCheck Studio",
      icon: path.join(__dirname, "build", "icon.ico"),
      backgroundColor: "#f1eee5",
      webPreferences: {
        nodeIntegration: false,
        contextIsolation: true,
        sandbox: true,
      },
    });

    mainWindow.webContents.on(
      "did-fail-load",
      (_event, errorCode, errorDescription, validatedURL) => {
        if (errorCode === -3) return; // ERR_ABORTED
        log(`page load failed: ${errorCode} ${errorDescription} ${validatedURL}`);
        dialog.showErrorBox(
          "PressCheck Studio 页面加载失败",
          `${errorDescription}\n\n${validatedURL}\n\n日志位置：${logFilePath || "未生成"}`
        );
      }
    );
    mainWindow.loadURL(`http://127.0.0.1:${port}/`);
    mainWindow.on("closed", () => {
      mainWindow = null;
    });
  } catch (error) {
    log(`FATAL: ${error.stack || error.message}`);
    const detail = backendLog.trim().slice(-2500) || "无日志";
    dialog.showErrorBox(
      "PressCheck Studio 启动失败",
      `${error.message}\n\n日志位置：${logFilePath || "未生成"}\n\n${detail}`
    );
    stopBackend();
    app.quit();
  }
});

app.on("window-all-closed", () => {
  stopBackend();
  if (process.platform !== "darwin") {
    app.quit();
  }
});

app.on("before-quit", stopBackend);
