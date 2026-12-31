"use client"

import {DailyCorrection,LessonRegister} from "@/components/lesson-register"

import { LeaveBoard, LeaveSettings, MonthlyReport } from "@/components/learner-leave"

import { CalendarDays, ClipboardCheck } from "lucide-react"
import { Dialog, DialogTrigger } from "@/components/ui/dialog"
import { CustomDialogContent } from "@/components/ui/custom-dialog"
import { TaskViews } from "@/components/task-views"
import { useEffect, useRef, useState, type FormEvent } from "react"
import { isAxiosError } from "axios"
import { useAppSelector } from "@/store/hooks"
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
type Transfer = {learner:Row;destination:Room}
const base = "/api/workspace/register"
const selectStyle = "max-w-full rounded-md border bg-background px-3 py-2 text-sm"

function options(items:Item[]) {
  return items.map(r=><option key={r.id} value={r.id}>{r.name}</option>)
}

function Register({id,role,today}:{id:string;role:string;today:string}){
  const [data,setData] = useState<Options>()
  const [roomId,choose] = useState("")
  const [settings,showSettings] = useState(false)
  const [day,setDay] = useState(today)
  const [list,setList] = useState<Row[]>()
  const [marks,setMarks] = useState<Record<string,string>>({})
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState("")
  const [revision,refresh] = useState(0)
  const room = data?.rooms.find(r=>r.id===roomId)
  const review = ["school_admin","principal","vice_principal"].includes(role)
  const manager = !["teacher","class_teacher"].includes(role)
  const {verifySchoolSession} = useSchoolWorkspace()
  const actor = useAppSelector(state=>state.auth.user?.id)
  const [uncertain,setUncertain] = useState(false)
  const [notice,setNotice] = useState("")
  const retry = useRef<HTMLButtonElement>(null)
  const result = useRef<HTMLParagraphElement>(null)
  const [transfer,setTransfer]=useState<Transfer>()
  const [moveNotice,setMoveNotice]=useState("")
  const moveFeedback=useRef<HTMLParagraphElement>(null)
  const retryMove=useRef<HTMLButtonElement>(null)
  useEffect(()=>{
    if(busy)return
    const target=transfer?retryMove.current:moveNotice?moveFeedback.current:null
    if(!target)return
    const frame=requestAnimationFrame(()=>{if(target.isConnected&&!document.hidden)target.focus()})
    return ()=>cancelAnimationFrame(frame)
  },[transfer,busy,moveNotice])
  useEffect(()=>{
    if(busy)return
    const target=uncertain?retry.current:notice?result.current:null
    if(!target)return
    const frame=requestAnimationFrame(()=>{if(target.isConnected&&!document.hidden)target.focus()})
    return ()=>cancelAnimationFrame(frame)
  },[busy,uncertain,notice])

  useEffect(()=>{
    if(!actor)return
    const controller = new AbortController()
    api.get<Options>(base,{headers:{"X-School-ID":id,"X-Tutor-Expected-Actor":actor},signal:controller.signal}).then(({data})=>{
      if(!controller.signal.aborted){
        setData(data)
        choose(old=>data.rooms.some(r=>r.id===old)?old:data.rooms[0]?.id ?? "")
      }
    }).catch(e=>{if(!controller.signal.aborted) setError(failure(e))})
    return ()=>controller.abort()
  },[id,revision,actor])

  useEffect(()=>{
    if(!roomId || !day || !actor) return
    const controller = new AbortController()
    api.get<Row[]>(base+"/"+roomId,{params:{day},headers:{"X-School-ID":id,"X-Tutor-Expected-Actor":actor},signal:controller.signal})
      .then(({data})=>{if(!controller.signal.aborted) setList(data)})
      .catch(e=>{if(!controller.signal.aborted) setError(failure(e))})
    return ()=>controller.abort()
  },[id,roomId,day,revision,actor])

  function clear() {
    setList(undefined);setError("");setMarks({});setUncertain(false);setNotice("")
    setTransfer(undefined);setMoveNotice("")
  }
  const headers = {"X-School-ID":id,"X-Tutor-Expected-Actor":actor}
  const roll = base+"/"+roomId+"/attendance"
  const correction = base+"/"+roomId+"/correct"

  // A missing response cannot establish which staff member recorded the
  // marks. Read the authoritative roster and never replay a pending save.
  async function checkRegister(){
    clear()
    try {
      const response = await api.get<Row[]>(base+"/"+roomId,{
        params:{day},headers:{...headers,"Cache-Control":"no-cache"},skipAuthRefresh:true
      })
      if(response.headers["x-tutor-user-id"]!==actor){window.location.reload();return}
      setList(response.data)
      setNotice("Register reloaded. Review the current marks before making changes.")
    } catch(e) {
      if(isAxiosError(e)&&[401,403].includes(e.response?.status??0)){window.location.reload();return}
      setUncertain(true)
    }
  }
  async function retryRead(){
    if(busy||!actor||!(await verifySchoolSession(retry.current??undefined))||document.hidden)return
    setBusy(true)
    try {await checkRegister()} finally {setBusy(false)}
  }
  async function save(url:string,body:unknown) {
    const source=document.activeElement
    if(busy||!actor||!(await verifySchoolSession(source instanceof HTMLElement?source:undefined))||
      document.hidden||!source?.isConnected)return
    setBusy(true);setNotice("");setError("")
    try {
      await api.post(url,body,{headers,skipAuthRefresh:true})
      if(url===correction){await checkRegister();return}
      toast.success("Saved")
      clear()
      refresh(n=>n+1)
    } catch(e) {
      const status=isAxiosError(e)?e.response?.status:undefined
      if(status===401||status===403){window.location.reload();return}
      if((url===roll||url===correction)&&(!status||status===408||status===409||status>=500))await checkRegister()
      else setError(failure(e))
    } finally {setBusy(false)}
  }
  // A missing reply is ambiguous. Reconcile both lists without sending
  // another placement request or inferring who made the change.
  async function reconcileMove(change:Transfer,reason=""){
    const {learner,destination}=change
    async function roster(classId:string){
      const response=await api.get<Row[]>(base+"/"+classId,{
        params:{day},headers:{...headers,"Cache-Control":"no-cache"},skipAuthRefresh:true
      })
      if(response.headers["x-tutor-user-id"]!==actor)throw new Error("Register identity changed")
      return response.data
    }
    try{
      const source=await roster(roomId)
      const target=await roster(destination.id)
      const original=source.find(r=>r.id===learner.id&&r.current)
      const placed=target.some(r=>r.id===learner.id&&r.current)
      setList(source)
      setTransfer(undefined)
      setMoveNotice(placed&&!original?learner.name+" is now in "+destination.name+".":
        !placed&&original?.enrollment===learner.enrollment?
          (reason||"The learner is still in the original class. Review the register before trying again."):
          "Placement changed. Review the current class lists before continuing.")
    }catch(e){
      if(isAxiosError(e)&&[401,403].includes(e.response?.status??0)){window.location.reload();return}
      setTransfer(change)
    }
  }
  async function move(change:Transfer,source:HTMLElement,readOnly=false){
    if(busy||!actor||day!==today||!(await verifySchoolSession(source))||
      !source.isConnected||document.hidden)return
    setBusy(true);setMoveNotice("");setError("")
    try{
      let reason=""
      if(!readOnly){
        try{
          await api.post(base+"/"+roomId+"/move",{
            destination:change.destination.id,enrollment:change.learner.enrollment,expected_day:day
          },{headers,skipAuthRefresh:true})
        }catch(e){
          const status=isAxiosError(e)?e.response?.status:undefined
          if(status===401||status===403){window.location.reload();return}
          if(status&&status!==408&&status<500)reason=failure(e)
        }
      }
      setTransfer(change)
      setList(undefined)
      await reconcileMove(change,reason)
    }finally{setBusy(false)}
  }

  const pending = list?.filter(r=>r.current&&!r.status) ?? []
  return <fieldset disabled={busy} className="min-w-0 space-y-5">
    {error && <p role="alert">{error} <Button variant="link" onClick={()=>{clear();refresh(n=>n+1)}}>Reload</Button></p>}
    {!data ? <p>Loading classes…</p> : !room ? <p>No classes available. Check setup and teaching assignments.</p> : <>
      <div className="flex flex-wrap items-end gap-4 rounded-xl border p-4">
        <label>Class<select className={selectStyle+" block"} value={roomId} onChange={e=>{clear();choose(e.target.value)}}>{options(data.rooms)}</select></label>
        <label>Register date<Input type="date" value={day} max={today} onChange={e=>{clear();setDay(e.target.value)}}/></label>
        <p className="py-2 text-sm">{list?.length ?? "…"} {list?.length===1?"learner":"learners"} · {room.capacity} {room.capacity===1?"seat":"seats"}</p>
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
      <TaskViews key={room.id} label="Class tasks" tasks={[
        { label: "Attendance", icon: "calendar", dialog: true, busy, feedback: error, content: <>
          {notice&&<p ref={result} role="status" tabIndex={-1} className="rounded-lg bg-secondary p-3 focus-visible:ring-2">{notice}</p>}
          {uncertain?<div>
            <p role="alert" id="attendance-unconfirmed">Attendance unconfirmed. Check the register before saving again.</p>
            <Button ref={retry} aria-describedby="attendance-unconfirmed" onClick={retryRead}>Check register</Button>
          </div>:transfer?<p role="alert">Use Move learners to check the class lists before recording attendance.</p>:!list ? <p>{day?"Loading register…":"Choose a date"}</p> : !list.length ? <p>No learners enrolled on this date.</p> :
            <div className="divide-y rounded-xl border">
              {list.map(row=><div key={row.enrollment} className="flex flex-wrap items-center gap-3 p-4">
                <div className="min-w-36 flex-1"><p className="font-medium">{row.name}</p><p className="text-xs text-muted-foreground">{row.number}</p></div>
                {row.correctable&&row.status?<DailyCorrection key={row.status} name={row.name} previous={row.status} busy={busy}
                  onCorrect={status=>save(correction,{school_id:id,student:row.id,day,previous:row.status,status})}/>:row.on_leave&&!row.status?<span>Approved leave · Excused</span>:(row.status||!row.current) ? <span className="capitalize">{row.status||"Historical · unmarked"}</span> :
                  <select aria-label={"Attendance for "+row.name} className={selectStyle} value={marks[row.id]||""}
                    onChange={e=>setMarks({...marks,[row.id]:e.target.value})}>
                    <option value="">Unmarked</option>{["present","absent","late","excused"].map(s=><option key={s}>{s}</option>)}</select>}
          </div>)}
            </div>}
          {!!pending.length && <div className="flex flex-wrap gap-3">
            <Button variant="outline" onClick={()=>setMarks(Object.fromEntries(pending.map(r=>[r.id,marks[r.id]||"present"])))}>Mark remaining present</Button>
            <Button disabled={pending.some(r=>!r.on_leave&&!marks[r.id])} onClick={()=>save(roll,{day,marks:Object.fromEntries(pending.map(r=>[r.id,r.on_leave?"excused":marks[r.id]]))})}>Save attendance</Button>
          </div>}
        </> },
        { label: "Move learners", icon: "people", dialog: true, busy, feedback: error, available: Boolean(manager && day===today && data.rooms.length>1 && (pending.length||transfer||moveNotice)), content: <>
          {moveNotice&&<p ref={moveFeedback} tabIndex={-1} role="status" className="rounded-lg bg-secondary p-3 focus-visible:ring-2">{moveNotice}</p>}
          {transfer?<div>{busy?<p role="status">Checking both class lists…</p>:<>
            <p role="alert" id="move-unconfirmed">Move unconfirmed. Check both class lists before continuing.</p>
            <Button type="button" ref={retryMove} aria-describedby="move-unconfirmed"
              onClick={e=>move(transfer,e.currentTarget,true)}>Check class lists</Button>
          </>}</div>:<div className="divide-y rounded-xl border">
          {pending.map(row=><div key={row.enrollment} className="flex flex-wrap items-center gap-3 p-4">
          <div className="min-w-36 flex-1"><p className="font-medium">{row.name}</p><p className="text-xs text-muted-foreground">{row.number}</p></div>
          {manager && row.current && day===today && !row.status && data.rooms.length>1 && <form className="flex flex-wrap gap-2" onSubmit={e=>{
            e.preventDefault()
            const value=new FormData(e.currentTarget).get("destination")
            const destination=data.rooms.find(r=>r.id===value)
            if(destination&&window.confirm("Move "+row.name+" to "+destination.name+" today?"))
              void move({learner:row,destination},e.currentTarget.querySelector("button")??e.currentTarget)
          }}>
            <select aria-label={"Destination for "+row.name} name="destination" required className={selectStyle}>
              <option value="">Move to…</option>{options(data.rooms.filter(r=>r.id!==roomId))}</select>
            <Button variant="outline">Move<span className="sr-only"> {row.name}</span></Button>
          </form>}
          </div>)}
          </div>}
        </> },
        { label: "Capacity", icon: "settings", dialog: true, busy, available: manager,
          content: <ClassSetup mode="capacity" school={id} room={room} data={data} update={setData} busy={busy} wait={setBusy}/> },
        { label: "Assign teacher", icon: "add", dialog: true, busy, available: manager && role!=="registrar",
          content: <ClassSetup mode="assignment" school={id} room={room} data={data} update={setData} busy={busy} wait={setBusy}/> },
      ]}/>
      {review&&<div className="space-y-3">
        <Button type="button" variant="outline" aria-expanded={settings}
          onClick={()=>showSettings(open=>!open)}>School attendance settings</Button>
        {settings&&<LeaveSettings school={id} onSaved={()=>refresh(n=>n+1)}/>}
      </div>}
    </>}
  </fieldset>
}

