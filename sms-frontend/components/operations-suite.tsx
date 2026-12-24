"use client"

import {useState, type FormEvent} from "react"
import {toast} from "sonner"
import {BookMarked, Bus, ClipboardList, ScanLine, ShoppingCart, Wrench, ChartColumn} from "lucide-react"
import api from "@/lib/axios-setup"
import {config, field, panel} from "./portal-controls"
import {Button} from "./ui/button"
import type {Desk, Save} from "./operations-controls"

type Option={id:string;name:string}
type EventRow={item:string;version:number}
type Register=EventRow & {route:string;day:string;trip:string;marks:Record<string,string>}
type Order=EventRow & {order:string;code:string;supplier:string;units:number;amount:string;currency:string;status:string;approve:boolean}
type Schedule=EventRow & {active:boolean;work:string;days:number;due:string;last?:string;notes?:string}
type Value=EventRow & {retired?:boolean;cost:string;residual:string;currency:string;acquired:string;months:number;carrying:string;depreciation:string}
export type Suite={
  today:string;reports:boolean;labels:string;learners?:Option[];hold_days?:number|null
  books?:{id:string;title:string;available:number;total:number;isbn:string|null}[]
  holds?:(EventRow & {book:string;learner:string;until:string})[]
  roster?:Record<string,string[]>; trips?:string[];registers?:Register[]
  orders?:Order[];vendors?:Option[];currency?:string;purchasing?:boolean
  preventive?:boolean;custody?:boolean;depreciation?:boolean
  schedules?:Record<string,Schedule>;holders?:Record<string,EventRow & {holder:string|null;day:string;notes:string}>
  valuations?:Record<string,Value>
}
const icons={Overview:ClipboardList,Labels:ScanLine,Reservations:BookMarked,Attendance:Bus,Purchasing:ShoppingCart,Equipment:Wrench,Reports:ChartColumn}
export type Section=keyof typeof icons
type Props={data:Desk;save:Save}
export type Selection={asset?:string;day?:string;route?:string;trip?:string}
type Pickers={selection:Selection;choose:(next:Selection)=>void}
const grid="grid min-w-0 gap-4 md:grid-cols-2"
const sub="text-sm text-muted-foreground"
const line="flex flex-wrap items-center justify-between gap-3 border-t pt-3"
const who=(s:Suite,id:string)=>s.learners?.find(l=>l.id===id)?.name??id
const title=(s:Suite,id:string)=>s.books?.find(b=>b.id===id)?.title??id
const route=(d:Desk,id:string)=>d.routes?.find(r=>r.id===id)?.name??id
const assets=(d:Desk)=>d.assets?.map(a=>({id:a.id,name:a.code+" · "+a.name}))??[]
function options(rows:Option[]=[]){
  return rows.map(r=><option key={r.id} value={r.id}>{r.name}</option>)
}
function submit(fn:(f:FormData)=>void){
  return (e:FormEvent<HTMLFormElement>)=>{e.preventDefault();fn(new FormData(e.currentTarget))}
}
function download(blob:Blob,name:string){
  const link=document.createElement("a")
  link.href=URL.createObjectURL(blob)
  link.download=name
  link.click()
  setTimeout(()=>URL.revokeObjectURL(link.href),30000)
}

