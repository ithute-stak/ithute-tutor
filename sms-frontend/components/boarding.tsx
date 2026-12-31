"use client"

import {useEffect,useLayoutEffect,useRef,useState} from "react"
import {useAppSelector} from "@/store/hooks"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import {RoomOccupancy, type OccupancyRow} from "./boarding-occupancy"
import {BedDouble, Wrench} from "lucide-react"
import {isAxiosError} from "axios"
import api from "@/lib/axios-setup"
import {Button} from "./ui/button"
import {focusStatus} from "@/lib/focus-status"
import {config,field,panel,muted} from "./portal-controls"
import {failure} from "./school-services"

type Policy={billing:'estimate'|'manual'|'checkout',due_days:number,allow_bursar_post:boolean,enabled:boolean,revision:number,rent:string,allow_bursar:boolean,allow_wardens:boolean,proration:string}
type Room={id:string,revision:number,campus:string,hostel:string,room:string,warden:string|null,beds:string[],holds:string[],active:boolean,rent:string|null}
type Rent={amount:string,issue:string|null,posted:boolean,invoice?:string,due?:string,paid?:string,balance?:string}
type Stay={room_id:string,rent:Rent|null,id:string,status:string,name:string,hostel:string,room:string,bed:string,arrival:string,departure:string,
  checked_in:string|null,checked_out:string|null,estimate:string|null,currency:string,term:string}
type Data={confirmed_stay?:string|null,occupancy?:OccupancyRow[],finance:boolean,can_bill:boolean,manage:boolean,operate:boolean,policy:Policy,currency:string,today:string,rooms:Room[],wardens:Record<string,string>,
  students:{id:string,name:string,year:string,number:string}[],terms:{id:string,name:string,start:string,end:string,year:string}[],
  summary:{capacity:number,occupied:number,reserved:number,available:number,held:number,conflicts:number},stays:Stay[]}
type Save=(url:string,body:object,method?:"post"|"put",returnTo?:HTMLButtonElement)=>Promise<void>
const transitions={
  reserve:{name:"Reservation",target:"reserved",confirmed:"Bed reserved.",observed:"reserved"},
  check_in:{name:"Check-in",target:"in_house",confirmed:"Checked in.",observed:"checked in"},
  check_out:{name:"Checkout",target:"departed",confirmed:"Checked out.",observed:"checked out"},
  cancel:{name:"Cancellation",target:"cancelled",confirmed:"Reservation cancelled.",observed:"cancelled"}
} as const
type StayAction=keyof typeof transitions
type PendingSave={id?:string,action:StayAction|"update",acknowledged:boolean,estimate?:string}
const path="/api/operations/boarding"
const labels:Record<string,string>={reserved:"Reserved",in_house:"Checked in",departed:"Checked out",cancelled:"Cancelled"}
const grid="mt-4 grid min-w-0 gap-4 text-sm sm:grid-cols-2"
const nextDate=(day:string)=>new Date(Date.parse(day)+86400000).toISOString().slice(0,10)

