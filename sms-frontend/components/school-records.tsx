"use client"

import {useEffect,useState} from "react"
import {Button} from "./ui/button"
import {Input} from "./ui/input"
import {FormDialog} from "./ui/form-dialog"
import {failure} from "./school-services"
import api from "@/lib/axios-setup"

const root="/api/school-records"
const card="min-w-0 space-y-4 rounded-xl border bg-card p-4 text-sm [overflow-wrap:anywhere]"
const control="block min-h-11 w-full min-w-0 rounded-lg border bg-background px-3 py-2"
const titles={student:"Students",guardian:"Guardians",teacher:"Teachers"}
type Kind=keyof typeof titles
const kinds=Object.keys(titles) as Kind[]
const formats={text:"Text",date:"Date",email:"Email",phone:"Phone",choice:"Single choice",multiple:"Multiple choices",authorization:"Pickup authorisation"}
type Field={id:string,kind:Kind,label:string,format:keyof typeof formats,choices:string[],required:boolean,visible:boolean,export:boolean,archived:boolean}
type Settings={school_id:string,revision:number,fields:Field[],siblings:boolean,journal:boolean,restrict_teaching:boolean,departments:Record<string,string[]>}
type Person={id:string,name:string,detail:string}
type Directory={settings:Settings,subjects:Record<string,string>,people:Record<Kind,Person[]>}
type Profile={revision:number,settings_revision:number,school_id:string,values:Record<string,string|string[]>,subjects:string[],departments:string[]}
type History={notes:{id:string,day:string,entry:string}[],siblings:string[]}
const config=(school:string)=>({headers:{"X-School-ID":school}})
const toggle=(list:string[],key:string)=>list.includes(key)?list.filter(x=>x!==key):[...list,key]
const names=(items:string[])=>Object.fromEntries(items.map(x=>[x,x]))

function Choices({title,items,value,change}:{title:string,items:Record<string,string>,value:string[],change:(v:string[])=>void}){
  return <fieldset className="min-w-0"><legend className="font-semibold">{title}</legend>
    <div className="flex max-h-60 flex-wrap gap-x-5 overflow-y-auto">
      {Object.entries(items).map(([id,name])=><label key={id} className="flex min-h-11 items-center gap-2">
        <input type="checkbox" checked={value.includes(id)} onChange={()=>change(toggle(value,id))}/>{name}
      </label>)}
    </div>
  </fieldset>
}

