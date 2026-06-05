<template>
  <n-layout has-sider style="height: 100vh">
    <n-layout-sider
      bordered
      :collapsed-width="64"
      :width="220"
      collapse-mode="width"
      :collapsed="collapsed"
      show-trigger
      @collapse="collapsed = true"
      @expand="collapsed = false"
    >
      <div class="brand">
        <span class="brand-logo">📡</span>
        <span v-if="!collapsed" class="brand-name">SafeRadar</span>
      </div>
      <n-menu
        :value="activeKey"
        :collapsed="collapsed"
        :collapsed-width="64"
        :collapsed-icon-size="20"
        :options="menuOptions"
        @update:value="handleMenu"
      />
    </n-layout-sider>

    <n-layout>
      <n-layout-header bordered class="header">
        <span class="header-title">{{ pageTitle }}</span>
        <div class="header-actions">
          <n-tag type="info" size="small">v2.0.0</n-tag>
          <n-tag :type="auth.isAuthenticated ? 'success' : 'warning'" size="small">
            {{ displayEmail }}
            <span v-if="!auth.isAuthenticated" style="margin-left: 4px; opacity: 0.7">(demo)</span>
          </n-tag>
          <n-button
            v-if="auth.isAuthenticated"
            size="small"
            tertiary
            @click="onLogout"
          >
            登出
          </n-button>
          <n-button v-else size="small" tertiary @click="$router.push('/login')">
            登录
          </n-button>
        </div>
      </n-layout-header>
      <n-layout-content content-style="padding: 24px;">
        <RouterView v-slot="{ Component }">
          <transition name="fade" mode="out-in">
            <component :is="Component" />
          </transition>
        </RouterView>
      </n-layout-content>
    </n-layout>
  </n-layout>
</template>

<script setup lang="ts">
import { computed, h, onMounted, ref } from 'vue'
import { RouterView, useRoute, useRouter } from 'vue-router'
import { NIcon, useMessage } from 'naive-ui'
import {
  AnalyticsOutline,
  DocumentTextOutline,
  SettingsOutline,
  ServerOutline,
} from '@vicons/ionicons5'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const router = useRouter()
const message = useMessage()
const auth = useAuthStore()
const collapsed = ref(false)

const displayEmail = computed(
  () => auth.user?.email || 'demo@trendradar.dev',
)

onMounted(() => {
  // 拉一次自己信息（无 token 时后端会回退 mock）
  auth.fetchMe()
})

const renderIcon = (icon: any) => () => h(NIcon, null, { default: () => h(icon) })

const menuOptions = [
  { key: 'dashboard', label: '仪表盘', icon: renderIcon(AnalyticsOutline) },
  { key: 'reports', label: '报告中心', icon: renderIcon(DocumentTextOutline) },
  { key: 'preferences', label: '配置中心', icon: renderIcon(SettingsOutline) },
  { key: 'system', label: '系统状态', icon: renderIcon(ServerOutline) },
]

const activeKey = computed(() => {
  const name = route.name as string
  if (name?.startsWith('report')) return 'reports'
  return name || 'dashboard'
})

const pageTitle = computed(() => (route.meta?.title as string) || 'SafeRadar')

function handleMenu(key: string) {
  router.push({ name: key })
}

async function onLogout() {
  await auth.logout()
  message.success('已退出登录')
  router.replace({ name: 'login' })
}
</script>

<style scoped>
.brand {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 56px;
  padding: 0 16px;
  font-weight: 600;
  font-size: 16px;
  border-bottom: 1px solid #efeff5;
}

.brand-logo {
  font-size: 22px;
}

.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 56px;
  padding: 0 24px;
  background-color: #fff;
}

.header-title {
  font-size: 16px;
  font-weight: 600;
}

.header-actions {
  display: flex;
  gap: 8px;
}

.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.2s ease;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}
</style>