"use client"

import {useEffect,useRef,useState} from "react"
import {isAxiosError} from "axios"
import {useAppSelector} from "@/store/hooks"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import {toast} from "sonner"
import api from "@/lib/axios-setup"
import {field,muted} from "./portal-controls"
import {failure} from "./school-services"
import {FormDialog} from "./ui/form-dialog"
import {Button} from "./ui/button"

type Row={id:string,name:string,number:string,status:string|null,on_leave:boolean,revision:number}
type Lesson={period:string,assignment:string,original:string,subject:string,starts:string,ends:string,rows:Row[]}
type Props={school:string,room:string,day:string,assignment?:string}
const path="/api/lesson-register"

export function LessonRegister(props:Props){
  const actor=useAppSelector(state=>state.auth.user?.id)
  const [open,show]=useState(false)
  return <>
    <Button variant="outline" onClick={()=>show(true)}>Lesson attendance</Button>
    {open&&actor&&<Editor key={[actor,props.school,props.room,props.day,props.assignment].join("/")} actor={actor} {...props} dismiss={()=>show(false)}/>}
  </>
}

// Both editors mount under a key containing actor, school and register scope.
export function useRegisterRead<T>(school:string,actor:string,url:string){
  const {verifySchoolSession}=useSchoolWorkspace()
  const [rows,setRows]=useState<T>()
  const [revision,reload]=useState(0)
  const [error,fail]=useState("")
  const [busy,wait]=useState(false)
  const retry=useRef<HTMLButtonElement>(null)
  const feedback=useRef<HTMLParagraphElement>(null)
  useEffect(()=>{
    const controller=new AbortController()
    const headers={"X-School-ID":school,"X-Tutor-Expected-Actor":actor,"Cache-Control":"no-cache"}
    api.get<T>(url,{headers,signal:controller.signal,skipAuthRefresh:true}).then(res=>{
      if(controller.signal.aborted)return
      if(res.headers["x-tutor-user-id"]!==actor){fail("Could not verify the register.");return}
      setRows(res.data)
    }).catch(e=>{
      if(controller.signal.aborted)return
      if(isAxiosError(e)&&[401,403].includes(e.response?.status??0)){
        fail("Register access changed. Verify your school session before retrying.")
        return
      }
      fail(failure(e))
    })
    return ()=>controller.abort()
  },[url,actor,school,revision])

  useEffect(()=>{
    const target=error?retry.current:revision&&rows!==undefined?feedback.current:null
    if(!target||busy)return
    const frame=requestAnimationFrame(()=>{if(target.isConnected&&!document.hidden)target.focus()})
    return ()=>cancelAnimationFrame(frame)
  },[busy,error,revision,rows])

  async function retryRead(){
    if(!(await verifySchoolSession(retry.current??undefined))||document.hidden)return
    fail("");reload(n=>n+1)
  }

  function refresh(){setRows(undefined);fail("");reload(n=>n+1)}
  return {rows,revision,error,busy,wait,retry,feedback,retryRead,refresh,verifySchoolSession}
}

