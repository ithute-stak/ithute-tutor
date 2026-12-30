"use client"

import {MarkReview} from "./gradebook"
import {AssessmentFields} from "./assessment-fields"
import {useAppSelector} from "@/store/hooks"
import {isAxiosError} from "axios"
import {DailyCorrection,LessonRegister,useRegisterRead} from "@/components/lesson-register"

import { FormDialog } from "@/components/ui/form-dialog"
import { TaskViews } from "@/components/task-views"
import {useLayoutEffect,useState,type FormEvent} from "react"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import {ReportReview} from "./report-review"
import {Button} from "./ui/button"
import {failure} from "./school-services"
import api from "@/lib/axios-setup"

export type Term={id:string,name:string,start:string,end:string,current:boolean}
export type Course={id:string,class_id:string,subject_id:string,academic_year_id:string,year:string,subject:string,classroom:string,grade:string,terms:Term[],is_class_teacher:boolean,current:boolean}
export type Scope={id:string,course:Course,today:string}
import {field,muted,panel,config,useList,Load} from "./portal-controls"

type Learner={correctable?:boolean;on_leave?:boolean,id:string,name:string,number:string,current:boolean,status?:string}
function Roll({id,actor,course,day}:{id:string,actor:string,course:Course,day:string}){
  const base="/api/workspace/register/"+course.class_id
  const {rows,error,busy,wait,retry,feedback,retryRead,refresh,verifySchoolSession}=
    useRegisterRead<Learner[]>(id,actor,base+"?day="+day)
  const [marks,edit]=useState<Record<string,string>>({})
  const [message,notify]=useState("")
  const open=rows?.filter(r=>r.current&&!r.status)??[]
  async function submit(action:"attendance"|"correct",body:object){
    const source=document.activeElement
    if(!rows||busy||!(await verifySchoolSession(source instanceof HTMLElement?source:undefined))||
      !source?.isConnected||document.hidden)return
    wait(true);notify("")
    try{
      await api.post(base+"/"+action,body,{
        headers:{"X-School-ID":id,"X-Tutor-Expected-Actor":actor},skipAuthRefresh:true
      })
      notify(action==="correct"?"Daily attendance corrected.":"Attendance recorded.")
    }catch(e){
      const status=isAxiosError(e)?e.response?.status:undefined
      if(status===401||status===403){window.location.reload();return}
      if(status&&status!==408&&status!==409&&status<500){notify(failure(e));return}
      notify("Review the current register before making another change.")
    }finally{wait(false)}
    edit({});refresh()
  }
  return <FormDialog title="Record attendance" busy={busy}>
    {error?<div><p role="alert">{error}</p><Button ref={retry} onClick={retryRead}>Check register</Button></div>:
    !rows?<p role="status">Loading register…</p>:<>
    {message&&<p ref={feedback} role="status" tabIndex={-1} className="rounded-lg bg-secondary p-3 focus-visible:ring-2">{message}</p>}
    <div className="flex flex-wrap items-center justify-between gap-2"><p>{rows.length} on register · {open.length} unmarked</p>
      {!!open.length&&<Button variant="outline" onClick={()=>edit({...Object.fromEntries(open.map(r=>[r.id,"present"])),...marks})}>Mark remaining present</Button>}</div>
    {rows.map(r=><div key={r.id} className="flex flex-wrap items-center justify-between gap-3 border-t pt-3">
      <div><b>{r.name}</b><p className={muted}>{r.number}</p></div>
      {r.correctable&&r.status?<DailyCorrection key={r.status} name={r.name} previous={r.status} busy={busy}
        onCorrect={status=>submit("correct",{school_id:id,student:r.id,day,previous:r.status,status})}/>:r.on_leave&&!r.status?<span>Approved leave · Excused</span>:r.status||!r.current?<span className="capitalize">{r.status||"Former learner"}</span>:
      <select aria-label={"Attendance for "+r.name} className={field+" max-w-40"} value={marks[r.id]??""} onChange={e=>edit({...marks,[r.id]:e.target.value})}>
        <option disabled value="">Select status</option>
        {["present","absent","late","excused"].map(s=><option key={s} value={s}>{s}</option>)}
      </select>}
    </div>)}
    {!!open.length&&<Button onClick={()=>submit("attendance",{day,
      marks:Object.fromEntries(open.map(r=>[r.id,r.on_leave?"excused":marks[r.id]]))})} disabled={open.some(r=>!r.on_leave&&!marks[r.id])}>Save attendance</Button>}
    </>}
  </FormDialog>
}

export function Attendance({id,course,today,lessons}:Scope & {lessons?:boolean}){
  const actor=useAppSelector(state=>state.auth.user?.id)
  const [day,setDay]=useState(today)
  const starts=course.terms.map(term=>term.start).sort()
  const first=starts[0]
  const upcoming=starts.find(start=>start>today)
  const available=day && day<=today && course.terms.some(t=>t.start<=day && day<=t.end)
  const {teacherRegister}=useSchoolWorkspace()
  useLayoutEffect(()=>{
    if(!actor||!available)return
    const view={school_id:id,room:course.class_id,assignment:course.id,day}
    teacherRegister.current=view
    return ()=>{if(teacherRegister.current===view)teacherRegister.current=null}
  },[teacherRegister,id,actor,available,course.class_id,course.id,day])
  const opens=upcoming && <p role="status">Attendance opens on {new Date(upcoming).toLocaleDateString("en-GB",{dateStyle:"long",timeZone:"UTC"})} for {course.terms.find(t=>t.start===upcoming)?.name}.</p>
  return <section className={panel}><h2 className="text-xl font-bold">Daily attendance</h2>
    <p className={muted}>One register per class per day, shared across subjects.</p>
    {!first?<p role="status">No open terms for this class.</p>:first>today?opens:<>
      <label className="block max-w-xs">School date<input type="date" className={field} min={first} max={today} value={day} onChange={e=>setDay(e.target.value)}/></label>
      {lessons&&available&&<LessonRegister key={course.id+day} school={id} room={course.class_id} assignment={course.id} day={day}/>}
      {available&&actor?<Roll key={[id,actor,course.id,day].join("/")} actor={actor} id={id} day={day} course={course}/>:<>
        <p>Choose a date in an open term, up to today.</p>
        {opens}
      </>}
    </>}
  </section>
}