function Labels({data}:{data:Desk}){
  const [search,setSearch]=useState("")
  const s=data.suite
  const entries=[...(s.books??[]).map(b=>({kind:"book",id:b.id,name:b.title,code:b.isbn,detail:b.available+" available"})),
    ...(data.assets??[]).map(a=>({kind:"asset",id:a.id,name:a.name,code:a.code,detail:a.quantity+" · "+(a.location||"No location")}))]
  const rows=entries.map(r=>({...r,value:r.kind[0].toUpperCase()+r.id.replaceAll("-","")}))
  const q=search.trim().toLowerCase()
  const matches=rows.filter(r=>[r.value,r.name,r.code].join(" ").toLowerCase().includes(q))
  async function print(r:typeof rows[number]){
    try{
      const res=await api.get("/api/operations/suite/labels/"+r.kind+"/"+r.id,{...config(data.school_id),responseType:"blob"})
      download(res.data,r.value+".pdf")
    }catch{toast.error("Could not load this label. Refresh the desk.")}
  }
  async function scan(file:File){
    type Detector=new()=>{detect:(image:ImageBitmap)=>Promise<{rawValue:string}[]>}
    const Camera=(window as Window & {BarcodeDetector?:Detector}).BarcodeDetector
    if(!Camera){toast.info("Camera decoding unavailable. Use a scanner or type the code.");return}
    try{
      const image=await createImageBitmap(file)
      try{
        const results=await new Camera().detect(image)
        if(results.length!==1)throw new Error()
        setSearch(results[0].rawValue)
      }finally{image.close()}
    }catch{toast.error("Capture one clear barcode or enter its value.")}
  }
  return <div className={panel}>
    <h3 className="font-semibold">{s.labels} labels · {matches.length} matches</h3>
    <div className={grid}><label>Scan or search<input className={field} type="search" placeholder="Label, ISBN, asset code or name" value={search} onChange={e=>setSearch(e.target.value)}/></label>
      <label>Scan a photo on supported devices<input className={field} type="file" accept="image/*" capture="environment" onChange={e=>{
        const f=e.target.files?.[0];if(f)void scan(f);e.target.value=""
      }}/></label></div>
    <p className={sub}>Labels identify a catalogue title or asset record. Photos stay on this device. Narrow your search to see up to 50 results.</p>
    {matches.slice(0,50).map(r=><div key={r.value} className={line}>
      <div><b>{r.name}</b> · {r.kind} · {r.detail}<p className={sub}>{r.code} · {r.value}</p></div>
      <Button variant="outline" onClick={()=>void print(r)}>Download label</Button></div>)}
  </div>
}

function Reservations({data,save}:Props){
  const s=data.suite
  return <div className={panel}><h3 className="font-semibold">Book reservations</h3>
    {s.hold_days?<><p className={sub}>Holds last {s.hold_days} calendar days including today. Check out a book in Library to fulfil its reservation.</p>
      <form className={grid} onSubmit={submit(f=>void save("suite/holds",{school_id:data.school_id,book:f.get("book"),learner:f.get("learner")},true))}>
        <label>Book<select required name="book" className={field}><option value="">Select title</option>
          {s.books?.map(b=><option key={b.id} value={b.id}>{b.title} · {b.available} available</option>)}</select></label>
        <label>Learner<select required name="learner" className={field}><option value="">Select learner</option>{options(s.learners)}</select></label>
        <Button>Reserve book</Button>
      </form></>:<p>New holds and priority are disabled.</p>}
    {!s.holds?.length&&<p className={sub}>No active reservations.</p>}
    {s.holds?.map(h=><div key={h.item} className={line}>
      <div><b>{title(s,h.book)}</b> · {who(s,h.learner)}<p className={sub}>Through {h.until}</p></div>
      <Button variant="outline" onClick={()=>void save("suite/holds/"+h.item+"/cancel",{school_id:data.school_id,version:h.version})}>Cancel hold</Button>
    </div>)}
  </div>
}

