"use client"

import { FormDialog } from "@/components/ui/form-dialog"
import { useEffect, useState, type FormEvent } from "react"
import Link from "next/link"
import { CalendarDays, Plus, X } from "lucide-react"
import { toast } from "sonner"
import api from "@/lib/axios-setup"
import type { AcademicTerm, AcademicYear } from "@/api/academic"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { failure } from "@/components/school-services"
import { useSchoolWorkspace } from "@/provider/school_workspace_provider"

type Period = Pick<AcademicYear,"name"|"start_date"|"end_date">
const blank = (name = ""): Period => ({name, start_date:"", end_date:""})

function useCalendar(school:string, revision=0) {
  const [calendar,setCalendar] = useState<{years:AcademicYear[], terms:AcademicTerm[]}>()
  const [error,setError] = useState("")
  useEffect(()=>{
    const controller = new AbortController()
    const config = {headers:{"X-School-ID":school}, signal:controller.signal}
    Promise.all([api.get<AcademicYear[]>("/api/academic/years",config),
      api.get<AcademicTerm[]>("/api/academic/terms",config)]).then(([years,terms])=>{
      if (controller.signal.aborted) return
      setCalendar({years:years.data,terms:terms.data.sort((a,b)=>a.sequence-b.sequence)})
      setError("")
    }).catch(e=>{if (!controller.signal.aborted) setError(failure(e))})
    return ()=>controller.abort()
  },[school,revision])
  return {calendar,error}
}

function Dates({label,value,change}: {label:string,value:Period,change:(v:Period)=>void}) {
  return <div className="grid min-w-0 flex-1 grid-cols-1 gap-3 text-sm md:grid-cols-3">
    <label>{label} name<Input required minLength={2} maxLength={80} value={value.name}
      onChange={e=>change({...value,name:e.target.value})}/></label>
    <label>Start date<Input type="date" required value={value.start_date}
      onChange={e=>change({...value,start_date:e.target.value})}/></label>
    <label>End date<Input type="date" required min={value.start_date} value={value.end_date}
      onChange={e=>change({...value,end_date:e.target.value})}/></label>
  </div>
}

export function CalendarSettings() {
  const {workspace}=useSchoolWorkspace()
  if (!workspace) return null
  const manage=workspace.is_platform_admin || ["school_admin","principal","vice_principal"].includes(workspace.role)
  return <CalendarEditor key={workspace.school.id} school={workspace.school.id} name={workspace.school.name} manage={manage}/>
}

