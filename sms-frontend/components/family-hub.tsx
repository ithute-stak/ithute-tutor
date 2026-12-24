"use client"

import { TaskViews } from "@/components/task-views"
import { useEffect, useState } from "react"
import { toast } from "sonner"
import api from "@/lib/axios-setup"
import { useAppData } from "@/provider/dataProvider"
import { failure } from "./school-services"
import { Button } from "./ui/button"
import { Input } from "./ui/input"
import type { StudyPlan } from "@/api/tutor"

type Family = { id:string; name:string; email:string; student_id:string }
export type Notice = {id:string; title:string; message:string; created_at:string; is_read:boolean}
export type Slot = {day:string; time:string; subject:string; room?:string}
const config = (id:string) => ({headers: {"X-School-ID":id}})
const field = "w-full rounded-md border bg-background p-2 text-sm"

export function FamilyAccess({id}:{id:string}) {
  const {students} = useAppData()
  const [links,setLinks] = useState<Family[]>()
  const [revision,reload] = useState(0)
  const [busy,setBusy] = useState(false)
  useEffect(()=>{
    const controller = new AbortController()
    api.get<Family[]>("/api/families",{...config(id),signal:controller.signal})
      .then(r=>{if (!controller.signal.aborted) setLinks(r.data)})
      .catch(e=>{if (!controller.signal.aborted) toast.error(failure(e))})
    return ()=>controller.abort()
  },[id,revision])
  const label = (student:string) => {
    const item = students.find(s=>s.id===student)
    return item ? item.user.username+" · "+item.admission_number : student
  }
  async function change(action:()=>Promise<unknown>) {
    setBusy(true)
    try { await action(); reload(n=>n+1); toast.success("Family access updated") }
    catch(e) { toast.error(failure(e)) }
    finally { setBusy(false) }
  }
  return <section className="my-6 space-y-4 rounded-xl border p-5">
    <h2 className="text-lg font-semibold">Family access</h2>
    <TaskViews label="Family access tasks" tasks={[
      { label: "Linked families", icon: "people", content: <>
        {links?.length===0 && <p>No linked families.</p>}
        {links?.map(l=><div key={l.id} className="flex flex-wrap items-center justify-between gap-2 border-t pt-3">
          <p>{l.name} · {l.email}<br/>{label(l.student_id)}</p>
          <Button variant="outline" disabled={busy} onClick={()=>{
            if (confirm("Remove access to this learner for "+l.email+"?")) void change(()=>api.delete("/api/families/"+l.id,config(id)))
          }}>Remove link</Button>
        </div>)}
      </> },
      { label: "Link guardian", icon: "add", dialog: true, content: <>
        <p className="text-sm text-muted-foreground">Use the adult’s existing Tutor account. Linking gives access to this learner’s reports, attendance, fees and classwork.</p>
        <form className="grid gap-3 sm:grid-cols-2" onSubmit={e=>{
          e.preventDefault()
          const form=e.currentTarget
          const data=Object.fromEntries(new FormData(form))
          void change(async()=>{await api.post("/api/families",{...data,verified:true},config(id)); form.reset()})
        }}>
          <select name="student_id" aria-label="Learner" required className={field}><option value="">Select learner</option>
            {students.map(s=><option value={s.id} key={s.id}>{label(s.id)}</option>)}</select>
          <select name="role" aria-label="Relationship" className={field}><option value="parent">Parent</option><option value="guardian">Guardian</option></select>
          <Input name="auth_user_id" required placeholder="Ithute Auth user ID" aria-label="Ithute Auth user ID"/>
          <Input name="email" required type="email" placeholder="Account email" aria-label="Account email"/>
          <label className="text-sm"><input type="checkbox" required/> I verified this adult’s identity and authority to access the learner’s records.</label>
          <Button disabled={busy}>Link family account</Button>
        </form>
      </> },
    ]}/>
  </section>
}

export function Notices({id,manage,items,refresh}:{id:string;manage:boolean;items?:Notice[];refresh:()=>void}) {
  const [busy,setBusy] = useState(false)
  if (!manage && !items?.length) return null
  return <section className="space-y-3 rounded-xl border bg-card p-5">
    <h2 className="font-semibold">School notices</h2>
    <TaskViews label="Notice tasks" tasks={[
      { label: "Announcements", icon: "list", content: <>
        {!items?.length&&<p>No announcements yet.</p>}{items?.map(n=><article key={n.id} className="space-y-2 border-t pt-3 text-sm break-words">
          <strong>{n.title}</strong> · {new Date(n.created_at).toLocaleDateString()}
          <p className="whitespace-pre-line">{n.message}</p>
          {!n.is_read && <Button variant="outline" size="sm" onClick={async()=>{
            try {await api.put("/api/notifications/"+n.id+"/read",{},config(id)); window.dispatchEvent(new Event("tutor-inbox")); refresh()}
            catch(e){toast.error(failure(e))}
          }}>Mark as read</Button>}
        </article>)}
      </> },
      { label: "Post notice", icon: "add", dialog: true, available: Boolean(manage), content: <>
        <form className="mt-4 grid gap-3" onSubmit={async e=>{
          e.preventDefault()
          const form=e.currentTarget
          const data=Object.fromEntries(new FormData(form))
          if (!confirm("Post this notice to "+data.audience+" at this school?")) return
          setBusy(true)
          try {
            const result=await api.post("/api/families/announcements",data,config(id))
            toast.success("Posted to "+result.data.recipients+" accounts")
            form.reset()
            refresh()
          } catch(e) { toast.error(failure(e)) } finally { setBusy(false) }
        }}>
          <select name="audience" aria-label="Recipients" className={field}>
            <option value="families">Linked families</option><option value="learners">Learners</option>
            <option value="staff">Staff</option><option value="all">All school members</option>
          </select>
          <Input name="title" aria-label="Notice title" placeholder="Notice title" required minLength={2} maxLength={100}/>
          <textarea required name="message" aria-label="Message" placeholder="Message" className={field} minLength={3} maxLength={1500}/>
          <Button disabled={busy}>Post notice</Button>
        </form>
      </> },
    ]}/>
  </section>
}

export function Schedule({items}:{items?:Slot[]}) {
  return items?.length ? <details className="rounded-lg border p-4">
    <summary className="cursor-pointer font-medium">Weekly timetable</summary>
    {items.map((s,i)=><p key={i} className="mt-2 text-sm">{s.day} · {s.time} · {s.subject} {s.room}</p>)}
  </details> : null
}

export function Plans({plans}:{plans?:StudyPlan[]}) {
  return plans?.map(plan=><section className="rounded-xl border p-4" key={plan.id}>
    <h3 className="font-semibold">{plan.title}</h3>
    {plan.items.map((item,i)=><p key={i} className="mt-2 text-sm">{String(item.title??item.topic??"Study")} · {String(item.action??"")}</p>)}
  </section>)
}
