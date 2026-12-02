import { initializeApp } from 'firebase/app'
import { initializeFirestore, persistentLocalCache, persistentMultipleTabManager, terminate, clearIndexedDbPersistence, collection, doc, onSnapshot, writeBatch, increment, runTransaction, getDoc, setDoc, deleteDoc, updateDoc } from 'firebase/firestore'
import { getAuth, onAuthStateChanged, signInWithEmailAndPassword, signOut as fbSignOut, sendPasswordResetEmail } from 'firebase/auth'
import { useEffect, useState } from 'react'
import { num, today, nextDate } from './money.js'

// Same project and collections as AK Vault v11, so all existing data carries over.
const app = initializeApp({
  apiKey: 'AIzaSyAOFOgjdbdoUYBTldXOEEG636q1EM8EBfc', authDomain: 'leanaxis-accounts.firebaseapp.com', projectId: 'leanaxis-accounts',
  storageBucket: 'leanaxis-accounts.firebasestorage.app', messagingSenderId: '855221056961', appId: '1:855221056961:web:b4129012fa0f56f58a6b40',
})
export const db = initializeFirestore(app, { ignoreUndefinedProperties: true, localCache: persistentLocalCache({ tabManager: persistentMultipleTabManager() }) }) // works offline, syncs later
export const auth = getAuth(app)
export { onAuthStateChanged, signInWithEmailAndPassword, sendPasswordResetEmail }
// Sign out AND wipe this device's offline copy (shared phones/laptops).
export async function signOut() {
  await fbSignOut(auth); await terminate(db).catch(() => {}); await clearIndexedDbPersistence(db).catch(() => {})
  Object.keys(localStorage).filter(k => k.startsWith('ak_')).forEach(k => localStorage.removeItem(k)); location.reload()
}

const P = 'ak_vault_'
export const COLLECTIONS = ['accounts', 'expenses', 'credits', 'debts', 'investments', 'settings', 'budgets', 'tags', 'recurring', 'goals', 'customcats', 'nwhistory', 'debtpayments', 'transfers']
export const ref = (c, id) => id ? doc(db, P + c, id) : doc(collection(db, P + c))
const now = () => new Date().toISOString()

export function useCollection(name, on) {
  const [state, set] = useState({ docs: [], ready: false })
  useEffect(() => {
    if (!on) return
    return onSnapshot(collection(db, P + name), s => set({ docs: s.docs.map(d => ({ id: d.id, ...d.data() })), ready: true }),
      e => { console.error(name, e); set(x => ({ ...x, ready: true, error: e.code })) })
  }, [name, on])
  return state
}

export const add = (c, data) => setDoc(ref(c), { ...data, createdAt: now() })
export const update = (c, id, data) => updateDoc(ref(c, id), data)
export const remove = (c, id) => deleteDoc(ref(c, id))
let known = new Set()
export const setKnownAccounts = ids => { known = new Set(ids) }
const bal = (b, accountId, delta) => accountId && delta && known.has(accountId) && b.update(ref('accounts', accountId), { balance: increment(delta) })

// kind: 'expenses' | 'credits'. Writes the entry and moves the account balance in ONE batch (atomic).
// old = the entry being edited: its effect is reversed first.
export async function saveTx(kind, data, old) {
  const sign = kind === 'expenses' ? -1 : 1, amount = num(data.amount)
  if (!old) { const b = writeBatch(db); b.set(ref(kind), { ...data, amount, createdAt: now() }); bal(b, data.accountId, sign * amount); return b.commit() }
  // Edit: reverse what is stored NOW (another device may have changed it), not the copy on screen.
  await runTransaction(db, async tx => {
    const cur = (await tx.get(ref(kind, old.id))).data()
    if (!cur) throw new Error('This entry was deleted on another device')
    bal(tx, cur.accountId, -sign * num(cur.amount))
    tx.update(ref(kind, old.id), { ...data, amount, updatedAt: now() })
    bal(tx, data.accountId, sign * amount)
  })
}

export async function deleteTx(kind, t) {
  const b = writeBatch(db)
  bal(b, t.accountId, (kind === 'expenses' ? 1 : -1) * num(t.amount))
  b.delete(ref(kind, t.id))
  await b.commit()
}

// One payment split over several categories: N expense docs, one balance change.
export async function saveSplit(base, parts) {
  const b = writeBatch(db), group = crypto.randomUUID()
  for (const p of parts) b.set(ref('expenses'), { ...base, name: p.name || base.name, category: p.category, amount: num(p.amount), splitGroup: group, createdAt: now() })
  bal(b, base.accountId, -parts.reduce((s, p) => s + num(p.amount), 0))
  await b.commit()
}

export async function transfer(from, to, amount, note, date) {
  const b = writeBatch(db)
  bal(b, from, -num(amount)); bal(b, to, num(amount))
  b.set(ref('transfers'), { from, to, amount: num(amount), note: note || '', date: date || today(), createdAt: now() })
  await b.commit()
}

