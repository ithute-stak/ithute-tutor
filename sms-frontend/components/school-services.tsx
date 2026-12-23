"use client"

import { FormDialog } from "@/components/ui/form-dialog"
import { TaskViews } from "@/components/task-views"
import { useEffect, useState } from "react"
import axios from "axios"
import { toast } from "sonner"
import api from "@/lib/axios-setup"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

export function failure(e: unknown) {
  const detail = axios.isAxiosError(e) && e.response?.data?.detail
  return typeof detail === "string" ? detail : "Check your entries and try again."
}

type Plan = {package:string; modules:string[]; expires:string|null; version:number}
type Invoice = {id:string;package:string;amount:string;currency:string;starts:string;ends:string;due:string;status:"open"|"paid"|"void"}
type Services = {plan:Plan; currency:string; invoices?:Invoice[]; packages:Record<string,string[]>; members:number; administrators:number
  receipt_bytes:number; tickets:{id:string; created_at:string; message:string; reply:string|null}[]}

export function ServicesPanel({id, platform=false}: {id:string; platform?:boolean}) {
  const url = platform ? "/api/platform/schools/"+id+"/services" : "/api/workspace/services"
  const [data,setData] = useState<Services>()
  const [plan,setPlan] = useState<Plan>()
  const [error,setError] = useState("")
  const [revision,reload] = useState(0)
  const [busy,setBusy] = useState(false)
  useEffect(()=>{
    const controller = new AbortController()
    api.get<Services>(url,{signal:controller.signal,headers:{"X-School-ID":id}}).then(({data})=>{
      if (!controller.signal.aborted) { setData(data); setPlan(data.plan); setError("") }
    }).catch(e=>{if (!controller.signal.aborted) setError(failure(e))})
    return ()=>controller.abort()
  },[id,url,revision])

  async function save(form:HTMLFormElement, path?:string) {
    if (busy) return
    const message = new FormData(form).get("message")
    setBusy(true)
    try {
      if (path==="/administrators") {
        if(!window.confirm("Grant full school administration access to this account?")) return
        await api.post(url+path,Object.fromEntries(new FormData(form)))
      } else if (path?.startsWith("/invoices")) {
        const values=Object.fromEntries(new FormData(form))
        if (path==="/invoices") {
          if(!window.confirm("Issue this subscription invoice to the selected school for "+data?.currency+" "+values.amount+"?")) return
          await api.post(url+path,{...values,version:data?.plan.version,currency:data?.currency})
        } else {
          if(!window.confirm(values.status==="paid"?"Confirm full payment was independently verified?":"Void this invoice permanently?")) return
          await api.post(url+path,values)
        }
      } else if (path) await api.post(url+path,{message},{headers:{"X-School-ID":id}})
      else await api.put(url,{...plan,reason:message})
      form.reset()
      toast.success("Saved")
      reload(n=>n+1)
    } catch(e) { toast.error(failure(e)) } finally { setBusy(false) }
  }
  if(error) return <p role="alert">{error} <Button variant="link" onClick={()=>reload(n=>n+1)}>Retry</Button></p>
  if(!data || !plan) return <p>Loading services…</p>
  function messageForm(path:string, title:string) {
    return <FormDialog title={title}><form onSubmit={e=>{e.preventDefault();void save(e.currentTarget,path)}} className="space-y-2">
      <textarea aria-label={title} name="message" required minLength={3} maxLength={1500} placeholder="Describe the issue without personal learner details" className="w-full rounded-lg border p-3"/>
      <Button disabled={busy}>{title}</Button>
    </form></FormDialog>
  }
  return <section className="space-y-4 rounded-xl border p-5">
    <h2 className="text-lg font-semibold">School services · {data.plan.package}</h2>
    <TaskViews label="Service tasks" tasks={[
      { label: "Subscription", icon: "list", content: <>
        <p className="text-sm">{data.members} active memberships · {data.administrators} school admins · {(data.receipt_bytes/1024).toFixed(1)} KB in receipts</p>
        <p className="text-sm capitalize">{data.plan.modules.join(" · ") || "Core only"} · {data.plan.expires ? "Through "+data.plan.expires : "No expiry"}</p>
        {platform && <FormDialog title="Edit subscription"><form className="space-y-4" onSubmit={e=>{e.preventDefault();void save(e.currentTarget)}}>
          <div className="flex flex-wrap gap-4">
            <label>Package <select className="block rounded-lg border bg-background p-2" value={plan.package}
              onChange={e=>setPlan({...plan,package:e.target.value,modules:data.packages[e.target.value] ?? plan.modules})}>
              {["Core","Complete","Custom"].map(p=><option key={p}>{p}</option>)}</select></label>
            <label>Optional modules through<Input type="date" value={plan.expires ?? ""} onChange={e=>setPlan({...plan,expires:e.target.value||null})}/></label>
          </div>
          <div className="flex flex-wrap gap-4">{data.packages.Complete.map(m=><label className="capitalize" key={m}>
            <input type="checkbox" checked={plan.modules.includes(m)} onChange={e=>setPlan({...plan,package:"Custom",
              modules:e.target.checked?[...plan.modules,m]:plan.modules.filter(v=>v!==m)})}/> {m}</label>)}</div>
          <Input name="message" aria-label="Subscription reason" placeholder="Reason for package change" required minLength={3} maxLength={400}/>
          <Button disabled={busy}>Save subscription</Button>
        </form></FormDialog>}
      </> },
      { label: "Administrator", icon: "people", available: Boolean(platform), content: <>
        {platform && <div className="space-y-3 border-t pt-4">
          <h3 className="font-medium">Appoint a school administrator</h3>
          <p className="text-sm">Use a linked Tutor account. For existing members, open the school and select User management.</p>
          <FormDialog title="Add administrator"><form className="space-y-3" onSubmit={e=>{e.preventDefault();void save(e.currentTarget,"/administrators")}}>
            <label>Central account ID<Input name="auth_user_id" required/></label>
            <label>Account email<Input name="email" type="email" required/></label>
            <label>Reason<Input name="reason" minLength={3} maxLength={400} required/></label>
            <Button disabled={busy}>Appoint administrator</Button>
          </form></FormDialog>
        </div>}
      </> },
      { label: "Invoices", icon: "document", content: <>
        <div className="space-y-3 border-t pt-4">
          <h3 className="font-medium">Subscription invoices</h3>
          {platform && (data.plan.version===0 ? <p>Save a package before issuing invoices.</p> :
            <FormDialog title="Issue invoice"><form className="grid gap-3 sm:grid-cols-2" onSubmit={e=>{e.preventDefault();void save(e.currentTarget,"/invoices")}}>
              <p className="text-sm sm:col-span-2">Billing the saved {data.plan.package} package. This records an invoice without initiating a charge.</p>
              <label>Service start<Input required name="starts" type="date"/></label>
              <label>Service end<Input required name="ends" type="date"/></label>
              <label>Due date<Input required name="due" type="date"/></label>
              <label>Amount ({data.currency})<Input required name="amount" type="number" min="0.01" step="0.01"/></label>
              <Button disabled={busy}>Issue invoice</Button>
            </form></FormDialog>)}
          {!data.invoices?.length && <p>No subscription invoices yet.</p>}
          {data.invoices?.map(i=><article key={i.id} className="space-y-2 rounded-lg border p-3 text-sm">
            <strong>{i.package} · {i.currency} {i.amount} · {i.status}</strong>
            <p>{i.starts} – {i.ends} · Due {i.due}</p>
            <p className="break-all text-xs text-muted-foreground">{i.id}</p>
            {platform && i.status==="open" && <FormDialog title="Update invoice"><form className="grid gap-2" onSubmit={e=>{
              e.preventDefault();void save(e.currentTarget,"/invoices/"+i.id)
            }}>
              <select required name="status" aria-label="Invoice action" className="rounded border bg-background p-2">
                <option value="">Choose action</option><option value="paid">Record verified full payment</option><option value="void">Void invoice</option>
              </select>
              <Input required name="reference" minLength={3} maxLength={160} aria-label="Payment reference or void reason" placeholder="Payment reference or void reason"/>
              <Button variant="outline" disabled={busy}>Confirm invoice action</Button>
            </form></FormDialog>}
          </article>)}
        </div>
      </> },
      { label: "Support", icon: "review", content: <>
        <h3 className="border-t pt-4 font-medium">Support requests</h3>
        {!platform && messageForm("/tickets","Request support")}
        {!data.tickets.length && <p className="text-sm text-muted-foreground">No requests yet.</p>}
        {data.tickets.map(t=><article key={t.id} className="space-y-2 break-words rounded-lg bg-muted p-3">
          <p className="text-xs">{new Date(t.created_at).toLocaleString()} · {t.reply?"Answered":"Open"}</p>
          <p>{t.message}</p>{t.reply ? <p className="border-l-2 border-teal-600 pl-3">{t.reply}</p> : platform && messageForm("/tickets/"+t.id,"Reply and close")}
        </article>)}
      </> },
    ]}/>
  </section>
}
