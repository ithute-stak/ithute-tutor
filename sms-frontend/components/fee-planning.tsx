"use client"

import {useState,useEffect,type FormEvent} from "react"
import api from "@/lib/axios-setup"
import {Button} from "./ui/button"
import {FormDialog} from "./ui/form-dialog"
import {config,field,Load,muted,panel} from "./portal-controls"
import {failure} from "./school-services"

type Option={id:string,name:string}
type Item={name:string,amount:string,kind:string,discount:string}
type Due={due:string,weight:number}
type Plan={name:string,grade:string,year:string,items:Item[],schedule:Due[],id?:string,revision?:number}
type Preview={currency:string,gross:string,discount:string,net:string,schedule:{due:string,amount:string}[]}
export type Draft={id:string,revision:number,plan:Plan,preview:Preview}
export type Catalog={currency:string,years:(Option&{start:string,end:string,closed:boolean})[],grades:Option[],drafts:Draft[]}
const path="/api/finance/planning"
const item=():Item=>({name:"",amount:"",kind:"fixed",discount:"0"})
const due=():Due=>({due:"",weight:1})
const grid="grid min-w-0 gap-3 sm:grid-cols-2"
const actions="flex flex-wrap items-center gap-2"

export function Summary({value}:{value:Preview}){
  return <div className="space-y-3 text-sm">
    <dl className="space-y-2 rounded-xl bg-secondary p-4">
      {[["Fees",value.gross],["Discounts",value.discount],["Proposed total",value.net]].map(([label,n])=>
        <div key={label} className="flex flex-wrap justify-between gap-1"><dt>{label}</dt><dd className="font-semibold tabular-nums">{value.currency} {n}</dd></div>)}
    </dl>
    {value.schedule.map(x=><p key={x.due} className="flex flex-wrap justify-between gap-1 border-b py-2 tabular-nums">
      <span>{x.due}</span><span>{value.currency} {x.amount}</span>
    </p>)}
  </div>
}

function Editor({school,data,initial,close,saved}:{school:string,data:Catalog,initial:Plan,close:()=>void,saved:()=>void}){
  const [plan,set]=useState(initial)
  const [error,fail]=useState("")
  const [busy,wait]=useState(false)
  const [result,show]=useState<Preview>()
  const [count,size]=useState(1)
  const [months,interval]=useState(1)
  const year=data.years.find(y=>y.id===plan.year)
  function update(patch:Partial<Plan>){fail("");set({...plan,...patch})}
  function generate(){
    const [y,m,d]=plan.schedule[0].due.split("-").map(Number)
    const schedule=Array.from({length:count},(_,i)=>{
      const month=m-1+i*months
      const last=new Date(Date.UTC(y,month+1,0)).getUTCDate()
      return {weight:1,due:new Date(Date.UTC(y,month,Math.min(d,last))).toISOString().slice(0,10)}
    })
    if(!year||schedule.some(x=>x.due<year.start||x.due>year.end)){
      fail("Choose dates within the academic year. Your current schedule is unchanged.")
      return
    }
    update({schedule})
  }
  async function submit(e:FormEvent){
    e.preventDefault()
    if(busy)return
    if(new Set(plan.items.map(x=>x.name.trim().toLowerCase())).size!==plan.items.length){
      fail("Give each fee a distinct name.");return
    }
    if(plan.schedule.some((x,i)=>i>0&&x.due<=plan.schedule[i-1].due)){
      fail("Choose different dates in ascending order.");return
    }
    wait(true);fail("")
    try{
      const response=await api.post(path+(result?"/save":"/preview"),{...plan,school_id:school},config(school))
      if(result)saved()
      else show(response.data)
    }catch(e){fail(failure(e))}finally{wait(false)}
  }
  return <FormDialog title={result?"Review fee plan":plan.id?"Edit fee draft":"New fee draft"} busy={busy} feedback={error} onDismiss={close}>
    <form key={result?"review":"edit"} className="min-w-0 space-y-4 text-sm" onSubmit={submit}>
      {result?<>
        <h3 className="font-semibold [overflow-wrap:anywhere]">{plan.name} · {year?.name} · {data.grades.find(g=>g.id===plan.grade)?.name}</h3>
        <Summary value={result}/>
        <p className={muted}>Saving a draft creates no invoices and changes no balances.</p>
        <div className={actions}><Button type="button" variant="outline" onClick={()=>show(undefined)}>Back</Button><Button type="submit">Save draft</Button></div>
      </>:<>
        <label className="block">Plan name<input className={field} required maxLength={120} value={plan.name} onChange={e=>update({name:e.target.value})}/></label>
        <div className={grid}>
          <label>Academic year<select className={field} required value={plan.year} onChange={e=>update({year:e.target.value})}>
            <option value="">Select year</option>{data.years.filter(y=>!y.closed).map(y=><option key={y.id} value={y.id}>{y.name}</option>)}
          </select></label>
          <label>Grade<select className={field} required value={plan.grade} onChange={e=>update({grade:e.target.value})}>
            <option value="">Select grade</option>{data.grades.map(g=><option key={g.id} value={g.id}>{g.name}</option>)}
          </select></label>
        </div>
        <h3 className="font-semibold">Fee items · {data.currency}</h3>
        {plan.items.map((x,i)=>{
          const change=(v:Partial<Item>)=>update({items:plan.items.map((a,j)=>i===j?{...a,...v}:a)})
          return <fieldset key={i} className={grid+" rounded-xl border p-3"}>
            <legend>Item {i+1}</legend>
            <label>Fee name<input className={field} required maxLength={120} value={x.name} onChange={e=>change({name:e.target.value})}/></label>
            <label>Amount<input className={field} type="number" required min="0" max="9999999999.99" step=".01" value={x.amount} onChange={e=>change({amount:e.target.value})}/></label>
            <label>Discount type<select className={field} value={x.kind} onChange={e=>change({kind:e.target.value})}>
              <option value="fixed">Fixed amount</option><option value="percent">Percentage</option>
            </select></label>
            <label>Discount {x.kind==="percent"?"%":data.currency}<input className={field} type="number" required min="0" max={x.kind==="percent"?100:x.amount} step=".01" value={x.discount} onChange={e=>change({discount:e.target.value})}/></label>
            {plan.items.length>1&&<Button variant="outline" type="button" onClick={()=>update({items:plan.items.filter((_,j)=>i!==j)})}>Remove item</Button>}
          </fieldset>
        })}
        <Button type="button" variant="outline" onClick={()=>update({items:[...plan.items,item()]})}>Add fee item</Button>
        <h3 className="font-semibold">Payment schedule</h3>
        <p className={muted}>Equal weights split the total evenly. A weight of 2 costs twice as much as a weight of 1. Edit each date or generate dates from the first one.</p>
        {plan.schedule.map((x,i)=>{
          const change=(v:Partial<Due>)=>update({schedule:plan.schedule.map((a,j)=>i===j?{...a,...v}:a)})
          return <div key={i} className="grid min-w-0 gap-2 sm:grid-cols-[1fr_6rem_auto] sm:items-end">
            <label className="min-w-0">Due date {i+1}<input type="date" required className={field} min={year?.start} max={year?.end} value={x.due} onChange={e=>change({due:e.target.value})}/></label>
            <label>Weight<input className={field} type="number" min="1" max="1000000" required value={x.weight||""} onChange={e=>change({weight:Number(e.target.value)})}/></label>
            {plan.schedule.length>1&&<Button variant="outline" type="button" onClick={()=>update({schedule:plan.schedule.filter((_,j)=>i!==j)})}>Remove</Button>}
          </div>
        })}
        <Button type="button" variant="outline" onClick={()=>update({schedule:[...plan.schedule,due()]})}>Add due date</Button>
        <details className="space-y-3">
          <summary className="cursor-pointer font-medium">Generate equal instalments</summary>
          <div className={grid}>
            <label>Instalments<input className={field} type="number" min={1} max={120} value={count||""} onChange={e=>size(Number(e.target.value))}/></label>
            <label>Months apart<input className={field} type="number" min={1} max={120} value={months||""} onChange={e=>interval(Number(e.target.value))}/></label>
          </div>
          <Button type="button" variant="outline" disabled={!plan.schedule[0].due||!year||![count,months].every(x=>Number.isInteger(x)&&x>=1&&x<=120)} onClick={generate}>Replace dates and weights</Button>
        </details>
        <Button type="submit">Preview schedule</Button>
      </>}
    </form>
  </FormDialog>
}

