import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useParams } from 'react-router-dom'
import {
  DuesResult,
  LedgerEntry,
  LedgerEvent,
  getDuesByEmployer,
  getEntries,
  getEntryEvents,
  softDeleteEntry,
  updateEntry,
} from '../lib/api'
import { formatInr } from '../lib/ledgerFormat'

export default function EmployerDetail() {
  const { employerId } = useParams<{ employerId: string }>()
  const location = useLocation()
  const { t } = useTranslation()

  const stateName = (location.state as { employerName?: string } | null)?.employerName
  const [employerName, setEmployerName] = useState<string>(stateName || t('ledger.title'))
  const [summary, setSummary] = useState<DuesResult | null>(null)
  const [entries, setEntries] = useState<LedgerEntry[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const [editingId, setEditingId] = useState<string | null>(null)
  const [editAmount, setEditAmount] = useState('')
  const [editDate, setEditDate] = useState('')
  const [editNotes, setEditNotes] = useState('')
  const [busyId, setBusyId] = useState<string | null>(null)

  const [eventsByEntry, setEventsByEntry] = useState<Record<string, LedgerEvent[]>>({})
  const [openEventsId, setOpenEventsId] = useState<string | null>(null)

  const load = useCallback(async () => {
    if (!employerId) return
    setLoading(true)
    setError(null)
    try {
      const [allDues, list] = await Promise.all([
        getDuesByEmployer(),
        getEntries({ employer_id: employerId, status: 'confirmed' }),
      ])
      const match = allDues.find((d) => d.employer_id === employerId) || null
      setSummary(match)
      if (match?.employer_name) setEmployerName(match.employer_name)
      setEntries(list)
    } catch (err) {
      setError(err instanceof Error ? err.message : t('ledger.load_error'))
    } finally {
      setLoading(false)
    }
  }, [employerId, t])

  useEffect(() => {
    void load()
  }, [load])

  const startEdit = (entry: LedgerEntry) => {
    setEditingId(entry.id)
    setEditAmount(String(entry.amount_earned))
    setEditDate(entry.work_date)
    setEditNotes(entry.notes || '')
  }

  const saveEdit = async (entry: LedgerEntry) => {
    setBusyId(entry.id)
    setError(null)
    try {
      const amt = Number(editAmount)
      await updateEntry(entry.id, {
        work_date: editDate,
        amount_earned: amt,
        notes: editNotes || null,
      })
      setEditingId(null)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : t('errors.generic'))
    } finally {
      setBusyId(null)
    }
  }

  const handleDelete = async (entryId: string) => {
    if (!window.confirm(t('ledger.confirm_delete'))) return
    setBusyId(entryId)
    setError(null)
    try {
      await softDeleteEntry(entryId)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : t('errors.generic'))
    } finally {
      setBusyId(null)
    }
  }

  const toggleHistory = async (entryId: string) => {
    if (openEventsId === entryId) {
      setOpenEventsId(null)
      return
    }
    setOpenEventsId(entryId)
    if (!eventsByEntry[entryId]) {
      try {
        const ev = await getEntryEvents(entryId)
        setEventsByEntry((prev) => ({ ...prev, [entryId]: ev }))
      } catch {
        setEventsByEntry((prev) => ({ ...prev, [entryId]: [] }))
      }
    }
  }

  return (
    <div className="min-h-screen bg-brand-cream px-4 py-5 pb-24">
      <div className="max-w-md mx-auto space-y-5">
        <header className="flex items-center justify-between gap-2">
          <Link
            to="/ledger"
            className="tap-target px-3 py-2 rounded-xl bg-white shadow-sm text-brand-navy font-semibold text-sm devanagari"
          >
            ← {t('ledger.back')}
          </Link>
          <h1 className="text-lg font-bold text-brand-navy devanagari truncate">{employerName}</h1>
          <div className="w-12" />
        </header>

        {summary && (
          <section className="bg-white rounded-3xl p-4 shadow-sm border border-brand-navy/10 grid grid-cols-3 gap-2 text-center">
            <div>
              <p className="text-xs text-brand-navy/60 devanagari">{t('ledger.earned')}</p>
              <p className="font-bold text-brand-navy">{formatInr(summary.total_earned)}</p>
            </div>
            <div>
              <p className="text-xs text-brand-navy/60 devanagari">{t('ledger.paid')}</p>
              <p className="font-bold text-brand-green">{formatInr(summary.total_paid)}</p>
            </div>
            <div>
              <p className="text-xs text-brand-navy/60 devanagari">{t('ledger.dues')}</p>
              <p className="font-extrabold text-brand-red">{formatInr(summary.total_pending)}</p>
            </div>
          </section>
        )}

        {error && (
          <div role="alert" className="bg-red-50 border border-brand-red/30 rounded-2xl p-4 text-center space-y-2">
            <p className="text-sm text-brand-red devanagari">{error}</p>
            <button
              type="button"
              onClick={() => void load()}
              className="tap-target px-4 py-2 bg-brand-red text-white rounded-xl text-xs font-semibold devanagari"
            >
              {t('ledger.retry')}
            </button>
          </div>
        )}

        {loading ? (
          <div className="space-y-3">
            {[1, 2].map((k) => (
              <div key={k} className="h-24 rounded-2xl bg-white/70 animate-pulse" />
            ))}
          </div>
        ) : entries.length === 0 ? (
          <div className="bg-white rounded-3xl p-8 text-center shadow-sm">
            <p className="text-brand-navy/70 devanagari">{t('ledger.no_entries')}</p>
          </div>
        ) : (
          <div className="space-y-3">
            {entries.map((entry) => {
              const isPayment = entry.entry_type === 'payment'
              const amount = entry.amount_earned
              const isEditing = editingId === entry.id
              const events = eventsByEntry[entry.id]

              return (
                <article
                  key={entry.id}
                  className="bg-white rounded-2xl p-4 shadow-sm border border-brand-navy/10 space-y-3"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <span className="inline-block text-[11px] font-semibold px-2 py-0.5 rounded-full bg-brand-cream text-brand-navy devanagari">
                        {t(`ledger.type_${entry.entry_type}`)}
                      </span>
                      <p className="text-sm font-medium text-brand-navy mt-1">{entry.work_date}</p>
                      {entry.hours != null && (
                        <p className="text-xs text-brand-navy/60 devanagari">
                          {entry.hours} {t('confirm.hours')}
                        </p>
                      )}
                      {entry.notes && (
                        <p className="text-xs text-brand-navy/70 devanagari mt-0.5">{entry.notes}</p>
                      )}
                    </div>
                    <p
                      className={`text-xl font-extrabold ${
                        isPayment ? 'text-brand-green' : 'text-brand-navy'
                      }`}
                    >
                      {isPayment ? '+' : ''}
                      {formatInr(amount)}
                    </p>
                  </div>

                  {isEditing ? (
                    <div className="bg-brand-cream/60 rounded-xl p-3 space-y-2">
                      <input
                        type="date"
                        value={editDate}
                        onChange={(e) => setEditDate(e.target.value)}
                        className="w-full rounded-lg border border-brand-navy/20 px-2.5 py-1.5 text-sm bg-white"
                      />
                      <input
                        type="number"
                        value={editAmount}
                        onChange={(e) => setEditAmount(e.target.value)}
                        className="w-full rounded-lg border border-brand-navy/20 px-2.5 py-1.5 text-sm bg-white"
                      />
                      <input
                        type="text"
                        placeholder="Notes"
                        value={editNotes}
                        onChange={(e) => setEditNotes(e.target.value)}
                        className="w-full rounded-lg border border-brand-navy/20 px-2.5 py-1.5 text-sm bg-white"
                      />
                      <div className="flex gap-2">
                        <button
                          type="button"
                          disabled={busyId === entry.id}
                          onClick={() => void saveEdit(entry)}
                          className="flex-1 tap-target bg-brand-saffron text-white font-semibold text-sm rounded-lg py-2 devanagari"
                        >
                          {t('ledger.save')}
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditingId(null)}
                          className="flex-1 tap-target bg-white border border-brand-navy/20 text-brand-navy text-sm rounded-lg py-2 devanagari"
                        >
                          {t('ledger.cancel')}
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="flex flex-wrap gap-2 pt-2 border-t border-brand-navy/10 text-xs">
                      <button
                        type="button"
                        onClick={() => startEdit(entry)}
                        className="px-3 py-1.5 rounded-lg bg-brand-cream text-brand-navy font-semibold devanagari"
                      >
                        ✏️ {t('ledger.edit')}
                      </button>
                      <button
                        type="button"
                        disabled={busyId === entry.id}
                        onClick={() => void handleDelete(entry.id)}
                        className="px-3 py-1.5 rounded-lg bg-red-50 text-brand-red font-semibold devanagari"
                      >
                        🗑️ {t('ledger.delete')}
                      </button>
                      <button
                        type="button"
                        onClick={() => void toggleHistory(entry.id)}
                        className="ml-auto px-3 py-1.5 rounded-lg bg-white border border-brand-navy/15 text-brand-navy/70 font-medium devanagari"
                      >
                        🕒 {t('ledger.history_btn')}
                      </button>
                    </div>
                  )}

                  {openEventsId === entry.id && (
                    <div className="bg-brand-cream/50 rounded-xl p-3 space-y-1.5 text-xs">
                      <p className="font-bold text-brand-navy devanagari">{t('ledger.audit_trail')}</p>
                      {!events ? (
                        <p className="text-brand-navy/50">…</p>
                      ) : events.length === 0 ? (
                        <p className="text-brand-navy/50">—</p>
                      ) : (
                        events.map((ev) => (
                          <div key={ev.id} className="flex justify-between text-brand-navy/80 gap-2">
                            <span className="font-medium">
                              {ev.event_type} ({t(`ledger.source_${ev.source}`)})
                            </span>
                            <span className="text-brand-navy/50 shrink-0">
                              {new Date(ev.created_at).toLocaleString()}
                            </span>
                          </div>
                        ))
                      )}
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
