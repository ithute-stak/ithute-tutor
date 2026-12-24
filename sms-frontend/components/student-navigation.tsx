"use client"

import {Users, Brain, Bell, BookOpen, CalendarDays, ChartColumn, ClipboardCheck, GraduationCap, ListChecks, FileCheck, NotebookPen} from "lucide-react"
import {useOrdered} from "./dashboard-home"
import Link from "next/link"
import {usePathname, useSearchParams} from "next/navigation"
import {SidebarMenu, SidebarMenuButton, SidebarMenuItem, useSidebar} from "./ui/sidebar"

export const sections=[
  ["home","Overview",GraduationCap],
  ["community","Learning community",Users],
  ["courses","Courses and credits",BookOpen],
  ["assignments","Assignments",NotebookPen],
  ["submissions","Submissions",FileCheck],
  ["quizzes","Online quizzes",ListChecks],
  ["practice","Practice",Brain],
  ["attendance","Attendance",ClipboardCheck],
  ["results","Results",ChartColumn],
  ["timetable","Timetable",CalendarDays],
  ["materials","Learning materials",BookOpen],
  ["notices","Announcements",Bell],
] as const

export function useSection(){
  const path=usePathname()
  const key=useSearchParams().get("learn") ?? (path==="/dashboard/tutor"?"practice":"home")
  return sections.find(([id])=>id===key)??sections[0]
}

export function StudentNavigation(){
  const [current]=useSection()
  const ordered=useOrdered(sections)
  const {setOpenMobile}=useSidebar()
  return <nav className="p-3" aria-label="Student portal">
    <p className="mb-3 px-2 text-xs font-semibold uppercase tracking-widest text-sidebar-foreground/80">Student portal</p>
    <SidebarMenu>{ordered.map(([id,label,Icon])=><SidebarMenuItem key={id}>
      <SidebarMenuButton asChild isActive={id===current} className="h-11 gap-3">
        <Link href={"/dashboard?learn="+id} onClick={()=>setOpenMobile(false)} aria-current={id===current?"page":undefined}>
          <Icon/>{label}
        </Link>
      </SidebarMenuButton>
    </SidebarMenuItem>)}</SidebarMenu>
  </nav>
}
