"use client"

import {Bell, BookOpen, CalendarDays, ChartColumn, ClipboardCheck, GraduationCap, ListChecks, FileCheck, NotebookPen} from "lucide-react"
import Link from "next/link"
import {useSearchParams} from "next/navigation"
import {SidebarMenu, SidebarMenuButton, SidebarMenuItem, useSidebar} from "./ui/sidebar"

export const sections=[
  ["home","Overview",GraduationCap],
  ["assignments","Assignments",NotebookPen],
  ["submissions","Submissions",FileCheck],
  ["quizzes","Online quizzes",ListChecks],
  ["attendance","Attendance",ClipboardCheck],
  ["results","Results",ChartColumn],
  ["timetable","Timetable",CalendarDays],
  ["materials","Learning materials",BookOpen],
  ["notices","Announcements",Bell],
] as const

export function useSection(){
  const key=useSearchParams().get("learn")
  return sections.find(([id])=>id===key)??sections[0]
}

export function StudentNavigation(){
  const [current]=useSection()
  const {setOpenMobile}=useSidebar()
  return <nav className="p-3" aria-label="Student portal">
    <p className="mb-3 px-2 text-xs font-semibold uppercase tracking-widest text-sidebar-foreground/80">Student portal</p>
    <SidebarMenu>{sections.map(([id,label,Icon])=><SidebarMenuItem key={id}>
      <SidebarMenuButton asChild isActive={id===current} className="h-11 gap-3">
        <Link href={"/dashboard?learn="+id} onClick={()=>setOpenMobile(false)} aria-current={id===current?"page":undefined}>
          <Icon/>{label}
        </Link>
      </SidebarMenuButton>
    </SidebarMenuItem>)}</SidebarMenu>
  </nav>
}
