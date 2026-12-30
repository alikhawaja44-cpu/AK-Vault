import assert from 'node:assert'
import { zakat, nextDate, occurrences, forecast, health, categoryMemory, likelySubscriptions, toCSV, parseCSV, storedRows } from './money.js'

assert.equal(nextDate('2026-01-31', 'monthly'), '2026-02-28')
assert.equal(nextDate('2028-01-31', 'monthly'), '2028-02-29')
assert.equal(nextDate('2026-12-15', 'monthly'), '2027-01-15')
assert.equal(nextDate('2026-12-29', 'weekly'), '2027-01-05')
assert.deepEqual(occurrences({ nextDate: '2026-11-01', frequency: 'weekly' }, '2026-11-20'), ['2026-11-01', '2026-11-08', '2026-11-15'])

const accounts = [{ id: 'a', name: 'HBL', balance: 100000 }]
const recurring = [{ name: 'Rent', amount: 30000, type: 'expense', accountId: 'a', frequency: 'monthly', nextDate: '2026-12-01' }, { name: 'Salary', amount: 80000, type: 'income', accountId: 'a', frequency: 'monthly', nextDate: '2026-12-05' }]
assert.equal(forecast({ accounts, recurring, expenses: [], credits: [] }, 30, '2026-11-30'), 150000)

const h = health({ accounts, expenses: [{ amount: 50000, date: '2026-11-10', category: 'food' }], credits: [{ amount: 100000, date: '2026-11-01' }], budgets: [{ category: 'food', limit: 40000 }], debts: [] }, '2026-11-30')
assert.ok(h.score > 50 && h.score <= 100 && h.parts.budget === 0, JSON.stringify(h))

const guess = categoryMemory([{ name: 'KFC', category: 'food', date: '2026-01-01' }, { name: 'kfc ', category: 'shopping', date: '2026-02-01' }])
assert.equal(guess('Kfc'), 'shopping')

const subs = likelySubscriptions(['2026-08', '2026-09', '2026-10'].map(m => ({ name: 'Netflix', amount: 1100, date: m + '-03' })), [])
assert.equal(subs[0].name, 'Netflix')

const csv = toCSV([{ name: 'Tea, "chai"', amount: 50, date: '2026-11-01', category: 'food', tags: ['a', 'b'], note: 'x' }], [{ source: 'Salary', amount: 9, date: '2026-11-02', incomeCategory: 'salary' }], [])
const back = parseCSV(csv)
assert.equal(back.length, 2)
assert.equal(back.find(r => r.type === 'expense').name, 'Tea, "chai"')
assert.deepEqual(back.find(r => r.type === 'expense').tags, ['a', 'b'])

assert.equal(nextDate('2026-02-28', 'monthly', 31), '2026-03-31') // stays on month-end
assert.equal(forecast({ accounts, recurring: recurring.map(r => ({ ...r, paused: true })), expenses: [], credits: [] }, 30, '2026-11-30'), 100000)
assert.ok(toCSV([{ name: '=HYPERLINK("x")', amount: 1, date: '2026-01-01' }], [], []).includes(`"'=HYPERLINK`))
assert.equal(nextDate('2026-01-06', 'daily', 5), '2026-01-07')
assert.equal(nextDate('2026-01-06', 'weekly', 5), '2026-01-13')
assert.equal(occurrences({ nextDate: '2026-01-06', frequency: 'daily', anchorDay: 5 }, '2026-01-08').length, 3)
assert.equal(parseCSV('Type,Name,Amount,Date,Category\nExpense,KFC,500,2026-01-01,Food & Dining')[0].category, 'food')
assert.equal(zakat(1000000, 2500).due, 25000); assert.equal(zakat(100000, 2500).due, 0)
console.log('money.js: all checks passed')
// audit-4 regressions
assert.equal(nextDate('2024-02-29', 'yearly', 29), '2025-02-28')
assert.equal(nextDate('2027-02-28', 'yearly', 29), '2028-02-29')
const csv2 = parseCSV("Type,Name,Amount,Date,Category\nExpense,a,\"1,500\",2026-01-01,food\nExpense,b,200,2/1/2026,")
assert.equal(csv2.length, 2); assert.equal(csv2[0].amount, 1500); assert.equal(csv2[1].date, '2026-01-02')
assert.equal(parseCSV("Type,Name,Amount,Date\nExpense,'=x,5,2026-01-01")[0].name, '=x')
assert.deepEqual(storedRows('expenses', [{ id: 'e', amount: 540, _orig: { id: 'e', amount: 1000 }, cur: 'JPY' }]), [{ id: 'e', amount: 1000 }]) // a restore must not turn yen into rupees
assert.deepEqual(storedRows('accounts', [{ id: 'a', balance: 40000, currency: 'JPY', value: 74000 }]), [{ id: 'a', balance: 40000, currency: 'JPY' }])
console.log('audit-4 checks passed')