export function Boarding({school}:{school:string}){
  const {boardingAccess,verifySchoolSession}=useSchoolWorkspace()
  const actor=useAppSelector(state=>state.auth.user?.id)
  const receipt=useRef<string|undefined>(undefined)
  const [data,set]=useState<Data>()
  useLayoutEffect(()=>{
    if(!data)return
    const shown={
      school_id:school,enabled:data.policy.enabled,can_bill:!!data.can_bill,
      assigned_rooms:!data.manage&&data.operate?data.rooms.map(room=>room.id).sort():null
    }
    boardingAccess.current=shown
    return ()=>{if(boardingAccess.current===shown)boardingAccess.current=null}
  },[boardingAccess,data,school])
  // Validate access at the click, including changes since the last foreground check.
  // Never download from a replaced register or resume an export after a failed check.
  async function download(name:string,rows:string[][]){
    const shown=boardingAccess.current
    if(!shown||busy||document.hidden)return
    if(await verifySchoolSession()&&shown===boardingAccess.current&&!document.hidden)exportRows(name,rows)
  }
  const [busy,start]=useState(false)
  const [error,fail]=useState("")
  const [tick,bump]=useState(0)
  const [notice,show]=useState("")
  const [reportedStay,reportStay]=useState<string>()
  const focusAfterRead=useRef<HTMLElement|null>(null)
  const [pending,setPending]=useState<PendingSave>()
  const result=useRef<HTMLHeadingElement>(null)
  const reload=useRef<HTMLButtonElement>(null)
  const feedback=useRef<HTMLParagraphElement>(null)
  const trigger=useRef<Element|null>(null)
  function refresh(){
    start(true)
    bump(n=>n+1)
  }
  useEffect(()=>{
    const controller=new AbortController()
    const reference=receipt.current
    if(!actor){set(undefined);return}
    api.get<Data>(path,{headers:{...config(school).headers,"Cache-Control":"no-cache","X-Tutor-Expected-Actor":actor},
      // Preserve the standard expired-session sign-in flow on reads only.
      // The same actor header is required even if the client renews the session.
      signal:controller.signal,
      params:reference?{reservation_ref:reference}:undefined}).then(r=>{
      if(controller.signal.aborted)return
      const owner=r.headers["x-tutor-user-id"]
      if(owner!==actor){
        set(undefined)
        fail("Could not verify the boarding account. Reload the workspace.")
        start(false)
        return
      }
      receipt.current=undefined
      set(r.data);fail("");start(false)
    }).catch(e=>{if(!controller.signal.aborted){set(undefined);fail(failure(e));start(false)}})
    return ()=>controller.abort()
  },[school,tick,actor])
  // A lost confirmation does not tell us who changed the stay.
  // Only describe the state returned by a fresh school-scoped read.
  const stayId=pending?.action==="reserve"?pending.id??data?.confirmed_stay:pending?.id
  const current=stayId&&!busy&&!error?data?.stays?.find(stay=>stay.id===stayId):undefined
  const transition=pending&&pending.action!=="update"?transitions[pending.action]:undefined
  const outcome=!pending||busy||error||!data?""
    : !transition?"Save unconfirmed. Review the refreshed register before trying again."
    : pending.action==="reserve"
      ? current?.status==="reserved"
        ? (pending.acknowledged?"Bed reserved.":"Reservation confirmed in the register.")+
          (pending.estimate?" Estimated rent "+pending.estimate+".":"")
        : current?"Reservation recorded. Review its current status."
        : pending.acknowledged?"Reservation saved. Review the updated register."
        : "Reservation unconfirmed. Check the register before trying again."
    : current?.status===transition.target
      ? pending.acknowledged?transition.confirmed+" Stay register updated.":"The register shows this stay is "+transition.observed+"."
      : pending.acknowledged?transition.name+" saved. Review the updated register."
      : current?.status==="in_house"?"The register still shows this stay is checked in. Review it before trying again."
      : current?.status==="reserved"?"The register still shows a reservation. Review it before trying again."
      : "Could not verify this stay. Review the updated register."
  useEffect(()=>{
    if(busy){focusAfterRead.current=null;return}
    if(!pending){
      // Wait for the new register and its description to be exposed together.
      // A dialog, another user action or unmount cancels the delayed focus.
      const target=focusAfterRead.current
      focusAfterRead.current=null
      if(target)return focusStatus(target,document.activeElement===document.body)
      return
    }
    if(!data){
      // A read retry must never repeat a write.
      reload.current?.focus()
      return
    }
    // Wait for the refreshed heading without stealing focus from another control.
    const frame=requestAnimationFrame(()=>{
      const target=result.current??feedback.current
      if(document.activeElement===document.body||document.activeElement===reload.current||document.activeElement===trigger.current){
        if(outcome&&current)focusAfterRead.current=target
        else target?.focus()
      }
      if(outcome)show(outcome)
      reportStay(outcome?current?.id:undefined)
      trigger.current=null
      setPending(undefined)
    })
    return ()=>cancelAnimationFrame(frame)
  },[pending,busy,data,outcome,current])
  function changeStay(button:HTMLButtonElement,id:string,action:StayAction){
    // Pointer activation does not always focus a button. Give the session
    // dialog a concrete return target if its access check needs a retry.
    void save("/stays/"+id,{action},"post",button)
  }
  const save:Save=async(url,body,method="put",returnTo)=>{
    if(busy)return
    const action="action" in body?body.action:undefined
    const reserving=url==="/stays"&&method==="post"
    const change:Omit<PendingSave,"acknowledged">|undefined=
      reserving?{action:"reserve"}:action==="check_in"||action==="check_out"||action==="cancel"
        ? {id:url.slice("/stays/".length),action}:undefined
    // A stale open tab must not submit a draft under a new identity, even
    // when the replacement account is an administrator of the same school.
    const shown=boardingAccess.current
    const button=returnTo??document.activeElement
    if(!actor||!shown||!(await verifySchoolSession(returnTo))||shown!==boardingAccess.current||document.hidden)return
    trigger.current=button
    start(true);fail("");show("");reportStay(undefined)
    let reference:string|undefined
    try{
      // The reference identifies the audit entry, not the learner or the bed.
      // A retry reads the register and never replays the mutation.
      if(reserving)reference=crypto.randomUUID()
      const payload=change?{...body,policy_revision:data?.policy.revision,reservation_ref:reference}:body
      const r=await api[method](path+url,{...payload,school_id:school,expected_actor:actor},{
        ...config(school),skipAuthRefresh:true
      })
      if(reserving){
        const saved=typeof r.data?.id==="string"&&!!r.data.id&&!r.data.error
        if(!saved)receipt.current=reference
        setPending({action:"reserve",acknowledged:saved,id:saved?r.data.id:undefined,
          estimate:saved&&r.data.estimate?r.data.currency+" "+r.data.estimate:undefined})
      }else if(change)setPending({...change,acknowledged:r.data?.id===change.id&&!r.data?.error})
      else show(r.data.error||(r.data.invoice?"Rent invoice linked.":"Boarding record saved."))
      refresh()
    }catch(e){
      setPending(change?{...change,acknowledged:false}:{action:"update",acknowledged:false})
      const status=isAxiosError(e)?e.response?.status:undefined
      if(!status||status>=500||[401,403,404,408].includes(status)){
        receipt.current=reference
        if(status===401||status===403||status===404)set(undefined)
        refresh()
        return
      }
      fail(failure(e))
      start(false)
    }
  }
  // Keep one status node across a failed read, its retry and the refreshed
  // register. Replacing it loses updates in desktop screen readers.
  const message=busy&&pending?"Refreshing stay register…"
    : data?error||outcome||notice
    : error&&pending?(transition?.name??"Save")+(pending.acknowledged?" saved. ":" unconfirmed. ")+"Could not refresh the register. "+error
    : error||"Loading boarding…"
  const describedStay=busy||error?undefined:current?.id??reportedStay
  const status=<p role="status" id="boarding-load" aria-live="polite" aria-atomic="true" ref={feedback} tabIndex={-1}
    aria-label={data&&!busy&&message?message:undefined}
    className={!data?"":message?"sticky top-2 z-10 rounded-xl border bg-card p-3 shadow-sm "+(error?"text-destructive":"text-primary"):"sr-only"}>{message}</p>
  if(!data)return <div className={panel}>{status}
    {error&&<Button ref={reload} aria-describedby="boarding-load" variant="outline" disabled={busy} onClick={refresh}>Reload</Button>}</div>
  const {policy:p,summary:s}=data
  return <div className="min-w-0 space-y-4 wrap-anywhere">
    {status}
    <section className={panel}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 text-xl font-semibold"><BedDouble/>Hostels and rent</h2>
        <Button variant="outline" disabled={busy} onClick={()=>{if(reportedStay){reportStay(undefined);show("")}refresh()}}
          aria-describedby={error&&!busy?"boarding-load":undefined}>Refresh</Button>
      </div>
      <p className={muted}>{p.enabled?({estimate:"Estimates only",manual:"Approve rent after checkout",checkout:"Checkout issues rent invoices automatically. Overstays require approval."})[p.billing]:"Boarding is disabled for this school."}</p>
      {data.manage&&<details open={!p.enabled} key={p.revision}>
        <summary className="cursor-pointer font-semibold">Boarding settings</summary>
        <form onSubmit={e=>{
          e.preventDefault()
          const f=new FormData(e.currentTarget)
          void save("/policy",{revision:p.revision,enabled:f.has("enabled"),allow_wardens:f.has("wardens"),
            billing:f.get("billing"),due_days:Number(f.get("days")),allow_bursar_post:f.has("post"),
            allow_bursar:f.has("bursar"),rent:f.get("rent"),proration:f.get("proration")},"put",
            e.currentTarget.querySelector<HTMLButtonElement>("button")??undefined)
        }}><fieldset className={grid} disabled={busy}>
          <label className="sm:col-span-2"><input type="checkbox" name="enabled" defaultChecked={p.enabled}/> Enable boarding for this school</label>
          <label>Default term rent ({data.currency})<input className={field} name="rent" type="number" min="0" step="0.01" defaultValue={p.rent} required/></label>
          <label>Rent calculation<select className={field} name="proration" defaultValue={p.proration}>
            <option value="full_term">Full term</option><option value="per_night">Prorate by nights stayed</option>
          </select></label>
          <label>Rent billing<select name="billing" className={field} defaultValue={p.billing}>
            <option value="estimate">Estimates only</option><option value="manual">Manual approval</option>
            <option value="checkout">Automatic at checkout</option>
          </select></label>
          <label>Days to pay after invoicing<input type="number" className={field} name="days" min="0" max="365" required defaultValue={p.due_days}/></label>
          <label><input type="checkbox" name="post" defaultChecked={p.allow_bursar_post}/> Allow bursars with access to issue rent invoices</label>
          <label><input type="checkbox" name="wardens" defaultChecked={p.allow_wardens}/> Wardens manage stays in assigned rooms</label>
          <label><input type="checkbox" name="bursar" defaultChecked={p.allow_bursar}/> Bursar can view occupancy and rent reports</label>
          <Button id="boarding-save-settings" type="submit">Save settings</Button>
        </fieldset></form>
      </details>}
      {p.enabled&&<>
        <p className="text-sm font-semibold">Occupancy · {data.today}</p>
        <dl className="grid grid-cols-2 gap-2 sm:grid-cols-5">{[["Usable beds",s.capacity],["In house",s.occupied],["Reserved",s.reserved],["Available",s.available],["Maintenance",s.held]].map(([label,n])=>
          <div key={label} className="rounded-xl bg-secondary p-3"><dt className={muted}>{label}</dt><dd className="text-2xl font-semibold">{n}</dd></div>)}</dl>
        {data.rooms.length>0&&<Button variant="outline" disabled={busy} onClick={()=>occupancy(data,download)}>Export bed list with names</Button>}
        {data.occupancy && <RoomOccupancy rows={data.occupancy} today={data.today} download={download}/>}
        {s.conflicts>0&&<p role="alert">{s.conflicts} reserved beds still have an occupant. Check departures before arrival.</p>}
      </>}
    </section>
    {p.enabled&&<>
      {data.finance&&<RentReport data={data} busy={busy} save={save} exportReport={download}/>}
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
          <h4 ref={current?.id===r.id?result:undefined} tabIndex={-1}
            aria-describedby={describedStay===r.id?"boarding-load":undefined}
            className="scroll-mt-32 rounded-sm font-bold focus-visible:ring-2 focus-visible:ring-ring">{r.name} · {labels[r.status]}</h4>
          <p>{r.hostel} · {r.room} · Bed {r.bed} · {r.term}</p>
          <p>{r.checked_in||r.arrival} → {r.checked_out||r.departure}</p>
          <p className={muted}>{r.rent?.posted?"Rent invoiced · "+r.currency+" "+r.rent.amount:r.estimate===null?"Overstay · rent review required":"Estimated rent · "+r.currency+" "+r.estimate}</p>
          {data.operate&&<div className="flex flex-wrap gap-2">
            {r.status==="reserved"&&<>
              <Button id={`stay-${r.id}-check_in`} disabled={busy||data.today<r.arrival||data.today>=r.departure} onClick={e=>changeStay(e.currentTarget,r.id,"check_in")}>Check in</Button>
              <Button id={`stay-${r.id}-cancel`} variant="outline" disabled={busy} onClick={e=>{if(window.confirm("Cancel this reservation for "+r.name+"?"))changeStay(e.currentTarget,r.id,"cancel")}}>Cancel reservation</Button>
            </>}
            {r.status==="in_house"&&<Button id={`stay-${r.id}-check_out`} disabled={busy} onClick={e=>{if(window.confirm("Check out "+r.name+" today and release the bed?"+(p.billing==="checkout"?" Eligible rent will be invoiced automatically.":"")))changeStay(e.currentTarget,r.id,"check_out")}}>Check out</Button>}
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
        holds:f.getAll("hold").filter(b=>beds.includes(String(b))),active:f.has("active")},"put",
        e.currentTarget.querySelector<HTMLButtonElement>("button")??undefined)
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
      <Button id={r?"boarding-room-"+r.id:"boarding-add-room"} type="submit">Save room</Button>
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
        arrival:f.get("arrival"),departure:f.get("departure"),policy_revision:data.policy.revision,currency:data.currency},"post",
        e.currentTarget.querySelector<HTMLButtonElement>("button")??undefined)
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
      <Button id="boarding-reserve" type="submit" disabled={!room||!term}>Reserve bed</Button>
    </fieldset></form>
  </section>
}

