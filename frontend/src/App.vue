<script setup>
import { ref, onMounted, onUnmounted } from "vue";
import StatusCards from "./components/StatusCards.vue";
import CompanyTable from "./components/CompanyTable.vue";
import LogPanel from "./components/LogPanel.vue";
import ActionBar from "./components/ActionBar.vue";

// ---------------------------------------------------------------------------
// 响应式状态
// ---------------------------------------------------------------------------

/** 爬取记录 { "02692": { name, status, file_count, scraped_at, ... } } */
const records = ref({});

/** 下载文件信息 { "02692": [{ name, size }] } */
const downloads = ref({});

/** 爬虫运行状态 */
const scraper = ref({ is_running: false, current_company: null, progress: { current: 0, total: 0 } });

/** 实时日志消息 */
const logs = ref([]);

/** 页面加载状态 */
const loading = ref(true);

/** 错误消息 */
const error = ref(null);

/** SSE 连接实例 */
let eventSource = null;

// ---------------------------------------------------------------------------
// API 调用
// ---------------------------------------------------------------------------

/** 获取系统状态 */
async function fetchStatus() {
  try {
    const res = await fetch("/api/status");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    records.value = data.records;
    downloads.value = data.downloads;
    scraper.value = data.scraper;
    error.value = null;
  } catch (err) {
    error.value = "无法连接到后端服务";
    console.error("fetchStatus error:", err);
  } finally {
    loading.value = false;
  }
}

/** 启动爬取任务（含轮询和 SSE 连接） */
async function handleScrape() {
  try {
    const res = await fetch("/api/scrape", { method: "POST" });
    if (!res.ok) {
      const data = await res.json();
      throw new Error(data.detail || `HTTP ${res.status}`);
    }
    scraper.value.is_running = true;
    logs.value = [];
    connectSSE();
    startPolling();
  } catch (err) {
    error.value = err.message;
  }
}

/** 清空日志 */
function clearLogs() {
  logs.value = [];
}

/** 重置公司爬取状态 */
async function resetCompany(code) {
  try {
    const res = await fetch(`/api/reset/${code}`, { method: "POST" });
    if (!res.ok) {
      const data = await res.json();
      throw new Error(data.detail || `HTTP ${res.status}`);
    }
    await fetchStatus();
  } catch (err) {
    error.value = err.message;
  }
}

// ---------------------------------------------------------------------------
// SSE 实时日志
// ---------------------------------------------------------------------------

function connectSSE() {
  if (eventSource) {
    eventSource.close();
  }

  eventSource = new EventSource("/api/logs");

  eventSource.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);
      if (data.message) {
        logs.value.push(data.message);
        // 限制日志条数，防止内存溢出
        if (logs.value.length > 500) {
          logs.value = logs.value.slice(-300);
        }
      }
    } catch {
      // 忽略解析失败的消息（如心跳）
    }
  };

  eventSource.onerror = () => {
    // 连接断开时刷新状态
    setTimeout(async () => {
      await fetchStatus();
      if (scraper.value.is_running) {
        // 爬虫仍在运行，重新连接 SSE
        connectSSE();
      } else if (eventSource) {
        eventSource.close();
        eventSource = null;
      }
    }, 2000);
  };
}

// ---------------------------------------------------------------------------
// 定时刷新状态（爬取运行中时）
// ---------------------------------------------------------------------------

let pollTimer = null;

