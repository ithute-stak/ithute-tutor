"use client"

import { FormDialog } from "@/components/ui/form-dialog"
import { TaskViews } from "@/components/task-views"
import {useEffect,useState,type FormEvent} from "react"
import {RefreshCw} from "lucide-react"
import {RecordTable} from "./record-table"
import api from "@/lib/axios-setup"
import {AccessDirectory} from "./access-directory"
import {FamilyAccess} from "./family-hub"
import {Button} from "./ui/button"
import {failure} from "./school-services"
import {field,panel,muted,config,Load} from "./portal-controls"

const base="/api/workspace/users"
type Option={id:string,name:string,grade?:string,year?:string}
type Account={
  id:string,name:string,email?:string,role:string,active:boolean,state:string,teacher?:string,number?:string
  placement?:{id:string,room:string,year:string,status:string,start:string}
}
type Directory={
  people:Account[],years:Option[],terms:Option[],rooms:Option[],subjects:Option[]
  assignments:{id:string,teacher:string,room:string,year:string,term?:string,subject:string,lead:boolean}[]
}
type Action=(send:()=>Promise<unknown>,message:string)=>Promise<void>
type Props={id:string,data:Directory,run:Action}
const name=(items:Option[],key:string)=>items.find(i=>i.id===key)?.name.replace(/^Grade-/,"Grade ")??"—"
const values=(e:FormEvent<HTMLFormElement>)=>{
  e.preventDefault()
  return Object.fromEntries(new FormData(e.currentTarget))
}
function Options({items}:{items:Option[]}){
  return items.map(i=><option key={i.id} value={i.id}>{i.name.replace(/^Grade-/,"Grade ")}</option>)
}

function Register({id,data,role,run}:{role:"teacher"|"student"} & Props){
  const learner=role==="student"
  function save(e:FormEvent<HTMLFormElement>){
    const v=values(e)
    return run(()=>api.post(base,{...v,school_id:id,role,send:v.send==="on"},config(id)),
      (learner?"Student":"Teacher")+" registered."+(v.send?" Activation email queued.":""))
  }
  return <form onSubmit={save} className="space-y-4">
    <div className="grid gap-4 sm:grid-cols-2">
      <label>First name<input className={field} name="first_name" required maxLength={80}/></label>
      <label>Last name<input className={field} name="last_name" required maxLength={80}/></label>
      <label>Date of birth<input type="date" className={field} name="date_of_birth" required/></label>
      <label>Gender<select name="gender" className={field} required><option value="">Select gender</option>
        <option value="female">Female</option><option value="male">Male</option><option value="other">Other</option></select></label>
      <label>Nationality<input className={field} name="nationality" maxLength={80} required/></label>
      <label>Personal login email<input className={field} type="email" name="email" required autoComplete="off"/></label>
      {learner&&<>
        <label>Academic year<select name="year_id" required className={field}><option value="">Select year</option><Options items={data.years}/></select></label>
        <label>Class<select name="class_id" required className={field}><option value="">Select class</option><Options items={data.rooms}/></select></label>
      </>}
    </div>
    {learner?<p className={muted}>Tutor generates the admission number for the selected year. Future places activate when the school year begins. Subjects follow the grade.</p>:
      <p className={muted}>Assign classes and subjects after saving this teacher.</p>}
    <label className="flex items-center gap-2"><input type="checkbox" name="send"/>Email a private activation link now</label>
    <p className={muted}>Use a private address belonging to this {role}. Links expire after 24 hours.</p>
    <Button>Save {role}</Button>
  </form>
}

