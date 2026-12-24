"use client"

import {Bell, BookOpen, CalendarDays, ChartColumn, ClipboardCheck, GraduationCap, PencilLine} from "lucide-react"
import {useOrdered} from "./dashboard-home"
import Link from "next/link"
import {useSearchParams} from "next/navigation"
import {SidebarMenu, SidebarMenuButton, SidebarMenuItem, useSidebar} from "./ui/sidebar"

export const sections=[
  ["classes","Classes & subjects",GraduationCap],
  ["attendance","Attendance",ClipboardCheck],
  ["assessments","Assessments",ChartColumn],
  ["marks","Marks",PencilLine],
  ["timetable","Timetable",CalendarDays],
  ["assignments","Assignments",BookOpen],
  ["paths","Learning paths",BookOpen],
  ["skills","Skills portfolios",ChartColumn],
  ["notices","Announcements",Bell],
] as const

export function useSection(){
  const key=useSearchParams().get("teach")
  return sections.find(([id])=>id===key)??sections[0]
}

export function TeacherNavigation(){
  const [current]=useSection()
  const ordered=useOrdered(sections)
  const {setOpenMobile}=useSidebar()
  return <nav className="p-3" aria-label="Teacher portal">
    <p className="mb-3 px-2 text-xs font-semibold uppercase tracking-widest text-sidebar-foreground/80">Teacher portal</p>
    <SidebarMenu>{ordered.map(([id,label,Icon])=><SidebarMenuItem key={id}>
      <SidebarMenuButton asChild isActive={id===current} className="h-11 gap-3">
        <Link href={"/dashboard?teach="+id} onClick={()=>setOpenMobile(false)} aria-current={id===current?"page":undefined}>
          <Icon/>{label}
        </Link>
      </SidebarMenuButton>
    </SidebarMenuItem>)}</SidebarMenu>
  </nav>
}
