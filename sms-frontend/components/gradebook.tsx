"use client"

import {useEffect,useState} from "react"
import {toast} from "sonner"
import type {AcademicTerm} from "@/api/academic"
import api from "@/lib/axios-setup"
import {field,config,muted,panel,Load} from "./portal-controls"
import {FormDialog} from "./ui/form-dialog"
import {Button} from "./ui/button"
import {failure} from "./school-services"
import {RecordTable} from "./record-table"

const base="/api/academic/gradebook"
type Mark={id:string,name:string,number:string,saved:boolean,score:string,state:string,remarks:string,source?:string,linked?:string}
type History={id:string,actor:string,created:string,kind:string,note:string,change?:{number:string,before:string,after:string}}
type Review={mode:string,version:string|null,overrides:boolean,locked:boolean,sheet:Mark[],history:History[],status:string}
type Exam={id:string,title:string,max_score:string}
type Props={school:string,exam:Exam,manager:boolean,changed?:()=>void}

function useData<T>(school:string,url:string){
  const [data,set]=useState<T>()
  const [error,fail]=useState("")
  const [attempt,retry]=useState(0)
  useEffect(()=>{
    const controller=new AbortController()
    api.get<T>(url,{...config(school),signal:controller.signal}).then(res=>{
      if(!controller.signal.aborted){set(res.data);fail("")}
    }).catch(e=>{if(!controller.signal.aborted)fail(failure(e))})
    return ()=>controller.abort()
  },[school,url,attempt])
  return {data,error,reload:()=>retry(n=>n+1)}
}

export function MarkReview(props:Props){
  const [open,show]=useState(false)
  return <>
    <Button variant="outline" onClick={()=>show(true)}>Moderation and history</Button>
    {open&&<ReviewDialog {...props} dismiss={()=>show(false)}/>}
  </>
}

function ReviewDialog({school,exam,manager,dismiss,changed}:Props&{dismiss:()=>void}){
  const url=base+"/reviews/"+exam.id
  const {data,error,reload}=useData<Review>(school,url)
  const [message,notify]=useState("")
  const [busy,wait]=useState(false)
  const [action,choose]=useState("")
  const canSubmit=data&&data.mode!=="off"&&!["approved","submitted"].includes(data.status)
  const canDecide=manager&&data?.status==="submitted"
  const manual=data?.sheet.filter(r=>r.saved&&!r.source&&!r.linked)??[]
  const canOverride=manager&&data?.overrides&&manual.length>0
  return <FormDialog title="Moderation and history" onDismiss={dismiss} busy={busy} feedback={message}>
    {!data?<Load error={error} reload={reload}/>:<>
      <h3 className="font-semibold">{exam.title} · Maximum {exam.max_score}</h3>
      <p className="capitalize">{data.locked?"Published or locked":data.status} · Moderation {data.mode}</p>
      <RecordTable name="Saved marks" rows={data.sheet} rowKey={r=>r.id} columns={[
        {label:"Learner",value:r=>r.name},{label:"Number",value:r=>r.number},
        {label:"Mark",value:r=>!r.saved?"Missing":r.score||r.state},{label:"Remarks",value:r=>r.remarks}
      ]}/>
      {!data.locked&&(canSubmit||canDecide||canOverride)&&<form className="space-y-3" onSubmit={async e=>{
        e.preventDefault()
        const f=new FormData(e.currentTarget)
        wait(true)
        try{
          await api.post(url+"/"+action,{school_id:school,sheet:data.sheet,version:data.version,...Object.fromEntries(f)},config(school))
          toast.success("Review recorded")
          if(action==="override")changed?.()
          dismiss()
        }catch(e){notify(failure(e))}
        finally{wait(false)}
      }}>
        <label className="block">Action<select className={field} required value={action} onChange={e=>choose(e.target.value)}>
          <option value="">Choose action</option>
          {canSubmit&&<option value="submit">Submit for review</option>}
          {canDecide&&<><option value="approve">Approve marks</option><option value="return">Return for correction</option></>}
          {canOverride&&<option value="override">Override draft score</option>}
        </select></label>
        {action==="override"&&<>
          <label className="block">Learner<select className={field} name="student" required><option value="">Choose learner</option>
            {manual.map(r=><option key={r.id} value={r.id}>{r.name} · {r.number} · {r.score||r.state}</option>)}</select></label>
          <label className="block">Replacement score<input className={field} type="number" name="score" min={0} max={exam.max_score} step="0.01" required/></label>
        </>}
        {action&&<><label className="block">Reason<textarea className={field} name="note" maxLength={500} required/></label>
          <Button disabled={busy}>Confirm action</Button></>}
      </form>}
      <h3 className="font-semibold">Review and correction history</h3>
      {!data.history.length&&<p className={muted}>No decisions recorded.</p>}
      {data.history.map(h=><article key={h.id} className="border-t pt-2 wrap-anywhere">
        <strong className="capitalize">{h.kind}</strong> · {h.actor} · {new Date(h.created).toLocaleString()}
        {h.change&&<p>{h.change.number} · {h.change.before} → {h.change.after}</p>}
        <p>{h.note}</p>
      </article>)}
    </>}
  </FormDialog>
}

