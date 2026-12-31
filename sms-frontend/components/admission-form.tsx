"use client"

import type {DraftAccess} from "./applicant-portal"
import {useEffect,useRef, useState, type FormEvent} from "react"
import {ArrowLeft, ArrowRight, Check, CircleCheck, FileCheck2, UploadCloud, Pencil, GraduationCap} from "lucide-react"
import {ApplicationTracker} from "./application-tracker"
import styles from "./admission-form.module.css"
import {failure} from "@/components/school-services"
import api from "@/lib/axios-setup"

type Year={id:string,name:string,start:string,end:string}
export type Question={eligibility?:Record<string,"review"|"block">,label:string,help:string,kind:"text"|"date"|"choice",choices:string[],required:boolean}
export type Register={
  id:string|null,revision:number,school_id:string,name:string,description:string,enabled:boolean,
  grade_ids:string[],academic_year_id:string,opens:string|null,closes:string|null,
  capacity:number|null,min_age:number|null,max_age:number|null,checklist:string[],questions:Question[]
}
export type SavedRegister=Register & {id:string,year:Year|null,active:boolean,received:number}
export type Intake={registers?:SavedRegister[],year:Year|null,years:Year[],academic_year_id:string|null,school:string,enabled:boolean,revision:number,grades:{id:string,name:string}[],checklist:string[]}
export const control="block w-full min-w-0 rounded-lg border bg-background p-2 text-sm"
export const panel="min-w-0 space-y-4 rounded-2xl border bg-card p-5 text-sm shadow-sm"
export const root="/api/admissions"

const steps = ["Learner details", "Parent or guardian", "Supporting documents", "Review & submit"]
const hints = [
  "Enter the learner’s details as they appear on their proof of birth.",
  "Use the contact details of the person responsible for the learner.",
  "Upload one PDF, JPEG or PNG for each item. Maximum 2 MB per file.",
  "Check the details and documents before you submit.",
]
type Field = HTMLInputElement | HTMLSelectElement

function gradeName(name:string){
  return name.replace(/^Grade-(R|\d+)$/i,"Grade $1")
}

function fileProblem(file?:File){
  if(!file?.size) return "Choose a non-empty file."
  if(file.size>2*1024*1024) return "Choose a file no larger than 2 MB."
  if(!/\.(pdf|png|jpe?g)$/i.test(file.name)) return "Choose a PDF, JPEG or PNG."
  return ""
}

export type StaffWrite=<T>(source:HTMLElement,action:"intake"|"registers"|"assisted",payload:unknown)=>Promise<T|undefined>
type FormProps={write?:StaffWrite,access?:DraftAccess,options:Intake,school:string,received?:(ref:string)=>void,initial?:string}
export function AdmissionForm({options,school,received,initial,access,write}:FormProps){
  const registers=options.registers?.filter(r=>r.active)??[]
  const standard=Boolean(options.year&&(received||options.enabled))
  const [id,choose]=useState(initial||(!standard&&registers.length===1?registers[0].id:""))
  const selected=registers.find(r=>r.id===id)
  if(id&&!selected)return <p role="alert">This register is closed or unavailable. Please contact the school.</p>
  const current=selected?{...options,...selected,grades:options.grades.filter(g=>selected.grade_ids.includes(g.id))}:options
  return <div className="min-w-0 space-y-4">
    {!access?.draft&&!initial&&registers.length>0&&(standard||registers.length>1)&&
      <label className="block font-medium">Admission register
        <select className={control} value={id} onChange={e=>choose(e.target.value)}>
          <option value="" disabled={!standard}>{standard?"General intake · "+options.year?.name:"Choose a register"}</option>
          {registers.map(r=><option key={r.id} value={r.id}>{r.name} · {r.year?.name}</option>)}
        </select>
        <small>Changing the register starts a new form.</small>
      </label>}
    {selected&&<section className={panel+" [overflow-wrap:anywhere]"}>
      <h2 className="text-lg font-semibold">{selected.name} · {selected.year?.name}</h2>
      {selected.description&&<p>{selected.description}</p>}
      {selected.closes&&<p>Applications close {selected.closes}</p>}
      {(selected.min_age!=null||selected.max_age!=null)&&<p>Age on {selected.year?.start} · {selected.min_age!=null&&"Minimum "+selected.min_age} {selected.max_age!=null&&"Maximum "+selected.max_age}</p>}
    </section>}
    {(selected||standard||!registers.length)&&<Steps key={id} write={write} access={access} options={current} school={school} received={received} register={selected}/>}
  </div>
}

