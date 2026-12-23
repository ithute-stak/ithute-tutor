"use client"

import { FormDialog } from "@/components/ui/form-dialog"
import {useEffect, useState} from "react"
import {Load,muted,panel,useList} from "./portal-controls"
import {toast} from "sonner"
import type {PracticeQuestion} from "@/api/tutor"
import api from "@/lib/axios-setup"
import {Button} from "./ui/button"
import {Input} from "./ui/input"
import {failure} from "./school-services"

type Source = {lesson_id:string; title:string; passage:string}
type Feedback = {correct:boolean; explanation?:string}
type Option = {id:string; name:string; grade:string}
const config = (id:string)=>({headers:{"X-School-ID":id}})
const field = "w-full rounded-md border bg-background p-2"

export function LessonSearch({id}:{id:string}) {
  const [sources,setSources]=useState<Source[]>()
  const [busy,setBusy]=useState(false)
  return <section className="space-y-3 rounded-xl border p-5">
    <h2 className="font-semibold">Ask about a lesson</h2>
    <p className="text-sm text-muted-foreground">Find relevant passages in your class’s published lessons.</p>
    <form className="flex flex-wrap gap-2" onSubmit={async e=>{
      e.preventDefault()
      const data=Object.fromEntries(new FormData(e.currentTarget))
      setBusy(true)
      try {setSources((await api.post("/api/tutor/ask",data,config(id))).data.sources)}
      catch(e){toast.error(failure(e))} finally {setBusy(false)}
    }}>
      <Input className="min-w-40 flex-1" name="text" required maxLength={500} aria-label="Lesson question" placeholder="What is a denominator?"/>
      <Button disabled={busy}>Search lessons</Button>
    </form>
    {sources?.length===0 && <p>No matching passage. Try a topic or keyword.</p>}
    {sources?.map((s,i)=><blockquote key={s.lesson_id+i} className="border-l-2 border-teal-600 pl-3 text-sm">
      <strong>{s.title}</strong><p>{s.passage}</p></blockquote>)}
  </section>
}

export function StudentPractice({id,student,subjects}:{id:string;student:string;subjects:Record<string,string>}) {
  const practicePanel=panel+" [&_button]:min-h-11 [&_button]:max-w-full [&_button]:h-auto [&_button]:whitespace-normal"
  const list=useList<PracticeQuestion>(id,"/api/tutor/students/"+encodeURIComponent(student)+"/practice?limit=10")
  const [answers,record]=useState<Record<string,Feedback>>({})
  if(!list.rows)return <Load {...list}/>
  const questions=list.rows
  const completed=questions.filter(q=>answers[q.id]).length
  if(!questions.length)return <section className={practicePanel}>
    <h3 className="font-semibold">No practice questions available today</h3>
    <p className={muted}>Check again when your teacher adds questions or a new school day begins.</p>
    <Button variant="outline" onClick={list.reload}>Check again</Button>
  </section>
  return <section className={practicePanel}>
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h3 className="text-lg font-semibold">Today’s practice</h3>
      <span role="status" className="rounded-full bg-secondary px-3 py-1 text-sm">{completed} of {questions.length} answered</span>
    </div>
    <p className={muted}>Choose a question to get feedback. You can answer each one once per school day.</p>
    <ol className="divide-y">
      {questions.map((q,index)=>{
        const result=answers[q.id]
        return <li key={q.id} className="flex flex-wrap items-center justify-between gap-3 py-4">
          <div className="min-w-0 flex-1 basis-56 space-y-1">
            <p className={muted}>{[subjects[q.subject_id],q.topic_key].filter(Boolean).join(" · ")}</p>
            <p className="font-medium">{index+1}. {q.prompt}</p>
            {result&&<p className="text-sm font-medium">{result.correct?"Correct":"Incorrect"}</p>}
          </div>
          <Practice id={id} q={q} trigger={(result?"Review":"Answer")+" question "+(index+1)}
            refresh={feedback=>record(old=>({...old,[q.id]:feedback}))}/>
        </li>
      })}
    </ol>
    {completed===questions.length&&<Button onClick={list.reload}>Check for more questions</Button>}
  </section>
}

