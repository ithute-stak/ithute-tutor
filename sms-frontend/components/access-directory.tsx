"use client"

import { TaskViews } from "@/components/task-views"
import { useEffect, useState } from "react"
import Link from "next/link"
import axios from "axios"
import { ArrowRight, Building2, Search, ShieldCheck, Users } from "lucide-react"
import { toast } from "sonner"
import { logout } from "@/api/auth/actions"
import { activateSchoolWorkspace } from "@/api/schools/workspace"
import api from "@/lib/axios-setup"
import { Button } from "@/components/ui/button"
import { PlatformReview, registrationLabel, type Review } from "@/components/registration-review"
import { ServicesPanel } from "@/components/school-services"
import { Input } from "@/components/ui/input"

type Entry = {
  id: string; user_id?: string; name: string; active: boolean; self?: boolean; role?: string
  category?: string; code?: string; verified?: boolean; review?: Review
}
type Change = {
  action: string; created_at: string; actor_id: string; subject_id?: string
  details: { single_admin_approval?: boolean; reason?: string; role?: string; active?: boolean; verified?: boolean }
}
type Directory = { members: Entry[]; roles: string[]; history: Change[] }

const label = (value = "") => value.replaceAll("_", " ")
const errorMessage = (error: unknown) => {
  const detail = axios.isAxiosError(error) && error.response?.data?.detail
  return typeof detail === "string" ? detail : "Could not complete the request. Please retry."
}

