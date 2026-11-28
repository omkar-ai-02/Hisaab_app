import { useCallback, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import DraftConfirmCard from '../components/DraftConfirmCard'
import { usePrewarm } from '../hooks/usePrewarm'
import { useVoice } from '../hooks/useVoice'
import { supabase } from '../lib/supabase'
import { errorCodeToI18nKey } from '../lib/voiceStateMachine'

const LANGUAGES = [
  { code: 'hi', label: 'हिन्दी' },
  { code: 'mr', label: 'मराठी' },
  { code: 'en', label: 'English' },
] as const

export default function Home() {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const voice = useVoice()

  // Redirect to login if session is missing
  useEffect(() => {
    void supabase.auth.getSession().then(({ data }) => {
      if (!data.session) {
        navigate('/login', { replace: true })
      }
    })
  }, [navigate])

  const triggerPrewarm = useCallback(() => {
    const hasConsent = localStorage.getItem('hisaab_consent') === 'true'
    if (hasConsent) {
      void voice.prewarmVoice(i18n.language || 'hi')
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  usePrewarm(triggerPrewarm)

  const cycleLanguage = () => {
    const idx = LANGUAGES.findIndex((l) => l.code === i18n.language)
    const next = LANGUAGES[(idx + 1) % LANGUAGES.length]
    void i18n.changeLanguage(next.code)
    localStorage.setItem('hisaab_lang', next.code)
  }

  const handleMicPress = () => {
    if (voice.state === 'active' && voice.isMicEnabled) {
      void voice.stopVoice()
    } else {
      void voice.startVoice(i18n.language || 'hi')
    }
  }

  const isPreparing = voice.state === 'connecting' || voice.state === 'agent_joining'
  const isSpeakingActive = voice.state === 'active' && voice.isMicEnabled
  const ringScale = 1 + Math.min(0.45, voice.audioLevel * 0.6)

  const statusText = (() => {
    if (voice.state === 'connecting') return t('home.ready')
    if (voice.state === 'agent_joining') return t('home.agent_joining')
    if (isSpeakingActive) return t('home.listening')
    if (voice.state === 'active') return t('home.mic_hint')
    return t('home.mic_hint')
  })()

  return (
    <div className="min-h-screen bg-brand-cream flex flex-col items-center justify-between px-6 py-8">
      {/* Header */}
      <div className="w-full max-w-md flex justify-between items-center">
        <h1 className="text-2xl font-bold text-brand-navy devanagari">{t('app_name')}</h1>
        <button
          type="button"
          onClick={cycleLanguage}
          className="text-brand-navy/80 text-sm font-medium devanagari tap-target px-3 py-2 rounded-xl bg-white/80 shadow-sm active:scale-95 transition-transform"
        >
          {LANGUAGES.find((l) => l.code === i18n.language)?.label || t('settings.language')} 🌐
        </button>
      </div>

      {/* Main Mic + Live Captions Area */}
      <div className="w-full max-w-md flex flex-col items-center gap-6 my-4">
        <div className="flex flex-col items-center gap-1.5">
          <p className="text-brand-navy/80 devanagari text-center text-base min-h-[24px]">
            {statusText}
          </p>
          {voice.agentActivity !== 'idle' && (
            <span className="inline-flex items-center gap-1.5 px-3 py-0.5 rounded-full text-xs font-semibold bg-white shadow-sm text-brand-navy devanagari">
              <span
                className={`w-2 h-2 rounded-full ${
                  voice.agentActivity === 'speaking'
                    ? 'bg-brand-green'
                    : voice.agentActivity === 'thinking'
                      ? 'bg-brand-saffron'
                      : voice.agentActivity === 'listening'
                        ? 'bg-brand-red'
                        : 'bg-brand-navy/40'
                }`}
              />
              {voice.agentActivity === 'speaking'
                ? t('voice.speaking')
                : voice.agentActivity === 'thinking'
                  ? t('voice.thinking')
                  : voice.agentActivity === 'listening'
                    ? t('voice.listening')
                    : t('home.ready')}
            </span>
          )}
        </div>

        {/* Big Mic Button with dynamic audio-level ring */}
        <div className="relative flex items-center justify-center">
          <div
            aria-hidden="true"
            style={{
              transform: `scale(${isSpeakingActive ? ringScale : 1})`,
              opacity: isSpeakingActive ? 0.35 : 0,
            }}
            className="absolute w-36 h-36 rounded-full bg-brand-saffron transition-transform duration-100 pointer-events-none"
          />
          <button
            type="button"
            onClick={handleMicPress}
            disabled={isPreparing}
            aria-label={isSpeakingActive ? t('home.mic_btn_stop') : t('home.mic_btn_start')}
            className={`relative z-10 w-32 h-32 rounded-full shadow-2xl flex items-center justify-center active:scale-95 transition-all disabled:opacity-70 ${
              isSpeakingActive
                ? 'bg-brand-red mic-active'
                : isPreparing
                  ? 'bg-brand-navy/80 animate-pulse'
                  : 'bg-brand-saffron'
            }`}
          >
            <span className="text-white text-5xl">
              {isSpeakingActive ? '⏹️' : isPreparing ? '⏳' : '🎙️'}
            </span>
          </button>
        </div>

        <p className="text-brand-navy/60 devanagari text-sm font-medium">
          {isPreparing
            ? t('home.ready')
            : isSpeakingActive
              ? t('home.mic_btn_stop')
              : t('home.mic_btn_start')}
        </p>

        {/* Localized Error Banner */}
        {voice.state === 'error' && (
          <div
            role="alert"
            className="w-full bg-red-50 border border-brand-red/30 text-brand-red rounded-2xl p-4 text-center space-y-2"
          >
            <p className="text-sm devanagari font-medium">{t(errorCodeToI18nKey(voice.errorCode))}</p>
            <button
              type="button"
              onClick={() => void voice.startVoice(i18n.language || 'hi')}
              className="px-4 py-2 bg-brand-red text-white text-sm rounded-xl devanagari font-semibold active:scale-95 transition-transform"
            >
              {t('home.tap_to_retry')}
            </button>
          </div>
        )}

        {/* Live Draft Confirmation Card (Voice OR Tap) */}
        {voice.activeDraft && (
          <DraftConfirmCard
            draft={voice.activeDraft}
            busy={voice.draftBusy}
            error={voice.draftError}
            onConfirm={voice.confirmActiveDraft}
            onCancel={voice.cancelActiveDraft}
            onEditSave={voice.editActiveDraft}
          />
        )}

        {/* Live Captions */}
        <div className="w-full bg-white/90 rounded-2xl p-4 shadow-sm min-h-[112px] max-h-48 overflow-y-auto space-y-2">
          {voice.captions.length === 0 ? (
            <p className="text-xs text-brand-navy/40 text-center devanagari py-6">
              {t('home.captions_placeholder')}
            </p>
          ) : (
            voice.captions.map((cap) => (
              <div
                key={cap.id}
                className={`text-sm devanagari ${
                  cap.speaker === 'agent' ? 'text-brand-navy font-medium' : 'text-brand-saffron'
                }`}
              >
                <span className="font-bold mr-1.5">
                  {cap.speaker === 'agent' ? t('home.hisaab') : t('home.you')}:
                </span>
                <span className={cap.final ? 'opacity-100' : 'opacity-70'}>{cap.text}</span>
              </div>
            ))
          )}
        </div>
      </div>

      {/* Bottom nav */}
      <div className="w-full max-w-md flex justify-around pt-2">
        {[
          { icon: '📋', label: 'ledger.title', path: '/ledger' },
          { icon: '🏛️', label: 'schemes.title', path: '/schemes' },
          { icon: '⚙️', label: 'settings.title', path: '/settings' },
        ].map(({ icon, label, path }) => (
          <Link
            key={path}
            to={path}
            className="flex flex-col items-center gap-1 tap-target text-brand-navy/60"
          >
            <span className="text-2xl">{icon}</span>
            <span className="text-xs devanagari">{t(label)}</span>
          </Link>
        ))}
      </div>
    </div>
  )
}