type Common={data:Directory,kind:Kind,done:(message:string)=>void}
function Configure({data,kind,done}:{data:Directory,kind:Kind|"office",done:Common["done"]}){
  const [s,set]=useState(data.settings)
  const [department,enter]=useState("")
  const [error,fail]=useState("")
  const [busy,wait]=useState(false)
  function change(f:Field,v:Partial<Field>){
    set({...s,fields:s.fields.map(x=>x.id===f.id?{...x,...v}:x)})
  }
  async function save(){
    const fields=s.fields.map(f=>({...f,label:f.label.trim(),choices:f.choices.map(x=>x.trim()).filter(Boolean)}))
    if(fields.some(f=>!f.label||(["choice","multiple"].includes(f.format)&&!f.choices.length)))return fail("Check field names and enter at least one option for each choice field.")
    wait(true)
    try{await api.put(root+"/settings",{...s,fields},config(s.school_id));done("Record settings saved.")}
    catch(e){fail(failure(e))}finally{wait(false)}
  }
  return <fieldset disabled={busy} className="min-w-0 space-y-4 text-sm">
    {kind==="office"?<>
      <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={s.siblings} onChange={()=>set({...s,siblings:!s.siblings})}/> Confirm sibling links</label>
      <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={s.journal} onChange={()=>set({...s,journal:!s.journal})}/> Private learner journal for administrators</label>
      <section className={card}>
        <h3 className="font-semibold">Teaching departments</h3>
        <p>Choose subjects for each department, then assign departments and subjects on teacher records.</p>
        <label>Department name<Input value={department} maxLength={80} onChange={e=>enter(e.target.value)}/></label>
        <Button variant="outline" disabled={!department.trim()||Object.hasOwn(s.departments,department.trim())} onClick={()=>{
          set({...s,departments:{...s.departments,[department.trim()]:[]}});enter("")
        }}>Add department</Button>
        {Object.entries(s.departments).map(([name,ids])=><div key={name} className="space-y-2 border-t pt-3">
          <Choices title={name} items={data.subjects} value={ids} change={v=>set({...s,departments:{...s.departments,[name]:v}})}/>
          <Button variant="outline" onClick={()=>set({...s,departments:Object.fromEntries(Object.entries(s.departments).filter(([k])=>k!==name))})}>Remove department</Button>
        </div>)}
        <label className="flex gap-2"><input type="checkbox" checked={s.restrict_teaching} onChange={()=>set({...s,restrict_teaching:!s.restrict_teaching})}/> Require both subject and department approval on new teaching assignments</label>
        <p>Enable only after configuring teacher eligibility. Existing assignments remain unchanged.</p>
      </section>
    </>:<>
      <p>Choose what this school collects. New fields are private and excluded from downloads. Archiving hides a field and preserves its values.</p>
      {s.fields.filter(f=>f.kind===kind).map(f=><section key={f.id} className={card}>
        <label className="block">Field name<Input value={f.label} maxLength={80} onChange={e=>change(f,{label:e.target.value})}/></label>
        <label className="block">Field type<select className={control} value={f.format} disabled={data.settings.fields.some(x=>x.id===f.id)}
          onChange={e=>change(f,{format:e.target.value as Field["format"],choices:[]})}>
          {Object.entries(formats).filter(([k])=>k!=="authorization"||kind==="guardian").map(([k,v])=><option key={k} value={k}>{v}</option>)}
        </select></label>
        {["choice","multiple"].includes(f.format)&&<label className="block">Options, one per line<textarea className={control} value={f.choices.join("\n")} onChange={e=>change(f,{choices:e.target.value.split("\n")})}/></label>}
        {!f.archived&&<>
          <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={f.required} onChange={()=>change(f,{required:!f.required})}/> Required when saving this record</label>
          {kind!=="teacher"&&<label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={f.visible} onChange={()=>change(f,{visible:!f.visible})}/>{kind==="student"?"Show to learner and linked guardians":"Show to this linked guardian"}</label>}
          <label className="flex min-h-11 items-center gap-2"><input type="checkbox" checked={f.export} onChange={()=>change(f,{export:!f.export})}/> Include in administrator CSV</label>
        </>}
        {data.settings.fields.some(x=>x.id===f.id)?<Button variant="outline" onClick={()=>change(f,{archived:!f.archived})}>{f.archived?"Restore field":"Archive field"}</Button>:
          <Button variant="outline" onClick={()=>set({...s,fields:s.fields.filter(x=>x.id!==f.id)})}>Remove field</Button>}
      </section>)}
      <Button variant="outline" onClick={()=>set({...s,fields:[...s.fields,{kind,id:crypto.randomUUID(),label:"",format:"text",required:false,visible:false,export:false,archived:false,choices:[]}]})}>Add field</Button>
    </>}
    {error&&<p role="alert" className="text-destructive">{error}</p>}
    <div><Button disabled={busy||s===data.settings||!!department.trim()} onClick={save}>Save settings</Button></div>
  </fieldset>
}

