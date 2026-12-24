import {Button} from "./ui/button"
import {field,muted,panel} from "./portal-controls"
import type {Catalog} from "./academic-rules"

type Credits={default:number,pass_mark:number,subjects:Record<string,number>,programme:boolean}
type Attendance={weight:number,late:number,excused:number|null}
export type Book={moderation:"off"|"manager"|"independent",overrides:boolean,pass_mark:number|null,
  credits:Credits|null,attendance:Attendance|null,gpa:{minimum:number,points:string}[]}
export const emptyBook:Book={moderation:"off",overrides:false,pass_mark:null,credits:null,attendance:null,gpa:[]}

export function GradebookPolicy({book=emptyBook,catalog,save}:{book?:Book,catalog:Catalog,save:(v:Book)=>void}){
  const {credits,attendance,gpa}=book
  const subjects=Array.from(new Map(catalog.grades.flatMap(g=>g.subjects).map(s=>[s.id,s])).values())
  function patch(v:Partial<Book>){save({...book,...v})}
  function number(label:string,value:number|null,change:(n:number)=>void,min=0,max?:number){
    return <label className="block">{label}<input type="number" required className={field} min={min} max={max}
      value={value??""} onChange={e=>change(Number(e.target.value))}/></label>
  }
  return <div className={panel}>
    <label className="block">Before publishing marks<select className={field} value={book.moderation}
      onChange={e=>patch({moderation:e.target.value as Book["moderation"]})}>
      <option value="off">No additional review</option><option value="manager">Academic manager approval</option>
      <option value="independent">Independent manager approval</option>
    </select></label>
    {book.moderation==="independent"&&<p className={muted}>An academic manager who did not submit, edit or override the sheet must approve it.</p>}
    <label className="block"><input type="checkbox" checked={book.overrides} onChange={e=>patch({overrides:e.target.checked})}/> Allow managers to override draft manual scores with a reason</label>
    <label className="block">Subject report pass mark (%) · blank hides pass rates
      <input type="number" className={field} min={0} max={100} value={book.pass_mark??""} onChange={e=>patch({pass_mark:e.target.value===""?null:Number(e.target.value)})}/></label>
    <details className="space-y-3 border-t pt-3"><summary className="cursor-pointer font-semibold">GPA scale · {gpa.length?gpa.length+" bands":"Off"}</summary>
      <p className={muted}>Start at 0%. Use increasing thresholds and non-decreasing points. Removing all bands turns GPA off.</p>
      {gpa.map((b,i)=><div className="grid items-end gap-2 sm:grid-cols-3" key={i}>
        {number("Minimum (%)",b.minimum,n=>patch({gpa:gpa.map((x,j)=>i===j?{...x,minimum:n}:x)}),0,100)}
        <label>Points<input type="number" min="0" step="0.001" required className={field} value={b.points}
          onChange={e=>patch({gpa:gpa.map((x,j)=>i===j?{...x,points:e.target.value}:x)})}/></label>
        <Button variant="outline" type="button" onClick={()=>patch({gpa:gpa.filter((_,j)=>j!==i)})}>Remove band</Button>
      </div>)}
      <Button type="button" onClick={()=>patch({gpa:[...gpa,{minimum:(gpa.at(-1)?.minimum??-1)+1,points:""}]})}>Add GPA band</Button>
    </details>
    <label className="block border-t pt-3"><input type="checkbox" checked={!!credits} onChange={e=>patch({credits:e.target.checked?{default:1,pass_mark:book.pass_mark??0,subjects:{},programme:false}:null})}/> Show term credits and weight GPA by credits</label>
    {credits&&<>
      <p className={muted}>These term figures do not award programme credits. A zero-credit subject is excluded from GPA.</p>
      {number("Default credits per subject",credits.default,n=>patch({credits:{...credits,default:n}}))}
      {number("Minimum score for credit (%)",credits.pass_mark,n=>patch({credits:{...credits,pass_mark:n}}),0,100)}
      <label className="block"><input type="checkbox" checked={credits.programme} onChange={e=>patch({credits:{...credits,programme:e.target.checked}})}/> Prefer the learner’s registered course credits when available</label>
      <details><summary className="cursor-pointer">Subject credit overrides</summary>
        {subjects.map(s=><label key={s.id} className="block">{s.name}<input className={field} type="number" min={0} placeholder={String(credits.default)}
          value={credits.subjects[s.id]??""} onChange={e=>{
            const next={...credits.subjects}
            if(e.target.value==="")delete next[s.id]
            else next[s.id]=Number(e.target.value)
            patch({credits:{...credits,subjects:next}})
          }}/></label>)}
      </details>
    </>}
    <label className="block border-t pt-3"><input type="checkbox" checked={!!attendance} onChange={e=>patch({attendance:e.target.checked?{weight:1,late:100,excused:null}:null})}/> Include daily attendance in term averages</label>
    {attendance&&<>
      <p className={muted}>Present counts as 100%, absent as 0%. Only recorded days count. No eligible days means an incomplete average. This affects ranking and progression, while subject marks stay unchanged.</p>
      {number("Attendance weight (%)",attendance.weight,n=>patch({attendance:{...attendance,weight:n}}),1,99)}
      {number("Late day value (%)",attendance.late,n=>patch({attendance:{...attendance,late:n}}),0,100)}
      <label className="block">Excused day value (%) · blank excludes day<input type="number" min={0} max={100} className={field}
        value={attendance.excused??""} onChange={e=>patch({attendance:{...attendance,excused:e.target.value===""?null:Number(e.target.value)}})}/></label>
    </>}
  </div>
}
