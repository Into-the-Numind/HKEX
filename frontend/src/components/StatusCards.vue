<script setup>
import { computed } from "vue";

const props = defineProps({
  records: { type: Object, required: true },
  scraper: { type: Object, required: true },
});

/** 各状态统计 */
const stats = computed(() => {
  const entries = Object.values(props.records);
  return {
    total: entries.length,
    success: entries.filter((r) => r.status === "success").length,
    pending: entries.filter((r) => r.status === "failed" || r.status === "partial").length,
    noDoc: entries.filter((r) => r.status === "no_documents").length,
    totalFiles: entries.reduce((sum, r) => sum + (r.file_count || 0), 0),
  };
});

const cards = computed(() => [
  {
    label: "已记录公司",
    value: stats.value.total,
    icon: "building",
    color: "text-primary",
    bg: "bg-primary/10",
  },
  {
    label: "爬取成功",
    value: stats.value.success,
    icon: "check",
    color: "text-green-400",
    bg: "bg-green-400/10",
  },
  {
    label: "需重试",
    value: stats.value.pending,
    icon: "retry",
    color: "text-amber-400",
    bg: "bg-amber-400/10",
  },
  {
    label: "文件总数",
    value: stats.value.totalFiles,
    icon: "file",
    color: "text-violet-400",
    bg: "bg-violet-400/10",
  },
]);
</script>

<template>
  <div class="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4 sm:gap-4">
    <div
      v-for="card in cards"
      :key="card.label"
      class="rounded-xl border border-slate-800 bg-slate-900/50 p-4"
    >
      <div class="flex items-center gap-3">
        <div :class="[card.bg, 'flex h-10 w-10 items-center justify-center rounded-lg']">
          <!-- building -->
          <svg v-if="card.icon === 'building'" :class="[card.color, 'h-5 w-5']" fill="none" viewBox="0 0 24 24" stroke-width="1.5" stroke="currentColor">
            <path stroke-linecap="round" stroke-linejoin="round" d="M2.25 21h19.5m-18-18v18m10.5-18v18m6-13.5V21M6.75 6.75h.75m-.75 3h.75m-.75 3h.75m3-6h.75m-.75 3h.75m-.75 3h.75M6.75 21v-3.375c0-.621.504-1.125 1.125-1.125h2.25c.621 0 1.125.504 1.125 1.125V21M3 3h12m-.75 4.5H21m-3.75 3H21m-3.75 3H21" />
          </svg>
          <!-- check -->
          <svg v-else-if="card.icon === 'check'" :class="[card.color, 'h-5 w-5']" fill="none" viewBox="0 0 24 24" stroke-width="1.5" stroke="currentColor">
            <path stroke-linecap="round" stroke-linejoin="round" d="M9 12.75 11.25 15 15 9.75M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z" />
          </svg>
          <!-- retry -->
          <svg v-else-if="card.icon === 'retry'" :class="[card.color, 'h-5 w-5']" fill="none" viewBox="0 0 24 24" stroke-width="1.5" stroke="currentColor">
            <path stroke-linecap="round" stroke-linejoin="round" d="M16.023 9.348h4.992v-.001M2.985 19.644v-4.992m0 0h4.992m-4.993 0 3.181 3.183a8.25 8.25 0 0 0 13.803-3.7M4.031 9.865a8.25 8.25 0 0 1 13.803-3.7l3.181 3.182" />
          </svg>
          <!-- file -->
          <svg v-else :class="[card.color, 'h-5 w-5']" fill="none" viewBox="0 0 24 24" stroke-width="1.5" stroke="currentColor">
            <path stroke-linecap="round" stroke-linejoin="round" d="M19.5 14.25v-2.625a3.375 3.375 0 0 0-3.375-3.375h-1.5A1.125 1.125 0 0 1 13.5 7.125v-1.5a3.375 3.375 0 0 0-3.375-3.375H8.25m2.25 0H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 0 0-9-9Z" />
          </svg>
        </div>
        <div>
          <p class="text-2xl font-semibold font-mono">{{ card.value }}</p>
          <p class="text-xs text-slate-500">{{ card.label }}</p>
        </div>
      </div>
    </div>
  </div>
</template>
