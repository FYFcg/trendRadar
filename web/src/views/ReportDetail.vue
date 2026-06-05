<template>
  <n-space vertical :size="16">
    <n-card>
      <template #header>
        <n-space align="center">
          <n-button @click="$router.back()" quaternary circle>
            <template #icon>←</template>
          </n-button>
          <n-text strong style="font-size: 16px">{{ detail?.title || `报告 #${id}` }}</n-text>
        </n-space>
      </template>
      <template #header-extra>
        <n-space v-if="detail">
          <n-tag :type="modeColor[detail.mode] || 'default'" size="small">
            {{ detail.mode }}
          </n-tag>
          <n-text depth="3" style="font-size: 13px">
            {{ formatTime(detail.generated_at) }}
          </n-text>
          <n-button size="small" tertiary @click="openHtml" v-if="detail">
            新窗口打开
          </n-button>
          <n-button
            size="small"
            type="primary"
            :loading="resendLoading"
            @click="onResend"
          >
            重发邮件
          </n-button>
        </n-space>
      </template>

      <n-space v-if="detail">
        <n-statistic label="命中数" :value="detail.item_count" />
        <n-statistic
          label="扫描标题"
          :value="detail.summary?.total_titles_scanned || 0"
        />
        <n-statistic
          label="覆盖平台"
          :value="(detail.summary?.platforms || []).length"
        />
        <n-statistic
          label="命中词组"
          :value="(detail.summary?.groups || []).length"
        />
        <n-statistic
          v-if="detail.summary?.rss"
          label="RSS 命中"
          :value="detail.summary.rss.matched_count || 0"
        />
        <n-statistic
          v-if="detail.summary?.rss"
          label="RSS 扫描"
          :value="detail.summary.rss.total_items_scanned || 0"
        />
      </n-space>
    </n-card>

    <n-card v-if="rssGroups.length > 0" title="RSS 命中">
      <div v-for="g in rssGroups" :key="g.group_key" style="margin-bottom: 16px">
        <n-text strong style="font-size: 15px">{{ g.display_name }}</n-text>
        <n-tag size="small" type="info" style="margin-left: 8px">{{ g.count }} 条</n-tag>
        <ul style="padding-left: 20px; margin: 8px 0 0">
          <li v-for="it in g.items" :key="it.url || it.title" style="padding: 4px 0">
            <a v-if="it.url" :href="it.url" target="_blank" rel="noopener" style="color: #0969da; text-decoration: none">{{ it.title }}</a>
            <span v-else>{{ it.title }}</span>
            <n-text depth="3" style="font-size: 12px; margin-left: 6px">{{ it.feed_name }}</n-text>
            <n-text v-if="it.published_at" depth="3" style="font-size: 12px; margin-left: 6px">{{ formatTime(it.published_at) }}</n-text>
          </li>
        </ul>
      </div>
    </n-card>

    <n-card title="推送记录">
      <template #header-extra>
        <n-button size="small" tertiary @click="loadLogs">刷新</n-button>
      </template>
      <n-spin :show="logsLoading">
        <n-empty v-if="!logsLoading && logs.length === 0" description="暂无推送记录" />
        <n-data-table
          v-else
          :columns="logColumns"
          :data="logs"
          :bordered="false"
          size="small"
        />
      </n-spin>
    </n-card>

    <n-card title="报告预览">
      <n-spin :show="loading">
        <iframe
          v-if="!loading"
          :src="htmlSrc"
          style="width: 100%; height: 70vh; border: 1px solid #eaeef2; border-radius: 6px"
          sandbox="allow-same-origin allow-popups"
        />
      </n-spin>
    </n-card>
  </n-space>
</template>

<script setup lang="ts">
import { computed, h, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  NButton,
  NCard,
  NDataTable,
  NEmpty,
  NSpace,
  NSpin,
  NStatistic,
  NTag,
  NText,
  useMessage,
  type DataTableColumns,
} from 'naive-ui'
import {
  deliveryApi,
  reportApi,
  type DeliveryLogItem,
  type ReportDetail,
  type RssGroupEntry,
} from '@/api'

const route = useRoute()
const router = useRouter()
const message = useMessage()

const id = Number(route.params.id)
const detail = ref<ReportDetail | null>(null)
const loading = ref(true)
const resendLoading = ref(false)

const logs = ref<DeliveryLogItem[]>([])
const logsLoading = ref(false)

const modeColor: Record<string, 'default' | 'success' | 'info' | 'warning'> = {
  daily: 'success',
  current: 'info',
  incremental: 'warning',
}

const statusType: Record<string, 'success' | 'error' | 'warning' | 'default'> = {
  success: 'success',
  failed: 'error',
  skipped: 'warning',
  pending: 'default',
}

const htmlSrc = computed(() => {
  const base = (import.meta.env.VITE_API_BASE_URL as string) || ''
  return `${base}${reportApi.htmlUrl(id)}`
})

const rssGroups = computed<RssGroupEntry[]>(() => {
  return detail.value?.summary?.rss?.groups || []
})

const logColumns: DataTableColumns<DeliveryLogItem> = [
  { title: '时间', key: 'sent_at', render: (r) => formatTime(r.sent_at) },
  { title: '渠道', key: 'channel', width: 80 },
  { title: '收件人', key: 'target', ellipsis: { tooltip: true } },
  {
    title: '状态',
    key: 'status',
    width: 100,
    render: (r) =>
      h(NTag, { type: statusType[r.status] || 'default', size: 'small' }, { default: () => r.status }),
  },
  {
    title: '错误',
    key: 'error',
    ellipsis: { tooltip: true },
    render: (r) => r.error || '-',
  },
]

function formatTime(s?: string): string {
  if (!s) return '-'
  const d = new Date(s)
  return Number.isNaN(d.getTime()) ? s : d.toLocaleString()
}

function openHtml() {
  window.open(htmlSrc.value, '_blank', 'noopener')
}

async function load() {
  loading.value = true
  try {
    detail.value = await reportApi.detail(id)
  } catch (e: any) {
    message.error(e?.message || '加载失败')
    if (e?.status === 404) {
      router.push({ name: 'reports' })
    }
  } finally {
    loading.value = false
  }
}

async function loadLogs() {
  logsLoading.value = true
  try {
    const r = await deliveryApi.logs({ report_id: id, page: 1, page_size: 50 })
    logs.value = r.items
  } catch (e: any) {
    message.error(e?.message || '加载推送记录失败')
  } finally {
    logsLoading.value = false
  }
}

async function onResend() {
  resendLoading.value = true
  try {
    const r = await reportApi.resend(id)
    if (r.succeeded > 0) {
      message.success(`已发送 ${r.succeeded} 封 / 失败 ${r.failed} / 跳过 ${r.skipped}`)
    } else if (r.skipped > 0) {
      message.warning(r.detail === 'no_recipients' ? '未配置收件人，请先到「配置中心」填写' : `已跳过：${r.detail || '未知原因'}`)
    } else {
      message.error(`全部失败（${r.failed} 封）`)
    }
    await loadLogs()
  } catch (e: any) {
    message.error(e?.message || '重发失败')
  } finally {
    resendLoading.value = false
  }
}

onMounted(() => {
  load()
  loadLogs()
})
</script>