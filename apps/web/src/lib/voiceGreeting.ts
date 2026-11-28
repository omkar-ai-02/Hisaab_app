/**
 * Pure session-lifecycle, 6-hour greeting throttle, and StrictMode connection guard helpers.
 */

import type { VoiceState } from './voiceStateMachine'

export const GREETING_COOLDOWN_MS = 6 * 60 * 60 * 1000 // 6 hours
export const GREETING_STORAGE_KEY = 'hisaab_last_greet_at'

export type AgentActivity = 'idle' | 'connecting' | 'listening' | 'thinking' | 'speaking' | 'error'

/** Return true iff no greeting played within the last 6 hours. */
export function shouldPlayGreeting(
  lastGreetAtMs: number | null | undefined,
  nowMs: number = Date.now(),
): boolean {
  if (lastGreetAtMs === null || lastGreetAtMs === undefined || !Number.isFinite(lastGreetAtMs)) {
    return true
  }
  return nowMs - lastGreetAtMs >= GREETING_COOLDOWN_MS
}

export function readLastGreetingAt(storage?: Pick<Storage, 'getItem'> | null): number | null {
  if (!storage) return null
  try {
    const raw = storage.getItem(GREETING_STORAGE_KEY)
    if (!raw) return null
    const parsed = Number(raw)
    return Number.isFinite(parsed) ? parsed : null
  } catch {
    return null
  }
}

export function markGreetingPlayed(
  storage?: Pick<Storage, 'setItem'> | null,
  nowMs: number = Date.now(),
): void {
  if (!storage) return
  try {
    storage.setItem(GREETING_STORAGE_KEY, String(nowMs))
  } catch {
    // Ignore storage quota / private mode failures
  }
}

export function deriveAgentActivity(
  voiceState: VoiceState,
  isMicEnabled: boolean,
  lkAgentState: string | null | undefined,
): AgentActivity {
  if (voiceState === 'error') return 'error'
  if (voiceState === 'connecting' || voiceState === 'agent_joining') return 'connecting'
  if (voiceState !== 'active' || !isMicEnabled) return 'idle'
  if (lkAgentState === 'speaking') return 'speaking'
  if (lkAgentState === 'thinking') return 'thinking'
  return 'listening'
}

/**
 * Pure room-connection coordinator that prevents React StrictMode double-mounts
 * from minting two tokens or opening two parallel connections.
 */
export class SingleConnectionGuard {
  private inFlight: Promise<void> | null = null
  private connected = false

  isBusyOrConnected(): boolean {
    return this.inFlight !== null || this.connected
  }

  async acquire(fn: () => Promise<boolean>): Promise<void> {
    if (this.connected) return
    if (this.inFlight) {
      await this.inFlight
      return
    }
    this.inFlight = (async () => {
      try {
        this.connected = await fn()
      } finally {
        this.inFlight = null
      }
    })()
    await this.inFlight
  }

  reset(): void {
    this.connected = false
  }
}
