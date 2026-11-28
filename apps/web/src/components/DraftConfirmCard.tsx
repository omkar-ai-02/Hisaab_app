import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { DraftData, formatInr } from '../lib/ledgerFormat'

interface DraftConfirmCardProps {
  draft: DraftData
  busy: boolean
  error: string | null
  onConfirm: () => Promise<void>
  onCancel: () => Promise<void>
  onEditSave: (patch: {
    work_date?: string
    hours?: number | null
    days?: number | null
    amount?: number
  }) => Promise<void>
}

export default function DraftConfirmCard({
  draft,
  busy,
  error,
  onConfirm,
  onCancel,
  onEditSave,
}: DraftConfirmCardProps) {
  const { t } = useTranslation()
  const [editing, setEditing] = useState(false)
  const [editDate, setEditDate] = useState(draft.work_date)
  const [editAmount, setEditAmount] = useState(String(draft.amount ?? '0'))
  const [editHours, setEditHours] = useState(draft.hours != null ? String(draft.hours) : '')

  const entryLabelKey = `ledger.type_${draft.entry_type}`
  const isPayment = draft.entry_type === 'payment'

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    const numAmt = Number(editAmount)
    const numHrs = editHours.trim() === '' ? null : Number(editHours)
    await onEditSave({
      work_date: editDate,
      hours: Number.isFinite(numHrs) ? numHrs : null,
      amount: Number.isFinite(numAmt) ? numAmt : undefined,
    })
    setEditing(false)
  }

  return (
    <section
      aria-label={t('confirm.title')}
      className="w-full max-w-md bg-white rounded-3xl shadow-xl border-2 border-brand-saffron/40 p-5 space-y-4"
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <span className="inline-block text-xs font-semibold uppercase tracking-wide px-2.5 py-0.5 rounded-full bg-brand-saffron/15 text-brand-saffron devanagari">
            {t(entryLabelKey)}
          </span>
          <h2 className="text-xl font-bold text-brand-navy devanagari mt-1">
            {t('confirm.title')}
          </h2>
        </div>
        {draft.is_new_employer && (
          <span className="text-xs font-medium px-2.5 py-1 rounded-lg bg-amber-100 text-amber-900 devanagari">
            {t('confirm.new_employer_badge')}
          </span>
        )}
      </div>

      {draft.duplicate_warning && (
        <div className="text-xs bg-amber-50 border border-amber-300 text-amber-900 rounded-xl px-3 py-2 devanagari">
          {t('confirm.duplicate_warn')}
        </div>
      )}

      {draft.date_flag === 'older_than_60_days' && (
        <div className="text-xs bg-amber-50 border border-amber-300 text-amber-900 rounded-xl px-3 py-2 devanagari">
          {t('confirm.date_warn_old')}
        </div>
      )}

      {draft.date_flag === 'future' && (
        <div className="text-xs bg-amber-50 border border-amber-300 text-amber-900 rounded-xl px-3 py-2 devanagari">
          {t('confirm.date_warn_future')}
        </div>
      )}

      {!editing ? (
        <div className="space-y-2.5 text-sm bg-brand-cream/60 rounded-2xl p-4">
          <div className="flex justify-between items-center">
            <span className="text-brand-navy/60 devanagari">{t('confirm.employer')}</span>
            <span className="font-bold text-brand-navy devanagari text-base">
              {draft.employer_name}
            </span>
          </div>
          <div className="flex justify-between items-center">
            <span className="text-brand-navy/60 devanagari">{t('confirm.date')}</span>
            <span className="font-medium text-brand-navy">{draft.work_date}</span>
          </div>
          {draft.hours != null && (
            <div className="flex justify-between items-center">
              <span className="text-brand-navy/60 devanagari">{t('confirm.hours')}</span>
              <span className="font-medium text-brand-navy">{draft.hours}</span>
            </div>
          )}
          {draft.days != null && (
            <div className="flex justify-between items-center">
              <span className="text-brand-navy/60 devanagari">{t('confirm.days')}</span>
              <span className="font-medium text-brand-navy">{draft.days}</span>
            </div>
          )}
          <div className="flex justify-between items-center pt-1 border-t border-brand-navy/10">
            <span className="text-brand-navy/60 devanagari">
              {isPayment ? t('confirm.paid') : t('confirm.earned')}
            </span>
            <span className="text-xl font-extrabold text-brand-navy">
              {formatInr(draft.amount)}
            </span>
          </div>
          <div className="flex justify-between items-center">
            <span className="text-brand-navy/60 devanagari">{t('confirm.pending')}</span>
            <span className="text-base font-bold text-brand-green">
              {formatInr(draft.pending_after)}
            </span>
          </div>
        </div>
      ) : (
        <form onSubmit={(e) => void handleSave(e)} className="space-y-3 bg-brand-cream/60 rounded-2xl p-4">
          <div>
            <label className="block text-xs text-brand-navy/70 devanagari mb-1">
              {t('confirm.date')}
            </label>
            <input
              type="date"
              value={editDate}
              onChange={(e) => setEditDate(e.target.value)}
              className="w-full rounded-xl border border-brand-navy/20 px-3 py-2 text-sm bg-white"
            />
          </div>
          <div>
            <label className="block text-xs text-brand-navy/70 devanagari mb-1">
              {isPayment ? t('confirm.paid') : t('confirm.earned')} (₹)
            </label>
            <input
              type="number"
              step="1"
              value={editAmount}
              onChange={(e) => setEditAmount(e.target.value)}
              className="w-full rounded-xl border border-brand-navy/20 px-3 py-2 text-sm bg-white"
            />
          </div>
          {draft.entry_type === 'work' && (
            <div>
              <label className="block text-xs text-brand-navy/70 devanagari mb-1">
                {t('confirm.hours')}
              </label>
              <input
                type="number"
                step="0.5"
                min="0"
                max="24"
                value={editHours}
                onChange={(e) => setEditHours(e.target.value)}
                className="w-full rounded-xl border border-brand-navy/20 px-3 py-2 text-sm bg-white"
              />
            </div>
          )}
          <div className="flex gap-2 pt-1">
            <button
              type="submit"
              disabled={busy}
              className="flex-1 tap-target bg-brand-saffron text-white font-bold rounded-xl py-2.5 devanagari disabled:opacity-60"
            >
              {t('confirm.save_btn')}
            </button>
            <button
              type="button"
              onClick={() => setEditing(false)}
              className="flex-1 tap-target bg-white border border-brand-navy/20 text-brand-navy font-semibold rounded-xl py-2.5 devanagari"
            >
              {t('ledger.cancel')}
            </button>
          </div>
        </form>
      )}

      {error && (
        <p role="alert" className="text-xs text-brand-red devanagari font-medium text-center">
          {error}
        </p>
      )}

      {!editing && (
        <div className="grid grid-cols-3 gap-2 pt-1">
          <button
            type="button"
            disabled={busy}
            onClick={() => void onConfirm()}
            className="col-span-3 tap-target bg-brand-green text-white font-bold text-base rounded-2xl py-3.5 shadow-md active:scale-95 transition-transform disabled:opacity-60 devanagari"
          >
            ✓ {t('confirm.yes_btn')}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setEditDate(draft.work_date)
              setEditAmount(String(draft.amount ?? '0'))
              setEditHours(draft.hours != null ? String(draft.hours) : '')
              setEditing(true)
            }}
            className="col-span-2 tap-target bg-brand-cream border border-brand-navy/20 text-brand-navy font-semibold text-sm rounded-xl py-2.5 active:scale-95 transition-transform disabled:opacity-60 devanagari"
          >
            ✏️ {t('confirm.edit_btn')}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void onCancel()}
            className="col-span-1 tap-target bg-red-50 border border-brand-red/30 text-brand-red font-semibold text-sm rounded-xl py-2.5 active:scale-95 transition-transform disabled:opacity-60 devanagari"
          >
            {t('confirm.cancel_btn')}
          </button>
        </div>
      )}
    </section>
  )
}
