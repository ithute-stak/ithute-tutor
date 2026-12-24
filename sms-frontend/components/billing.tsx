"use client"

import {useEffect,useState,type FormEvent} from "react"
import api from "@/lib/axios-setup"
import {Button} from "./ui/button"
import {FormDialog} from "./ui/form-dialog"
import {config,field,Load,muted,panel} from "./portal-controls"
import {failure} from "./school-services"
import {Summary,type Catalog,type Draft} from "./fee-planning"

const base="/api/finance/batches"
const flex="flex flex-wrap items-center gap-2"
type Policy={strict:boolean,enabled:boolean,scheduled:boolean,credit:string,version:string|null}
type Learner={placement:string,name:string,number:string,room:string,grade:string,grade_id:string,status:string,
  version:string|null,plan:{name?:string,draft?:string,revision?:number,reason?:string,reduction?:string,summary?:Draft["preview"]},
  issue:string,credit:string,outstanding:string,amount:string,apply:string,open:{number:string,balance:string,due:string}[]}
type Outcome={operation:string,rows:{placement:string,name:string,number:string,issue:string,invoices?:string[],credit?:string}[]}
type Desk={policy:Policy,rows:Learner[],currency:string,history:{id:string,saved_at:string,data:Outcome}[]}
type Props={school:string,admin:boolean}
type Year=Catalog["years"][number]
type Report={currency:string,today:string,received:string,totals:Record<string,string>,
  rows:{invoice:string,name:string,number:string,due:string,status:string,billed:string,allocated:string,credits:string,balance:string,overdue:string}[]}

function useData<T>(school:string,url:string){
  const [data,set]=useState<T>()
  const [error,fail]=useState("")
  const [revision,refresh]=useState(0)
  useEffect(()=>{
    const c=new AbortController()
    api.get<T>(url,{...config(school),signal:c.signal}).then(r=>{
      if(!c.signal.aborted)set(r.data)
    }).catch(e=>{if(!c.signal.aborted)fail(failure(e))})
    return ()=>c.abort()
  },[school,url,revision])
  return {data,error,reload:()=>{set(undefined);fail("");refresh(v=>v+1)}}
}

function Collections({year,school}:{year:Year,school:string}){
  const [report,set]=useState<Report>()
  const [busy,wait]=useState(false)
  const [error,fail]=useState("")
  const [search,filter]=useState("")
  const [status,choose]=useState("")
  async function run(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    wait(true);fail("");set(undefined)
    try{
      const params=Object.fromEntries(new FormData(e.currentTarget))
      set((await api.get(base+"/collections",{...config(school),params})).data)
    }catch(e){fail(failure(e))}finally{wait(false)}
  }
  return <section className={panel}>
    <h3 className="font-semibold">School collections</h3>
    <form className={flex} onSubmit={run} onChange={()=>set(undefined)}>
      <label>From<input className={field} required type="date" name="start" defaultValue={year.start}/></label>
      <label>Through<input className={field} required type="date" name="end" defaultValue={year.end}/></label>
      <Button disabled={busy}>Run report</Button>
    </form>
    {error&&<p role="alert">{error}</p>}
    {report&&<>
      <p className={muted}>Receipts recorded in this period · {report.currency} {report.received}</p>
      <p>Invoices due in the period · balances as of {report.today}</p>
      <dl className="grid gap-2 sm:grid-cols-3">
        {Object.entries(report.totals).map(([label,value])=><div className="rounded-xl bg-secondary p-3" key={label}>
          <dt className="capitalize">{label==="credits"?"Of which credit":label}</dt>
          <dd className="font-semibold tabular-nums">{report.currency} {value}</dd>
        </div>)}
      </dl>
      <p className={muted}>Credit is included in allocations and tracked separately from this release onward. Filters below only change the invoice list.</p>
      <input className={field} aria-label="Find invoice" placeholder="Learner or invoice" value={search} onChange={e=>filter(e.target.value)}/>
      <select className={field} aria-label="Invoice status" value={status} onChange={e=>choose(e.target.value)}>
        <option value="">All invoices</option><option value="late">Overdue balances</option>
        {[...new Set(report.rows.map(r=>r.status))].map(s=><option key={s}>{s}</option>)}
      </select>
      {report.rows.filter(r=>(!status||(status==="late"?Number(r.overdue)>0:r.status===status))&&
        [r.name,r.number,r.invoice].join(" ").toLowerCase().includes(search.trim().toLowerCase())).map(r=>
        <details key={r.invoice} className="border-t py-3">
          <summary className="cursor-pointer">{r.name} · {r.number} · {r.due} · {r.status} · Balance {r.balance}</summary>
          <p>{r.invoice} · Billed {r.billed} · Allocated {r.allocated} · Credit {r.credits} · Overdue {r.overdue}</p>
        </details>)}
      {!report.rows.length&&<p>No invoices due in this period.</p>}
    </>}
  </section>
}

