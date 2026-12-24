"use client"
import {Skills} from "./skills"
import {ManagePaths} from "./learning-paths"
import {DatedSchedule} from "./dated-schedule"

import {useEffect,useState} from "react"
import Link from "next/link"
import {Widgets} from "./portal-experience"
import {Cover,Shortcuts} from "./dashboard-home"
import api from "@/lib/axios-setup"
import {Notices,type Notice,type Slot} from "./family-hub"
import {Assignments} from "./teacher-assignments"
import {sections,useSection} from "./teacher-navigation"
import {Attendance,Assessments,type Course} from "./teacher-records"
import {config,field,muted,panel} from "./portal-controls"

type Home={lessons?:boolean,today:string,learning:boolean,teaching_assignments:Course[],schedule:(Slot & {assignment_id:string})[],
  pending_marking:{class_id:string,subject_id:string}[],notices?:Notice[]}

function room(c:Course){return c.grade.replace(/^Grade-/,"Grade ")+" · "+c.classroom}
function period(c:Course){return c.year+(c.terms.length===1?" · "+c.terms[0].name:"")}

function Timetable({home}:{home:Home}){
  return <><DatedSchedule/><details className={panel}><summary className="cursor-pointer">Weekly template · excludes date changes</summary>
    {!home.schedule.length&&<p>No periods scheduled.</p>}
    {Array.from(new Set(home.schedule.map(s=>s.day))).map(day=><div key={day}>
      <h3 className="mb-2 font-semibold text-primary">{day}</h3>
      {home.schedule.filter(s=>s.day===day).map(s=>{
        const c=home.teaching_assignments.find(c=>c.id===s.assignment_id)
        return <div key={s.time+s.assignment_id} className="flex flex-wrap gap-x-6 border-t py-3">
          <b className="tabular-nums">{s.time}</b><span>{s.subject}</span>
          <span className={muted}>{c&&room(c)} {s.room&&" · "+s.room}</span>
        </div>
      })}
    </div>)}
  </details></>
}

export function TeacherPortal({id}:{id:string,school:string}){
  const [tab]=useSection()
  const [home,setHome]=useState<Home>()
  const [failed,fail]=useState(false)
  const [revision,set]=useState(0)
  const [selected,select]=useState("")
  const refresh=()=>set(v=>v+1)
  useEffect(()=>{
    const sync=()=>set(n=>n+1)
    window.addEventListener("tutor-notice-read",sync)
    return ()=>window.removeEventListener("tutor-notice-read",sync)
  },[])
  useEffect(()=>{
    const controller=new AbortController()
    api.get<Home>("/api/portal/me",{...config(id),signal:controller.signal}).then(({data})=>{
      if(!controller.signal.aborted){setHome(data);fail(false)}
    }).catch(()=>{if(!controller.signal.aborted)fail(true)})
    return ()=>controller.abort()
  },[id,revision])
  const courses=home?.teaching_assignments??[]
  const course=courses.find(c=>c.id===selected)??courses.find(c=>c.current)??courses[0]
  const missing=<p className={panel}>No classes assigned. Ask your school office to check your teaching assignments.</p>
  return <main className="mx-auto w-full min-w-0 max-w-6xl space-y-5 p-4 wrap-anywhere sm:p-7">
    <Cover title="Teacher portal" refresh={refresh}/>
    {failed?<p role="alert">Unable to load teaching records. Refresh or ask the school office to check your teacher profile.</p>:
    !home?<p role="status">Loading teaching records…</p>:tab==="timetable"?<Timetable home={home}/>:
    tab==="notices"?<><h2 className="text-xl font-bold">Announcements</h2>
      {home.notices?.length?<Notices id={id} manage={false} items={home.notices} refresh={refresh}/>:<p className={panel}>No announcements yet.</p>}</>:
    tab==="classes"?<>
      <Widgets items={{metrics:<div className="grid grid-cols-3 gap-2 sm:gap-3">
        {[[new Set(courses.map(c=>c.class_id)).size,"Classes"],[new Set(courses.map(c=>c.subject_id)).size,"Subjects"],[home.pending_marking.length,"To grade"]].map(([n,label])=>
          <div className="rounded-2xl border bg-card p-2 sm:p-4" key={label}><strong className="text-2xl">{n}</strong><p className={muted}>{label}</p></div>)}
      </div>
      ,shortcuts:<Shortcuts prefix="/dashboard?teach=" items={sections.slice(1).filter(([key])=>
        key==="notices"||key==="timetable"||!!courses.length&&(home.learning||!["assignments","skills","paths"].includes(key)))}/>}}/>
      <h2 className="text-xl font-bold">Classes &amp; subjects</h2>
      {!courses.length&&missing}
      <div className="grid gap-4 lg:grid-cols-2">{courses.map(c=>{
        const count=home.pending_marking.filter(p=>p.class_id===c.class_id&&p.subject_id===c.subject_id).length
        return <article key={c.id} className={panel}>
          <div><p className={muted}>{period(c)}{c.is_class_teacher?" · Class teacher":""}</p>
            <h3 className="mt-1 text-xl font-semibold">{c.subject}</h3><p>{room(c)}</p></div>
          <div className="flex flex-wrap gap-2">
            {[["attendance","Attendance"],["assessments","Assessments"],["marks","Marks"],...(home.learning&&c.current?[["assignments",count?count+" to grade":"Assignments"]]:[])].map(([key,title])=>
              <Link key={key} href={"/dashboard?teach="+key} onClick={()=>select(c.id)} className="rounded-lg bg-secondary px-3 py-2 text-sm font-semibold hover:underline">{title}</Link>)}
          </div>
        </article>
      })}</div>
    </>:!course?missing:<>
      <label className="block font-medium">Class and subject
        <select value={course.id} onChange={e=>select(e.target.value)} className={field+" mt-2"}>
          {courses.map(c=><option key={c.id} value={c.id}>{room(c)} · {c.subject} · {period(c)}</option>)}
        </select>
      </label>
      {tab==="attendance"?<Attendance lessons={home.lessons} key={course.id} id={id} course={course} today={home.today}/>:
       tab==="skills"?home.learning&&course.current?<Skills key={course.id} school={id} room={course.class_id} subject={course.subject_id}/>:<p>Select a current course with online learning enabled.</p>:
       tab==="paths"?home.learning&&course.current?<ManagePaths key={course.id} school={id} room={course.class_id} subject={course.subject_id} teacher/>:<p>Learning paths require an active course and online learning.</p>:
       tab==="assignments"?home.learning&&course.current?<Assignments key={course.id} id={id} course={course} today={home.today} refresh={refresh}/>:
       <p>{home.learning?"Choose a current teaching assignment.":"Online assignments are disabled for this school."}</p>:
       <Assessments key={course.id} id={id} course={course} today={home.today} marks={tab==="marks"}/>}
    </>}
  </main>
}
