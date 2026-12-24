import {QuizRules,SkillRules,type Delivery,type Portfolio} from "./quiz-policy"
import {GradebookPolicy,type Book} from "./gradebook-policy"
import { GradeCopy } from "./grade-copy"
import { useState } from "react"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"

const standard = ["assignment","quiz","test","project","practical","exam","other"]
type Option={id:string;name:string}
export type Catalog={grades:(Option & {subjects:Option[]})[];subjects:Option[];minimum_courses:number}
type Promotion = { average:number; pass_mark:number; subjects:number
    compulsory:string[]; basis:"annual"|"final"; all_subjects:boolean; grade_order:string[] }
type Weights = Record<string,number>
type Band={minimum:number;label:string}
type Report={template:"standard"|"detailed"|"summary";signature:string;report_title:string;report_note:string}
export type Override = {promotion:Promotion|"manual"|null;weights:Weights|null;grades:Band[]|null;report:Report|null}
const inherit:Override={promotion:null,weights:null,grades:null,report:null}
export type AcademicRules = Report & {
  gradebook?:Book
  quizzes?:Delivery
  portfolio?:Portfolio
  learning_paths?:boolean
  teacher_paths?:boolean
  categories?: {name:string,active:boolean,exam_days:boolean}[]
  periods?: {name:string,category:string,first_day:number,last_day:number,max_score:string,weight:string}[]
  grades:Band[]
  grade_rules:Record<string,Override>
  promotion:Promotion|null
  weights: Record<string,number>
  numbering: { prefix:string; year:boolean; digits:number }
  holidays: { name:string; start:string; end:string }[]
}

