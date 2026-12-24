"use client"
import {PaymentOperations} from "@/components/payment-operations"
import {InvoiceAccess} from "@/components/invoice-access"
import {Billing} from "@/components/billing"
import {FeePlanning} from "@/components/fee-planning"

import { FormDialog } from "@/components/ui/form-dialog"
import { TaskViews } from "@/components/task-views"
import { useSearchParams } from "next/navigation"
import { Suspense, useEffect, useState, type FormEvent } from "react"
import { toast } from "sonner"
import api from "@/lib/axios-setup"
import { useSchoolWorkspace } from "@/provider/school_workspace_provider"
import { failure } from "@/components/school-services"
import { SchoolDownload } from "@/components/school-download"
import { Input } from "@/components/ui/input"
import { Button } from "@/components/ui/button"

type Item = {id:string;name:string}
type Account = Item & {grade?:string}
type Value = string|number
type Line = {id:string;employee_id?:string;student_id?:string;amount_paid:Value;balance:Value;amount_due:Value;
  amount:Value;net_salary:Value;invoice_number:string;quarter:string;payment_number:string;reference:string;
  payroll_month:string;payroll_year:number;status:string;period_start:string;payment_method:string}
type Config = {id:string;year_start:string;year_end:string;fee_structure:string;allow_partial_payments:boolean;allow_late_payments:boolean}
type Salary = {id:string;employee_id:string} & Record<string,Value>
type Ledger = {learners?:Account[];employees?:Account[];salaries?:Salary[];credits:Line[];payments:Line[];
  invoices?:Line[];payrolls?:Line[];config?:Config;grades?:Item[];plans?:(Item & {grade_id:string} & Record<string,Value>)[]}
const select = "block w-full rounded-md border bg-background p-2"
const panel = "space-y-4 rounded-xl border bg-card p-5"
const fields = "grid gap-3 sm:grid-cols-2 lg:grid-cols-3"
const quarters = ["first_quarter","second_quarter","third_quarter","fourth_quarter"]
const payFields = ["basic_salary","housing_allowance","transport_allowance","medical_allowance","overtime_allowance","other_allowance","tax_percentage","pension_percentage"]

function amounts(names:string[],initial?:Record<string,Value>){
  return names.map(key=><label key={key} className="capitalize">{key.replaceAll("_"," ")}
    <Input name={key} type="number" required min="0" step="0.01" max={key.includes("percentage")?100:9999999999.99} defaultValue={initial?.[key]??0}/></label>)
}

