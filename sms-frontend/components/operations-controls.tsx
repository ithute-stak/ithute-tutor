"use client"

import {useEffect, useState} from "react"
import {toast} from "sonner"
import api from "@/lib/axios-setup"
import {config, field, panel} from "./portal-controls"
import {failure} from "./school-services"
import {SuitePanel, type Suite, type Section, type Selection} from "./operations-suite"
import {Button} from "./ui/button"

type Policy = {
  school_id:string; revision:number; loan_limit:number|null; loan_days:number|null
  renewals:number; block_overdue:boolean; reorder:number|null; seats:Record<string,number>
  stock:boolean; transfers:boolean; maintenance:boolean
  hold_days:number|null; hold_limit:number|null; trips:string[]; labels:string
  preventive:boolean; depreciation:boolean; custody:boolean; purchasing:boolean; separate_approval:boolean; reports:boolean
}
const labels = {receive:"Receive stock",issue:"Issue stock",transfer:"Move asset",repair:"Open maintenance",complete:"Complete maintenance"}
type Action = keyof typeof labels
type Asset = {
  id:string; code:string; name:string; quantity:number; version:number; low:boolean
  location:string|null; ticket:{reason:string;due:string}|null
}
export type Desk = {
  suite:Suite
  school_id:string; policy:Policy|null; today:string; actions:Action[]
  routes?:{id:string;name:string;used:number;seats:number|null}[]
  loans?:{id:string;title:string;learner:string|null;due:string;remaining:number}[]
  assets?:Asset[]
  history?:{at:string;item:string;version:number;kind:Action;code:string;reason:string;
    previous_quantity:number;quantity:number;location:string|null;previous_location:string|null}[]
}
export type Save = (path:string, body:object, post?:boolean)=>Promise<void>
const base="/api/operations/"
const grid="grid gap-4 sm:grid-cols-2 xl:grid-cols-3"
const small="text-sm text-muted-foreground"

function Settings({rules,routes,save}:{rules:Policy;routes:Desk["routes"];save:Save}){
  const numbers = {loan_limit:"Books per learner",loan_days:"Days from checkout or renewal",renewals:"Renewals per loan",reorder:"Low stock at or below",hold_days:"Reservation days including today",hold_limit:"Reservations per learner"}
  const switches = {block_overdue:"Block lending and renewal for overdue borrowers",stock:"Receive and issue stock",transfers:"Move assets between locations",maintenance:"Open maintenance jobs",
    preventive:"Preventive schedules", custody:"Individual asset assignments",depreciation:"Straight-line depreciation",
    purchasing:"Purchase orders",separate_approval:"Require a different order approver",reports:"Operational reports and CSV downloads"}
  return <details className={panel}>
    <summary className="cursor-pointer font-semibold">School rules</summary>
    <form className="space-y-4" onSubmit={e=>{
      e.preventDefault()
      const form=new FormData(e.currentTarget)
      const number=(key:string)=>form.get(key)?Number(form.get(key)):null
      const seats=Object.fromEntries((routes??[]).filter(r=>form.get(r.id)).map(r=>[r.id,number(r.id)]))
      void save("controls",{school_id:rules.school_id,revision:rules.revision,seats,labels:form.get("labels"),
        trips:String(form.get("trips")).split("\n").map(t=>t.trim()).filter(Boolean),
        ...Object.fromEntries(Object.keys(numbers).map(k=>[k,number(k)])),
        ...Object.fromEntries(Object.keys(switches).map(k=>[k,form.has(k)]))})
    }}>
      <p className={small}>Leave optional limits blank to remove them. Zero renewals disables extensions. Low stock alerts apply to every asset in this school.</p>
      <div className={grid}>{(Object.keys(numbers) as (keyof typeof numbers)[]).map(k=>
        <label key={k}>{numbers[k]}<input className={field} type="number" name={k} required={k==="renewals"}
          min={k==="reorder"||k==="renewals"?0:1} max={k==="loan_days"||k==="hold_days"?3650:undefined} defaultValue={rules[k]??""}/></label>)}
        <label>Barcode format<select className={field} name="labels" defaultValue={rules.labels}>
          <option value="off">Disabled</option><option value="Code128">Code 128</option><option value="QR">QR code</option>
        </select></label>
        <label>Trip names, one per line<textarea className={field} name="trips" defaultValue={rules.trips.join("\n")}/></label>
        {routes?.map(r=><label key={r.id}>Seats · {r.name}<input type="number" className={field} name={r.id} min={Math.max(1,r.used)} defaultValue={r.seats??""}/></label>)}
      </div>
      <div className={grid}>{(Object.keys(switches) as (keyof typeof switches)[]).map(k=>
        <label key={k}><input type="checkbox" defaultChecked={rules[k]} name={k}/> {switches[k]}</label>)}</div>
      <p className={small}>Leave reservation days or trip names blank to disable new entries. Enable stock receipts to receive orders. Only school leadership can approve purchases.</p>
      <Button>Save school rules</Button>
    </form>
  </details>
}

