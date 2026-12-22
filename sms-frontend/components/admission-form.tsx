"use client"

import {useState, type FormEvent} from "react"
import {Button} from "@/components/ui/button"
import {Input} from "@/components/ui/input"
import {failure} from "@/components/school-services"
import api from "@/lib/axios-setup"

type Year={id:string,name:string,start:string,end:string}
export type Intake={year:Year|null,years:Year[],academic_year_id:string|null,school:string,enabled:boolean,revision:number,grades:{id:string,name:string}[],checklist:string[]}
export const control="block w-full min-w-0 rounded-lg border bg-background p-2 text-sm"
export const panel="min-w-0 space-y-4 rounded-2xl border bg-card p-5 text-sm shadow-sm"
export const root="/api/admissions"
export function AdmissionForm({options,school,received}:{options:Intake,school:string,received?:(ref:string)=>void}){
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState("")
  const [reference,setReference]=useState("")
  async function send(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const data=new FormData(e.currentTarget)
    const docs=data.getAll("documents") as File[]
    if(docs.some(f=>!f.size||f.size>2*1024*1024)){setError("Choose a file up to 2 MB for each requirement.");return}
    data.delete("documents")
    const body=new FormData()
    body.append("details",JSON.stringify({...Object.fromEntries(data),academic_year_id:options.year?.id,consent:data.has("consent"),revision:options.revision}))
    docs.forEach(f=>body.append("documents",f))
    setBusy(true);setError("")
    try{
      const {data:result}=await api.post(root+(received?"/assisted/":"/public/")+school,body,
        {headers:received?{"X-School-ID":school}:{},timeout:60000})
      setReference(result.reference)
      received?.(result.reference)
    }catch(err){setError(failure(err))}
    finally{setBusy(false)}
  }
  if(reference)return <section className={panel} role="status"><h2 className="text-xl font-bold">Application received</h2>
    <p>Keep this reference for enquiries with {options.school}.</p>
    <p className="break-all rounded-xl bg-muted p-4 font-mono">{reference}</p>
    <p>The school will review the documents before deciding on a place.</p></section>
  if(!options.year)return <p role="status">The school needs to select an academic year before taking applications.</p>
  return <form onSubmit={send} className="space-y-4">
    <div className={panel}><h2 className="font-semibold">Academic year · {options.year.name}</h2>
      <p>{options.year.start} – {options.year.end}</p></div>
    <fieldset className={panel} disabled={busy}>
      <h2 className="text-lg font-semibold">1. Learner details</h2>
      <div className="grid gap-4 sm:grid-cols-2">
        <label>First name<Input name="applicant_first_name" required maxLength={100}/></label>
        <label>Last name<Input name="applicant_last_name" required maxLength={100}/></label>
        <label>Date of birth<Input type="date" name="date_of_birth" required/></label>
        <label>Gender<select required name="gender" className={control} defaultValue=""><option value="">Select</option>
          <option value="female">Female</option><option value="male">Male</option><option value="other">Other</option></select></label>
        <label>Nationality<Input name="nationality" required maxLength={100}/></label>
        <label>Grade<select name="desired_grade_id" className={control} required defaultValue="">
          <option value="">Select grade</option>{options.grades.map(g=><option key={g.id} value={g.id}>{g.name}</option>)}</select></label>
      </div>
    </fieldset>
    <fieldset className={panel} disabled={busy}>
      <h2 className="text-lg font-semibold">2. Parent or guardian</h2>
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="sm:col-span-2">Full name<Input required name="guardian_name" maxLength={200}/></label>
        <label>Email address<Input type="email" required name="guardian_email" maxLength={254}/></label>
        <label>Phone number<Input type="tel" required name="guardian_phone" pattern="[+]?[0-9]{8,15}" placeholder="+266…"/></label>
      </div>
    </fieldset>
    <fieldset className={panel} disabled={busy}>
      <h2 className="text-lg font-semibold">3. Supporting documents</h2>
      <p className="text-muted-foreground">PDF, JPEG or PNG, up to 2 MB each. Upload only the requested records.</p>
      {options.checklist.map(item=><label className="block break-words" key={item}>{item}
        <Input type="file" required name="documents" accept=".pdf,.png,.jpg,.jpeg" className="mt-1 h-auto py-2"/></label>)}
      <label className="flex items-start gap-2"><input required type="checkbox" name="consent" className="mt-1"/>
        I confirm that the guardian authorises this application and the use of these records by {options.school} for admission and enrolment.</label>
    </fieldset>
    {error&&<p role="alert" className="text-destructive">{error}</p>}
    <Button className="w-full" disabled={busy}>{busy?"Submitting…":"Submit application"}</Button>
  </form>
}
