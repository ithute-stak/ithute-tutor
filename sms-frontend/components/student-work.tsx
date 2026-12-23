"use client"

import { FormDialog } from "@/components/ui/form-dialog"
import {useState,type FormEvent} from "react"
import api from "@/lib/axios-setup"
import {Button} from "./ui/button"
import {failure} from "./school-services"
import {config,field,muted,panel} from "./portal-controls"

export type Task={id:string,title:string,subject_id:string,instructions:string,due_at?:string,max_score:number,allow_resubmission:boolean}
export type Submission={id:string,assignment_id:string,attempt_no:number,submitted_at:string,status:string,answer_text?:string,attachment_url?:string,score?:number,feedback?:string}

export function Resource({url,label}:{url?:string,label:string}){
  if(!url)return null
  return /^https:\/\//i.test(url)?<a href={url} target="_blank" rel="noreferrer" className="font-medium text-primary underline">{label}</a>:<p>{url}</p>
}

export function Submitted({work,task}:{work:Submission,task?:Task}){
  return <article className={panel}>
    <div><h3 className="font-semibold">{task?.title||"Previous assignment"} · Attempt {work.attempt_no}</h3>
      <p className={muted}>{new Date(work.submitted_at).toLocaleString()} · {work.status}</p></div>
    <p className="whitespace-pre-wrap">{work.answer_text}</p>
    <Resource url={work.attachment_url} label="View attachment"/>
    {work.score!=null&&<strong>Score {work.score}{task&&" / "+task.max_score}</strong>}
    {work.feedback&&<p>Teacher feedback · {work.feedback}</p>}
  </article>
}

export function Assignment({id,task,subject,latest,refresh}:{id:string,task:Task,subject:string,latest?:Submission,refresh:()=>void}){
  const [busy,setBusy]=useState(false)
  const [message,notify]=useState("")
  const [saved,setSaved]=useState<Submission>()
  const current=saved??latest
  async function send(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const form=e.currentTarget
    const values=new FormData(form)
    const answer_text=String(values.get("answer")).trim()
    const attachment_url=String(values.get("url")).trim()
    if(!answer_text&&!attachment_url){notify("Add your answer or a link to your work.");return}
    setBusy(true);notify("")
    try{
      const {data}=await api.post<Submission>("/api/lms/assignments/"+task.id+"/submissions",{answer_text,attachment_url:attachment_url||null},config(id))
      form.reset();setSaved(data);notify("Work submitted. Find your answer under Submissions.");refresh()
    }catch(e){notify(failure(e))}
    finally{setBusy(false)}
  }
  return <article className={panel}>
    <div><p className={muted}>{subject} · {task.max_score} marks · {task.due_at?"Due "+new Date(task.due_at).toLocaleString():"No deadline"}</p>
      <h3 className="mt-1 text-xl font-semibold">{task.title}</h3></div>
    <p className="whitespace-pre-wrap">{task.instructions}</p>
    {current&&<p className="font-medium">Attempt {current.attempt_no} · {current.status}</p>}
    {(!current||task.allow_resubmission)&&<FormDialog title={task.title} trigger={current?"New attempt":"Submit assignment"} feedback={message}><p className="whitespace-pre-wrap">{task.instructions}</p><form onSubmit={send}>
      <fieldset className="space-y-3" disabled={busy}>
        <label className="block">Your answer<textarea rows={4} name="answer" className={field}/></label>
        <label className="block">Link to your work (optional)<input type="url" pattern="https://.+" placeholder="https://" name="url" className={field}/></label>
        <Button>{current?"Submit another attempt":"Submit assignment"}</Button>
      </fieldset>
    </form></FormDialog>}
    {message&&<p role="status">{message}</p>}
  </article>
}
