"use client"

import {useEffect,useState,type FormEvent} from "react"
import {Button} from "./ui/button"
import {failure} from "./school-services"
import api from "@/lib/axios-setup"

export type Term={id:string,name:string,start:string,end:string,current:boolean}
export type Course={id:string,class_id:string,subject_id:string,academic_year_id:string,year:string,subject:string,classroom:string,grade:string,terms:Term[],is_class_teacher:boolean,current:boolean}
export type Scope={id:string,course:Course,today:string}
export const field="block w-full min-w-0 rounded-lg border bg-background p-2.5 text-sm"
export const panel="min-w-0 space-y-4 rounded-2xl border bg-card p-5 shadow-xs"
export const muted="text-sm text-muted-foreground"
export const config=(id:string)=>({headers:{"X-School-ID":id}})
export function useList<T>(id:string,path:string){
  const [rows,setRows]=useState<T[]>()
  const [error,fail]=useState("")
  const [revision,set]=useState(0)
  useEffect(()=>{
    const controller=new AbortController()
    api.get<T[]>(path,{...config(id),signal:controller.signal}).then(({data})=>{
      if(!controller.signal.aborted){setRows(data);fail("")}
    }).catch(e=>{if(!controller.signal.aborted){setRows(undefined);fail(failure(e))}})
    return ()=>controller.abort()
  },[id,path,revision])
  return {rows,error,reload:()=>set(v=>v+1)}
}

export function Load({error,reload}:{error:string,reload:()=>void}){
  return error?<p role="alert">{error} <Button variant="outline" onClick={reload}>Retry</Button></p>:<p role="status">Loading…</p>
}

type Learner={id:string,name:string,number:string,current:boolean,status?:string}
function Roll({id,course,day}:{id:string,course:Course,day:string}){
  const base="/api/workspace/register/"+course.class_id
  const {rows,error,reload}=useList<Learner>(id,base+"?day="+day)
  const [marks,edit]=useState<Record<string,string>>({})
  const [busy,setBusy]=useState(false)
  const [message,notify]=useState("")
  if(!rows)return <Load error={error} reload={reload}/>
  const open=rows.filter(r=>r.current&&!r.status)
  async function save(){
    setBusy(true)
    try{
      await api.post(base+"/attendance",{day,marks},config(id))
      notify("Attendance recorded.")
      edit({});reload()
    }catch(e){notify(failure(e))}
    finally{setBusy(false)}
  }
  return <fieldset disabled={busy} className="space-y-3">
    <div className="flex flex-wrap items-center justify-between gap-2"><p>{rows.length} on register · {open.length} unmarked</p>
      {!!open.length&&<Button variant="outline" onClick={()=>edit({...Object.fromEntries(open.map(r=>[r.id,"present"])),...marks})}>Mark remaining present</Button>}</div>
    {rows.map(r=><div key={r.id} className="flex flex-wrap items-center justify-between gap-3 border-t pt-3">
      <div><b>{r.name}</b><p className={muted}>{r.number}</p></div>
      {r.status||!r.current?<span className="capitalize">{r.status||"Former learner"}</span>:
      <select aria-label={"Attendance for "+r.name} className={field+" max-w-40"} value={marks[r.id]??""} onChange={e=>edit({...marks,[r.id]:e.target.value})}>
        <option disabled value="">Select status</option>
        {["present","absent","late","excused"].map(s=><option key={s} value={s}>{s}</option>)}
      </select>}
    </div>)}
    {!!open.length&&<Button onClick={save} disabled={open.some(r=>!marks[r.id])}>Save attendance</Button>}
    {message&&<p role="status">{message}</p>}
  </fieldset>
}

export function Attendance({id,course,today}:Scope){
  const [day,setDay]=useState(today)
  return <section className={panel}><h2 className="text-xl font-bold">Daily attendance</h2>
    <p className={muted}>One register per class per day, shared across subjects.</p>
    <label className="block max-w-xs">School date<input type="date" className={field} max={today} value={day} onChange={e=>setDay(e.target.value)}/></label>
    {day&&<Roll key={day} id={id} day={day} course={course}/>}
  </section>
}

type Exam={id:string,title:string,assessment_date:string,max_score:string,is_locked:boolean,is_published:boolean}
type Mark={id:string,name:string,number:string,score:string,state:string,remarks:string,saved:boolean}
const exams="/api/academic/assessments"

