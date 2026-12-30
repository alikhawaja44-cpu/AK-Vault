import { useMemo, useRef, useState } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { useApp, Head, Field, Input, Select, Seg, SimpleForm, DeleteBtn } from './ui.jsx'
import { CATS, INCOME_CATS, ACCOUNT_TYPES, INV_TYPES, FREQS, today, num, categoryMemory, sum, profilesOf, profileKey, forOf, FIAT, CRYPTO, symbolOf, perUnit } from './money.js'

const CUR_OPTS = [...FIAT.map(c => ({ v: c, l: `${symbolOf(c)} · ${c}` })), ...Object.keys(CRYPTO).map(c => ({ v: c, l: `🪙 ${c}` }))]
import * as db from './db.js'

const accOpts = accounts => [{ v: '', l: 'Select account' }, ...accounts.map(a => ({ v: a.id, l: `${a.name}` }))]

// Value of 1 unit of this account in the base currency; refuses to guess when there is no rate.
const rateOf = (d, id) => {
  const r = perUnit(d.accounts.find(a => a.id === id)?.currency, d.base, d.rates)
  if (!r) throw new Error('No exchange rate right now. Try again in a minute.')
  return r
}

function CatGrid({ list, value, onChange }) {
  return <div className="catgrid">{list.map(c => <button type="button" key={c.id} className={value === c.id ? 'on' : ''} onClick={() => onChange(c.id)}><b>{c.icon}</b>{c.name.split(' ')[0]}</button>)}</div>
}

