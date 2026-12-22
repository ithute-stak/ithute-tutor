"use client"

import { useEffect, useState } from "react"
import { Schedule, Notices, Plans, type Slot, type Notice } from "@/components/family-hub"
import type { StudyPlan } from "@/api/tutor"
import { SchoolDownload } from "@/components/school-download"
import Link from "next/link"
import { ArrowUpRight, CheckCircle2, Circle, RefreshCw } from "lucide-react"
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
type Portal = (Overview | {portal: "parent"; children: Learner[]} | ({portal: "student"} & Learner)
  | {portal: "teacher"; teaching_assignments: unknown[]; pending_marking: unknown[]}
  | {portal: "staff"}) & {notices?:Notice[]; schedule?:Slot[]}

function Metrics({items}: {items: [string, number][]}) {
  return <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
    {items.map(([name, count]) => <div className="rounded-xl border bg-card p-5" key={name}>
      <p className="text-sm text-muted-foreground">{name}</p>
      <p className="mt-2 text-3xl font-semibold tabular-nums">{count.toLocaleString()}</p>
    </div>)}
  </div>
}

function Learning({learner}: {learner: Learner}) {
  return <article className="space-y-4 rounded-xl border p-5">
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
          <p key={s.assignment_id} className="text-sm text-teal-700">{s.status} {s.score} {s.feedback}</p>)}</div><span className="text-sm text-muted-foreground">{task.due_at ? new Date(task.due_at).toLocaleDateString() : "No due date"}</span>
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
  return <section className="rounded-xl border p-5">
    <div className="mb-4 flex justify-between"><h2 className="font-semibold">School setup</h2>
      <span className="text-sm text-muted-foreground">{items.filter(item => item[1]).length} of {items.length} complete</span></div>
    {items.map(([title, done, path]) => <Link key={path} href={"/dashboard/"+path}
      className="flex items-center gap-3 border-t py-4 text-sm hover:text-teal-700">
      {done ? <CheckCircle2 aria-label="Complete" className="size-5 text-teal-600"/> :
        <Circle aria-label="Pending" className="size-5 text-muted-foreground"/>}
      {title}<ArrowUpRight className="ml-auto size-4"/>
    </Link>)}
  </section>
}

export default function Page() {
  const {workspace} = useSchoolWorkspace()
  const [revision, refresh] = useState(0)
  const [portal, setPortal] = useState<Portal>()
  const [failed, setFailed] = useState(false)
  const id = workspace?.school.id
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
    <header className="flex flex-wrap items-center justify-between gap-4 rounded-2xl bg-slate-950 p-6 text-white">
      <div><p className="text-sm capitalize text-teal-300">{role.replaceAll("_"," ")}</p>
        <h1 className="my-2 text-2xl font-semibold tracking-tight">{school.name}</h1>
        <p className="text-sm text-slate-300">{school.is_registered ? "Registration verified" : "Awaiting registration verification"}
          {portal?.portal === "management" && portal.academic_year && " · " + portal.academic_year}</p></div>
      <Button variant="secondary" onClick={() => { setFailed(false); setPortal(undefined); refresh(n => n + 1) }}><RefreshCw/>Refresh</Button>
    </header>
    {failed ? <p role="alert">Could not load this workspace. Check your access and refresh.</p> : !portal ? <p role="status">Loading school records…</p> : null}
    {portal?.portal === "management" && <>
      <Metrics items={[["Enrolled students", portal.active_students], ["Teachers", portal.teachers],
        ["Classes", portal.classes], ["Awaiting marking", portal.pending_submissions]]}/>
      {admin && <div className="flex flex-wrap gap-3"><ClassRegisterDialog/><TeacherRegisterDialog/><StudentRegisterDialog/><Button variant="outline" asChild><Link href="/onboarding/school">Add school</Link></Button></div>}
      {admin && <Setup overview={portal} profile={!!school.address && !!(school.phone || school.email)}/>}
    </>}
    {portal?.portal === "teacher" && <Metrics items={[["Teaching assignments", portal.teaching_assignments.length],
      ["Recent work awaiting marking", portal.pending_marking.length]]}/>}
    {portal?.portal === "teacher" && <Schedule items={portal.schedule}/>}
    {portal?.portal === "student" && <Learning learner={portal}/>}
    {portal?.portal === "parent" && (portal.children.length ? portal.children.map(child => <Learning key={child.student_id} learner={child}/>) :
      <p>No enrolled learners are linked to your account at this school.</p>)}
    {portal?.portal === "staff" && <p>Choose a school service from the navigation menu.</p>}
    <div className="flex flex-wrap gap-3">
      {admin && <Button asChild><Link href="/dashboard/setup">Configure school</Link></Button>}
      {(admin || ["principal","vice_principal","registrar","teacher","class_teacher"].includes(role)) && <Button asChild><Link href="/dashboard/students/attendance">Class register</Link></Button>}
      {admin && <Button variant="outline" asChild><Link href="/dashboard/access">Staff access</Link></Button>}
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
    {portal && <Notices key={school.id} id={school.id} manage={admin || ["principal","vice_principal"].includes(role)}
      items={portal.notices} refresh={()=>refresh(n=>n+1)}/>}
  </main>
}
