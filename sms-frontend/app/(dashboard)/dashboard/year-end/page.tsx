"use client"

import {Progression} from "@/components/progression"
import {Leavers} from "@/components/leavers"
import { FormDialog } from "@/components/ui/form-dialog"
import { TaskViews } from "@/components/task-views"
import {useEffect, useState} from "react"
import Link from "next/link"
import {ArrowRight, CheckCircle2, GraduationCap} from "lucide-react"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import {SchoolDownload} from "@/components/school-download"
import {Button} from "@/components/ui/button"
import {Input} from "@/components/ui/input"
import {failure} from "@/components/school-services"
import api from "@/lib/axios-setup"

type Room={id:string,name:string,grade:string,capacity:number,reserved:number}
type Learner={annual:boolean,enrollment:string,room:string,name:string,number:string,mean:number|null,recommendation:string|null}
type Year={allow_departure:boolean,grade_order:string[],annual:boolean,school_id:string,source:string,target:string,year:string,next_year:string,end:string,start:string,
  first_term:string,final_term:string,learners:Learner[],rooms:Room[],blockers:string[]}
type Choice={leave_reason?:string,enrollment:string,action:string,destination:string|null}
type Plan={source:string,target:string,decisions:Choice[],reason:string}
type Counts=Record<string,number>
type Entry={placements?:Record<string,string>,id:string,created_at:string,action:string,year:string,next_year:string,counts:Counts,plan:Plan}
type Review={workspace:Year,preview:string,counts:Counts,blockers:string[],overrides:number,allocations:{room:string,total:number,capacity:number}[]}
const url="/api/academic/year-end"
const select="w-full min-w-0 rounded-lg border bg-background p-2 text-sm"
const panel="min-w-0 space-y-4 rounded-2xl border bg-card p-4 sm:p-6"
const labels:Record<string,string>={promote:"Promote",repeat:"Repeat",graduate:"Graduate",leave:"Leave school"}
const summary=(c:Counts)=>[...Object.keys(labels)].map(k=>labels[k]+" "+(c[k]||0)).join(" · ")

function Register({id}:{id:string}){
  return <SchoolDownload url={url+"/history/"+id+"/pdf"} label="Download year-end register" filename={"year-end-"+id}/>
}

export default function YearEnd(){
  const {workspace,loading}=useSchoolWorkspace()
  if(loading)return <p className="p-6">Loading school…</p>
  if(workspace?.role==="registrar"&&!workspace.is_platform_admin)return <Leavers key={workspace.school.id} school={workspace.school.id} admin={false}/>
  if(!workspace || !(workspace.is_platform_admin || ["school_admin","principal","vice_principal"].includes(workspace.role)))
    return <p className="p-6">Select a school where you manage academic years.</p>
  return <Planner admin={!!workspace.is_platform_admin||workspace.role==="school_admin"} key={workspace.school.id} school={workspace.school.id} name={workspace.school.name}/>
}

