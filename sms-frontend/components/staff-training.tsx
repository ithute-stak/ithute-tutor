"use client"

import {useEffect,useState} from "react"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import api from "@/lib/axios-setup"
import {config} from "./portal-controls"

type Lesson={topic?:string,lesson?:string,target?:string}

export function StaffTraining(){
  const {workspace}=useSchoolWorkspace()
  if(!workspace||["student","parent","guardian","prefect"].includes(workspace.role))return null
  return <Assignment key={workspace.school.id+workspace.role} school={workspace.school.id}/>
}

function Assignment({school}:{school:string}){
  const [data,set]=useState<Lesson>()
  useEffect(()=>{
    const controller=new AbortController()
    api.get<Lesson>("/api/workspace/rollout/lesson",{...config(school),signal:controller.signal})
      .then(r=>{if(!controller.signal.aborted)set(r.data)})
      .catch(()=>{if(!controller.signal.aborted)set(undefined)})
    return ()=>controller.abort()
  },[school])
  if(!data?.topic)return null
  return <details className="mx-4 mt-3 min-w-0 rounded-xl border bg-secondary p-4 text-sm wrap-anywhere">
    <summary className="cursor-pointer font-semibold">Staff training · {data.topic}</summary>
    <p className="my-3 whitespace-pre-wrap">{data.lesson}</p>
    <p>Ask your school administrator to verify completion. {data.target&&"Launch target · "+data.target}</p>
  </details>
}
