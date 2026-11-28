import { Routes, Route, Navigate } from 'react-router-dom'
import PersistentVoiceBar from './components/PersistentVoiceBar'
import { VoiceProvider } from './contexts/VoiceContext'
import Login from './pages/Login'
import Consent from './pages/Consent'
import Home from './pages/Home'
import Ledger from './pages/Ledger'
import EmployerDetail from './pages/EmployerDetail'
import Schemes from './pages/Schemes'
import Settings from './pages/Settings'

export default function App() {
  return (
    <VoiceProvider>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/consent" element={<Consent />} />
        <Route path="/" element={<Home />} />
        <Route path="/ledger" element={<Ledger />} />
        <Route path="/ledger/:employerId" element={<EmployerDetail />} />
        <Route path="/schemes" element={<Schemes />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      <PersistentVoiceBar />
    </VoiceProvider>
  )
}
