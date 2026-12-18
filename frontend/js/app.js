(() => {
  let selectedSource = null;
  let allSources = [];

  const el = {
    summaryBadge: document.getElementById("registrySummaryBadge"),
    resolverRate: document.getElementById("resolverRateText"),
    search: document.getElementById("searchInput"),
    province: document.getElementById("provinceFilter"),
    category: document.getElementById("categoryFilter"),
    status: document.getElementById("statusFilter"),
    videoPanel: document.getElementById("videoPanel"),
    mobileBackBtn: document.getElementById("mobileBackBtn"),
    activeTitle: document.getElementById("activeSourceTitle"),
    connBadge: document.getElementById("connectionBadge"),
    resMeta: document.getElementById("resolutionMeta"),
    startBtn: document.getElementById("startBtn"),
    stopBtn: document.getElementById("stopBtn"),
    reconnectBtn: document.getElementById("reconnectBtn"),
    checkAllBtn: document.getElementById("checkAllBtn"),
    confSlider: document.getElementById("confSlider"),
    confVal: document.getElementById("confVal"),
    iouSlider: document.getElementById("iouSlider"),
    iouVal: document.getElementById("iouVal"),
    applyConfigBtn: document.getElementById("applyConfigBtn"),
    exportCsvBtn: document.getElementById("exportCsvBtn"),
    saveLogBtn: document.getElementById("saveLogBtn"),
    expNameInput: document.getElementById("expNameInput"),
    addSourceModal: document.getElementById("addSourceModal"),
    addSourceForm: document.getElementById("addSourceForm"),
    manualModal: document.getElementById("manualSourceModal"),
    manualForm: document.getElementById("manualSourceForm"),
  };

  function setStatusBadge(statusText) {
    el.connBadge.textContent = statusText;
    el.connBadge.className = "badge";
    if (statusText === "Connected") el.connBadge.classList.add("badge-green");
    else if (statusText === "Connecting") el.connBadge.classList.add("badge-yellow");
    else if (["Stream unavailable", "Invalid source", "Connection timeout", "Stream interrupted"].includes(statusText)) {
      el.connBadge.classList.add("badge-red");
    } else {
      el.connBadge.classList.add("badge-grey");
    }
  }

  function currentDetectionCfg() {
    return {
      detection_enabled: document.getElementById("detEnabled").value === "true",
      model_weights: document.getElementById("modelWeights").value,
      confidence_threshold: parseFloat(el.confSlider.value),
      iou_threshold: parseFloat(el.iouSlider.value),
      input_resolution: parseInt(document.getElementById("imgszSelect").value, 10),
      frame_interval: parseInt(document.getElementById("intervalInput").value, 10) || 1,
      device: "auto",
    };
  }

  async function refreshSources() {
    const filters = {
      search: el.search.value.trim(),
      province: el.province.value,
      category: el.category.value,
      status: el.status.value,
    };
    const sources = await Api.getSources(filters);
    if (!filters.search && !filters.province && !filters.category && !filters.status) {
      allSources = sources;
      populateProvinceDropdown(allSources);
    }
    MapController.renderMarkers(sources);
  }

  function populateProvinceDropdown(sources) {
    const current = el.province.value;
    const provinces = [...new Set(sources.map((s) => s.province))].sort();
    el.province.innerHTML = '<option value="">All Provinces</option>';
    provinces.forEach((p) => {
      const opt = document.createElement("option");
      opt.value = p;
      opt.textContent = p;
      if (p === current) opt.selected = true;
      el.province.appendChild(opt);
    });
  }

  async function startSelectedSource(src) {
    selectedSource = src;
    el.activeTitle.textContent = `${src.name} (${src.city})`;
    el.videoPanel.classList.add("mobile-sheet-open");
    MapController.focusSource(src);
    setStatusBadge("Connecting");
    PlayerController.showUnresolved("Resolving portal stream...", src.portal_url);

    try {
      const res = await Api.startStream({
        source_id: src.id,
        ...currentDetectionCfg(),
      });
      setStatusBadge(res.status || "Disconnected");
      el.resMeta.textContent = `Resolution: ${res.resolution_type || "--"}`;

      if (res.started && res.resolution_type === "iframe_embed" && res.resolved_url) {
        PlayerController.showIframe(res.resolved_url);
      } else if (res.started) {
        PlayerController.showBackendMjpeg();
      } else {
        PlayerController.showUnresolved(
          res.message || "Stream unresolved or unavailable.",
          res.portal_url || src.portal_url
        );
      }
      await refreshSources();
    } catch (err) {
      setStatusBadge("Stream unavailable");
      PlayerController.showUnresolved(`Error: ${err.message}`, src.portal_url);
    }
  }

  async function pollStatus() {
    try {
      const st = await Api.getStatus();
      const reg = st.registry_summary || {};
      el.summaryBadge.textContent = `${reg.connected_count || 0} online / ${reg.total_registered || 0} registered`;
      el.resolverRate.textContent = `Resolver success: ${reg.resolver_success_rate_pct ?? 0}% (${reg.resolved_count || 0}/${reg.checked_count || 0} checked)`;

      if (st.active_source_name) {
        el.activeTitle.textContent = st.active_source_name;
      }
      setStatusBadge(st.connection_status || "Disconnected");

      if (st.performance) {
        const p = st.performance;
        document.getElementById("mProcFps").textContent = p.processing_fps.toFixed(1);
        document.getElementById("mAvgFps").textContent = p.average_processing_fps.toFixed(1);
        document.getElementById("mSrcFps").textContent = p.source_video_fps.toFixed(1);
        document.getElementById("mInfFps").textContent = p.model_inference_fps.toFixed(1);
        document.getElementById("mInfLat").textContent = `${p.inference_latency_ms.toFixed(1)} ms`;
        document.getElementById("mRetLat").textContent = `${p.frame_retrieval_latency_ms.toFixed(1)} ms`;
        document.getElementById("mRes").textContent = `${p.frame_width}x${p.frame_height}`;
        document.getElementById("mUptime").textContent = `${p.stream_uptime_sec.toFixed(1)} s`;
        document.getElementById("mSys").textContent = `${p.cpu_percent.toFixed(0)}% / ${p.ram_used_mb.toFixed(0)} MB`;
      }

      const c = st.counts || {};
      const byCls = c.counts_by_class || {};
      document.getElementById("cTotal").textContent = c.total_detections_in_frame ?? 0;
      document.getElementById("cCar").textContent = byCls.car ?? 0;
      document.getElementById("cMotorcycle").textContent = byCls.motorcycle ?? 0;
      document.getElementById("cBus").textContent = byCls.bus ?? 0;
      document.getElementById("cTruck").textContent = byCls.truck ?? 0;
      document.getElementById("cBicycle").textContent = byCls.bicycle ?? 0;
      document.getElementById("cPerson").textContent = byCls.person ?? 0;

      document.getElementById("supportedClassesText").textContent =
        st.supported_classes && st.supported_classes.length
          ? `Classes: ${st.supported_classes.join(", ")}`
          : "Classes: --";

      const logBox = document.getElementById("logBox");
      if (st.logs && st.logs.length) {
        logBox.innerHTML = [...st.logs]
          .reverse()
          .map((l) => `[${l.timestamp}] <strong>${l.level}</strong> (${l.logger}): ${l.message}`)
          .join("<br>");
      }
    } catch (_) {
      // Ignore transient poll errors during server reload
    }
  }

  function wireEvents() {
    [el.search, el.province, el.category, el.status].forEach((input) => {
      input.addEventListener("input", refreshSources);
      input.addEventListener("change", refreshSources);
    });

    el.confSlider.addEventListener("input", () => {
      el.confVal.textContent = parseFloat(el.confSlider.value).toFixed(2);
    });
    el.iouSlider.addEventListener("input", () => {
      el.iouVal.textContent = parseFloat(el.iouSlider.value).toFixed(2);
    });

    el.mobileBackBtn.addEventListener("click", () => {
      el.videoPanel.classList.remove("mobile-sheet-open");
    });

    el.startBtn.addEventListener("click", () => {
      if (selectedSource) startSelectedSource(selectedSource);
    });

    el.stopBtn.addEventListener("click", async () => {
      await Api.stopStream();
      PlayerController.reset();
      setStatusBadge("Disconnected");
      await refreshSources();
    });

    el.reconnectBtn.addEventListener("click", async () => {
      const res = await Api.reconnectStream();
      setStatusBadge(res.status || "Disconnected");
      if (res.reconnected) PlayerController.showBackendMjpeg();
    });

    el.checkAllBtn.addEventListener("click", async () => {
      el.checkAllBtn.disabled = true;
      el.checkAllBtn.textContent = "Checking...";
      try {
        await Api.checkAllSources();
        await refreshSources();
      } finally {
        el.checkAllBtn.disabled = false;
        el.checkAllBtn.textContent = "Check All Portals";
      }
    });

    el.applyConfigBtn.addEventListener("click", async () => {
      await Api.updateDetectionConfig(currentDetectionCfg());
    });

    el.exportCsvBtn.addEventListener("click", async () => {
      const res = await Api.exportCsv(el.expNameInput.value || "baseline");
      alert(res.exported ? `Exported: ${res.file}` : res.message);
    });

    el.saveLogBtn.addEventListener("click", async () => {
      const res = await Api.saveExperimentLog(el.expNameInput.value || "baseline");
      alert(res.saved ? `Saved: ${res.file}` : res.message);
    });

    // Add Source modal
    document.getElementById("openAddSourceBtn").addEventListener("click", () => el.addSourceModal.showModal());
    document.getElementById("cancelAddSource").addEventListener("click", () => el.addSourceModal.close());
    el.addSourceForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(el.addSourceForm);
      await Api.addSource({
        name: fd.get("name"),
        city: fd.get("city"),
        province: fd.get("province"),
        category: fd.get("category"),
        portal_url: fd.get("portal_url"),
        latitude: parseFloat(fd.get("latitude")),
        longitude: parseFloat(fd.get("longitude")),
      });
      el.addSourceForm.reset();
      el.addSourceModal.close();
      await refreshSources();
    });

    // Manual Input modal
    document.getElementById("openManualBtn").addEventListener("click", () => el.manualModal.showModal());
    document.getElementById("cancelManual").addEventListener("click", () => el.manualModal.close());
    el.manualForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      selectedSource = null;
      const sourceType = document.getElementById("manualType").value;
      const manualValue = document.getElementById("manualValue").value;
      el.manualModal.close();
      el.videoPanel.classList.add("mobile-sheet-open");
      const res = await Api.startStream({
        source_type: sourceType,
        manual_value: manualValue,
        ...currentDetectionCfg(),
      });
      setStatusBadge(res.status || "Disconnected");
      if (res.started) {
        PlayerController.showBackendMjpeg();
      } else {
        PlayerController.showUnresolved(res.message || "Unable to open manual source.", null);
      }
    });
  }

  document.addEventListener("DOMContentLoaded", async () => {
    MapController.init("map", startSelectedSource);
    wireEvents();
    await refreshSources();
    await pollStatus();
    setInterval(pollStatus, 1000);
  });
})();
