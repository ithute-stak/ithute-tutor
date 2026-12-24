import {useState} from "react"
import {Button} from "./ui/button"
import {field,panel,muted} from "./portal-controls"

export type Delivery={minutes:number|null,attempts:number|null,passing:string|null,until_pass:boolean,basis:string}
export type Portfolio={enabled:boolean,threshold:string|null,minimum:number,basis:string,skills:string[]}
export const original:Delivery={minutes:null,attempts:1,passing:null,until_pass:false,basis:"latest"}

export function QuizRules({value=original,save}:{value?:Delivery,save:(v:Delivery)=>void}){
  return <section className={panel}>
    <h3 className="font-semibold">Online quiz rules</h3>
    <p className={muted}>Applies to quizzes, tests and exams opened online after these rules take effect. Opening a paper fixes its rules for every learner.</p>
    <div className="grid gap-4 sm:grid-cols-2">
      <label>Minutes per attempt<input className={field} type="number" min="1" max="525600" placeholder="No timer" value={value.minutes??""}
        onChange={e=>save({...value,minutes:e.target.value?Number(e.target.value):null})}/></label>
      <label>Attempts including the first<input className={field} type="number" min="1" max="10000" placeholder="Unlimited" value={value.attempts??""}
        onChange={e=>save({...value,attempts:e.target.value?Number(e.target.value):null})}/></label>
      <label>Passing mark (%)<input className={field} type="number" min="0" max="100" step=".01" placeholder="No pass threshold" value={value.passing??""}
        onChange={e=>save({...value,passing:e.target.value||null,until_pass:!!e.target.value&&value.until_pass})}/></label>
      <label>Grade book score<select className={field} value={value.basis} onChange={e=>save({...value,basis:e.target.value})}>
        <option value="first">First attempt</option><option value="latest">Latest attempt</option>
        <option value="best">Highest score</option><option value="average">Average of graded attempts</option>
      </select></label>
    </div>
    <label className="block"><input type="checkbox" disabled={value.passing===null} checked={value.until_pass}
      onChange={e=>save({...value,until_pass:e.target.checked})}/> Stop retakes when the grade book score reaches the passing mark</label>
    <p className={muted}>Leave minutes blank for untimed work. Timed attempts automatically submit saved answers at expiry, even when disconnected. Leave attempts blank for unlimited tries. Written answers must be marked before a retake.</p>
  </section>
}

export function SkillRules({value={enabled:false,threshold:null,minimum:1,basis:"all",skills:[]},save}:{value?:Portfolio,save:(v:Portfolio)=>void}){
  const [tag,set]=useState("")
  return <section className={panel}>
    <h3 className="font-semibold">Skill portfolios</h3>
    <label className="block"><input type="checkbox" checked={value.enabled} onChange={e=>save({...value,enabled:e.target.checked})}/> Enable skills portfolios</label>
    {value.enabled&&<>
      <p className={muted}>Use topic names from published quiz questions. Leave the list empty to include every tagged skill. Practice is excluded.</p>
      <label className="block">Exact topic name<input className={field} value={tag} maxLength={160} onChange={e=>set(e.target.value)}/></label>
      <Button type="button" disabled={!tag.trim()||value.skills.includes(tag.trim())} onClick={()=>{save({...value,skills:[...value.skills,tag.trim()]});set("")}}>Add skill</Button>
      {value.skills.map(s=><div key={s} className="flex flex-wrap items-center gap-2 [overflow-wrap:anywhere]">{s}<Button type="button" variant="outline" onClick={()=>save({...value,skills:value.skills.filter(x=>x!==s)})}>Remove</Button></div>)}
      <label className="block">Skill evidence<select className={field} value={value.basis} onChange={e=>save({...value,basis:e.target.value})}>
        <option value="all">All attempts weighted by points</option><option value="best">Highest percentage</option><option value="latest">Latest attempt</option>
      </select></label>
      <label className="block">Mastery threshold (%)<input className={field} type="number" min="0" max="100" step=".01" placeholder="Progress only" value={value.threshold??""} onChange={e=>save({...value,threshold:e.target.value||null})}/></label>
      {value.threshold!==null&&<label className="block">Minimum attempts showing this skill<input className={field} required type="number" min="1" value={value.minimum||""} onChange={e=>save({...value,minimum:Number(e.target.value)})}/></label>}
    </>}
  </section>
}
