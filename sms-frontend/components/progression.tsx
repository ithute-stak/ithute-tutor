"use client"

import {useState,useEffect} from "react"
import api from "@/lib/axios-setup"
import {config,field,muted,panel} from "./portal-controls"
import {Button} from "./ui/button"
import {failure} from "./school-services"

const path="/api/academic/progression"
type Run={id:string,year:string,next_year:string}
type Item={id:string,name:string}
type Review={revision:number,status:string,error?:string,request?:Record<string,unknown>,undo_room?:string,outcome?:string}
type Placement={id:string,name:string,room:string,active:boolean,review:Review}
type Option=Item&{revision:number,grade:string}
type Result={rows:Placement[],rooms:Record<string,{grade:string,name:string}>,
  policy:{corrections:boolean,course_transition:boolean,fee_transition:boolean},
  courses:(Option&{programme:string,units:{subject:string,core:boolean}[]})[],subjects:Record<string,string>,drafts:Option[]}

function useRead<T>(school:string,url:string){
  const [data,set]=useState<T>()
  const [error,fail]=useState("")
  const [tick,bump]=useState(0)
  useEffect(()=>{
    const abort=new AbortController()
    api.get<T>(path+url,{...config(school),signal:abort.signal}).then(r=>{
      if(!abort.signal.aborted){set(r.data);fail("")}
    }).catch(e=>{if(!abort.signal.aborted){fail(failure(e));set(undefined)}})
    return ()=>abort.abort()
  },[school,url,tick])
  return {data,error,reload:()=>bump(n=>n+1)}
}

export function Progression({school,runs=[],ceremonies=false}:{school:string,runs?:Run[],ceremonies?:boolean}){
  const [selected,choose]=useState("")
  const id=selected||runs[0]?.id
  if(ceremonies)return <Ceremonies school={school}/>
  if(!id)return <p className={panel}>Complete a new rollover to review linked placements. Earlier runs are available under Completed rollovers.</p>
  return <section className={panel}>
    <h2 className="text-lg font-semibold">Placement review</h2>
    <p className={muted}>Review continuing learners individually. A failed change leaves the existing placement intact. Course and fee plan assignments do not issue invoices.</p>
    <label className="block">Completed rollover<select className={field} value={id} onChange={e=>choose(e.target.value)}>
      {runs.map(r=><option key={r.id} value={r.id}>{r.year} → {r.next_year}</option>)}
    </select></label>
    <Roster key={id} school={school} id={id}/>
  </section>
}

function Roster({school,id}:{school:string,id:string}){
  const {data,error,reload}=useRead<Result>(school,"/runs/"+id)
  const [filter,search]=useState("")
  if(!data)return <p role="status">{error||"Loading placements…"}</p>
  return <>
    <div className="flex flex-wrap items-center gap-3">
      <input className={field+" flex-1 basis-48"} placeholder="Search learners" aria-label="Search learners" value={filter} onChange={e=>search(e.target.value)}/>
      <Button variant="outline" onClick={reload}>Refresh</Button>
    </div>
    <p>{data.rows.length} placements · {data.rows.filter(r=>r.review.status==="failed").length} need review</p>
    {data.rows.filter(r=>r.name.toLowerCase().includes(filter.toLowerCase())).map(r=>
      <Row key={r.id+r.review.revision} school={school} run={id} data={data} row={r} reload={reload}/>)}
  </>
}

