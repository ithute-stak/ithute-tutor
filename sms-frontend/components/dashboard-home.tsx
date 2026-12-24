"use client"

import {createContext,useContext,useEffect,useState,type ReactNode} from "react"
import Link from "next/link"
import {usePathname} from "next/navigation"
import {ArrowUpRight,CalendarDays,ChartNoAxesCombined,ClipboardCheck,GraduationCap,Pin,RefreshCw,Settings2,Users,UserRoundPlus,Wallet,type LucideIcon} from "lucide-react"
import {Campus} from "@/app/(auth)/login/_components/login_left"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import api from "@/lib/axios-setup"
import {config,muted,panel} from "./portal-controls"
import {failure} from "./school-services"

export const path="/api/workspace/dashboard"
export type Layout={widgets:string[]|null,mobile:boolean,notifications:boolean,message:string,compact:boolean,pins_enabled:boolean,priority:string[]}
type Day={day:string,total:number,present:number,absent:number,late:number,excused:number}
type Period={marks:number,days:number,learners:number,present:number,late:number,absent:number,excused:number}
type Theme="light"|"dark"|"system"
type View={admissions:Record<string,number>|null,widgets:string[],analysis?:{current?:Period,previous?:Period},theme:Theme,override:Theme|null,personal_theme:boolean,revision:number,layout:Layout,version:number,audience:string,pins:string[],show_logo:boolean,show_motto:boolean,today:string,days:number,trend:Day[]|null}
export type Shortcut=readonly [string,string,LucideIcon]
export const management:Shortcut[]=[
  ["admissions","Student admissions",UserRoundPlus],["students/attendance","Class register",ClipboardCheck],
  ["timetable","Timetable",CalendarDays],["results","Results",GraduationCap],
  ["report-monitor","Report monitoring",ChartNoAxesCombined],["payments","Payments",Wallet],
  ["access","User management",Users],["settings","School settings",Settings2]
]
const Context=createContext<{view?:View,toggle:(key:string)=>void,busy:boolean,error:string,refresh:()=>void}>({
  busy:false,error:"",toggle:()=>{},refresh:()=>{}
})

export function DashboardProvider({children}:{children:ReactNode}){
  const {workspace}=useSchoolWorkspace()
  if(!workspace)return <>{children}</>
  return <Scoped key={workspace.school.id+workspace.role} school={workspace.school.id}>{children}</Scoped>
}
function Scoped({school,children}:{school:string,children:ReactNode}){
  const summary=usePathname()==="/dashboard"
  const [view,set]=useState<View>()
  const [error,fail]=useState("")
  const [busy,start]=useState(false)
  const [tick,bump]=useState(0)
  useEffect(()=>{
    const controller=new AbortController()
    api.get<View>(path,{...config(school),signal:controller.signal,params:{summary}}).then(({data})=>{
      if(!controller.signal.aborted){set(data);fail("")}
    }).catch(()=>{if(!controller.signal.aborted){set(undefined);fail("Dashboard preferences unavailable.")}})
    return ()=>controller.abort()
  },[school,tick,summary])
  async function toggle(key:string){
    if(!view||busy)return
    const pins=view.pins.includes(key)?view.pins.filter(k=>k!==key):[key,...view.pins]
    start(true)
    try{
      const {data}=await api.put(path+"/pins",{school_id:school,revision:view.revision,version:view.version,audience:view.audience,pins},config(school))
      set({...view,...data});fail("")
    }catch(e){fail(failure(e))}finally{start(false)}
  }
  return <Context.Provider value={{view,busy,error,toggle,refresh:()=>bump(n=>n+1)}}>{children}</Context.Provider>
}

export function useDashboard(){return useContext(Context)}
const colour=(value:string|null|undefined,fallback:string)=>value&&/^#[0-9a-f]{6}$/i.test(value)?value:fallback

