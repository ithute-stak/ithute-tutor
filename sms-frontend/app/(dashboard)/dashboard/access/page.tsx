"use client"

import { AccessDirectory } from "@/components/access-directory"
import { useSchoolWorkspace } from "@/provider/school_workspace_provider"

export default function StaffPage() {
  const { workspace } = useSchoolWorkspace()
  if (!workspace) return null
  return <AccessDirectory key={workspace.school.id} schoolId={workspace.school.id} />
}