export async function deleteTransfer(t) {
  const b = writeBatch(db)
  bal(b, t.from, num(t.amount)); bal(b, t.to, -num(t.amount)); b.delete(ref('transfers', t.id))
  await b.commit()
}

export async function adjustBalance(accountId, delta) {
  const b = writeBatch(db); bal(b, accountId, num(delta)); await b.commit()
}
export const setBalance = (accountId, value) => updateDoc(ref('accounts', accountId), { balance: num(value) })

export async function addToGoal(goal, amount) {
  const b = writeBatch(db)
  b.update(ref('goals', goal.id), { saved: increment(Math.max(num(amount), -num(goal.saved))) }) // never below 0
  if (goal.deductFromAccount) bal(b, goal.accountId, -Math.max(num(amount), -num(goal.saved)))
  await b.commit()
}

// Lending money takes it out of an account; borrowing puts it in.
export async function addDebt(x, accountId) {
  const b = writeBatch(db)
  b.set(ref('debts'), { ...x, amount: num(x.amount), accountId: accountId || '', createdAt: now() })
  if (accountId) bal(b, accountId, (x.type === 'owes_me' ? -1 : 1) * num(x.amount))
  await b.commit()
}

export async function payDebt(debt, amount, accountId) {
  const b = writeBatch(db), left = Math.max(0, num(debt.amount) - num(amount))
  b.set(ref('debtpayments'), { debtId: debt.id, person: debt.person, amount: num(amount), date: today(), accountId: accountId || '', createdAt: now() })
  b.update(ref('debts', debt.id), left === 0 ? { amount: 0, settled: true, settledAt: now() } : { amount: left })
  if (accountId) bal(b, accountId, (debt.type === 'i_owe' ? -1 : 1) * num(amount)) // paying back = money out, being paid = money in
  await b.commit()
}

// Runs overdue recurring rules (catching up missed periods). A transaction on the rule's
// nextDate means two open devices can never book the same period twice.
export async function runRecurring(rules, accounts) {
  let ran = 0
  for (let r of rules) {
    if (!r.nextDate || r.nextDate > today() || r.paused) continue
    const acc = accounts.find(a => a.id === r.accountId)
    if (!acc) continue
    ran += await runTransaction(db, async tx => {
      const snap = await tx.get(ref('recurring', r.id))
      const rule = snap.data()
      let d = rule?.nextDate, n = 0
      if (!d || rule.paused) return 0
      r = { ...r, ...rule } // book what the rule says now, not the copy from before the transaction
      while (d <= today() && n < 60) {
        const income = r.type === 'income'
        tx.set(ref(income ? 'credits' : 'expenses'), income
          ? { source: r.name, amount: num(r.amount), date: d, accountId: acc.id, note: `Auto: ${r.name}`, tags: [], isRecurring: true, frequency: r.frequency, incomeCategory: r.incomeCategory || 'other', accountName: acc.name, createdAt: now() }
          : { name: r.name, amount: num(r.amount), date: d, accountId: acc.id, category: r.category || 'other', customCategoryName: '', note: `Auto: ${r.name}`, tags: [], isRecurring: true, frequency: r.frequency, createdAt: now() })
        tx.update(ref('accounts', acc.id), { balance: increment((income ? 1 : -1) * num(r.amount)) })
        d = nextDate(d, r.frequency, r.anchorDay); n++
      }
      tx.update(ref('recurring', r.id), { nextDate: d })
      return n
    })
  }
  return ran
}

// One net-worth snapshot per day, doc id = date so it is idempotent.
export async function snapshotNetWorth(value, history) {
  const d = today()
  if (history.some(h => h.date === d)) return
  const s = await getDoc(ref('nwhistory', d))
  if (!s.exists()) await setDoc(ref('nwhistory', d), { date: d, value, createdAt: now() })
}

export async function addMany(c, rows) { // batched, for CSV import
  for (let i = 0; i < rows.length; i += 450) { const b = writeBatch(db); rows.slice(i, i + 450).forEach(x => b.set(ref(c), { ...x, createdAt: now() })); await b.commit() }
}

export async function bumpTags(tags, known) {
  const b = writeBatch(db)
  for (const t of tags) { const k = known.find(x => x.name === t); k ? b.update(ref('tags', k.id), { usedCount: increment(1) }) : b.set(ref('tags'), { name: t, usedCount: 1, createdAt: now() }) }
  if (tags.length) await b.commit()
}

export const backupAll = (data) => JSON.stringify({ app: 'AK-Vault', version: 12, exportedAt: now(), data }, null, 1)
export async function restoreAll(json) {
  const { data } = JSON.parse(json)
  const docs = COLLECTIONS.flatMap(c => (data?.[c] || []).filter(d => d.id).map(({ id, ...rest }) => [ref(c, id), rest]))
  for (let i = 0; i < docs.length; i += 450) { const b = writeBatch(db); docs.slice(i, i + 450).forEach(([r, x]) => b.set(r, x, { merge: true })); await b.commit() }
  return docs.length
}
