"use client"

import {Bell, BookOpen, CalendarDays, ChartColumn, ClipboardCheck, GraduationCap, Wallet} from "lucide-react"
import {useOrdered} from "./dashboard-home"
import Link from "next/link"
import {useSearchParams} from "next/navigation"
import {SidebarMenu, SidebarMenuButton, SidebarMenuItem, useSidebar} from "./ui/sidebar"

export const sections=[
  ["profile","Learner profile",GraduationCap],
  ["attendance","Attendance",ClipboardCheck],
  ["results","Results",ChartColumn],
  ["fees","Fee statement",Wallet],
  ["timetable","Timetable",CalendarDays],
  ["classwork","Classwork",BookOpen],
  ["notices","Announcements",Bell],
] as const

export function useSection(){
  const key=useSearchParams().get("family")
  return sections.find(([id])=>id===key)??sections[0]
}

export function ParentNavigation(){
  const [current]=useSection()
  const ordered=useOrdered(sections)
  const {setOpenMobile}=useSidebar()
  return <nav className="p-3" aria-label="Parent portal">
    <p className="mb-3 px-2 text-xs font-semibold uppercase tracking-widest text-sidebar-foreground/80">Parent portal</p>
    <SidebarMenu>{ordered.map(([id,label,Icon])=><SidebarMenuItem key={id}>
      <SidebarMenuButton asChild isActive={id===current} className="h-11 gap-3">
        <Link href={"/dashboard?family="+id} onClick={()=>setOpenMobile(false)} aria-current={id===current?"page":undefined}>
          <Icon/>{label}
        </Link>
      </SidebarMenuButton>
    </SidebarMenuItem>)}</SidebarMenu>
  </nav>
}
