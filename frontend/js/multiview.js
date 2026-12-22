const MultiView = (() => {
  let allSumbarSources = [];
  let cityFilter = "";
  let searchQuery = "";
  let gridSize = 4;
  let currentPage = 0;
  let pinnedIds = [];
  let activeHlsMap = new Map(); // sourceId -> Hls instance
  let onInspectAi = null;

  const SHORT_CITY = {
    "Kota Padang": "Padang",
    "Kota Bukittinggi": "Bukittinggi",
    "Kota Solok": "Solok",
    "Kab. Pesisir Selatan": "Pessel",
  };

  function el(id) {
    return document.getElementById(id);
  }

  function filteredSources() {
    return allSumbarSources.filter((s) => {
      if (cityFilter && s.city !== cityFilter) return false;
      if (searchQuery) {
        const q = searchQuery.toLowerCase();
        return (
          s.name.toLowerCase().includes(q) ||
          s.city.toLowerCase().includes(q) ||
          (s.notes || "").toLowerCase().includes(q)
        );
      }
      return true;
    });
  }

  function destroyAllPlayers() {
    activeHlsMap.forEach((hls) => {
      try {
        hls.destroy();
      } catch (_) {}
    });
    activeHlsMap.clear();
  }

  function destroyPlayer(sourceId) {
    const hls = activeHlsMap.get(sourceId);
    if (hls) {
      try {
        hls.destroy();
      } catch (_) {}
      activeHlsMap.delete(sourceId);
    }
  }

  function setSources(sources) {
    allSumbarSources = sources.filter(
      (s) => s.province === "Sumatera Barat"
    );
    // Keep pinned IDs that still exist
    const validIds = new Set(allSumbarSources.map((s) => s.id));
    pinnedIds = pinnedIds.filter((id) => validIds.has(id));

    // Seed an initial balanced mix of 4 live cameras across Sumbar cities
    if (pinnedIds.length === 0 && allSumbarSources.length > 0) {
      autoFillPage(false);
    } else {
      renderSidebar();
      renderGrid();
    }
  }

  function autoFillPage(showToast = true) {
    const pool = filteredSources();
    const playable = pool.filter((s) => s.resolved_stream_url);
    const chosenPool = playable.length > 0 ? playable : pool;

    if (chosenPool.length === 0) {
      pinnedIds = [];
      renderSidebar();
      renderGrid();
      return;
    }

    // When showing all cities on page 0, pick round-robin across cities for diversity
    let nextIds = [];
    if (!cityFilter && !searchQuery && currentPage === 0) {
      const byCity = new Map();
      chosenPool.forEach((s) => {
        if (!byCity.has(s.city)) byCity.set(s.city, []);
        byCity.get(s.city).push(s);
      });
      const buckets = [...byCity.values()];
      let idx = 0;
      while (nextIds.length < gridSize && buckets.some((b) => idx < b.length)) {
        for (const b of buckets) {
          if (idx < b.length && nextIds.length < gridSize) {
            nextIds.push(b[idx].id);
          }
        }
        idx++;
      }
    } else {
      const totalPages = Math.max(1, Math.ceil(chosenPool.length / gridSize));
      if (currentPage >= totalPages) currentPage = 0;
      const start = currentPage * gridSize;
      nextIds = chosenPool.slice(start, start + gridSize).map((s) => s.id);
    }

    pinnedIds = nextIds;
    renderSidebar();
    renderGrid();
    if (showToast && window.showToast) {
      window.showToast(`Memuat ${pinnedIds.length} kamera di Multi-View`, "ok");
    }
  }

  function togglePin(sourceId) {
    if (pinnedIds.includes(sourceId)) {
      pinnedIds = pinnedIds.filter((id) => id !== sourceId);
      destroyPlayer(sourceId);
    } else {
      if (pinnedIds.length >= gridSize) {
        const removed = pinnedIds.shift();
        destroyPlayer(removed);
      }
      pinnedIds.push(sourceId);
    }
    renderSidebar();
    renderGrid();
  }

  function renderSidebar() {
    const list = el("mvCameraList");
    const count = el("mvSidebarCount");
    const items = filteredSources();
    count.textContent = `${items.length}`;

    if (items.length === 0) {
      list.innerHTML = `<div class="panel-meta" style="padding:0.5rem;">Tidak ada kamera cocok.</div>`;
      return;
    }

    list.innerHTML = "";
    items.forEach((src) => {
      const isPinned = pinnedIds.includes(src.id);
      const hasStream = Boolean(src.resolved_stream_url);
      const dotColor = hasStream ? "var(--ok)" : "var(--idle)";

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `cam-item${isPinned ? " pinned" : ""}`;
      btn.innerHTML = `
        <div class="cam-item-info">
          <div class="cam-item-name" title="${src.name}">${src.name}</div>
          <div class="cam-item-city">
            <span class="status-dot" style="background:${dotColor};"></span>
            <span>${SHORT_CITY[src.city] || src.city}</span>
          </div>
        </div>
        <span class="panel-meta">${isPinned ? "✓" : "+"}</span>
      `;
      btn.addEventListener("click", () => togglePin(src.id));
      list.appendChild(btn);
    });
  }

  function attachStreamToTile(src, videoEl, overlayEl, liveBadgeEl) {
    destroyPlayer(src.id);

    const startPlayback = (rawUrl) => {
      const proxyUrl = Api.hlsProxyUrl(rawUrl);
      overlayEl.textContent = "Menghubungkan...";
      overlayEl.classList.remove("hidden");
      liveBadgeEl.classList.add("hidden");

      if (window.Hls && Hls.isSupported()) {
        const hls = new Hls({
          lowLatencyMode: true,
          maxBufferLength: 4,
          maxMaxBufferLength: 8,
          liveSyncDurationCount: 2,
          manifestLoadingTimeOut: 12000,
          fragLoadingTimeOut: 12000,
          levelLoadingRetryDelay: 1500,
        });
        activeHlsMap.set(src.id, hls);
        hls.loadSource(proxyUrl);
        hls.attachMedia(videoEl);

        hls.on(Hls.Events.MANIFEST_PARSED, () => {
          overlayEl.classList.add("hidden");
          liveBadgeEl.classList.remove("hidden");
          videoEl.play().catch(() => {});
        });

        hls.on(Hls.Events.ERROR, (_ev, data) => {
          if (!data || !data.fatal) return;
          if (data.type === Hls.ErrorTypes.NETWORK_ERROR) {
            overlayEl.textContent = "Sinyal terputus, mencoba ulang...";
            overlayEl.classList.remove("hidden");
            liveBadgeEl.classList.add("hidden");
            setTimeout(() => {
              if (activeHlsMap.get(src.id) === hls) hls.startLoad();
            }, 2500);
          } else if (data.type === Hls.ErrorTypes.MEDIA_ERROR) {
            hls.recoverMediaError();
          } else {
            overlayEl.textContent = "Stream tidak dapat diputar";
            overlayEl.classList.remove("hidden");
            liveBadgeEl.classList.add("hidden");
          }
        });
      } else if (videoEl.canPlayType("application/vnd.apple.mpegurl")) {
        videoEl.src = proxyUrl;
        videoEl.addEventListener("loadedmetadata", () => {
          overlayEl.classList.add("hidden");
          liveBadgeEl.classList.remove("hidden");
          videoEl.play().catch(() => {});
        }, { once: true });
      }
    };

    if (src.resolved_stream_url) {
      startPlayback(src.resolved_stream_url);
    } else {
      overlayEl.textContent = "Meresolve URL...";
      overlayEl.classList.remove("hidden");
      Api.resolveSource(src.id)
        .then((res) => {
          if (res.resolved_url) {
            src.resolved_stream_url = res.resolved_url;
            startPlayback(res.resolved_url);
          } else {
            overlayEl.textContent = res.message || "Belum tersedia";
          }
        })
        .catch(() => {
          overlayEl.textContent = "Gagal menghubungi server";
        });
    }
  }

  function renderGrid() {
    destroyAllPlayers();
    const grid = el("mvGrid");
    grid.className = `camera-grid layout-${gridSize}`;
    grid.innerHTML = "";

    const pool = filteredSources();
    const totalPages = Math.max(1, Math.ceil(Math.max(1, pool.length) / gridSize));
    el("mvPageLabel").textContent = `${Math.min(currentPage + 1, totalPages)} / ${totalPages}`;
    el("mvPrevPageBtn").disabled = currentPage <= 0;
    el("mvNextPageBtn").disabled = currentPage + 1 >= totalPages;

    const srcMap = new Map(allSumbarSources.map((s) => [s.id, s]));

    for (let i = 0; i < gridSize; i++) {
      const sid = pinnedIds[i];
      const src = sid ? srcMap.get(sid) : null;

      if (!src) {
        const empty = document.createElement("div");
        empty.className = "tile-empty";
        empty.innerHTML = `<span>Slot ${i + 1} kosong</span><span class="panel-meta">Pilih kamera di panel kiri</span>`;
        grid.appendChild(empty);
        continue;
      }

      const tile = document.createElement("div");
      tile.className = "cam-tile";
      tile.innerHTML = `
        <div class="cam-tile-head">
          <div class="cam-tile-title">
            <span class="status-dot" style="background:var(--ok);"></span>
            <span class="cam-tile-name" title="${src.name}">${src.name}</span>
            <span class="cam-tile-city">${SHORT_CITY[src.city] || src.city}</span>
          </div>
          <div class="cam-tile-actions">
            <button class="btn-icon tile-ai-btn" type="button" title="Inspeksi AI YOLO" style="font-size:0.68rem;font-weight:700;width:auto;padding:0 5px;">AI</button>
            <button class="btn-icon tile-reload-btn" type="button" title="Muat ulang">↻</button>
            <button class="btn-icon tile-fs-btn" type="button" title="Layar penuh">⛶</button>
            <button class="btn-icon tile-remove-btn" type="button" title="Tutup">×</button>
          </div>
        </div>
        <div class="cam-tile-stage">
          <video autoplay muted playsinline></video>
          <span class="tile-badge-live hidden"><span class="status-dot" style="background:var(--ok);width:5px;height:5px;"></span>LIVE</span>
          <div class="tile-overlay">Memuat...</div>
        </div>
      `;

      const video = tile.querySelector("video");
      const overlay = tile.querySelector(".tile-overlay");
      const liveBadge = tile.querySelector(".tile-badge-live");
      const stage = tile.querySelector(".cam-tile-stage");

      tile.querySelector(".tile-reload-btn").addEventListener("click", () => {
        attachStreamToTile(src, video, overlay, liveBadge);
      });
      tile.querySelector(".tile-fs-btn").addEventListener("click", () => {
        if (stage.requestFullscreen) stage.requestFullscreen().catch(() => {});
      });
      tile.querySelector(".tile-remove-btn").addEventListener("click", () => {
        togglePin(src.id);
      });
      tile.querySelector(".tile-ai-btn").addEventListener("click", () => {
        if (onInspectAi) onInspectAi(src);
      });

      grid.appendChild(tile);
      attachStreamToTile(src, video, overlay, liveBadge);
    }
  }

  function init(inspectCallback) {
    onInspectAi = inspectCallback;

    el("mvSearchInput").addEventListener("input", (e) => {
      searchQuery = e.target.value.trim();
      currentPage = 0;
      renderSidebar();
    });

    el("mvCityChips").querySelectorAll(".chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        el("mvCityChips").querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
        chip.classList.add("active");
        cityFilter = chip.dataset.city || "";
        currentPage = 0;
        autoFillPage(false);
      });
    });

    document.querySelectorAll(".mv-layout-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".mv-layout-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        gridSize = parseInt(btn.dataset.size, 10) || 4;
        currentPage = 0;
        autoFillPage(false);
      });
    });

    el("mvFillBtn").addEventListener("click", () => autoFillPage(true));
    el("mvClearBtn").addEventListener("click", () => {
      pinnedIds = [];
      destroyAllPlayers();
      renderSidebar();
      renderGrid();
    });
    el("mvPrevPageBtn").addEventListener("click", () => {
      if (currentPage > 0) {
        currentPage--;
        autoFillPage(false);
      }
    });
    el("mvNextPageBtn").addEventListener("click", () => {
      currentPage++;
      autoFillPage(false);
    });
  }

  function pauseAll() {
    destroyAllPlayers();
  }

  function resumeGrid() {
    if (pinnedIds.length > 0 && activeHlsMap.size === 0) {
      renderGrid();
    }
  }

  return { init, setSources, pauseAll, resumeGrid };
})();
