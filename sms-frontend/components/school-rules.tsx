"use client"

import { Comparison, PolicyHistory } from "./policy-review"
import { FormDialog } from "@/components/ui/form-dialog"
import { useState, useEffect, type FormEvent } from "react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { failure } from "@/components/school-services"
import api from "@/lib/axios-setup"

import { AcademicOptions, invalidRules, type AcademicRules, type Catalog } from "./academic-rules"

export type Rules = AcademicRules & {
  restrict_holiday_attendance:boolean
  restrict_holiday_assessments:boolean
  attendance_days: number[]
  exam_days: number[]
  leave_limit: number | null
}
type Configuration = {school_id:string, revision:number, rules:Rules, pending?:{effective_on:string,zone:string,rules:Rules}|null}
const endpoint = "/api/academic/configuration"
const panel = "space-y-4 rounded-2xl border bg-card p-5 text-sm"
const days = ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"]

export function SchoolRules({school,name}:{school:string,name:string}) {
  const [view,setView]=useState<"edit"|"review"|"history"|"cancel">("edit")
  const [date,setDate]=useState("")
  const [catalog,setCatalog] = useState<Catalog>()
  const [saved,setSaved] = useState<Configuration>()
  const [draft,setDraft] = useState<Rules>()
  const [error,setError] = useState("")
  const [busy,setBusy] = useState(false)
  const [attempt,reload] = useState(0)
  const [notice,setNotice] = useState("")
  useEffect(()=>{
    const controller = new AbortController()
    const options={headers:{"X-School-ID":school},signal:controller.signal}
    Promise.all([api.get<Configuration>(endpoint,options),api.get<Catalog>(endpoint+"/progression",options)])
      .then(([{data},{data:choices}])=>{
        if(controller.signal.aborted)return
        if(data.school_id!==school)throw Error()
        setView("edit")
        setDate("")
        setCatalog(choices)
        setSaved(data)
        setDraft(data.rules)
        setError("")
        setNotice("")
      }).catch(e=>{if(!controller.signal.aborted)setError(failure(e))})
    return ()=>controller.abort()
  },[school,attempt])

  if(!saved || !draft || !catalog) return error ? <p role="alert">{error} <Button onClick={()=>reload(attempt+1)}>Retry</Button></p> : <p>Loading school rules…</p>
  const rules=draft
  const choices=catalog
  const config=saved
  function change(fields:Partial<Rules>){
    setDraft({...rules,...fields})
    setNotice("")
    setError("")
  }
  async function save(e:FormEvent){
    e.preventDefault()
    if(busy||view==="history"||(config.pending && view!=="cancel"))return
    const issue=view==="cancel"?null:invalidRules(rules,choices)
    if(issue){setError(issue);return}
    if(view==="edit"){
      if(draft===config.rules)return
      setError("")
      setView("review")
      return
    }
    setBusy(true)
    try {
      const header={headers:{"X-School-ID":school}}
      const base={school_id:school,revision:config.revision}
      const {data}=view==="cancel"
        ? await api.post<Configuration>(endpoint+"/cancel",base,header)
        : await api.put<Configuration>(endpoint,{...base,rules,effective_on:date||null},header)
      if(data.school_id!==school)throw Error()
      window.dispatchEvent(new Event("school-rules-saved"))
      setSaved(data)
      setDraft(data.rules)
      setNotice(view==="cancel"?"Schedule cancelled.":data.pending?"Changes scheduled.":"Rules saved for "+name+".")
      setDate("")
      setView("edit")
      setError("")
    }catch(e){setError(failure(e))}
    finally{setBusy(false)}
  }
  function weekdays(key:"attendance_days"|"exam_days", title:string){
    return <fieldset><legend className="mb-2 font-medium">{title}</legend>
      <div className="flex flex-wrap gap-2">{days.map((day,i)=>{
        const selected=rules[key].includes(i+1)
        return <Button type="button" key={day} size="sm" variant={selected?"default":"outline"}
          aria-pressed={selected} disabled={selected && rules[key].length===1}
          onClick={()=>change({[key]:selected?rules[key].filter(n=>n!==i+1):[...rules[key],i+1].sort()})}>{day}</Button>
      })}</div></fieldset>
  }
  const pending=config.pending
  const dirty=draft!==config.rules
  return <section className="space-y-3 rounded-2xl border bg-card p-4">
    <h2 className="font-semibold">School rules · Revision {config.revision}</h2>
    <p className="text-sm text-muted-foreground">{pending?"Scheduled for "+pending.effective_on+" ("+pending.zone+")":"Review changes before applying them now or on a future school date."}</p>
    <FormDialog title="Configure school rules" busy={busy}><form onSubmit={save} className="space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <strong className="break-words">{name} · Revision {config.revision}</strong>
      {view==="edit"&&<Button type="button" variant="outline" onClick={()=>setView("history")}>Change history</Button>}
    </div>
    {view==="history"?<PolicyHistory school={school} restore={pending||dirty?undefined:previous=>{
      const retired=(config.rules.categories??[]).filter(c=>!previous.categories?.some(x=>x.name===c.name))
      setDraft({...previous,quizzes:previous.quizzes??config.rules.quizzes,portfolio:previous.portfolio??config.rules.portfolio,learning_paths:previous.learning_paths??config.rules.learning_paths,teacher_paths:previous.teacher_paths??config.rules.teacher_paths,gradebook:previous.gradebook??config.rules.gradebook,categories:[...(previous.categories??[]),...retired.map(c=>({...c,active:false}))],periods:previous.periods??[]})
      setError("")
      setNotice("Restored to draft. Review before saving.")
      setView("edit")
    }}/>:pending?<section className="space-y-3">
      <h3 className="font-semibold">Scheduled for {pending.effective_on} ({pending.zone})</h3>
      <Comparison current={config.rules} next={pending.rules} catalog={catalog}/>
      {view==="cancel"?<p>Cancel this change and keep the current rules?</p>:
        <Button type="button" variant="outline" onClick={()=>setView("cancel")}>Cancel schedule</Button>}
    </section>:view==="review"?<section className="space-y-3">
      <h3 className="font-semibold">Review changes across all tasks and grades</h3>
      <Comparison current={config.rules} next={rules} catalog={catalog}/>
      <label className="block">Effective date (optional)
        <Input type="date" value={date} onChange={e=>setDate(e.target.value)}/>
      </label>
      <p className="text-sm">Leave blank to apply now. A future date starts at midnight in the school’s time zone. Cancel a pending change before scheduling another.</p>
    </section>:<>
    <fieldset disabled={busy} className="min-w-0 space-y-4">
      <AcademicOptions saved={config.rules} key={school} catalog={catalog} rules={rules} change={change}
        attendance={<section className={panel}>
      <h2 className="text-lg font-semibold">Attendance &amp; examinations</h2>
      <p className="text-muted-foreground">Choose at least one day per row. These rules apply to new entries within an open term.</p>
      {weekdays("attendance_days","Record attendance on")}
      {weekdays("exam_days","Schedule exams on")}
      <fieldset className="space-y-2">
        <legend className="mb-2 font-medium">On school holidays</legend>
        {(["restrict_holiday_attendance","restrict_holiday_assessments"] as const).map(key=>
          <label className="flex items-center gap-2 py-2" key={key}>
            <input type="checkbox" className="size-5" checked={rules[key]} onChange={e=>change({[key]:e.target.checked})}/>
            {key==="restrict_holiday_attendance"?"Block attendance":"Block assessments"}
          </label>)}
      </fieldset>
    </section>}
        leave={<section className={panel}>
      <h2 className="text-lg font-semibold">Staff leave</h2>
      <label>Maximum calendar days per request
        <Input type="number" min={1} max={366} placeholder="No limit" value={rules.leave_limit??""}
          onChange={e=>change({leave_limit:e.target.value?Number(e.target.value):null})}/></label>
      <p className="text-muted-foreground">Includes the first and last day. Leave blank to remove the limit.</p>
    </section>}/>
    </fieldset>
    </>}
    {error && <p role="alert" className="text-destructive">{error} <Button variant="link" type="button" onClick={()=>reload(attempt+1)}>Discard and reload</Button></p>}
    <div className="flex flex-wrap items-center gap-3">
      {view!=="edit"&&<Button type="button" variant="outline" onClick={()=>setView("edit")}>Back</Button>}
      {view==="cancel"&&<Button type="submit">Confirm cancellation</Button>}
      {view==="review"&&<Button type="submit">{date?"Schedule changes":"Apply changes"}</Button>}
      {view==="edit"&&!pending&&<>
        <Button type="submit" disabled={!dirty}>Review changes</Button>
        <Button type="button" variant="outline" disabled={!dirty} onClick={()=>{
          setDraft(config.rules);setDate("");setError("");setNotice("")
        }}>Discard changes</Button>
      </>}
      <span role="status">{notice || (dirty?"Unsaved changes":"")}</span>
    </div>
  </form></FormDialog></section>
}
