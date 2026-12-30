"use client"

import {createContext,useContext,useEffect,useRef,useState,type ReactNode} from "react"
import {Bell,CheckCheck,ChevronLeft,ChevronRight,House,Menu,Monitor,Moon,RefreshCw,Sun} from "lucide-react"
import {useTheme} from "next-themes"
import {isAxiosError} from "axios"
import {usePathname} from "next/navigation"
import Link from "next/link"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import {useNotifications} from "@/provider/notification_provider"
import {useSidebar} from "./ui/sidebar"
import {Sheet,SheetContent,SheetDescription,SheetHeader,SheetTitle} from "./ui/sheet"
import {DropdownMenu,DropdownMenuTrigger,DropdownMenuContent,DropdownMenuItem} from "./ui/dropdown-menu"
import {Button} from "./ui/button"
import {useDashboard,path,management,type Shortcut} from "./dashboard-home"
import {sections as teacher} from "./teacher-navigation"
import {sections as family} from "./parent-navigation"
import {sections as student} from "./student-navigation"
import {config,field,muted,panel} from "./portal-controls"
import api from "@/lib/axios-setup"
import {failure} from "./school-services"

type Item={id:string,title:string,message:string,read:boolean,created:string}
type Inbox={items:Item[],more:boolean,unread:number}
const Centre=createContext({count:0,open:()=>{},enabled:false})
const themes={system:"System",dark:"Dark",light:"Light"}
const menus:Record<string,[string,readonly Shortcut[]]>={admin:["/dashboard/",management],
  student:["/dashboard?learn=",student],teacher:["/dashboard?teach=",teacher],family:["/dashboard?family=",family]}

export function Experience({children}:{children:ReactNode}){
  const {workspace}=useSchoolWorkspace()
  if(!workspace)return <>{children}</>
  return <Active key={workspace.school.id+workspace.role} school={workspace.school.id}>{children}</Active>
}

