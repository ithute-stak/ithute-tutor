"use client"

import React, { createContext, useContext, useEffect, useMemo } from "react"

import { useAppDispatch, useAppSelector } from "@/store/hooks"
import { StudentRead } from "@/types/student"
import { fetchStudentsThunk } from "@/store/features/thunks/studentThunks"
import { getClassesThunk } from "@/store/features/thunks/classThunks"
import { ClassResponse } from "@/types/classes"
import { fetchTeachersThunk } from "@/store/features/thunks/teacherThunks"
import { TeacherRead } from "@/types/teacher"
import { SchoolResponse } from "@/types/school"
import { getSchoolsThunk } from "@/store/features/thunks/schoolThunks"
import { GradeResponse } from "@/types/grade"
import { getGradesThunk } from "@/store/features/thunks/gradeThunks"
import { FeePlanRead } from "@/types/finance/feePlan"
import { fetchFeePlans } from "@/store/features/thunks/finance/feePlan"
import { SchoolFeeConfigurationRead } from "@/types/finance/schoolFeeConfiguration"
import { fetchSchoolFeeConfigurations } from "@/store/features/thunks/finance/schoolFeeConfiguration/schoolFeeConfigurationThunk"
import { WebSocketProvider } from "@/provider/websocket_provider"
import { NotificationProvider } from "@/provider/notification_provider"

/*
 * IMPORTANT TENANT RULE
 * ---------------------
 * Do not filter operational data with auth.user.school_id here. That field is
 * only a legacy compatibility bridge and is not the selected school for a
 * multi-school user. All collection APIs are already scoped by the server's
 * verified active SchoolContext. School switching performs a hard reload, so
 * Redux state is rebuilt from the newly selected workspace.
 */

type AppDataContextType = {
    students: StudentRead[]
    classes: ClassResponse[]
    teachers: TeacherRead[]
    schools: SchoolResponse[]
    grade: GradeResponse[]
    feePlans: FeePlanRead[]
    schoolFeeConfigs: SchoolFeeConfigurationRead[]
}

const AppDataContext = createContext<AppDataContextType | null>(null)

// Mount after workspace selection. A global account role cannot determine
// which directories the user can open in a particular school.
export function SchoolCollections({ role }: { role: string }) {
    const dispatch = useAppDispatch()
    useEffect(() => {
        if (["student", "parent", "guardian", "prefect"].includes(role)) return
        const leadership = ["super_admin", "school_admin", "principal", "vice_principal"].includes(role)
        const academic = leadership || ["teacher", "class_teacher", "registrar"].includes(role)
        const finance = leadership || ["bursar", "accountant", "cashier"].includes(role)
        if (academic || finance || role === "admissions_officer") dispatch(fetchStudentsThunk())
        if (academic || role === "hr_manager") dispatch(fetchTeachersThunk())
        if (finance) {
            dispatch(fetchFeePlans())
            dispatch(fetchSchoolFeeConfigurations())
        }
        dispatch(getClassesThunk())
        dispatch(getSchoolsThunk())
        dispatch(getGradesThunk())
    }, [dispatch, role])
    return null
}

export function AppDataProvider({ children }: { children: React.ReactNode }) {
    const user = useAppSelector((state) => state.auth.user)

    const students = useAppSelector((state) => state.students.students)
    const classes = useAppSelector((state) => state.class.classes)
    const teachers = useAppSelector((state) => state.teacher.teachers)
    const schools = useAppSelector((state) => state.schools.schools)
    const grade = useAppSelector((state) => state.grade.grades)
    const feePlans = useAppSelector((state) => state.feePlan.feePlans)
    const schoolFeeConfigs = useAppSelector((state) => state.schoolFeeConfiguration.configurations)

    const value = useMemo(
        () => ({ students, classes, teachers, schools, grade, feePlans, schoolFeeConfigs }),
        [students, classes, teachers, schools, grade, feePlans, schoolFeeConfigs],
    )

    const content = user ? (
        <WebSocketProvider>
            <NotificationProvider>{children}</NotificationProvider>
        </WebSocketProvider>
    ) : children

    return <AppDataContext.Provider value={value}>{content}</AppDataContext.Provider>
}

export function useAppData() {
    const context = useContext(AppDataContext)
    if (!context) throw new Error("useAppData must be used inside AppDataProvider")
    return context
}