function Planner({school,name,admin}:{school:string,name:string,admin:boolean}){
  const [year,setYear]=useState<Year>()
  const [history,setHistory]=useState<Entry[]>([])
  const [error,setError]=useState("")
  const [needsCalendar,setNeedsCalendar]=useState(false)
  const [revision,refresh]=useState(0)
  const [done,setDone]=useState<Entry>()
  useEffect(()=>{
    const controller=new AbortController()
    const options={headers:{"X-School-ID":school},signal:controller.signal}
    api.get<Year>(url,options).then(({data})=>{
      if(!controller.signal.aborted && data.school_id===school)setYear(data)
    }).catch(e=>{
      if(controller.signal.aborted)return
      const message=failure(e)
      if(e.response?.status===409 && message==="Save the next academic year and its terms for later in Calendar.")
        setNeedsCalendar(true)
      else setError(message)
    })
    api.get<Entry[]>(url+"/history",options).then(({data})=>{
      if(!controller.signal.aborted)setHistory(data)
    }).catch(()=>{if(!controller.signal.aborted)setError("Could not load rollover history. Refresh to try again.")})
    return ()=>controller.abort()
  },[school,revision])
  const saved=history.find(h=>h.action==="year_end.preview" && h.plan.source===year?.source && h.plan.target===year?.target)
  return <main className="mx-auto max-w-7xl space-y-5 p-3 sm:p-6">
    <header className="rounded-2xl ithute-cover p-5 text-white sm:p-7">
      <div className="flex items-center gap-2 text-sm text-teal-100"><GraduationCap/>{name}</div>
      <h1 className="my-2 text-2xl font-bold sm:text-3xl">Academic year-end</h1>
      <p className="text-sm">Allocate classes, review exceptions and confirm one rollover for the whole school.</p>
    </header>
    {error && <div role="alert" className={panel}>{error}</div>}
    <nav className="flex flex-wrap gap-4 text-sm font-medium text-primary underline">
      <Link href="/dashboard/settings#calendar">Calendar</Link>
      <Link href="/dashboard/settings#rules">Promotion rules</Link>
      <Link href="/dashboard/setup">Classes</Link>
      <Link href="/dashboard/results">Results</Link>
    </nav>
    <TaskViews label="Year-end tasks" tasks={[
      { label: "Rollover", icon: "calendar", content: <>
        {done?<section className={panel} role="status">
          <h2 className="flex items-center gap-2 font-semibold"><CheckCircle2/>Rollover complete</h2>
          <p>{done.year} closed. {done.next_year} is now active.</p><p>{summary(done.counts)}</p>
          <div><Register id={done.id}/></div>
          <Button onClick={()=>window.location.assign("/dashboard")}>Return to dashboard</Button>
        </section>:needsCalendar?<section className={panel}>
          <h2 className="font-semibold">Next academic year needed</h2>
          <p>Save the next academic year and its terms before planning class placements.</p>
          <Link className="font-medium text-primary underline" href="/dashboard/settings#calendar">Configure next year</Link>
        </section>:year?<Decisions key={revision} year={year} saved={saved} finish={setDone}/>:!error && <p>Loading placements…</p>}
      </> },
      { label: "Leavers and alumni", icon: "people", content: <Leavers key={done?.id??school} school={school} admin={admin} changed={()=>{setYear(undefined);refresh(v=>v+1)}}/> },
      { label: "Placement review", icon: "review", available:admin, content: <Progression key={(done?.id??school)+revision} school={school} runs={[...(done?[done]:[]),...history.filter(h=>h.id!==done?.id&&h.action==="year_end.complete"&&h.placements)]}/> },
      { label: "Graduation ceremonies", icon: "calendar", available:admin, content: <Progression key={(done?.id??school)+revision} school={school} ceremonies/> },
      { label: "Completed rollovers", icon: "list", available: Boolean(history.some(h=>h.action==="year_end.complete")), content: <>
        {history.some(h=>h.action==="year_end.complete") && <section className={panel}>
          <h2 className="font-semibold">Completed rollovers</h2>
          {history.filter(h=>h.action==="year_end.complete").map(h=><div className="flex flex-wrap items-center justify-between gap-3" key={h.id}><p>{h.year} → {h.next_year} · {summary(h.counts)} · {h.created_at.slice(0,10)}</p><Register id={h.id}/></div>)}
        </section>}
      </> },
    ]}/>
  </main>
}

