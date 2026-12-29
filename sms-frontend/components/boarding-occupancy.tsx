"use client"

import {useState} from "react"

export type OccupancyRow = {
  id: string
  campus: string
  hostel: string
  room: string
  beds: number
  occupied: number
  reserved: number
  available: number
  held: number
  conflicts: number
}

type Props = {
  rows: OccupancyRow[]
  today: string
  download: (name: string, rows: string[][]) => void
}

const counts = ["beds", "occupied", "reserved", "available", "held", "conflicts"] as const
const headings = ["Beds", "Occupied", "Reserved only", "Available", "Maintenance", "Handovers"]
const percent = (used: number, beds: number) => beds ? (100 * used / beds).toFixed(2) : "0.00"
const selectClass = "mt-1 block w-full min-w-0 rounded-lg border bg-background p-2"

export function RoomOccupancy({rows, today, download}: Props) {
  const [campus, setCampus] = useState<string | null>(null)
  const [hostel, setHostel] = useState("")
  const campuses = [...new Set(rows.map(row => row.campus))].sort()
  // An empty campus name is valid. Keep it distinct from the all-campus filter.
  const selected = campus !== null && campuses.includes(campus) ? campus : null
  const scoped = rows.filter(row => selected === null || row.campus === selected)
  const hostels = [...new Set(scoped.map(row => row.hostel))].sort()
  const activeHostel = hostels.includes(hostel) ? hostel : ""
  const visible = scoped.filter(row => !activeHostel || row.hostel === activeHostel)
  const occupied = visible.reduce((n, row) => n + row.occupied, 0)
  const beds = visible.reduce((n, row) => n + row.beds, 0)

  function exportSummary() {
    download("room-occupancy-" + today, [
      ["Date", "Campus", "Hostel", "Room", ...headings, "Occupancy (%)"],
      ...visible.map(row => [today, row.campus, row.hostel, row.room,
        ...counts.map(key => String(row[key])), percent(row.occupied, row.beds)])
    ])
  }

  return <details className="min-w-0 rounded-xl border p-3 text-sm">
    <summary className="cursor-pointer font-semibold">Occupancy by room</summary>
    {!rows.length ? <p className="mt-3">No active rooms available to this account.</p> :
      <div className="mt-3 space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="min-w-0">Campus
            <select className={selectClass} value={selected === null ? "" : String(campuses.indexOf(selected))}
              onChange={event => {
                const value = event.target.value
                setCampus(value === "" ? null : campuses[Number(value)])
                setHostel("")
              }}>
              <option value="">All campuses</option>
              {campuses.map((name, index) =>
                <option key={name} value={index}>{name || "No campus assigned"}</option>)}
            </select>
          </label>
          <label className="min-w-0">Hostel
            <select className={selectClass} value={activeHostel} onChange={event => setHostel(event.target.value)}>
              <option value="">All hostels</option>
              {hostels.map(name => <option key={name} value={name}>{name}</option>)}
            </select>
          </label>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p role="status" className="font-semibold">{occupied} of {beds} beds occupied · {percent(occupied, beds)}%</p>
          <button type="button" onClick={exportSummary} className="rounded-lg border px-3 py-2 font-medium hover:bg-secondary">
            Export filtered CSV without names
          </button>
        </div>
        <p className="text-muted-foreground">Rates include beds under maintenance. A handover means a reserved bed is still occupied. It counts once under occupied.</p>
        {visible.map(row => <article key={row.id} className="space-y-2 border-t pt-3 [overflow-wrap:anywhere]">
          <div className="flex flex-wrap justify-between gap-2 font-medium">
            <h4>{row.campus || "No campus assigned"} · {row.hostel} · {row.room}</h4>
            <span>{percent(row.occupied, row.beds)}%</span>
          </div>
          <progress className="block h-2 w-full accent-primary" max={row.beds} value={row.occupied}
            aria-label={row.hostel + " " + row.room + " occupied beds"}/>
          <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
            {counts.map((key, i) => <div key={key}>
              <dt className="text-xs text-muted-foreground">{headings[i]}</dt>
              <dd className={key === "conflicts" && row[key] ? "font-semibold text-destructive" : "font-medium"}>{row[key]}</dd>
            </div>)}
          </dl>
        </article>)}
      </div>}
  </details>
}
