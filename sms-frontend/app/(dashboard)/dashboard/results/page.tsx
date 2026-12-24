"use client"

import { FormDialog } from "@/components/ui/form-dialog"
import { MarkReview, Performance } from "@/components/gradebook"
import { TaskViews } from "@/components/task-views"
import Link from "next/link"
import { useEffect, useState } from "react"
import { toast } from "sonner"
import type { Assessment, AcademicTerm, ReportCard } from "@/api/academic"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { ClassReports } from "@/components/class-reports"
import { ReportReview } from "@/components/report-review"
import { failure } from "@/components/school-services"
import { useSchoolWorkspace } from "@/provider/school_workspace_provider"
import { useAppData } from "@/provider/dataProvider"
import api from "@/lib/axios-setup"

type Mark = {id:string;name:string;number:string;state:string;score:string;remarks:string;saved:boolean}
const select = "block w-full rounded-md border bg-background p-2"
const root = "/api/academic/"

function Sheet({exam,school}:{exam:Assessment;school:string}){
  const [rows,setRows] = useState<Mark[]>()
  const [error,setError] = useState("")
  const [busy,setBusy] = useState(false)
  const url=root+"assessments/"+exam.id+"/results"
  useEffect(()=>{
    const controller=new AbortController()
    api.get<Mark[]>(url,{signal:controller.signal,headers:{"X-School-ID":school}}).then(({data})=>{
      if(!controller.signal.aborted)setRows(data)
    }).catch(e=>{if(!controller.signal.aborted)setError(failure(e))})
    return ()=>controller.abort()
  },[url,school])
  function change(id:string,patch:Partial<Mark>){
    setRows(old=>old?.map(row=>row.id===id?{...row,saved:false,...patch}:row))
  }
  async function save(row:Mark){
    setBusy(true)
    try{
      await api.put(url,{student_id:row.id,score:row.state==="score"?row.score:null,
        is_absent:row.state==="absent",is_excused:row.state==="excused",remarks:row.remarks},
        {headers:{"X-School-ID":school}})
      change(row.id,{saved:true})
      toast.success("Mark saved")
    }catch(e){toast.error(failure(e))}finally{setBusy(false)}
  }
  if(!rows)return <p>{error||"Loading marks…"}</p>
  return <FormDialog title={exam.title+" · Marks"}><fieldset className="min-w-0 divide-y" disabled={busy||exam.is_locked}>
    <p className="py-3">{rows.filter(r=>r.saved).length} of {rows.length} saved · Maximum {exam.max_score} · {exam.is_locked?"Locked":exam.is_published?"Published":"Draft"}</p>
    {rows.map(r=><form key={r.id} onSubmit={e=>{e.preventDefault();void save(r)}} className="grid items-center gap-3 py-3 md:grid-cols-[1.4fr_1fr_1fr_1.5fr_auto]">
      <div>{r.name}<p className="text-xs text-muted-foreground">{r.number}</p></div>
      <select aria-label={"Status for "+r.name} className={select} value={r.state} onChange={e=>change(r.id,{state:e.target.value,score:""})}>
        <option value="score">Scored</option><option value="absent">Absent</option><option value="excused">Excused</option>
      </select>
      <Input aria-label={"Mark for "+r.name} type="number" min={0} max={exam.max_score} step="0.01" required disabled={r.state!=="score"} value={r.score} onChange={e=>change(r.id,{score:e.target.value})}/>
      <Input aria-label={"Remarks for "+r.name} maxLength={500} placeholder="Remarks" value={r.remarks} onChange={e=>change(r.id,{remarks:e.target.value})}/>
      <Button disabled={r.saved}>{r.saved?"Saved":"Save"}</Button>
    </form>)}
  </fieldset></FormDialog>
}

