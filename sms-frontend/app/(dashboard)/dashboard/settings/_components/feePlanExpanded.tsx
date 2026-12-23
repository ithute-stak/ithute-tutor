"use client"

import {useAppData} from "@/provider/dataProvider"
import {RecordTable} from "@/components/record-table"

export function FeePlansExpanded({feeConfigId}:{feeConfigId:string}){
  const {grade,feePlans}=useAppData()
  return <section className="min-w-0 bg-card p-2">
    <h3 className="font-semibold">Fee plans</h3>
    <RecordTable name="Fee plans" rowKey={p=>p.id} rows={feePlans.filter(p=>p.feeConfig_id===feeConfigId)} columns={[
      {label:"Grade",value:p=>grade.find(g=>g.id===p.grade_id)?.name},
      {label:"Plan",value:p=>p.name},
      {label:"Q1",value:p=>p.first_quarter},
      {label:"Q2",value:p=>p.second_quarter},
      {label:"Q3",value:p=>p.third_quarter},
      {label:"Q4",value:p=>p.fourth_quarter},
      {label:"Total",value:p=>[p.first_quarter,p.second_quarter,p.third_quarter,p.fourth_quarter].reduce((n,v)=>n+Number(v),0)},
    ]}/>
  </section>
}
