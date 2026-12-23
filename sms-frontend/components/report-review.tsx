"use client"

import { FormDialog } from "@/components/ui/form-dialog"
import { TaskViews } from "@/components/task-views"
import {useEffect,useState} from "react"
import {Button} from "./ui/button"
import {SchoolDownload} from "./school-download"
import {config,field,muted,panel} from "./portal-controls"
import {failure} from "./school-services"
import api from "@/lib/axios-setup"

type Style={automatic:boolean;first_days:number;interval_days:number;max_reminders:number;reviewed:boolean;revision:number;primary:string;accent:string;logo:string;attendance:boolean;position:boolean}
type Sign={comment:string;name:string;image:string}
type Draft={revision:number;teacher:Sign;principal:Sign|null;published:string|null;reviewed:boolean}
type Preview={url:string;token:string}
const root="/api/academic/reports/"

function Artwork({label,value,change}:{label:string,value:string,change:(v:string)=>void}){
  const [error,fail]=useState("")
  return <div className="space-y-2">
    <label className="block">{label}<input className={field} type="file" accept="image/png,image/jpeg" onChange={async e=>{
      const file=e.target.files?.[0]
      e.target.value=""
      if(!file)return
      fail("")
      try{
        if(file.size>800000||!["image/png","image/jpeg"].includes(file.type))throw Error()
        const image=await createImageBitmap(file)
        const pixels=image.width*image.height
        image.close()
        if(pixels>4000000)throw Error()
        const reader=new FileReader()
        reader.onload=()=>change(String(reader.result).split(",")[1])
        reader.readAsDataURL(file)
      }catch{fail("Choose a PNG or JPEG up to 800 KB and four megapixels.")}
    }}/></label>
    {error&&<p role="alert">{error}</p>}
    {value&&<div className="flex items-center gap-3">
      <div role="img" aria-label={label+" preview"} className="h-16 w-32 rounded border bg-white bg-contain bg-center bg-no-repeat"
        style={{backgroundImage:"url(data:image/png;base64,"+value+")"}}/>
      <Button type="button" size="sm" variant="outline" onClick={()=>change("")}>Remove</Button>
    </div>}
  </div>
}

function useRecord<T>(school:string,path:string){
  const [saved,set]=useState<T>()
  const [message,notify]=useState("")
  useEffect(()=>{
    const controller=new AbortController()
    api.get<T>(path,{...config(school),signal:controller.signal}).then(({data})=>{
      if(!controller.signal.aborted)set(data)
    }).catch(e=>{if(!controller.signal.aborted)notify(failure(e))})
    return ()=>controller.abort()
  },[path,school])
  return {saved,set,message,notify}
}

