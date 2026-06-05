import http from './client'

export const healthApi = {
  ping: () => http.get('/api/v1/healthz'),
  ready: () => http.get('/api/v1/readyz'),
}

export interface UserMe {
  id: number
  email: string
  display_name: string
  is_active: boolean
  is_superuser: boolean
  created_at: string
  updated_at: string
}

export interface TokenResponse {
  access_token: string
  token_type: string
  expires_in: number
}

export const authApi = {
  register: (payload: { email: string; password: string; display_name?: string }) =>
    http.post<any, UserMe>('/api/v1/auth/register', payload),
  login: (payload: { email: string; password: string }) =>
    http.post<any, TokenResponse>('/api/v1/auth/login', payload),
  logout: () => http.post<any, void>('/api/v1/auth/logout'),
}

export interface Preference {
  user_id?: number
  report_mode: 'daily' | 'current' | 'incremental'
  ai_translation_enabled: boolean
  target_language: string
  delivery_emails: string[]
  delivery_cron: string
  window_start: string
  window_end: string
  created_at?: string
  updated_at?: string
}

export const userApi = {
  me: () => http.get<any, UserMe>('/api/v1/users/me'),
}

export const preferenceApi = {
  get: () => http.get<any, Preference>('/api/v1/preferences'),
  update: (payload: Preference) => http.put<any, Preference>('/api/v1/preferences', payload),
}

// ----- M3: Reports -----

export interface ReportSummaryItem {
  id: number
  user_id: number
  mode: string
  title: string
  item_count: number
  generated_at: string
  has_html: boolean
}

export interface PageOf<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface ReportTitleEntry {
  title: string
  url: string
  rank: number
  platform_id: string
  platform_name: string
  fetched_at: string | null
}

export interface ReportGroupEntry {
  group_key: string
  display_name: string
  count: number
  titles: ReportTitleEntry[]
}

export interface RssGroupEntry {
  group_key: string
  display_name: string
  count: number
  items: RssItemEntry[]
}

export interface RssItemEntry {
  title: string
  url: string
  feed_name: string
  published_at: string | null
  summary: string | null
}

export interface ReportDetail {
  id: number
  user_id: number
  mode: string
  title: string
  item_count: number
  generated_at: string
  summary: {
    total_titles_scanned?: number
    matched_count?: number
    platforms?: string[]
    keyword_file?: string
    groups?: ReportGroupEntry[]
    rss?: {
      total_items_scanned?: number
      matched_count?: number
      feeds?: string[]
      groups?: RssGroupEntry[]
    }
    [k: string]: any
  } | null
  extra: Record<string, any> | null
  html_path: string | null
}

export interface TriggerResponse {
  report_id: number
  item_count: number
  mode: string
  duration_seconds: number
}

export const reportApi = {
  list: (params?: { page?: number; page_size?: number; mode?: string }) =>
    http.get<any, PageOf<ReportSummaryItem>>('/api/v1/reports', { params }),
  detail: (id: number) => http.get<any, ReportDetail>(`/api/v1/reports/${id}`),
  htmlUrl: (id: number) => `/api/v1/reports/${id}/html`,
  trigger: (payload?: { mode?: string; lookback_hours?: number }) =>
    http.post<any, TriggerResponse>('/api/v1/reports/trigger', payload || {}),
  resend: (id: number, emails?: string[]) =>
    http.post<any, DeliveryResult>(`/api/v1/reports/${id}/resend`, emails ? { emails } : {}),
}

// ----- M4: Delivery -----

export interface DeliveryLogItem {
  id: number
  user_id: number
  report_id: number | null
  channel: string
  target: string
  status: 'pending' | 'success' | 'failed' | 'skipped'
  error: string | null
  sent_at: string
}

export interface DeliveryResult {
  report_id: number
  attempted: number
  succeeded: number
  failed: number
  skipped: number
  log_ids: number[]
  detail: string | null
}

export const deliveryApi = {
  logs: (params?: {
    page?: number
    page_size?: number
    status?: string
    report_id?: number
  }) =>
    http.get<any, PageOf<DeliveryLogItem>>('/api/v1/delivery/logs', { params }),
}

// ----- M2 system trigger（开发调试用）-----

export const systemApi = {
  triggerCrawl: (inline = true) =>
    http.post<any, any>(`/api/v1/system/crawl?inline=${inline}`),
  platforms: () => http.get<any, PlatformItem[]>('/api/v1/system/platforms'),
  rssFeeds: () => http.get<any, RssFeedItem[]>('/api/v1/system/rss-feeds'),
}

export interface PlatformItem {
  id: string
  name: string
  enabled: boolean
  last_fetched_at: string | null
  titles_today: number
  snapshots_today: number
}

export interface RssFeedItem {
  name: string
  url: string
  enabled: boolean
}

// ----- M5: Dashboard -----

export interface DashboardStats {
  reports_today: number
  reports_total: number
  deliveries_today: number
  delivery_success_rate: number
  matched_today: number
  monitored_emails: number
}

export interface RecentReportItem {
  id: number
  mode: string
  title: string
  item_count: number
  generated_at: string
}

export interface RecentDeliveryItem {
  id: number
  report_id: number | null
  target: string
  status: string
  error: string | null
  sent_at: string
}

export interface HotTitleItem {
  title: string
  platform_name: string
  rank: number
  url: string
  fetched_at: string
}

export interface TrendBucket {
  date: string
  reports: number
  deliveries: number
  matched: number
}

export interface DashboardOut {
  stats: DashboardStats
  recent_reports: RecentReportItem[]
  recent_deliveries: RecentDeliveryItem[]
  hot_titles: HotTitleItem[]
  trend: TrendBucket[]
  server_time: string
}

export const dashboardApi = {
  get: () => http.get<any, DashboardOut>('/api/v1/dashboard'),
}