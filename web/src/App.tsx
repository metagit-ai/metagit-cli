import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Suspense, lazy } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import Layout from './components/Layout'
import ThemeProvider from './theme/ThemeProvider'
import AppconfigPage from './pages/AppconfigPage'
import MetagitConfigPage from './pages/MetagitConfigPage'
import AgentsPage from './pages/AgentsPage'
import ExecutionDetailPage from './pages/ExecutionDetailPage'
import ExecutionsPage from './pages/ExecutionsPage'
import WorkspacePage from './pages/WorkspacePage'
import './App.css'

const TerrainPage = lazy(() => import('./pages/TerrainPage'))

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: 1,
    },
  },
})

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>
        <BrowserRouter>
          <Routes>
            <Route element={<Layout />}>
              <Route index element={<Navigate to="/workspace" replace />} />
              <Route path="/workspace" element={<WorkspacePage />} />
              <Route path="/terrain" element={
                <Suspense fallback={<p style={{ padding: '1.5rem' }}>Loading Repository Terrain…</p>}>
                  <TerrainPage />
                </Suspense>
              } />
              <Route path="/executions" element={<ExecutionsPage />} />
              <Route path="/executions/:executionId" element={<ExecutionDetailPage />} />
              <Route path="/agents" element={<AgentsPage />} />
              <Route path="/config/metagit" element={<MetagitConfigPage />} />
              <Route path="/config/appconfig" element={<AppconfigPage />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </ThemeProvider>
    </QueryClientProvider>
  )
}
