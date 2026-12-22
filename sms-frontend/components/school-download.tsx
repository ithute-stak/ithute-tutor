"use client"

import { useState } from "react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { useSchoolWorkspace } from "@/provider/school_workspace_provider"
import api from "@/lib/axios-setup"

export function SchoolDownload({url,label,filename}:{url:string;label:string;filename:string}) {
  const {workspace} = useSchoolWorkspace()
  const [busy,setBusy] = useState(false)
  async function download(){
    if (!workspace) return
    setBusy(true)
    try {
      const {data} = await api.get<Blob>("/api"+url,{responseType:"blob",headers:{"X-School-ID":workspace.school.id}})
      if (data.type!=="application/pdf") throw Error()
      const a = document.createElement("a")
      a.href=URL.createObjectURL(data)
      a.download=filename+".pdf"
      a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),30000)
    } catch {toast.error("This document is unavailable. Check your access and try again.")}
    finally {setBusy(false)}
  }
  return <Button type="button" variant="outline" size="sm" disabled={busy} onClick={download}>{label}</Button>
}
