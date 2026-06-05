<template>
  <n-space vertical :size="16">
    <!-- 4 张指标卡 -->
    <n-grid :cols="4" :x-gap="16" :y-gap="16" responsive="screen">
      <n-gi v-for="card in statCards" :key="card.label">
        <n-card hoverable size="small">
          <n-statistic :label="card.label" :value="card.value">
            <template v-if="card.suffix" #suffix>
              <span style="font-size: 13px; color: #6e7681">{{ card.suffix }}</span>
            </template>
          </n-statistic>
        </n-card>
      </n-gi>
    </n-grid>

    <n-grid :cols="2" :x-gap="16" :y-gap="16" responsive="screen">
      <!-- 最近报告 -->
      <n-gi>
        <n-card title="最近报告" size="small">
          <template #header-extra>
            <n-button size="tiny" tertiary @click="$router.push({ name: 'reports' })">查看全部</n-button>
          </template>
          <n-spin :show="loading">
            <n-empty v-if="!loading && (data?.recent_reports.length || 0) === 0" description="暂无报告" />
            <n-list v-else hoverable :bordered="false">
              <n-list-item
                v-for="r in data?.recent_reports || []"
                :key="r.id"
                style="cursor: pointer"
                @click="goReport(r.id)"
              >
                <n-thing>
                  <template #header>{{ r.title }}</template>
                  <template #header-extra>
                    <n-tag size="small" :type="modeColor[r.mode] || 'default'">{{ r.mode }}</n-tag>
                  </template>
                  <template #description>
                    命中 {{ r.item_count }} 条 · {{ formatTime(r.generated_at) }}
                  </template>
                </n-thing>
              </n-list-item>
            </n-list>
          </n-spin>
        </n-card>
      </n-gi>

      <!-- 最近推送 -->
      <n-gi>
        <n-card title="最近推送" size="small">
          <n-spin :show="loading">
            <n-empty v-if="!loading && (data?.recent_deliveries.length || 0) === 0" description="暂无推送" />
            <n-list v-else :bordered="false">
              <n-list-item v-for="d in data?.recent_deliveries || []" :key="d.id">
                <n-thing>
                  <template #header>{{ d.target || '(空)' }}</template>
                  <template #header-extra>
                    <n-tag size="small" :type="statusType[d.status] || 'default'">{{ d.status }}</n-tag>
                  </template>
                  <template #description>
                    {{ formatTime(d.sent_at) }}
                    <span v-if="d.error" style="color: #d03050"> · {{ d.error }}</span>
                  </template>
                </n-thing>
              </n-list-item>
            </n-list>
          </n-spin>
        </n-card>
      </n-gi>
    </n-grid>

    <!-- 趋势区 + Top10 -->
    <n-grid :cols="2" :x-gap="16" :y-gap="16" responsive="screen">
      <n-gi>
        <n-card title="近 7 天趋势" size="small">
          <n-spin :show="loading">
            <n-data-table
              :columns="trendColumns"
              :data="data?.trend || []"
              :bordered="false"
              size="small"
            />
          </n-spin>
        </n-card>
      </n-gi>
      <n-gi>
        <n-card title="近 24 小时 · 热点 Top10" size="small">
          <n-spin :show="loading">
            <n-list :bordered="false">
              <n-list-item v-for="(t, i) in data?.hot_titles || []" :key="i">
                <n-thing>
                  <template #header>
                    <span style="color: #6e7681; margin-right: 8px">#{{ i + 1 }}</span>
                    <a v-if="t.url" :href="t.url" target="_blank" rel="noopener">{{ t.title }}</a>
                    <span v-else>{{ t.title }}</span>
                  </template>
                  <template #description>
                    {{ t.platform_name }} · 榜 #{{ t.rank }} · {{ formatTime(t.fetched_at) }}
                  </template>
                </n-thing>
              </n-list-item>
            </n-list>
          </n-spin>
        </n-card>
      </n-gi>
    </n-grid>

    <!-- 服务状态 -->
    <n-card title="服务状态" size="small">
      <n-space>
        <n-tag :type="apiStatus === 'ok' ? 'success' : 'error'">API: {{ apiStatus }}</n-tag>
        <n-tag :type="dbStatus === 'ok' ? 'success' : 'error'">DB: {{ dbStatus }}</n-tag>
        <n-text depth="3" v-if="data?.server_time">服务器时间：{{ formatTime(data.server_time) }}</n-text>
      </n-space>
    </n-card>
  </n-space>
</template>

<script setup lang="ts">
import { computed, h, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  NButton,
  NCard,
  NDataTable,
  NEmpty,
  NGrid,
  NGi,
  NList,
  NListItem,
  NSpace,
  NSpin,
  NStatistic,
  NTag,
  NText,
  NThing,
  useMessage,
  type DataTableColumns,
} from 'naive-ui'
import { dashboardApi, healthApi, type DashboardOut, type TrendBucket } from '@/api'

const router = useRouter()
const message = useMessage()

const loading = ref(true)
const data = ref<DashboardOut | null>(null)
const apiStatus = ref<string>('checking...')
const dbStatus = ref<string>('checking...')

const modeColor: Record<string, 'success' | 'info' | 'warning' | 'default'> = {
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

const statCards = computed(() => {
  const s = data.value?.stats
  return [
    { label: '今日报告', value: s?.reports_today ?? 0, suffix: `/ 累计 ${s?.reports_total ?? 0}` },
    { label: '今日命中', value: s?.matched_today ?? 0, suffix: '条标题' },
    {
      label: '今日推送',
      value: s?.deliveries_today ?? 0,
      suffix: `成功率 ${((s?.delivery_success_rate ?? 0) * 100).toFixed(0)}%`,
    },
    { label: '推送邮箱', value: s?.monitored_emails ?? 0, suffix: '个' },
  ]
})

const trendColumns: DataTableColumns<TrendBucket> = [
  { title: '日期', key: 'date', width: 110 },
  { title: '报告', key: 'reports', align: 'right' },
  { title: '推送', key: 'deliveries', align: 'right' },
  { title: '命中', key: 'matched', align: 'right' },
  {
    title: '强度',
    key: 'bar',
    render: (row) => {
      const total = Math.max(...(data.value?.trend.map((t) => t.matched) || [1]), 1)
      const w = Math.min(100, Math.round((row.matched / total) * 100))
      return h('div', {
        style: {
          width: `${w}%`,
          height: '8px',
          background: 'linear-gradient(90deg, #36ad6a, #2080f0)',
          borderRadius: '4px',
        },
      })
    },
  },
]

function formatTime(s?: string): string {
  if (!s) return '-'
  const d = new Date(s)
  return Number.isNaN(d.getTime()) ? s : d.toLocaleString()
}

function goReport(id: number) {
  router.push({ name: 'report-detail', params: { id } })
}

async function loadHealth() {
  try {
    const ping: any = await healthApi.ping()
    apiStatus.value = ping?.status || 'unknown'
  } catch {
    apiStatus.value = 'error'
  }
  try {
    const ready: any = await healthApi.ready()
    dbStatus.value = ready?.checks?.database?.ok ? 'ok' : 'down'
  } catch {
    dbStatus.value = 'error'
  }
}

async function loadDashboard() {
  loading.value = true
  try {
    data.value = await dashboardApi.get()
  } catch (e: any) {
    message.error(e?.message || '加载仪表盘失败')
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  loadHealth()
  loadDashboard()
})
</script>