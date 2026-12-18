import { useCallback, useEffect, useState } from 'react'
import {
  Activity,
  ArrowLeft,
  BarChart3,
  CheckCircle2,
  Coins,
  CreditCard,
  Crown,
  Dumbbell,
  Eye,
  EyeOff,
  Flame,
  Landmark,
  Loader2,
  Lock,
  LogOut,
  Plus,
  RefreshCw,
  Search,
  Shield,
  Sparkles,
  Trash2,
  TrendingUp,
  Users,
  X,
} from 'lucide-react'
import { API_BASE } from '../api/client'

const ADMIN_TOKEN_KEY = 'do_agentic_admin_token'

type AdminTab = 'overview' | 'users' | 'payments' | 'telemetry'

interface AdminOverview {
  generated_at: string
  system: {
    bog_mode: string
    storage_mode: string
    redis_enabled: boolean
    default_model: string
    telegram_enabled: boolean
  }
  users: {
    total_users: number
    active_24h: number
    active_7d: number
    new_today: number
    free_users: number
    spark_users: number
    active_pro: number
    active_studio: number
    saved_cards_count: number
    auto_renew_count: number
    living_prompt_users: number
    telegram_linked_users: number
    total_tokens_used_users: number
    total_tokens_allocated: number
  }
  revenue: {
    total_orders: number
    paid_orders: number
    pending_orders: number
    failed_orders: number
    auto_renew_paid_count: number
    total_revenue_gel: number
    total_revenue_usd: number
    revenue_30d_gel: number
    revenue_today_gel: number
    estimated_mrr_gel: number
    estimated_mrr_usd: number
    estimated_api_cost_usd: number
    estimated_api_cost_gel: number
    estimated_bog_fee_gel: number
    estimated_net_profit_gel: number
    estimated_margin_pct: number
    by_plan: { plan_id: string; paid_count: number; revenue_gel: number }[]
  }
  tokens: {
    prompt_tokens: number
    completion_tokens: number
    total_tokens: number
    by_model: {
      model: string
      calls: number
      prompt_tokens: number
      completion_tokens: number
      total_tokens: number
      cost_usd: number
      cost_gel: number
    }[]
  }
  features: {
    total_goals: number
    active_goals: number
    handled_goals: number
    total_notes: number
    total_calendar_events: number
    push_devices: number
    total_diet_plans: number
    total_workout_plans: number
    active_watchers: number
    total_briefings: number
    total_shares: number
    total_share_views: number
    total_lock_games: number
    total_lock_attempts: number
    active_sessions: number
  }
  daily_series: {
    date: string
    new_users: number
    revenue_gel: number
    tokens: number
  }[]
}

interface AdminUserRow {
  id: string
  display_name: string
  agent_name: string
  handle: string | null
  plan_tier: string
  active_model: string
  active_model_label: string
  tokens_limit: number
  tokens_used: number
  tokens_remaining: number
  pct_used: number
  subscription_status: string
  subscription_expires_at: string | null
  has_saved_card: boolean
  saved_card_label: string | null
  auto_renew_enabled: boolean
  last_renewal_error: string | null
  has_secret_prompt: boolean
  has_voiceprint: boolean
  telegram_linked: boolean
  telegram_username: string | null
  total_paid_gel: number
  paid_orders_count: number
  goals_count: number
  notes_count: number
  events_count: number
  diet_count: number
  workout_count: number
  watchers_count: number
  push_devices_count: number
  created_at: string
  last_seen_at: string
}

interface AdminUserDetail {
  user: AdminUserRow & { active_sessions: number; secret_prompt_mode?: string }
  orders: {
    id: string
    plan_id: string
    tokens_amount: number
    amount_gel: number
    provider: string
    bog_order_id: string | null
    save_card_mode: string | null
    is_auto_renewal: boolean
    status: string
    created_at: string
    paid_at: string | null
  }[]
  ledger: {
    id: string
    operation: string
    model: string
    prompt_tokens: number
    completion_tokens: number
    total_tokens: number
    est_cost_usd: number
    created_at: string
  }[]
  goals: {
    id: string
    title: string
    raw_intent: string
    status: string
    autonomy: string
    created_at: string
    updated_at: string
  }[]
}

interface AdminPaymentRow {
  id: string
  user_id: string
  user_name: string
  user_handle: string | null
  plan_id: string
  tokens_amount: number
  amount_gel: number
  currency: string
  provider: string
  bog_order_id: string | null
  save_card_mode: string | null
  is_auto_renewal: boolean
  status: string
  created_at: string
  paid_at: string | null
}

interface AdminActivityPayload {
  token_events: {
    id: string
    user_id: string
    user_name: string
    user_handle: string | null
    plan_tier: string
    operation: string
    model: string
    prompt_tokens: number
    completion_tokens: number
    total_tokens: number
    est_cost_usd: number
    created_at: string
  }[]
  agent_events: {
    id: string
    user_id: string
    user_name: string
    user_handle: string | null
    goal_id: string
    message: string
    step_type: string
    created_at: string
  }[]
}

function fmtCompact(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`
  return String(n)
}

function fmtRelative(iso: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  const diffSec = Math.max(0, Math.floor((Date.now() - d.getTime()) / 1000))
  if (diffSec < 60) return `${diffSec}s ago`
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`
  return d.toLocaleDateString()
}

function modelPillClass(model: string): string {
  if (model.includes('astra')) return 'border-violet-400/40 bg-violet-400/15 text-violet-200'
  if (model.includes('sol')) return 'border-amber-300/40 bg-amber-300/15 text-amber-200'
  if (model.includes('terra')) return 'border-sky-400/35 bg-sky-400/15 text-sky-200'
  return 'border-emerald-400/30 bg-emerald-400/12 text-emerald-200'
}