function Active({children,school}:{children:ReactNode,school:string}){
  const {view}=useDashboard()
  const {resolvedTheme}=useTheme()
  const mode=view?.override??view?.theme
  useEffect(()=>{
    if(!mode)return
    const root=document.documentElement
    const media=window.matchMedia("(prefers-color-scheme: dark)")
    const apply=()=>{
      const dark=mode==="system"?media.matches:mode==="dark"
      root.classList.toggle("dark",dark)
      root.classList.toggle("light",!dark)
      root.style.colorScheme=dark?"dark":"light"
    }
    apply()
    media.addEventListener("change",apply)
    return ()=>{
      media.removeEventListener("change",apply)
      root.classList.toggle("dark",resolvedTheme==="dark")
      root.classList.toggle("light",resolvedTheme==="light")
      root.style.colorScheme=resolvedTheme??""
    }
  },[mode,resolvedTheme])
  const {notifications}=useNotifications()
  const [visible,show]=useState(false)
  const [page,go]=useState(0)
  const [term,type]=useState("")
  const [unread,filter]=useState(false)
  const [result,set]=useState<Inbox>()
  const [count,badge]=useState(0)
  const [error,fail]=useState("")
  const [pending,start]=useState(false)
  const [tick,bump]=useState(0)
  const enabled=!!view?.layout.notifications
  useEffect(()=>{
    if(!enabled)return
    const reload=()=>bump(n=>n+1)
    const poll=setInterval(()=>{if(!document.hidden)reload()},60000)
    window.addEventListener("focus",reload)
    window.addEventListener("tutor-inbox",reload)
    return ()=>{clearInterval(poll);window.removeEventListener("focus",reload);window.removeEventListener("tutor-inbox",reload)}
  },[enabled])
  useEffect(()=>{
    if(!enabled)return
    const c=new AbortController()
    const timer=setTimeout(()=>{
      api.get<Inbox>(path+"/inbox",{...config(school),signal:c.signal,
        params:{page:visible?page:0,search:visible?term:"",unread:visible&&unread}}).then(({data})=>{
        if(c.signal.aborted)return
        if(visible&&page>0&&!data.items.length){go(page-1);return}
        set(data);badge(data.unread);fail("")
      }).catch(e=>{if(!c.signal.aborted){set(undefined);badge(0);fail(failure(e))}})
    },term?250:0)
    return ()=>{c.abort();clearTimeout(timer)}
  },[school,enabled,tick,term,unread,page,visible,notifications.length])
  function open(){show(true);set(undefined);go(0);filter(false);type("");fail("")}
  async function mark(ids:string[],read:boolean){
    if(pending||!ids.length)return
    start(true)
    try{
      await api.put(path+"/inbox",{school_id:school,ids,read},config(school))
      set(undefined);window.dispatchEvent(new Event("tutor-inbox"));window.dispatchEvent(new Event("tutor-notice-read"))
    }catch(e){fail(failure(e))}finally{start(false)}
  }
  const rows=result?.items??[]
  const unreadIds=rows.filter(i=>!i.read).map(i=>i.id)
  return <Centre.Provider value={{count,open,enabled}}>
    {children}
    {enabled&&<Sheet open={visible} onOpenChange={show}>
      <SheetContent className="flex w-full flex-col gap-3 sm:max-w-md">
        <SheetHeader className="pb-0">
          <SheetTitle>Notification centre</SheetTitle>
          <SheetDescription>{count} unread · Personal messages from this school</SheetDescription>
        </SheetHeader>
        <div className="space-y-3 px-4">
          <input className={field} type="search" aria-label="Search notifications" placeholder="Search title or message" value={term} maxLength={100}
            onChange={e=>{type(e.target.value);go(0);set(undefined)}}/>
          <div className="flex flex-wrap items-center gap-2">
            <Button variant={unread?"default":"outline"} size="sm" aria-pressed={unread} onClick={()=>{filter(!unread);go(0);set(undefined)}}>Unread</Button>
            <Button size="sm" variant="ghost" disabled={!unreadIds.length||pending} onClick={()=>mark(unreadIds,true)}><CheckCheck/>Mark page read</Button>
            <Button size="icon" variant="ghost" aria-label="Refresh notifications" onClick={()=>bump(n=>n+1)}><RefreshCw/></Button>
          </div>
          {error&&<p role="alert">{error}</p>}
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-4">
          {!result&&!error&&<p role="status">Loading messages…</p>}
          {result&&!rows.length&&<p className={muted}>{term||unread?"No matching notifications.":"No notifications yet."}</p>}
          {rows.map(i=><article key={i.id} className={"mb-3 rounded-2xl border p-4 wrap-anywhere "+(!i.read?"bg-secondary":"bg-card")}>
            <h3 className="font-semibold">{i.title||"School update"}</h3>
            <p className="my-2 whitespace-pre-wrap text-sm">{i.message}</p>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <time className="text-xs text-muted-foreground">{new Date(i.created).toLocaleString()}</time>
              <Button size="sm" disabled={pending} variant="outline" onClick={()=>mark([i.id],!i.read)}>Mark {i.read?"unread":"read"}</Button>
            </div>
          </article>)}
        </div>
        {(page>0||result?.more)&&<div className="flex items-center justify-between border-t p-3">
          <Button disabled={!page} variant="ghost" onClick={()=>{go(page-1);set(undefined)}}><ChevronLeft/>Previous</Button>
          {page+1}<Button disabled={!result?.more} variant="ghost" onClick={()=>{go(page+1);set(undefined)}}>Next<ChevronRight/></Button>
        </div>}
      </SheetContent>
    </Sheet>}
    <MobileNav/>
  </Centre.Provider>
}

