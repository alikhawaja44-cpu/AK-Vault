import { useState } from 'react'
import { useApp, Field, Input, Select, SimpleForm } from './ui.jsx'
import * as db from './db.js'
import { CURRENCIES, sha256, toCSV, parseCSV, today, CSV_BOM } from './money.js'

// v11 palettes, kept so the app still feels like yours. text/sub contrast raised for readability.
export const THEMES = [
  { id: 'teal', name: 'Midnight Teal', p: '20,184,166', bg: '3,10,8', card: '13,32,24', text: '209,250,245', acc: '245,158,11' },
  { id: 'violet', name: 'Deep Violet', p: '139,92,246', bg: '5,3,14', card: '16,10,34', text: '237,233,254', acc: '251,191,36' },
  { id: 'rose', name: 'Crimson Night', p: '244,63,94', bg: '12,3,6', card: '32,8,14', text: '255,228,230', acc: '251,191,36' },
  { id: 'gold', name: 'Amber Gold', p: '245,158,11', bg: '10,7,2', card: '28,18,4', text: '255,251,235', acc: '20,184,166' },
  { id: 'blue', name: 'Ocean Blue', p: '59,130,246', bg: '2,4,14', card: '7,14,34', text: '219,234,254', acc: '245,158,11' },
  { id: 'emerald', name: 'Forest Green', p: '16,185,129', bg: '2,10,6', card: '6,26,16', text: '209,250,244', acc: '139,92,246' },
  { id: 'pink', name: 'Soft Rose', p: '236,72,153', bg: '12,2,8', card: '30,6,20', text: '253,242,248', acc: '251,191,36' },
  { id: 'slate', name: 'Carbon Dark', p: '148,163,184', bg: '5,6,8', card: '14,16,20', text: '226,232,240', acc: '245,158,11' },
]
export function applyTheme(t) {
  const r = document.documentElement.style
  for (const k of ['p', 'bg', 'card', 'text', 'acc']) r.setProperty('--' + k, t[k])
  document.querySelector('meta[name=theme-color]')?.setAttribute('content', `rgb(${t.bg})`)
  localStorage.setItem('ak_theme', t.id)
}

const download = (name, text, type) => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([text], { type })); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000) }
const pick = accept => new Promise(res => { const i = document.createElement('input'); i.type = 'file'; i.accept = accept; i.onchange = () => i.files[0]?.text().then(res); i.click() })
const b64url = buf => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')

