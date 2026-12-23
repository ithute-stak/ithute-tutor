"use client"

import {useEffect,useState} from "react"
import {toast} from "sonner"
import Link from "next/link"
import {ChevronDown,SlidersHorizontal,AlarmClock,CheckCheck,Download,Eye,MailCheck,RefreshCw,TriangleAlert} from "lucide-react"
import {Button} from "@/components/ui/button"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import {failure} from "@/components/school-services"
import api from "@/lib/axios-setup"

type Event={kind:string;status:string;at:string;attempt:number|null}
type Row={
  learner:string;number:string;parent:string|null;email:string|null;student_id:string;guardian:string|null
  term_id:string;term:string;start_date:string;room_id:string|null;room:string;published_at:string
  delivery:string|null;accepted_at:string|null;confirmed:string|null;opened:string|null;downloaded:string|null
  state:string|null;requested_at:string|null;reminded_at:string|null;auto_count:number|null;auto_status:string|null
  auto_last_at:string|null;status:string;next_at:string|null;history:Event[]|null
}
type Overview={rows:Row[];limit:number;automatic:boolean;reviewed:boolean}
const times=new Intl.DateTimeFormat("en-GB",{dateStyle:"medium",timeStyle:"short"})
const date=(s?:string|null)=>s?times.format(new Date(s)):"—"
const termName=(r:Row)=>r.term+" · "+r.start_date.slice(0,4)
const done=(r:Row)=>!!(r.opened||r.downloaded||r.confirmed)
const accepted=(r:Row)=>r.delivery==="sent"||r.delivery==="link"
const field="mt-1 block w-full min-w-0 rounded-lg border bg-background px-3 py-2"
const labels:Record<string,string>={sent:"Accepted",link:"Link accepted",failed:"Failed",queued:"Queued",cancelled:"Cancelled",retrying:"Retry pending",automatic:"Automatic",manual:"Manual",exhausted:"Limit reached",off:"No schedule",paused:"Paused",blocked:"Check delivery",ineligible:"Check access",seen:"Activity recorded",unlinked:"No guardian"}
const filters:Record<string,[string,(r:Row)=>boolean]>={
  all:["All reports",()=>true],accepted:["Mail accepted",accepted],failed:["Delivery failed",r=>r.delivery==="failed"],
  queued:["Mail queued",r=>r.delivery==="queued"],cancelled:["Delivery cancelled",r=>r.delivery==="cancelled"],
  missing:["No email recorded",r=>!r.delivery],opened:["Opened",r=>!!r.opened],downloaded:["Downloaded",r=>!!r.downloaded],
  confirmed:["Confirmed",r=>!!r.confirmed],waiting:["Awaiting activity",r=>!!r.guardian&&!done(r)],
  scheduled:["Scheduled",r=>!!r.next_at],exhausted:["Limit reached",r=>r.status==="exhausted"],
  unlinked:["No guardian",r=>!r.guardian],reminder:["Reminder failed",r=>r.auto_status==="failed"||r.state==="failed"]
}
const metrics=[["accepted",MailCheck],["opened",Eye],["downloaded",Download],["confirmed",CheckCheck],["scheduled",AlarmClock],["exhausted",TriangleAlert]] as const