type Assignment = {class_id:string;teacher_id:string;subject_id:string;academic_year_id:string;term_id:string|null}
type SetupChange = {capacity:number}|Assignment

function ClassSetup({mode,school,room,data,update,busy,wait}:{
  mode:"assignment"|"capacity";school:string;room:Room;data:Options
  update:(value:Options)=>void;busy:boolean;wait:(value:boolean)=>void
}){
  const {verifySchoolSession}=useSchoolWorkspace()
  const actor=useAppSelector(state=>state.auth.user?.id)
  const [pending,check]=useState<SetupChange>()
  const [notice,announce]=useState("")
  const [version,reset]=useState(0)
  const retry=useRef<HTMLButtonElement>(null)
  const feedback=useRef<HTMLParagraphElement>(null)
  useEffect(()=>{
    if(busy)return
    const target=pending?retry.current:notice?feedback.current:null
    if(!target)return
    const frame=requestAnimationFrame(()=>{if(target.isConnected&&!document.hidden)target.focus()})
    return ()=>cancelAnimationFrame(frame)
  },[busy,pending,notice])

  async function run(change:SetupChange,source:HTMLElement,readOnly=false){
    if(busy||!actor||!(await verifySchoolSession(source))||!source.isConnected||document.hidden)return
    const headers={"X-School-ID":school,"X-Tutor-Expected-Actor":actor}
    const config={headers,skipAuthRefresh:true}
    const assignments="/api/academic/assignments"
    wait(true);announce("")
    try{
      let reason=""
      if(!readOnly){
        try{
          if("capacity" in change){
            await api.patch("/api/school-classes/"+room.link+"/capacity",null,{
              ...config,params:{capacity:change.capacity,expected_capacity:room.capacity}
            })
          }else{
            await api.post(assignments,change,{...config,params:{current_year_only:true}})
          }
        }catch(e){
          const status=isAxiosError(e)?e.response?.status:undefined
          if(status===401||status===403){window.location.reload();return}
          if(status&&status!==408&&status<500)reason=failure(e)
        }
      }
      // An interrupted reply is not permission to repeat the write.
      // Re-read both the options and the requested assignment's exact scope.
      const read={headers:{...headers,"Cache-Control":"no-cache"},skipAuthRefresh:true}
      const current=await api.get<Options>(base,read)
      const latest=current.data.rooms.find(r=>r.id===room.id&&r.link===room.link)
      if(current.headers["x-tutor-user-id"]!==actor||!latest){window.location.reload();return}
      let result=""
      if("capacity" in change){
        result="Current capacity for "+latest.name+" is "+latest.capacity+"."
      }else if(current.data.year!==change.academic_year_id){
        result="The academic year changed. Review the current year before assigning a teacher."
      }else{
        const response=await api.get<Assignment[]>(assignments,{...read,params:{
          academic_year_id:change.academic_year_id,class_id:change.class_id,
          teacher_id:change.teacher_id,subject_id:change.subject_id
        }})
        if(response.headers["x-tutor-user-id"]!==actor){window.location.reload();return}
        const exists=response.data.some(a=>a.class_id===change.class_id&&a.teacher_id===change.teacher_id&&
          a.subject_id===change.subject_id&&a.academic_year_id===change.academic_year_id&&a.term_id===null)
        result=exists?"The full-year teaching assignment is active.":"No matching full-year assignment found. Review before trying again."
      }
      update(current.data);check(undefined);reset(n=>n+1)
      announce([reason,result].filter(Boolean).join(" "))
    }catch(e){
      if(isAxiosError(e)&&[401,403].includes(e.response?.status??0)){window.location.reload();return}
      check(change)
    }finally{wait(false)}
  }
  function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const form=new FormData(e.currentTarget)
    const source=e.currentTarget.querySelector("button")??e.currentTarget
    if(mode==="capacity")void run({capacity:Number(form.get("capacity"))},source)
    else if(data.year)void run({academic_year_id:data.year,class_id:room.id,term_id:null,
      teacher_id:String(form.get("teacher")),subject_id:String(form.get("subject"))},source)
  }
  if(pending)return <div>
    <p role="alert">Change unconfirmed. Check the latest settings before saving again.</p>
    <Button ref={retry} onClick={e=>run(pending,e.currentTarget,true)}>Check class settings</Button>
  </div>
  return <>
    {notice&&<p ref={feedback} role="status" tabIndex={-1} className="rounded-lg bg-secondary p-3 focus-visible:ring-2">{notice}</p>}
    <form key={version} className="flex flex-wrap items-end gap-3" onSubmit={submit}>
      {mode==="capacity"?<>
        <label>Seats<Input name="capacity" type="number" required min={1} defaultValue={room.capacity}/></label>
        <Button variant="outline">Update capacity</Button>
      </>:data.year?<>
        <select className={selectStyle} name="teacher" aria-label="Teacher" required><option value="">Teacher</option>{options(data.teachers)}</select>
        <select className={selectStyle} name="subject" aria-label="Subject" required><option value="">Subject</option>{options(data.subjects.filter(s=>s.grade===room.grade))}</select>
        <Button>Assign for current year</Button>
      </>:<Link href="/dashboard/academics">Set an academic year to assign teachers</Link>}
    </form>
  </>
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
