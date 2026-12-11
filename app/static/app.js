(function () {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const statusRank = { fail: 0, warn: 1, info: 2, pass: 3 };
  const statusLabel = { fail: "FAIL", warn: "WARN", pass: "PASS", info: "INFO" };

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes)) return "";
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / 1024 / 1024).toFixed(1) + " MB";
  }

  function setStatus(element, message, kind) {
    element.className = "status-line" + (kind ? " " + kind : "");
    element.textContent = message;
  }

  function setupDropzone(labelId, inputId, hintId, defaultHint) {
    const label = $("#" + labelId);
    const input = $("#" + inputId);
    const hint = $("#" + hintId);

    const update = () => {
      const file = input.files && input.files[0];
      hint.textContent = file
        ? file.name + " · " + formatBytes(file.size)
        : defaultHint;
    };

    ["dragenter", "dragover"].forEach((event) => {
      label.addEventListener(event, (e) => {
        e.preventDefault();
        label.classList.add("is-dragover");
      });
    });

    ["dragleave", "dragend", "drop"].forEach((event) => {
      label.addEventListener(event, (e) => {
        e.preventDefault();
        label.classList.remove("is-dragover");
      });
    });

    label.addEventListener("drop", (e) => {
      const files = e.dataTransfer && e.dataTransfer.files;
      if (files && files.length) {
        input.files = files;
        update();
      }
    });

    input.addEventListener("change", update);
    return { input, update, hint };
  }

  const pdfDrop = setupDropzone(
    "pdfDrop",
    "pdfFile",
    "pdfFileName",
    "支持多页 PDF · 最大 60MB"
  );
  const imageDrop = setupDropzone(
    "imageDrop",
    "imageFile",
    "imageFileName",
    "PNG / JPG / WEBP · 建议用于 Logo、线条稿、扁平插画"
  );

  const preflightForm = $("#preflightForm");
  const preflightBtn = $("#preflightBtn");
  const preflightStatus = $("#preflightStatus");
  const preflightResult = $("#preflightResult");
  const exportReportBtn = $("#exportReportBtn");
  let lastReport = null;

  preflightForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const file = pdfDrop.input.files && pdfDrop.input.files[0];
    if (!file) {
      setStatus(preflightStatus, "请先选择 PDF 文件", "error");
      return;
    }
    if (file.size > 60 * 1024 * 1024) {
      setStatus(preflightStatus, "文件超过 60MB，请先压缩", "error");
      return;
    }

    const formData = new FormData();
    formData.append("file", file);
    formData.append("bleed_mm", $("#bleedMm").value || "3");
    formData.append("min_dpi", $("#minDpi").value || "300");
    formData.append("safe_margin_mm", $("#safeMarginMm").value || "3");
    formData.append("min_font_pt", $("#minFontPt").value || "6");
    formData.append("min_stroke_pt", $("#minStrokePt").value || "0.25");
    formData.append("max_total_ink", $("#maxTotalInk").value || "300");

    preflightBtn.disabled = true;
    setStatus(preflightStatus, "正在解析 PDF 页面框、字体与图片…", "loading");

    try {
      const response = await fetch("/api/preflight", { method: "POST", body: formData });
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload.detail || "检查失败");
      }
      renderPreflight(payload);
      setStatus(
        preflightStatus,
        payload.summary.passed
          ? "检查完成 · 无阻断性错误"
          : "检查完成 · 存在需要修复的错误",
        payload.summary.passed ? "" : "error"
      );
    } catch (error) {
      setStatus(preflightStatus, error.message || "检查失败", "error");
    } finally {
      preflightBtn.disabled = false;
    }
  });

  function renderPreflight(report) {
    lastReport = report;
    const summary = report.summary;
    $("#scoreValue").textContent = String(summary.score);
    $("#errorCount").textContent = String(summary.errors);
    $("#warnCount").textContent = String(summary.warnings);
    $("#infoCount").textContent = String(summary.infos);

    const verdict = $("#verdict");
    verdict.textContent = summary.passed ? "可交付" : "需修复";
    verdict.className = "verdict " + (summary.passed ? "pass" : "fail");

    const profile = report.profile;
    $("#reportMeta").textContent =
      report.filename +
      " · " + report.pages + " 页 · " + formatBytes(report.size_bytes) +
      " · 出血阈值 " + profile.bleed_mm + "mm" +
      " · 图片阈值 " + profile.min_image_dpi + "dpi" +
      " · 安全边距 " + profile.safe_margin_mm + "mm";

    const list = $("#checkList");
    list.replaceChildren();

    const sorted = [...report.checks].sort(
      (a, b) => (statusRank[a.status] ?? 9) - (statusRank[b.status] ?? 9)
    );

    sorted.forEach((check) => {
      const details = document.createElement("details");
      details.className = "check-row";

      const summaryEl = document.createElement("summary");
      const chip = document.createElement("span");
      chip.className = "status-chip " + check.status;
      chip.textContent = statusLabel[check.status] || check.status.toUpperCase();
      const title = document.createElement("span");
      title.className = "check-title";
      title.textContent = check.title;
      const page = document.createElement("span");
      page.className = "check-page";
      page.textContent = check.page ? "P" + check.page : "DOC";
      summaryEl.append(chip, title, page);

      const body = document.createElement("div");
      body.className = "check-body";

      const message = document.createElement("p");
      message.className = "check-message";
      message.textContent = check.message;
      body.appendChild(message);

      if (check.fix) {
        const fix = document.createElement("p");
        fix.className = "check-fix";
        fix.textContent = "建议：" + check.fix;
        body.appendChild(fix);
      }

      const raw = document.createElement("pre");
      raw.textContent = JSON.stringify(check.details || {}, null, 2);
      body.appendChild(raw);

      details.append(summaryEl, body);
      list.appendChild(details);
    });

    preflightResult.hidden = false;
  }

  exportReportBtn.addEventListener("click", () => {
    if (!lastReport) return;
    const blob = new Blob([JSON.stringify(lastReport, null, 2)], {
      type: "application/json;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = lastReport.filename.replace(/\.[^.]+$/, "") + "_report.json";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  const vectorForm = $("#vectorForm");
  const vectorBtn = $("#vectorBtn");
  const vectorStatus = $("#vectorStatus");
  const vectorResult = $("#vectorResult");
  const svgPreview = $("#svgPreview");
  const vectorMeta = $("#vectorMeta");
  const downloadBtn = $("#downloadBtn");
  let currentSvg = "";
  let currentName = "vector.svg";

  vectorForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const file = imageDrop.input.files && imageDrop.input.files[0];
    if (!file) {
      setStatus(vectorStatus, "请先选择位图文件", "error");
      return;
    }
    if (file.size > 25 * 1024 * 1024) {
      setStatus(vectorStatus, "文件超过 25MB，请先压缩", "error");
      return;
    }

    const formData = new FormData(vectorForm);
    formData.set("file", file);

    vectorBtn.disabled = true;
    setStatus(vectorStatus, "正在描摹路径并拟合曲线…", "loading");

    try {
      const response = await fetch("/api/vectorize", { method: "POST", body: formData });
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload.detail || "矢量化失败");
      }
      renderVector(payload, file.name);
      setStatus(vectorStatus, "生成完成 · 可预览或下载 SVG");
    } catch (error) {
      setStatus(vectorStatus, error.message || "矢量化失败", "error");
    } finally {
      vectorBtn.disabled = false;
    }
  });

  function renderVector(payload, sourceName) {
    currentSvg = payload.svg;
    currentName = sourceName.replace(/\.[^.]+$/, "") + ".svg";
    svgPreview.src =
      "data:image/svg+xml;charset=utf-8," + encodeURIComponent(currentSvg);
    const meta = payload.metadata;
    vectorMeta.textContent =
      "引擎 " + meta.engine +
      " · 预设 " + meta.preset +
      " · 源图 " + meta.source_width + "×" + meta.source_height +
      " · 描摹 " + meta.traced_width + "×" + meta.traced_height +
      " · 路径 " + meta.path_count +
      " · SVG " + formatBytes(meta.svg_size_bytes) +
      " · 耗时 " + meta.elapsed_ms + "ms";
    vectorResult.hidden = false;
  }

  downloadBtn.addEventListener("click", () => {
    if (!currentSvg) return;
    const blob = new Blob([currentSvg], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = currentName;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  fetch("/api/engines")
    .then((response) => (response.ok ? response.json() : null))
    .then((info) => {
      if (info && info.version) {
        imageDrop.hint.title = "VTracer " + info.version;
      }
    })
    .catch(() => {});

  const pluginGrid = $("#pluginGrid");
  const pluginLabels = {
    builtin: "已内置",
    ready: "已就绪",
    "not-installed": "未安装",
    reference: "参考",
  };

  function renderPlugins(plugins) {
    pluginGrid.replaceChildren();
    plugins.forEach((plugin) => {
      const card = document.createElement("article");
      card.className = "plugin-card";

      const top = document.createElement("div");
      top.className = "plugin-top";
      const name = document.createElement("span");
      name.className = "plugin-name";
      name.textContent = plugin.name;
      const badge = document.createElement("span");
      badge.className = "plugin-badge " + plugin.status;
      badge.textContent = pluginLabels[plugin.status] || plugin.status;
      top.append(name, badge);

      const meta = document.createElement("p");
      meta.className = "plugin-meta";
      meta.textContent = [
        plugin.category,
        plugin.license,
        plugin.version ? "v" + plugin.version : "",
      ].filter(Boolean).join(" · ");

      const cap = document.createElement("p");
      cap.className = "plugin-cap";
      cap.textContent = plugin.capability;

      const note = document.createElement("p");
      note.className = "plugin-note";
      note.textContent = plugin.note || "";

      const link = document.createElement("a");
      link.className = "plugin-link";
      link.href = plugin.repo;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = plugin.repo.replace("https://", "");

      card.append(top, meta, cap, note, link);
      pluginGrid.appendChild(card);
    });
  }

  fetch("/api/plugins")
    .then((response) => (response.ok ? response.json() : []))
    .then(renderPlugins)
    .catch(() => {
      pluginGrid.textContent = "插件状态读取失败";
    });
})();