function Attendance({data,save,selection,choose}:Props & Pickers){
  const s=data.suite
  const day=selection.day??s.today
  const trip=s.trips?.find(t=>t===selection.trip)??s.trips?.[0]??""
  const id=data.routes?.find(r=>r.id===selection.route)?.id??data.routes?.[0]?.id??""
  const current=s.registers?.find(r=>r.day===day&&r.route===id&&r.trip===trip)
  const ids=current?Object.keys(current.marks):s.roster?.[id]??[]
  return <div className={panel}><h3 className="font-semibold">Trip register</h3>
    <div className={grid}>
      <label>Route<select className={field} value={id} onChange={e=>choose({...selection,route:e.target.value})}>{options(data.routes)}</select></label>
      <label>Trip<select className={field} value={trip} onChange={e=>choose({...selection,trip:e.target.value})}>{s.trips?.map(t=><option key={t}>{t}</option>)}</select></label>
      <label>Trip date<input className={field} type="date" max={s.today} value={day} onChange={e=>choose({...selection,day:e.target.value})}/></label>
    </div>
    {ids.length>0&&day?<form key={JSON.stringify([day,id,trip,current?.version])} className="space-y-3" onSubmit={submit(f=>{
      void save("suite/attendance",{school_id:data.school_id,route:id,trip,day,version:current?.version??0,marks:Object.fromEntries(f)})
    })}>
      <p className={sub}>{current?"Correct the saved passenger list":"Check the current route list before saving"} · {ids.length} passengers</p>
      {ids.map(uid=><label key={uid} className={grid}>{who(s,uid)}
        <select className={field} required name={uid} defaultValue={current?.marks[uid]??""}>
          <option value="">Mark attendance</option><option value="aboard">Aboard</option><option value="absent">Absent</option><option value="excused">Excused</option>
        </select></label>)}
      <Button>{current?"Save correction":"Save attendance"}</Button>
    </form>:<p className={sub}>Choose a date and a route with assigned passengers.</p>}
  </div>
}

function Purchasing({data,save}:Props){
  const s=data.suite
  const school_id=data.school_id
  return <div className="space-y-4">
    {s.purchasing&&<><details className={panel}><summary className="cursor-pointer font-semibold">Add supplier</summary>
      <form className={grid} onSubmit={submit(f=>void save("suite/suppliers",{school_id,...Object.fromEntries(f)},true))}>
        <label>Supplier name<input required name="name" maxLength={120} className={field}/></label>
        <label>Phone<input type="tel" name="phone" maxLength={80} className={field}/></label>
        <Button>Save supplier</Button>
      </form></details>
      <form className={panel} onSubmit={submit(f=>void save("suite/orders",{school_id,currency:s.currency,...Object.fromEntries(f)},true))}>
        <h3 className="font-semibold">New stock order · {s.currency}</h3>
        <p className={sub}>Each order covers one stock item. Receiving the order adds the full quantity. No payments are made.</p>
        <div className={grid}>
          <label>Order reference<input required className={field} name="reference" maxLength={80}/></label>
          <label>Supplier<select required className={field} name="supplier"><option value="">Choose supplier</option>{options(s.vendors)}</select></label>
          <label>Stock item<select required className={field} name="asset"><option value="">Choose item</option>{options(assets(data))}</select></label>
          <label>Quantity<input required type="number" min="1" className={field} name="units"/></label>
          <label>Unit price<input required type="number" min="0.01" step="0.01" className={field} name="price"/></label>
          <label>Total tax<input required type="number" min="0" step="0.01" defaultValue="0" className={field} name="tax"/></label>
        </div>
        <Button>Create draft</Button>
      </form></>}
    <section className={panel}><h3 className="font-semibold">Purchase orders</h3>
      {!s.orders?.length&&<p className={sub}>No stock orders yet.</p>}
      {s.orders?.map(row=>{
        const action=(status:string)=>void save("suite/orders/"+row.item,{school_id,status,version:row.version})
        const open=["draft","approved","ordered"].includes(row.status)
        return <div className={line} key={row.item}>
          <div><b>{row.order}</b> · {row.supplier} · {row.status}
            <p>{row.units} × {row.code} · {row.currency} {row.amount}</p></div>
          {s.purchasing&&row.status==="draft"&&(row.approve?<Button onClick={()=>action("approved")}>Approve</Button>:<span className={sub}>Awaiting eligible approver</span>)}
          {s.purchasing&&row.status==="approved"&&<Button onClick={()=>action("ordered")}>Mark ordered</Button>}
          {s.purchasing&&row.status==="ordered"&&(data.actions.includes("receive")?
            <Button onClick={()=>{if(confirm("Receive all "+row.units+" units into stock?"))action("received")}}>Receive delivery</Button>:<p>Stock receipts disabled</p>)}
          {open&&<Button variant="outline" onClick={()=>{if(confirm("Cancel order "+row.order+"?"))action("cancelled")}}>Cancel order</Button>}
        </div>
      })}
    </section>
  </div>
}

