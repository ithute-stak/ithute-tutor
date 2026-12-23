"use client"

import { FormDialog } from "@/components/ui/form-dialog"
import {useEffect, useState} from "react"
import {ShieldCheck} from "lucide-react"
import {toast} from "sonner"
import api from "@/lib/axios-setup"
import {Button} from "@/components/ui/button"
import {failure} from "@/components/school-services"
import type {SchoolProfile, ReviewStatus} from "@/types/school-workspace"

const labels = {
  draft: "Registration not submitted",
  pending: "Awaiting platform review",
  changes_requested: "Corrections requested",
  verified: "Registration verified",
  revoked: "Verification withdrawn",
}

export type Review = {
  allow_single_admin?: boolean
  single_admin_approval?: boolean
  status: ReviewStatus
  revision?: string
  submitted_at?: string
  updated_at?: string
  reason?: string
  profile?: Record<string, string | null>
}

export function registrationLabel(status?: ReviewStatus, verified = false) {
  return labels[status ?? (verified ? "verified" : "draft")]
}

const field = "mt-2 block w-full rounded-lg border border-input bg-background p-3 text-sm"

export function SchoolRegistration({school, dirty, refresh}: {
  school: SchoolProfile; dirty: boolean; refresh: () => Promise<void>
}) {
  const [review, setReview] = useState<Review>()
  const [note, setNote] = useState("")
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const url = "/api/workspace/registration"
  useEffect(() => {
    const controller = new AbortController()
    api.get<Review>(url, {headers: {"X-School-ID":school.id}, signal:controller.signal})
      .then(r => { if (!controller.signal.aborted) setReview(r.data) })
      .catch(e => { if (!controller.signal.aborted) setError(failure(e)) })
    return () => controller.abort()
  }, [school.id])
  async function submit() {
    if (busy || !review || dirty) return
    setBusy(true)
    setError("")
    try {
      const {data} = await api.post<Review>(url, {note:note.trim(), expected_revision:review.revision ?? null},
        {headers:{"X-School-ID":school.id}})
      setReview(data)
      toast.success("Registration submitted for platform review")
      await refresh()
    } catch (e) {setError(failure(e))} finally {setBusy(false)}
  }
  const complete = school.address?.trim() && (school.phone?.trim() || school.email)
  const editable = review && !["verified","pending"].includes(review.status)
  return <section id="registration" className="space-y-3 rounded-2xl border bg-card p-5">
    <h2 className="flex items-center gap-2 font-semibold"><ShieldCheck className="size-5 text-primary"/>School registration</h2>
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    {!review && !error && <p role="status">Loading registration…</p>}
    {review && <>
      <p className="text-sm font-medium text-primary">{labels[review.status]}
        {review.updated_at && " · "+new Date(review.updated_at).toLocaleString()}</p>
      {review.reason && <p className="wrap-anywhere rounded-lg bg-muted p-3 text-sm">{review.reason}</p>}
      {editable ? <FormDialog title="Submit for verification" feedback={error}>
        <p className="text-sm text-muted-foreground">Save the school name, address and a phone number or email in School details. Include a registration number or enter a supporting reference here for the reviewer.</p>
        {complete && !dirty && <label className="block text-sm font-medium">Supporting reference or note
          <textarea className={field} rows={2} maxLength={400} value={note} onChange={e=>setNote(e.target.value)} disabled={busy}/>
        </label>}
        {dirty && <p className="text-sm" role="status">Save the school profile before submitting.</p>}
        <Button type="button" disabled={busy || dirty || !complete || (!school.registration_number?.trim() && !note.trim())} onClick={submit}>
          {busy?"Submitting…":review.status==="draft"?"Submit for verification":"Resubmit for verification"}
        </Button>
      </FormDialog> : <p className="text-sm text-muted-foreground">Changing the school name, category, codes, address, email or phone will require a new submission. Branding changes do not affect review.</p>}
    </>}
  </section>
}

export function PlatformReview({id, review, active, reload}: {
  id:string; review:Review; active:boolean; reload:()=>void
}) {
  const [acknowledged,setAcknowledged] = useState(false)
  const exception = review.status==="pending" && review.allow_single_admin
  const [reason,setReason] = useState("")
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState("")
  async function decide(decision:"verified"|"changes_requested"|"revoked") {
    if (busy || reason.trim().length < 3 || (exception && (!acknowledged || decision!=="verified"))) return
    setBusy(true)
    setError("")
    try {
      await api.post("/api/platform/schools/"+id+"/registration", {
        ...(exception ? {acknowledge_self_review:true} : {}),
        decision, reason:reason.trim(), expected_revision:review.revision ?? null,
      })
      toast.success(labels[decision])
      reload()
    } catch (e) {setError(failure(e))} finally {setBusy(false)}
  }
  const disabled = busy || reason.trim().length < 3
  return <section className="space-y-3 rounded-xl border bg-card p-4">
    <h3 className="font-semibold">{labels[review.status]}</h3>
    {review.single_admin_approval && <p className="text-sm">Approved by the sole platform administrator who submitted this registration.</p>}
    {review.submitted_at && <p className="text-sm text-muted-foreground">Submitted {new Date(review.submitted_at).toLocaleString()}</p>}
    {review.profile && <dl className="grid gap-3 rounded-lg bg-muted p-4 text-sm sm:grid-cols-2">
      {Object.entries(review.profile).map(([key,value])=><div key={key} className="min-w-0">
        <dt className="text-xs text-muted-foreground capitalize">{key.replaceAll("_"," ")}</dt>
        <dd className="wrap-anywhere">{key==="category"?value?.replaceAll("_"," "):value || "—"}</dd>
      </div>)}
    </dl>}
    {review.reason && <p className="text-sm wrap-anywhere">{review.reason}</p>}
    {review.status==="pending" && !active && <p>Reactivate the school before reviewing its submission.</p>}
    {((review.status==="pending" && active) || review.status==="verified") && <>
      {exception && <div className="space-y-3 rounded-xl border border-amber-500/50 bg-amber-500/10 p-4 text-sm">
        <h4 className="font-semibold">One-time approval by the sole administrator</h4>
        <p>You submitted this registration. Your decision and reason will be recorded as a self-approval. This verifies the profile in Tutor only.</p>
        <label className="flex items-start gap-2 font-medium">
          <input type="checkbox" className="mt-1" checked={acknowledged} disabled={busy} onChange={e=>setAcknowledged(e.target.checked)}/>
          I acknowledge that I am approving my own submission.
        </label>
      </div>}
      <label className="block text-sm font-medium">Review reason visible to the school
        <textarea className={field} rows={2} maxLength={400} value={reason} onChange={e=>setReason(e.target.value)}/>
      </label>
      {review.status==="verified" ?
        <Button variant="destructive" disabled={disabled} onClick={()=>decide("revoked")}>Withdraw verification</Button> :
        <div className="flex flex-wrap gap-3">
          <Button disabled={disabled || (exception && !acknowledged)} onClick={()=>decide("verified")}>Approve registration</Button>
          {!exception && <Button variant="outline" disabled={disabled} onClick={()=>decide("changes_requested")}>Request corrections</Button>}
        </div>}
    </>}
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
  </section>
}
