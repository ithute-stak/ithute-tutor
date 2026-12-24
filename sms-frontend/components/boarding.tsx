"use client"

import {useEffect,useState} from "react"
import {BedDouble, Wrench} from "lucide-react"
import api from "@/lib/axios-setup"
import {Button} from "./ui/button"
import {config,field,panel,muted} from "./portal-controls"
import {failure} from "./school-services"

type Policy={enabled:boolean,revision:number,rent:string,allow_bursar:boolean,allow_wardens:boolean,proration:string}
type Room={id:string,revision:number,campus:string,hostel:string,room:string,warden:string|null,beds:string[],holds:string[],active:boolean,rent:string|null}
type Stay={id:string,status:string,name:string,hostel:string,room:string,bed:string,arrival:string,departure:string,
  checked_in:string|null,checked_out:string|null,estimate:string|null,currency:string,term:string}
type Data={manage:boolean,operate:boolean,policy:Policy,currency:string,today:string,rooms:Room[],wardens:Record<string,string>,
  students:{id:string,name:string,year:string,number:string}[],terms:{id:string,name:string,start:string,end:string,year:string}[],
  summary:{capacity:number,occupied:number,reserved:number,available:number,held:number,conflicts:number},stays:Stay[]}
type Save=(url:string,body:object,method?:"post"|"put")=>Promise<void>
const path="/api/operations/boarding"
const labels:Record<string,string>={reserved:"Reserved",in_house:"Checked in",departed:"Checked out",cancelled:"Cancelled"}
const grid="mt-4 grid min-w-0 gap-4 text-sm sm:grid-cols-2"
const nextDate=(day:string)=>new Date(Date.parse(day)+86400000).toISOString().slice(0,10)