export function ReportDesign({school,name}:{school:string,name:string}){
  const path=root+"style"
  const {saved,set,message,notify}=useRecord<Style>(school,path)
  const [busy,pending]=useState(false)
  if(!saved)return <p>{message||"Loading report settings…"}</p>
  const style=saved
  const schedule=[
    ["first_days","First reminder after (days)",365],
    ["interval_days","Repeat every (days)",365],
    ["max_reminders","Maximum automatic attempts",30]
  ] as const
  const invalid=schedule.some(([key,,max])=>!Number.isInteger(style[key])||style[key]<1||style[key]>max)
  function change(fields:Partial<Style>){set(old=>old&&({...old,...fields}));notify("Unsaved changes")}
  async function save(){
    pending(true)
    try{
      const {data}=await api.put<Style>(path,style,config(school))
      set(data);notify("Report settings saved.")
    }catch(e){notify(failure(e))}finally{pending(false)}
  }
  return <FormDialog title="Report card settings"><fieldset disabled={busy} className={panel}>
    <h2 className="text-xl font-semibold">Report design and publication</h2>
    <TaskViews label="Report settings" tasks={[
      { label: "Branding", icon: "overview", content: <>
        <div className="rounded-xl border-b-8 p-6" style={{background:style.primary,borderColor:style.accent}}>
          <strong className="inline-block rounded bg-white p-2 text-slate-900">{name}</strong>
        </div>
        <Artwork label="School logo" value={style.logo} change={logo=>change({logo})}/>
        <div className="flex flex-wrap gap-6">{(["primary","accent"] as const).map(k=>
          <label key={k} className="flex items-center gap-2 capitalize">{k} colour
            <input type="color" value={style[k]} onChange={e=>change({[k]:e.target.value})}/>{style[k]}
          </label>)}</div>
        <p className={muted}>Upload PNG or JPEG files up to 800 KB and four megapixels. Set grade layouts in School rules. Preview individual reports in Results.</p>
      </> },
      { label: "Report details", icon: "document", content: <>
        <label className="flex gap-2"><input type="checkbox" checked={style.attendance}
          onChange={e=>change({attendance:e.target.checked})}/>Show term attendance totals</label>
        <label className="flex gap-2"><input type="checkbox" checked={style.position}
          onChange={e=>change({position:e.target.checked})}/>Show class position</label>
        <p className={muted}>Positions use published term averages for learners with complete subject results. Equal averages share a place.</p>
      </> },
      { label: "Publication", icon: "review", content: <>
        <div className="space-y-2 rounded-lg bg-muted p-4">
          <label className="flex gap-2 font-semibold"><input type="checkbox" checked={style.reviewed}
            onChange={e=>change({reviewed:e.target.checked,automatic:e.target.checked&&style.automatic})}/>Require reviewed publication</label>
          <p>When enabled, families can only download reports published by a manager, including for earlier terms. Marks remain visible separately. When off, families receive automatically generated reports without private comments or artwork.</p>
        </div>
      </> },
      { label: "Reminders", icon: "calendar", content: <>
        <div className="space-y-3 rounded-lg border p-4">
          <label className="flex gap-2 font-semibold"><input type="checkbox" checked={style.automatic} disabled={!style.reviewed}
            onChange={e=>change({automatic:e.target.checked})}/>Automatic email reminders</label>
          {!style.reviewed&&<p className={muted}>Enable reviewed publication to schedule reminders.</p>}
          <p className={muted}>Applies to newly published reports for linked, activated parents. Opening, downloading or confirming the report stops reminders. Turning this off ends existing schedules.</p>
          <div className="grid gap-3 md:grid-cols-3">
            {schedule.map(([key,label,max])=><label key={key}>{label}
              <input type="number" className={field} min={1} max={max} step={1} value={style[key]||""}
                onChange={e=>change({[key]:Number(e.target.value)})}/>
              <span className={muted}>1–{max}</span></label>)}
          </div>
          {invalid?<p role="alert">Enter whole numbers within the ranges shown.</p>:style.automatic&&
            <p>First reminder after {style.first_days} day(s), then every {style.interval_days} day(s), up to {style.max_reminders} attempts per parent and report.</p>}
          <p className={muted}>The first delay starts at publication or when the original email is accepted, whichever is later. Failed automatic attempts count toward the limit. Manual reminders restart the interval without using an automatic attempt.</p>
        </div>
      </> },
    ]}/>
    {invalid&&<p role="alert">Check the schedule under Reminders before saving.</p>}
    <Button disabled={invalid} onClick={save}>Save report settings</Button>
    <p role="status">{message}</p>
  </fieldset></FormDialog>
}

function Remarks({label,value,change}:{label:string,value:Sign,change:(fields:Partial<Sign>)=>void}){
  return <div className="min-w-0 space-y-3">
    <label className="block">{label} comment<textarea className={field} rows={4} maxLength={600}
      value={value.comment} onChange={e=>change({comment:e.target.value})}/></label>
    <label className="block">{label} name<input className={field} maxLength={80} value={value.name}
      onChange={e=>change({name:e.target.value})}/></label>
    <Artwork label={label+" signature"} value={value.image} change={image=>change({image})}/>
  </div>
}

