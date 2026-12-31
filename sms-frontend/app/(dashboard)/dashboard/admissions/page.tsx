"use client"

import {ApplicantSettings,Interview,type Meeting} from "@/components/applicant-management"
import {RegisterEditor} from "@/components/register-editor"
import { FormDialog } from "@/components/ui/form-dialog"
import { TaskViews } from "@/components/task-views"
import {useEffect,useId,useRef,useState} from "react"
import {GraduationCap,Inbox,Plus,Search} from "lucide-react"
import Link from "next/link"
import {Button} from "@/components/ui/button"
import {Input} from "@/components/ui/input"
import {AdmissionForm,control,panel,root,type StaffWrite,type Intake} from "@/components/admission-form"
import {useAppSelector} from "@/store/hooks"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import {failure} from "@/components/school-services"
import api from "@/lib/axios-setup"
import {isAxiosError} from "axios"
import type {AdmissionApplication} from "@/api/admissions"

type Application=AdmissionApplication & {intake?:{review_questions?:number[],interview?:Meeting,offer_until?:string,register_name?:string,definition?:{questions:{label:string}[]},answers?:string[],academic_year?:string,source:string,nationality:string,gender:string}}
type Evidence={id:string,label:string,kind:string,status:string,reason?:string}
type Placement={start?:string,scheduled?:boolean,year?:string,rooms?:{id:string,name:string,free:number}[],room?:string,number?:string,status?:string,setup?:string,invite_expires?:string}
const statuses=["submitted","under_review","waitlisted","accepted","rejected","declined","expired","withdrawn","enrolled"]
const title=(s:string)=>s.replaceAll("_"," ")
const headers=(school:string)=>({"X-School-ID":school})

export default function Admissions(){
  const {workspace,loading}=useSchoolWorkspace()
  const reviewer=useAppSelector(state=>state.auth.user?.id)
  const admin=workspace?.is_platform_admin||["school_admin","principal","vice_principal"].includes(workspace?.role??"")
  if(loading)return <p className="p-6">Loading admissions…</p>
  if(!workspace||!(admin||["registrar","admissions_officer"].includes(workspace.role)))
    return <p className="p-6">Use the application link provided by your school to apply.</p>
  if(!reviewer)return <p role="status">Checking your account…</p>
  return <Desk key={workspace.school.id+":"+reviewer+":"+workspace.role} school={workspace.school.id} admin={admin} reviewer={reviewer}/>
}

