<script setup>
defineProps({
  isRunning: { type: Boolean, required: true },
  hasRecords: { type: Boolean, required: true },
});

defineEmits(["scrape"]);
</script>

<template>
  <div class="mb-6 flex flex-wrap items-center gap-3">
    <!-- 开始爬取按钮 -->
    <button
      class="inline-flex cursor-pointer items-center gap-2 rounded-lg px-5 py-2.5 text-sm font-medium transition-colors duration-200 focus:outline-none focus:ring-2 focus:ring-primary/50 focus:ring-offset-2 focus:ring-offset-slate-950"
      :class="
        isRunning
          ? 'bg-slate-700 text-slate-400 cursor-not-allowed'
          : 'bg-primary text-white hover:bg-primary-light'
      "
      :disabled="isRunning"
      @click="$emit('scrape')"
    >
      <!-- 运行中：旋转图标 -->
      <svg v-if="isRunning" class="h-4 w-4 animate-spin" viewBox="0 0 24 24" fill="none">
        <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4" />
        <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
      </svg>
      <!-- 空闲：播放图标 -->
      <svg v-else class="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke-width="2" stroke="currentColor">
        <path stroke-linecap="round" stroke-linejoin="round" d="M5.25 5.653c0-.856.917-1.398 1.667-.986l11.54 6.347a1.125 1.125 0 0 1 0 1.972l-11.54 6.347a1.125 1.125 0 0 1-1.667-.986V5.653Z" />
      </svg>
      {{ isRunning ? "爬取进行中..." : "开始爬取" }}
    </button>

    <!-- 下载全部按钮 -->
    <a
      v-if="hasRecords"
      href="/api/download-all"
      class="inline-flex cursor-pointer items-center gap-2 rounded-lg border border-slate-700 bg-slate-800/50 px-5 py-2.5 text-sm font-medium text-slate-300 transition-colors duration-200 hover:border-slate-600 hover:bg-slate-800 hover:text-white focus:outline-none focus:ring-2 focus:ring-slate-500/50 focus:ring-offset-2 focus:ring-offset-slate-950"
    >
      <svg class="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke-width="2" stroke="currentColor">
        <path stroke-linecap="round" stroke-linejoin="round" d="M3 16.5v2.25A2.25 2.25 0 0 0 5.25 21h13.5A2.25 2.25 0 0 0 21 18.75V16.5M16.5 12 12 16.5m0 0L7.5 12m4.5 4.5V3" />
      </svg>
      下载全部 ZIP
    </a>
  </div>
</template>
