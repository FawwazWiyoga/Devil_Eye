const MapController = (() => {
  let map = null;
  let clusterGroup = null;
  let onSelectCallback = null;

  function statusColor(status) {
    if (status === "Connected") return "#3f9c74";
    if (status === "Connecting") return "#c49243";
    if (status === "Stream unavailable" || status === "Connection timeout" || status === "Stream interrupted") {
      return "#c25b56";
    }
    return "#6c7586";
  }

  function init(containerId, onSelect) {
    onSelectCallback = onSelect;
    map = L.map(containerId, { zoomControl: true }).setView([-0.78, 100.48], 8);

    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap contributors",
      maxZoom: 18,
    }).addTo(map);

    clusterGroup = L.markerClusterGroup({
      chunkedLoading: true,
      maxClusterRadius: 42,
      showCoverageOnHover: false,
    });
    map.addLayer(clusterGroup);
  }

  function renderMarkers(sources) {
    if (!clusterGroup) return;
    clusterGroup.clearLayers();

    sources.forEach((src) => {
      const color = statusColor(src.status);
      const marker = L.circleMarker([src.latitude, src.longitude], {
        radius: 7,
        fillColor: color,
        color: "#0f1115",
        weight: 2,
        opacity: 1,
        fillOpacity: 0.92,
      });

      marker.bindTooltip(
        `<strong>${src.name}</strong><br>${src.city}, ${src.province}<br>Status: ${src.status}`,
        { direction: "top" }
      );

      marker.on("click", () => {
        if (onSelectCallback) onSelectCallback(src);
      });

      clusterGroup.addLayer(marker);
    });
  }

  function focusSource(src) {
    if (!map || !src) return;
    map.setView([src.latitude, src.longitude], Math.max(map.getZoom(), 13));
  }

  function focusSumbar() {
    if (!map) return;
    map.setView([-0.78, 100.48], 8);
  }

  function focusIndonesia() {
    if (!map) return;
    map.setView([-2.5, 118.0], 5);
  }

  function invalidateSize() {
    if (map) {
      setTimeout(() => map.invalidateSize(), 60);
    }
  }

  return { init, renderMarkers, focusSource, focusSumbar, focusIndonesia, invalidateSize };
})();
