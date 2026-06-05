import axios, { type AxiosInstance, type AxiosResponse } from 'axios'

const baseURL = import.meta.env.VITE_API_BASE_URL || ''

const http: AxiosInstance = axios.create({
  baseURL,
  timeout: 30000,
  headers: { 'Content-Type': 'application/json' },
})

// 请求拦截：注入 token（认证启用后生效）
http.interceptors.request.use((config) => {
  const token = localStorage.getItem('access_token')
  if (token && config.headers) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// 响应拦截：统一错误处理
http.interceptors.response.use(
  (response: AxiosResponse) => response.data,
  (error) => {
    const status = error?.response?.status
    const message = error?.response?.data?.detail || error.message || '请求失败'

    if (status === 401) {
      localStorage.removeItem('access_token')
      // M6 启用跳转 /login
    }

    return Promise.reject({
      status,
      message,
      raw: error?.response?.data,
    })
  },
)

export default http