function Equipment({data,save,selection,choose}:Props & Pickers){
  const s=data.suite
  const id=data.assets?.find(a=>a.id===selection.asset)?.id??data.assets?.[0]?.id??""
  const row=data.assets?.find(a=>a.id===id)
  const plan=s.schedules?.[id], basis=s.valuations?.[id], person=s.holders?.[id]
  const send=(action:string,current:EventRow|undefined,extra:object)=>void save("suite/assets/"+id+"/"+action,{
    school_id:data.school_id,version:current?.version??0,...extra})
  return <div className="space-y-4">
    {Object.values(s.schedules??{}).filter(p=>p.active&&p.due<=s.today).map(p=>
      <div className={line} key={p.item}><span>{data.assets?.find(a=>a.id===p.item)?.code} · {p.work} · {p.due<s.today?"Overdue":"Due today"} · {p.due}</span>
        <Button variant="outline" onClick={()=>choose({...selection,asset:p.item})}>View equipment</Button></div>)}
    <label className="block">Equipment<select className={field} value={id} onChange={e=>choose({...selection,asset:e.target.value})}>{options(assets(data))}</select></label>
    {!row?<p>Add an asset in the asset register.</p>:<div className={grid} key={id}>
      {(s.custody||person?.holder)&&<form className={panel} onSubmit={submit(f=>send("custody",person,{holder:f.get("holder"),notes:f.get("notes")}))}>
        <h3 className="font-semibold">Custody</h3>
        {person?.holder?<p>{person.holder} · {person.day} · {person.notes}</p>:
          <label>Assigned to<input className={field} name="holder" required maxLength={120}/></label>}
        <label>Handover notes<input className={field} name="notes" required maxLength={120}/></label>
        <Button disabled={!person?.holder&&row.quantity!==1}>{person?.holder?"Record return":"Assign asset"}</Button>
      </form>}
      {(s.preventive||plan?.active)&&<div className={panel}>
        <h3 className="font-semibold">Preventive maintenance</h3>
        {plan?.active&&<>
          <p>{plan.work} · every {plan.days} days</p><b>{plan.due<s.today?"Overdue":"Due"} · {plan.due}</b>
          {plan.last&&<p className={sub}>Last service {plan.last} · {plan.notes}</p>}
          <form className="space-y-2" onSubmit={e=>{
            e.preventDefault()
            const action=((e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement)?.value
            if(action)send("schedule/"+action,plan,{notes:new FormData(e.currentTarget).get("notes")})
          }}>
            <label>Service notes<input name="notes" className={field} maxLength={120} required/></label>
            <div className="flex flex-wrap gap-2">{s.preventive&&<Button value="complete">Complete service</Button>}
              <Button value="retire" variant="outline">End schedule</Button></div>
          </form></>}
        {s.preventive&&<form className="space-y-2" onSubmit={submit(f=>send("schedule",plan,Object.fromEntries(f)))}>
          <label>Work required<input className={field} name="work" maxLength={120} required defaultValue={plan?.work}/></label>
          <label>Next service date<input type="date" className={field} name="due" required defaultValue={plan?.due}/></label>
          <label>Repeat every (days)<input type="number" className={field} name="days" required min={1} max={36500} defaultValue={plan?.days}/></label>
          <Button>Save schedule</Button>
        </form>}
      </div>}
      {(s.depreciation||(basis&&!basis.retired))&&<section className={panel}>
        <h3 className="font-semibold">Straight-line depreciation</h3>
        <p className={sub}>Estimate for completed months through {s.today}. No ledger entry is posted.</p>
        {basis&&!basis.retired&&<>
          <div><b>{basis.currency} {basis.carrying} carrying value</b><p>Depreciation · {basis.depreciation}</p></div>
          <details><summary>Retire valuation</summary><form onSubmit={submit(f=>send("retire",basis,Object.fromEntries(f)))}>
            <label>Retirement reason<input className={field} required maxLength={120} name="notes"/></label>
            <Button>Confirm retirement</Button></form></details></>}
        {s.depreciation&&<form className="space-y-2" onSubmit={submit(f=>send("basis",basis,{currency:s.currency,...Object.fromEntries(f)}))}>
          <label>Acquired<input type="date" name="acquired" max={s.today} className={field} defaultValue={basis?.acquired} required/></label>
          <label>Cost ({s.currency})<input type="number" name="cost" min="0.01" step="0.01" className={field} defaultValue={basis?.cost} required/></label>
          <label>Residual value<input type="number" name="residual" min="0" step="0.01" className={field} defaultValue={basis?.residual} required/></label>
          <label>Useful life in months<input type="number" name="months" min="1" max="1200" className={field} defaultValue={basis?.months} required/></label>
          <Button disabled={row.quantity!==1}>Save valuation</Button>
        </form>}
      </section>}
      {row.quantity!==1&&<p className={sub}>Use one unit per asset code for assignments and depreciation.</p>}
    </div>}
  </div>
}

type Cell=string|number|null|undefined
type Report={heading:string[];rows:Cell[][]}
function reports(d:Desk){
  const s=d.suite
  const list:Record<string,Report>={}
  const code=(id:string)=>d.assets?.find(r=>r.id===id)?.code
  if(s.books){
    list.Library={heading:["Title","ISBN","Total","Available","Waiting"],rows:s.books.map(b=>[b.title,b.isbn,b.total,b.available,s.holds?.filter(h=>h.book===b.id).length])}
    list.Reservations={heading:["Title","Learner","Through"],rows:s.holds?.map(h=>[title(s,h.book),who(s,h.learner),h.until])??[]}
    list.Loans={heading:["Book","Learner","Due","Renewals left"],rows:d.loans?.map(l=>[l.title,l.learner,l.due,l.remaining])??[]}
  }
  if(d.routes){
    list.Capacity={heading:["Route","Assigned","Seats"],rows:d.routes.map(r=>[r.name,r.used,r.seats])}
    list.Attendance={heading:["Date","Route","Trip","Learner","Status"],rows:s.registers?.flatMap(r=>Object.entries(r.marks).map(([id,status])=>[r.day,route(d,r.route),r.trip,who(s,id),status]))??[]}
  }
  if(d.assets){
    list.Inventory={heading:["Code","Asset","Location","Units","Low stock","Custodian","Repair due","Job"],rows:d.assets.map(a=>[a.code,a.name,a.location,a.quantity,a.low?"Yes":"No",s.holders?.[a.id]?.holder,a.ticket?.due,a.ticket?.reason])}
    list["Recent movements"]={heading:["Time","Code","Action","Before","After","Location","Reason"],rows:d.history?.map(h=>[h.at,h.code,h.kind,h.previous_quantity,h.quantity,h.location,h.reason])??[]}
    list.Maintenance={heading:["Code","Work","Days","Next due","Status","Last action","Notes"],rows:Object.values(s.schedules??{}).map(p=>[code(p.item),p.work,p.days,p.active?p.due:"",!p.active?"Ended":p.due<s.today?"Overdue":p.due===s.today?"Due today":"Upcoming",p.last,p.notes])}
  }
  if(s.orders)list.Purchasing={heading:["Order","Supplier","Code","Units","Currency","Total","Status"],rows:s.orders.map(o=>[o.order,o.supplier,o.code,o.units,o.currency,o.amount,o.status])}
  if(s.valuations)list.Depreciation={heading:["Code","Acquired","Life (months)","Currency","Cost","Residual","Depreciation","Carrying value"],rows:Object.values(s.valuations).filter(v=>!v.retired).map(v=>[code(v.item),v.acquired,v.months,v.currency,v.cost,v.residual,v.depreciation,v.carrying])}
  return list
}
function csv(value:Cell){
  const raw=String(value??"")
  const safe=/^\s*[=+@-]|^[\t\r\n]/.test(raw)?"'"+raw:raw
  return '"'+safe.replaceAll('"','""')+'"'
}
function Reports({data}:{data:Desk}){
  const list=reports(data)
  const [key,setKey]=useState(Object.keys(list)[0])
  const [query,setQuery]=useState("")
  const report=list[key]
  const rows=report.rows.filter(row=>row.join(" ").toLowerCase().includes(query.trim().toLowerCase()))
  function exportRows(){
    const content=[report.heading,...rows].map(row=>row.map(csv).join(",")).join("\r\n")
    download(new Blob(["\uFEFF"+content],{type:"text/csv;charset=utf-8"}),key+"-"+data.suite.today+".csv")
  }
  return <section className={panel}>
    <div className={grid}>
      <label>Report<select className={field} value={key} onChange={e=>{setKey(e.target.value);setQuery("")}}>
        {Object.keys(list).map(k=><option key={k}>{k}</option>)}</select></label>
      <label>Filter rows<input className={field} type="search" value={query} onChange={e=>setQuery(e.target.value)}/></label>
    </div>
    <div className={line}><span>{rows.length} records · {data.suite.today}</span><Button onClick={exportRows} disabled={!rows.length}>Export CSV</Button></div>
    <p className={sub}>Preview shows up to 50 rows. Export includes all matching rows. Recent movements covers the latest 25 activities.</p>
    <div className="overflow-x-auto"><table className="w-full text-left text-sm whitespace-nowrap"><thead><tr>{report.heading.map(h=><th className="bg-muted p-3" key={h}>{h}</th>)}</tr></thead>
      <tbody>{rows.slice(0,50).map((row,i)=><tr className="border-b" key={i}>{row.map((v,j)=><td key={j} className="p-3">{v??"—"}</td>)}</tr>)}</tbody>
    </table></div>
  </section>
}

export function SuitePanel({data,save,section,select,...pickers}:Props & Pickers & {section:Section;select:(key:Section)=>void}){
  const s=data.suite
  const visible:Record<Section,boolean>={
    Overview:true,Labels:s.labels!=="off"&&!!(s.books||data.assets),
    Reservations:!!(s.books&&(s.hold_days||s.holds?.length)),Attendance:!!s.trips?.length,
    Purchasing:!!(s.purchasing||s.orders?.length),
    Equipment:!!(s.preventive||s.custody||s.depreciation||Object.keys(s.schedules??{}).length||Object.keys(s.holders??{}).length||Object.keys(s.valuations??{}).length),
    Reports:s.reports
  }
  const tabs=(Object.keys(icons) as Section[]).filter(k=>visible[k])
  if(tabs.length===1&&section==="Overview")return null
  return <>
    <nav aria-label="Service desk tools" className="flex flex-wrap gap-2">
      {tabs.map(k=>{const Icon=icons[k];return <Button key={k} aria-pressed={section===k} variant={section===k?"default":"outline"} onClick={()=>select(k)}><Icon/>{k}</Button>})}
    </nav>
    {!visible[section]?<p>Choose an available tool.</p>:<>
      {section==="Labels"&&<Labels data={data}/>}
      {section==="Reservations"&&<Reservations data={data} save={save}/>}
      {section==="Attendance"&&<Attendance data={data} save={save} {...pickers}/>}
      {section==="Purchasing"&&<Purchasing data={data} save={save}/>}
      {section==="Equipment"&&<Equipment data={data} save={save} {...pickers}/>}
      {section==="Reports"&&<Reports data={data}/>}
    </>}
  </>
}
