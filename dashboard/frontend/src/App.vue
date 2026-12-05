<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import * as echarts from "echarts/core";
import { GridComponent, TooltipComponent } from "echarts/components";
import { LineChart } from "echarts/charts";
import { CanvasRenderer } from "echarts/renderers";
import {
  Activity,
  BarChart3,
  Fan,
  Gauge,
  Lock,
  Monitor,
  Power,
  RefreshCw,
  Settings2,
  Shield,
  SlidersHorizontal,
  Sparkles,
  Sun,
  Wifi,
} from "lucide-vue-next";

echarts.use([GridComponent, TooltipComponent, LineChart, CanvasRenderer]);

const tabs = [
  { id: "overview", label: "概览", icon: Gauge },
  { id: "history", label: "历史", icon: BarChart3 },
  { id: "device", label: "设备", icon: Settings2 },
];

const metrics = [
  { key: "pm25", label: "PM2.5", unit: "ug/m3" },
  { key: "pm10", label: "PM10", unit: "ug/m3" },
  { key: "hcho", label: "甲醛", unit: "ug/m3" },
  { key: "tvoc", label: "TVOC", unit: "ug/m3" },
  { key: "temperature_humidity", label: "温湿度", unit: "" },
];

const metricFloors = {
  hcho: 10,
};

const modeOptions = [
  { label: "自动", action: "auto" },
  { label: "睡眠", action: "sleep" },
  { label: "手动", action: "manual" },
  { label: "风干", action: "drying" },
];

const activeTab = ref("overview");
const state = ref(null);
const cache = ref(null);
const history = ref(null);
const historyMetric = ref("pm25");
const historyRange = ref("24h");
const loading = ref(false);
const historyLoading = ref(false);
const controlMessage = ref("未发送控制");
const error = ref("");
const windSpeed = ref("");
const chartEl = ref(null);
let chart = null;
let timer = null;
let visualViewportCleanup = null;

const sensors = computed(() => state.value?.sensors || {});
const air = computed(() => state.value?.air || {});
const fanState = computed(() => state.value?.fan || {});
const switches = computed(() => state.value?.switches || {});
const filters = computed(() => state.value?.filters || {});

const onlineText = computed(() => {
  if (!state.value) return "连接中";
  return state.value.online ? "在线" : "离线";
});

const pm25Level = computed(() => {
  const value = Number(air.value.pm25);
  if (!Number.isFinite(value)) return "等待数据";
  if (value <= 35) return "空气优秀";
  if (value <= 75) return "轻度污染";
  return "需要关注";
});

function display(value, suffix = "") {
  if (value === undefined || value === null || value === "") return "--";
  return `${value}${suffix}`;
}

function onOff(value) {
  if (value === 1) return "开";
  if (value === 0) return "关";
  return "--";
}

async function getJson(url, options) {
  const res = await fetch(url, options);
  const payload = await res.json();
  if (!payload.ok) throw new Error(payload.error || "请求失败");
  return payload;
}

async function loadState() {
  loading.value = true;
  try {
    const payload = await getJson("/api/state");
    state.value = payload.data;
    cache.value = payload.cache;
    error.value = "";
    const speed = payload.data?.fan?.wind_speed;
    if (Number.isInteger(speed) && speed >= 1 && speed <= 6) {
      windSpeed.value = String(speed);
    } else if (!windSpeed.value) {
      windSpeed.value = "1";
    }
  } catch (err) {
    error.value = err.message;
  } finally {
    loading.value = false;
  }
}

async function loadHistory() {
  historyLoading.value = true;
  try {
    const payload = await getJson(
      `/api/history?metric=${encodeURIComponent(historyMetric.value)}&range=${encodeURIComponent(historyRange.value)}`,
    );
    history.value = payload.data;
    await nextTick();
    drawChart();
  } catch (err) {
    history.value = null;
    error.value = err.message;
  } finally {
    historyLoading.value = false;
  }
}

async function sendControl(action, items = null) {
  controlMessage.value = "发送中";
  try {
    await getJson("/api/control", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(items ? { action, items } : { action }),
    });
    controlMessage.value = "控制已发送";
    await loadState();
  } catch (err) {
    controlMessage.value = err.message;
  }
}

function setWind() {
  const value = Number(windSpeed.value);
  sendControl("wind", { WorkMode: 4, WindSpeed: value });
}

function toggleAction(key, onAction, offAction) {
  return switches.value[key] === 1 ? offAction : onAction;
}