export function AccessDirectory({ platform = false, schoolId }: {platform?: boolean; schoolId?: string}) {
  const base = platform ? "/api/platform/schools" : "/api/workspace/access"
  const [data, setData] = useState<Directory>()
  const [revision, refresh] = useState(0)
  const [query, search] = useState("")
  const [error, setError] = useState("")
  const [selected, select] = useState<Entry>()
  const [history, setHistory] = useState<Change[]>([])
  const [busy, setBusy] = useState(false)
  const [reason, setReason] = useState("")
  const [role, setRole] = useState("")
  const [active, setActive] = useState(false)
  const [pendingOnly, setPendingOnly] = useState(false)
  const headers = schoolId ? { "X-School-ID": schoolId } : undefined

  useEffect(() => {
    const controller = new AbortController()
    api.get(base, { signal: controller.signal, headers: schoolId ? {"X-School-ID": schoolId} : undefined })
      .then(({data}) => {
        if (!controller.signal.aborted) setData(platform ? {members: data, roles: [], history: []} : data)
      }).catch(e => { if (!controller.signal.aborted) setError(errorMessage(e)) })
    return () => controller.abort()
  }, [base, platform, revision, schoolId])

  function reload() {
    setData(undefined)
    setError("")
    select(undefined)
    refresh(n => n + 1)
  }

  async function open(row: Entry) {
    setBusy(true)
    try {
      const changes = platform ? (await api.get<Change[]>(base + "/" + row.id + "/history")).data
        : data?.history.filter(change => change.subject_id === row.user_id) ?? []
      setHistory(changes)
      select(row)
      setRole(row.role ?? "")
      setActive(row.active)
      setReason("")
    } catch (e) { toast.error(errorMessage(e)) } finally { setBusy(false) }
  }

  async function save() {
    if (!selected || busy) return
    setBusy(true)
    try {
      await api.patch(base + "/" + selected.id, {
        reason: reason.trim(), active, expected_active: selected.active,
        ...(platform ? {expected_verified: selected.verified} : {role, expected_role: selected.role})
      }, { headers })
      toast.success("Access updated")
      reload()
    } catch (e) { toast.error(errorMessage(e)) } finally { setBusy(false) }
  }

  async function enter(id: string) {
    setBusy(true)
    try {
      await activateSchoolWorkspace(id)
      window.location.assign("/dashboard")
    } catch (e) { toast.error(errorMessage(e)); setBusy(false) }
  }

  const rows = data?.members ?? []
  const visible = rows.filter(r => (!pendingOnly || r.review?.status === "pending") && [r.name, r.code, label(r.role ?? r.category)].join(" ")
    .toLowerCase().includes(query.toLowerCase().trim()))
  const count = rows.filter(r => r.active).length
  const changed = selected && (active !== selected.active ||
      (!platform && role !== selected.role))

  return <main className="mx-auto w-full max-w-6xl space-y-6 p-4 md:p-8">
    <header className="flex flex-wrap items-center justify-between gap-4">
      <div>
        <div className="mb-2 flex items-center gap-2 text-sm font-medium text-teal-700 dark:text-teal-300">
          <ShieldCheck size={18}/> Ithute Tutor · {platform ? "Platform administration" : "School administration"}
        </div>
        <h1 className="text-3xl font-semibold tracking-tight">{platform ? "Schools" : "Staff access"}</h1>
      </div>
      {platform && <Button asChild><Link href="/onboarding/school">Register school</Link></Button>}
      <Button asChild variant="outline"><Link href="/dashboard">Workspace <ArrowRight/></Link></Button>
      {platform && <Button variant="outline" disabled={busy} onClick={async () => {
        setBusy(true)
        try {
          await logout()
          window.location.replace("/login?account=platform")
        } catch {
          toast.error("Could not sign out. Please retry.")
          setBusy(false)
        }
      }}>Sign out</Button>}
    </header>
    {error ? <div role="alert" className="rounded-xl border p-5">{error} <Button variant="link" onClick={reload}>Retry</Button></div>
    : !data ? <p role="status">Loading directory…</p> : <>
      <section className="grid grid-cols-3 divide-x rounded-2xl ithute-cover py-6 text-white">
        {[[platform ? "Schools" : "Staff", rows.length], ["Active", count], ["Suspended", rows.length - count]].map(([name, value]) =>
          <div className="px-3 sm:px-7" key={name}><p className="text-xs text-slate-300">{name}</p>
            <p className="mt-1 text-3xl font-semibold tabular-nums">{value}</p></div>)}
      </section>
      {selected ? <section className="space-y-5 rounded-xl border p-6">
        <div className="flex items-center justify-between"><h2 className="text-xl font-semibold">{selected.name}</h2>
          <Button variant="outline" disabled={busy} onClick={() => select(undefined)}>Back to list</Button></div>
        <TaskViews key={selected.id} label="Administration tasks" tasks={[
          { label: "Registration", icon: "review", available: Boolean(platform && selected.review), content: <>
            {platform && selected.review && <PlatformReview key={selected.id} id={selected.id} review={selected.review} active={selected.active} reload={reload}/>}
          </> },
          { label: "Access", icon: "settings", dialog: true, content: <>
            {platform && <h3 className="font-semibold">School access</h3>}
            <div className="flex flex-wrap items-center gap-6">
              <label className="flex items-center gap-2"><input type="checkbox" checked={active} onChange={e => setActive(e.target.checked)}/> Active</label>
              {!platform &&
              <label>School role <select className="rounded-lg border bg-background p-2 capitalize" value={role} onChange={e => setRole(e.target.value)}>
                {data.roles.map(r => <option key={r} value={r}>{label(r)}</option>)}</select></label>}
            </div>
            {!active && selected.active && <p className="text-sm text-amber-700">{platform ? "Everyone at this school will lose workspace access." : "This person will lose access to this school."}</p>}
            <label className="block text-sm font-medium">Reason for the change
              <Input className="mt-2" maxLength={400} value={reason} onChange={e => setReason(e.target.value)}/></label>
            <Button disabled={busy || !changed || reason.trim().length < 3} onClick={save}>{busy ? "Saving…" : "Confirm change"}</Button>
          </> },
          { label: "Services", icon: "list", available: Boolean(platform), content: <>
            {platform && <ServicesPanel key={selected.id} id={selected.id} platform/>}
          </> },
          { label: "History", icon: "calendar", content: <>
            <h3 className="border-t pt-5 font-semibold">Recent changes</h3>
            {!history.length && <p className="text-sm text-muted-foreground">No recent changes recorded.</p>}
            {history.map((change, i) => <div className="text-sm" key={i}>
              {change.details.single_admin_approval && <strong>Single-administrator self-approval</strong>}
              <p>{change.action.startsWith("registration.") && label(change.action.replace(".", " ")) + " · "}{change.details.reason ?? change.action} {change.details.role && " · " + label(change.details.role)}
                {change.details.active !== undefined && (change.details.active ? " · Active" : " · Suspended")}
                {change.details.verified !== undefined && (change.details.verified ? " · Verified" : " · Unverified")}</p>
              <p className="break-all text-xs text-muted-foreground">{new Date(change.created_at).toLocaleString()} · {change.actor_id}</p>
            </div>)}
          </> },
        ]}/>
      </section> : <>
        {platform && <div className="flex flex-wrap gap-3">
          <Button variant={pendingOnly ? "default" : "outline"} aria-pressed={pendingOnly} onClick={()=>setPendingOnly(!pendingOnly)}>Pending review ({rows.filter(r=>r.review?.status==="pending").length})</Button>
          <Button variant="outline" onClick={reload}>Refresh</Button>
        </div>}
        <div className="flex items-center gap-3"><Search size={18}/><Input aria-label="Search directory" value={query}
          onChange={e => search(e.target.value)} placeholder={platform ? "Search schools by name, code or type" : "Search staff by name or role"}/></div>
        <section className="divide-y rounded-xl border">
          {visible.map(row => <div key={row.id} className="flex flex-wrap items-center gap-4 p-4">
            {platform ? <Building2 size={21}/> : <Users size={21}/>}
            <div className="min-w-32 flex-1"><p className="font-medium">{row.name}{row.self && " (you)"}</p>
              <p className="text-sm capitalize text-muted-foreground">{label(row.category ?? row.role)} {row.code}
                {platform && " · " + registrationLabel(row.review?.status, row.verified)}</p></div>
            <span className={row.active ? "text-sm text-teal-700 dark:text-teal-300" : "text-sm text-amber-700"}>{row.active ? "Active" : "Suspended"}</span>
            {platform && row.active && <Button variant="outline" disabled={busy} onClick={() => enter(row.id)}>Open</Button>}
            <Button disabled={busy || row.self} onClick={() => open(row)}>Manage</Button>
          </div>)}
          {!visible.length && <p className="p-6 text-sm text-muted-foreground">{rows.length ? "No matching records." : "The directory is empty."}</p>}
        </section>
      </>}
    </>}
  </main>
}
