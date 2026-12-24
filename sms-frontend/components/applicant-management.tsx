"use client"

import {useEffect,useState} from "react"
import {Input} from "./ui/input"
import {Button} from "./ui/button"
import {failure} from "./school-services"
import api from "@/lib/axios-setup"
import {root,panel} from "./admission-form"

type Rules={revision:number,school_id:string,portal:boolean,withdrawals:boolean,interviews:boolean,
  draft_days:number|null,pass_mark:number|null,offer_days:number|null}
type Options={venues:string[],confirmed:boolean,rules:Rules,zone:string,actor:string,panel:{id:string,name:string}[]}
export type Meeting={id:string,venue:string,start:string,minutes:number,zone:string,panel:string[],scores:Record<string,number>}
const base=root+"/applicant"

function useOptions(school:string){
  const [data,set]=useState<Options>()
  const [error,fail]=useState("")
  useEffect(()=>{
    const c=new AbortController()
    api.get<Options>(base+"/settings",{headers:{"X-School-ID":school},signal:c.signal})
      .then(r=>{if(!c.signal.aborted&&r.data.rules.school_id===school)set(r.data)})
      .catch(e=>{if(!c.signal.aborted)fail(failure(e))})
    return ()=>c.abort()
  },[school])
  return {data,error}
}

export function ApplicantSettings({school}:{school:string}){
  const {data,error}=useOptions(school)
  const [draft,set]=useState<Rules>()
  const [message,tell]=useState("")
  const [busy,wait]=useState(false)
  if(!data)return <p>{error||"Loading school settings…"}</p>
  const r=draft??data.rules
  function change(v:Partial<Rules>){set({...r,...v});tell("")}
  return <form className="space-y-4 text-sm" onSubmit={async e=>{
    e.preventDefault()
    wait(true)
    try{
      const result=await api.put<Rules>(base+"/settings",r,{headers:{"X-School-ID":school}})
      set(result.data);tell("Applicant settings saved for this school.")
    }catch(e){tell(failure(e))}finally{wait(false)}
  }}>
    <fieldset disabled={busy} className="min-w-0 space-y-4">
      <section className={panel}>
        <label className="flex gap-2 font-semibold"><input type="checkbox" checked={r.portal} onChange={e=>change({portal:e.target.checked,withdrawals:false,draft_days:null})}/> Email-verified applicant portal</label>
        {r.portal&&<>
          <label className="block">Days to keep a draft after saving<Input type="number" min={1} max={365} placeholder="Drafts off" value={r.draft_days??""} onChange={e=>change({draft_days:e.target.value?Number(e.target.value):null})}/></label>
          <label className="flex gap-2"><input type="checkbox" checked={r.withdrawals} onChange={e=>change({withdrawals:e.target.checked})}/> Allow withdrawal before an offer is made</label>
        </>}
      </section>
      <section className={panel}>
        <label className="flex gap-2 font-semibold"><input type="checkbox" checked={r.interviews} onChange={e=>change({interviews:e.target.checked,pass_mark:null})}/> Admission interviews</label>
        {r.interviews&&<label className="block">Required panel average (%)<Input type="number" min={0} max={100} placeholder="Interviews optional" value={r.pass_mark??""} onChange={e=>change({pass_mark:e.target.value?Number(e.target.value):null})}/></label>}
        <p>A pass mark requires every panel member to score before approval. It applies to pending applications too.</p>
      </section>
      <label className="block">Days to respond to new verified online offers<Input type="number" min={1} max={365} placeholder="No expiry" value={r.offer_days??""} onChange={e=>change({offer_days:e.target.value?Number(e.target.value):null})}/></label>
      <p>Existing deadlines stay unchanged. Expired offers return to staff for review.</p>
      <Button disabled={!draft}>Save applicant settings</Button>
    </fieldset>
    <p role="status">{message}</p>
  </form>
}

export function Interview({school,id,meeting,update}:{school:string,id:string,meeting?:Meeting,update:(msg:string)=>void}){
  const {data,error}=useOptions(school)
  const [busy,wait]=useState(false)
  const [problem,fail]=useState("")
  const [edit,set]=useState(false)
  if(!data)return <p>{error||"Loading…"}</p>
  if(!data.rules.interviews)return <p>Interviews are off for this school.</p>
  async function send(path:string,body:object){
    wait(true);fail("")
    try{
      await api.put(base+"/"+path+"/"+id,body,{headers:{"X-School-ID":school}})
      set(false)
      update(path==="score"?"Score saved.":"Interview scheduled. Guardian notification queued.")
    }catch(e){fail(failure(e))}finally{wait(false)}
  }
  return <section className="space-y-4 text-sm">
    {problem&&<p role="alert">{problem}</p>}
    {meeting&&!edit?<div className="space-y-3">
      <p className="break-words">{meeting.start} ({meeting.zone}) · {meeting.minutes} minutes · {meeting.venue}</p>
      {meeting.panel.map(k=><p key={k}>{data.panel.find(m=>m.id===k)?.name??"Former member"} · {meeting.scores[k]??"Awaiting score"}</p>)}
      {meeting.panel.includes(data.actor)&&<form className="space-y-2" onSubmit={e=>{
        e.preventDefault();void send("score",{interview:meeting.id,score:Number(new FormData(e.currentTarget).get("score"))})
      }}>
        <label>Your score (%)<Input name="score" type="number" required min={0} max={100} defaultValue={meeting.scores[data.actor]}/></label>
        <Button disabled={busy}>Save score</Button>
      </form>}
      <Button disabled={busy} variant="outline" onClick={()=>set(true)}>Reschedule</Button>
    </div>:<form className="space-y-3" onSubmit={e=>{
      e.preventDefault()
      const f=new FormData(e.currentTarget)
      void send("interview",{start:f.get("start"),minutes:Number(f.get("minutes")),venue:f.get("venue"),panel:f.getAll("panel")})
    }}>
      {meeting&&<p>Rescheduling replaces the previous scores and notifies the guardian.</p>}
      <label className="block">Start ({data.zone})<Input name="start" type="datetime-local" required/></label>
      <label className="block">Duration in minutes<Input required name="minutes" type="number" min={1} max={1440}/></label>
      <label className="block">Venue{data.confirmed?<select name="venue" required className="block w-full rounded-lg border bg-background p-3">
        <option value="">Choose a confirmed room</option>{data.venues.map(v=><option key={v}>{v}</option>)}
      </select>:<><Input name="venue" list="interview-venues" required maxLength={120}/>
        <datalist id="interview-venues">{data.venues?.map(v=><option key={v} value={v}/>)}</datalist></>}</label>
      <fieldset><legend>Interview panel</legend>{data.panel.map(person=><label className="flex min-h-11 items-center gap-2" key={person.id}>
        <input name="panel" type="checkbox" value={person.id}/>{person.name}
      </label>)}</fieldset>
      <Button disabled={busy}>Schedule interview</Button>
      {meeting&&<Button type="button" variant="ghost" onClick={()=>set(false)}>Cancel</Button>}
    </form>}
  </section>
}
