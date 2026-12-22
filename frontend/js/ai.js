const AiPanel = (() => {
  let initialized = false;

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

  function appendMessage(role, content) {
    const box = el("aiMessages");
    const div = document.createElement("div");
    div.className = `chat-bubble ${role}`;
    div.innerHTML = role === "assistant" ? renderMarkdownLight(content) : escapeHtml(content);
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

  async function submitQuestion(question) {
    const q = (question || "").trim();
    if (!q) return;
    appendMessage("user", q);

    const thinking = document.createElement("div");
    thinking.className = "chat-bubble assistant";
    thinking.style.color = "var(--text-muted)";
    thinking.textContent = "Menganalisis deteksi & data BMKG...";
    el("aiMessages").appendChild(thinking);
    el("aiMessages").scrollTop = el("aiMessages").scrollHeight;

    try {
      const res = await Api.askAi(q);
      thinking.remove();
      appendMessage("assistant", res.answer);
      if (res.xai) renderXaiCard(res.xai);
    } catch (err) {
      thinking.remove();
      appendMessage("assistant", `Terjadi kesalahan saat memproses pertanyaan: ${err.message}`);
    }
  }

  function init() {
    if (initialized) return;
    initialized = true;

    appendMessage(
      "assistant",
      "Halo! Saya **Asisten Explainable AI** untuk CCTV Vision Sumatera Barat.\n" +
        "Saya bisa menjelaskan apakah jalan sedang **Lancar / Padat / Macet** beserta alasan perhitungannya dari jumlah kendaraan & orang, mengambil **prakiraan cuaca resmi BMKG**, serta melaporkan kondisi model YOLO."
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
      appendMessage("assistant", "Riwayat percakapan dibersihkan. Silakan ajukan pertanyaan baru.");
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
    setTimeout(() => {
      const input = el("aiChatInput");
      if (input) input.focus();
    }, 60);
  }

  return { init, onOpen, submitQuestion, refreshExplain, refreshWeather };
})();