type Exam={assessment_type:string,weight:number,id:string,title:string,assessment_date:string,max_score:string,is_locked:boolean,is_published:boolean}
type Mark={linked?:string,source?:string,id:string,name:string,number:string,score:string,state:string,remarks:string,saved:boolean}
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
  if(mark.source)return <div className="flex flex-wrap items-center justify-between gap-3 border-t py-4">
    <div><strong>{mark.name}</strong><p className={muted}>{mark.number} · Synced from {mark.source}</p></div>
    <strong>{Number(mark.score)} / {Number(test.max_score)}</strong>
  </div>
  return <form onSubmit={save} onChange={()=>notify("Unsaved")} className="border-t pt-4">
    <fieldset disabled={busy||test.is_locked} className="flex flex-wrap items-end gap-3">
      <div className="min-w-36 flex-1"><b>{mark.name}</b><p className={muted}>{mark.number}</p></div>
      <label>Status<select className={field} value={state} onChange={e=>change(e.target.value)}>
        <option value="score">Score</option><option value="excused">Excused</option><option value="absent">Absent</option>
      </select></label>
      {state==="score"&&mark.linked&&!mark.saved&&<p className={muted}>Awaiting {mark.linked} grade</p>}
      {state==="score"&&(!mark.linked||mark.saved)&&<label>Mark / {test.max_score}<input className={field+" max-w-32"} type="number" required min="0" max={test.max_score} step="0.01" name="score" defaultValue={mark.score}/></label>}
      <label className="min-w-36 flex-1">Remarks<input name="remarks" maxLength={500} className={field} defaultValue={mark.remarks}/></label>
      {!test.is_locked&&(state!=="score"||!mark.linked||mark.saved)&&<Button>Save mark</Button>}
    </fieldset>
    <p role="status" className={muted}>{message}</p>
  </form>
}

function Sheet({test,id,reviewTerm}:{test:Exam,id:string,reviewTerm?:string}){
  const [student,select]=useState("")
  const list=useList<Mark>(id,exams+"/"+test.id+"/results")
  if(!list.rows)return <Load {...list}/>
  return <>{test.is_locked&&<p>These marks are locked.</p>}{!list.rows.length&&<p>No learners on this register.</p>}
    <MarkReview school={id} exam={test} manager={false}/>
    <TaskViews label="Mark book tasks" tasks={[
      { label: "Learner marks", icon: "review", dialog: true, content: <>
        {list.rows.map(mark=><MarkRow key={mark.id} id={id} mark={mark} test={test}/>)}
      </> },
      { label: "Report comments", icon: "document", available: Boolean(reviewTerm && list.rows.length), content: <>
        {reviewTerm&&<div className="space-y-3 rounded-xl border p-3">
          <label>Class teacher report<select className={field} value={student} onChange={e=>select(e.target.value)}>
            <option value="">Choose a learner to add comments</option>
            {list.rows.map(m=><option key={m.id} value={m.id}>{m.name} · {m.number}</option>)}
          </select></label>
          {student&&<ReportReview key={student+reviewTerm} school={id} term={reviewTerm} student={student}/>}
        </div>}
      </> },
    ]}/></>
}

function Tests({id,course,term,marks}:{id:string,course:Course,term:Term,marks:boolean}){
  const [version,reset]=useState(0)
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
      form.reset();reset(n=>n+1);notify("Assessment created. Open Marks to record scores.");list.reload()
    }catch(e){notify(failure(e))}
    finally{setBusy(false)}
  }
  if(!list.rows)return <Load {...list}/>
  if(marks)return test?<><label className="block">Assessment<select className={field} value={test.id} onChange={e=>select(e.target.value)}>
    {list.rows.map(t=><option key={t.id} value={t.id}>{t.title} · {t.assessment_date}</option>)}</select></label>
    <Sheet reviewTerm={course.is_class_teacher?term.id:undefined} key={test.id} test={test} id={id}/></>:<p>Create an assessment for this term first.</p>
  return <>
    {message&&<p role="status">{message}</p>}
    <TaskViews label="Assessment tasks" tasks={[
      { label: "Term assessments", icon: "list", content: <>
        {!list.rows.length&&<p>No assessments for this term.</p>}
        {list.rows.map(t=><div key={t.id} className="border-t pt-3"><strong>{t.title}</strong> · {t.assessment_type} · {t.assessment_date} · {t.max_score} marks · Weight {Number(t.weight)} · {t.is_locked?"Locked":t.is_published?"Published":"Draft"}</div>)}
      </> },
      { label: "New assessment", icon: "add", dialog: true, busy, feedback: message, content: <>
        <form onSubmit={create} className="grid gap-3 sm:grid-cols-2">
          <label>Assessment title<input className={field} name="title" required minLength={2} maxLength={160}/></label>
          <AssessmentFields key={id+term.id+version} school={id} term={term.id} start={term.start} end={term.end}/>
          <Button disabled={busy}>Create assessment</Button>
        </form>
      </> },
    ]}/>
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
