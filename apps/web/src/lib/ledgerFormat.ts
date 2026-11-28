/**
 * Pure formatting and LiveKit draft-card parsing helpers.
 * Kept side-effect free so Node unit tests can import without browser globals.
 */

export type EntryType = 'work' | 'payment' | 'opening_balance' | 'adjustment'

export interface DraftData {
  draft_id: string
  employer_id: string
  employer_name: string
  entry_type: EntryType
  work_date: string
  hours: number | string | null
  days: number | string | null
  amount: number | string
  pending_after: number | string
  amount_display?: string
  expires_at?: string | null
  is_new_employer?: boolean
  date_flag?: string | null
  duplicate_warning?: boolean
}

export interface DraftDataMessage {
  type: 'hisaab.draft'
  action: 'proposed' | 'corrected' | 'confirmed' | 'cancelled'
  draft: DraftData | null
}

/**
 * Format an integer or decimal rupee value using Indian comma grouping (e.g. ₹1,50,000).
 * Avoids floating-point drift on decimal strings by formatting the integer part in string form.
 */
export function formatInr(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '₹0'
  const raw = typeof value === 'number' ? value.toFixed(2) : String(value).trim()
  const negative = raw.startsWith('-')
  const unsigned = negative ? raw.slice(1) : raw
  const [intRaw = '0', decRaw] = unsigned.split('.')
  const digits = intRaw.replace(/[^0-9]/g, '') || '0'
  const trimmedInt = digits.replace(/^0+(?=\d)/, '')

  let grouped = trimmedInt
  if (trimmedInt.length > 3) {
    const last3 = trimmedInt.slice(-3)
    const rest = trimmedInt.slice(0, -3)
    const pairs = rest.replace(/\B(?=(\d{2})+(?!\d))/g, ',')
    grouped = `${pairs},${last3}`
  }

  let decSuffix = ''
  if (decRaw !== undefined) {
    const cleanDec = decRaw.replace(/[^0-9]/g, '').slice(0, 2).replace(/0+$/, '')
    if (cleanDec.length > 0) {
      decSuffix = `.${cleanDec.padEnd(2, '0').replace(/0$/, '')}`
    }
  }

  return `${negative ? '-' : ''}₹${grouped}${decSuffix}`
}

/** Parse a `hisaab.draft` LiveKit DataReceived payload; returns null on invalid/other payloads. */
export function parseDraftDataMessage(payload: Uint8Array | string): DraftDataMessage | null {
  try {
    const text = typeof payload === 'string' ? payload : new TextDecoder().decode(payload)
    const parsed = JSON.parse(text) as Partial<DraftDataMessage>
    if (!parsed || parsed.type !== 'hisaab.draft') return null
    if (
      parsed.action !== 'proposed' &&
      parsed.action !== 'corrected' &&
      parsed.action !== 'confirmed' &&
      parsed.action !== 'cancelled'
    ) {
      return null
    }
    return {
      type: 'hisaab.draft',
      action: parsed.action,
      draft: parsed.draft ?? null,
    }
  } catch {
    return null
  }
}

/** Reduce the current draft card state given an incoming `hisaab.draft` message. */
export function reduceDraftCard(
  current: DraftData | null,
  msg: DraftDataMessage | null,
): DraftData | null {
  if (!msg) return current
  if (msg.action === 'proposed' || msg.action === 'corrected') {
    return msg.draft
  }
  if (msg.action === 'confirmed' || msg.action === 'cancelled') {
    return null
  }
  return current
}
