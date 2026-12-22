import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"

const categories = ["assignment","quiz","test","project","practical","exam","other"]
export type AcademicRules = {
  promotion: { average:number; pass_mark:number; subjects:number } | null
  weights: Record<string,number>
  template: "standard"|"detailed"|"summary"
  signature: string
  numbering: { prefix:string; year:boolean; digits:number }
  holidays: { name:string; start:string; end:string }[]
}

export function invalidRules(r:AcademicRules){
  if(Object.keys(r.weights).length && Object.values(r.weights).reduce((x,y)=>x+y,0)!==100)
    return "Assessment weights must add up to 100%."
  const dates=[...r.holidays].sort((a,b)=>a.start.localeCompare(b.start))
  if(dates.some((h,i)=>!h.name.trim() || h.end<h.start || (i>0 && dates[i-1].end>=h.start)))
    return "Give each holiday a name and check that the dates do not overlap."
  return ""
}

const section="space-y-3 rounded-2xl border bg-card p-5 text-sm min-w-0"
const hint="text-muted-foreground"
export function AcademicOptions({rules,change}:{rules:AcademicRules,change:(v:Partial<AcademicRules>)=>void}){
  const {promotion,numbering,holidays,weights}=rules
  const total=Object.values(weights).reduce((a,b)=>a+b,0)
  return <>
    <section className={section}>
      <h2 className="text-lg font-semibold">Promotion rules</h2>
      <p className={hint}>Show a recommendation on term reports. Staff decide whether to move a learner to another class.</p>
      <label className="flex items-center gap-2"><input type="checkbox" checked={!!promotion}
        onChange={e=>change({promotion:e.target.checked?{average:50,pass_mark:50,subjects:1}:null})}/>Recommend promotion</label>
      {promotion && <div className="grid gap-3 sm:grid-cols-3">
        {([["average","Mean required %"],["pass_mark","Subject pass %"],["subjects","Subjects to pass"]] as const).map(([key,label])=>
          <label key={key}>{label}<Input type="number" required min={key==="subjects"?1:0} max={100}
            value={promotion[key]} onChange={e=>change({promotion:{...promotion,[key]:Number(e.target.value)}})}/></label>)}
      </div>}
    </section>
    <section className={section}>
      <h2 className="text-lg font-semibold">Assessment weighting</h2>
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
    </section>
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
