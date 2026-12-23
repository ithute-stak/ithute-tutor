"use client"

import {UserManagement} from "@/components/user-management"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"

export default function AccessPage(){
  const {workspace}=useSchoolWorkspace()
  if(!workspace)return null
  if(workspace.role!=="school_admin"&&!workspace.is_platform_admin)return <p className="p-6">School administrator access required.</p>
  return <UserManagement key={workspace.school.id} id={workspace.school.id} school={workspace.school.name}/>
}