function AssetCard({item,data,save}:{item:Asset;data:Desk;save:Save}){
  const actions:Action[]=item.ticket?["complete"]:data.actions
  const [kind,setKind]=useState(actions[0])
  return <article className={panel}>
    <div><p className={small}>{item.code} · {item.location||"Location unset"}</p>
      <h4 className="font-semibold">{item.name} · {item.quantity} on hand</h4>
      {item.low&&<strong className="text-amber-700 dark:text-amber-300">Low stock</strong>}</div>
    {item.ticket&&<div className="rounded-lg bg-muted p-3 text-sm"><b>{item.ticket.due<data.today?"Overdue":"Maintenance due"} · {item.ticket.due}</b><p>{item.ticket.reason}</p></div>}
    {actions.length>0&&<details>
      <summary className="cursor-pointer font-medium">{item.ticket?"Close job":"Record activity"}</summary>
      <form className="mt-3 space-y-3" onSubmit={e=>{
        e.preventDefault()
        const f=new FormData(e.currentTarget)
        void save("assets/"+item.id+"/activity",{school_id:data.school_id,version:item.version,expected:item.quantity,
          kind,reason:f.get("reason"),units:f.has("units")?Number(f.get("units")):null,due:f.get("due"),destination:f.get("destination")},true)
      }}>
        <label>Action<select value={kind} className={field} onChange={e=>setKind(e.target.value as Action)}>
          {actions.map(k=><option key={k} value={k}>{labels[k]}</option>)}</select></label>
        {(kind==="receive"||kind==="issue")&&<label>Units<input className={field} name="units" type="number" required min={1} max={kind==="issue"?item.quantity:undefined}/></label>}
        {kind==="transfer"&&<label>New location for all units<input className={field} name="destination" required maxLength={160}/></label>}
        {kind==="repair"&&<label>Due date for all units<input className={field} type="date" name="due" required/><span className={small}>Stock changes pause until the job is complete.</span></label>}
        <label>Reason or job notes<textarea className={field} required name="reason" maxLength={300}/></label>
        <Button>{labels[kind]}</Button>
      </form>
    </details>}
  </article>
}

