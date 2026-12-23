import React from "react";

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
                <AppSidebar/>
                <SidebarInset className="min-w-0">
                    <SiteHeader/>
                    <SchoolWorkspaceGate>
                        <div className="flex flex-1 flex-col">
                            <div className="@container/main flex flex-1 flex-col gap-2">
                                <div className="tutor-content mx-auto flex w-full min-w-0 max-w-[1480px] flex-col gap-4 px-4 py-5 sm:p-6 xl:p-8">
                                    {children}
                                </div>
                            </div>
                        </div>
                    </SchoolWorkspaceGate>
                </SidebarInset>
            </SidebarProvider>
        </SchoolWorkspaceProvider>
    );
}