function Teaching({id,data,user,run}:Props & {user:Account}){
  const [year,setYear]=useState("")
  const [room,setRoom]=useState("")
  const grade=data.rooms.find(r=>r.id===room)?.grade
  const assigned=data.assignments.filter(a=>a.teacher===user.teacher)
  function assign(e:FormEvent<HTMLFormElement>){
    const v=values(e)
    return run(()=>api.post("/api/academic/assignments",{academic_year_id:year,teacher_id:user.teacher,
      class_id:room,subject_id:v.subject,term_id:v.term||null,is_class_teacher:v.lead==="on"},config(id)),"Teaching assignment saved.")
  }
  return <section className={panel}>
    <h3 className="text-lg font-semibold">Classes and subjects</h3>
    {!assigned.length&&<p className={muted}>No teaching assignments.</p>}
    {assigned.map(a=><div className="border-t pt-3" key={a.id}><strong>{name(data.rooms,a.room)} · {name(data.subjects,a.subject)}</strong>
      <p className={muted}>{name(data.years,a.year)} · {a.term?name(data.terms,a.term):"Full year"}{a.lead?" · Class teacher":""}</p></div>)}
    {user.active&&<form className="grid gap-4 border-t pt-4 sm:grid-cols-2" onSubmit={assign}>
      <label>Academic year<select className={field} required value={year} onChange={e=>setYear(e.target.value)}>
        <option value="">Select year</option><Options items={data.years}/></select></label>
      <label>Term<select className={field} name="term" key={year}>
        <option value="">Full year</option><Options items={data.terms.filter(t=>t.year===year)}/></select></label>
      <label>Class<select className={field} required value={room} onChange={e=>setRoom(e.target.value)}>
        <option value="">Select class</option><Options items={data.rooms}/></select></label>
      <label>Subject<select key={room} className={field} required name="subject">
        <option value="">Select subject</option><Options items={data.subjects.filter(s=>s.grade===grade)}/></select></label>
      <label className="flex items-center gap-2"><input type="checkbox" name="lead"/>Class teacher</label>
      <Button>Assign class and subject</Button>
    </form>}
  </section>
}

function Manage({user,id,data,run}:Props & {user:Account}){
  const placement=user.placement
  const canInvite=user.active&&["not invited","invited","expired"].includes(user.state)
  const room=placement&&data.rooms.find(i=>i.id===placement.room)
  return <div className="space-y-4">
    <section className={panel}>
      <div><h2 className="text-xl font-semibold">{user.name}</h2>
        <p className={muted}>{user.role.replaceAll("_"," ")} · {user.email||"No local email"} {user.number&&" · "+user.number}</p></div>
      <div className="flex flex-wrap gap-2"><span className="rounded-lg bg-secondary px-3 py-2">{user.active?"Access enabled":"Suspended"}</span>
        <span className="rounded-lg border px-3 py-2 capitalize">{user.state}</span></div>
      </section>
      <TaskViews label="Account management" tasks={[
        { label: "Classes and subjects", icon: "people", available: Boolean(user.teacher), content: <>
          {user.teacher&&<Teaching user={user} id={id} data={data} run={run}/>}
        </> },
        { label: "Class placement", icon: "people", available: Boolean(placement), content: <>
          {placement&&<section className={panel}>
            <h3 className="text-lg font-semibold">{name(data.rooms,placement.room)} · {name(data.years,placement.year)}</h3>
            <p className={muted}>{placement.status} · Starts {placement.start}</p>
            <p>Subjects · {data.subjects.filter(s=>s.grade===room?.grade).map(s=>s.name).join(", ")||"None configured"}</p>
            {placement.status==="active"&&<form className="space-y-3" onSubmit={e=>{
              const v=values(e)
              run(()=>api.post("/api/workspace/register/"+placement.room+"/move",{enrollment:placement.id,destination:v.destination},config(id)),"Class changed.")
            }}><label>New class<select name="destination" required className={field}><option value="">Select class</option>
              <Options items={data.rooms.filter(r=>r.id!==placement.room)}/></select></label><Button>Move student</Button></form>}
          </section>}
        </> },
        { label: "Activation", icon: "document", available: Boolean(canInvite||user.state==="activated"), content: <>
          <section className={panel}>
          {canInvite&&<form className="space-y-3 border-t pt-4" onSubmit={e=>{
            const v=values(e)
            run(()=>api.post(base+"/"+user.id+"/invite",{email:v.email,school_id:id},config(id)),"Activation email queued.")
          }}>
            <label>Personal login email<input name="email" className={field} type="email" defaultValue={user.email??""} readOnly={!!user.email} required/></label>
            <p className={muted}>Confirm this private email belongs to the account holder. A new link replaces the previous one and expires in 24 hours.</p>
            <Button>{user.state==="not invited"?"Send activation link":"Resend activation link"}</Button>
          </form>}
          {user.state==="activated"&&<p className={muted}>For a new password, use Forgot password on the school login page.</p>}
          </section>
        </> },
        { label: "Account access", icon: "settings", content: <>
          <section className={panel}>
          <form className="space-y-3 border-t pt-4" onSubmit={e=>{
              const v=values(e)
              run(()=>api.patch(base+"/"+user.id,{school_id:id,expected_active:user.active,active:!user.active,reason:v.reason},config(id)),user.active?"School access suspended.":"School access restored.")
            }}>
              <label>Reason for access change<input name="reason" className={field} required minLength={3} maxLength={400}/></label>
              <Button variant={user.active?"destructive":"outline"}>{user.active?"Suspend access":"Restore access"}</Button>
            </form>
          </section>
        </> },
      ]}/>
  </div>
}

