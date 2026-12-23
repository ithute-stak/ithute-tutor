import { useState } from "react"
import { Button } from "@/components/ui/button"
import api from "@/lib/axios-setup"
import { failure } from "./school-services"
import type { Catalog } from "./academic-rules"
import type { Rules } from "./school-rules"

const names: Record<string,string> = {
  grades:"Grading scale", grade_rules:"Grade overrides", attendance_days:"Attendance days",
  exam_days:"Exam days", leave_limit:"Staff leave limit", numbering:"Admission numbers",
  restrict_holiday_attendance:"Block holiday attendance", restrict_holiday_assessments:"Block holiday assessments",
}
function label(key:string) {
  return names[key] ?? key.replaceAll("_"," ").replace(/^./,c=>c.toUpperCase())
}

export function Comparison({current,next,catalog}:{current:Rules,next:Rules,catalog:Catalog}) {
  const options = catalog.grades.flatMap(g=>[g,...g.subjects])
  function show(key:string,value:unknown):string {
    if(value===null || value===undefined) return "Unset"
    if(typeof value==="boolean") return value?"Yes":"No"
    if(Array.isArray(value)){
      if(key==="attendance_days"||key==="exam_days")
        return value.map(n=>["Mon","Tue","Wed","Thu","Fri","Sat","Sun"][n-1]).join(", ")
      return value.map(v=>show("",v)).join(" · ")||"None"
    }
    if(typeof value==="object")
      return Object.entries(value).filter(([,v])=>v!==null).map(([k,v])=>
        (options.find(o=>o.id===k)?.name??label(k))+" – "+show(k,v)).join(", ") || "None"
    return options.find(o=>o.id===value)?.name??(String(value)||"Blank")
  }
  const keys=(Object.keys(next) as (keyof Rules)[]).filter(k=>JSON.stringify(next[k])!==JSON.stringify(current[k]))
  return <div className="space-y-2 text-sm">
    {keys.length===0 && <p>No differences from the active rules.</p>}
    {keys.map(k=><article className="rounded-xl border bg-card p-3 [overflow-wrap:anywhere]" key={k}>
      <h3 className="mb-2 font-semibold">{label(k)}</h3>
      <div className="grid gap-2 sm:grid-cols-2">
        <p><strong className="block text-muted-foreground">Current</strong>{show(k,current[k])}</p>
        <p><strong className="block text-primary">Proposed</strong>{show(k,next[k])}</p>
      </div>
    </article>)}
  </div>
}

type Entry={created_at:string; actor_id:string;action:string;details:{
  revision:number;previous?:Rules;fields?:string[];effective_on?:string
}}
export function PolicyHistory({school,restore}:{school:string,restore?:(rules:Rules)=>void}){
  const [entries,setEntries]=useState<Entry[]>([])
  const [more,setMore]=useState(true)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState("")
  async function load(){
    setBusy(true)
    setError("")
    try{
      const {data}=await api.get<Entry[]>("/api/academic/configuration/history",{
        headers:{"X-School-ID":school},params:{before:entries.at(-1)?.details.revision}})
      setEntries([...entries,...data])
      setMore(data.length===10)
    }catch(e){setError(failure(e))}
    finally{setBusy(false)}
  }
  return <section className="space-y-3 text-sm">
    <h3 className="font-semibold">Rule history</h3>
    <p>Restore loads the rules in use before a change into the editor. Review them before saving.</p>
    {!entries.length&&!more&&<p>No changes recorded yet.</p>}
    {entries.map(({details:d,created_at,action,actor_id})=><article key={d.revision} className="space-y-2 rounded-xl border p-3">
      <strong>Revision {d.revision} · {action==="configuration.cancel"?"Cancelled":action==="configuration.schedule"?"Scheduled":"Saved"} {d.effective_on}</strong>
      <p>{new Date(created_at).toLocaleString()}</p>
      <p className="break-all text-xs text-muted-foreground">Changed by {actor_id}</p>
      <p>{d.fields?.map(label).join(", ")}</p>
      {restore&&d.previous&&<Button type="button" variant="outline" onClick={()=>restore(d.previous!)}>Restore as draft</Button>}
    </article>)}
    {error&&<p role="alert">{error}</p>}
    {more&&<Button type="button" disabled={busy} onClick={load}>{busy?"Loading…":entries.length?"Older changes":"Load history"}</Button>}
  </section>
}
