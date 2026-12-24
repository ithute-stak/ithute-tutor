"use client"

import {useEffect, useState} from "react"
import api from "@/lib/axios-setup"
import type {Lesson} from "@/api/lms"
import {Button} from "./ui/button"
import {FormDialog} from "./ui/form-dialog"
import {failure} from "./school-services"
import {Resource} from "./student-work"
import {config, field, Load, muted, panel} from "./portal-controls"

type Label={id:string,name:string}
type Plan={id?:string,revision:number,title:string,ordered:boolean,published:boolean,steps:string[]}
type StaffData={enabled:boolean,drafts?:{id:string,title:string}[],lessons:{id:string,title:string}[],paths:(Plan&{progress:{name:string,number:string,count:number}[]})[]}
type StudentData={enabled:boolean,placement:string,paths:(Plan&{subject:string,done:string[]})[]}
const base="/api/lms/paths"

function usePaths<T>(school:string,url:string){
  const [data,set]=useState<T>()
  const [error,fail]=useState("")
  const [revision,refresh]=useState(0)
  const [busy,wait]=useState(false)
  function reload(){set(undefined);fail("");refresh(n=>n+1)}
  useEffect(()=>{
    const controller=new AbortController()
    api.get<T>(base+url,{...config(school),signal:controller.signal}).then(res=>{
      if(!controller.signal.aborted)set(res.data)
    }).catch(e=>{if(!controller.signal.aborted)fail(failure(e))})
    return ()=>controller.abort()
  },[school,url,revision])
  async function write(action:()=>Promise<unknown>,close?:()=>void){
    wait(true);fail("")
    try{await action();close?.();reload()}catch(e){fail(failure(e))}finally{wait(false)}
  }
  return {data,error,reload,busy,write,clear:()=>fail("")}
}

export function SchoolPaths({school,rooms,subjects,lessons}:{school:string,rooms:Label[],subjects:Label[],lessons:Lesson[]}){
  const [pair,select]=useState("")
  const [room,subject]=pair.split("/")
  const courses=[...new Set(lessons.filter(l=>l.status==="published").map(l=>l.class_id+"/"+l.subject_id))]
  if(!courses.length)return <p>Publish a lesson first to create a learning path.</p>
  return <div className="space-y-4">
    <label className="block">Class and subject
      <select className={field} value={pair} onChange={e=>select(e.target.value)}>
        <option value="">Choose a course with published lessons</option>
        {courses.map(c=>{
          const [r,s]=c.split("/")
          return <option key={c} value={c}>{rooms.find(x=>x.id===r)?.name} · {subjects.find(x=>x.id===s)?.name}</option>
        })}
      </select>
    </label>
    {courses.includes(pair)&&<ManagePaths key={pair} school={school} room={room} subject={subject}/>}
  </div>
}

