import { Route, Routes } from 'react-router'
import AppShell from './components/layout/AppShell'
import { NotificationProvider } from './contexts/NotificationContext'
import { SessionProvider } from './contexts/SessionContext'
import { ThemeProvider } from './contexts/ThemeContext'
import HomePage from './pages/HomePage'
import NotFoundPage from './pages/NotFoundPage'

function App() {
  return (
    <ThemeProvider>
      <NotificationProvider>
        <SessionProvider>
          <Routes>
            <Route element={<AppShell />}>
              <Route path="/" element={<HomePage />} />
              <Route path="*" element={<NotFoundPage />} />
            </Route>
          </Routes>
        </SessionProvider>
      </NotificationProvider>
    </ThemeProvider>
  )
}

export default App
