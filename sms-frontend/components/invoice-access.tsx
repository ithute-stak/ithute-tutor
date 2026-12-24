"use client"

import {useEffect, useState} from "react"
import api from "@/lib/axios-setup"
import {config, field, Load, muted, panel} from "./portal-controls"
import {failure} from "./school-services"
import {Button} from "./ui/button"
import {FormDialog} from "./ui/form-dialog"

type Settings = {
  school_id:string
  version:string|null
  enabled:boolean
  include_settled:boolean
  from_date:string|null
  instructions:string
  contact:string
}

const path="/api/finance/family-invoices"

export function InvoiceAccess({school}:{school:string}){
  const [current,setCurrent]=useState<Settings>()
  const [draft,edit]=useState<Settings>()
  const [error,fail]=useState("")
  const [busy,setBusy]=useState(false)
  const [revision,refresh]=useState(0)
  useEffect(()=>{
    const controller=new AbortController()
    api.get<Settings>(path,{...config(school),signal:controller.signal}).then(({data})=>{
      if(!controller.signal.aborted){setCurrent(data);fail("")}
    }).catch(e=>{if(!controller.signal.aborted)fail(failure(e))})
    return ()=>controller.abort()
  },[school,revision])

  async function save(){
    if(!draft||busy)return
    setBusy(true)
    try{
      const {data}=await api.put<Settings>(path,draft,config(school))
      setCurrent(data)
      edit(undefined)
      fail("")
    }catch(e){fail(failure(e))}
    finally{setBusy(false)}
  }

  if(!current)return <Load error={error} reload={()=>refresh(v=>v+1)}/>
  return <section className={panel+" wrap-anywhere"}>
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="text-xl font-semibold">Family invoice downloads</h2>
      <Button onClick={()=>{edit(current);fail("")}}>Edit access</Button>
    </div>
    <p role="status" className="rounded-lg bg-secondary p-3 font-medium">
      {current.enabled?(current.include_settled?"Outstanding and paid invoices":"Outstanding invoices only")+
        (current.from_date?" issued from "+current.from_date:" · All issue dates"):"PDF downloads are off"}
    </p>
    <p className={muted}>Linked parents and guardians can download individual invoices from the fee statement during active enrolment. These settings leave statement access unchanged.</p>
    <dl className="grid gap-4 md:grid-cols-2">
      <div><dt className={muted}>Payment instructions</dt><dd className="whitespace-pre-line">{current.instructions||"None"}</dd></div>
      <div><dt className={muted}>Fee enquiries</dt><dd>{current.contact||"None"}</dd></div>
    </dl>
    {draft&&<FormDialog title="Family invoice downloads" busy={busy} onDismiss={()=>{if(!busy)edit(undefined)}} feedback={error}>
      <label className="flex items-center gap-3"><input type="checkbox" checked={draft.enabled} onChange={e=>edit({...draft,enabled:e.target.checked})}/>Allow invoice downloads</label>
      <label className="flex items-center gap-3"><input type="checkbox" checked={draft.include_settled} onChange={e=>edit({...draft,include_settled:e.target.checked})}/>Include paid invoices</label>
      <label className="block">Earliest issue date (UTC)
        <input className={field} type="date" value={draft.from_date??""} onChange={e=>edit({...draft,from_date:e.target.value||null})}/>
      </label>
      <p className={muted}>Leave blank to include existing invoices from all dates.</p>
      <label className="block">Payment instructions for unpaid balances
        <textarea className={field} rows={4} maxLength={500} value={draft.instructions} onChange={e=>edit({...draft,instructions:e.target.value})}/>
      </label>
      <label className="block">Fee enquiries
        <input className={field} maxLength={140} value={draft.contact} onChange={e=>edit({...draft,contact:e.target.value})}/>
      </label>
      <p className={muted}>Families will see this text on new downloads. Use public contact details only. Online payment stays off.</p>
      <Button onClick={save}>{busy?"Saving…":"Save access"}</Button>
    </FormDialog>}
  </section>
}
