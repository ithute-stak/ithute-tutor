'use client'

import * as React from 'react'

import { CalendarSettings } from "@/components/calendar-settings"
import { useAppDispatch } from '@/store/hooks'
import { SchoolFeeConfigurationRead } from '@/types/finance/schoolFeeConfiguration'

import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import Link from "next/link"
import { useSchoolWorkspace } from "@/provider/school_workspace_provider"
import { ReportDesign } from "@/components/report-review"
import {SchoolRecords} from "@/components/school-records"
import {Rollout} from "@/components/rollout"
import {DashboardStudio} from "@/components/dashboard-studio"
import {LeaveSettings} from "@/components/learner-leave"
import {Programmes} from "@/components/programmes"
import { SchoolRules } from "@/components/school-rules"
import { GraduationCap, ArrowUpRight, School, Users, BookOpen, CalendarDays, ClipboardList, FileText, Shield, Briefcase } from "lucide-react"
import { Plus } from 'lucide-react'

import {
    deleteSchoolFeeConfigurationThunk,
    fetchSchoolFeeConfigurations,
} from '@/store/features/thunks/finance/schoolFeeConfiguration/schoolFeeConfigurationThunk'

import { SchoolFeeConfigurationForm } from '@/app/(dashboard)/dashboard/settings/_components/schoolFeeConfigurationsForm'
import { FeeKpiCards } from '@/app/(dashboard)/dashboard/settings/_components/feeKPICard'
import { FeeConfigTable } from '@/app/(dashboard)/dashboard/settings/_components/feeConfigTable'
import {FeePlanDialog} from "@/app/(dashboard)/dashboard/settings/_components/feePlan";
import {useAppData} from "@/provider/dataProvider";


const tools = [
    ["Student admissions","Online intake, documents and placement","admissions",GraduationCap],
    ["School profile","Contact details and registration","school-profile",School],
    ["Academic structure","Grades, classes and subjects","setup",BookOpen],
    ["Timetable","Teaching periods and rooms","timetable",CalendarDays],
    ["Assessments","Exams, scores and weighting","exams",ClipboardList],
    ["Academic year-end","Promotion, graduation and rollover","year-end",GraduationCap],
    ["Report cards","Results and PDF reports","results",FileText],
    ["Teachers","Teaching staff and assignments","teachers",Users],
    ["Staff administration","Leave requests and expenses","administration",Briefcase],
    ["School access","Membership and permissions","access",Shield],
] as const

export default function SchoolConfigurations() {
    const {workspace,loading}=useSchoolWorkspace()
    if(!workspace) return <p className="p-6">{loading?"Loading school…":"Select a school to view its configuration."}</p>
    const manage=workspace.is_platform_admin || ["school_admin","principal","vice_principal"].includes(workspace.role)
    const finance=workspace.is_platform_admin || ["school_admin","principal","bursar","accountant"].includes(workspace.role)
    return <Workspace records={workspace.is_platform_admin||workspace.role==="school_admin"} key={workspace.school.id} id={workspace.school.id} name={workspace.school.name} manage={manage} finance={finance}/>
}

