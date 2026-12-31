"use client"
import {focusStatus} from "@/lib/focus-status"
import {Sandbox,type Offer} from "./payment-operations"

import { FamilyLeave } from "@/components/learner-leave"
import {DatedSchedule} from "./dated-schedule"

import {SharedRecord} from "./school-records"

import { FormDialog } from "@/components/ui/form-dialog"
import { TaskViews } from "@/components/task-views"
import {useEffect,useId,useLayoutEffect,useRef,useState} from "react"
import {isAxiosError} from "axios"
import {useAppSelector} from "@/store/hooks"

import {Widgets} from "./portal-experience"
import {Cover,Shortcuts} from "./dashboard-home"
import {Notices, Plans, type Notice, type Slot} from "./family-hub"
import type {StudyPlan} from "@/api/tutor"
import {Button} from "./ui/button"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import {SchoolDownload} from "./school-download"
import {sections,useSection} from "./parent-navigation"
import api from "@/lib/axios-setup"

type Profile={student_id:string,placement?:string,name:string,admission_number:string,grade:string,classroom:string,year:string,start:string}
type Statement={
  invoices:{checkout?:Offer|null,pdf_id?:string|null,number:string,year:string,description:string,due:string,billed:string,paid:string,balance:string,status:string}[]
  payments:{number:string,date:string,amount:string}[]
  balance:string
}
type Active=Profile & {
  currency:string, statement:Statement, schedule:Slot[], attendance:Record<string,number>
  attendance_days:{date:string,status:string}[]
  reports:{gpa?:number|null,credits?:{earned:number,attempted:number},attendance_contribution?:{rate:number|null,weight:number},available?:boolean,publication?:string,confirmed?:boolean,id:string,name:string,start:string,average:number|null,grade?:string,
    subjects:{subject_id:string,subject:string,percentage:number|null,grade?:string}[]}[]
  results:{id:string,subject:string,term:string,title:string,date:string,score:number|null,maximum:number,absent:boolean,excused:boolean}[]
  lessons:{id:string,title:string,summary:string,body:string}[]
  assignments:{id:string,title:string,instructions:string,due_at:string}[]
  submissions:{assignment_id:string,status:string,score?:number,feedback?:string}[]
  study_plans:StudyPlan[]
}
type Family={portal:"parent",children:Active[],scheduled:Profile[],notices?:Notice[]}
const panel="min-w-0 rounded-2xl border bg-card p-5 shadow-xs"
const muted="text-sm text-muted-foreground"
const row="flex flex-wrap items-center justify-between gap-2 border-b py-4 last:border-0"
const date=(value:string)=>value?new Date(value.slice(0,10)+"T12:00:00").toLocaleDateString("en-GB",{day:"numeric",month:"short",year:"numeric"}):"Not set"
const count=(n:number,label:string)=>n+" "+label+(n===1?"":"s")
const money=(currency:string,value:string)=>currency+" "+Number(value).toLocaleString("en-GB",{minimumFractionDigits:2,maximumFractionDigits:2})

function StatementView({child}:{child:Active}){
  const {statement,currency}=child
  return <>
    <div className="my-4 flex flex-wrap items-center justify-between gap-3 rounded-xl bg-secondary p-4 text-secondary-foreground">
      <div>Outstanding balance<p className="text-xl font-bold">{money(currency,statement.balance)}</p></div>
      <SchoolDownload url={"/portal/family/"+child.student_id+"/statement.pdf"} filename="fee-statement" label="Download statement (PDF)"/>
    </div>
    <TaskViews key={child.student_id} label="Fee statement tasks" tasks={[
      { label: "Invoices", icon: "document", content: <>
        {!statement.invoices.length&&<p className={muted}>No invoices issued.</p>}
        {statement.invoices.map(i=><article className="my-3 rounded-xl border p-4" key={i.number}>
          <strong>{i.number} · {i.description||"School fees"}</strong>
          <p className={muted}>{i.year} · Due {date(i.due)} · {i.status}</p>
          <div className="mt-3 grid gap-2 text-sm sm:grid-cols-3">
            {([["Billed",i.billed],["Paid",i.paid],["Balance",i.balance]]).map(([key,value])=><p key={key}>{key} <b>{money(i.checkout?.currency??currency,value)}</b></p>)}
          </div>
          {i.pdf_id&&<div className="mt-3"><SchoolDownload url={"/portal/family/"+child.student_id+"/invoices/"+i.pdf_id+".pdf"} filename={"fee-invoice-"+i.pdf_id} label="Invoice PDF"/></div>}
          {i.pdf_id&&i.checkout&&<Sandbox key={i.pdf_id+i.checkout.version+i.balance} student={child.student_id} invoice={i.pdf_id} offer={i.checkout} amount={i.balance}/>}
        </article>)}
      </> },
      { label: "Payments received", icon: "list", content: <>
        {!statement.payments.length&&<p className={muted}>No payments recorded.</p>}
        {statement.payments.map(p=><div key={p.number} className={row}><span>{p.number} · {date(p.date)}</span><strong>{money(currency,p.amount)}</strong></div>)}
      </> },
    ]}/>
  </>
}

