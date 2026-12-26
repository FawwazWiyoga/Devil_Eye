const AiPanel = (() => {
  let initialized = false;
  let onOpenCameraCb = null;
  let onNavigateCb = null;
  const sessionId = `sess-${Math.random().toString(36).slice(2, 10)}`;

  function el(id) {
    return document.getElementById(id);
  }

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function renderMarkdownLight(text) {
    let html = escapeHtml(text);
    html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
    html = html.replace(/\*([^*]+)\*/g, "<em>$1</em>");
    return html;
  }

  function appendMessage(role, content, extras = null) {
    const box = el("aiMessages");
    const div = document.createElement("div");
    div.className = `chat-bubble ${role}`;
    div.innerHTML = role === "assistant" ? renderMarkdownLight(content) : escapeHtml(content);

    if (extras && extras.snapshot_b64) {
      const img = document.createElement("img");
      img.className = "chat-snapshot";
      img.src = extras.snapshot_b64;
      img.alt = "Snapshot deteksi live YOLO";
      div.appendChild(img);

      if (extras.heatmap_b64) {
        const toggleBtn = document.createElement("button");
        toggleBtn.type = "button";
        toggleBtn.className = "btn btn-sm";
        toggleBtn.style.marginTop = "0.45rem";
        let showingHeatmap = false;
        toggleBtn.textContent = "Tampilkan Heatmap XAI";
        toggleBtn.addEventListener("click", () => {
          showingHeatmap = !showingHeatmap;
          img.src = showingHeatmap ? extras.heatmap_b64 : extras.snapshot_b64;
          toggleBtn.textContent = showingHeatmap ? "Kembali ke Deteksi" : "Tampilkan Heatmap XAI";
        });
        div.appendChild(toggleBtn);
      }
    }

    if (extras && extras.llm_used) {
      const meta = document.createElement("div");
      meta.className = "panel-meta";
      meta.style.marginTop = "0.4rem";
      const fTxt = extras.temporal_frames_count ? ` · ${extras.temporal_frames_count} frame temporal` : "";
      meta.textContent = `Mesin VLM: ${extras.llm_used}${fTxt}`;
      div.appendChild(meta);
    }

    if (extras && Array.isArray(extras.navigation_actions) && extras.navigation_actions.length > 0) {
      const navBar = document.createElement("div");
      navBar.className = "chat-cam-actions";
      extras.navigation_actions.forEach((act) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-sm btn-accent";
        btn.textContent = `↗ ${act.label}`;
        btn.addEventListener("click", () => {
          if (onNavigateCb) onNavigateCb(act.view, act.mode || "");
        });
        navBar.appendChild(btn);
      });
      div.appendChild(navBar);
    }

    if (extras && Array.isArray(extras.matched_sources) && extras.matched_sources.length > 0) {
      const bar = document.createElement("div");
      bar.className = "chat-cam-actions";
      extras.matched_sources.forEach((src, idx) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = idx === 0 ? "btn btn-sm btn-accent" : "btn btn-sm";
        btn.textContent = idx === 0 ? `Buka Live & AI: ${src.name}` : src.name;
        btn.addEventListener("click", () => {
          if (onOpenCameraCb) onOpenCameraCb(src);
        });
        bar.appendChild(btn);
      });
      div.appendChild(bar);
    }

    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
  }

  function renderXaiCard(xai) {
    if (!xai) return;
    const pill = el("xaiStatusPill");
    const labelSpan = pill.querySelector("span:last-child");
    labelSpan.textContent = xai.status || "Belum Ada Data";
    pill.className = "status-pill";
    if (xai.severity === "ok") pill.classList.add("ok");
    else if (xai.severity === "warn") pill.classList.add("warn");
    else if (xai.severity === "err") pill.classList.add("err");

    el("xaiSourceName").textContent = xai.source_name || "Belum ada kamera AI aktif";
    const score = Number(xai.density_score || 0);
    el("xaiScoreVal").textContent = `Skor: ${score.toFixed(1)}`;

    const pct = Math.min(100, Math.max(0, (score / 15.0) * 100));
    const fill = el("xaiBarFill");
    fill.style.width = `${pct}%`;
    fill.className = `xai-bar-fill ${xai.severity || "idle"}`;

    el("xaiSummaryText").textContent = xai.summary || "";
    const list = el("xaiReasonsList");
    list.innerHTML = (xai.reasons || []).map((r) => `<li>${escapeHtml(r)}</li>`).join("");
  }

  function renderWeatherCards(cities) {
    const grid = el("weatherGrid");
    if (!cities || !cities.length) {
      grid.innerHTML = `<div class="panel-meta">Data cuaca belum tersedia.</div>`;
      return;
    }
    grid.innerHTML = cities
      .map((c) => {
        const shortCity = (c.city || "").replace("Kota ", "").replace("Kab. ", "");
        if (!c.available) {
          return `
            <div class="weather-card">
              <div class="weather-city">${escapeHtml(shortCity)}</div>
              <div class="weather-desc">Tidak terjangkau</div>
            </div>
          `;
        }
        return `
          <div class="weather-card">
            <div class="weather-city">${escapeHtml(shortCity)}</div>
            <div class="weather-temp tabular">${escapeHtml(String(c.temp_c ?? "--"))}°C</div>
            <div class="weather-desc">${escapeHtml(c.weather_desc || "-")} · RH ${escapeHtml(String(c.humidity_pct ?? "--"))}%</div>
          </div>
        `;
      })
      .join("");
  }

  async function refreshExplain() {
    try {
      const data = await Api.getAiExplain();
      renderXaiCard(data.xai);
    } catch (_) {}
  }

  async function refreshWeather() {
    try {
      const data = await Api.getWeather();
      renderWeatherCards(data.cities || []);
    } catch (_) {
      el("weatherGrid").innerHTML = `<div class="panel-meta">Gagal menghubungi API BMKG.</div>`;
    }
  }

  async function refreshOllamaStatus() {
    const pill = el("ollamaStatusPill");
    if (!pill) return;
    try {
      const st = await Api.getOllamaStatus();
      const span = pill.querySelector("span:last-child");
      pill.className = "status-pill";
      if (st.available) {
        pill.classList.add("ok");
        span.textContent = st.selected_model || "Qwen3-VL-8B";
      } else {
        span.textContent = "Qwen3-VL-8B (Fallback)";
      }
      pill.title = st.message || "";
    } catch (_) {}
  }

  function renderPrediction(pred) {
    const pill = el("predStatusPill");
    const note = el("predNoteText");
    if (!pill || !note || !pred) return;
    const span = pill.querySelector("span:last-child");
    pill.className = "status-pill";
    if (!pred.available) {
      span.textContent = "Menunggu Data";
      note.textContent = pred.note || "Belum ada riwayat.";
      return;
    }
    span.textContent = pred.predicted_status || "--";
    if (pred.predicted_status === "Lancar") pill.classList.add("ok");
    else if (pred.predicted_status === "Padat") pill.classList.add("warn");
    else if (pred.predicted_status === "Macet") pill.classList.add("err");
    note.textContent = `${pred.note} Skor proyeksi: ${pred.predicted_score}.`;
  }

  async function refreshPrediction() {
    try {
      const res = await Api.getPrediction();
      renderPrediction(res.prediction);
    } catch (_) {}
  }

  async function submitQuestion(question) {
    const q = (question || "").trim();
    if (!q) return;
    appendMessage("user", q);

    const thinking = document.createElement("div");
    thinking.className = "chat-bubble assistant";
    thinking.style.color = "var(--text-muted)";
    thinking.textContent = "Mencari kamera, mengambil frame live & data BMKG...";
    el("aiMessages").appendChild(thinking);
    el("aiMessages").scrollTop = el("aiMessages").scrollHeight;

    try {
      const res = await Api.askAi(q, null, sessionId);
      thinking.remove();
      appendMessage("assistant", res.answer, {
        snapshot_b64: res.snapshot_b64,
        heatmap_b64: res.heatmap_b64,
        llm_used: res.llm_used,
        temporal_frames_count: res.temporal_frames_count,
        navigation_actions: res.navigation_actions,
        matched_sources: res.matched_sources,
      });
      if (res.xai) renderXaiCard(res.xai);
      if (res.prediction) renderPrediction(res.prediction);
    } catch (err) {
      thinking.remove();
      appendMessage("assistant", `Terjadi kesalahan saat memproses pertanyaan: ${err.message}`);
    }
  }

  function init(openCameraCallback, navigateCallback) {
    if (openCameraCallback) onOpenCameraCb = openCameraCallback;
    if (navigateCallback) onNavigateCb = navigateCallback;
    if (initialized) return;
    initialized = true;

    appendMessage(
      "assistant",
      "Halo! Sebutkan saja **nama lokasi/jalan** di Sumatera Barat (contoh: *\"apakah jalan balaikota hari ini ramai?\"* atau *\"cek pasar alai\"*).\n" +
        "Saya akan otomatis mencari kamera CCTV-nya, mengambil **frame live di latar belakang**, menjalankan **deteksi kendaraan & orang (YOLO)**, mengecek **cuaca BMKG**, lalu menjelaskan hasilnya beserta tombol untuk langsung membuka kameranya."
    );

    el("aiChatForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = el("aiChatInput");
      const q = input.value;
      input.value = "";
      await submitQuestion(q);
    });

    el("aiClearChatBtn").addEventListener("click", () => {
      el("aiMessages").innerHTML = "";
      Api.clearAiMemory(sessionId).catch(() => {});
      appendMessage("assistant", "Riwayat percakapan & memori konteks dibersihkan. Silakan tanyakan lokasi CCTV lain.");
    });

    el("xaiRefreshBtn").addEventListener("click", refreshExplain);
    el("weatherRefreshBtn").addEventListener("click", refreshWeather);

    document.querySelectorAll(".ai-prompt-chip").forEach((chip) => {
      chip.addEventListener("click", () => submitQuestion(chip.dataset.q || ""));
    });
  }

  function onOpen() {
    init();
    refreshExplain();
    refreshWeather();
    refreshOllamaStatus();
    refreshPrediction();
    setTimeout(() => {
      const input = el("aiChatInput");
      if (input) input.focus();
    }, 60);
  }

  return { init, onOpen, submitQuestion, refreshExplain, refreshWeather, refreshOllamaStatus, refreshPrediction };
})();
