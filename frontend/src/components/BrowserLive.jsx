import { useEffect, useRef, useState } from 'react'
import { useAuth } from '../context/AuthContext.jsx'

const API = import.meta.env.VITE_API_URL || 'http://localhost:8000'
const EVERY_MS = 1500

/**
 * The browser helper's page, as Atlas works in it: a picture after each action
 * (backend/browser_helper.py keeps only the latest). Shown while a turn that
 * uses the browser is running, and its last picture stays afterwards.
 */
export default function BrowserLive({ tools = [], live }) {
  const { token } = useAuth()
  const [frame, setFrame] = useState(null)
  const since = useRef(Date.now() / 1000 - 5)  // only pictures from this turn
  const browsing = tools.some(t => /browser|workflow/.test(typeof t === 'string' ? t : t.name || ''))

  useEffect(() => {
    if (!live || !browsing || !token) return
    let stop = false
    const poll = async () => {
      const got = await fetch(`${API}/api/browser/frame`, { headers: { Authorization: `Bearer ${token}` } })
        .then(r => (r.ok ? r.json() : null)).catch(() => null)
      if (!stop && got && got.at >= since.current) setFrame(f => (f && f.at === got.at ? f : got))
    }
    poll()
    const id = setInterval(poll, EVERY_MS)
    return () => { stop = true; clearInterval(id) }
  }, [live, browsing, token])

  if (!frame) return null
  return (
    <figure style={{ margin: '4px 0 10px', maxWidth: 520 }}>
      <img src={`data:image/jpeg;base64,${frame.jpeg}`} alt="What Atlas sees in the browser"
        style={{ width: '100%', borderRadius: 8, border: '1px solid var(--bd)', display: 'block' }} />
      <figcaption style={{ fontSize: 11.5, color: 'var(--faint)', marginTop: 4, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
        {live ? 'Live · ' : ''}{frame.url}
      </figcaption>
    </figure>
  )
}
