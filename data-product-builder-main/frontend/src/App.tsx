import { Route, Routes } from 'react-router'
import { AppShell } from './components/AppShell'
import { DataProducts } from './pages/DataProducts'
import { Home } from './pages/Home'
import { KpiLibrary } from './pages/KpiLibrary'
import { Workspace } from './pages/Workspace'

export default function App() {
  return (
    <AppShell>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/requests/:requestId" element={<Workspace />} />
        <Route path="/kpi-library" element={<KpiLibrary />} />
        <Route path="/data-products" element={<DataProducts />} />
        <Route path="*" element={<Home />} />
      </Routes>
    </AppShell>
  )
}
