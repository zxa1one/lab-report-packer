(function () {
  "use strict";

  const state = {
    data: null,
    filter: "all",
    search: "",
    auditTab: "missing",
    syncTimer: null,
    themeMode: "auto", // auto | light | dark
    lastItemSignature: "",
    prevStats: { total: null, included: null, attention: null, duplicates: null },
  };

  const $ = (id) => document.getElementById(id);

  // DOM 引用
  const els = {
    envBadge: $("envBadge"),
    themeSegmented: $("themeSegmented"),
    btnRescan: $("btnRescan"),
    btnShutdown: $("btnShutdown"),
    inputClassName: $("inputClassName"),
    inputExpName: $("inputExpName"),
    sidebarZipPreview: $("sidebarZipPreview"),
    rosterCard: $("rosterCard"),
    rosterEmptyState: $("rosterEmptyState"),
    rosterLoadedState: $("rosterLoadedState"),
    rosterCountText: $("rosterCountText"),
    rosterSourceText: $("rosterSourceText"),
    btnPickRoster: $("btnPickRoster"),
    btnPasteRoster: $("btnPasteRoster"),
    btnClearRoster: $("btnClearRoster"),
    rosterFileInput: $("rosterFileInput"),
    inputNameTemplate: $("inputNameTemplate"),
    templatePresets: $("templatePresets"),
    selectSortMode: $("selectSortMode"),
    chkParseDoc: $("chkParseDoc"),
    chkWrapFolder: $("chkWrapFolder"),
    chkIncludeSummary: $("chkIncludeSummary"),
    inputIdRegex: $("inputIdRegex"),
    chkRecursive: $("chkRecursive"),
    reportDropzone: $("reportDropzone"),
    dropzoneEmpty: $("dropzoneEmpty"),
    dropzoneCompact: $("dropzoneCompact"),
    currentSourcePath: $("currentSourcePath"),
    btnPickReportsDir: $("btnPickReportsDir"),
    btnPickReportsDir2: $("btnPickReportsDir2"),
    btnSelectFiles: $("btnSelectFiles"),
    btnSelectFiles2: $("btnSelectFiles2"),
    btnClearReports: $("btnClearReports"),
    reportFilesInput: $("reportFilesInput"),
    statTotal: $("statTotal"),
    statIncluded: $("statIncluded"),
    statAttention: $("statAttention"),
    statAttentionCard: $("statAttentionCard"),
    statDuplicates: $("statDuplicates"),
    statDupCard: $("statDupCard"),
    statRoster: $("statRoster"),
    statRosterCard: $("statRosterCard"),
    auditPanel: $("auditPanel"),
    auditTabs: $("auditTabs"),
    auditBody: $("auditBody"),
    badgeMissingCount: $("badgeMissingCount"),
    badgeDupCount: $("badgeDupCount"),
    badgeExtraCount: $("badgeExtraCount"),
    btnCopyMissing: $("btnCopyMissing"),
    filterPills: $("filterPills"),
    searchInput: $("searchInput"),
    chkSelectAll: $("chkSelectAll"),
    reportTableBody: $("reportTableBody"),
    outputDirText: $("outputDirText"),
    btnPickOutputDir: $("btnPickOutputDir"),
    inputZipName: $("inputZipName"),
    btnRevealZip: $("btnRevealZip"),
    btnDownloadZip: $("btnDownloadZip"),
    btnPackZip: $("btnPackZip"),
    pasteModal: $("pasteModal"),
    pasteRosterTextarea: $("pasteRosterTextarea"),
    btnClosePasteModal: $("btnClosePasteModal"),
    btnCancelPaste: $("btnCancelPaste"),
    btnConfirmPaste: $("btnConfirmPaste"),
    toastContainer: $("toastContainer"),
    loadingOverlay: $("loadingOverlay"),
    loadingText: $("loadingText"),
  };

  /* ==========================================================================
     Apple 分段滑动指示器引擎
     ========================================================================== */
  function positionSlider(container, sliderSelector, activeSelector) {
    if (!container) return;
    const slider = container.querySelector(sliderSelector);
    const activeEl = container.querySelector(activeSelector);
    if (!slider || !activeEl) return;

    const width = activeEl.offsetWidth;
    if (width <= 0) return;

    slider.style.width = `${width}px`;
    slider.style.transform = `translateX(${activeEl.offsetLeft}px)`;
    if (!slider.classList.contains("ready")) {
      requestAnimationFrame(() => slider.classList.add("ready"));
    }
  }

  function refreshAllSliders() {
    positionSlider(els.themeSegmented, ".seg-thumb", ".seg-btn.active");
    positionSlider(els.filterPills, ".pill-slider", ".filter-pill.active");
    positionSlider(els.auditTabs, ".tab-slider", ".audit-tab.active");
  }

  /* ==========================================================================
     浅色 / 深色 / 自动跟随系统主题管理
     ========================================================================== */
  const darkMediaQuery = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  let themeAnimTimer = null;

  function resolveTheme(mode) {
    if (mode === "dark") return "dark";
    if (mode === "light") return "light";
    return darkMediaQuery && darkMediaQuery.matches ? "dark" : "light";
  }

  function applyTheme(mode, { animate = false, persistBackend = false } = {}) {
    const validMode = ["auto", "light", "dark"].includes(mode) ? mode : "auto";
    state.themeMode = validMode;
    const resolved = resolveTheme(validMode);

    if (animate) {
      document.documentElement.classList.add("theme-animating");
      clearTimeout(themeAnimTimer);
      themeAnimTimer = setTimeout(() => {
        document.documentElement.classList.remove("theme-animating");
      }, 380);
    }

    document.documentElement.dataset.theme = resolved;
    document.documentElement.dataset.themeMode = validMode;

    try {
      localStorage.setItem("lrp_theme", validMode);
    } catch (_) {}

    if (els.themeSegmented) {
      els.themeSegmented.querySelectorAll(".seg-btn").forEach((btn) => {
        const isActive = btn.dataset.themeMode === validMode;
        btn.classList.toggle("active", isActive);
        btn.setAttribute("aria-checked", isActive ? "true" : "false");
      });
      positionSlider(els.themeSegmented, ".seg-thumb", ".seg-btn.active");
    }

    if (persistBackend) {
      apiJson("/api/config", "POST", { theme: validMode }).catch(() => {});
    }
  }

  /* ==========================================================================
     Toast & 平滑进出加载/弹窗动画
     ========================================================================== */
  function showToast(message, type = "info", duration = 3200) {
    const div = document.createElement("div");
    div.className = `toast toast-${type}`;
    div.textContent = message;
    els.toastContainer.appendChild(div);
    setTimeout(() => {
      div.classList.add("toast-leaving");
      setTimeout(() => div.remove(), 280);
    }, duration);
  }

  let loadingHideTimer = null;
  function setLoading(visible, text = "正在处理...") {
    els.loadingText.textContent = text;
    clearTimeout(loadingHideTimer);
    if (visible) {
      els.loadingOverlay.classList.remove("hidden");
      requestAnimationFrame(() => els.loadingOverlay.classList.add("is-open"));
    } else {
      els.loadingOverlay.classList.remove("is-open");
      loadingHideTimer = setTimeout(() => {
        if (!els.loadingOverlay.classList.contains("is-open")) {
          els.loadingOverlay.classList.add("hidden");
        }
      }, 240);
    }
  }

  let modalHideTimer = null;
  function openPasteModal() {
    clearTimeout(modalHideTimer);
    els.pasteRosterTextarea.value = "";
    els.pasteModal.classList.remove("hidden");
    requestAnimationFrame(() => els.pasteModal.classList.add("is-open"));
    setTimeout(() => els.pasteRosterTextarea.focus(), 80);
  }

  function closePasteModal() {
    els.pasteModal.classList.remove("is-open");
    modalHideTimer = setTimeout(() => {
      if (!els.pasteModal.classList.contains("is-open")) {
        els.pasteModal.classList.add("hidden");
      }
    }, 280);
  }

  function pulseStatValue(el) {
    if (!el) return;
    const host = el.closest(".stat-value") || el;
    host.classList.remove("value-pop");
    void host.offsetWidth;
    host.classList.add("value-pop");
  }

  async function apiJson(url, method = "GET", body = null) {
    const opts = { method, headers: {} };
    if (body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const resp = await fetch(url, opts);
    const data = await resp.json();
    if (!resp.ok || data.ok === false) {
      throw new Error(data.error || `请求失败 (${resp.status})`);
    }
    return data;
  }

  function formatSize(bytes) {
    if (!bytes && bytes !== 0) return "";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function statusLabel(status) {
    switch (status) {
      case "ok":
        return "正常";
      case "missing_id":
        return "未识别学号";
      case "missing_name":
        return "缺少姓名";
      case "duplicate":
        return "重复已选";
      case "not_in_roster":
        return "名单外";
      default:
        return status || "正常";
    }
  }

  function syncInputsFromState(d) {
    const cfg = d.config || {};
    const active = document.activeElement;

    if (active !== els.inputClassName) els.inputClassName.value = cfg.class_name || "";
    if (active !== els.inputExpName) els.inputExpName.value = cfg.experiment_name || "";
    if (active !== els.inputNameTemplate) els.inputNameTemplate.value = cfg.name_template || "{学号}_{姓名}_{实验名}";
    if (active !== els.inputIdRegex) els.inputIdRegex.value = cfg.id_regex || "";
    if (active !== els.inputZipName) els.inputZipName.value = d.zip_filename || "";

    els.selectSortMode.value = cfg.sort_mode || "id_asc";
    els.chkParseDoc.checked = cfg.parse_doc_content !== false;
    els.chkWrapFolder.checked = cfg.wrap_in_folder !== false;
    els.chkIncludeSummary.checked = Boolean(cfg.include_summary_in_zip);
    els.chkRecursive.checked = d.recursive_scan !== false;

    els.sidebarZipPreview.textContent = d.zip_filename || "实验报告汇总.zip";
    els.outputDirText.textContent = d.output_dir || "";
    els.outputDirText.title = d.output_dir || "";

    const curTpl = (cfg.name_template || "").trim();
    els.templatePresets.querySelectorAll(".chip").forEach((chip) => {
      chip.classList.toggle("active", chip.dataset.tpl === curTpl);
    });
  }

  function renderRoster(d) {
    const count = (d.roster || []).length;
    if (count > 0) {
      els.rosterEmptyState.classList.add("hidden");
      els.rosterLoadedState.classList.remove("hidden");
      els.rosterCountText.textContent = `已导入 ${count} 人`;
      els.rosterSourceText.textContent = d.roster_source || "";
      els.rosterSourceText.title = d.roster_source || "";
    } else {
      els.rosterEmptyState.classList.remove("hidden");
      els.rosterLoadedState.classList.add("hidden");
    }
  }

  function renderDropzone(d) {
    const hasItems = (d.items || []).length > 0;
    const hasSource = Boolean(d.reports_dir || d.using_uploads || hasItems);
    els.dropzoneEmpty.classList.toggle("hidden", hasSource);
    els.dropzoneCompact.classList.toggle("hidden", !hasSource);

    if (d.reports_dir) {
      els.currentSourcePath.textContent = d.reports_dir;
      els.currentSourcePath.title = d.reports_dir;
    } else if (d.using_uploads) {
      els.currentSourcePath.textContent = `已拖入/上传 ${(d.items || []).length} 份实验报告（也可继续拖入替换）`;
      els.currentSourcePath.title = "";
    }
  }

  function renderStatsAndAudit(d) {
    const s = d.summary || {};
    const total = s.total_files || 0;
    const included = s.included_files || 0;
    const attentionCount = (s.unrecognized_count || 0) + (s.missing_name_count || 0) + (s.extra_count || 0);
    const duplicates = s.duplicate_group_count || 0;

    els.statTotal.textContent = total;
    els.statIncluded.textContent = included;
    els.statAttention.textContent = attentionCount;
    els.statDuplicates.textContent = duplicates;

    if (state.prevStats.total !== null && (state.prevStats.total !== total || state.prevStats.included !== included)) {
      pulseStatValue(els.statTotal);
    }
    if (state.prevStats.attention !== null && state.prevStats.attention !== attentionCount) {
      pulseStatValue(els.statAttention);
    }
    if (state.prevStats.duplicates !== null && state.prevStats.duplicates !== duplicates) {
      pulseStatValue(els.statDuplicates);
    }
    state.prevStats = { total, included, attention: attentionCount, duplicates };

    els.statAttentionCard.classList.toggle("has-danger", (s.unrecognized_count || 0) > 0);
    els.statAttentionCard.classList.toggle(
      "has-warn",
      (s.unrecognized_count || 0) === 0 && attentionCount > 0
    );
    els.statDupCard.classList.toggle("has-warn", duplicates > 0);

    if (s.has_roster) {
      els.statRoster.innerHTML = `${s.submitted_count || 0} <small>/ 未交 ${s.missing_count || 0} 人</small>`;
      els.statRosterCard.classList.toggle("has-warn", (s.missing_count || 0) > 0 && total > 0);
    } else {
      els.statRoster.innerHTML = `<small>未导入名单</small>`;
      els.statRosterCard.classList.remove("has-warn");
    }

    const missingList = s.missing_students || [];
    const dupGroups = s.duplicate_groups || [];
    const extraFiles = s.extra_files || [];

    els.badgeMissingCount.textContent = missingList.length;
    els.badgeDupCount.textContent = dupGroups.length;
    els.badgeExtraCount.textContent = extraFiles.length;

    const shouldShowAudit =
      total > 0 && (missingList.length > 0 || dupGroups.length > 0 || extraFiles.length > 0);

    els.auditPanel.classList.toggle("hidden", !shouldShowAudit);
    els.btnCopyMissing.classList.toggle("hidden", !s.has_roster || missingList.length === 0);

    if (!shouldShowAudit) return;

    if (state.auditTab === "missing" && missingList.length === 0) {
      if (dupGroups.length > 0) state.auditTab = "duplicates";
      else if (extraFiles.length > 0) state.auditTab = "extras";
    }

    document.querySelectorAll(".audit-tab").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === state.auditTab);
    });
    requestAnimationFrame(() => positionSlider(els.auditTabs, ".tab-slider", ".audit-tab.active"));

    if (state.auditTab === "missing") {
      if (!s.has_roster) {
        els.auditBody.innerHTML = `<span style="color:var(--text-muted)">导入班级名单后即可自动核对未提交同学。</span>`;
      } else if (missingList.length === 0) {
        els.auditBody.innerHTML = `<span style="color:var(--success);font-weight:600">全员已提交！无未交同学。</span>`;
      } else {
        els.auditBody.innerHTML = `<div class="missing-chips">${missingList
          .map(
            (stu, idx) =>
              `<span class="missing-chip" style="animation-delay:${Math.min(idx, 12) * 20}ms">${escapeHtml(stu.student_id)} ${escapeHtml(stu.name)}</span>`
          )
          .join("")}</div>`;
      }
    } else if (state.auditTab === "duplicates") {
      if (dupGroups.length === 0) {
        els.auditBody.innerHTML = `<span style="color:var(--text-muted)">未检测到重复提交。</span>`;
      } else {
        els.auditBody.innerHTML = dupGroups
          .map(
            (g) =>
              `<div class="dup-item"><strong>${escapeHtml(g.student_id)} ${escapeHtml(g.student_name)}</strong>：共提交 ${g.total_count} 份（已选 ${g.included_count} 份） — ${g.files
                .map(escapeHtml)
                .join(" / ")}</div>`
          )
          .join("");
      }
    } else {
      if (extraFiles.length === 0) {
        els.auditBody.innerHTML = `<span style="color:var(--text-muted)">无名单外提交文件。</span>`;
      } else {
        els.auditBody.innerHTML = extraFiles
          .map(
            (ex) =>
              `<div class="dup-item"><strong>${escapeHtml(ex.student_id)} ${escapeHtml(ex.student_name)}</strong> — 原文件：${escapeHtml(ex.original_name)}</div>`
          )
          .join("");
      }
    }
  }

  function getFilteredItems(items) {
    const q = state.search.trim().toLowerCase();
    return items.filter((item) => {
      if (state.filter === "attention") {
        if (!["missing_id", "missing_name", "not_in_roster", "duplicate"].includes(item.status)) {
          return false;
        }
      } else if (state.filter === "duplicate") {
        if (!item.is_duplicate) return false;
      } else if (state.filter === "skipped") {
        if (item.included) return false;
      }

      if (q) {
        const hay = `${item.student_id} ${item.student_name} ${item.original_name} ${item.preview_name}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function renderTable(d) {
    const items = d.items || [];
    const filtered = getFilteredItems(items);

    const allIncluded = items.length > 0 && items.every((x) => x.included);
    els.chkSelectAll.checked = allIncluded;
    els.chkSelectAll.indeterminate = !allIncluded && items.some((x) => x.included);

    els.btnPackZip.disabled = (d.summary?.included_files || 0) === 0;
    const hasLastZip = Boolean(d.last_zip_path);
    els.btnRevealZip.classList.toggle("hidden", !hasLastZip);
    els.btnDownloadZip.classList.toggle("hidden", !hasLastZip);

    if (items.length === 0) {
      state.lastItemSignature = "";
      els.reportTableBody.innerHTML = `<tr class="empty-row"><td colspan="7">请先选择实验报告文件夹或将 Word / PDF 文件拖拽到上方区域</td></tr>`;
      return;
    }

    if (filtered.length === 0) {
      state.lastItemSignature = `empty:${state.filter}:${state.search}`;
      els.reportTableBody.innerHTML = `<tr class="empty-row"><td colspan="7">当前筛选条件下没有匹配的报告文件</td></tr>`;
      return;
    }

    const sig = `${state.filter}|${filtered.map((x) => x.id).join(",")}`;
    const shouldAnimateRows = sig !== state.lastItemSignature;
    state.lastItemSignature = sig;

    let includedSeq = 0;
    const seqMap = new Map();
    items.forEach((it) => {
      if (it.included) {
        includedSeq += 1;
        seqMap.set(it.id, includedSeq);
      }
    });

    const rowsHtml = filtered
      .map((item, idx) => {
        const rowClass = [
          !item.included ? "row-skipped" : "",
          item.status === "missing_id" ? "row-missing-id" : "",
          shouldAnimateRows ? "row-animate" : "",
        ]
          .filter(Boolean)
          .join(" ");

        const rowStyle = shouldAnimateRows ? ` style="--row-i:${Math.min(idx, 12)}"` : "";
        const extLabel = (item.extension || "").replace(".", "").toUpperCase() || "FILE";
        const extClass = `ext-${(item.extension || "").replace(".", "").toLowerCase()}`;
        const seqText = item.included ? String(seqMap.get(item.id) || "").padStart(2, "0") : "—";

        const sourceLine = item.duplicate_note ? item.duplicate_note : item.source || "";
        const previewHtml = item.included
          ? `<span class="preview-code">${escapeHtml(item.preview_name)}</span>`
          : `<span class="preview-skipped">已跳过（不打包）</span>`;

        return `
          <tr class="${rowClass}" data-id="${escapeHtml(item.id)}"${rowStyle}>
            <td class="col-check">
              <input type="checkbox" class="row-check" ${item.included ? "checked" : ""} />
            </td>
            <td class="col-seq">${seqText}</td>
            <td class="col-id">
              <input
                type="text"
                class="cell-input input-sid ${!item.student_id ? "input-empty-warn" : ""}"
                value="${escapeHtml(item.student_id)}"
                placeholder="手动输入学号"
              />
            </td>
            <td class="col-name">
              <input
                type="text"
                class="cell-input input-sname ${item.student_id && !item.student_name ? "input-empty-warn" : ""}"
                value="${escapeHtml(item.student_name)}"
                placeholder="输入姓名"
              />
            </td>
            <td class="col-status">
              <span class="status-tag status-${escapeHtml(item.status)}">${statusLabel(item.status)}</span>
              <span class="source-sub" title="${escapeHtml(sourceLine)}">${escapeHtml(sourceLine)}</span>
            </td>
            <td class="col-orig">
              <div class="orig-file-wrap">
                <div class="orig-file-top">
                  <span class="ext-pill ${extClass}">${escapeHtml(extLabel)}</span>
                  <span class="truncate" title="${escapeHtml(item.original_name)}">${escapeHtml(item.original_name)}</span>
                </div>
                <span class="file-meta">${formatSize(item.size_bytes)} · ${escapeHtml(item.mtime_str)}</span>
              </div>
            </td>
            <td class="col-preview">${previewHtml}</td>
          </tr>
        `;
      })
      .join("");

    els.reportTableBody.innerHTML = rowsHtml;
  }

  function renderAll(d) {
    state.data = d;
    const cap = d.capabilities || {};
    if (cap.pdf_engine) {
      const pdfHint = cap.pdf_engine === "builtin" ? "纯本地引擎" : `增强引擎(${cap.pdf_engine})`;
      els.envBadge.textContent = `本地离线运行 · ${pdfHint}`;
    }
    syncInputsFromState(d);
    renderRoster(d);
    renderDropzone(d);
    renderStatsAndAudit(d);
    renderTable(d);
  }

  async function refreshState() {
    const res = await apiJson("/api/state");
    const savedTheme = res.state?.config?.theme;
    if (savedTheme && ["auto", "light", "dark"].includes(savedTheme)) {
      applyTheme(savedTheme, { animate: false, persistBackend: false });
    }
    renderAll(res.state);
    requestAnimationFrame(refreshAllSliders);
  }

  function scheduleConfigSync(extraPayload = {}, immediate = false) {
    clearTimeout(state.syncTimer);
    const runner = async () => {
      try {
        const payload = {
          class_name: els.inputClassName.value,
          experiment_name: els.inputExpName.value,
          name_template: els.inputNameTemplate.value,
          sort_mode: els.selectSortMode.value,
          parse_doc_content: els.chkParseDoc.checked,
          wrap_in_folder: els.chkWrapFolder.checked,
          include_summary_in_zip: els.chkIncludeSummary.checked,
          id_regex: els.inputIdRegex.value,
          recursive_scan: els.chkRecursive.checked,
          ...extraPayload,
        };
        const res = await apiJson("/api/config", "POST", payload);
        renderAll(res.state);
      } catch (err) {
        showToast(err.message, "error");
      }
    };
    if (immediate) runner();
    else state.syncTimer = setTimeout(runner, 240);
  }

  // 递归展开拖拽文件夹中的所有 File
  async function collectDroppedFiles(dataTransfer) {
    const files = [];
    const items = dataTransfer.items ? Array.from(dataTransfer.items) : [];

    async function walkEntry(entry) {
      if (!entry) return;
      if (entry.isFile) {
        await new Promise((resolve) => {
          entry.file(
            (file) => {
              files.push(file);
              resolve();
            },
            () => resolve()
          );
        });
      } else if (entry.isDirectory) {
        const reader = entry.createReader();
        const readBatch = () =>
          new Promise((resolve) => {
            reader.readEntries(
              async (entries) => {
                if (!entries || entries.length === 0) {
                  resolve();
                  return;
                }
                for (const child of entries) {
                  await walkEntry(child);
                }
                await readBatch();
                resolve();
              },
              () => resolve()
            );
          });
        await readBatch();
      }
    }

    if (items.length > 0 && typeof items[0].webkitGetAsEntry === "function") {
      for (const item of items) {
        const entry = item.webkitGetAsEntry();
        if (entry) {
          await walkEntry(entry);
        } else {
          const f = item.getAsFile();
          if (f) files.push(f);
        }
      }
    } else if (dataTransfer.files) {
      files.push(...Array.from(dataTransfer.files));
    }
    return files;
  }

  async function uploadReportFiles(fileList) {
    const valid = Array.from(fileList).filter((f) => {
      const name = (f.name || "").toLowerCase();
      if (name.startsWith("~$") || name.startsWith("._") || name.startsWith(".")) return false;
      return name.endsWith(".docx") || name.endsWith(".doc") || name.endsWith(".pdf");
    });

    if (valid.length === 0) {
      showToast("未检测到 Word (.docx/.doc) 或 PDF (.pdf) 文件", "warn");
      return;
    }

    setLoading(true, `正在导入并识别 ${valid.length} 份实验报告...`);
    try {
      for (let i = 0; i < valid.length; i++) {
        const file = valid[i];
        const url = `/api/upload-report?filename=${encodeURIComponent(file.name)}&reset=${i === 0 ? 1 : 0}`;
        const resp = await fetch(url, {
          method: "POST",
          headers: { "Content-Type": "application/octet-stream" },
          body: file,
        });
        if (!resp.ok) {
          const err = await resp.json().catch(() => ({}));
          throw new Error(err.error || `上传失败：${file.name}`);
        }
      }
      const res = await apiJson("/api/rescan", "POST", {});
      renderAll(res.state);
      showToast(`已导入并识别 ${res.state.items.length} 份报告`, "success");
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      setLoading(false);
    }
  }

  async function uploadRosterFile(file) {
    setLoading(true, `正在解析班级名单：${file.name}...`);
    try {
      const resp = await fetch(`/api/upload-roster?filename=${encodeURIComponent(file.name)}`, {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: file,
      });
      const data = await resp.json();
      if (!resp.ok || data.ok === false) {
        throw new Error(data.error || "名单导入失败");
      }
      renderAll(data.state);
      showToast(`已成功导入 ${data.state.roster.length} 名同学`, "success");
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      setLoading(false);
    }
  }

  async function pickReportsDir() {
    setLoading(true, "请在弹出的系统窗口中选择实验报告文件夹...");
    try {
      const res = await apiJson("/api/pick-reports-dir", "POST", {});
      if (!res.cancelled) {
        renderAll(res.state);
        showToast(`已扫描 ${res.state.items.length} 份实验报告`, "success");
      }
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      setLoading(false);
    }
  }

  async function copyMissingList() {
    const d = state.data;
    if (!d || !d.summary || !d.summary.missing_students || d.summary.missing_students.length === 0) {
      showToast("当前没有未提交同学", "info");
      return;
    }
    const cls = d.config?.class_name || "";
    const exp = d.config?.experiment_name || "本次实验";
    const titlePrefix = cls ? `【${cls} ${exp}】` : `【${exp}】`;
    const missing = d.summary.missing_students;
    const lines = [
      `${titlePrefix}以下 ${missing.length} 位同学尚未提交实验报告，请尽快提交：`,
      ...missing.map((s) => `${s.student_id} ${s.name}`),
    ];
    const text = lines.join("\n");

    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement("textarea");
        ta.value = text;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      showToast(`已复制 ${missing.length} 位未交同学催交名单，可直接粘贴到班级群`, "success");
    } catch (err) {
      showToast("复制失败，请手动复制", "error");
    }
  }

  function setFilter(nextFilter) {
    state.filter = nextFilter;
    els.filterPills.querySelectorAll(".filter-pill").forEach((p) => {
      p.classList.toggle("active", p.dataset.filter === nextFilter);
    });
    positionSlider(els.filterPills, ".pill-slider", ".filter-pill.active");
    if (state.data) renderTable(state.data);
  }

  // 事件绑定
  function bindEvents() {
    // 主题切换器
    if (els.themeSegmented) {
      els.themeSegmented.addEventListener("click", (e) => {
        const btn = e.target.closest(".seg-btn");
        if (!btn) return;
        applyTheme(btn.dataset.themeMode, { animate: true, persistBackend: true });
      });
    }

    // 实时跟随系统深色/浅色切换
    if (darkMediaQuery) {
      const onSystemThemeChange = () => {
        if (state.themeMode === "auto") {
          applyTheme("auto", { animate: true, persistBackend: false });
        }
      };
      if (typeof darkMediaQuery.addEventListener === "function") {
        darkMediaQuery.addEventListener("change", onSystemThemeChange);
      } else if (typeof darkMediaQuery.addListener === "function") {
        darkMediaQuery.addListener(onSystemThemeChange);
      }
    }

    window.addEventListener("resize", () => requestAnimationFrame(refreshAllSliders));

    // 配置联动
    els.inputClassName.addEventListener("input", () => scheduleConfigSync());
    els.inputExpName.addEventListener("input", () => scheduleConfigSync());
    els.inputNameTemplate.addEventListener("input", () => scheduleConfigSync());
    els.inputIdRegex.addEventListener("input", () => scheduleConfigSync());
    els.inputZipName.addEventListener("input", () =>
      scheduleConfigSync({ zip_filename: els.inputZipName.value })
    );

    els.selectSortMode.addEventListener("change", () => scheduleConfigSync({}, true));
    els.chkWrapFolder.addEventListener("change", () => scheduleConfigSync({}, true));
    els.chkIncludeSummary.addEventListener("change", () => scheduleConfigSync({}, true));
    els.chkParseDoc.addEventListener("change", () => scheduleConfigSync({}, true));
    els.chkRecursive.addEventListener("change", () => scheduleConfigSync({}, true));

    // 模板预设
    els.templatePresets.addEventListener("click", (e) => {
      const btn = e.target.closest(".chip");
      if (!btn) return;
      els.inputNameTemplate.value = btn.dataset.tpl;
      scheduleConfigSync({}, true);
    });

    // 点击变量标签快速插入模板
    document.querySelectorAll(".var-hint code").forEach((codeEl) => {
      codeEl.addEventListener("click", () => {
        const tag = codeEl.textContent.trim();
        const cur = els.inputNameTemplate.value;
        const sep = cur && !cur.endsWith("_") && !cur.endsWith("-") ? "_" : "";
        els.inputNameTemplate.value = `${cur}${sep}${tag}`;
        scheduleConfigSync({}, true);
      });
    });

    // 选择报告文件夹 / 文件
    els.btnPickReportsDir.addEventListener("click", pickReportsDir);
    els.btnPickReportsDir2.addEventListener("click", pickReportsDir);

    const openFileChooser = () => {
      els.reportFilesInput.value = "";
      els.reportFilesInput.click();
    };
    els.btnSelectFiles.addEventListener("click", openFileChooser);
    els.btnSelectFiles2.addEventListener("click", openFileChooser);
    els.reportFilesInput.addEventListener("change", (e) => {
      if (e.target.files && e.target.files.length > 0) {
        uploadReportFiles(e.target.files);
      }
    });

    // 拖拽报告文件/文件夹
    ["dragenter", "dragover"].forEach((ev) => {
      els.reportDropzone.addEventListener(ev, (e) => {
        e.preventDefault();
        els.reportDropzone.classList.add("drag-over");
      });
    });
    ["dragleave", "drop"].forEach((ev) => {
      els.reportDropzone.addEventListener(ev, (e) => {
        e.preventDefault();
        els.reportDropzone.classList.remove("drag-over");
      });
    });
    els.reportDropzone.addEventListener("drop", async (e) => {
      const files = await collectDroppedFiles(e.dataTransfer);
      if (files.length > 0) {
        await uploadReportFiles(files);
      }
    });

    // 清空报告
    els.btnClearReports.addEventListener("click", async () => {
      const res = await apiJson("/api/clear-reports", "POST", {});
      renderAll(res.state);
      showToast("已清空当前报告列表", "info");
    });

    // 重新识别
    els.btnRescan.addEventListener("click", async () => {
      if (!state.data || (state.data.items || []).length === 0) {
        showToast("请先导入实验报告文件", "warn");
        return;
      }
      setLoading(true, "正在重新识别学号、姓名与文档正文...");
      try {
        const res = await apiJson("/api/rescan", "POST", {});
        renderAll(res.state);
        showToast("重新识别完成", "success");
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    // 班级名单导入 / 粘贴 / 拖拽 / 清空
    els.btnPickRoster.addEventListener("click", async () => {
      setLoading(true, "请在弹出的窗口中选择班级名单文件...");
      try {
        const res = await apiJson("/api/pick-roster", "POST", {});
        if (!res.cancelled) {
          renderAll(res.state);
          showToast(`已导入 ${res.state.roster.length} 名同学`, "success");
        }
      } catch (err) {
        els.rosterFileInput.value = "";
        els.rosterFileInput.click();
      } finally {
        setLoading(false);
      }
    });

    els.rosterFileInput.addEventListener("change", (e) => {
      if (e.target.files && e.target.files[0]) {
        uploadRosterFile(e.target.files[0]);
      }
    });

    ["dragenter", "dragover"].forEach((ev) => {
      els.rosterCard.addEventListener(ev, (e) => {
        e.preventDefault();
        els.rosterCard.classList.add("drag-over");
      });
    });
    ["dragleave", "drop"].forEach((ev) => {
      els.rosterCard.addEventListener(ev, (e) => {
        e.preventDefault();
        els.rosterCard.classList.remove("drag-over");
      });
    });
    els.rosterCard.addEventListener("drop", async (e) => {
      const file = e.dataTransfer?.files?.[0];
      if (file) {
        await uploadRosterFile(file);
      }
    });

    els.btnClearRoster.addEventListener("click", async () => {
      const res = await apiJson("/api/clear-roster", "POST", {});
      renderAll(res.state);
      showToast("已清空班级名单", "info");
    });

    // 粘贴名单弹窗
    els.btnPasteRoster.addEventListener("click", openPasteModal);
    els.btnClosePasteModal.addEventListener("click", closePasteModal);
    els.btnCancelPaste.addEventListener("click", closePasteModal);
    els.pasteModal.addEventListener("click", (e) => {
      if (e.target === els.pasteModal) closePasteModal();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && els.pasteModal.classList.contains("is-open")) {
        closePasteModal();
      }
    });
    els.btnConfirmPaste.addEventListener("click", async () => {
      const text = els.pasteRosterTextarea.value.trim();
      if (!text) {
        showToast("请先粘贴名单内容", "warn");
        return;
      }
      setLoading(true, "正在解析粘贴的名单...");
      try {
        const res = await apiJson("/api/roster-text", "POST", { text });
        renderAll(res.state);
        closePasteModal();
        showToast(`已成功导入 ${res.state.roster.length} 名同学`, "success");
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    // 统计卡片快捷筛选
    document.querySelectorAll(".stat-card[data-filter]").forEach((card) => {
      card.addEventListener("click", () => setFilter(card.dataset.filter));
    });

    // 核对板标签切换
    document.querySelectorAll(".audit-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        state.auditTab = tab.dataset.tab;
        if (state.data) renderStatsAndAudit(state.data);
      });
    });
    els.btnCopyMissing.addEventListener("click", copyMissingList);

    // 表格筛选与搜索
    els.filterPills.addEventListener("click", (e) => {
      const btn = e.target.closest(".filter-pill");
      if (!btn) return;
      setFilter(btn.dataset.filter);
    });
    els.searchInput.addEventListener("input", () => {
      state.search = els.searchInput.value;
      if (state.data) renderTable(state.data);
    });

    // 全选 / 取消全选
    els.chkSelectAll.addEventListener("change", async () => {
      if (!state.data) return;
      const checked = els.chkSelectAll.checked;
      for (const item of state.data.items || []) {
        if (item.included !== checked) {
          const res = await apiJson("/api/update-item", "POST", {
            id: item.id,
            included: checked,
          });
          state.data = res.state;
        }
      }
      renderAll(state.data);
    });

    // 表格行内编辑
    els.reportTableBody.addEventListener("change", async (e) => {
      const tr = e.target.closest("tr[data-id]");
      if (!tr) return;
      const id = tr.dataset.id;

      try {
        if (e.target.classList.contains("row-check")) {
          const res = await apiJson("/api/update-item", "POST", {
            id,
            included: e.target.checked,
          });
          renderAll(res.state);
        } else if (e.target.classList.contains("input-sid")) {
          const res = await apiJson("/api/update-item", "POST", {
            id,
            student_id: e.target.value,
          });
          renderAll(res.state);
        } else if (e.target.classList.contains("input-sname")) {
          const res = await apiJson("/api/update-item", "POST", {
            id,
            student_name: e.target.value,
          });
          renderAll(res.state);
        }
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    els.reportTableBody.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && e.target.classList.contains("cell-input")) {
        e.target.blur();
      }
    });

    // 选择输出文件夹
    els.btnPickOutputDir.addEventListener("click", async () => {
      try {
        const res = await apiJson("/api/pick-output-dir", "POST", {});
        if (!res.cancelled) {
          renderAll(res.state);
          showToast("已更改压缩包保存位置", "success");
        }
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    // 一键排序打包
    els.btnPackZip.addEventListener("click", async () => {
      if (!state.data || (state.data.summary?.included_files || 0) === 0) {
        showToast("请先勾选至少一份要打包的实验报告", "warn");
        return;
      }
      setLoading(true, "正在按学号排序并生成 ZIP 压缩包...");
      try {
        const res = await apiJson("/api/pack", "POST", {
          class_name: els.inputClassName.value,
          experiment_name: els.inputExpName.value,
          name_template: els.inputNameTemplate.value,
          sort_mode: els.selectSortMode.value,
          wrap_in_folder: els.chkWrapFolder.checked,
          include_summary_in_zip: els.chkIncludeSummary.checked,
          zip_filename: els.inputZipName.value,
        });
        renderAll(res.state);
        els.btnDownloadZip.href = res.download_url;
        els.btnPackZip.classList.remove("pack-success-pulse");
        void els.btnPackZip.offsetWidth;
        els.btnPackZip.classList.add("pack-success-pulse");
        showToast(
          `打包成功！已将 ${res.packed_count} 份报告保存为 ${res.zip_name}`,
          "success",
          5000
        );
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    // 打开所在文件夹
    els.btnRevealZip.addEventListener("click", async () => {
      try {
        await apiJson("/api/reveal", "POST", { path: state.data?.last_zip_path || "" });
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    // 退出程序（适配浅色/深色主题）
    els.btnShutdown.addEventListener("click", async () => {
      try {
        await apiJson("/api/shutdown", "POST", {});
      } catch (_) {}
      document.body.innerHTML =
        '<div style="display:flex;height:100vh;align-items:center;justify-content:center;font-family:var(--font-sans);color:var(--text);background:var(--bg);flex-direction:column;gap:8px;"><h2 style="margin:0;font-weight:600;">程序已安全退出</h2><p style="margin:0;font-size:13px;color:var(--text-muted);">现在可以直接关闭此窗口。</p></div>';
    });
  }

  async function init() {
    const initialMode = document.documentElement.dataset.themeMode || "auto";
    applyTheme(initialMode, { animate: false, persistBackend: false });
    bindEvents();
    requestAnimationFrame(refreshAllSliders);
    try {
      await refreshState();
    } catch (err) {
      showToast("无法连接到本地服务，请重新启动程序", "error", 6000);
    }
  }

  init();
})();
