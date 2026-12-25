import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '../index.css'
import { firstLang, phonePage, showLang } from '@/i18n'
import DriverApp from './DriverApp'

phonePage()
showLang(firstLang())

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <DriverApp />
  </StrictMode>,
)