function exportRows(name:string,rows:string[][]){
  const quote=(v:string)=>'"'+(/^\s*[=+@-]/.test(v)?"'":"")+v.replaceAll('"','""')+'"'
  const url=URL.createObjectURL(new Blob([rows.map(row=>row.map(quote).join(",")).join("\r\n")],{type:"text/csv;charset=utf-8"}))
  const link=document.createElement("a")
  link.href=url
  link.download=name+".csv"
  link.click()
  setTimeout(()=>URL.revokeObjectURL(url),1000)
}

function occupancy(data:Data,exportReport:typeof exportRows){
  const rows=data.rooms.filter(r=>r.active).flatMap(r=>r.beds.map(b=>{
    const stays=data.stays.filter(s=>s.room_id===r.id&&s.bed===b)
    const current=stays.find(s=>s.status==="in_house")
    const booked=stays.find(s=>s.status==="reserved"&&s.arrival<=data.today&&data.today<s.departure)
    return [data.today,r.campus,r.hostel,r.room,b,r.holds.includes(b)?"Held":current&&booked?"Conflict":current?"Occupied":booked?"Reserved":"Available",current?.name||"",booked?.name||""]
  }))
  exportReport("occupancy-"+data.today,[["Date","Campus","Hostel","Room","Bed","Status","Occupant","Reservation"],...rows])
}

