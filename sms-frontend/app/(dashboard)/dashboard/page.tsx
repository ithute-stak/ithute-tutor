"use client"

import { TaskViews } from "@/components/task-views"
import { useEffect, useState } from "react"
import { Schedule, Notices, Plans, type Slot, type Notice } from "@/components/family-hub"
import type { StudyPlan } from "@/api/tutor"
import { registrationLabel } from "@/components/registration-review"
import { SchoolDownload } from "@/components/school-download"
import Link from "next/link"
import {Widgets} from "@/components/portal-experience"
import {Cover,Shortcuts,management,AttendanceTrend} from "@/components/dashboard-home"
import { GraduationCap, Presentation, BookOpen, ClipboardCheck, ArrowUpRight, CheckCircle2, Circle } from "lucide-react"
import { Button } from "@/components/ui/button"
import { useSchoolWorkspace } from "@/provider/school_workspace_provider"
import api from "@/lib/axios-setup"
import { StudentRegisterDialog } from "./_components/_person/register_student"
import { TeacherRegisterDialog } from "./_components/_person/register_teacher"
import { ClassRegisterDialog } from "./_components/class_grade"

type Learner = {
  student_id: string; name: string | null
  assignments: {id: string; title: string; instructions:string; due_at: string | null}[]
  reports?: {id:string;name:string;start:string}[]
  attendance?: Record<string,number>; fee_balance?:string; currency?:string
  results: unknown[]; submissions: {assignment_id:string;status:string;score?:number;feedback?:string}[]
  schedule?:Slot[]; study_plans?:StudyPlan[]
  lessons?:{id:string;title:string;summary?:string;body?:string}[]
}
type Overview = {portal: "management"; classes: number; active_students: number; teachers: number;
  pending_submissions: number; academic_year: string | null}
type Portal = (Overview | {portal: "parent"; children: Learner[]; scheduled?:{name:string;year:string;start:string;student_id:string}[]} | ({portal: "student"} & Learner)
  | {portal: "teacher"; teaching_assignments: unknown[]; pending_marking: unknown[]}
  | {portal: "staff"}) & {notices?:Notice[]; schedule?:Slot[]}

function Metrics({items}: {items: [string, number, typeof GraduationCap][]}) {
  const colors=["bg-secondary text-primary","bg-sky-500/10 text-chart-2","bg-amber-500/15 text-chart-3","bg-violet-500/10 text-chart-4"]
  return <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
    {items.map(([name,count,Icon],i)=><div key={name} className="tutor-panel flex flex-col gap-3 rounded-2xl border p-4 sm:flex-row sm:items-center sm:gap-4 sm:p-5">
      <span className={"w-fit rounded-xl p-3 "+colors[i]}><Icon className="size-5" aria-hidden/></span>
      <div className="flex flex-col-reverse gap-1">
        <p className="text-sm font-medium text-muted-foreground">{name}</p>
        <p className="text-3xl leading-none font-semibold tracking-tight tabular-nums">{count.toLocaleString()}</p>
      </div>
    </div>)}
  </div>
}

function Learning({learner}: {learner: Learner}) {
  return <article className="space-y-4 rounded-xl border bg-card p-5">
    <h2 className="text-lg font-semibold">{learner.name || "My learning"}</h2>
    <p className="text-sm text-muted-foreground">{learner.results.length} recent published results · {learner.submissions.length} recent submissions</p>
    <div className="grid gap-3 sm:grid-cols-2">
      <div className="rounded-lg bg-muted p-4">Outstanding fees<p className="text-lg font-semibold">{learner.currency} {learner.fee_balance}</p></div>
      <div className="rounded-lg bg-muted p-4">Attendance at this school<p className="capitalize">{Object.entries(learner.attendance??{}).map(([s,n])=>s+" "+n).join(" · ")||"No entries"}</p></div>
    </div>
    <div className="flex flex-wrap gap-2">{learner.reports?.map(t=><SchoolDownload key={t.id}
      url={"/academic/report-cards/"+learner.student_id+"/pdf?term_id="+t.id}
      label={t.name+" · "+t.start.slice(0,4)+" report"} filename={"report-"+learner.student_id+"-"+t.id}/>)}</div>
    <Schedule items={learner.schedule}/>
    <Plans plans={learner.study_plans}/>
    {learner.lessons?.map(l=><details key={l.id} className="border-t pt-3">
      <summary className="cursor-pointer font-medium">{l.title}</summary>
      <p>{l.summary}</p><p className="whitespace-pre-line">{l.body}</p>
    </details>)}
    {learner.assignments.length === 0 && <p>No published assignments yet.</p>}
    {learner.assignments.map(task => <div key={task.id} className="flex flex-wrap justify-between gap-3 border-t pt-3">
      <div><strong>{task.title}</strong><p>{task.instructions}</p>
        {learner.submissions.filter(s=>s.assignment_id===task.id).slice(0,1).map(s=>
          <p key={s.assignment_id} className="text-sm text-primary">{s.status} {s.score} {s.feedback}</p>)}</div><span className="text-sm text-muted-foreground">{task.due_at ? new Date(task.due_at).toLocaleDateString() : "No due date"}</span>
    </div>)}
  </article>
}