function Results({school,manager}:{school:string,manager:boolean}){
  const {students}=useAppData()
  const [exams,setExams]=useState<Assessment[]>([])
  const [revision,refresh]=useState(0)
  const [examId,setExam]=useState("")
  const [terms,setTerms]=useState<AcademicTerm[]>([])
  const [card,show]=useState<ReportCard>()
  const [error,setError]=useState("")
  useEffect(()=>{
    const controller=new AbortController()
    const options={headers:{"X-School-ID":school},signal:controller.signal}
    Promise.all([api.get<Assessment[]>(root+"assessments",options),api.get<AcademicTerm[]>(root+"terms",options)])
      .then(([a,t])=>{if(!controller.signal.aborted){setExams(a.data);setTerms(t.data);setExam(a.data[0]?.id??"")}})
      .catch(e=>{if(!controller.signal.aborted)setError(failure(e))})
    return ()=>controller.abort()
  },[school])
  const selected=exams.find(e=>e.id===examId)
  return <main className="mx-auto w-full max-w-5xl space-y-5 p-5 text-sm">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <h1 className="text-2xl font-bold sm:text-3xl">Results and report cards</h1>
    {manager&&<Button asChild variant="outline"><Link href="/dashboard/report-monitor">Report monitoring →</Link></Button>}
    </header>
    {error&&<p role="alert">{error}</p>}
    <TaskViews label="Results tasks" tasks={[
      { label: "Mark book", icon: "review", content: <>
        <section className="rounded-xl border p-5">
          <label>Assessment<select disabled={!exams.length} className={select} value={examId} onChange={e=>setExam(e.target.value)}>
            {!exams.length&&<option>No available assessments</option>}{exams.map(a=><option value={a.id} key={a.id}>{a.title} · {a.assessment_date}</option>)}</select></label>
          {selected&&<div className="mt-3 flex flex-wrap gap-2">
            <Sheet key={selected.id+revision} exam={selected} school={school}/>
            <MarkReview key={selected.id} exam={selected} school={school} manager={manager} changed={()=>refresh(n=>n+1)}/>
          </div>}
        </section>
      </> },
      { label: "Performance", icon: "list", available: manager, content: <Performance school={school} terms={terms}/> },
      { label: "Learner report", icon: "document", content: <>
        <section className="space-y-4 rounded-xl border p-5">
          <h2 className="text-lg font-semibold">Published term results</h2>
          <FormDialog title="Generate learner report" feedback={card?"Report ready. Close this dialog to view it.":error}><form className="grid items-end gap-3 sm:grid-cols-3" onChange={()=>show(undefined)} onSubmit={async e=>{
            e.preventDefault()
            const f=new FormData(e.currentTarget)
            try{show((await api.get(root+"report-cards/"+f.get("student"),{params:{term_id:f.get("term")},headers:{"X-School-ID":school}})).data)}
            catch(e){toast.error(failure(e))}
          }}>
            <label>Learner<select name="student" required className={select}>{!students.length&&<option value="">No learners available</option>}{students.map(s=><option key={s.id} value={s.id}>{s.user.username} · {s.admission_number}</option>)}</select></label>
            <label>Term<select name="term" required className={select}>{!terms.length&&<option value="">No terms available</option>}{terms.map(t=><option key={t.id} value={t.id}>{t.name} · {t.start_date}</option>)}</select></label>
            <Button disabled={!students.length||!terms.length}>Generate report card</Button>
          </form></FormDialog>
          {card&&<article className="space-y-3"><h3>{card.report_title} · {card.student} · {card.term} · {card.overall_percentage==null?"No scores":card.overall_percentage+"%"} {card.overall_grade}</h3>
            {card.template==="detailed" && <p>Subjects reported · {card.subjects.length}</p>}
            {card.template!=="summary" && card.subjects.map(s=><p key={s.subject_id}>{s.subject} {card.template==="detailed" && "("+s.assessments_count+" scored)"} · {s.percentage==null?"No score":s.percentage+"%"} {s.grade}</p>)}
            {card.gpa!==undefined&&<p>GPA · {card.gpa??"Incomplete"}</p>}
            {card.credits&&<p>Term credits · {card.credits.earned} / {card.credits.attempted}</p>}
            {card.attendance_contribution&&<p>Attendance · {card.attendance_contribution.rate??"Incomplete"} · Weight {card.attendance_contribution.weight}%</p>}
            {card.annual_average!=null && <p>Annual average · {card.annual_average}%</p>}
            {card.promotion && <p>Promotion recommendation · {card.promotion}</p>}
            {card.report_note && <p>{card.report_note}</p>}
            {card.signature && <p>{card.signature} _____________________</p>}
            {manager&&<ReportReview key={card.student_id+card.term_id} school={school} student={card.student_id} term={card.term_id}/>}
          </article>}
        </section>
      </> },
      { label: "Class reports", icon: "people", available: Boolean(manager), content: <>
        {manager&&<ClassReports school={school} terms={terms}/>}
      </> },
    ]}/>
  </main>
}

export default function ResultsPage(){
  const {workspace}=useSchoolWorkspace()
  if(!workspace)return null
  if(!workspace.is_platform_admin&&!["school_admin","principal","vice_principal","teacher","class_teacher"].includes(workspace.role))
    return <a href="/dashboard">View your dashboard</a>
  return <Results manager={!!workspace.is_platform_admin||["school_admin","principal","vice_principal"].includes(workspace.role)} school={workspace.school.id} key={workspace.school.id}/>
}