function Outcomes({value}:{value:Outcome}){
  return <div className="space-y-2">
    {value.rows.map(r=><p key={r.placement} className="border-t py-2">{r.name} · {r.number} · {r.issue||
      ((value.operation==="credit"?"Credit applied to ":"Issued ")+r.invoices?.join(", ")+" · Credit "+r.credit)}</p>)}
  </div>
}

function DeskView({school,admin,year,catalog}:{year:Year,catalog:Catalog}&Props){
  const {data,error,reload}=useData<Desk>(school,base+"?year="+year.id)
  const [task,choose]=useState("Learner plans")
  const [search,filter]=useState("")
  const [selected,select]=useState<string[]>([])
  const [target,edit]=useState<Learner>()
  const [draft,pick]=useState("")
  const [action,change]=useState("assigned")
  const [review,show]=useState<{id:string,rows:Learner[],total:string,applied:string,eligible:number,policy:Policy}>()
  const [outcome,result]=useState<Outcome>()
  const [busy,wait]=useState(false)
  const [issue,fail]=useState("")
  const [message,notify]=useState("")
  if(!data)return <Load error={error} reload={reload}/>
  const desk=data
  const policy=desk.policy
  const credits=task==="Allocate credit"
  const bulk=credits||task==="Bulk invoices"
  const matches=desk.rows.filter(r=>(task!=="Exceptions"||(r.issue&&r.issue!=="Issued"))&&
    [r.name,r.number,r.grade,r.room,r.issue].join(" ").toLowerCase().includes(search.trim().toLowerCase()))
  const plans=catalog.drafts.filter(d=>d.plan.grade===target?.grade_id&&d.plan.year===year.id)
  const current=plans.find(d=>d.id===draft)
  function close(){edit(undefined);show(undefined);fail("")}
  function reset(){close();select([]);result(undefined);notify("");filter("")}
  async function write(path:string,body:object){
    wait(true);fail("");notify("")
    try{
      const res=await api.request({url:base+"/"+path,method:path==="plan"||path==="policy"?"put":"post",
        ...config(school),data:{...body,school_id:school}})
      if(path==="preview"){show(res.data);return}
      reset()
      if(path==="post")result(res.data)
      else notify(path==="policy"?"School billing settings saved.":"Learner plan updated.")
      reload()
    }catch(e){fail(failure(e))}finally{wait(false)}
  }
  function assign(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    if(!target)return
    const form=new FormData(e.currentTarget)
    void write("plan",{placement:target.placement,version:target.version,state:action,reason:form.get("reason"),
      ...(action==="assigned"&&current?{draft:current.id,revision:current.revision,reduction:form.get("discount")}:{})})
  }
  return <div className="space-y-4 [overflow-wrap:anywhere]">
    <label className="block">Billing task<select className={field} disabled={busy} value={task} onChange={e=>{reset();choose(e.target.value)}}>
      {["Learner plans","Bulk invoices","Exceptions","Allocate credit","Batch history","Collections",...(admin?["School billing settings"]:[])].map(t=><option key={t}>{t}</option>)}
    </select></label>
    {message&&<p role="status">{message}</p>}
    {issue&&!target&&!review&&<p role="alert">{issue}</p>}
    {outcome&&<div className={panel}><h3 className="font-semibold">Batch result</h3><Outcomes value={outcome}/></div>}
    {task==="Collections"?<Collections school={school} year={year}/>:
    task==="School billing settings"&&admin?<form className={panel} onSubmit={e=>{
      e.preventDefault()
      const f=new FormData(e.currentTarget)
      void write("policy",{version:policy.version,enabled:f.has("enabled"),strict:f.has("strict"),scheduled:f.has("scheduled"),credit:f.get("credit")})
    }}>
      <h3 className="font-semibold">Settings for all academic years at this school</h3>
      <label className="block"><input type="checkbox" name="enabled" defaultChecked={policy.enabled}/> Enable reviewed invoice and credit batches</label>
      <label className="block"><input type="checkbox" name="scheduled" defaultChecked={policy.scheduled}/> Include reserved placements before the year begins</label>
      <label className="block"><input type="checkbox" name="strict" defaultChecked={policy.strict}/> Stop the entire batch if any learner has an exception</label>
      <label className="block">Credit on learner plans<select name="credit" className={field} defaultValue={policy.credit}>
        <option value="manual">Review separately</option><option value="automatic">Apply on issue and receipt</option>
      </select></label>
      <p className={muted}>These settings do not run a batch. Existing grade plans keep their receipt rules.</p>
      <Button disabled={busy}>Save billing settings</Button>
    </form>:task==="Batch history"?<section className={panel}>
      {!desk.history.length&&<p>No batches have been posted.</p>}
      {desk.history.map(h=><details key={h.id}><summary className="cursor-pointer">{new Date(h.saved_at).toLocaleString()} · {h.data.operation} · {h.data.rows.length} learners</summary>
        <Outcomes value={h.data}/>
        {h.data.rows.some(r=>r.issue)&&<Button variant="outline" onClick={()=>{
          reset()
          choose(h.data.operation==="credit"?"Allocate credit":"Bulk invoices")
          select(h.data.rows.filter(r=>r.issue).map(r=>r.placement))
        }}>Select exceptions for review</Button>}
      </details>)}
    </section>:<section className={panel}>
      <p className={muted}>{desk.currency} · {policy.enabled?"Posting enabled":"Preview only"} · {policy.credit==="automatic"?"Automatic credit":"Manual credit"}</p>
      {credits&&<p>Apply available school credit to outstanding invoices overlapping this year, earliest due first. No new payment is recorded.</p>}
      <input className={field} aria-label="Find learners" placeholder="Name, admission number, grade, class or issue" value={search} onChange={e=>filter(e.target.value)}/>
      {bulk&&<div className={flex}>
        <Button variant="outline" onClick={()=>select(matches.map(r=>r.placement))}>Select filtered</Button>
        <Button variant="outline" onClick={()=>select([])}>Clear</Button>
        <Button disabled={busy||!selected.length} onClick={()=>void write("preview",{year:year.id,placements:selected,operation:credits?"credit":"invoice"})}>Preview ({selected.length})</Button>
      </div>}
      {!matches.length&&<p>No matching placements.</p>}
      {matches.map(r=><article key={r.placement} className="space-y-2 border-t py-3">
        <div className={flex}>
          {bulk&&<input className="size-5" type="checkbox" aria-label={"Select "+r.number} checked={selected.includes(r.placement)}
            onChange={e=>select(e.target.checked?[...selected,r.placement]:selected.filter(x=>x!==r.placement))}/>}
          <b>{r.name} · {r.number}</b><span>{r.grade} {r.room} · {r.status}</span>
        </div>
        <p>{r.plan.name&&r.plan.name+" · "+r.plan.summary?.net+" · "}{r.issue||"Ready"}</p>
        {r.plan.reason&&<p className={muted}>{r.plan.reason}</p>}
        <p className={muted}>Outstanding {r.outstanding} · Credit {r.credit}</p>
        {!bulk&&r.issue!=="Issued"&&<Button variant="outline" onClick={()=>{edit(r);change("assigned");pick(r.plan.draft??"")}}>Manage plan</Button>}
      </article>)}
    </section>}
    {target&&<FormDialog title="Learner fee plan" onDismiss={close} busy={busy} feedback={issue}>
      <form className="space-y-4" onSubmit={assign}>
        <p>{target.name} · {target.number} · {target.grade} · {year.name}</p>
        <label className="block">Decision<select className={field} value={action} onChange={e=>change(e.target.value)}>
          <option value="assigned">Assign or replace plan</option><option value="held">Hold billing</option><option value="released">Release to standard billing</option>
        </select></label>
        {action==="assigned"?<>
          <label className="block">Fee draft<select required className={field} value={draft} onChange={e=>pick(e.target.value)}>
            <option value="">Select a draft</option>{plans.map(d=><option key={d.id} value={d.id}>{d.plan.name} · v{d.revision} · {d.preview.net}</option>)}
          </select></label>
          {!plans.length&&<p>Create a fee draft for this grade and year in Fee planning.</p>}
          {current&&<Summary value={current.preview}/>}
          <label className="block">Additional learner discount ({desk.currency})<input name="discount" className={field} type="number" min="0" max={current?.preview.net} step=".01" required defaultValue={target.plan.reduction??"0"}/></label>
        </>:<p>The previous assignment will be replaced. {action==="released"?"Standard grade billing can resume.":"Assign a plan again to resume billing."}</p>}
        <label className="block">Reason for discount, hold or release<textarea className={field} name="reason" maxLength={400} required={action!=="assigned"} defaultValue={target.plan.reason}/></label>
        <p className={muted}>Assigning a plan replaces standard grade billing for this period. Review the adjusted schedule before posting.</p>
        <Button disabled={action==="assigned"&&!current}>Save decision</Button>
      </form>
    </FormDialog>}
    {review&&<FormDialog title={credits?"Review credits":"Review invoices"} onDismiss={close} busy={busy} feedback={issue}>
      <p className="font-semibold">{review.eligible} of {review.rows.length} eligible · {credits?"Outstanding":"Charges"} {desk.currency} {review.total} · Credit {desk.currency} {review.applied}</p>
      <p>{review.policy.strict?"Resolve or deselect all exceptions before posting.":"Only eligible learners will be processed. Review exceptions and retry them separately."}</p>
      {review.rows.map(r=><section key={r.placement} className="space-y-2 border-t pt-3">
        <b>{r.name} · {r.number}</b>
        {r.issue?<p>Skipped · {r.issue}</p>:<>
          {!credits&&r.plan.summary&&<Summary value={r.plan.summary}/>}
          {credits&&r.open.map(i=><p key={i.number}>{i.number} · {i.due} · {i.balance}</p>)}
          <p>Credit to apply · {desk.currency} {r.apply}</p>
        </>}
      </section>)}
      {review.policy.enabled?<Button disabled={!review.eligible||(review.policy.strict&&review.eligible!==review.rows.length)} onClick={()=>void write("post",{preview:review.id})}>{credits?"Apply reviewed credit":"Issue reviewed invoices"}</Button>:
        <p>Preview only. A school administrator can enable posting in School billing settings.</p>}
    </FormDialog>}
  </div>
}

export function Billing({school,admin}:Props){
  const {data,error,reload}=useData<Catalog>(school,"/api/finance/planning")
  const [id,select]=useState("")
  if(!data)return <Load error={error} reload={reload}/>
  const year=data.years.find(y=>y.id===id)
  return <section className="space-y-4 text-sm">
    <label className="block">Academic year<select className={field} value={id} onChange={e=>select(e.target.value)}>
      <option value="">Choose a school year</option>{data.years.map(y=><option key={y.id} value={y.id}>{y.name}</option>)}
    </select></label>
    {year&&<DeskView key={year.id} year={year} catalog={data} school={school} admin={admin}/>}
  </section>
}
