import { useEffect, useState } from 'react'

export type PrewarmMode = 'on_home' | 'on_tap'

export interface PrewarmStatus {
  apiWarmed: boolean
  prewarmMode: PrewarmMode
}

const API_URL = ((import.meta as { env?: Record<string, string | undefined> }).env?.VITE_API_URL || '').replace(/\/+$/, '')

/**
 * Parse `VITE_PREWARM_MODE` strictly as `'on_home' | 'on_tap'`.
 * Logs a clear console warning for any unexpected value and defaults to `'on_home'`.
 */
export function parsePrewarmMode(raw: string | undefined | null): PrewarmMode {
  if (raw === undefined || raw === null || raw === '') {
    return 'on_home'
  }
  const normalized = raw.trim()
  if (normalized === 'on_home' || normalized === 'on_tap') {
    return normalized
  }
  console.warn(
    `[Hisaab] Invalid VITE_PREWARM_MODE="${raw}". Expected "on_home" or "on_tap"; defaulting to "on_home".`,
  )
  return 'on_home'
}

/**
 * Wake the Render API dyno on Home mount via `GET /api/wake`.
 * Only triggers LiveKit room pre-warm automatically when `VITE_PREWARM_MODE=on_home`.
 */
export function usePrewarm(onReadyToPrewarm?: () => void): PrewarmStatus {
  const prewarmMode = parsePrewarmMode(
    (import.meta as { env?: Record<string, string | undefined> }).env?.VITE_PREWARM_MODE,
  )
  const [apiWarmed, setApiWarmed] = useState(false)

  useEffect(() => {
    let cancelled = false

    const wake = async () => {
      if (API_URL) {
        try {
          const resp = await fetch(`${API_URL}/api/wake`, { method: 'GET' })
          if (!cancelled && resp.ok) {
            setApiWarmed(true)
          }
        } catch {
          // Non-fatal: Render cold start will retry when user taps mic
        }
      }
      if (!cancelled && prewarmMode === 'on_home' && onReadyToPrewarm) {
        onReadyToPrewarm()
      }
    }

    void wake()
    return () => {
      cancelled = true
    }
    // Intentionally run once on mount; onReadyToPrewarm should be stable
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prewarmMode])

  return { apiWarmed, prewarmMode }
}