function Row({school,run,data,row,reload}:{school:string,run:string,data:Result,row:Placement,reload:()=>void}){
  const [busy,start]=useState(false)
  const [error,fail]=useState("")
  const [selected,choose]=useState("")
  const {review}=row
  const grade=data.rooms[row.room]?.grade
  const course=data.courses.find(c=>c.id===selected)
  async function apply(body:Record<string,unknown>){
    if(busy)return
    start(true)
    try{
      await api.post(path+"/runs/"+run,{...body,placement:row.id,revision:review.revision,school_id:school},config(school))
      reload()
    }catch(e){fail(failure(e));start(false)}
  }
  return <details className="rounded-xl border p-4 text-sm wrap-anywhere" open={review.status==="failed"}>
    <summary className="cursor-pointer font-semibold">{row.name} · {data.rooms[row.room]?.name} · {review.status} {review.outcome}</summary>
    {review.error&&<p role="alert" className="my-3 text-destructive">{review.error}</p>}
    {error&&<p role="alert">{error}</p>}
    {!row.active?<p>This enrolment is closed.</p>:<fieldset disabled={busy} className="grid min-w-0 gap-4 pt-3">
      {review.status==="failed"&&review.request&&<Button className="justify-self-start" variant="outline" onClick={()=>apply(review.request!)}>Retry last change</Button>}
      {data.policy.corrections&&<form className="grid min-w-0 gap-3 border-t pt-3" onSubmit={e=>{
        e.preventDefault()
        const f=new FormData(e.currentTarget), dest=f.get("destination")
        void apply({destination:dest==="undo"?null:dest,undo:dest==="undo",reason:f.get("reason")})
      }}>
        <label>Correct placement<select className={field} required name="destination">
          <option value="">Choose classroom</option>
          {review.undo_room&&<option value="undo">Reverse last correction · {data.rooms[review.undo_room]?.name}</option>}
          {Object.entries(data.rooms).filter(([k])=>k!==row.room).map(([k,v])=><option value={k} key={k}>{v.name}</option>)}
        </select></label>
        <label>Reason<input className={field} required maxLength={400} name="reason"/></label>
        <Button className="justify-self-start" variant="outline">Apply correction</Button>
      </form>}
      {(data.policy.course_transition||data.policy.fee_transition)&&<form className="grid min-w-0 gap-3 border-t pt-3" onSubmit={e=>{
        e.preventDefault()
        const f=new FormData(e.currentTarget), draft=data.drafts.find(d=>d.id===f.get("draft"))
        void apply({course:course?.id,course_revision:course?.revision,electives:f.getAll("elective"),draft:draft?.id,draft_revision:draft?.revision})
      }}>
        {data.policy.course_transition&&<label>Course<select className={field} value={selected} onChange={e=>choose(e.target.value)}>
          <option value="">No course change</option>
          {data.courses.filter(c=>c.grade===grade).map(c=><option value={c.id} key={c.id}>{c.programme} · {c.name}</option>)}
        </select></label>}
        {course?.units.filter(u=>!u.core).map(u=><label key={u.subject}><input type="checkbox" name="elective" value={u.subject}/> {data.subjects[u.subject]}</label>)}
        {data.policy.fee_transition&&<label>Fee plan<select className={field} name="draft">
          <option value="">No plan change</option>
          {data.drafts.filter(d=>d.grade===grade).map(d=><option value={d.id} key={d.id}>{d.name} · revision {d.revision}</option>)}
        </select></label>}
        <Button className="justify-self-start">Assign selections</Button>
      </form>}
      {!data.policy.corrections&&!data.policy.course_transition&&!data.policy.fee_transition&&<p>Enable actions in Register settings.</p>}
    </fieldset>}
  </details>
}

type EventInfo=Item&{year:string,revision:number,day:string,venue:string,capacity:number,guests:number,
  open:boolean,learner_docs:string[],guest_docs:string[],courses:string[]}
type Catalog={events:EventInfo[],years:Item[],courses:(Item&{year:string,programme:string})[]}
type Entry={id:string,identity:{name:string,number:string}|null,booking?:{revision:number,cancel:boolean,guests:string[]}}
const lines=(value:FormDataEntryValue|null)=>String(value??"").split("\n").map(s=>s.trim()).filter(Boolean)

function Ceremonies({school}:{school:string}){
  const {data,error,reload}=useRead<Catalog>(school,"/ceremonies")
  const [id,choose]=useState("")
  const [notice,show]=useState("")
  if(!data)return <p className={panel} role="status">{error?error+" Check Register settings under Leavers and alumni.":"Loading ceremonies…"}</p>
  const event=data.events.find(e=>e.id===id)
  return <section className={panel+" wrap-anywhere"}>
    <h2 className="text-lg font-semibold">Graduation ceremonies</h2>
    <p className={muted}>Each graduate uses one seat plus their guests. Reservations never change graduation outcomes.</p>
    <label className="block">Ceremony<select className={field} value={id} onChange={e=>{choose(e.target.value);show("")}}>
      <option value="">New ceremony</option>
      {data.events.map(e=><option key={e.id} value={e.id}>{e.name} · {e.day}</option>)}
    </select></label>
    <p role="status">{notice}</p>
    <EventForm key={id+(event?.revision??0)} school={school} data={data} event={event} saved={key=>{choose(key);show("Ceremony saved.");reload()}}/>
    {event&&<Reservations key={event.id+event.revision} school={school} event={event}/>}
  </section>
}