function startPolling() {
  pollTimer = setInterval(async () => {
    await fetchStatus();
    // 爬取结束后停止轮询和 SSE
    if (!scraper.value.is_running) {
      stopPolling();
      if (eventSource) {
        eventSource.close();
        eventSource = null;
      }
    }
  }, 3000);
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

// ---------------------------------------------------------------------------
// 生命周期
// ---------------------------------------------------------------------------

onMounted(async () => {
  await fetchStatus();
  // 如果爬虫正在运行，连接 SSE 并开始轮询
  if (scraper.value.is_running) {
    connectSSE();
    startPolling();
  }
});

onUnmounted(() => {
  stopPolling();
  if (eventSource) {
    eventSource.close();
  }
});
</script>

<template>
  <div class="min-h-screen flex flex-col">
    <!-- 顶部导航 -->
    <header class="sticky top-0 z-30 border-b border-slate-800 bg-slate-950/80 backdrop-blur-md">
      <div class="mx-auto flex max-w-7xl items-center justify-between px-4 py-3 sm:px-6">
        <div class="flex items-center gap-3">
          <!-- Logo: 简约文件图标 -->
          <div class="flex h-9 w-9 items-center justify-center rounded-lg bg-primary/10">
            <svg class="h-5 w-5 text-primary" fill="none" viewBox="0 0 24 24" stroke-width="1.5" stroke="currentColor">
              <path stroke-linecap="round" stroke-linejoin="round" d="M19.5 14.25v-2.625a3.375 3.375 0 0 0-3.375-3.375h-1.5A1.125 1.125 0 0 1 13.5 7.125v-1.5a3.375 3.375 0 0 0-3.375-3.375H8.25m2.25 0H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 0 0-9-9Z" />
            </svg>
          </div>
          <div>
            <h1 class="text-lg font-semibold leading-tight">HKEX 展示文件爬虫</h1>
            <p class="text-xs text-slate-500">港交所新上市公司文件自动下载</p>
          </div>
        </div>

        <!-- 运行状态指示 -->
        <div class="flex items-center gap-2 text-sm">
          <span
            class="inline-block h-2 w-2 rounded-full"
            :class="scraper.is_running ? 'bg-green-400 animate-pulse' : 'bg-slate-600'"
          ></span>
          <span class="text-slate-400">
            {{ scraper.is_running ? "运行中" : "空闲" }}
          </span>
        </div>
      </div>
    </header>

    <!-- 主内容 -->
    <main class="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">
      <!-- 错误提示 -->
      <div
        v-if="error"
        class="mb-6 flex items-center gap-3 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300"
      >
        <svg class="h-5 w-5 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke-width="1.5" stroke="currentColor">
          <path stroke-linecap="round" stroke-linejoin="round" d="M12 9v3.75m9-.75a9 9 0 1 1-18 0 9 9 0 0 1 18 0Zm-9 3.75h.008v.008H12v-.008Z" />
        </svg>
        <span>{{ error }}</span>
        <button class="ml-auto cursor-pointer text-red-400 hover:text-red-300" @click="error = null">
          <svg class="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke-width="2" stroke="currentColor">
            <path stroke-linecap="round" stroke-linejoin="round" d="M6 18 18 6M6 6l12 12" />
          </svg>
        </button>
      </div>

      <!-- 加载中 -->
      <div v-if="loading" class="flex items-center justify-center py-20 text-slate-500">
        <svg class="mr-3 h-5 w-5 animate-spin" viewBox="0 0 24 24" fill="none">
          <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4" />
          <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
        </svg>
        正在加载...
      </div>

      <template v-else>
        <!-- 统计卡片 -->
        <StatusCards :records="records" :scraper="scraper" />

        <!-- 操作栏 -->
        <ActionBar
          :is-running="scraper.is_running"
          :has-records="Object.keys(records).length > 0"
          @scrape="handleScrape"
        />

        <!-- 公司表格 -->
        <CompanyTable
          :records="records"
          :downloads="downloads"
          :current-company="scraper.current_company"
          @reset="resetCompany"
        />

        <!-- 日志面板 -->
        <LogPanel :logs="logs" :is-running="scraper.is_running" @clear="clearLogs" />
      </template>
    </main>

    <!-- 底部 -->
    <footer class="border-t border-slate-800 py-4 text-center text-xs text-slate-600">
      HKEX Document Scraper &middot; Data from
      <a
        href="https://www2.hkexnews.hk"
        target="_blank"
        rel="noopener"
        class="cursor-pointer text-slate-500 transition-colors duration-200 hover:text-primary"
      >HKEXnews</a>
    </footer>
  </div>
</template>