function RentReport({data,busy,save,exportReport}:{data:Data,busy:boolean,save:Save,exportReport:typeof exportRows}){
  const [filter,choose]=useState("All")
  const rows=data.stays.flatMap(s=>{
    const r=s.rent
    if(!r)return []
    const status=r.issue?"Review":r.posted?Number(r.balance)?"Outstanding":"Settled":Number(r.amount)?data.policy.billing==="estimate"?"Estimate":"Pending":"No charge"
    return [{s,r,status}]
  })
  const visible=rows.filter(x=>filter==="All"||filter===x.status)
  const currencies=[...new Set(visible.map(x=>x.s.currency))]
  function download(){
    exportReport("rent-"+data.today,[["Stay","Learner","Term","Hostel","Room","Bed","Arrival","Checkout","Currency","Charge","Status","Invoice","Due","Allocated","Balance","Exception"],
      ...visible.map(({s,r,status})=>[s.id,s.name,s.term,s.hostel,s.room,s.bed,s.checked_in||"",s.checked_out||"",s.currency,r.amount,status,r.invoice||"",r.due||"",r.paid||"",r.balance||"",r.issue||""])])
  }
  return <section className={panel}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="font-semibold">Rent after checkout</h3>
      <Button variant="outline" disabled={busy||!visible.length} onClick={download}>Export rent CSV</Button>
    </div>
    <label>Show stays<select className={field} value={filter} onChange={e=>choose(e.target.value)}>
      {["All","Pending","Review","Outstanding","Settled","Estimate","No charge"].map(x=><option key={x}>{x}</option>)}
    </select></label>
    {currencies.map(code=>{
      const matched=visible.filter(x=>x.s.currency===code&&x.r.posted&&!x.r.issue)
      const sum=(field:"amount"|"paid"|"balance")=>(matched.reduce((n,x)=>n+Math.round(Number(x.r[field])*100),0)/100).toFixed(2)
      return <div key={code} className="rounded-xl bg-secondary p-3 text-sm">
        <strong>{code} · {matched.length} reconciled invoices</strong>
        <p>Billed {sum("amount")} · Allocated {sum("paid")} · Outstanding {sum("balance")}</p>
      </div>
    })}
    {!visible.length&&<p className={muted}>No completed stays in this view.</p>}
    {visible.map(({s,r,status})=>{
      const overstay=!!s.checked_out&&s.checked_out>s.departure
      return <article key={s.id} className="space-y-1 border-t pt-3 text-sm">
        <strong>{s.name} · {s.currency} {r.amount} · {status}</strong>
        <p>{s.hostel} · {s.room} · {s.bed} · {s.checked_in} → {s.checked_out}</p>
        {r.invoice&&<p>{r.invoice} · Due {r.due} · Allocated {r.paid} · Balance {r.balance}</p>}
        {r.issue&&<p className="text-destructive">{r.issue}</p>}
        {data.can_bill&&!r.posted&&Number(r.amount)>0&&<Button disabled={busy} onClick={e=>{
          if(window.confirm((overstay?"Approve overstay past "+s.departure+" and issue":"Issue")+" an invoice for "+s.name+" of "+s.currency+" "+r.amount+" due in "+data.policy.due_days+" days?"))
            void save("/stays/"+s.id+"/invoice",{revision:data.policy.revision,amount:r.amount,currency:s.currency,approve_overstay:overstay},"post",e.currentTarget)
        }}>{overstay?"Approve overstay":r.issue?"Retry invoice":"Issue invoice"}</Button>}
      </article>
    })}
  </section>
}
