import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import hi from '../i18n/hi.json'
import mr from '../i18n/mr.json'
import en from '../i18n/en.json'

i18n
  .use(initReactI18next)
  .init({
    resources: {
      hi: { translation: hi },
      mr: { translation: mr },
      en: { translation: en },
    },
    lng: localStorage.getItem('hisaab_lang') || 'hi',
    fallbackLng: 'hi',
    interpolation: { escapeValue: false },
  })

export default i18n
