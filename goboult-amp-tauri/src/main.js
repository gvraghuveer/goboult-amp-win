const { invoke } = window.__TAURI__.core;
const { listen } = window.__TAURI__.event;

const BAND_LABELS = ["31", "62", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"];
const PRESETS = {
  0: { name: "Default", bands: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0] },
  1: { name: "Rock", bands: [-2, 0, 2, 4, -2, -2, 0, 0, 4, 4] },
  2: { name: "Pop", bands: [3, 1, 0, -2, -4, -4, -2, 0, 1, 2] },
  3: { name: "Classical", bands: [0, 8, 8, 4, 0, 0, 0, 0, 2, 2] },
  4: { name: "Jazz", bands: [0, 0, 0, 4, 4, 4, 0, 2, 3, 4] },
  5: { name: "Custom", bands: [4, 8, 2, 2, 0, 0, 0, 0, 8, 4] },
};

let bands = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0];
let activePreset = 0;
let isPhoneMode = false;
let currentMac = "";

const sliderEls = [];
const dbValEls = [];
const presetBtnEls = {};

function sendSidecar(obj) {
  invoke("send_cmd", { payload: JSON.stringify(obj) }).catch((err) => {
    console.warn("send_cmd failed:", err);
  });
}

function fmtDb(v) {
  return v === 0 ? "0 dB" : v > 0 ? `+${v} dB` : `${v} dB`;
}

function setStatus(state, text) {
  const badge = document.getElementById("status-badge");
  const label = document.getElementById("status-text");
  if (badge) badge.className = `status ${state}`;
  if (label) label.textContent = text;
}

function setMacLabel(mac) {
  const el = document.getElementById("mac-label");
  if (el && mac) {
    currentMac = mac;
    el.textContent = mac;
  }
}

function updateBattery(key, rawText) {
  const valEl = document.getElementById(`batt-${key}-val`);
  const ringEl = document.getElementById(`ring-${key}`);
  if (!valEl || !ringEl) return;

  valEl.textContent = rawText || "N/A";
  const match = String(rawText || "").match(/(\d+)/);
  const isCase = key === "case";

  if (!match) {
    ringEl.style.background = isCase
      ? "conic-gradient(var(--blue) 0deg, rgba(67,185,232,.15) 0deg)"
      : "conic-gradient(var(--mint) 0deg, rgba(57,239,173,.15) 0deg)";
    return;
  }

  const pct = Math.max(0, Math.min(100, parseInt(match[1], 10)));
  const deg = (pct / 100) * 360;

  let color = isCase ? "var(--blue)" : "var(--mint)";
  let track = isCase ? "rgba(67,185,232,.15)" : "rgba(57,239,173,.15)";

  if (pct < 20) {
    color = "var(--red)";
    track = "rgba(240,68,91,.18)";
  } else if (pct < 50 && !isCase) {
    color = "var(--amber)";
    track = "rgba(245,185,76,.18)";
  }

  ringEl.style.background = `conic-gradient(${color} ${deg}deg, ${track} ${deg}deg)`;
}

function setActiveNoise(mode) {
  document.querySelectorAll(".noise-option").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.mode === mode);
  });
}

function highlightPreset(id) {
  activePreset = id;
  Object.entries(presetBtnEls).forEach(([pid, btn]) => {
    btn.classList.toggle("active", Number(pid) === id);
  });
}

function drawCurve() {
  const w = 800;
  const midY = 80; // matches grid-zero line in viewBox 0 0 800 160
  const amp = 70;  // maps -12..+12 to 150..10
  const step = w / (bands.length - 1);

  const pts = bands.map((v, i) => ({
    x: i * step,
    y: midY - (v / 12) * amp,
  }));

  let d = `M ${pts[0].x} ${pts[0].y}`;
  for (let i = 1; i < pts.length; i++) {
    const cx = (pts[i - 1].x + pts[i].x) / 2;
    d += ` C ${cx} ${pts[i - 1].y}, ${cx} ${pts[i].y}, ${pts[i].x} ${pts[i].y}`;
  }

  const areaD = `${d} L ${pts[pts.length - 1].x} 150 L ${pts[0].x} 150 Z`;

  const areaEl = document.getElementById("eq-area");
  const glowEl = document.getElementById("eq-glow");
  const pathEl = document.getElementById("eq-path");
  const dotsG = document.getElementById("eq-dots");

  if (areaEl) areaEl.setAttribute("d", areaD);
  if (glowEl) glowEl.setAttribute("d", d);
  if (pathEl) pathEl.setAttribute("d", d);
  if (dotsG) {
    dotsG.innerHTML = pts
      .map((p) => `<circle cx="${p.x}" cy="${p.y}" r="4.5" class="eq-dot" />`)
      .join("");
  }
}

