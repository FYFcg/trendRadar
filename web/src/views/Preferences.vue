<template>
  <div class="preferences">
    <n-alert type="info" style="margin-bottom: 16px" :show-icon="true">
      仅展示用户可配置项。爬取范围、关键词库、AI 模型等由系统管理员在后端维护。
    </n-alert>

    <n-spin :show="loading">
      <n-card title="① 报告模式" style="margin-bottom: 16px">
        <n-radio-group v-model:value="form.report_mode">
          <n-space>
            <n-radio value="daily">
              <div class="radio-item">
                <strong>全天汇总（daily）</strong>
                <n-text depth="3">汇总当日所有热点</n-text>
              </div>
            </n-radio>
            <n-radio value="current">
              <div class="radio-item">
                <strong>当前榜单（current）</strong>
                <n-text depth="3">仅推送最新一轮榜单</n-text>
              </div>
            </n-radio>
            <n-radio value="incremental">
              <div class="radio-item">
                <strong>增量监控（incremental）</strong>
                <n-text depth="3">仅推送新增热点</n-text>
              </div>
            </n-radio>
          </n-space>
        </n-radio-group>
      </n-card>

      <n-card title="② AI 翻译" style="margin-bottom: 16px">
        <n-space vertical>
          <n-form-item label="启用翻译" label-placement="left">
            <n-switch v-model:value="form.ai_translation_enabled" />
          </n-form-item>
          <n-form-item v-if="form.ai_translation_enabled" label="目标语言" label-placement="left">
            <n-select
              v-model:value="form.target_language"
              :options="languageOptions"
              style="max-width: 240px"
            />
          </n-form-item>
        </n-space>
      </n-card>

      <n-card title="③ 推送邮箱" style="margin-bottom: 16px">
        <n-dynamic-input
          v-model:value="form.delivery_emails"
          :on-create="() => ''"
          placeholder="请输入邮箱地址"
          :max="5"
        />
        <n-text depth="3">最多 5 个邮箱地址（一份报告会同时发送给所有地址）</n-text>
      </n-card>

      <n-card title="④ 推送频率与时间段" style="margin-bottom: 16px">
        <n-space vertical>
          <n-form-item label="频率预设" label-placement="left">
            <n-radio-group v-model:value="form.frequency_preset" @update:value="onPresetChange">
              <n-space>
                <n-radio value="every_hour">每小时</n-radio>
                <n-radio value="daily_morning">每天 9:00</n-radio>
                <n-radio value="weekday">工作日 9:00</n-radio>
                <n-radio value="custom">自定义</n-radio>
              </n-space>
            </n-radio-group>
          </n-form-item>
          <n-form-item v-if="form.frequency_preset === 'custom'" label="Cron 表达式" label-placement="left">
            <n-input
              v-model:value="form.delivery_cron"
              placeholder="例如：0 9 * * 1-5"
              style="max-width: 280px"
            />
          </n-form-item>
          <n-form-item label="允许推送时间段" label-placement="left">
            <n-time-picker v-model:formatted-value="form.window_start" format="HH:mm" />
            <span style="margin: 0 8px">至</span>
            <n-time-picker v-model:formatted-value="form.window_end" format="HH:mm" />
          </n-form-item>
        </n-space>
      </n-card>

      <n-space justify="end">
        <n-button @click="reload">放弃修改</n-button>
        <n-button type="primary" :loading="saving" @click="save">保存配置</n-button>
      </n-space>
    </n-spin>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useMessage } from 'naive-ui'
import { preferenceApi, type Preference } from '@/api'

const message = useMessage()
const loading = ref(false)
const saving = ref(false)

const languageOptions = [
  { label: '中文（简体）', value: 'zh-CN' },
  { label: 'English', value: 'en' },
  { label: '日本語', value: 'ja' },
  { label: '한국어', value: 'ko' },
]

interface FormState extends Preference {
  frequency_preset: 'every_hour' | 'daily_morning' | 'weekday' | 'custom'
}

const cronToPreset = (cron: string): FormState['frequency_preset'] => {
  if (cron === '0 * * * *') return 'every_hour'
  if (cron === '0 9 * * *') return 'daily_morning'
  if (cron === '0 9 * * 1-5') return 'weekday'
  return 'custom'
}

const presetToCron: Record<string, string> = {
  every_hour: '0 * * * *',
  daily_morning: '0 9 * * *',
  weekday: '0 9 * * 1-5',
}

const defaultForm = (): FormState => ({
  report_mode: 'daily',
  ai_translation_enabled: false,
  target_language: 'zh-CN',
  delivery_emails: [],
  delivery_cron: '0 9 * * *',
  window_start: '09:00',
  window_end: '21:00',
  frequency_preset: 'daily_morning',
})

const form = ref<FormState>(defaultForm())

function onPresetChange(val: string) {
  if (presetToCron[val]) form.value.delivery_cron = presetToCron[val]
}

async function reload() {
  loading.value = true
  try {
    const data = await preferenceApi.get()
    form.value = {
      report_mode: data.report_mode,
      ai_translation_enabled: data.ai_translation_enabled,
      target_language: data.target_language,
      delivery_emails: data.delivery_emails || [],
      delivery_cron: data.delivery_cron,
      window_start: data.window_start,
      window_end: data.window_end,
      frequency_preset: cronToPreset(data.delivery_cron),
    }
  } catch (e: any) {
    message.error(e?.message || '加载配置失败')
  } finally {
    loading.value = false
  }
}

async function save() {
  saving.value = true
  try {
    const payload: Preference = {
      report_mode: form.value.report_mode,
      ai_translation_enabled: form.value.ai_translation_enabled,
      target_language: form.value.target_language,
      delivery_emails: form.value.delivery_emails.filter((e) => e),
      delivery_cron: form.value.delivery_cron,
      window_start: form.value.window_start,
      window_end: form.value.window_end,
    }
    await preferenceApi.update(payload)
    message.success('配置已保存')
  } catch (e: any) {
    message.error(e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

onMounted(reload)
</script>

<style scoped>
.preferences {
  max-width: 880px;
}
.radio-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
</style>