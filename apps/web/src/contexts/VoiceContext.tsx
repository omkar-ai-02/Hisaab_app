import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import {
  DisconnectReason,
  Participant,
  ParticipantKind,
  RemoteTrack,
  Room,
  RoomEvent,
  Track,
  TranscriptionSegment,
} from 'livekit-client'
import { confirmDraftEntry, softDeleteEntry, updateEntry } from '../lib/api'
import { DraftData, parseDraftDataMessage, reduceDraftCard } from '../lib/ledgerFormat'
import { supabase } from '../lib/supabase'
import {
  AgentActivity,
  SingleConnectionGuard,
  deriveAgentActivity,
  markGreetingPlayed,
  readLastGreetingAt,
  shouldPlayGreeting,
} from '../lib/voiceGreeting'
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
  agentActivity: AgentActivity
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

function isAgentParticipant(participant?: Participant | null): boolean {
  if (!participant) return false
  return (
    participant.kind === ParticipantKind.AGENT || participant.identity.startsWith('agent-')
  )
}

function hasAgentParticipant(room: Room): boolean {
  for (const p of room.remoteParticipants.values()) {
    if (isAgentParticipant(p)) return true
  }
  return false
}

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

function shouldAutoReconnect(reason?: DisconnectReason): boolean {
  if (reason === undefined) return true
  return (
    reason === DisconnectReason.UNKNOWN_REASON ||
    reason === DisconnectReason.JOIN_FAILURE ||
    reason === DisconnectReason.STATE_MISMATCH ||
    reason === DisconnectReason.SIGNAL_CLOSE
  )
}

const VoiceContext = createContext<UseVoiceResult | null>(null)

