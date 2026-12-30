// Pure helpers (no Firebase) so they can be tested with plain node.
export const CATS = [
  { id: 'food', name: 'Food & Dining', color: '#10b981', icon: '🍽️' },
  { id: 'fuel', name: 'Fuel & Transport', color: '#f59e0b', icon: '⛽' },
  { id: 'bills', name: 'Bills & Utilities', color: '#3b82f6', icon: '💡' },
  { id: 'shopping', name: 'Shopping', color: '#ec4899', icon: '🛍️' },
  { id: 'entertainment', name: 'Entertainment', color: '#8b5cf6', icon: '🎬' },
  { id: 'health', name: 'Health & Medical', color: '#ef4444', icon: '🏥' },
  { id: 'education', name: 'Education', color: '#a78bfa', icon: '📚' },
  { id: 'travel', name: 'Travel', color: '#f97316', icon: '✈️' },
  { id: 'groceries', name: 'Groceries', color: '#84cc16', icon: '🛒' },
  { id: 'kids', name: 'Kids & Baby', color: '#f472b6', icon: '🍼' },
  { id: 'household', name: 'Household', color: '#0ea5e9', icon: '🏠' },
  { id: 'personal', name: 'Personal care', color: '#d946ef', icon: '🧴' },
  { id: 'other', name: 'Other', color: '#64748b', icon: '📦' },
]
// Who an expense is for: the monthly expense profile.
export const FOR = [{ v: 'home', l: '🏠 Home' }, { v: 'kids', l: '🧸 Kids' }, { v: 'me', l: '🧍 Me' }, { v: 'wife', l: '💐 Wife' }, { v: 'family', l: '👪 Family' }, { v: 'other', l: '📦 Other' }]
export const forOf = (e) => e.for || ({ kids: 'kids', household: 'home', groceries: 'home', bills: 'home', fuel: 'me', personal: 'me' })[e.category] || 'other'
export const profileKey = s => String(s || '').trim().toLowerCase().replace(/[^\p{L}\p{N} ]/gu, '').replace(/\s+/g, ' ').slice(0, 20)
// Profiles grow with use: the defaults plus every new "for" you or the WhatsApp bot have used, most-used first.
export function profilesOf(expenses = [], credits = []) {
  const n = {}
  for (const e of [...expenses, ...credits]) if (e.for) n[e.for] = (n[e.for] || 0) + 1
  const extra = Object.keys(n).filter(k => !FOR.some(f => f.v === k)).sort((a, b) => n[b] - n[a])
  return [...FOR.slice(0, -1), ...extra.map(v => ({ v, l: '🏷️ ' + v.replace(/\b\p{L}/gu, c => c.toUpperCase()) })), FOR[FOR.length - 1]]
}
export const INCOME_CATS = [
  { id: 'salary', name: 'Salary', icon: '💼', color: '#10b981' },
  { id: 'freelance', name: 'Freelance', icon: '💻', color: '#14b8a6' },
  { id: 'business', name: 'Business', icon: '🏢', color: '#6366f1' },
  { id: 'rental', name: 'Rental', icon: '🏠', color: '#f59e0b' },
  { id: 'gift', name: 'Gift', icon: '🎁', color: '#ec4899' },
  { id: 'investment', name: 'Returns', icon: '📈', color: '#8b5cf6' },
  { id: 'other', name: 'Other', icon: '💰', color: '#64748b' },
]
export const ACCOUNT_TYPES = [{ v: 'bank', e: '🏦', l: 'Bank' }, { v: 'wallet', e: '👛', l: 'Wallet' }, { v: 'cash', e: '💵', l: 'Cash' }, { v: 'saving', e: '🏧', l: 'Savings' }, { v: 'credit', e: '💳', l: 'Credit card / loan' }]
export const INV_TYPES = [{ v: 'stocks', e: '📈', l: 'Stocks' }, { v: 'gold', e: '🥇', l: 'Gold' }, { v: 'real_estate', e: '🏠', l: 'Property' }, { v: 'crypto', e: '₿', l: 'Crypto' }, { v: 'bonds', e: '📜', l: 'Bonds' }, { v: 'business', e: '🏢', l: 'Business' }, { v: 'other', e: '💎', l: 'Other' }]
export const FREQS = ['daily', 'weekly', 'monthly', 'yearly']
// Account / holding currencies. Crypto prices come from CoinGecko, fiat from open.er-api.com (both free, no key).
export const CRYPTO = { USDT: 'tether', USDC: 'usd-coin', BTC: 'bitcoin', ETH: 'ethereum', BNB: 'binancecoin', SOL: 'solana', XRP: 'ripple', DOGE: 'dogecoin', TRX: 'tron', TON: 'the-open-network', ADA: 'cardano', LTC: 'litecoin', PEPE: 'pepe', SHIB: 'shiba-inu', XAU: 'tether-gold' }
export const FIAT = ['PKR', 'USD', 'EUR', 'GBP', 'AED', 'SAR', 'QAR', 'KWD', 'OMR', 'JPY', 'CNY', 'INR', 'CAD', 'AUD', 'TRY', 'MYR', 'THB', 'CHF']
export const SYMBOLS = { PKR: 'Rs', USD: '$', EUR: '€', GBP: '£', JPY: '¥', CNY: 'CN¥', INR: '₹', AED: 'AED', SAR: 'SAR', TRY: '₺', THB: '฿', CHF: 'CHF', CAD: 'C$', AUD: 'A$' }
export const symbolOf = c => SYMBOLS[c] || c
// How much one unit of `code` is worth in the base currency, or null while rates are unknown.
export const perUnit = (code, base, rates) => {
  const c = String(code || base).toUpperCase()
  if (c === base) return 1
  if (CRYPTO[c]) return rates?.crypto?.[CRYPTO[c]] ?? null
  return rates?.fx?.[c] ? 1 / rates.fx[c] : null
}
export const CURRENCIES = [{ code: 'PKR', symbol: 'Rs' }, { code: 'USD', symbol: '$' }, { code: 'EUR', symbol: '€' }, { code: 'GBP', symbol: '£' }, { code: 'INR', symbol: '₹' }, { code: 'AED', symbol: 'د.إ' }, { code: 'SAR', symbol: '﷼' }]