type Row=Record<string,string|number|null>
type Pack={reports:Record<string,Row[]>,versions:{id:string,note:string,created_at:string}[]}
type Selection={school:string,room:string,term:string}

export function Performance({school,terms}:{school:string,terms:AcademicTerm[]}){
  const {data,error,reload}=useData<{rooms:{id:string,name:string}[]}>(school,"/api/workspace/register")
  const [room,select]=useState("")
  const [term,pick]=useState("")
  if(!data)return <Load error={error} reload={reload}/>
  return <section className={panel}>
    <h2 className="font-semibold">Class performance</h2>
    <div className="grid gap-3 sm:grid-cols-2">
      <label>Class<select className={field} value={room} onChange={e=>select(e.target.value)}>
        <option value="">Choose class</option>{data.rooms.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
      <label>Term<select className={field} value={term} onChange={e=>pick(e.target.value)}>
        <option value="">Choose term</option>{terms.map(t=><option key={t.id} value={t.id}>{t.name} · {t.start_date}</option>)}</select></label>
    </div>
    {room&&term&&<Versions key={school+room+term} school={school} room={room} term={term}/>}
  </section>
}

function Versions(props:Selection){
  const [version,select]=useState("")
  const [revision,refresh]=useState(0)
  return <Tables key={version+revision} {...props} version={version} select={select} refresh={()=>refresh(n=>n+1)}/>
}

function Tables({school,room,term,version,select,refresh}:Selection&{version:string,select:(s:string)=>void,refresh:()=>void}){
  const params=new URLSearchParams({room,term})
  if(version)params.set("version",version)
  const {data,error,reload}=useData<Pack>(school,base+"/reports?"+params)
  const [tab,choose]=useState("Term register")
  const [open,show]=useState(false)
  const [busy,wait]=useState(false)
  const [message,notify]=useState("")
  if(!data)return <Load error={error} reload={reload}/>
  const rows=data.reports[tab]??[]
  return <>
    <div className="grid gap-3 sm:grid-cols-2">
      <label>Version<select className={field} value={version} onChange={e=>select(e.target.value)}>
        <option value="">Current published marks</option>
        {data.versions.map(v=><option key={v.id} value={v.id}>{v.note} · {new Date(v.created_at).toLocaleString()}</option>)}
      </select></label>
      <label>Report<select className={field} value={tab} onChange={e=>choose(e.target.value)}>
        {Object.keys(data.reports).map(k=><option key={k}>{k}</option>)}
      </select></label>
    </div>
    <p className={muted}>Only published marks are included. Incomplete averages are provisional and excluded from class positions.</p>
    {!version&&<div className="flex flex-wrap gap-2"><Button variant="outline" onClick={refresh}>Refresh</Button>
      <Button onClick={()=>show(true)}>Save snapshot</Button></div>}
    {open&&<FormDialog title="Save grade snapshot" busy={busy} feedback={message} onDismiss={()=>show(false)}>
      <form className="space-y-4" onSubmit={async e=>{
        e.preventDefault()
        const note=new FormData(e.currentTarget).get("note")
        wait(true)
        try{
          const res=await api.post(base+"/snapshot?"+params,{school_id:school,note},config(school))
          select(res.data.id)
        }catch(e){notify(failure(e))}
        finally{wait(false)}
      }}>
        <p>Save all five reports using the latest published marks and current school rules. This does not publish or email report cards.</p>
        <label className="block">Snapshot name<input className={field} name="note" required maxLength={500}/></label>
        <Button disabled={busy}>Capture grades</Button>
      </form>
    </FormDialog>}
    {rows.length?<RecordTable<Row> key={tab} name={tab} rows={rows} rowKey={(_,i)=>String(i)}
      columns={Object.keys(rows[0]).map(key=>({label:key[0].toUpperCase()+key.slice(1),value:r=>r[key]??"—"}))}/>:<p>No matching records.</p>}
  </>
}