function drawChart() {
  if (!chartEl.value || !history.value) return;
  chart ||= echarts.init(chartEl.value);
  const seriesKeys = (history.value.series || []).map((item) => item.key);
  const floors = seriesKeys.map((key) => metricFloors[key]).filter(Number.isFinite);
  const yMin = floors.length === seriesKeys.length && floors.length > 0 ? Math.min(...floors) : null;
  const series = (history.value.series || []).map((item, index) => ({
    name: item.key === "humidity" ? "湿度" : item.key === "temperature" ? "温度" : currentMetricLabel.value,
    type: "line",
    smooth: true,
    showSymbol: false,
    lineStyle: { width: 3 },
    itemStyle: { color: index === 0 ? "#2563eb" : "#0891b2" },
    data: (item.values || []).map((point) => [
      point.time,
      Math.max(Number(point.value), metricFloors[item.key] ?? Number.NEGATIVE_INFINITY),
    ]),
  }));
  chart.setOption({
    backgroundColor: "transparent",
    grid: { left: 36, right: 16, top: 24, bottom: 38 },
    tooltip: { trigger: "axis" },
    xAxis: {
      type: "category",
      boundaryGap: false,
      axisLabel: { color: "#66726d", hideOverlap: true },
      axisLine: { lineStyle: { color: "#d8e0dc" } },
      data: history.value.points.map((point) => point.date_time),
    },
    yAxis: {
      type: "value",
      min: yMin ?? "dataMin",
      axisLabel: { color: "#66726d" },
      splitLine: { lineStyle: { color: "#e5ece8" } },
    },
    series,
  });
  chart.resize();
}

const currentMetricLabel = computed(() => metrics.find((item) => item.key === historyMetric.value)?.label || "");
const currentMetricFloor = computed(() => metricFloors[historyMetric.value] ?? null);

watch([historyMetric, historyRange], loadHistory);
watch(activeTab, async (tab) => {
  if (tab === "history") {
    await nextTick();
    drawChart();
  }
});

function handleResize() {
  chart?.resize();
}

function updateVisualViewportInset() {
  const viewport = window.visualViewport;
  const bottomInset = viewport
    ? Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop)
    : 0;
  document.documentElement.style.setProperty("--browser-bottom-inset", `${Math.round(bottomInset)}px`);
}

function bindVisualViewport() {
  updateVisualViewportInset();
  const viewport = window.visualViewport;
  if (!viewport) return;
  viewport.addEventListener("resize", updateVisualViewportInset);
  viewport.addEventListener("scroll", updateVisualViewportInset);
  visualViewportCleanup = () => {
    viewport.removeEventListener("resize", updateVisualViewportInset);
    viewport.removeEventListener("scroll", updateVisualViewportInset);
    document.documentElement.style.removeProperty("--browser-bottom-inset");
  };
}

onMounted(async () => {
  await Promise.all([loadState(), loadHistory()]);
  timer = window.setInterval(loadState, 30000);
  window.addEventListener("resize", handleResize);
  bindVisualViewport();
});

onUnmounted(() => {
  if (timer) window.clearInterval(timer);
  window.removeEventListener("resize", handleResize);
  visualViewportCleanup?.();
  chart?.dispose();
});
</script>

