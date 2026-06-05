<template>
  <n-card title="报告中心">
    <template #header-extra>
      <n-space>
        <n-select
          v-model:value="filterMode"
          :options="modeOptions"
          placeholder="全部模式"
          clearable
          style="width: 140px"
          @update:value="loadReports(1)"
        />
        <n-button @click="onTriggerCrawl" :loading="crawlLoading" tertiary>
          手动爬取
        </n-button>
        <n-button type="primary" @click="onTriggerPipeline" :loading="triggerLoading">
          生成新报告
        </n-button>
      </n-space>
    </template>

    <n-data-table
      :columns="columns"
      :data="rows"
      :loading="loading"
      :pagination="pagination"
      :bordered="false"
      remote
      @update:page="loadReports"
    />
  </n-card>
</template>

<script setup lang="ts">
import { computed, h, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  NButton,
  NCard,
  NDataTable,
  NEmpty,
  NSelect,
  NSpace,
  NTag,
  NText,
  useMessage,
  type DataTableColumns,
} from 'naive-ui'
import { reportApi, systemApi, type ReportSummaryItem } from '@/api'

const router = useRouter()
const message = useMessage()

const rows = ref<ReportSummaryItem[]>([])
const loading = ref(false)
const triggerLoading = ref(false)
const crawlLoading = ref(false)
const filterMode = ref<string | null>(null)

const pagination = ref({
  page: 1,
  pageSize: 20,
  itemCount: 0,
  showSizePicker: false,
})

const modeOptions = [
  { label: '日报 (daily)', value: 'daily' },
  { label: '当前榜 (current)', value: 'current' },
  { label: '增量 (incremental)', value: 'incremental' },
]

const modeColor: Record<string, 'default' | 'success' | 'info' | 'warning'> = {
  daily: 'success',
  current: 'info',
  incremental: 'warning',
}

const columns = computed<DataTableColumns<ReportSummaryItem>>(() => [
  { title: 'ID', key: 'id', width: 60 },
  {
    title: '标题',
    key: 'title',
    render: (row) =>
      h(
        NButton,
        { text: true, type: 'primary', onClick: () => goDetail(row.id) },
        () => row.title,
      ),
  },
  {
    title: '模式',
    key: 'mode',
    width: 120,
    render: (row) =>
      h(NTag, { size: 'small', type: modeColor[row.mode] || 'default' }, () => row.mode),
  },
  { title: '命中数', key: 'item_count', width: 80, align: 'right' },
  {
    title: '生成时间',
    key: 'generated_at',
    width: 200,
    render: (row) => formatTime(row.generated_at),
  },
])

function formatTime(s: string): string {
  if (!s) return '-'
  const d = new Date(s)
  return Number.isNaN(d.getTime()) ? s : d.toLocaleString()
}

function goDetail(id: number) {
  router.push({ name: 'report-detail', params: { id } })
}

async function loadReports(page = 1) {
  loading.value = true
  try {
    const data = await reportApi.list({
      page,
      page_size: pagination.value.pageSize,
      mode: filterMode.value || undefined,
    })
    rows.value = data.items
    pagination.value.page = data.page
    pagination.value.itemCount = data.total
  } catch (e: any) {
    message.error(e?.message || '加载失败')
  } finally {
    loading.value = false
  }
}

async function onTriggerPipeline() {
  triggerLoading.value = true
  try {
    const r = await reportApi.trigger({})
    message.success(`已生成报告 #${r.report_id}（命中 ${r.item_count} 条，耗时 ${r.duration_seconds.toFixed(2)}s）`)
    await loadReports(1)
  } catch (e: any) {
    message.error(e?.message || '触发失败')
  } finally {
    triggerLoading.value = false
  }
}

async function onTriggerCrawl() {
  crawlLoading.value = true
  try {
    const r = await systemApi.triggerCrawl(true)
    message.success(
  `爬取完成：成功 ${r.summary?.succeeded || 0}，失败 ${r.summary?.failed || 0}，标题数 ${r.summary?.total_titles || 0}`,
    )
  } catch (e: any) {
    message.error(e?.message || '爬取失败')
  } finally {
    crawlLoading.value = false
  }
}

onMounted(() => loadReports(1))
</script>