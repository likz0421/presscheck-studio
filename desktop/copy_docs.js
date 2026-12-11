const fs = require("fs");
const path = require("path");

const sourceDir = __dirname;
const outputDir = path.join(__dirname, "dist", "win-unpacked");

if (!fs.existsSync(outputDir)) {
  console.error("dist/win-unpacked 不存在，请先运行 electron-builder");
  process.exit(1);
}

for (const name of ["使用说明.txt", "诊断.bat", "安装插件.bat", "install_plugins.py"]) {
  fs.copyFileSync(path.join(sourceDir, name), path.join(outputDir, name));
  console.log(`copied ${name}`);
}
