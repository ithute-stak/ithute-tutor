"use client"

import {useEffect,useRef,useState} from "react"
import api from "@/lib/axios-setup"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import {config,field,Load,muted,panel} from "./portal-controls"
import {failure} from "./school-services"
import {Button} from "./ui/button"

const path="/api/finance/operations"
export type Offer={providers:string[],version:string,currency:string}
type Policy={school_id:string,version:string|null,providers:string[],sandbox:boolean,automatic:boolean,
  offsets:number[],hour:number,message:string,statements:boolean,export:boolean,debit:string,credit:string}
type Transaction={id:string,at:string,provider:string,reference:string,number:string,status:string,
  amount:string,reported:string,currency:string}
type Data={settings:Policy,transactions:Transaction[],before:number|null}

export function Sandbox({offer,student,invoice,amount}:{offer:Offer,student:string,invoice:string,amount:string}){
  const {workspace}=useSchoolWorkspace()
  const [busy,setBusy]=useState(false)
  const [message,show]=useState("")
  const request=useRef("")
  return <details className="mt-4 rounded-xl bg-secondary p-4 text-sm">
    <summary className="cursor-pointer font-semibold">Test checkout · {offer.currency} {amount}</summary>
    <p className="my-3">Sandbox only. No money will move and the balance will stay unchanged.</p>
    <form className="grid gap-3" onChange={()=>{request.current="";show("")}} onSubmit={async e=>{
      e.preventDefault()
      if(!workspace||busy)return
      const school=workspace.school.id
      const form=new FormData(e.currentTarget)
      request.current ||= crypto.randomUUID()
      setBusy(true)
      try{
        const {data}=await api.post(path+"/checkout",{school_id:school,student,invoice,amount,
          provider:form.get("provider"),scenario:form.get("scenario"),version:offer.version,
          currency:offer.currency,request:request.current},config(school))
        show("Test result · "+data.status+" · "+data.id)
      }catch(error){show(failure(error))}finally{setBusy(false)}
    }}>
      <label>Provider<select disabled={busy} className={field} name="provider">{offer.providers.map(p=><option key={p}>{p}</option>)}</select></label>
      <label>Simulated response<select disabled={busy} className={field} name="scenario">
        <option value="approved">Approved</option><option value="declined">Declined</option>
        <option value="cancelled">Cancelled</option><option value="mismatch">Amount mismatch</option>
      </select></label>
      <Button disabled={busy}>Run test</Button>
      <p className="wrap-anywhere" role="status">{message}</p>
    </form>
  </details>
}

