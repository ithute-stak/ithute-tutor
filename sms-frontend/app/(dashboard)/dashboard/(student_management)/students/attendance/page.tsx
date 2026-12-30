"use client"

import {DailyCorrection,LessonRegister} from "@/components/lesson-register"

import { LeaveBoard, MonthlyReport } from "@/components/learner-leave"

import { CalendarDays, ClipboardCheck } from "lucide-react"
import { Dialog, DialogTrigger } from "@/components/ui/dialog"
import { CustomDialogContent } from "@/components/ui/custom-dialog"
import { TaskViews } from "@/components/task-views"
import { useEffect, useState, type FormEvent } from "react"
import Link from "next/link"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { failure } from "@/components/school-services"
import { useSchoolWorkspace } from "@/provider/school_workspace_provider"
import api from "@/lib/axios-setup"

type Item = {id:string;name:string}
type Room = Item & {grade:string;link:string;capacity:number}
type Options = {lessons?:boolean;rooms:Room[];year:string|null;teachers:Item[];subjects:(Item & {grade:string})[]}
type Row = Item & {correctable?:boolean;on_leave?:boolean;current:boolean;enrollment:string;number:string;status:string|null}
const base = "/api/workspace/register"
const selectStyle = "max-w-full rounded-md border bg-background px-3 py-2 text-sm"

function options(items:Item[]) {
  return items.map(r=><option key={r.id} value={r.id}>{r.name}</option>)
}