export function Cover({title,refresh,subtitle,preview}:{title:string,refresh?:()=>void,subtitle?:string,
  preview?:{layout:Layout,show_logo:boolean,show_motto:boolean}}){
  const {workspace}=useSchoolWorkspace()
  const dashboard=useDashboard()
  const [broken,hide]=useState(false)
  if(!workspace)return null
  const school=workspace.school
  const style=preview??dashboard.view
  const compact=style?.layout?.compact
  const logo=school.logo_url
  const primary=colour(school.primary_color,"#064753")
  const secondary=colour(school.secondary_color,"#117970")
  const accent=colour(school.accent_color,"#ffcc75")
  const day=dashboard.view?.today
  return <header className={"relative isolate overflow-hidden rounded-3xl text-white shadow-sm "+(compact?"p-4 sm:p-5":"p-5 sm:p-8")}
    style={{background:"linear-gradient(105deg,rgba(2,15,30,.79),rgba(3,22,33,.56)),linear-gradient(115deg,"+primary+","+secondary+")"}}>
    {!compact&&<div className="pointer-events-none absolute -bottom-3 right-0 -z-10 hidden w-[38%] max-w-80 opacity-85 [mask-image:linear-gradient(to_right,transparent,black_30%)] md:block"><Campus/></div>}
    <div className={"min-w-0 wrap-anywhere "+(compact?"pr-12":"pr-10 md:max-w-[67%]")}>
      <div className="flex flex-wrap items-center gap-2 text-xs font-semibold uppercase tracking-widest">
        <span className="h-1 w-6 rounded-full" style={{background:accent}}/>{title}
        {day&&<span className="font-normal tracking-normal text-white/85">· {new Date(day+"T12:00:00").toLocaleDateString(undefined,{weekday:"short",day:"numeric",month:"short"})}</span>}
      </div>
      <div className="mt-3 flex items-center gap-3">
        {style?.show_logo&&logo&&!broken&&/^(https:\/\/|\/media\/)/i.test(logo)&&
          // eslint-disable-next-line @next/next/no-img-element
          <img src={logo} alt="" referrerPolicy="no-referrer" onError={()=>hide(true)} className="size-12 shrink-0 rounded-xl bg-white object-contain p-1"/>}
        <div className="min-w-0">
          <h1 className={"font-bold tracking-tight "+(compact?"text-xl":"text-2xl sm:text-4xl")}>{school.name}</h1>
          {style?.show_motto&&school.motto&&<p className="mt-1 text-sm italic text-white/90">{school.motto}</p>}
        </div>
      </div>
      {style?.layout?.message&&<p className="mt-3 text-sm font-medium sm:text-base">{style.layout.message}</p>}
      {subtitle&&<p className="mt-3 text-sm text-white/85">{subtitle}</p>}
    </div>
    {refresh&&<button aria-label="Refresh dashboard" title="Refresh dashboard" className="absolute right-3 top-3 rounded-full border border-white/30 bg-black/30 p-3 hover:bg-black/50"
      onClick={()=>{dashboard.refresh();refresh()}}><RefreshCw size={17}/></button>}
  </header>
}

