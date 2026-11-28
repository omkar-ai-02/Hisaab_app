import { useCallback, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { DuesResult, getDuesByEmployer } from '../lib/api'
import { formatInr } from '../lib/ledgerFormat'

type PeriodMode = 'month' | 'all'

function startOfCurrentMonthIst(): string {
  const now = new Date()
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  return `${y}-${m}-01`
}

export default function Ledger() {
  const { t } = useTranslation()
  const [period, setPeriod] = useState<PeriodMode>('all')
  const [dues, setDues] = useState<DuesResult[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const since = period === 'month' ? startOfCurrentMonthIst() : undefined
      const rows = await getDuesByEmployer(since)
      setDues(rows)
    } catch (err) {
      setError(err instanceof Error ? err.message : t('ledger.load_error'))
    } finally {
      setLoading(false)
    }
  }, [period, t])

  useEffect(() => {
    void load()
  }, [load])

  const totals = useMemo(() => {
    return dues.reduce(
      (acc, d) => {
        acc.earned += Number(d.total_earned || 0)
        acc.paid += Number(d.total_paid || 0)
        acc.pending += Number(d.total_pending || 0)
        return acc
      },
      { earned: 0, paid: 0, pending: 0 },
    )
  }, [dues])

  return (
    <div className="min-h-screen bg-brand-cream px-4 py-5 pb-24">
      <div className="max-w-md mx-auto space-y-5">
        {/* Header */}
        <header className="flex items-center justify-between">
          <Link
            to="/"
            className="tap-target px-3 py-2 rounded-xl bg-white shadow-sm text-brand-navy font-semibold text-sm devanagari"
          >
            ← {t('ledger.back')}
          </Link>
          <h1 className="text-xl font-bold text-brand-navy devanagari">{t('ledger.title')}</h1>
          <Link
            to="/settings"
            className="tap-target px-3 py-2 rounded-xl bg-white shadow-sm text-brand-navy text-sm"
            aria-label={t('settings.title')}
          >
            ⚙️
          </Link>
        </header>

        {/* Period toggle */}
        <div className="grid grid-cols-2 gap-2 bg-white/70 p-1 rounded-2xl shadow-sm">
          <button
            type="button"
            onClick={() => setPeriod('all')}
            className={`tap-target rounded-xl py-2 text-sm font-semibold devanagari transition-colors ${
              period === 'all' ? 'bg-brand-navy text-white' : 'text-brand-navy/70'
            }`}
          >
            {t('ledger.all_time')}
          </button>
          <button
            type="button"
            onClick={() => setPeriod('month')}
            className={`tap-target rounded-xl py-2 text-sm font-semibold devanagari transition-colors ${
              period === 'month' ? 'bg-brand-navy text-white' : 'text-brand-navy/70'
            }`}
          >
            {t('ledger.this_month')}
          </button>
        </div>

        {/* Summary Banner */}
        <section className="bg-brand-navy text-white rounded-3xl p-5 shadow-lg space-y-3">
          <p className="text-xs uppercase tracking-wider text-white/70 devanagari">
            {period === 'month' ? t('ledger.this_month') : t('ledger.all_time')} —{' '}
            {t('ledger.monthly_summary')}
          </p>
          <div className="flex items-baseline justify-between">
            <span className="text-sm text-white/80 devanagari">{t('ledger.total_dues')}</span>
            <span className="text-3xl font-extrabold">{formatInr(totals.pending)}</span>
          </div>
          <div className="grid grid-cols-2 gap-3 pt-2 border-t border-white/15 text-sm">
            <div>
              <p className="text-xs text-white/70 devanagari">{t('ledger.earned')}</p>
              <p className="font-bold">{formatInr(totals.earned)}</p>
            </div>
            <div className="text-right">
              <p className="text-xs text-white/70 devanagari">{t('ledger.paid')}</p>
              <p className="font-bold text-emerald-300">{formatInr(totals.paid)}</p>
            </div>
          </div>
        </section>

        {/* Loading / Error / Empty / Cards */}
        {loading ? (
          <div className="space-y-3">
            {[1, 2, 3].map((k) => (
              <div key={k} className="h-24 rounded-2xl bg-white/70 animate-pulse" />
            ))}
          </div>
        ) : error ? (
          <div role="alert" className="bg-red-50 border border-brand-red/30 rounded-2xl p-5 text-center space-y-3">
            <p className="text-sm text-brand-red devanagari font-medium">{error}</p>
            <button
              type="button"
              onClick={() => void load()}
              className="tap-target px-5 py-2.5 bg-brand-red text-white rounded-xl text-sm font-semibold devanagari"
            >
              {t('ledger.retry')}
            </button>
          </div>
        ) : dues.length === 0 ? (
          <div className="bg-white rounded-3xl p-8 text-center shadow-sm space-y-3">
            <p className="text-4xl">📒</p>
            <p className="text-brand-navy font-medium devanagari">{t('ledger.no_entries')}</p>
            <Link
              to="/"
              className="inline-block tap-target px-5 py-2.5 bg-brand-saffron text-white rounded-xl text-sm font-bold devanagari"
            >
              🎙️ {t('home.mic_btn_start')}
            </Link>
          </div>
        ) : (
          <div className="space-y-3">
            {dues.map((row) => (
              <Link
                key={row.employer_id}
                to={`/ledger/${row.employer_id}`}
                state={{ employerName: row.employer_name }}
                className="block bg-white rounded-2xl p-4 shadow-sm border border-brand-navy/10 active:scale-[0.99] transition-transform"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h2 className="text-lg font-bold text-brand-navy devanagari">
                      {row.employer_name}
                    </h2>
                    <p className="text-xs text-brand-navy/60 devanagari">
                      {row.entry_count} {t('ledger.entries_count')}
                      {row.oldest_unpaid_date ? ` • ${t('ledger.oldest_unpaid')}: ${row.oldest_unpaid_date}` : ''}
                    </p>
                  </div>
                  <div className="text-right">
                    <p className="text-xs text-brand-navy/60 devanagari">{t('ledger.dues')}</p>
                    <p
                      className={`text-xl font-extrabold ${
                        Number(row.total_pending) > 0 ? 'text-brand-red' : 'text-brand-green'
                      }`}
                    >
                      {formatInr(row.total_pending)}
                    </p>
                  </div>
                </div>
                <div className="flex justify-between text-xs text-brand-navy/70 pt-3 mt-3 border-t border-brand-navy/10">
                  <span className="devanagari">
                    {t('ledger.earned')}: {formatInr(row.total_earned)}
                  </span>
                  <span className="devanagari">
                    {t('ledger.paid')}: {formatInr(row.total_paid)}
                  </span>
                </div>
              </Link>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
