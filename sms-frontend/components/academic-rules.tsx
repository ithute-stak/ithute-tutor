import { useState } from "react"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"

const categories = ["assignment","quiz","test","project","practical","exam","other"]
type Option={id:string;name:string}
export type Catalog={grades:(Option & {subjects:Option[]})[];subjects:Option[];minimum_courses:number}
type Promotion = { average:number; pass_mark:number; subjects:number
    compulsory:string[]; basis:"annual"|"final"; all_subjects:boolean; grade_order:string[] }
type Weights = Record<string,number>
type Override = {promotion:Promotion|"manual"|null;weights:Weights|null}
export type AcademicRules = {
  grade_rules:Record<string,Override>
  promotion:Promotion|null
  weights: Record<string,number>
  template: "standard"|"detailed"|"summary"
  signature: string
  numbering: { prefix:string; year:boolean; digits:number }
  holidays: { name:string; start:string; end:string }[]
}

export function invalidRules(r:AcademicRules,catalog:Catalog){
  for(const [id,custom] of Object.entries(r.grade_rules)){
    const grade=catalog.grades.find(g=>g.id===id)
    if(!grade)return "Remove rules for grades no longer offered."
    if(custom.weights&&Object.keys(custom.weights).length&&Object.values(custom.weights).reduce((a,b)=>a+b,0)!==100)
      return grade.name+" assessment weights must add up to 100%."
    if(custom.promotion&&custom.promotion!=="manual"&&custom.promotion.subjects>grade.subjects.length)
      return grade.name+" has only "+grade.subjects.length+" subjects."
  }
  if(Object.keys(r.weights).length && Object.values(r.weights).reduce((x,y)=>x+y,0)!==100)
    return "Assessment weights must add up to 100%."
  const dates=[...r.holidays].sort((a,b)=>a.start.localeCompare(b.start))
  if(dates.some((h,i)=>!h.name.trim() || h.end<h.start || (i>0 && dates[i-1].end>=h.start)))
    return "Give each holiday a name and check that the dates do not overlap."
  return ""
}