function setSliders(newBands) {
  bands = [...newBands];
  bands.forEach((v, i) => {
    if (sliderEls[i]) sliderEls[i].value = v;
    if (dbValEls[i]) dbValEls[i].textContent = fmtDb(v);
  });
  drawCurve();
}

function buildUI() {
  // Preset buttons
  const presetRow = document.getElementById("preset-row");
  Object.entries(PRESETS).forEach(([id, preset]) => {
    const btn = document.createElement("button");
    btn.className = "preset-btn";
    btn.textContent = preset.name;
    btn.addEventListener("click", () => {
      const pid = Number(id);
      setSliders(preset.bands);
      highlightPreset(pid);
      sendSidecar({ cmd: "preset", id: pid });
    });
    presetRow.appendChild(btn);
    presetBtnEls[id] = btn;
  });

  // 10-band EQ sliders
  const slidersGrid = document.getElementById("sliders-grid");
  BAND_LABELS.forEach((freq, idx) => {
    const col = document.createElement("div");
    col.className = "slider-col";

    const val = document.createElement("span");
    val.className = "db-val";
    val.textContent = "0 dB";

    const wrap = document.createElement("div");
    wrap.className = "slider-wrap";

    const input = document.createElement("input");
    input.type = "range";
    input.min = "-12";
    input.max = "12";
    input.step = "1";
    input.value = "0";
    input.className = "eq-slider";
    input.addEventListener("input", () => {
      const iv = parseInt(input.value, 10);
      bands[idx] = iv;
      val.textContent = fmtDb(iv);
      highlightPreset(5);
      drawCurve();
    });

    const lbl = document.createElement("span");
    lbl.className = "freq-lbl";
    lbl.textContent = `${freq}Hz`;

    wrap.appendChild(input);
    col.append(val, wrap, lbl);
    slidersGrid.appendChild(col);

    sliderEls.push(input);
    dbValEls.push(val);
  });

  // Noise Control buttons
  document.querySelectorAll(".noise-option").forEach((btn) => {
    btn.addEventListener("click", () => {
      const mode = btn.dataset.mode;
      setActiveNoise(mode);
      sendSidecar({ cmd: "anc", mode });
    });
  });

  // Release for Phone / Connect toggle
  const connBtn = document.getElementById("conn-btn");
  connBtn.addEventListener("click", () => {
    if (!isPhoneMode) {
      isPhoneMode = true;
      sendSidecar({ cmd: "disconnect" });
      setStatus("phone_mode", "Phone mode");
      connBtn.innerHTML = `<span class="btn-icon">↙</span> Connect`;
      connBtn.className = "btn btn-connect";
    } else {
      isPhoneMode = false;
      sendSidecar(currentMac ? { cmd: "connect", mac: currentMac } : { cmd: "connect" });
      setStatus("connecting", "Connecting...");
      connBtn.innerHTML = `<span class="btn-icon">↗</span> Release for Phone`;
      connBtn.className = "btn btn-danger";
    }
  });

  // Footer buttons
  document.getElementById("reset-btn").addEventListener("click", () => {
    setSliders(PRESETS[0].bands);
    highlightPreset(0);
    sendSidecar({ cmd: "preset", id: 0 });
  });

  document.getElementById("apply-eq-btn").addEventListener("click", () => {
    highlightPreset(5);
    sendSidecar({ cmd: "custom_eq", bands });
  });

  highlightPreset(0);
  drawCurve();
}

// Listen for sidecar JSON events
listen("sidecar-event", (event) => {
  let msg;
  try {
    msg = JSON.parse(event.payload);
  } catch {
    return;
  }

  switch (msg.type) {
    case "status": {
      const labels = {
        searching: "Looking for Goboult...",
        connecting: "Connecting...",
        connected: "Connected",
        retrying: "Retrying...",
        auth_failed: "Auth failed",
        phone_mode: "Phone mode",
        disconnected: "Disconnected",
      };
      setStatus(msg.state, labels[msg.state] || msg.state);
      if (msg.mac) setMacLabel(msg.mac);
      break;
    }
    case "devices": {
      const list = Array.isArray(msg.list) ? msg.list : [];
      if (list.length > 0 && !currentMac) {
        setMacLabel(list[0].mac);
      } else if (list.length === 0 && !currentMac) {
        const el = document.getElementById("mac-label");
        if (el) el.textContent = "No Goboult paired";
      }
      break;
    }
    case "battery":
      updateBattery("left", msg.left);
      updateBattery("right", msg.right);
      updateBattery("case", msg.case);
      break;
    case "anc_sync":
      if (msg.mode) setActiveNoise(msg.mode);
      break;
    case "eq_sync":
      if (Array.isArray(msg.bands) && msg.bands.length === 10) {
        setSliders(msg.bands);
      }
      if (typeof msg.preset === "number") {
        highlightPreset(msg.preset === 6 ? 5 : msg.preset);
      }
      break;
    case "error":
      console.warn("[sidecar]", msg.message);
      break;
  }
});

buildUI();