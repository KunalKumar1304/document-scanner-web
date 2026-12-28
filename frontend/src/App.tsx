import { Route, Routes } from 'react-router'
import AppShell from './components/layout/AppShell'
import { MultiPageProvider } from './contexts/MultiPageContext'
import { NotificationProvider } from './contexts/NotificationContext'
import { SessionProvider } from './contexts/SessionContext'
import { ThemeProvider } from './contexts/ThemeContext'
import BatchPage from './pages/BatchPage'
import HomePage from './pages/HomePage'
import NotFoundPage from './pages/NotFoundPage'

function App() {
  return (
    <ThemeProvider>
      <NotificationProvider>
        <SessionProvider>
          <MultiPageProvider>
            <Routes>
              <Route element={<AppShell />}>
                <Route path="/" element={<HomePage />} />
                <Route path="/batch" element={<BatchPage />} />
                <Route path="*" element={<NotFoundPage />} />
              </Route>
            </Routes>
          </MultiPageProvider>
        </SessionProvider>
      </NotificationProvider>
    </ThemeProvider>
  )
}

export default App
