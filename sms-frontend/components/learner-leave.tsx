"use client"

import {AttendanceSheet, type Sheet} from "./attendance-sheet"
import {useEffect,useId,useRef,useState} from "react"
import {isAxiosError} from "axios"
import {useAppSelector} from "@/store/hooks"
import {toast} from "sonner"
import api from "@/lib/axios-setup"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import {Button} from "./ui/button"
import {FormDialog} from "./ui/form-dialog"
import {failure} from "./school-services"
import {field,muted,panel,Load} from "./portal-controls"

const base="/api/learner-leave"
type WindowRule={room:string,day:string,scope:"daily"|"lesson",through:string,teachers:boolean,reason:string}
type Rules={attendance_export?:boolean,attendance_detail:boolean,lessons:boolean,exceptions:WindowRule[],revision:number,school_id:string,guardians:boolean,learners:boolean,categories:string[],maximum:number|null,backdate:number|null,reason_required:boolean,locked_through:string|null}
type Entry={id:string,name?:string,category:string,reason:string,starts:string,ends:string,status:string,days:string[]}
type Mine=Pick<Rules,"categories"|"maximum"|"reason_required"|"revision">&{enabled:boolean,requests:Entry[]}

const reportScope=(school:string,room:string,day:string)=>[school,room,day.slice(0,7)].join("/")

function useLeave<T>(school:string,path:string,onDecision?:()=>void,expectedScope?:string){
  const [data,set]=useState<T>()
  const actor=useAppSelector(state=>state.auth.user?.id)
  const {verifySchoolSession}=useSchoolWorkspace()
  const rules=path==="/rules"
  const family=path.startsWith("/mine?")
  const [notice,announce]=useState("")
  const [error,fail]=useState("")
  const [busy,wait]=useState(false)
  const [version,refresh]=useState(0)
  useEffect(()=>{
    const controller=new AbortController()
    set(undefined);fail("")
    if(!actor)return
    const scope={headers:{"X-School-ID":school,"X-Tutor-Expected-Actor":actor},skipAuthRefresh:true}
    api.get<T>(base+path,{...scope,signal:controller.signal}).then(res=>{
      if(controller.signal.aborted)return
      if(res.headers["x-tutor-user-id"]!==actor){fail("Could not verify the account. Reload the workspace.");return}
      if(expectedScope&&res.headers["x-tutor-report-scope"]!==expectedScope){
        fail("Could not verify the school, class and month for this report.")
        return
      }
      set(res.data);fail("")
    }).catch(e=>{
      if(controller.signal.aborted)return
      if(!family&&isAxiosError(e)&&[401,403].includes(e.response?.status??0)){window.location.reload();return}
      set(undefined);fail(failure(e))
    })
    return ()=>controller.abort()
  },[school,path,version,family,actor,expectedScope])
  function reload(){refresh(n=>n+1)}
  async function save(action:string,body:object,source?:HTMLButtonElement){
    if(busy)return false
    if(!actor||!source||!(await verifySchoolSession(source))||!source.isConnected||document.hidden)return false
    wait(true);announce("");fail("")
    let confirmed=false
    try{
      await api.request({method:rules?"put":"post",url:base+"/"+action,data:{...body,school_id:school},
        headers:{"X-School-ID":school,"X-Tutor-Expected-Actor":actor},skipAuthRefresh:true
      })
      confirmed=true
      if(family)announce(action==="request"?"Leave request submitted.":"Leave request withdrawn.")
      else announce(rules?"School settings saved.":"Decision saved. Review the updated requests.")
    }catch(e){
      const status=isAxiosError(e)?e.response?.status:undefined
      if(status===401||status===403){window.location.reload();return false}
      if(status&&status!==408&&status!==409&&status<500){fail(failure(e));return false}
      if(family)announce(status===409?"The request or policy changed. Review the latest details.":
        "Change unconfirmed. Review your leave requests before trying again.")
      else if(rules)announce(status===409?"Settings changed elsewhere. Review the current version.":
        "Save unconfirmed. Review the current settings before making another change.")
      else announce(status===409?"The request changed. Review its current status.":
        "Decision unconfirmed. Check the current status before taking further action.")
    }finally{wait(false)}
    // A lost reply can follow a committed decision. Invalidate both views
    // and fetch current state without repeating the action.
    set(undefined);reload();onDecision?.()
    return confirmed
  }
  return {data,error,busy,reload,save,notice}
}