export const cat = id => CATS.find(c => c.id === id) || CATS.at(-1)
export const icat = id => INCOME_CATS.find(c => c.id === id) || INCOME_CATS.at(-1)
export const num = v => Number(v) || 0
export const sum = (a, f = x => x.amount) => a.reduce((s, x) => s + num(f(x)), 0)

// Local dates as YYYY-MM-DD (toISOString would shift a day in UTC+5 before 5am).
export const ymd = (d = new Date()) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
export const today = () => ymd()
export const parseDay = s => { const [y, m, d] = String(s).slice(0, 10).split('-').map(Number); return new Date(y, (m || 1) - 1, d || 1) }
export const month = s => String(s || '').slice(0, 7)
// v11 entries sometimes had no date and used createdAt instead.
export const dateOf = t => t.date || (t.createdAt ? ymd(new Date(t.createdAt)) : '')
export const addMonths = (ym, n) => { const d = parseDay(ym + '-01'); d.setMonth(d.getMonth() + n); return ymd(d).slice(0, 7) }

export function nextDate(date, freq, anchorDay) {
  const d = parseDay(date), day = (freq === 'monthly' || freq === 'yearly') && Number(anchorDay) || d.getDate() // anchorDay keeps a 31st rule on month-ends
  if (freq === 'daily') d.setDate(day + 1)
  else if (freq === 'weekly') d.setDate(day + 7)
  else if (freq === 'yearly') { d.setDate(1); d.setFullYear(d.getFullYear() + 1); d.setDate(Math.min(day, new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate())) } // 29 Feb -> 28 Feb, back to 29 in leap years
  else { d.setDate(1); d.setMonth(d.getMonth() + 1); d.setDate(Math.min(day, new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate())) } // 31 Jan -> 28/29 Feb
  return ymd(d)
}

// Every date a rule fires between from and to (inclusive), starting at rule.nextDate.
export function occurrences(rule, to, cap = 400) {
  const out = []
  if (!rule.nextDate) return out
  for (let d = rule.nextDate; d && d <= to && out.length < cap; d = nextDate(d, rule.frequency, rule.anchorDay)) out.push(d)
  return out
}

// Balance projection: liquid balance + scheduled recurring + average day-to-day net (non-recurring) of the last 60 days.
export function forecast({ accounts, recurring, expenses, credits }, days, now = today()) {
  const to = ymd(new Date(parseDay(now).getTime() + days * 864e5))
  const start = ymd(new Date(parseDay(now).getTime() - 60 * 864e5))
  const recent = (a) => a.filter(x => !x.isRecurring && x.date > start && x.date <= now) // exactly 60 days
  const daily = (sum(recent(credits)) - sum(recent(expenses))) / 60
  const sched = recurring.filter(r => !r.paused && accounts.some(a => a.id === r.accountId)).reduce((s, r) => s + occurrences(r, to).length * num(r.amount) * (r.type === 'income' ? 1 : -1), 0)
  return sum(accounts, a => a.value ?? a.balance) + sched + daily * days
}

// 0-100 score from savings rate, budget discipline, debt load and emergency cushion.
export function health({ accounts, expenses, credits, budgets, debts }, now = today()) {
  const m = month(now), inMonth = a => a.filter(x => month(x.date) === m)
  const inc = sum(inMonth(credits)), exp = sum(inMonth(expenses))
  const savings = inc > 0 ? Math.max(0, Math.min(1, (inc - exp) / inc / 0.3)) : exp ? 0 : 0.5 // 30% savings = full marks
  const over = budgets.filter(b => sum(inMonth(expenses).filter(e => e.category === b.category)) > num(b.limit)).length
  const budget = budgets.length ? 1 - over / budgets.length : 0.6
  const liquid = sum(accounts, a => a.value ?? a.balance)
  const owe = sum(debts.filter(d => d.type === 'i_owe' && !d.settled))
  const debt = liquid <= 0 ? 0 : Math.max(0, 1 - owe / liquid)
  const months = [0, 1, 2].map(i => sum(expenses.filter(e => month(e.date) === addMonths(m, -i - 1))))
  const avg = sum(months, x => x) / 3
  const cushion = avg > 0 ? Math.min(1, liquid / avg / 3) : liquid > 0 ? 1 : 0.5 // 3 months of spend = full marks
  const parts = { savings, budget, debt, cushion }
  return { score: Math.round(savings * 35 + budget * 20 + debt * 20 + cushion * 25), parts, inc, exp }
}

