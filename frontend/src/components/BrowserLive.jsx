import { useCallback, useEffect, useRef, useState } from 'react'
import { useAuth } from '../context/AuthContext.jsx'

const API = import.meta.env.VITE_API_URL || 'http://localhost:8000'
const EVERY_MS = 1500

/**
 * The page Atlas's browser is on, as it works: the helper's after each action,
 * or the server browser's (agent/server_browser.py). When Atlas hands a page
 * over, you take it over here: tap the picture to click, type, press keys,
 * then Done gives the page back and tells Atlas to carry on.
 */
export default function BrowserLive({ tools = [], live, last, onDone }) {
  const { token } = useAuth()
  const [frame, setFrame] = useState(null)
  const [handed, setHanded] = useState(false)
  const [server, setServer] = useState(false)  // the server browser (else the laptop helper)
  const [text, setText] = useState('')
  const [error, setError] = useState(null)
  const [taking, setTaking] = useState(false)  // taking over takes a few seconds (a fresh Chromium)
  const since = useRef(Date.now() / 1000 - 5)  // only pictures from this turn
  const browsing = tools.some(t => /browser|workflow/.test(typeof t === 'string' ? t : t.name || ''))
  const auth = { Authorization: `Bearer ${token}` }

  const refresh = useCallback(async () => {
    const got = await fetch(`${API}/api/browser/frame`, { headers: auth }).then(r => (r.ok ? r.json() : null)).catch(() => null)
    if (got && got.at >= since.current) setFrame(got)
  }, [token])  // eslint-disable-line react-hooks/exhaustive-deps

  // Pictures: the helper's while Atlas works, or the page while it's yours.
  useEffect(() => {
    if (!token || !browsing || !((live && !server) || (handed && last))) return
    refresh()
    const id = setInterval(refresh, EVERY_MS)
    return () => clearInterval(id)
  }, [live, handed, server, last, browsing, token, refresh])

  // Is the page handed over to you? Only asked about the latest reply.
  useEffect(() => {
    if (!token || !browsing || !last) return
    let stop = false
    const check = () => fetch(`${API}/api/browser/state`, { headers: auth })
      .then(r => (r.ok ? r.json() : null)).catch(() => null)
      .then(s => { if (!stop) { setHanded(!!s?.handed); if (s) setServer(true) } })  // once Atlas's own, always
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
    return !!r?.ok
  }

  // Done: the page goes back to Atlas (the replay again), and Atlas carries on.
  const done = async () => {
    if (server) await take({ kind: 'return' })
    setHanded(false)
    onDone?.('Done')
  }

  const tap = e => {
    const box = e.currentTarget.getBoundingClientRect()
    take({ kind: 'click', x: (e.clientX - box.left) / box.width, y: (e.clientY - box.top) / box.height })
  }

  const mine = handed && last
  // Watching Atlas work: the server browser's recording, replayed live. Taking over: pictures.
  // Atlas's browser, live. Once it has stopped, the page is yours to take if you want it.
  if (!mine && browsing && server) return (
    <>
      <Replay token={token} live={live} />
      {last && !live && (
        <Btn disabled={taking} onClick={async () => { setTaking(true); if (await take({ kind: 'handoff' })) setHanded(true); setTaking(false) }}
          style={{ marginBottom: 10 }}>{taking ? 'Opening the page for you…' : 'Take over the page'}</Btn>
      )}
      {error && <div style={{ fontSize: 12, color: 'var(--accent)' }}>{error}</div>}
    </>
  )
  if (!frame) return null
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
            <Btn onClick={done} style={{ marginLeft: 'auto', borderColor: 'var(--accent)', color: 'var(--accent)' }}>Done</Btn>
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

/**
 * The server browser's recording (rrweb), replayed live: the page as it is
 * now, rebuilt here with the site's own styles. Works in Lightpanda too,
 * which can't take pictures.
 */
function Replay({ token, live }) {
  const box = useRef(null)
  const screen = useRef(null)
  const [shown, setShown] = useState(false)

  useEffect(() => {
    if (!token) return
    let stop = false, from = -1, replayer = null, first = 0, latest = 0, timer = null
    const auth = { Authorization: `Bearer ${token}` }
    const fit = () => {
      const frame = screen.current?.querySelector('iframe')
      if (!frame || !box.current) return
      const w = +frame.width || 1280, h = +frame.height || 800
      const k = Math.min(1, box.current.clientWidth / w)
      screen.current.style.transform = `scale(${k})`
      box.current.style.height = `${Math.min(h * k, 520)}px`
    }
    const tick = async () => {
      const got = await fetch(`${API}/api/browser/events?from=${from}`, { headers: auth })
        .then(r => (r.ok ? r.json() : null)).catch(() => null)
      if (stop || !got) return
      if (from >= 0 && got.next < from) { from = -1; replayer?.destroy(); replayer = null; return }  // a new browser
      // Until there's a page to show, keep asking for the latest one (not the whole recording).
      if (!replayer && !(got.events || []).some(e => e.type === 4)) return
      from = got.next
      const events = got.events || []
      const start = replayer ? 0 : events.findIndex(e => e.type === 4)
      if (start < 0 || !events.length) return
      if (!replayer) {
        await player(auth)
        if (stop || !window.rrwebReplay) return
        first = events[start].timestamp
        replayer = new window.rrwebReplay.Replayer(events.slice(start), { root: screen.current, mouseTail: false, showWarning: false })
        setShown(true)
      } else {
        events.forEach(e => replayer.addEvent(e))
      }
      latest = Math.max(latest, events[events.length - 1].timestamp)
      replayer.pause(latest - first)  // the newest moment, not a replay at speed
      fit()
    }
    // A bad batch (or a slow browser) mustn't stop the watching: log it and carry on.
    const loop = async () => {
      try { await tick() } catch (e) { console.warn('replay', e) }
      if (!stop && live) timer = setTimeout(loop, 1000)
    }
    loop()
    return () => { stop = true; clearTimeout(timer) }
  }, [token, live])

  return (
    <figure style={{ margin: '4px 0 10px', maxWidth: 520, display: shown ? 'block' : 'none' }}>
      <div ref={box} style={{ position: 'relative', overflow: 'hidden', borderRadius: 8, border: '1px solid var(--bd)', background: '#fff' }}>
        <div ref={screen} style={{ transformOrigin: '0 0', position: 'absolute', top: 0, left: 0, pointerEvents: 'none' }} />
      </div>
      <figcaption style={{ fontSize: 11.5, color: 'var(--faint)', marginTop: 4 }}>{live ? 'Live · ' : ''}Atlas's browser</figcaption>
    </figure>
  )
}

let loading = null
/** rrweb's Replayer, loaded once (through the API, which needs your login). */
function player(auth) {
  loading ??= Promise.all(['replay.js', 'replay.css'].map(name =>
    fetch(`${API}/api/browser/player/${name}`, { headers: auth }).then(r => (r.ok ? r.text() : Promise.reject(r)))))
    .then(([js, css]) => new Promise(done => {
      const style = document.createElement('style')
      style.textContent = css
      document.head.appendChild(style)
      const script = document.createElement('script')
      script.src = URL.createObjectURL(new Blob([js], { type: 'text/javascript' }))
      script.onload = done
      document.head.appendChild(script)
    }))
    .catch(() => { loading = null })
  return loading
}
