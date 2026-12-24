"use client"
import {Community} from "./community"
import {Skills} from "./skills"
import {LearnerPaths} from "./learning-paths"

import {SharedRecord} from "./school-records"

import { TaskViews } from "@/components/task-views"
import {useEffect,useState} from "react"
import Link from "next/link"
import {ArrowUpRight,RefreshCw} from "lucide-react"
import api from "@/lib/axios-setup"
import type {StudyPlan} from "@/api/tutor"
import {Notices,Plans,type Notice} from "./family-hub"
import {AcademicView,type AcademicRecords} from "./parent-portal"
import {config,muted,panel} from "./portal-controls"
import {sections,useSection} from "./student-navigation"
import {MyCourses} from "./programmes"
import {StudentPractice} from "./practice"
import {StudentQuizzes} from "./student-quizzes"
import {Assignment,Resource,Submitted,type Submission,type Task} from "./student-work"
import {failure} from "./school-services"

type Student=AcademicRecords & {
  name:string,admission_number:string,grade:string,classroom:string,year:string
  notices?:Notice[],subjects:Record<string,string>,learning:boolean
  assignments:Task[],submissions:Submission[],study_plans:StudyPlan[]
  lessons:{id:string,title:string,subject_id:string,summary?:string,body?:string,resource_url?:string}[]
}
const learningTabs=["assignments","submissions","quizzes","materials","practice"]

function Overview({data}:{data:Student}){
  const submitted=new Set(data.submissions.map(s=>s.assignment_id))
  const remaining=data.assignments.filter(t=>!submitted.has(t.id))
  const summaries:Record<string,string>={
    community:"Study groups and discussions",assignments:remaining.length+" to submit",submissions:data.submissions.length+" submitted",
    courses:"Registration and credit transcript",practice:"Review topics and check your answers",
    quizzes:"View open quizzes",attendance:data.attendance_days.length+" days recorded",
    results:data.results.length+" published",timetable:"Weekly schedule",
    materials:data.lessons.length+" lessons",notices:(data.notices?.filter(n=>!n.is_read).length??0)+" unread"
  }
  return <>
    <section className={panel}>
      <div><h2 className="text-2xl font-semibold">{data.name}</h2><p className={muted}>Admission number · {data.admission_number}</p></div>
      <div className="flex flex-wrap gap-2">{[data.grade?.replace(/^Grade-/,"Grade "),data.classroom,data.year].map((item,i)=>item&&
        <span key={i} className="rounded-lg bg-secondary px-3 py-2 text-sm font-medium">{item}</span>)}</div>
      {remaining[0]?.due_at&&<Link href="/dashboard?learn=assignments" className="block border-t pt-3 font-medium hover:underline">
        Next deadline · {remaining[0].title} · {new Date(remaining[0].due_at).toLocaleString()}</Link>}
    </section>
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {sections.slice(1).filter(([key])=>data.learning||!learningTabs.includes(key)).map(([key,label,Icon])=>
        <Link key={key} href={"/dashboard?learn="+key} className={panel+" hover:border-primary"}>
          <div className="flex items-center justify-between"><span className="rounded-xl bg-secondary p-3 text-primary"><Icon size={22}/></span><ArrowUpRight size={18}/></div>
          <div><h3 className="font-semibold">{label}</h3><p className={muted}>{summaries[key]}</p></div>
        </Link>)}
    </div>
  </>
}