function Register({id,role,today}:{id:string;role:string;today:string}){
  const [data,setData] = useState<Options>()
  const [roomId,choose] = useState("")
  const [day,setDay] = useState(today)
  const [list,setList] = useState<Row[]>()
  const [marks,setMarks] = useState<Record<string,string>>({})
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState("")
  const [revision,refresh] = useState(0)
  const room = data?.rooms.find(r=>r.id===roomId)
  const review = ["school_admin","principal","vice_principal"].includes(role)
  const manager = !["teacher","class_teacher"].includes(role)
  const headers = {"X-School-ID":id}

  useEffect(()=>{
    const controller = new AbortController()
    api.get<Options>(base,{headers:{"X-School-ID":id},signal:controller.signal}).then(({data})=>{
      if(!controller.signal.aborted){
        setData(data)
        choose(old=>data.rooms.some(r=>r.id===old)?old:data.rooms[0]?.id ?? "")
      }
    }).catch(e=>{if(!controller.signal.aborted) setError(failure(e))})
    return ()=>controller.abort()
  },[id,revision])

  useEffect(()=>{
    if(!roomId || !day) return
    const controller = new AbortController()
    api.get<Row[]>(base+"/"+roomId,{params:{day},headers:{"X-School-ID":id},signal:controller.signal})
      .then(({data})=>{if(!controller.signal.aborted) setList(data)})
      .catch(e=>{if(!controller.signal.aborted) setError(failure(e))})
    return ()=>controller.abort()
  },[id,roomId,day,revision])

  function clear() { setList(undefined);setError("");setMarks({}) }
  async function save(url:string,body:unknown,method="post") {
    if(busy) return
    setBusy(true)
    try {
      await api.request({method,url,data:body,headers})
      toast.success("Saved")
      clear()
      refresh(n=>n+1)
    } catch(e) {setError(failure(e))} finally {setBusy(false)}
  }
  function assign(e:FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    void save("/api/academic/assignments",{academic_year_id:data?.year,class_id:roomId,
      teacher_id:form.get("teacher"),subject_id:form.get("subject")})
  }
  const pending = list?.filter(r=>r.current&&!r.status) ?? []
  return <fieldset disabled={busy} className="min-w-0 space-y-5">
    {error && <p role="alert">{error} <Button variant="link" onClick={()=>{clear();refresh(n=>n+1)}}>Reload</Button></p>}
    {!data ? <p>Loading classes…</p> : !room ? <p>No classes available. Check setup and teaching assignments.</p> : <>
      <div className="flex flex-wrap items-end gap-4 rounded-xl border p-4">
        <label>Class<select className={selectStyle+" block"} value={roomId} onChange={e=>{clear();choose(e.target.value)}}>{options(data.rooms)}</select></label>
        <label>Register date<Input type="date" value={day} max={today} onChange={e=>{clear();setDay(e.target.value)}}/></label>
        <p className="py-2 text-sm">{list?.length ?? "…"} learners · {room.capacity} seats</p>
        {/* Reopen with fresh requests and marks even when another user made the change. */}
        {review && <Dialog>
          <DialogTrigger asChild>
            <Button type="button" variant="outline"><ClipboardCheck aria-hidden size={16}/>Leave requests</Button>
          </DialogTrigger>
          <CustomDialogContent title="Leave requests" bodyClassName="form-workspace">
            <LeaveBoard school={id} changed={()=>{clear();refresh(n=>n+1)}}/>
          </CustomDialogContent>
        </Dialog>}
        {review && day && <Dialog>
          <DialogTrigger asChild>
            <Button type="button" variant="outline"><CalendarDays aria-hidden size={16}/>Monthly report</Button>
          </DialogTrigger>
          <CustomDialogContent title="Monthly report" bodyClassName="form-workspace">
            <MonthlyReport key={room.id+day+revision} school={id} room={room.id} day={day}/>
          </CustomDialogContent>
        </Dialog>}
      </div>
      {data.lessons&&day&&<LessonRegister key={room.id+day} school={id} room={room.id} day={day}/>}
      <TaskViews key={room.id+"-"+room.capacity} label="Class tasks" tasks={[
        { label: "Attendance", icon: "calendar", dialog: true, busy, feedback: error, content: <>
          {!list ? <p>{day?"Loading register…":"Choose a date"}</p> : !list.length ? <p>No learners enrolled on this date.</p> :
            <div className="divide-y rounded-xl border">
              {list.map(row=><div key={row.enrollment} className="flex flex-wrap items-center gap-3 p-4">
                <div className="min-w-36 flex-1"><p className="font-medium">{row.name}</p><p className="text-xs text-muted-foreground">{row.number}</p></div>
                {row.correctable&&row.status?<DailyCorrection key={row.status} school={id} room={room.id} day={day}
                  student={row.id} previous={row.status} refresh={()=>refresh(n=>n+1)}/>:row.on_leave&&!row.status?<span>Approved leave · Excused</span>:(row.status||!row.current) ? <span className="capitalize">{row.status||"Historical · unmarked"}</span> :
                  <select aria-label={"Attendance for "+row.name} className={selectStyle} value={marks[row.id]||""}
                    onChange={e=>setMarks({...marks,[row.id]:e.target.value})}>
                    <option value="">Unmarked</option>{["present","absent","late","excused"].map(s=><option key={s}>{s}</option>)}</select>}
          </div>)}
            </div>}
          {!!pending.length && <div className="flex flex-wrap gap-3">
            <Button variant="outline" onClick={()=>setMarks(Object.fromEntries(pending.map(r=>[r.id,marks[r.id]||"present"])))}>Mark remaining present</Button>
            <Button disabled={pending.some(r=>!r.on_leave&&!marks[r.id])} onClick={()=>save(base+"/"+roomId+"/attendance",{day,marks:Object.fromEntries(pending.map(r=>[r.id,r.on_leave?"excused":marks[r.id]]))})}>Save attendance</Button>
          </div>}
        </> },
        { label: "Move learners", icon: "people", dialog: true, busy, feedback: error, available: Boolean(manager && day===today && data.rooms.length>1 && pending.length), content: <>
          <div className="divide-y rounded-xl border">
          {pending.map(row=><div key={row.enrollment} className="flex flex-wrap items-center gap-3 p-4">
          <div className="min-w-36 flex-1"><p className="font-medium">{row.name}</p><p className="text-xs text-muted-foreground">{row.number}</p></div>
          {manager && row.current && day===today && !row.status && data.rooms.length>1 && <form className="flex flex-wrap gap-2" onSubmit={e=>{
            e.preventDefault()
            const destination=new FormData(e.currentTarget).get("destination")
            if(window.confirm("Move "+row.name+" to "+data.rooms.find(r=>r.id===destination)?.name+" today?"))
              void save(base+"/"+roomId+"/move",{destination,enrollment:row.enrollment})
          }}>
            <select aria-label={"Destination for "+row.name} name="destination" required className={selectStyle}>
              <option value="">Move to…</option>{options(data.rooms.filter(r=>r.id!==roomId))}</select>
            <Button variant="outline">Move</Button>
          </form>}
          </div>)}
          </div>
        </> },
        { label: "Capacity", icon: "settings", dialog: true, busy, feedback: error, available: Boolean(manager), content: <>
          <form className="flex flex-wrap items-end gap-3" onSubmit={e=>{e.preventDefault()
            void save("/api/school-classes/"+room.link+"/capacity?capacity="+new FormData(e.currentTarget).get("capacity"),null,"patch")}}>
            <label>Seats<Input name="capacity" type="number" required min={1} defaultValue={room.capacity}/></label>
            <Button variant="outline">Update capacity</Button>
          </form>
        </> },
        { label: "Assign teacher", icon: "add", dialog: true, busy, feedback: error, available: Boolean(manager && role!=="registrar"), content: <>
          {role!=="registrar" && (data.year ? <form className="flex flex-wrap items-center gap-3" onSubmit={assign}>
            <select className={selectStyle} name="teacher" aria-label="Teacher" required><option value="">Teacher</option>{options(data.teachers)}</select>
            <select className={selectStyle} name="subject" aria-label="Subject" required><option value="">Subject</option>{options(data.subjects.filter(s=>s.grade===room.grade))}</select>
            <Button>Assign for current year</Button>
          </form> : <Link href="/dashboard/academics">Set an academic year to assign teachers</Link>)}
        </> },
      ]}/>
    </>}
  </fieldset>
}

export default function RegisterPage(){
  const {workspace} = useSchoolWorkspace()
  if(!workspace) return null
  const {id,name,timezone} = workspace.school
  const today = new Intl.DateTimeFormat("sv-SE",{timeZone:timezone||"Africa/Maseru"}).format(new Date())
  return <main className="mx-auto w-full max-w-5xl space-y-6 p-4 md:p-8">
    <h1 className="text-2xl font-semibold">{name} · Class register</h1>
    <Register key={id} id={id} role={workspace.role} today={today}/>
  </main>
}