export function Settings({ lock }) {
  const { d, toast, open, close, user, currency, setCurrency, name, setName } = useApp()
  const [theme, setTheme] = useState(localStorage.getItem('ak_theme') || 'teal')
  const [autolock, setAutolock] = useState(localStorage.getItem('ak_autolock') ?? '15')
  const [bio, setBio] = useState(!!localStorage.getItem('ak_bio_cred_id'))
  const row = (label, ctl) => <div className="item"><div className="grow">{label}</div>{ctl}</div>

  async function toggleBio() {
    if (bio) { localStorage.removeItem('ak_bio_cred_id'); setBio(false); return toast('Biometric unlock off', 'info') }
    try {
      const c = await navigator.credentials.create({ publicKey: { challenge: crypto.getRandomValues(new Uint8Array(32)), rp: { name: 'AK-Vault', id: location.hostname }, user: { id: crypto.getRandomValues(new Uint8Array(16)), name: 'ak-vault-user', displayName: 'AK Vault' },
        pubKeyCredParams: [{ alg: -7, type: 'public-key' }, { alg: -257, type: 'public-key' }], authenticatorSelection: { authenticatorAttachment: 'platform', userVerification: 'required' }, timeout: 60000 } })
      localStorage.setItem('ak_bio_cred_id', b64url(c.rawId)); setBio(true); toast('Face ID / fingerprint enabled', 'success')
    } catch { toast('This device does not support biometric unlock here', 'error') }
  }

  const changePin = () => open(<SimpleForm title="Change PIN" onClose={close} initial={{ old: '', n: '', c: '' }}
    fields={[{ k: 'old', label: 'Current PIN', type: 'password', required: true }, { k: 'n', label: 'New 4-digit PIN', type: 'password', required: true }, { k: 'c', label: 'Confirm new PIN', type: 'password', required: true }]}
    onSubmit={async v => {
      const s = d.settings[0], ok = s?.pinHash ? await sha256(v.old) === s.pinHash : v.old === (s?.pin || '1234')
      const err = !ok ? 'Current PIN is wrong' : !/^\d{4}$/.test(v.n) ? 'PIN must be 4 numbers' : v.n !== v.c ? "PINs don't match" : ''
      if (err) { toast(err, 'error'); throw new Error(err) }
      const x = { pinHash: await sha256(v.n), pin: null, updatedAt: new Date().toISOString() }
      s ? await db.update('settings', s.id, x) : await db.add('settings', x); toast('PIN updated', 'success')
    }} />)

  async function importCSV() {
    const rows = parseCSV(await pick('.csv,text/csv'))
    await db.addMany('credits', rows.filter(r => r.type === 'income').map(r => ({ source: r.name, amount: r.amount, date: r.date, accountId: '', note: r.note, tags: r.tags, isRecurring: false, frequency: 'monthly', incomeCategory: r.incomeCategory, accountName: 'Imported' })))
    await db.addMany('expenses', rows.filter(r => r.type === 'expense').map(r => ({ name: r.name, amount: r.amount, date: r.date, accountId: '', category: r.category, customCategoryName: '', note: r.note, tags: r.tags, isRecurring: false, frequency: 'monthly' })))
    toast(`${rows.length} entries imported (balances unchanged)`, 'success')
  }

  return <>
    <h1>Settings</h1>
    <h3>Profile</h3>
    <div className="card">
      <Field label="Display name"><Input value={name} onChange={e => { setName(e.target.value); localStorage.setItem('ak_profile_name', e.target.value) }} /></Field>
      <Field label="Currency"><Select value={currency.code} options={CURRENCIES.map(c => ({ v: c.code, l: `${c.symbol}  ${c.code}` }))} onChange={e => { const c = CURRENCIES.find(x => x.code === e.target.value); setCurrency(c); localStorage.setItem('ak_currency', c.code) }} /></Field>
      <p className="mut" style={{ marginTop: 10 }}>{user ? `Signed in as ${user.email}` : '⚠️ Not protected yet: anyone with the app link’s key could read this data. Follow SECURITY.md to lock it (5 min).'}</p>
    </div>
    <h3>Theme</h3>
    <div className="card"><div className="grid4">{THEMES.map(t => <button key={t.id} onClick={() => { applyTheme(t); setTheme(t.id) }} style={{ padding: 10, borderRadius: 14, border: `2px solid ${theme === t.id ? `rgb(${t.p})` : 'transparent'}`, background: `rgb(${t.card})`, fontSize: 10, fontWeight: 700, color: `rgb(${t.text})` }}>
      <div style={{ width: 22, height: 22, borderRadius: 11, margin: '0 auto 4px', background: `rgb(${t.p})` }} />{t.name.split(' ')[1] || t.name}</button>)}</div></div>
    <h3>Security</h3>
    <div className="card">
      {row('Change PIN', <button className="btn sm ghost" onClick={changePin}>Change</button>)}
      {row('Face ID / fingerprint', <button className={`chip ${bio ? 'on' : ''}`} onClick={toggleBio}>{bio ? 'On' : 'Off'}</button>)}
      {row('Auto-lock', <select className="inp" style={{ width: 120 }} value={autolock} onChange={e => { setAutolock(e.target.value); localStorage.setItem('ak_autolock', e.target.value) }}>{[['5', '5 min'], ['15', '15 min'], ['30', '30 min'], ['0', 'Off']].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>)}
      {row('Lock now', <button className="btn sm ghost" onClick={lock}>Lock</button>)}
      {user && row('Sign out of this device', <button className="btn sm danger" onClick={() => db.signOut()}>Sign out</button>)}
    </div>
    <h3>Data</h3>
    <div className="card">
      {row('Export CSV (Excel)', <button className="btn sm ghost" onClick={() => download(`ak-vault-${today()}.csv`, CSV_BOM + toCSV(d.expenses, d.credits, d.accounts), 'text/csv;charset=utf-8')}>Export</button>)}
      {row('Import CSV', <button className="btn sm ghost" onClick={() => importCSV().catch(e => toast(e.message, 'error'))}>Import</button>)}
      {row(<><div>Full backup (JSON)</div><div className="mut">Everything: accounts, goals, debts, settings…</div></>, <button className="btn sm ghost" onClick={() => download(`ak-vault-backup-${today()}.json`, db.backupAll(Object.fromEntries(db.COLLECTIONS.map(c => [c, d[c]]))), 'application/json')}>Backup</button>)}
      {row(<><div>Restore backup</div><div className="mut">Replaces everything in the vault with the backup</div></>, <button className="btn sm ghost" onClick={async () => { try { const f = await pick('.json'); if (!confirm('Replace ALL current data with this backup? Entries made after it will be removed.')) return; await db.restoreAll(f, d); toast('Backup restored', 'success') } catch (e) { toast(e.message === 'Not an AK Vault backup' ? e.message : 'Restore failed: ' + e.message, 'error') } }}>Restore</button>)}
    </div>
    <h3>WhatsApp auto-entry</h3>
    <div className="card"><p className="sub">Message your AK Vault bot number: <b>1500 petrol HBL</b>, <b>+80000 salary</b>, a payment screenshot, receipt PDF or voice note. Commands: <b>balance</b>, <b>month</b>, <b>bills</b>, <b>undo</b>. Entries from WhatsApp show a 💬 icon.</p></div>
    <h3>About</h3>
    <div className="card"><p className="sub"><b>AK Vault 12.0</b> · Personal Finance OS. New: secure sign-in, Zakat calculator, credit cards, WhatsApp debt reminders, lakh/crore amounts, split payments, smart categories, cash-flow forecast, bill calendar, spending calendar, subscription finder, transfer history, offline mode, installable app, full backup, WhatsApp auto-entry.</p></div>
  </>
}
