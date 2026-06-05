<template>
  <div class="auth-page">
    <n-card style="width: 400px" :title="title">
      <n-form ref="formRef" :model="form" :rules="rules" label-placement="top">
        <n-form-item label="邮箱" path="email">
          <n-input v-model:value="form.email" placeholder="you@example.com" />
        </n-form-item>
        <n-form-item label="密码" path="password">
          <n-input
            v-model:value="form.password"
            type="password"
            placeholder="请输入密码"
            show-password-on="click"
            @keyup.enter="submit"
          />
        </n-form-item>
        <n-button block type="primary" :loading="loading" @click="submit">登录</n-button>
      </n-form>
      <div class="auth-tip">
        还没有账号？
        <router-link to="/register">立即注册</router-link>
      </div>
      <n-text depth="3" style="display: block; margin-top: 8px; font-size: 12px; text-align: center">
        提示：本地开发模式下也可以直接进入「仪表盘」体验 mock 用户
      </n-text>
      <n-button quaternary block size="small" style="margin-top: 6px" @click="goDemo">
        以 demo 身份继续
      </n-button>
    </n-card>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useMessage } from 'naive-ui'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const route = useRoute()
const message = useMessage()
const auth = useAuthStore()
const title = '登录 SafeRadar'
const loading = ref(false)

const form = ref({ email: '', password: '' })

const rules = {
  email: { required: true, message: '请输入邮箱', trigger: 'blur' },
  password: { required: true, message: '请输入密码', trigger: 'blur' },
}

function redirectTarget(): string {
  const r = route.query.redirect
  if (typeof r === 'string' && r) return r
  return '/dashboard'
}

async function submit() {
  if (!form.value.email || !form.value.password) {
    message.error('请填写邮箱和密码')
    return
  }
  loading.value = true
  try {
    await auth.login(form.value.email, form.value.password)
    message.success(`欢迎回来，${auth.user?.email || form.value.email}`)
    router.replace(redirectTarget())
  } catch (e: any) {
    message.error(e?.message || '登录失败')
  } finally {
    loading.value = false
  }
}

function goDemo() {
  // 不写入 token，直接跳过登录页（后端 AUTH_REQUIRED=false 时会回退 mock 用户）
  router.replace(redirectTarget())
}
</script>

<style scoped>
.auth-page {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100vh;
  background: linear-gradient(135deg, #2563eb20 0%, #ffffff 100%);
}
.auth-tip {
  margin-top: 12px;
  font-size: 13px;
  color: #888;
  text-align: center;
}
.auth-tip a {
  color: #2563eb;
}
</style>