function Contents({id,tab,data,refresh}:{id:string,tab:string,data:Student,refresh:()=>void}){
  if(tab==="community")return <Community key={id} school={id}/>
  if(tab==="home")return <><Overview data={data}/><SharedRecord key={id+data.student_id} school={id} student={data.student_id}/></>
  if(!data.learning&&learningTabs.includes(tab))return <p className={panel}>Online learning is disabled for this school.</p>
  if(tab==="notices")return data.notices?.length?<Notices id={id} manage={false} items={data.notices} refresh={refresh}/>:<p>No school announcements yet.</p>
  if(tab==="practice")return <StudentPractice key={data.student_id} id={id} student={data.student_id} subjects={data.subjects}/>
  if(tab==="quizzes")return <StudentQuizzes id={id} refresh={refresh}/>
  if(tab==="materials")return <TaskViews label="Learning materials" tasks={[
    { label: "Lessons", icon: "list", content: <>
      {!data.lessons.length&&<p>No lessons published for your class yet.</p>}
      {data.lessons.map(l=><details className={panel} key={l.id}>
        <summary className="cursor-pointer font-semibold">{data.subjects[l.subject_id]} · {l.title}</summary>
        {l.summary&&<p className={muted}>{l.summary}</p>}
        <p className="whitespace-pre-wrap">{l.body}</p>
        <Resource url={l.resource_url} label="Open learning resource"/>
      </details>)}
    </> },
    { label: "Learning paths", icon: "list", content: <LearnerPaths key={id} school={id} lessons={data.lessons} subjects={data.subjects}/> },
    { label: "Skills portfolio", icon: "list", content: <Skills key={id} school={id}/> },
    { label: "Study plans", icon: "calendar", available: Boolean(data.study_plans?.length), content: <>
      <Plans plans={data.study_plans}/>
    </> },
  ]}/>
  if(tab==="assignments")return data.assignments.length?<TaskViews label="Choose assignment" tasks={
      data.assignments.map((t,index)=>({
        key:t.id, label:(index+1)+". "+(data.subjects[t.subject_id]||"Assignment")+" · "+t.title, icon:"document",
        content:<Assignment task={t} id={id} subject={data.subjects[t.subject_id]} refresh={refresh}
          latest={data.submissions.find(s=>s.assignment_id===t.id)}/>
      }))
    }/>:<p>No assignments published for your class yet.</p>
  if(tab==="submissions")return data.submissions.length?data.submissions.map(s=>
    <Submitted key={s.id} work={s} task={data.assignments.find(t=>t.id===s.assignment_id)}/>):<p>You haven’t submitted any work yet.</p>
  return <section className={panel}><AcademicView child={data} tab={tab}/></section>
}

type Reserved=Pick<Student,"name"|"admission_number"|"grade"|"classroom"|"year"> & {
  status:"scheduled",start:string
}

function ReservedPlace({data}:{data:Reserved}){
  const date=new Date(data.start+"T12:00:00").toLocaleDateString("en-GB",{day:"numeric",month:"long",year:"numeric"})
  return <section className={panel}>
    <div><p className="text-sm font-semibold text-primary">Place reserved</p>
      <h2 className="mt-1 text-2xl font-semibold">{data.name}</h2></div>
    <dl className="grid grid-cols-2 gap-4 border-t pt-4 lg:grid-cols-4">
      {[["Admission number",data.admission_number],["Grade",data.grade?.replace(/^Grade-/,"Grade ")],
        ["Class",data.classroom],["Academic year",data.year]].map(([label,value])=>
        <div key={label}><dt className={muted}>{label}</dt><dd className="font-semibold">{value||"Pending"}</dd></div>)}
    </dl>
    <p className="rounded-xl bg-secondary p-4">Your enrolment starts on <strong>{date}</strong>. Classwork and school records will appear once your place becomes active.</p>
  </section>
}

export function StudentPortal({id,school}:{id:string,school:string}){
  const [tab,title]=useSection()
  const [data,update]=useState<Student|Reserved>()
  const [error,fail]=useState("")
  const [revision,set]=useState(0)
  const refresh=()=>set(v=>v+1)
  useEffect(()=>{
    const controller=new AbortController()
    api.get<Student|Reserved>("/api/portal/me",{...config(id),signal:controller.signal}).then(res=>{
      if(!controller.signal.aborted){update(res.data);fail("")}
    }).catch(e=>{if(!controller.signal.aborted){update(undefined);fail(failure(e))}})
    return ()=>controller.abort()
  },[id,revision])
  return <main className="mx-auto w-full min-w-0 max-w-6xl space-y-5 p-4 wrap-anywhere sm:p-7">
    {tab!=="community"&&<header className="ithute-cover flex flex-wrap items-center justify-between gap-4 rounded-2xl p-6 text-white">
      <div><p className="text-xs font-semibold uppercase tracking-widest text-ithute-mint">Student portal</p>
        <h1 className="mt-1 text-2xl font-bold">{school}</h1></div>
      <button className="flex items-center gap-2 rounded-xl border border-white/40 px-4 py-2 text-sm" onClick={refresh}><RefreshCw size={16}/>Refresh</button>
    </header>}
    {tab!=="home"&&data&&!("status" in data)&&<h2 className="text-xl font-bold">{title}</h2>}
    {error?<p role="alert">{error} Refresh or contact your school office.</p>:!data?<p role="status">Loading your school records…</p>:
      tab==="courses"?<MyCourses key={id+revision} school={id}/>:"status" in data?<ReservedPlace data={data}/>:<Contents key={tab==="practice"?revision:0} id={id} tab={tab} data={data} refresh={refresh}/>}
  </main>
}
