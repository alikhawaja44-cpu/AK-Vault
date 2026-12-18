import { useEffect, useMemo, useRef, useState, useCallback } from 'react'
import { Home as HomeI, List, BarChart3, Target, HandCoins, Plus, Bell, Eye, EyeOff, Settings as Gear, Delete, Fingerprint } from 'lucide-react'
import { Ctx, useApp as useCtx, useToasts, useSheet, Head, Field, Input } from './ui.jsx'
import { Home, History, Insights, Plan, Wealth } from './views.jsx'
import { Settings, THEMES, applyTheme } from './settings.jsx'
import { TxForm, SplitForm, TransferForm } from './forms.jsx'
import * as db from './db.js'
import { sha256, sum, month, today, cat, CURRENCIES, ymd, dateOf, num, CRYPTO, perUnit } from './money.js'

// PKR/INR use lakh grouping (1,82,500); others the usual 182,500.
const fmtNum = (n, code) => Math.abs(Math.round(Number(n || 0) * 100) / 100).toLocaleString(code === 'PKR' || code === 'INR' ? 'en-IN' : 'en-US', { maximumFractionDigits: 2, minimumFractionDigits: Math.round(Number(n || 0) * 100) % 100 ? 2 : 0 }) // 1,250.50 not 1,250.5

export default function App() {
  const [user, setUser] = useState(undefined)
  useEffect(() => db.onAuthStateChanged(db.auth, setUser), [])
  useEffect(() => applyTheme(THEMES.find(t => t.id === localStorage.getItem('ak_theme')) || THEMES[0]), [])
  if (user === undefined) return <div className="lock"><div className="skel" style={{ width: 120, height: 120, borderRadius: 30 }} /></div>
  return <Vault user={user} /> // PIN is the front door; sign-in only appears once the database is locked (SECURITY.md)
}

function Login() {
  const [v, setV] = useState({ email: '', password: '' }), [err, setErr] = useState(''), [busy, setBusy] = useState(false)
  return <form className="lock" onSubmit={async e => {
    e.preventDefault(); setBusy(true); setErr('')
    try { await db.signInWithEmailAndPassword(db.auth, v.email.trim(), v.password) } catch (x) { setErr(x.code === 'auth/invalid-credential' ? 'Wrong email or password.' : x.code === 'auth/operation-not-allowed' ? 'Enable Email/Password sign-in in Firebase first.' : x.message) } finally { setBusy(false) }
  }}>
    <div style={{ fontSize: 44 }}>🏦</div><h1>AK Vault</h1><p className="sub">Your vault is locked to your account. Sign in once on this device.</p>
    <div style={{ width: '100%', maxWidth: 340 }}>
      <Field label="Email"><Input type="email" autoComplete="username" required value={v.email} onChange={e => setV({ ...v, email: e.target.value })} /></Field>
      <Field label="Password"><Input type="password" autoComplete="current-password" required value={v.password} onChange={e => setV({ ...v, password: e.target.value })} /></Field>
      {err && <p className="out" style={{ marginTop: 10, fontSize: 13 }}>{err}</p>}
      <button className="btn full" style={{ marginTop: 16 }} disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
      <button type="button" className="btn ghost full sm" style={{ marginTop: 8 }} onClick={async () => { if (!v.email) return setErr('Type your email first.'); await db.sendPasswordResetEmail(db.auth, v.email.trim()); setErr('Reset link sent to your email.') }}>Forgot password</button>
    </div>
  </form>
}

function useData(on, locked) {
  const r = {}
  for (const c of db.COLLECTIONS) r[c] = db.useCollection(c, c === 'settings' || !locked ? on : null) // fixed list, so hook order is stable; only the PIN loads before unlock
  return r
}