<template>
  <main class="app-shell">
    <header class="topbar">
      <div>
        <h1>352 Z90</h1>
        <p class="eyebrow">{{ state?.name || "空气净化器" }}</p>
      </div>
      <div class="status-pill" :class="{ online: state?.online, offline: state && !state.online }">
        <span class="status-dot"></span>
        <span>{{ onlineText }}</span>
        <button class="icon-button" title="刷新" :disabled="loading" @click="loadState">
          <RefreshCw :size="18" />
        </button>
      </div>
    </header>

    <div v-if="error" class="notice">{{ error }}</div>

    <section v-show="activeTab === 'overview'" class="view overview-view">
      <div class="hero-panel">
        <div class="hero-copy">
          <span>{{ pm25Level }}</span>
          <strong>{{ display(air.pm25) }}</strong>
          <small>PM2.5 ug/m3</small>
        </div>
        <div class="device-mark" aria-hidden="true">
          <div class="air-stream"></div>
          <div class="z90-body">
            <span>{{ display(air.pm25) }}</span>
          </div>
        </div>
      </div>

      <div class="metric-grid">
        <article class="metric-card">
          <span>PM10</span>
          <strong>{{ display(air.pm10) }}</strong>
          <small>ug/m3</small>
        </article>
        <article class="metric-card">
          <span>甲醛</span>
          <strong>{{ display(air.hcho) }}</strong>
          <small>ug/m3</small>
        </article>
        <article class="metric-card">
          <span>TVOC</span>
          <strong>{{ display(air.tvoc) }}</strong>
          <small>ug/m3</small>
        </article>
        <article class="metric-card">
          <span>温湿度</span>
          <strong>{{ display(air.temperature, "°") }}</strong>
          <small>{{ display(air.humidity, "%") }}</small>
        </article>
      </div>

      <section class="control-panel">
        <div class="panel-head">
          <div>
            <h2>常用控制</h2>
            <p>{{ controlMessage }}</p>
          </div>
          <button class="power-button" @click="sendControl(state?.power_on ? 'power_off' : 'power_on')">
            <Power :size="18" />
            {{ state?.power_on ? "关机" : "开机" }}
          </button>
        </div>

        <div class="mode-row">
          <button
            v-for="mode in modeOptions"
            :key="mode.action"
            :class="{ active: fanState.mode_name === mode.label }"
            @click="sendControl(mode.action)"
          >
            {{ mode.label }}
          </button>
        </div>

        <div class="wind-control">
          <div>
            <span>风量档位</span>
            <strong>{{ display(fanState.wind_speed, "档") }}</strong>
            <small>当前风量 {{ display(fanState.wind_value, " m3/h") }}</small>
          </div>
          <div class="wind-input">
            <input v-model="windSpeed" type="range" min="1" max="6" step="1" />
            <button @click="setWind">设置 {{ windSpeed || "--" }} 档</button>
          </div>
        </div>
      </section>
    </section>

    <section v-show="activeTab === 'history'" class="view history-view">
      <div class="panel-head">
        <div>
          <h2>历史数据</h2>
          <p>{{ currentMetricLabel }} · {{ historyRange === "24h" ? "24小时" : "7天小时" }}</p>
          <p v-if="currentMetricFloor !== null">低于 {{ currentMetricFloor }} 按检出下限显示</p>
        </div>
        <button class="icon-button" :disabled="historyLoading" title="刷新历史" @click="loadHistory">
          <RefreshCw :size="18" />
        </button>
      </div>

      <div class="segmented">
        <button
          v-for="metric in metrics"
          :key="metric.key"
          :class="{ active: historyMetric === metric.key }"
          @click="historyMetric = metric.key"
        >
          {{ metric.label }}
        </button>
      </div>

      <div class="range-row">
        <button :class="{ active: historyRange === '24h' }" @click="historyRange = '24h'">24小时</button>
        <button :class="{ active: historyRange === '7d' }" @click="historyRange = '7d'">7天小时</button>
      </div>

      <div ref="chartEl" class="chart"></div>
    </section>

    <section v-show="activeTab === 'device'" class="view device-view">
      <div class="device-summary">
        <div>
          <span>工作模式</span>
          <strong>{{ fanState.mode_name || "--" }}</strong>
        </div>
        <div>
          <span>Wi-Fi RSSI</span>
          <strong>{{ display(sensors.wifi_rssi) }}</strong>
        </div>
      </div>

      <div class="switch-grid">
        <button
          :class="{ active: switches.screen === 1 }"
          :aria-pressed="switches.screen === 1"
          @click="sendControl(toggleAction('screen', 'screen_on', 'screen_off'))"
        >
          <Monitor :size="18" />
          <span>屏幕</span>
          <strong>{{ onOff(switches.screen) }}</strong>
          <i class="switch-toggle" aria-hidden="true"></i>
        </button>
        <button
          :class="{ active: switches.uv === 1 }"
          :aria-pressed="switches.uv === 1"
          @click="sendControl(toggleAction('uv', 'uv_on', 'uv_off'))"
        >
          <Sun :size="18" />
          <span>UV</span>
          <strong>{{ onOff(switches.uv) }}</strong>
          <i class="switch-toggle" aria-hidden="true"></i>
        </button>
        <button
          :class="{ active: switches.pci === 1 }"
          :aria-pressed="switches.pci === 1"
          @click="sendControl(toggleAction('pci', 'pci_on', 'pci_off'))"
        >
          <Sparkles :size="18" />
          <span>PCI</span>
          <strong>{{ onOff(switches.pci) }}</strong>
          <i class="switch-toggle" aria-hidden="true"></i>
        </button>
        <button
          :class="{ active: switches.child_lock === 1 }"
          :aria-pressed="switches.child_lock === 1"
          @click="sendControl(toggleAction('child_lock', 'child_lock_on', 'child_lock_off'))"
        >
          <Lock :size="18" />
          <span>儿童锁</span>
          <strong>{{ onOff(switches.child_lock) }}</strong>
          <i class="switch-toggle" aria-hidden="true"></i>
        </button>
        <button
          :class="{ active: switches.standby_sensor === 1 }"
          :aria-pressed="switches.standby_sensor === 1"
          @click="sendControl(toggleAction('standby_sensor', 'standby_sensor_on', 'standby_sensor_off'))"
        >
          <Activity :size="18" />
          <span>待机传感</span>
          <strong>{{ onOff(switches.standby_sensor) }}</strong>
          <i class="switch-toggle" aria-hidden="true"></i>
        </button>
      </div>

      <div class="detail-list">
        <div><Shield :size="18" /><span>滤芯 1</span><strong>{{ display(filters.filter_1, "%") }}</strong></div>
        <div><Shield :size="18" /><span>滤芯 2</span><strong>{{ display(filters.filter_2, "%") }}</strong></div>
        <div><Shield :size="18" /><span>滤芯 3</span><strong>{{ display(filters.filter_3, "%") }}</strong></div>
        <div><Wifi :size="18" /><span>固件</span><strong>{{ display(sensors.hardware_firmware_version) }}</strong></div>
        <div><Fan :size="18" /><span>缓存</span><strong>{{ cache?.has_iot_token ? "已就绪" : "未就绪" }}</strong></div>
        <div><SlidersHorizontal :size="18" /><span>控制反馈</span><strong>{{ controlMessage }}</strong></div>
      </div>
    </section>

    <nav class="bottom-nav" aria-label="主导航">
      <button v-for="tab in tabs" :key="tab.id" :class="{ active: activeTab === tab.id }" @click="activeTab = tab.id">
        <component :is="tab.icon" :size="20" />
        <span>{{ tab.label }}</span>
      </button>
    </nav>
  </main>
</template>