function Setup({overview, profile}: {overview: Overview; profile: boolean}) {
  const items: [string, boolean, string][] = [
    ["School profile and contact details", profile, "school-profile"],
    ["Current academic year", !!overview.academic_year, "academics"],
    ["Classes offered", overview.classes > 0, "course"],
    ["Teaching staff", overview.teachers > 0, "teachers"],
    ["Student enrolment", overview.active_students > 0, "students"],
  ]
  const complete=items.filter(item=>item[1]).length
  return <section className="tutor-panel rounded-2xl border p-4 sm:p-5">
    <div className="mb-4 flex flex-wrap items-center justify-between gap-2"><h2 className="text-lg font-semibold">School setup</h2>
      <span className="rounded-full bg-secondary px-3 py-1 text-xs font-semibold text-secondary-foreground">{complete} of {items.length} complete</span></div>
    <div className="mb-2 h-1.5 overflow-hidden rounded-full bg-muted"><div className="h-full rounded-full bg-primary" style={{width:100*complete/items.length+"%"}}/></div>
    {items.map(([title, done, path]) => <Link key={path} href={"/dashboard/"+path}
      className="flex items-center gap-3 border-b py-3 last:border-none text-sm hover:text-primary">
      {done ? <CheckCircle2 aria-label="Complete" className="size-5 text-primary"/> :
        <Circle aria-label="Pending" className="size-5 text-muted-foreground"/>}
      {title}<ArrowUpRight className="ml-auto size-4"/>
    </Link>)}
  </section>
}

