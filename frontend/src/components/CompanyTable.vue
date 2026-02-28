<script setup>
import { computed } from "vue";

const props = defineProps({
  records: { type: Object, required: true },
  downloads: { type: Object, required: true },
  currentCompany: { type: String, default: null },
});

const emit = defineEmits(["reset"]);

/** 确认后重置公司状态 */
function confirmReset(company) {
  if (confirm("确定要重置 " + company.code + " " + company.name + " 的爬取状态？")) {
    emit("reset", company.code);
  }
}

/** 状态映射：标签文本 + 颜色 */
const statusMap = {
  success: { label: "成功", dot: "bg-green-400", text: "text-green-400", bg: "bg-green-400/10" },
  no_documents: { label: "无文件", dot: "bg-slate-500", text: "text-slate-400", bg: "bg-slate-500/10" },
  partial: { label: "部分", dot: "bg-amber-400", text: "text-amber-400", bg: "bg-amber-400/10" },
  failed: { label: "失败", dot: "bg-red-400", text: "text-red-400", bg: "bg-red-400/10" },
};

/** 将 records 对象转为排序后的数组 */
const companyList = computed(() =>
  Object.entries(props.records)
    .map(([code, info]) => ({ code, ...info }))
    .sort((a, b) => a.code.localeCompare(b.code)),
);

/** 格式化时间 */
function formatTime(iso) {
  if (!iso) return "-";
  const d = new Date(iso);
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** 格式化文件大小 */
function formatSize(bytes) {
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
  return (bytes / (1024 * 1024)).toFixed(1) + " MB";
}

/** 获取某个公司的文件总大小 */
function getTotalSize(code) {
  const files = props.downloads[code];
  if (!files || files.length === 0) return null;
  const total = files.reduce((sum, f) => sum + f.size, 0);
  return formatSize(total);
}
</script>

<template>
  <div class="mb-6">
    <h2 class="mb-3 text-sm font-medium text-slate-400">公司列表</h2>

    <!-- 空状态 -->
    <div
      v-if="companyList.length === 0"
      class="rounded-xl border border-dashed border-slate-700 py-12 text-center text-sm text-slate-500"
    >
      暂无爬取记录，点击"开始爬取"获取数据
    </div>

    <!-- 表格 -->
    <div v-else class="overflow-x-auto rounded-xl border border-slate-800">
      <table class="w-full text-sm">
        <thead>
          <tr class="border-b border-slate-800 bg-slate-900/50 text-left text-xs font-medium uppercase tracking-wider text-slate-500">
            <th class="px-4 py-3">代号</th>
            <th class="px-4 py-3">公司名称</th>
            <th class="px-4 py-3">状态</th>
            <th class="px-4 py-3 text-right">文件数</th>
            <th class="hidden px-4 py-3 text-right sm:table-cell">大小</th>
            <th class="hidden px-4 py-3 sm:table-cell">时间</th>
            <th class="px-4 py-3 text-right">操作</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-slate-800/50">
          <tr
            v-for="company in companyList"
            :key="company.code"
            class="transition-colors duration-150 hover:bg-slate-800/30"
            :class="{ 'bg-primary/5': currentCompany === company.code }"
          >
            <!-- 代号 -->
            <td class="px-4 py-3 font-mono font-medium text-primary">
              {{ company.code }}
            </td>

            <!-- 公司名称 -->
            <td class="max-w-[200px] truncate px-4 py-3 text-slate-200 sm:max-w-none">
              {{ company.name }}
              <!-- 正在处理标识 -->
              <span
                v-if="currentCompany === company.code"
                class="ml-2 inline-flex items-center gap-1 text-xs text-primary"
              >
                <svg class="h-3 w-3 animate-spin" viewBox="0 0 24 24" fill="none">
                  <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4" />
                  <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                </svg>
                处理中
              </span>
            </td>

            <!-- 状态 -->
            <td class="px-4 py-3">
              <span
                :class="[
                  statusMap[company.status]?.bg,
                  statusMap[company.status]?.text,
                  'inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium',
                ]"
              >
                <span :class="[statusMap[company.status]?.dot, 'inline-block h-1.5 w-1.5 rounded-full']"></span>
                {{ statusMap[company.status]?.label || company.status }}
              </span>
            </td>

            <!-- 文件数 -->
            <td class="px-4 py-3 text-right font-mono text-slate-300">
              {{ company.file_count || 0 }}
              <span v-if="company.total_count" class="text-slate-600">
                / {{ company.total_count }}
              </span>
            </td>

            <!-- 大小 -->
            <td class="hidden px-4 py-3 text-right text-slate-400 sm:table-cell">
              {{ getTotalSize(company.code) || "-" }}
            </td>

            <!-- 时间 -->
            <td class="hidden px-4 py-3 text-slate-400 sm:table-cell">
              {{ formatTime(company.scraped_at) }}
            </td>

            <!-- 操作 -->
            <td class="px-4 py-3 text-right">
              <div class="flex items-center justify-end gap-2">
                <!-- 下载按钮 -->
                <a
                  v-if="company.file_count > 0"
                  :href="`/api/download/${company.code}`"
                  class="cursor-pointer rounded-md p-1.5 text-slate-400 transition-colors duration-200 hover:bg-slate-700 hover:text-white"
                  title="下载文件"
                >
                  <svg class="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke-width="1.5" stroke="currentColor">
                    <path stroke-linecap="round" stroke-linejoin="round" d="M3 16.5v2.25A2.25 2.25 0 0 0 5.25 21h13.5A2.25 2.25 0 0 0 21 18.75V16.5M16.5 12 12 16.5m0 0L7.5 12m4.5 4.5V3" />
                  </svg>
                </a>

                <!-- 重置按钮 -->
                <button
                  class="cursor-pointer rounded-md p-1.5 text-slate-500 transition-colors duration-200 hover:bg-slate-700 hover:text-amber-400"
                  title="重置状态（允许重新爬取）"
                  @click="confirmReset(company)"
                >
                  <svg class="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke-width="1.5" stroke="currentColor">
                    <path stroke-linecap="round" stroke-linejoin="round" d="M16.023 9.348h4.992v-.001M2.985 19.644v-4.992m0 0h4.992m-4.993 0 3.181 3.183a8.25 8.25 0 0 0 13.803-3.7M4.031 9.865a8.25 8.25 0 0 1 13.803-3.7l3.181 3.182" />
                  </svg>
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
