"use client"

import {useEffect,useState} from "react"
import api from "@/lib/axios-setup"
import {Button} from "@/components/ui/button"
import {Input} from "@/components/ui/input"
import {failure} from "./school-services"
import {AdmissionForm,panel,root,type Intake} from "./admission-form"
import {ApplicationTracker} from "./application-tracker"

type Options={portal:boolean,draft_days:number|null,withdrawals:boolean,name:string}
type Fields=Record<string,string>
type Draft={id:string,revision:number,expires:string,data:{register_id:string|null,intake_revision:number,fields:Fields}}
type Session={email:string,token:string}
type Entry={id:string,status:string,register:string|null,year:string,deadline:string|null,interview:{start?:string,venue?:string,minutes?:number,zone?:string}}
type Home={drafts:Draft[],applications:Entry[]}
export type DraftAccess=Session & {days:number,draft?:Draft,finish:()=>void}

export function ApplicantPortal({school,options,error,initial}:{school:string,options?:Intake,error:string,initial?:string}){
  const base=root+"/applicant/"+school
  const [policy,set]=useState<Options>()
  const [view,show]=useState<"form"|"portal">("form")
  const [email,address]=useState("")
  const [sent,request]=useState(false)
  const [code,enter]=useState("")
  const [session,sign]=useState<Session>()
  const [home,load]=useState<Home>()
  const [draft,resume]=useState<Draft>()
  const [busy,wait]=useState(false)
  const [problem,fail]=useState("")
  const [confirm,ask]=useState("")
  const [key,reset]=useState(0)
  useEffect(()=>{
    const c=new AbortController()
    api.get<Options>(base+"/options",{signal:c.signal,skipAuthRefresh:true}).then(r=>{if(!c.signal.aborted)set(r.data)}).catch(()=>{})
    return ()=>c.abort()
  },[base])
  async function run(fn:()=>Promise<void>){
    wait(true);fail("")
    try{await fn()}catch(e){fail(failure(e))}finally{wait(false)}
  }
  function headers(s:Session){
    return {headers:{"X-Applicant-Session":s.token},skipAuthRefresh:true}
  }
  async function refresh(s:Session){
    load((await api.get<Home>(base+"/home",headers(s))).data)
    ask("")
  }
  function open(){
    show("portal")
    if(session)void run(()=>refresh(session))
  }
  function edit(d?:Draft){
    resume(d);reset(n=>n+1);fail("");show("form")
  }
  function exit(){
    if(session)void api.post(base+"/logout",{},headers(session)).catch(()=>{})
    load(undefined);sign(undefined);request(false);address("");enter("");ask("");edit()
  }
  const access=session&&policy?.draft_days?{...session,days:policy.draft_days,draft,finish:open}:undefined
  const match=draft?.data.register_id?options?.registers?.find(r=>r.id===draft.data.register_id):options
  return <div className="space-y-4">
    {policy?.portal&&<div className="flex flex-wrap items-center gap-2">
      <Button variant={view==="form"?"default":"outline"} onClick={()=>show("form")}>Application</Button>
      <Button variant={view==="portal"?"default":"outline"} onClick={open}>Applicant portal</Button>
      {session?<Button variant="ghost" onClick={exit} disabled={busy}>Sign out</Button>:
        policy.draft_days&&<span className="text-sm">Sign in before starting to save a draft.</span>}
    </div>}
    {problem&&<p className="text-destructive" role="alert">{problem}</p>}
    <div hidden={view!=="form"}>
      {draft&&match?.revision!==draft.data.intake_revision?<section className={panel}>
        <p>This intake has changed or closed. Your saved answers have not been transferred.</p>
        <Button onClick={()=>edit()}>Start a new application</Button>
      </section>:options?<AdmissionForm key={key} school={school} options={options} access={access}
        initial={draft?draft.data.register_id??"":initial}/>:<p className={panel}>{error||"Checking admissions…"}</p>}
    </div>
    {view==="portal"&&<section className={panel}>
      <h2 className="text-xl font-bold">{policy?.name} · Applicant portal</h2>
      {!session?<form className="max-w-md space-y-4" onSubmit={e=>{
        e.preventDefault()
        void run(async()=>{
          if(!sent){await api.post(base+"/code",{email});request(true);return}
          const s=(await api.post<Session>(base+"/verify",{email,code})).data
          sign(s);enter("");await refresh(s)
        })
      }}>
        <label className="block">Guardian email<Input type="email" required value={email} disabled={sent} onChange={e=>address(e.target.value)}/></label>
        {sent&&<label className="block">Check your email for a sign-in code valid for 15 minutes.
          <Input autoComplete="one-time-code" required value={code} onChange={e=>enter(e.target.value)}/></label>}
        <Button disabled={busy}>{sent?"Verify email":"Email sign-in code"}</Button>
        {sent&&<Button disabled={busy} type="button" variant="ghost" onClick={()=>{request(false);enter("")}}>Start again</Button>}
      </form>:<>
        <p className="break-all">{session.email} · Sign out when finished.</p>
        <div className="flex flex-wrap gap-2">
          {options&&<Button disabled={busy} onClick={()=>edit()}>New application</Button>}
          <Button variant="outline" disabled={busy} onClick={open}>Refresh</Button>
        </div>
        {home&&<>
          <h3 className="font-semibold">Saved drafts</h3>
          {!home.drafts.length&&<p>No saved drafts.</p>}
          {home.drafts.map(d=><article key={d.id} className={panel}>
            <p className="break-words">{d.data.fields.applicant_first_name||"Unnamed learner"} {d.data.fields.applicant_last_name} · Expires {new Date(d.expires).toLocaleString()}</p>
            <div className="flex flex-wrap gap-2">
              {options&&policy?.draft_days&&<Button disabled={busy} onClick={()=>edit(d)}>Resume draft</Button>}
              <Button disabled={busy} variant="outline" onClick={()=>confirm!==d.id?ask(d.id):run(async()=>{
                await api.delete(base+"/draft/"+d.id+"?revision="+d.revision,headers(session))
                if(draft?.id===d.id){resume(undefined);reset(n=>n+1)}
                await refresh(session)
              })}>{confirm===d.id?"Confirm deletion":"Remove draft"}</Button>
              {confirm===d.id&&<Button variant="ghost" onClick={()=>ask("")}>Cancel</Button>}
            </div>
          </article>)}
          <h3 className="font-semibold">Submitted applications</h3>
          {!home.applications.length&&<p>No submissions for this email.</p>}
          {home.applications.map(a=><article key={a.id} className={panel+" [overflow-wrap:anywhere]"}>
            <strong>{a.register||"General intake"} · {a.year} · {a.status.replaceAll("_"," ")}</strong>
            <p>{a.id}</p>
            {a.interview.start&&<p>Interview · {a.interview.start} ({a.interview.zone}) · {a.interview.venue} · {a.interview.minutes} minutes</p>}
            {a.deadline&&<p>Respond before {new Date(a.deadline).toLocaleString()} (your time)</p>}
            <div className="flex flex-wrap gap-2">
              <ApplicationTracker school={school} reference={a.id} email={session.email}/>
              {policy?.withdrawals&&["submitted","under_review","waitlisted"].includes(a.status)&&
                <Button disabled={busy} variant="outline" onClick={()=>confirm!==a.id?ask(a.id):run(async()=>{
                  await api.post(base+"/withdraw/"+a.id,{},headers(session));await refresh(session)
                })}>{confirm===a.id?"Confirm withdrawal":"Withdraw"}</Button>}
              {confirm===a.id&&<Button variant="ghost" onClick={()=>ask("")}>Cancel</Button>}
            </div>
          </article>)}
        </>}
      </>}
    </section>}
  </div>
}
