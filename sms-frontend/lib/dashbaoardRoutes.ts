import { UserRole } from "@/types/shared.primitive"

export const getDashboardRoute = (role: UserRole): string =>
    role === UserRole.super_admin ? "/platform" : "/dashboard"