export function Boarding({school}:{school:string}){
  const [data,set]=useState<Data>()
  const [busy,start]=useState(false)
  const [error,fail]=useState("")
  const [tick,bump]=useState(0)
  const [notice,show]=useState("")
  useEffect(()=>{
    const controller=new AbortController()
    api.get<Data>(path,{...config(school),signal:controller.signal}).then(r=>{
      if(!controller.signal.aborted){set(r.data);fail("")}
    }).catch(e=>{if(!controller.signal.aborted){set(undefined);fail(failure(e))}})
    return ()=>controller.abort()
  },[school,tick])
  const save:Save=async(url,body,method="put")=>{
    if(busy)return
    start(true);fail("");show("")
    try{
      const r=await api[method](path+url,{...body,school_id:school},config(school))
      show(r.data.estimate?"Bed reserved · estimated rent "+r.data.currency+" "+r.data.estimate:"Boarding record saved.")
      bump(n=>n+1)
    }catch(e){fail(failure(e))}finally{start(false)}
  }
  if(!data)return <div className={panel}><p role="status">{error||"Loading boarding…"}</p>
    {error&&<Button variant="outline" onClick={()=>bump(n=>n+1)}>Reload</Button>}</div>
  const {policy:p,summary:s}=data
  return <div className="min-w-0 space-y-4 wrap-anywhere">
    <section className={panel}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 text-xl font-semibold"><BedDouble/>Hostels and rent</h2>
        <Button variant="outline" disabled={busy} onClick={()=>bump(n=>n+1)}>Refresh</Button>
      </div>
      <p className={muted}>{p.enabled?"Rent is an estimate. Reservations do not issue invoices.":"Boarding is disabled for this school."}</p>
      {data.manage&&<details open={!p.enabled} key={p.revision}>
        <summary className="cursor-pointer font-semibold">Boarding settings</summary>
        <form onSubmit={e=>{
          e.preventDefault()
          const f=new FormData(e.currentTarget)
          void save("/policy",{revision:p.revision,enabled:f.has("enabled"),allow_wardens:f.has("wardens"),
            allow_bursar:f.has("bursar"),rent:f.get("rent"),proration:f.get("proration")})
        }}><fieldset className={grid} disabled={busy}>
          <label className="sm:col-span-2"><input type="checkbox" name="enabled" defaultChecked={p.enabled}/> Enable boarding for this school</label>
          <label>Default term rent ({data.currency})<input className={field} name="rent" type="number" min="0" step="0.01" defaultValue={p.rent} required/></label>
          <label>Rent calculation<select className={field} name="proration" defaultValue={p.proration}>
            <option value="full_term">Full term</option><option value="per_night">Prorate by nights stayed</option>
          </select></label>
          <label><input type="checkbox" name="wardens" defaultChecked={p.allow_wardens}/> Wardens manage stays in assigned rooms</label>
          <label><input type="checkbox" name="bursar" defaultChecked={p.allow_bursar}/> Bursar can view occupancy and estimates</label>
          <Button>Save settings</Button>
        </fieldset></form>
      </details>}
      {p.enabled&&<>
        <p className="text-sm font-semibold">Occupancy · {data.today}</p>
        <dl className="grid grid-cols-2 gap-2 sm:grid-cols-5">{[["Usable beds",s.capacity],["In house",s.occupied],["Reserved",s.reserved],["Available",s.available],["Maintenance",s.held]].map(([label,n])=>
          <div key={label} className="rounded-xl bg-secondary p-3"><dt className={muted}>{label}</dt><dd className="text-2xl font-semibold">{n}</dd></div>)}</dl>
        {s.conflicts>0&&<p role="alert">{s.conflicts} reserved beds still have an occupant. Check departures before arrival.</p>}
      </>}
    </section>
    {(error||notice)&&<p role="status" className={"sticky top-2 z-10 rounded-xl border bg-card p-3 shadow-sm "+(error?"text-destructive":"text-primary")}>{error||notice}</p>}
    {p.enabled&&<>
      <section className={panel}>
        <h3 className="font-semibold">Rooms and beds</h3>
        {data.manage&&<RoomEditor key={"new"+data.rooms.length} data={data} save={save} busy={busy}/>}
        {!data.rooms.length&&<p className={muted}>No rooms available to this account.</p>}
        {data.rooms.map(r=><article key={r.id+r.revision} className="space-y-2 border-t pt-3">
          <strong>{[r.campus,r.hostel,r.room].filter(Boolean).join(" · ")}{!r.active&&" · Inactive"}</strong>
          <p className={muted}>{r.beds.length} beds · {data.currency} {r.rent??p.rent} per term {r.warden&&data.wardens[r.warden]?" · "+data.wardens[r.warden]:""}</p>
          <div className="flex flex-wrap gap-2">{r.beds.map(b=><span key={b} className="flex items-center gap-1 rounded-lg border px-3 py-1 text-sm">
            {r.holds.includes(b)?<><Wrench size={14}/>Held · </>:null}{b}</span>)}</div>
          {data.manage&&<RoomEditor data={data} save={save} room={r} busy={busy}/>}
        </article>)}
      </section>
      {data.operate&&data.rooms.some(r=>r.active)&&<Reserve key={data.stays.length} data={data} save={save} busy={busy}/>}
      <section className={panel}>
        <h3 className="font-semibold">Stay register</h3>
        {!data.stays.length&&<p className={muted}>No reservations yet.</p>}
        {data.stays.map(r=><article key={r.id} className="space-y-2 border-t pt-4 text-sm">
          <strong>{r.name} · {labels[r.status]}</strong>
          <p>{r.hostel} · {r.room} · Bed {r.bed} · {r.term}</p>
          <p>{r.checked_in||r.arrival} → {r.checked_out||r.departure}</p>
          <p className={muted}>{r.estimate===null?"Overstay · rent review required":"Estimated rent · "+r.currency+" "+r.estimate}</p>
          {data.operate&&<div className="flex flex-wrap gap-2">
            {r.status==="reserved"&&<>
              <Button disabled={busy||data.today<r.arrival||data.today>=r.departure} onClick={()=>save("/stays/"+r.id,{action:"check_in"},"post")}>Check in</Button>
              <Button variant="outline" disabled={busy} onClick={()=>{if(window.confirm("Cancel this reservation for "+r.name+"?"))void save("/stays/"+r.id,{action:"cancel"},"post")}}>Cancel reservation</Button>
            </>}
            {r.status==="in_house"&&<Button disabled={busy} onClick={()=>{if(window.confirm("Check out "+r.name+" today and release the bed?"))void save("/stays/"+r.id,{action:"check_out"},"post")}}>Check out</Button>}
          </div>}
        </article>)}
      </section>
    </>}
  </div>
}