export function Questions({questions}:{questions:Question[]}){
  return <div className={styles.grid}>{questions.map((q,i)=><label className="[overflow-wrap:anywhere]" key={i}>
    {q.label}{!q.required&&" (optional)"}
    {q.help&&<small>{q.help}</small>}
    {q.kind==="choice"?<select required={q.required} name={"extra"+i} defaultValue="">
      <option value="">Select an option</option>
      {q.choices.map((v,j)=><option key={j} value={v}>{v}</option>)}
    </select>:<input type={q.kind} maxLength={500} name={"extra"+i} required={q.required}/>}
  </label>)}</div>
}

function Steps({options,school,received,register,access,write}:FormProps & {register?:SavedRegister}){
  const questions=register?.questions??[]
  const [step,setStep]=useState(0)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState("")
  const [reference,setReference]=useState("")
  const [files,setFiles]=useState<(File|undefined)[]>([])
  const [review,setReview]=useState<Record<string,string>>({})
  const heading=useRef<HTMLHeadingElement>(null)
  const form=useRef<HTMLFormElement>(null)
  const [saved,remember]=useState<{id:string,revision:number}|undefined>(access?.draft)
  const [notice,tell]=useState("")
  useEffect(()=>{
    if(!access?.draft||!form.current)return
    for(const [name,value] of Object.entries(access.draft.data.fields)){
      const field=form.current.elements.namedItem(name)
      if(field instanceof HTMLInputElement||field instanceof HTMLSelectElement)field.value=value
    }
  },[access?.draft])
  async function saveDraft(){
    if(!form.current||!access)return
    const data=new FormData(form.current)
    for(const k of ["guardian_email","documents","consent"])data.delete(k)
    setBusy(true);setError("");tell("")
    try{
      const result=await api.put(root+"/applicant/"+school+"/draft",{
        id:saved?.id,revision:saved?.revision??0,register_id:register?.id,intake_revision:options.revision,
        fields:Object.fromEntries(data)
      },{headers:{"X-Applicant-Session":access.token},skipAuthRefresh:true})
      remember(result.data)
      tell("Draft saved. Resume from the applicant portal within "+access.days+" days. Select your files again when you return.")
    }catch(e){setError(failure(e))}finally{setBusy(false)}
  }
  const grades=[...options.grades].sort((a,b)=>{
    const rank=(name:string)=>/^Grade[- ]R$/i.test(name)?0:1
    return rank(a.name)-rank(b.name)||a.name.localeCompare(b.name,"en",{numeric:true})
  })
  function go(index:number){
    setStep(index)
    setError("")
    const consent=form.current?.querySelector<HTMLInputElement>('[name="consent"]')
    if(consent)consent.checked=false
    requestAnimationFrame(()=>{
      heading.current?.focus({preventScroll:true})
      form.current?.scrollIntoView({block:"nearest"})
    })
  }
  async function send(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    if(busy)return
    const current=e.currentTarget
    const fields=current.querySelectorAll<Field>(":scope > fieldset:not([hidden]) :is(input, select)")
    for(const field of fields){
      if(field instanceof HTMLInputElement){
        if(field.type==="file")field.setCustomValidity(fileProblem(field.files?.[0]))
        else if(field.type==="text"){
          field.value=field.value.trim()
          field.setCustomValidity((field.required||field.value!=="")&&field.value.length<Math.max(1,field.minLength)?"Enter a valid "+(field.name==="guardian_name"?"full name.":"value."):"")
        }
      }
      if(!field.reportValidity())return
    }
    const data=new FormData(current)
    const docs=data.getAll("documents") as File[]
    data.delete("documents")
    if(step<3){
      if(step===2)setReview(Object.fromEntries(data) as Record<string,string>)
      go(step+1)
      return
    }
    const body=new FormData()
    const answers=questions.map((_,i)=>String(data.get("extra"+i)??""))
    questions.forEach((_,i)=>data.delete("extra"+i))
    body.append("details",JSON.stringify({...Object.fromEntries(data),register_id:register?.id,draft_id:saved?.id,draft_revision:saved?.revision,answers,academic_year_id:options.year?.id,consent:data.has("consent"),revision:options.revision}))
    docs.forEach(f=>body.append("documents",f))
    setBusy(true)
    setError("")
    try{
      if(received){
        if(!write)throw new Error("Reload admissions to check your account.")
        const result=await write<{reference:string}>(current,"assisted",body)
        if(result)received(result.reference)
        return
      }
      const {data:result}=await api.post(root+"/public/"+school,body,
        {headers:access?{"X-Applicant-Session":access.token}:{},timeout:60000})
      setReference(result.reference)
    }catch(err){setError(failure(err))}
    finally{setBusy(false)}
  }
  if(reference)return <section className="mx-auto max-w-xl space-y-4 rounded-2xl border bg-card p-8 text-center shadow-sm" role="status">
    <CircleCheck className="mx-auto text-primary" size={46}/>
    <h2 className="text-2xl font-bold">Application received</h2>
    <p>Keep this reference for enquiries with {options.school}.</p>
    <p className="break-all rounded-xl bg-muted p-4 font-mono">{reference}</p>
    <p>We’ll email the guardian when the application status changes.</p>
    <ApplicationTracker school={school} reference={reference}/>
  </section>
  if(!options.year)return <p role="status">The school needs to select an academic year before taking applications.</p>
  const summary=[
    [["Learner",review.applicant_first_name+" "+review.applicant_last_name],["Date of birth",review.date_of_birth],["Gender",review.gender],["Nationality",review.nationality],["Grade",gradeName(grades.find(g=>g.id===review.desired_grade_id)?.name??"")]],
    [["Full name",review.guardian_name],["Email address",review.guardian_email],["Phone number",review.guardian_phone],...questions.map((q,i)=>[q.label,review["extra"+i]||"—"])],
    options.checklist.map((label,i)=>[label,files[i]?.name])
  ]
  return <div className={styles.shell}>
    <aside className={styles.side}>
      <p className={styles.eyebrow}><GraduationCap size={20}/> Student application</p>
      <h1>{options.school}</h1>
      <p className={styles.year}>{options.year.name} admissions</p>
      <ol aria-label="Application progress">
        {steps.map((label,i)=><li key={label} aria-current={step===i?"step":undefined} data-done={i<step}>
          <span>{i<step?<Check size={18}/>:i+1}</span>
          <strong>{label}</strong>
        </li>)}
      </ol>
    </aside>
    <form ref={form} noValidate onSubmit={send} className={styles.form} aria-busy={busy}>
      <div className={styles.intro}>
        <p className={styles.eyebrow}>Step {step+1} of 4</p>
        <h2 ref={heading} tabIndex={-1}>{steps[step]}</h2>
        <p>{hints[step]}</p>
      </div>
      <fieldset hidden={step!==0} disabled={busy} aria-label={steps[0]}>
        <div className={styles.grid}>
          <label>First name<input name="applicant_first_name" placeholder="Enter first name" required maxLength={100}/></label>
          <label>Last name<input name="applicant_last_name" placeholder="Enter last name" required maxLength={100}/></label>
          <label>Date of birth<input type="date" name="date_of_birth" required max={new Date().toLocaleDateString("sv-SE")}/></label>
          <label>Gender<select required name="gender" defaultValue=""><option value="">Select gender</option>
            <option value="female">Female</option><option value="male">Male</option><option value="other">Other</option></select></label>
          <label>Nationality<input name="nationality" placeholder="Enter nationality" required maxLength={100}/></label>
          <label>Grade<select name="desired_grade_id" required defaultValue="">
            <option value="">Select grade</option>{grades.map(g=><option key={g.id} value={g.id}>{gradeName(g.name)}</option>)}</select></label>
        </div>
      </fieldset>
      <fieldset hidden={step!==1} disabled={busy} aria-label={steps[1]}>
        <div className={styles.grid}>
          <label className={styles.full}>Full name<input required name="guardian_name" autoComplete="name" minLength={2} maxLength={200} placeholder="First and last name"/></label>
          <label>Email address<input type="email" required name="guardian_email" key={access?.email} defaultValue={access?.email} readOnly={!!access} autoComplete="email" maxLength={254} placeholder="name@example.com"/></label>
          <label>Phone number<input type="tel" required name="guardian_phone" autoComplete="tel" pattern="[+]?[0-9]{8,15}" title="Enter 8 to 15 digits, optionally starting with +" placeholder="+266…"/></label>
        </div>
        {questions.length>0&&<><h3 className="my-4 font-semibold">School questions</h3><Questions questions={questions}/></>}
      </fieldset>
      <fieldset hidden={step!==2} disabled={busy} aria-label={steps[2]}>
        {options.checklist.map((item,i)=>{
          const file=files[i]
          const problem=file&&fileProblem(file)
          return <label className={styles.file} key={item}>
            {file&&!problem?<FileCheck2/>:<UploadCloud/>}
            <span>{item}<small>{problem||file?.name||"No file selected"}</small></span>
            <b>{file?"Replace":"Choose file"}</b>
            <input type="file" required name="documents" aria-label={item} accept=".pdf,.png,.jpg,.jpeg" onChange={e=>{
              const next=[...files]
              next[i]=e.target.files?.[0]
              setFiles(next)
              e.target.setCustomValidity(fileProblem(next[i]))
            }}/>
          </label>
        })}
      </fieldset>
      <fieldset hidden={step!==3} disabled={busy} aria-label={steps[3]}>
        {step===3&&summary.map((items,i)=><section key={i} className={styles.summary}>
          <h3>{steps[i]}<button type="button" aria-label={"Edit "+steps[i]} onClick={()=>go(i)}><Pencil size={14}/> Edit</button></h3>
          <dl>{items.map(([label,value],index)=><div key={index}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
        </section>)}
        <label className={styles.consent}><input required type="checkbox" name="consent"/>
          I confirm that the guardian authorises this application and the use of these records by {options.school} for admission and enrolment. Status updates will go to the guardian email above.</label>
      </fieldset>
      {error&&<p role="alert" className="mt-4 text-destructive">{error}</p>}
      <footer className={styles.footer}>
        {step>0&&<button type="button" disabled={busy} onClick={()=>go(step-1)}><ArrowLeft size={17}/> Back</button>}
        <button type="submit" disabled={busy}>{busy?"Submitting…":step===3?"Submit application":step===2?"Review application":"Continue"}<ArrowRight size={18}/></button>
      </footer>
      {access&&<div className="mt-4 space-y-2 text-sm">
        <button type="button" disabled={busy} className="min-h-11 rounded-lg border px-4 font-semibold" onClick={saveDraft}>Save draft</button>
        <p role="status">{notice||"Save details for "+access.days+" days. Documents and consent are excluded."}</p>
      </div>}
    </form>
  </div>
}
