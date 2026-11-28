import { supabase } from './supabase'
import type { EntryType } from './ledgerFormat'

const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000'

export interface Employer {
  id: string
  user_id: string
  name: string
  name_aliases: string[]
  default_rate: number | null
  rate_type: string | null
  status?: string
  created_at: string
}

export interface LedgerEntry {
  id: string
  user_id: string
  employer_id: string
  work_date: string
  entry_type: EntryType
  hours: number | null
  days: number | null
  amount_earned: number
  amount_paid: number
  notes: string | null
  status: 'draft' | 'confirmed' | 'deleted'
  expires_at?: string | null
  created_at: string
  updated_at: string
}

export interface DuesResult {
  employer_id: string
  employer_name: string
  total_earned: number
  total_paid: number
  total_pending: number
  oldest_unpaid_date: string | null
  entry_count: number
}

export interface LedgerEvent {
  id: string
  ledger_entry_id: string
  user_id: string
  event_type: string
  actor: string
  source: 'voice' | 'tap' | 'system'
  payload: Record<string, unknown>
  created_at: string
}

export interface UserSettings {
  id: string
  language: string
  transcript_consent: boolean
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function authHeaders(): Promise<HeadersInit> {
  const {
    data: { session },
  } = await supabase.auth.getSession()
  if (!session?.access_token) {
    throw new ApiError(401, 'Not signed in')
  }
  return {
    'Content-Type': 'application/json',
    Authorization: `Bearer ${session.access_token}`,
  }
}

async function apiJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = await authHeaders()
  const resp = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: { ...headers, ...(init.headers || {}) },
  })
  if (!resp.ok) {
    let msg = `HTTP ${resp.status}`
    try {
      const body = (await resp.json()) as { detail?: string; error?: string }
      msg = body.detail || body.error || msg
    } catch {
      // ignore non-json error bodies
    }
    throw new ApiError(resp.status, msg)
  }
  if (resp.status === 204) {
    return undefined as T
  }
  return (await resp.json()) as T
}

export async function getDuesByEmployer(since?: string): Promise<DuesResult[]> {
  const q = since ? `?since=${encodeURIComponent(since)}` : ''
  return apiJson<DuesResult[]>(`/api/ledger/dues/by-employer${q}`)
}

export async function getEmployers(): Promise<Employer[]> {
  return apiJson<Employer[]>('/api/employers/')
}

export async function getEntries(params: {
  employer_id?: string
  status?: 'draft' | 'confirmed' | 'deleted'
  since?: string
  until?: string
} = {}): Promise<LedgerEntry[]> {
  const qs = new URLSearchParams()
  if (params.employer_id) qs.set('employer_id', params.employer_id)
  if (params.status) qs.set('status', params.status)
  if (params.since) qs.set('since', params.since)
  if (params.until) qs.set('until', params.until)
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return apiJson<LedgerEntry[]>(`/api/ledger/entries${suffix}`)
}

export async function getEntryEvents(entryId: string): Promise<LedgerEvent[]> {
  return apiJson<LedgerEvent[]>(`/api/ledger/entries/${encodeURIComponent(entryId)}/events`)
}

export async function confirmDraftEntry(draftId: string): Promise<LedgerEntry> {
  return apiJson<LedgerEntry>(`/api/ledger/drafts/${encodeURIComponent(draftId)}/confirm`, {
    method: 'POST',
    body: JSON.stringify({ source: 'tap' }),
  })
}

export async function updateEntry(
  entryId: string,
  payload: {
    work_date?: string
    hours?: number | null
    days?: number | null
    amount_earned?: number
    notes?: string | null
  },
): Promise<LedgerEntry> {
  return apiJson<LedgerEntry>(`/api/ledger/entries/${encodeURIComponent(entryId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export async function softDeleteEntry(entryId: string): Promise<void> {
  return apiJson<void>(`/api/ledger/entries/${encodeURIComponent(entryId)}`, {
    method: 'DELETE',
  })
}

export async function getUserSettings(): Promise<UserSettings> {
  return apiJson<UserSettings>('/api/auth/settings')
}

export async function updateUserSettings(payload: {
  language?: string
  transcript_consent?: boolean
}): Promise<UserSettings> {
  return apiJson<UserSettings>('/api/auth/settings', {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export async function deleteAccount(): Promise<void> {
  return apiJson<void>('/api/auth/account', {
    method: 'DELETE',
  })
}

export interface SchemeCardItem {
  id: string
  intent: string
  spoken: string
  long_text_en?: string | null
  source_url: string
  last_verified: string
  verified: boolean
  needs_native_review: boolean
}

export interface SchemeGroup {
  scheme: string
  source_url: string
  last_verified: string
  verified: boolean
  cards: SchemeCardItem[]
}

export interface EligibilityMatch {
  scheme_id: string
  scheme_name: string
  status: 'likely_eligible' | 'may_eligible' | 'not_eligible'
  reason_en: string
  reason_hi: string
  reason_mr: string
  missing_slots: string[]
  official_portal: string
  helpline: string
  last_verified: string
  verified: boolean
}

export interface EligibilityResponse {
  next_question_slot: string | null
  next_question_text: Record<string, string>
  disclaimer: string
  results: EligibilityMatch[]
}

export interface MinimumWageRow {
  state: string
  sector: string
  skill_level: string
  daily_rate_inr: number | null
  monthly_rate_inr: number | null
  effective_from: string | null
  last_verified: string | null
  source_url: string
  verified: boolean
  note: string
}

async function publicJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const resp = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init.headers || {}) },
  })
  if (!resp.ok) {
    throw new ApiError(resp.status, `HTTP ${resp.status}`)
  }
  return (await resp.json()) as T
}

export async function getSchemes(lang = 'en'): Promise<SchemeGroup[]> {
  return publicJson<SchemeGroup[]>(`/api/schemes/?lang=${encodeURIComponent(lang)}`)
}

export async function evaluateSchemesEligibility(payload: {
  age?: number | null
  monthly_income?: number | null
  occupation?: string | null
  state?: string | null
  epfo_esic_nps_member?: boolean | null
  tax_payer?: boolean | null
  has_bank_aadhaar?: boolean | null
  bocw_days_worked?: number | null
}): Promise<EligibilityResponse> {
  return publicJson<EligibilityResponse>('/api/schemes/eligibility', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function getMinimumWages(
  state: string,
  skill = 'unskilled',
): Promise<MinimumWageRow[]> {
  return publicJson<MinimumWageRow[]>(
    `/api/schemes/minimum-wages?state=${encodeURIComponent(state)}&skill=${encodeURIComponent(skill)}`,
  )
}
