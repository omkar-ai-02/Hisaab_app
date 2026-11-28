import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Participant,
  ParticipantKind,
  RemoteTrack,
  Room,
  RoomEvent,
  Track,
  TranscriptionSegment,
} from 'livekit-client'
import { confirmDraftEntry, softDeleteEntry, updateEntry } from '../lib/api'
import {
  DraftData,
  parseDraftDataMessage,
  reduceDraftCard,
} from '../lib/ledgerFormat'
import { supabase } from '../lib/supabase'
import {
  AGENT_JOIN_TIMEOUT_MS,
  INITIAL_VOICE_CONTEXT,
  MAX_RECONNECT_ATTEMPTS,
  VoiceErrorCode,
  VoiceMachineContext,
  VoiceState,
  mapVoiceErrorCode,
  reconnectBackoffMs,
  transitionVoiceState,
} from '../lib/voiceStateMachine'

export interface CaptionItem {
  id: string
  speaker: 'user' | 'agent'
  text: string
  final: boolean
}

export interface UseVoiceResult {
  state: VoiceState
  errorCode: VoiceErrorCode | null
  audioLevel: number
  isMicEnabled: boolean
  captions: CaptionItem[]
  activeDraft: DraftData | null
  draftBusy: boolean
  draftError: string | null
  startVoice: (language?: string) => Promise<void>
  prewarmVoice: (language?: string) => Promise<void>
  stopVoice: () => Promise<void>
  confirmActiveDraft: () => Promise<void>
  cancelActiveDraft: () => Promise<void>
  editActiveDraft: (patch: {
    work_date?: string
    hours?: number | null
    days?: number | null
    amount?: number
  }) => Promise<void>
  clearDraft: () => void
}

const API_URL = (import.meta.env.VITE_API_URL || '').replace(/\/+$/, '')

/** Check if any remote participant currently in the room is an agent. */
function hasAgentParticipant(room: Room): boolean {
  for (const p of room.remoteParticipants.values()) {
    if (p.kind === ParticipantKind.AGENT || p.identity.startsWith('agent-')) {
      return true
    }
  }
  return false
}

/** Unlock iOS/Android WebAudio playback inside a user gesture handler. */
async function unlockBrowserAudio(room: Room): Promise<void> {
  try {
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (AudioCtx) {
      const ctx = new AudioCtx()
      if (ctx.state === 'suspended') {
        await ctx.resume()
      }
      await ctx.close().catch(() => {})
    }
  } catch {
    // Ignore AudioContext probe issues; room.startAudio() still runs below
  }
  await room.startAudio().catch(() => {})
}

