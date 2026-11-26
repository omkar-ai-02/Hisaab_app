import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'

export default function Consent() {
  const { t } = useTranslation()
  const navigate = useNavigate()

  const handleAgree = () => {
    localStorage.setItem('hisaab_consent', 'true')
    navigate('/')
  }

  const points: string[] = t('consent.points', { returnObjects: true }) as string[]

  return (
    <div className="min-h-screen bg-brand-cream flex flex-col px-6 pt-16 pb-8">
      <div className="flex-1">
        <div className="text-5xl mb-6 text-center">🔒</div>
        <h2 className="text-2xl font-bold text-brand-navy text-center devanagari mb-8">
          {t('consent.title')}
        </h2>
        <ul className="space-y-4">
          {points.map((point, i) => (
            <li key={i} className="flex items-start gap-3 bg-white rounded-2xl p-4 shadow-sm">
              <span className="text-brand-green text-xl mt-0.5">✓</span>
              <span className="devanagari text-brand-navy">{point}</span>
            </li>
          ))}
        </ul>
      </div>
      <button
        onClick={handleAgree}
        className="w-full tap-target bg-brand-saffron text-white rounded-2xl font-bold text-xl devanagari shadow-lg active:scale-95 transition-transform mt-8"
      >
        {t('consent.agree_btn')}
      </button>
    </div>
  )
}