function LedgerView({id,role,pay,currency}:{id:string;role:string;pay:boolean;currency:string}){
  const [data,load] = useState<Ledger>()
  const [target,choose] = useState("")
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState("")
  const [revision,refresh] = useState(0)
  const base = pay?"/finance/payroll":"/finance/fees"
  const money = (value:Value)=>currency+" "+Number(value).toLocaleString("en-GB",{minimumFractionDigits:2,maximumFractionDigits:2})
  useEffect(()=>{
    const controller=new AbortController()
    api.get<Ledger>("/api"+base,{headers:{"X-School-ID":id},signal:controller.signal}).then(({data})=>{
      if(!controller.signal.aborted) load(data)
    }).catch(e=>{if(!controller.signal.aborted)setError(failure(e))})
    return ()=>controller.abort()
  },[base,id,revision])
  async function post(path:string,body:object,method="post"){
    if(busy) return
    setBusy(true)
    setError("")
    try {
      await api.request({method,url:"/api"+path,data:body,headers:{"X-School-ID":id}})
      toast.success("Saved")
      load(undefined)
      refresh(v=>v+1)
    } catch(e){setError(failure(e));toast.error(failure(e))}
    finally{setBusy(false)}
  }
  function values(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    return Object.fromEntries(new FormData(e.currentTarget))
  }
  if(!data) return error?<p role="alert">{error}</p>:<p>Loading accounts…</p>
  const accounts = data.employees??data.learners??[]
  const person = accounts.find(a=>a.id===target)
  const config = data.config
  const salary = data.salaries?.find(s=>s.employee_id===target)
  const rows = data.payrolls??data.invoices??[]
  const matches = (r:Line)=>(r.employee_id??r.student_id)===target
  const entries=rows.filter(matches)
  const total=(items:Line[],key:"amount_paid"|"balance"|"amount")=>money(items.reduce((n,r)=>n+Math.round(Number(r[key])*100),0)/100)
  const grades=data.grades?.filter(g=>!data.plans?.some(p=>p.grade_id===g.id))
  return <fieldset disabled={busy} className="min-w-0 space-y-5 text-sm">
    {error&&<p role="alert" className="text-red-600">{error}</p>}
    <div className="grid gap-3 rounded-xl ithute-cover p-5 text-white sm:grid-cols-3">
      {[["Recorded payments",total(data.payments,"amount_paid")],["Total outstanding",total(rows,"balance")],["Available credit",total(data.credits,"amount")]].map(([k,v])=>
        <div key={k}><p className="text-white/85">{k}</p><p className="mt-1 text-xl font-semibold">{v}</p></div>)}
    </div>
    {!pay&&role!=="cashier"&&<details className={panel} open={!config}>
      <summary className="cursor-pointer font-semibold">Billing period and grade fees</summary>
      <FormDialog title="Billing period" busy={busy} feedback={error}><form onSubmit={e=>{
        const v=values(e)
        void post("/school-fee-configurations/"+(config?.id??""),{...v,...(!config?{school_id:id}:{}),
          allow_partial_payments:!!v.allow_partial_payments,allow_late_payments:!!v.allow_late_payments},config?"put":"post")
      }} className={fields}>
        <label>From<Input required type="date" name="year_start" defaultValue={config?.year_start}/></label>
        <label>Through<Input required type="date" name="year_end" defaultValue={config?.year_end}/></label>
        <label>Frequency<select className={select} name="fee_structure" defaultValue={config?.fee_structure}>
          {["quarterly","annual","monthly"].map(f=><option key={f}>{f}</option>)}</select></label>
        <label><input name="allow_partial_payments" type="checkbox" defaultChecked={config?.allow_partial_payments??true}/> Allow partial payments</label>
        <label><input name="allow_late_payments" type="checkbox" defaultChecked={config?.allow_late_payments??true}/> Allow late payments</label>
        <Button>Save billing period</Button>
      </form></FormDialog>
      {config&&<p>Annual billing combines all quarters. Monthly billing splits each quarter across three months. Existing invoices keep their original amounts.</p>}
      {data.plans?.map(p=><details key={p.id} className="space-y-3">
        <summary className="cursor-pointer">{data.grades?.find(g=>g.id===p.grade_id)?.name} · {p.name} · {money(quarters.reduce((sum,k)=>sum+Math.round(Number(p[k])*100),0)/100)}</summary>
        <FormDialog title={"Edit "+p.name} busy={busy} feedback={error}><form className={fields} onSubmit={e=>void post("/fee-plans/"+p.id,values(e),"put")}>
          <label>Plan name<Input name="name" required defaultValue={p.name}/></label>
          {amounts(quarters,p)}<Button>Update future fees</Button>
        </form></FormDialog>
      </details>)}
      {config&&!!grades?.length&&<FormDialog title="Create grade plan" busy={busy} feedback={error}><form className={fields} onSubmit={e=>void post("/fee-plans/",{...values(e),feeConfig_id:config.id})}>
        <label>Grade<select name="grade_id" required className={select}>{grades.map(g=><option key={g.id} value={g.id}>{g.name}</option>)}</select></label>
        <label>Plan name<Input required name="name"/></label>
        {amounts(quarters)}<Button>Create grade plan</Button>
      </form></FormDialog>}
    </details>}
    <label className="block font-medium">{pay?"Employee":"Learner"}
      <select className={select} value={target} onChange={e=>{choose(e.target.value);setError("")}}>
        <option value="">Select an account</option>{accounts.map(a=><option key={a.id} value={a.id}>{a.name}</option>)}
      </select>
    </label>
    {!accounts.length&&<p>No eligible accounts in this school.</p>}
    {person&&<div className="space-y-5" key={target}>
      <TaskViews label="Account tasks" tasks={[
        { label: "Statements", icon: "document", content: <>
          <section className={panel}>
            <h2 className="text-lg font-semibold">{pay?"Payroll":"Invoices"} · {total(entries,"balance")} outstanding</h2>
            {pay?<FormDialog title="Pay period" busy={busy} feedback={error}><form className="flex flex-wrap items-end gap-3" onSubmit={e=>{
              const [payroll_year,payroll_month]=String(values(e).month).split("-")
              void post("/employee-payrolls/generate",{employee_id:target,payroll_year,payroll_month})
            }}><label>Pay period<Input type="month" name="month" required/></label><Button disabled={!salary}>Generate payroll</Button></form></FormDialog>:
              role!=="cashier"&&<Button disabled={!config} onClick={()=>{if(window.confirm("Issue the configured fees for "+person.name+"?")) void post(base+"/"+target+"/bill",{})}}>Issue invoices</Button>}
            {entries.map(r=><div className="flex flex-wrap items-center gap-3 border-t pt-3" key={r.id}>
              <div className="min-w-40 flex-1"><p>{pay?r.payroll_year+" / "+r.payroll_month:r.invoice_number+" · "+(r.quarter||r.period_start)}</p>
                <p className="text-muted-foreground">{money(pay?r.net_salary:r.amount_due)} · {r.status}</p></div>
              <p>{money(r.balance)} due</p>{pay&&<SchoolDownload url={base+"/"+r.id+"/payslip"} label="Payslip" filename={"payslip-"+r.id}/>}
            </div>)}
            <p>Credit · {total(data.credits.filter(matches),"amount")}</p>
          </section>
        </> },
        { label: "Record payment", icon: "add", dialog: true, busy, feedback: error, available: Boolean(role!=="hr_manager"), content: <>
          {role!=="hr_manager"&&<section className={panel}>
            <h2 className="text-lg font-semibold">Record a completed payment</h2>
            <p>Applies to the oldest unpaid items first. Any excess becomes credit. No funds are sent.</p>
            <form className={fields} onSubmit={e=>{
              const v=values(e)
              if(window.confirm("Record "+money(String(v.amount_paid))+" for "+person.name+"?"))
                void post(pay?"/employee-payments/pay":"/student-fee-payments/create-student-fee-payment",
                  {...v,[pay?"employee_id":"student_id"]:target})
            }}>
              <label>Amount<Input name="amount_paid" required min="0.01" step="0.01" type="number"/></label>
              <label>Method<select name="payment_method" className={select}><option>Cash</option><option>Bank transfer</option><option>Mobile money</option></select></label>
              <label>Unique reference<Input name="reference" required maxLength={28}/></label>
              <Button disabled={!entries.length}>Record payment</Button>
            </form>
          </section>}
        </> },
        { label: "Payment history", icon: "list", content: <>
          {!data.payments.some(matches)&&<p>No payments recorded for this account.</p>}
          {data.payments.filter(matches).map(p=><div key={p.id} className="flex flex-wrap items-center gap-3 border-b pb-3">
            <p className="flex-1">{p.payment_number} · {p.payment_method} · {p.reference}</p><strong>{money(p.amount_paid)}</strong>
            {!pay&&<SchoolDownload url={"/student-fee-payments/"+p.id+"/receipt"} label="Receipt" filename={p.payment_number}/>}
          </div>)}
        </> },
        { label: "Salary and deductions", icon: "settings", dialog: true, busy, feedback: error, available: Boolean(pay&&role!=="accountant"), content: <>
          {pay&&role!=="accountant"&&<section className={panel}>
            <h2 className="font-semibold">Salary and deductions</h2>
            <p>Enter school-approved percentages of gross pay. These settings apply to future payroll records.</p>
            <form className={fields} onSubmit={e=>void post(base+"/"+target+"/salary",{...values(e),expected:salary?.id??null},"put")}>
              {amounts(payFields,salary)}<Button>Save salary</Button>
            </form>
          </section>}
        </> },
      ]}/>
    </div>}
  </fieldset>
}