function Workspace({id,name,manage,finance,records}:{records:boolean,id:string,name:string,manage:boolean,finance:boolean}){
    const [hash,setHash]=React.useState("")
    React.useEffect(()=>{
        const sync=()=>setHash(location.hash.slice(1))
        sync()
        window.addEventListener("hashchange",sync)
        return ()=>window.removeEventListener("hashchange",sync)
    },[])
    const sections=[...(manage?[["overview","Overview"]]:[]),["calendar","Calendar"],
        ...(manage?[["rules","School rules"],["reports","Report cards"],["programmes","Programmes"],["leave","Attendance & leave"]]:[]),...(records?[["dashboards","Dashboards"],["records","School records"],["rollout","Rollout review"]]:[]),...(finance?[["fees","Fees & billing"]]:[])]
    const active=sections.some(([key])=>key===hash)?hash:sections[0][0]
    return <main className="mx-auto w-full max-w-7xl space-y-5 p-3 sm:p-6">
        <header className="ithute-cover rounded-2xl p-5 sm:p-7 text-white">
            <p className="break-words text-sm font-medium text-teal-100">{name}</p>
            <h1 className="mt-2 text-2xl font-bold tracking-tight sm:text-3xl">School Configurations</h1>
            <p className="mt-2 text-sm">Changes apply only to this school.</p>
        </header>
        <nav aria-label="School configuration sections" className="flex flex-wrap gap-1 rounded-xl border bg-card p-1.5">
            {sections.map(([key,label])=><Button key={key} asChild variant={key===active?"default":"ghost"}>
                <a href={"#"+key} aria-current={key===active?"page":undefined}>{label}</a>
            </Button>)}
        </nav>
        {active==="overview" && <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {tools.map(([label,detail,path,Icon])=><Link key={path} href={"/dashboard/"+path}
                className="tutor-panel group rounded-2xl border p-4 transition hover:border-primary/60 hover:shadow-md sm:p-5">
                <div className="mb-4 flex items-center justify-between text-primary"><span className="rounded-xl bg-secondary p-2.5"><Icon size={22}/></span><ArrowUpRight className="text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5" size={18}/></div>
                <h2 className="font-semibold">{label}</h2>
                <p className="mt-1 text-sm text-muted-foreground">{detail}</p>
            </Link>)}
        </div>}
        <div hidden={active!=="calendar"}><CalendarSettings/></div>
        {manage && <div hidden={active!=="rules"}><SchoolRules school={id} name={name}/></div>}
        {manage && <div hidden={active!=="reports"}><ReportDesign school={id} name={name}/></div>}
        {manage&&active==="leave"&&<LeaveSettings key={id} school={id}/>}
        {manage&&active==="programmes"&&<Programmes school={id}/> }
        {records&&active==="records"&&<SchoolRecords school={id}/>}
        {records&&active==="rollout"&&<Rollout key={id} school={id}/>}
        {records&&active==="dashboards"&&<DashboardStudio key={id} school={id}/>}
        {active==="fees" && <FeeSettings school={id}/>}
    </main>
}

function FeeSettings({school}:{school:string}) {
    const dispatch = useAppDispatch()

    const schoolFeeConfigs = useAppData().schoolFeeConfigs.filter(item=>item.school_id===school)

    const [createOpen, setCreateOpen] = React.useState(false)
    const [editOpen, setEditOpen] = React.useState(false)

    const [planOpen, setPlanOpen] = React.useState(false)
    const [selectedFeeConfigId, setSelectedFeeConfigId] = React.useState('')

    const [selected, setSelected] =
        React.useState<SchoolFeeConfigurationRead | null>(null)

    React.useEffect(() => {
        dispatch(fetchSchoolFeeConfigurations())
    }, [dispatch])

    const handleEdit = (item: SchoolFeeConfigurationRead) => {
        setSelected(item)
        setEditOpen(true)
    }

    const handleDelete = async (item: SchoolFeeConfigurationRead) => {
        await dispatch(deleteSchoolFeeConfigurationThunk(item.id))
        await dispatch(fetchSchoolFeeConfigurations())
    }

    const handleAddPlan = (item: SchoolFeeConfigurationRead) => {
        setSelectedFeeConfigId(item.id)
        setPlanOpen(true)
    }

    return (
        <div className="space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div><h2 className="text-xl font-semibold">Fees &amp; billing</h2>
                <p className="text-sm text-muted-foreground">Set billing dates, payment frequency and fee plans.</p></div>
                {!schoolFeeConfigs.length && <Button onClick={()=>setCreateOpen(true)}><Plus/>New Configuration</Button>}
            </div>
            {/* KPI */}
            <FeeKpiCards configurations={schoolFeeConfigs} />

            {/* TABLE */}
            <Card className="rounded-2xl border-0 shadow-sm p-3">
                <CardContent className="p-0">
                    <FeeConfigTable
                        configurations={schoolFeeConfigs}
                        onEdit={handleEdit}
                        onDelete={handleDelete}
                        onAddPlan={handleAddPlan}
                    />
                </CardContent>
            </Card>

            {/* CONFIG FORM */}
            <SchoolFeeConfigurationForm
                open={createOpen}
                onOpenChange={setCreateOpen}
                mode="create"
            />

            {selected && (
                <SchoolFeeConfigurationForm
                    open={editOpen}
                    onOpenChange={(open) => {
                        setEditOpen(open)
                        if (!open) setSelected(null)
                    }}
                    mode="edit"
                    initialData={selected}
                />
            )}

            {/* ✅ FEE PLAN DIALOG (NEW) */}
            <FeePlanDialog
                open={planOpen}
                onOpenChange={setPlanOpen}
                feeConfigId={selectedFeeConfigId}
                mode="create"
            />
        </div>
    )
}
