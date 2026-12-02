import { createRoot } from 'react-dom/client'
import App from './App.jsx'
import './styles.css'

createRoot(document.getElementById('root')).render(<App />)
if ('serviceWorker' in navigator && location.protocol === 'https:') navigator.serviceWorker.register('./sw.js').then(reg => {
  document.addEventListener('visibilitychange', () => document.visibilityState === 'visible' && reg.update().catch(() => {})) // installed iPhone app: check for a new version on every return
  const keep = [...document.querySelectorAll('script[src],link[href]')].map(x => (x.src || x.href).split('/').pop())
  navigator.serviceWorker.ready.then(r => r.active?.postMessage({ keep }))
})
let reloaded = false
navigator.serviceWorker?.addEventListener('controllerchange', () => { if (!reloaded && document.visibilityState === 'hidden') { reloaded = true; location.reload() } }) // update silently while in the background
