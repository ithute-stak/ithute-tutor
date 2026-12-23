"use client"

import { FormDialog } from "@/components/ui/form-dialog"
import {useEffect, useState} from "react"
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

export function Practice({id,q,refresh}:{id:string;q:PracticeQuestion;refresh:()=>void}) {
  const [result,setResult]=useState<Feedback>()
  const [busy,setBusy]=useState(false)
  return <FormDialog title="Practice question" trigger={q.prompt}><form className="space-y-3 rounded-xl border p-4" onSubmit={async e=>{
    e.preventDefault()
    const data=Object.fromEntries(new FormData(e.currentTarget))
    setBusy(true)
    try {
      setResult((await api.post("/api/tutor/practice/"+q.id+"/answer",data,config(id))).data)
      refresh()
    } catch(e){toast.error(failure(e))} finally {setBusy(false)}
  }}>
    <div className="text-sm text-muted-foreground">{q.topic_key}</div>
    <p className="font-medium">{q.prompt}</p>
    <fieldset disabled={busy||!!result} className="space-y-2">
      {q.choices?.length ? q.choices.map(c=><label className="block" key={c}><input type="radio" required name="text" value={c}/> {c}</label>) :
        <Input required name="text" placeholder="Your answer" aria-label="Your answer" maxLength={500}/>}
      {!result && <Button>Check answer</Button>}
    </fieldset>
    {result && <p role="status"><strong>{result.correct?"Correct":"Incorrect"}</strong> {result.explanation}</p>}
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
