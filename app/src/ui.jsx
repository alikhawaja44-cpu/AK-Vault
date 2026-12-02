import { createContext, useContext, useState, useCallback, useEffect } from 'react'
import { X } from 'lucide-react'

export const Ctx = createContext(null)
export const useApp = () => useContext(Ctx)

export function useToasts() {
  const [toasts, set] = useState([])
  const toast = useCallback((message, type = 'info') => {
    const id = Math.random()
    set(t => [...t, { id, message, type }])
    setTimeout(() => set(t => t.filter(x => x.id !== id)), 3500)
  }, [])
  const view = <div className="toasts" role="status" aria-live="polite">{toasts.map(t => <div key={t.id} className={`toast ${t.type}`}>{t.message}</div>)}</div>
  return [toast, view]
}

// One sheet at a time; open(<Component/>) shows it, close() hides it.
export function useSheet() {
  const [node, setNode] = useState(null)
  const close = useCallback(() => setNode(null), [])
  useEffect(() => { if (!node) return; const k = e => e.key === 'Escape' && close(); addEventListener('keydown', k); return () => removeEventListener('keydown', k) }, [node, close])
  const view = node && (
    <div className="sheet-bg" onMouseDown={e => e.target === e.currentTarget && close()}>
      <div className="sheet" role="dialog" aria-modal="true">{node}</div>
    </div>)
  return [setNode, close, view]
}

export function Head({ title, onClose }) {
  return <div className="row between" style={{ marginBottom: 6 }}><h2>{title}</h2><button type="button" className="iconbtn" aria-label="Close" onClick={onClose}><X size={18} /></button></div>
}

export const Field = ({ label, children, group }) => group ? <div className="f" role="group" aria-label={label}><span>{label}</span>{children}</div> : <label className="f"><span>{label}</span>{children}</label> // group: a grid of buttons, so tapping the caption doesn't pick one
export const Input = props => <input className="inp" {...props} />
export const Select = ({ options, ...props }) => <select className="inp" {...props}>{options.map(o => <option key={o.v} value={o.v}>{o.l}</option>)}</select>
export const Seg = ({ value, options, onChange }) => <div className="seg">{options.map(o => <button type="button" key={o.v} className={value === o.v ? 'on' : ''} onClick={() => onChange(o.v)}>{o.l}</button>)}</div>
export const Bar = ({ pct, color }) => <div className="bar"><i style={{ width: `${Math.min(100, Math.max(0, pct))}%`, background: color }} /></div>
export const Empty = ({ icon, text, action, onAction }) => <div className="card" style={{ textAlign: 'center', padding: 28 }}>
  <div style={{ fontSize: 30 }}>{icon}</div><p className="sub" style={{ margin: '6px 0 12px' }}>{text}</p>{action && <button className="btn sm" onClick={onAction}>{action}</button>}</div>

// Two-tap delete: first tap arms it, second tap deletes. No stacked dialogs.
export function DeleteBtn({ onDelete, label = 'Delete' }) {
  const [armed, setArmed] = useState(false), [busy, setBusy] = useState(false)
  return <button type="button" className="btn danger" disabled={busy} onClick={async () => { if (!armed) { setArmed(true); setTimeout(() => setArmed(false), 3000); return } setBusy(true); try { await onDelete() } finally { setBusy(false) } }}>{busy ? 'Deleting…' : armed ? 'Tap again to confirm' : label}</button>
}

// Generic small form: fields = [{k, label, type, options, required}]
export function SimpleForm({ title, fields, initial, submit = 'Save', onSubmit, onClose, onDelete }) {
  const [v, setV] = useState(initial)
  const [busy, setBusy] = useState(false)
  const { toast } = useApp()
  // Offline, Firestore only resolves once the server acks: after 4s close anyway; it syncs later.
  const run = async (fn, done) => {
    setBusy(true)
    const p = Promise.resolve().then(fn)
    p.catch(x => toast(x.message || 'Something went wrong', 'error'))
    try { if (await Promise.race([p.then(() => 1), new Promise(r => setTimeout(r, 4000))]) !== 1) toast('Saved offline · will sync', 'info'); done() } catch { } finally { setBusy(false) }
  }
  return <form onSubmit={e => { e.preventDefault(); if (!busy) run(() => onSubmit(v), onClose) }}>
    <Head title={title} onClose={onClose} />
    {fields.map(f => <Field key={f.k} label={f.label}>
      {f.options ? <Select value={v[f.k] ?? ''} options={f.options} required={f.required} onChange={e => setV({ ...v, [f.k]: e.target.value })} />
        : f.type === 'check' ? <input type="checkbox" checked={!!v[f.k]} onChange={e => setV({ ...v, [f.k]: e.target.checked })} />
          : <Input type={f.type || 'text'} inputMode={f.type === 'number' ? 'decimal' : undefined} step={f.type === 'number' ? 'any' : undefined} min={f.min} required={f.required} placeholder={f.placeholder} value={v[f.k] ?? ''} onChange={e => setV({ ...v, [f.k]: e.target.value })} />}
    </Field>)}
    <div className={onDelete ? 'grid2' : ''} style={{ marginTop: 18 }}>
      {onDelete && <DeleteBtn onDelete={() => run(onDelete, onClose)} />}
      <button className="btn full" disabled={busy}>{busy ? 'Saving…' : submit}</button>
    </div>
  </form>
}