function Edit({person,data,kind,done}:{person:Person}&Common){
  const [draft,set]=useState<Profile>()
  const [history,store]=useState<History>()
  const [error,fail]=useState("")
  const [busy,wait]=useState(false)
  const school=data.settings.school_id
  const url=root+"/profile/"+kind+"/"+person.id
  const learner=root+"/learner/"+person.id
  const [tab,view]=useState("Profile")
  const {journal,siblings}=data.settings
  useEffect(()=>{
    const c=new AbortController()
    const opt={...config(school),signal:c.signal}
    Promise.all([api.get<Profile>(url,opt),kind==="student"&&(journal||siblings)?api.get<History>(learner,opt):null]).then(([r,h])=>{
      if(c.signal.aborted)return
      if(r.data.school_id!==school||r.data.settings_revision!==data.settings.revision){fail("Settings changed. Reopen School records.");return}
      set(r.data);store(h?.data)
    }).catch(e=>{if(!c.signal.aborted)fail(failure(e))})
    return ()=>c.abort()
  },[url,learner,school,kind,journal,siblings,data.settings.revision])
  async function run(fn:()=>Promise<unknown>,text:string){
    wait(true)
    try{await fn();done(text)}catch(e){fail(failure(e))}finally{wait(false)}
  }
  if(!draft)return <p>{error||"Loading record…"}</p>
  const d=draft
  const fields=data.settings.fields.filter(f=>f.kind===kind&&!f.archived)
  return <fieldset disabled={busy} className="min-w-0 space-y-4 text-sm [overflow-wrap:anywhere]">
    <p className="font-semibold">{person.name} · {person.detail||titles[kind]}</p>
    {history&&<div className="flex flex-wrap gap-2">{["Profile",...(siblings?["Siblings"]:[]),...(journal?["Journal"]:[])].map(t=>
      <Button variant={t===tab?"default":"outline"} key={t} onClick={()=>view(t)}>{t}</Button>)}</div>}
    {error&&<p role="alert" className="text-destructive">{error}</p>}
    {tab==="Profile"&&<form className="space-y-4" onSubmit={e=>{e.preventDefault();void run(()=>api.put(url,d,config(school)),"Record saved.")}}>
      {fields.map(f=>{
        const value=d.values[f.id]??""
        const label=f.label+(f.required?" *":"")
        const change=(v:string|string[])=>set({...d,values:{...d.values,[f.id]:v}})
        if(f.format==="multiple")return <Choices key={f.id} title={label} items={names(f.choices)} value={Array.isArray(value)?value:[]} change={change}/>
        const list=f.format==="authorization"?["approved","denied"]:f.choices
        return <label className="block" key={f.id}>{label}
          {list.length?<select required={f.required} value={value} className={control} onChange={e=>change(e.target.value)}>
            <option value="">Unset</option>{list.map(x=><option key={x}>{x}</option>)}
          </select>:<Input required={f.required} type={f.format==="phone"?"tel":f.format} value={value} maxLength={500} onChange={e=>change(e.target.value)}/>}
        </label>
      })}
      {kind==="teacher"?<>
        <Choices title="Approved departments" value={d.departments} items={names(Object.keys(data.settings.departments))} change={departments=>set({...d,departments})}/>
        <Choices title="Approved subjects" items={data.subjects} value={d.subjects} change={subjects=>set({...d,subjects})}/>
      </>:!fields.length&&<p>Choose Configure fields to set up this record type.</p>}
      <Button disabled={kind!=="teacher"&&!fields.length}>Save record</Button>
    </form>}
    {tab==="Siblings"&&history&&<form className="space-y-3" onSubmit={e=>{
      e.preventDefault()
      const sibling=new FormData(e.currentTarget).get("sibling")
      void run(()=>api.put(learner+"/sibling",{school_id:school,sibling,confirmed:true},config(school)),"Sibling link confirmed.")
    }}>
      <p>Confirm only relationships verified by the school. No portal access is created.</p>
      {history.siblings.map(id=><div key={id} className="flex flex-wrap items-center gap-3">{data.people.student.find(p=>p.id===id)?.name}
        <Button variant="outline" type="button" onClick={()=>run(()=>api.put(learner+"/sibling",{school_id:school,sibling:id,confirmed:false},config(school)),"Link removed.")}>Unlink</Button>
      </div>)}
      <select className={control} required name="sibling" aria-label="Sibling"><option value="">Choose learner</option>
        {data.people.student.filter(p=>p.id!==person.id&&!history.siblings.includes(p.id)).map(p=><option key={p.id} value={p.id}>{p.name} · {p.detail}</option>)}</select>
      <Button>Confirm sibling</Button>
    </form>}
    {tab==="Journal"&&history&&<form className="space-y-3" onSubmit={e=>{
      e.preventDefault()
      const values=Object.fromEntries(new FormData(e.currentTarget))
      void run(()=>api.post(learner+"/journal",{...values,school_id:school},config(school)),"Private entry saved.")
    }}>
      <p>Only school and platform administrators can read these entries.</p>
      <label className="block">Date<Input required type="date" name="day"/></label>
      <label className="block">Private entry<textarea className={control} required maxLength={1500} name="entry"/></label>
      <Button>Save entry</Button>
      {history.notes.map(n=><article key={n.id} className={card}><strong>{n.day}</strong><p>{n.entry}</p></article>)}
    </form>}
  </fieldset>
}

