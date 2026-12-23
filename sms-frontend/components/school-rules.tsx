"use client"

import { FormDialog } from "@/components/ui/form-dialog"
import { useState, useEffect, type FormEvent } from "react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { failure } from "@/components/school-services"
import api from "@/lib/axios-setup"

import { AcademicOptions, invalidRules, type AcademicRules, type Catalog } from "./academic-rules"

type Rules = AcademicRules & {
  attendance_days: number[]
  exam_days: number[]
  leave_limit: number | null
}
type Configuration = {school_id:string, revision:number, rules:Rules}
const endpoint = "/api/academic/configuration"
const panel = "space-y-4 rounded-2xl border bg-card p-5 text-sm"
const days = ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"]

export function SchoolRules({school,name}:{school:string,name:string}) {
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
    const issue=invalidRules(rules,choices)
    if(issue){setError(issue);return}
    setBusy(true)
    try {
      const {data}=await api.put<Configuration>(endpoint,{...config,rules},{headers:{"X-School-ID":school}})
      if(data.school_id!==school)throw Error()
      window.dispatchEvent(new Event("school-rules-saved"))
      setSaved(data)
      setDraft(data.rules)
      setNotice("Rules saved for "+name+".")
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
  return <FormDialog title="Configure school rules"><form onSubmit={save} className="space-y-4">
    <fieldset disabled={busy} className="min-w-0 space-y-4">
      <AcademicOptions key={school} catalog={catalog} rules={rules} change={change}
        attendance={<section className={panel}>
      <h2 className="text-lg font-semibold">Attendance &amp; examinations</h2>
      <p className="text-muted-foreground">Choose at least one day per row. These rules apply to new entries within an open term.</p>
      {weekdays("attendance_days","Record attendance on")}
      {weekdays("exam_days","Schedule exams on")}
    </section>}
        leave={<section className={panel}>
      <h2 className="text-lg font-semibold">Staff leave</h2>
      <label>Maximum calendar days per request
        <Input type="number" min={1} max={366} placeholder="No limit" value={rules.leave_limit??""}
          onChange={e=>change({leave_limit:e.target.value?Number(e.target.value):null})}/></label>
      <p className="text-muted-foreground">Includes the first and last day. Leave blank to remove the limit.</p>
    </section>}/>
    </fieldset>
    <p className="text-sm text-muted-foreground">Save school rules applies all pending changes across tasks and grades.</p>
    {error && <p role="alert" className="text-destructive">{error} <Button variant="link" type="button" onClick={()=>reload(attempt+1)}>Discard and reload</Button></p>}
    <div className="flex flex-wrap items-center gap-3">
      <Button disabled={busy||draft===saved.rules}>{busy?"Saving…":"Save school rules"}</Button>
      <Button type="button" variant="outline" disabled={busy||draft===saved.rules} onClick={()=>{setDraft(saved.rules);setError("")}}>Discard changes</Button>
      <span role="status">{notice || (draft!==saved.rules?"Unsaved changes":"Revision "+saved.revision)}</span>
    </div>
  </form></FormDialog>
}
