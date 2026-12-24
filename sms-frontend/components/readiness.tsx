"use client"

import {useState} from "react"
import {Button} from "./ui/button"
import {field,muted,panel} from "./portal-controls"
import {failure} from "./school-services"
import api from "@/lib/axios-setup"
import {config} from "./portal-controls"

type Controls={lesson:string,target:string|null,training:string|null,roles:string[],recovery_days:number|null,
  restore_minutes:number|null,batch_limit:number|null,import_fields:string[]}
type Proof={day:string,passed:boolean,reference:string,minutes:number|null}
type Ready={today:string,days_left:number|null,blockers:string[],sequence:number,roles:string[],
  fields:Record<string,string>,recovery:Proof|null,staff:{id:string,name:string,role:string,passed:boolean,proof:Proof|null}[],
  batches:{id:string,label:string,count:number,created_at:string,reversed:boolean}[]}
export type ReadinessData={controls:Controls,readiness:Ready,revision:number}
type Props={data:ReadinessData,busy:boolean,submit:(method:"put"|"post",body:object,suffix?:string)=>Promise<void>}
const label=(key:string)=>key.replaceAll("_"," ")

export function controls(f:FormData){
  return {lesson:f.get("lesson"),target:f.get("target")||null,training:f.get("training")||null,roles:f.getAll("roles"),
    recovery_days:Number(f.get("days"))||null,restore_minutes:Number(f.get("minutes"))||null,
    import_fields:f.getAll("fields"),batch_limit:Number(f.get("limit"))||null}
}

export function Criteria({data}:{data:ReadinessData}){
  const {controls:c,readiness:r}=data
  return <div className="space-y-4 border-t pt-4">
    <label className="block">School launch date<input className={field} type="date" name="target" defaultValue={c.target||""}/></label>
    <div className="grid gap-3 sm:grid-cols-2">
      <label>Repeat restore test every (days)<input name="days" type="number" min={1} max={3650} className={field} defaultValue={c.recovery_days??""}/></label>
      <label>Maximum restore time (minutes)<input name="minutes" type="number" min={1} max={525600} className={field} defaultValue={c.restore_minutes??""}/></label>
    </div>
    <label className="block">Training topic or course reference<input name="training" className={field} maxLength={120} defaultValue={c.training||""}/></label>
    <label className="block">Training instructions for selected staff
      <textarea className={field} name="lesson" maxLength={4000} rows={4} defaultValue={c.lesson}
        placeholder="Describe a practice task using sample records and how to demonstrate completion."/></label>
    <details><summary className="cursor-pointer font-medium">Staff roles requiring training</summary>
      <div className="mt-2 grid gap-2 sm:grid-cols-3">{r.roles.map(role=><label key={role}>
        <input type="checkbox" name="roles" value={role} defaultChecked={c.roles.includes(role)}/> {label(role)}</label>)}</div></details>
    <details open={!!c.batch_limit}><summary className="cursor-pointer font-medium">Allow learner CSV imports</summary>
      <p className={muted}>Select the learner profiles report, permitted fields and a row limit. Clear the fields and limit to turn imports off.</p>
      {!Object.keys(r.fields).length&&<p className={muted}>Create single-value learner fields in School records first.</p>}
      {Object.entries(r.fields).map(([id,name])=><label key={id} className="block py-1">
        <input type="checkbox" name="fields" value={id} defaultChecked={c.import_fields.includes(id)}/> {name}</label>)}
      <label>Maximum rows per file<input type="number" name="limit" min={1} max={500} className={field} defaultValue={c.batch_limit??""}/></label>
    </details>
    <p className={muted}>Leave optional controls empty to skip them. A new plan requires fresh training and recovery evidence.</p>
  </div>
}