export function Toolbar({school}:{school:string}){
  const {view,refresh,error:loadError}=useDashboard()
  const dismiss=useRef<HTMLButtonElement>(null)
  const {enabled,count,open}=useContext(Centre)
  const [error,fail]=useState("")
  const [busy,start]=useState(false)
  // Track the follow-up read separately from the save acknowledgement.
  const [checking,setChecking]=useState<{previous:typeof view,saved:boolean}>()
  useEffect(()=>{
    if(!checking||view===checking.previous)return
    setChecking(undefined)
    if(checking.saved&&!view&&loadError)fail("Appearance saved.")
  },[checking,view,loadError])

  async function save(theme:string|null){
    if(!view||busy||checking)return
    start(true)
    try{
      await api.put(path+"/theme",{school_id:school,revision:view.revision,theme},config(school))
      fail("")
      setChecking({previous:view,saved:true})
      refresh()
    }catch(e){
      const status=isAxiosError(e)?e.response?.status:undefined
      // A missing acknowledgement does not establish whether the write committed.
      // Read the current policy and preference without replaying the save.
      const uncertain=isAxiosError(e)&&(!status||status===408||status>=500)
      if(uncertain||status===403||status===409){
        setChecking({previous:view,saved:false})
        refresh()
      }
      fail(uncertain?"Could not confirm the save. Check your current appearance before trying again.":failure(e))
    }finally{start(false)}
  }
  return <>
    {enabled&&<Button variant="ghost" size="icon" aria-label="Notifications" className="relative" onClick={open}>
      <Bell/>{count>0&&<span className="absolute -top-1 -right-1 rounded-full bg-rose-600 px-1.5 text-xs text-white">{count>99?"99+":count}</span>}
    </Button>}
    {view?.personal_theme&&<DropdownMenu>
      <DropdownMenuTrigger asChild><Button variant="outline" size="icon" disabled={busy||!!checking} aria-label="Appearance">
        <Sun className="dark:hidden"/><Moon className="hidden dark:block"/></Button></DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem onClick={()=>save(null)}>School default · {themes[view.theme]} {!view.override&&"✓"}</DropdownMenuItem>
        {Object.entries(themes).map(([key,label])=><DropdownMenuItem key={key} onClick={()=>save(key)}>
          {key==="dark"?<Moon/>:key==="light"?<Sun/>:<Monitor/>}{label} {view.override===key&&"✓"}</DropdownMenuItem>)}
      </DropdownMenuContent>
    </DropdownMenu>}
    {error&&<div className="absolute right-4 top-full max-w-[calc(100vw-2rem)] rounded-lg border bg-card p-3 shadow-md">
      <p role="alert">{error}{!view&&loadError?" "+loadError:""}</p>
      {!view&&loadError&&<Button type="button" variant="outline" className="mt-2 mr-2" onClick={()=>{
        // Keep focus on a stable control when the retry disappears.
        dismiss.current?.focus()
        refresh()
      }}>Retry loading settings</Button>}
      <Button ref={dismiss} type="button" variant="outline" className="mt-2" onClick={event=>{
        const toolbar=event.currentTarget.closest("header")
        fail("")
        // The policy may have removed the appearance trigger.
        const target=toolbar?.querySelector<HTMLButtonElement>('button[aria-label="Appearance"]:enabled')
          ?? toolbar?.querySelector<HTMLButtonElement>("button:enabled")
        target?.focus()
      }}>Dismiss</Button>
    </div>}
  </>
}

export function InboxCard(){
  const {count,open,enabled}=useContext(Centre)
  return enabled?<button onClick={open} className="flex w-full items-center gap-3 rounded-2xl border bg-card p-4 text-left hover:border-primary">
    <Bell className="text-primary"/><span className="flex-1 font-semibold">Notification centre</span>
    <span className="rounded-full bg-secondary px-3 py-1 text-sm">{count} unread</span><ChevronRight size={18}/>
  </button>:null
}

const shortLabels:Record<string,string>={
  notices:"Notices",community:"Groups",assignments:"Tasks",submissions:"Sent",materials:"Materials",
  "report-monitor":"Reports","students/attendance":"Register",assessments:"Tests",payments:"Payments",
  attendance:"Register",admissions:"Intake",access:"Users",settings:"Settings",classwork:"Work",quizzes:"Quizzes",
  courses:"Courses",paths:"Paths",skills:"Skills",fees:"Fees",timetable:"Timetable",marks:"Marks"
}

function MobileNav(){
  const {view}=useDashboard()
  const {setOpenMobile}=useSidebar()
  const {open,enabled,count}=useContext(Centre)
  const pathname=usePathname()
  if(!view?.layout.mobile)return null
  const [prefix,items]=menus[view.audience]??["",[]]
  const pins=view.pins.flatMap(k=>items.filter(([key])=>key===k)).slice(0,2)
  const style="flex min-h-14 min-w-0 flex-1 flex-col items-center justify-center gap-1 text-xs font-medium hover:text-primary"
  return <div className="md:hidden print:hidden">
    <nav aria-label="Mobile navigation" className="fixed inset-x-0 bottom-0 z-30 flex items-center gap-1 border-t bg-card px-2 pb-[env(safe-area-inset-bottom)] shadow-md">
      <Link className={style} href="/dashboard"><House size={19}/>Home</Link>
      {pins.map(([key,name,Icon])=><Link key={key} className={style} href={prefix+key} aria-label={name} aria-current={pathname===prefix+key?"page":undefined}><Icon size={19}/><span className="max-w-full text-center text-[11px] leading-tight wrap-anywhere">{shortLabels[key]??name}</span></Link>)}
      {enabled&&<button className={style} onClick={open}><Bell size={19}/>{count?count+" new":"Inbox"}</button>}
      <button className={style} onClick={()=>setOpenMobile(true)}><Menu size={19}/>Menu</button>
    </nav>
  </div>
}