export function ManagePaths({school,room,subject,teacher}:{school:string,room:string,subject:string,teacher?:boolean}){
  const {data,busy,error,reload,write,clear}=usePaths<StaffData>(school,"/manage?room="+room+"&subject="+subject)
  const [plan,edit]=useState<Plan>()
  const [adding,add]=useState(false)
  if(!data)return <Load error={error} reload={reload}/>
  if(!data.enabled)return <p>{teacher?"Teacher learning paths are disabled for this school.":"Enable learning paths in School Configurations first."}</p>
  function close(){edit(undefined);add(false);clear()}
  const titles=new Map(data.lessons.map(l=>[l.id,l.title]))
  return <section className="min-w-0 space-y-4 [overflow-wrap:anywhere]">
    <div className="flex flex-wrap items-center gap-2">
      <Button disabled={!data.lessons.length} onClick={()=>edit({title:"",revision:0,ordered:false,published:false,steps:[]})}>New path</Button>
      {teacher&&<Button variant="outline" onClick={()=>add(true)}>New lesson</Button>}
      <Button disabled={busy} variant="outline" onClick={reload}>Refresh</Button>
    </div>
    {!data.lessons.length&&<p>Publish your first lesson to start a path.</p>}
    {teacher&&data.drafts?.map(l=><div key={l.id} className={panel}><p>Draft · {l.title}</p>
      <Button disabled={busy} onClick={()=>write(()=>api.put("/api/lms/lessons/"+l.id+"/publish",{},config(school)))}>Publish lesson</Button></div>)}
    {adding&&<FormDialog title="New lesson" busy={busy} onDismiss={close} feedback={error}>
      <form className="space-y-4" onSubmit={e=>{
        e.preventDefault()
        const form=new FormData(e.currentTarget)
        void write(()=>api.post("/api/lms/lessons",{class_id:room,subject_id:subject,title:form.get("title"),body:form.get("body")},config(school)),close)
      }}>
        <label className="block">Lesson title<input name="title" required minLength={2} maxLength={200} className={field}/></label>
        <label className="block">Content<textarea name="body" required rows={6} className={field}/></label>
        <Button>Save lesson draft</Button>
      </form>
    </FormDialog>}
    {!adding&&!plan&&error&&<p role="alert">{error}</p>}
    {data.paths.map(p=><article className={panel} key={p.id}>
      <p className={muted}>{p.published?"Published":"Draft"} · {p.steps.length} lessons · {p.ordered?"In order":"Any order"}</p>
      <h3 className="font-semibold">{p.title}</h3>
      <Button variant="outline" onClick={()=>edit({id:p.id,title:p.title,steps:p.steps,ordered:p.ordered,published:p.published,revision:p.revision})}>Edit path</Button>
      <details><summary className="cursor-pointer">Learner progress · {p.progress.filter(s=>s.count===p.steps.length).length} of {p.progress.length} finished</summary>
        {p.progress.map((s,i)=><p key={i} className="border-b py-3">{s.name} · {s.number} · {s.count} / {p.steps.length}</p>)}
      </details>
    </article>)}
    {plan&&<FormDialog title={plan.id?"Edit path":"New path"} busy={busy} onDismiss={close} feedback={error}>
      <label className="block">Path title<input className={field} maxLength={200} value={plan.title} onChange={e=>edit({...plan,title:e.target.value})}/></label>
      <label className="block">Add a published lesson<select className={field} value="" onChange={e=>edit({...plan,steps:[...plan.steps,e.target.value]})}>
        <option disabled value="">Choose a lesson</option>
        {data.lessons.filter(l=>!plan.steps.includes(l.id)).map(l=><option key={l.id} value={l.id}>{l.title}</option>)}
      </select></label>
      {plan.steps.map((id,i)=><div key={id} className="flex flex-wrap items-center gap-2 border-b pb-2">
        <span className="min-w-0 grow [overflow-wrap:anywhere]">{i+1}. {titles.get(id)??"Unavailable"}</span>
        {i>0&&<Button variant="outline" onClick={()=>{
          const steps=[...plan.steps];steps.splice(i,1);steps.splice(i-1,0,id);edit({...plan,steps})
        }}>Move up</Button>}
        <Button variant="outline" onClick={()=>edit({...plan,steps:plan.steps.filter(x=>x!==id)})}>Remove</Button>
      </div>)}
      <label className="block"><input type="checkbox" checked={plan.ordered} onChange={e=>edit({...plan,ordered:e.target.checked})}/> Require completion in order</label>
      <label className="block"><input type="checkbox" checked={plan.published} onChange={e=>edit({...plan,published:e.target.checked})}/> Publish to enrolled learners</label>
      <p className={muted}>Completed lessons retain their progress, even if removed and added back.</p>
      <Button disabled={plan.title.trim().length<2||!plan.steps.length||plan.steps.some(s=>!titles.has(s))}
        onClick={()=>write(()=>api.put(base,{...plan,room,subject,school_id:school},config(school)),close)}>Save path</Button>
    </FormDialog>}
  </section>
}

export function LearnerPaths({school,lessons,subjects}:{school:string,lessons:{id:string,title:string,summary?:string,body?:string,resource_url?:string}[],subjects:Record<string,string>}){
  const {data,error,busy,write,reload}=usePaths<StudentData>(school,"/mine")
  if(!data)return <Load error={error} reload={reload}/>
  if(!data.enabled||!data.paths.length)return <p>No learning paths available yet.</p>
  const byId=new Map(lessons.map(l=>[l.id,l]))
  return <div className="space-y-4 [overflow-wrap:anywhere]">
    {error&&<Load error={error} reload={reload}/>}
    {data.paths.map(p=><article className={panel} key={p.id}>
      <p className={muted}>{subjects[p.subject]} · {p.ordered?"In order":"Any order"}</p>
      <h3 className="font-semibold">{p.title}</h3>
      <p role="status">{p.done.length} of {p.steps.length} complete</p>
      <progress className="w-full accent-primary" aria-label={p.title} value={p.done.length} max={p.steps.length}/>
      {p.steps.map((id,i)=>{
        const l=byId.get(id)
        if(!l)return <p key={id}>Refresh the page to load this lesson.</p>
        const done=p.done.includes(id),locked=p.ordered&&p.steps.slice(0,i).some(s=>!p.done.includes(s))
        return <details key={id} className="space-y-3 border-t py-3">
          <summary className="cursor-pointer">{i+1}. {l.title}{done?" · Complete":""}</summary>
          {l.summary&&<p>{l.summary}</p>}
          <p className="whitespace-pre-wrap">{l.body}</p>
          <Resource url={l.resource_url} label="Open learning resource"/>
          {!done&&(locked?<p>Complete earlier lessons first.</p>:<Button disabled={busy} onClick={()=>write(()=>api.post(base+"/complete",
            {school_id:school,id:p.id,revision:p.revision,placement:data.placement,lesson:id},config(school)))}>Mark complete</Button>)}
        </details>
      })}
    </article>)}
  </div>
}
