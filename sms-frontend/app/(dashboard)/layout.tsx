import {DashboardProvider} from "@/components/dashboard-home"
import {Experience,MobileSpacer} from "@/components/portal-experience"
import React from "react";
import {StaffTraining} from "@/components/staff-training"

import {SidebarInset, SidebarProvider} from "@/components/ui/sidebar";
import {AppSidebar} from "@/components/app-sidebar";
import {SiteHeader} from "@/components/site-header";
import {SchoolWorkspaceProvider} from "@/provider/school_workspace_provider";
import {SchoolWorkspaceGate} from "@/components/school-workspace-gate";

interface DashboardLayoutProps {
    children: React.ReactNode;
}

export default function DashboardLayout({children}: Readonly<DashboardLayoutProps>) {
    return (
        <SchoolWorkspaceProvider>
            <SidebarProvider
                style={
                    {
                        "--sidebar-width": "calc(var(--spacing) * 72)",
                        "--header-height": "calc(var(--spacing) * 16)",
                    } as React.CSSProperties
                }
            >
                <DashboardProvider><Experience>
                <AppSidebar/>
                <SidebarInset className="min-w-0">
                    <SiteHeader/>
                    <StaffTraining/>
                    <SchoolWorkspaceGate>
                        <div className="flex flex-1 flex-col">
                            <div className="@container/main flex flex-1 flex-col gap-2">
                                <div className="tutor-content flex w-full min-w-0 flex-col gap-4 p-3 sm:p-4 lg:px-6 lg:py-5">
                                    {children}
                                </div>
                            </div>
                        </div>
                    </SchoolWorkspaceGate>
                    <MobileSpacer/>
                </SidebarInset>
                </Experience></DashboardProvider>
            </SidebarProvider>
        </SchoolWorkspaceProvider>
    );
}
