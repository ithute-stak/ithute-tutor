"use client"

import { useState } from "react"
import { useAppSelector } from "@/store/hooks"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { useSchoolWorkspace } from "@/provider/school_workspace_provider"
import api from "@/lib/axios-setup"

export function SchoolDownload({url,label,filename,publication}:{url:string;label:string;filename:string;publication?:string}) {
  const {workspace,verifySchoolSession} = useSchoolWorkspace()
  const actor = useAppSelector(state=>state.auth.user?.id)
  const [busy,setBusy] = useState(false)
  async function download(source: HTMLButtonElement){
    if (!workspace || busy) return
    if (publication && (!actor || !(await verifySchoolSession(source)) || !source.isConnected || document.hidden)) return
    setBusy(true)
    try {
      const headers = {"X-School-ID":workspace.school.id,...(publication?{"X-Tutor-Expected-Actor":actor}:{})}
      const {data,headers:reply} = await api.get<Blob>("/api"+url,{responseType:"blob",headers,
        ...(publication?{params:{publication},skipAuthRefresh:true}:{})})
      if (data.type!=="application/pdf" || (publication && reply["x-tutor-user-id"]!==actor)) throw Error()
      if (publication && (!source.isConnected || document.hidden)) return
      const a = document.createElement("a")
      a.href=URL.createObjectURL(data)
      a.download=filename+".pdf"
      a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),30000)
    } catch {toast.error("This document is unavailable. Check your access and try again.")}
    finally {setBusy(false)}
  }
  return <Button type="button" variant="outline" size="sm" disabled={busy} onClick={e=>download(e.currentTarget)}>{label}</Button>
}