export function Practice({id,q,refresh,trigger}:{id:string;q:PracticeQuestion;refresh:(result:Feedback)=>void;trigger?:string}) {
  const [result,setResult]=useState<Feedback>()
  const [busy,setBusy]=useState(false)
  const [error,fail]=useState("")
  const choices=q.choices?.length?q.choices:q.question_type==="true_false"?["True","False"]:[]
  return <FormDialog title="Practice question" trigger={trigger??q.prompt}><form className="space-y-4" onSubmit={async e=>{
    e.preventDefault()
    if(busy||result)return
    const text=String(new FormData(e.currentTarget).get("text")??"").trim()
    if(!text){fail("Enter an answer first.");return}
    setBusy(true)
    fail("")
    try {
      const {data}=await api.post<Feedback>("/api/tutor/practice/"+q.id+"/answer",{text},config(id))
      setResult(data)
      refresh(data)
    } catch(e){fail(failure(e))} finally {setBusy(false)}
  }}>
    <div className={muted}>{q.topic_key}</div>
    <fieldset disabled={busy||!!result} className="space-y-3">
      <legend className="mb-2 font-medium">{q.prompt}</legend>
      {choices.length ? choices.map(c=><label className="flex min-h-11 items-center gap-3 rounded-xl border px-3" key={c}>
        <input type="radio" required name="text" value={c}/>{c}</label>) :
        <Input required name="text" placeholder="Your answer" aria-label="Your answer" maxLength={500}/>}
      {!result && <Button className="w-full">{busy?"Checking…":"Check answer"}</Button>}
    </fieldset>
    {error&&<p role="alert" className="text-destructive">{error}</p>}
    {result&&<div role="status" className="space-y-1 rounded-xl bg-secondary p-4">
      <strong>{result.correct?"Correct":"Incorrect"}</strong>
      {result.explanation&&<p>{result.explanation}</p>}
    </div>}
  </form></FormDialog>
}

export function ComposePractice({id}:{id:string}) {
  const [data,setData]=useState<{rooms:Option[];subjects:Option[]}>()
  const [room,setRoom]=useState("")
  const [busy,setBusy]=useState(false)
  useEffect(()=>{
    const controller=new AbortController()
    api.get("/api/workspace/register",{...config(id),signal:controller.signal})
      .then(r=>setData(r.data)).catch(e=>{if(!controller.signal.aborted) toast.error(failure(e))})
    return ()=>controller.abort()
  },[id])
  const grade=data?.rooms.find(r=>r.id===room)?.grade
  return <section className="space-y-3 rounded-xl border p-5">
    <h2 className="font-semibold">Add a practice question</h2>
    <p className="text-sm">Available immediately for independent practice. Use a short answer with a single accepted spelling.</p>
    <FormDialog title="Add practice question"><form className="grid gap-3 sm:grid-cols-2" onSubmit={async e=>{
      e.preventDefault()
      const form=e.currentTarget
      const values=Object.fromEntries(new FormData(form))
      setBusy(true)
      try {
        await api.post("/api/lms/question-bank",{...values,question_type:"short_answer"},config(id))
        toast.success("Practice question added")
        form.reset()
        setRoom("")
      } catch(e){toast.error(failure(e))} finally {setBusy(false)}
    }}>
      <select required className={field} name="class_id" aria-label="Class" value={room} onChange={e=>setRoom(e.target.value)}>
        <option value="">Select class</option>{data?.rooms.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}
      </select>
      <select required key={room} className={field} name="subject_id" aria-label="Subject">
        <option value="">Select subject</option>{data?.subjects.filter(s=>s.grade===grade).map(s=><option key={s.id} value={s.id}>{s.name}</option>)}
      </select>
      <Input name="topic_key" required maxLength={160} aria-label="Topic" placeholder="Topic"/>
      <Input name="correct_answer" required maxLength={500} aria-label="Accepted answer" placeholder="Accepted answer"/>
      <textarea name="prompt" required minLength={2} className={field} aria-label="Question" placeholder="Question"/>
      <textarea name="explanation" required className={field} aria-label="Explanation" placeholder="Explanation after answering"/>
      <Button disabled={busy}>Add practice question</Button>
    </form></FormDialog>
  </section>
}
