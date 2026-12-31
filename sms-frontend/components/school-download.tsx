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
  const guarded = Boolean(publication) || url.startsWith("/portal/family/") || url.startsWith("/academic/report-cards/")
  async function download(source: HTMLButtonElement){
    if (!workspace || busy) return
    if (guarded && (!actor || !(await verifySchoolSession(source)) || !source.isConnected || document.hidden)) return
    setBusy(true)
    try {
      const headers = {"X-School-ID":workspace.school.id,...(guarded?{"X-Tutor-Expected-Actor":actor}:{})}
      const {data,headers:reply} = await api.get<Blob>("/api"+url,{responseType:"blob",headers,
        ...(guarded?{skipAuthRefresh:true,timeout:15000}:{}),...(publication?{params:{publication}}:{})})
      if (data.type!=="application/pdf" || (guarded && reply["x-tutor-user-id"]!==actor)) throw Error()
      // A PDF can finish after a sibling switch, permission change or logout.
      // Verify the cookie again before creating any browser-visible object URL.
      if (guarded && (!source.isConnected || document.hidden || !(await verifySchoolSession(source))
          || !source.isConnected || document.hidden)) return
      const a = document.createElement("a")
      a.href=URL.createObjectURL(data)
      a.download=filename+".pdf"
      a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),30000)
    } catch {
      if (source.isConnected && !document.hidden) toast.error("This document is unavailable. Check your access and try again.")
    }
    finally {setBusy(false)}
  }
  // A disabled native button drops keyboard focus during the session check.
  // For guarded requests keep the initiating control focusable. The busy
  // check above rejects repeated activation until the request settles.
  return <Button type="button" variant="outline" size="sm" disabled={busy&&!guarded}
    className={guarded?"transition-colors aria-disabled:opacity-50":undefined}
    aria-disabled={guarded&&busy?true:undefined} aria-busy={guarded&&busy?true:undefined}
    onClick={e=>download(e.currentTarget)}>{label}</Button>
}