function Desk({school,admin,reviewer}:{school:string,admin:boolean,reviewer:string}){
  const {verifySchoolSession}=useSchoolWorkspace()
  const [denied,deny]=useState(false)
  const [uncertain,setUncertain]=useState(false)
  const writing=useRef(false)
  const write:StaffWrite=async <T,>(source:HTMLElement,action:"intake"|"registers"|"assisted",payload:unknown)=>{
    if(writing.current||document.hidden||!source.isConnected)return
    writing.current=true
    try{
      if(!await verifySchoolSession(source)||!source.isConnected||document.hidden)return
      const config={headers:{...headers(school),"X-Tutor-Expected-Actor":reviewer},skipAuthRefresh:true,timeout:60000}
      const reply=action==="assisted"
        ?await api.post<T>(root+"/assisted/"+school,payload,config)
        :await api.put<T>(root+"/"+action,payload,config)
      // Do not expose a reference or copy settings into a different session.
      // A missing confirmation can follow a committed save. Never replay it.
      if(reply.headers["x-tutor-user-id"]!==reviewer||!source.isConnected||document.hidden||
        !await verifySchoolSession()||!source.isConnected||document.hidden){
        setUncertain(true)
        return
      }
      return reply.data
    }catch(e){
      const code=isAxiosError(e)?e.response?.status:undefined
      if(code===401||code===403){deny(true);return}
      if(!code||code===408||code>=500){setUncertain(true);return}
      throw e
    }finally{writing.current=false}
  }
  const reopen=useRef<HTMLButtonElement>(null)
  useEffect(()=>{if(denied||uncertain)reopen.current?.focus()},[denied,uncertain])
  const [options,setOptions]=useState<Intake>()
  const [rows,setRows]=useState<Application[]>([])
  const [tab,setTab]=useState("Register")
  const [filter,filterBy]=useState("")
  const [search,setSearch]=useState("")
  const [selected,select]=useState("")
  const [returnTo,setReturnTo]=useState("")
  const reviewButton=useRef<HTMLButtonElement>(null)
  const searchBox=useRef<HTMLInputElement>(null)
  // The register unmounts during review. Its old button cannot receive focus.
  // A decision can also remove the applicant from the filtered register.
  useEffect(()=>{
    if(!returnTo||selected)return
    const frame=requestAnimationFrame(()=>{
      if(document.activeElement===document.body){
        const target=reviewButton.current??searchBox.current
        target?.focus()
      }
      setReturnTo("")
    })
    return ()=>cancelAnimationFrame(frame)
  },[returnTo,selected])
  const [error,setError]=useState("")
  const [revision,refresh]=useState(0)
  const [notice,setNotice]=useState("")
  const reviewResult=useRef<HTMLDivElement>(null)
  const changedApplication=useRef("")
  // A saved decision replaces the task panel, including its focused button.
  // Focus the result inside the same dialog after the notice is committed.
  useEffect(()=>{
    const changed=changedApplication.current
    changedApplication.current=""
    if(!notice||!changed||changed!==selected)return
    const result=reviewResult.current
    if(!result)return
    // Replacing the decision panel removes the focused control. Give
    // assistive technology a separate event turn to process the live
    // region before moving focus, even on high refresh rate displays.
    const timer=window.setTimeout(()=>{
      stop()
      if(!result.isConnected||document.hidden||document.querySelector("dialog[open]")||
        result.closest('[inert],[aria-hidden="true"]'))return
      result.focus()
    },200)
    function stop(){
      window.clearTimeout(timer)
      document.removeEventListener("keydown",stop,true)
      document.removeEventListener("pointerdown",stop,true)
    }
    document.addEventListener("keydown",stop,true)
    document.addEventListener("pointerdown",stop,true)
    return stop
  },[revision,selected,notice])
  useEffect(()=>{
    const c=new AbortController()
    const opts={headers:{...headers(school),"X-Tutor-Expected-Actor":reviewer},signal:c.signal,skipAuthRefresh:true}
    Promise.all([api.get<Intake>(root+"/intake",opts),api.get<Application[]>(root+"/applications",opts)])
      .then(([intake,apps])=>{
        if(c.signal.aborted)return
        if(intake.headers["x-tutor-user-id"]!==reviewer||apps.headers["x-tutor-user-id"]!==reviewer){
          deny(true)
          return
        }
        setOptions(intake.data);setRows(apps.data);setError("")
      }).catch(e=>{
        if(c.signal.aborted)return
        if(isAxiosError(e)&&[401,403].includes(e.response?.status??0))deny(true)
        else setError(failure(e))
      })
    return ()=>c.abort()
  },[school,revision,reviewer])
  if(denied||uncertain)return <main className="space-y-3 p-6">
    <p id="admission-account" role="alert">{uncertain
      ?"Save unconfirmed. Reload admissions and check what was saved before trying again."
      :"Could not verify admissions access. Reload to check your account."}</p>
    <Button ref={reopen} aria-describedby="admission-account" onClick={()=>window.location.reload()}>Reload admissions</Button>
  </main>
  const app=rows.find(r=>r.id===selected)
  const visible=rows.filter(r=>(!filter||r.status===filter)&&
    [r.applicant_first_name+" "+r.applicant_last_name,r.guardian_name,r.id,r.guardian_email,r.intake?.register_name??""].join(" ").toLowerCase().includes(search.trim().toLowerCase()))
  if(filter==="waitlisted")visible.reverse()
  function update(message:string){
    setNotice(message)
    refresh(v=>v+1)
  }
  const online=Boolean((options?.enabled&&options.year)||options?.registers?.some(r=>r.active))
  const split=visible.length>0
  const openForm=()=>{setTab("New application");setNotice("")}
  return <main className="@container/admissions space-y-4">
    <header className="ithute-cover flex flex-wrap items-center justify-between gap-4 rounded-2xl p-4 text-white sm:px-6 sm:py-5">
      <div className="min-w-0">
        <p className="mb-1 flex items-center gap-2 text-sm font-medium text-ithute-mint"><GraduationCap size={20}/>{options?.school}</p>
        <h1 className="text-2xl font-bold sm:text-3xl">Student admissions</h1>
      </div>
      {options&&<div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
        <span className="inline-flex items-center gap-2 rounded-full bg-black/20 px-3 py-1.5">
          <span className={"size-2 rounded-full "+(online?"bg-ithute-mint":"bg-ithute-gold")}/>
          {online?"Online applications open":"Online applications closed"}
        </span>
        <span>{rows.length} {rows.length===1?"application":"applications"} · {rows.filter(r=>r.status==="waitlisted").length} waiting</span>
      </div>}
    </header>
    <nav aria-label="Student admissions" className="grid grid-cols-2 gap-1 rounded-xl border bg-card p-1.5 @min-[44rem]/admissions:flex @min-[44rem]/admissions:flex-wrap">
      {["Register","New application","Online intake",...(admin?["Admission registers","Applicant settings"]:[])].map(t=>
        <Button key={t} className="min-h-11 h-auto whitespace-normal px-2 text-xs min-[380px]:text-sm sm:px-4" variant={tab===t?"default":"ghost"} aria-pressed={tab===t} onClick={()=>{setTab(t);if(t==="Register")select("");setNotice("")}}>{t}</Button>)}
      <Button asChild variant="outline" className="h-10 @min-[44rem]/admissions:ml-auto"><Link href="/dashboard/students/admissions">Transfers</Link></Button>
    </nav>
    {error&&<p role="alert">{error} <Button variant="link" onClick={()=>refresh(v=>v+1)}>Retry</Button></p>}
    {notice&&!app&&<p role="status" className="rounded-lg bg-muted p-3">{notice}</p>}
    {options&&admin&&tab==="Applicant settings"&&<FormDialog title="Applicant settings" onDismiss={()=>setTab("Register")}><ApplicantSettings school={school}/></FormDialog>}
    {options&&admin&&tab==="Admission registers"&&<FormDialog title="Admission registers" onDismiss={()=>setTab("Register")} feedback={notice}>
      <RegisterEditor write={write} school={school} options={options} save={o=>{setOptions(o);setNotice("Register saved.")}}/>
    </FormDialog>}
    {options&&tab==="Online intake"&&<FormDialog title="Online intake" onDismiss={()=>setTab("Register")} feedback={notice}><Settings write={write} school={school} options={options} admin={admin} save={o=>{setOptions(o);setNotice("Intake settings saved.")}}/></FormDialog>}
    {options&&tab==="New application"&&<FormDialog title="New application" onDismiss={()=>setTab("Register")}><AdmissionForm write={write} options={options} school={school}
      received={id=>{setTab("Register");select(id);filterBy("");setSearch("");update("Application received.")}}/></FormDialog>}
    {options&&tab==="Register"&&<div className="space-y-4">
      {app?<FormDialog title="Review application" onDismiss={()=>{setReturnTo(app.id);select("")}} feedback={notice} feedbackRef={reviewResult}>
        <Review key={app.id} app={app} reviewer={reviewer} deny={deny} school={school} admin={admin} options={options} update={update}
          replace={current=>{
            if(current.status!==app.status)changedApplication.current=current.id
            setRows(rows=>rows.map(row=>row.id===current.id?current:row))
          }}/></FormDialog>:
      <section className={panel+" @container/register self-start"}>
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="mr-auto text-lg font-semibold">Application register</h2>
          <div className="grid w-full min-w-0 gap-3 @min-[32rem]/register:grid-cols-[minmax(0,1fr)_13rem] @min-[56rem]/register:w-[38rem]">
            <div className="relative min-w-0">
              <Search aria-hidden className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"/>
              <Input ref={searchBox} className="h-11 pl-9" type="search" aria-label="Search applications" placeholder="Learner, guardian or reference" value={search} onChange={e=>{setSearch(e.target.value);select("")}}/>
            </div>
            <select className={control+" h-11 truncate"} aria-label="Application status" value={filter} onChange={e=>{filterBy(e.target.value);select("")}}>
          <option value="">All statuses</option>{statuses.map(s=><option key={s} value={s}>{s==="waitlisted"?"Waiting list · oldest application first":title(s)}</option>)}
            </select>
          </div>
        </div>
        {!visible.length&&<div className="flex flex-col items-center justify-center gap-3 border-t px-2 py-10 text-center sm:py-14">
          <span className="rounded-2xl bg-secondary p-4 text-primary"><Inbox size={30} aria-hidden/></span>
          <div>
            <h3 className="text-lg font-semibold">{rows.length?"No matching applications":"No applications received yet"}</h3>
            <p className="mt-1 text-muted-foreground">{rows.length?"Try another name or status.":"Applications will appear here when they are submitted."}</p>
          </div>
          {rows.length?<Button variant="outline" onClick={()=>{filterBy("");setSearch("")}}>Clear filters</Button>:
            <Button onClick={openForm}><Plus/>Start an application</Button>}
        </div>}
        {split&&<div className="max-h-[55vh] space-y-2 overflow-y-auto">
          {visible.map((r,i)=><button type="button" key={r.id} ref={r.id===returnTo?reviewButton:undefined} onClick={()=>{select(r.id);setNotice("")}}
            className={"block w-full break-words rounded-xl border p-3 text-left "+(selected===r.id?"border-primary bg-muted":"hover:bg-muted")}>
            <strong>{filter==="waitlisted"&&!search?"#"+(i+1)+" · ":""}{r.applicant_first_name} {r.applicant_last_name}</strong>
            <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground"><span className="rounded-md bg-secondary px-2 py-1 font-medium text-secondary-foreground capitalize">{title(r.status)}</span>{r.created_at?.slice(0,10)} · {r.intake?.academic_year} {r.intake?.register_name}</p>
          </button>)}
        </div>}
      </section>}
    </div>}
  </main>
}

