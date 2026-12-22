const PlayerController = (() => {
  let hlsInstance = null;

  function _els() {
    return {
      mjpeg: document.getElementById("mjpegPlayer"),
      hls: document.getElementById("hlsPlayer"),
      iframe: document.getElementById("iframePlayer"),
      placeholder: document.getElementById("videoPlaceholder"),
      fallbackBtn: document.getElementById("openPortalFallbackBtn"),
    };
  }

  function reset() {
    const els = _els();
    if (hlsInstance) {
      try {
        hlsInstance.destroy();
      } catch (_) {}
      hlsInstance = null;
    }
    els.mjpeg.src = "";
    els.mjpeg.classList.add("hidden");
    els.hls.pause();
    els.hls.removeAttribute("src");
    els.hls.load();
    els.hls.classList.add("hidden");
    els.iframe.src = "about:blank";
    els.iframe.classList.add("hidden");
    els.placeholder.classList.remove("hidden");
  }

  function showBackendMjpeg() {
    reset();
    const els = _els();
    els.placeholder.classList.add("hidden");
    els.mjpeg.src = `/api/stream/mjpeg?t=${Date.now()}`;
    els.mjpeg.classList.remove("hidden");
  }

  function showIframe(url) {
    reset();
    const els = _els();
    els.placeholder.classList.add("hidden");
    els.iframe.src = url;
    els.iframe.classList.remove("hidden");
  }

  function showHlsNative(url, onError) {
    reset();
    const els = _els();
    els.placeholder.classList.add("hidden");
    els.hls.classList.remove("hidden");

    const playUrl = Api.hlsProxyUrl(url);
    if (window.Hls && Hls.isSupported()) {
      hlsInstance = new Hls({
        lowLatencyMode: true,
        maxBufferLength: 6,
        maxMaxBufferLength: 12,
        liveSyncDurationCount: 2,
      });
      hlsInstance.loadSource(playUrl);
      hlsInstance.attachMedia(els.hls);
      hlsInstance.on(Hls.Events.MANIFEST_PARSED, () => {
        els.hls.play().catch(() => {});
      });
      hlsInstance.on(Hls.Events.ERROR, (_ev, data) => {
        if (data && data.fatal) {
          if (data.type === Hls.ErrorTypes.NETWORK_ERROR) {
            hlsInstance.startLoad();
          } else if (data.type === Hls.ErrorTypes.MEDIA_ERROR) {
            hlsInstance.recoverMediaError();
          } else if (onError) {
            onError(data.details || "Stream error");
          }
        }
      });
    } else if (els.hls.canPlayType("application/vnd.apple.mpegurl")) {
      els.hls.src = playUrl;
      els.hls.play().catch(() => {});
    }
  }

  function showUnresolved(message, portalUrl) {
    reset();
    const els = _els();
    els.placeholder.querySelector("p").textContent = message;
    if (portalUrl) {
      els.fallbackBtn.href = portalUrl;
      els.fallbackBtn.classList.remove("hidden");
    } else {
      els.fallbackBtn.classList.add("hidden");
    }
  }

  return { reset, showBackendMjpeg, showIframe, showHlsNative, showUnresolved };
})();