// Remembers the category last used for a payee name.
export function categoryMemory(expenses) {
  const m = {}
  for (const e of [...expenses].sort((a, b) => String(a.date || '').localeCompare(String(b.date || '')))) if (e.name) m[String(e.name).trim().toLowerCase()] = e
  const f = name => m[String(name || '').trim().toLowerCase()]?.category
  f.who = name => m[String(name || '').trim().toLowerCase()]?.for // last "for" you picked for this name
  return f
}

// Payees seen in 3+ different months that are not set up as recurring: likely subscriptions/bills.
export function likelySubscriptions(expenses, recurring) {
  const by = {}
  for (const e of expenses) { if (e.isRecurring || !e.name) continue; const k = String(e.name).trim().toLowerCase(); (by[k] ||= { name: String(e.name), months: new Set(), total: 0, n: 0 }); by[k].months.add(month(e.date)); by[k].total += num(e.amount); by[k].n++ }
  const known = new Set(recurring.map(r => String(r.name || '').trim().toLowerCase()))
  return Object.entries(by).filter(([k, v]) => v.months.size >= 3 && !known.has(k)).map(([, v]) => ({ name: v.name, avg: v.total / v.n, months: v.months.size }))
}

export const CSV_BOM = '\uFEFF' // so Excel shows Urdu text correctly
const csvCell = v => `"${String(v ?? '').replace(/^([=+\-@])/, "'$1").replace(/"/g, '""')}"` // ' stops Excel running formulas
export function toCSV(expenses, credits, accounts) {
  const acc = id => accounts.find(a => a.id === id)?.name || ''
  const rows = [['Type', 'Name/Source', 'Amount', 'Date', 'Category', 'IncomeCategory', 'Account', 'Tags', 'Note'],
    ...credits.map(c => ['Income', c.source, c.amount, c.date, '', c.incomeCategory || 'other', c.accountName || acc(c.accountId), (c.tags || []).join(';'), c.note]),
    ...expenses.map(e => ['Expense', e.name, e.amount, e.date, e.category, '', acc(e.accountId), (e.tags || []).join(';'), e.note])]
  return rows.map(r => r.map(csvCell).join(',')).join('\n')
}

export function parseCSV(text) {
  const rows = [], re = /("([^"]|"")*"|[^,\n\r]*)(,|\r?\n|$)/g
  let row = [], m
  while ((m = re.exec(text))) {
    row.push((m[1].startsWith('"') ? m[1].slice(1, -1).replace(/""/g, '"') : m[1].trim()).replace(/^'(?=[=+\-@])/, '')) // undo the export's formula guard
    if (m[3] !== ',') { rows.push(row); row = [] }
    if (m[3] === '') break // end of text (also ends a last row whose final field is empty)
  }
  return rows.slice(1).filter(r => r.length >= 4).map(([type, name, amount, date, category, incomeCategory, , tags, note]) => ({
    type: type?.toLowerCase(), name, amount: Number(String(amount || '').replace(/[,\s]|rs\.?|pkr/gi, '')), date: String(date || '').replace(/^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$/, (_, d, mo, y) => `${y}-${mo.padStart(2, '0')}-${d.padStart(2, '0')}`), /* d/m/yyyy from Excel */ category: CATS.find(c => c.id === category || c.name === category)?.id || 'other', // v11 exported names
    incomeCategory: INCOME_CATS.find(c => c.id === incomeCategory || c.name === incomeCategory)?.id || 'other', tags: tags ? tags.split(';').filter(Boolean) : [], note: note || '',
  })).filter(r => (r.type === 'income' || r.type === 'expense') && r.name && r.amount > 0 && /^\d{4}-\d{2}-\d{2}/.test(r.date))
}

// Zakat: 2.5% of zakatable wealth if it is at least the nisab (52.5 tola silver).
export function zakat(wealth, silverPerTola) {
  const nisab = 52.5 * num(silverPerTola)
  return { nisab, due: nisab > 0 && wealth >= nisab ? wealth * 0.025 : 0 }
}


// Same amount in the base currency (falls back to the raw number when the rate is unknown, e.g. offline first run).
export const inBase = (amount, code, base, rates) => num(amount) * (perUnit(code, base, rates) ?? 1)

// Rows as Firestore has them: the screens hold converted amounts (yen shown in rupees) and live prices.
export const storedRows = (col, rows = []) => rows.map(x => x._orig || x).map(({ live, ...x }) => { if (col === 'accounts') delete x.value; return x })
