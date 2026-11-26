import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { supabase } from '../lib/supabase'

export default function Login() {
  const { t } = useTranslation()
  const navigate = useNavigate()

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [isSignUp, setIsSignUp] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [info, setInfo] = useState<string | null>(null)

  const handleGoogleLogin = async () => {
    setError(null)
    setInfo(null)
    const { error: oauthErr } = await supabase.auth.signInWithOAuth({
      provider: 'google',
      options: {
        redirectTo: `${window.location.origin}/consent`,
      },
    })
    if (oauthErr) setError(oauthErr.message)
  }

  const handleEmailSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    setInfo(null)
    setLoading(true)
    try {
      if (isSignUp) {
        const { data, error: signUpErr } = await supabase.auth.signUp({
          email: email.trim(),
          password,
          options: {
            emailRedirectTo: `${window.location.origin}/consent`,
          },
        })
        if (signUpErr) {
          setError(signUpErr.message)
        } else if (data.session) {
          navigate('/consent')
        } else {
          setInfo(t('login.check_email'))
        }
      } else {
        const { error: signInErr } = await supabase.auth.signInWithPassword({
          email: email.trim(),
          password,
        })
        if (signInErr) {
          setError(signInErr.message)
        } else {
          navigate('/consent')
        }
      }
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen bg-brand-cream flex flex-col items-center justify-center px-6 py-8">
      <div className="text-center mb-8">
        <div className="w-20 h-20 bg-brand-saffron rounded-full mx-auto mb-4 flex items-center justify-center">
          <span className="text-white text-3xl devanagari font-bold">₹</span>
        </div>
        <h1 className="text-3xl font-bold text-brand-navy devanagari">{t('app_name')}</h1>
        <p className="text-brand-navy/70 mt-2 devanagari">{t('tagline')}</p>
      </div>

      <div className="w-full max-w-sm space-y-4">
        <button
          type="button"
          onClick={handleGoogleLogin}
          className="w-full tap-target bg-brand-navy text-white rounded-2xl font-semibold text-lg flex items-center justify-center gap-3 shadow-lg active:scale-95 transition-transform"
        >
          <span>🔵</span>
          <span className="devanagari">{t('login.google_btn')}</span>
        </button>

        <div className="flex items-center gap-3 my-2">
          <div className="flex-1 h-px bg-brand-navy/20" />
          <span className="text-xs text-brand-navy/50 devanagari">{t('login.or')}</span>
          <div className="flex-1 h-px bg-brand-navy/20" />
        </div>

        <form onSubmit={handleEmailSubmit} className="space-y-3 bg-white rounded-2xl p-4 shadow-sm">
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder={t('login.email_placeholder')}
            className="w-full tap-target px-4 rounded-xl border border-brand-navy/20 text-brand-navy focus:outline-none focus:border-brand-saffron"
          />
          <input
            type="password"
            required
            minLength={6}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder={t('login.password_placeholder')}
            className="w-full tap-target px-4 rounded-xl border border-brand-navy/20 text-brand-navy focus:outline-none focus:border-brand-saffron"
          />

          {error && (
            <p className="text-sm text-brand-red devanagari">{error}</p>
          )}
          {info && (
            <p className="text-sm text-brand-green devanagari">{info}</p>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full tap-target bg-brand-saffron text-white rounded-xl font-semibold text-lg devanagari shadow active:scale-95 transition-transform disabled:opacity-60"
          >
            {loading
              ? '...'
              : isSignUp
                ? t('login.signup_btn')
                : t('login.email_btn')}
          </button>

          <button
            type="button"
            onClick={() => {
              setIsSignUp(!isSignUp)
              setError(null)
              setInfo(null)
            }}
            className="w-full text-center text-sm text-brand-navy/70 underline py-1 devanagari"
          >
            {isSignUp ? t('login.switch_signin') : t('login.switch_signup')}
          </button>
        </form>

        <p className="text-center text-xs text-brand-navy/50 devanagari mt-4">
          {t('login.consent_note')}
        </p>
      </div>
    </div>
  )
}
