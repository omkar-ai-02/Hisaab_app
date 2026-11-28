import { useEffect, useState } from 'react'

export interface PrewarmStatus {
  apiWarmed: boolean
  prewarmEnabled: boolean
}

const API_URL = (import.meta.env.VITE_API_URL || '').replace(/\/+$/, '')

/**
 * Wake the Render API dyno on app mount via `GET /api/wake`.
 * When `VITE_PREWARM_MODE` is not `'false'`, also triggers the caller's optional
 * LiveKit room prewarm callback once (keeping mic muted until the user taps speak).
 */
export function usePrewarm(onReadyToPrewarm?: () => void): PrewarmStatus {
  const prewarmEnabled = import.meta.env.VITE_PREWARM_MODE !== 'false'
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
      if (!cancelled && prewarmEnabled && onReadyToPrewarm) {
        onReadyToPrewarm()
      }
    }

    void wake()
    return () => {
      cancelled = true
    }
    // Intentionally run once on mount; onReadyToPrewarm should be stable
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prewarmEnabled])

  return { apiWarmed, prewarmEnabled }
}