const section="space-y-3 rounded-2xl border bg-card p-5 text-sm min-w-0"
const hint="text-muted-foreground"
export function AcademicOptions({rules,change:update,catalog}:{catalog:Catalog,rules:AcademicRules,change:(v:Partial<AcademicRules>)=>void}){
  const [selected,select]=useState("")
  const grade=catalog.grades.find(g=>g.id===selected)
  const custom=grade?rules.grade_rules[grade.id]:undefined
  const promotion=custom?.promotion==="manual"?null:custom?.promotion??rules.promotion
  const weights=custom?.weights??rules.weights
  const {numbering,holidays}=rules
  const subjects=grade?.subjects??catalog.subjects
  function override(fields:Partial<Override>){
    if(!grade)return
    const next={...rules.grade_rules}
    const entry={promotion:null,weights:null,...custom,...fields}
    if(entry.promotion===null&&entry.weights===null)delete next[grade.id]
    else next[grade.id]=entry
    update({grade_rules:next})
  }
  function change(fields:Partial<AcademicRules>){
    if(grade&&"promotion" in fields)override({promotion:fields.promotion??"manual"})
    else if(grade&&"weights" in fields)override({weights:fields.weights})
    else update(fields)
  }
  const order=promotion?.grade_order??[]
  const names=Object.fromEntries(catalog.grades.map(g=>[g.id,g.name]))
  function move(index:number,delta:number){
    if(!promotion)return
    const ids=[...order]
    const [grade]=ids.splice(index,1)
    ids.splice(index+delta,0,grade)
    change({promotion:{...promotion,grade_order:ids}})
  }
  const total=Object.values(weights).reduce((a,b)=>a+b,0)
  return <>
    <section className={section+" xl:col-span-2"}>
      <h2 className="text-lg font-semibold">Promotion and assessment settings</h2>
      <label className="block max-w-lg font-medium">Apply rules to
        <select className="mt-1 block w-full rounded-md border bg-background p-2" value={grade?.id??""}
          onChange={e=>select(e.target.value)}>
          <option value="">School defaults</option>
          {[...catalog.grades].sort((a,b)=>a.name.localeCompare(b.name,undefined,{numeric:true})).map(g=>
            <option key={g.id} value={g.id}>{g.name}{rules.grade_rules[g.id]?" · Custom":""}</option>)}
        </select>
      </label>
      <p className={hint}>Grades inherit school defaults until customised. Changes across grades are saved together. Grade order and report templates apply to the whole school.</p>
      {grade&&<div className="flex flex-wrap items-center gap-4">
        <label className="flex gap-2"><input type="checkbox" checked={custom?.promotion!=null}
          onChange={e=>override({promotion:e.target.checked?(rules.promotion?{...rules.promotion,grade_order:[]}:"manual"):null})}/>
          Custom promotion rules</label>
        <label className="flex gap-2"><input type="checkbox" checked={custom?.weights!=null}
          onChange={e=>override({weights:e.target.checked?{...rules.weights}:null})}/>Custom assessment weights</label>
        {custom&&<Button type="button" variant="outline" onClick={()=>override({promotion:null,weights:null})}>Use school defaults</Button>}
      </div>}
      {Object.keys(rules.grade_rules).filter(id=>!names[id]).map(id=>
        <Button key={id} type="button" variant="outline" onClick={()=>{
          const next={...rules.grade_rules}
          delete next[id]
          update({grade_rules:next})
        }}>Remove unavailable grade rules</Button>)}
    </section>
    <fieldset disabled={!!grade&&custom?.promotion==null} className={section}>
      <h2 className="text-lg font-semibold">Promotion rules · {grade?.name??"School defaults"}</h2>
      <p className={hint}>Managers confirm each decision at year-end. Exceptions and incomplete results require a recorded reason.</p>
      <label className="flex items-center gap-2"><input type="checkbox" checked={!!promotion}
        onChange={e=>change({promotion:e.target.checked?{average:50,pass_mark:50,subjects:1,compulsory:[],basis:"final",all_subjects:false,grade_order:[]}:null})}/>Recommend promotion</label>
      {promotion && <div className="grid gap-3 sm:grid-cols-3">
        {([["average","Mean required %"],["pass_mark","Subject pass %"],["subjects","Subjects to pass"]] as const).map(([key,label])=>
          <label key={key}>{label}<Input type="number" required min={key==="subjects"?1:0} max={100}
            value={promotion[key]} onChange={e=>change({promotion:{...promotion,[key]:Number(e.target.value)}})}/></label>)}
      </div>}
      {promotion && <>
        <label className="block">Year-end calculation
          <select className="mt-1 block w-full rounded-md border bg-background p-2" value={promotion.basis}
            onChange={e=>change({promotion:{...promotion,basis:e.target.value==="annual"?"annual":"final"}})}>
            <option value="annual">Equal average of all terms</option>
            <option value="final">Final term only</option>
          </select>
        </label>
        <label className="flex gap-2"><input type="checkbox" checked={promotion.all_subjects}
          onChange={e=>change({promotion:{...promotion,all_subjects:e.target.checked}})}/>
          Require complete results for every subject offered in the grade</label>
        <fieldset className="space-y-2 border-y py-3">
          <legend className="font-medium">Compulsory subjects</legend>
          <p className={hint}>Each selected subject must meet the subject pass mark. {grade?"Choose from this grade’s subjects.":"Only subjects offered in every grade appear here."}</p>
          <div className="grid gap-2 sm:grid-cols-2">{subjects.map(s=>
            <label key={s.id} className="flex gap-2"><input type="checkbox" checked={promotion.compulsory.includes(s.id)}
              onChange={e=>change({promotion:{...promotion,compulsory:e.target.checked?
                [...promotion.compulsory,s.id]:promotion.compulsory.filter(id=>id!==s.id)}})}/>{s.name}</label>)}</div>
          {promotion.compulsory.some(id=>!subjects.some(s=>s.id===id))&&
            <Button type="button" variant="outline" onClick={()=>change({promotion:{...promotion,compulsory:[]}})}>Clear unavailable subject choices</Button>}
        </fieldset>
        {!grade&&<>
        <label className="flex gap-2"><input type="checkbox" disabled={!catalog.grades.length&&!order.length} checked={!!order.length}
          onChange={e=>change({promotion:{...promotion,grade_order:e.target.checked?
            [...catalog.grades].sort((a,b)=>a.name.localeCompare(b.name,undefined,{numeric:true})).map(g=>g.id):[]}})}/>
          Enforce a grade sequence</label>
        {order.length>0 && <>
          <p className={hint}>Arrange grades from first to last. Learners repeat in the same grade, advance one grade or graduate from the last grade.</p>
          <ol className="space-y-1">{order.map((id,i)=><li key={id} className="flex items-center gap-2 rounded-md bg-muted px-3 py-1">
            <span className="flex-1">{i+1}. {names[id]??"Unavailable"} {i===order.length-1?"· Graduation":""}</span>
            {([-1,1] as const).map(d=><Button type="button" size="sm" variant="outline" key={d}
              disabled={i+d<0||i+d>=order.length} aria-label={"Move "+names[id]+(d<0?" up":" down")}
              onClick={()=>move(i,d)}>{d<0?"↑":"↓"}</Button>)}
          </li>)}</ol>
        </>}
        </>}
      </>}
    </fieldset>
    <fieldset disabled={!!grade&&custom?.weights==null} className={section}>
      <h2 className="text-lg font-semibold">Assessment weighting · {grade?.name??"School defaults"}</h2>
      <label className="flex items-center gap-2"><input type="checkbox" checked={!!Object.keys(weights).length}
        onChange={e=>change({weights:e.target.checked?{exam:100}:{}})}/>Set percentages by assessment type</label>
      {Object.keys(weights).length ? <>
        <p className={hint}>Use 0 to exclude a type. Each subject needs a score in every weighted type. Individual weights still apply within each type.</p>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {categories.map(key=><label className="capitalize" key={key}>{key} %<Input type="number" min={0} max={100}
            value={weights[key]??0} onChange={e=>change({weights:{...weights,[key]:Number(e.target.value)}})}/></label>)}
        </div>
        <p aria-live="polite" className={total===100?"font-semibold":"text-destructive"}>Total {total}% of 100%</p>
      </>:<p className={hint}>Each assessment uses its own weight.</p>}
    </fieldset>
    <section className={section}>
      <h2 className="text-lg font-semibold">Report card template</h2>
      <label className="block">Layout
        <select className="block w-full rounded-md border bg-background p-2" value={rules.template}
          onChange={e=>change({template:e.target.value as AcademicRules["template"]})}>
          <option value="standard">Standard · subjects and mean</option>
          <option value="detailed">Detailed · learner details and counts</option>
          <option value="summary">Summary · overall result only</option>
        </select>
      </label>
      <label className="block">Signature label<Input maxLength={45} placeholder="Optional" value={rules.signature}
        onChange={e=>change({signature:e.target.value})}/></label>
      <p className={hint}>Layout, weights and promotion rules apply when generating a report, including earlier terms.</p>
    </section>
    <section className={section}>
      <h2 className="text-lg font-semibold">Student admission numbers</h2>
      <div className="grid gap-3 sm:grid-cols-2">
        <label>Prefix<Input maxLength={12} pattern="[A-Z0-9\-]*" title="Use letters, digits or hyphens" placeholder="Optional" value={numbering.prefix}
          onChange={e=>change({numbering:{...numbering,prefix:e.target.value.toUpperCase()}})}/></label>
        <label>Random digits<Input type="number" min={4} max={10} required value={numbering.digits}
          onChange={e=>change({numbering:{...numbering,digits:Number(e.target.value)}})}/></label>
      </div>
      <label className="flex items-center gap-2"><input type="checkbox" checked={numbering.year}
        onChange={e=>change({numbering:{...numbering,year:e.target.checked}})}/>Include registration year</label>
      <p className="break-all rounded-lg bg-muted p-3 font-mono">{numbering.prefix}{numbering.year?"YYYY":""}{"#".repeat(Math.min(10,Math.max(0,numbering.digits)))}</p>
      <p className={hint}>Applies to new learners. Existing numbers remain unchanged.</p>
    </section>
    <section className={section+" xl:col-span-2"}>
      <h2 className="text-lg font-semibold">School holidays</h2>
      <p className={hint}>Both dates are included. New attendance entries and assessments are blocked on these dates.</p>
      {holidays.map((h,i)=><div className="grid items-end gap-2 md:grid-cols-[1fr_1fr_1fr_auto]" key={i}>
        {(["name","start","end"] as const).map(key=><label className="min-w-0" key={key}>Holiday {key}
          <Input required maxLength={70} type={key==="name"?"text":"date"} min={key==="end"?h.start:undefined} value={h[key]}
            onChange={e=>change({holidays:holidays.map((v,j)=>i===j?{...v,[key]:e.target.value}:v)})}/></label>)}
        <Button type="button" variant="outline" onClick={()=>change({holidays:holidays.filter((_,j)=>i!==j)})}>Remove holiday</Button>
      </div>)}
      <Button type="button" variant="outline" disabled={holidays.length>=250}
        onClick={()=>change({holidays:[...holidays,{name:"",start:"",end:""}]})}>Add holiday</Button>
    </section>
  </>
}