export function AdminDashboard() {
  const [token, setToken] = useState<string>(() => {
    try {
      return sessionStorage.getItem(ADMIN_TOKEN_KEY) || ''
    } catch {
      return ''
    }
  })
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [loginBusy, setLoginBusy] = useState(false)
  const [loginError, setLoginError] = useState<string | null>(null)

  const [tab, setTab] = useState<AdminTab>('overview')
  const [loading, setLoading] = useState(false)
  const [errMsg, setErrMsg] = useState<string | null>(null)
  const [toast, setToast] = useState<string | null>(null)

  const [overview, setOverview] = useState<AdminOverview | null>(null)
  const [users, setUsers] = useState<AdminUserRow[]>([])
  const [usersTotal, setUsersTotal] = useState(0)
  const [userSearch, setUserSearch] = useState('')
  const [planFilter, setPlanFilter] = useState('all')

  const [payments, setPayments] = useState<AdminPaymentRow[]>([])
  const [paymentSummary, setPaymentSummary] = useState<Record<string, number>>({})
  const [paymentStatusFilter, setPaymentStatusFilter] = useState('all')

  const [activity, setActivity] = useState<AdminActivityPayload | null>(null)

  const [selectedUserId, setSelectedUserId] = useState<string | null>(null)
  const [userDetail, setUserDetail] = useState<AdminUserDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [actionBusy, setActionBusy] = useState(false)
  const [customTokens, setCustomTokens] = useState('100000')
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null)

  const clearAuth = useCallback(() => {
    setToken('')
    try {
      sessionStorage.removeItem(ADMIN_TOKEN_KEY)
    } catch {
      // ignore
    }
  }, [])

  const adminFetch = useCallback(
    async <T,>(path: string, init?: RequestInit): Promise<T> => {
      const res = await fetch(`${API_BASE}${path}`, {
        ...init,
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
          ...(init?.headers as Record<string, string>),
        },
      })
      if (res.status === 401) {
        clearAuth()
        throw new Error('Admin session expired — please sign in again.')
      }
      if (!res.ok) {
        let msg = `HTTP ${res.status}`
        try {
          const j = (await res.json()) as { detail?: string }
          if (j.detail) msg = j.detail
        } catch {
          // ignore
        }
        throw new Error(msg)
      }
      return res.json() as Promise<T>
    },
    [token, clearAuth],
  )

  const loadAll = useCallback(async () => {
    if (!token) return
    setLoading(true)
    setErrMsg(null)
    try {
      const [ov, us, pay, act] = await Promise.all([
        adminFetch<AdminOverview>('/api/admin/overview'),
        adminFetch<{ total: number; users: AdminUserRow[] }>(
          `/api/admin/users?search=${encodeURIComponent(userSearch)}&plan=${encodeURIComponent(planFilter)}&limit=150`,
        ),
        adminFetch<{ summary: Record<string, number>; orders: AdminPaymentRow[] }>(
          `/api/admin/payments?status=${encodeURIComponent(paymentStatusFilter)}&limit=150`,
        ),
        adminFetch<AdminActivityPayload>('/api/admin/activity?limit=60'),
      ])
      setOverview(ov)
      setUsers(us.users)
      setUsersTotal(us.total)
      setPayments(pay.orders)
      setPaymentSummary(pay.summary)
      setActivity(act)
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : 'Failed to load admin data')
    } finally {
      setLoading(false)
    }
  }, [token, adminFetch, userSearch, planFilter, paymentStatusFilter])

  useEffect(() => {
    if (token) void loadAll()
  }, [token, loadAll])

  const openUserInspector = async (userId: string) => {
    setSelectedUserId(userId)
    setConfirmDeleteId(null)
    setDetailLoading(true)
    try {
      const detail = await adminFetch<AdminUserDetail>(`/api/admin/users/${userId}`)
      setUserDetail(detail)
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : 'Could not load user detail')
    } finally {
      setDetailLoading(false)
    }
  }

  const handleAdminUpdateUser = async (
    userId: string,
    patch: {
      plan_tier?: string
      add_tokens?: number
      subscription_days?: number
      auto_renew_enabled?: boolean
    },
    successLabel: string,
  ) => {
    setActionBusy(true)
    try {
      const updated = await adminFetch<AdminUserDetail>(`/api/admin/users/${userId}`, {
        method: 'PATCH',
        body: JSON.stringify(patch),
      })
      setUserDetail(updated)
      setToast(successLabel)
      setTimeout(() => setToast(null), 3500)
      void loadAll()
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : 'Update failed')
    } finally {
      setActionBusy(false)
    }
  }

  const handleDeleteUser = async (userId: string) => {
    if (confirmDeleteId !== userId) {
      setConfirmDeleteId(userId)
      return
    }
    setActionBusy(true)
    try {
      await adminFetch(`/api/admin/users/${userId}`, { method: 'DELETE' })
      setSelectedUserId(null)
      setUserDetail(null)
      setConfirmDeleteId(null)
      setToast('User account deleted.')
      setTimeout(() => setToast(null), 3000)
      void loadAll()
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : 'Delete failed')
    } finally {
      setActionBusy(false)
    }
  }

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault()
    setLoginBusy(true)
    setLoginError(null)
    try {
      const res = await fetch(`${API_BASE}/api/admin/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: username.trim(), password }),
      })
      const data = (await res.json()) as { token?: string; detail?: string }
      if (!res.ok || !data.token) {
        throw new Error(data.detail || 'Invalid credentials')
      }
      sessionStorage.setItem(ADMIN_TOKEN_KEY, data.token)
      setToken(data.token)
      setPassword('')
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : 'Login failed')
    } finally {
      setLoginBusy(false)
    }
  }

  const handleLogout = async () => {
    try {
      await adminFetch('/api/admin/logout', { method: 'POST' })
    } catch {
      // ignore
    }
    clearAuth()
  }

  // ---------- Login Gate ----------
  if (!token) {
    return (
      <div className="flex min-h-dvh items-center justify-center bg-[#090B10] px-4 py-10 text-[#F4F2EC]">
        <div className="w-full max-w-sm rounded-3xl border border-white/10 bg-[#12151E] p-7 shadow-[0_30px_80px_-30px_rgba(0,0,0,0.9)]">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <div className="flex h-10 w-10 items-center justify-center rounded-2xl border border-amber-300/30 bg-amber-300/10 text-amber-200">
                <Shield className="h-5 w-5" />
              </div>
              <div>
                <h1 className="text-lg font-semibold tracking-tight">do. Admin</h1>
                <p className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
                  Executive Console
                </p>
              </div>
            </div>
            <a
              href="/"
              className="inline-flex items-center gap-1 rounded-full border border-white/10 px-2.5 py-1 text-[11px] text-zinc-400 transition hover:bg-white/[0.06] hover:text-white"
            >
              <ArrowLeft className="h-3 w-3" />
              App
            </a>
          </div>

          <form onSubmit={(e) => void handleLogin(e)} className="mt-6 space-y-4">
            <div>
              <label className="mb-1.5 block font-mono text-[10px] uppercase tracking-widest text-zinc-400">
                Username
              </label>
              <input
                type="text"
                autoComplete="username"
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="Enter admin username"
                className="w-full rounded-xl border border-white/10 bg-[#0B0D13] px-3.5 py-2.5 text-sm text-[#F4F2EC] outline-none transition focus:border-amber-300/50"
              />
            </div>

            <div>
              <label className="mb-1.5 block font-mono text-[10px] uppercase tracking-widest text-zinc-400">
                Password
              </label>
              <div className="relative">
                <input
                  type={showPw ? 'text' : 'password'}
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••••••"
                  className="w-full rounded-xl border border-white/10 bg-[#0B0D13] px-3.5 py-2.5 pr-10 text-sm text-[#F4F2EC] outline-none transition focus:border-amber-300/50"
                />
                <button
                  type="button"
                  onClick={() => setShowPw((v) => !v)}
                  className="absolute top-1/2 right-2.5 -translate-y-1/2 p-1 text-zinc-500 hover:text-zinc-200"
                >
                  {showPw ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>

            {loginError && (
              <p className="rounded-xl border border-rose-400/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
                {loginError}
              </p>
            )}

            <button
              type="submit"
              disabled={loginBusy}
              className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-amber-300 px-4 py-2.5 text-sm font-semibold text-zinc-950 transition hover:bg-amber-200 disabled:opacity-50"
            >
              {loginBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Lock className="h-4 w-4" />}
              <span>Sign In to Admin Console</span>
            </button>
          </form>

          <p className="mt-5 text-center font-mono text-[10px] text-zinc-500">
            Protected by scrypt-512 · HMAC-SHA3-512 · IP Rate Limit
          </p>
        </div>
      </div>
    )
  }

  // ---------- Main Admin Console ----------
  const rev = overview?.revenue
  const usr = overview?.users
  const tok = overview?.tokens
  const feat = overview?.features
  const series = overview?.daily_series ?? []
  const maxRevDay = Math.max(1, ...series.map((d) => d.revenue_gel))
  const maxUsrDay = Math.max(1, ...series.map((d) => d.new_users))
  const maxTokDay = Math.max(1, ...series.map((d) => d.tokens))

  return (
    <div className="min-h-dvh bg-[#090B10] text-[#F4F2EC]">
      {/* Sticky Top Command Bar */}
      <header className="sticky top-0 z-30 border-b border-white/[0.08] bg-[#0B0D14]/90 backdrop-blur-md">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl border border-amber-300/30 bg-amber-300/10 text-amber-200">
              <Shield className="h-4 w-4" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-base font-semibold tracking-tight">do. Admin Console</h1>
                {overview && (
                  <span className="rounded-full border border-emerald-400/30 bg-emerald-400/10 px-2 py-0.5 font-mono text-[10px] text-emerald-300">
                    {overview.system.bog_mode === 'live' ? 'BOG LIVE' : 'BOG SANDBOX'} ·{' '}
                    {overview.system.redis_enabled ? 'REDIS' : 'MEM'}
                  </span>
                )}
              </div>
              <p className="font-mono text-[10px] text-zinc-500">
                Revenue, Users, BOG Payments, AI Token Economics & Live Telemetry
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void loadAll()}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1.5 text-xs text-zinc-200 transition hover:bg-white/[0.09]"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
              <span>Refresh</span>
            </button>
            <a
              href="/"
              className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1.5 text-xs text-zinc-300 transition hover:bg-white/[0.09]"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              <span>App</span>
            </a>
            <button
              type="button"
              onClick={() => void handleLogout()}
              className="inline-flex items-center gap-1.5 rounded-full border border-rose-400/25 bg-rose-500/10 px-3 py-1.5 text-xs text-rose-200 transition hover:bg-rose-500/20"
            >
              <LogOut className="h-3.5 w-3.5" />
              <span>Sign Out</span>
            </button>
          </div>
        </div>

        {/* Navigation Tabs */}
        <div className="mx-auto flex max-w-7xl gap-1 overflow-x-auto px-4 pb-2 sm:px-6">
          {(
            [
              { id: 'overview', label: 'Overview & Profit', icon: BarChart3 },
              { id: 'users', label: `Users (${usersTotal})`, icon: Users },
              { id: 'payments', label: `Payments & BOG (${payments.length})`, icon: Landmark },
              { id: 'telemetry', label: 'Live Telemetry', icon: Activity },
            ] as const
          ).map((item) => {
            const Icon = item.icon
            const active = tab === item.id
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id)}
                className={`inline-flex shrink-0 items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-medium transition ${
                  active
                    ? 'bg-amber-300/15 text-amber-200 ring-1 ring-amber-300/35'
                    : 'text-zinc-400 hover:bg-white/[0.05] hover:text-zinc-200'
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{item.label}</span>
              </button>
            )
          })}
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
        {toast && (
          <div className="mb-4 flex items-center gap-2 rounded-xl border border-emerald-400/35 bg-emerald-400/10 px-4 py-2.5 text-xs text-emerald-200">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{toast}</span>
          </div>
        )}
        {errMsg && (
          <div className="mb-4 rounded-xl border border-rose-400/35 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200">
            {errMsg}
          </div>
        )}

        {/* ---------- TAB 1: OVERVIEW & PROFIT ---------- */}
        {tab === 'overview' && overview && rev && usr && tok && feat && (
          <div className="space-y-6">
            {/* 6 Executive KPI Cards */}
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <div className="rounded-2xl border border-emerald-400/25 bg-[#12161F] p-5">
                <div className="flex items-center justify-between text-xs text-zinc-400">
                  <span>Total Revenue (BOG)</span>
                  <Landmark className="h-4 w-4 text-emerald-400" />
                </div>
                <p className="mt-2 font-mono text-3xl font-semibold text-[#F4F2EC]">
                  {rev.total_revenue_gel.toLocaleString(undefined, { minimumFractionDigits: 2 })} ₾
                </p>
                <p className="mt-1 font-mono text-[11px] text-zinc-400">
                  ≈ ${rev.total_revenue_usd.toFixed(2)} · 30d: {rev.revenue_30d_gel.toFixed(2)} ₾ · Today:{' '}
                  {rev.revenue_today_gel.toFixed(2)} ₾
                </p>
              </div>

              <div className="rounded-2xl border border-amber-300/25 bg-[#12161F] p-5">
                <div className="flex items-center justify-between text-xs text-zinc-400">
                  <span>Estimated MRR (Monthly)</span>
                  <TrendingUp className="h-4 w-4 text-amber-300" />
                </div>
                <p className="mt-2 font-mono text-3xl font-semibold text-amber-200">
                  {rev.estimated_mrr_gel.toFixed(2)} ₾
                  <span className="text-sm font-normal text-zinc-400">/mo</span>
                </p>
                <p className="mt-1 font-mono text-[11px] text-zinc-400">
                  ≈ ${rev.estimated_mrr_usd.toFixed(2)}/mo · {usr.active_pro} Pro · {usr.active_studio} Studio
                </p>
              </div>

              <div className="rounded-2xl border border-violet-400/25 bg-[#12161F] p-5">
                <div className="flex items-center justify-between text-xs text-zinc-400">
                  <span>Est. Net Profit & Margin</span>
                  <Coins className="h-4 w-4 text-violet-300" />
                </div>
                <p
                  className={`mt-2 font-mono text-3xl font-semibold ${
                    rev.estimated_net_profit_gel >= 0 ? 'text-emerald-300' : 'text-rose-300'
                  }`}
                >
                  {rev.estimated_net_profit_gel >= 0 ? '+' : ''}
                  {rev.estimated_net_profit_gel.toFixed(2)} ₾
                </p>
                <p className="mt-1 font-mono text-[11px] text-zinc-400">
                  Margin: {rev.estimated_margin_pct.toFixed(1)}% · API: {rev.estimated_api_cost_gel.toFixed(2)} ₾ ·
                  BOG 2%: {rev.estimated_bog_fee_gel.toFixed(2)} ₾
                </p>
              </div>

              <div className="rounded-2xl border border-white/[0.08] bg-[#12161F] p-5">
                <div className="flex items-center justify-between text-xs text-zinc-400">
                  <span>Total Users</span>
                  <Users className="h-4 w-4 text-sky-300" />
                </div>
                <p className="mt-2 font-mono text-3xl font-semibold text-[#F4F2EC]">
                  {usr.total_users.toLocaleString()}
                </p>
                <p className="mt-1 font-mono text-[11px] text-zinc-400">
                  Active 24h: {usr.active_24h} · 7d: {usr.active_7d} · New Today: +{usr.new_today}
                </p>
              </div>

              <div className="rounded-2xl border border-white/[0.08] bg-[#12161F] p-5">
                <div className="flex items-center justify-between text-xs text-zinc-400">
                  <span>Saved BOG Cards & Plans</span>
                  <CreditCard className="h-4 w-4 text-orange-300" />
                </div>
                <p className="mt-2 font-mono text-3xl font-semibold text-[#F4F2EC]">
                  {usr.saved_cards_count}
                  <span className="ml-2 text-sm font-normal text-emerald-300">
                    ({usr.auto_renew_count} auto-renew)
                  </span>
                </p>
                <p className="mt-1 font-mono text-[11px] text-zinc-400">
                  Free: {usr.free_users} · Spark: {usr.spark_users} · Pro: {usr.active_pro} · Studio:{' '}
                  {usr.active_studio}
                </p>
              </div>

              <div className="rounded-2xl border border-white/[0.08] bg-[#12161F] p-5">
                <div className="flex items-center justify-between text-xs text-zinc-400">
                  <span>AI Tokens Consumed</span>
                  <Flame className="h-4 w-4 text-amber-300" />
                </div>
                <p className="mt-2 font-mono text-3xl font-semibold text-[#F4F2EC]">
                  {fmtCompact(tok.total_tokens)}
                </p>
                <p className="mt-1 font-mono text-[11px] text-zinc-400">
                  In: {fmtCompact(tok.prompt_tokens)} · Out: {fmtCompact(tok.completion_tokens)} · Est. $
                  {rev.estimated_api_cost_usd.toFixed(4)}
                </p>
              </div>
            </div>

            {/* 14-Day Trend Sparkline Bars */}
            <div className="grid gap-4 lg:grid-cols-3">
              {[
                {
                  title: '14-Day Revenue (₾)',
                  color: 'bg-emerald-400',
                  vals: series.map((d) => ({
                    date: d.date,
                    v: d.revenue_gel,
                    max: maxRevDay,
                    tip: `${d.date}: ${d.revenue_gel.toFixed(2)} ₾`,
                  })),
                },
                {
                  title: '14-Day New Signups',
                  color: 'bg-sky-400',
                  vals: series.map((d) => ({
                    date: d.date,
                    v: d.new_users,
                    max: maxUsrDay,
                    tip: `${d.date}: ${d.new_users} users`,
                  })),
                },
                {
                  title: '14-Day Token Volume',
                  color: 'bg-amber-300',
                  vals: series.map((d) => ({
                    date: d.date,
                    v: d.tokens,
                    max: maxTokDay,
                    tip: `${d.date}: ${fmtCompact(d.tokens)} tokens`,
                  })),
                },
              ].map((chart) => (
                <div key={chart.title} className="rounded-2xl border border-white/[0.08] bg-[#12161F] p-4">
                  <p className="font-mono text-[11px] uppercase tracking-wider text-zinc-400">
                    {chart.title}
                  </p>
                  <div className="mt-4 flex h-24 items-end gap-1.5">
                    {chart.vals.map((pt) => {
                      const hPct = pt.v > 0 ? Math.max(8, Math.round((pt.v / pt.max) * 100)) : 4
                      return (
                        <div
                          key={pt.date}
                          title={pt.tip}
                          className="group relative flex flex-1 flex-col items-center justify-end h-full"
                        >
                          <div
                            style={{ height: `${hPct}%` }}
                            className={`w-full rounded-t-md transition-all ${
                              pt.v > 0 ? `${chart.color} opacity-85 group-hover:opacity-100` : 'bg-white/[0.06]'
                            }`}
                          />
                        </div>
                      )
                    })}
                  </div>
                  <div className="mt-2 flex justify-between font-mono text-[9px] text-zinc-500">
                    <span>{series[0]?.date.slice(5)}</span>
                    <span>{series[series.length - 1]?.date.slice(5)}</span>
                  </div>
                </div>
              ))}
            </div>

            {/* Model Cost Breakdown + Platform Feature Adoption */}
            <div className="grid gap-4 lg:grid-cols-2">
              <div className="rounded-2xl border border-white/[0.08] bg-[#12161F] p-5">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold">AI Cost Breakdown by Model</h2>
                  <Sparkles className="h-4 w-4 text-violet-300" />
                </div>
                <div className="mt-4 overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-white/[0.07] font-mono text-[10px] uppercase text-zinc-500">
                        <th className="pb-2">Model</th>
                        <th className="pb-2 text-right">Calls</th>
                        <th className="pb-2 text-right">Tokens</th>
                        <th className="pb-2 text-right">Est. USD</th>
                        <th className="pb-2 text-right">Est. ₾</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-white/[0.05]">
                      {tok.by_model.length === 0 ? (
                        <tr>
                          <td colSpan={5} className="py-4 text-center text-zinc-500">
                            No token usage recorded yet.
                          </td>
                        </tr>
                      ) : (
                        tok.by_model.map((m) => (
                          <tr key={m.model}>
                            <td className="py-2.5">
                              <span
                                className={`rounded-full border px-2 py-0.5 font-mono text-[10px] ${modelPillClass(m.model)}`}
                              >
                                {m.model}
                              </span>
                            </td>
                            <td className="py-2.5 text-right font-mono text-zinc-300">
                              {m.calls.toLocaleString()}
                            </td>
                            <td className="py-2.5 text-right font-mono text-zinc-300">
                              {fmtCompact(m.total_tokens)}
                            </td>
                            <td className="py-2.5 text-right font-mono text-amber-200">
                              ${m.cost_usd.toFixed(4)}
                            </td>
                            <td className="py-2.5 text-right font-mono text-zinc-200">
                              {m.cost_gel.toFixed(2)} ₾
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="rounded-2xl border border-white/[0.08] bg-[#12161F] p-5">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold">Platform Feature Usage</h2>
                  <Dumbbell className="h-4 w-4 text-emerald-300" />
                </div>
                <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-3">
                  {[
                    { label: 'Goals / Missions', val: `${feat.total_goals} (${feat.active_goals} live)` },
                    { label: 'Diet Plans', val: String(feat.total_diet_plans) },
                    { label: 'Gym Splits', val: String(feat.total_workout_plans) },
                    { label: 'Calendar Events', val: String(feat.total_calendar_events) },
                    { label: 'Quick Notes', val: String(feat.total_notes) },
                    { label: 'Push Devices', val: String(feat.push_devices) },
                    { label: 'Active Watchers', val: String(feat.active_watchers) },
                    { label: 'Briefings Sent', val: String(feat.total_briefings) },
                    { label: 'Public Shares', val: `${feat.total_shares} (${feat.total_share_views} views)` },
                    { label: 'AI Lock Games', val: `${feat.total_lock_games} (${feat.total_lock_attempts} tries)` },
                    { label: 'Telegram Linked', val: String(usr.telegram_linked_users) },
                    { label: 'Active Sessions', val: String(feat.active_sessions) },
                  ].map((item) => (
                    <div
                      key={item.label}
                      className="rounded-xl border border-white/[0.06] bg-[#0D1017] px-3 py-2.5"
                    >
                      <p className="text-[10px] text-zinc-500">{item.label}</p>
                      <p className="mt-0.5 font-mono text-sm font-semibold text-[#F4F2EC]">{item.val}</p>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}

        {/* ---------- TAB 2: USERS CRM ---------- */}
        {tab === 'users' && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="relative min-w-[240px] flex-1 max-w-md">
                <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-zinc-500" />
                <input
                  type="text"
                  value={userSearch}
                  onChange={(e) => setUserSearch(e.target.value)}
                  placeholder="Search display name, @handle, or usr_..."
                  className="w-full rounded-xl border border-white/10 bg-[#12161F] py-2 pr-3 pl-9 text-xs text-[#F4F2EC] outline-none focus:border-amber-300/40"
                />
              </div>

              <div className="flex flex-wrap gap-1.5">
                {[
                  { id: 'all', label: 'All' },
                  { id: 'paid', label: 'Paid Only' },
                  { id: 'free', label: 'Free' },
                  { id: 'spark', label: 'Spark' },
                  { id: 'pro_monthly', label: 'Pro' },
                  { id: 'studio_monthly', label: 'Studio' },
                  { id: 'saved_card', label: 'Saved Card' },
                ].map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() => setPlanFilter(f.id)}
                    className={`rounded-full border px-3 py-1 text-[11px] font-medium transition ${
                      planFilter === f.id
                        ? 'border-amber-300/45 bg-amber-300/15 text-amber-200'
                        : 'border-white/10 bg-white/[0.03] text-zinc-400 hover:text-white'
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="overflow-x-auto rounded-2xl border border-white/[0.08] bg-[#12161F]">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-white/[0.08] font-mono text-[10px] uppercase text-zinc-500">
                    <th className="px-4 py-3">User</th>
                    <th className="px-3 py-3">Plan & AI Brain</th>
                    <th className="px-3 py-3">Token Fuel</th>
                    <th className="px-3 py-3 text-right">Paid (₾)</th>
                    <th className="px-3 py-3">BOG Card</th>
                    <th className="px-3 py-3">Usage</th>
                    <th className="px-3 py-3 text-right">Last Seen</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.05]">
                  {users.map((u) => (
                    <tr
                      key={u.id}
                      onClick={() => void openUserInspector(u.id)}
                      className="cursor-pointer transition hover:bg-white/[0.035]"
                    >
                      <td className="px-4 py-3">
                        <p className="font-medium text-[#F4F2EC]">
                          {u.display_name}{' '}
                          {u.handle && <span className="font-mono text-[11px] text-amber-200/80">@{u.handle}</span>}
                        </p>
                        <p className="font-mono text-[10px] text-zinc-500">
                          {u.id} · Agent: {u.agent_name}
                          {u.has_secret_prompt ? ' · 🔐 Prompt' : ''}
                          {u.telegram_linked ? ' · ✈️ TG' : ''}
                        </p>
                      </td>
                      <td className="px-3 py-3">
                        <span
                          className={`inline-flex rounded-full border px-2 py-0.5 font-mono text-[10px] ${modelPillClass(u.active_model)}`}
                        >
                          {u.active_model_label}
                        </span>
                        <p className="mt-1 font-mono text-[10px] uppercase text-zinc-500">
                          {u.plan_tier}
                          {u.subscription_status === 'active' ? ' · active' : ''}
                        </p>
                      </td>
                      <td className="px-3 py-3">
                        <p className="font-mono text-[11px] text-zinc-200">
                          {fmtCompact(u.tokens_remaining)} / {fmtCompact(u.tokens_limit)}
                        </p>
                        <div className="mt-1 h-1.5 w-24 overflow-hidden rounded-full bg-white/[0.07]">
                          <div
                            style={{ width: `${u.pct_used}%` }}
                            className={`h-full rounded-full ${
                              u.pct_used >= 95 ? 'bg-rose-400' : u.pct_used >= 75 ? 'bg-amber-300' : 'bg-emerald-400'
                            }`}
                          />
                        </div>
                      </td>
                      <td className="px-3 py-3 text-right font-mono font-semibold text-emerald-300">
                        {u.total_paid_gel > 0 ? `${u.total_paid_gel.toFixed(0)} ₾` : '—'}
                      </td>
                      <td className="px-3 py-3 font-mono text-[10px] text-zinc-400">
                        {u.saved_card_label ? (
                          <div>
                            <span className="text-emerald-300">{u.saved_card_label}</span>
                            {u.auto_renew_enabled && (
                              <span className="ml-1 rounded bg-emerald-400/15 px-1 text-[9px] text-emerald-200">
                                AUTO
                              </span>
                            )}
                          </div>
                        ) : (
                          '—'
                        )}
                      </td>
                      <td className="px-3 py-3 font-mono text-[10px] text-zinc-400">
                        G:{u.goals_count} · D:{u.diet_count} · W:{u.workout_count} · C:{u.events_count} · N:
                        {u.notes_count}
                      </td>
                      <td className="px-3 py-3 text-right font-mono text-[10px] text-zinc-400">
                        {fmtRelative(u.last_seen_at)}
                      </td>
                    </tr>
                  ))}
                  {users.length === 0 && (
                    <tr>
                      <td colSpan={7} className="py-8 text-center text-zinc-500">
                        No users match your filter.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* ---------- TAB 3: PAYMENTS & BOG ---------- */}
        {tab === 'payments' && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap gap-2 font-mono text-xs">
                <span className="rounded-xl border border-emerald-400/25 bg-emerald-400/10 px-3 py-1.5 text-emerald-200">
                  Paid: {Number(paymentSummary.paid_gel || 0).toFixed(2)} ₾ ({paymentSummary.paid_count || 0})
                </span>
                <span className="rounded-xl border border-amber-300/25 bg-amber-300/10 px-3 py-1.5 text-amber-200">
                  Pending: {paymentSummary.pending_count || 0}
                </span>
                <span className="rounded-xl border border-rose-400/25 bg-rose-500/10 px-3 py-1.5 text-rose-200">
                  Failed: {paymentSummary.failed_count || 0}
                </span>
                <span className="rounded-xl border border-violet-400/25 bg-violet-400/10 px-3 py-1.5 text-violet-200">
                  Auto-Renewals: {paymentSummary.auto_renewals || 0}
                </span>
              </div>

              <div className="flex gap-1.5">
                {(['all', 'paid', 'pending', 'failed'] as const).map((st) => (
                  <button
                    key={st}
                    type="button"
                    onClick={() => setPaymentStatusFilter(st)}
                    className={`rounded-full border px-3 py-1 text-[11px] uppercase transition ${
                      paymentStatusFilter === st
                        ? 'border-amber-300/45 bg-amber-300/15 text-amber-200'
                        : 'border-white/10 bg-white/[0.03] text-zinc-400 hover:text-white'
                    }`}
                  >
                    {st}
                  </button>
                ))}
              </div>
            </div>

            <div className="overflow-x-auto rounded-2xl border border-white/[0.08] bg-[#12161F]">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-white/[0.08] font-mono text-[10px] uppercase text-zinc-500">
                    <th className="px-4 py-3">Order</th>
                    <th className="px-3 py-3">User</th>
                    <th className="px-3 py-3">Plan & Tokens</th>
                    <th className="px-3 py-3 text-right">Amount</th>
                    <th className="px-3 py-3">Provider / Card</th>
                    <th className="px-3 py-3">Status</th>
                    <th className="px-3 py-3 text-right">Date</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.05]">
                  {payments.map((p) => (
                    <tr key={p.id} className="hover:bg-white/[0.025]">
                      <td className="px-4 py-3 font-mono text-[11px]">
                        <p className="text-zinc-200">{p.id}</p>
                        {p.bog_order_id && (
                          <p className="truncate max-w-[160px] text-[10px] text-zinc-500">
                            BOG: {p.bog_order_id}
                          </p>
                        )}
                      </td>
                      <td className="px-3 py-3">
                        <button
                          type="button"
                          onClick={() => void openUserInspector(p.user_id)}
                          className="text-left hover:underline"
                        >
                          <p className="font-medium text-[#F4F2EC]">{p.user_name}</p>
                          <p className="font-mono text-[10px] text-zinc-500">
                            {p.user_handle ? `@${p.user_handle}` : p.user_id}
                          </p>
                        </button>
                      </td>
                      <td className="px-3 py-3 font-mono text-[11px]">
                        <p className="text-zinc-200">{p.plan_id}</p>
                        <p className="text-[10px] text-emerald-300">+{p.tokens_amount.toLocaleString()}</p>
                      </td>
                      <td className="px-3 py-3 text-right font-mono font-semibold text-[#F4F2EC]">
                        {p.amount_gel.toFixed(2)} ₾
                      </td>
                      <td className="px-3 py-3 font-mono text-[10px] text-zinc-400">
                        {p.provider}
                        {p.save_card_mode && (
                          <span className="ml-1.5 rounded bg-sky-400/15 px-1.5 py-0.5 text-[9px] text-sky-200">
                            save:{p.save_card_mode}
                          </span>
                        )}
                        {p.is_auto_renewal && (
                          <span className="ml-1.5 rounded bg-violet-400/15 px-1.5 py-0.5 text-[9px] text-violet-200">
                            AUTO
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-3">
                        <span
                          className={`rounded-full px-2 py-0.5 font-mono text-[10px] uppercase ${
                            p.status === 'paid'
                              ? 'bg-emerald-400/15 text-emerald-300'
                              : p.status === 'failed'
                                ? 'bg-rose-400/15 text-rose-300'
                                : 'bg-amber-400/15 text-amber-200'
                          }`}
                        >
                          {p.status}
                        </span>
                      </td>
                      <td className="px-3 py-3 text-right font-mono text-[10px] text-zinc-400">
                        {new Date(p.paid_at || p.created_at).toLocaleString()}
                      </td>
                    </tr>
                  ))}
                  {payments.length === 0 && (
                    <tr>
                      <td colSpan={7} className="py-8 text-center text-zinc-500">
                        No payment orders found.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* ---------- TAB 4: LIVE TELEMETRY ---------- */}
        {tab === 'telemetry' && activity && (
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="rounded-2xl border border-white/[0.08] bg-[#12161F] p-5">
              <h2 className="text-sm font-semibold">Latest AI Token Calls (All Users)</h2>
              <div className="mt-3 max-h-[65vh] space-y-2 overflow-y-auto pr-1">
                {activity.token_events.map((ev) => (
                  <div
                    key={ev.id}
                    className="flex items-center justify-between gap-2 rounded-xl border border-white/[0.06] bg-[#0D1017] px-3 py-2.5 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-medium text-[#F4F2EC]">{ev.user_name}</span>
                        <span
                          className={`rounded-full border px-1.5 py-0.2 font-mono text-[9px] ${modelPillClass(ev.model)}`}
                        >
                          {ev.model}
                        </span>
                      </div>
                      <p className="mt-0.5 truncate font-mono text-[10px] text-zinc-400">
                        {ev.operation} · in {ev.prompt_tokens} / out {ev.completion_tokens}
                      </p>
                    </div>
                    <div className="shrink-0 text-right font-mono">
                      <p className="text-[11px] text-amber-200">-{ev.total_tokens.toLocaleString()}</p>
                      <p className="text-[9px] text-zinc-500">
                        ${ev.est_cost_usd.toFixed(4)} · {fmtRelative(ev.created_at)}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-2xl border border-white/[0.08] bg-[#12161F] p-5">
              <h2 className="text-sm font-semibold">Latest Agent Activity Stream</h2>
              <div className="mt-3 max-h-[65vh] space-y-2 overflow-y-auto pr-1">
                {activity.agent_events.map((ev) => (
                  <div
                    key={ev.id}
                    className="rounded-xl border border-white/[0.06] bg-[#0D1017] px-3 py-2.5 text-xs"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium text-[#F4F2EC]">{ev.user_name}</span>
                      <span className="font-mono text-[10px] text-zinc-500">
                        {ev.step_type} · {fmtRelative(ev.created_at)}
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-zinc-300">{ev.message}</p>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}
      </main>

      {/* ---------- USER INSPECTOR SLIDE-OVER DRAWER ---------- */}
      {selectedUserId && (
        <div className="fixed inset-0 z-50 flex justify-end bg-black/65 backdrop-blur-xs">
          <div className="flex h-full w-full max-w-xl flex-col border-l border-white/10 bg-[#10131C] p-5 shadow-2xl overflow-y-auto">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Crown className="h-5 w-5 text-amber-300" />
                <h2 className="text-base font-semibold">User Control & Inspector</h2>
              </div>
              <button
                type="button"
                onClick={() => {
                  setSelectedUserId(null)
                  setUserDetail(null)
                }}
                className="rounded-lg p-1.5 text-zinc-400 hover:bg-white/10 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {detailLoading || !userDetail ? (
              <div className="flex flex-1 items-center justify-center">
                <Loader2 className="h-6 w-6 animate-spin text-amber-300" />
              </div>
            ) : (
              <div className="mt-4 space-y-5">
                {/* Identity & Engine Card */}
                <div className="rounded-2xl border border-white/[0.08] bg-[#151925] p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="text-base font-semibold text-[#F4F2EC]">
                        {userDetail.user.display_name}{' '}
                        {userDetail.user.handle && (
                          <span className="font-mono text-xs text-amber-200">
                            @{userDetail.user.handle}
                          </span>
                        )}
                      </p>
                      <p className="font-mono text-[10px] text-zinc-500">
                        {userDetail.user.id} · Agent: {userDetail.user.agent_name} · Sessions:{' '}
                        {userDetail.user.active_sessions}
                      </p>
                    </div>
                    <span
                      className={`rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-semibold ${modelPillClass(userDetail.user.active_model)}`}
                    >
                      {userDetail.user.active_model_label}
                    </span>
                  </div>

                  <div className="mt-3 grid grid-cols-3 gap-2 font-mono text-xs">
                    <div className="rounded-xl bg-[#0D1017] p-2.5">
                      <p className="text-[10px] text-zinc-500">Remaining</p>
                      <p className="font-semibold text-emerald-300">
                        {userDetail.user.tokens_remaining.toLocaleString()}
                      </p>
                    </div>
                    <div className="rounded-xl bg-[#0D1017] p-2.5">
                      <p className="text-[10px] text-zinc-500">Used</p>
                      <p className="font-semibold text-amber-200">
                        {userDetail.user.tokens_used.toLocaleString()}
                      </p>
                    </div>
                    <div className="rounded-xl bg-[#0D1017] p-2.5">
                      <p className="text-[10px] text-zinc-500">Limit</p>
                      <p className="font-semibold text-zinc-200">
                        {userDetail.user.tokens_limit.toLocaleString()}
                      </p>
                    </div>
                  </div>
                </div>

                {/* Quick Admin Actions: Plan Tier Switcher */}
                <div className="rounded-2xl border border-white/[0.08] bg-[#151925] p-4">
                  <p className="font-mono text-[10px] uppercase tracking-widest text-zinc-400">
                    1-Click Switch Plan & AI Model (30d for Monthly)
                  </p>
                  <div className="mt-2.5 grid grid-cols-2 gap-2">
                    {[
                      { tier: 'free', label: '⚡ Free (Luna)' },
                      { tier: 'spark', label: '🌍 Spark (Terra)' },
                      { tier: 'pro_monthly', label: '☀️ Pro 30d (Sol)' },
                      { tier: 'studio_monthly', label: '✨ Studio 30d (Astra)' },
                    ].map((opt) => (
                      <button
                        key={opt.tier}
                        type="button"
                        disabled={actionBusy}
                        onClick={() =>
                          void handleAdminUpdateUser(
                            userDetail.user.id,
                            { plan_tier: opt.tier, subscription_days: 30 },
                            `Switched ${userDetail.user.display_name} to ${opt.label}`,
                          )
                        }
                        className={`rounded-xl border px-3 py-2 text-xs font-medium transition disabled:opacity-50 ${
                          userDetail.user.plan_tier === opt.tier
                            ? 'border-amber-300/50 bg-amber-300/15 text-amber-100'
                            : 'border-white/10 bg-white/[0.04] text-zinc-300 hover:bg-white/[0.09]'
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>

                  {/* Grant Bonus Tokens */}
                  <p className="mt-4 font-mono text-[10px] uppercase tracking-widest text-zinc-400">
                    Grant Bonus Tokens
                  </p>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {[50_000, 200_000, 500_000, 1_000_000].map((amt) => (
                      <button
                        key={amt}
                        type="button"
                        disabled={actionBusy}
                        onClick={() =>
                          void handleAdminUpdateUser(
                            userDetail.user.id,
                            { add_tokens: amt },
                            `Granted +${amt.toLocaleString()} tokens`,
                          )
                        }
                        className="inline-flex items-center gap-1 rounded-lg border border-emerald-400/25 bg-emerald-400/10 px-2.5 py-1.5 font-mono text-[11px] text-emerald-200 hover:bg-emerald-400/20 disabled:opacity-50"
                      >
                        <Plus className="h-3 w-3" />
                        {fmtCompact(amt)}
                      </button>
                    ))}
                  </div>
                  <div className="mt-2 flex gap-2">
                    <input
                      type="number"
                      value={customTokens}
                      onChange={(e) => setCustomTokens(e.target.value)}
                      className="w-36 rounded-lg border border-white/10 bg-[#0D1017] px-2.5 py-1.5 font-mono text-xs text-white outline-none"
                    />
                    <button
                      type="button"
                      disabled={actionBusy}
                      onClick={() => {
                        const n = parseInt(customTokens, 10)
                        if (!Number.isNaN(n) && n !== 0) {
                          void handleAdminUpdateUser(
                            userDetail.user.id,
                            { add_tokens: n },
                            `Adjusted tokens by ${n > 0 ? '+' : ''}${n.toLocaleString()}`,
                          )
                        }
                      }}
                      className="rounded-lg bg-white/10 px-3 py-1.5 text-xs font-medium text-white hover:bg-white/20 disabled:opacity-50"
                    >
                      Apply Custom
                    </button>
                  </div>
                </div>

                {/* User Payment Orders */}
                <div>
                  <p className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
                    BOG Payment Orders ({userDetail.orders.length})
                  </p>
                  <div className="mt-2 space-y-1.5">
                    {userDetail.orders.length === 0 ? (
                      <p className="text-xs text-zinc-500">No orders yet.</p>
                    ) : (
                      userDetail.orders.slice(0, 8).map((o) => (
                        <div
                          key={o.id}
                          className="flex items-center justify-between rounded-xl border border-white/[0.06] bg-[#151925] px-3 py-2 text-xs"
                        >
                          <div>
                            <p className="font-mono text-[11px] text-zinc-200">
                              {o.plan_id} · +{o.tokens_amount.toLocaleString()}
                            </p>
                            <p className="font-mono text-[10px] text-zinc-500">
                              {o.amount_gel.toFixed(2)} ₾ · {o.provider} · {fmtRelative(o.created_at)}
                            </p>
                          </div>
                          <span className="font-mono text-[10px] uppercase text-emerald-300">{o.status}</span>
                        </div>
                      ))
                    )}
                  </div>
                </div>

                {/* User Recent Token Ledger */}
                <div>
                  <p className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
                    Recent Token Usage ({userDetail.ledger.length})
                  </p>
                  <div className="mt-2 max-h-56 space-y-1 overflow-y-auto">
                    {userDetail.ledger.map((l) => (
                      <div
                        key={l.id}
                        className="flex items-center justify-between rounded-lg border border-white/[0.05] bg-[#151925]/70 px-3 py-1.5 font-mono text-[10px]"
                      >
                        <span className="truncate text-zinc-300">{l.operation}</span>
                        <span className="shrink-0 text-amber-200">
                          -{l.total_tokens.toLocaleString()} (${l.est_cost_usd.toFixed(4)})
                        </span>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Danger Zone: Delete User */}
                <div className="border-t border-white/[0.07] pt-4">
                  <button
                    type="button"
                    disabled={actionBusy}
                    onClick={() => void handleDeleteUser(userDetail.user.id)}
                    className={`inline-flex items-center gap-1.5 rounded-xl border px-3.5 py-2 text-xs font-medium transition ${
                      confirmDeleteId === userDetail.user.id
                        ? 'border-rose-400/60 bg-rose-500/25 text-rose-100'
                        : 'border-rose-400/25 bg-rose-500/10 text-rose-300 hover:bg-rose-500/20'
                    }`}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    <span>
                      {confirmDeleteId === userDetail.user.id
                        ? 'Click Again to Permanently Delete User'
                        : 'Delete Account (Test / Spam Cleanup)'}
                    </span>
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
