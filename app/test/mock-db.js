// In-memory stand-in for src/db.js, used only by `vite --mode demo` for UI testing.
import { useEffect, useState } from 'react'
import { num, today, nextDate, ymd } from '../src/money.js'
export const COLLECTIONS = ['accounts', 'expenses', 'credits', 'debts', 'investments', 'settings', 'budgets', 'tags', 'recurring', 'goals', 'customcats', 'nwhistory', 'debtpayments', 'transfers']
const D = n => ymd(new Date(Date.now() - n * 864e5))
const S = {
  accounts: [{ id: 'a1', name: 'HBL', balance: 182500, type: 'bank', color: '#14b8a6' }, { id: 'a2', name: 'JazzCash', balance: 12400, type: 'wallet', color: '#f59e0b' }, { id: 'a3', name: 'Cash', balance: 6800, type: 'cash', color: '#8b5cf6' }],
  expenses: [
    { id: 'e1', name: 'Petrol', amount: 4500, date: D(0), accountId: 'a1', category: 'fuel', tags: ['whatsapp'] },
    { id: 'e2', name: 'Imtiaz', amount: 12850, date: D(1), accountId: 'a1', category: 'groceries', tags: [] },
    { id: 'e3', name: 'Foodpanda', amount: 2300, date: D(2), accountId: 'a2', category: 'food', tags: ['whatsapp'] },
    { id: 'e4', name: 'Netflix', amount: 1100, date: D(31), accountId: 'a1', category: 'entertainment', tags: [] },
    { id: 'e5', name: 'Netflix', amount: 1100, date: D(62), accountId: 'a1', category: 'entertainment', tags: [] },
    { id: 'e6', name: 'Netflix', amount: 1100, date: D(3), accountId: 'a1', category: 'entertainment', tags: [] },
    { id: 'e7', name: 'K-Electric', amount: 9800, date: D(40), accountId: 'a1', category: 'bills', tags: [] },
  ],
  credits: [{ id: 'c1', source: 'Salary', amount: 150000, date: D(5), accountId: 'a1', incomeCategory: 'salary', tags: [] }, { id: 'c2', source: 'Freelance', amount: 35000, date: D(35), accountId: 'a1', incomeCategory: 'freelance', tags: [] }],
  debts: [{ id: 'd1', person: 'Bilal', amount: 15000, type: 'owes_me', dueDate: D(2) }, { id: 'd2', person: 'Usman', amount: 8000, type: 'i_owe', dueDate: D(-5) }],
  investments: [{ id: 'i1', name: 'Gold 2 tola', value: 520000, type: 'gold' }, { id: 'i2', name: 'PSX portfolio', value: 140000, type: 'stocks' }],
  settings: [], budgets: [{ id: 'b1', category: 'groceries', limit: 15000 }, { id: 'b2', category: 'food', limit: 2000 }], tags: [], customcats: [], debtpayments: [], transfers: [],
  recurring: [{ id: 'r1', name: 'Rent', amount: 45000, type: 'expense', category: 'bills', accountId: 'a1', frequency: 'monthly', nextDate: D(-3) }],
  goals: [{ id: 'g1', name: 'Umrah', icon: '🕋', target: 600000, saved: 210000, deadline: D(-200) }],
  nwhistory: Array.from({ length: 20 }, (_, i) => ({ id: 'n' + i, date: D(20 - i), value: 840000 + i * 3500 + (i % 4) * 2000 })),
}
const subs = new Set(), emit = () => subs.forEach(f => f())
export const auth = {}
export const onAuthStateChanged = (_, cb) => { cb(location.hash === '#out' ? null : { uid: 'demo', email: 'demo@example.com' }); return () => {} }
export const signInWithEmailAndPassword = async () => {}, signOut = async () => {}, sendPasswordResetEmail = async () => {}
export const useRates = () => ({ fx: { USD: 0.0036, JPY: 0.54 }, crypto: { tether: 280, bitcoin: 27000000 } })
export function useCollection(name) {
  const [, t] = useState(0)
  useEffect(() => { const f = () => t(x => x + 1); subs.add(f); return () => subs.delete(f) }, [])
  if (location.hash === '#locked') return { docs: [], ready: true, error: 'permission-denied' } // simulate locked rules
  return { docs: S[name].map(x => ({ ...x })), ready: true }
}
let n = 0
const id = () => 'm' + ++n
const bal = (aid, d) => { const a = S.accounts.find(x => x.id === aid); if (a) a.balance += d }
export const add = async (c, x) => { S[c].push({ id: id(), ...x }); emit() }
export const update = async (c, i, x) => { Object.assign(S[c].find(y => y.id === i), x); emit() }
export const remove = async (c, i) => { S[c] = S[c].filter(y => y.id !== i); emit() }
export async function saveTx(k, x, old) { const s = k === 'expenses' ? -1 : 1; if (old) { bal(old.accountId, -s * num(old.amount)); Object.assign(S[k].find(y => y.id === old.id), x) } else S[k].push({ id: id(), ...x }); bal(x.accountId, s * num(x.amount)); emit() }
export async function deleteTx(k, t) { bal(t.accountId, (k === 'expenses' ? 1 : -1) * num(t.amount)); S[k] = S[k].filter(y => y.id !== t.id); emit() }
export async function saveSplit(b, parts) { for (const p of parts) S.expenses.push({ id: id(), ...b, category: p.category, amount: num(p.amount) }); bal(b.accountId, -parts.reduce((s, p) => s + num(p.amount), 0)); emit() }
export async function transfer(f, t, a, note, date) { bal(f, -num(a)); bal(t, num(a)); S.transfers.push({ id: id(), from: f, to: t, amount: num(a), note, date }); emit() }
export async function deleteTransfer(t) { bal(t.from, t.amount); bal(t.to, -t.amount); S.transfers = S.transfers.filter(x => x.id !== t.id); emit() }
export const setKnownAccounts = () => {}
export async function setBalance(a, v) { S.accounts.find(x => x.id === a).balance = num(v); emit() }
export async function adjustBalance(a, d) { bal(a, num(d)); emit() }
export async function addToGoal(g, a) { S.goals.find(x => x.id === g.id).saved += num(a); emit() }
export async function addDebt(x, a) { S.debts.push({ id: id(), ...x, principal: num(x.amount) }); if (a) bal(a, (x.type === 'owes_me' ? -1 : 1) * num(x.amount)); emit() }
export async function deletePayment(p) { S.debtpayments = S.debtpayments.filter(x => x.id !== p.id); emit() }
export async function deleteDebt(x) { if (x.accountId) bal(x.accountId, (x.type === 'owes_me' ? 1 : -1) * num(x.amount)); S.debts = S.debts.filter(y => y.id !== x.id); emit() }
export async function deleteGoal(g) { S.goals = S.goals.filter(y => y.id !== g.id); emit() }
export async function payDebt(d, a) { const x = S.debts.find(y => y.id === d.id); x.amount = Math.max(0, x.amount - num(a)); if (!x.amount) x.settled = true; emit() }
export async function runRecurring(rules) { let k = 0; for (const r of rules) { const x = S.recurring.find(y => y.id === r.id); while (x.nextDate <= today()) { S.expenses.push({ id: id(), name: x.name, amount: x.amount, date: x.nextDate, accountId: x.accountId, category: x.category, isRecurring: true, tags: [] }); bal(x.accountId, -x.amount); x.nextDate = nextDate(x.nextDate, x.frequency); k++ } } emit(); return k }
export async function snapshotNetWorth() {}
export async function bumpTags() {}
export const backupAll = d => JSON.stringify(d)
export async function restoreAll() { return 0 }
export const renameProfile = async (ids, to) => { for (const [c, i] of ids) await update(c, i, { for: to }); return ids.length }