export type AcademicRecords=Pick<Active,"student_id"|"attendance"|"attendance_days"|"results"|"reports"|"schedule">
export function AcademicView({child,tab,learner,guardian=false}:{child:AcademicRecords,tab:string,learner?:string,guardian?:boolean}){
  if(tab==="attendance")return <>
    <FamilyLeave student={child.student_id}/>
    <div className="my-4 flex flex-wrap gap-3">{Object.entries(child.attendance).map(([key,n])=><span className="rounded-lg bg-secondary px-3 py-2 capitalize" key={key}>{key} · {n}</span>)}</div>
    {!child.attendance_days.length&&<p className={muted}>No attendance recorded yet.</p>}
    {child.attendance_days.map(d=><div key={d.date} className={row}>{date(d.date)}<strong className="capitalize">{d.status}</strong></div>)}
  </>
  if(tab==="results")return <TaskViews key={child.student_id} label="Result tasks" tasks={[
    { label: "Report cards", icon: "document", content: <>
      {!child.reports.length&&<p>No report cards yet.</p>}
      {child.reports.map(t=><section key={t.id} className="my-4 space-y-3 rounded-xl border bg-muted/30 p-4">
        <div className="flex flex-wrap justify-between gap-2">
          <strong>{t.name} · {t.start.slice(0,4)}</strong>
          <strong>Term average · {t.average==null?"Incomplete":t.average+"%"} {t.grade}</strong>
        </div>
        {t.gpa!==undefined&&<p>Term GPA · {t.gpa??"Incomplete"}</p>}
        {t.credits&&<p>Term credits earned · {t.credits.earned} / {t.credits.attempted}</p>}
        {t.attendance_contribution&&<p>Attendance · {t.attendance_contribution.rate==null?"Incomplete":t.attendance_contribution.rate+"%"} · Weight {t.attendance_contribution.weight}%</p>}
        {t.subjects.map(s=><div className="flex justify-between gap-2" key={s.subject_id}>
          <span>{s.subject}</span><b>{s.percentage==null?"Incomplete":s.percentage+"%"} {s.grade}</b>
        </div>)}
        {t.available===false?<p className={muted}>Report awaiting publication</p>:<SchoolDownload
        url={"/academic/report-cards/"+child.student_id+"/pdf?term_id="+t.id} publication={t.publication}
        label={(t.publication?"Download ":"")+t.name+" · "+t.start.slice(0,4)+" report"} filename={"report-"+t.id}/>}
        {guardian&&t.publication&&<ParentReport period={[learner,t.name,t.start.slice(0,4)].filter(Boolean).join(" · ")} key={child.student_id+t.id+t.publication+String(!!t.confirmed)} student={child.student_id} term={t.id} stamp={t.publication} confirmed={!!t.confirmed}/>}
      </section>)}
    </> },
    { label: "Assessment results", icon: "review", content: <>
      {!child.results.length&&<p className={muted}>No published results yet.</p>}
      {child.results.map(r=><div className={row} key={r.id}><div><strong>{r.subject} · {r.title}</strong><p className={muted}>{r.term} · {date(r.date)}</p></div>
        <b>{r.excused?"Excused":r.absent?"Absent":r.score==null?"Pending":r.score+" / "+r.maximum}</b></div>)}
    </> },
  ]}/>
  if(tab==="timetable")return <>
    <DatedSchedule student={child.student_id}/>
    <details><summary className="cursor-pointer py-3">Weekly template · excludes date changes</summary>
    {!child.schedule.length&&<p className={muted}>No timetable available for the current term.</p>}
    {Array.from(new Set(child.schedule.map(s=>s.day))).map(day=><div key={day}>
      <h3 className="mt-5 rounded-lg bg-secondary px-3 py-2 font-semibold">{day}</h3>
      {child.schedule.filter(s=>s.day===day).map((s,i)=><div className={row} key={i}><span>{s.time}</span><strong>{s.subject}</strong><span>{s.room}</span></div>)}
    </div>)}
    </details>
  </>
  return null
}

