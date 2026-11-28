import { Routes, Route, Navigate } from 'react-router-dom'
import Login from './pages/Login'
import Consent from './pages/Consent'
import Home from './pages/Home'
import Ledger from './pages/Ledger'
import EmployerDetail from './pages/EmployerDetail'
import Settings from './pages/Settings'

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/consent" element={<Consent />} />
      <Route path="/" element={<Home />} />
      <Route path="/ledger" element={<Ledger />} />
      <Route path="/ledger/:employerId" element={<EmployerDetail />} />
      <Route path="/settings" element={<Settings />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
