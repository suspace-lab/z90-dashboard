const $ = (id) => document.getElementById(id);

const stateIds = {
  pm25: "pm25",
  pm10: "pm10",
  hcho: "hcho",
  tvoc: "tvoc",
  temperature: "temperature",
  humidity: "humidity",
};

function text(id, value, fallback = "--") {
  $(id).textContent = value === undefined || value === null || value === "" ? fallback : value;
}

function modeName(value) {
  const names = { 0: "待机", 1: "自动", 2: "睡眠", 3: "Skin", 4: "手动", 5: "风干中" };
  return names[value] ?? value ?? "--";
}

function onOff(value) {
  return value === 1 ? "开" : value === 0 ? "关" : "--";
}

async function getJson(url, options) {
  const res = await fetch(url, options);
  const data = await res.json();
  if (!data.ok) throw new Error(data.error || "请求失败");
  return data.data;
}

function updateOnline(ok, message) {
  $("onlineDot").className = `dot ${ok ? "ok" : "bad"}`;
  $("onlineText").textContent = message;
}

async function loadState() {
  try {
    const payload = await getJson("/api/state");
    const data = payload.data || payload;
    const sensors = data.sensors || {};
    Object.entries(stateIds).forEach(([key, id]) => text(id, sensors[key]));
    text("pm25Hero", sensors.pm25);
    text("subtitle", `${data.name || "Z90"} · ${data.status === 1 ? "在线" : "离线"}`);
    text("workMode", modeName(sensors.work_mode));
    text("windValue", sensors.wind_value === undefined ? "--" : `${sensors.wind_value} m³/h`);
    text("windSpeed", sensors.wind_speed === undefined ? "--" : `${sensors.wind_speed}档`);
    if (Number.isInteger(sensors.wind_speed) && sensors.wind_speed >= 0 && sensors.wind_speed <= 6) {
      $("windInput").value = String(sensors.wind_speed);
    }
    text("screenState", onOff(sensors.illumination));
    text("uvState", onOff(sensors.uv_led));
    text("pciState", onOff(sensors.pci));
    text("filter1", sensors.filter_1_percent === undefined ? "--" : `${sensors.filter_1_percent}%`);
    text("filter2", sensors.filter_2_percent === undefined ? "--" : `${sensors.filter_2_percent}%`);
    text("filter3", sensors.filter_3_percent === undefined ? "--" : `${sensors.filter_3_percent}%`);
    updateOnline(true, "已连接");
  } catch (err) {
    updateOnline(false, err.message);
  }
}

function metricKeys(metric) {
  if (metric === "temperature_humidity") return ["temperature", "humidity"];
  return [metric];
}

function drawChart(rows, metric) {
  const canvas = $("historyChart");
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, w, h);

  const keys = metricKeys(metric);
  const values = rows.flatMap((row) => keys.map((key) => Number(row[key])).filter(Number.isFinite));
  if (!values.length) {
    ctx.fillStyle = "#66726d";
    ctx.fillText("没有历史数据", 24, 42);
    return;
  }

  const pad = { l: 46, r: 18, t: 20, b: 38 };
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = Math.max(1, max - min);

  ctx.strokeStyle = "#d8e0dc";
  ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = pad.t + ((h - pad.t - pad.b) * i) / 4;
    ctx.beginPath();
    ctx.moveTo(pad.l, y);
    ctx.lineTo(w - pad.r, y);
    ctx.stroke();
  }

  const colors = ["#1f7a5c", "#2f6fa3"];
  keys.forEach((key, index) => {
    ctx.strokeStyle = colors[index];
    ctx.lineWidth = 3;
    ctx.beginPath();
    rows.forEach((row, i) => {
      const x = pad.l + ((w - pad.l - pad.r) * i) / Math.max(1, rows.length - 1);
      const value = Number(row[key]);
      const y = h - pad.b - ((value - min) / span) * (h - pad.t - pad.b);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
  });

  ctx.fillStyle = "#66726d";
  ctx.font = "13px -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif";
  ctx.fillText(String(max), 10, pad.t + 5);
  ctx.fillText(String(min), 10, h - pad.b);
  if (rows[0]) ctx.fillText(rows[0].date_time || "", pad.l, h - 12);
  if (rows.at(-1)) {
    const label = rows.at(-1).date_time || "";
    ctx.fillText(label, Math.max(pad.l, w - pad.r - ctx.measureText(label).width), h - 12);
  }
}

async function loadHistory() {
  const metric = $("metricSelect").value;
  try {
    const raw = await getJson(`/api/history?metric=${encodeURIComponent(metric)}&size=24`);
    const rows = ((raw.data || {}).statistics || []);
    drawChart(rows, metric);
  } catch (err) {
    const canvas = $("historyChart");
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "#b75e2b";
    ctx.fillText(err.message, 24, 42);
  }
}

async function sendControl(action, items) {
  $("controlStatus").textContent = "发送中";
  try {
    await getJson("/api/control", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(items ? { action, items } : { action }),
    });
    $("controlStatus").textContent = "控制已发送";
    await loadState();
  } catch (err) {
    $("controlStatus").textContent = err.message;
  }
}

document.querySelectorAll("[data-action]").forEach((btn) => {
  btn.addEventListener("click", () => sendControl(btn.dataset.action));
});

$("windBtn").addEventListener("click", () => {
  const value = Number($("windInput").value);
  sendControl("wind", { WorkMode: 4, WindSpeed: value });
});

$("refreshBtn").addEventListener("click", () => {
  loadState();
  loadHistory();
});

$("metricSelect").addEventListener("change", loadHistory);

loadState();
loadHistory();
setInterval(loadState, 30000);
