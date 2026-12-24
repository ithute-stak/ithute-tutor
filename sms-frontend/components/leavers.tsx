"use client"

import {useEffect,useState} from "react"
import api from "@/lib/axios-setup"
import {config,field,muted,panel} from "./portal-controls"
import {Button} from "./ui/button"
import {SchoolDownload} from "./school-download"
import {failure} from "./school-services"

const path="/academic/leavers"
const options={
  corrections:"Allow reviewed class corrections and reversals",
  course_transition:"Allow course assignments after rollover",
  fee_transition:"Allow fee plan assignments after rollover",
  ceremonies:"Enable graduation ceremonies and reservations",
  allow_departure:"Allow individual departures during year-end rollover",
  alumni:"Show graduates in the alumni register",
  leavers:"Show withdrawals and transfers",
  registrar:"Give registrars read access to enabled records and certificates",
  balances:"Let school administrators check outstanding invoices separately",
  certificates:"Allow leaving certificate downloads"
}
type Policy=Record<keyof typeof options,boolean>&{school_id:string,revision:number,title:string,note:string,signatory:string}
type Entry={verified:boolean,id:string,name:string,number:string,status:string,year:string|null,end:string}
type Data={policy:Policy,entries:Entry[],more:boolean}

function Outstanding({school,id}:{school:string,id:string}){
  const [message,show]=useState("")
  return <div><Button variant="outline" size="sm" onClick={async()=>{
    try{
      const {data}=await api.get<Record<string,string>>("/api"+path+"/"+id+"/balances",config(school))
      show(Object.entries(data).map(([code,value])=>code+" "+value).join(" · ")||"No outstanding invoices")
    }catch(e){show(failure(e))}
  }}>Check invoices</Button><p role="status" className={muted}>{message}</p></div>
}

export function Leavers({school,admin,changed}:{school:string,admin:boolean,changed?:()=>void}){
  const [data,set]=useState<Data>()
  const [error,fail]=useState("")
  const [busy,start]=useState(false)
  const [notice,show]=useState("")
  const [search,find]=useState({q:"",page:0})
  useEffect(()=>{
    const controller=new AbortController()
    api.get<Data>("/api"+path,{...config(school),params:search,signal:controller.signal}).then(r=>{
      if(!controller.signal.aborted){set(r.data);fail("")}
    }).catch(e=>{if(!controller.signal.aborted){fail(failure(e));set(undefined)}})
    return ()=>controller.abort()
  },[school,search])
  if(!data)return <p role="status">{error||"Loading school departures…"}</p>
  const policy=data.policy
  return <section className={panel+" wrap-anywhere"}>
    <h2 className="text-lg font-semibold">Leavers and alumni</h2>
    <p className={muted}>Closed enrolments appear here once the departure date arrives. Outstanding invoices have no effect on academic decisions.</p>
    {admin&&<details className="rounded-xl border p-4">
      <summary className="cursor-pointer font-semibold">Register settings</summary>
      <form key={policy.revision} onSubmit={async e=>{
        e.preventDefault()
        const f=new FormData(e.currentTarget)
        start(true);show("");fail("")
        try{
          const flags=Object.fromEntries(Object.keys(options).map(k=>[k,f.has(k)]))
          await api.put("/api"+path+"/policy",{...policy,...flags,title:f.get("title"),signatory:f.get("signatory"),note:f.get("note")},config(school))
          changed?.()
          show("School settings saved. Review any rollover decisions again before finalising.")
          set(undefined);find({q:"",page:0})
        }catch(e){fail(failure(e))}finally{start(false)}
      }}>
        <fieldset disabled={busy} className="mt-4 grid min-w-0 gap-3 text-sm">
          {Object.entries(options).map(([k,label])=><label key={k}><input type="checkbox" name={k} defaultChecked={policy[k as keyof typeof options]}/> {label}</label>)}
          <label>Certificate title<input className={field} name="title" required maxLength={40} defaultValue={policy.title}/></label>
          <label>Signatory name or role<input className={field} name="signatory" maxLength={80} defaultValue={policy.signatory}/></label>
          <label>Certificate note<textarea className={field} name="note" maxLength={300} defaultValue={policy.note}/></label>
          <p className={muted}>Saving reloads the rollover planner and clears unsaved decisions. Save a preview first if you need to resume later.</p>
          <Button className="justify-self-start">Save school settings</Button>
        </fieldset>
      </form>
    </details>}
    <p role="status">{error||notice}</p>
    {!policy.leavers&&!policy.alumni?<p>Both registers are disabled for this school.</p>:<>
      <form className="flex flex-wrap gap-2" onSubmit={e=>{
        e.preventDefault();find({q:String(new FormData(e.currentTarget).get("q")??""),page:0})
      }}>
        <input name="q" className={field+" flex-1 basis-48"} maxLength={100} defaultValue={search.q} aria-label="Name or admission number" placeholder="Name or admission number"/>
        <Button variant="outline">Search</Button>
      </form>
      {!data.entries.length&&<p>No matching school departures.</p>}
      {data.entries.map(r=><article key={r.id} className="flex flex-wrap items-center justify-between gap-3 border-t pt-4">
        <div><strong>{r.name}</strong><p className={muted}>{r.number} · {r.year} · {r.status} · {r.end}</p></div>
        {admin&&policy.balances&&r.verified&&<Outstanding school={school} id={r.id}/>}
        {policy.certificates&&r.verified&&<SchoolDownload url={path+"/"+r.id+"/certificate.pdf"} filename={"leaving-"+r.id} label="Leaving certificate"/>}
      </article>)}
      <div className="flex flex-wrap gap-2">
        {search.page>0&&<Button variant="outline" onClick={()=>find({...search,page:search.page-1})}>Previous</Button>}
        {data.more&&<Button variant="outline" onClick={()=>find({...search,page:search.page+1})}>Next</Button>}
      </div>
    </>}
  </section>
}
