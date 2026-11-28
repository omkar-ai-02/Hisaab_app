import { useTranslation } from 'react-i18next'
import { useLocation } from 'react-router-dom'
import { useVoice } from '../hooks/useVoice'

const BAR_ROUTES = ['/ledger', '/schemes']

export default function PersistentVoiceBar() {
  const { t, i18n } = useTranslation()
  const { pathname } = useLocation()
  const voice = useVoice()

  const showFloatingBar = BAR_ROUTES.some((p) => pathname === p || pathname.startsWith(`${p}/`))
  if (!showFloatingBar) return null

  const isPreparing = voice.state === 'connecting' || voice.state === 'agent_joining'
  const isSpeakingActive = voice.state === 'active' && voice.isMicEnabled

  const statusLabel = (() => {
    if (voice.agentActivity === 'speaking') return t('voice.speaking')
    if (voice.agentActivity === 'thinking') return t('voice.thinking')
    if (voice.agentActivity === 'listening') return t('voice.listening')
    if (voice.agentActivity === 'connecting') return t('home.ready')
    return t('home.mic_btn_start')
  })()

  const onToggle = () => {
    if (isSpeakingActive) {
      void voice.stopVoice()
    } else {
      void voice.startVoice(i18n.language || 'hi')
    }
  }

  return (
    <div
      aria-label="Persistent voice control"
      className="fixed bottom-3 left-0 right-0 z-40 px-4 pointer-events-none"
    >
      <div className="max-w-md mx-auto bg-white/95 backdrop-blur border border-brand-navy/15 rounded-full shadow-lg px-4 py-2 flex items-center justify-between gap-3 pointer-events-auto">
        <div className="flex items-center gap-2 min-w-0">
          <span
            className={`w-2.5 h-2.5 rounded-full shrink-0 ${
              voice.agentActivity === 'speaking'
                ? 'bg-brand-green animate-ping'
                : voice.agentActivity === 'thinking'
                  ? 'bg-brand-saffron animate-pulse'
                  : isSpeakingActive
                    ? 'bg-brand-red'
                    : 'bg-brand-navy/30'
            }`}
          />
          <span className="text-xs font-semibold text-brand-navy devanagari truncate">
            {statusLabel}
          </span>
        </div>
        <button
          type="button"
          disabled={isPreparing}
          onClick={onToggle}
          aria-label={isSpeakingActive ? t('home.mic_btn_stop') : t('home.mic_btn_start')}
          className={`tap-target px-4 py-1.5 rounded-full text-sm font-bold text-white shadow active:scale-95 transition-transform disabled:opacity-60 devanagari ${
            isSpeakingActive ? 'bg-brand-red' : 'bg-brand-saffron'
          }`}
        >
          {isSpeakingActive ? `⏹️ ${t('home.mic_btn_stop')}` : `🎙️ ${t('home.mic_btn_start')}`}
        </button>
      </div>
    </div>
  )
}