/** React hook managing LiveKit Room lifecycle, pre-warm, captions, JWT sync, and errors. */
export function useVoice(): UseVoiceResult {
  const [ctx, setCtx] = useState<VoiceMachineContext>(INITIAL_VOICE_CONTEXT)
  const [audioLevel, setAudioLevel] = useState(0)
  const [isMicEnabled, setIsMicEnabled] = useState(false)
  const [captions, setCaptions] = useState<CaptionItem[]>([])
  const [activeDraft, setActiveDraft] = useState<DraftData | null>(null)
  const [draftBusy, setDraftBusy] = useState(false)
  const [draftError, setDraftError] = useState<string | null>(null)

  const roomRef = useRef<Room | null>(null)
  const audioElementsRef = useRef<HTMLAudioElement[]>([])
  const joinTimerRef = useRef<number | null>(null)
  const retryTimerRef = useRef<number | null>(null)
  const manualStopRef = useRef(false)
  const ctxRef = useRef(ctx)
  ctxRef.current = ctx

  const dispatch = useCallback((event: Parameters<typeof transitionVoiceState>[1]) => {
    setCtx((prev) => transitionVoiceState(prev, event))
  }, [])

  const clearTimers = useCallback(() => {
    if (joinTimerRef.current !== null) {
      window.clearTimeout(joinTimerRef.current)
      joinTimerRef.current = null
    }
    if (retryTimerRef.current !== null) {
      window.clearTimeout(retryTimerRef.current)
      retryTimerRef.current = null
    }
  }, [])

  const cleanupRoom = useCallback(async () => {
    clearTimers()
    for (const el of audioElementsRef.current) {
      el.pause()
      el.srcObject = null
      el.remove()
    }
    audioElementsRef.current = []

    const room = roomRef.current
    roomRef.current = null
    if (room) {
      await room.disconnect().catch(() => {})
    }
    setIsMicEnabled(false)
    setAudioLevel(0)
  }, [clearTimers])

  // Forward refreshed Supabase JWTs to the agent via LiveKit participant attributes
  useEffect(() => {
    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, session) => {
      if (event === 'TOKEN_REFRESHED' && session?.access_token && roomRef.current) {
        void roomRef.current.localParticipant
          .setAttributes({ supabase_access_token: session.access_token })
          .catch(() => {})
      }
    })
    return () => subscription.unsubscribe()
  }, [])

  // Poll local/remote speaker audio levels while active to drive the mic ring
  useEffect(() => {
    if (ctx.state !== 'active') {
      setAudioLevel(0)
      return
    }
    const id = window.setInterval(() => {
      const room = roomRef.current
      if (!room) return
      let peak = room.localParticipant.audioLevel || 0
      for (const p of room.remoteParticipants.values()) {
        if (p.audioLevel > peak) peak = p.audioLevel
      }
      setAudioLevel(peak)
    }, 100)
    return () => window.clearInterval(id)
  }, [ctx.state])

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      manualStopRef.current = true
      void cleanupRoom()
    }
  }, [cleanupRoom])

  const connectInternal = useCallback(
    async (language: string, enableMic: boolean) => {
      manualStopRef.current = false
      if (roomRef.current) {
        // Already connected (e.g., via prewarm) -> just unmute mic if requested
        if (enableMic) {
          await unlockBrowserAudio(roomRef.current)
          try {
            await roomRef.current.localParticipant.setMicrophoneEnabled(true)
            setIsMicEnabled(true)
          } catch (err) {
            const name = err instanceof Error ? err.name : null
            dispatch({ type: 'ERROR', code: mapVoiceErrorCode(null, null, name) })
          }
        }
        return
      }

      dispatch({ type: 'CONNECT_START' })

      const {
        data: { session },
      } = await supabase.auth.getSession()
      if (!session?.access_token) {
        dispatch({ type: 'ERROR', code: 'UNAUTHENTICATED' })
        return
      }

      let tokenData: { token: string; livekit_url: string; room_name: string }
      try {
        const resp = await fetch(`${API_URL}/api/auth/livekit-token`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${session.access_token}`,
          },
          body: JSON.stringify({ language }),
        })

        if (!resp.ok) {
          let apiCode: string | null = null
          try {
            const body = (await resp.json()) as { error_code?: string }
            apiCode = body.error_code ?? null
          } catch {
            // Non-JSON error body
          }
          dispatch({
            type: 'ERROR',
            code: mapVoiceErrorCode(resp.status, apiCode, null),
          })
          return
        }
        tokenData = (await resp.json()) as typeof tokenData
      } catch {
        dispatch({ type: 'ERROR', code: 'GENERIC' })
        return
      }

      const room = new Room({ adaptiveStream: true, dynacast: true })
      roomRef.current = room

      room.on(RoomEvent.ParticipantConnected, (participant: Participant) => {
        if (
          participant.kind === ParticipantKind.AGENT ||
          participant.identity.startsWith('agent-')
        ) {
          if (joinTimerRef.current !== null) {
            window.clearTimeout(joinTimerRef.current)
            joinTimerRef.current = null
          }
          dispatch({ type: 'AGENT_JOINED' })
        }
      })

      room.on(RoomEvent.TrackSubscribed, (track: RemoteTrack) => {
        if (track.kind === Track.Kind.Audio) {
          const el = track.attach() as HTMLAudioElement
          el.autoplay = true
          document.body.appendChild(el)
          audioElementsRef.current.push(el)
        }
      })

      room.on(
        RoomEvent.TranscriptionReceived,
        (segments: TranscriptionSegment[], participant?: Participant) => {
          const isAgent =
            participant != null &&
            (participant.kind === ParticipantKind.AGENT ||
              participant.identity.startsWith('agent-'))
          const speaker: 'user' | 'agent' = isAgent ? 'agent' : 'user'

          setCaptions((prev) => {
            const next = [...prev]
            for (const seg of segments) {
              const text = seg.text.trim()
              if (!text) continue
              const existingIdx = next.findIndex((c) => c.id === seg.id)
              const entry: CaptionItem = { id: seg.id, speaker, text, final: seg.final }
              if (existingIdx >= 0) {
                next[existingIdx] = entry
              } else {
                next.push(entry)
              }
            }
            return next.slice(-6)
          })
        },
      )

      room.on(
        RoomEvent.DataReceived,
        (payload: Uint8Array, _participant?: Participant, _kind?: unknown, topic?: string) => {
          if (topic && topic !== 'hisaab.draft') return
          const msg = parseDraftDataMessage(payload)
          if (!msg) return
          setActiveDraft((prev) => reduceDraftCard(prev, msg))
          setDraftError(null)
        },
      )

      room.on(RoomEvent.Disconnected, () => {
        if (manualStopRef.current) {
          dispatch({ type: 'DISCONNECTED' })
          return
        }
        const attempts = ctxRef.current.retryAttempt
        if (attempts < MAX_RECONNECT_ATTEMPTS) {
          const delay = reconnectBackoffMs(attempts)
          void cleanupRoom().then(() => {
            dispatch({ type: 'RETRY_ATTEMPT' })
            retryTimerRef.current = window.setTimeout(() => {
              void connectInternal(language, enableMic)
            }, delay)
          })
        } else {
          void cleanupRoom().then(() => dispatch({ type: 'DISCONNECTED' }))
        }
      })

      try {
        await room.connect(tokenData.livekit_url, tokenData.token)
      } catch {
        await cleanupRoom()
        dispatch({ type: 'ERROR', code: 'GENERIC' })
        return
      }

      const agentHere = hasAgentParticipant(room)
      dispatch({ type: 'ROOM_CONNECTED', agentPresent: agentHere })

      if (!agentHere) {
        joinTimerRef.current = window.setTimeout(() => {
          if (ctxRef.current.state === 'agent_joining') {
            dispatch({ type: 'AGENT_TIMEOUT' })
            void cleanupRoom()
          }
        }, AGENT_JOIN_TIMEOUT_MS)
      }

      if (enableMic) {
        await unlockBrowserAudio(room)
        try {
          await room.localParticipant.setMicrophoneEnabled(true)
          setIsMicEnabled(true)
        } catch (err) {
          const name = err instanceof Error ? err.name : null
          await cleanupRoom()
          dispatch({ type: 'ERROR', code: mapVoiceErrorCode(null, null, name) })
        }
      }
    },
    [cleanupRoom, dispatch],
  )

  const prewarmVoice = useCallback(
    async (language = 'hi') => {
      // Pre-warm connects silently with mic disabled so zero Sarvam STT audio streams early
      await connectInternal(language, false)
    },
    [connectInternal],
  )

  const startVoice = useCallback(
    async (language = 'hi') => {
      if (ctxRef.current.state === 'error' || ctxRef.current.state === 'disconnected') {
        dispatch({ type: 'RESET' })
      }
      await connectInternal(language, true)
    },
    [connectInternal, dispatch],
  )

  const stopVoice = useCallback(async () => {
    manualStopRef.current = true
    await cleanupRoom()
    dispatch({ type: 'DISCONNECTED' })
  }, [cleanupRoom, dispatch])

  const clearDraft = useCallback(() => {
    setActiveDraft(null)
    setDraftError(null)
  }, [])

  const confirmActiveDraft = useCallback(async () => {
    if (!activeDraft) return
    setDraftBusy(true)
    setDraftError(null)
    try {
      await confirmDraftEntry(activeDraft.draft_id)
      setActiveDraft(null)
    } catch (err) {
      setDraftError(err instanceof Error ? err.message : 'Failed to confirm')
    } finally {
      setDraftBusy(false)
    }
  }, [activeDraft])

  const cancelActiveDraft = useCallback(async () => {
    if (!activeDraft) return
    setDraftBusy(true)
    setDraftError(null)
    try {
      await softDeleteEntry(activeDraft.draft_id)
      setActiveDraft(null)
    } catch (err) {
      setDraftError(err instanceof Error ? err.message : 'Failed to cancel')
    } finally {
      setDraftBusy(false)
    }
  }, [activeDraft])

  const editActiveDraft = useCallback(
    async (patch: {
      work_date?: string
      hours?: number | null
      days?: number | null
      amount?: number
    }) => {
      if (!activeDraft) return
      setDraftBusy(true)
      setDraftError(null)
      try {
        const updated = await updateEntry(activeDraft.draft_id, {
          work_date: patch.work_date,
          hours: patch.hours,
          days: patch.days,
          ...(patch.amount !== undefined ? { amount_earned: patch.amount } : {}),
        })
        setActiveDraft((prev) =>
          prev
            ? {
                ...prev,
                work_date: updated.work_date,
                hours: updated.hours,
                days: updated.days,
                amount: updated.amount_earned,
              }
            : null,
        )
      } catch (err) {
        setDraftError(err instanceof Error ? err.message : 'Failed to update draft')
      } finally {
        setDraftBusy(false)
      }
    },
    [activeDraft],
  )

  return {
    state: ctx.state,
    errorCode: ctx.errorCode,
    audioLevel,
    isMicEnabled,
    captions,
    activeDraft,
    draftBusy,
    draftError,
    startVoice,
    prewarmVoice,
    stopVoice,
    confirmActiveDraft,
    cancelActiveDraft,
    editActiveDraft,
    clearDraft,
  }
}
