"use client"

import {useEffect,useState} from "react"
import Link from "next/link"
import api from "@/lib/axios-setup"
import {config} from "./portal-controls"
import {SchoolTermPicker} from "./calendar-settings"
import {RecordTable} from "./record-table"
import {Button} from "./ui/button"
import {useAppData} from "@/provider/dataProvider"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import {useAppSelector} from "@/store/hooks"
import {calculateAge} from "@/lib/person_age"
import type {UserRead} from "@/types/user"
import type {AttendanceKPI} from "@/types/student_attendance"
import {getAttendanceKPI} from "@/api/person/student/attendance/actions"
import {StudentRegisterDialog} from "@/app/(dashboard)/dashboard/_components/_person/register_student"
import {TeacherRegisterDialog} from "@/app/(dashboard)/dashboard/_components/_person/register_teacher"
import StudentAttendanceDialog from "@/app/(dashboard)/dashboard/(student_management)/students/_components/student_attendance_register"

const fullName=({user}:{user:UserRead})=>[user.person?.first_name,user.person?.last_name].filter(Boolean).join(" ")||user.username

type Contact={teacher:string|null,email:string|null}

function useTeacherEmails(school?:string){
  const [contacts,setContacts]=useState<{school:string,emails:Map<string,string>}>()
  useEffect(()=>{
    if(!school)return
    const controller=new AbortController()
    api.get<{people:Contact[]}>("/api/workspace/users",{...config(school),signal:controller.signal})
      .then(({data})=>{
        if(controller.signal.aborted)return
        const emails=new Map<string,string>()
        for(const person of data.people){
          if(person.teacher && person.email)emails.set(person.teacher,person.email)
        }
        setContacts({school,emails})
      })
      .catch(()=>{if(!controller.signal.aborted)setContacts(undefined)})
    return ()=>controller.abort()
  },[school])
  return school && contacts?.school===school ? contacts.emails : undefined
}

function Overview({count}:{count:number}){
  const [stats,set]=useState<AttendanceKPI>()
  useEffect(()=>{
    let active=true
    getAttendanceKPI().then(result=>{if(active)set(result)}).catch(()=>{if(active)set(undefined)})
    return ()=>{active=false}
  },[])
  return <dl className="grid grid-cols-2 gap-3 xl:grid-cols-4">
    {[["Students",count],["Attendance",stats?.summary?stats.summary.attendance_rate+"%":"—"],
      ["Present",stats?.summary?.present],["Absent",stats?.summary?.absent]].map(([label,value])=>
      <div key={label} className="rounded-xl border bg-card px-4 py-3">
        <dt className="text-sm text-muted-foreground">{label}</dt>
        <dd className="mt-1 text-2xl font-semibold tabular-nums">{value??"—"}</dd>
      </div>)}
  </dl>
}

export function PeopleDirectory({teachersOnly=false,overview=false}:{teachersOnly?:boolean;overview?:boolean}){
  const {workspace}=useSchoolWorkspace()
  const {students,teachers,classes,grade}=useAppData()
  const {loading,error}=useAppSelector(s=>teachersOnly?s.teacher:s.students)
  const admin=workspace?.is_platform_admin||workspace?.role==="school_admin"
  const emails=useTeacherEmails(teachersOnly && admin ? workspace?.school.id : undefined)
  if(!workspace)return null
  const manage=admin||["principal","vice_principal",...(teachersOnly?["hr_manager"]:["registrar","admissions_officer"])].includes(workspace.role)
  const grades=new Map(grade.map(g=>[g.id,g.name.replace(/^Grade-/,"Grade ")]))
  const rooms=new Map(classes.map(c=>[c.id,[grades.get(c.grade_id),c.name].filter(Boolean).join(" · ")]))
  const records=teachersOnly?teachers:students
  return <main className="space-y-4">
    <header className="ithute-cover flex flex-wrap items-center justify-between gap-4 rounded-2xl p-5 text-white">
      <div><p className="text-sm text-ithute-mint">{workspace.school.name}</p>
        <h1 className="mt-1 text-2xl font-bold">{teachersOnly?"Teachers":"Students"}</h1>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-foreground">
        {!teachersOnly&&<Button asChild variant="secondary"><Link href="/dashboard/students/attendance">Class register</Link></Button>}
        {admin&&<Button asChild variant="secondary"><Link href="/dashboard/access">User management</Link></Button>}
        {manage&&(teachersOnly?<TeacherRegisterDialog/>:<StudentRegisterDialog/>)}
      </div>
    </header>
    {overview&&<Overview count={students.length}/>}
    <section className="tutor-panel min-w-0 rounded-2xl border px-3 pt-4 sm:px-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">{teachersOnly?"Teacher":"Student"} directory</h2>
        <div className="flex min-w-0 flex-wrap items-center gap-2 text-sm">
          {overview&&<StudentAttendanceDialog/>}
          <SchoolTermPicker/>
        </div>
      </div>
      {loading&&!records.length?<p role="status" className="py-5">Loading records…</p>:
        error&&!records.length?<p role="alert" className="py-5">Could not load this directory. Check your access and refresh.</p>:
        teachersOnly?<RecordTable name="Teachers" rows={teachers} rowKey={r=>r.id} columns={[
          {label:"Teacher",value:fullName},
          {label:"Email",value:r=>emails?.get(r.id) ??
            (r.user.email?.endsWith("@local.tutor.ithute.co.ls") ? null : r.user.email)},
          {label:"Role",value:r=>r.user.role?.replaceAll("_"," "),filter:true},
        ]}/>:<RecordTable name="Students" rows={students} rowKey={r=>r.id} columns={[
          {label:"Admission no.",value:r=>r.admission_number},
          {label:"Student",value:fullName},
          {label:"Class",value:r=>r.class_id?rooms.get(r.class_id)||"Unavailable":"Unassigned",filter:true},
          {label:"Gender",value:r=>r.user.person?.gender,filter:true},
          {label:"Nationality",value:r=>r.user.person?.nationality,filter:true},
          {label:"Age",value:r=>r.user.person?.date_of_birth?calculateAge(r.user.person.date_of_birth):null},
        ]}/>}
    </section>
  </main>
}
