"use client"

import { useId, useState, type ReactNode } from "react"
import { CalendarDays, ClipboardCheck, FileText, LayoutGrid, List, Plus, Settings2, Users } from "lucide-react"
import { Button } from "@/components/ui/button"

const icons = {
  calendar: CalendarDays, review: ClipboardCheck, document: FileText,
  overview: LayoutGrid, list: List, add: Plus, settings: Settings2, people: Users,
}

type Task = {
  key?: string
  label: string
  icon: keyof typeof icons
  content: ReactNode
  available?: boolean
}

// Mount on first visit, then keep drafts and filters when switching tasks.
// The owning page still controls access and resets state on school/account changes.
export function TaskViews({ label, tasks }: { label: string; tasks: Task[] }) {
  const id = useId()
  const visible = tasks.filter(task => task.available !== false).map(task => ({...task, key: task.key ?? task.label}))
  const [selected, select] = useState("")
  const [visited, remember] = useState<string[]>([])
  const current = visible.find(task => task.key === selected) ?? visible[0]
  if (!current) return null

  function switchTo(key: string) {
    if (!current) return
    remember(previous => previous.includes(current.key) ? previous : [...previous, current.key])
    select(key)
  }

  return <div className="min-w-0 space-y-4">
    {visible.length > 5 || (visible.length > 1 && visible.some(task => task.label.length > 32)) ? <label className="block text-sm font-medium">{label}
      <select className="mt-1 block w-full rounded-lg border bg-card p-3"
        value={current.key} onChange={event => switchTo(event.target.value)}>
        {visible.map(task => <option key={task.key} value={task.key}>{task.label}</option>)}
      </select>
    </label> : visible.length > 1 && <nav aria-label={label} className="flex flex-wrap gap-1 rounded-xl border bg-card p-1.5">
      {visible.map((task, index) => {
        const Icon = icons[task.icon]
        const active = task === current
        return <Button key={task.key} type="button" variant={active ? "default" : "ghost"}
          className="min-w-0 flex-auto sm:flex-none" aria-pressed={active}
          aria-controls={id + index} onClick={event => {
            if (event.currentTarget.form?.reportValidity() !== false) switchTo(task.key)
          }}>
          <Icon aria-hidden size={16}/>{task.label}
        </Button>
      })}
    </nav>}
    {visible.map((task, index) =>
      <div key={task.key} id={id + index} hidden={task !== current} className="min-w-0 space-y-4">
        {(task === current || visited.includes(task.key)) && task.content}
      </div>
    )}
  </div>
}
