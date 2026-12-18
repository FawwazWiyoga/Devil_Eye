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
      hlsInstance.destroy();
      hlsInstance = null;
    }
    els.mjpeg.src = "";
    els.mjpeg.classList.add("hidden");
    els.hls.pause();
    els.hls.removeAttribute("src");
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

  function showHlsNative(url) {
    reset();
    const els = _els();
    els.placeholder.classList.add("hidden");
    els.hls.classList.remove("hidden");
    if (window.Hls && Hls.isSupported()) {
      hlsInstance = new Hls();
      hlsInstance.loadSource(url);
      hlsInstance.attachMedia(els.hls);
    } else if (els.hls.canPlayType("application/vnd.apple.mpegurl")) {
      els.hls.src = url;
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
