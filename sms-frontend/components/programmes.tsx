"use client"

import {useState,useEffect} from "react"
import api from "@/lib/axios-setup"
import {Button} from "./ui/button"
import {Input} from "./ui/input"
import {FormDialog} from "./ui/form-dialog"
import {failure} from "./school-services"

const root="/api/programmes"
const control="block w-full min-w-0 min-h-11 rounded-lg border bg-background px-2"
const card="min-w-0 space-y-3 rounded-xl border bg-card p-4 text-sm [overflow-wrap:anywhere]"
type Unit={subject:string,core:boolean,credits:number}
type Course={
  id?:string,revision:number,programme:string,name:string,department:string,level:string,cohort:string,
  year:string,grade:string,start:string,end:string,capacity:number|null,min_choices:number,max_choices:number|null,
  min_credits:number,max_credits:number|null,units:Unit[],closed:boolean
}
type Learner={id:string,name:string,grade:string,year:string,revision:number,
  registration?:{course:Course|null,subjects?:Record<string,string>,credits?:number}}
type Directory={school_id:string,years:Record<string,{name:string,start:string,end:string}>,
  grades:Record<string,{name:string,subjects:Record<string,string>}>,courses:Course[],learners:Learner[]}
type Save=(body:object)=>void

function Editor({data,initial,save}:{data:Directory,initial?:Course,save:Save}){
  const [c,set]=useState<Course>(initial??{revision:0,programme:"",name:"",department:"",level:"",cohort:"",
    year:"",grade:"",start:"",end:"",capacity:null,min_choices:0,max_choices:null,min_credits:0,max_credits:null,units:[],closed:false})
  const subjects=data.grades[c.grade]?.subjects??{}
  const change=(subject:string,unit?:Unit)=>set({...c,units:[...c.units.filter(u=>u.subject!==subject),...(unit?[unit]:[])]})
  const year=data.years[c.year]
  return <form className="space-y-4" onSubmit={e=>{e.preventDefault();save(c)}}>
    <div className="grid gap-3 sm:grid-cols-2">
      {([["programme","Programme"],["name","Course name"],["level","Level"],["department","Department"],["cohort","Cohort"]] as const).map(([k,title])=>
        <label key={k}>{title}<Input required={k==="name"||k==="programme"} value={c[k]} list={k==="programme"?"programmes":undefined}
          maxLength={k==="level"||k==="cohort"?100:120} onChange={e=>set({...c,[k]:e.target.value})}/></label>)}
      <datalist id="programmes">{Array.from(new Set(data.courses.map(x=>x.programme))).map(x=><option key={x}>{x}</option>)}</datalist>
      <label>Grade<select required className={control} disabled={!!initial} value={c.grade} onChange={e=>set({...c,grade:e.target.value,units:[]})}>
        <option value="">Choose grade</option>{Object.entries(data.grades).map(([id,g])=><option key={id} value={id}>{g.name}</option>)}</select></label>
      <label>Academic year<select required className={control} disabled={!!initial} value={c.year} onChange={e=>{
        const id=e.target.value,y=data.years[id]
        set({...c,year:id,start:y?.start??"",end:y?.end??""})
      }}><option value="">Choose year</option>{Object.entries(data.years).map(([id,y])=><option key={id} value={id}>{y.name}</option>)}</select></label>
      {(["start","end"] as const).map(k=><label key={k}>{k==="start"?"Starts":"Ends"}<Input type="date" required min={k==="end"?c.start:year?.start}
        max={year?.end} value={c[k]} onChange={e=>set({...c,[k]:e.target.value})}/></label>)}
    </div>
    <p>Choose subjects for this course. Credits are separate from weekly hours.</p>
    {Object.entries(subjects).map(([subject,name])=>{
      const u=c.units.find(x=>x.subject===subject)
      return <div key={subject} className="grid items-end gap-2 sm:grid-cols-2">
        <label>{name}<select className={control} value={!u?"":u.core?"core":"option"} onChange={e=>change(subject,e.target.value?
          {subject,core:e.target.value==="core",credits:u?.credits??0}:undefined)}>
          <option value="">Exclude</option><option value="core">Compulsory</option><option value="option">Elective</option>
        </select></label>
        {u&&<label>Credits<Input type="number" min={0} max={100000} required value={u.credits}
          onChange={e=>change(subject,{...u,credits:Number(e.target.value)})}/></label>}
      </div>
    })}
    <p>Leave capacity and maximums blank for no limit. Use zero minimum credits for unweighted courses.</p>
    <div className="grid gap-3 sm:grid-cols-2">
      {([["min_choices","Minimum electives"],["max_choices","Maximum electives"],["min_credits","Minimum credits"],["max_credits","Maximum credits"],["capacity","Capacity"]] as const).map(([k,title])=>
        <label key={k}>{title}<Input type="number" min={k==="capacity"?1:0} required={k.startsWith("min")} value={c[k]??""}
          onChange={e=>set({...c,[k]:e.target.value===""?null:Number(e.target.value)})}/></label>)}
    </div>
    <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={c.closed} onChange={e=>set({...c,closed:e.target.checked})}/>Close registration</label>
    <p>Existing approvals keep their original subjects until reviewed again.</p>
    <Button disabled={!c.units.length}>Save course</Button>
  </form>
}