export function ReportReview({school,student,term}:{school:string,student:string,term:string}){
  const path=root+student+"/"+term
  const {saved,set,message,notify}=useRecord<Draft>(school,path)
  const [preview,show]=useState<Preview>()
  const [busy,pending]=useState(false)
  const [dirty,edit]=useState(false)
  useEffect(()=>()=>{if(preview)URL.revokeObjectURL(preview.url)},[preview])
  if(!saved)return <p>{message||"Loading report draft…"}</p>
  const draft=saved
  function change(key:"teacher"|"principal",fields:Partial<Sign>){
    show(undefined);edit(true);notify("Unsaved changes")
    set(old=>old&&({...old,[key]:{...old[key],...fields}}))
  }
  async function perform(action:"save"|"preview"|"publish"){
    if(action==="publish"&&(!preview||!window.confirm("Release this exact PDF to the learner and linked guardians? This replaces any previous published report for this term.")))return
    pending(true);notify("")
    try{
      const opts=config(school)
      if(action==="save"){
        const {revision,teacher,principal}=draft
        set((await api.put<Draft>(path,{revision,teacher,principal},opts)).data)
        edit(false);notify("Draft saved privately.")
      }else if(action==="preview"){
        const {data}=await api.post<{pdf:string,preview:string}>(path+"/preview",{},opts)
        const blob=new Blob([Uint8Array.from(atob(data.pdf),c=>c.charCodeAt(0))],{type:"application/pdf"})
        show({url:URL.createObjectURL(blob),token:data.preview})
      }else{
        await api.post(path+"/publish",{preview:preview?.token},opts)
        show(undefined)
        set((await api.get<Draft>(path,opts)).data)
        notify("Report published.")
      }
    }catch(e){show(undefined);notify(failure(e))}finally{pending(false)}
  }
  return <FormDialog title="Report comments and review"><fieldset className="min-w-0 space-y-4 border-t pt-4" disabled={busy}>
    <h3 className="font-semibold">Private report draft</h3>
    <p className={muted}>Only upload authorised signature images. Saved edits stay private until a manager previews and publishes the PDF.</p>
    <div className="grid gap-4 md:grid-cols-2">
      <Remarks label="Teacher" value={draft.teacher} change={v=>change("teacher",v)}/>
      {draft.principal&&<Remarks label="Principal" value={draft.principal} change={v=>change("principal",v)}/>}
    </div>
    <div className="flex flex-wrap gap-2">
      <Button type="button" disabled={!dirty} onClick={()=>perform("save")}>Save draft</Button>
      {draft.principal&&<Button type="button" variant="outline" disabled={dirty} onClick={()=>perform("preview")}>Preview report</Button>}
      {draft.principal&&!draft.reviewed&&<SchoolDownload url={"/academic/report-cards/"+student+"/pdf?term_id="+term} label="Download automatic report" filename="report"/>}
      {draft.principal&&draft.reviewed&&draft.published&&<SchoolDownload url={"/academic/report-cards/"+student+"/pdf?term_id="+term} label="Published PDF" filename="report"/>}
    </div>
    <p role="status">{message}</p>
    {!draft.reviewed&&<p>Families currently receive automatic PDFs. Enable reviewed publication in School Configurations to release custom reports.</p>}
    {preview&&<>
      <iframe src={preview.url} title="Private report preview" className="h-[65vh] w-full rounded-lg border"/>
      <div className="flex flex-wrap items-center gap-4">
        <a className="underline" href={preview.url} target="_blank" rel="noreferrer">Open PDF preview</a>
        {draft.reviewed&&<Button type="button" onClick={()=>perform("publish")}>{draft.published?"Replace published report":"Publish report"}</Button>}
      </div>
    </>}
  </fieldset></FormDialog>
}
