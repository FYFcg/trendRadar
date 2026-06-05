import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'
import AutoImport from 'unplugin-auto-import/vite'
import Components from 'unplugin-vue-components/vite'
import { NaiveUiResolver } from 'unplugin-vue-components/resolvers'
import { fileURLToPath, URL } from 'node:url'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  // API_PROXY_TARGET: Vite proxy 使用的后端地址（服务端侧，不会暴露给浏览器）
  // VITE_API_BASE_URL: 浏览器端 axios baseURL（为空则走 proxy，非空则直接请求）
  // Docker 环境：API_PROXY_TARGET=http://api:8000, VITE_API_BASE_URL 不设置
  // 本地开发：两者都不设置，默认 http://localhost:8000
  const apiBase = env.API_PROXY_TARGET || process.env.API_PROXY_TARGET
    || env.VITE_API_BASE_URL || process.env.VITE_API_BASE_URL
    || 'http://localhost:8000'

  return {
    plugins: [
      vue(),
      AutoImport({
        imports: [
          'vue',
          'vue-router',
          'pinia',
          { 'naive-ui': ['useDialog', 'useMessage', 'useNotification', 'useLoadingBar'] },
        ],
        dts: 'src/auto-imports.d.ts',
      }),
      Components({
        resolvers: [NaiveUiResolver()],
        dts: 'src/components.d.ts',
      }),
    ],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    server: {
      host: '0.0.0.0',
      port: 5173,
      proxy: {
        '/api': { target: apiBase, changeOrigin: true },
      },
    },
  }
})