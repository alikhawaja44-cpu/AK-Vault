import { useMemo, useState } from 'react'
import { ResponsiveContainer, BarChart, Bar, XAxis, Tooltip, PieChart, Pie, Cell, AreaChart, Area } from 'recharts'
import { ArrowDownLeft, ArrowUpRight, Repeat, ArrowLeftRight, Search, Pencil, Pause, Play, MessageCircle } from 'lucide-react'
import { useApp, Bar as Progress, Empty, Seg } from './ui.jsx'
import { ProfileForm, TxForm, SplitForm, TransferForm, AccountForm, AdjustForm, DebtForm, PayDebtForm, InvestmentForm, BudgetForm, RecurringForm, GoalForm, GoalDepositForm } from './forms.jsx'
import { CATS, INCOME_CATS, profilesOf, forOf, cat, icat, sum, num, today, month, addMonths, parseDay, forecast, health, likelySubscriptions, occurrences, nextDate, zakat, ACCOUNT_TYPES, INV_TYPES, ymd, symbolOf } from './money.js'
import * as db from './db.js'

const tip = { contentStyle: { background: 'rgb(var(--card))', border: '1px solid rgba(var(--text),.1)', borderRadius: 12, fontSize: 12 }, itemStyle: { color: 'rgb(var(--text))' } }
const dayLabel = s => { if (!s) return '—'; const t = today(), y = ymd(new Date(Date.now() - 864e5)); return s === t ? 'Today' : s === y ? 'Yesterday' : parseDay(s).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short', year: s.slice(0, 4) === t.slice(0, 4) ? undefined : 'numeric' }) }
const accIcon = t => ACCOUNT_TYPES.find(x => x.v === t)?.e || '🏦'

export function TxRow({ t, onClick, extra }) {
  const { fmt, d } = useApp()
  const exp = t._k === 'expenses', tr = t._k === 'transfers'
  const c = exp ? cat(t.category) : tr ? { icon: '↔️', name: 'Transfer' } : icat(t.incomeCategory)
  const acc = n => d.accounts.find(a => a.id === n)?.name || '—'
  return <div className="txrow"><button className="item" aria-expanded={extra === undefined ? undefined : !!extra} onClick={onClick}>
    <div className="ico" style={{ background: exp ? c.color + '1f' : 'rgba(16,185,129,.12)' }}>{c.icon}</div>
    <div className="grow">
      <div className="t">{tr ? `${acc(t.from)} → ${acc(t.to)}` : exp ? t.name : t.source}</div>
      <div className="mut">{exp && t.category === 'other' && t.customCategoryName ? t.customCategoryName : c.name}{!tr && ` · ${acc(t.accountId)}`}{!tr && t.for && !['home', 'kids', 'me', 'wife', 'family', 'other'].includes(t.for) && ` · 🏷️ ${t.for}`}
        {t.tags?.includes('whatsapp') && <MessageCircle size={11} style={{ marginLeft: 5, verticalAlign: -1 }} />}{t.isRecurring && <Repeat size={11} style={{ marginLeft: 5, verticalAlign: -1 }} />}</div>
    </div>
    <div className={`num ${exp ? 'out' : tr ? 'sub' : 'in'}`} style={{ fontWeight: 800 }}>{exp ? '−' : tr ? '' : '+'}{fmt(t.amount)}{t.cur && <div className="mut" style={{ fontWeight: 600 }}>{symbolOf(t.cur)} {native(t._orig.amount)}</div>}</div>
  </button>{extra}</div>
}

export function Home({ go }) {
  const { d, fmt, open } = useApp()
  const [allAcc, setAllAcc] = useState(false)
  const m = month(today())
  const mExp = sum(d.expenses.filter(e => month(e.date) === m)), mInc = sum(d.credits.filter(c => month(c.date) === m))
  const liquid = sum(d.accounts, a => a.value)
  const in7 = ymd(new Date(Date.now() + 7 * 864e5))
  const upcoming = [
    ...d.recurring.filter(r => !r.paused).flatMap(r => occurrences(r, in7).map(date => ({ date, name: r.name, amount: r.amount, income: r.type === 'income' }))),
    ...d.debts.filter(x => !x.settled && x.dueDate && x.dueDate <= in7).map(x => ({ date: x.dueDate, name: `${x.type === 'i_owe' ? 'Pay' : 'Collect from'} ${x.person}`, amount: x.amount, income: x.type === 'owes_me', overdue: x.dueDate < today() })),
  ].sort((a, b) => a.date.localeCompare(b.date))
  const recent = [...d.expenses.map(x => ({ ...x, _k: 'expenses' })), ...d.credits.map(x => ({ ...x, _k: 'credits' }))].sort((a, b) => (b.date + (b.createdAt || '')).localeCompare(a.date + (a.createdAt || ''))).slice(0, 6)
  const budgets = d.budgets.map(b => ({ ...b, used: sum(d.expenses.filter(e => month(e.date) === m && e.category === b.category)) })).sort((a, b) => b.used / b.limit - a.used / a.limit).slice(0, 3)

  const open_ = d.debts.filter(x => !x.settled && num(x.amount) > 0)
  const owedToMe = sum(open_.filter(x => x.type === 'owes_me')), iOwe = sum(open_.filter(x => x.type === 'i_owe'))
  const people = Object.values(open_.reduce((g, x) => { const k = String(x.person || '?').trim().toLowerCase(); const p = (g[k] ||= { name: String(x.person || '?').trim(), net: 0, n: 0, overdue: false }); p.net += (x.type === 'owes_me' ? 1 : -1) * num(x.amount); p.n++; p.overdue ||= !!x.dueDate && x.dueDate < today(); return g }, {}))
    .filter(p => p.net !== 0).sort((a, b) => Math.abs(b.net) - Math.abs(a.net)) // one line per person: what they owe you minus what you owe them
  if (!d.accounts.length) return <Empty icon="🏦" text="Add your first account (bank, JazzCash, cash…) to start." action="Add account" onAction={() => open(<AccountForm onClose={() => open(null)} />)} />
  return <>
    <div className="card hero">
      <div className="mut">Net worth</div>
      <div className="big num">{fmt(d.netWorth)}</div>
      <div className="grid2" style={{ marginTop: 14 }}>
        <button style={{ textAlign: 'left' }} onClick={() => go('history', 'credits')}><div className="mut"><ArrowDownLeft size={12} /> Income this month</div><div className="num in" style={{ fontWeight: 800 }}>{fmt(mInc)}</div></button>
        <button style={{ textAlign: 'left' }} onClick={() => go('history', 'expenses')}><div className="mut"><ArrowUpRight size={12} /> Spent this month</div><div className="num out" style={{ fontWeight: 800 }}>{fmt(mExp)}</div></button>
      </div>
      <div className="row between mut" style={{ marginTop: 10, fontSize: 13 }}><span>Left this month: <b className={`num ${mInc - mExp < 0 ? 'out' : 'in'}`}>{fmt(mInc - mExp)}</b></span>
        <span>In 30 days: <b className="num">{fmt(forecast(d, 30))}</b></span></div>
    </div>
    <div className="grid4" style={{ marginTop: 10 }}>
      {[['💸', 'Expense', () => open(<TxForm onClose={() => open(null)} />)], ['💰', 'Income', () => open(<TxForm kind="credits" onClose={() => open(null)} />)],
        ['↔️', 'Transfer', () => open(<TransferForm onClose={() => open(null)} />)], ['🧾', 'Split', () => open(<SplitForm onClose={() => open(null)} />)]].map(([i, l, f]) =>
        <button key={l} className="quick" onClick={f}><span>{i}</span>{l}</button>)}
    </div>

    {upcoming.length > 0 && <><h3>Coming up · 7 days</h3><div className="card">{upcoming.slice(0, 6).map((u, i) => <div key={i} className="item">
      <div className="ico">{u.overdue ? '⚠️' : u.income ? '📥' : '📅'}</div>
      <div className="grow"><div className="t">{u.name}</div><div className={`mut ${u.overdue ? 'out' : ''}`}>{u.overdue ? 'Overdue · ' : ''}{dayLabel(u.date)}</div></div>
      <div className={`num ${u.income ? 'in' : 'out'}`} style={{ fontWeight: 800 }}>{fmt(u.amount)}</div></div>)}</div></>}

    <h3 className="row between"><span>Accounts</span><button className="chip" onClick={() => go('wealth', 'accounts')}>Manage</button></h3>
    <div className="card">{[...d.accounts].sort((a, b) => num(b.value) - num(a.value)).slice(0, allAcc ? 99 : 5).map(a => <button key={a.id} className="item" onClick={() => open(<AdjustForm account={a} onClose={() => open(null)} />)}>
      <div className="ico" style={{ background: (a.color?.startsWith('#') ? a.color : '#14b8a6') + '22' }}>{accIcon(a.type)}</div>
      <div className="grow"><div className="t">{a.name}</div><Progress pct={liquid > 0 && num(a.value) > 0 ? num(a.value) / liquid * 100 : 0} color={a.color?.startsWith('#') ? a.color : undefined} /></div>
      <div style={{ textAlign: 'right' }}><div className={`num ${num(a.balance) < 0 ? 'out' : ''}`} style={{ fontWeight: 800 }}>{fmt(a.value)}</div><Native a={a} /></div></button>)}
      {d.accounts.length > 5 && <button className="btn ghost full sm" style={{ marginTop: 6 }} onClick={() => setAllAcc(!allAcc)}>{allAcc ? 'Show less' : `All ${d.accounts.length} accounts`}</button>}</div>
    <div className="grid2" style={{ marginTop: 10 }}>
      <button className="card" style={{ textAlign: 'left', marginTop: 0 }} onClick={() => go('wealth', 'debts')}><div className="mut">🤝 Owed to me</div><div className="num in" style={{ fontWeight: 800, fontSize: 18 }}>{fmt(owedToMe)}</div></button>
      <button className="card" style={{ textAlign: 'left', marginTop: 0 }} onClick={() => go('wealth', 'debts')}><div className="mut">💸 I owe</div><div className="num out" style={{ fontWeight: 800, fontSize: 18 }}>{fmt(iOwe)}</div></button>
    </div>
    {people.length > 0 && <><h3 className="row between"><span>People</span><button className="chip" onClick={() => go('wealth', 'debts')}>All debts</button></h3>
      <div className="card">{people.slice(0, 6).map(p => <button key={p.name} className="item" onClick={() => go('wealth', 'debts')}>
        <div className="ico">{p.net >= 0 ? '📥' : '📤'}</div>
        <div className="grow"><div className="t">{p.name}</div><div className={`mut ${p.overdue ? 'out' : ''}`}>{p.net >= 0 ? 'Owes you' : 'You owe'}{p.overdue ? ' · overdue' : ''}{p.n > 1 ? ` · ${p.n} records` : ''}</div></div>
        <div className={`num ${p.net >= 0 ? 'in' : 'out'}`} style={{ fontWeight: 800 }}>{fmt(Math.abs(p.net))}</div></button>)}</div></>}

    {(() => { // profiles at a glance (full view: Insights)
      const ps = profilesOf(d.expenses, d.credits).map(p => ({ ...p, v2: sum(d.expenses.filter(e => month(e.date) === m && forOf(e) === p.v)) })).filter(p => p.v2 > 0).sort((a, b) => b.v2 - a.v2)
      return ps.length > 0 && <><h3 className="row between"><span>Spending by profile</span><button className="chip" onClick={() => go('insights')}>Details</button></h3>
        <div className="card">{ps.slice(0, 6).map(p => <div key={p.v} style={{ padding: '6px 0' }}><div className="row between"><span>{p.l}</span><span className="num" style={{ fontWeight: 700 }}>{fmt(p.v2)}</span></div>
          <Progress pct={mExp ? p.v2 / mExp * 100 : 0} /></div>)}</div></>
    })()}
    {budgets.length > 0 && <><h3>Budgets</h3><div className="card">{budgets.map(b => <div key={b.id} style={{ padding: '8px 0' }}>
      <div className="row between"><span>{cat(b.category).icon} {cat(b.category).name}</span><span className="num mut">{fmt(b.used)} / {fmt(b.limit)}</span></div>
      <Progress pct={b.used / b.limit * 100} color={b.used > b.limit ? 'var(--out)' : b.used / b.limit > .8 ? '#f59e0b' : undefined} /></div>)}</div></>}

    <h3>Recent</h3>
    <div className="card">{recent.length ? recent.map(t => <TxRow key={t._k + t.id} t={t} onClick={() => open(<TxForm kind={t._k} item={t} onClose={() => open(null)} />)} />) : <p className="sub">No entries yet.</p>}
      <button className="btn ghost full sm" style={{ marginTop: 8 }} onClick={() => go('history')}>See all history</button></div>
  </>
}

export function History({ initialTab = 'all' }) {
  const { d, fmt, open, toast } = useApp()
  const [tab, setTabS] = useState(initialTab), [limit, setLimit] = useState(60)
  const setTab = t => { setTabS(t); setCatF(''); setLimit(60) }
  const [q, setQ] = useState(''), [catF, setCatF] = useState(''), [profF, setProfF] = useState(''), [accF, setAccF] = useState(''), [from, setFrom] = useState(''), [to, setTo] = useState('')
  const [sort, setSort] = useState('date'), [dir, setDir] = useState(-1), [sel, setSel] = useState(null)
  const all = useMemo(() => [
    ...(tab === 'all' || tab === 'expenses' ? d.expenses.map(x => ({ ...x, _k: 'expenses' })) : []),
    ...(tab === 'all' || tab === 'credits' ? d.credits.map(x => ({ ...x, _k: 'credits' })) : []),
    ...(tab === 'transfers' ? d.transfers.map(x => ({ ...x, _k: 'transfers' })) : []),
  ], [tab, d.expenses, d.credits, d.transfers])
  const list = all.filter(t => {
    const text = `${t.name || ''} ${t.source || ''} ${t.note || ''} ${(t.tags || []).join(' ')} ${t.customCategoryName || ''} ${t._k === 'expenses' ? cat(t.category).name : t._k === 'credits' ? icat(t.incomeCategory).name : ''}`.toLowerCase()
    return (!q || text.includes(q.toLowerCase())) && (!catF || t.category === catF || t.incomeCategory === catF) && (!accF || t.accountId === accF || t.from === accF || t.to === accF) && (!profF || t._k !== 'transfers' && (t._k === 'expenses' ? forOf(t) : t.for || 'other') === profF)
      && (!from || t.date >= from) && (!to || t.date <= to)
  }).sort((a, b) => dir * (sort === 'amount' ? num(a.amount) - num(b.amount) : sort === 'name' ? String(a.name || a.source || '').localeCompare(String(b.name || b.source || '')) : (a.date + (a.createdAt || '')).localeCompare(b.date + (b.createdAt || ''))))
  const inc = sum(list.filter(t => t._k === 'credits')), exp = sum(list.filter(t => t._k === 'expenses'))
  const groups = sort === 'date' ? Object.entries(list.reduce((g, t) => ((g[t.date] ||= []).push(t), g), {})) : [['', list.slice(0, 300)]] // ponytail: amount/name sort shows top 300
  const shown = groups.slice(0, limit)

  const selInfo = t => {
    const same = t._k === 'expenses' ? d.expenses.filter(e => String(e.name || '').toLowerCase() === String(t.name || '').toLowerCase()) : d.credits.filter(c => String(c.source || '').toLowerCase() === String(t.source || '').toLowerCase())
    const sameCat = t._k === 'expenses' ? d.expenses.filter(e => e.category === t.category) : []
    return <div className="row wrap" style={{ gap: 6, padding: '0 0 12px 50px' }}>
      <span className="chip">All-time “{t.name || t.source}”: {fmt(sum(same))} ({same.length}×)</span>
      {t._k === 'expenses' && <span className="chip">{cat(t.category).name}: {fmt(sum(sameCat))}</span>}
      {t._k !== 'transfers' ? <button className="chip on act" onClick={() => open(<TxForm kind={t._k} item={t} onClose={() => open(null)} />)}><Pencil size={13} /> Edit</button>
        : <button className="chip on act" onClick={async () => { if (confirm(`Undo this transfer of ${fmt(t.amount)}? Both balances go back.`)) { try { await db.deleteTransfer(t); toast('Transfer undone', 'success') } catch (x) { toast(x.message, 'error') } } }}>Undo transfer</button>}
    </div>
  }

  return <>
    <h1>History</h1>
    <div style={{ marginTop: 12 }}><Seg value={tab} onChange={setTab} options={[{ v: 'all', l: 'All' }, { v: 'expenses', l: 'Expenses' }, { v: 'credits', l: 'Income' }, { v: 'transfers', l: 'Transfers' }]} /></div>
    <div className="row" style={{ marginTop: 10 }}><Search size={16} className="sub" /><input className="inp" placeholder="Search name, note, #tag" value={q} onChange={e => setQ(e.target.value)} /></div>
    <div className="grid2" style={{ marginTop: 8 }}>
      <select className="inp" value={catF} onChange={e => setCatF(e.target.value)}><option value="">All categories</option>{(tab === 'credits' ? INCOME_CATS : tab === 'expenses' ? CATS : [...CATS, ...INCOME_CATS.filter(c => c.id !== 'other')]).map(c => <option key={c.id} value={c.id}>{c.icon} {c.name}</option>)}</select>
      <select className="inp" value={accF} onChange={e => setAccF(e.target.value)}><option value="">All accounts</option>{d.accounts.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}</select>
      <input className="inp" type="date" aria-label="From" value={from} onChange={e => setFrom(e.target.value)} />
      <input className="inp" type="date" aria-label="To" value={to} onChange={e => setTo(e.target.value)} />
    </div>
    <div className="row between" style={{ marginTop: 10 }}>
      <div className="row" style={{ gap: 6 }}>{['date', 'amount', 'name'].map(s => <button key={s} className={`chip ${sort === s ? 'on' : ''}`} onClick={() => sort === s ? setDir(-dir) : setSort(s)}>{s}{sort === s ? (dir < 0 ? ' ↓' : ' ↑') : ''}</button>)}</div>
      <select className="inp" value={profF} onChange={e => setProfF(e.target.value)} aria-label="Profile"><option value="">All profiles</option>{profilesOf(d.expenses, d.credits).map(p => <option key={p.v} value={p.v}>{p.l}</option>)}</select>
      {(q || catF || accF || profF || from || to) && <button className="chip" onClick={() => { setQ(''); setCatF(''); setAccF(''); setProfF(''); setFrom(''); setTo('') }}>Clear</button>}
    </div>
    {tab !== 'transfers' && <div className="card" style={{ marginTop: 10 }}><div className="grid4" style={{ gridTemplateColumns: '1fr 1fr 1fr' }}>
      <div><div className="mut">Income</div><div className="num in" style={{ fontWeight: 800 }}>{fmt(inc)}</div></div>
      <div><div className="mut">Expenses</div><div className="num out" style={{ fontWeight: 800 }}>{fmt(exp)}</div></div>
      <div><div className="mut">Net</div><div className={`num ${inc - exp < 0 ? 'out' : 'in'}`} style={{ fontWeight: 800 }}>{fmt(inc - exp)}</div></div></div></div>}
    {!list.length ? <div style={{ marginTop: 10 }}><Empty icon="🧾" text="Nothing matches." /></div> : shown.map(([date, items]) => <div key={date}>
      {date && <h3 className="row between"><span>{dayLabel(date)}</span><span className="num">{(n => n ? (n > 0 ? '+' : '−') + fmt(Math.abs(n)) : '')(sum(items.filter(t => t._k === 'credits')) - sum(items.filter(t => t._k === 'expenses')))}</span></h3>}
      <div className="card">{items.map(t => <TxRow key={t._k + t.id} t={t} onClick={() => setSel(sel === t.id ? null : t.id)} extra={sel === t.id && selInfo(t)} />)}</div>
    </div>)}
    {groups.length > limit && <button className="btn ghost full" style={{ marginTop: 12 }} onClick={() => setLimit(limit + 60)}>Show older ({groups.length - limit} more days)</button>}
  </>
}

export function Insights() {
  const { d, fmt, open } = useApp()
  const now = month(today()), [m, setM] = useState(now), pm = addMonths(m, -1) // any month, not just this one
  const h = health(d)
  const byMonth = Array.from({ length: 6 }, (_, i) => addMonths(m, i - 5)).map(k => ({ m: parseDay(k + '-01').toLocaleDateString(undefined, { month: 'short' }), Income: sum(d.credits.filter(c => month(c.date) === k)), Spent: sum(d.expenses.filter(e => month(e.date) === k)) }))
  const catSpend = (k) => Object.values(d.expenses.filter(e => month(e.date) === k).reduce((g, e) => { const c = cat(e.category); (g[c.id] ||= { ...c, value: 0 }).value += num(e.amount); return g }, {})).sort((a, b) => b.value - a.value)
  const cats = catSpend(m), prev = catSpend(pm)
  const incCats = Object.values(d.credits.filter(c => month(c.date) === m).reduce((g, c) => { const x = icat(c.incomeCategory); (g[x.id] ||= { ...x, value: 0 }).value += num(c.amount); return g }, {}))
  const nw = [...d.nwhistory].sort((a, b) => a.date.localeCompare(b.date)).slice(-30)
  const subs = likelySubscriptions(d.expenses, d.recurring)

  const tips = []
  const thisSpent = sum(cats, c => c.value), lastSpent = sum(prev, c => c.value)
  const dayOfMonth = parseDay(today()).getDate(), daysIn = new Date(parseDay(today()).getFullYear(), parseDay(today()).getMonth() + 1, 0).getDate()
  if (lastSpent > 0) { const pace = thisSpent / dayOfMonth * daysIn; tips.push([pace > lastSpent ? '📈' : '📉', `At this pace you'll spend ${fmt(pace)} this month — ${Math.abs(Math.round((pace / lastSpent - 1) * 100))}% ${pace > lastSpent ? 'more' : 'less'} than last month.`]) }
  if (cats[0]) { const p = prev.find(x => x.id === cats[0].id)?.value || 0; tips.push([cats[0].icon, `${cats[0].name} is your top spend: ${fmt(cats[0].value)}${p ? ` (last month ${fmt(p)})` : ''}.`]) }
  for (const b of d.budgets) { const used = sum(d.expenses.filter(e => month(e.date) === m && e.category === b.category)); if (used > b.limit) tips.push(['🚨', `Over ${cat(b.category).name} budget by ${fmt(used - b.limit)}.`]) }
  for (const s of subs.slice(0, 3)) tips.push(['🔁', `“${s.name}” shows up every month (~${fmt(s.avg)}). Add it as recurring so forecasts include it.`])
  if (h.inc > 0) tips.push(h.inc >= h.exp ? ['💡', `You've saved ${Math.round((h.inc - h.exp) / h.inc * 100)}% of this month's income. 20%+ is a healthy target.`] : ['⚠️', `You've spent ${fmt(h.exp - h.inc)} more than you earned this month.`])
  const big = [...d.expenses].filter(e => month(e.date) === m).sort((a, b) => b.amount - a.amount)[0]
  if (big) tips.push(['🧾', `Biggest single expense: ${big.name} · ${fmt(big.amount)}.`])

  const first = parseDay(m + '-01'), pad = (first.getDay() + 6) % 7
  const daily = d.expenses.filter(e => month(e.date) === m).reduce((g, e) => (g[e.date] = (g[e.date] || 0) + num(e.amount), g), {})
  const maxDay = Math.max(1, ...Object.values(daily))

  return <>
    <div className="row between" style={{ margin: '4px 0 10px' }}><button className="chip" aria-label="Previous month" onClick={() => setM(addMonths(m, -1))}>‹</button>
      <b>{parseDay(m + '-01').toLocaleDateString(undefined, { month: 'long', year: 'numeric' })}</b>
      <button className="chip" aria-label="Next month" disabled={m >= now} onClick={() => setM(addMonths(m, 1))}>›</button></div>
    <h1>Insights</h1>
    <div className="card row" style={{ marginTop: 12 }}>
      <div className="ring" style={{ '--v': h.score }}><div className="num">{h.score}</div></div>
      <div className="grow"><h2>Financial health</h2>{[['Savings rate', h.parts.savings], ['Budgets kept', h.parts.budget], ['Debt load', h.parts.debt], ['Emergency cushion', h.parts.cushion]].map(([l, v]) =>
        <div key={l} style={{ marginTop: 6 }}><div className="row between mut"><span>{l}</span><span>{Math.round(v * 100)}%</span></div><Progress pct={v * 100} /></div>)}</div>
    </div>
    <h3>Smart tips</h3>
    <div className="card">{tips.length ? tips.map(([i, t], k) => <div key={k} className="item"><div className="ico">{i}</div><div className="grow sub">{t}</div></div>) : <p className="sub">Add a few entries and tips will appear.</p>}</div>

    <h3>Cash-flow forecast</h3>
    <div className="card"><div className="grid4" style={{ gridTemplateColumns: '1fr 1fr 1fr' }}>{[30, 60, 90].map(n => { const f = forecast(d, n); return <div key={n}>
      <div className="mut">In {n} days</div><div className={`num ${f < 0 ? 'out' : ''}`} style={{ fontWeight: 800 }}>{fmt(f)}</div></div> })}</div>
      <p className="mut" style={{ marginTop: 8 }}>Balances + scheduled recurring + your average daily spending (last 60 days).</p></div>
    <h3>6 months</h3>
    <div className="card" style={{ height: 210 }}><ResponsiveContainer><BarChart data={byMonth}><XAxis dataKey="m" axisLine={false} tickLine={false} tick={{ fill: 'rgba(var(--text),.5)', fontSize: 11 }} /><Tooltip {...tip} formatter={v => fmt(v)} cursor={{ fill: 'rgba(var(--text),.04)' }} />
      <Bar dataKey="Income" fill="#10b981" radius={[6, 6, 0, 0]} /><Bar dataKey="Spent" fill="#f43f5e" radius={[6, 6, 0, 0]} /></BarChart></ResponsiveContainer></div>

    <h3>Spending calendar</h3>
    <div className="card"><div className="cal">{['M', 'T', 'W', 'T', 'F', 'S', 'S'].map((x, i) => <div key={i} className="mut">{x}</div>)}
      {Array.from({ length: pad }, (_, i) => <div key={'p' + i} />)}
      {Array.from({ length: daysIn }, (_, i) => { const k = `${m}-${String(i + 1).padStart(2, '0')}`, v = daily[k] || 0; return <div key={k} title={`${k}: ${fmt(v)}`} style={{ background: v ? `rgba(244,63,94,${.15 + .7 * v / maxDay})` : 'rgba(var(--text),.04)' }}>{i + 1}</div> })}</div></div>

    <h3>Profiles · this month</h3>
    <div className="card">{profilesOf(d.expenses, d.credits).map(f => {
      const mine = e => forOf(e) === f.v, now = sum(d.expenses.filter(e => month(e.date) === m && mine(e)))
      const inc = sum(d.credits.filter(c => month(c.date) === m && (c.for || 'other') === f.v && f.v !== 'other'))
      const avg = sum([1, 2, 3].map(i => sum(d.expenses.filter(e => month(e.date) === addMonths(m, -i) && mine(e))))) / 3
      if (!now && !avg && !inc) return null
      const top = Object.entries(d.expenses.filter(e => month(e.date) === m && mine(e)).reduce((g, e) => (g[e.category] = (g[e.category] || 0) + num(e.amount), g), {})).sort((a, b) => b[1] - a[1]).slice(0, 3)
      return <div key={f.v} className="item" role="button" tabIndex={0} style={{ cursor: 'pointer' }} onClick={() => open(<ProfileForm p={f} onClose={() => open(null)} />)} onKeyDown={e => e.key === 'Enter' && e.currentTarget.click()}><div className="grow"><div className="t">{f.l}</div><div className="mut">{top.map(([c, v]) => `${cat(c).icon} ${fmt(v)}`).join(' · ') || 'nothing yet'}</div></div>
        <div style={{ textAlign: 'right' }}><div className="num" style={{ fontWeight: 800 }}>{fmt(now)}</div>{inc > 0 && <div className="num in" style={{ fontWeight: 700 }}>+{fmt(inc)}</div>}{avg > 0 && <div className="mut">avg {fmt(avg)}/mo</div>}</div></div>
    })}</div>
    <h3>Where it went · this month</h3>
    {cats.length ? <div className="card row" style={{ alignItems: 'flex-start' }}>
      <div style={{ width: 130, height: 130, flex: 'none' }}><ResponsiveContainer><PieChart><Pie data={cats} dataKey="value" innerRadius={38} outerRadius={60} paddingAngle={2} stroke="none">{cats.map(c => <Cell key={c.id} fill={c.color} />)}</Pie></PieChart></ResponsiveContainer></div>
      <div className="grow">{cats.map(c => <div key={c.id} className="row between" style={{ padding: '3px 0' }}><span>{c.icon} {c.name}</span><span className="num sub">{fmt(c.value)}</span></div>)}</div>
    </div> : <p className="sub">No spending yet this month.</p>}

    {incCats.length > 0 && <><h3>Income sources · this month</h3><div className="card">{incCats.map(c => <div key={c.id} style={{ padding: '6px 0' }}>
      <div className="row between"><span>{c.icon} {c.name}</span><span className="num in">{fmt(c.value)}</span></div><Progress pct={c.value / sum(incCats, x => x.value) * 100} color={c.color} /></div>)}</div></>}

    {nw.length > 1 && <><h3>Net worth · 30 days</h3><div className="card" style={{ height: 170 }}><ResponsiveContainer><AreaChart data={nw}>
      <defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="rgb(var(--p))" stopOpacity={.4} /><stop offset="1" stopColor="rgb(var(--p))" stopOpacity={0} /></linearGradient></defs>
      <Tooltip {...tip} formatter={v => fmt(v)} labelFormatter={(_, p) => p?.[0]?.payload.date} /><Area type="monotone" dataKey="value" stroke="rgb(var(--p))" strokeWidth={2} fill="url(#g)" /></AreaChart></ResponsiveContainer></div></>}
  </>
}

export function Plan() {
  const { d, fmt, open } = useApp()
  const [tab, setTab] = useState('budgets')
  const m = month(today())
  const monthlySave = (() => { const k = [1, 2, 3].map(i => addMonths(m, -i)); return (sum(d.credits.filter(c => k.includes(month(c.date)))) - sum(d.expenses.filter(e => k.includes(month(e.date))))) / 3 })()
  return <>
    <h1>Plan</h1>
    <div style={{ marginTop: 12 }}><Seg value={tab} onChange={setTab} options={[{ v: 'budgets', l: 'Budgets' }, { v: 'recurring', l: 'Recurring' }, { v: 'goals', l: 'Goals' }]} /></div>
    {tab === 'budgets' && <>
      <button className="btn full" style={{ margin: '12px 0' }} onClick={() => open(<BudgetForm onClose={() => open(null)} />)}>Set a budget</button>
      {d.budgets.length ? <div className="card">{d.budgets.map(b => { const used = sum(d.expenses.filter(e => month(e.date) === m && e.category === b.category)), p = used / b.limit * 100; return <button key={b.id} className="item" style={{ display: 'block' }} onClick={() => open(<BudgetForm item={b} onClose={() => open(null)} />)}>
        <div className="row between"><span className="t">{cat(b.category).icon} {cat(b.category).name}</span><span className={`num ${p > 100 ? 'out' : 'sub'}`}>{fmt(used)} / {fmt(b.limit)}</span></div>
        <div style={{ marginTop: 6 }}><Progress pct={p} color={p > 100 ? 'var(--out)' : p > 80 ? '#f59e0b' : undefined} /></div>
        <div className="mut" style={{ marginTop: 4 }}>{p > 100 ? `Over by ${fmt(used - b.limit)}` : `${fmt(b.limit - used)} left`}</div></button> })}</div>
        : <Empty icon="🎯" text="Budgets warn you before you overspend a category." />}
    </>}
    {tab === 'recurring' && <>
      <button className="btn full" style={{ margin: '12px 0' }} onClick={() => open(<RecurringForm onClose={() => open(null)} />)}>Add recurring bill / income</button>
      {d.recurring.length ? <div className="card">{d.recurring.map(r => <div key={r.id} className="item">
        <div className="ico">{r.type === 'income' ? '💰' : cat(r.category).icon}</div>
        <button className="grow" style={{ textAlign: 'left' }} onClick={() => open(<RecurringForm item={r} onClose={() => open(null)} />)}><div className="t">{r.name}</div><div className="mut">{r.frequency} · next {r.paused ? 'paused' : dayLabel(r.nextDate)}</div></button>
        <div className={`num ${r.type === 'income' ? 'in' : 'out'}`} style={{ fontWeight: 800 }}>{fmt(r.amount)}</div>
        <button className="iconbtn" aria-label={r.paused ? 'Resume' : 'Pause'} onClick={() => { let n = r.nextDate; if (r.paused) while (n && n < today()) n = nextDate(n, r.frequency, r.anchorDay); db.update('recurring', r.id, r.paused ? { paused: false, nextDate: n } : { paused: true }) }}>{r.paused ? <Play size={15} /> : <Pause size={15} />}</button></div>)}</div>
        : <Empty icon="🔁" text="Rent, salary, Netflix… they book themselves on the date." />}
    </>}
    {tab === 'goals' && <>
      <button className="btn full" style={{ margin: '12px 0' }} onClick={() => open(<GoalForm onClose={() => open(null)} />)}>New goal</button>
      {d.goals.length ? d.goals.map(g => { const p = num(g.saved) / num(g.target) * 100, left = num(g.target) - num(g.saved); return <div key={g.id} className="card">
        <div className="row"><div className="ico">{g.icon || '🎯'}</div><button className="grow" style={{ textAlign: 'left' }} onClick={() => open(<GoalForm item={g} onClose={() => open(null)} />)}><div className="t">{g.name}</div>
          <div className="mut">{g.deadline ? `By ${dayLabel(g.deadline)} · ` : ''}{left <= 0 ? 'Reached 🎉' : monthlySave > 0 ? `~${Math.ceil(left / monthlySave)} months at your current savings rate` : 'Save more than you spend to get an ETA'}</div></button>
          <button className="btn sm" onClick={() => open(<GoalDepositForm goal={g} onClose={() => open(null)} />)}>Add</button></div>
        <div style={{ marginTop: 10 }}><Progress pct={p} /></div><div className="row between mut" style={{ marginTop: 4 }}><span className="num">{fmt(g.saved)} of {fmt(g.target)}</span><span>{Math.round(p)}%</span></div>
      </div> }) : <Empty icon="🏁" text="A car, Umrah, an emergency fund — track it here." />}
    </>}
  </>
}

export function Wealth({ initial = 'debts' }) {
  const { d, fmt, open, toast } = useApp()
  const [tab, setTab] = useState(initial)
  const debts = [...d.debts].sort((a, b) => !!a.settled - !!b.settled || String(a.dueDate || '9').localeCompare(String(b.dueDate || '9')))
  const inv = Object.values(d.investments.reduce((g, i) => { const t = INV_TYPES.find(x => x.v === i.type) || INV_TYPES.at(-1); (g[t.v] ||= { ...t, value: 0 }).value += num(i.value); return g }, {}))
  const colors = ['#14b8a6', '#f59e0b', '#8b5cf6', '#ec4899', '#3b82f6', '#84cc16', '#64748b']
  return <>
    <h1>Debts & wealth</h1>
    <div className="grid2" style={{ marginTop: 12 }}>
      <div className="card"><div className="mut">Owed to me</div><div className="num in" style={{ fontWeight: 800 }}>{fmt(sum(d.debts.filter(x => x.type === 'owes_me' && !x.settled)))}</div></div>
      <div className="card" style={{ marginTop: 0 }}><div className="mut">I owe</div><div className="num out" style={{ fontWeight: 800 }}>{fmt(sum(d.debts.filter(x => x.type === 'i_owe' && !x.settled)))}</div></div>
    </div>
    <div style={{ marginTop: 12 }}><Seg value={tab} onChange={setTab} options={[{ v: 'accounts', l: 'Accounts' }, { v: 'debts', l: 'Debts' }, { v: 'investments', l: 'Invest' }, { v: 'zakat', l: 'Zakat' }]} /></div>
    {tab === 'accounts' && <>
      <button className="btn full" style={{ margin: '12px 0' }} onClick={() => open(<AccountForm onClose={() => open(null)} />)}>Add account</button>
      <div className="card">{d.accounts.map(a => <div key={a.id} className="item"><div className="ico">{accIcon(a.type)}</div>
        <button className="grow" style={{ textAlign: 'left' }} onClick={() => open(<AccountForm item={a} onClose={() => open(null)} />)}><div className="t">{a.name}</div><div className="mut">{ACCOUNT_TYPES.find(t => t.v === a.type)?.l || 'Bank'} · tap to edit</div></button>
        <button className="num" style={{ fontWeight: 800 }} onClick={() => open(<AdjustForm account={a} onClose={() => open(null)} />)}>{fmt(a.value)}<Native a={a} /></button></div>)}</div>
      <button className="btn ghost full" style={{ marginTop: 10 }} onClick={() => open(<TransferForm onClose={() => open(null)} />)}><ArrowLeftRight size={16} />Transfer between accounts</button>
    </>}
    {tab === 'debts' && <>
      <button className="btn full" style={{ margin: '12px 0' }} onClick={() => open(<DebtForm onClose={() => open(null)} />)}>Add debt</button>
      {debts.length ? <div className="card">{debts.map(x => { const overdue = !x.settled && x.dueDate && x.dueDate < today(); return <div key={x.id} className="item" style={{ opacity: x.settled ? .5 : 1, flexWrap: 'wrap' }}>
        <div className="ico">{x.type === 'owes_me' ? '📥' : '📤'}</div>
        <button className="grow" style={{ textAlign: 'left' }} onClick={() => open(<DebtForm item={x} onClose={() => open(null)} />)}><div className="t">{x.person}</div>{!x.settled && <div className={`num ${x.type === 'owes_me' ? 'in' : 'out'}`} style={{ fontWeight: 800 }}>{fmt(x.amount)}</div>}
          <div className={`mut ${overdue ? 'out' : ''}`}>{x.settled ? 'Settled ✓' : `${x.type === 'owes_me' ? 'Owes you' : 'You owe'}${x.dueDate ? ` · due ${dayLabel(x.dueDate)}` : ''}${overdue ? ' · OVERDUE' : ''}`}</div></button>
        {!x.settled && <div className="row" style={{ gap: 8, width: '100%', justifyContent: 'flex-end', marginTop: -4 }}>{/* own line: keeps the name readable at 390px */}
        {x.type === 'owes_me' && x.phone && <a className="iconbtn" aria-label={`WhatsApp reminder to ${x.person}`} target="_blank" rel="noreferrer" href={`https://wa.me/${String(x.phone || '').replace(/\D/g, '').replace(/^00/, '').replace(/^0/, '92')}?text=${encodeURIComponent(`Assalam o Alaikum ${x.person}, a gentle reminder about the ${fmt(x.amount)} pending${x.dueDate ? ` (due ${x.dueDate})` : ''}. JazakAllah!`)}`}><MessageCircle size={15} /></a>}
        {!x.settled && <button className="btn sm ghost" onClick={() => open(<PayDebtForm debt={x} onClose={() => open(null)} />)}>{x.type === 'owes_me' ? 'Received' : 'Pay'}</button>}
        {!x.settled && <button className="iconbtn" aria-label={`Mark ${x.person} settled`} title="Mark settled (no money moved)" onClick={async () => { if (confirm(`Mark ${fmt(x.amount)} with ${x.person} as settled? No account balance changes.`)) { try { await db.update('debts', x.id, { settled: true, settledAt: new Date().toISOString() }); toast(`✅ Settled with ${x.person}`, 'success') } catch (e) { toast(e.message, 'error') } } }}>✓</button>}</div>}</div> })}</div>
        : <Empty icon="🤝" text="Track money lent and borrowed, with instalments." />}
    </>}
    {tab === 'investments' && <>
      <button className="btn full" style={{ margin: '12px 0' }} onClick={() => open(<InvestmentForm onClose={() => open(null)} />)}>Track investment</button>
      {inv.length > 0 && <div className="card row"><div style={{ width: 120, height: 120 }}><ResponsiveContainer><PieChart><Pie data={inv} dataKey="value" innerRadius={34} outerRadius={56} stroke="none">{inv.map((x, i) => <Cell key={x.v} fill={colors[i % colors.length]} />)}</Pie></PieChart></ResponsiveContainer></div>
        <div className="grow">{inv.map((x, i) => <div key={x.v} className="row between"><span><i style={{ display: 'inline-block', width: 8, height: 8, borderRadius: 4, background: colors[i % colors.length], marginRight: 6 }} />{x.e} {x.l}</span><span className="num sub">{fmt(x.value)}</span></div>)}</div></div>}
      {d.investments.length ? <div className="card">{d.investments.map(i => <button key={i.id} className="item" onClick={() => open(<InvestmentForm item={i} onClose={() => open(null)} />)}>
        <div className="ico">{INV_TYPES.find(t => t.v === i.type)?.e || '💎'}</div><div className="grow"><div className="t">{i.name}</div><div className="mut">{i.live ? `${num(i.qty).toLocaleString('en-US', { maximumFractionDigits: 8 })} ${i.symbol} · live price` : i.note || 'Tap to update value'}</div></div><div className="num" style={{ fontWeight: 800 }}>{fmt(i.value)}</div></button>)}</div>
        : <Empty icon="📈" text="Gold, stocks, property, crypto — see your whole picture." />}
    </>}
    {tab === 'zakat' && <Zakat />}
  </>
}

function Zakat() {
  const { d, fmt } = useApp()
  const [silver, setSilver] = useState(() => localStorage.getItem('ak_silver_tola') || '')
  const cash = sum(d.accounts.filter(a => a.type !== 'credit'), a => Math.max(0, num(a.value))) + sum(d.goals.filter(g => g.deductFromAccount), g => g.saved) // goal savings are still yours
  const card = sum(d.accounts.filter(a => a.type === 'credit'), a => Math.max(0, -num(a.value))) // what you owe on cards/loans
  const inv = sum(d.investments.filter(i => i.type !== 'real_estate'), i => i.value) // a home you live in is not zakatable
  const lent = sum(d.debts.filter(x => x.type === 'owes_me' && !x.settled)), owe = sum(d.debts.filter(x => x.type === 'i_owe' && !x.settled)) + card
  const wealth = Math.max(0, cash + inv + lent - owe), z = zakat(wealth, silver)
  return <div className="card" style={{ marginTop: 12 }}>
    <h2>Zakat calculator</h2>
    {[['Cash & bank', cash], ['Gold, stocks & other investments', inv], ['Money owed to you', lent], ['Minus what you owe', -owe]].map(([l, v]) => <div key={l} className="row between" style={{ padding: '4px 0' }}><span className="sub">{l}</span><span className="num">{fmt(v)}</span></div>)}
    <div className="row between" style={{ padding: '8px 0', borderTop: '1px solid rgba(var(--text),.08)', marginTop: 6 }}><b>Zakatable wealth</b><b className="num">{fmt(wealth)}</b></div>
    <label className="f"><span>Today's silver price per tola</span><input className="inp" type="number" inputMode="decimal" value={silver} onChange={e => { setSilver(e.target.value); localStorage.setItem('ak_silver_tola', e.target.value) }} placeholder="e.g. 2500" /></label>
    {num(silver) > 0 && <div className="card hero" style={{ marginTop: 12 }}><div className="mut">Nisab (52.5 tola silver): {fmt(z.nisab)}</div>
      <div className="big num">{fmt(Math.round(z.due))}</div><div className="sub">{z.due ? 'Zakat due (2.5%) — once a lunar year has passed on this wealth' : 'Below nisab — no zakat due'}</div></div>}
    <p className="mut" style={{ marginTop: 10 }}>A guide only, excluding property you live in. For your exact case, ask a scholar.</p>
  </div>
}

const native = n => num(n).toLocaleString('en-US', { maximumFractionDigits: 8 })
// Foreign-currency account: its own units under the converted value (¥ 40,000).
function Native({ a }) {
  const { d } = useApp()
  return a.currency && a.currency !== d.base ? <div className="mut" style={{ fontWeight: 600 }}>{symbolOf(a.currency)} {native(a.balance)}</div> : null
}
