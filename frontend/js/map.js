const MapController = (() => {
  let map = null;
  let currentTileLayer = null;
  let currentStyle = "dark";
  let clusterGroup = null;
  let onSelectCallback = null;
  let drawerHls = null;
  let snapshotTimer = null;

  // 100% free, NO-API-KEY public basemap providers
  const TILE_STYLES = {
    dark: {
      url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
      attribution: "&copy; OpenStreetMap contributors",
      maxZoom: 19,
    },
    standard: {
      url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
      attribution: "&copy; OpenStreetMap contributors",
      maxZoom: 19,
    },
    satellite: {
      url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      attribution: "Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics",
      maxZoom: 18,
    },
    topo: {
      url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
      attribution: "Tiles &copy; Esri &mdash; Esri, HERE, Garmin, OpenStreetMap",
      maxZoom: 18,
    },
    terrain: {
      url: "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
      attribution: "&copy; OpenStreetMap &copy; OpenTopoMap (CC-BY-SA)",
      maxZoom: 17,
    },
  };

  const REGIONS = {
    world: { center: [22.0, 15.0], zoom: 2.2 },
    sumbar: { center: [-0.78, 100.48], zoom: 9 },
    indonesia: { center: [-2.5, 118.0], zoom: 5 },
    singapore: { center: [1.3521, 103.8198], zoom: 11 },
    london: { center: [51.5072, -0.1276], zoom: 11 },
    finland: { center: [62.9, 25.7], zoom: 6 },
    austin: { center: [30.2672, -97.7431], zoom: 11 },
    nyc: { center: [40.7128, -74.006], zoom: 11 },
    calgary: { center: [51.0447, -114.0719], zoom: 11 },
    ontario: { center: [43.6532, -79.3832], zoom: 8 },
    norway: { center: [61.5, 9.0], zoom: 6 },
  };

  function statusColor(status) {
    if (status === "Connected") return "#3f9c74";
    if (status === "Connecting") return "#c49243";
    if (status === "Stream unavailable" || status === "Connection timeout" || status === "Stream interrupted") {
      return "#c25b56";
    }
    return "#6c7586";
  }

  function applyStyle(styleKey) {
    if (!map) return;
    const key = TILE_STYLES[styleKey] ? styleKey : "dark";
    currentStyle = key;
    const def = TILE_STYLES[key];

    const container = map.getContainer();
    Object.keys(TILE_STYLES).forEach((k) => container.classList.remove(`map-style-${k}`));
    container.classList.add(`map-style-${key}`);

    if (currentTileLayer) {
      map.removeLayer(currentTileLayer);
    }
    currentTileLayer = L.tileLayer(def.url, {
      attribution: def.attribution,
      maxZoom: def.maxZoom,
      noWrap: false,
    }).addTo(map);
    currentTileLayer.bringToBack();
  }

  function init(containerId, onSelect) {
    onSelectCallback = onSelect;
    map = L.map(containerId, {
      zoomControl: true,
      worldCopyJump: true,
      minZoom: 2,
      maxZoom: 18,
      zoomSnap: 0.5,
    }).setView(REGIONS.world.center, REGIONS.world.zoom);

    applyStyle("dark");

    clusterGroup = L.markerClusterGroup({
      chunkedLoading: true,
      maxClusterRadius: 44,
      showCoverageOnHover: false,
      animate: true,
      animateAddingMarkers: false,
    });
    map.addLayer(clusterGroup);
    invalidateSize();
  }

  function flyToRegion(key) {
    if (!map || !REGIONS[key]) return;
    const r = REGIONS[key];
    map.flyTo(r.center, r.zoom, { animate: true, duration: 1.25, easeLinearity: 0.25 });
  }

  function focusSource(src) {
    if (!map || !src) return;
    const targetZoom = Math.max(map.getZoom(), 12);
    map.flyTo([src.latitude, src.longitude], targetZoom, {
      animate: true,
      duration: 1.05,
      easeLinearity: 0.25,
    });
  }

  function cleanupDrawerMedia() {
    if (snapshotTimer) {
      clearInterval(snapshotTimer);
      snapshotTimer = null;
    }
    if (drawerHls) {
      try {
        drawerHls.destroy();
      } catch (_) {}
      drawerHls = null;
    }
  }

  function renderMarkers(sources) {
    if (!clusterGroup) return;
    clusterGroup.clearLayers();

    sources.forEach((src) => {
      const color = statusColor(src.status);
      const marker = L.circleMarker([src.latitude, src.longitude], {
        radius: 6.5,
        fillColor: color,
        color: "#0b0d11",
        weight: 2,
        opacity: 1,
        fillOpacity: 0.92,
      });

      const sub = src.country && src.country !== "Indonesia"
        ? `${src.city}, ${src.country}`
        : `${src.city}, ${src.province}`;
      marker.bindTooltip(
        `<strong>${src.name}</strong><br>${sub}<br><span style="opacity:.75">${src.status}</span>`,
        { direction: "top" }
      );

      marker.on("click", () => {
        focusSource(src);
        if (onSelectCallback) onSelectCallback(src);
      });

      clusterGroup.addLayer(marker);
    });
  }

  function openDrawer(src, onInspectAi, onAddWatchlist) {
    cleanupDrawerMedia();
    const drawer = document.getElementById("mapDrawer");
    const media = document.getElementById("mapDrawerMedia");
    const title = document.getElementById("mapDrawerTitle");
    const meta = document.getElementById("mapDrawerMeta");
    const notes = document.getElementById("mapDrawerNotes");
    const portalBtn = document.getElementById("mapDrawerPortalBtn");
    const aiBtn = document.getElementById("mapDrawerAiBtn");
    const watchBtn = document.getElementById("mapDrawerWatchBtn");

    if (!drawer || !media) return;

    title.textContent = src.name;
    const loc = src.country && src.country !== "Indonesia"
      ? `${src.city} · ${src.country}`
      : `${src.city} · ${src.province}`;
    meta.textContent = `${loc} · ${src.resolution_type || src.adapter}`;
    notes.textContent = src.notes || "Sumber CCTV publik terbuka.";
    portalBtn.href = src.portal_url || "#";

    aiBtn.onclick = () => {
      closeDrawer();
      if (onInspectAi) onInspectAi(src);
    };
    if (watchBtn) {
      watchBtn.onclick = () => {
        if (onAddWatchlist) onAddWatchlist(src);
      };
    }

    media.innerHTML = `<span class="panel-meta">Memuat pratinjau...</span>`;
    drawer.classList.remove("closed");

    const url = src.resolved_stream_url;
    const rtype = src.resolution_type;

    if (!url) {
      media.innerHTML = `<span class="panel-meta" style="padding:0.75rem;text-align:center;">Stream belum teresolve. Buka portal resmi di bawah.</span>`;
      return;
    }

    if (rtype === "hls") {
      const video = document.createElement("video");
      video.autoplay = true;
      video.muted = true;
      video.playsInline = true;
      video.controls = true;
      media.innerHTML = "";
      media.appendChild(video);

      const proxyUrl = Api.hlsProxyUrl(url);
      if (window.Hls && Hls.isSupported()) {
        drawerHls = new Hls({ lowLatencyMode: true, maxBufferLength: 4 });
        drawerHls.loadSource(proxyUrl);
        drawerHls.attachMedia(video);
        drawerHls.on(Hls.Events.MANIFEST_PARSED, () => video.play().catch(() => {}));
      } else {
        video.src = proxyUrl;
      }
    } else if (rtype === "mp4") {
      const video = document.createElement("video");
      video.src = url;
      video.autoplay = true;
      video.muted = true;
      video.loop = true;
      video.playsInline = true;
      video.controls = true;
      media.innerHTML = "";
      media.appendChild(video);
    } else if (rtype === "snapshot") {
      const img = document.createElement("img");
      img.alt = src.name;
      const loadImg = () => {
        const sep = url.includes("?") ? "&" : "?";
        img.src = `${url}${sep}_t=${Date.now()}`;
      };
      loadImg();
      media.innerHTML = "";
      media.appendChild(img);
      snapshotTimer = setInterval(loadImg, 15000);
    } else {
      media.innerHTML = `<span class="panel-meta" style="padding:0.75rem;text-align:center;">Klik Portal Resmi untuk melihat feed ini.</span>`;
    }
  }

  function closeDrawer() {
    cleanupDrawerMedia();
    const drawer = document.getElementById("mapDrawer");
    if (drawer) drawer.classList.add("closed");
  }

  function invalidateSize() {
    if (map) {
      setTimeout(() => map.invalidateSize({ animate: false }), 60);
      setTimeout(() => map.invalidateSize({ animate: false }), 380);
    }
  }

  return {
    init,
    applyStyle,
    getStyle: () => currentStyle,
    renderMarkers,
    focusSource,
    focusSumbar: () => flyToRegion("sumbar"),
    focusIndonesia: () => flyToRegion("indonesia"),
    flyToRegion,
    openDrawer,
    closeDrawer,
    invalidateSize,
  };
})();