export function SchoolRecords({school}:{school:string}){
  const [data,set]=useState<Directory>()
  const [kind,choose]=useState<Kind>("student")
  const [dialog,open]=useState<"office"|"fields"|Person>()
  const [search,find]=useState("")
  const [page,go]=useState(0)
  const [message,tell]=useState("")
  const [revision,reload]=useState(0)
  useEffect(()=>{
    const c=new AbortController()
    api.get<Directory>(root,{...config(school),signal:c.signal}).then(r=>{
      if(!c.signal.aborted&&r.data.settings.school_id===school)set(r.data)
    }).catch(e=>{if(!c.signal.aborted)tell(failure(e))})
    return ()=>c.abort()
  },[school,revision])
  if(!data)return <p>{message||"Loading school records…"}</p>
  function done(text:string){open(undefined);tell(text);reload(n=>n+1)}
  const people=data.people[kind].filter(p=>(p.name+" "+p.detail).toLowerCase().includes(search.toLowerCase().trim()))
  const fields=data.settings.fields.filter(f=>f.kind===kind&&!f.archived)
  async function download(){
    try{
      const result=await api.get<Blob>(root+"/export/"+kind,{...config(school),responseType:"blob"})
      const a=document.createElement("a")
      a.href=URL.createObjectURL(result.data);a.download=kind+"-contacts.csv";a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),30000)
    }catch(e){tell(failure(e))}
  }
  return <section className={card}>
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="text-lg font-semibold">School records</h2>
      <Button variant="outline" onClick={()=>open("office")}>Record settings</Button>
    </div>
    <div className="flex flex-wrap gap-2">{kinds.map(t=><Button key={t} variant={kind===t?"default":"outline"}
      onClick={()=>{choose(t);find("");go(0);tell("")}}>{titles[t]}</Button>)}</div>
    <p>{fields.length} active fields · {kind==="guardian"?"One record per verified learner link.":"Changes apply only to this school."}</p>
    {message&&<p role="status">{message}</p>}
    <div className="flex flex-wrap gap-2">
      <Input type="search" className="min-w-0 flex-auto sm:max-w-sm" placeholder="Search records" aria-label="Search records" value={search} onChange={e=>{find(e.target.value);go(0)}}/>
      <Button variant="outline" onClick={()=>open("fields")}>Configure fields</Button>
      {fields.some(f=>f.export)&&<Button variant="outline" onClick={download}>Export all {titles[kind].toLowerCase()} · CSV</Button>}
    </div>
    {!people.length&&<p>No matching records.</p>}
    <div className="divide-y">{people.slice(page*10,page*10+10).map(p=><button key={p.id} className="flex w-full items-center justify-between gap-2 py-3 text-left hover:bg-muted" onClick={()=>open(p)}>
      <span className="min-w-0"><strong>{p.name}</strong><span className="block text-muted-foreground">{p.detail}</span></span><span className="text-primary">Open</span>
    </button>)}</div>
    {people.length>10&&<div className="flex flex-wrap items-center justify-between gap-2">
      <Button disabled={!page} onClick={()=>go(page-1)}>Previous</Button>{page+1} / {Math.ceil(people.length/10)}
      <Button disabled={(page+1)*10>=people.length} onClick={()=>go(page+1)}>Next</Button>
    </div>}
    {dialog&&<FormDialog title={dialog==="office"?"Record settings":dialog==="fields"?titles[kind]+" · Configure fields":titles[kind]+" · Record"} onDismiss={()=>open(undefined)}>
      {typeof dialog==="string"?<Configure data={data} kind={dialog==="office"?"office":kind} done={done}/>:<Edit person={dialog} data={data} kind={kind} done={done}/>}
    </FormDialog>}
  </section>
}

export function SharedRecord({school,student}:{school:string,student:string}){
  const [rows,set]=useState<{label:string,value:string|string[]}[]>([])
  useEffect(()=>{
    const c=new AbortController()
    api.get(root+"/family/"+student,{...config(school),signal:c.signal}).then(r=>{
      if(!c.signal.aborted&&Array.isArray(r.data))set(r.data)
    }).catch(()=>{if(!c.signal.aborted)set([])})
    return ()=>c.abort()
  },[school,student])
  if(!rows.length)return null
  return <section className={card}>
    <h2 className="font-semibold">School profile</h2>
    <dl className="grid gap-3 sm:grid-cols-2">{rows.map((r,i)=><div key={i}>
      <dt className="text-muted-foreground">{r.label}</dt><dd>{Array.isArray(r.value)?r.value.join(", "):r.value}</dd>
    </div>)}</dl>
  </section>
}
