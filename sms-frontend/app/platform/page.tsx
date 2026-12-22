"use client"

import {useAppSelector} from "@/store/hooks"
import { AccessDirectory } from "@/components/access-directory"

export default function PlatformPage() {
  const platform = useAppSelector(state => state.auth.user?.role === "super_admin")
  if (!platform) return <div className="mx-auto max-w-lg space-y-4 p-8">
    <p>Only platform administrators can register schools. Contact your platform administrator for access.</p>
    <a className="text-primary underline" href="/dashboard">Return to dashboard</a>
  </div>

  return <AccessDirectory platform />
}
