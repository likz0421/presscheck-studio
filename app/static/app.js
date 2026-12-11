(function () {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const statusOrder = { 错误: 0, 警告: 1, 提示: 2, 通过: 3 };
  const statusText = { fail: "错误", warn: "警告", pass: "通过", info: "提示" };
  const MAX_SIZE = 500 * 1024 * 1024;

  let currentFile = null;
  let lastReport = null;
  let currentSvg = "";
  let currentPdfBlob = null;
  let currentPrintBlob = null;
  let sourceObjectUrl = null;

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes)) return "";
    if (bytes < 1024) return bytes + " 字节";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / 1024 / 1024).toFixed(1) + " MB";
  }

  function setStatus(message, kind) {
    const el = $("#status");
    el.className = "status" + (kind ? " " + kind : "");
    el.textContent = message;
  }

  function detectMode(file) {
    const name = (file.name || "").toLowerCase();
    const type = (file.type || "").toLowerCase();
    if (name.endsWith(".pdf") || type === "application/pdf") return "preflight";
    if (type.startsWith("image/")) return "printpdf";
    return "preflight";
  }

  function activeMode() {
    const selected = $("#taskMode").value;
    return selected === "auto" ? detectMode(currentFile) : selected;
  }

  const modeNotes = {
    preflight: "检查出血、字体、图片精度、色彩与页面框，并给出数码机交付结论。",
    printpdf: "按 300 DPI 与出血生成印刷 PDF。照片走这里，不要强行矢量化。",
    vectorize: "只适合 Logo、图标、线条稿与色块图。照片请改用“图片转印刷 PDF”。",
  };

  function updateSettings() {
    const mode = activeMode();
    $("#pdfSettings").hidden = mode !== "preflight";
    $("#printSettings").hidden = mode !== "printpdf";
    $("#imageSettings").hidden = mode !== "vectorize";
    $("#modeNote").textContent = modeNotes[mode] || modeNotes.preflight;
  }

  function handleFile(file) {
    if (!file) return;
    currentFile = file;
    $("#fileBadge").textContent = "已选择";
    $("#fileTitle").textContent = file.name;
    $("#fileHint").textContent =
      formatBytes(file.size) +
      (file.size > MAX_SIZE ? " · 超过 500MB 上限" : " · 可以开始处理");
    if ($("#taskMode").value === "auto") {
      const mode = detectMode(file);
      $("#fileHint").textContent +=
        mode === "preflight" ? " · 已识别为 PDF" : " · 已识别为图片，默认生成印刷 PDF";
    }
    updateSettings();
    setStatus("文件已就绪，点击“开始处理”");
    $("#resultCard").hidden = true;
  }

  const dropZone = $("#dropZone");
  const fileInput = $("#fileInput");

  ["dragenter", "dragover"].forEach((event) =>
    dropZone.addEventListener(event, (e) => {
      e.preventDefault();
      dropZone.classList.add("dragging");
    })
  );
  ["dragleave", "dragend", "drop"].forEach((event) =>
    dropZone.addEventListener(event, (e) => {
      e.preventDefault();
      dropZone.classList.remove("dragging");
    })
  );
  dropZone.addEventListener("drop", (e) => {
    const files = e.dataTransfer && e.dataTransfer.files;
    if (files && files.length) handleFile(files[0]);
  });
  fileInput.addEventListener("change", () => handleFile(fileInput.files[0]));
  $("#taskMode").addEventListener("change", updateSettings);

  async function postForm(url, formData) {
    const response = await fetch(url, { method: "POST", body: formData });
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || "处理失败");
      return payload;
    }
    if (!response.ok) throw new Error("处理失败：" + response.status);
    return response.blob();
  }

  $("#taskForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!currentFile) {
      setStatus("请先选择文件", "error");
      return;
    }
    if (currentFile.size > MAX_SIZE) {
      setStatus("文件超过 500MB 上限，请先拆分或压缩", "error");
      return;
    }
    const mode = activeMode();
    const formData = new FormData();
    formData.append("file", currentFile);

    if (mode === "preflight") {
      formData.append("bleed_mm", $("#bleedMm").value);
      formData.append("min_dpi", $("#minDpi").value);
      formData.append("safe_margin_mm", $("#safeMarginMm").value);
      formData.append("min_font_pt", $("#minFontPt").value);
      formData.append("min_stroke_pt", $("#minStrokePt").value);
      formData.append("max_total_ink", $("#maxTotalInk").value);
    } else if (mode === "printpdf") {
      formData.append("dpi", $("#printDpi").value);
      formData.append("bleed_mm", $("#printBleed").value);
      formData.append("cmyk", $("#printCmyk").value);
    } else {
      formData.append("engine", $("#engine").value);
      formData.append("preset", $("#preset").value);
      formData.append("max_side", $("#maxSide").value);
      formData.append("threshold", $("#threshold").value);
      formData.append("enhance", "1");
      formData.append("background", $("#background").value);
    }

    $("#startBtn").disabled = true;
    const loadingText = {
      preflight: "正在检查 PDF…",
      printpdf: "正在生成印刷 PDF…",
      vectorize: "正在增强并矢量化图片…",
    };
    setStatus(loadingText[mode], "loading");

    try {
      if (mode === "printpdf") {
        const response = await fetch("/api/delivery/image-to-pdf", {
          method: "POST",
          body: formData,
        });
        if (!response.ok) {
          const error = await response.json();
          throw new Error(error.detail || "生成失败");
        }
        await renderDelivery(response);
      } else {
        const result = await postForm(
          mode === "preflight" ? "/api/preflight" : "/api/vectorize",
          formData
        );
        if (mode === "preflight") {
          renderReport(result);
        } else {
          await renderImage(result);
        }
      }
      setStatus("处理完成");
    } catch (error) {
      setStatus(error.message || "处理失败", "error");
    } finally {
      $("#startBtn").disabled = false;
    }
  });

  function renderReport(report) {
    lastReport = report;
    const summary = report.summary;
    $("#scoreValue").textContent = summary.score;
    $("#errorCount").textContent = summary.errors;
    $("#warnCount").textContent = summary.warnings;
    $("#passCount").textContent = summary.infos;
    const verdict = $("#verdict");
    verdict.textContent = summary.passed ? "可交付" : "需修复";
    verdict.className = "verdict " + (summary.passed ? "pass" : "fail");
    $("#reportMeta").textContent =
      report.filename +
      " · " + report.pages + " 页 · " + formatBytes(report.size_bytes) +
      " · 出血阈值 " + report.profile.bleed_mm + " 毫米" +
      " · 安全边距 " + report.profile.safe_margin_mm + " 毫米";

    const make = (tag, className, text) => {
      const element = document.createElement(tag);
      if (className) element.className = className;
      if (text) element.textContent = text;
      return element;
    };

    const list = $("#checkList");
    list.replaceChildren();
    const digital = report.checks.find((item) => item.id === "digital_press");
    const summaryCard = make("div", "plain-summary");
    summaryCard.appendChild(make("h3", "", "给印厂的中文结论"));
    summaryCard.appendChild(
      make("p", "", digital ? digital.message : "检查已完成，请查看下方结论。")
    );
    if (digital && digital.fix) {
      summaryCard.appendChild(make("p", "fix", "处理建议：" + digital.fix));
    }
    list.appendChild(summaryCard);

    const groups = { fail: [], warn: [], pass: [], info: [] };
    report.checks.forEach((item) => {
      if (item.id === "digital_press") return;
      if (groups[item.status]) groups[item.status].push(item);
    });

    [
      ["fail", "必须先改"],
      ["warn", "建议确认"],
      ["pass", "已通过"],
      ["info", "提示"],
    ].forEach(([status, label]) => {
      const items = groups[status];
      if (!items.length) return;
      const section = make("section", "plain-section");
      section.appendChild(make("h3", "", label + "（" + items.length + "项）"));
      items.forEach((check) => {
        const item = make("div", "plain-item");
        item.appendChild(
          make(
            "strong",
            "",
            check.title + (check.page ? " · 第 " + check.page + " 页" : "")
          )
        );
        item.appendChild(make("p", "", check.message));
        if (check.fix) item.appendChild(make("p", "fix", "建议：" + check.fix));
        const raw = document.createElement("details");
        raw.className = "raw";
        raw.appendChild(make("summary", "", "查看技术数据"));
        raw.appendChild(
          make("pre", "", JSON.stringify(check.details || {}, null, 2))
        );
        item.appendChild(raw);
        section.appendChild(item);
      });
      list.appendChild(section);
    });

    $("#reportResult").hidden = false;
    $("#imageResult").hidden = true;
    $("#deliveryResult").hidden = true;
    $("#resultCard").hidden = false;
  }

  async function renderImage(payload) {
    currentSvg = payload.svg;
    currentPdfBlob = null;
    const meta = payload.metadata;
    if (sourceObjectUrl) URL.revokeObjectURL(sourceObjectUrl);
    sourceObjectUrl = URL.createObjectURL(currentFile);
    $("#sourcePreview").src = sourceObjectUrl;
    $("#svgPreview").src =
      "data:image/svg+xml;charset=utf-8," + encodeURIComponent(currentSvg);

    $("#imageMeta").textContent =
      "识别结果：" + meta.detected_type +
      " · 处理引擎：" + (meta.engine === "vtracer" ? "内置引擎" : meta.engine) +
      (meta.enhanced ? " · 已启用低清增强" : " · 未启用增强") +
      " · 源图 " + meta.source_width + "×" + meta.source_height +
      " · 路径数 " + meta.path_count +
      " · 耗时 " + meta.elapsed_ms + " 毫秒\n" + meta.preprocess_note;

    $("#reportResult").hidden = true;
    $("#imageResult").hidden = false;
    $("#deliveryResult").hidden = true;
    $("#resultCard").hidden = false;
  }

  async function renderDelivery(response) {
    currentPrintBlob = await response.blob();
    const raw = response.headers.get("x-delivery-report") || "";
    let report = {};
    try {
      report = JSON.parse(decodeURIComponent(raw));
    } catch (_) {
      report = {};
    }
    const url = URL.createObjectURL(currentPrintBlob);
    $("#pdfPreview").src = url;
    const notes = (report.notes || []).join("\n");
    $("#deliveryMeta").textContent =
      "成品尺寸：" +
      (report.trim_size_mm || []).join(" × ") +
      " 毫米 · 出血：" +
      (report.bleed_mm ?? "—") +
      " 毫米 · 精度：" +
      (report.dpi ?? "—") +
      " DPI\n" +
      notes;
    $("#reportResult").hidden = true;
    $("#imageResult").hidden = true;
    $("#deliveryResult").hidden = false;
    $("#resultCard").hidden = false;
  }

  function downloadBlob(blob, name) {
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = name;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  $("#exportBtn").addEventListener("click", () => {
    if (!lastReport) return;
    downloadBlob(
      new Blob([JSON.stringify(lastReport, null, 2)], { type: "application/json" }),
      lastReport.filename.replace(/\.[^.]+$/, "") + "_检查报告.json"
    );
  });

  $("#downloadSvgBtn").addEventListener("click", () => {
    if (!currentSvg) return;
    downloadBlob(
      new Blob([currentSvg], { type: "image/svg+xml" }),
      (currentFile ? currentFile.name.replace(/\.[^.]+$/, "") : "矢量图") + ".svg"
    );
  });

  $("#downloadPrintPdfBtn").addEventListener("click", () => {
    if (!currentPrintBlob) return;
    downloadBlob(
      currentPrintBlob,
      (currentFile ? currentFile.name.replace(/\.[^.]+$/, "") : "印刷文件") + "_印刷.pdf"
    );
  });

  $("#downloadPdfBtn").addEventListener("click", async () => {
    if (!currentSvg) return;
    if (!currentPdfBlob) {
      const svgFile = new File([currentSvg], "vector.svg", { type: "image/svg+xml" });
      const pdfForm = new FormData();
      pdfForm.append("file", svgFile);
      currentPdfBlob = await postForm("/api/svg/to-pdf", pdfForm);
    }
    downloadBlob(
      currentPdfBlob,
      (currentFile ? currentFile.name.replace(/\.[^.]+$/, "") : "矢量图") + ".pdf"
    );
  });

  async function fetchPlugins() {
    const response = await fetch("/api/plugins");
    return response.ok ? response.json() : [];
  }

  function renderPlugins(plugins) {
    const grid = $("#pluginGrid");
    const stateText = {
      builtin: "已内置",
      ready: "已就绪",
      "not-installed": "未安装",
      reference: "参考项目",
    };
    grid.replaceChildren();
    plugins.forEach((plugin) => {
      const card = document.createElement("article");
      card.className = "plugin-card";
      const head = document.createElement("div");
      head.className = "plugin-head";
      const name = document.createElement("span");
      name.className = "plugin-name";
      name.textContent = plugin.name;
      const state = document.createElement("span");
      state.className = "plugin-state " + plugin.status;
      state.textContent = stateText[plugin.status] || plugin.status;
      head.append(name, state);

      const cap = document.createElement("p");
      cap.className = "plugin-cap";
      cap.textContent = plugin.capability;
      const license = document.createElement("p");
      license.className = "plugin-license";
      license.textContent = plugin.license + " · " + plugin.category;

      const actions = document.createElement("div");
      actions.className = "plugin-actions";
      if (plugin.status === "not-installed" && plugin.kind === "python") {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = "一键安装";
        button.addEventListener("click", () => installPlugin(plugin.id, button));
        actions.appendChild(button);
      } else if (plugin.status === "not-installed" && plugin.kind === "cli") {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = "复制安装命令";
        button.addEventListener("click", async () => {
          const info = await fetch(
            "/api/plugins/install-info?plugin_id=" + encodeURIComponent(plugin.id)
          ).then((r) => r.json());
          await navigator.clipboard.writeText(info.command);
          button.textContent = "已复制";
          setTimeout(() => (button.textContent = "复制安装命令"), 1500);
        });
        actions.appendChild(button);
      }
      const link = document.createElement("a");
      link.href = plugin.repo;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = "查看项目";
      actions.appendChild(link);

      card.append(head, cap, license, actions);
      grid.appendChild(card);
    });
  }

  async function installPlugin(pluginId, button) {
    button.disabled = true;
    button.textContent = "安装中…";
    const form = new FormData();
    form.append("plugin_id", pluginId);
    form.append("mirror", $("#mirrorSelect").value);
    try {
      const result = await postForm("/api/plugins/install", form);
      button.textContent = result.success ? "安装完成" : "安装失败";
      if (!result.success) alert(result.output.slice(-1000));
      renderPlugins(await fetchPlugins());
    } catch (error) {
      button.textContent = "安装失败";
      alert(error.message);
    }
  }

  $("#installAllBtn").addEventListener("click", async () => {
    const button = $("#installAllBtn");
    button.disabled = true;
    button.textContent = "正在安装…";
    const plugins = await fetchPlugins();
    const missing = plugins.filter(
      (p) => p.kind === "python" && p.status === "not-installed"
    );
    for (const plugin of missing) {
      const form = new FormData();
      form.append("plugin_id", plugin.id);
      form.append("mirror", $("#mirrorSelect").value);
      await postForm("/api/plugins/install", form);
    }
    button.textContent = missing.length ? "安装完成" : "都已安装";
    renderPlugins(await fetchPlugins());
    button.disabled = false;
  });

  fetchPlugins().then(renderPlugins).catch(() => {
    $("#pluginGrid").textContent = "插件状态读取失败";
  });
})();
