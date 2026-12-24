"use client"

import {useEffect,useState} from "react"
import api from "@/lib/axios-setup"
import {Criteria,Monitor,Imports,controls,type ReadinessData} from "./readiness"
import {Button} from "./ui/button"
import {config,field,panel,muted,Load} from "./portal-controls"
import {failure} from "./school-services"

type Report=Record<string,string|number>
type Entry={revision:number,modules:string[],checks:string[],decision:string,evidence?:string,reports?:Record<string,Report>}
type Data=ReadinessData&{revision:number,modules:string[],checks:string[],state:string,options:Record<string,string>,
  reports:Record<string,Report>,history:{actor_id:string,created_at:string,details:Entry}[]}
const states:Record<string,string>={unconfigured:"Choose reports",approve:"Approved",defer:"Deferred",pending:"Awaiting review",changed:"Totals changed · review again"}
const path="/api/workspace/rollout"

export function Rollout({school}:{school:string}){
  const [data,set]=useState<Data>()
  const [busy,start]=useState(false)
  const [tick,bump]=useState(0)
  const [error,fail]=useState("")
  function reload(){set(undefined);fail("");bump(n=>n+1)}
  useEffect(()=>{
    const c=new AbortController()
    api.get<Data>(path,{...config(school),signal:c.signal}).then(r=>{
      if(!c.signal.aborted)set(r.data)
    }).catch(e=>{if(!c.signal.aborted)fail(failure(e))})
    return ()=>c.abort()
  },[school,tick])
  if(!data)return <Load error={error} reload={reload}/>
  const {revision,modules,checks,reports,options,history}=data
  const issues=Object.values(reports).reduce((n,r)=>n+Number(r.exceptions),0)
  async function submit(method:"put"|"post",body:object,suffix=""){
    if(busy)return
    start(true);fail("")
    try{
      await api[method](path+suffix,{...body,school_id:school,revision},config(school))
      reload()
    }catch(e){fail(failure(e))}finally{start(false)}
  }
  function download(){
    const rows=[["Report","Measure","Value","School date","Review revision"]]
    for(const id of modules)for(const [key,value] of Object.entries(reports[id])){
      rows.push([options[id],key,String(value),data!.readiness.today,String(revision)])
    }
    const csv=rows.map(row=>row.map(value=>'"'+(/^\s*[=+@-]/.test(value)?"'":"")+value.replaceAll('"','""')+'"').join(",")).join("\r\n")
    const url=URL.createObjectURL(new Blob([csv],{type:"text/csv;charset=utf-8"}))
    const link=document.createElement("a")
    link.href=url
    link.download="reconciliation-"+data!.readiness.today+".csv"
    link.click()
    setTimeout(()=>URL.revokeObjectURL(url),1000)
  }
  return <div className="min-w-0 space-y-4 wrap-anywhere">
    <section className={panel}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-xl font-semibold">School rollout review</h2>
        <Button variant="outline" disabled={busy} onClick={reload}>Refresh</Button>
      </div>
      <p className="font-semibold text-primary">{states[data.state]}</p>
      <p className={muted}>Review school-wide totals before launch. Recording a decision leaves module access and school records unchanged.</p>
      {error&&<p role="alert" className="text-destructive">{error}</p>}
      <details open={!modules.length}>
        <summary className="cursor-pointer font-semibold">Choose reports and checks</summary>
        <form onSubmit={e=>{
          e.preventDefault()
          const f=new FormData(e.currentTarget)
          void submit("put",{controls:controls(f),modules:f.getAll("module"),checks:String(f.get("checks")).split("\n").map(x=>x.trim()).filter(Boolean)})
        }}>
          <fieldset className="mt-3 space-y-3 text-sm" disabled={busy}>
            {Object.entries(options).map(([id,title])=><label key={id} className="block">
              <input type="checkbox" name="module" value={id} defaultChecked={modules.includes(id)}/> {title}</label>)}
            <label className="block">School checklist · one check per line
              <textarea className={field} rows={5} name="checks" defaultValue={checks.join("\n")}
                placeholder={"Verify role permissions\nTest recovery\nReview mobile accessibility\nTrain staff"}/></label>
            <Criteria data={data}/>
            <p className={muted}>Saving starts a new review. Clear all reports to defer the rollout.</p>
            <Button>Save review plan</Button>
          </fieldset>
        </form>
      </details>
    </section>
    {!!modules.length&&<Monitor data={data} busy={busy} submit={submit}/>}
    <Imports school={school} data={data} busy={busy} submit={submit}/>
    {!!modules.length&&<section className={panel}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">Current records</h3>
        <Button variant="outline" onClick={download}>Export totals CSV</Button>
      </div>
      {modules.map(id=><article className="space-y-2 border-t pt-3" key={id}>
        <h4 className="font-medium">{options[id]}</h4>
        <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
          {Object.entries(reports[id]).map(([label,v])=><div key={label} className="rounded-xl bg-secondary p-3">
            <dt className={muted+" capitalize"}>{label}</dt>
            <dd className={label==="exceptions"&&Number(v)>0?"font-bold text-destructive":"font-semibold"}>{v}</dd>
          </div>)}
        </dl>
        <p className={muted}>{id==="finance"?"Checks invoice balances and recorded payments against allocations.":id==="boarding"?"Checks rent exceptions, invoice links and occupied beds against reservations.":id==="admissions"?"Checks enrolled applications against learner placements.":id==="attendance"?"Checks attendance against placement dates and academic years.":id==="records"?"Checks learner profiles against this school’s enrolment history.":"Compares current active placements with distinct learners."}</p>
      </article>)}
      {issues>0&&<p role="alert">Resolve {issues} exceptions in the source records, then refresh. You can defer this review.</p>}
      <form onSubmit={e=>{
        e.preventDefault()
        const f=new FormData(e.currentTarget)
        const decision=((e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement)?.value
        if(!decision)return
        if(decision==="approve"&&!window.confirm("Record school approval for the displayed totals?"))return
        void submit("post",{sequence:data.readiness.sequence,decision,evidence:f.get("evidence"),confirmed:decision==="approve"?f.getAll("check"):[],reports})
      }}>
        <fieldset disabled={busy} className="space-y-3">
          {checks.map(c=><label key={c} className="block"><input type="checkbox" name="check" value={c}/> {c}</label>)}
          <label className="block">Evidence reference or reason for deferral
            <textarea name="evidence" required maxLength={600} className={field} placeholder="Avoid personal information"/></label>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" value="approve" disabled={issues>0||data.readiness.blockers.length>0}>Record approval</Button>
            <Button type="submit" value="defer" variant="outline">Defer review</Button>
          </div>
        </fieldset>
      </form>
    </section>}
    {!!history.length&&<section className={panel}><h3 className="font-semibold">Recent decisions</h3>
      {history.map(({actor_id,created_at,details:d})=><details key={d.revision} className="border-t pt-2 text-sm">
        <summary className="cursor-pointer">{states[d.decision]} · {new Date(created_at).toLocaleString()}</summary>
        <p>{d.evidence}</p><p className={muted}>Reviewer ID · {actor_id}</p>
        {d.modules.map(m=><p key={m}>{options[m]} · {Object.entries(d.reports?.[m]||{}).map(([k,v])=>k+" "+v).join(" · ")}</p>)}
        <p>{d.checks.join(" · ")}</p>
      </details>)}
    </section>}
  </div>
}
