"use client"

import {useState,useEffect} from "react"
import api from "@/lib/axios-setup"
import {field,config} from "./portal-controls"
import {failure} from "./school-services"

type Period={name:string,starts:string,ends:string,suggested:string,category:string,max_score:string,weight:string}
type Options={categories:string[],periods:Period[]}

export function AssessmentFields({school,term,start,end}:{school:string,term:string,start?:string,end?:string}){
  const [options,set]=useState<Options>()
  const [error,fail]=useState("")
  const [attempt,retry]=useState(0)
  const [name,choose]=useState("")
  useEffect(()=>{
    const controller=new AbortController()
    api.get<Options>("/api/academic/assessment-options",{...config(school),params:{term_id:term},signal:controller.signal})
      .then(res=>{if(!controller.signal.aborted)set(res.data)})
      .catch(e=>{if(!controller.signal.aborted)fail(failure(e))})
    return ()=>controller.abort()
  },[school,term,attempt])
  const selected=options?.periods.find(p=>p.name===name)
  return <>
    {!options?<div className="col-span-full">{error?<p role="alert">{error} <button type="button" className="underline" onClick={()=>retry(n=>n+1)}>Retry</button></p>:"Loading categories…" }</div>:
      options.periods.length>0&&<label className="col-span-full">Period template
        <select className={field} name="period_template" value={name} onChange={e=>choose(e.target.value)}>
          <option value="">Manual assessment</option>
          {options.periods.map(p=><option key={p.name} value={p.name}>{p.name} · {p.starts} – {p.ends}</option>)}
        </select>
      </label>}
    <label>Type<select key={"type"+name} className={field} name="assessment_type" required defaultValue={selected?.category??"test"}>
      {(selected?[selected.category]:options?.categories??[]).map(x=><option key={x}>{x}</option>)}
    </select></label>
    <label>Date<input key={"day"+name} className={field} type="date" required name="assessment_date" defaultValue={selected?.suggested} min={selected?.starts??start} max={selected?.ends??end}/></label>
    <label>Maximum mark<input key={"max"+name} type="number" className={field} name="max_score" required step="0.01" min="0.01" max="99999999.99" defaultValue={selected?.max_score??"100"}/></label>
    <label>Relative weight<input key={"weight"+name} type="number" className={field} name="weight" required min="0.0001" max="999.9999" step="0.0001" defaultValue={selected?.weight??"1"}/>
      <span className="text-xs text-muted-foreground">Applies within this category.</span></label>
  </>
}
