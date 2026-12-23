"use client"

import {useState} from "react"
import {useAppData} from "@/provider/dataProvider"
import {RecordTable} from "@/components/record-table"
import {Button} from "@/components/ui/button"
import type {SchoolFeeConfigurationRead as Config} from "@/types/finance/schoolFeeConfiguration"
import {FeeConfigActions} from "./feeConfigAction"
import {FeePlansExpanded} from "./feePlanExpanded"

interface Props {
  configurations:Config[]
  onEdit:(row:Config)=>void
  onDelete:(row:Config)=>void
  onAddPlan:(row:Config)=>void
}

export function FeeConfigTable({configurations,...actions}:Props){
  const [open,expand]=useState<string[]>([])
  const {schools}=useAppData()
  return <RecordTable name="Fee configurations" rows={configurations} rowKey={r=>r.id}
    expanded={r=>open.includes(r.id)&&<FeePlansExpanded feeConfigId={r.id}/>}
    columns={[
      {label:"School",value:r=>schools.find(s=>s.id===r.school_id)?.name},
      {label:"Structure",value:r=>r.fee_structure},
      {label:"Academic year",value:r=>r.year_start+" – "+r.year_end},
      {label:"Partial payments",value:r=>r.allow_partial_payments?"Enabled":"Disabled"},
      {label:"Late payments",value:r=>r.allow_late_payments?"Enabled":"Disabled"},
      {label:"Plans",render:r=><Button type="button" variant="outline" aria-expanded={open.includes(r.id)}
        onClick={()=>expand(ids=>ids.includes(r.id)?ids.filter(id=>id!==r.id):[...ids,r.id])}>
        {open.includes(r.id)?"Hide":"View"} plans</Button>},
      {label:"Actions",render:r=><FeeConfigActions item={r} {...actions}/>},
    ]}/>
}