function Details({r,limit}:{r:Row;limit:number}){
  return <details className="group border-b last:border-0 open:bg-muted/40">
    <summary className="grid cursor-pointer grid-cols-2 gap-3 p-4 hover:bg-muted/50 xl:grid-cols-[1.5fr_1fr_1fr_1.1fr]">
      <div className="col-span-2 min-w-0 break-words xl:col-span-1"><strong>{r.learner}</strong> · {r.number}
        <p className="text-muted-foreground">{r.room||"Unassigned"} · {termName(r)}</p>
        <p className="mt-2">{r.parent||"No linked guardian"}</p><p className="break-all text-xs text-muted-foreground">{r.email}</p>
      </div>
      <div><p className="text-xs font-medium text-muted-foreground">Email delivery</p>
        <b className={r.delivery==="failed"?"text-destructive":accepted(r)?"text-primary":""}>{labels[r.delivery||""]||"No email recorded"}</b>
        {r.accepted_at&&<p className="text-xs">{date(r.accepted_at)}</p>}</div>
      <div><p className="text-xs font-medium text-muted-foreground">Parent activity</p>
        {r.opened&&<p>Opened</p>}{r.downloaded&&<p>Downloaded</p>}{r.confirmed&&<p>Confirmed</p>}
        {!done(r)&&<p>{r.guardian?"Awaiting activity":"—"}</p>}</div>
      <div className="col-span-2 xl:col-span-1"><p className="text-xs font-medium text-muted-foreground">Next reminder</p>
        <b className={r.status==="exhausted"?"inline-block rounded-md bg-destructive/10 px-2 py-0.5 text-destructive":""}>{labels[r.status]}</b>
        {r.next_at&&<p>{date(r.next_at)}</p>}
        <p className="text-xs">{r.auto_count||0} automatic attempts · limit {limit}</p>
        <span className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-primary group-open:hidden">View history<ChevronDown size={14}/></span>
        <span className="hidden text-xs text-primary group-open:inline">Hide history</span>
      </div>
    </summary>
    <div className="space-y-3 bg-muted/50 p-4">
      <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{[["Published",r.published_at],["First opened",r.opened],["First download",r.downloaded],["Receipt confirmed",r.confirmed]].map(([key,value])=>
        <div key={key}><dt className="text-xs text-muted-foreground">{key}</dt><dd>{date(value)}</dd></div>)}</dl>
      <h3 className="font-semibold">Reminder history</h3>
      {r.requested_at&&<p>Last manual request · {date(r.requested_at)} · {labels[r.state||""]}</p>}
      {r.reminded_at&&<p>Last reminder accepted · {date(r.reminded_at)}</p>}
      {r.auto_last_at&&<p>Last automatic attempt · {date(r.auto_last_at)} · {labels[r.auto_status||""]}</p>}
      {r.history?.length?<ol className="space-y-1 border-l-2 border-primary pl-3">{[...r.history].reverse().map((e,i)=>
        <li key={i}>{date(e.at)} · {labels[e.kind]} {e.attempt?"#"+e.attempt:""} · {labels[e.status]}</li>)}</ol>:<p>No detailed events recorded for this copy.</p>}
    </div>
  </details>
}