export function UserManagement({id,school}:{id:string,school:string}){
  const [data,update]=useState<Directory>()
  const [error,fail]=useState("")
  const [message,notify]=useState("")
  const [revision,set]=useState(0)
  const [busy,working]=useState(false)
  const [tab,change]=useState("Directory")
  const [selected,select]=useState("")
  const refresh=()=>set(n=>n+1)
  useEffect(()=>{
    const controller=new AbortController()
    api.get<Directory>(base,{...config(id),signal:controller.signal}).then(({data})=>{
      if(!controller.signal.aborted){update(data);fail("")}
    }).catch(e=>{if(!controller.signal.aborted){update(undefined);fail(failure(e))}})
    return ()=>controller.abort()
  },[id,revision])
  function navigate(next:string,key=""){
    if(tab==="Staff roles"||tab==="Guardian links")refresh()
    notify("");select(key);change(next)
  }
  const run:Action=async(send,message)=>{
    if(busy)return
    working(true);notify("")
    try{
      const res=await send() as {data:{id?:string,number?:string}}
      if(tab.startsWith("Register"))navigate("Directory",res.data.id)
      notify(message+(res.data.number?" Admission number · "+res.data.number:""))
      refresh()
    }catch(e){notify(failure(e))}
    finally{working(false)}
  }
  const people=data?.people??[]
  const user=people.find(u=>u.id===selected)
  return <div className="mx-auto w-full min-w-0 max-w-7xl space-y-5 wrap-anywhere">
    <header className="ithute-cover flex flex-wrap items-center justify-between gap-3 rounded-2xl p-5 text-white sm:p-7">
      <div><p className="text-sm text-ithute-mint">{school}</p><h1 className="text-2xl font-bold sm:text-3xl">User management</h1></div>
      <button className="flex items-center gap-2 rounded-lg border border-white/40 p-2" onClick={refresh}><RefreshCw size={16}/>Refresh</button>
    </header>
    <fieldset disabled={busy} className="min-w-0 space-y-4">
      <nav aria-label="User management" className="flex flex-wrap gap-1 rounded-xl border bg-card p-1.5">
        {["Directory","Register teacher","Register student","Staff roles","Guardian links"].map(t=>
          <Button key={t} variant={tab===t?"default":"ghost"} aria-pressed={tab===t} onClick={()=>navigate(t)}>{t}</Button>)}
      </nav>
      {message&&<p role="status" className="rounded-xl bg-secondary p-4">{message}</p>}
      {tab==="Staff roles"?<AccessDirectory schoolId={id} key={revision}/>:tab==="Guardian links"?<FamilyAccess id={id} key={revision}/>:
      !data?<Load error={error} reload={refresh}/>:tab==="Register teacher"||tab==="Register student"?
        <FormDialog title={tab} onDismiss={()=>navigate("Directory")} busy={busy} feedback={message}><Register key={tab} id={id} role={tab==="Register teacher"?"teacher":"student"} data={data} run={run}/></FormDialog>:
      user?<FormDialog title={user.name} onDismiss={()=>navigate("Directory")} busy={busy} feedback={message}>
        <Manage key={user.id+revision} user={user} id={id} data={data} run={run}/></FormDialog>:
      <section className={panel}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-xl font-semibold">Teachers and students</h2>
          <span className={muted}>{people.filter(u=>u.active).length} enabled · {people.filter(u=>!u.active).length} suspended</span>
        </div>
        <RecordTable name="Users" rows={people} rowKey={u=>u.id} columns={[
          {label:"Name",value:u=>u.name},
          {label:"Role",value:u=>u.role.replaceAll("_"," "),filter:true},
          {label:"Email",value:u=>u.email},
          {label:"Admission no.",value:u=>u.number},
          {label:"Class",value:u=>u.placement?name(data.rooms,u.placement.room):null},
          {label:"Access",filter:true,value:u=>u.active?u.state:"Suspended",render:u=>
            <span className={"inline-block rounded-lg px-2 py-1 text-xs font-medium capitalize "+(u.active?"bg-secondary text-secondary-foreground":"bg-destructive/10 text-destructive")}>
              {u.active?u.state:"Suspended"}
            </span>},
          {label:"Actions",render:u=><Button variant="outline" aria-label={"Manage "+u.name} onClick={()=>navigate("Directory",u.id)}>Manage</Button>},
        ]}/>
      </section>}
    </fieldset>
  </div>
}
