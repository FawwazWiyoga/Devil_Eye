const Api = (() => {
  async function requestJson(url, options = {}) {
    const resp = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    if (!resp.ok) {
      const txt = await resp.text();
      throw new Error(`HTTP ${resp.status}: ${txt}`);
    }
    return resp.json();
  }

  function getSources(filters = {}) {
    const params = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (v) params.set(k, v);
    });
    const qs = params.toString();
    return requestJson(`/api/sources${qs ? `?${qs}` : ""}`);
  }

  function addSource(payload) {
    return requestJson("/api/sources", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  function resolveSource(sourceId) {
    return requestJson(`/api/sources/${encodeURIComponent(sourceId)}/resolve`, {
      method: "POST",
    });
  }

  function syncSumbar(persist = false) {
    return requestJson(`/api/sources/sync-sumbar?persist=${persist}`, {
      method: "POST",
    });
  }

  function syncGlobal() {
    return requestJson("/api/sources/sync-global", { method: "POST" });
  }

  function syncAll() {
    return requestJson("/api/sources/sync-all", { method: "POST" });
  }

  function checkAllSources() {
    return requestJson("/api/sources/check-all", { method: "POST" });
  }

  function startStream(payload) {
    return requestJson("/api/stream/start", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  function stopStream() {
    return requestJson("/api/stream/stop", { method: "POST" });
  }

  function reconnectStream() {
    return requestJson("/api/stream/reconnect", { method: "POST" });
  }

  function updateDetectionConfig(cfg) {
    return requestJson("/api/detection/config", {
      method: "POST",
      body: JSON.stringify(cfg),
    });
  }

  function getStatus() {
    return requestJson("/api/status");
  }

  function exportCsv(experimentName) {
    return requestJson(`/api/experiments/export-csv?experiment_name=${encodeURIComponent(experimentName)}`, {
      method: "POST",
    });
  }

  function saveExperimentLog(experimentName) {
    return requestJson(`/api/experiments/save-log?experiment_name=${encodeURIComponent(experimentName)}`, {
      method: "POST",
    });
  }

  function hlsProxyUrl(rawUrl) {
    return `/api/stream/hls-proxy?url=${encodeURIComponent(rawUrl)}`;
  }

  function getWeather(city = "") {
    const qs = city ? `?city=${encodeURIComponent(city)}` : "";
    return requestJson(`/api/weather${qs}`);
  }

  function getAiExplain(city = "") {
    const qs = city ? `?city=${encodeURIComponent(city)}` : "";
    return requestJson(`/api/ai/explain${qs}`);
  }

  function askAi(question, city = null, sessionId = "default") {
    return requestJson("/api/ai/chat", {
      method: "POST",
      body: JSON.stringify({ question, city, session_id: sessionId }),
    });
  }

  function clearAiMemory(sessionId = "default") {
    return requestJson(`/api/ai/memory/clear?session_id=${encodeURIComponent(sessionId)}`, {
      method: "POST",
    });
  }

  function getOllamaStatus() {
    return requestJson("/api/vlm/status");
  }

  function getHistory(limit = 20) {
    return requestJson(`/api/history?limit=${encodeURIComponent(limit)}`);
  }

  function getPrediction(city = "") {
    const qs = city ? `?city=${encodeURIComponent(city)}` : "";
    return requestJson(`/api/history/predict${qs}`);
  }

  function getWatchlist() {
    return requestJson("/api/watchlist");
  }

  function addWatchlist(src) {
    return requestJson("/api/watchlist", {
      method: "POST",
      body: JSON.stringify({
        source_id: src.id || src.source_id,
        name: src.name,
        city: src.city,
        country: src.country || "Indonesia",
        portal_url: src.portal_url || "",
        resolution_type: src.resolution_type || "",
        resolved_stream_url: src.resolved_stream_url || "",
      }),
    });
  }

  function removeWatchlist(sourceId) {
    return requestJson(`/api/watchlist/${encodeURIComponent(sourceId)}`, {
      method: "DELETE",
    });
  }

  function getVault(category = "", search = "") {
    const params = new URLSearchParams();
    if (category) params.set("category", category);
    if (search) params.set("search", search);
    const qs = params.toString();
    return requestJson(`/api/vault${qs ? `?${qs}` : ""}`);
  }

  function saveVaultRecord(payload) {
    return requestJson("/api/vault", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  function deleteVaultRecord(id) {
    return requestJson(`/api/vault/${encodeURIComponent(id)}`, {
      method: "DELETE",
    });
  }

  return {
    getSources,
    addSource,
    resolveSource,
    syncSumbar,
    syncGlobal,
    syncAll,
    checkAllSources,
    startStream,
    stopStream,
    reconnectStream,
    updateDetectionConfig,
    getStatus,
    exportCsv,
    saveExperimentLog,
    hlsProxyUrl,
    getWeather,
    getAiExplain,
    askAi,
    clearAiMemory,
    getOllamaStatus,
    getHistory,
    getPrediction,
    getWatchlist,
    addWatchlist,
    removeWatchlist,
    getVault,
    saveVaultRecord,
    deleteVaultRecord,
  };
})();
