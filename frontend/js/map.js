const MapController = (() => {
  let map = null;
  let clusterGroup = null;
  let onSelectCallback = null;

  function statusColor(status) {
    if (status === "Connected") return "#10b981";
    if (status === "Connecting") return "#f59e0b";
    if (status === "Stream unavailable" || status === "Connection timeout" || status === "Stream interrupted") {
      return "#ef4444";
    }
    return "#64748b";
  }

  function init(containerId, onSelect) {
    onSelectCallback = onSelect;
    map = L.map(containerId, { zoomControl: true }).setView([-2.5, 118.0], 5);

    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap contributors",
      maxZoom: 18,
    }).addTo(map);

    clusterGroup = L.markerClusterGroup({
      chunkedLoading: true,
      maxClusterRadius: 45,
    });
    map.addLayer(clusterGroup);
  }

  function renderMarkers(sources) {
    if (!clusterGroup) return;
    clusterGroup.clearLayers();

    sources.forEach((src) => {
      const color = statusColor(src.status);
      const marker = L.circleMarker([src.latitude, src.longitude], {
        radius: 9,
        fillColor: color,
        color: "#0f172a",
        weight: 2,
        opacity: 1,
        fillOpacity: 0.9,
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
    map.setView([src.latitude, src.longitude], Math.max(map.getZoom(), 11));
  }

  return { init, renderMarkers, focusSource };
})();
