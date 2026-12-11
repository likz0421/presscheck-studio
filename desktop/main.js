const { app, BrowserWindow, dialog } = require("electron");
const { spawn } = require("child_process");
const http = require("http");
const net = require("net");
const path = require("path");

let backendProcess = null;
let mainWindow = null;
let backendLog = "";

function resourcePath(relativePath) {
  const base = app.isPackaged
    ? process.resourcesPath
    : path.join(__dirname, "resources");
  return path.join(base, relativePath);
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

async function startBackend() {
  const port = await findFreePort();
  const pythonExe = resourcePath(path.join("python", "python.exe"));
  const backendDir = resourcePath("backend");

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

  backendProcess.stdout.on("data", (chunk) => {
    backendLog += chunk.toString();
  });
  backendProcess.stderr.on("data", (chunk) => {
    backendLog += chunk.toString();
  });

  await waitForBackend(port);
  return port;
}

function stopBackend() {
  if (backendProcess && backendProcess.exitCode === null) {
    backendProcess.kill();
  }
}

app.whenReady().then(async () => {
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

    mainWindow.loadURL(`http://127.0.0.1:${port}/`);
    mainWindow.on("closed", () => {
      mainWindow = null;
    });
  } catch (error) {
    const detail = backendLog.trim().slice(-2500) || "无后端日志";
    dialog.showErrorBox(
      "PressCheck Studio 启动失败",
      `${error.message}\n\n${detail}`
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
