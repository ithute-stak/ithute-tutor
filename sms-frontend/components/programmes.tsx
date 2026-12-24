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
type Policy={self_service:boolean,opens:string|null,closes:string|null,prerequisite:string|null,
  pass_mark:string|null,minimum:number,require_core:boolean,plan?:string|null,fixed:string,per_credit:string,due:string|null}
type Credit={programme:string,name:string,year:string,earned:number,attempted:number,passed:boolean,minimum:number,pass_mark:string,
  require_core:boolean,subjects:{name:string,score:number,earned:number,credits:number,passed:boolean}[]}
type Ticket={id:string,status:string,data:{name:string,subjects:Record<string,string>,credits:number,charge:string|null}}
type Course={
  policy?:Policy,
  id?:string,revision:number,programme:string,name:string,department:string,level:string,cohort:string,
  year:string,grade:string,start:string,end:string,capacity:number|null,min_choices:number,max_choices:number|null,
  min_credits:number,max_credits:number|null,units:Unit[],closed:boolean
}
type Learner={request?:Ticket,award?:Credit,invoice?:string,id:string,name:string,grade:string,year:string,revision:number,
  registration?:{charge?:string,currency?:string,course:Course|null,subjects?:Record<string,string>,credits?:number}}
type Directory={currency:string,billing:boolean,plans:{id:string,name:string,grade:string}[],school_id:string,years:Record<string,{name:string,start:string,end:string}>,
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

function Registration({data,learner:l,save,self=false}:{self?:boolean,data:Pick<Directory,"grades"|"years"|"courses"|"currency">,learner:Learner,save:Save}){
  const options=data.courses.filter(c=>!c.closed&&c.year===l.year&&c.grade===l.grade)
  const prior=l.registration
  const [id,pick]=useState(options.find(c=>c.id===prior?.course?.id)?.id??"")
  const c=options.find(x=>x.id===id)
  const [choices,choose]=useState(c?.units.filter(u=>!u.core&&prior?.subjects?.[u.subject]).map(u=>u.subject)??[])
  const selected=c?.units.filter(u=>u.core||choices.includes(u.subject))??[]
  const total=selected.reduce((sum,u)=>sum+u.credits,0)
  const valid=c&&selected.length>0&&choices.length>=c.min_choices&&choices.length<=(c.max_choices??Infinity)
    &&total>=Math.max(c.min_credits,c.policy?.pass_mark!=null?c.policy.minimum:0)&&total<=(c.max_credits??Infinity)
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
      {c.policy&&<>
        {c.policy.pass_mark!=null&&<p>Pass mark {c.policy.pass_mark}% · Earn at least {c.policy.minimum} credits {c.policy.require_core?"and pass every compulsory subject":""}</p>}
        {(Number(c.policy.fixed)>0||Number(c.policy.per_credit)>0)&&<p>Course fee · {data.currency} {(Number(c.policy.fixed)+total*Number(c.policy.per_credit)).toFixed(2)} · Due {c.policy.due}</p>}
      </>}
      {!valid&&<p>Choose at least one subject and meet both limits.</p>}
    </>}
    <Button disabled={!valid&&id!=="release"}>{self?"Submit request":id==="release"?"Restore class subjects":"Approve registration"}</Button>
  </form>
}

