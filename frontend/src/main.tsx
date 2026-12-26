import './index.css'
import ReactDOM from 'react-dom/client'
import App from '@app'

try {
  if (localStorage.getItem('argus.theme') === 'light') {
    document.documentElement.classList.remove('dark')
  }
} catch {
  // Keep the default when browser storage is disabled.
}

ReactDOM.createRoot(document.getElementById('root')!).render(<App />)
