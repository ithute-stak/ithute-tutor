import { useState } from "react"
import { Button } from "@/components/ui/button"
import type { AcademicRules, Catalog, Override } from "./academic-rules"

const labels = {
  grades:"Grading scale", report:"Report card template",
  promotion:"Promotion rules", weights:"Assessment weights",
}
type Key=keyof typeof labels
type Grade=Catalog["grades"][number]

export function GradeCopy({target,catalog,rules,apply}:{
  target:Grade,catalog:Catalog,rules:AcademicRules,apply:(patch:Partial<Override>)=>void
}){
  const [sourceId,setSource]=useState("")
  const [keys,setKeys]=useState<Key[]>(["grades","report"])
  const [message,notify]=useState("")
  const source=catalog.grades.find(g=>g.id===sourceId&&g.id!==target.id)
  const custom=rules.grade_rules[sourceId]
  const promotion=custom?.promotion??rules.promotion??"manual"
  const {template,signature,report_title,report_note}=rules
  const values:Override={
    grades:custom?.grades??rules.grades,
    report:custom?.report??{template,signature,report_title,report_note},
    weights:custom?.weights??rules.weights,
    promotion:promotion==="manual"?"manual":{...promotion,grade_order:[]}
  }
  const missing=promotion==="manual"?[]:promotion.compulsory.filter(id=>!target.subjects.some(s=>s.id===id))
  const conflict=keys.includes("promotion")&&promotion!=="manual"&&
    (missing.length>0||promotion.subjects>target.subjects.length)
  const preview={
    grades:values.grades?.map(b=>b.minimum+"% "+b.label).join(" · ")||"Percentages only",
    report:[values.report?.report_title,values.report?.template,values.report?.report_note,values.report?.signature].filter(Boolean).join(" · "),
    weights:Object.entries(values.weights??{}).filter(([,v])=>v).map(([k,v])=>k+" "+v+"%").join(" · ")||"Use each assessment’s weight",
    promotion:promotion==="manual"?"Manual decisions":[promotion.basis==="annual"?"Annual":"Final term",
      promotion.average+"% average",promotion.subjects+" passes at "+promotion.pass_mark+"%",
      ...promotion.compulsory.map(id=>source?.subjects.find(s=>s.id===id)?.name??"Unavailable subject"),
      promotion.all_subjects?"All results required":""].filter(Boolean).join(" · ")
  }
  function copy(){
    if(!source||conflict||!keys.length)return
    const patch=Object.fromEntries(keys.map(key=>[key,values[key]]))
    apply(structuredClone(patch))
    notify("Copied to "+target.name+". Review the draft and save school rules to apply it.")
    setSource("")
  }
  return <div className="space-y-3 border-t pt-3">
    <label className="block max-w-lg font-medium">Copy settings from
      <select className="mt-1 w-full rounded-md border bg-background p-2" value={sourceId}
        onChange={e=>{setSource(e.target.value);notify("")}}>
        <option value="">Choose another grade</option>
        {catalog.grades.filter(g=>g.id!==target.id).sort((a,b)=>a.name.localeCompare(b.name,undefined,{numeric:true})).map(g=>
          <option key={g.id} value={g.id}>{g.name}</option>)}
      </select>
    </label>
    {source&&<>
      <p>Replace selected settings in <strong>{target.name}</strong> with independent copies of {source.name}’s current values, including unsaved edits and inherited defaults.</p>
      <div className="grid gap-2 md:grid-cols-2">
        {(Object.keys(labels) as Key[]).map(key=><label key={key} className="flex min-w-0 items-start gap-2 rounded-lg border p-3">
          <input type="checkbox" className="mt-1" checked={keys.includes(key)} aria-label={"Copy "+labels[key]}
            onChange={e=>setKeys(e.target.checked?[...keys,key]:keys.filter(k=>k!==key))}/>
          <span className="min-w-0 break-words"><strong>{labels[key]}</strong>
            <span className="block text-muted-foreground">{preview[key]}</span></span>
        </label>)}
      </div>
      {conflict&&<p role="alert" className="text-destructive">{target.name} cannot meet these promotion rules.
        {missing.length>0?" Missing subjects: "+missing.map(id=>source.subjects.find(s=>s.id===id)?.name??"Unavailable").join(", ")+".":" Too many required passes."}
        {" "}Deselect promotion rules to copy the other settings.</p>}
      <Button type="button" variant="outline" onClick={copy} disabled={conflict||!keys.length}>Copy to {target.name}</Button>
    </>}
    {message&&<p role="status">{message}</p>}
  </div>
}