export function FeePlanning({school}:{school:string}){
  const [data,set]=useState<Catalog>()
  const [error,fail]=useState("")
  const [revision,refresh]=useState(0)
  const [editor,edit]=useState<Plan>()
  function reload(){set(undefined);fail("");refresh(n=>n+1)}
  useEffect(()=>{
    const c=new AbortController()
    api.get<Catalog>(path,{...config(school),signal:c.signal}).then(r=>{
      if(!c.signal.aborted)set(r.data)
    }).catch(e=>{if(!c.signal.aborted)fail(failure(e))})
    return ()=>c.abort()
  },[school,revision])
  if(!data)return <Load error={error} reload={reload}/>
  const ready=data.grades.length>0&&data.years.some(y=>!y.closed)
  return <section className="space-y-4">
    <div className={panel}>
      <h2 className="text-xl font-semibold">Fee planning</h2>
      <p className={muted}>Compare proposed fees per learner. These drafts do not issue invoices, use credits or change existing grade plans.</p>
      {ready?<Button onClick={()=>edit({name:"",grade:"",year:"",items:[item()],schedule:[due()]})}>New fee draft</Button>:
        <p>Configure an open academic year and a grade with a class before planning fees.</p>}
    </div>
    {editor&&<Editor initial={editor} data={data} school={school} close={()=>edit(undefined)} saved={()=>{edit(undefined);reload()}}/>}
    {data.drafts.map(d=><article key={d.id} className={panel+" [overflow-wrap:anywhere]"}>
      <p className={muted}>{data.years.find(y=>y.id===d.plan.year)?.name} · {data.grades.find(g=>g.id===d.plan.grade)?.name} · Draft {d.revision}</p>
      <h3 className="font-semibold">{d.plan.name} · {d.preview.currency} {d.preview.net}</h3>
      <details className="space-y-3"><summary className="cursor-pointer">View schedule</summary>
        {d.plan.items.map(i=><p key={i.name}>{i.name} · {i.amount} less {i.discount}{i.kind==="percent"?"%":""}</p>)}
        <Summary value={d.preview}/>
      </details>
      {ready&&<div className={actions}>
        {data.years.some(y=>y.id===d.plan.year&&!y.closed)&&<Button variant="outline" onClick={()=>edit({...d.plan,id:d.id,revision:d.revision})}>Edit draft</Button>}
        <Button variant="outline" onClick={()=>edit({...d.plan,name:"",year:"",grade:""})}>Copy draft</Button>
      </div>}
    </article>)}
  </section>
}
