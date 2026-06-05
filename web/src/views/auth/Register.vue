<template>
  <div class="auth-page">
    <n-card style="width: 400px" title="注册 SafeRadar">
      <n-form :model="form" label-placement="top">
        <n-form-item label="邮箱">
          <n-input v-model:value="form.email" placeholder="you@example.com" />
        </n-form-item>
        <n-form-item label="密码">
          <n-input
            v-model:value="form.password"
            type="password"
            show-password-on="click"
            placeholder="至少 6 位"
          />
        </n-form-item>
        <n-form-item label="确认密码">
          <n-input
            v-model:value="form.confirm"
            type="password"
            show-password-on="click"
            placeholder="再次输入密码"
            @keyup.enter="submit"
          />
        </n-form-item>
        <n-button block type="primary" :loading="loading" @click="submit">注册</n-button>
      </n-form>
      <div class="auth-tip">
        已有账号？
        <router-link to="/login">直接登录</router-link>
      </div>
    </n-card>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useMessage } from 'naive-ui'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const message = useMessage()
const auth = useAuthStore()
const loading = ref(false)
const form = ref({ email: '', password: '', confirm: '' })

async function submit() {
  if (!form.value.email || !form.value.password) {
    message.error('请填写邮箱和密码')
    return
  }
  if (form.value.password.length < 6) {
    message.error('密码至少 6 位')
    return
  }
  if (form.value.password !== form.value.confirm) {
    message.error('两次输入的密码不一致')
    return
  }
  loading.value = true
  try {
    await auth.register(form.value.email, form.value.password)
    message.success('注册成功，正在自动登录...')
    await auth.login(form.value.email, form.value.password)
    router.replace('/dashboard')
  } catch (e: any) {
    if (e?.status === 409) {
      message.error('该邮箱已注册，请直接登录')
    } else {
      message.error(e?.message || '注册失败')
    }
  } finally {
    loading.value = false
  }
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