export default function FinancePage(){
  return <Suspense fallback={<p>Loading finance…</p>}><FinanceTabs/></Suspense>
}

function FinanceTabs(){
  const params=useSearchParams()
  return <Finance key={params.toString()} initial={params.has("employee")?"payroll":"fees"}/>
}

function Finance({initial}:{initial:string}){
  const {workspace}=useSchoolWorkspace()
  const [tab,setTab]=useState(initial)
  if(!workspace)return null
  const role=workspace.is_platform_admin?"school_admin":workspace.role
  const fees=["school_admin","cashier","accountant","bursar"].includes(role)
  const payroll=["school_admin","payroll_officer","accountant","hr_manager"].includes(role)
  if(!fees&&!payroll)return <p>Finance access required.</p>
  const planner=fees&&role!=="cashier"
  const planning=planner&&tab==="planning"
  const billing=planner&&tab==="batches"
  const access=role==="school_admin"&&tab==="access"
  const pay=payroll&&(!fees||tab==="payroll")
  const {id,name,currency}=workspace.school
  return <main className="mx-auto w-full max-w-5xl space-y-5 p-4 md:p-8">
    <h1 className="text-2xl font-semibold">{name} · Finance</h1>
    <nav className="flex flex-wrap gap-3">
      {fees&&<Button variant={pay||planning||billing||access||tab==="operations"?"outline":"default"} onClick={()=>setTab("fees")}>Student fees</Button>}
      {planner&&<Button variant={planning?"default":"outline"} onClick={()=>setTab("planning")}>Fee planning</Button>}
      {planner&&<Button variant={billing?"default":"outline"} onClick={()=>setTab("batches")}>Learner billing</Button>}
      {role==="school_admin"&&<Button variant={access?"default":"outline"} onClick={()=>setTab("access")}>Invoice access</Button>}
      {role==="school_admin"&&<Button variant={tab==="operations"?"default":"outline"} onClick={()=>setTab("operations")}>Payment settings</Button>}
      {payroll&&<Button variant={pay?"default":"outline"} onClick={()=>setTab("payroll")}>Payroll</Button>}
    </nav>
    {role==="school_admin"&&tab==="operations"?<PaymentOperations key={id} school={id}/>:access?<InvoiceAccess key={id} school={id}/>:billing?<Billing key={id} school={id} admin={role==="school_admin"}/>:planning?<FeePlanning key={id} school={id}/>:<LedgerView key={id+pay} id={id} role={role} pay={pay} currency={currency}/>}
  </main>
}