function Monitor({school,name}:{school:string;name:string}){
  const [data,set]=useState<Overview>()
  const [tick,refresh]=useState(0)
  const [error,fail]=useState("")
  const [updated,stamp]=useState("")
  const [room,chooseRoom]=useState("")
  const [term,chooseTerm]=useState("")
  const [query,search]=useState("")
  const [status,filter]=useState("all")
  const [exporting,setExporting]=useState("")
  async function download(kind:"xlsx"|"pdf"){
    setExporting(kind)
    try {
      const {data}=await api.post<Blob>("/api/academic/report-monitor/export/"+kind,
        {room,term,query,status},{headers:{"X-School-ID":school},responseType:"blob"})
      const mime=kind==="pdf"?"application/pdf":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
      if(!data.size||data.type!==mime)throw Error()
      const link=document.createElement("a")
      link.href=URL.createObjectURL(data)
      link.download="report-monitor-"+status+"."+kind
      link.click()
      setTimeout(()=>URL.revokeObjectURL(link.href),30000)
    } catch {
      toast.error("Could not export these reports. Refresh activity and try again.")
    } finally {setExporting("")}
  }
  const [mobileFilters,toggleFilters]=useState(false)
  const [page,go]=useState(0)
  const [size,resize]=useState(10)
  const [sort,order]=useState("next_at")
  useEffect(()=>{
    const controller=new AbortController()
    api.get<Overview>("/api/academic/report-monitor",{headers:{"X-School-ID":school},signal:controller.signal})
      .then(({data})=>{if(!controller.signal.aborted){set(data);stamp(new Date().toISOString())}})
      .catch(e=>{if(!controller.signal.aborted)fail(failure(e))})
    return ()=>controller.abort()
  },[school,tick])
  const rows=data?.rows||[]
  const rooms=new Map(rows.map(r=>[r.room_id||"none",r.room||"Unassigned"]))
  const terms=new Map(rows.map(r=>[r.term_id,termName(r)]))
  const scope=rows.filter(r=>(!room||(r.room_id||"none")===room)&&(!term||r.term_id===term)
    &&[r.number,r.learner,r.parent,r.email].join(" ").toLowerCase().includes(query.trim().toLowerCase()))
  const shown=scope.filter(filters[status][1]).sort((a,b)=>{
    if(sort==="learner")return a.learner.localeCompare(b.learner)
    if(sort==="parent")return (a.parent||"").localeCompare(b.parent||"")
    if(sort==="attempts")return (b.auto_count||0)-(a.auto_count||0)
    return (a.next_at||"z").localeCompare(b.next_at||"z")
  })
  const count=new Set(scope.map(r=>r.term_id+r.student_id)).size
  return <main className="mx-auto w-full min-w-0 max-w-7xl space-y-5 p-4 text-sm md:p-7">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div><p className="font-medium text-primary">{name}</p><h1 className="text-2xl font-bold tracking-tight sm:text-3xl">Report card monitoring</h1>
        <p className="text-xs text-muted-foreground">{updated?"Updated "+date(updated)+" · "+times.resolvedOptions().timeZone:""}</p></div>
      <div className="flex flex-wrap gap-2"><Button variant="outline" asChild><Link href="/dashboard/results">Results</Link></Button>
        <Button onClick={()=>{refresh(tick+1);fail("");stamp("");set(undefined);go(0)}}><RefreshCw/>Refresh activity</Button></div>
    </header>
    {error?<p role="alert">{error}</p>:!data?<p role="status">Loading published reports…</p>:<>
      <div className="grid grid-cols-3 gap-2 xl:grid-cols-6">{metrics.map(([key,Icon])=>
        <button key={key} aria-pressed={status===key} className="tutor-panel rounded-xl border p-2.5 text-left text-xs font-medium hover:border-primary aria-pressed:border-primary aria-pressed:bg-secondary aria-pressed:ring-1 aria-pressed:ring-primary sm:p-4 sm:text-sm" onClick={()=>{filter(status===key?"all":key);go(0)}}>
          <Icon className={key==="exhausted"?"float-right text-destructive":"float-right text-primary"} size={18}/>
          <strong className="mb-1 block text-xl tabular-nums sm:text-2xl">{scope.filter(filters[key][1]).length}</strong>{filters[key][0]}</button>)}</div>
      <div className="tutor-panel rounded-2xl border p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Button variant="outline" className="sm:hidden" aria-expanded={mobileFilters} aria-controls="monitor-filters" onClick={()=>toggleFilters(!mobileFilters)}>
            <SlidersHorizontal/>Filters {room||term||query||status!=="all"?"· Active":""}</Button>
          <h2 className="hidden items-center gap-2 font-semibold sm:flex"><SlidersHorizontal size={16}/>Filter activity</h2>
          {(room||term||query||status!=="all")&&<Button variant="ghost" size="sm" onClick={()=>{chooseRoom("");chooseTerm("");search("");filter("all");go(0)}}>Clear filters</Button>}
          <Link aria-label="Report reminder settings" className="text-xs font-medium text-primary hover:underline sm:ml-auto" href="/dashboard/settings#reports">Reminders {data.automatic?"on":"off"} · Limit {data.limit} →</Link>
        </div>
      <div id="monitor-filters" className={(mobileFilters?"grid":"hidden")+" mt-3 gap-3 sm:grid sm:grid-cols-2 xl:grid-cols-4"}>
        <label>Term<select className={field} value={term} onChange={e=>{chooseTerm(e.target.value);go(0)}}><option value="">All terms</option>
          {Array.from(terms,([id,n])=><option key={id} value={id}>{n}</option>)}</select></label>
        <label>Class<select className={field} value={room} onChange={e=>{chooseRoom(e.target.value);go(0)}}><option value="">All classes</option>
          {Array.from(rooms,([id,n])=><option key={id} value={id}>{n}</option>)}</select></label>
        <label>Search<input className={field} value={query} maxLength={512} placeholder="Learner, no. or parent" onChange={e=>{search(e.target.value);go(0)}}/></label>
        <label>Status<select className={field} value={status} onChange={e=>{filter(e.target.value);go(0)}}>{Object.entries(filters).map(([k,[n]])=><option key={k} value={k}>{n}</option>)}</select></label>
      </div>
      </div>
      <section className="tutor-panel overflow-hidden rounded-2xl border">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b px-4 py-4">
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="Reports per page" className="rounded-lg border bg-background px-2" value={size}
            onChange={e=>{resize(Number(e.target.value));go(0)}}>
            {[10,20,50,100].map(n=><option key={n} value={n}>{n} rows</option>)}
          </select>
          <select aria-label="Sort reports" className="rounded-lg border bg-background px-2" value={sort}
            onChange={e=>{order(e.target.value);go(0)}}>
            <option value="next_at">Next reminder</option><option value="learner">Learner name</option>
            <option value="parent">Parent name</option><option value="attempts">Most attempts</option>
          </select>
        </div>
        <p className="text-sm"><strong>{shown.length} matching {shown.length===1?"record":"records"}</strong> · {count} {count===1?"report":"reports"} in scope</p>
        <div className="flex flex-wrap gap-2">
          {(["xlsx","pdf"] as const).map(kind=><Button key={kind} variant="outline" size="sm"
            disabled={!!exporting||!shown.length} onClick={()=>download(kind)}>
            <Download/>{exporting===kind?"Preparing…":kind==="xlsx"?"Export Excel":"Export PDF"}
          </Button>)}
        </div>
      </div>
        {!shown.length&&<p className="p-6">{!rows.length?"No published report cards yet. Publish a reviewed report in Results to begin tracking.":"No reports match these filters."}</p>}
        {shown.slice(page*size,(page+1)*size).map(r=><Details key={r.student_id+r.term_id+r.guardian} r={r} limit={data.limit}/>)}
      </section>
      <details className="text-xs leading-relaxed text-muted-foreground">
        <summary className="font-medium text-primary">About activity counts and exports</summary>
        <p>Exports include every matching row across pages and its reminder history. Each linked parent is counted separately.</p>
      <p className="text-xs text-muted-foreground">Counts use the latest published copy for each learner and term. Email acceptance does not confirm inbox delivery. Views and downloads cover Tutor only. Earlier copies may have totals without a detailed history.</p>
      </details>
      {shown.length>size&&<div className="flex items-center justify-between"><Button disabled={!page} onClick={()=>go(page-1)}>Previous</Button> Page {page+1} of {Math.ceil(shown.length/size)}<Button disabled={(page+1)*size>=shown.length} onClick={()=>go(page+1)}>Next</Button></div>}
    </>}
  </main>
}

export default function ReportMonitor(){
  const {workspace}=useSchoolWorkspace()
  if(!workspace)return null
  if(!workspace.is_platform_admin&&!["school_admin","principal","vice_principal"].includes(workspace.role))return <Link href="/dashboard">Return to dashboard</Link>
  return <Monitor school={workspace.school.id} name={workspace.school.name} key={workspace.school.id}/>
}