function Settings({school,options,admin,save,write}:{write:StaffWrite,school:string,options:Intake,admin:boolean,save:(o:Intake)=>void}){
  const [list,setList]=useState(options.checklist.join("\n"))
  const [year,setYear]=useState(options.year?.id??(options.years.length===1?options.years[0].id:""))
  const [enabled,setEnabled]=useState(options.enabled)
  const [error,setError]=useState("")
  const [busy,setBusy]=useState(false)
  const link=window.location.origin+"/apply?school="+school
  async function submit(source:HTMLButtonElement){
    if(busy)return
    setBusy(true)
    try{
      const checklist=list.split("\n").map(v=>v.trim()).filter(Boolean)
      const data=await write<Intake>(source,"intake",{school_id:school,academic_year_id:year||null,enabled,checklist,revision:options.revision})
      if(!data)return
      save(data);setError("")
    }catch(e){setError(failure(e))}finally{setBusy(false)}
  }
  return <fieldset className={panel}>
    <h2 className="text-lg font-semibold">Online applications</h2>
    <p>Grades come from this school’s classes. Checklist changes apply to new applications only.</p>
    <label className="block">Academic year
      <select className={control} value={year} disabled={!admin||busy} onChange={e=>setYear(e.target.value)}>
        <option value="">Choose an academic year</option>
        {options.years.map(y=><option key={y.id} value={y.id}>{y.name} · {y.start} – {y.end}</option>)}
      </select>
    </label>
    <p>{options.years.length?"New applications keep the selected year. Future places are reserved until the year starts.":"Add an academic year under School Configurations before opening applications."}</p>
    <label className="block">Required documents · one per line, up to four
      <textarea className={control} rows={5} disabled={!admin||busy} value={list} onChange={e=>setList(e.target.value)}/></label>
    <label className="flex gap-2"><input disabled={!admin||busy} type="checkbox" checked={enabled} onChange={e=>setEnabled(e.target.checked)}/>Open the general intake</label>
    {admin&&<Button disabled={busy||(enabled&&!year)} onClick={e=>submit(e.currentTarget)}>Save intake settings</Button>}
    {error&&<p role="alert" className="text-destructive">{error}</p>}
    {options.enabled&&options.year&&<label className="block">General application link<Input readOnly value={link} onClick={e=>e.currentTarget.select()}/></label>}
  </fieldset>
}