// Expense / income (add + edit). kind: 'expenses' | 'credits'
export function TxForm({ kind: k0 = 'expenses', item: shown, onClose }) {
  const { d, toast, fmt } = useApp()
  const item = shown?._orig || shown // foreign-currency entries: edit the real amount, not the converted one
  const [kind, setKind] = useState(k0)
  const exp = kind === 'expenses'
  const [v, setV] = useState(() => item ? { ...item, tags: item.tags || [] } : {
    name: '', source: '', amount: '', date: today(), accountId: d.accounts[0]?.id || '', category: 'food', incomeCategory: 'salary', note: '', tags: [], customCategoryName: '',
  })
  const [catTouched, setCatTouched] = useState(!!item)
  const [tag, setTag] = useState('')
  const guess = useMemo(() => categoryMemory(d.expenses), [d.expenses])
  const profiles = useMemo(() => profilesOf(d.expenses, d.credits), [d.expenses, d.credits])
  const who = exp ? forOf(v) : v.for || 'other'
  const names = useMemo(() => [...new Set((exp ? d.expenses.map(e => e.name) : d.credits.map(c => c.source)).filter(Boolean))].slice(-200), [exp, d.expenses, d.credits])
  const set = p => setV(x => ({ ...x, ...p }))
  const acc = d.accounts.find(a => a.id === v.accountId)

  const onName = name => { set(exp ? { name } : { source: name }); const g = exp && !catTouched && guess(name); if (g) set({ category: g }); const w = exp && !catTouched && guess.who(name); if (w) set({ for: w }) }
  const addTag = () => { const t = tag.trim().replace(/^#/, ''); if (t && !v.tags.includes(t)) set({ tags: [...v.tags, t] }); setTag('') }

  const busy = useRef(false) // a double tap must never book twice
  async function submit(e) {
    e.preventDefault()
    if (busy.current) return
    if (!v.accountId && !(item && !item.accountId)) return toast('Select an account', 'error')
    if (v.accountId && !acc) return toast('That account was deleted — pick another', 'error')
    const base = { amount: num(v.amount), date: v.date, accountId: v.accountId, note: v.note || '', tags: v.tags, isRecurring: !!item?.isRecurring, frequency: item?.frequency || 'monthly' }
    const data = exp ? { ...base, name: String(v.name || '').trim(), category: v.category, for: who, customCategoryName: v.category === 'other' ? v.customCategoryName || '' : '' }
      : { ...base, source: String(v.source || '').trim(), incomeCategory: v.incomeCategory, for: who, accountName: acc?.name || '' }
    busy.current = true
    // New entries: don't wait for the server, so it works offline (Firestore syncs later). Edits need a live read.
    const saving = db.saveTx(kind, data, item)
    if (item) { try { await saving } catch (x) { busy.current = false; return toast(x.message, 'error') } }
    else saving.catch(x => toast(`Not saved: ${x.message}`, 'error'))
    db.bumpTags(v.tags.filter(t => !(item?.tags || []).includes(t)), d.tags).catch(() => {})
    const after = !acc ? 0 : num(acc.balance) + (exp ? -1 : 1) * base.amount + (item && item.accountId === v.accountId ? (exp ? 1 : -1) * num(item.amount) : 0)
    toast(acc && after < 0 ? `Saved — ${acc.name} is now ${fmt(after)}` : `${exp ? 'Expense' : 'Income'} saved`, after < 0 ? 'warning' : 'success')
    onClose()
  }

  return <form onSubmit={submit}>
    <Head title={item ? 'Edit entry' : 'New entry'} onClose={onClose} />
    {!item && <Seg value={kind} onChange={k => { set(k === 'credits' ? { source: v.source || v.name } : { name: v.name || v.source }); setKind(k) }} options={[{ v: 'expenses', l: 'Expense' }, { v: 'credits', l: 'Income' }]} />}
    <Field label="Amount"><Input className="inp num big" style={{ fontSize: 28, fontWeight: 800 }} type="number" step="any" min="0.01" inputMode="decimal" required autoFocus value={v.amount} onChange={e => set({ amount: e.target.value })} /></Field>
    <Field label={exp ? 'Paid to / for' : 'Source'}><Input list="names" required value={exp ? v.name : v.source} onChange={e => onName(e.target.value)} placeholder={exp ? 'e.g. Imtiaz, Petrol, Netflix' : 'e.g. Salary'} /></Field>
    <datalist id="names">{names.map(n => <option key={n} value={n} />)}</datalist>
    <Field label="Category" group>{exp ? <CatGrid list={CATS} value={v.category} onChange={c => { setCatTouched(true); set({ category: c }) }} /> : <CatGrid list={INCOME_CATS} value={v.incomeCategory} onChange={c => set({ incomeCategory: c })} />}</Field>
    <Field label="Profile (who / what it's for)" group><div className="row" style={{ flexWrap: 'wrap', gap: 6 }}>{profiles.map(f => <button type="button" key={f.v} className={`chip ${who === f.v ? 'on' : ''}`} aria-pressed={who === f.v} onClick={() => set({ for: f.v })}>{f.l}</button>)}
      {!profiles.some(f => f.v === who) && <button type="button" className="chip on" aria-pressed>🏷️ {who}</button>}
      <Input style={{ width: 130 }} placeholder="＋ New profile" onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); const k = profileKey(e.target.value); if (k) { set({ for: k }); e.target.value = '' } } }} onBlur={e => { const k = profileKey(e.target.value); if (k) { set({ for: k }); e.target.value = '' } }} /></div></Field>
    {exp && v.category === 'other' && <Field label="Custom category name"><Input list="ccats" value={v.customCategoryName} onChange={e => set({ customCategoryName: e.target.value })} /></Field>}
    <datalist id="ccats">{d.customcats.map(c => <option key={c.id} value={c.name} />)}</datalist>
    <div className="grid2">
      <Field label="Account"><Select required={!(item && !item.accountId)} value={v.accountId} options={item && !item.accountId ? [{ v: '', l: 'No account (imported)' }, ...d.accounts.map(a => ({ v: a.id, l: a.name }))] : accOpts(d.accounts)} onChange={e => set({ accountId: e.target.value })} /></Field>
      <Field label="Date"><Input type="date" required value={v.date} onChange={e => set({ date: e.target.value })} /></Field>
    </div>
    <Field label="Tags">
      <div className="row"><Input list="tags" value={tag} onChange={e => setTag(e.target.value)} onKeyDown={e => e.key === 'Enter' && (e.preventDefault(), addTag())} placeholder="Type and press Enter" /><button type="button" className="iconbtn" aria-label="Add tag" onClick={addTag}><Plus size={16} /></button></div>
      <div className="row wrap" style={{ gap: 6, marginTop: 6 }}>{v.tags.map(t => <button type="button" key={t} className="chip on" onClick={() => set({ tags: v.tags.filter(x => x !== t) })}>#{t} ✕</button>)}</div>
    </Field>
    <datalist id="tags">{[...d.tags].sort((a, b) => b.usedCount - a.usedCount).map(t => <option key={t.id} value={t.name} />)}</datalist>
    <Field label="Note"><Input value={v.note} onChange={e => set({ note: e.target.value })} /></Field>
    <div className={item ? 'grid2' : ''} style={{ marginTop: 18 }}>
      {item && <DeleteBtn onDelete={async () => { try { await db.deleteTx(kind, item); toast('Deleted, balance restored', 'success'); onClose() } catch (x) { toast(x.message, 'error') } }} />}
      <button className="btn full">{item ? 'Update' : 'Save'}</button>
    </div>
  </form>
}

export function SplitForm({ onClose }) {
  const { d, toast, fmt } = useApp()
  const [base, setBase] = useState({ name: '', date: today(), accountId: d.accounts[0]?.id || '', note: '' })
  const [parts, setParts] = useState([{ category: 'groceries', amount: '', name: '' }, { category: 'shopping', amount: '', name: '' }])
  const total = sum(parts)
  const setPart = (i, p) => setParts(ps => ps.map((x, j) => j === i ? { ...x, ...p } : x))
  const busy = useRef(false)
  return <form onSubmit={async e => {
    e.preventDefault()
    if (busy.current) return
    const ok = parts.filter(p => num(p.amount) > 0)
    if (!base.accountId || ok.length < 2) return toast('Pick an account and at least 2 parts', 'error')
    busy.current = true
    db.saveSplit({ ...base, tags: ['split'], isRecurring: false, frequency: 'monthly', customCategoryName: '' }, ok).catch(x => toast(`Not saved: ${x.message}`, 'error'))
    toast(`Split of ${fmt(total)} saved`, 'success'); onClose()
  }}>
    <Head title="Split a payment" onClose={onClose} />
    <p className="mut">One receipt, several categories (e.g. a supermarket bill with groceries + household).</p>
    <Field label="Paid to"><Input required value={base.name} onChange={e => setBase({ ...base, name: e.target.value })} /></Field>
    <div className="grid2">
      <Field label="Account"><Select required value={base.accountId} options={accOpts(d.accounts)} onChange={e => setBase({ ...base, accountId: e.target.value })} /></Field>
      <Field label="Date"><Input type="date" value={base.date} onChange={e => setBase({ ...base, date: e.target.value })} /></Field>
    </div>
    {parts.map((p, i) => <div key={i} className="row" style={{ marginTop: 10 }}>
      <Select style={{ flex: 1.2 }} value={p.category} options={CATS.map(c => ({ v: c.id, l: `${c.icon} ${c.name}` }))} onChange={e => setPart(i, { category: e.target.value })} />
      <Input style={{ flex: 1 }} type="number" step="any" min="0" inputMode="decimal" placeholder="Amount" value={p.amount} onChange={e => setPart(i, { amount: e.target.value })} />
      {parts.length > 2 && <button type="button" className="iconbtn" aria-label="Remove part" onClick={() => setParts(parts.filter((_, j) => j !== i))}><Trash2 size={15} /></button>}
    </div>)}
    <button type="button" className="btn ghost sm" style={{ marginTop: 10 }} onClick={() => setParts([...parts, { category: 'other', amount: '', name: '' }])}><Plus size={14} />Add part</button>
    <button className="btn full" style={{ marginTop: 18 }}>Save split · <span className="num">{fmt(total)}</span></button>
  </form>
}

export function TransferForm({ onClose }) {
  const { d, toast, fmt } = useApp()
  return <SimpleForm title="Transfer between accounts" onClose={onClose} submit="Transfer"
    initial={{ from: d.accounts[0]?.id || '', to: d.accounts[1]?.id || '', amount: '', date: today(), note: '' }}
    fields={[{ k: 'from', label: 'From', options: accOpts(d.accounts), required: true }, { k: 'to', label: 'To', options: accOpts(d.accounts), required: true },
      { k: 'amount', label: 'Amount sent (in the From account\'s currency)', type: 'number', min: '0.01', required: true },
      { k: 'received', label: 'Amount received — only if the currencies differ (blank = live rate)', type: 'number', min: '0' }, { k: 'date', label: 'Date', type: 'date' }, { k: 'note', label: 'Note' }]}
    onSubmit={async v => {
      if (v.from === v.to) { throw new Error('Choose two different accounts') }
      const [a, b] = [v.from, v.to].map(id => d.accounts.find(x => x.id === id))
      const got = (a?.currency || d.base) === (b?.currency || d.base) ? num(v.amount)
        : num(v.received) || num(v.amount) * (perUnitOf(a, d) / perUnitOf(b, d))
      await db.transfer(v.from, v.to, v.amount, v.note, v.date, got); toast(`Moved · received ${num(got).toLocaleString('en-IN', { maximumFractionDigits: 6 })} ${b?.currency || d.base}`, 'success')
    }} />
}

export function AccountForm({ item, onClose }) {
  const { d, toast } = useApp()
  return <SimpleForm title={item ? 'Edit account' : 'Add account'} onClose={onClose}
    initial={item ? { currency: d.base, ...item } : { name: '', balance: '', type: 'bank', color: '#14b8a6', currency: d.base }}
    fields={[{ k: 'name', label: 'Name (e.g. HBL, JazzCash, Binance, Yen cash)', required: true },
      { k: 'currency', label: item && num(item.balance) ? `Currency — the balance ${num(item.balance).toLocaleString('en-US')} stays the same number, now in this currency` : 'Currency (yen cash, Binance USDT, BTC…)', options: CUR_OPTS },
      ...(item ? [] : [{ k: 'balance', label: 'Opening balance (in that currency)', type: 'number', required: true }]),
      { k: 'type', label: 'Type', options: ACCOUNT_TYPES.map(t => ({ v: t.v, l: `${t.e} ${t.l}` })) }, { k: 'color', label: 'Colour', type: 'color' }]}
    onSubmit={async v => { item ? await db.update('accounts', item.id, { name: v.name, type: v.type, color: v.color, currency: v.currency || d.base }) : await db.add('accounts', { ...v, balance: num(v.balance) }); toast('Account saved', 'success') }}
    onDelete={item && (async () => {
      const used = [...d.expenses, ...d.credits, ...d.recurring, ...d.goals, ...d.debts, ...d.debtpayments].filter(t => t.accountId === item.id).length + d.transfers.filter(t => t.from === item.id || t.to === item.id).length
      if (used) { throw new Error(`${used} entries/recurring rules use ${item.name}. Move or delete them first.`) }
      if (num(item.balance) !== 0) { throw new Error(`${item.name} still holds money. Transfer it or set the balance to 0 first.`) }
      await db.remove('accounts', item.id)
    })} />
}

export function AdjustForm({ account, onClose }) {
  const { toast, open, d } = useApp()
  const c = account.currency || d.base
  return <><SimpleForm title={`Adjust ${account.name} · ${symbolOf(c)} ${num(account.balance).toLocaleString('en-US', { maximumFractionDigits: 8 })}`} onClose={onClose} initial={{ mode: 'in', amount: '' }}
    fields={[{ k: 'mode', label: 'Action', options: [{ v: 'in', l: 'Deposit (add money)' }, { v: 'out', l: 'Withdraw (take money out)' }, { v: 'set', l: 'Set exact balance (match your bank app)' }] }, { k: 'amount', label: 'Amount (for "set exact": the new balance)', type: 'number', required: true }]}
    onSubmit={async v => { if (v.mode !== 'set' && !(num(v.amount) > 0)) { throw new Error('Enter an amount above 0') } v.mode === 'set' ? await db.setBalance(account.id, v.amount) : await db.adjustBalance(account.id, v.mode === 'in' ? num(v.amount) : -num(v.amount)); toast('Balance updated', 'success') }} />
    <button type="button" className="btn ghost full sm" style={{ marginTop: 10 }} onClick={() => open(<AccountForm item={account} onClose={() => open(null)} />)}>Edit name, type or currency ({c})</button></>
}

export function DebtForm({ item, onClose }) {
  const { d, toast, fmt } = useApp()
  const paid = item ? d.debtpayments.filter(p => p.debtId === item.id).sort((a, b) => String(b.date).localeCompare(String(a.date))) : []
  return <><SimpleForm title={item ? 'Edit debt' : 'Add debt'} onClose={onClose} initial={item || { person: '', phone: '', amount: '', type: 'owes_me', note: '', dueDate: '', accountId: '' }}
    fields={[...(item && (item.accountId || paid.length) ? [] : [{ k: 'type', label: 'Type', options: [{ v: 'owes_me', l: 'They owe me (I lent)' }, { v: 'i_owe', l: 'I owe them (I borrowed)' }] }]), /* money already moved: flipping type would corrupt refunds */ { k: 'person', label: 'Person', required: true },
      { k: 'phone', label: 'WhatsApp number (optional, for reminders)', type: 'tel', placeholder: '92300…' },
      { k: 'amount', label: item ? 'Remaining amount' : 'Amount', type: 'number', min: '0', required: true }, { k: 'dueDate', label: 'Due date', type: 'date' },
      ...(item ? [] : [{ k: 'accountId', label: 'Money left / came into account (optional)', options: [{ v: '', l: "Don't change any balance" }, ...d.accounts.map(a => ({ v: a.id, l: a.name }))] }]), { k: 'note', label: 'Note' }]}
    onSubmit={async v => { const x = { person: v.person, phone: (v.phone || '').replace(/\D/g, ''), type: v.type || item?.type || 'owes_me', note: v.note || '', dueDate: v.dueDate || '', amount: num(v.amount) }; item ? await db.update('debts', item.id, x) : await db.addDebt(x, v.accountId, rateOf(d, v.accountId)); toast('Saved', 'success') }}
    onDelete={item && (() => db.deleteDebt(item))} />
    {paid.length > 0 && <><h3>Payments</h3>{paid.map(p => <div key={p.id} className="row between mut" style={{ padding: '4px 0' }}><span>{p.date}{String(p.note || '').startsWith('WhatsApp') ? ' 💬' : ''}</span><span className="row" style={{ gap: 8 }}><span className="num">{fmt(p.amount)}</span>
      <button type="button" className="chip" onClick={async () => { if (confirm(`Undo this ${fmt(p.amount)} payment? The debt and account go back.`)) { try { await db.deletePayment(p, item); toast('Payment undone', 'success'); onClose() } catch (x) { toast(x.message, 'error') } } }}>Undo</button></span></div>)}</>}</>
}

export function PayDebtForm({ debt, onClose }) {
  const { d, toast, fmt } = useApp()
  return <SimpleForm title={`Payment · ${debt.person}`} onClose={onClose} submit="Record payment" initial={{ amount: debt.amount, accountId: '' }}
    fields={[{ k: 'amount', label: `Amount (remaining ${fmt(debt.amount)})`, type: 'number', min: '0.01', required: true },
      { k: 'accountId', label: debt.type === 'i_owe' ? 'Paid from account (optional)' : 'Received into account (optional)', options: [{ v: '', l: "Don't change any balance" }, ...d.accounts.map(a => ({ v: a.id, l: a.name }))] }]}
    onSubmit={async v => { await db.payDebt(debt, Math.min(num(v.amount), num(debt.amount)), v.accountId, rateOf(d, v.accountId)); toast(num(v.amount) > num(debt.amount) ? `Recorded ${fmt(debt.amount)}: the extra wasn't owed` : 'Payment recorded', 'success') }} />
}

export function InvestmentForm({ item, onClose }) {
  const { toast, d } = useApp()
  return <SimpleForm title={item ? 'Edit investment' : 'Track investment'} onClose={onClose} initial={item || { name: '', value: '', type: 'stocks', note: '' }}
    fields={[{ k: 'name', label: 'Name', required: true }, { k: 'symbol', label: 'Live price (optional): coin or currency', options: [{ v: '', l: 'None — I type the value' }, ...CUR_OPTS.filter(o => o.v !== d.base)] },
      { k: 'qty', label: 'Quantity held (for live price, e.g. 0.05 BTC, 500 USDT)', type: 'number', min: '0' },
      { k: 'value', label: 'Current value (used when no live price)', type: 'number', required: true }, { k: 'type', label: 'Type', options: INV_TYPES.map(t => ({ v: t.v, l: `${t.e} ${t.l}` })) }, { k: 'note', label: 'Note' }]}
    onSubmit={async v => { const x = { name: v.name, type: v.type, note: v.note, value: num(v.value), symbol: v.symbol || '', qty: num(v.qty) }; item ? await db.update('investments', item.id, x) : await db.add('investments', x); toast('Saved', 'success') }}
    onDelete={item && (() => db.remove('investments', item.id))} />
}

export function BudgetForm({ item, onClose }) {
  const { d, toast } = useApp()
  return <SimpleForm title="Monthly budget" onClose={onClose} initial={item || { category: 'food', limit: '' }}
    fields={[{ k: 'category', label: 'Category', options: CATS.map(c => ({ v: c.id, l: `${c.icon} ${c.name}` })) }, { k: 'limit', label: 'Monthly limit', type: 'number', min: '1', required: true }]}
    onSubmit={async v => {
      const other = d.budgets.find(b => b.category === v.category && b.id !== item?.id) // one budget per category
      const ex = other || item
      ex ? await db.update('budgets', ex.id, { category: v.category, limit: num(v.limit) }) : await db.add('budgets', { category: v.category, limit: num(v.limit) })
      if (other && item) await db.remove('budgets', item.id)
      toast('Budget saved', 'success')
    }}
    onDelete={item && (() => db.remove('budgets', item.id))} />
}

export function RecurringForm({ item, onClose }) {
  const { d, toast } = useApp()
  return <SimpleForm title={item ? 'Edit recurring' : 'Recurring bill / income'} onClose={onClose}
    initial={item || { name: '', amount: '', accountId: d.accounts[0]?.id || '', type: 'expense', category: 'bills', incomeCategory: 'salary', frequency: 'monthly', nextDate: today(), note: '' }}
    fields={[{ k: 'type', label: 'Type', options: [{ v: 'expense', l: 'Expense / bill' }, { v: 'income', l: 'Income' }] }, { k: 'name', label: 'Name', required: true },
      { k: 'amount', label: 'Amount', type: 'number', min: '0.01', required: true }, { k: 'accountId', label: 'Account', options: accOpts(d.accounts), required: true },
      { k: 'category', label: 'Category (if expense)', options: CATS.map(c => ({ v: c.id, l: `${c.icon} ${c.name}` })) },
      { k: 'incomeCategory', label: 'Category (if income)', options: INCOME_CATS.map(c => ({ v: c.id, l: `${c.icon} ${c.name}` })) },
      { k: 'frequency', label: 'Repeats', options: FREQS.map(f => ({ v: f, l: f[0].toUpperCase() + f.slice(1) })) }, { k: 'nextDate', label: 'Next date', type: 'date', required: true }, { k: 'note', label: 'Note' }]}
    onSubmit={async v => { const x = { ...v, amount: num(v.amount), anchorDay: Number(v.nextDate.slice(8, 10)) }; delete x.id; delete x.createdAt; item ? await db.update('recurring', item.id, x) : await db.add('recurring', x); toast('Recurring rule saved — it books itself on the date', 'success') }}
    onDelete={item && (() => db.remove('recurring', item.id))} />
}

export function GoalForm({ item, onClose }) {
  const { d, toast } = useApp()
  return <SimpleForm title={item ? 'Edit goal' : 'New savings goal'} onClose={onClose}
    initial={item || { name: '', target: '', icon: '🎯', deadline: '', note: '', accountId: '', deductFromAccount: false }}
    fields={[{ k: 'icon', label: 'Icon', options: ['🎯', '🏠', '🚗', '💍', '✈️', '📱', '🎓', '💰', '🏖️', '🕋'].map(e => ({ v: e, l: e })) }, { k: 'name', label: 'Goal', required: true },
      { k: 'target', label: 'Target amount', type: 'number', min: '1', required: true }, { k: 'deadline', label: 'Deadline', type: 'date' },
      ...(num(item?.saved) > 0 ? [] : [{ k: 'accountId', label: 'Savings account (optional)', options: [{ v: '', l: 'None' }, ...d.accounts.map(a => ({ v: a.id, l: a.name }))] },
      { k: 'deductFromAccount', label: 'Deduct contributions from that account', type: 'check' }]), { k: 'note', label: 'Note' }]} /* locked once money is saved: changing them would refund the wrong account */
    onSubmit={async v => { if (v.deductFromAccount && !v.accountId) { throw new Error('Pick the account to deduct from') } const x = { name: v.name, target: num(v.target), icon: v.icon, deadline: v.deadline, note: v.note, accountId: v.accountId, deductFromAccount: !!v.deductFromAccount, color: item?.color || 'rgb(var(--p))' }; item ? await db.update('goals', item.id, x) : await db.add('goals', { ...x, saved: 0 }); toast('Goal saved', 'success') }}
    onDelete={item && (() => db.deleteGoal(item))} />
}

export function GoalDepositForm({ goal, onClose }) {
  const { toast, fmt } = useApp()
  return <SimpleForm title={`Add to ${goal.icon} ${goal.name}`} onClose={onClose} submit="Add" initial={{ amount: '' }}
    fields={[{ k: 'amount', label: 'Amount (negative to withdraw)', type: 'number', required: true }]}
    onSubmit={async v => { if (num(v.amount) < 0 && -num(v.amount) > num(goal.saved)) toast(`Only ${fmt(goal.saved)} saved — withdrawing that`, 'warning'); await db.addToGoal(goal, v.amount); toast(num(goal.saved) + num(v.amount) >= num(goal.target) ? `🎉 ${goal.name} reached!` : `${fmt(v.amount)} added`, 'success') }} />
}

// Value of one unit of an account's currency in the base currency (1 when unknown).
const perUnitOf = (a, d) => perUnit(a?.currency || d.base, d.base, d.rates) ?? 1

// Rename or merge (type an existing profile's name): every entry moves, past months included.
export function ProfileForm({ p, onClose }) {
  const { d, toast } = useApp()
  const ids = [...d.expenses.filter(e => forOf(e) === p.v).map(e => ['expenses', e.id]), ...d.credits.filter(c => (c.for || 'other') === p.v).map(c => ['credits', c.id])]
  return <SimpleForm title={`${p.l} · ${ids.length} entries`} onClose={onClose} initial={{ to: p.v }}
    fields={[{ k: 'to', label: `New name, or an existing one to merge into (${profilesOf(d.expenses, d.credits).map(x => x.v).filter(x => x !== p.v).join(', ')})`, required: true }]}
    onSubmit={async v => {
      const to = profileKey(v.to)
      if (!to || to === p.v) throw new Error('Type a different name')
      const into = profilesOf(d.expenses, d.credits).some(x => x.v === to)
      if (!confirm(`${into ? 'Merge' : 'Rename'} “${p.v}” ${into ? 'into' : 'to'} “${to}”? ${ids.length} entries move.`)) throw new Error('Cancelled')
      toast(`${await db.renameProfile(ids, to)} entries moved to ${to}`, 'success')
    }} />
}
