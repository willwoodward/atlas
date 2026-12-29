import { useCallback, useEffect, useRef, useState } from 'react'
import { useAuth } from '../context/AuthContext.jsx'

const API = import.meta.env.VITE_API_URL || 'http://localhost:8000'
const EVERY_MS = 1500

/**
 * The page Atlas's browser is on, as it works: the helper's after each action,
 * or the server browser's (agent/server_browser.py). When Atlas hands a page
 * over, you take it over here: tap the picture to click, type, press keys,
 * then Done tells Atlas to carry on.
 */
export default function BrowserLive({ tools = [], live, last, onDone }) {
  const { token } = useAuth()
  const [frame, setFrame] = useState(null)
  const [handed, setHanded] = useState(false)
  const [text, setText] = useState('')
  const [error, setError] = useState(null)
  const since = useRef(Date.now() / 1000 - 5)  // only pictures from this turn
  const browsing = tools.some(t => /browser|workflow/.test(typeof t === 'string' ? t : t.name || ''))
  const auth = { Authorization: `Bearer ${token}` }

  const refresh = useCallback(async () => {
    const got = await fetch(`${API}/api/browser/frame`, { headers: auth }).then(r => (r.ok ? r.json() : null)).catch(() => null)
    if (got && got.at >= since.current) setFrame(got)
  }, [token])  // eslint-disable-line react-hooks/exhaustive-deps

  // Pictures while Atlas works, or while the page is yours.
  useEffect(() => {
    if (!token || !browsing || !(live || handed)) return
    refresh()
    const id = setInterval(refresh, EVERY_MS)
    return () => clearInterval(id)
  }, [live, handed, browsing, token, refresh])

  // Is the page handed over to you? Only asked about the latest reply.
  useEffect(() => {
    if (!token || !browsing || !last) return
    let stop = false
    const check = () => fetch(`${API}/api/browser/state`, { headers: auth })
      .then(r => (r.ok ? r.json() : null)).catch(() => null)
      .then(s => { if (!stop) setHanded(!!s?.handed) })
    check()
    const id = setInterval(check, 3000)
    return () => { stop = true; clearInterval(id) }
  }, [browsing, last, token])  // eslint-disable-line react-hooks/exhaustive-deps

  const take = async (body) => {
    setError(null)
    const r = await fetch(`${API}/api/browser/take`, {
      method: 'POST', headers: { ...auth, 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    }).catch(() => null)
    if (!r || !r.ok) setError((await r?.json().catch(() => null))?.detail || "Couldn't reach the browser.")
    refresh()
  }

  const tap = e => {
    const box = e.currentTarget.getBoundingClientRect()
    take({ kind: 'click', x: (e.clientX - box.left) / box.width, y: (e.clientY - box.top) / box.height })
  }

  if (!frame) return null
  const mine = handed && last
  return (
    <figure style={{ margin: '4px 0 10px', maxWidth: mine ? 420 : 520 }}>
      <img src={`data:image/jpeg;base64,${frame.jpeg}`} alt="What Atlas sees in the browser" onClick={mine ? tap : undefined}
        style={{ width: '100%', borderRadius: 8, border: `1px solid ${mine ? 'var(--accent)' : 'var(--bd)'}`, display: 'block', cursor: mine ? 'pointer' : 'default' }} />
      <figcaption style={{ fontSize: 11.5, color: 'var(--faint)', marginTop: 4, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
        {mine ? 'Yours now: tap the page to click · ' : live ? 'Live · ' : ''}{frame.url}
      </figcaption>
      {mine && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 8 }}>
          <form onSubmit={e => { e.preventDefault(); if (text) { take({ kind: 'type', text }); setText('') } }} style={{ display: 'flex', gap: 6 }}>
            <input value={text} onChange={e => setText(e.target.value)} placeholder="Type into the field you tapped"
              autoComplete="off" style={{ flex: 1, padding: '7px 10px', borderRadius: 8, border: '1px solid var(--bd)', background: 'var(--surface)', color: 'var(--ink)', fontSize: 14 }} />
            <Btn type="submit">Type</Btn>
          </form>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            <Btn onClick={() => take({ kind: 'key', key: 'Enter' })}>Enter</Btn>
            <Btn onClick={() => take({ kind: 'key', key: 'Backspace' })}>⌫</Btn>
            <Btn onClick={() => take({ kind: 'key', key: 'Tab' })}>Tab</Btn>
            <Btn onClick={() => take({ kind: 'scroll', y: -0.6 })}>↑</Btn>
            <Btn onClick={() => take({ kind: 'scroll', y: 0.6 })}>↓</Btn>
            <Btn onClick={() => onDone?.('Done')} style={{ marginLeft: 'auto', borderColor: 'var(--accent)', color: 'var(--accent)' }}>Done</Btn>
          </div>
          {error && <div style={{ fontSize: 12, color: 'var(--accent)' }}>{error}</div>}
        </div>
      )}
    </figure>
  )
}

function Btn({ style, ...props }) {
  return <button {...props} style={{ padding: '6px 11px', borderRadius: 8, border: '1px solid var(--bd)', background: 'transparent', color: 'var(--mid)', fontSize: 13, fontFamily: 'inherit', cursor: 'pointer', ...style }} />
}
