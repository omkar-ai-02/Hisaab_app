import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import {
  EligibilityMatch,
  MinimumWageRow,
  SchemeGroup,
  evaluateSchemesEligibility,
  getMinimumWages,
  getSchemes,
} from '../lib/api'
import { formatInr } from '../lib/ledgerFormat'

const SCHEME_LABELS: Record<string, { icon: string; titleKey: string }> = {
  e_shram: { icon: '🪪', titleKey: 'schemes.name_e_shram' },
  pm_sym: { icon: '🪙', titleKey: 'schemes.name_pm_sym' },
  pmjjby: { icon: '🛡️', titleKey: 'schemes.name_pmjjby' },
  pmsby: { icon: '🚑', titleKey: 'schemes.name_pmsby' },
  ayushman_bharat: { icon: '🏥', titleKey: 'schemes.name_ayushman' },
  bocw: { icon: '🏗️', titleKey: 'schemes.name_bocw' },
  minimum_wage: { icon: '⚖️', titleKey: 'schemes.name_min_wage' },
}

const STATES = ['Maharashtra', 'Delhi', 'Uttar Pradesh', 'Karnataka', 'Gujarat']

export default function Schemes() {
  const { t, i18n } = useTranslation()
  const [groups, setGroups] = useState<SchemeGroup[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [expanded, setExpanded] = useState<string | null>('e_shram')

  // Guided "Am I eligible?" state (kept in memory unless user opts in)
  const [rememberAnswers, setRememberAnswers] = useState(false)
  const [age, setAge] = useState('')
  const [income, setIncome] = useState('')
  const [occupation, setOccupation] = useState('domestic')
  const [epfoMember, setEpfoMember] = useState<'unknown' | 'no' | 'yes'>('no')
  const [bocwDays, setBocwDays] = useState('')
  const [eligResults, setEligResults] = useState<EligibilityMatch[] | null>(null)
  const [eligBusy, setEligBusy] = useState(false)

  // State Minimum Wage lookup
  const [wageState, setWageState] = useState('Delhi')
  const [wageRows, setWageRows] = useState<MinimumWageRow[]>([])

  const loadAll = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [sList, wList] = await Promise.all([
        getSchemes(i18n.language || 'hi'),
        getMinimumWages(wageState),
      ])
      setGroups(sList)
      setWageRows(wList)
    } catch (err) {
      setError(err instanceof Error ? err.message : t('errors.generic'))
    } finally {
      setLoading(false)
    }
  }, [i18n.language, t, wageState])

  useEffect(() => {
    void loadAll()
  }, [loadAll])

  // Restore saved wizard answers only if user previously opted in
  useEffect(() => {
    if (localStorage.getItem('hisaab_save_elig') === 'true') {
      setRememberAnswers(true)
      const saved = localStorage.getItem('hisaab_elig_answers')
      if (saved) {
        try {
          const parsed = JSON.parse(saved) as Record<string, string>
          if (parsed.age) setAge(parsed.age)
          if (parsed.income) setIncome(parsed.income)
          if (parsed.occupation) setOccupation(parsed.occupation)
        } catch {
          // ignore
        }
      }
    }
  }, [])

  const runEligibility = async (e: React.FormEvent) => {
    e.preventDefault()
    setEligBusy(true)
    try {
      if (rememberAnswers) {
        localStorage.setItem('hisaab_save_elig', 'true')
        localStorage.setItem('hisaab_elig_answers', JSON.stringify({ age, income, occupation }))
      } else {
        localStorage.removeItem('hisaab_save_elig')
        localStorage.removeItem('hisaab_elig_answers')
      }
      const res = await evaluateSchemesEligibility({
        age: age.trim() ? Number(age) : null,
        monthly_income: income.trim() ? Number(income) : null,
        occupation,
        state: wageState,
        epfo_esic_nps_member: epfoMember === 'unknown' ? null : epfoMember === 'yes',
        has_bank_aadhaar: true,
        bocw_days_worked: bocwDays.trim() ? Number(bocwDays) : null,
      })
      setEligResults(res.results)
    } catch (err) {
      setError(err instanceof Error ? err.message : t('errors.generic'))
    } finally {
      setEligBusy(false)
    }
  }

  const langBucket = (i18n.language || 'hi').startsWith('mr')
    ? 'mr'
    : (i18n.language || 'hi').startsWith('hi')
      ? 'hi'
      : 'en'

  return (
    <div className="min-h-screen bg-brand-cream px-4 py-5 pb-28">
      <div className="max-w-md mx-auto space-y-5">
        <header className="flex items-center justify-between">
          <Link
            to="/"
            className="tap-target px-3 py-2 rounded-xl bg-white shadow-sm text-brand-navy font-semibold text-sm devanagari"
          >
            ← {t('ledger.back')}
          </Link>
          <h1 className="text-xl font-bold text-brand-navy devanagari">{t('schemes.title')}</h1>
          <Link
            to="/ledger"
            className="tap-target px-3 py-2 rounded-xl bg-white shadow-sm text-brand-navy text-sm"
            aria-label={t('ledger.title')}
          >
            📋
          </Link>
        </header>

        <p className="text-xs bg-white/80 border border-brand-navy/10 rounded-2xl p-3 text-brand-navy/75 devanagari">
          ℹ️ {t('schemes.disclaimer')}
        </p>

        {/* Guided "Am I eligible?" wizard */}
        <section className="bg-white rounded-3xl p-5 shadow-sm border border-brand-saffron/30 space-y-3">
          <h2 className="text-lg font-bold text-brand-navy devanagari">
            ✅ {t('schemes.elig_title')}
          </h2>
          <form onSubmit={(e) => void runEligibility(e)} className="space-y-3">
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-xs text-brand-navy/70 devanagari mb-1">
                  {t('schemes.age_label')}
                </label>
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={age}
                  onChange={(e) => setAge(e.target.value)}
                  placeholder="32"
                  className="w-full rounded-xl border border-brand-navy/20 px-3 py-2 text-sm bg-brand-cream/40"
                />
              </div>
              <div>
                <label className="block text-xs text-brand-navy/70 devanagari mb-1">
                  {t('schemes.income_label')}
                </label>
                <input
                  type="number"
                  min={0}
                  value={income}
                  onChange={(e) => setIncome(e.target.value)}
                  placeholder="12000"
                  className="w-full rounded-xl border border-brand-navy/20 px-3 py-2 text-sm bg-brand-cream/40"
                />
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-xs text-brand-navy/70 devanagari mb-1">
                  {t('schemes.work_label')}
                </label>
                <select
                  value={occupation}
                  onChange={(e) => setOccupation(e.target.value)}
                  className="w-full rounded-xl border border-brand-navy/20 px-2.5 py-2 text-sm bg-brand-cream/40 devanagari"
                >
                  <option value="domestic">{t('schemes.occ_domestic')}</option>
                  <option value="construction">{t('schemes.occ_construction')}</option>
                  <option value="street_vendor">{t('schemes.occ_vendor')}</option>
                  <option value="delivery">{t('schemes.occ_delivery')}</option>
                </select>
              </div>
              <div>
                <label className="block text-xs text-brand-navy/70 devanagari mb-1">
                  EPFO / ESIC / NPS?
                </label>
                <select
                  value={epfoMember}
                  onChange={(e) => setEpfoMember(e.target.value as 'unknown' | 'no' | 'yes')}
                  className="w-full rounded-xl border border-brand-navy/20 px-2.5 py-2 text-sm bg-brand-cream/40 devanagari"
                >
                  <option value="no">{t('schemes.no')}</option>
                  <option value="yes">{t('schemes.yes')}</option>
                  <option value="unknown">{t('schemes.not_sure')}</option>
                </select>
              </div>
            </div>

            {occupation === 'construction' && (
              <div>
                <label className="block text-xs text-brand-navy/70 devanagari mb-1">
                  {t('schemes.bocw_days_label')}
                </label>
                <input
                  type="number"
                  min={0}
                  max={366}
                  value={bocwDays}
                  onChange={(e) => setBocwDays(e.target.value)}
                  placeholder="90"
                  className="w-full rounded-xl border border-brand-navy/20 px-3 py-2 text-sm bg-brand-cream/40"
                />
              </div>
            )}

            <label className="flex items-center gap-2 text-xs text-brand-navy/70 devanagari">
              <input
                type="checkbox"
                checked={rememberAnswers}
                onChange={(e) => setRememberAnswers(e.target.checked)}
              />
              {t('schemes.remember_opt_in')}
            </label>

            <button
              type="submit"
              disabled={eligBusy}
              className="w-full tap-target bg-brand-saffron text-white font-bold rounded-2xl py-3 shadow devanagari disabled:opacity-60"
            >
              {eligBusy ? '…' : t('schemes.check_btn')}
            </button>
          </form>

          {eligResults && (
            <div className="space-y-2 pt-2 border-t border-brand-navy/10">
              {eligResults.map((r) => (
                <div
                  key={r.scheme_id}
                  className={`rounded-2xl p-3 text-xs space-y-1 border ${
                    r.status === 'likely_eligible'
                      ? 'bg-emerald-50 border-emerald-200 text-emerald-950'
                      : r.status === 'may_eligible'
                        ? 'bg-amber-50 border-amber-200 text-amber-950'
                        : 'bg-slate-50 border-slate-200 text-slate-700'
                  }`}
                >
                  <div className="flex justify-between font-bold">
                    <span className="devanagari">{r.scheme_name}</span>
                    <span>
                      {r.status === 'likely_eligible'
                        ? '✓ Eligible'
                        : r.status === 'may_eligible'
                          ? '? Check'
                          : '✕ Not eligible'}
                    </span>
                  </div>
                  <p className="devanagari">
                    {langBucket === 'mr' ? r.reason_mr : langBucket === 'hi' ? r.reason_hi : r.reason_en}
                  </p>
                  <div className="flex justify-between items-center pt-1 text-[11px] opacity-80">
                    <a
                      href={r.official_portal}
                      target="_blank"
                      rel="noreferrer"
                      className="underline font-semibold"
                    >
                      {r.official_portal.replace('https://', '')} ↗
                    </a>
                    <span>
                      {t('schemes.helpline')}: {r.helpline} • {r.last_verified}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* State Minimum Wages */}
        <section className="bg-white rounded-3xl p-5 shadow-sm space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-base font-bold text-brand-navy devanagari">
              ⚖️ {t('schemes.min_wage_title')}
            </h2>
            <select
              value={wageState}
              onChange={(e) => setWageState(e.target.value)}
              className="rounded-xl border border-brand-navy/20 px-2.5 py-1.5 text-xs font-semibold bg-brand-cream"
            >
              {STATES.map((st) => (
                <option key={st} value={st}>
                  {st}
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-2">
            {wageRows.map((row, idx) => (
              <div
                key={`${row.sector}-${idx}`}
                className="rounded-2xl bg-brand-cream/60 p-3 text-xs space-y-1"
              >
                <div className="flex justify-between items-center font-bold text-brand-navy">
                  <span>{row.sector}</span>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] ${
                      row.verified ? 'bg-emerald-100 text-emerald-900' : 'bg-amber-100 text-amber-900'
                    }`}
                  >
                    {row.verified && row.daily_rate_inr != null
                      ? `${formatInr(row.daily_rate_inr)}/day`
                      : t('schemes.unverified_badge')}
                  </span>
                </div>
                <p className="text-brand-navy/70">{row.note}</p>
                <div className="flex justify-between text-[11px] text-brand-navy/60">
                  <a href={row.source_url} target="_blank" rel="noreferrer" className="underline">
                    {row.source_url} ↗
                  </a>
                  <span>{row.effective_from || row.last_verified || ''}</span>
                </div>
              </div>
            ))}
          </div>
        </section>

        {/* Scheme Knowledge Cards */}
        {error && (
          <div role="alert" className="bg-red-50 border border-brand-red/30 rounded-2xl p-4 text-sm text-brand-red devanagari">
            {error}
          </div>
        )}

        {loading ? (
          <div className="space-y-3">
            {[1, 2, 3].map((k) => (
              <div key={k} className="h-24 rounded-2xl bg-white/70 animate-pulse" />
            ))}
          </div>
        ) : (
          <div className="space-y-3">
            {groups.map((grp) => {
              const meta = SCHEME_LABELS[grp.scheme] || { icon: '📄', titleKey: grp.scheme }
              const isOpen = expanded === grp.scheme
              const firstCard = grp.cards[0]
              return (
                <article
                  key={grp.scheme}
                  className="bg-white rounded-3xl p-4 shadow-sm border border-brand-navy/10 space-y-2"
                >
                  <button
                    type="button"
                    onClick={() => setExpanded(isOpen ? null : grp.scheme)}
                    className="w-full flex items-center justify-between gap-2 text-left tap-target"
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <span className="text-2xl">{meta.icon}</span>
                      <div className="min-w-0">
                        <h3 className="font-bold text-brand-navy devanagari truncate">
                          {t(meta.titleKey)}
                        </h3>
                        {firstCard && (
                          <p className="text-xs text-brand-navy/70 devanagari line-clamp-2">
                            {firstCard.spoken}
                          </p>
                        )}
                      </div>
                    </div>
                    <span className="text-xs text-brand-navy/50 shrink-0">
                      {isOpen ? '▲' : '▼'}
                    </span>
                  </button>

                  {isOpen && (
                    <div className="pt-2 border-t border-brand-navy/10 space-y-2.5">
                      {grp.cards.map((c) => (
                        <div key={c.id} className="bg-brand-cream/50 rounded-2xl p-3 text-xs space-y-1">
                          <div className="flex justify-between items-center">
                            <span className="uppercase font-bold text-[10px] text-brand-saffron">
                              {c.intent.replace('_', ' ')}
                            </span>
                            <span
                              className={`text-[10px] px-2 py-0.5 rounded-full ${
                                c.verified
                                  ? 'bg-emerald-100 text-emerald-900'
                                  : 'bg-amber-100 text-amber-900'
                              }`}
                            >
                              {c.verified ? `✓ ${c.last_verified}` : t('schemes.unverified_badge')}
                            </span>
                          </div>
                          <p className="text-brand-navy devanagari font-medium">{c.spoken}</p>
                          {c.long_text_en && <p className="text-brand-navy/70">{c.long_text_en}</p>}
                          <a
                            href={c.source_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-block underline text-brand-navy/80 font-semibold"
                          >
                            {c.source_url} ↗
                          </a>
                        </div>
                      ))}
                    </div>
                  )}
                </article>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}