export function Shortcuts({items,prefix,summary={}}:{items:readonly Shortcut[],prefix:string,summary?:Record<string,string>}){
  const {view,busy,error,toggle,refresh}=useDashboard()
  const layout=view?.layout
  const pins=view?.pins??[]
  const order=[...new Set([...pins,...(layout?.priority??[]),...items.map(([k])=>k)])]
  const selected=order.flatMap(key=>items.filter(([k])=>k===key))
  if(!selected.length)return null
  return <section className="min-w-0 space-y-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-lg font-semibold">Quick access</h2>
      {layout?.pins_enabled&&<span className={muted}>Pin shortcuts to move them to the front</span>}
    </div>
    {error&&<p role="alert">{error} <button onClick={refresh} className="underline">Reload</button></p>}
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-4">
      {selected.map(([key,label,Icon])=>{
        const pinned=pins.includes(key)
        return <div key={key} className={"group relative min-w-0 rounded-2xl border bg-card shadow-xs transition hover:border-primary/50 hover:shadow-sm "+(pinned?"border-primary/50":"")}>
          <Link href={prefix+key} className={"block h-full rounded-2xl p-4 wrap-anywhere "+(layout?.compact?"pr-10":"")}>
            <span className={"inline-flex rounded-xl p-2.5 "+(pinned?"bg-primary text-primary-foreground":"bg-secondary text-primary")}><Icon size={20}/></span>
            <h3 className={"font-semibold leading-snug "+(layout?.compact?"mt-2 text-sm":"mt-4")}>{label}</h3>
            {!layout?.compact&&summary[key]&&<p className={muted+" mt-1"}>{summary[key]}</p>}
          </Link>
          {layout?.pins_enabled?<button disabled={busy} aria-pressed={pinned} title={(pinned?"Unpin ":"Pin ")+label} aria-label={(pinned?"Unpin ":"Pin ")+label}
            className={"absolute top-1 right-1 rounded-full p-3 hover:bg-secondary "+(pinned?"text-primary":"text-muted-foreground")}
            onClick={()=>toggle(key)}><Pin size={16} fill={pinned?"currentColor":"none"}/></button>:
            <ArrowUpRight className="pointer-events-none absolute right-3 top-4 size-4 text-muted-foreground"/>}
        </div>
      })}
    </div>
  </section>
}

export function AttendanceTrend(){
  const {view}=useDashboard()
  const [selected,select]=useState("")
  const days=view?.trend
  if(!days)return null
  const day=days.find(d=>d.day===selected)??days[days.length-1]
  const scale=Math.max(1,...days.map(d=>d.total))
  const bars=[["present","bg-teal-600"],["late","bg-amber-400"],["excused","bg-sky-500"],["absent","bg-rose-500"]] as const
  return <section className={panel}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div><h2 className="text-lg font-semibold">Daily attendance</h2>
        <p className={muted}>Recorded days in the last {view?.days} days</p></div>
      {day&&<select aria-label="Attendance date" className="rounded-lg border bg-background p-2 text-sm" value={day.day} onChange={e=>select(e.target.value)}>
        {days.map(d=><option key={d.day}>{d.day}</option>)}</select>}
    </div>
    {!day?<p className={muted}>No attendance recorded in this period.</p>:<>
      <div className="flex gap-2 overflow-x-auto pb-2">
        {days.map(d=><button key={d.day} aria-label={d.day+" · "+d.total+" records"} aria-pressed={d===day} onClick={()=>select(d.day)}
          className={"flex min-w-10 flex-1 flex-col items-center justify-end gap-2 rounded-lg px-2 py-1 hover:bg-secondary "+(d===day?"bg-secondary":"")}>
          <span className="flex h-24 w-full max-w-9 flex-col-reverse overflow-hidden rounded-md">
            {bars.map(([key,color])=><span key={key} className={color} style={{height:(100*d[key]/scale)+"%"}}/>)}
          </span>
          <span className="text-xs tabular-nums">{d.day.slice(5)}</span>
        </button>)}
      </div>
      <div aria-live="polite" className="flex flex-wrap gap-4 text-sm">
        {bars.map(([key,color])=><span key={key} className="flex items-center gap-2 capitalize"><span className={"size-2 rounded-full "+color}/>{key} <b>{day[key]}</b></span>)}
      </div>
    </>}
  </section>
}

export function useOrdered<T extends Shortcut>(sections:readonly T[]){
  const {view}=useDashboard()
  const order=[...new Set([sections[0][0],...(view?.pins??[]),...(view?.layout.priority??[]),...sections.map(s=>s[0])])]
  return order.flatMap(key=>sections.filter(s=>s[0]===key))
}
