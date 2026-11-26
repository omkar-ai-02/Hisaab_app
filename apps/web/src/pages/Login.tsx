import { useTranslation } from 'react-i18next'
import { supabase } from '../lib/supabase'

export default function Login() {
  const { t } = useTranslation()

  const handleGoogleLogin = async () => {
    await supabase.auth.signInWithOAuth({
      provider: 'google',
      options: {
        redirectTo: `${window.location.origin}/consent`,
      },
    })
  }

  return (
    <div className="min-h-screen bg-brand-cream flex flex-col items-center justify-center px-6">
      <div className="text-center mb-10">
        {/* App icon placeholder */}
        <div className="w-20 h-20 bg-brand-saffron rounded-full mx-auto mb-4 flex items-center justify-center">
          <span className="text-white text-3xl devanagari font-bold">₹</span>
        </div>
        <h1 className="text-3xl font-bold text-brand-navy devanagari">{t('app_name')}</h1>
        <p className="text-brand-navy/70 mt-2 devanagari">{t('tagline')}</p>
      </div>

      <div className="w-full max-w-sm space-y-4">
        <button
          onClick={handleGoogleLogin}
          className="w-full tap-target bg-brand-navy text-white rounded-2xl font-semibold text-lg flex items-center justify-center gap-3 shadow-lg active:scale-95 transition-transform"
        >
          <span>🔵</span>
          <span className="devanagari">{t('login.google_btn')}</span>
        </button>

        <p className="text-center text-xs text-brand-navy/50 devanagari mt-6">
          {t('login.consent_note')}
        </p>
      </div>
    </div>
  )
}
