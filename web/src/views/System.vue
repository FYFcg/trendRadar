<template>
  <n-space vertical :size="16">
    <n-card title="爬取平台" size="small">
      <template #header-extra>
        <n-space>
          <n-button size="small" tertiary :loading="loadingP" @click="loadPlatforms">刷新</n-button>
          <n-button size="small" type="primary" :loading="crawling" @click="onCrawl">立即爬取</n-button>
        </n-space>
      </template>
      <n-spin :show="loadingP">
        <n-data-table
          :columns="platformColumns"
          :data="platforms"
          :bordered="false"
          size="small"
        />
      </n-spin>
    </n-card>

    <n-card title="RSS 源" size="small">
      <template #header-extra>
        <n-button size="small" tertiary :loading="loadingF" @click="loadFeeds">刷新</n-button>
      </template>
      <n-spin :show="loadingF">
        <n-empty v-if="!loadingF && feeds.length === 0" description="未配置 RSS 源" />
        <n-data-table
          v-else
          :columns="feedColumns"
          :data="feeds"
          :bordered="false"
          size="small"
        />
      </n-spin>
    </n-card>
  </n-space>
</template>

<script setup lang="ts">
import { h, onMounted, ref } from 'vue'
import {
  NButton,
  NCard,
  NDataTable,
  NEmpty,
  NSpace,
  NSpin,
  NTag,
  useMessage,
  type DataTableColumns,
} from 'naive-ui'
import { systemApi, type PlatformItem, type RssFeedItem } from '@/api'

const message = useMessage()

const platforms = ref<PlatformItem[]>([])
const feeds = ref<RssFeedItem[]>([])
const loadingP = ref(false)
const loadingF = ref(false)
const crawling = ref(false)

function formatTime(s?: string | null): string {
  if (!s) return '-'
  const d = new Date(s)
  return Number.isNaN(d.getTime()) ? s : d.toLocaleString()
}

const platformColumns: DataTableColumns<PlatformItem> = [
  { title: 'ID', key: 'id', width: 180 },
  { title: '名称', key: 'name' },
  {
    title: '状态',
    key: 'enabled',
    width: 90,
    render: (r) =>
      h(NTag, { type: r.enabled ? 'success' : 'default', size: 'small' }, { default: () => (r.enabled ? '已启用' : '禁用') }),
  },
  {
    title: '今日快照',
    key: 'snapshots_today',
    align: 'right',
    width: 100,
  },
  { title: '今日标题', key: 'titles_today', align: 'right', width: 100 },
  { title: '最后抓取', key: 'last_fetched_at', render: (r) => formatTime(r.last_fetched_at) },
]

const feedColumns: DataTableColumns<RssFeedItem> = [
  { title: '名称', key: 'name', width: 200 },
  {
    title: '链接',
    key: 'url',
    render: (r) =>
      h(
        'a',
        { href: r.url, target: '_blank', rel: 'noopener', style: { color: '#0969da' } },
        r.url,
      ),
  },
  {
    title: '状态',
    key: 'enabled',
    width: 90,
    render: (r) =>
      h(NTag, { type: r.enabled ? 'success' : 'default', size: 'small' }, { default: () => (r.enabled ? '已启用' : '禁用') }),
  },
]

async function loadPlatforms() {
  loadingP.value = true
  try {
    platforms.value = await systemApi.platforms()
  } catch (e: any) {
    message.error(e?.message || '平台列表加载失败')
  } finally {
    loadingP.value = false
  }
}

async function loadFeeds() {
  loadingF.value = true
  try {
    feeds.value = await systemApi.rssFeeds()
  } catch (e: any) {
    message.error(e?.message || 'RSS 源加载失败')
  } finally {
    loadingF.value = false
  }
}

async function onCrawl() {
  crawling.value = true
  try {
    const r: any = await systemApi.triggerCrawl(true)
    message.success(
      `爬取完成：成功 ${r.summary?.succeeded || 0} / 失败 ${r.summary?.failed || 0} / 标题 ${r.summary?.total_titles || 0}`,
    )
    await loadPlatforms()
  } catch (e: any) {
    message.error(e?.message || '爬取失败')
  } finally {
    crawling.value = false
  }
}

onMounted(() => {
  loadPlatforms()
  loadFeeds()
})
</script>