export function Programmes({school}:{school:string}){
  const [data,load]=useState<Directory>(),[error,fail]=useState(""),[busy,wait]=useState(false)
  const [policy,settings]=useState<Course>()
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
      settings(undefined);open(undefined);show(learner?"Registration updated.":"Course saved.");load(undefined);reload(version+1)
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
        <div className="flex flex-wrap gap-2">
          {!l.award&&l.request?.status!=="pending"&&<Button variant="outline" onClick={()=>open(l)}>Review subjects</Button>}
          <Actions l={l} school={school} billing={data.billing} done={message=>{show(message);load(undefined);reload(version+1)}}/>
        </div>
      </article>)}
    </>:<>
      {Object.keys(data.grades).length&&Object.keys(data.years).length?<Button onClick={()=>open("new")}>Add course</Button>:<p>Set up grade subjects and an open academic year first.</p>}
      {!courses.length&&<p>No matching courses.</p>}
      <div className="grid gap-3 md:grid-cols-2">{courses.map(c=><article className={card} key={c.id}>
        <h3 className="font-semibold">{c.programme} · {c.name}</h3>
        <p>{[data.grades[c.grade]?.name,data.years[c.year]?.name,c.level,c.cohort,c.closed?"Closed":"Open"].filter(Boolean).join(" · ")}</p>
        <p>{c.start} – {c.end} · {c.units.length} subjects</p>
        <div className="flex flex-wrap gap-2"><Button variant="outline" onClick={()=>open(c)}>Edit course</Button>
          <Button variant="outline" onClick={()=>settings(c)}>Course rules</Button></div>
      </article>)}</div>
    </>}
    {policy&&<FormDialog title="Course rules" busy={busy} feedback={error} onDismiss={()=>{settings(undefined);fail("")}}>
      <Rules c={policy} data={data} save={save}/>
    </FormDialog>}
    {dialog&&<FormDialog title={learner?"Subject registration":dialog==="new"?"Add course":"Edit course"} busy={busy} feedback={error}
      onDismiss={()=>{open(undefined);fail("")}}>
      {learner?<Registration data={data} learner={learner} save={save}/>:
        <Editor data={data} initial={dialog!=="new"&&"programme" in dialog?dialog:undefined} save={save}/>}
    </FormDialog>}
  </section>
}

function Rules({c,data,save}:{c:Course,data:Directory,save:Save}){
  const [p,set]=useState<Policy>(c.policy??{self_service:false,opens:null,closes:null,prerequisite:null,
    pass_mark:null,minimum:0,require_core:false,plan:null,fixed:"0",per_credit:"0",due:null})
  return <form className="space-y-4" onSubmit={e=>{e.preventDefault();save({...c,policy:p})}}>
    <h3 className="font-semibold">{c.programme} · {c.name}</h3>
    <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={p.self_service}
      onChange={e=>set({...p,self_service:e.target.checked})}/>Allow learner requests</label>
    {p.self_service&&<div className="grid gap-3 sm:grid-cols-2">
      {(["opens","closes"] as const).map(k=><label key={k}>Registration {k}<Input type="date" value={p[k]??""}
        onChange={e=>set({...p,[k]:e.target.value||null})}/></label>)}
      <p>Blank dates leave the window unrestricted. Staff approval is required.</p>
    </div>}
    <label className="block">Required prior course<select className={control} value={p.prerequisite??""} onChange={e=>set({...p,prerequisite:e.target.value||null})}>
      <option value="">No prerequisite</option>{data.courses.filter(x=>x.id!==c.id&&x.policy?.pass_mark!=null).map(x=>
        <option key={x.id} value={x.id}>{[x.programme,x.name,x.level,x.cohort,data.years[x.year]?.name||x.start].filter(Boolean).join(" · ")}</option>)}
    </select></label>
    <fieldset className={card}><legend>Credit transcript and progression</legend>
      <p>Leave the pass mark blank to disable credit decisions. A pass unlocks courses that require this one.</p>
      <label className="block">Subject pass mark (%)<Input type="number" min={0} max={100} step="0.01" value={p.pass_mark??""}
        onChange={e=>set({...p,pass_mark:e.target.value||null})}/></label>
      {p.pass_mark!==null&&<>
        <label className="block">Credits required to pass<Input required type="number" min={0} value={p.minimum}
          onChange={e=>set({...p,minimum:Number(e.target.value)})}/></label>
        <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={p.require_core} onChange={e=>set({...p,require_core:e.target.checked})}/>Require every compulsory subject to pass</label>
      </>}
    </fieldset>
    {data.billing&&<fieldset className={card}><legend>Billing · {data.currency}</legend>
      <label>Grade fee plan<select className={control} value={p.plan??""} onChange={e=>set({...p,plan:e.target.value||null,
        ...(!e.target.value?{fixed:"0",per_credit:"0",due:null}:{})})}>
        <option value="">No course invoice</option>{data.plans.filter(x=>x.grade===c.grade).map(x=><option key={x.id} value={x.id}>{x.name}</option>)}
      </select></label>
      {p.plan&&<>
        {(["fixed","per_credit"] as const).map(k=><label key={k} className="block">{k==="fixed"?"Base fee":"Fee per registered credit"}
          <Input required type="number" min={0} step="0.01" value={p[k]} onChange={e=>set({...p,[k]:e.target.value})}/></label>)}
        <label className="block">Payment due<Input required type="date" value={p.due??""} onChange={e=>set({...p,due:e.target.value})}/></label>
        <p>School administrators review and post invoices after approval.</p>
      </>}
    </fieldset>}
    <p>Rules apply to new approvals. Review existing registrations again to adopt changes.</p>
    <Button>Save rules</Button>
  </form>
}

