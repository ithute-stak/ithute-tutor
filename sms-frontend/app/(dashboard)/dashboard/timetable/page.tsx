"use client"

import { RoomCalendar } from "@/components/room-calendar"
import { TaskViews } from "@/components/task-views"
import api from "@/lib/axios-setup"
import { failure } from "@/components/school-services"
import * as React from "react"
import { CalendarDays, Loader2, Plus } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { createTimetableEntry, getAcademicOverview, getAcademicTerms, getCurriculum, getTeachingAssignments, getTimetable, TimetableEntry, TeachingAssignment } from "@/api/academic"
import { useAppData } from "@/provider/dataProvider"
import { useSchoolWorkspace } from "@/provider/school_workspace_provider"

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

export default function TimetablePage() {
  const fields = React.useId()
  const { workspace } = useSchoolWorkspace()
  const { teachers, classes } = useAppData()
  const [entries, setEntries] = React.useState<TimetableEntry[]>([])
  const [assignments, setAssignments] = React.useState<TeachingAssignment[]>([])
  const [terms, setTerms] = React.useState<{id:string; name:string; academic_year_id:string; start_date:string}[]>([])
  const [subjects, setSubjects] = React.useState<Record<string, string>>({})
  const [created, setCreated] = React.useState(0)
  const [loading, setLoading] = React.useState(true)
  const [saving, setSaving] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [form, setForm] = React.useState({ academic_year_id: "", term_id: "", teaching_assignment_id: "", day_of_week: 1, start_time: "08:00", end_time: "09:00", room: "", notes: "" })
  const canManage = workspace?.is_platform_admin || ["school_admin", "principal", "vice_principal"].includes(workspace?.role ?? "")

  const refresh = React.useCallback(async () => {
    try {
      const [overview, nextTerms, nextAssignments, nextEntries, curriculum] = await Promise.all([getAcademicOverview(), getAcademicTerms(), getTeachingAssignments(), getTimetable(), getCurriculum()])
      setError(null)
      setTerms(nextTerms); setAssignments(nextAssignments); setEntries(nextEntries)
      setSubjects(Object.fromEntries(curriculum.map((item) => [item.subject_id, item.subject ?? item.subject_id])))
      const term = overview.current_term ?? nextTerms[0]
      setForm((v) => ({ ...v, academic_year_id: v.academic_year_id || term?.academic_year_id || overview.current_year?.id || "", term_id: v.term_id || term?.id || "", teaching_assignment_id: v.teaching_assignment_id || "" }))
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to load timetable") }
    finally { setLoading(false) }
  }, [])
  React.useEffect(() => { void refresh() }, [refresh])

  const assignmentLabel = (id: string) => {
    const a = assignments.find((item) => item.id === id)
    if (!a) return id
    const teacher = teachers.find((item) => item.id === a.teacher_id)?.user.username ?? "Teacher"
    const classroom = classes.find((item) => item.id === a.class_id)?.name ?? "Class"
    return `${teacher} · ${classroom} · ${subjects[a.subject_id] ?? "Subject"}`
  }

  const submit = async (event: React.FormEvent) => {
    event.preventDefault(); setSaving(true); setError(null)
    try { await createTimetableEntry({ ...form, room: form.room || null, notes: form.notes || null }); await refresh(); setCreated(n=>n+1) }
    catch (err) { setError(failure(err)) }
    finally { setSaving(false) }
  }

  if (loading) return <div className="flex min-h-[50vh] items-center justify-center gap-3 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin" />Loading timetable…</div>

  return <div className="space-y-6">
    <div className="rounded-2xl border bg-card p-6"><div className="flex items-center gap-2 text-sm text-muted-foreground"><CalendarDays className="h-4 w-4" />Academic operations</div><h1 className="mt-2 text-3xl font-bold">School Timetable</h1><p className="mt-2 text-sm text-muted-foreground">Tutor blocks overlapping periods for both the same teacher and the same class.</p></div>
    {error && <div className="rounded-lg border border-destructive/30 p-3 text-sm text-destructive">{error}</div>}
    <div className="grid gap-1.5"><Label htmlFor={fields+"-term"}>Term</Label><select id={fields+"-term"} className="h-9 rounded-md border bg-transparent px-3 text-sm" value={form.term_id} onChange={(e) => { const t=terms.find((x)=>x.id===e.target.value); setForm((v)=>({...v,teaching_assignment_id:"",term_id:e.target.value,academic_year_id:t?.academic_year_id??v.academic_year_id})) }}>{terms.map((t)=><option key={t.id} value={t.id}>{t.name} · {t.start_date}</option>)}</select></div>
    <TaskViews key={created} label="Weekly timetable tasks" tasks={[
      { label: "Weekly timetable", icon: "calendar", content: <>
        <div className="grid gap-4 lg:grid-cols-2 xl:grid-cols-3">{DAYS.map((day,index)=>{const dayEntries=entries.filter((e)=>e.term_id===form.term_id&&e.day_of_week===index+1);return <Card key={day}><CardHeader><CardTitle>{day}</CardTitle><CardDescription>{dayEntries.length} period{dayEntries.length===1?"":"s"}</CardDescription></CardHeader><CardContent className="space-y-2">{dayEntries.length===0?<p className="text-sm text-muted-foreground">No periods.</p>:dayEntries.map((entry)=><div key={entry.id} className="rounded-lg border p-3"><p className="font-medium">{entry.start_time.slice(0,5)}–{entry.end_time.slice(0,5)}</p><p className="text-sm">{assignmentLabel(entry.teaching_assignment_id)}</p>{entry.room&&<p className="text-xs text-muted-foreground">Room: {entry.room}</p>}{canManage&&<Button variant="link" size="sm" onClick={async()=>{
              if(!window.confirm("Remove this timetable period?"))return
              try{await api.delete("/api/academic/timetable/"+entry.id,{headers:{"X-School-ID":workspace?.school.id}});await refresh()}
              catch(e){setError(failure(e))}
            }}>Remove</Button>}</div>)}</CardContent></Card>})}</div>
      </> },
      { label: "Rooms and bookings", icon: "calendar", available: Boolean(canManage), content: workspace && <RoomCalendar key={workspace.school.id} school={workspace.school.id} assignments={assignments.filter(a=>a.is_active)} label={assignmentLabel}/> },
      { label: "Add period", icon: "add", dialog: true, feedback: error, available: Boolean(canManage), content: <>
        {canManage && <Card><CardHeader><CardTitle>Add timetable period</CardTitle><CardDescription>Teaching assignments must be configured before scheduling.</CardDescription></CardHeader><CardContent><form onSubmit={submit} className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4"><div className="grid gap-1.5 md:col-span-2"><Label htmlFor={fields+"-teaching-assignment"}>Teaching assignment</Label><select id={fields+"-teaching-assignment"} className="h-9 rounded-md border bg-transparent px-3 text-sm" value={form.teaching_assignment_id} onChange={(e) => setForm((v) => ({...v, teaching_assignment_id:e.target.value}))}><option value="">Select assignment</option>{assignments.filter(a=>a.academic_year_id===form.academic_year_id&&(!a.term_id||a.term_id===form.term_id)).map((a) => <option key={a.id} value={a.id}>{assignmentLabel(a.id)}</option>)}</select></div><div className="grid gap-1.5"><Label htmlFor={fields+"-day"}>Day</Label><select id={fields+"-day"} className="h-9 rounded-md border bg-transparent px-3 text-sm" value={form.day_of_week} onChange={(e)=>setForm((v)=>({...v,day_of_week:Number(e.target.value)}))}>{DAYS.map((day,index)=><option key={day} value={index+1}>{day}</option>)}</select></div><div className="grid gap-1.5"><Label htmlFor={fields+"-start"}>Start</Label><Input id={fields+"-start"} type="time" value={form.start_time} onChange={(e)=>setForm((v)=>({...v,start_time:e.target.value}))}/></div><div className="grid gap-1.5"><Label htmlFor={fields+"-end"}>End</Label><Input id={fields+"-end"} type="time" value={form.end_time} onChange={(e)=>setForm((v)=>({...v,end_time:e.target.value}))}/></div><div className="grid gap-1.5"><Label htmlFor={fields+"-room"}>Room</Label><Input id={fields+"-room"} value={form.room} onChange={(e)=>setForm((v)=>({...v,room:e.target.value}))}/></div><div className="flex items-end"><Button type="submit" disabled={saving || !form.term_id || !form.teaching_assignment_id}><Plus className="mr-2 h-4 w-4"/>Add period</Button></div></form></CardContent></Card>}
      </> },
    ]}/>
  </div>
}
