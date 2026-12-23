"use client"

import { FormDialog } from "@/components/ui/form-dialog"
import { TaskViews } from "@/components/task-views"
import {useState,type FormEvent} from "react"
import api from "@/lib/axios-setup"
import {Button} from "./ui/button"
import {failure} from "./school-services"
import {type Scope} from "./teacher-records"
import {config,field,muted,panel,Load,useList} from "./portal-controls"

type Task={assessment_id?:string,weight:number,mark_date?:string,id:string,subject_id:string,title:string,instructions:string,status:string,due_at?:string,max_score:number}
type Answer={id:string,learner:string,attempt_no:number,answer_text?:string,attachment_url?:string,status:string,score?:number,feedback?:string}
const tasks="/api/lms/assignments"

function Answers({id,task,refresh}:{id:string,task:Task,refresh:()=>void}){
  const list=useList<Answer>(id,tasks+"/"+task.id+"/submissions")
  const [busy,setBusy]=useState("")
  const [error,fail]=useState("")
  async function grade(e:FormEvent<HTMLFormElement>,key:string){
    e.preventDefault()
    setBusy(key);fail("")
    try{
      await api.put("/api/lms/submissions/"+key+"/grade",Object.fromEntries(new FormData(e.currentTarget)),config(id))
      list.reload();refresh()
    }catch(e){fail(failure(e))}
    finally{setBusy("")}
  }
  if(!list.rows)return <Load {...list}/>
  return <div className="space-y-4">
    {!list.rows.length&&<p>No submissions yet.</p>}
    {list.rows.map(a=><FormDialog key={a.id} title={(a.learner||"Learner")+" · Attempt "+a.attempt_no+" · "+a.status} feedback={error}><form onSubmit={e=>grade(e,a.id)} className="space-y-3 rounded-xl bg-secondary p-4">
      <h4 className="font-semibold">{a.learner||"Learner"} · Attempt {a.attempt_no} · {a.status}</h4>
      <p className="whitespace-pre-wrap">{a.answer_text}</p>
      {a.attachment_url&&(/^https:\/\//i.test(a.attachment_url)?<a className="underline" href={a.attachment_url} target="_blank" rel="noreferrer">Open attachment</a>:<p>{a.attachment_url}</p>)}
      <fieldset disabled={!!busy} className="flex flex-wrap items-end gap-3">
        <label>Score / {task.max_score}<input type="number" name="score" className={field+" max-w-36"} required min="0" step="0.01" max={task.max_score} defaultValue={a.score??""}/></label>
        <label className="min-w-40 flex-1">Feedback<input name="feedback" className={field} defaultValue={a.feedback??""}/></label>
        <Button>{busy===a.id?"Saving…":"Save grade"}</Button>
      </fieldset>
    </form></FormDialog>)}
    {error&&<p role="alert">{error}</p>}
  </div>
}

export function Assignments({id,course,refresh,today}:Scope & {refresh:()=>void}){
  const markDate=course.terms.some(t=>t.start<=today && today<=t.end)
    ?today:course.terms.map(t=>t.start).filter(start=>start>today).sort()[0]??""
  const list=useList<Task>(id,tasks+"?class_id="+course.class_id)
  const [message,notify]=useState("")
  const [busy,setBusy]=useState(false)
  const [open,select]=useState("")
  async function save(form?:HTMLFormElement,key?:string){
    setBusy(true);notify("")
    try{
      if(form){
        const data=Object.fromEntries(new FormData(form))
        await api.post(tasks,{...data,due_at:data.due_at?new Date(String(data.due_at)).toISOString():null,
          subject_id:course.subject_id,class_id:course.class_id},config(id))
        form.reset()
      }else await api.put(tasks+"/"+key+"/publish",{},config(id))
      notify(form?"Draft saved.":"Assignment published.")
      list.reload()
    }catch(e){notify(failure(e))}
    finally{setBusy(false)}
  }
  if(!list.rows)return <Load {...list}/>
  const rows=list.rows.filter(t=>t.subject_id===course.subject_id)
  const reviewing=rows.find(t=>t.id===open)
  return <>
    {message&&<p role="status">{message}</p>}
    <TaskViews label="Assignment tasks" tasks={[
      { label: "Class assignments", icon: "list", content: <>
        {!rows.length&&<p>No assignments yet.</p>}
        {(reviewing?[reviewing]:rows).map(t=><article key={t.id} className={panel}>
          <div><h3 className="text-lg font-semibold">{t.title}</h3>
            <p className={muted}>{t.status} · {t.assessment_id?"Linked to mark book":t.mark_date?"Links on publication":"Unlinked"} · {t.mark_date} · Weight {Number(t.weight)} · {t.max_score} marks · {t.due_at?"Due "+new Date(t.due_at).toLocaleString():"No deadline"}</p></div>
          <p className="whitespace-pre-wrap">{t.instructions}</p>
          {t.status==="draft"?<Button disabled={busy} onClick={()=>save(undefined,t.id)}>Publish to class</Button>:
            <Button variant="outline" aria-expanded={open===t.id} onClick={()=>select(open===t.id?"":t.id)}>{open===t.id?"Back to assignments":"View submissions"}</Button>}
          {open===t.id&&<Answers id={id} task={t} refresh={refresh}/>}
        </article>)}
      </> },
      { label: "Create assignment", icon: "add", dialog: true, busy, feedback: message, content: <>
        <section>
          <form className="grid gap-4 sm:grid-cols-2" onSubmit={e=>{e.preventDefault();save(e.currentTarget)}}>
            <label className="sm:col-span-2">Title<input name="title" className={field} required minLength={2} maxLength={200}/></label>
            <label className="sm:col-span-2">Instructions<textarea name="instructions" className={field} required minLength={2}/></label>
            <label>Due (optional, local time)<input className={field} type="datetime-local" name="due_at"/></label>
            <label>Mark date<input name="mark_date" className={field} type="date" required defaultValue={markDate}/>
              <span className={muted}>Choose a school day in the term that should receive this mark.</span></label>
            <label>Relative weight<input className={field} name="weight" type="number" required min="0.0001" max="999.9999" step="0.0001" defaultValue="1"/>
              <span className={muted}>Use 2 to count twice as much as 1 within the same category.</span></label>
            <label>Maximum score<input name="max_score" className={field} type="number" required min="0.01" step="0.01" defaultValue="100"/></label>
            <Button disabled={busy}>Save draft</Button>
          </form>
        </section>
      </> },
    ]}/>
  </>
}