function invalidScale(grades:Band[]){
  return grades.some((g,i)=>!g.label.trim()||!Number.isInteger(g.minimum)||g.minimum>100||
    (i===0?g.minimum!==0:g.minimum<=grades[i-1].minimum))||
    new Set(grades.map(g=>g.label.trim().toLowerCase())).size!==grades.length
}
export function invalidRules(r:AcademicRules,catalog:Catalog){
  const categories=r.categories??[]
  const names=new Set([...standard,"__proto__","constructor","prototype"])
  for(const c of categories){
    const key=c.name.trim().toLowerCase()
    if(!key||names.has(key))return "Choose distinct assessment category names."
    names.add(key)
  }
  const periods=new Set<string>()
  for(const p of r.periods??[]){
    const key=p.name.trim().toLowerCase()
    if(key.length<2||periods.has(key)||p.first_day<1||p.last_day<p.first_day||!Number(p.max_score)||!Number(p.weight))return "Check template names, dates and marks."
    if(!standard.includes(p.category)&&!categories.some(c=>c.active&&c.name===p.category))return "Choose active categories for all period templates."
    periods.add(key)
  }
  const issue=" grading scale must start at 0% and have increasing thresholds and unique labels."
  if(invalidScale(r.grades))return "School"+issue
  if(!r.report_title.trim())return "Enter the school report title."
  for(const [id,custom] of Object.entries(r.grade_rules)){
    const grade=catalog.grades.find(g=>g.id===id)
    if(!grade)return "Remove rules for grades no longer offered."
    if(custom.grades&&invalidScale(custom.grades))return grade.name+issue
    if(custom.report&&!custom.report.report_title.trim())return "Enter the report title for "+grade.name+"."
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
export function AcademicOptions({saved,rules,change:update,catalog,attendance,leave}:{saved:AcademicRules,attendance:React.ReactNode,leave:React.ReactNode,catalog:Catalog,rules:AcademicRules,change:(v:Partial<AcademicRules>)=>void}){
  const [selected,select]=useState("")
  const grade=catalog.grades.find(g=>g.id===selected)
  const custom=grade?rules.grade_rules[grade.id]:undefined
  const promotion=custom?.promotion==="manual"?null:custom?.promotion??rules.promotion
  const weights=custom?.weights??rules.weights
  const grades=custom?.grades??rules.grades
  const {numbering,holidays,template,signature,report_title,report_note}=rules
  const defaults={template,signature,report_title,report_note}
  const report=custom?.report??defaults
  function changeReport(fields:Partial<Report>){
    if(grade)override({report:{...report,...fields}})
    else update(fields)
  }
  const subjects=grade?.subjects??catalog.subjects
  function override(fields:Partial<Override>){
    if(!grade)return
    const next={...rules.grade_rules}
    const entry={...inherit,...custom,...fields}
    if(Object.values(entry).every(v=>v===null))delete next[grade.id]
    else next[grade.id]=entry
    update({grade_rules:next})
  }
  function change(fields:Partial<AcademicRules>){
    if(grade&&"promotion" in fields)override({promotion:fields.promotion??"manual"})
    else if(grade&&"weights" in fields)override({weights:fields.weights})
    else if(grade&&fields.grades)override({grades:fields.grades})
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
  const extra=rules.categories??[]
  const periods=rules.periods??[]
  const categories=[...standard,...extra.map(c=>c.name)]
  const active=[...standard,...extra.filter(c=>c.active).map(c=>c.name)]
  function period(i:number,patch:Partial<typeof periods[number]>){
    update({periods:periods.map((p,j)=>i===j?{...p,...patch}:p)})
  }
  const total=Object.values(weights).reduce((a,b)=>a+b,0)
  const tasks = ["Attendance and exams", "Staff leave", "Grade book", "Learning paths", "Online quizzes", "Skills portfolios", "Assessment categories", "Period templates", "Grading scale", "Report template", "Promotion", "Assessment weights", "Copy and reset grade rules", "Admission numbers", "Holidays"]
    const [task, setTask] = useState(tasks[0])
    return <>
      <label className="block text-sm font-medium">Rule to configure
        <select className="mt-1 block w-full rounded-lg border bg-card p-3" value={task}
          onChange={e=>{if(e.currentTarget.form?.reportValidity())setTask(e.target.value)}}>
          {tasks.map(name=><option key={name}>{name}</option>)}
        </select>
      </label>
      {task==="Attendance and exams" && attendance}
      {task==="Grade book"&&<GradebookPolicy book={rules.gradebook} catalog={catalog} save={gradebook=>update({gradebook})}/>}
      {task==="Online quizzes"&&<QuizRules value={rules.quizzes} save={quizzes=>update({quizzes})}/>}
      {task==="Skills portfolios"&&<SkillRules value={rules.portfolio} save={portfolio=>update({portfolio})}/>}
      {task==="Learning paths"&&<section className={section}>
        <h3 className="font-semibold">Learning paths</h3>
        <label className="block"><input type="checkbox" checked={!!rules.learning_paths} onChange={e=>update({learning_paths:e.target.checked})}/> Enable learning paths for this school</label>
        {rules.learning_paths&&<label className="block"><input type="checkbox" checked={!!rules.teacher_paths} onChange={e=>update({teacher_paths:e.target.checked})}/> Allow assigned teachers to manage their own paths and view learner progress</label>}
        <p>Choose the completion order for each path. Learners mark their own progress. This does not affect grades. Turning paths off keeps saved progress.</p>
      </section>}
      {task==="Assessment categories"&&<section className={section}>
        <h3 className="font-semibold">School assessment categories</h3>
        <p className={hint}>Standard categories include {standard.join(", ")}. Set percentages under Assessment weights. Retiring a category keeps its marks and weights.</p>
        {extra.map((c,i)=>{
          const fixed=saved.categories?.some(x=>x.name===c.name)
          function edit(patch:Partial<typeof c>){update({categories:extra.map((v,j)=>i===j?{...v,...patch}:v)})}
          return <div key={i} className="space-y-3 border-t pt-3">
            <label className="block">Category name<Input required readOnly={fixed} maxLength={40} value={c.name} onChange={e=>edit({name:e.target.value})}/></label>
            <label className="block"><input type="checkbox" checked={c.exam_days} onChange={e=>edit({exam_days:e.target.checked})}/> Apply exam weekday restrictions</label>
            {fixed?<label className="block"><input type="checkbox" checked={c.active} onChange={e=>edit({active:e.target.checked})}/> Available for new assessments</label>:
              <Button type="button" variant="outline" onClick={()=>update({categories:extra.filter((_,j)=>i!==j)})}>Remove</Button>}
          </div>
        })}
        <Button type="button" onClick={()=>update({categories:[...extra,{name:"",active:true,exam_days:false}]})}>Add category</Button>
      </section>}
      {task==="Period templates"&&<section className={section}>
        <h3 className="font-semibold">Reusable assessment periods</h3>
        <p className={hint}>Day 1 is the first calendar day of each term. Templates appear when the full period fits and at least one assessment day is allowed. Marks and weight are editable defaults.</p>
        {periods.map((p,i)=><div key={i} className="grid gap-3 border-t pt-3 sm:grid-cols-2">
          <label>Template name<Input required minLength={2} maxLength={100} value={p.name} onChange={e=>period(i,{name:e.target.value})}/></label>
          <label>Category<select className="block w-full rounded-lg border bg-card p-2" required value={p.category} onChange={e=>period(i,{category:e.target.value})}>
            <option value="">Select category</option>{active.map(x=><option key={x}>{x}</option>)}</select></label>
          <label>First day<Input type="number" min={1} required value={p.first_day||""} onChange={e=>period(i,{first_day:Number(e.target.value)})}/></label>
          <label>Last day<Input type="number" min={p.first_day||1} required value={p.last_day||""} onChange={e=>period(i,{last_day:Number(e.target.value)})}/></label>
          <label>Maximum mark<Input type="number" min="0.01" step="0.01" max="99999999.99" required value={p.max_score} onChange={e=>period(i,{max_score:e.target.value})}/></label>
          <label>Relative weight<Input type="number" min="0.0001" step="0.0001" max="999.9999" required value={p.weight} onChange={e=>period(i,{weight:e.target.value})}/></label>
          <Button type="button" variant="outline" onClick={()=>update({periods:periods.filter((_,j)=>j!==i)})}>Remove template</Button>
        </div>)}
        <Button type="button" onClick={()=>update({periods:[...periods,{name:"",category:"",first_day:1,last_day:1,max_score:"",weight:"1"}]})}>Add template</Button>
      </section>}
      {task==="Staff leave" && leave}
      {["Grading scale", "Report template", "Promotion", "Assessment weights", "Copy and reset grade rules"].includes(task) && <section className={section}>
        <label className="block max-w-lg font-medium">Apply rules to
    <select className="mt-1 block w-full rounded-md border bg-background p-2" value={grade?.id??""}
  onChange={e=>{if(e.currentTarget.form?.reportValidity())select(e.target.value)}}>
      <option value="">School defaults</option>
      {[...catalog.grades].sort((a,b)=>a.name.localeCompare(b.name,undefined,{numeric:true})).map(g=>
        <option key={g.id} value={g.id}>{g.name}{rules.grade_rules[g.id]?" · Custom":""}</option>)}
    </select>
  </label>
  <p className={hint}>Grades inherit school defaults until customised. Changes across grades are saved together. Grade order applies across the school.</p>
        {grade && task==="Grading scale" && <label className="flex gap-2"><input type="checkbox" checked={custom?.grades!=null}
    onChange={e=>override({grades:e.target.checked?structuredClone(rules.grades):null})}/>Custom grading scale</label>}
        {grade && task==="Report template" && <label className="flex gap-2"><input type="checkbox" checked={custom?.report!=null}
    onChange={e=>override({report:e.target.checked?defaults:null})}/>Custom report card template</label>}
        {grade && task==="Promotion" && <label className="flex gap-2"><input type="checkbox" checked={custom?.promotion!=null}
    onChange={e=>override({promotion:e.target.checked?(rules.promotion?{...rules.promotion,grade_order:[]}:"manual"):null})}/>
    Custom promotion rules</label>}
        {grade && task==="Assessment weights" && <label className="flex gap-2"><input type="checkbox" checked={custom?.weights!=null}
    onChange={e=>override({weights:e.target.checked?{...rules.weights}:null})}/>Custom assessment weights</label>}
        {task==="Copy and reset grade rules" && <>
          {!grade&&<p>Choose the destination grade above to copy or reset its rules.</p>}
          {grade&&custom&&<Button type="button" variant="outline" onClick={()=>override(inherit)}>Use school defaults</Button>}
  {grade&&<GradeCopy key={grade.id} target={grade} catalog={catalog} rules={rules} apply={override}/>}
  {Object.keys(rules.grade_rules).filter(id=>!names[id]).map(id=>
    <Button key={id} type="button" variant="outline" onClick={()=>{
      const next={...rules.grade_rules}
      delete next[id]
      update({grade_rules:next})
    }}>Remove unavailable grade rules</Button>)}
        </>}
      </section>}
      {task==="Grading scale" && <fieldset disabled={!!grade&&custom?.grades==null} className={section}>
    <h2 className="text-lg font-semibold">Grading scale · {grade?.name??"School defaults"}</h2>
      <p>{grades.length?"Start at 0%. Each grade applies up to the next minimum.":"Percentages only. Add grades to label scores."}</p>
      {grades.map((g,i)=><div key={i} className="grid grid-cols-[1fr_1fr_auto] items-end gap-2">
        <label>Minimum %<Input required type="number" min={0} max={100} readOnly={!i} value={g.minimum}
          onChange={e=>change({grades:grades.map((v,j)=>i===j?{...g,minimum:Number(e.target.value)}:v)})}/></label>
        <label>Grade<Input required maxLength={12} value={g.label}
          onChange={e=>change({grades:grades.map((v,j)=>i===j?{...g,label:e.target.value}:v)})}/></label>
        <Button type="button" variant="outline" aria-label={"Remove grade "+(i+1)}
          onClick={()=>change({grades:grades.filter((_,j)=>j!==i).map((v,j)=>j?v:{...v,minimum:0})})}>×</Button>
      </div>)}
      <Button type="button" variant="outline" disabled={grades.length>=20 || grades.at(-1)?.minimum===100}
        onClick={()=>change({grades:[...grades,{minimum:(grades.at(-1)?.minimum??-1)+1,label:""}]})}>Add grade</Button>
  </fieldset>}
      {task==="Report template" && <fieldset disabled={!!grade&&custom?.report==null} className={section}>
    <h2 className="text-lg font-semibold">Report card template · {grade?.name??"School defaults"}</h2>
      <label className="block">Report title<Input required maxLength={22} value={report.report_title} onChange={e=>changeReport({report_title:e.target.value})}/></label>
      <label className="block">School note on reports<Input maxLength={180} value={report.report_note} onChange={e=>changeReport({report_note:e.target.value})}/></label>
    <label className="block">Layout
      <select className="block w-full rounded-md border bg-background p-2" value={report.template}
        onChange={e=>changeReport({template:e.target.value as AcademicRules["template"]})}>
        <option value="standard">Standard · subjects and mean</option>
        <option value="detailed">Detailed · learner details and counts</option>
        <option value="summary">Summary · overall result only</option>
      </select>
    </label>
    <label className="block">Signature label<Input maxLength={45} placeholder="Optional" value={report.signature}
      onChange={e=>changeReport({signature:e.target.value})}/></label>
    <p className={hint}>Regenerating earlier reports uses the current settings for the grade in that term. Recorded marks stay unchanged.</p>
  </fieldset>}
      {task==="Promotion" && <fieldset disabled={!!grade&&custom?.promotion==null} className={section}>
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
  </fieldset>}
      {task==="Assessment weights" && <fieldset disabled={!!grade&&custom?.weights==null} className={section}>
    <h2 className="text-lg font-semibold">Assessment weighting · {grade?.name??"School defaults"}</h2>
    <label className="flex items-center gap-2"><input type="checkbox" checked={!!Object.keys(weights).length}
      onChange={e=>change({weights:e.target.checked?{exam:100}:{}})}/>Set percentages by assessment type</label>
    {Object.keys(weights).length ? <>
      <p className={hint}>Use 0 to exclude a type. Each subject needs a score in every weighted type. Individual weights still apply within each type.</p>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {categories.map(key=><label className="capitalize" key={key}>{key} %<Input type="number" min={0} max={100}
          value={Object.hasOwn(weights,key)?weights[key]:0} onChange={e=>change({weights:{...weights,[key]:Number(e.target.value)}})}/></label>)}
      </div>
      <p aria-live="polite" className={total===100?"font-semibold":"text-destructive"}>Total {total}% of 100%</p>
    </>:<p className={hint}>Each assessment uses its own weight.</p>}
  </fieldset>}
      {task==="Admission numbers" && <section className={section}>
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
  </section>}
      {task==="Holidays" && <section className={section+" xl:col-span-2"}>
    <h2 className="text-lg font-semibold">School holidays</h2>
    <p className={hint}>Both dates are included. Choose which activities to block under Attendance and exams.</p>
    {holidays.map((h,i)=><div className="grid items-end gap-2 md:grid-cols-[1fr_1fr_1fr_auto]" key={i}>
      {(["name","start","end"] as const).map(key=><label className="min-w-0" key={key}>Holiday {key}
        <Input required maxLength={70} type={key==="name"?"text":"date"} min={key==="end"?h.start:undefined} value={h[key]}
          onChange={e=>change({holidays:holidays.map((v,j)=>i===j?{...v,[key]:e.target.value}:v)})}/></label>)}
      <Button type="button" variant="outline" onClick={()=>change({holidays:holidays.filter((_,j)=>i!==j)})}>Remove holiday</Button>
    </div>)}
    <Button type="button" variant="outline" disabled={holidays.length>=250}
      onClick={()=>change({holidays:[...holidays,{name:"",start:"",end:""}]})}>Add holiday</Button>
  </section>}

  </>
}
