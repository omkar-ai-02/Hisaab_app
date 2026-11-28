import assert from 'node:assert/strict'
import test from 'node:test'
import {
  INITIAL_VOICE_CONTEXT,
  errorCodeToI18nKey,
  mapVoiceErrorCode,
  reconnectBackoffMs,
  transitionVoiceState,
} from '../src/lib/voiceStateMachine.ts'
import { parsePrewarmMode } from '../src/hooks/usePrewarm.ts'

test('idle -> connecting -> agent_joining -> active -> disconnected lifecycle', () => {
  let ctx = INITIAL_VOICE_CONTEXT
  assert.equal(ctx.state, 'idle')

  ctx = transitionVoiceState(ctx, { type: 'CONNECT_START' })
  assert.equal(ctx.state, 'connecting')

  ctx = transitionVoiceState(ctx, { type: 'ROOM_CONNECTED', agentPresent: false })
  assert.equal(ctx.state, 'agent_joining')

  ctx = transitionVoiceState(ctx, { type: 'AGENT_JOINED' })
  assert.equal(ctx.state, 'active')
  assert.equal(ctx.errorCode, null)

  ctx = transitionVoiceState(ctx, { type: 'DISCONNECTED' })
  assert.equal(ctx.state, 'disconnected')
})

test('room connected goes straight to active when agent is already present', () => {
  const connecting = transitionVoiceState(INITIAL_VOICE_CONTEXT, { type: 'CONNECT_START' })
  const active = transitionVoiceState(connecting, { type: 'ROOM_CONNECTED', agentPresent: true })
  assert.equal(active.state, 'active')
})

test('agent_joining timeout transitions to error with AGENT_TIMEOUT', () => {
  let ctx = transitionVoiceState(INITIAL_VOICE_CONTEXT, { type: 'CONNECT_START' })
  ctx = transitionVoiceState(ctx, { type: 'ROOM_CONNECTED', agentPresent: false })
  ctx = transitionVoiceState(ctx, { type: 'AGENT_TIMEOUT' })
  assert.equal(ctx.state, 'error')
  assert.equal(ctx.errorCode, 'AGENT_TIMEOUT')
})

test('maps backend error codes and HTTP statuses to localized i18n keys', () => {
  assert.equal(mapVoiceErrorCode(429, 'DAILY_LIMIT'), 'DAILY_LIMIT')
  assert.equal(mapVoiceErrorCode(409, 'ALREADY_ACTIVE'), 'ALREADY_ACTIVE')
  assert.equal(mapVoiceErrorCode(429, 'RATE_LIMITED'), 'RATE_LIMITED')
  assert.equal(mapVoiceErrorCode(503, 'SERVICE_BUSY'), 'SERVICE_BUSY')
  assert.equal(mapVoiceErrorCode(409, null), 'ALREADY_ACTIVE')
  assert.equal(mapVoiceErrorCode(429, null), 'RATE_LIMITED')
  assert.equal(mapVoiceErrorCode(503, null), 'SERVICE_BUSY')
  assert.equal(mapVoiceErrorCode(401, null), 'UNAUTHENTICATED')
  assert.equal(mapVoiceErrorCode(null, null, 'NotAllowedError'), 'MIC_DENIED')

  assert.equal(errorCodeToI18nKey('DAILY_LIMIT'), 'errors.daily_limit')
  assert.equal(errorCodeToI18nKey('ALREADY_ACTIVE'), 'errors.already_active')
  assert.equal(errorCodeToI18nKey('RATE_LIMITED'), 'errors.rate_limited')
  assert.equal(errorCodeToI18nKey('SERVICE_BUSY'), 'errors.service_busy')
  assert.equal(errorCodeToI18nKey('MIC_DENIED'), 'errors.mic_denied')
  assert.equal(errorCodeToI18nKey('AGENT_TIMEOUT'), 'errors.agent_timeout')
})

test('exponential backoff grows cleanly and caps at 8000ms', () => {
  assert.equal(reconnectBackoffMs(0), 1000)
  assert.equal(reconnectBackoffMs(1), 2000)
  assert.equal(reconnectBackoffMs(2), 4000)
  assert.equal(reconnectBackoffMs(5), 8000)
})

test('parsePrewarmMode accepts only on_home | on_tap and warns + defaults to on_home', () => {
  assert.equal(parsePrewarmMode(undefined), 'on_home')
  assert.equal(parsePrewarmMode(''), 'on_home')
  assert.equal(parsePrewarmMode('on_home'), 'on_home')
  assert.equal(parsePrewarmMode('on_tap'), 'on_tap')

  const warnings: string[] = []
  const origWarn = console.warn
  console.warn = (msg?: unknown) => warnings.push(String(msg))
  try {
    assert.equal(parsePrewarmMode('true'), 'on_home')
    assert.equal(parsePrewarmMode('bogus'), 'on_home')
    assert.equal(warnings.length, 2)
    assert.match(warnings[0], /Invalid VITE_PREWARM_MODE/)
  } finally {
    console.warn = origWarn
  }
})