export default function Page() {
  const {workspace, refreshWorkspace} = useSchoolWorkspace()
  const [revision, refresh] = useState(0)
  const [portal, setPortal] = useState<Portal>()
  const [failed, setFailed] = useState(false)
  const id = workspace?.school.id
  useEffect(()=>{
    const sync=()=>refresh(n=>n+1)
    window.addEventListener("tutor-notice-read",sync)
    return ()=>window.removeEventListener("tutor-notice-read",sync)
  },[])
  useEffect(() => {
    if (!id) return
    const controller = new AbortController()
    api.get<Portal>("/api/portal/me", {signal: controller.signal, headers: {"X-School-ID": id}})
      .then(res => { if (!controller.signal.aborted) setPortal(res.data) })
      .catch(() => { if (!controller.signal.aborted) setFailed(true) })
    return () => controller.abort()
  }, [id, revision])
  if (!workspace) return null
  const {school, role, is_platform_admin} = workspace
  const admin = is_platform_admin || role === "school_admin"
  return <main className="space-y-5">
    <Cover title={role.replaceAll("_"," ")} refresh={()=>{setFailed(false);refresh(n=>n+1);void refreshWorkspace()}}
      subtitle={[registrationLabel(school.verification_status,school.is_registered),portal?.portal==="management"&&portal.academic_year].filter(Boolean).join(" · ")}/>
    {failed ? <p role="alert">Could not load this workspace. Check your access and refresh.</p> : !portal ? <p role="status">Loading school records…</p> : null}
    <TaskViews key={school.id} label="Dashboard tasks" tasks={[
      { label: "Overview", icon: "overview", content: <>
        {portal?.portal === "management" && <>
          <Widgets items={{metrics:<Metrics items={[["Enrolled students", portal.active_students, GraduationCap], ["Teachers", portal.teachers, Presentation],
            ["Classes", portal.classes, BookOpen], ["Awaiting marking", portal.pending_submissions, ClipboardCheck]]}/>
          ,attendance:admin&&<AttendanceTrend/>,shortcuts:admin&&<Shortcuts items={management} prefix="/dashboard/"/>}}/>
        </>}
        {portal?.portal === "teacher" && <Metrics items={[["Teaching assignments", portal.teaching_assignments.length, BookOpen],
          ["Recent work awaiting marking", portal.pending_marking.length, ClipboardCheck]]}/>}
        {portal?.portal === "teacher" && <Schedule items={portal.schedule}/>}
        {portal?.portal === "student" && <Learning learner={portal}/>}
        {portal?.portal === "parent" && portal.scheduled?.map(item=><article key={item.student_id} className="space-y-2 rounded-xl border bg-card p-5">
          <h2 className="text-lg font-semibold">{item.name}</h2>
          <p>Place reserved for {item.year}. Enrolment starts on {item.start}.</p>
        </article>)}
        {portal?.portal === "parent" && (portal.children.length ? portal.children.map(child => <Learning key={child.student_id} learner={child}/>) :
          portal.scheduled?.length ? null : <p>No enrolled learners are linked to your account at this school.</p>)}
        {portal?.portal === "staff" && <><p>Choose a school service from the navigation menu.</p><Widgets items={{}}/></>}
      </> },
      { label: "Registration", icon: "add", available: Boolean(admin && portal?.portal==="management"), content: <>
        {portal?.portal==="management"&&<>
        {admin && <div className="dashboard-actions flex flex-wrap items-center gap-2">
          <StudentRegisterDialog/><TeacherRegisterDialog/><ClassRegisterDialog/>{is_platform_admin ?
          <Button variant="outline" asChild><Link href="/onboarding/school">Add school</Link></Button> :
          <Button variant="outline" asChild><Link href="/dashboard/school-profile">School registration</Link></Button>}</div>}
        </>}
      </> },
      { label: "Setup", icon: "settings", available: Boolean(admin && portal?.portal==="management"), content: <>
        {portal?.portal==="management"&&<Setup overview={portal} profile={!!school.address && !!(school.phone || school.email)}/>}
      </> },
      { label: "Services", icon: "list", content: <>
        <div className="flex flex-wrap gap-3 px-5 pb-5">
          {admin && <Button asChild><Link href="/dashboard/setup">Configure school</Link></Button>}
          {(admin || ["principal","vice_principal","registrar","teacher","class_teacher"].includes(role)) && <Button asChild><Link href="/dashboard/students/attendance">Class register</Link></Button>}
          {admin && <Button variant="outline" asChild><Link href="/dashboard/access">User management</Link></Button>}
          {(admin||["principal","vice_principal","teacher","class_teacher"].includes(role))&&<>
            <Button variant="outline" asChild><Link href="/dashboard/timetable">Timetable</Link></Button>
            <Button variant="outline" asChild><Link href="/dashboard/exams">Assessments</Link></Button>
            <Button variant="outline" asChild><Link href="/dashboard/results">Results</Link></Button>
          </>}
          {portal?.portal === "management" && <Button variant="outline" asChild><Link href="/dashboard/academics">Academic calendar</Link></Button>}
          {(admin || ["bursar","accountant","cashier","payroll_officer","hr_manager"].includes(role)) && <Button asChild><Link href="/dashboard/payments">Payments</Link></Button>}
          {portal?.portal!=="parent" && <Button variant="outline" asChild><Link href="/dashboard/learning">Learning centre</Link></Button>}
          {["student","teacher","management"].includes(portal?.portal??"") && <>
            <Button variant="outline" asChild><Link href="/dashboard/tutor">Tutor</Link></Button>
            <Button variant="outline" asChild><Link href="/dashboard/quiz">Online quizzes</Link></Button></>}
          {admin || ["principal","vice_principal","registrar","librarian","transport_manager","procurement_officer","store_keeper"].includes(role)
            ? <Button variant="outline" asChild><Link href="/dashboard/operations">School operations</Link></Button> : null}
          <Button variant="outline" asChild><a href="/research/?view=school">Mobile school</a></Button>
        </div>
      </> },
      { label: "Notices", icon: "document", available: Boolean(portal && (admin || ["principal","vice_principal"].includes(role)||portal.notices?.length)), content: <>
        {portal && <Notices key={school.id} id={school.id} manage={admin || ["principal","vice_principal"].includes(role)}
          items={portal.notices} refresh={()=>refresh(n=>n+1)}/>}
      </> },
    ]}/>
  </main>
}