function Registration({data,learner:l,save}:{data:Directory,learner:Learner,save:Save}){
  const options=data.courses.filter(c=>!c.closed&&c.year===l.year&&c.grade===l.grade)
  const prior=l.registration
  const [id,pick]=useState(options.find(c=>c.id===prior?.course?.id)?.id??"")
  const c=options.find(x=>x.id===id)
  const [choices,choose]=useState(c?.units.filter(u=>!u.core&&prior?.subjects?.[u.subject]).map(u=>u.subject)??[])
  const selected=c?.units.filter(u=>u.core||choices.includes(u.subject))??[]
  const total=selected.reduce((sum,u)=>sum+u.credits,0)
  const valid=c&&selected.length>0&&choices.length>=c.min_choices&&choices.length<=(c.max_choices??Infinity)
    &&total>=c.min_credits&&total<=(c.max_credits??Infinity)
  return <form className="space-y-4" onSubmit={e=>{
    e.preventDefault()
    save({placement:l.id,revision:l.revision,course:c?.id??null,course_revision:c?.revision??0,electives:choices})
  }}>
    <p>{l.name} · {data.grades[l.grade]?.name} · {data.years[l.year]?.name}</p>
    {prior?.course&&<p>Currently registered for {prior.course.name} · {Object.values(prior.subjects??{}).join(", ")}</p>}
    <label className="block">Course<select required className={control} value={id} onChange={e=>{pick(e.target.value);choose([])}}>
      <option value="">Choose course</option>
      {options.map(x=><option key={x.id} value={x.id}>{[x.programme,x.name,x.level,x.cohort].filter(Boolean).join(" · ")}</option>)}
      {prior?.course&&<option value="release">Restore full class curriculum</option>}
    </select></label>
    {c&&<>
      {c.units.map(u=><label key={u.subject} className="flex min-h-11 items-center gap-3 rounded-lg border p-3">
        <input type="checkbox" disabled={u.core} checked={u.core||choices.includes(u.subject)}
          onChange={e=>choose(e.target.checked?[...choices,u.subject]:choices.filter(s=>s!==u.subject))}/>
        {data.grades[l.grade]?.subjects[u.subject]??"Unavailable"} · {u.core?"Compulsory":"Elective"} · {u.credits} credits
      </label>)}
      <p aria-live="polite">{choices.length} electives ({c.min_choices}–{c.max_choices??"any"}) · {total} credits ({c.min_credits}–{c.max_credits??"any"})</p>
      {!valid&&<p>Choose at least one subject and meet both limits.</p>}
    </>}
    <Button disabled={!valid&&id!=="release"}>{id==="release"?"Restore class subjects":"Approve registration"}</Button>
  </form>
}