export function OperationsControls({school}:{school:string}){
  const [data,setData]=useState<Desk>()
  const [reload,setReload]=useState(0)
  const [error,setError]=useState("")
  const [busy,setBusy]=useState(false)
  useEffect(()=>{
    const controller=new AbortController()
    api.get<Desk>(base+"controls",{...config(school),signal:controller.signal}).then(({data})=>{
      if(data.school_id!==school) throw new Error("Reopen the selected school")
      if(!controller.signal.aborted) setData(data)
    }).catch(e=>{if(!controller.signal.aborted)setError(failure(e))})
    return ()=>controller.abort()
  },[school,reload])
  function refresh(){
    setData(undefined)
    setError("")
    setReload(i=>i+1)
  }
  const save:Save=async(path,body,post=false)=>{
    setBusy(true)
    setError("")
    try{
      if(post) await api.post(base+path,body,config(school))
      else await api.put(base+path,body,config(school))
      toast.success("Saved")
      refresh()
    }catch(e){setError(failure(e));toast.error(failure(e))}
    finally{setBusy(false)}
  }
  const [selection,choose]=useState<Selection>({})
  const [section,setSection]=useState<Section>("Overview")
  const [query,setQuery]=useState("")
  const [filter,setFilter]=useState("all")
  const assets=data?.assets?.filter(a=>
    (filter==="all"||(filter==="low"?a.low:a.ticket))&&
    [a.name,a.code,a.location].join(" ").toLowerCase().includes(query.trim().toLowerCase()))
  return <fieldset disabled={busy} className="min-w-0 space-y-5 [overflow-wrap:anywhere]">
    <div className="flex items-center justify-between"><h2 className="text-xl font-semibold">Service desk</h2>
      <Button variant="outline" onClick={refresh}>Refresh desk</Button></div>
    {error&&<p role="alert" className="text-destructive">{error}</p>}
    {!data&&!error&&<p role="status">Loading records…</p>}
    {data?.policy&&<Settings rules={data.policy} routes={data.routes} save={save}/>}
    {data?.suite&&<SuitePanel data={data} save={save} section={section} select={setSection} selection={selection} choose={choose}/>}
    {section==="Overview"&&<>
    {data?.routes&&<section className={panel}>
      <h3 className="font-semibold">Route occupancy</h3>
      {!data.routes.length&&<p className={small}>Add a route under Transport to assign seats.</p>}
      <div className={grid}>{data.routes.map(r=><div key={r.id}>
        <b>{r.name}</b><p className={small}>{r.used} assigned · {r.seats===null?"No limit":(r.seats-r.used)+" seats left"}</p>
        {r.seats&&<progress aria-label={r.name} className="w-full accent-primary" value={r.used} max={r.seats}/>}
      </div>)}</div>
    </section>}
    {data?.loans&&<section className={panel}>
      <h3 className="font-semibold">Open loans · {data.loans.length}</h3>
      {data.loans.map(l=><div key={l.id} className="flex flex-wrap items-end justify-between gap-3 border-t pt-3">
        <div><b>{l.title}</b><p>{l.learner||"Inactive enrolment"}</p>
          <p className={small}>Due {new Date(l.due).toLocaleString()} · {l.remaining} renewals left</p></div>
        {l.learner&&l.remaining>0&&<form className="flex min-w-0 flex-wrap items-end gap-2" onSubmit={e=>{
          e.preventDefault()
          const due=new FormData(e.currentTarget).get("due")
          void save("library/loans/"+l.id+"/renew",{school_id:school,due_at:new Date(String(due)).toISOString()})
        }}><label className="min-w-0">New return date<input type="datetime-local" className={field} required name="due"/></label>
          <Button>Renew</Button></form>}
      </div>)}
    </section>}
    {data&&assets&&<>
      <h3 className="font-semibold">Stock and maintenance · {assets.length}</h3>
      <div className={grid}>
        <input className={field} type="search" aria-label="Search assets" placeholder="Name, code or location" value={query} onChange={e=>setQuery(e.target.value)}/>
        <select className={field} aria-label="Asset status" value={filter} onChange={e=>setFilter(e.target.value)}>
          <option value="all">All assets</option><option value="low">Low stock</option><option value="repair">Under maintenance</option>
        </select>
      </div>
      {!assets.length&&<p className={small}>No matching assets.</p>}
      <div className={grid}>{assets.map(a=><AssetCard key={a.id} item={a} data={data} save={save}/>)}</div>
      <section className={panel}><h3 className="font-semibold">Recent activity</h3>
        {!data.history?.length&&<p className={small}>Stock movements, transfers and maintenance will appear here.</p>}
        {data.history?.map(h=><div key={h.item+h.version} className="border-t pt-3">
          <p><b>{h.code} · {labels[h.kind]}</b> · {h.reason}</p>
          <p className={small}>{new Date(h.at).toLocaleString()} · {h.kind==="transfer"?
            (h.previous_location||"Unset")+" → "+h.location:h.previous_quantity+" → "+h.quantity+" units"}</p>
        </div>)}
      </section>
    </>}
    </>}
  </fieldset>
}
