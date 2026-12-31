"use client"

import {useId, useState} from "react"

const labels = {
  present: "Present", late: "Late", absent: "Absent", excused: "Excused",
  leave: "Approved leave", leave_excused: "Approved leave · Excused",
  holiday: "Holiday", off: "Non-attendance day", unmarked: "Unmarked"
}
type Status = keyof typeof labels
type Row = {
  id: string
  name: string
  present: number
  late: number
  absent: number
  excused: number
  days?: Partial<Record<string, Status>>
}
export type Sheet = {export_revision?: number, export_checksum?: string, detail: boolean, dates: string[], rows: Row[]}

function StatusLabel({status}: {status: Status}) {
  return <span className={status === "absent" ? "font-semibold text-destructive" : "text-muted-foreground"}>
    {labels[status]}
  </span>
}

function DailyReport({report, day}: {report: Sheet, day: string}) {
  const [selected, select] = useState(report.dates.includes(day) ? day : report.dates[0])
  const [onlyAbsent, filter] = useState(true)
  const roster = report.rows.filter(row => row.days?.[selected])
  const absent = roster.filter(row => row.days?.[selected] === "absent")
  const unmarked = roster.filter(row => row.days?.[selected] === "unmarked").length
  const visible = onlyAbsent ? absent : roster
  const results = useId()
  const count = useId()
  const summary = !visible.length
    ? (roster.length ? "No absences recorded for this date." : "No class records for this date.")
    : onlyAbsent
      ? "Showing " + absent.length + (absent.length === 1 ? " absence." : " absences.")
      : "Showing all " + roster.length + (roster.length === 1 ? " learner." : " learners.")
  return <section className="min-w-0 space-y-3 rounded-xl border p-3">
    <label className="block text-sm font-medium">Register date
      <select value={selected} onChange={e => select(e.target.value)}
        className="mt-1 block w-full rounded-lg border bg-background p-2">
        {report.dates.map(date => <option key={date} value={date}>{date}</option>)}
      </select>
    </label>
    <p role="status" className="text-sm">{absent.length} absent · {unmarked} unmarked · {roster.length} on register</p>
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" aria-controls={results} aria-describedby={count} checked={onlyAbsent} onChange={e => filter(e.target.checked)}/>
      Show absences only
    </label>
    <p id={count} role="status" aria-live="polite" aria-atomic="true" className="text-sm">{summary}</p>
    <ul id={results} aria-label={onlyAbsent ? "Absent learners" : "Class register"} className="divide-y text-sm">
      {visible.map(row => {
        const status = row.days?.[selected]
        return status && <li key={row.id} className="flex flex-wrap justify-between gap-2 py-2">
          <span className="min-w-0 break-words">{row.name}</span><StatusLabel status={status}/>
        </li>
      })}
    </ul>
  </section>
}

export function AttendanceSheet({report, day}: {report: Sheet, day: string}) {
  return <section className="min-w-0 space-y-4">
    {report.detail && report.dates.length > 0 && <DailyReport report={report} day={day}/>}
    <h3 className="font-semibold">Recorded days · {day.slice(0, 7)}</h3>
    {report.detail && <p className="text-sm text-muted-foreground">
      Select a learner to see daily records up to today. Approved leave without a mark is excluded from totals.
    </p>}
    {!report.rows.length && <p>{report.detail ? "No class records this month." : "No marks for this class this month."}</p>}
    {report.rows.map(row => {
      const summary = <span className="break-words">
        <strong>{row.name}</strong>
        <span className="mt-1 block text-sm">Present {row.present} · Late {row.late} · Absent {row.absent} · Excused {row.excused}</span>
      </span>
      if (!row.days) return <div key={row.id} className="border-t pt-2">{summary}</div>
      return <details key={row.id} className="border-t pt-2">
        <summary className="cursor-pointer">{summary}</summary>
        <dl className="mt-2 grid gap-2 text-sm sm:grid-cols-2">
          {report.dates.map(date => {
            const status = row.days?.[date]
            return status && <div className="rounded-lg bg-muted/40 p-2" key={date}>
              <dt>{date}</dt><dd><StatusLabel status={status}/></dd>
            </div>
          })}
        </dl>
      </details>
    })}
  </section>
}