export function Programmes({school}:{school:string}){
  const [data,load]=useState<Directory>(),[error,fail]=useState(""),[busy,wait]=useState(false)
  const [dialog,open]=useState<Course|Learner|"new">(),[register,toggle]=useState(false)
  const [query,search]=useState(""),[version,reload]=useState(0),[notice,show]=useState("")
  useEffect(()=>{
    const controller=new AbortController()
    api.get<Directory>(root,{signal:controller.signal,headers:{"X-School-ID":school}}).then(r=>{
      if(!controller.signal.aborted&&r.data.school_id===school)load(r.data)
    }).catch(e=>{if(!controller.signal.aborted)fail(failure(e))})
    return ()=>controller.abort()
  },[school,version])
  if(!data)return <p role="status">{error||"Loading programmes…"}</p>
  const learner=dialog&&dialog!=="new"&&"registration" in dialog?dialog:undefined
  const save=async(body:object)=>{
    wait(true);fail("")
    try{
      await api.request({url:root+(learner?"/approve":"/course"),method:learner?"post":"put",data:{...body,school_id:school},headers:{"X-School-ID":school}})
      open(undefined);show(learner?"Registration updated.":"Course saved.");load(undefined);reload(version+1)
    }catch(e){fail(failure(e))}finally{wait(false)}
  }
  const match=(s:string)=>s.toLowerCase().includes(query.trim().toLowerCase())
  const courses=data.courses.filter(c=>match([c.programme,c.name,c.level,c.cohort,data.grades[c.grade]?.name,data.years[c.year]?.name].join(" ")))
  const people=data.learners.filter(l=>match([l.name,data.grades[l.grade]?.name,data.years[l.year]?.name,l.registration?.course?.name].join(" ")))
  return <section className={card}>
    <h2 className="text-lg font-semibold">Programmes and subjects</h2>
    <p>Learners follow their full class curriculum until you approve a course for their placement.</p>
    <div className="flex flex-wrap gap-2">{["Courses","Subject registration"].map((x,i)=>
      <Button key={x} variant={register===!!i?"default":"outline"} onClick={()=>{toggle(!!i);search("");show("")}}>{x}</Button>)}</div>
    {notice&&<p role="status">{notice}</p>}
    <Input type="search" aria-label="Search" placeholder={register?"Search learner, grade or course":"Search courses"} value={query} onChange={e=>search(e.target.value)}/>
    {register?<>
      {!people.length&&<p>No matching active or scheduled placements in open academic years.</p>}
      {people.map(l=><article className={card} key={l.id}>
        <h3 className="font-semibold">{l.name} · {data.grades[l.grade]?.name} · {data.years[l.year]?.name}</h3>
        <p>{l.registration?.course?[l.registration.course.programme,l.registration.course.name,Object.values(l.registration.subjects??{}).join(", ")].join(" · "):"Full class curriculum"}</p>
        <Button variant="outline" onClick={()=>open(l)}>Review subjects</Button>
      </article>)}
    </>:<>
      {Object.keys(data.grades).length&&Object.keys(data.years).length?<Button onClick={()=>open("new")}>Add course</Button>:<p>Set up grade subjects and an open academic year first.</p>}
      {!courses.length&&<p>No matching courses.</p>}
      <div className="grid gap-3 md:grid-cols-2">{courses.map(c=><article className={card} key={c.id}>
        <h3 className="font-semibold">{c.programme} · {c.name}</h3>
        <p>{[data.grades[c.grade]?.name,data.years[c.year]?.name,c.level,c.cohort,c.closed?"Closed":"Open"].filter(Boolean).join(" · ")}</p>
        <p>{c.start} – {c.end} · {c.units.length} subjects</p>
        <Button variant="outline" onClick={()=>open(c)}>Edit course</Button>
      </article>)}</div>
    </>}
    {dialog&&<FormDialog title={learner?"Subject registration":dialog==="new"?"Add course":"Edit course"} busy={busy} feedback={error}
      onDismiss={()=>{open(undefined);fail("")}}>
      {learner?<Registration data={data} learner={learner} save={save}/>:
        <Editor data={data} initial={dialog!=="new"&&"programme" in dialog?dialog:undefined} save={save}/>}
    </FormDialog>}
  </section>
}