export function VoiceProvider({ children }: { children: React.ReactNode }) {
  const [ctx, setCtx] = useState<VoiceMachineContext>(INITIAL_VOICE_CONTEXT)
  const [audioLevel, setAudioLevel] = useState(0)
  const [isMicEnabled, setIsMicEnabled] = useState(false)
  const [lkAgentState, setLkAgentState] = useState<string | null>(null)
  const [captions, setCaptions] = useState<CaptionItem[]>([])
  const [activeDraft, setActiveDraft] = useState<DraftData | null>(null)
  const [draftBusy, setDraftBusy] = useState(false)
  const [draftError, setDraftError] = useState<string | null>(null)

  const roomRef = useRef<Room | null>(null)
  const connGuardRef = useRef(new SingleConnectionGuard())
  const audioElementsRef = useRef<HTMLAudioElement[]>([])
  const joinTimerRef = useRef<number | null>(null)
  const retryTimerRef = useRef<number | null>(null)
  const manualStopRef = useRef(false)
  const sessionGreetedRef = useRef(false)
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
    connGuardRef.current.reset()
    if (room) {
      await room.disconnect().catch(() => {})
    }
    setIsMicEnabled(false)
    setAudioLevel(0)
    setLkAgentState(null)
  }, [clearTimers])

  const triggerGreetingIfAllowed = useCallback(async (room: Room) => {
    if (sessionGreetedRef.current) return
    const lastGreetAt = readLastGreetingAt(window.localStorage)
    if (!shouldPlayGreeting(lastGreetAt)) return
    sessionGreetedRef.current = true
    markGreetingPlayed(window.localStorage)
    await room.localParticipant.setAttributes({ greet: 'true' }).catch(() => {})
  }, [])

  const connectInternal = useCallback(
    async (language: string, enableMic: boolean, isReconnect = false) => {
      manualStopRef.current = false

      if (roomRef.current) {
        if (enableMic) {
          await unlockBrowserAudio(roomRef.current)
          try {
            await roomRef.current.localParticipant.setMicrophoneEnabled(true)
            setIsMicEnabled(true)
            await triggerGreetingIfAllowed(roomRef.current)
          } catch (err) {
            const name = err instanceof Error ? err.name : null
            dispatch({ type: 'ERROR', code: mapVoiceErrorCode(null, null, name) })
          }
        }
        return
      }

      await connGuardRef.current.acquire(async () => {
        if (roomRef.current) return true
        dispatch({ type: 'CONNECT_START' })

        const {
          data: { session },
        } = await supabase.auth.getSession()
        if (!session?.access_token) {
          dispatch({ type: 'ERROR', code: 'UNAUTHENTICATED' })
          return false
        }

        const allowInitialGreet =
          enableMic &&
          !isReconnect &&
          !sessionGreetedRef.current &&
          shouldPlayGreeting(readLastGreetingAt(window.localStorage))

        if (allowInitialGreet) {
          sessionGreetedRef.current = true
          markGreetingPlayed(window.localStorage)
        }

        let tokenData: { token: string; livekit_url: string; room_name: string }
        try {
          const resp = await fetch(`${API_URL}/api/auth/livekit-token`, {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              Authorization: `Bearer ${session.access_token}`,
            },
            body: JSON.stringify({ language, greet: allowInitialGreet }),
          })

          if (!resp.ok) {
            let apiCode: string | null = null
            try {
              const body = (await resp.json()) as { error_code?: string }
              apiCode = body.error_code ?? null
            } catch {
              // ignore non-JSON body
            }
            dispatch({
              type: 'ERROR',
              code: mapVoiceErrorCode(resp.status, apiCode, null),
            })
            return false
          }
          tokenData = (await resp.json()) as typeof tokenData
        } catch {
          dispatch({ type: 'ERROR', code: 'GENERIC' })
          return false
        }

        const room = new Room({ adaptiveStream: true, dynacast: true })
        roomRef.current = room

        room.on(RoomEvent.ParticipantConnected, (participant: Participant) => {
          if (isAgentParticipant(participant)) {
            if (joinTimerRef.current !== null) {
              window.clearTimeout(joinTimerRef.current)
              joinTimerRef.current = null
            }
            const stateAttr = participant.attributes?.['lk.agent.state']
            if (stateAttr) setLkAgentState(stateAttr)
            dispatch({ type: 'AGENT_JOINED' })
          }
        })

        room.on(
          RoomEvent.ParticipantAttributesChanged,
          (changed: Record<string, string>, participant: Participant) => {
            if (isAgentParticipant(participant) && changed['lk.agent.state']) {
              setLkAgentState(changed['lk.agent.state'])
            }
          },
        )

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
            const speaker: 'user' | 'agent' = isAgentParticipant(participant) ? 'agent' : 'user'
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

        room.on(RoomEvent.Disconnected, (reason?: DisconnectReason) => {
          if (manualStopRef.current || !shouldAutoReconnect(reason)) {
            void cleanupRoom().then(() => dispatch({ type: 'DISCONNECTED' }))
            return
          }
          const attempts = ctxRef.current.retryAttempt
          if (attempts < MAX_RECONNECT_ATTEMPTS) {
            const delay = reconnectBackoffMs(attempts)
            void cleanupRoom().then(() => {
              dispatch({ type: 'RETRY_ATTEMPT' })
              retryTimerRef.current = window.setTimeout(() => {
                void connectInternal(language, enableMic, true)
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
          return false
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
            return false
          }
        }
        return true
      })
    },
    [cleanupRoom, dispatch, triggerGreetingIfAllowed],
  )

  // Forward refreshed JWTs and disconnect cleanly on logout
  useEffect(() => {
    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, session) => {
      if (event === 'SIGNED_OUT') {
        manualStopRef.current = true
        sessionGreetedRef.current = false
        void cleanupRoom().then(() => dispatch({ type: 'RESET' }))
        return
      }
      if (event === 'TOKEN_REFRESHED' && session?.access_token && roomRef.current) {
        roomRef.current.localParticipant
          .setAttributes({ supabase_access_token: session.access_token })
          .catch(() => {})
      }
    })
    return () => {
      subscription.unsubscribe()
    }
  }, [cleanupRoom, dispatch])

  // Audio-level meter while active + mic enabled
  useEffect(() => {
    if (ctx.state !== 'active') return
    const id = window.setInterval(() => {
      const room = roomRef.current
      if (!room) {
        setAudioLevel(0)
        return
      }
      const localLevel = room.localParticipant.audioLevel || 0
      let remoteMax = 0
      for (const p of room.remoteParticipants.values()) {
        if (p.audioLevel > remoteMax) remoteMax = p.audioLevel
      }
      setAudioLevel(Math.max(localLevel, remoteMax))
    }, 100)
    return () => window.clearInterval(id)
  }, [ctx.state])

  // Disconnect on pagehide (tab close / hard unload), NOT on route navigation
  useEffect(() => {
    const onPageHide = () => {
      manualStopRef.current = true
      const room = roomRef.current
      roomRef.current = null
      connGuardRef.current.reset()
      if (room) {
        void room.disconnect().catch(() => {})
      }
    }
    window.addEventListener('pagehide', onPageHide)
    return () => {
      window.removeEventListener('pagehide', onPageHide)
    }
  }, [])

  const prewarmVoice = useCallback(
    async (language = 'hi') => {
      if (roomRef.current || connGuardRef.current.isBusyOrConnected()) return
      await connectInternal(language, false, false)
    },
    [connectInternal],
  )

  const startVoice = useCallback(
    async (language = 'hi') => {
      if (ctxRef.current.state === 'error' || ctxRef.current.state === 'disconnected') {
        dispatch({ type: 'RESET' })
      }
      await connectInternal(language, true, false)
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

  const agentActivity = deriveAgentActivity(ctx.state, isMicEnabled, lkAgentState)

  return (
    <VoiceContext.Provider
      value={{
        state: ctx.state,
        errorCode: ctx.errorCode,
        agentActivity,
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
      }}
    >
      {children}
    </VoiceContext.Provider>
  )
}

export function useVoice(): UseVoiceResult {
  const ctx = useContext(VoiceContext)
  if (!ctx) {
    throw new Error('useVoice must be used inside <VoiceProvider>')
  }
  return ctx
}
