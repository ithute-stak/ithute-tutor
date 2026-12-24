"use client"

import {useEffect,useState} from "react"
import {toast} from "sonner"
import api from "@/lib/axios-setup"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import {Button} from "./ui/button"
import {FormDialog} from "./ui/form-dialog"
import {failure} from "./school-services"
import {field,muted,panel,config,useList,Load} from "./portal-controls"

const base="/api/learner-leave"
type WindowRule={room:string,day:string,scope:"daily"|"lesson",through:string,teachers:boolean,reason:string}
type Rules={lessons:boolean,exceptions:WindowRule[],revision:number,school_id:string,guardians:boolean,learners:boolean,categories:string[],maximum:number|null,backdate:number|null,reason_required:boolean,locked_through:string|null}
type Entry={id:string,name?:string,category:string,reason:string,starts:string,ends:string,status:string,days:string[]}
type Mine=Pick<Rules,"categories"|"maximum"|"reason_required">&{enabled:boolean,requests:Entry[]}

function useLeave<T>(school:string,path:string){
  const [data,set]=useState<T>()
  const [error,fail]=useState("")
  const [busy,wait]=useState(false)
  const [version,refresh]=useState(0)
  useEffect(()=>{
    const controller=new AbortController()
    api.get<T>(base+path,{...config(school),signal:controller.signal}).then(res=>{
      if(!controller.signal.aborted){set(res.data);fail("")}
    }).catch(e=>{if(!controller.signal.aborted){set(undefined);fail(failure(e))}})
    return ()=>controller.abort()
  },[school,path,version])
  function reload(){refresh(n=>n+1)}
  async function save(action:string,body:object){
    wait(true)
    try{
      await api.request({...config(school),method:action==="rules"?"put":"post",url:base+"/"+action,data:{...body,school_id:school}})
      toast.success("Saved")
      set(undefined);fail("");reload()
      return true
    }catch(e){fail(failure(e));return false}
    finally{wait(false)}
  }
  return {data,error,busy,reload,save}
}

export function LeaveSettings({school}:{school:string}){
  const {data,error,busy,reload,save}=useLeave<Rules>(school,"/rules")
  const [adding,add]=useState(false)
  const [rooms,setRooms]=useState<{id:string,name:string}[]>([])
  useEffect(()=>{
    const controller=new AbortController()
    api.get("/api/workspace/register",{...config(school),signal:controller.signal}).then(res=>{
      if(!controller.signal.aborted)setRooms(res.data.rooms)
    }).catch(e=>{if(!controller.signal.aborted)toast.error(failure(e))})
    return ()=>controller.abort()
  },[school])
  if(!data)return <Load error={error} reload={reload}/>
  const exceptions=data.exceptions??[]
  return <section className={panel}>
    <h2 className="text-xl font-semibold">Attendance and learner leave</h2>
    <p>Lesson registers {data.lessons?"enabled":"disabled"} · Daily totals stay separate.</p>
    <p>{[data.guardians&&"Guardians",data.learners&&"Learners"].filter(Boolean).join(" · ")||"Requests disabled"} · {data.categories.length} categories</p>
    <p className={muted}>{data.locked_through?"Attendance locked through "+data.locked_through:"No additional attendance lock"}</p>
    <FormDialog title="Edit leave settings" busy={busy} feedback={error}>
      <form className="space-y-4" onSubmit={e=>{
        e.preventDefault()
        const f=new FormData(e.currentTarget)
        void save("rules",{revision:data.revision,lessons:f.has("lessons"),exceptions,guardians:f.has("guardians"),learners:f.has("learners"),reason_required:f.has("reason_required"),
          categories:String(f.get("categories")).split("\n").map(x=>x.trim()).filter(Boolean),
          maximum:f.get("maximum")||null,backdate:f.get("backdate")||null,locked_through:f.get("locked_through")||null})
      }}>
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
      <Button variant="outline" disabled={busy} onClick={()=>{
        if(window.confirm("Revoke this exception?"))void save("rules",{...data,exceptions:exceptions.filter(x=>x!==w)})
      }}>Revoke</Button>
    </div>)}
    {error&&!adding&&<p role="alert">{error}</p>}
    {data.locked_through?<Button onClick={()=>add(true)} disabled={busy}>Add exception</Button>:<p className={muted}>Set an attendance lock first.</p>}
    {adding&&<FormDialog title="Add exception" busy={busy} feedback={error} onDismiss={()=>add(false)}>
      <form className="space-y-3" onSubmit={async e=>{
        e.preventDefault()
        const f=new FormData(e.currentTarget)
        if(await save("rules",{...data,exceptions:[...exceptions,{...Object.fromEntries(f),teachers:f.has("teachers")}]}))add(false)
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
  return workspace&&<LeaveBoard key={workspace.school.id+student} school={workspace.school.id} student={student}/>
}

export function LeaveBoard({school,student,changed}:{school:string,student?:string,changed?:()=>void}){
  const {data,error,busy,reload,save}=useLeave<Mine|Entry[]>(school,student?"/mine?student="+student:"/review")
  const [open,show]=useState(false)
  if(!data)return <Load error={error} reload={reload}/>
  const mine=Array.isArray(data)?null:data
  const rows=Array.isArray(data)?data:data.requests
  if(student&&!mine?.enabled&&!rows.length)return null
  return <section className="space-y-3 break-words">
    <h3 className="font-semibold">{student?"My leave requests":"All school leave requests"}</h3>
    {mine?.enabled&&<Button onClick={()=>show(true)}>Request leave</Button>}
    {mine&&open&&<FormDialog title="Request leave" onDismiss={()=>show(false)} busy={busy} feedback={error}>
      <form className="space-y-4" onSubmit={async e=>{
        e.preventDefault()
        if(await save("request",{student,...Object.fromEntries(new FormData(e.currentTarget))}))show(false)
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
        <Button key={action} variant={action==="Approve"?"default":"outline"} disabled={busy} onClick={async()=>{
          if(window.confirm(action+" this leave request for "+r.starts+" – "+r.ends+"?")&&await save(action.toLowerCase(),{id:r.id}))changed?.()
        }}>{action}</Button>)}</div>
    </article>)}
  </section>
}

type Summary={id:string,name:string,present:number,late:number,absent:number,excused:number}
export function MonthlyReport({school,room,month}:{school:string,room:string,month:string}){
  const {rows,error,reload}=useList<Summary>(school,base+"/report?room="+room+"&month="+month+"-01")
  if(!rows)return <Load error={error} reload={reload}/>
  return <section className="space-y-3"><h3>Recorded days · {month}</h3>
    {!rows.length&&<p>No marks for this class this month.</p>}
    {rows.map(r=><div key={r.id} className="border-t pt-2"><strong>{r.name}</strong>
      <p>Present {r.present} · Late {r.late} · Absent {r.absent} · Excused {r.excused}</p></div>)}
  </section>
}