function CalendarEditor({school,name,manage}:{school:string,name:string,manage:boolean}) {
  const [revision,refresh]=useState(0)
  const {calendar,error}=useCalendar(school,revision)
  const [holidays,setHolidays]=useState<{name:string,start:string,end:string}[]>([])
  const [holidayError,setHolidayError]=useState(false)
  useEffect(()=>{
    const saved=()=>refresh(v=>v+1)
    window.addEventListener("school-rules-saved",saved)
    return ()=>window.removeEventListener("school-rules-saved",saved)
  },[])
  useEffect(()=>{
    const controller=new AbortController()
    api.get("/api/academic/holidays",{headers:{"X-School-ID":school},signal:controller.signal})
      .then(({data})=>{if(!controller.signal.aborted){setHolidays(data);setHolidayError(false)}})
      .catch(()=>{if(!controller.signal.aborted)setHolidayError(true)})
    return ()=>controller.abort()
  },[school,revision])
  const [year,setYear]=useState(blank())
  const [terms,setTerms]=useState([blank("Term 1")])
  const [current,setCurrent]=useState("")
  const [editing,setEditing]=useState(false)
  const [busy,setBusy]=useState(false)
  const [issue,setIssue]=useState("")
  async function save(event:FormEvent) {
    event.preventDefault()
    if (busy || !manage) return
    if ([year,...terms].some(t=>t.name.trim().length<2)) return setIssue("Give each period a name of at least two characters.")
    if (new Set(terms.map(t=>t.name.trim().toLowerCase())).size !== terms.length) return setIssue("Give each term a different name.")
    if (terms.some((t,i)=>t.start_date<year.start_date || t.end_date>year.end_date ||
      t.end_date<t.start_date || (i>0 && t.start_date<=terms[i-1].end_date))) {
      return setIssue("Enter terms in date order within the year. Term dates cannot overlap.")
    }
    setBusy(true)
    setIssue("")
    try {
      await api.post("/api/academic/calendar",{...year,terms,current_sequence:current?Number(current):null},
        {headers:{"X-School-ID":school}})
      toast.success("School calendar saved")
      setYear(blank())
      setTerms([blank("Term 1")])
      setCurrent("")
      setEditing(false)
      refresh(v=>v+1)
    } catch(e) { setIssue(failure(e)) } finally { setBusy(false) }
  }
  return <section id="calendar" className="space-y-5 rounded-2xl border bg-card p-5">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div><h2 className="flex items-center gap-2 text-xl font-semibold"><CalendarDays className="size-5 text-primary"/>Academic calendar</h2>
        <p className="text-sm text-muted-foreground">{name} · Choose your term names, dates and breaks independently of billing.</p></div>
      {manage && calendar && !editing && <Button onClick={()=>setEditing(true)}><Plus/>New academic year</Button>}
    </header>
    {error ? <p role="alert">{error} <Button variant="link" onClick={()=>refresh(v=>v+1)}>Retry</Button></p> :
      !calendar ? <p>Loading calendar…</p> : !calendar.years.length && !editing && <p>No academic year configured.</p>}
    {editing && <FormDialog title="Academic calendar" onDismiss={()=>setEditing(false)}><form onSubmit={save}>
      <fieldset disabled={busy} className="min-w-0 space-y-4">
        <Dates label="Academic year" value={year} change={setYear}/>
        <h3 className="font-semibold">Terms ({terms.length})</h3>
        {terms.map((term,i)=><div key={i} className="flex items-end gap-2 rounded-xl bg-muted/50 p-3">
          <Dates label={`Term ${i+1}`} value={term} change={v=>setTerms(terms.map((t,j)=>j===i?v:t))}/>
          {terms.length>1 && <Button type="button" size="icon" variant="outline" aria-label={`Remove term ${i+1}`}
            onClick={()=>{setTerms(terms.filter((_,j)=>j!==i));setCurrent("")}}><X/></Button>}
        </div>)}
        <Button type="button" variant="outline" disabled={terms.length>=20}
          onClick={()=>setTerms([...terms,blank(`Term ${terms.length+1}`)])}><Plus/>Add term</Button>
        <label className="block text-sm">Current term
          <select className="mt-1 block w-full rounded-md border bg-background p-2" value={current} onChange={e=>setCurrent(e.target.value)}>
            <option value="">Save for later · keep current calendar unchanged</option>
            {terms.map((t,i)=><option key={i} value={i+1}>Activate {t.name} now</option>)}
          </select>
        </label>
        {current && <p className="text-sm">This will replace the current year and term for {name}.</p>}
        {issue && <p role="alert" className="text-sm text-destructive">{issue}</p>}
        <div className="flex flex-wrap gap-2"><Button type="submit">{busy?"Saving…":"Save calendar"}</Button>
          <Button type="button" variant="ghost" onClick={()=>setEditing(false)}>Cancel</Button></div>
      </fieldset>
    </form></FormDialog>}
    {!editing&&<>
    {calendar?.years.map(y=><div className="space-y-2 border-t pt-4" key={y.id}>
      <h3 className="font-semibold">{y.name} {y.is_closed?"· Closed":y.is_current?"· Current":""}</h3>
      <p className="text-sm text-muted-foreground">{y.start_date} – {y.end_date}</p>
      <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">{calendar.terms.filter(t=>t.academic_year_id===y.id).map(t=>
        <div className="rounded-lg bg-muted p-3 text-sm" key={t.id}><strong>{t.name} {t.is_current?"· Current":t.is_closed?"· Closed":""}</strong><p>{t.start_date} – {t.end_date}</p></div>)}</div>
    </div>)}
    {holidayError ? <p role="alert">Unable to load holidays. <Button variant="link" onClick={()=>refresh(v=>v+1)}>Retry</Button></p> :
      holidays.length>0 && <section className="space-y-2 border-t pt-4">
        <h3 className="font-semibold">School holidays</h3>
        {holidays.map(h=><p key={h.start} className="text-sm">{h.name} · {h.start}{h.start!==h.end && " – "+h.end}</p>)}
      </section>}
    <Link className="inline-block text-sm font-medium text-primary underline" href="/dashboard/academics">View academic periods and manage activation</Link>
    </>}
  </section>
}

export function SchoolTermPicker() {
  const {workspace}=useSchoolWorkspace()
  return workspace ? <Periods key={workspace.school.id} school={workspace.school.id}/> : null
}

function Periods({school}:{school:string}) {
  const {calendar,error}=useCalendar(school)
  const [chosen,choose]=useState("")
  if (error) return <p role="alert">Could not load school terms.</p>
  if (!calendar) return <span>Loading terms…</span>
  if (!calendar.terms.length) return <Link href="/dashboard/academics">View school calendar</Link>
  const selected=calendar.terms.find(t=>t.id===chosen) ?? calendar.terms.find(t=>t.is_current)
  return <div className="space-y-1"><select aria-label="School term dates" className="h-11 w-full max-w-64 rounded-xl border bg-background px-3 text-sm text-foreground"
    value={selected?.id ?? ""} onChange={e=>choose(e.target.value)}>
    <option disabled value="">View term dates</option>
    {calendar.years.map(y=><optgroup key={y.id} label={y.name}>{calendar.terms.filter(t=>t.academic_year_id===y.id).map(t=>
      <option key={t.id} value={t.id}>{y.name} · {t.name}</option>)}</optgroup>)}
  </select>{selected && <p className="text-xs">{selected.start_date} – {selected.end_date}</p>}</div>
}
