import { describe, it } from 'node:test'
import assert from 'node:assert/strict'
import {
  GREETING_COOLDOWN_MS,
  SingleConnectionGuard,
  deriveAgentActivity,
  markGreetingPlayed,
  readLastGreetingAt,
  shouldPlayGreeting,
} from '../src/lib/voiceGreeting.ts'

describe('greeting 6h throttle & agent activity chip', () => {
  it('plays on first tap, suppresses within 6h (reconnect/reload), and re-enables after 6h', () => {
    const store = new Map<string, string>()
    const fakeStorage = {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => {
        store.set(k, v)
      },
    }

    const t0 = 1_700_000_000_000
    assert.equal(shouldPlayGreeting(readLastGreetingAt(fakeStorage), t0), true)

    markGreetingPlayed(fakeStorage, t0)
    // Immediate reconnect / route switch / second mount within 6h -> greet=false
    assert.equal(shouldPlayGreeting(readLastGreetingAt(fakeStorage), t0 + 5_000), false)
    assert.equal(
      shouldPlayGreeting(readLastGreetingAt(fakeStorage), t0 + GREETING_COOLDOWN_MS - 1),
      false,
    )
    // After 6h -> eligible again
    assert.equal(
      shouldPlayGreeting(readLastGreetingAt(fakeStorage), t0 + GREETING_COOLDOWN_MS),
      true,
    )
  })

  it('guards against StrictMode double-mount minting two connections', async () => {
    const guard = new SingleConnectionGuard()
    let mintCalls = 0
    const connectOnce = async () => {
      mintCalls += 1
      await new Promise((r) => setTimeout(r, 15))
      return true
    }

    // StrictMode fires two concurrent mount prewarms
    await Promise.all([guard.acquire(connectOnce), guard.acquire(connectOnce)])
    assert.equal(mintCalls, 1)

    // Subsequent route navigation mount reuses existing connection
    await guard.acquire(connectOnce)
    assert.equal(mintCalls, 1)

    // Explicit disconnect resets guard cleanly
    guard.reset()
    await guard.acquire(connectOnce)
    assert.equal(mintCalls, 2)
  })

  it('derives status chip states cleanly', () => {
    assert.equal(deriveAgentActivity('active', true, 'listening'), 'listening')
    assert.equal(deriveAgentActivity('active', true, 'thinking'), 'thinking')
    assert.equal(deriveAgentActivity('active', true, 'speaking'), 'speaking')
    assert.equal(deriveAgentActivity('active', false, 'listening'), 'idle')
    assert.equal(deriveAgentActivity('connecting', false, null), 'connecting')
  })
})