function Vault({ user }) {
  const locked = false // email sign-in is the lock (one password, no PIN)
  const raw = useData(user?.uid || 'open', locked) // resubscribe after signing in
  const [toast, toasts] = useToasts()
  const [open, close, sheet] = useSheet()
  const [tab, setTab] = useState('home'), [histTab, setHistTab] = useState('all'), [wealthTab, setWealthTab] = useState('debts')
  const [hide, setHide] = useState(() => localStorage.getItem('ak_hide') === '1')
  const [currency, setCurrency] = useState(() => CURRENCIES.find(c => c.code === localStorage.getItem('ak_currency')) || CURRENCIES[0])
  const [name, setName] = useState(() => localStorage.getItem('ak_profile_name') || 'AK')
  const ready = raw.accounts.ready && raw.settings.ready
  const denied = Object.values(raw).find(x => x.error)?.error

  const docs = db.COLLECTIONS.map(c => raw[c].docs)
  const base = currency.code
  const rates = db.useRates(base, [...raw.accounts.docs.map(a => a.currency), ...raw.investments.docs.map(i => i.symbol)].map(c => CRYPTO[String(c || '').toUpperCase()]).filter(Boolean))
  const d = useMemo(() => {
    const x = Object.fromEntries(db.COLLECTIONS.map((c, i) => [c, docs[i]]))
    // Foreign-currency accounts keep their own units in Firestore; everything shown/summed is converted to the base currency.
    const per = c => perUnit(c, base, rates) ?? 1, accCur = Object.fromEntries(x.accounts.map(a => [a.id, a.currency || base]))
    x.accounts = x.accounts.map(a => ({ ...a, value: num(a.balance) * per(a.currency) }))
    for (const c of ['expenses', 'credits']) x[c] = x[c].map(t => {
      t = t.date ? t : { ...t, date: dateOf(t) }
      const cur = accCur[t.accountId]
      return cur && cur !== base ? { ...t, amount: num(t.amount) * per(cur), _orig: t, cur } : t // _orig: forms edit the real units
    })
    x.transfers = x.transfers.map(t => accCur[t.from] && accCur[t.from] !== base ? { ...t, amount: num(t.amount) * per(accCur[t.from]), _orig: t, cur: accCur[t.from] } : t)
    x.investments = x.investments.map(i => i.symbol && num(i.qty) && perUnit(i.symbol, base, rates) ? { ...i, value: num(i.qty) * perUnit(i.symbol, base, rates), live: true } : i)
    const liquid = sum(x.accounts, a => a.value), invest = sum(x.investments, i => i.value)
    const owed = sum(x.debts.filter(t => t.type === 'owes_me' && !t.settled)), owe = sum(x.debts.filter(t => t.type === 'i_owe' && !t.settled))
    const goalCash = sum(x.goals.filter(g => g.deductFromAccount), g => g.saved) // money moved into goals is still yours
    return { ...x, liquid, rates, base, netWorth: liquid + invest + owed - owe + goalCash }
  }, [...docs, rates, base]) // eslint-disable-line
  db.setKnownAccounts(d.accounts.map(a => a.id))
  const fmt = useCallback(n => hide ? '••••' : `${num(n) < 0 ? '−' : ''}${currency.symbol} ${fmtNum(n, currency.code)}`, [hide, currency])

  // Overdue recurring rules + daily net-worth snapshot, once per session after unlock.
  const ran = useRef(false)
  const due = d.recurring.filter(r => !r.paused && r.nextDate && r.nextDate <= today()).map(r => r.id + r.nextDate).join()
  useEffect(() => { // books due rules on unlock and right after a rule is saved; the transaction prevents double-booking
    if (locked || !ready || !raw.recurring.ready || !due) return
    db.runRecurring(d.recurring, d.accounts).then(n => n && toast(`🔁 ${n} recurring entr${n > 1 ? 'ies' : 'y'} booked`, 'success')).catch(e => console.error('recurring', e))
  }, [locked, ready, raw.recurring.ready, due]) // eslint-disable-line
  useEffect(() => {
    if (locked || !ready || !raw.nwhistory.ready || ran.current) return
    ran.current = true
    if (d.accounts.length) db.snapshotNetWorth(d.netWorth, d.nwhistory).catch(() => {})
    d.accounts.filter(a => typeof a.balance !== 'number').forEach(a => db.setBalance(a.id, a.balance)) // increment() would wipe a string balance
    d.goals.filter(g => typeof g.saved !== 'number').forEach(g => db.update('goals', g.id, { saved: num(g.saved) }))
  }, [locked, ready, raw.nwhistory.ready]) // eslint-disable-line


  const alerts = useMemo(() => {
    const m = month(today()), soon = ymd(new Date(Date.now() + 3 * 864e5)), out = []
    for (const b of d.budgets) { const used = sum(d.expenses.filter(e => month(e.date) === m && e.category === b.category)); if (used >= b.limit * .8) out.push(['🎯', `${cat(b.category).name}: ${Math.round(used / b.limit * 100)}% of budget used`]) }
    for (const x of d.debts) if (!x.settled && x.dueDate && x.dueDate <= soon) out.push(['⏰', `${x.type === 'i_owe' ? 'Pay' : 'Collect from'} ${x.person}: ${fmt(x.amount)} ${x.dueDate < today() ? '(overdue)' : `due ${x.dueDate}`}`])
    for (const r of d.recurring) if (!r.paused && r.nextDate <= soon) out.push(['📅', `${r.name} ${fmt(r.amount)} on ${r.nextDate}`])
    for (const a of d.accounts) if (a.balance < 0 && a.type !== 'credit') out.push(['⚠️', `${a.name} is negative: ${fmt(a.value)}`])
    for (const g of d.goals) if (g.deadline && g.deadline < today() && g.saved < g.target) out.push(['🏁', `Goal “${g.name}” passed its deadline`])
    return out
  }, [d, fmt])

  const go = (t, h) => { setTab(t); if (h) t === 'wealth' ? setWealthTab(h) : setHistTab(h); scrollTo(0, 0) }
  const ctx = { d, fmt, toast, open, close, user, currency, setCurrency, name, setName, hide }

  if (denied === 'permission-denied' && !user) return <Login />
  if (denied === 'permission-denied') return <div className="lock"><h2>No access</h2><p className="sub" style={{ textAlign: 'center', maxWidth: 340 }}>Signed in as {user.email}, but the database rules don't allow this account. Add it to the Firestore rules (see SECURITY.md).</p><button className="btn ghost" onClick={() => db.signOut()}>Sign out</button></div>
  if (denied) return <div className="lock"><div style={{ fontSize: 40 }}>⚠️</div><h2>Can't load your vault</h2><p className="sub" style={{ textAlign: 'center', maxWidth: 340 }}>Firebase said “{denied}”. Your data is safe — nothing was changed.</p><button className="btn" onClick={() => location.reload()}>Retry</button></div> // never show an empty vault (or accept PIN 1234) on a load error

  const nav = [['home', HomeI, 'Home'], ['history', List, 'History'], ['add'], ['wealth', HandCoins, 'Money'], ['plan', Target, 'Plan']]
  return <Ctx.Provider value={ctx}>
    <div className="shell">
      <div className="top">
        <div><div className="mut">{new Date().getHours() < 12 ? 'Good morning' : new Date().getHours() < 18 ? 'Good afternoon' : 'Good evening'}</div><h1>{name}</h1></div>
        <div className="row" style={{ gap: 8 }}>
          <button className="iconbtn" aria-label="Insights" onClick={() => go('insights')}><BarChart3 size={18} /></button>
          <button className="iconbtn" aria-label={hide ? 'Show amounts' : 'Hide amounts'} onClick={() => { setHide(!hide); localStorage.setItem('ak_hide', hide ? '0' : '1') }}>{hide ? <EyeOff size={18} /> : <Eye size={18} />}</button>
          <button className="iconbtn" aria-label="Alerts" onClick={() => open(<><Head title="Alerts" onClose={close} />{alerts.length ? alerts.map(([i, t], k) => <div key={k} className="item"><div className="ico">{i}</div><div className="grow sub">{t}</div></div>) : <p className="sub">All clear ✨</p>}</>)}><Bell size={18} />{alerts.length > 0 && <span className="badge">{alerts.length}</span>}</button>
          <button className="iconbtn" aria-label="Settings" onClick={() => go('settings')}><Gear size={18} /></button>
        </div>
      </div>
      {!ready ? [1, 2, 3].map(i => <div key={i} className="skel" />) : <>
        {tab === 'home' && <Home go={go} />}
        {tab === 'history' && <History key={histTab} initialTab={histTab} />}
        {tab === 'insights' && <Insights />}
        {tab === 'plan' && <Plan />}
        {tab === 'wealth' && <Wealth key={wealthTab} initial={wealthTab} />}
        {tab === 'settings' && <Settings />}
      </>}
    </div>
    <nav className="nav"><div>{nav.map(([id, I, l]) => id === 'add'
      ? <button key={id} className="fab" aria-label="Add entry" onClick={() => open(<AddMenu />)}><Plus size={26} /></button>
      : <button key={id} className={tab === id ? 'on' : ''} onClick={() => go(id, id === 'history' ? 'all' : id === 'wealth' ? 'accounts' : undefined)}><I size={21} />{l}</button>)}</div></nav>
    {sheet}{toasts}
  </Ctx.Provider>
}

function AddMenu() {
  const { open, close } = useCtx()
  return <><Head title="Add" onClose={close} />
    <div className="grid2" style={{ marginTop: 8 }}>
      {[['💸', 'Expense', <TxForm onClose={close} />], ['💰', 'Income', <TxForm kind="credits" onClose={close} />], ['↔️', 'Transfer', <TransferForm onClose={close} />], ['🧾', 'Split bill', <SplitForm onClose={close} />]].map(([i, l, f]) =>
        <button key={l} className="quick" style={{ padding: 18 }} onClick={() => open(f)}><span>{i}</span>{l}</button>)}
    </div>
    <p className="mut" style={{ marginTop: 14 }}>Tip: send a payment screenshot to your AK Vault WhatsApp number and it's added automatically.</p></>
}

