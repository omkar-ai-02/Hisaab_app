/**
 * Pure finite state machine and error mapping for the LiveKit voice session.
 *
 * States:
 *   idle -> connecting -> agent_joining (20s timeout) -> active -> disconnected / error
 */

export type VoiceState =
  | 'idle'
  | 'connecting'
  | 'agent_joining'
  | 'active'
  | 'error'
  | 'disconnected'

export type VoiceErrorCode =
  | 'DAILY_LIMIT'
  | 'ALREADY_ACTIVE'
  | 'RATE_LIMITED'
  | 'SERVICE_BUSY'
  | 'MIC_DENIED'
  | 'AGENT_TIMEOUT'
  | 'UNAUTHENTICATED'
  | 'GENERIC'

export interface VoiceMachineContext {
  state: VoiceState
  errorCode: VoiceErrorCode | null
  retryAttempt: number
}

export type VoiceEvent =
  | { type: 'CONNECT_START' }
  | { type: 'ROOM_CONNECTED'; agentPresent: boolean }
  | { type: 'AGENT_JOINED' }
  | { type: 'AGENT_TIMEOUT' }
  | { type: 'ERROR'; code: VoiceErrorCode }
  | { type: 'DISCONNECTED' }
  | { type: 'RETRY_ATTEMPT' }
  | { type: 'RESET' }

export const AGENT_JOIN_TIMEOUT_MS = 20_000
export const MAX_RECONNECT_ATTEMPTS = 2

export const INITIAL_VOICE_CONTEXT: VoiceMachineContext = {
  state: 'idle',
  errorCode: null,
  retryAttempt: 0,
}

/** Advance the voice state machine given an event. */
export function transitionVoiceState(
  ctx: VoiceMachineContext,
  event: VoiceEvent,
): VoiceMachineContext {
  switch (event.type) {
    case 'CONNECT_START':
      return { state: 'connecting', errorCode: null, retryAttempt: ctx.retryAttempt }

    case 'ROOM_CONNECTED':
      if (ctx.state !== 'connecting' && ctx.state !== 'idle') {
        return ctx
      }
      return {
        state: event.agentPresent ? 'active' : 'agent_joining',
        errorCode: null,
        retryAttempt: 0,
      }

    case 'AGENT_JOINED':
      if (ctx.state === 'agent_joining' || ctx.state === 'connecting') {
        return { state: 'active', errorCode: null, retryAttempt: 0 }
      }
      return ctx

    case 'AGENT_TIMEOUT':
      if (ctx.state === 'agent_joining') {
        return { ...ctx, state: 'error', errorCode: 'AGENT_TIMEOUT' }
      }
      return ctx

    case 'ERROR':
      return { ...ctx, state: 'error', errorCode: event.code }

    case 'DISCONNECTED':
      if (ctx.state === 'idle' || ctx.state === 'error') {
        return ctx
      }
      return { ...ctx, state: 'disconnected' }

    case 'RETRY_ATTEMPT':
      return {
        state: 'connecting',
        errorCode: null,
        retryAttempt: ctx.retryAttempt + 1,
      }

    case 'RESET':
      return INITIAL_VOICE_CONTEXT

    default:
      return ctx
  }
}

/** Map API HTTP status / backend error_code / browser media errors to localized VoiceErrorCode. */
export function mapVoiceErrorCode(
  status: number | null,
  apiErrorCode?: string | null,
  errName?: string | null,
): VoiceErrorCode {
  if (apiErrorCode) {
    const upper = apiErrorCode.toUpperCase()
    if (
      upper === 'DAILY_LIMIT' ||
      upper === 'ALREADY_ACTIVE' ||
      upper === 'RATE_LIMITED' ||
      upper === 'SERVICE_BUSY'
    ) {
      return upper
    }
  }

  if (status === 401 || status === 403) return 'UNAUTHENTICATED'
  if (status === 409) return 'ALREADY_ACTIVE'
  if (status === 429) return 'RATE_LIMITED'
  if (status === 503) return 'SERVICE_BUSY'

  if (
    errName === 'NotAllowedError' ||
    errName === 'PermissionDeniedError' ||
    errName === 'NotFoundError'
  ) {
    return 'MIC_DENIED'
  }

  return 'GENERIC'
}

/** Map VoiceErrorCode to its i18next translation key in errors.* */
export function errorCodeToI18nKey(code: VoiceErrorCode | null): string {
  switch (code) {
    case 'DAILY_LIMIT':
      return 'errors.daily_limit'
    case 'ALREADY_ACTIVE':
      return 'errors.already_active'
    case 'RATE_LIMITED':
      return 'errors.rate_limited'
    case 'SERVICE_BUSY':
      return 'errors.service_busy'
    case 'MIC_DENIED':
      return 'errors.mic_denied'
    case 'AGENT_TIMEOUT':
      return 'errors.agent_timeout'
    case 'UNAUTHENTICATED':
      return 'errors.unauthenticated'
    default:
      return 'errors.generic'
  }
}

/** Compute exponential backoff delay in ms (1s, 2s, 4s... capped at 8s). */
export function reconnectBackoffMs(attempt: number): number {
  return Math.min(8000, 1000 * Math.pow(2, Math.max(0, attempt)))
}
