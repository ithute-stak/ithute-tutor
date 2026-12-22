"use client"

import {useEffect,useState} from "react"
import {GraduationCap} from "lucide-react"
import {AdmissionForm,root,type Intake} from "@/components/admission-form"
import api from "@/lib/axios-setup"
import {failure} from "@/components/school-services"

export default function Apply(){
  const [school,setSchool]=useState("")
  const [options,setOptions]=useState<Intake>()
  const [error,setError]=useState("")
  useEffect(()=>{
    const id=new URLSearchParams(location.search).get("school")
    const c=new AbortController()
    if(id&&/^[a-f0-9-]{36}$/i.test(id))api.get<Intake>(root+"/public/"+id,{signal:c.signal})
      .then(({data})=>{if(!c.signal.aborted){setSchool(id);setOptions(data)}})
      .catch(e=>{if(!c.signal.aborted)setError(failure(e))})
    else Promise.resolve().then(()=>setError("Ask the school for its application link."))
    return ()=>c.abort()
  },[])
  return <main className="min-h-screen bg-muted/40 p-4 sm:py-10">
    <div className="mx-auto max-w-2xl space-y-5">
      <header className="space-y-3 rounded-2xl bg-gradient-to-br from-[#10263e] to-[#126c75] p-6 text-white">
        <p className="flex items-center gap-2 text-sm text-teal-100"><GraduationCap/> Ithute Tutor · Student admissions</p>
        <h1 className="break-words text-2xl font-bold">{options?.school??"School application"}</h1>
        {options&&<p>Apply for a place and save your reference after submitting.</p>}
      </header>
      {options?<AdmissionForm school={school} options={options}/>:<p role="status">{error||"Checking admissions…"}</p>}
    </div>
  </main>
}
