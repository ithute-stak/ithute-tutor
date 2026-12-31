"use client"

import {useState} from "react"
import {Button} from "@/components/ui/button"
import {Input} from "@/components/ui/input"
import {control,panel,type StaffWrite,Questions,type Intake,type Register,type Question} from "./admission-form"
import {failure} from "./school-services"

type Props={write:StaffWrite,school:string,options:Intake,save:(options:Intake)=>void}
const lines=(value:string)=>value.split("\n").map(v=>v.trim()).filter(Boolean)
const unique=(items:string[])=>new Set(items.map(x=>x.trim().toLowerCase())).size===items.length

export function RegisterEditor({school,options,save,write}:Props){
  const [draft,set]=useState<Register>()
  const [error,fail]=useState("")
  const [preview,review]=useState(false)
  const [busy,wait]=useState(false)
  const blank:Register={id:null,revision:0,school_id:school,enabled:false,name:"",description:"",
    academic_year_id:"",grade_ids:[],checklist:[],questions:[],opens:null,closes:null,capacity:null,min_age:null,max_age:null}
  function start(source?:Register,copy=false){
    const fields={...blank}
    if(source)for(const key of Object.keys(blank) as (keyof Register)[])Object.assign(fields,{[key]:source[key]})
    set(copy?{...fields,id:null,name:"",enabled:false,revision:0}:fields)
    fail("");review(false)
  }
  if(!draft)return <section className="space-y-4">
    <p className="text-sm">Each register has its own year, grades, questions, documents and application window. The general intake stays separate.</p>
    <Button onClick={()=>start()}>New register</Button>
    {options.registers?.map(r=><article key={r.id} className={panel+" [overflow-wrap:anywhere]"}>
      <h3 className="font-semibold">{r.name} · {r.year?.name}</h3>
      <p>{r.active?"Open":r.enabled?"Outside intake window or full":"Closed"} · {r.received} received {r.capacity&&"of "+r.capacity}</p>
      {r.active&&<label>Application link<Input readOnly value={location.origin+"/apply?school="+school+"&register="+r.id} onClick={e=>e.currentTarget.select()}/></label>}
      <div className="flex flex-wrap gap-2">
        <Button onClick={()=>start(r)}>Edit</Button>
        <Button variant="outline" onClick={()=>start(r,true)}>Copy as draft</Button>
      </div>
    </article>)}
  </section>
  const d=draft
  const patch=(v:Partial<Register>)=>{set({...d,...v});fail("")}
  const modify=(i:number,v:Partial<Question>)=>patch({questions:d.questions.map((q,j)=>j===i?{...q,...v}:q)})
  function check(){
    if(!d.name.trim()||!options.years.some(y=>y.id===d.academic_year_id)||!d.grade_ids.length)return fail("Choose a name, academic year and at least one grade.")
    if(d.opens&&d.closes&&d.opens>d.closes)return fail("Opening must be on or before closing.")
    if(d.min_age!==null&&d.max_age!==null&&d.min_age>d.max_age)return fail("Check the minimum and maximum ages.")
    const checklist=lines(d.checklist.join("\n"))
    if(!checklist.length||checklist.length>4||!unique(checklist)||checklist.some(x=>x.length>80))return fail("Use 1–4 different document names, up to 80 characters each.")
    const questions=d.questions.map(q=>({...q,choices:lines(q.choices.join("\n"))}))
    if(!unique(questions.map(q=>q.label))||questions.some(q=>!q.label.trim()||q.kind==="choice"&&(!q.choices.length||!unique(q.choices)||q.choices.length>50||q.choices.some(v=>v.length>100))))
      return fail("Use distinct questions and supply up to 50 different options for each choice.")
    for (const question of questions) {
      const rules = new Map(Object.entries(question.eligibility ?? {}))
      if (!rules.size) continue
      if (!question.required || question.kind !== "choice" ||
          [...rules.keys()].some(option => !question.choices.includes(option)))
        return fail("Review the eligibility rules for " + question.label + " or clear them before changing the options.")
      if (question.choices.every(option => rules.get(option) === "block"))
        return fail("Keep at least one option open for " + question.label + ".")
    }
    patch({questions,checklist})
    review(true)
  }
  async function submit(source:HTMLButtonElement){
    if(busy)return
    wait(true)
    try{
      const data=await write<Intake>(source,"registers",d)
      if(!data)return
      save(data);set(undefined);review(false)
    }catch(e){fail(failure(e))}finally{wait(false)}
  }
  return <form onSubmit={e=>{e.preventDefault();if(!preview)check()}}>
    <fieldset disabled={busy} className="min-w-0 space-y-4 text-sm">
      {preview?<section className={panel+" [overflow-wrap:anywhere]"}>
        <h2 className="text-lg font-semibold">{d.name} · {options.years.find(y=>y.id===d.academic_year_id)?.name}</h2>
        <p>{d.description}</p>
        <p>{d.enabled?"Enabled within dates":"Closed"} · {d.opens||"No opening date"} – {d.closes||"No closing date"}</p>
        <p>{options.grades.filter(g=>d.grade_ids.includes(g.id)).map(g=>g.name).join(", ")}</p>
        <p>Applications · {d.capacity??"Unlimited"} &nbsp; Age · {d.min_age??"Any"} – {d.max_age??"Any"}</p>
        <p>Documents · {d.checklist.join(", ")}</p>
        <h3 className="font-semibold">School questions after guardian details</h3>
        <fieldset disabled className="min-w-0"><Questions questions={d.questions}/></fieldset>
        {d.questions.map(q => Object.entries(q.eligibility ?? {}).map(([option, action]) =>
          <p key={JSON.stringify([q.label, option])}>{q.label} · {option} · {action === "block" ? "Block submission" : "Require review"}</p>
        ))}
      </section>:<>
        <label className="block">Register name<Input required maxLength={100} value={d.name} onChange={e=>patch({name:e.target.value})}/></label>
        <label className="block">Instructions for families<textarea className={control} maxLength={600} value={d.description} onChange={e=>patch({description:e.target.value})}/></label>
        <label className="block">Academic year<select required className={control} value={d.academic_year_id} onChange={e=>patch({academic_year_id:e.target.value})}>
          <option value="">Select year</option>{options.years.map(y=><option key={y.id} value={y.id}>{y.name}</option>)}
        </select></label>
        <fieldset><legend>Eligible grades</legend><div className="flex flex-wrap gap-x-4">
          {options.grades.map(g=><label key={g.id} className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={d.grade_ids.includes(g.id)} onChange={e=>patch({grade_ids:e.target.checked?[...d.grade_ids,g.id]:d.grade_ids.filter(id=>id!==g.id)})}/>{g.name}</label>)}
        </div></fieldset>
        <div className="grid gap-3 sm:grid-cols-2">
          {(["opens","closes"] as const).map(k=><label key={k}>{k==="opens"?"Opening date":"Closing date"}<Input type="date" value={d[k]??""} onChange={e=>patch({[k]:e.target.value||null})}/></label>)}
          {(["min_age","max_age","capacity"] as const).map(k=><label key={k}>{{min_age:"Minimum age",max_age:"Maximum age",capacity:"Application limit"}[k]}<Input type="number" placeholder="No limit" min={k==="capacity"?1:0} value={d[k]??""} onChange={e=>patch({[k]:e.target.value===""?null:e.target.valueAsNumber})}/></label>)}
        </div>
        <p>Dates include both endpoints. Age is measured at the start of the academic year. The limit counts all submitted applications, including rejected ones, separately from classroom capacity.</p>
        <label className="block">Required documents (one per line, up to four)<textarea required className={control} value={d.checklist.join("\n")} onChange={e=>patch({checklist:e.target.value.split("\n")})}/></label>
        {d.questions.map((q,i)=><section key={i} className={panel}>
          <label>Question {i+1}<Input required maxLength={120} value={q.label} onChange={e=>modify(i,{label:e.target.value})}/></label>
          <label>Answer type<select className={control} value={q.kind} onChange={e=>modify(i,{kind:e.target.value as Question["kind"],choices:[]})}>
            <option value="text">Short text</option><option value="date">Date</option><option value="choice">Single choice</option>
          </select></label>
          {q.kind==="choice"&&<label>Options (one per line)<textarea required className={control} value={q.choices.join("\n")} onChange={e=>modify(i,{choices:e.target.value.split("\n")})}/></label>}
          {q.kind === "choice" && q.required && <fieldset className="min-w-0 space-y-2 rounded-xl border p-3">
            <legend className="font-medium">Eligibility by answer</legend>
            <p>Review lets a family apply and requires staff confirmation before approval. Block prevents submission.</p>
            {[...new Set(lines(q.choices.join("\n")))].map(option => {
              const rules = new Map(Object.entries(q.eligibility ?? {}))
              return <label key={option} className="block [overflow-wrap:anywhere]">{option}
                <select className={control} value={rules.get(option) ?? ""} onChange={e => {
                  const action = e.target.value
                  if (action === "review" || action === "block") rules.set(option, action)
                  else rules.delete(option)
                  modify(i, {eligibility: Object.fromEntries(rules)})
                }}>
                  <option value="">Allow</option>
                  <option value="review">Require review</option>
                  <option value="block">Block submission</option>
                </select>
              </label>
            })}
          </fieldset>}
          {!!Object.keys(q.eligibility ?? {}).length && <Button type="button" variant="outline"
            onClick={() => modify(i, {eligibility: {}})}>Clear eligibility rules</Button>}
          <label>Help text<Input maxLength={250} value={q.help} onChange={e=>modify(i,{help:e.target.value})}/></label>
          <div className="flex flex-wrap items-center justify-between gap-2"><label><input type="checkbox" checked={q.required} onChange={e=>modify(i,{required:e.target.checked})}/> Required</label>
            <Button type="button" variant="outline" onClick={()=>patch({questions:d.questions.filter((_,j)=>j!==i)})}>Remove question</Button></div>
        </section>)}
        <Button variant="outline" type="button" disabled={d.questions.length>=30} onClick={()=>patch({questions:[...d.questions,{label:"",kind:"text",required:false,help:"",choices:[]}]})}>Add question</Button>
        <label className="flex items-center gap-2"><input type="checkbox" checked={d.enabled} onChange={e=>patch({enabled:e.target.checked})}/> Enable applications within these dates</label>
      </>}
      {error&&<p role="alert" className="text-destructive">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" onClick={()=>preview?review(false):set(undefined)}>{preview?"Edit draft":"Discard draft"}</Button>
        {preview?<Button key="save" type="button" onClick={e=>submit(e.currentTarget)}>{busy?"Saving…":"Save register"}</Button>:<Button key="review" type="submit">Preview register</Button>}
      </div>
    </fieldset>
  </form>
}
