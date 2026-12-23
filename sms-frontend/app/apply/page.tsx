"use client"

import {useEffect,useState} from "react"
import {ApplicationTracker} from "@/components/application-tracker"
import Image from "next/image"
import {CalendarDays} from "lucide-react"
import {ApplicantPortal} from "@/components/applicant-portal"
import {root,type Intake} from "@/components/admission-form"
import api from "@/lib/axios-setup"
import {failure} from "@/components/school-services"

export default function Apply(){
  const [track,setTrack]=useState(false)
  const [school,setSchool]=useState("")
  const [options,setOptions]=useState<Intake>()
  const [error,setError]=useState("")
  useEffect(()=>{
    const id=new URLSearchParams(location.search).get("school")
    const c=new AbortController()
    if(id&&/^[a-f0-9-]{36}$/i.test(id)){
      Promise.resolve().then(()=>{
        if(!c.signal.aborted){
          setSchool(id)
          setTrack(new URLSearchParams(location.search).get("track")==="1")
        }
      })
      api.get<Intake>(root+"/public/"+id,{signal:c.signal})
      .then(({data})=>{if(!c.signal.aborted){setSchool(id);setOptions(data)}})
      .catch(e=>{if(!c.signal.aborted)setError(failure(e))})
    }else Promise.resolve().then(()=>setError("Ask the school for its application link."))
    return ()=>c.abort()
  },[])
  return <main className="min-h-screen bg-background">
    <header className="border-b bg-card">
      <div className="mx-auto flex min-h-18 max-w-6xl items-center justify-between gap-3 px-4 sm:px-8">
        <div className="flex items-center gap-2 text-lg font-bold tracking-tight">
          <Image src="/logo.png" width={42} height={42} alt="" unoptimized priority/>
          Ithute Tutor
          <span className="ml-3 hidden border-l pl-5 text-sm font-medium tracking-normal text-muted-foreground sm:block">Student admissions</span>
        </div>
        <div className="flex items-center gap-3">
        {options?.year&&!options.registers?.length&&<p className="hidden sm:flex items-center gap-2 rounded-full bg-secondary px-3 py-2 text-sm font-semibold text-secondary-foreground">
          <CalendarDays size={16}/><span className="hidden sm:inline">Academic year</span>{options.year.name}
        </p>}
        {school&&<ApplicationTracker school={school} open={track}/>}
        </div>
      </div>
    </header>
    <div className="mx-auto max-w-6xl px-3 py-4 sm:px-8 sm:py-10 lg:py-[7vh]">
      {school?<ApplicantPortal school={school} options={options} error={error} initial={new URLSearchParams(location.search).get("register")||undefined}/>:<p role="status">{error||"Checking admissions…"}</p>}
    </div>
  </main>
}