export function PaymentOperations({school}:{school:string}){
  const [data,setData]=useState<Data>()
  const [error,fail]=useState("")
  const [busy,setBusy]=useState(false)
  const [revision,refresh]=useState(0)
  const [cursor,page]=useState<number>()
  const [notice,show]=useState("")
  useEffect(()=>{
    const abort=new AbortController()
    api.get<Data>(path,{...config(school),params:{before:cursor},signal:abort.signal}).then(r=>{
      if(!abort.signal.aborted){setData(r.data);fail("")}
    }).catch(e=>{if(!abort.signal.aborted)fail(failure(e))})
    return ()=>abort.abort()
  },[revision,school,cursor])
  async function run(task:()=>Promise<void>){
    if(busy)return
    setBusy(true);fail("");show("")
    try{await task()}catch(e){fail(failure(e))}finally{setBusy(false)}
  }
  if(!data)return <Load error={error} reload={()=>refresh(n=>n+1)}/>
  const s=data.settings
  return <div className="space-y-4 wrap-anywhere">
    <div role="status">{error||notice}</div>
    <form key={s.version} className={panel} onSubmit={e=>{
      e.preventDefault()
      const form=new FormData(e.currentTarget)
      const value=(key:string)=>String(form.get(key)??"").trim()
      const providers=value("providers").split("\n").map(v=>v.trim()).filter(Boolean)
      const days=value("offsets").split(",").map(v=>v.trim()).filter(Boolean)
      if(days.some(d=>!/^[-+]?\d+$/.test(d)))return fail("Use whole days separated by commas.")
      void run(async()=>{
        const result=await api.put<Policy>(path,{school_id:school,version:s.version,providers,
          sandbox:form.has("sandbox"),automatic:form.has("automatic"),offsets:days.map(Number),
          hour:Number(value("hour")),message:value("message"),statements:form.has("statements"),export:form.has("export"),
          debit:value("debit"),credit:value("credit")},config(school))
        setData({...data,settings:result.data});show("School payment settings saved.")
      })
    }}>
      <fieldset disabled={busy} className="grid min-w-0 gap-4 md:grid-cols-2">
        <legend className="mb-3 text-lg font-semibold">Guardian reminders</legend>
        <label>Days relative to due date<input className={field} name="offsets" placeholder="-3, 0, 1" defaultValue={s.offsets.join(", ")}/>
          <span className={muted}>Negative days are early, zero is due today, positive days are overdue. Leave blank to disable.</span></label>
        <label>Send from this hour (school time)<input required className={field} type="number" name="hour" min={0} max={23} defaultValue={s.hour}/></label>
        <label className="md:col-span-2">Extra text for portal notifications<input className={field} name="message" maxLength={250} defaultValue={s.message}/></label>
      </fieldset>
      <fieldset disabled={busy} className="grid min-w-0 gap-3 border-t pt-4">
        <legend className="text-lg font-semibold">Payment providers</legend>
        <p className={muted}>Use public payment method names only. Test checkout requires invoice access and simulates responses locally.</p>
        <label>Provider names, one per line<textarea className={field} name="providers" defaultValue={s.providers.join("\n")}/></label>
        <label><input type="checkbox" name="statements" defaultChecked={s.statements}/> Allow statement comparison with posted receipts</label>
        <label><input type="checkbox" name="sandbox" defaultChecked={s.sandbox}/> Offer test checkout on outstanding invoices</label>
        <label><input type="checkbox" name="automatic" defaultChecked={s.automatic}/> Automatically reconcile simulated settlements</label>
      </fieldset>
      <fieldset disabled={busy} className="grid min-w-0 gap-3 border-t pt-4 md:grid-cols-2">
        <legend className="text-lg font-semibold">Posted receipt ledger</legend>
        <label className="md:col-span-2"><input type="checkbox" name="export" defaultChecked={s.export}/> Allow CSV downloads of real receipts in school currency</label>
        <label>Debit account<input className={field} name="debit" defaultValue={s.debit}/></label>
        <label>Credit account<input className={field} name="credit" defaultValue={s.credit}/></label>
      </fieldset>
      <div className="flex flex-wrap gap-3">
        <Button disabled={busy}>Save settings</Button>
        {s.export&&<Button type="button" disabled={busy} variant="outline" onClick={()=>run(async()=>{
          const r=await api.get(path+"/receipts.csv",{...config(school),responseType:"blob"})
          const a=document.createElement("a")
          a.href=URL.createObjectURL(r.data);a.download="receipt-ledger.csv";a.click()
          setTimeout(()=>URL.revokeObjectURL(a.href),30000)
        })}>Download ledger</Button>}
      </div>
    </form>
    {s.statements&&<Compare key={s.version} settings={s}/>}
    <section className={panel}>
      <div className="flex flex-wrap items-center justify-between gap-3"><h2 className="text-lg font-semibold">Test transactions</h2>
        <Button disabled={busy} variant="outline" onClick={()=>{page(undefined);refresh(n=>n+1)}}>Latest</Button></div>
      {!data.transactions.length&&<p className={muted}>No sandbox activity yet.</p>}
      {data.transactions.map(t=><article key={t.id} className="space-y-2 border-t pt-3 text-sm">
        <strong>{t.number} · {t.provider} · {t.status}</strong>
        <p>{t.currency} {t.amount} expected · {t.reported} reported</p>
        <p className={muted}>{new Date(t.at).toLocaleString()} · {t.reference}</p>
        {t.status==="pending"&&<Button disabled={busy} onClick={()=>run(async()=>{
          const r=await api.post(path+"/"+t.id+"/reconcile",{school_id:school},config(school))
          show("Review complete · "+r.data.status);refresh(n=>n+1)
        })}>Reconcile</Button>}
      </article>)}
      {data.before&&<Button variant="outline" onClick={()=>page(data.before!)}>Older transactions</Button>}
    </section>
  </div>
}

function Compare({settings}:{settings:Policy}){
  const [results,set]=useState<{reference:string,status:string,receipt:string|null}[]>([])
  const [error,fail]=useState("")
  const [busy,start]=useState(false)
  return <form className={panel} onChange={()=>set([])} onSubmit={async e=>{
    e.preventDefault()
    const form=new FormData(e.currentTarget)
    start(true);fail("");set([])
    try{
      const {data}=await api.post(path+"/statement",{school_id:settings.school_id,provider:form.get("provider"),
        rows:form.get("rows")},config(settings.school_id))
      set(data)
    }catch(e){fail(failure(e))}finally{start(false)}
  }}>
    <h2 className="text-lg font-semibold">Compare a provider statement</h2>
    <p className={muted}>Paste up to 1,000 CSV rows with the header shown. Use the payment method recorded on receipts. This check leaves balances unchanged.</p>
    <label className="block">Provider<select className={field} name="provider" disabled={busy}>
      {settings.providers.map(p=><option key={p}>{p}</option>)}</select></label>
    <textarea aria-label="Statement CSV" className={field} placeholder="reference,amount,currency" rows={4} name="rows" maxLength={100000} required disabled={busy}/>
    <Button disabled={busy}>Compare receipts</Button>
    {error&&<p role="alert">{error}</p>}
    {results.length>0&&<div role="status">
      <strong>{results.filter(r=>r.receipt).length} of {results.length} matched</strong>
      <div className="max-h-72 overflow-auto">{results.map((r,i)=><p className="border-t py-2 text-sm" key={i}>{r.reference} · {r.status} {r.receipt}</p>)}</div>
    </div>}
  </form>
}
