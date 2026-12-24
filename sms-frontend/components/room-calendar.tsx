"use client"

import {useEffect, useState, type FormEvent} from "react"
import api from "@/lib/axios-setup"
import {failure} from "./school-services"
import {Button} from "./ui/button"
import {Input} from "./ui/input"
import {FormDialog} from "./ui/form-dialog"

type Room={id:string,name:string,capacity:number|null,revision:number,facilities:string[]}
type Period={room:string|null,starts:string,ends:string,assignment:string|null}
type Booking=Period & {name:string,id:string,purpose:string,revision:number,size:number}
type Calendar={day:string,holiday:string|null,rooms:Room[],unconfirmed:string[],lessons:Period[],bookings:Booking[]}
type Dialog={kind:"room",room?:Room,name?:string}|{kind:"booking",item?:Booking}|{kind:"cancel",item:Booking}
const card="space-y-3 rounded-xl border bg-card p-4 text-sm min-w-0 [overflow-wrap:anywhere]"
const field="block w-full min-w-0 rounded-lg border bg-background px-2 py-3"
const root="/api/rooms"

export function RoomCalendar({school,assignments,label}:{school:string,assignments:{id:string}[],label:(id:string)=>string}){
  const [day,select]=useState(""),[data,load]=useState<Calendar>(),[version,refresh]=useState(0)
  const [error,fail]=useState(""),[dialog,open]=useState<Dialog>(),[busy,wait]=useState(false)
  useEffect(()=>{
    const ctl=new AbortController()
    api.get<Calendar>(root,{headers:{"X-School-ID":school},params:{day:day||undefined},signal:ctl.signal})
      .then(r=>{if(!ctl.signal.aborted)load(r.data)})
      .catch(e=>{if(!ctl.signal.aborted)fail(failure(e))})
    return ()=>ctl.abort()
  },[school,day,version])
  function change(date:string){
    load(undefined);select(date);fail("");refresh(v=>v+1)
  }
  if(!data)return <div role="status">{error||"Loading school calendar…"}{error&&<Button onClick={()=>change(day)}>Retry</Button>}</div>
  const room=dialog?.kind==="room"?dialog.room:undefined
  const item=dialog&&dialog.kind!=="room"?dialog.item:undefined
  const save=async(e:FormEvent<HTMLFormElement>)=>{
    e.preventDefault()
    if(!dialog||busy)return
    const values=Object.fromEntries(new FormData(e.currentTarget))
    const payload=dialog.kind==="room"?{...values,capacity:values.capacity||null,
      facilities:String(values.facilities).split(",").map(x=>x.trim()).filter(Boolean)}:
      dialog.kind==="booking"?{...values,assignment:values.assignment||null}:{}
    wait(true);fail("")
    try{
      await api.request({url:root+"/"+dialog.kind,method:dialog.kind==="cancel"?"post":"put",
        headers:{"X-School-ID":school},data:{...payload,school_id:school,id:room?.id??item?.id,revision:room?.revision??item?.revision??0}})
      open(undefined);change(String(values.day||day))
    }catch(e){fail(failure(e))}finally{wait(false)}
  }
  const events=[...data.lessons,...data.bookings].sort((a,b)=>a.starts.localeCompare(b.starts))
  return <section className={card}>
    <div className="flex flex-wrap items-end gap-3">
      <label className="min-w-0">School date<Input type="date" value={data.day} onChange={e=>change(e.target.value)}/></label>
      <Button onClick={()=>open({kind:"room"})}>Add room</Button>
      <Button variant="outline" disabled={!data.rooms.length||!!data.holiday} onClick={()=>open({kind:"booking"})}>Book room</Button>
    </div>
    {data.holiday&&<p role="status">{data.holiday} · Holiday. Review any existing bookings.</p>}
    {!data.rooms.length&&<p>Add a room or confirm a timetable name before booking.</p>}
    {data.unconfirmed.length>0&&<details><summary className="cursor-pointer py-2">Unconfirmed room names ({data.unconfirmed.length})</summary>
      <div className="flex flex-wrap gap-2">{data.unconfirmed.map(name=><Button key={name} className="h-auto whitespace-normal" variant="outline"
        onClick={()=>open({kind:"room",name})}>Confirm {name}</Button>)}</div></details>}
    <details><summary className="cursor-pointer py-2">Room directory ({data.rooms.length})</summary>
      {data.rooms.map(r=><div key={r.id} className="flex flex-wrap items-center justify-between gap-2 border-t py-3">
        <p>{r.name} · {r.capacity? r.capacity+" seats":"No seat limit"} · {r.facilities.join(", ")}</p>
        <Button variant="outline" onClick={()=>open({kind:"room",room:r})}>Edit room</Button>
      </div>)}
    </details>
    <h2 className="font-semibold">Daily schedule</h2>
    {!events.length&&<p>No periods or reservations on this date.</p>}
    {events.map((x,i)=>{
      const b="purpose" in x?x as Booking:null
      return <article key={b?.id??i} className="flex flex-wrap items-center justify-between gap-3 border-t py-3">
        <div><strong>{x.starts.slice(0,5)} – {x.ends.slice(0,5)} · {b?.name??x.room??"Room unassigned"}</strong>
          <p>{b?b.purpose+" · "+b.size+" attending":"Weekly period"}</p>{x.assignment&&<p>{label(x.assignment)}</p>}</div>
        {b&&<div className="flex flex-wrap gap-2"><Button variant="outline" onClick={()=>open({kind:"booking",item:b})}>Reschedule</Button>
          <Button variant="ghost" onClick={()=>open({kind:"cancel",item:b})}>Cancel booking</Button></div>}
      </article>
    })}
    {dialog&&<FormDialog title={dialog.kind==="room"?room?"Edit room":"Add room":dialog.kind==="cancel"?"Cancel booking":item?"Reschedule":"Book room"}
      onDismiss={()=>{open(undefined);fail("")}} busy={busy} feedback={error}>
      <form onSubmit={save} className="grid min-w-0 gap-4">
        {dialog.kind==="room"?<>
          <label>Room name<Input name="name" required maxLength={120} readOnly={!!room||!!dialog.name} defaultValue={room?.name??dialog.name}/></label>
          <p>Use the same unique name on weekly periods. Names stay fixed once confirmed.</p>
          <label>Capacity (optional)<Input name="capacity" type="number" min={1} defaultValue={room?.capacity??""}/></label>
          <label>Facilities, separated by commas<Input name="facilities" defaultValue={room?.facilities.join(", ")}/></label>
        </>:dialog.kind==="booking"?<>
          <label>Room<select className={field} name="room" required defaultValue={item?.room??""}>
            <option value="">Select room</option>{data.rooms.map(r=><option key={r.id} value={r.id}>{r.name} {r.capacity?"· "+r.capacity+" seats":""}</option>)}</select></label>
          <label>Purpose<Input name="purpose" required maxLength={150} defaultValue={item?.purpose}/></label>
          <label>People attending<Input name="size" type="number" required min={1} defaultValue={item?.size}/></label>
          <label>Teaching assignment<select className={field} name="assignment" defaultValue={item?.assignment??""}>
            <option value="">Room only</option>{assignments.map(a=><option key={a.id} value={a.id}>{label(a.id)}</option>)}</select></label>
          <label>Booking date<Input type="date" required name="day" defaultValue={data.day}/></label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label>Start time<Input type="time" required name="starts" defaultValue={item?.starts}/></label>
            <label>End time<Input type="time" required name="ends" defaultValue={item?.ends}/></label>
          </div>
        </>:<p>Cancel {item?.purpose} in {item?.name} on {data.day} at {item?.starts.slice(0,5)}?</p>}
        <Button>{dialog.kind==="cancel"?"Confirm cancellation":dialog.kind==="room"?"Save room":"Save booking"}</Button>
      </form>
    </FormDialog>}
  </section>
}