function MarkRow({id,test,mark}:{id:string,test:Exam,mark:Mark}){
  const [state,change]=useState(mark.state)
  const [message,notify]=useState(mark.saved?"Saved":"")
  const [busy,setBusy]=useState(false)
  async function save(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const data=new FormData(e.currentTarget)
    setBusy(true)
    try{
      await api.put(exams+"/"+test.id+"/results",{student_id:mark.id,score:state==="score"?data.get("score"):null,
        is_absent:state==="absent",is_excused:state==="excused",remarks:data.get("remarks")},config(id))
      notify("Saved")
    }catch(e){notify(failure(e))}
    finally{setBusy(false)}
  }
  return <form onSubmit={save} onChange={()=>notify("Unsaved")} className="border-t pt-4">
    <fieldset disabled={busy||test.is_locked} className="flex flex-wrap items-end gap-3">
      <div className="min-w-36 flex-1"><b>{mark.name}</b><p className={muted}>{mark.number}</p></div>
      <label>Status<select className={field} value={state} onChange={e=>change(e.target.value)}>
        <option value="score">Score</option><option value="excused">Excused</option><option value="absent">Absent</option>
      </select></label>
      {state==="score"&&<label>Mark / {test.max_score}<input className={field+" max-w-32"} type="number" required min="0" max={test.max_score} step="0.01" name="score" defaultValue={mark.score}/></label>}
      <label className="min-w-36 flex-1">Remarks<input name="remarks" maxLength={500} className={field} defaultValue={mark.remarks}/></label>
      {!test.is_locked&&<Button>Save mark</Button>}
    </fieldset>
    <p role="status" className={muted}>{message}</p>
  </form>
}

function Sheet({test,id}:{test:Exam,id:string}){
  const list=useList<Mark>(id,exams+"/"+test.id+"/results")
  if(!list.rows)return <Load {...list}/>
  return <>{test.is_locked&&<p>These marks are locked.</p>}{!list.rows.length&&<p>No learners on this register.</p>}
    {list.rows.map(mark=><MarkRow key={mark.id} id={id} mark={mark} test={test}/>)}</>
}

function Tests({id,course,term,marks}:{id:string,course:Course,term:Term,marks:boolean}){
  const list=useList<Exam>(id,exams+"?term_id="+term.id+"&class_id="+course.class_id+"&subject_id="+course.subject_id)
  const [selected,select]=useState("")
  const [message,notify]=useState("")
  const [busy,setBusy]=useState(false)
  const test=list.rows?.find(t=>t.id===selected)??list.rows?.[0]
  async function create(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const form=e.currentTarget
    setBusy(true)
    try{
      await api.post(exams,{...Object.fromEntries(new FormData(form)),term_id:term.id,academic_year_id:course.academic_year_id,
        class_id:course.class_id,subject_id:course.subject_id},config(id))
      form.reset();notify("Assessment created. Open Marks to record scores.");list.reload()
    }catch(e){notify(failure(e))}
    finally{setBusy(false)}
  }
  if(!list.rows)return <Load {...list}/>
  if(marks)return test?<><label className="block">Assessment<select className={field} value={test.id} onChange={e=>select(e.target.value)}>
    {list.rows.map(t=><option key={t.id} value={t.id}>{t.title} · {t.assessment_date}</option>)}</select></label>
    <Sheet key={test.id} test={test} id={id}/></>:<p>Create an assessment for this term first.</p>
  return <>
    <form onSubmit={create} className="grid gap-3 sm:grid-cols-2">
      <label>Assessment title<input className={field} name="title" required minLength={2} maxLength={160}/></label>
      <label>Type<select className={field} name="assessment_type">{["test","exam","quiz","project","assignment","practical","other"].map(s=><option key={s}>{s}</option>)}</select></label>
      <label>Date<input className={field} required type="date" name="assessment_date" min={term.start} max={term.end}/></label>
      <label>Maximum mark<input className={field} name="max_score" type="number" required min="0.01" step="0.01" defaultValue="100"/></label>
      <Button disabled={busy}>Create assessment</Button>
    </form>
    {message&&<p role="status">{message}</p>}
    {list.rows.map(t=><div key={t.id} className="border-t pt-3"><strong>{t.title}</strong> · {t.assessment_date} · {t.max_score} marks · {t.is_locked?"Locked":t.is_published?"Published":"Draft"}</div>)}
  </>
}

export function Assessments({id,course,marks}:Scope & {marks:boolean}){
  const [selected,select]=useState("")
  const term=course.terms.find(t=>t.id===selected)??course.terms.find(t=>t.current)??course.terms[0]
  return <section className={panel}><h2 className="text-xl font-bold">{marks?"Marks":"Assessments"}</h2>
    {term?<><label className="block">Term<select className={field} value={term.id} onChange={e=>select(e.target.value)}>
      {course.terms.map(t=><option key={t.id} value={t.id}>{t.name} · {t.start} – {t.end}</option>)}</select></label>
      <Tests key={term.id} id={id} course={course} term={term} marks={marks}/></>:<p>No open term for this teaching assignment.</p>}
  </section>
}