function Records({child,tab}:{child:Active,tab:string}){
  if(tab==="fees")return <StatementView key={child.student_id} child={child}/>
  if(tab!=="classwork")return <AcademicView child={child} tab={tab} learner={child.name} guardian/>
  return <TaskViews key={child.student_id} label="Classwork tasks" tasks={[
    { label: "Lessons", icon: "list", content: <>
      {!child.lessons.length&&<p>No lessons yet.</p>}
      {child.lessons.map(l=><details key={l.id}><summary className="cursor-pointer font-semibold">{l.title}</summary><p>{l.summary}</p><p className="whitespace-pre-line">{l.body}</p></details>)}
    </> },
    { label: "Assignments", icon: "review", content: <>
      {!child.assignments.length&&<p>No assignments yet.</p>}
      {child.assignments.map(a=><article key={a.id} className="border-t pt-3"><strong>{a.title}</strong>{a.due_at&&<p className={muted}>Due {date(a.due_at)}</p>}<p>{a.instructions}</p>
        {child.submissions.filter(s=>s.assignment_id===a.id).slice(0,1).map(s=><p key={s.assignment_id}>{s.status} {s.score} {s.feedback}</p>)}</article>)}
    </> },
    { label: "Study plans", icon: "calendar", available: Boolean(child.study_plans?.length), content: <>
      <Plans plans={child.study_plans}/>
    </> },
  ]}/>
}

export function ParentPortal({id}:{id:string,school:string}){
  const actor=useAppSelector(state=>state.auth.user?.id)
  return actor?<FamilyView key={id+actor} id={id} actor={actor}/>:null
}

function FamilyView({id,actor}:{id:string,actor:string}){
  const {familyAccess}=useSchoolWorkspace()
  const [tab,title]=useSection()
  const [family,setFamily]=useState<Family>()
  const [choice,select]=useState("")
  const [revision,refresh]=useState(0)
  const [failed,setFailed]=useState(false)
  useEffect(()=>{
    const sync=()=>refresh(n=>n+1)
    window.addEventListener("tutor-notice-read",sync)
    return ()=>window.removeEventListener("tutor-notice-read",sync)
  },[])
  useEffect(()=>{
    const controller=new AbortController()
    // A response started before the tab was hidden can contain a learner
    // who has since been unlinked. Discard in-flight reads on suspension.
    let pending=true
    const suspend=()=>{if(pending)controller.abort()}
    const resume=()=>{
      if(controller.signal.aborted&&!document.hidden){
        cleanup()
        refresh(n=>n+1)
      }
    }
    const visibility=()=>document.hidden?suspend():resume()
    function cleanup(){
      window.removeEventListener("pagehide",suspend)
      window.removeEventListener("pageshow",resume)
      document.removeEventListener("visibilitychange",visibility)
    }
    window.addEventListener("pagehide",suspend)
    window.addEventListener("pageshow",resume)
    document.addEventListener("visibilitychange",visibility)
    if(document.hidden)suspend()
    const headers={"X-School-ID":id,"X-Tutor-Expected-Actor":actor}
    api.get<Family>("/api/portal/me",{headers,skipAuthRefresh:true,signal:controller.signal}).then(res=>{
      const data=res.data
      if(data.portal!=="parent"||res.headers["x-tutor-user-id"]!==actor)throw new Error()
      if(!controller.signal.aborted){setFamily(data);setFailed(false)}
    }).catch(()=>{if(!controller.signal.aborted){setFailed(true);setFamily(undefined)}})
      .finally(()=>{pending=false;if(!controller.signal.aborted)cleanup()})
    return ()=>{cleanup();controller.abort()}
  },[id,actor,revision])
  useLayoutEffect(()=>{
    if(!family)return
    const ids=(rows:Profile[])=>Array.from(new Set(rows.map(row=>row.student_id))).sort()
    const placements=[...family.children,...family.scheduled].flatMap(row=>row.placement?[row.placement]:[]).sort()
    const scope={school_id:id,active:ids(family.children),scheduled:ids(family.scheduled),placements}
    familyAccess.current=scope
    return ()=>{if(familyAccess.current===scope)familyAccess.current=null}
  },[id,family,familyAccess])
  const children:Profile[]=family?[...family.children,...family.scheduled]:[]
  const profile=children.find(c=>c.student_id===choice)??children[0]
  const active=family?.children.find(c=>c.student_id===profile?.student_id)
  const unread=family?.notices?.filter(n=>!n.is_read).length??0
  return <div className="mx-auto w-full min-w-0 max-w-6xl space-y-5 p-4 wrap-anywhere sm:p-7">
    <Cover title="Parent portal" refresh={()=>refresh(n=>n+1)}/>
    {failed?<p role="alert">Unable to load school records. Please refresh.</p>:!family?<p role="status">Loading family records…</p>:<>
      {tab!=="notices"&&profile&&<section className={panel}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div><p className="text-xs font-semibold uppercase tracking-wider text-primary">{active?"Enrolled":"Place reserved"}</p>
            <h2 className="mt-1 text-2xl font-semibold">{profile.name}</h2></div>
          {children.length>1&&<select aria-label="Choose learner" value={profile.student_id} onChange={e=>select(e.target.value)}
            className="max-w-full rounded-lg border bg-background p-3">{children.map(c=><option key={c.student_id} value={c.student_id}>{c.name} · {c.year}</option>)}</select>}
        </div>
        {(tab==="profile"||!active)&&<dl className="mt-5 grid grid-cols-2 gap-4 border-t pt-4 lg:grid-cols-4">
          {[["Admission number",profile.admission_number],["Grade",profile.grade?.replace(/^Grade-/,"Grade ")],["Class",profile.classroom],["Academic year",profile.year]].map(([key,value])=>
            <div key={key}><dt className={muted}>{key}</dt><dd className="font-semibold">{value||"Not assigned"}</dd></div>)}
        </dl>}
        {!active&&<p className="mt-4 rounded-xl bg-secondary p-3">Enrolment starts on {date(profile.start)}. Academic records will appear once the place becomes active.</p>}
      </section>}
      {tab!=="notices"&&!profile&&<p>No learners linked to this school account. Contact the school office.</p>}
      {tab==="profile"&&active&&<SharedRecord key={id+active.student_id} school={id} student={active.student_id}/>}
      {tab==="profile"?<Widgets items={{shortcuts:<Shortcuts prefix="/dashboard?family="
        items={sections.slice(1).filter(([key])=>active||key==="notices")}
        summary={{notices:unread+" unread",...active&&{
              fees:money(active.currency,active.statement.balance)+" outstanding",attendance:count(active.attendance_days.length,"day")+" recorded",
              timetable:count(active.schedule.length,"weekly period"),results:count(active.results.length,"published result"),classwork:count(active.assignments.length,"assignment")
        }}}/>}}/>:tab==="notices"?<><h2 className="text-xl font-bold">Announcements</h2>
        {family.notices?.length?<Notices id={id} manage={false} items={family.notices} refresh={()=>refresh(n=>n+1)}/>:<p className={panel}>No school announcements yet.</p>}
      </>:active&&<section className={panel}><h2 className="mb-3 text-xl font-bold">{title}</h2><Records child={active} tab={tab}/></section>}
    </>}
  </div>
}

