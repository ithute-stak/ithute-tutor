"use client"

import * as React from "react"
import {StudentNavigation} from "./student-navigation"
import {TeacherNavigation} from "./teacher-navigation"
import {ParentNavigation} from "./parent-navigation"
import {management,useDashboard} from "./dashboard-home"
import {useSidebar} from "./ui/sidebar"
import { NavMain } from "@/components/nav-main"
import { ChartNoAxesCombined, ShieldCheck } from "lucide-react"
import { NavUser } from "@/components/nav-user"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
} from "@/components/ui/sidebar"
import Image from "next/image"
import Link from "next/link";
import {useAppSelector} from "@/store/hooks";
import {sidebarData} from "@/components/sidebar_data";
import {useSchoolWorkspace} from "@/provider/school_workspace_provider";

export function AppSidebar({ ...props }: React.ComponentProps<typeof Sidebar>) {
  const { user } = useAppSelector((state) => state.auth);
  const { workspace, loading } = useSchoolWorkspace();
  const learner = workspace?.role==="student" || workspace?.role==="prefect"
  const teacher = workspace?.role==="teacher" || workspace?.role==="class_teacher"
  const family = workspace?.role==="parent" || workspace?.role==="guardian"
  const {view}=useDashboard()
  const {setOpenMobile}=useSidebar()
  const pins=view?.audience==="admin"?view.pins.flatMap(k=>management.filter(([id])=>id===k)):[]
  const data = sidebarData(user)
  if (workspace && (workspace.is_platform_admin || ["school_admin","principal","vice_principal"].includes(workspace.role))) {
    data.navMain.find(item=>item.title==="Assessments & Results")?.items?.push({title:"Report monitoring",url:"/dashboard/report-monitor",icon:<ChartNoAxesCombined/>})
  }
  if (workspace?.role === "school_admin" || workspace?.is_platform_admin) {
    data.navMain.splice(1,0,{title: "User management", url: "/dashboard/access", icon: <ShieldCheck />})
  }
  if (user?.role === "super_admin") {
    data.navMain.unshift({title: "School directory", url: "/platform", icon: <ShieldCheck />})
  }
  const schoolName = workspace?.school.name ?? "Ithute Tutor"
  const schoolInitial = schoolName.slice(0, 1).toUpperCase()

  return (
    <Sidebar collapsible="offcanvas" role="navigation" aria-label="Tutor workspace" {...props}>
      <SidebarHeader className="border-b border-sidebar-border py-4">
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton
              asChild
              className="data-[slot=sidebar-menu-button]:h-auto data-[slot=sidebar-menu-button]:p-2!"
            >
              <Link href="/dashboard" className="items-center gap-3">
                <div
                  className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-white text-sm font-bold text-sidebar-primary-foreground"
                  style={workspace?.school.primary_color ? {
                    backgroundColor: workspace.school.primary_color,
                    color: "white",
                  } : undefined}
                >
                  {workspace?.school.primary_color ? schoolInitial : <Image src="/logo.png" width={36} height={36} alt="" unoptimized className="rounded-xl" />}
                </div>
                <div className="min-w-0 flex-1 leading-tight">
                  <div className="truncate text-sm font-semibold">{schoolName}</div>
                  <div className="truncate mt-1 text-xs text-sidebar-primary">
                    Ithute Tutor
                  </div>
                </div>
              </Link>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        {!loading && workspace && ((family || teacher || learner) ?
          <React.Suspense>{learner?<StudentNavigation/>:teacher?<TeacherNavigation/>:<ParentNavigation/>}</React.Suspense> : <>
        {!!pins.length&&<nav aria-label="Pinned pages" className="px-4 pt-3">
          <p className="text-xs font-semibold tracking-wide text-sidebar-primary">Pinned</p>
          {pins.map(([key,label,Icon])=><Link key={key} href={"/dashboard/"+key} onClick={()=>setOpenMobile(false)}
            className="flex min-h-11 items-center gap-2 text-sm hover:underline"><Icon size={16}/>{label}</Link>)}
        </nav>}
        <NavMain items={[...data.navMain,...data.navSecondary]} />
        </>)}
      </SidebarContent>
      <SidebarFooter className="border-t border-sidebar-border">
        {family || teacher || learner ? <span className="truncate px-2 text-sm">{data.user.email}</span> : <NavUser user={data.user} />}
      </SidebarFooter>
    </Sidebar>
  )
}
