import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { deleteAccount, getUserSettings, updateUserSettings } from '../lib/api'
import { supabase } from '../lib/supabase'

const LANGUAGES = [
  { code: 'hi', label: 'हिंदी' },
  { code: 'mr', label: 'मराठी' },
  { code: 'en', label: 'English' },
]

export default function Settings() {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const [transcriptConsent, setTranscriptConsent] = useState(true)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [savedMsg, setSavedMsg] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    getUserSettings()
      .then((s) => {
        if (!active) return
        setTranscriptConsent(Boolean(s.transcript_consent))
        if (s.language) void i18n.changeLanguage(s.language)
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : t('errors.generic'))
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [i18n, t])

  const flashSaved = () => {
    setSavedMsg(true)
    window.setTimeout(() => setSavedMsg(false), 1800)
  }

  const changeLanguage = async (code: string) => {
    await i18n.changeLanguage(code)
    localStorage.setItem('hisaab_lang', code)
    setSaving(true)
    setError(null)
    try {
      await updateUserSettings({ language: code })
      flashSaved()
    } catch (err) {
      setError(err instanceof Error ? err.message : t('errors.generic'))
    } finally {
      setSaving(false)
    }
  }

  const toggleConsent = async () => {
    const next = !transcriptConsent
    setTranscriptConsent(next)
    setSaving(true)
    setError(null)
    try {
      await updateUserSettings({ transcript_consent: next })
      flashSaved()
    } catch (err) {
      setTranscriptConsent(!next)
      setError(err instanceof Error ? err.message : t('errors.generic'))
    } finally {
      setSaving(false)
    }
  }

  const handleDeleteAll = async () => {
    setSaving(true)
    setError(null)
    try {
      await deleteAccount()
      await supabase.auth.signOut()
      navigate('/login')
    } catch (err) {
      setError(err instanceof Error ? err.message : t('errors.generic'))
      setSaving(false)
    }
  }

  const handleLogout = async () => {
    await supabase.auth.signOut()
    navigate('/login')
  }

  return (
    <div className="min-h-screen bg-brand-cream px-4 py-5 pb-20">
      <div className="max-w-md mx-auto space-y-5">
        <header className="flex items-center justify-between">
          <Link
            to="/"
            className="tap-target px-3 py-2 rounded-xl bg-white shadow-sm text-brand-navy font-semibold text-sm devanagari"
          >
            ← {t('settings.back')}
          </Link>
          <h1 className="text-xl font-bold text-brand-navy devanagari">{t('settings.title')}</h1>
          <span className="text-xs font-semibold text-brand-green devanagari w-16 text-right">
            {savedMsg ? t('settings.saved') : ''}
          </span>
        </header>

        {error && (
          <div role="alert" className="bg-red-50 border border-brand-red/30 rounded-2xl p-3 text-sm text-brand-red devanagari">
            {error}
          </div>
        )}

        {/* Language */}
        <section className="bg-white rounded-3xl p-5 shadow-sm space-y-3">
          <h2 className="text-base font-bold text-brand-navy devanagari">{t('settings.language')}</h2>
          <div className="grid grid-cols-3 gap-2">
            {LANGUAGES.map((lang) => (
              <button
                key={lang.code}
                type="button"
                disabled={saving}
                onClick={() => void changeLanguage(lang.code)}
                className={`tap-target rounded-xl py-2.5 text-sm font-bold devanagari border ${
                  i18n.language === lang.code
                    ? 'bg-brand-saffron text-white border-brand-saffron'
                    : 'bg-brand-cream/60 text-brand-navy border-brand-navy/15'
                }`}
              >
                {lang.label}
              </button>
            ))}
          </div>
        </section>

        {/* Transcript Consent */}
        <section className="bg-white rounded-3xl p-5 shadow-sm flex items-start justify-between gap-4">
          <div className="space-y-1">
            <h2 className="text-base font-bold text-brand-navy devanagari">
              {t('settings.transcript_consent_label')}
            </h2>
            <p className="text-xs text-brand-navy/65 devanagari">
              {t('settings.transcript_consent_desc')}
            </p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={transcriptConsent}
            disabled={loading || saving}
            onClick={() => void toggleConsent()}
            className={`shrink-0 w-14 h-8 rounded-full transition-colors p-1 ${
              transcriptConsent ? 'bg-brand-green' : 'bg-brand-navy/25'
            }`}
          >
            <span
              className={`block w-6 h-6 rounded-full bg-white shadow transition-transform ${
                transcriptConsent ? 'translate-x-6' : 'translate-x-0'
              }`}
            />
          </button>
        </section>

        {/* Logout */}
        <button
          type="button"
          onClick={() => void handleLogout()}
          className="w-full tap-target bg-white border border-brand-navy/20 text-brand-navy font-bold rounded-2xl py-3.5 shadow-sm devanagari"
        >
          {t('settings.logout')}
        </button>

        {/* Delete all user data */}
        <section className="bg-red-50/70 border border-brand-red/30 rounded-3xl p-5 space-y-3">
          {!confirmDelete ? (
            <button
              type="button"
              onClick={() => setConfirmDelete(true)}
              className="w-full tap-target bg-white border border-brand-red/40 text-brand-red font-bold rounded-2xl py-3 devanagari"
            >
              🗑️ {t('settings.delete_account')}
            </button>
          ) : (
            <div className="space-y-3">
              <p className="text-sm text-brand-red font-semibold devanagari">
                {t('settings.delete_confirm')}
              </p>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void handleDeleteAll()}
                  className="flex-1 tap-target bg-brand-red text-white font-bold rounded-xl py-2.5 text-sm devanagari"
                >
                  {t('settings.delete_btn_confirm')}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmDelete(false)}
                  className="flex-1 tap-target bg-white border border-brand-navy/20 text-brand-navy font-semibold rounded-xl py-2.5 text-sm devanagari"
                >
                  {t('ledger.cancel')}
                </button>
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