function Transcript({school,placement}:{school:string,placement?:string}){
  const [error,fail]=useState("")
  return <><Button variant="outline" onClick={async()=>{
    try{
      const r=await api.get<Blob>(root+"/transcript",{params:{placement},responseType:"blob",headers:{"X-School-ID":school}})
      const a=document.createElement("a")
      a.href=URL.createObjectURL(r.data);a.download="credit-transcript.pdf";a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),30000)
    }catch{fail("Transcript unavailable. Refresh and try again.")}
  }}>Transcript PDF</Button>{error&&<p role="alert">{error}</p>}</>
}

function Statement({a}:{a:Credit}){
  return <article className={card}>
    <h3 className="font-semibold">{a.programme} · {a.name} · {a.year}</h3>
    {a.subjects.map((x,i)=><p key={i}>{x.name} · {x.score}% · {x.earned}/{x.credits} credits · {x.passed?"Passed":"Failed"}</p>)}
    <p>Pass mark {a.pass_mark}% · Minimum {a.minimum} credits {a.require_core?"· All compulsory subjects required":""}</p>
    <strong>{a.earned}/{a.attempted} credits · {a.passed?"Passed":"Not passed"}</strong>
  </article>
}

function Actions({l,school,billing,done}:{l:Learner,school:string,billing:boolean,done:(message:string)=>void}){
  const [task,open]=useState(""),[error,fail]=useState(""),[busy,wait]=useState(false),[result,preview]=useState<Credit>()
  const req=l.request,reg=l.registration
  const run=async(path:string,message:string)=>{
    wait(true);fail("")
    try{
      const r=await api.post(root+"/"+path,{school_id:school,...(path.startsWith("review")?{id:req?.id}:
        {placement:l.id,revision:l.revision,...(path==="award"?{preview:result}:{})})},{headers:{"X-School-ID":school}})
      if(path==="preview"){preview(r.data);open("Credit decision")}
      else done(message+(r.data.number??""))
    }catch(e){fail(failure(e))}finally{wait(false)}
  }
  return <>
    {req?.status==="pending"&&<Button onClick={()=>open("Learner request")}>Review request</Button>}
    {l.award?<Transcript school={school} placement={l.id}/>:reg?.course?.policy?.pass_mark!=null&&
      <Button disabled={busy} variant="outline" onClick={()=>run("preview","")}>Preview credits</Button>}
    {l.invoice?<p>Invoice · {l.invoice}</p>:billing&&Number(reg?.charge)>0&&<Button variant="outline" onClick={()=>open("Course invoice")}>Review invoice</Button>}
    {!task&&error&&<p role="alert">{error}</p>}
    {task&&<FormDialog title={task} busy={busy} feedback={error} onDismiss={()=>{open("");fail("")}}>
      <p>{l.name}</p>
      {task==="Learner request"&&req&&<>
        <p>{req.data.name} · {Object.values(req.data.subjects).join(", ")} · {req.data.credits} credits</p>
        <div className="flex flex-wrap gap-2"><Button onClick={()=>run("review?accept=true","Request approved.")}>Approve request</Button>
          <Button variant="outline" onClick={()=>run("review?accept=false","Request declined.")}>Decline</Button></div>
      </>}
      {task==="Credit decision"&&result&&<>
        <Statement a={result}/>
        <p>Publishing locks this registration and adds the decision to the learner’s transcript. Publish only when marking is complete.</p>
        <Button onClick={()=>run("award","Credits published.")}>Publish credits</Button>
      </>}
      {task==="Course invoice"&&reg&&<>
        <p>{reg.course?.name} · {reg.credits} credits · {reg.currency} {reg.charge} · Due {reg.course?.policy?.due}</p>
        <p>This posts an unpaid invoice and locks the course and fee amount.</p>
        <Button onClick={()=>run("invoice","Posted ")}>Post invoice</Button>
      </>}
    </FormDialog>}
  </>
}

