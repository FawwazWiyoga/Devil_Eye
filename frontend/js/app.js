(() => {
  let selectedSource = null;
  let allSources = [];
  let currentView = "explore";
  let exploreMode = "map";

  const VIEW_TITLES = {
    explore: "Jelajahi Kamera",
    watchlist: "Kamera Pengawasan",
    ai: "Asisten Explainable AI",
    vault: "Vault — Data & Ekspor",
    model: "Pemantauan Kondisi Model",
  };

  let wlHlsInstances = [];
  let wlSnapshotTimers = [];

  const LEGAL_CONTENT = {
    about: {
      title: "About — CCTV Vision",
      html: `
        <p><strong>CCTV Vision</strong> adalah platform pemantauan CCTV publik dan riset Computer Vision (Tugas Akhir Informatika Universitas Andalas) yang menggabungkan sumber resmi terbuka dari Sumatera Barat, Indonesia, serta jaringan lalu lintas global (Singapore LTA, London TfL JamCams, Finland Digitraffic, dan City of Austin Open Data).</p>
        <h4>Tujuan Platform</h4>
        <p>Menyajikan akses peta dunia interaktif, pemantauan multi-kamera yang ringan, analisis kondisi jalan transparan berbasis deteksi kendaraan/orang (Explainable AI), integrasi prakiraan cuaca BMKG, serta evaluasi performa model deteksi objek.</p>
      `,
    },
    privacy: {
      title: "Privacy Policy",
      html: `
        <p>Privasi adalah prinsip utama sistem ini:</p>
        <h4>Tanpa Pengenalan Wajah</h4>
        <p>Model deteksi hanya menghitung kategori umum lalu lintas (mobil, motor, bus, truk, sepeda, dan orang secara agregat). Sistem <strong>tidak</strong> melakukan pengenalan wajah, pembacaan pelat nomor, atau identifikasi individu.</p>
        <h4>Tanpa Penyimpanan Video Mentah</h4>
        <p>Secara default sistem tidak merekam atau menyimpan rekaman CCTV mentah ke disk. Database SQLite lokal hanya menyimpan metrik numerik agregat (jumlah objek, skor kepadatan, dan cuaca).</p>
      `,
    },
    terms: {
      title: "Terms of Use",
      html: `
        <p>Dengan menggunakan dashboard ini, pengguna menyetujui ketentuan berikut:</p>
        <h4>Penggunaan Edukasi & Pemantauan Publik</h4>
        <p>Platform ini ditujukan untuk riset akademik dan pemantauan lalu lintas publik secara bertanggung jawab. Ketersediaan stream bergantung penuh pada server operator resmi masing-masing wilayah.</p>
        <h4>Kejujuran Data</h4>
        <p>Estimasi kemacetan dan prediksi 15–60 menit merupakan keluaran analitik berbasis frame terbaru dan data historis lokal — bukan jaminan mutlak kondisi lapangan.</p>
      `,
    },
    legal: {
      title: "Legal & Data Attribution",
      html: `
        <p>Seluruh kamera yang terintegrasi merupakan portal data terbuka resmi tanpa login, tanpa API key privat, dan tanpa melewati proteksi CAPTCHA/anti-bot:</p>
        <h4>Atribusi Sumber Data</h4>
        <p>• Diskominfo Kota Padang, Bukittinggi, Solok, dan Kab. Pesisir Selatan<br>
        • Badan Meteorologi, Klimatologi, dan Geofisika (BMKG Open Data)<br>
        • Land Transport Authority (LTA) Singapore — Data.gov.sg<br>
        • Transport for London (TfL) JamCams Open Data<br>
        • Fintraffic Digitraffic Finland (CC BY 4.0)<br>
        • City of Austin Open Data Portal<br>
        • Peta dasar: &copy; OpenStreetMap contributors &amp; CARTO</p>
      `,
    },
  };

  const el = {
    appShell: document.getElementById("appShell"),
    sidebarNav: document.getElementById("sidebarNav"),
    sidebarToggleBtn: document.getElementById("sidebarToggleBtn"),
    navBackdrop: document.getElementById("navBackdrop"),
    mobileMenuBtn: document.getElementById("mobileMenuBtn"),
    viewHeading: document.getElementById("viewHeading"),
    workspaceBody: document.getElementById("workspaceBody"),
    aiDock: document.getElementById("aiDock"),
    aiDockForm: document.getElementById("aiDockForm"),
    aiDockInput: document.getElementById("aiDockInput"),
    clock: document.getElementById("liveClock"),
    summaryBadge: document.getElementById("registrySummaryBadge"),
    resolverRate: document.getElementById("resolverRateText"),
    search: document.getElementById("searchInput"),
    province: document.getElementById("provinceFilter"),
    category: document.getElementById("categoryFilter"),
    status: document.getElementById("statusFilter"),
    activeTitle: document.getElementById("activeSourceTitle"),
    connBadge: document.getElementById("connectionBadge"),
    resMeta: document.getElementById("resolutionMeta"),
    startBtn: document.getElementById("startBtn"),
    watchHlsBtn: document.getElementById("watchHlsBtn"),
    stopBtn: document.getElementById("stopBtn"),
    reconnectBtn: document.getElementById("reconnectBtn"),
    syncAllBtn: document.getElementById("syncAllBtn"),
    syncSumbarBtn: document.getElementById("syncSumbarBtn"),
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
    legalModal: document.getElementById("legalModal"),
    regTableBody: document.getElementById("regTableBody"),
    regTableCount: document.getElementById("regTableCount"),
    toastContainer: document.getElementById("toastContainer"),
  };

  function showToast(message, type = "info") {
    const t = document.createElement("div");
    t.className = `toast ${type}`;
    t.textContent = message;
    el.toastContainer.appendChild(t);
    setTimeout(() => t.remove(), 3800);
  }
  window.showToast = showToast;

  function updateClock() {
    try {
      const fmt = new Intl.DateTimeFormat("id-ID", {
        timeZone: "Asia/Jakarta",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
      }).format(new Date());
      el.clock.textContent = `${fmt} WIB`;
    } catch (_) {
      el.clock.textContent = "--:--:-- WIB";
    }
  }

  function setStatusPill(pillEl, statusText) {
    const span = pillEl.querySelector("span:last-child");
    if (span) span.textContent = statusText;
    else pillEl.textContent = statusText;

    pillEl.className = "status-pill";
    if (statusText === "Connected" || statusText.includes("aktif")) pillEl.classList.add("ok");
    else if (statusText === "Connecting") pillEl.classList.add("warn");
    else if (["Stream unavailable", "Invalid source", "Connection timeout", "Stream interrupted"].includes(statusText)) {
      pillEl.classList.add("err");
    }
  }

  function closeMobileNav() {
    el.sidebarNav.classList.remove("open");
    el.navBackdrop.classList.remove("open");
  }

  function toggleSidebarCollapse() {
    const collapsed = el.appShell.classList.toggle("sidebar-collapsed");
    document.body.classList.toggle("sidebar-is-collapsed", collapsed);
    MapController.invalidateSize();
  }

  function switchView(viewId) {
    currentView = viewId;
    el.viewHeading.textContent = VIEW_TITLES[viewId] || "CCTV Vision";
    closeMobileNav();

    document.querySelectorAll(".nav-item").forEach((b) => {
      b.classList.toggle("active", b.dataset.view === viewId);
    });
    document.querySelectorAll(".tab-pane").forEach((p) => {
      p.classList.toggle("active", p.id === `view-${viewId}`);
    });

    const isAi = viewId === "ai";
    el.aiDock.classList.toggle("dock-hidden", isAi);
    el.workspaceBody.classList.toggle("ai-active", isAi);

    if (viewId === "explore") {
      if (exploreMode === "grid") {
        MapController.closeDrawer();
        MultiView.resumeGrid();
      } else {
        MultiView.pauseAll();
        MapController.invalidateSize();
      }
    } else {
      MapController.closeDrawer();
      MultiView.pauseAll();
    }

    if (isAi) AiPanel.onOpen();
    else if (viewId === "watchlist") refreshWatchlist();
    else if (viewId === "vault") refreshVault();
    else if (viewId === "model") refreshHistoryTable();

    if (viewId !== "watchlist") cleanupWatchlistMedia();
  }

  function cleanupWatchlistMedia() {
    wlSnapshotTimers.forEach((t) => clearInterval(t));
    wlSnapshotTimers = [];
    wlHlsInstances.forEach((h) => {
      try { h.destroy(); } catch (_) {}
    });
    wlHlsInstances = [];
  }

  async function addSourceToWatchlist(src) {
    try {
      await Api.addWatchlist(src);
      showToast(`Ditambahkan ke Kamera Pengawasan: ${src.name}`, "ok");
      if (currentView === "watchlist") refreshWatchlist();
    } catch (err) {
      showToast(`Gagal menambahkan: ${err.message}`, "err");
    }
  }

  async function refreshWatchlist() {
    cleanupWatchlistMedia();
    const grid = document.getElementById("wlGrid");
    if (!grid) return;
    try {
      const data = await Api.getWatchlist();
      const items = data.items || [];
      if (!items.length) {
        grid.innerHTML = `<div class="tile-empty"><span>Belum ada kamera di daftar pengawasan</span><span class="panel-meta">Tambahkan dari Peta Dunia (tombol + Pengawasan) atau kolom pencarian di atas</span></div>`;
        return;
      }
      grid.innerHTML = "";
      items.forEach((item) => {
        const tile = document.createElement("div");
        tile.className = "cam-tile";
        tile.innerHTML = `
          <div class="cam-tile-head">
            <div class="cam-tile-title">
              <span class="status-dot" style="background:var(--ok);"></span>
              <span class="cam-tile-name" title="${item.name}">${item.name}</span>
              <span class="cam-tile-city">${item.city}</span>
            </div>
            <div class="cam-tile-actions">
              <button class="btn-icon wl-ai-btn" type="button" title="Inspeksi AI" style="font-size:0.68rem;font-weight:700;width:auto;padding:0 5px;">AI</button>
              <button class="btn-icon wl-rm-btn" type="button" title="Hapus dari Pengawasan">×</button>
            </div>
          </div>
          <div class="cam-tile-stage"></div>
        `;
        const stage = tile.querySelector(".cam-tile-stage");
        const url = item.resolved_stream_url;
        const rtype = item.resolution_type;

        if (url && rtype === "hls") {
          const v = document.createElement("video");
          v.autoplay = true; v.muted = true; v.playsInline = true; v.controls = true;
          stage.appendChild(v);
          const proxyUrl = Api.hlsProxyUrl(url);
          if (window.Hls && Hls.isSupported()) {
            const hls = new Hls({ lowLatencyMode: true, maxBufferLength: 4 });
            hls.loadSource(proxyUrl); hls.attachMedia(v);
            hls.on(Hls.Events.MANIFEST_PARSED, () => v.play().catch(() => {}));
            wlHlsInstances.push(hls);
          } else {
            v.src = proxyUrl;
          }
        } else if (url && rtype === "mp4") {
          const v = document.createElement("video");
          v.src = url; v.autoplay = true; v.muted = true; v.loop = true; v.playsInline = true; v.controls = true;
          stage.appendChild(v);
        } else if (url && rtype === "snapshot") {
          const img = document.createElement("img");
          img.alt = item.name;
          img.style.width = "100%"; img.style.height = "100%"; img.style.objectFit = "cover";
          const reload = () => {
            const sep = url.includes("?") ? "&" : "?";
            img.src = `${url}${sep}_t=${Date.now()}`;
          };
          reload();
          stage.appendChild(img);
          wlSnapshotTimers.push(setInterval(reload, 15000));
        } else {
          stage.innerHTML = `<span class="panel-meta" style="padding:0.6rem;text-align:center;">Klik AI atau portal resmi</span>`;
        }

        tile.querySelector(".wl-rm-btn").addEventListener("click", async () => {
          await Api.removeWatchlist(item.source_id);
          showToast(`Dihapus dari Pengawasan: ${item.name}`, "info");
          refreshWatchlist();
        });
        tile.querySelector(".wl-ai-btn").addEventListener("click", () => {
          const found = allSources.find((s) => s.id === item.source_id) || {
            id: item.source_id,
            name: item.name,
            city: item.city,
            country: item.country,
            portal_url: item.portal_url,
            resolution_type: item.resolution_type,
            resolved_stream_url: item.resolved_stream_url,
          };
          openSourceInModelView(found, true);
        });
        grid.appendChild(tile);
      });
    } catch (_) {}
  }

  async function refreshVault() {
    const tbody = document.getElementById("vaultTableBody");
    if (!tbody) return;
    const cat = document.getElementById("vaultCategoryFilter")?.value || "";
    const q = document.getElementById("vaultSearchInput")?.value.trim() || "";
    try {
      const data = await Api.getVault(cat, q);
      const sum = data.summary || {};
      document.getElementById("vTotal").textContent = sum.total_vault_records ?? 0;
      document.getElementById("vObsTotal").textContent = sum.total_observations ?? 0;
      document.getElementById("vWatchTotal").textContent = sum.watchlist_count ?? 0;
      document.getElementById("vAvgScore").textContent = Number(sum.avg_density_score || 0).toFixed(1);
      const bySt = sum.by_status || {};
      const topSt = Object.entries(bySt).sort((a, b) => b[1] - a[1])[0];
      document.getElementById("vTopStatus").textContent = topSt ? `${topSt[0]} (${topSt[1]})` : "--";

      const items = data.items || [];
      if (!items.length) {
        tbody.innerHTML = '<tr><td colspan="9" style="color:var(--text-muted);">Vault masih kosong. Jalankan analisis AI untuk mengisi otomatis.</td></tr>';
        return;
      }
      tbody.innerHTML = "";
      items.forEach((r) => {
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td class="tabular" style="font-size:0.72rem;color:var(--text-muted);">${String(r.created_at_utc || "").replace("T", " ").slice(0, 19)}</td>
          <td style="font-weight:500;">${r.title}</td>
          <td>${r.city}${r.country && r.country !== "Indonesia" ? `, ${r.country}` : ""}</td>
          <td>${r.status || "-"}</td>
          <td class="tabular">${Number(r.density_score || 0).toFixed(1)}</td>
          <td class="tabular">${r.vehicle_count}</td>
          <td>${r.weather_desc || "-"}</td>
          <td style="font-family:var(--font-mono);font-size:0.7rem;color:var(--text-muted);">${r.model_used || "-"}</td>
          <td><button class="btn btn-sm v-del-btn" type="button">Hapus</button></td>
        `;
        tr.querySelector(".v-del-btn").addEventListener("click", async () => {
          await Api.deleteVaultRecord(r.id);
          refreshVault();
        });
        tbody.appendChild(tr);
      });
    } catch (_) {}
  }

  function switchExploreMode(mode) {
    exploreMode = mode;
    document.querySelectorAll("[data-explore-mode]").forEach((b) => {
      b.classList.toggle("active", b.dataset.exploreMode === mode);
    });
    document.getElementById("explore-grid").classList.toggle("hidden", mode !== "grid");
    document.getElementById("explore-map").classList.toggle("hidden", mode !== "map");

    if (mode === "map") {
      MultiView.pauseAll();
      MapController.invalidateSize();
    } else if (currentView === "explore") {
      MapController.closeDrawer();
      MultiView.resumeGrid();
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

  function populateProvinceDropdown(sources) {
    const current = el.province.value;
    const provinces = [...new Set(sources.map((s) => s.province))].sort();
    el.province.innerHTML = '<option value="">Semua Wilayah / Provinsi</option>';
    provinces.forEach((p) => {
      const opt = document.createElement("option");
      opt.value = p;
      opt.textContent = p;
      if (p === current) opt.selected = true;
      el.province.appendChild(opt);
    });
  }

  function renderRegistryTable(sources) {
    el.regTableCount.textContent = `${sources.length} sumber`;
    el.regTableBody.innerHTML = "";
    sources.slice(0, 180).forEach((src) => {
      const tr = document.createElement("tr");
      const cls =
        src.status === "Connected"
          ? "ok"
          : src.status === "Connecting"
          ? "warn"
          : src.status === "Stream unavailable"
          ? "err"
          : "";
      tr.innerHTML = `
        <td style="font-weight:500;">${src.name}</td>
        <td>${src.city}</td>
        <td>${src.country || "Indonesia"}</td>
        <td style="color:var(--text-muted);font-family:var(--font-mono);font-size:0.72rem;">${src.resolution_type || src.adapter}</td>
        <td><span class="status-pill ${cls}"><span class="status-dot"></span>${src.status}</span></td>
        <td><button class="btn btn-sm tbl-open-btn" type="button">Buka</button></td>
      `;
      tr.querySelector(".tbl-open-btn").addEventListener("click", () => {
        openSourceInModelView(src, src.resolution_type === "hls");
      });
      el.regTableBody.appendChild(tr);
    });
  }

  async function refreshSources(updateMultiView = false) {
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
      renderRegistryTable(allSources);
      if (updateMultiView) MultiView.setSources(allSources);
    }
    MapController.renderMarkers(sources);
  }

  async function openSourceInModelView(src, startAi = true) {
    selectedSource = src;
    switchView("model");
    el.activeTitle.textContent = `${src.name} (${src.city})`;

    if (!startAi && src.resolved_stream_url && src.resolution_type === "hls") {
      setStatusPill(el.connBadge, "Connected");
      el.resMeta.textContent = "Mode: HLS Cepat (Browser)";
      PlayerController.showHlsNative(src.resolved_stream_url, (err) => {
        setStatusPill(el.connBadge, "Stream unavailable");
        PlayerController.showUnresolved(`HLS error: ${err}`, src.portal_url);
      });
      return;
    }

    setStatusPill(el.connBadge, "Connecting");
    PlayerController.showUnresolved("Meresolve stream dari portal...", src.portal_url);

    try {
      const res = await Api.startStream({
        source_id: src.id,
        ...currentDetectionCfg(),
      });
      setStatusPill(el.connBadge, res.status || "Disconnected");
      el.resMeta.textContent = `Mode: ${res.resolution_type || "--"} (AI YOLO)`;

      if (res.started && res.resolution_type === "iframe_embed" && res.resolved_url) {
        PlayerController.showIframe(res.resolved_url);
      } else if (res.started) {
        PlayerController.showBackendMjpeg();
      } else {
        PlayerController.showUnresolved(
          res.message || "Stream belum tersedia atau unresolved.",
          res.portal_url || src.portal_url
        );
      }
      await refreshSources(false);
    } catch (err) {
      setStatusPill(el.connBadge, "Stream unavailable");
      PlayerController.showUnresolved(`Error: ${err.message}`, src.portal_url);
    }
  }

  async function runSyncAll(silent = false) {
    el.syncAllBtn.disabled = true;
    el.syncAllBtn.textContent = "Syncing...";
    try {
      const res = await Api.syncAll();
      await refreshSources(true);
      if (!silent) {
        showToast(
          `Berhasil sinkronisasi ${res.total_discovered} kamera dunia & Sumbar`,
          res.total_discovered > 0 ? "ok" : "warn"
        );
      }
    } catch (err) {
      if (!silent) showToast(`Gagal sync global: ${err.message}`, "err");
    } finally {
      el.syncAllBtn.disabled = false;
      el.syncAllBtn.textContent = "Sync Global";
    }
  }

  async function runSyncSumbar(silent = false) {
    el.syncSumbarBtn.disabled = true;
    el.syncSumbarBtn.textContent = "Syncing...";
    try {
      const res = await Api.syncSumbar(false);
      await refreshSources(true);
      if (!silent) showToast(`Sumbar: ${res.total_discovered} kamera aktif`, "ok");
    } catch (err) {
      if (!silent) showToast(`Gagal sync Sumbar: ${err.message}`, "err");
    } finally {
      el.syncSumbarBtn.disabled = false;
      el.syncSumbarBtn.textContent = "Sync Sumbar";
    }
  }

  async function refreshHistoryTable() {
    const tbody = document.getElementById("historyTableBody");
    if (!tbody) return;
    try {
      const data = await Api.getHistory(20);
      const rows = data.observations || [];
      if (!rows.length) {
        tbody.innerHTML = '<tr><td colspan="7" style="color:var(--text-muted);">Belum ada riwayat tersimpan.</td></tr>';
        return;
      }
      tbody.innerHTML = rows
        .map(
          (r) => `
          <tr>
            <td class="tabular" style="font-size:0.72rem;color:var(--text-muted);">${String(r.recorded_at_utc || "").replace("T", " ").slice(0, 19)}</td>
            <td style="font-weight:500;">${r.source_name}</td>
            <td>${r.city}</td>
            <td>${r.status}</td>
            <td class="tabular">${Number(r.density_score || 0).toFixed(1)}</td>
            <td class="tabular">${r.vehicle_count}</td>
            <td>${r.weather_desc || "-"}</td>
          </tr>`
        )
        .join("");
    } catch (_) {}
  }

  async function pollStatus() {
    try {
      const st = await Api.getStatus();
      const reg = st.registry_summary || {};
      setStatusPill(el.summaryBadge, `${reg.connected_count || 0} / ${reg.total_registered || 0} aktif`);
      el.resolverRate.textContent = `Resolved: ${reg.resolver_success_rate_pct ?? 0}% (${reg.resolved_count || 0}/${reg.checked_count || 0})`;

      if (st.is_streaming && st.active_source_name) {
        el.activeTitle.textContent = st.active_source_name;
        setStatusPill(el.connBadge, st.connection_status || "Disconnected");
      }

      if (st.performance) {
        const p = st.performance;
        document.getElementById("mProcFps").textContent = p.processing_fps.toFixed(1);
        document.getElementById("mAvgFps").textContent = p.average_processing_fps.toFixed(1);
        document.getElementById("mSrcFps").textContent = p.source_video_fps.toFixed(1);
        document.getElementById("mInfFps").textContent = p.model_inference_fps.toFixed(1);
        document.getElementById("mInfLat").textContent = `${p.inference_latency_ms.toFixed(0)} ms`;
        document.getElementById("mRetLat").textContent = `${p.frame_retrieval_latency_ms.toFixed(0)} ms`;
        document.getElementById("mRes").textContent = `${p.frame_width}×${p.frame_height}`;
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

      const ts = st.tracker_stats || {};
      const elU = document.getElementById("tUnique");
      if (elU) {
        elU.textContent = ts.unique_vehicles_total ?? 0;
        document.getElementById("tActive").textContent = ts.active_tracks ?? 0;
        document.getElementById("tSpeed").textContent = `${Number(ts.avg_speed_px_s || 0).toFixed(1)} px/s`;
        document.getElementById("tMotion").textContent = ts.motion_state || "--";
      }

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
    } catch (_) {}
  }

  function wireEvents() {
    el.sidebarToggleBtn.addEventListener("click", toggleSidebarCollapse);
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });
    el.mobileMenuBtn.addEventListener("click", () => {
      el.sidebarNav.classList.toggle("open");
      el.navBackdrop.classList.toggle("open");
    });
    el.navBackdrop.addEventListener("click", closeMobileNav);

    document.querySelectorAll("[data-explore-mode]").forEach((btn) => {
      btn.addEventListener("click", () => switchExploreMode(btn.dataset.exploreMode));
    });

    // World map region fly-to buttons
    document.querySelectorAll(".map-region-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".map-region-pill").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        MapController.flyToRegion(btn.dataset.region);
      });
    });

    // Map style switcher (Dark / Standard / Satellite / Topo / Terrain)
    document.querySelectorAll(".map-style-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".map-style-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        MapController.applyStyle(btn.dataset.mapStyle);
      });
    });

    document.getElementById("mapDrawerCloseBtn").addEventListener("click", () => MapController.closeDrawer());

    // Footer legal modals
    document.querySelectorAll("[data-legal]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const entry = LEGAL_CONTENT[btn.dataset.legal];
        if (!entry) return;
        document.getElementById("legalModalTitle").textContent = entry.title;
        document.getElementById("legalModalBody").innerHTML = entry.html;
        el.legalModal.showModal();
      });
    });
    document.getElementById("closeLegalModal").addEventListener("click", () => el.legalModal.close());

    // Floating bottom-center AI dock
    el.aiDockForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const q = el.aiDockInput.value.trim();
      el.aiDockInput.value = "";
      switchView("ai");
      if (q) await AiPanel.submitQuestion(q);
    });
    el.aiDockInput.addEventListener("input", () => {
      const val = el.aiDockInput.value;
      if (val.length > 0 && currentView !== "ai") {
        el.aiDockInput.value = "";
        switchView("ai");
        const mainInput = document.getElementById("aiChatInput");
        if (mainInput) {
          mainInput.value = val;
          mainInput.focus();
        }
      }
    });

    const histBtn = document.getElementById("refreshHistoryBtn");
    if (histBtn) histBtn.addEventListener("click", refreshHistoryTable);

    // Watchlist (Kamera Pengawasan) search & quick-add picker
    const wlSearch = document.getElementById("wlSearchAddInput");
    const wlPicker = document.getElementById("wlPickerResults");
    if (wlSearch && wlPicker) {
      wlSearch.addEventListener("input", () => {
        const q = wlSearch.value.trim().toLowerCase();
        wlPicker.innerHTML = "";
        if (q.length < 2) return;
        const matches = allSources
          .filter((s) => `${s.name} ${s.city} ${s.country || ""}`.toLowerCase().includes(q))
          .slice(0, 8);
        matches.forEach((src) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "chip";
          btn.textContent = `+ ${src.name} (${src.city})`;
          btn.addEventListener("click", async () => {
            await addSourceToWatchlist(src);
            wlSearch.value = "";
            wlPicker.innerHTML = "";
          });
          wlPicker.appendChild(btn);
        });
      });
    }
    document.getElementById("wlRefreshBtn")?.addEventListener("click", refreshWatchlist);

    // Vault filter & refresh
    document.getElementById("vaultRefreshBtn")?.addEventListener("click", refreshVault);
    document.getElementById("vaultSearchInput")?.addEventListener("input", refreshVault);
    document.getElementById("vaultCategoryFilter")?.addEventListener("change", refreshVault);

    [el.search, el.province, el.category, el.status].forEach((input) => {
      input.addEventListener("input", () => refreshSources(false));
      input.addEventListener("change", () => refreshSources(false));
    });

    el.confSlider.addEventListener("input", () => {
      el.confVal.textContent = parseFloat(el.confSlider.value).toFixed(2);
    });
    el.iouSlider.addEventListener("input", () => {
      el.iouVal.textContent = parseFloat(el.iouSlider.value).toFixed(2);
    });

    el.startBtn.addEventListener("click", () => {
      if (selectedSource) openSourceInModelView(selectedSource, true);
      else showToast("Pilih kamera terlebih dahulu dari Peta Dunia", "warn");
    });

    el.watchHlsBtn.addEventListener("click", () => {
      if (selectedSource && selectedSource.resolved_stream_url && selectedSource.resolution_type === "hls") {
        Api.stopStream().catch(() => {});
        openSourceInModelView(selectedSource, false);
      } else {
        showToast("Mode HLS cepat hanya untuk kamera stream .m3u8", "warn");
      }
    });

    el.stopBtn.addEventListener("click", async () => {
      await Api.stopStream();
      PlayerController.reset();
      setStatusPill(el.connBadge, "Disconnected");
      await refreshSources(false);
    });

    el.reconnectBtn.addEventListener("click", async () => {
      const res = await Api.reconnectStream();
      setStatusPill(el.connBadge, res.status || "Disconnected");
      if (res.reconnected) PlayerController.showBackendMjpeg();
    });

    el.syncAllBtn.addEventListener("click", () => runSyncAll(false));
    el.syncSumbarBtn.addEventListener("click", () => runSyncSumbar(false));

    el.checkAllBtn.addEventListener("click", async () => {
      el.checkAllBtn.disabled = true;
      el.checkAllBtn.textContent = "Checking...";
      try {
        await Api.checkAllSources();
        await refreshSources(true);
        showToast("Pemeriksaan semua portal selesai", "ok");
      } catch (err) {
        showToast(`Gagal memeriksa portal: ${err.message}`, "err");
      } finally {
        el.checkAllBtn.disabled = false;
        el.checkAllBtn.textContent = "Check Portals";
      }
    });

    el.applyConfigBtn.addEventListener("click", async () => {
      await Api.updateDetectionConfig(currentDetectionCfg());
      showToast("Konfigurasi model diterapkan", "ok");
    });

    el.exportCsvBtn.addEventListener("click", async () => {
      const res = await Api.exportCsv(el.expNameInput.value || "baseline");
      showToast(res.exported ? `CSV diekspor: ${res.file}` : res.message, res.exported ? "ok" : "warn");
    });

    el.saveLogBtn.addEventListener("click", async () => {
      const res = await Api.saveExperimentLog(el.expNameInput.value || "baseline");
      showToast(res.saved ? `Log disimpan: ${res.file}` : res.message, res.saved ? "ok" : "warn");
    });

    document.getElementById("openAddSourceBtn").addEventListener("click", () => el.addSourceModal.showModal());
    document.getElementById("cancelAddSource").addEventListener("click", () => el.addSourceModal.close());
    el.addSourceForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(el.addSourceForm);
      await Api.addSource({
        name: fd.get("name"),
        city: fd.get("city"),
        province: fd.get("province"),
        country: fd.get("country") || "Indonesia",
        category: fd.get("category"),
        portal_url: fd.get("portal_url"),
        latitude: parseFloat(fd.get("latitude")),
        longitude: parseFloat(fd.get("longitude")),
      });
      el.addSourceForm.reset();
      el.addSourceModal.close();
      await refreshSources(true);
      showToast("Sumber CCTV baru ditambahkan", "ok");
    });

    document.getElementById("openManualBtn").addEventListener("click", () => el.manualModal.showModal());
    document.getElementById("cancelManual").addEventListener("click", () => el.manualModal.close());
    el.manualForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      selectedSource = null;
      const sourceType = document.getElementById("manualType").value;
      const manualValue = document.getElementById("manualValue").value;
      el.manualModal.close();
      switchView("model");
      const res = await Api.startStream({
        source_type: sourceType,
        manual_value: manualValue,
        ...currentDetectionCfg(),
      });
      setStatusPill(el.connBadge, res.status || "Disconnected");
      if (res.started) PlayerController.showBackendMjpeg();
      else PlayerController.showUnresolved(res.message || "Gagal membuka sumber manual.", null);
    });
  }

  document.addEventListener("DOMContentLoaded", async () => {
    updateClock();
    setInterval(updateClock, 1000);

    MapController.init("map", (src) => {
      MapController.openDrawer(
        src,
        (cam) => openSourceInModelView(cam, true),
        (cam) => addSourceToWatchlist(cam)
      );
    });
    MultiView.init((src) => openSourceInModelView(src, true));
    AiPanel.init(
      (camMeta) => {
        const found = allSources.find((s) => s.id === camMeta.id) || camMeta;
        openSourceInModelView(found, true);
      },
      (viewId, mode) => {
        switchView(viewId);
        if (viewId === "explore" && mode) switchExploreMode(mode);
      }
    );
    wireEvents();

    await refreshSources(true);
    await pollStatus();
    setInterval(pollStatus, 1500);

    // Load both Sumatera Barat & global open-data cameras in parallel on startup
    runSyncAll(true);
  });
})();
