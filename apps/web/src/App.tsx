import { Routes, Route, Navigate } from 'react-router-dom'
import Login from './pages/Login'
import Consent from './pages/Consent'
import Home from './pages/Home'

// Phase 2+ pages (stubs for now)
const Ledger = () => <div className="p-4 devanagari">लेजर — Phase 1 में आएगा</div>
const Settings = () => <div className="p-4 devanagari">सेटिंग्स — Phase 6 में आएगा</div>

export default function App() {
  return (
    <Routes>
      <Route path="/login"   element={<Login />} />
      <Route path="/consent" element={<Consent />} />
      <Route path="/"        element={<Home />} />
      <Route path="/ledger"  element={<Ledger />} />
      <Route path="/settings" element={<Settings />} />
      <Route path="*"        element={<Navigate to="/" replace />} />
    </Routes>
  )
}