type Place={id:string,revision:number,room:string,year:string,options:Course[],subjects:Record<string,string>,
  request?:Ticket,registered:Record<string,string>,award?:Credit,invoice?:string}
type Mine={currency:string,places:Place[],awards:Credit[]}

export function MyCourses({school}:{school:string}){
  const [data,load]=useState<Mine>(),[error,fail]=useState(""),[busy,wait]=useState(false)
  const [place,open]=useState<Place>(),[version,reload]=useState(0)
  useEffect(()=>{
    const ctl=new AbortController()
    api.get<Mine>(root+"/mine",{headers:{"X-School-ID":school},signal:ctl.signal})
      .then(r=>{if(!ctl.signal.aborted)load(r.data)}).catch(e=>{if(!ctl.signal.aborted)fail(failure(e))})
    return ()=>ctl.abort()
  },[version,school])
  const submit=async(path:string,body:object)=>{
    wait(true);fail("")
    try{
      await api.post(root+path,{...body,school_id:school},{headers:{"X-School-ID":school}})
      open(undefined);load(undefined);reload(version+1)
    }catch(e){fail(failure(e))}finally{wait(false)}
  }
  if(!data)return <p role="status">{error||"Loading courses…"}</p>
  return <div className="space-y-4">
    {!place&&error&&<p role="alert">{error}</p>}
    {!data.places.length&&<p>No open academic placements.</p>}
    {data.places.map(x=><article key={x.id} className={card}>
      <h3 className="font-semibold">{x.year} · {x.room}</h3>
      <p>{Object.values(x.registered).join(", ")||"Full class curriculum"}</p>
      {x.invoice&&<p>Invoice · {x.invoice}</p>}
      {x.request&&<p>Request {x.request.status} · {x.request.data.name} · {Object.values(x.request.data.subjects).join(", ")}</p>}
      {x.request?.status==="pending"?<Button disabled={busy} variant="outline" onClick={()=>submit("/withdraw",{id:x.request?.id})}>Withdraw request</Button>:
        !x.award&&(x.options.length?<Button onClick={()=>open(x)}>Choose subjects</Button>:<p>No courses open for requests.</p>)}
    </article>)}
    {data.awards.length>0&&<><Transcript school={school}/>{data.awards.map((a,i)=><Statement key={i} a={a}/>)}</>}
    {place&&<FormDialog title="Choose subjects" feedback={error} busy={busy} onDismiss={()=>{open(undefined);fail("")}}>
      <p>Your current subjects stay in place until the school approves your request.</p>
      <Registration self learner={{id:place.id,revision:place.revision,name:place.room,grade:"current",year:"current"}}
        data={{currency:data.currency,grades:{current:{name:"Subjects",subjects:place.subjects}},
          years:{current:{name:place.year,start:"",end:""}},courses:place.options.map(c=>({...c,year:"current",grade:"current"}))}}
        save={body=>submit("/request",body)}/>
    </FormDialog>}
  </div>
}
