<script setup>
import { ref, watch, nextTick } from "vue";

const props = defineProps({
  logs: { type: Array, required: true },
  isRunning: { type: Boolean, required: true },
});

defineEmits(["clear"]);

/** 面板展开/折叠 */
const expanded = ref(true);

/** 自动滚动开关 */
const autoScroll = ref(true);

/** 日志容器 ref */
const logContainer = ref(null);

/** 日志变化时自动滚动到底部 */
watch(
  () => props.logs.length,
  async () => {
    if (!autoScroll.value || !logContainer.value) return;
    await nextTick();
    logContainer.value.scrollTop = logContainer.value.scrollHeight;
  },
);

/** 当爬取开始时自动展开面板 */
watch(
  () => props.isRunning,
  (running) => {
    if (running) expanded.value = true;
  },
);

/** 为日志消息添加颜色高亮 */
function logClass(msg) {
  if (msg.includes("[ERROR]")) return "text-red-400";
  if (msg.includes("[WARNING]")) return "text-amber-400";
  if (msg.includes("成功") || msg.includes("success")) return "text-green-400";
  if (msg.includes("===")) return "text-primary font-medium";
  return "text-slate-400";
}
</script>

<template>
  <div class="rounded-xl border border-slate-800 bg-slate-900/30">
    <!-- 面板标题栏 -->
    <button
      class="flex w-full cursor-pointer items-center justify-between px-4 py-3 text-sm font-medium text-slate-400 transition-colors duration-200 hover:text-slate-200"
      @click="expanded = !expanded"
    >
      <div class="flex items-center gap-2">
        <svg class="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke-width="1.5" stroke="currentColor">
          <path stroke-linecap="round" stroke-linejoin="round" d="m6.75 7.5 3 2.25-3 2.25m4.5 0h3m-9 8.25h13.5A2.25 2.25 0 0 0 21 18V6a2.25 2.25 0 0 0-2.25-2.25H5.25A2.25 2.25 0 0 0 3 6v12a2.25 2.25 0 0 0 2.25 2.25Z" />
        </svg>
        运行日志
        <span v-if="logs.length > 0" class="rounded-full bg-slate-800 px-2 py-0.5 text-xs text-slate-500">
          {{ logs.length }}
        </span>
        <!-- 运行中指示器 -->
        <span v-if="isRunning" class="flex items-center gap-1 text-xs text-green-400">
          <span class="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-green-400"></span>
          实时
        </span>
      </div>

      <!-- 展开/折叠箭头 -->
      <svg
        class="h-4 w-4 transition-transform duration-200"
        :class="{ 'rotate-180': expanded }"
        fill="none"
        viewBox="0 0 24 24"
        stroke-width="2"
        stroke="currentColor"
      >
        <path stroke-linecap="round" stroke-linejoin="round" d="m19.5 8.25-7.5 7.5-7.5-7.5" />
      </svg>
    </button>

    <!-- 日志内容 -->
    <div v-show="expanded" class="border-t border-slate-800">
      <!-- 工具栏 -->
      <div class="flex items-center justify-between border-b border-slate-800/50 px-4 py-1.5 text-xs text-slate-600">
        <label class="flex cursor-pointer items-center gap-1.5">
          <input
            v-model="autoScroll"
            type="checkbox"
            class="h-3 w-3 cursor-pointer rounded border-slate-600 bg-slate-800 text-primary focus:ring-primary/30"
          />
          自动滚动
        </label>
        <button
          v-if="logs.length > 0"
          class="cursor-pointer transition-colors duration-200 hover:text-slate-400"
          @click="$emit('clear')"
        >
          清空
        </button>
      </div>

      <!-- 日志列表 -->
      <div
        ref="logContainer"
        class="log-panel h-64 overflow-y-auto px-4 py-2 font-mono text-xs leading-5"
      >
        <div v-if="logs.length === 0" class="flex h-full items-center justify-center text-slate-600">
          {{ isRunning ? "等待日志输出..." : "点击「开始爬取」查看实时日志" }}
        </div>
        <div
          v-for="(log, idx) in logs"
          :key="idx"
          :class="logClass(log)"
          class="whitespace-pre-wrap break-all"
        >{{ log }}</div>
      </div>
    </div>
  </div>
</template>
