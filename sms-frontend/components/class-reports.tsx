"use client"

import {useEffect,useRef,useState} from "react"
import type {AcademicTerm} from "@/api/academic"
import {Button} from "@/components/ui/button"
import {failure} from "@/components/school-services"
import api from "@/lib/axios-setup"

type Room={id:string;name:string}
type Row={id:string;name:string;number:string;delivery:Record<string,number>;url?:string;preview?:string;recipients?:number;unchanged?:boolean;error?:string;selected?:boolean;published?:boolean}
const root="/api/academic/class-reports"
const field="block w-full rounded-md border bg-background p-2"

export function ClassReports({school,terms}:{school:string;terms:AcademicTerm[]}){
  const [revision,refreshPublished]=useState(0)
  const [rooms,setRooms]=useState<Room[]>([])
  const [room,setRoom]=useState("")
  const [term,setTerm]=useState("")
  const [rows,setRows]=useState<Row[]>([])
  const [active,setActive]=useState("")
  const [busy,setBusy]=useState(false)
  const [status,setStatus]=useState("")
  const urls=useRef<string[]>([])
  const abort=useRef(new AbortController())
  useEffect(()=>{
    const controller=new AbortController()
    abort.current=controller
    api.get<Room[]>(root+"/classes",{headers:{"X-School-ID":school},signal:controller.signal})
      .then(res=>setRooms(res.data)).catch(e=>{if(!controller.signal.aborted)setStatus(failure(e))})
    const list=urls.current
    return ()=>{controller.abort();list.splice(0).forEach(url=>URL.revokeObjectURL(url))}
  },[school])
  const path=root+"/"+room+"/"+term
  const requestOptions=()=>({headers:{"X-School-ID":school},signal:abort.current.signal,timeout:90000})
  const chosen=rows.filter(r=>r.selected)
  const emails=chosen.reduce((n,r)=>n+(r.recipients??0),0)
  const missing=chosen.filter(r=>!r.recipients).length
  const current=rows.find(r=>r.id===active)
  function reset(){
    urls.current.splice(0).forEach(url=>URL.revokeObjectURL(url))
    setRows([]);setActive("");setStatus("")
  }
  function update(id:string,change:Partial<Row>){
    setRows(old=>old.map(r=>r.id===id?{...r,...change}:r))
  }
  async function generate(){
    const options=requestOptions()
    reset();setBusy(true)
    try{
      const {data}=await api.get<Row[]>(path,options)
      setRows(data)
      let ready=0,skipped=0
      for(const [index,row] of data.entries()){
        setStatus("Generating "+(index+1)+" of "+data.length)
        try{
          const {data:p}=await api.post(path+"/preview/"+row.id,{},options)
          if(options.signal.aborted)return
          const blob=new Blob([Uint8Array.from(atob(p.pdf),c=>c.charCodeAt(0))],{type:"application/pdf"})
          const url=URL.createObjectURL(blob)
          urls.current.push(url)
          update(row.id,{url,preview:p.preview,recipients:p.recipients,unchanged:p.unchanged,selected:!p.unchanged})
          if(!ready++)setActive(row.id)
        }catch(e){
          if(options.signal.aborted)return
          skipped++;update(row.id,{error:failure(e)})
        }
      }
      setStatus(data.length?ready+" previews ready · "+skipped+" unavailable":"No eligible learners for this class and term.")
    }catch(e){setStatus(failure(e))}
    finally{setBusy(false)}
  }
  async function publish(){
    const options=requestOptions()
    if(!window.confirm("Publish "+chosen.length+" reports and queue "+emails+" private emails? "+missing+" reports have no eligible email recipient. Published copies will be replaced."))return
    setBusy(true)
    let count=0,queued=0
    try{
      for(let i=0;i<chosen.length;i+=10){
        const group=chosen.slice(i,i+10)
        const reports=group.map(r=>({student:r.id,preview:r.preview}))
        const {data}=await api.post(path+"/publish",{reports},options)
        refreshPublished(n=>n+1)
        count+=data.published;queued+=data.queued
        for(const r of group)update(r.id,{published:true,selected:false,delivery:r.recipients?{queued:r.recipients}:{}})
        setStatus(count+" published · "+queued+" emails queued. Generate again to refresh delivery status.")
      }
    }catch(e){setStatus(count+" confirmed published. "+failure(e)+" Generate again to check remaining reports.")}
    finally{setBusy(false)}
  }
  return <section className="space-y-4 rounded-xl border p-5">
    <h2 className="text-lg font-semibold">Class report cards</h2>
    <p>Review published marks and saved comments before releasing PDFs. Only changed reports are selected. Each activated, linked guardian receives a separate email with a PDF or a portal link for large files.</p>
    <fieldset disabled={busy} className="grid gap-3 sm:grid-cols-2">
      <label>Class<select className={field} value={room} onChange={e=>{reset();setRoom(e.target.value)}}>
        <option value="">Choose class</option>{rooms.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
      <label>Report term<select className={field} value={term} onChange={e=>{reset();setTerm(e.target.value)}}>
        <option value="">Choose term</option>{terms.map(t=><option key={t.id} value={t.id}>{t.name} · {t.start_date}</option>)}</select></label>
    </fieldset>
    {room&&term&&<PublishedReports school={school} path={path} key={path+":"+revision}
      title={[rooms.find(r=>r.id===room)?.name,terms.find(t=>t.id===term)?.name,terms.find(t=>t.id===term)?.start_date].join("-")}/>}
    <Button disabled={!room||!term||busy} onClick={generate}>Generate class previews</Button>
    <p role="status">{status}</p>
    {!!rows.length&&<>
      <div className="grid gap-4 lg:grid-cols-[minmax(16rem,2fr)_3fr]">
        <div className="max-h-[60vh] overflow-auto">
          <button className="underline" disabled={busy} onClick={()=>setRows(rows.map(r=>({...r,selected:!chosen.length&&!!r.url&&!r.unchanged&&!r.published})))}>{chosen.length?"Clear selection":"Select all changed"}</button>
          {rows.map(r=><div key={r.id} className={"space-y-1 border-b p-3 "+(active===r.id?"bg-muted":"")}>
            <div className="flex gap-3"><input type="checkbox" aria-label={"Include "+r.name} disabled={busy||!r.url||r.unchanged||r.published} checked={!!r.selected} onChange={e=>update(r.id,{selected:e.target.checked})}/>
              <button className="text-left font-semibold underline" disabled={!r.url} onClick={()=>setActive(r.id)}>{r.name} · {r.number}</button></div>
            <p>{r.error||(r.published?"Published":r.unchanged?"Unchanged":r.url?r.recipients?r.recipients+" recipients":"Portal only · no activated guardian":"Pending")}</p>
            {Object.entries(r.delivery).map(([key,n])=><span key={key} className="mr-2 text-xs">{n} {key==="link"?"portal link sent":key}</span>)}
          </div>)}
        </div>
        {current?.url&&<div><a className="underline" href={current.url} target="_blank" rel="noreferrer">Open PDF · {current.name}</a>
          <iframe title="Class report preview" src={current.url} className="mt-2 h-[55vh] w-full rounded-lg border"/></div>}
      </div>
      <p>{chosen.length} selected · {emails} emails · {missing} portal only</p>
      <Button disabled={busy||!chosen.length} onClick={publish}>Publish and email reports</Button>
    </>}
  </section>
}

type Failed={key:string;learner:string;number:string;address:string}
type Summary={total:number;count:number;failed:number;retries:Failed[]}

function PublishedReports({school,path,title}:{school:string;path:string;title:string}){
  const [data,show]=useState<Summary>()
  const [busy,setBusy]=useState(false)
  const [message,notify]=useState("")
  const [printUrl,display]=useState("")
  const frame=useRef<HTMLIFrameElement>(null)
  const controller=useRef(new AbortController())
  useEffect(()=>{
    const request=new AbortController()
    controller.current=request
    api.get<Summary>(path+"/published",{headers:{"X-School-ID":school},signal:request.signal})
      .then(res=>{if(!request.signal.aborted)show(res.data)})
      .catch(e=>{if(!request.signal.aborted)notify(failure(e))})
    return ()=>request.abort()
  },[school,path])
  useEffect(()=>()=>{if(printUrl)URL.revokeObjectURL(printUrl)},[printUrl])
  function options(){
    return {headers:{"X-School-ID":school},signal:controller.current.signal,timeout:120000}
  }
  async function refresh(keys?:string[]){
    if(keys&&!window.confirm("Queue "+keys.length+" failed emails again for the listed recipients?"))return
    setBusy(true);notify("");display("")
    let note=""
    try{
      if(keys){
        const res=await api.post(path+"/retry",{keys},options())
        note=res.data.queued+" queued for another delivery attempt. "
        notify(note)
      }
      show((await api.get<Summary>(path+"/published",options())).data)
    }catch(e){notify(note+failure(e))}
    finally{setBusy(false)}
  }
  async function download(action:"pdf"|"zip"|"print"){
    setBusy(true);notify("");display("")
    const kind=action==="zip"?"zip":"pdf"
    try{
      const res=await api.get<Blob>(path+"/export/"+kind,{...options(),responseType:"blob"})
      if(controller.current.signal.aborted)return
      if(res.data.type!=="application/"+kind)throw Error()
      const url=URL.createObjectURL(res.data)
      if(action==="print")display(url)
      else{
        const a=document.createElement("a")
        a.href=url
        a.download="Reports-"+title.replace(/[^a-z0-9_-]+/gi,"-")+"."+kind
        a.click()
        setTimeout(()=>URL.revokeObjectURL(url),30000)
      }
      notify((res.headers["x-report-count"]??data?.count)+" published reports included.")
    }catch{notify("Could not prepare this file. Refresh the publication list and try again.")}
    finally{setBusy(false)}
  }
  return <div className="space-y-3 rounded-lg border bg-muted/30 p-4">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="font-semibold">Published class reports</h3>
      <Button variant="outline" size="sm" disabled={busy} onClick={()=>refresh()}>Refresh delivery status</Button>
    </div>
    {data&&<>
      <p>{data.count} of {data.total} learners have a published copy. Drafts are excluded.</p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy||!data.count} onClick={()=>download("pdf")}>Download class PDF</Button>
        <Button variant="outline" disabled={busy||!data.count} onClick={()=>download("print")}>Print class reports</Button>
        <Button variant="outline" disabled={busy||!data.count} onClick={()=>download("zip")}>Download individual PDFs (ZIP)</Button>
      </div>
      {printUrl&&<div className="space-y-2">
        <iframe ref={frame} src={printUrl} title="Published class PDF" className="h-[60vh] w-full rounded border"/>
        <div className="flex flex-wrap items-center gap-3">
          <Button onClick={()=>{try{frame.current?.contentWindow?.print()}catch{notify("Open the PDF and use your browser’s Print command.")}}}>Print PDF</Button>
          <a className="underline" href={printUrl} target="_blank" rel="noreferrer">Open PDF in browser</a>
          <Button variant="outline" onClick={()=>display("")}>Close print preview</Button>
        </div>
      </div>}
      {!!data.failed&&<div className="space-y-2 border-t pt-3">
        <strong>Failed deliveries · {data.failed}</strong>
        {data.retries.map(f=><div key={f.key} className="flex flex-wrap items-center justify-between gap-2">
          <p className="break-all">{f.learner} · {f.number} · {f.address}</p>
          <Button variant="outline" size="sm" disabled={busy} onClick={()=>refresh([f.key])}>Retry email</Button>
        </div>)}
        {data.failed>data.retries.length&&<p>Some recipients are no longer eligible. Check their guardian links and account details.</p>}
        {data.retries.length>1&&<Button disabled={busy} onClick={()=>refresh(data.retries.map(f=>f.key))}>Retry all eligible failures</Button>}
      </div>}
    </>}
    <p role="status">{busy?"Preparing…":message}</p>
  </div>
}
