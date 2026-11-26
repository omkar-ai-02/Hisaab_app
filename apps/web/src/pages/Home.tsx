import { useTranslation } from 'react-i18next'

// Phase 2 will wire up LiveKit + pre-warm hook
export default function Home() {
  const { t } = useTranslation()

  return (
    <div className="min-h-screen bg-brand-cream flex flex-col items-center justify-between px-6 py-10">
      {/* Header */}
      <div className="w-full flex justify-between items-center">
        <h1 className="text-2xl font-bold text-brand-navy devanagari">{t('app_name')}</h1>
        <button className="text-brand-navy/60 text-sm devanagari tap-target px-3">
          {t('settings.language')} 🌐
        </button>
      </div>

      {/* Main Mic Area */}
      <div className="flex flex-col items-center gap-6">
        {/* Pre-warm state: "Getting ready…" */}
        <p className="text-brand-navy/60 devanagari text-center">
          {t('home.mic_hint')}
        </p>

        {/* Big mic button — Phase 2 makes this functional */}
        <button className="w-32 h-32 bg-brand-saffron rounded-full shadow-2xl flex items-center justify-center active:scale-95 transition-transform">
          <span className="text-white text-5xl">🎙️</span>
        </button>

        <p className="text-brand-navy/40 devanagari text-sm">{t('home.mic_btn_start')}</p>
      </div>

      {/* Bottom nav */}
      <div className="w-full flex justify-around">
        {[
          { icon: '📋', label: 'ledger.title', path: '/ledger' },
          { icon: '🏛️', label: 'schemes.title', path: '/schemes' },
          { icon: '⚙️', label: 'settings.title', path: '/settings' },
        ].map(({ icon, label, path }) => (
          <a key={path} href={path}
            className="flex flex-col items-center gap-1 tap-target text-brand-navy/60">
            <span className="text-2xl">{icon}</span>
            <span className="text-xs devanagari">{t(label)}</span>
          </a>
        ))}
      </div>
    </div>
  )
}
