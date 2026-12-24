"use client"

import {useState} from "react"
import {toast} from "sonner"
import api from "@/lib/axios-setup"
import {field,muted,config,useList,Load} from "./portal-controls"
import {failure} from "./school-services"
import {FormDialog} from "./ui/form-dialog"
import {Button} from "./ui/button"

type Row={id:string,name:string,number:string,status:string|null,on_leave:boolean,revision:number}
type Lesson={period:string,assignment:string,original:string,subject:string,starts:string,ends:string,rows:Row[]}
type Props={school:string,room:string,day:string,assignment?:string}
const path="/api/lesson-register"

export function LessonRegister(props:Props){
  const [open,show]=useState(false)
  return <>
    <Button variant="outline" onClick={()=>show(true)}>Lesson attendance</Button>
    {open&&<Editor {...props} dismiss={()=>show(false)}/>}
  </>
}

function Editor({school,room,day,assignment,dismiss}:Props&{dismiss:()=>void}){
  const query=new URLSearchParams({room,day})
  if(assignment)query.set("assignment",assignment)
  const {rows,error,reload}=useList<Lesson>(school,path+"?"+query)
  const [index,choose]=useState(0)
  const [marks,edit]=useState<Record<string,string>>({})
  const [message,notify]=useState("")
  const [busy,wait]=useState(false)
  const item=rows?.[index]
  const changes=item?.rows.filter(r=>!r.on_leave&&marks[r.id]&&marks[r.id]!==r.status)??[]
  async function save(){
    if(!item||busy)return
    wait(true)
    try{
      await api.post(path,{school_id:school,room,day,assignment:item.assignment,period:item.period,original:item.original,
        marks:Object.fromEntries(changes.map(r=>[r.id,{status:marks[r.id],revision:r.revision}]))},config(school))
      toast.success("Lesson attendance saved")
      dismiss()
    }catch(e){notify(failure(e))}
    finally{wait(false)}
  }
  return <FormDialog title="Lesson attendance" busy={busy} feedback={message} onDismiss={dismiss}>
    <p className={muted}>{day} · Lesson marks are separate from daily attendance.</p>
    {rows===null?<p>Lesson attendance is disabled for this school.</p>:!rows?<Load error={error} reload={reload}/>:!item?<p>No scheduled lessons for this selection.</p>:<>
      <label className="block">Lesson<select className={field} value={index} onChange={e=>{
        if(changes.length&&!window.confirm("Discard unsaved lesson marks?"))return
        choose(Number(e.target.value));edit({});notify("")
      }}>{rows.map((r,i)=><option value={i} key={r.period+r.original}>{r.starts.slice(0,5)} – {r.ends.slice(0,5)} · {r.subject}</option>)}</select></label>
      {!item.rows.length&&<p>No eligible learners.</p>}
      {item.rows.map(r=><div className="flex flex-wrap items-center justify-between gap-2 border-t pt-3" key={r.id}>
        <div className="min-w-0 wrap-anywhere"><strong>{r.name}</strong><p className={muted}>{r.number}</p></div>
        {r.on_leave?<span>Approved leave · Excused</span>:<select aria-label={"Lesson mark for "+r.name}
          className={field+" max-w-40"} value={marks[r.id]??r.status??""} onChange={e=>edit({...marks,[r.id]:e.target.value})}>
          <option value="" disabled>Unmarked</option>
          {["present","late","absent","excused"].map(x=><option key={x}>{x}</option>)}
        </select>}
      </div>)}
      <Button disabled={!changes.length||busy} onClick={save}>Save lesson marks</Button>
    </>}
  </FormDialog>
}

export function DailyCorrection({school,room,day,student,previous,refresh}:Props&{
  student:string,previous:string,refresh:()=>void
}){
  const [status,set]=useState(previous)
  const [busy,wait]=useState(false)
  async function correct(){
    wait(true)
    try{
      await api.post("/api/workspace/register/"+room+"/correct",{school_id:school,student,day,previous,status},config(school))
      toast.success("Daily attendance corrected")
      refresh()
    }catch(e){toast.error(failure(e))}
    finally{wait(false)}
  }
  return <div className="flex max-w-full flex-wrap items-center gap-2">
    <label className="text-sm">Daily correction<select disabled={busy} className={field} value={status} onChange={e=>set(e.target.value)}>
      {["present","late","absent","excused"].map(x=><option key={x}>{x}</option>)}
    </select></label>
    <Button type="button" variant="outline" disabled={busy||status===previous} onClick={correct}>Correct</Button>
  </div>
}