function Decisions({year:initial,saved,finish}:{year:Year,saved?:Entry,finish:(data:Entry)=>void}){
  const [year,setYear]=useState(initial)
  const [choices,setChoices]=useState<Record<string,Choice>>({})
  const [reason,setReason]=useState("")
  const [checks,mark]=useState<Record<string,string>>({})
  async function check(enrollment:string){
    setBusy(true)
    try{
      await api.post(url+"/check/"+enrollment,{school_id:year.school_id,source:year.source,target:year.target,
        decisions:Object.values(choices).filter(c=>c.action),reason},{headers:{"X-School-ID":year.school_id}})
      mark(old=>({...old,[enrollment]:"Decision checked. Full preview still required."}))
    }catch(e){mark(old=>({...old,[enrollment]:failure(e)}))}
    finally{setBusy(false)}
  }
  const [filter,setFilter]=useState("")
  const [query,setQuery]=useState("")
  const [action,setAction]=useState("")
  const [dest,setDest]=useState("")
  const [error,setError]=useState("")
  const [busy,setBusy]=useState(false)
  const [review,setReview]=useState<Review>()
  const [confirm,setConfirm]=useState(false)
  const rooms=Object.fromEntries(year.rooms.map(r=>[r.id,r]))
  const visible=year.learners.filter(l=>(!filter||l.room===filter) &&
    (l.name+" "+l.number).toLowerCase().includes(query.trim().toLowerCase()))
  const order=year.grade_order
  const decisions=(room:string)=>Object.entries(labels).filter(([kind])=>{
    if(kind==="leave")return year.allow_departure
    if(!order.length||!room||kind==="repeat")return true
    return (rooms[room]?.grade===order.at(-1))===(kind==="graduate")
  })
  const allowed=(room:string,kind:string)=>year.rooms.filter(r=>{
    const current=rooms[room]?.grade
    if(kind==="repeat")return r.grade===current
    return order.length?r.grade===order[order.indexOf(current)+1]:r.grade!==current
  })
  const ready=year.learners.filter(l=>{
    const c=choices[l.enrollment]
    return c && (c.action==="graduate" || (c.action==="leave"&&c.leave_reason?.trim()) || (c.destination && rooms[c.destination]))
  }).length
  const totals:Counts=Object.fromEntries(year.rooms.map(r=>[r.id,r.reserved]))
  for(const c of Object.values(choices))if(c.destination)totals[c.destination]++
  const over=year.rooms.filter(r=>totals[r.id]>r.capacity)
  function assign(list:Learner[],kind:string,to:string){
    const next={...choices}
    for(const l of list)next[l.enrollment]={enrollment:l.enrollment,action:kind,destination:to||null}
    mark({});setChoices(next)
    setError("")
  }
  async function send(){
    setBusy(true)
    setError("")
    const school_id=year.school_id
    const config={headers:{"X-School-ID":school_id}}
    try{
      if(review){
        const result=await api.post<Entry>(url+"/complete",{school_id,preview:review.preview,confirm},config)
        finish(result.data)
      }else{
        const {data}=await api.post<Review>(url+"/preview",{school_id,source:year.source,target:year.target,
          decisions:year.learners.map(l=>choices[l.enrollment]),reason},config)
        setYear(data.workspace);setFilter("");setQuery("");setConfirm(false);setReview(data)
      }
    }catch(e){setError(failure(e))}
    finally{setBusy(false)}
  }
  return <>
    <section className={panel}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div><p className="text-sm text-muted-foreground">Closing · {year.end}</p><strong>{year.year} · {year.final_term}</strong></div>
        <ArrowRight className="text-primary"/>
        <div><p className="text-sm text-muted-foreground">Opening · {year.start}</p><strong>{year.next_year} · {year.first_term}</strong></div>
        <div className="rounded-xl bg-muted px-4 py-3 font-semibold">{ready} of {year.learners.length} allocated</div>
      </div>
      {(review?.blockers??year.blockers).map(b=><p className="text-sm font-medium" key={b}>{b}</p>)}
      <p className="text-sm text-muted-foreground">Each learner uses the rules for their outgoing grade. {order.length?"Promotion follows the configured grade sequence.":""} Repeaters stay in the same grade. Graduation and departure end this school’s learner access.</p>
      {saved && !review && !Object.keys(choices).length && <Button variant="outline" onClick={()=>{
        const ids=new Set(year.learners.map(l=>l.enrollment))
        setChoices(Object.fromEntries(saved.plan.decisions.filter(c=>ids.has(c.enrollment)).map(c=>[c.enrollment,c])))
        setReason(saved.plan.reason)
      }}>Resume my saved preview</Button>}
    </section>
    <FormDialog title={review?"Review decisions":"Class allocation"}><fieldset disabled={busy} className={panel}>
      <h2 className="text-lg font-semibold">{review?"Review decisions":"Class allocation"}</h2>
      {!review && <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        <label className="text-sm">Current class<select className={select} value={filter} onChange={e=>{setFilter(e.target.value);setDest("");setAction("")}}>
          <option value="">All classes</option>{year.rooms.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
        <label className="text-sm">Find learner<Input placeholder="Name or number" value={query} onChange={e=>setQuery(e.target.value)}/></label>
        <label className="text-sm">Bulk decision<select className={select} disabled={!filter} value={action} onChange={e=>{setAction(e.target.value);setDest("")}}>
          <option value="">Choose decision</option>{decisions(filter).filter(([k])=>k!=="leave").map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
        <label className="text-sm">Bulk destination<select className={select} value={dest} disabled={!action||action==="graduate"} onChange={e=>setDest(e.target.value)}>
          <option value="">Choose class</option>{filter && allowed(filter,action).map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
        <Button className="self-end" variant="outline" disabled={!visible.length||!filter||!action||(!dest&&action!=="graduate")}
          onClick={()=>assign(visible,action,dest)}>Apply to {visible.length} shown</Button>
      </div>}
      {!review && <p className="text-sm text-muted-foreground">Choose a current class for bulk changes. Applying replaces decisions for all visible learners. You can adjust each row before preview.</p>}
      <div className="max-h-[55vh] overflow-y-auto">
        {visible.map(l=>{
          const choice=choices[l.enrollment]
          return <div key={l.enrollment} className="grid items-center gap-3 border-t py-3 text-sm sm:grid-cols-2 xl:grid-cols-4">
            <div className="min-w-0 break-words"><strong>{l.name}</strong><p>{l.number} · {rooms[l.room].name}</p></div>
            <p>{l.annual?"Annual":"Final term"} · {l.mean==null?"No score":l.mean+"%"} · {l.recommendation??"Staff decision"}</p>
            {review?<><strong>{labels[choice.action]}</strong><span>{choice.destination?rooms[choice.destination].name:choice.leave_reason||"Leaving school"}</span></>:<>
              <select className={select} aria-label={"Decision "+l.number} value={choice?.action??""} onChange={e=>assign([l],e.target.value,e.target.value==="repeat"?l.room:"")}>
                <option value="">Undecided</option>{decisions(l.room).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select>
              {choice?.action==="leave"?<Input aria-label={"Departure reason "+l.number} placeholder="Departure reason" maxLength={500} value={choice.leave_reason??""} onChange={e=>{mark({});setChoices({...choices,[l.enrollment]:{...choice,leave_reason:e.target.value}})}}/>:choice?.action && choice.action!=="graduate" && <select className={select} aria-label={"Destination "+l.number} value={choice.destination??""}
                onChange={e=>assign([l],choice.action,e.target.value)}><option value="">Choose class</option>
                {allowed(l.room,choice.action).map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select>}
              {choice?.action&&<div className="col-span-full flex flex-wrap items-center gap-2">
                <Button type="button" size="sm" variant="outline" onClick={()=>check(l.enrollment)}>{checks[l.enrollment]?"Recheck decision":"Check decision"}</Button>
                <span role="status">{checks[l.enrollment]}</span>
              </div>}
            </>}
          </div>
        })}
        {!visible.length && <p>{year.learners.length?"No matching learners.":"No outgoing learners. Only the academic calendar will roll over."}</p>}
      </div>
      <h3 className="font-semibold">Next year’s capacity</h3>
      <div className="flex flex-wrap gap-2">{year.rooms.map(r=><span key={r.id} className={"rounded-lg bg-muted px-3 py-2 text-sm "+(totals[r.id]>r.capacity?"text-destructive":"")}>
        {r.name} · {totals[r.id]}/{r.capacity}{totals[r.id]>r.capacity?" · Over capacity":""}</span>)}</div>
      <label className="block text-sm">Reason for exceptions or incomplete results
        <Input maxLength={500} readOnly={!!review} value={reason} onChange={e=>{mark({});setReason(e.target.value)}}/></label>
      {review && <>
        <p className="font-semibold">{summary(review.counts)} · Exceptions {review.overrides}</p>
        <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={confirm} onChange={e=>setConfirm(e.target.checked)}/>
          I reviewed every placement and authorise closing {year.year}, closing the selected graduate and leaver enrolments and activating {year.next_year}. This cannot be undone here.</label>
      </>}
      {error && <p role="alert" className="text-destructive">{error}</p>}
      <div className="flex flex-wrap gap-2">
        {review && <Button variant="outline" onClick={()=>{setReview(undefined);setError("")}}>Edit decisions</Button>}
        <Button disabled={busy||ready!==year.learners.length||!!over.length||!!(review && (!confirm || review.blockers.length))}
          onClick={send}>{busy?"Checking…":review?"Complete rollover":"Save & preview"}</Button>
      </div>
    </fieldset></FormDialog>
  </>
}
