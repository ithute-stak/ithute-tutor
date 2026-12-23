"use client"

import {useEffect,useState} from "react"
import {Button} from "./ui/button"
import {failure} from "./school-services"
import api from "@/lib/axios-setup"

export const field="block w-full min-w-0 rounded-lg border bg-background p-2.5 text-sm"
export const panel="min-w-0 space-y-4 rounded-2xl border bg-card p-5 shadow-xs"
export const muted="text-sm text-muted-foreground"
export const config=(id:string)=>({headers:{"X-School-ID":id}})
export function useList<T>(id:string,path:string){
  const [rows,setRows]=useState<T[]>()
  const [error,fail]=useState("")
  const [revision,set]=useState(0)
  useEffect(()=>{
    const controller=new AbortController()
    api.get<T[]>(path,{...config(id),signal:controller.signal}).then(({data})=>{
      if(!controller.signal.aborted){setRows(data);fail("")}
    }).catch(e=>{if(!controller.signal.aborted){setRows(undefined);fail(failure(e))}})
    return ()=>controller.abort()
  },[id,path,revision])
  return {rows,error,reload:()=>set(v=>v+1)}
}

export function Load({error,reload}:{error:string,reload:()=>void}){
  return error?<p role="alert">{error} <Button variant="outline" onClick={reload}>Retry</Button></p>:<p role="status">Loading…</p>
}