type SettingsProps={school:string;onSaved?:()=>void}

export function LeaveSettings({school,onSaved}:SettingsProps){
  const actor=useAppSelector(state=>state.auth.user?.id)
  return actor?<SettingsBody key={school+actor} actor={actor} school={school} onSaved={onSaved}/>:null
}

function SettingsBody({school,actor,onSaved}:SettingsProps&{actor:string}){
  const {data,error,busy,reload,save,notice}=useLeave<Rules>(school,"/rules",onSaved)
  const retry=useRef<HTMLButtonElement>(null)
  const feedback=useRef<HTMLParagraphElement>(null)
  const description=useId()
  const [adding,add]=useState(false)
  const [rooms,setRooms]=useState<{id:string,name:string}[]>([])
  useEffect(()=>{
    const controller=new AbortController()
    const headers={"X-School-ID":school,"X-Tutor-Expected-Actor":actor}
    api.get("/api/workspace/register",{headers,skipAuthRefresh:true,signal:controller.signal}).then(res=>{
      if(controller.signal.aborted)return
      if(res.headers["x-tutor-user-id"]!==actor){window.location.reload();return}
      setRooms(res.data.rooms)
    }).catch(e=>{if(!controller.signal.aborted)toast.error(failure(e))})
    return ()=>controller.abort()
  },[school,actor])
  useEffect(()=>{
    if(!data)add(false)
    if(busy)return
    const target=!data&&error?retry.current:data&&notice?feedback.current:null
    if(!target)return
    const frame=requestAnimationFrame(()=>{
      if(target.isConnected&&!document.hidden&&!target.closest('[inert],[aria-hidden="true"]'))target.focus()
    })
    return ()=>cancelAnimationFrame(frame)
  },[data,notice,error,busy])
  if(!data)return error?<div className="space-y-2">
    <p role="alert" id={description}>{notice} {error}</p>
    <Button ref={retry} aria-describedby={description} onClick={reload}>Check school settings</Button>
  </div>:<p role="status">Loading school settings…</p>
  const exceptions=data.exceptions??[]
  return <section className={panel}>
    <h2 className="text-xl font-semibold">Attendance and learner leave</h2>
    {notice&&<p role="status" tabIndex={-1} ref={feedback} className="rounded-lg bg-secondary p-3 focus-visible:ring-2">
      {notice} Current revision {data.revision}.
    </p>}
    <p>Lesson registers {data.lessons?"enabled":"disabled"} · Daily totals stay separate.</p>
    <p>{[data.guardians&&"Guardians",data.learners&&"Learners"].filter(Boolean).join(" · ")||"Requests disabled"} · {data.categories.length} categories</p>
    <p className={muted}>{data.locked_through?"Attendance locked through "+data.locked_through:"No additional attendance lock"}</p>
    <FormDialog title="Edit leave settings" busy={busy} feedback={error}>
      <form className="space-y-4" onSubmit={e=>{
        e.preventDefault()
        const f=new FormData(e.currentTarget)
        void save("rules",{revision:data.revision,attendance_detail:f.has("attendance_detail"),attendance_export:f.has("attendance_export"),lessons:f.has("lessons"),exceptions,guardians:f.has("guardians"),learners:f.has("learners"),reason_required:f.has("reason_required"),
          categories:String(f.get("categories")).split("\n").map(x=>x.trim()).filter(Boolean),
          maximum:f.get("maximum")||null,backdate:f.get("backdate")||null,locked_through:f.get("locked_through")||null},
          e.currentTarget.querySelector("button")??undefined)
      }}>
        <label className="block"><input name="attendance_detail" type="checkbox" defaultChecked={data.attendance_detail}/> Show daily absences and attendance details in the monthly report for school managers</label>
        <label className="block"><input name="attendance_export" type="checkbox" defaultChecked={data.attendance_export===true}/> Allow school managers to download monthly attendance as CSV. Daily marks are included only when daily details are enabled.</label>
        <label className="block"><input name="lessons" type="checkbox" defaultChecked={data.lessons}/> Enable lesson attendance</label>
        {(["guardians","learners","reason_required"] as const).map((key,i)=><label key={key} className="block">
          <input type="checkbox" name={key} defaultChecked={data[key]}/> {["Allow guardian requests","Allow learner requests","Require a reason"][i]}</label>)}
        <label className="block">Categories, one per line<textarea className={field} name="categories" defaultValue={data.categories.join("\n")}/></label>
        <p className={muted}>Leave limits blank for unlimited requests within the active placement and open year.</p>
        <label className="block">Maximum school days per request<input className={field} name="maximum" type="number" min={1} defaultValue={data.maximum??""}/></label>
        <label className="block">Days allowed in the past<input className={field} name="backdate" type="number" min={0} defaultValue={data.backdate??""}/></label>
        <label className="block">Lock daily and lesson attendance through<input className={field} type="date" name="locked_through" defaultValue={data.locked_through??""}/></label>
        <Button disabled={busy}>Save settings</Button>
      </form>
    </FormDialog>
    <h3 className="font-semibold">Lock exceptions</h3>
    <p className={muted}>Reopen one register for one class and date. Expiry includes the full school day. Closed terms and holidays still apply.</p>
    {exceptions.map((w,i)=><div className="space-y-1 border-t pt-3 wrap-anywhere" key={i}>
      <strong>{rooms.find(r=>r.id===w.room)?.name??"Class"} · {w.scope} · {w.day}</strong>
      <p>Through {w.through} · {w.teachers?"Managers and assigned teachers":"Managers only"}</p>
      <p>{w.reason}</p>
      <Button variant="outline" disabled={busy} onClick={e=>{
        if(window.confirm("Revoke this exception?"))void save("rules",{...data,exceptions:exceptions.filter(x=>x!==w)},e.currentTarget)
      }}>Revoke</Button>
    </div>)}
    {error&&!adding&&<p role="alert">{error}</p>}
    {data.locked_through?<Button onClick={()=>add(true)} disabled={busy}>Add exception</Button>:<p className={muted}>Set an attendance lock first.</p>}
    {adding&&<FormDialog title="Add exception" busy={busy} feedback={error} onDismiss={()=>add(false)}>
      <form className="space-y-3" onSubmit={async e=>{
        e.preventDefault()
        const f=new FormData(e.currentTarget)
        if(await save("rules",{...data,exceptions:[...exceptions,{...Object.fromEntries(f),teachers:f.has("teachers")}]},e.currentTarget.querySelector("button")??undefined))add(false)
      }}>
        <label className="block">Class<select required name="room" className={field}><option value="">Select class</option>
          {rooms.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
        <label className="block">Register<select name="scope" className={field}><option value="daily">Daily</option>
          {data.lessons&&<option value="lesson">Lessons</option>}</select></label>
        <label className="block">Locked date<input type="date" required name="day" className={field} max={data.locked_through??undefined}/></label>
        <label className="block">Allow changes through<input type="date" required name="through" className={field}/></label>
        <label className="block"><input type="checkbox" name="teachers"/> Include assigned teachers</label>
        <label className="block">Reason<textarea required name="reason" className={field} maxLength={500}/></label>
        <Button disabled={busy}>Grant exception</Button>
      </form>
    </FormDialog>}
  </section>
}

export function FamilyLeave({student}:{student:string}){
  const {workspace}=useSchoolWorkspace()
  const actor=useAppSelector(state=>state.auth.user?.id)
  return workspace&&actor?<LeaveBoard key={workspace.school.id+actor+student} school={workspace.school.id} student={student}/>:null
}

export function LeaveBoard({school,student,changed}:{school:string,student?:string,changed?:()=>void}){
  const [open,show]=useState(false)
  const {data,error,busy,reload,save,notice}=useLeave<Mine|Entry[]>(school,student?"/mine?student="+student:"/review",()=>{
    show(false)
    changed?.()
  })
  const feedback=useRef<HTMLParagraphElement>(null)
  useEffect(()=>{
    if(!data||!notice)return
    const frame=requestAnimationFrame(()=>{if(!document.hidden)feedback.current?.focus()})
    return ()=>cancelAnimationFrame(frame)
  },[data,notice])
  const retry=useRef<HTMLButtonElement>(null)
  const description=useId()
  useEffect(()=>{
    if(data||!error||(!student&&!notice))return
    const frame=requestAnimationFrame(()=>{if(!document.hidden)retry.current?.focus()})
    return ()=>cancelAnimationFrame(frame)
  },[student,data,error,notice])
  const {verifySchoolSession}=useSchoolWorkspace()
  async function checkAgain(){
    const button=retry.current
    if(!button||!(await verifySchoolSession(button))||!button.isConnected||document.hidden)return
    reload()
  }
  if((student||notice)&&!data&&error)return <div className="space-y-3">
    <p role="alert" id={description}>{notice} {error}</p>
    <Button ref={retry} aria-describedby={description} onClick={checkAgain}>
      {student?"Check my requests":"Check leave decisions"}
    </Button>
  </div>
  if(!data)return <Load error={error} reload={reload}/>
  const mine=Array.isArray(data)?null:data
  const rows=Array.isArray(data)?data:data.requests
  if(student&&!mine?.enabled&&!rows.length&&!notice)return null
  return <section className="space-y-3 break-words">
    <h3 className="font-semibold">{student?"My leave requests":"All school leave requests"}</h3>
    {notice&&<p ref={feedback} role="status" tabIndex={-1} className="rounded-lg bg-secondary p-3 focus-visible:ring-2">{notice}</p>}
    {mine?.enabled&&<Button onClick={()=>show(true)}>Request leave</Button>}
    {mine&&open&&<FormDialog title="Request leave" onDismiss={()=>show(false)} busy={busy} feedback={error}>
      <form className="space-y-4" onSubmit={async e=>{
        e.preventDefault()
        await save("request",{student,policy_revision:mine.revision,...Object.fromEntries(new FormData(e.currentTarget))},
          e.currentTarget.querySelector("button")??undefined)
      }}>
        <p className={muted}>Only school days count.{mine.maximum&&" Maximum school days per request is "+mine.maximum+"."}</p>
        <label className="block">Category<select required className={field} name="category"><option value="">Select category</option>
          {mine.categories.map(x=><option key={x}>{x}</option>)}</select></label>
        <label className="block">From<input required type="date" name="starts" className={field}/></label>
        <label className="block">Through<input required type="date" name="ends" className={field}/></label>
        <label className="block">Reason{!mine.reason_required&&" (optional)"}<textarea required={mine.reason_required} maxLength={1000} name="reason" className={field}/></label>
        <Button disabled={busy}>Submit request</Button>
      </form>
    </FormDialog>}
    {error&&!open&&<p role="alert">{error}</p>}
    {!rows.length&&<p className={muted}>No requests yet.</p>}
    {rows.map(r=><article className="space-y-2 border-t pt-3" key={r.id}>
      <strong>{r.name&&r.name+" · "}{r.category}</strong> · <span className="capitalize">{r.status}</span>
      <p>{r.starts} – {r.ends} · {r.days.length} school day(s)</p>
      <p>{r.reason}</p>
      <div className="flex flex-wrap gap-2">{(r.status==="pending"?(student?["Withdraw"]:["Approve","Decline"]):!student&&r.status==="approved"?["Cancel"]:[]).map(action=>
        <Button key={action} variant={action==="Approve"?"default":"outline"} disabled={busy} onClick={async e=>{
          if(!window.confirm(action+" this leave request for "+r.starts+" – "+r.ends+"?"))return
          await save(action.toLowerCase(),{id:r.id},e.currentTarget)
        }}>{action}</Button>)}</div>
    </article>)}
  </section>
}

export function MonthlyReport({school,room,day}:{school:string,room:string,day:string}){
  const actor=useAppSelector(state=>state.auth.user?.id)
  if(!actor)return null
  return <ReportBody key={actor+school+room+day} school={school} room={room} day={day}/>
}

function ReportBody({school,room,day}:{school:string,room:string,day:string}){
  const {data,error,reload}=useLeave<Sheet>(school,"/sheet?room="+room+"&month="+day,undefined,reportScope(school,room,day))
  const retry=useRef<HTMLButtonElement>(null)
  const result=useRef<HTMLDivElement>(null)
  const retried=useRef(false)
  const [stopped,setStopped]=useState(false)
  const message=useId()
  useEffect(()=>{
    const target=error?retry.current:retried.current&&data?result.current:null
    if(!target)return
    const frame=requestAnimationFrame(()=>{
      if(target.isConnected&&!document.hidden&&!target.closest('[inert],[aria-hidden="true"]'))target.focus()
    })
    return ()=>cancelAnimationFrame(frame)
  },[data,error])
  if(error)return <div className="space-y-2">
    <p role="alert" id={message}>{error}</p>
    <Button ref={retry} variant="outline" aria-describedby={message}
      onClick={()=>{retried.current=true;reload()}}>Retry report</Button>
  </div>
  if(!data)return <p role="status">Loading report…</p>
  return <div role="region" ref={result} tabIndex={-1} aria-label={"Attendance report for "+day.slice(0,7)}
    aria-describedby={stopped?message:undefined} className="rounded-lg focus-visible:ring-2 focus-visible:ring-ring">
    {stopped&&<p id={message} role="status">Download stopped. Check the refreshed report before trying again.</p>}
    {data.export_revision!==undefined&&data.export_checksum&&data.rows.length>0&&<SheetDownload checksum={data.export_checksum}
      school={school} room={room} day={day} revision={data.export_revision} detail={data.detail}
      onStart={()=>setStopped(false)} refresh={()=>{setStopped(true);retried.current=true;reload()}}/>}
    <AttendanceSheet report={data} day={day}/>
  </div>
}

function SheetDownload({school,room,day,revision,checksum,detail,onStart,refresh}:{
  school:string,room:string,day:string,revision:number,checksum:string,detail:boolean,onStart:()=>void,refresh:()=>void
}){
  const actor=useAppSelector(state=>state.auth.user?.id)
  const {verifySchoolSession}=useSchoolWorkspace()
  const pending=useRef(false)
  const [busy,setBusy]=useState(false)
  const [message,announce]=useState("")
  const description=useId()
  async function download(source:HTMLButtonElement){
    const visible=()=>source.isConnected&&!document.hidden&&!source.closest('[inert],[aria-hidden="true"],[hidden]')
    if(!actor||pending.current||!visible())return
    pending.current=true
    setBusy(true)
    onStart()
    announce("Checking attendance access…")
    try{
      if(!await verifySchoolSession(source)||!visible()){announce("Download paused. Try again after checking access.");return}
      const config={headers:{"X-School-ID":school,"X-Tutor-Expected-Actor":actor},skipAuthRefresh:true,timeout:15000}
      const file=await api.post<Blob>(base+"/sheet/export",{school_id:school,room,month:day,revision},
        {...config,responseType:"blob"})
      if(!visible())return
      const scope=reportScope(school,room,day)
      if(file.headers["x-tutor-user-id"]!==actor||file.headers["x-tutor-report-scope"]!==scope||
        file.data.type.split(";")[0]!=="text/csv"){
        refresh()
        return
      }
      // Verify the bytes against the displayed report, then recheck after
      // generation for changes to marks, enrolment or approved leave.
      const bytes=await crypto.subtle.digest("SHA-256",await file.data.arrayBuffer())
      const actual=Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,"0")).join("")
      if(!visible())return
      if(actual!==checksum){refresh();return}
      const current=await api.get<Sheet>(base+"/sheet?room="+room+"&month="+day,config)
      if(!visible())return
      if(current.headers["x-tutor-user-id"]!==actor||current.headers["x-tutor-report-scope"]!==scope||
        current.data.export_checksum!==checksum||current.data.export_revision!==revision||
        current.data.detail!==detail||!await verifySchoolSession(source)){
        refresh()
        return
      }
      if(!visible())return
      const link=document.createElement("a")
      link.download="attendance-"+day.slice(0,7)+".csv"
      link.href=URL.createObjectURL(file.data)
      link.click()
      setTimeout(()=>URL.revokeObjectURL(link.href),30000)
      announce("Monthly attendance download started.")
    }catch(e){
      const code=isAxiosError(e)?e.response?.status:undefined
      if(code&&[401,403,404,409].includes(code)){refresh();return}
      announce("Download unavailable. Try again.")
    }finally{
      pending.current=false
      setBusy(false)
    }
  }
  return <div className="mb-3 space-y-1">
    <Button variant="outline" aria-disabled={busy} aria-describedby={description}
      onClick={e=>void download(e.currentTarget)}>Download monthly CSV</Button>
    <p className="text-sm" id={description}>All learners in this report · {detail?"Totals and daily marks":"Totals only"}</p>
    <p role="status" aria-atomic="true" className="text-sm">{message}</p>
  </div>
}