export function Widgets({items}:{items:Record<string,ReactNode>}){
  const {view}=useDashboard()
  return <div className="min-w-0 space-y-4">{(view?.widgets??Object.keys(items)).map(k=>{
    const content=k==="inbox"?<InboxCard/>:k==="analysis"?<Analysis/>:k==="admissions"?<Admissions/>:items[k]
    return content?<div key={k} className="empty:hidden">{content}</div>:null
  })}</div>
}

function Analysis(){
  const {view}=useDashboard()
  const [metric,choose]=useState<"present"|"late"|"absent"|"excused">("present")
  if(!view?.analysis)return null
  const {current,previous}=view.analysis
  const rate=(value:typeof current)=>value?.marks?value[metric]*100/value.marks:null
  const now=rate(current),before=rate(previous)
  const diff=now!==null&&before!==null?now-before:null
  return <section className={panel}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div><h2 className="font-semibold">Attendance comparison</h2><p className={muted}>Share of daily marks · consecutive {view.days}-day periods ending {view.today}</p></div>
      <select aria-label="Compare attendance status" value={metric} onChange={e=>choose(e.target.value as typeof metric)} className="rounded-xl border bg-background p-2">
        {["present","late","absent","excused"].map(k=><option value={k} key={k}>{k}</option>)}</select>
    </div>
    <div className="grid gap-3 sm:grid-cols-2">{[current,previous].map((item,i)=>{
      const value=rate(item)
      return <div key={i} className="space-y-2 rounded-xl bg-secondary/60 p-4">
        <p className="text-sm">{i?"Previous":"Current"} period</p>
        {item&&value!==null?<><strong className="text-2xl tabular-nums">{value.toFixed(1)}%</strong>
          <div className="h-2 overflow-hidden rounded-full bg-muted"><div className="h-full rounded-full bg-primary" style={{width:value+"%"}}/></div>
          <p className={muted}>{item[metric]} of {item.marks} marks · {item.learners} learners · {item.days} recorded days</p></>:<p>No records</p>}
      </div>
    })}</div>
    <p aria-live="polite" className="text-sm">{diff===null?"Both periods need records for a comparison.":(diff>0?"+":"")+diff.toFixed(1)+" percentage points for "+metric+" marks"}</p>
  </section>
}

export function MobileSpacer(){
  const {view}=useDashboard()
  return view?.layout.mobile?<div aria-hidden className="h-[calc(5rem+env(safe-area-inset-bottom))] shrink-0 md:hidden print:hidden"/>:null
}

function Admissions(){
  const {view}=useDashboard()
  const [counts,showCounts]=useState(false)
  const data=view?.admissions
  if(!data)return null
  const total=Object.values(data).reduce((sum,n)=>sum+n,0)
  return <section className={panel}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div><h2 className="font-semibold">Application status</h2>
        <p className={muted}>{total} applications across all intakes</p></div>
      {!!total&&<Button variant="outline" size="sm" onClick={()=>showCounts(!counts)}>{counts?"Show percentages":"Show counts"}</Button>}
    </div>
    {Object.entries(data).map(([name,value])=><div key={name} className="space-y-1">
      <div className="flex justify-between gap-3 text-sm">
        <span className="capitalize">{name.replaceAll("_"," ")}</span>
        <strong>{counts?value:(value/total*100).toFixed(1)+"%"}</strong>
      </div>
      <div className="h-2 overflow-hidden rounded-full bg-secondary">
        <div className="h-full rounded-full bg-primary" style={{width:(value/total*100)+"%"}}/>
      </div>
    </div>)}
    <Link className="inline-block text-sm font-semibold text-primary underline" href="/dashboard/admissions">Review applications</Link>
  </section>
}