function Review({app,school,admin,options,update,replace,reviewer,deny}:{app:Application,reviewer:string,deny:(value:true)=>void,school:string,admin:boolean,options:Intake,update:(s:string)=>void,replace:(current:Application)=>void}){
  const {verifySchoolSession}=useSchoolWorkspace()
  const panelRef=useRef<HTMLFieldSetElement>(null)
  type PendingReview = "Decision" | "Placement"
  const [unconfirmed,setUnconfirmed]=useState<PendingReview | null>(null)
  const retryStatus=useRef<HTMLButtonElement>(null)
  const [docs,setDocs]=useState<Evidence[]>([])
  const [place,setPlace]=useState<Placement>()
  const [reason,setReason]=useState("")
  const [verified,confirm]=useState(false)
  const [eligibilityReviewed, setEligibilityReviewed] = useState(false)
  const flagged = app.intake?.review_questions ?? []
  const [room,setRoom]=useState("")
  const [error,setError]=useState("")
  const [busy,setBusy]=useState(false)
  const [tick,reload]=useState(0)
  const [documentStatus,setDocumentStatus]=useState("")
  const reloadButton=useRef<HTMLButtonElement>(null)
  const reloadMessage=useRef<HTMLParagraphElement>(null)
  const userReload=useRef(false)
  const staleDecision=useRef(false)
  useEffect(()=>{
    if(unconfirmed&&!busy)retryStatus.current?.focus()
  },[unconfirmed,busy])
  useEffect(()=>{
    if(error&&!busy&&staleDecision.current){
      staleDecision.current=false
      reloadButton.current?.focus()
    }
  },[error,busy])
  const [setup,setSetup]=useState("")
  const file=root+"/file/"+app.id
  const allocation=root+"/placement/"+app.id
  useEffect(()=>{
    if(!app.intake)return
    const c=new AbortController()
    const opts={headers:{...headers(school),"X-Tutor-Expected-Reviewer":reviewer,"X-Tutor-Expected-Actor":reviewer},
      signal:c.signal,skipAuthRefresh:true}
    Promise.all([api.get<Evidence[]>(file,opts),
      api.get<Placement>(allocation,opts)]).then(([d,p])=>{
      if(c.signal.aborted)return
      if(d.headers["x-tutor-user-id"]!==reviewer||p.headers["x-tutor-user-id"]!==reviewer){
        deny(true)
        return
      }
      setDocs(d.data)
      setPlace(p.data)
      if(userReload.current){
        userReload.current=false
        setBusy(false)
        setDocumentStatus("Documents reloaded. Review the current files before deciding.")
      }
    }).catch(e=>{
      if(c.signal.aborted)return
      if(isAxiosError(e)&&[401,403].includes(e.response?.status??0)){
        deny(true)
        return
      }
      if(userReload.current){
        userReload.current=false
        setBusy(false)
        staleDecision.current=true
        setDocumentStatus("")
      }
      setError(failure(e))
    })
    return ()=>c.abort()
  },[school,app.intake,file,allocation,tick,reviewer,deny])
  async function run(source:HTMLElement,fn:()=>Promise<string>,documentWrite=false){
    // Lock before the asynchronous identity check. A double activation can
    // otherwise enter two preflights while the first one is still pending.
    const original=panelRef.current
    if(busy||!reviewer||!original||!original.isConnected||document.hidden)return
    setBusy(true);setError("");setDocumentStatus("")
    try{
      if(!(await verifySchoolSession(source))||!original.isConnected||
        original!==panelRef.current||document.hidden)return
      const text=await fn();if(text){update(text);reload(i=>i+1);setReason("");confirm(false);setEligibilityReviewed(false);setRoom("")}
    }
    catch(e){
      const code=isAxiosError(e)?e.response?.status:undefined
      if(code===401||code===403){deny(true);return}
      const lost=documentWrite&&(!code||code===408||code>=500)
      if(app.intake && (lost||[404,409].includes(code??0))){
        staleDecision.current=true
        setDocs([])
        confirm(false)
        setEligibilityReviewed(false)
      }
      setError(lost?"Document change unconfirmed. Reload documents to check what was saved.":failure(e))
    }finally{setBusy(false)}
  }
  const config={headers:{...headers(school),"X-Tutor-Expected-Actor":reviewer},skipAuthRefresh:true}
  const reviewConfig={...config,headers:{...config.headers,"X-Tutor-Expected-Reviewer":reviewer}}
  async function readApplication(action:PendingReview,conflict?:string){
    // Confirm only the saved state. A lost reply cannot identify who placed the learner
    // or recover a private guardian invitation.
    // Keep all writes unavailable if the status read also fails.
    setDocs([]);confirm(false);setEligibilityReviewed(false);setSetup("");setRoom("");setPlace(undefined)
    try{
      const {data,headers:responseHeaders}=await api.get<Application>(root+"/applications/"+app.id,
        {...config,headers:{...config.headers,"Cache-Control":"no-cache"}})
      if(data.id!==app.id||responseHeaders["x-tutor-user-id"]!==reviewer){
        window.location.reload()
        return ""
      }
      replace(data)
      setUnconfirmed(null)
      if(conflict&&data.status==="accepted")return conflict
      if(action==="Placement"&&data.status==="enrolled")
        return "The register shows this learner as enrolled. Check the class and start date before renewing any pending guardian link."
      return "The register shows this application as "+title(data.status)+". Review it before taking further action."
    }catch(e){
      if(isAxiosError(e)&&[401,403].includes(e.response?.status??0)){
        deny(true)
        return ""
      }
      setUnconfirmed(action)
      return ""
    }
  }
  async function download(d:Evidence){
    const panel=panelRef.current
    const {data,headers:reply}=await api.get<Blob>(file+"/"+d.id,{...reviewConfig,responseType:"blob"})
    if(!panel?.isConnected||panel!==panelRef.current||document.hidden)return ""
    if(reply["x-tutor-user-id"]!==reviewer||!(await verifySchoolSession())){
      deny(true)
      return ""
    }
    if(!panel.isConnected||panel!==panelRef.current||document.hidden)return ""
    const a=document.createElement("a")
    a.href=URL.createObjectURL(data);a.download="document-"+d.id+"."+d.kind;a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),30000)
    return ""
  }
  async function decide(status:string){
    const accepting = status === "accepted"
    const {data}=await api.put<Application>(root+"/applications/"+app.id+"/decision",{
      status,expected_reviewer:reviewer,expected_status:app.status,
      reviewed_document_ids: accepting && app.intake ? docs.map(doc => doc.id) : undefined,
      eligibility_reviewed: accepting && eligibilityReviewed,
      verified_guardian: accepting && admin && verified,
      ...(reason?{notes:reason}:{})
    },config).catch(e=>{
      const code=isAxiosError(e)?e.response?.status:undefined
      if(!code||code>=500||[401,403,408,412].includes(code))return {data:null}
      throw e
    })
    if(!data)return readApplication("Decision")
    replace(data)
    return data.status==="waitlisted"?"Added to the waiting list. Review again when a place opens.":"Application "+title(data.status)+"."
  }
  async function enrol(){
    let conflict:string|undefined
    const {data}=await api.post<Placement>(allocation,{
      school_id:school,verified_guardian:verified,class_id:room||null
    },reviewConfig).catch(e=>{
      const code=isAxiosError(e)?e.response?.status:undefined
      if(code===409)conflict=failure(e)
      if(!code||code>=500||[401,403,408,409].includes(code))return {data:null}
      throw e
    })
    if(!data)return readApplication("Placement",conflict)
    if(data.status==="waitlisted"){
      replace({...app,status:"waitlisted"})
      return "No remaining seats. Added to the waiting list."
    }
    if(data.status!=="enrolled")return readApplication("Placement")
    replace({...app,status:"enrolled"})
    setPlace({number:data.number,room:data.room,start:data.start,scheduled:data.scheduled})
    setSetup(data.setup??"")
    return (data.scheduled?"Place reserved from "+data.start+" in ":"Enrolled in ")+data.room+" · "+data.number+(data.setup?"":" · Existing guardian linked.")
  }
  async function renewInvitation(){
    if(!place?.invite_expires)return ""
    try{
      const {data}=await api.post<{setup:string}>(allocation+"/renew",{},{
        ...reviewConfig,headers:{...reviewConfig.headers,"X-Tutor-Invite-Expires":place.invite_expires}
      })
      setSetup(data.setup)
      return "Previous unused link cancelled. Deliver the new link privately."
    }catch(e){
      const code=isAxiosError(e)?e.response?.status:undefined
      const uncertain=!code||code===408||code>=500
      if(!uncertain&&code!==409&&code!==412)throw e
      // A response can disappear after rotation. Recheck eligibility without
      // replaying the write or trying to recover a private link from the server.
      setPlace(undefined)
      reload(i=>i+1)
      setDocumentStatus(uncertain
        ?"Link renewal unconfirmed. Do not use the previous link. Check the placement before requesting a new link."
        :"The invitation changed. Check with the other administrator before renewing a pending link.")
      requestAnimationFrame(()=>reloadMessage.current?.focus())
      return ""
    }
  }
  const decisionHint=useId()
  const reviewing=["submitted","under_review","waitlisted"].includes(app.status)
  const ready=!app.intake || (docs.length>0&&docs.every(d=>d.status==="verified"))
  const needsReview=flagged.length>0&&!eligibilityReviewed
  const guidance=!ready?"Verify all supporting documents first.":needsReview?
    "Check the flagged answers and confirm eligibility first.":
    "Acceptance and placement are separate steps."
  if(unconfirmed)return <fieldset ref={panelRef} disabled={busy} className={panel}>
    <p id="decision-unconfirmed" role="alert">{unconfirmed} unconfirmed. Reload the current application before continuing.</p>
    <Button ref={retryStatus} type="button" aria-describedby="decision-unconfirmed" onClick={e=>run(e.currentTarget,()=>readApplication(unconfirmed))}>Reload application</Button>
  </fieldset>
  return <fieldset ref={panelRef} disabled={busy} className={panel}>
    <h2 className="break-words text-xl font-semibold">{app.applicant_first_name} {app.applicant_last_name}</h2>
    <p className="break-all text-xs text-muted-foreground">{app.id}</p>
    <p>{app.intake?.academic_year||place?.year} {place?.start&&(" · "+(place.scheduled?"Place reserved from ":"Enrolment start ")+place.start)}</p>
    <p>{app.date_of_birth} · {options.grades.find(g=>g.id===app.desired_grade_id)?.name} · {title(app.status)}</p>
    <p className="break-all">{app.guardian_name} · {app.guardian_phone} · {app.guardian_email}</p>
    {app.intake?.register_name&&<section className="space-y-2 rounded-xl border p-3 [overflow-wrap:anywhere]">
      <h3 className="font-semibold">{app.intake.register_name}</h3>
      {app.intake.definition?.questions.map((q,i)=><p key={i}><strong>{q.label}</strong>{flagged.includes(i)&&<span className="ml-2 text-sm font-medium">Flagged for review</span>}<br/>{app.intake?.answers?.[i]||"—"}</p>)}
    </section>}
    {app.notes&&<p className="break-words">{app.notes}</p>}
    {app.status==="accepted"&&app.intake?.offer_until&&<p>Respond before {new Date(app.intake.offer_until).toLocaleString()} (your time)</p>}
    {app.status!=="withdrawn"&&app.status!=="enrolled"&&<label className="block">Review note or reason for rejection<Input value={reason} maxLength={300} onChange={e=>setReason(e.target.value)}/></label>}
    {app.intake&&<p role="status" aria-atomic="true" tabIndex={-1} ref={reloadMessage}
      className="empty:hidden rounded-lg bg-secondary p-3 focus-visible:ring-2">{documentStatus}</p>}
    <TaskViews key={app.status} label="Application review" tasks={[
      { label: "Decision", icon: "review", available: Boolean(app.status!=="enrolled"&&app.status!=="withdrawn"), content: <>
        {reviewing && flagged.length > 0 && <label className="flex items-start gap-2 rounded-xl border p-3">
          <input type="checkbox" checked={eligibilityReviewed} onChange={e=>setEligibilityReviewed(e.target.checked)}/>
          I reviewed the flagged answers and confirmed the learner meets this register’s requirements.
        </label>}
        {admin&&app.intake&&reviewing&&ready&&<label className="flex items-start gap-2 rounded-xl bg-secondary p-3">
          <input type="checkbox" checked={verified} onChange={e=>confirm(e.target.checked)}/>
          I verified the learner’s identity, the guardian’s authority and their email. Allow this guardian to accept or decline online and enrol automatically on acceptance.
        </label>}
        {reviewing&&<p id={decisionHint} className="text-sm text-muted-foreground">{guidance}</p>}
        <div className="flex flex-wrap gap-2" role="group" aria-label="Application decision">
          {app.status!=="enrolled"&&app.status!=="under_review"&&<Button variant="outline" onClick={e=>run(e.currentTarget,()=>decide("under_review"))}>Review</Button>}
          {reviewing&&<>
            <Button aria-describedby={decisionHint} disabled={!ready||needsReview} onClick={e=>run(e.currentTarget,()=>decide("accepted"))}>Approve</Button>
            {app.status!=="waitlisted"&&<Button variant="outline" onClick={e=>run(e.currentTarget,()=>decide("waitlisted"))}>Waitlist</Button>}
            <Button disabled={!reason.trim()} variant="outline" onClick={e=>run(e.currentTarget,()=>decide("rejected"))}>Reject application</Button>
          </>}
        </div>
      </> },
      { label: "Interview", icon: "calendar", available: Boolean(app.intake&&reviewing), content: <Interview school={school} id={app.id} meeting={app.intake?.interview} update={update}/> },
      { label: "Documents", icon: "document", available: Boolean(app.intake), content: <>
        {app.intake&&<h3 className="font-semibold">Supporting documents</h3>}
        {docs.map(d=><div key={d.id} className="space-y-2 rounded-lg border p-3">
          <p className="break-words">{d.label} · {d.status} {d.reason}</p>
          <div className="flex flex-wrap gap-2"><Button size="sm" variant="outline" onClick={e=>run(e.currentTarget,()=>download(d))}>Download</Button>
            {reviewing&&["verified","rejected"].map(status=><Button key={status} size="sm" variant="outline" disabled={status==="rejected"&&!reason.trim()}
              onClick={e=>run(e.currentTarget,async()=>{await api.put(file+"/"+d.id,{status,reason,expected_status:d.status},reviewConfig);return "Document "+status+"."},true)}>{status==="verified"?"Verify":"Reject document"}</Button>)}</div>
          {reviewing&&d.status==="rejected"&&<label className="block">Upload replacement
            <Input type="file" accept=".pdf,.jpg,.jpeg,.png" onChange={e=>{
              const f=e.target.files?.[0];if(!f)return
              const body=new FormData();body.append("document",f)
              run(e.currentTarget,async()=>{await api.post(file+"/"+d.id,body,reviewConfig);return "Replacement ready for review."},true)
            }}/></label>}
        </div>)}
      </> },
      { label: "Placement and guardian", icon: "people", available: Boolean(app.status==="accepted"||app.status==="enrolled"), content: <>
        {app.status==="accepted"&&app.intake&&admin&&<>
          <label className="block">Class allocation<select className={control} value={room} onChange={e=>setRoom(e.target.value)}>
            <option value="">Automatic · least populated available class</option>
            {place?.rooms?.map(r=><option key={r.id} value={r.id}>{r.name} · {r.free} free</option>)}</select></label>
          <label className="flex items-start gap-2"><input type="checkbox" checked={verified} onChange={e=>confirm(e.target.checked)}/>
            I verified this learner’s identity, the guardian’s authority and their email address for family access.</label>
          <Button disabled={!verified || !ready} onClick={e=>run(e.currentTarget,enrol)}>Enrol &amp; link guardian</Button>
        </>}
        {app.status==="accepted"&&!admin&&<p>The guardian can respond online if access was verified at approval. Otherwise contact a school administrator.</p>}
        {app.status==="accepted"&&!app.intake&&<p>This earlier application requires linking an existing learner.</p>}
        {place?.number&&<p>{place.number} · {place.room}{place.scheduled&&place.start&&" · Starts "+place.start}</p>}
        {app.status==="enrolled"&&app.intake&&admin&&place?.invite_expires&&!setup&&
          <Button variant="outline" onClick={e=>run(e.currentTarget,renewInvitation)}>Renew pending guardian link</Button>}
      </> },
    ]}/>
        {setup&&<label className="block rounded-lg bg-muted p-3">Private guardian setup link · expires in 24 hours. Copy now and deliver only to the verified guardian.
      <Input readOnly value={setup} onClick={e=>e.currentTarget.select()}/></label>}
    {error&&<p role="alert" className="text-destructive"><span id="review-error">{error}</span>
      {app.intake && <Button ref={reloadButton} aria-describedby="review-error" type="button" variant="link" onClick={()=>{
        userReload.current=true
        setBusy(true)
        setDocumentStatus("Reloading documents…")
        requestAnimationFrame(()=>reloadMessage.current?.focus())
        setDocs([]);confirm(false);setEligibilityReviewed(false);setError("");reload(i=>i+1)
      }}>Reload documents</Button>}
    </p>}
  </fieldset>
}