function ParentReport({student,term,stamp,confirmed,period}:{period:string;student:string;term:string;stamp:string;confirmed:boolean}){
  const {workspace,verifySchoolSession}=useSchoolWorkspace()
  const actor=useAppSelector(state=>state.auth.user?.id)
  const [url,setUrl]=useState("")
  const [received,ack]=useState(confirmed)
  const receipt=useRef<HTMLSpanElement>(null)
  const [busy,block]=useState(false)
  const [error,notify]=useState("")
  const [checking,checkOnly]=useState(false)
  const [attempt,resetDialog]=useState(0)
  const [message,explain]=useState("")
  const [outcome,finishCheck]=useState(0)
  const messageId=useId()
  const retry=useRef<HTMLButtonElement>(null)
  const feedback=useRef<HTMLParagraphElement>(null)
  useEffect(()=>{
    if(!outcome||busy)return
    if(received&&!confirmed&&receipt.current)return focusStatus(receipt.current,true)
    const target=message?(checking?retry:feedback).current:null
    if(!target)return
    // Both dialogs can finish restoring focus after the first successful
    // frame. Repair a stranded body focus only until the user takes over.
    const deadline=performance.now()+450
    let frame=0
    function stop(){
      cancelAnimationFrame(frame)
      document.removeEventListener("keydown",stop,true)
      document.removeEventListener("pointerdown",stop,true)
    }
    function focusResult(){
      if(!target?.isConnected||document.hidden||document.querySelector("dialog[open]"))return stop()
      if(document.activeElement===document.body)target.focus()
      if(performance.now()<deadline)frame=requestAnimationFrame(focusResult)
      else stop()
    }
    document.addEventListener("keydown",stop,true)
    document.addEventListener("pointerdown",stop,true)
    frame=requestAnimationFrame(focusResult)
    return stop
  },[checking,busy,message,outcome,received,confirmed])
  useEffect(()=>()=>{if(url)URL.revokeObjectURL(url)},[url])
  async function act(action:"open"|"confirm"|"check",source:HTMLButtonElement){
    if(!workspace||!actor||busy||!(await verifySchoolSession(source))||!source.isConnected||document.hidden)return
    const headers={"X-School-ID":workspace.school.id,"X-Tutor-Expected-Actor":actor}
    const options={headers,skipAuthRefresh:true,timeout:10000}
    const path="/api/academic/report-cards/"+student
    const version=path+"/"+term
    block(true);notify("")
    try{
      if(action==="open"){
        const {data,headers:reply}=await api.get<Blob>(path+"/pdf",{...options,
          responseType:"blob",params:{term_id:term,inline:true,publication:stamp}})
        if(data.type!=="application/pdf"||reply["x-tutor-user-id"]!==actor)throw Error()
        if(!source.isConnected||document.hidden||!(await verifySchoolSession(source))||
          !source.isConnected||document.hidden)return
        setUrl(URL.createObjectURL(data))
        return
      }
      let recorded=false
      if(action==="confirm"&&!checking){
        try{
          const result=await api.post(version+"/confirm",{publication:stamp},options)
          recorded=result.headers["x-tutor-user-id"]===actor&&result.data?.confirmed===true
        }catch(e){
          if(isAxiosError(e)&&[401,403,404,409].includes(e.response?.status??0))throw e
        }
      }
      if(!recorded){
        // A missing response can follow a committed change. Never replay the POST.
        const {data,headers:reply}=await api.get(version+"/receipt",{...options,params:{publication:stamp}})
        if(reply["x-tutor-user-id"]!==actor||data.school_id!==workspace.school.id||
          data.student!==student||data.term!==term||data.publication!==stamp||typeof data.confirmed!=="boolean")throw Error()
        recorded=data.confirmed
      }
      // Two guardians can have identical roles and links. A valid response
      // for the previous account cannot establish the current user's status.
      if(!source.isConnected||document.hidden||!(await verifySchoolSession(source))||
        !source.isConnected||document.hidden)throw Error()
      checkOnly(false)
      if(recorded){explain("");ack(true)}
      else{
        resetDialog(n=>n+1)
        explain("No receipt is recorded for this report. You can confirm it now.")
      }
    }catch(e){
      const status=isAxiosError(e)?e.response?.status:undefined
      if(status===401||status===403){window.location.reload();return}
      if(action==="open")notify("Report unavailable. Refresh the report list.")
      else if(status===404||status===409){
        checkOnly(true)
        explain("Report changed or unavailable. Refresh the report list before confirming.")
      }else{
        checkOnly(true)
        explain("Receipt status unavailable. Check again without resending your confirmation.")
      }
    }finally{
      block(false)
      // Consecutive failures can carry identical text, even when React
      // batches the intermediate loading state. Restore focus each time.
      if(action!=="open")finishCheck(n=>n+1)
    }
  }
  return <div className="space-y-3">
    <p className={muted}>The school records report opens, downloads and receipt confirmations. Any of these stops reminders for this copy.</p>
    <div className="flex flex-wrap items-center gap-2">
      <Button disabled={busy} onClick={e=>url?setUrl(""):act("open",e.currentTarget)}>{url?"Close report":"Open report"}</Button>
      {/* Keep the live region mounted while a confirmation or retry is in flight.
          A newly inserted, already populated status can miss the change event. */}
      <span ref={receipt} role="status" aria-live="polite" aria-relevant="additions text" aria-atomic="true"
        aria-label={received?"Receipt confirmed":undefined} tabIndex={received?-1:undefined}
        className={received?"rounded-sm focus-visible:ring-2":"sr-only"}>{received?"Receipt confirmed":""}</span>
      {received?null:checking?<Button ref={retry} className="transition-colors" aria-disabled={busy} aria-describedby={messageId}
          onClick={e=>act("check",e.currentTarget)}>Check receipt status</Button>:
        <FormDialog key={attempt} title="Confirm receipt" busy={busy}>
        <p>Confirm that you received the {period} report card. This stops reminders for this copy.</p>
        <Button disabled={busy} onClick={e=>act("confirm",e.currentTarget)}>Confirm receipt</Button>
      </FormDialog>}
    </div>
    {error&&<p role="alert">{error}</p>}
    {message&&<p role="status" ref={feedback} id={messageId} tabIndex={-1} className="rounded-sm focus-visible:ring-2">{message}</p>}
    {url&&<><a className="underline" href={url} target="_blank" rel="noreferrer">View PDF in browser</a>
      <iframe className="h-[60vh] w-full rounded border" src={url} title="Published term report"/></>}
  </div>
}
