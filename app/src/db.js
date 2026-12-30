import { initializeApp } from 'firebase/app'
import { initializeFirestore, persistentLocalCache, persistentMultipleTabManager, terminate, waitForPendingWrites, clearIndexedDbPersistence, collection, doc, onSnapshot, writeBatch, increment, runTransaction, getDoc, setDoc, deleteDoc, updateDoc, getDocs, query, where } from 'firebase/firestore'
import { getAuth, onAuthStateChanged, signInWithEmailAndPassword, signOut as fbSignOut, sendPasswordResetEmail } from 'firebase/auth'
import { useEffect, useState } from 'react'
import { storedRows, num, today, nextDate } from './money.js'

// Same project and collections as AK Vault v11, so all existing data carries over.
const app = initializeApp({
  apiKey: 'AIzaSyADUKedyHbXz5QaIzgRDNbVTggAf0-RxKg', authDomain: 'ak-vault.firebaseapp.com', projectId: 'ak-vault', // locked project (2026-12): only you + the bot
  storageBucket: 'ak-vault.firebasestorage.app', messagingSenderId: '940999762041', appId: '1:940999762041:web:c3869fb1919e20dbe1f4a8',
})
export const db = initializeFirestore(app, { ignoreUndefinedProperties: true, localCache: persistentLocalCache({ tabManager: persistentMultipleTabManager() }) }) // works offline, syncs later
export const auth = getAuth(app)
export { onAuthStateChanged, signInWithEmailAndPassword, sendPasswordResetEmail }
// Sign out AND wipe this device's offline copy (shared phones/laptops).
export async function signOut() {
  const synced = await Promise.race([waitForPendingWrites(db).then(() => true), new Promise(r => setTimeout(r, 5000))])
  if (!synced && !confirm('Some entries made offline have not synced yet. Sign out anyway and lose them?')) return
  await fbSignOut(auth); await terminate(db).catch(() => {})
  await clearIndexedDbPersistence(db).catch(() => alert('AK Vault is open in another tab. Close it, or this device keeps an offline copy.'))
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
    // Accounts: "empty" only counts once the server says so, or an offline first start would look like a wiped vault.
    return onSnapshot(collection(db, P + name), { includeMetadataChanges: name === 'accounts' }, s => set({ docs: s.docs.map(d => ({ id: d.id, ...d.data() })), ready: !(name === 'accounts' && s.empty && s.metadata.fromCache) }),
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

// Refund only if the entry still exists (it may already be gone via the bot's undo or another device).
export async function deleteTx(kind, t) {
  await runTransaction(db, async tx => {
    const cur = (await tx.get(ref(kind, t.id))).data()
    if (!cur) return
    bal(tx, cur.accountId, (kind === 'expenses' ? 1 : -1) * num(cur.amount))
    tx.delete(ref(kind, t.id))
  })
}

// One payment split over several categories: N expense docs, one balance change.
export async function saveSplit(base, parts) {
  const b = writeBatch(db), group = crypto.randomUUID()
  for (const p of parts) b.set(ref('expenses'), { ...base, name: p.name || base.name, category: p.category, amount: num(p.amount), splitGroup: group, createdAt: now() })
  bal(b, base.accountId, -parts.reduce((s, p) => s + num(p.amount), 0))
  await b.commit()
}

export async function transfer(from, to, amount, note, date, received = amount) { // received differs when the two accounts use different currencies
  const b = writeBatch(db)
  bal(b, from, -num(amount)); bal(b, to, num(received))
  b.set(ref('transfers'), { from, to, amount: num(amount), received: num(received), note: note || '', date: date || today(), createdAt: now() })
  await b.commit()
}

export async function deleteTransfer(t) {
  await runTransaction(db, async tx => {
    const cur = (await tx.get(ref('transfers', t.id))).data()
    if (!cur) return
    bal(tx, cur.from, num(cur.amount)); bal(tx, cur.to, -num(cur.received ?? cur.amount)); tx.delete(ref('transfers', t.id))
  })
}

export async function adjustBalance(accountId, delta) {
  const b = writeBatch(db); bal(b, accountId, num(delta)); await b.commit()
}
export const setBalance = (accountId, value) => updateDoc(ref('accounts', accountId), { balance: num(value) })

export async function addToGoal(goal, amount) {
  await runTransaction(db, async tx => {
    const g = (await tx.get(ref('goals', goal.id))).data()
    if (!g) throw new Error('This goal was deleted')
    const delta = Math.max(num(amount), -num(g.saved)) // never below 0, using the live total
    tx.update(ref('goals', goal.id), { saved: increment(delta) })
    if (g.deductFromAccount) bal(tx, g.accountId, -delta)
  })
}

// Lending money takes it out of an account; borrowing puts it in.
// rate: value of 1 account unit in the base currency (debts are kept in base; a dollar account moves dollars).
export async function addDebt(x, accountId, rate = 1) {
  const delta = accountId ? (x.type === 'owes_me' ? -1 : 1) * num(x.amount) / rate : 0
  const b = writeBatch(db)
  b.set(ref('debts'), { ...x, amount: num(x.amount), principal: num(x.amount), accountId: accountId || '', accountDelta: delta, createdAt: now() })
  bal(b, accountId, delta)
  await b.commit()
}

// Reads the debt in a transaction so a WhatsApp payment at the same moment isn't overwritten.
export async function payDebt(debt, amount, accountId, rate = 1) {
  await runTransaction(db, async tx => {
    const cur = (await tx.get(ref('debts', debt.id))).data()
    if (!cur) throw new Error('This debt was deleted')
    if (cur.settled || !(num(cur.amount) > 0)) throw new Error('This debt is already settled')
    if (!(num(amount) > 0)) throw new Error('Enter an amount above 0')
    const pay = Math.min(num(amount), num(cur.amount)), left = num(cur.amount) - pay
    const delta = accountId ? (cur.type === 'i_owe' ? -1 : 1) * pay / rate : 0 // paying back = money out, being paid = money in
    tx.set(ref('debtpayments'), { debtId: debt.id, person: cur.person, amount: pay, date: today(), accountId: accountId || '', accountDelta: delta, createdAt: now() })
    tx.update(ref('debts', debt.id), left <= 0 ? { amount: 0, settled: true, settledAt: now() } : { amount: left })
    bal(tx, accountId, delta)
  })
}

// Undo one payment: amount back on the debt, debt reopened, account reversed.
export async function deletePayment(p, debt) {
  await runTransaction(db, async tx => {
    if (!(await tx.get(ref('debtpayments', p.id))).exists()) throw new Error('Already undone')
    const live = await tx.get(ref('debts', p.debtId || debt?.id || '-'))
    const delta = p.accountDelta ?? (p.accountId ? (debt?.type === 'i_owe' ? -1 : 1) * num(p.amount) : 0)
    bal(tx, p.accountId, -num(delta))
    if (live.exists()) tx.update(live.ref, { amount: increment(num(p.amount)), settled: false, settledAt: '' }) // debt may be gone: still reverse the money
    tx.delete(ref('debtpayments', p.id))
  })
}

// Deleting a debt that moved money (lent from / borrowed into an account) puts that money back.
export async function deleteDebt(debt) {
  const ids = (await getDocs(query(collection(db, P + 'debtpayments'), where('debtId', '==', debt.id)))).docs.map(x => x.id) // incl. WhatsApp payments not on screen yet
  await runTransaction(db, async tx => {
    const cur = (await tx.get(ref('debts', debt.id))).data()
    if (!cur) throw new Error('Already deleted')
    const mine = (await Promise.all(ids.map(id => tx.get(ref('debtpayments', id))))).filter(s => s.exists()).map(s => ({ id: s.id, ...s.data() }))
    const orig = cur.principal ?? num(cur.amount) + mine.reduce((s, p) => s + num(p.amount), 0) // principal: edits to "remaining" don't change money moved
    if (cur.accountId) bal(tx, cur.accountId, cur.accountDelta != null ? -num(cur.accountDelta) : (cur.type === 'owes_me' ? 1 : -1) * num(orig))
    for (const p of mine) { bal(tx, p.accountId, -num(p.accountDelta ?? (p.accountId ? (cur.type === 'i_owe' ? -1 : 1) * num(p.amount) : 0))); tx.delete(ref('debtpayments', p.id)) }
    tx.delete(ref('debts', debt.id))
  })
}

// Deleting a goal that took money from an account returns what was saved.
export async function deleteGoal(goal) {
  const b = writeBatch(db)
  if (goal.deductFromAccount) bal(b, goal.accountId, num(goal.saved))
  b.delete(ref('goals', goal.id))
  await b.commit()
}

// Runs overdue recurring rules (catching up missed periods). A transaction on the rule's
// nextDate means two open devices can never book the same period twice.
export async function runRecurring(rules, accounts) {
  let ran = 0
  for (let r of rules) {
    if (!r.nextDate || r.nextDate > today() || r.paused) continue
    if (!accounts.some(a => a.id === r.accountId)) continue
    ran += await runTransaction(db, async tx => {
      const snap = await tx.get(ref('recurring', r.id))
      const rule = snap.data()
      let d = rule?.nextDate, n = 0
      if (!d || rule.paused) return 0
      r = { ...r, ...rule, anchorDay: rule.anchorDay || Number(d.slice(8, 10)) } // book what the rule says now; pin the day so 31st rules don't drift to 28th
      const as = await tx.get(ref('accounts', r.accountId)) // the rule's account now (it may have been changed on another device)
      if (!as.exists()) return 0
      const acc = { id: as.id, ...as.data() }
      while (d <= today() && n < 60) {
        const income = r.type === 'income'
        tx.set(ref(income ? 'credits' : 'expenses'), income
          ? { source: r.name, amount: num(r.amount), date: d, accountId: acc.id, note: `Auto: ${r.name}`, tags: [], isRecurring: true, frequency: r.frequency, incomeCategory: r.incomeCategory || 'other', accountName: acc.name, createdAt: now() }
          : { name: r.name, amount: num(r.amount), date: d, accountId: acc.id, category: r.category || 'other', customCategoryName: '', note: `Auto: ${r.name}`, tags: [], isRecurring: true, frequency: r.frequency, createdAt: now() })
        tx.update(ref('accounts', acc.id), { balance: increment((income ? 1 : -1) * num(r.amount)) })
        d = nextDate(d, r.frequency, r.anchorDay); n++
      }
      tx.update(ref('recurring', r.id), { nextDate: d, anchorDay: r.anchorDay })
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

// d is what the screens show (foreign money converted, live prices): save the stored units, or a restore would turn yen into rupees.
export const backupAll = d => JSON.stringify({ app: 'AK-Vault', version: 12, exportedAt: now(), data: Object.fromEntries(COLLECTIONS.map(c => [c, storedRows(c, d[c])])) }, null, 1)
// Replaces the vault with the backup (merging would rewind recurring dates and re-book bills).
export async function restoreAll(json, current = {}) {
  const { app, data } = JSON.parse(json)
  if (app !== 'AK-Vault' || !data) throw new Error('Not an AK Vault backup')
  const keep = new Set(COLLECTIONS.flatMap(c => (data[c] || []).map(d => c + '/' + d.id)))
  const ops = [...COLLECTIONS.flatMap(c => (current[c] || []).filter(d => !keep.has(c + '/' + d.id)).map(d => b => b.delete(ref(c, d.id)))),
    ...COLLECTIONS.flatMap(c => (data[c] || []).filter(d => d.id).map(({ id, ...rest }) => b => b.set(ref(c, id), rest)))]
  for (let i = 0; i < ops.length; i += 450) { const b = writeBatch(db); ops.slice(i, i + 450).forEach(f => f(b)); await b.commit() }
  return ops.length
}

// Live exchange rates + crypto prices, cached for an hour (works offline with the last copy).
export function useRates(base, cryptoIds) {
  const key = `ak_rates_${base}`, ids = [...new Set(cryptoIds)].sort().join(',')
  const [rates, setRates] = useState(() => { try { return JSON.parse(localStorage.getItem(key)) } catch { return null } })
  useEffect(() => {
    if (rates && rates.ids === ids && Date.now() - rates.at < 36e5) return
    let live = true
    Promise.all([
      fetch(`https://open.er-api.com/v6/latest/${base}`, { signal: AbortSignal.timeout(8000) }).then(r => r.json()).then(j => j.rates).catch(() => rates?.fx),
      ids ? fetch(`https://api.coingecko.com/api/v3/simple/price?ids=${ids}&vs_currencies=${base.toLowerCase()}`, { signal: AbortSignal.timeout(8000) }).then(r => r.json())
        .then(j => Object.fromEntries(Object.entries(j).map(([k, v]) => [k, v[base.toLowerCase()]]))).catch(() => rates?.crypto) : {},
    ]).then(([fx, crypto]) => {
      if (!live || !fx) return
      const r = { fx, crypto: crypto || {}, ids, at: Date.now() }
      setRates(r); try { localStorage.setItem(key, JSON.stringify(r)) } catch { }
    })
    return () => { live = false }
  }, [base, ids]) // eslint-disable-line
  return rates
}

// Rename a profile, or merge it into another by giving that one's name. ids: entries currently in it.
export async function renameProfile(ids, to) {
  const ops = ids.map(([c, id]) => b => b.update(ref(c, id), { for: to }))
  for (let i = 0; i < ops.length; i += 450) { const b = writeBatch(db); ops.slice(i, i + 450).forEach(f => f(b)); await b.commit() }
  return ops.length
}
