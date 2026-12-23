"use client"

import { useSchoolWorkspace } from "@/provider/school_workspace_provider"

import * as React from "react"
import { useAppDispatch, useAppSelector } from "@/store/hooks"
import { toast } from "sonner"

import {
    Dialog,
    DialogFooter,
    DialogTrigger,
} from "@/components/ui/dialog"

import { RegistrationDialog } from "./registration-dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Button } from "@/components/ui/button"

import { Plus } from "lucide-react"

import { TeacherCreate } from "@/types/teacher"
import { createTeacherThunk } from "@/store/features/thunks/teacherThunks"
import { GenderEnum, UserRole } from "@/types/shared.primitive"

export function TeacherRegisterDialog() {
    const { workspace } = useSchoolWorkspace()
    const dispatch = useAppDispatch()
    const { loading } = useAppSelector((state) => state.teacher)

    const [open, setOpen] = React.useState(false)

    const teacherForm = React.useCallback((): TeacherCreate => ({
        school_id: "",
        user: {
            username: "",
            email: "",
            password: "",
            role: UserRole.teacher,
            school_id: "",
            person: {
                first_name: "",
                last_name: "",
                gender: GenderEnum.female,
                date_of_birth: "",
                nationality: "",
                national_id: "",
            },
        },
    }), [])

    const [form, setForm] = React.useState<TeacherCreate>(teacherForm)

    /* =========================
       SAFE UPDATERS
    ========================= */
    const setUser = <K extends keyof TeacherCreate["user"]>(
        key: K,
        value: TeacherCreate["user"][K]
    ) => {
        setForm((prev) => ({
            ...prev,
            user: { ...prev.user, [key]: value },
        }))
    }

    const setPerson = <K extends keyof TeacherCreate["user"]["person"]>(
        key: K,
        value: TeacherCreate["user"]["person"][K]
    ) => {
        setForm((prev) => ({
            ...prev,
            user: {
                ...prev.user,
                person: { ...prev.user.person, [key]: value },
            },
        }))
    }


    /* =========================
       SUBMIT
    ========================= */
    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault()

        if (!workspace) return
        const school_id = workspace.school.id
        const res = await dispatch(createTeacherThunk({...form, school_id, user: {...form.user, school_id}}))

        if (createTeacherThunk.fulfilled.match(res)) {
            toast.success("Teacher created successfully")
            setOpen(false)
        } else {
            toast.error("Failed to create teacher")
        }
    }

    return (
        <Dialog open={open} onOpenChange={setOpen}>
            <DialogTrigger asChild>
                <Button className="rounded-xl px-5">
                    <Plus className="size-4" /> Add teacher
                </Button>
            </DialogTrigger>

            <RegistrationDialog title="Teacher registration">
                <form onSubmit={handleSubmit} className="space-y-5">

                    {/* ================= SCHOOL ================= */}
                    <div className="space-y-2">
                        <Label>School</Label>

                        <p>{workspace?.school.name}</p>
                    </div>

                    {/* ================= USER INFO ================= */}
                    <div className="space-y-4">
                        <h3 className="font-medium text-sm text-muted-foreground">
                            Account Details
                        </h3>

                        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                            <div className="space-y-1">
                                <Label htmlFor="teacher-username">Username</Label>
                                <Input id="teacher-username"
                                    value={form.user.username}
                                    onChange={(e) =>
                                        setUser("username", e.target.value)
                                    }
                                />
                            </div>

                            <div className="space-y-1">
                                <Label htmlFor="teacher-email">Email</Label>
                                <Input id="teacher-email" type="email"
                                    value={form.user.email}
                                    onChange={(e) =>
                                        setUser("email", e.target.value)
                                    }
                                />
                            </div>

                            <div className="sm:col-span-2 space-y-1">
                                <Label htmlFor="teacher-password">Password</Label>
                                <Input id="teacher-password"
                                    type="password"
                                    value={form.user.password}
                                    onChange={(e) =>
                                        setUser("password", e.target.value)
                                    }
                                />
                            </div>
                        </div>
                    </div>

                    {/* ================= PERSON INFO ================= */}
                    <div className="space-y-4">
                        <h3 className="font-medium text-sm text-muted-foreground">
                            Personal Details
                        </h3>

                        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">

                            <div className="space-y-1">
                                <Label htmlFor="teacher-first-name">First Name</Label>
                                <Input id="teacher-first-name"
                                    value={form.user.person.first_name}
                                    onChange={(e) =>
                                        setPerson("first_name", e.target.value)
                                    }
                                />
                            </div>

                            <div className="space-y-1">
                                <Label htmlFor="teacher-last-name">Last Name</Label>
                                <Input id="teacher-last-name"
                                    value={form.user.person.last_name}
                                    onChange={(e) =>
                                        setPerson("last_name", e.target.value)
                                    }
                                />
                            </div>

                            <div className="space-y-1">
                                <Label htmlFor="teacher-date-of-birth">Date of Birth</Label>
                                <Input id="teacher-date-of-birth"
                                    type="date"
                                    value={form.user.person.date_of_birth}
                                    onChange={(e) =>
                                        setPerson("date_of_birth", e.target.value)
                                    }
                                />
                            </div>

                            <div className="space-y-1">
                                <Label htmlFor="teacher-nationality">Nationality</Label>
                                <Input id="teacher-nationality"
                                    value={form.user.person.nationality}
                                    onChange={(e) =>
                                        setPerson("nationality", e.target.value)
                                    }
                                />
                            </div>

                            {/* ✅ NEW FIELD */}
                            <div className="sm:col-span-2 space-y-1">
                                <Label htmlFor="teacher-national-id">National ID</Label>
                                <Input id="teacher-national-id"
                                    value={form.user.person.national_id??""}
                                    onChange={(e) =>
                                        setPerson("national_id", e.target.value)
                                    }
                                    placeholder="e.g. 123456789"
                                />
                            </div>
                        </div>
                    </div>

                    {/* ================= SUBMIT ================= */}
                    <DialogFooter className="mx-0 mb-0 flex-wrap rounded-xl">
                        <Button
                            type="submit"
                            disabled={loading}
                            className="w-full rounded-xl"
                        >
                            {loading ? "Creating..." : "Create Teacher"}
                        </Button>
                    </DialogFooter>
                </form>
            </RegistrationDialog>
        </Dialog>
    )
}