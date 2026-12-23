"use client"

import { FormDialog } from "@/components/ui/form-dialog"
import { TaskViews } from "@/components/task-views"
import { useEffect, useState, type FormEvent } from "react"
import Link from "next/link"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { ServicesPanel, failure } from "@/components/school-services"
import { useSchoolWorkspace } from "@/provider/school_workspace_provider"
import api from "@/lib/axios-setup"

type Item = {id:string; name:string}
type Options = {current:string|null; grades:Item[]; subjects:Item[]}
const url = "/api/workspace/setup"

function Period({prefix, title}:{prefix:string; title:string}) {
  return <fieldset className="grid gap-3 md:grid-cols-3">
    <label>{title}<Input name={prefix} minLength={2} maxLength={80} required defaultValue={prefix==="year"?"":title}/></label>
    <label>Starts<Input name={prefix+"Start"} type="date" required/></label>
    <label>Ends<Input name={prefix+"End"} type="date" required/></label>
  </fieldset>
}

function Configure({id}:{id:string}) {
  const [data,setData] = useState<Options>()
  const [error,setError] = useState("")
  const [busy,setBusy] = useState(false)
  const [terms,setTerms] = useState(1)
  const [rooms,setRooms] = useState(1)
  const [calendar,setCalendar] = useState(true)
  useEffect(()=>{
    const controller = new AbortController()
    api.get<Options>(url,{headers:{"X-School-ID":id},signal:controller.signal}).then(({data})=>{
      if (!controller.signal.aborted) setData(data)
    }).catch(e=>{if(!controller.signal.aborted) setError(failure(e))})
    return ()=>controller.abort()
  },[id])

  async function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if(busy) return
    const form = new FormData(e.currentTarget)
    const period = (key:string)=>({name:form.get(key),start_date:form.get(key+"Start"),end_date:form.get(key+"End")})
    const classes = Array.from({length:rooms},(_,i)=>({grade_id:form.get("grade"+i),name:form.get("room"+i),
      capacity:Number(form.get("capacity"+i)),subjects:form.getAll("subjects"+i)}))
    if(classes.some(c=>!c.subjects.length)) {setError("Select at least one subject per grade.");return}
    setBusy(true)
    try {
      await api.post(url,{school_id:id,classes,calendar:data?.current || !calendar ? null :
        {...period("year"),terms:Array.from({length:terms},(_,i)=>period("term"+i))}},{headers:{"X-School-ID":id}})
      toast.success("School setup saved")
      window.location.assign("/dashboard")
    } catch(e) {setError(failure(e));setBusy(false)}
  }

  if(!data) return <p>{error || "Loading school catalogue…"}</p>
  return <FormDialog title="Configure academic setup"><form onSubmit={submit} className="space-y-5 rounded-xl border p-5 text-sm">
    <h2 className="text-lg font-semibold">Academic calendar</h2>
    {data.current ? <p>Current year · {data.current}</p> : <>
      <label><input type="checkbox" checked={calendar} onChange={e=>setCalendar(e.target.checked)}/> Set the current academic year</label>
      {calendar && <div className="space-y-4">
        <Period prefix="year" title="Year name"/>
        {Array.from({length:terms},(_,i)=><Period key={i} prefix={"term"+i} title={"Term "+(i+1)}/>)}
        <Button type="button" variant="outline" disabled={terms>=20} onClick={()=>setTerms(terms+1)}>Add term</Button>
        {terms>1 && <Button type="button" variant="link" onClick={()=>setTerms(terms-1)}>Remove last term</Button>}
      </div>}
    </>}
    <h2 className="border-t pt-5 text-lg font-semibold">Classes and subjects</h2>
    <p>Subjects apply to the whole grade. New subjects start at one hour daily and five weekly.</p>
    {Array.from({length:rooms},(_,i)=><fieldset key={i} className="space-y-4 rounded-lg bg-muted p-4">
      <div className="grid gap-3 md:grid-cols-3">
        <label>Grade<select name={"grade"+i} required className="block w-full rounded-md border bg-background p-2">
          {data.grades.map(g=><option key={g.id} value={g.id}>{g.name}</option>)}</select></label>
        <label>Class name<Input name={"room"+i} placeholder="A" required maxLength={50}/></label>
        <label>Seats<Input name={"capacity"+i} type="number" min={1} max={10000} defaultValue={40} required/></label>
      </div>
      <div className="flex flex-wrap gap-4">{data.subjects.map(s=><label key={s.id}>
        <input name={"subjects"+i} value={s.id} type="checkbox"/> {s.name}</label>)}</div>
    </fieldset>)}
    <Button type="button" variant="outline" disabled={rooms>=100} onClick={()=>setRooms(rooms+1)}>Add another class</Button>
    {rooms>1 && <Button variant="link" type="button" onClick={()=>setRooms(rooms-1)}>Remove last class</Button>}
    {error && <p className="text-red-600" role="alert">{error}</p>}
    <div><Button disabled={busy}>{busy?"Saving…":"Save school setup"}</Button></div>
  </form></FormDialog>
}

export default function SetupPage(){
  const {workspace} = useSchoolWorkspace()
  if(!workspace) return null
  if(!workspace.is_platform_admin && workspace.role!=="school_admin") return <p>School administrator access required.</p>
  const {id,name} = workspace.school
  return <main key={id} className="mx-auto w-full max-w-4xl space-y-6 p-4 md:p-8">
    <h1 className="text-2xl font-semibold">{name} · School setup</h1>
    <TaskViews label="Setup tasks" tasks={[
      { label: "Academic setup", icon: "calendar", content: <>
        <Configure id={id}/>
      </> },
      { label: "School services", icon: "settings", content: <>
        <ServicesPanel id={id}/>
      </> },
      { label: "Related tools", icon: "overview", content: <>
        <nav className="grid gap-3 sm:grid-cols-2 [&>a]:rounded-xl [&>a]:border [&>a]:bg-card [&>a]:p-5 [&>a:hover]:bg-accent">
          <Link href="/dashboard/school-profile">Contacts and branding</Link>
          <Link href="/dashboard/academics">Academic calendar</Link>
          <Link href="/dashboard/access">User management</Link>
          <Link href="/dashboard/students/attendance">Class register</Link>
        </nav>
      </> },
    ]}/>
  </main>
}
