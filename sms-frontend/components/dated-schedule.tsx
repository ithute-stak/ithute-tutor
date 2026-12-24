"use client"

import {useState,useEffect} from "react"
import api from "@/lib/axios-setup"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import {Button} from "./ui/button"
import {Input} from "./ui/input"
import {failure} from "./school-services"

type Day={day:string,holiday:string|null,events:{starts:string,ends:string,kind:string,room:string|null,subject:string,grade:string,classroom:string}[]}

export function DatedSchedule({student}:{student?:string}){
  const {workspace}=useSchoolWorkspace()
  const school=workspace?.school.id
  if(!school)return null
  return <Agenda key={school+student} school={school} student={student}/>
}

function Agenda({school,student}:{school:string,student?:string}){
  const [day,pick]=useState(""),[version,reload]=useState(0)
  const [data,show]=useState<Day>(),[error,fail]=useState("")
  useEffect(()=>{
    const controller=new AbortController()
    api.get<Day>("/api/rooms/daily",{params:{day:day||undefined,student},headers:{"X-School-ID":school},signal:controller.signal})
      .then(r=>{if(!controller.signal.aborted)show(r.data)})
      .catch(e=>{if(!controller.signal.aborted)fail(failure(e))})
    return ()=>controller.abort()
  },[school,student,version,day])
  const change=(date:string)=>{show(undefined);fail("");pick(date);reload(v=>v+1)}
  return <section className="mb-4 min-w-0 space-y-3 rounded-xl border bg-card p-4 text-sm [overflow-wrap:anywhere]">
    <h2 className="text-lg font-semibold">Daily schedule</h2>
    <div className="flex flex-wrap items-end gap-2">
      <label className="min-w-0">School date<Input type="date" value={data?.day??day} onChange={e=>change(e.target.value)}/></label>
      <Button variant="outline" onClick={()=>change("")}>Today</Button>
      <Button variant="outline" onClick={()=>change(day)}>Reload day</Button>
    </div>
    {error?<p role="alert">{error}</p>:!data?<p>Loading schedule…</p>:<>
      {data.holiday&&<p>{data.holiday} · School holiday</p>}
      {!data.events.length&&<p>No activities scheduled.</p>}
      {data.events.map((e,i)=><article key={i} className="border-t pt-3">
        <strong>{e.starts.slice(0,5)} – {e.ends.slice(0,5)} · {e.subject}</strong>
        <p>{[e.kind,e.grade,e.classroom,e.room].filter(Boolean).join(" · ")}</p>
      </article>)}
    </>}
  </section>
}