function Editor({actor,school,room,day,assignment,dismiss}:Props&{actor:string,dismiss:()=>void}){
  const query=new URLSearchParams({room,day})
  if(assignment)query.set("assignment",assignment)
  const url=path+"?"+query
  const {rows,revision,error,busy,wait,retry,feedback,retryRead,refresh,verifySchoolSession}=
    useRegisterRead<Lesson[]|null>(school,actor,url)
  const [selection,select]=useState("")
  const [marks,edit]=useState<Record<string,string>>({})
  const [message,notify]=useState("")
  // The order can change while the dialog is open. Never attach edits to
  // a different period just because it now occupies the same position.
  const key=(r:Lesson)=>[r.period,r.original,r.assignment].join("/")
  const item=selection?rows?.find(r=>key(r)===selection):rows?.[0]
  const changes=item?.rows.filter(r=>!r.on_leave&&marks[r.id]&&marks[r.id]!==r.status)??[]

  async function save(source:HTMLButtonElement){
    if(!item||busy||!changes.length||!(await verifySchoolSession(source))||document.hidden||!source.isConnected)return
    wait(true);notify("")
    try{
      await api.post(path,{school_id:school,room,day,assignment:item.assignment,period:item.period,original:item.original,
        marks:Object.fromEntries(changes.map(r=>[r.id,{status:marks[r.id],revision:r.revision}]))},
        {headers:{"X-School-ID":school,"X-Tutor-Expected-Actor":actor},skipAuthRefresh:true})
      toast.success("Lesson attendance saved")
      dismiss()
    }catch(e){
      const status=isAxiosError(e)?e.response?.status:undefined
      if(status===401||status===403){window.location.reload();return}
      if(status&&status!==408&&status!==409&&status<500){notify(failure(e));return}
      // The server may already have committed. Only reload, never resubmit.
      select(key(item));edit({});refresh()
    }finally{wait(false)}
  }
  return <FormDialog title="Lesson attendance" busy={busy} feedback={message} onDismiss={dismiss}>
    <p className={muted}>{day} · Lesson marks are separate from daily attendance.</p>
    {revision>0&&rows!==undefined&&<p ref={feedback} tabIndex={-1} role="status" className="rounded-lg bg-secondary p-3 focus-visible:ring-2">
      Register reloaded. Review the current lesson marks before making changes.
    </p>}
    {error?<div><p role="alert">{error}</p><Button ref={retry} onClick={retryRead}>Check lesson register</Button></div>
      :rows===null?<p>Lesson attendance is disabled for this school.</p>:!rows?<p role="status">Loading lesson register…</p>
      :!item?<p>{selection?"This lesson is no longer available. Reopen the register.":"No scheduled lessons for this selection."}</p>:<>
      <label className="block">Lesson<select className={field} disabled={busy} value={key(item)} onChange={e=>{
        if(changes.length&&!window.confirm("Discard unsaved lesson marks?"))return
        select(e.target.value);edit({});notify("")
      }}>{rows.map(r=><option value={key(r)} key={key(r)}>{r.starts.slice(0,5)} – {r.ends.slice(0,5)} · {r.subject}</option>)}</select></label>
      {!item.rows.length&&<p>No eligible learners.</p>}
      {item.rows.map(r=><div className="flex flex-wrap items-center justify-between gap-2 border-t pt-3" key={r.id}>
        <div className="min-w-0 wrap-anywhere"><strong>{r.name}</strong><p className={muted}>{r.number}</p></div>
        {r.on_leave?<span>Approved leave · Excused</span>:<select disabled={busy} aria-label={"Lesson mark for "+r.name}
          className={field+" max-w-40"} value={marks[r.id]??r.status??""} onChange={e=>edit({...marks,[r.id]:e.target.value})}>
          <option value="" disabled>Unmarked</option>
          {["present","late","absent","excused"].map(x=><option key={x}>{x}</option>)}
        </select>}
      </div>)}
      <Button disabled={!changes.length||busy} onClick={e=>save(e.currentTarget)}>Save lesson marks</Button>
    </>}
  </FormDialog>
}

export function DailyCorrection({name,previous,busy,onCorrect}:{
  name:string,previous:string,busy:boolean,onCorrect:(status:string)=>Promise<void>
}){
  const [status,set]=useState(previous)
  return <div className="flex max-w-full flex-wrap items-center gap-2">
    <label className="text-sm">Daily correction<span className="sr-only"> for {name}</span>
      <select disabled={busy} className={field} value={status} onChange={e=>set(e.target.value)}>
        {["present","late","absent","excused"].map(x=><option key={x}>{x}</option>)}
      </select>
    </label>
    <Button type="button" variant="outline" disabled={busy||status===previous} onClick={()=>onCorrect(status)}>
      Correct<span className="sr-only"> attendance for {name}</span>
    </Button>
  </div>
}