function EventForm({school,data,event,saved}:{school:string,data:Catalog,event?:EventInfo,saved:(key:string)=>void}){
  const [year,choose]=useState(event?.year??data.years[0]?.id??"")
  const [error,fail]=useState("")
  const [busy,start]=useState(false)
  return <details open={!event}>
    <summary className="cursor-pointer font-semibold">{event?"Edit event and registration":"Create ceremony"}</summary>
    <form onSubmit={async e=>{
      e.preventDefault()
      const f=new FormData(e.currentTarget)
      start(true)
      try{
        const r=await api.put(path+"/ceremonies",{school_id:school,id:event?.id,revision:event?.revision??0,
          name:f.get("name"),venue:f.get("venue"),day:f.get("day"),year,capacity:Number(f.get("capacity")),
          guests:Number(f.get("guests")),courses:f.getAll("course"),open:f.has("open"),
          learner_docs:lines(f.get("learner_docs")),guest_docs:lines(f.get("guest_docs"))},config(school))
        saved(r.data.id)
      }catch(e){fail(failure(e))}finally{start(false)}
    }}>
      <fieldset disabled={busy} className="mt-4 grid min-w-0 gap-3 text-sm md:grid-cols-2">
        <label>Event name<input className={field} name="name" defaultValue={event?.name} required maxLength={120}/></label>
        <label>Venue<input className={field} name="venue" defaultValue={event?.venue} required maxLength={120}/></label>
        <label>Graduating year<select className={field} value={year} required onChange={e=>choose(e.target.value)}>
          {data.years.map(y=><option key={y.id} value={y.id}>{y.name}</option>)}
        </select></label>
        <label>Event date<input className={field} type="date" name="day" defaultValue={event?.day} required/></label>
        <label>Total seats<input className={field} type="number" min="1" name="capacity" defaultValue={event?.capacity} required/></label>
        <label>Guests per graduate<input className={field} type="number" min="0" name="guests" defaultValue={event?.guests} required/></label>
        <div className="md:col-span-2">
          <strong>Participating programmes</strong>
          <p className={muted}>Leave all courses unselected to include every verified graduate of this year.</p>
          {data.courses.filter(c=>c.year===year).map(c=><label key={c.id} className="block"><input type="checkbox" name="course" value={c.id} defaultChecked={event?.courses.includes(c.id)}/> {c.programme} · {c.name}</label>)}
        </div>
        <label>Graduate documents, one per line<textarea className={field} name="learner_docs" defaultValue={event?.learner_docs.join("\n")}/></label>
        <label>Guest documents, one per line<textarea className={field} name="guest_docs" defaultValue={event?.guest_docs.join("\n")}/></label>
        <label><input type="checkbox" name="open" defaultChecked={event?.open}/> Open registration</label>
        <Button>Save ceremony</Button>
      </fieldset>
      {error&&<p role="alert">{error}</p>}
    </form>
  </details>
}

function Reservations({school,event}:{school:string,event:EventInfo}){
  const url="/ceremonies/"+event.id
  const {data,error,reload}=useRead<{event:EventInfo,entries:Entry[],used:number}>(school,url)
  const [notice,show]=useState("")
  const [busy,start]=useState(false)
  if(!data)return <p role="status">{error||"Checking eligibility…"}</p>
  if(data.event.revision!==event.revision)return <p>Event changed. Reopen this page to review its requirements.</p>
  async function update(r:Entry,f?:FormData){
    start(true)
    try{
      await api.put(path+url,{school_id:school,revision:r.booking?.revision??0,ceremony_revision:event.revision,
        enrollment:r.id,guests:lines(f?.get("guests")??null),documents_checked:f?.has("checked")??false,cancel:!f},config(school))
      show(f?"Reservation saved.":"Reservation cancelled.");reload()
    }catch(e){show(failure(e))}finally{start(false)}
  }
  return <div className="space-y-3 border-t pt-4">
    <h3 className="font-semibold">{event.venue} · {event.open?"Open":"Closed"} · {data.used} of {event.capacity} seats</h3>
    <p>Up to {event.guests} guests per graduate</p>
    {event.learner_docs.length>0&&<p>Graduate documents · {event.learner_docs.join(", ")}</p>}
    {event.guest_docs.length>0&&<p>Guest documents · {event.guest_docs.join(", ")}</p>}
    <p role="status">{notice}</p>
    {!data.entries.length&&<p>No eligible graduates for this selection.</p>}
    {data.entries.map(r=>{
      const booked=r.booking&&!r.booking.cancel
      return <details className="rounded-xl border p-3" key={r.id+(r.booking?.revision??0)}>
        <summary className="cursor-pointer font-semibold">{r.identity?.name??"Eligibility changed"} · {r.identity?.number} · {booked?"Reserved":"Available"}</summary>
        {booked&&<p className="my-2">Guests · {r.booking?.guests.join(", ")||"None"}</p>}
        {event.open&&r.identity&&<form className="my-3 grid gap-3 text-sm" onSubmit={e=>{e.preventDefault();void update(r,new FormData(e.currentTarget))}}>
          {event.guests>0&&<label>Guest names, one per line<textarea className={field} name="guests" defaultValue={booked?r.booking?.guests.join("\n"):""}/></label>}
          {(event.learner_docs.length>0||event.guest_docs.length>0)&&<label><input type="checkbox" name="checked"/> I verified the required documents</label>}
          <Button disabled={busy} className="justify-self-start">{booked?"Update reservation":"Reserve seats"}</Button>
        </form>}
        {booked&&<Button variant="outline" disabled={busy} onClick={()=>{if(window.confirm("Release this graduate’s seats?"))void update(r)}}>Cancel reservation</Button>}
      </details>
    })}
  </div>
}