function RoomEditor({data,room:r,save,busy}:{data:Data,room?:Room,save:Save,busy:boolean}){
  return <details><summary className="cursor-pointer text-sm font-semibold text-primary">{r?"Edit room and maintenance":"Add room"}</summary>
    <form onSubmit={e=>{
      e.preventDefault()
      const f=new FormData(e.currentTarget)
      const beds=String(f.get("beds")).split("\n").map(v=>v.trim()).filter(Boolean)
      void save("/rooms",{id:r?.id,revision:r?.revision??0,campus:f.get("campus"),hostel:f.get("hostel"),
        room:f.get("room"),warden:f.get("warden")||null,rent:f.get("rent")||null,beds,
        holds:f.getAll("hold").filter(b=>beds.includes(String(b))),active:f.has("active")})
    }}><fieldset className={grid} disabled={busy}>
      <label>Campus<input name="campus" className={field} defaultValue={r?.campus} maxLength={120}/></label>
      <label>Hostel<input name="hostel" className={field} required maxLength={120} defaultValue={r?.hostel}/></label>
      <label>Room name or number<input name="room" className={field} required maxLength={120} defaultValue={r?.room}/></label>
      <label>Warden<select className={field} name="warden" defaultValue={r?.warden??""}>
        <option value="">Unassigned</option>{Object.entries(data.wardens).map(([id,name])=><option key={id} value={id}>{name}</option>)}
      </select></label>
      <label>Bed labels, one per line<textarea name="beds" className={field} required defaultValue={r?.beds.join("\n")}/></label>
      <label>Room term rent per bed ({data.currency})<input type="number" name="rent" min="0" step="0.01" className={field} defaultValue={r?.rent??""} placeholder={"School default · "+data.policy.rent}/></label>
      {r&&<div className="sm:col-span-2"><p>Hold beds for maintenance</p><div className="flex flex-wrap gap-4">{r.beds.map(b=>
        <label key={b}><input type="checkbox" name="hold" value={b} defaultChecked={r.holds.includes(b)}/> {b}</label>)}</div></div>}
      <label><input type="checkbox" name="active" defaultChecked={r?.active??true}/> Active room</label>
      <Button>Save room</Button>
    </fieldset></form>
  </details>
}

function Reserve({data,save,busy}:{data:Data,save:Save,busy:boolean}){
  const [roomId,setRoom]=useState("")
  const [termId,setTerm]=useState("")
  const room=data.rooms.find(r=>r.id===roomId&&r.active)
  const term=data.terms.find(t=>t.id===termId)
  const start=term&&term.start>data.today?term.start:data.today
  const end=term?nextDate(term.end):undefined
  return <section className={panel}><h3 className="font-semibold">Reserve a bed</h3>
    <p className={muted}>Choose the first night and the date the bed will be vacated. A bed can be used again on the departure date.</p>
    <form onSubmit={e=>{
      e.preventDefault()
      if(!room||!term)return
      const f=new FormData(e.currentTarget)
      void save("/stays",{room:room.id,room_revision:room.revision,bed:f.get("bed"),term:term.id,student:f.get("student"),
        arrival:f.get("arrival"),departure:f.get("departure"),policy_revision:data.policy.revision,currency:data.currency},"post")
    }}><fieldset className={grid} disabled={busy}>
      <label>Term<select required className={field} value={termId} onChange={e=>setTerm(e.target.value)}>
        <option value="">Choose term</option>{data.terms.map(t=><option value={t.id} key={t.id}>{t.name} · {t.start} – {t.end}</option>)}
      </select></label>
      <label>Learner<select key={termId} className={field} required name="student"><option value="">Choose learner</option>
        {data.students.filter(s=>s.year===term?.year).map(s=><option value={s.id} key={s.id}>{s.name} · {s.number}</option>)}</select></label>
      <label>Room<select required className={field} value={roomId} onChange={e=>setRoom(e.target.value)}><option value="">Choose room</option>
        {data.rooms.filter(r=>r.active).map(r=><option value={r.id} key={r.id}>{[r.campus,r.hostel,r.room].filter(Boolean).join(" · ")}</option>)}</select></label>
      <label>Bed<select key={roomId} required name="bed" className={field}><option value="">Choose bed</option>
        {room?.beds.filter(b=>!room.holds.includes(b)).map(b=><option key={b}>{b}</option>)}</select></label>
      <label>Arrival<input key={start} type="date" required min={start} max={term?.end} defaultValue={start} name="arrival" className={field}/></label>
      <label>Departure<input key={end} type="date" required min={nextDate(start)} max={end} defaultValue={end} name="departure" className={field}/></label>
      <Button disabled={!room||!term}>Reserve bed</Button>
    </fieldset></form>
  </section>
}