export function Monitor({data,busy,submit}:Props){
  const {controls:c,readiness:r}=data
  const done=r.staff.filter(m=>m.passed).length
  function proof(kind:"training"|"recovery"){
    return <form onSubmit={e=>{
      e.preventDefault()
      const f=new FormData(e.currentTarget)
      void submit("post",{kind,reference:f.get("reference"),member:f.get("member"),minutes:Number(f.get("duration"))||null,
        passed:f.get("result")==="pass"},"/evidence")
    }}><fieldset disabled={busy} className="grid gap-3 text-sm sm:grid-cols-2">
      {kind==="training"?<label>Staff member<select name="member" required className={field} defaultValue="">
        <option value="" disabled>Choose staff member</option>
        {r.staff.map(m=><option key={m.id} value={m.id}>{m.name} · {label(m.role)}</option>)}</select></label>:
        <label>Actual restore time (minutes)<input required type="number" name="duration" className={field} min={1} max={525600}/></label>}
      <label>Result<select name="result" required className={field} defaultValue=""><option value="" disabled>Select result</option>
        <option value="pass">Passed</option><option value="fail">Needs follow-up</option></select></label>
      <label>Evidence reference<input name="reference" className={field} required maxLength={120}/></label>
      <Button className="self-end" variant="outline">Record {kind==="training"?"training":"restore test"}</Button>
    </fieldset></form>
  }
  return <section className={panel}>
    <h3 className="font-semibold">Readiness · {r.today}</h3>
    {r.days_left!==null&&<p>Target {c.target} · {r.days_left<0?(-r.days_left)+" days past target":r.days_left+" days remaining"}</p>}
    {r.blockers.map(b=><p key={b} role="alert" className="text-sm text-destructive">{b}</p>)}
    {!c.training&&!c.recovery_days&&<p className={muted}>No training or recovery requirements selected.</p>}
    {c.training&&<div className="space-y-3 border-t pt-3">
      <strong>{c.training} · {done} of {r.staff.length} trained</strong>
      {r.staff.map(m=><p className="text-sm" key={m.id}>{m.name} · {label(m.role)} · {m.passed?"Passed":"Pending"} {m.proof&&"· "+m.proof.day+" · "+m.proof.reference}</p>)}
      {proof("training")}</div>}
    {c.recovery_days&&<div className="space-y-3 border-t pt-3">
      <strong>Recovery every {c.recovery_days} days {c.restore_minutes&&"· within "+c.restore_minutes+" min"}</strong>
      <p className={muted}>Restore a backup in isolation and verify record counts and permissions first. Record the outcome here on the test date.</p>
      {r.recovery&&<p>Last test · {r.recovery.day} · {r.recovery.minutes} min · {r.recovery.passed?"Passed":"Needs follow-up"} · {r.recovery.reference}</p>}
      {proof("recovery")}</div>}
  </section>
}

export function Imports({data,busy,submit,school}:Props&{school:string}){
  const {controls:c,readiness:r}=data
  const [preview,set]=useState<{preview:string,count:number,label:string,visible:boolean,field:string,csv_text:string}>()
  const [loading,start]=useState(false)
  const [error,fail]=useState("")
  if(!c.batch_limit&&!r.batches.length)return null
  return <section className={panel}>
    <h3 className="font-semibold">Learner data migration</h3>
    {c.batch_limit&&<>
      <p className={muted}>Use a UTF-8 CSV with the header <code>admission_number,value</code> and up to {c.batch_limit} active learners. An existing value or invalid row blocks the entire file.</p>
      <form onChange={()=>{set(undefined);fail("")}} onSubmit={async e=>{
        e.preventDefault()
        const f=new FormData(e.currentTarget)
        const file=f.get("file") as File
        if(file.size>500000){fail("Split the file into smaller batches of at most 500 KB.");return}
        start(true);fail("");set(undefined)
        try{
          const body={field:String(f.get("field")),csv_text:await file.text()}
          const result=await api.post("/api/workspace/rollout/import",{...body,school_id:school,revision:data.revision},config(school))
          set({...body,...result.data})
        }catch(e){fail(failure(e))}finally{start(false)}
      }}><fieldset className="space-y-2 text-sm" disabled={busy||loading}>
        <label>Destination field<select className={field} required name="field" defaultValue="">
          <option value="" disabled>Choose field</option>
          {c.import_fields.filter(id=>r.fields[id]).map(id=><option key={id} value={id}>{r.fields[id]}</option>)}</select></label>
        <input className={field} aria-label="Learner CSV" type="file" name="file" accept=".csv" required/>
        <Button variant="outline">Preview import</Button>
      </fieldset></form>
      {error&&<p role="alert">{error}</p>}
      {preview&&<div className="space-y-2"><p>{preview.count} empty fields · {preview.label} {preview.visible&&"· visible to families"}</p>
        <Button disabled={busy} onClick={()=>{
          if(window.confirm("Fill "+preview.count+" learner profiles in this school?"))
            void submit("post",{field:preview.field,csv_text:preview.csv_text,preview:preview.preview},"/import")
        }}>Confirm import</Button></div>}
    </>}
    {r.batches.map(b=><div key={b.id} className="flex flex-wrap items-center justify-between gap-2 border-t pt-2 text-sm">
      <span>{b.label} · {b.count} learners · {new Date(b.created_at).toLocaleString()}</span>
      {b.reversed?"Reversed":<Button variant="outline" disabled={busy} onClick={()=>{
        if(window.confirm("Remove values added by this batch? Any later profile edit will block reversal."))
          void submit("post",{},"/undo/"+b.id)
      }}>Reverse batch</Button>}</div>)}
  </section>
}
