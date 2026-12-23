"use client"

import { FormDialog } from "@/components/ui/form-dialog"
import {useEffect, useState} from "react"
import {toast} from "sonner"
import api from "@/lib/axios-setup"
import {Button} from "./ui/button"
import {Input} from "./ui/input"
import {failure} from "./school-services"

type Entry = {id:string; student_id:string; route_id?:string; book_id?:string; due_at?:string; pickup_stop?:string; dropoff_stop?:string}
type Option = {id:string; name:string}
const field="rounded-md border bg-background p-2"

export function OperationsRegister({school,mode,options,refresh}:{
  school:string;mode:"library"|"transport"|"assets";options:(Option & {quantity?:number})[];refresh:()=>Promise<void>
}) {
  const [learners,setLearners]=useState<Option[]>([])
  const [items,setItems]=useState<Entry[]>([])
  const [busy,setBusy]=useState(false)
  const [openedAt]=useState(()=>Date.now())
  const inventory=mode==="assets"
  const library=mode==="library"
  const base="/api/operations/"
  const path=base+(library?"library/loans":"transport/assignments")
  const config={headers:{"X-School-ID":school}}
  useEffect(()=>{
    if(inventory) return
    const controller=new AbortController()
    const opts={signal:controller.signal,headers:{"X-School-ID":school}}
    Promise.all([api.get(base+"learners",opts),api.get(path,opts)]).then(([students,rows])=>{
      setLearners(students.data)
      setItems(rows.data)
    }).catch(e=>{if(!controller.signal.aborted) toast.error(failure(e))})
    return ()=>controller.abort()
  },[school,inventory,path])

  async function save(action:()=>Promise<unknown>) {
    setBusy(true)
    try {await action(); toast.success("Register updated"); await refresh()}
    catch(e){toast.error(failure(e))} finally {setBusy(false)}
  }
  return <section className="space-y-4 rounded-xl border p-5">
    <h2 className="font-semibold">{inventory?"Stock count":library?"Loans and returns":"Passenger register"}</h2>
    <FormDialog title={inventory?"Stock count":library?"Issue book":"Assign passenger"}><form className="grid gap-3 md:grid-cols-2" onSubmit={e=>{
      e.preventDefault()
      const data=new FormData(e.currentTarget)
      const item=options.find(o=>o.id===data.get("item"))
      if(!item) return
      data.delete("item")
      if(inventory) {
        void save(()=>api.put(base+"assets/"+item.id+"/count",{...Object.fromEntries(data),expected:item.quantity},config))
      } else {
        data.set(library?"book_id":"route_id",item.id)
        if(library) data.set("due_at",new Date(String(data.get("due_at"))).toISOString())
        void save(()=>api.post(path,Object.fromEntries(data),config))
      }
    }}>
      <select name="item" className={field} aria-label="Register item" required>
        <option value="">Select {inventory?"asset":library?"book":"route"}</option>
        {options.map(o=><option key={o.id} value={o.id}>{o.name}</option>)}
      </select>
      {inventory ? <>
        <Input type="number" required min={0} name="quantity" placeholder="New count" aria-label="New count"/>
        <Input required minLength={3} maxLength={200} name="reason" placeholder="Reason" aria-label="Reason"/>
      </> : <>
        <select name="student_id" aria-label="Learner" className={field} required>
          <option value="">Select learner</option>
          {learners.map(l=><option value={l.id} key={l.id}>{l.name}</option>)}
        </select>
        {library ? <label>Due back<Input type="datetime-local" required name="due_at"/></label> : <>
          <Input name="pickup_stop" placeholder="Pickup stop" aria-label="Pickup stop" maxLength={200}/>
          <Input name="dropoff_stop" placeholder="Drop-off stop" aria-label="Drop-off stop" maxLength={200}/>
        </>}
      </>}
      <Button disabled={busy}>{inventory?"Save count":library?"Issue book":"Assign passenger"}</Button>
    </form></FormDialog>
    {items.map(i=><article className="flex flex-wrap items-center justify-between gap-3 border-t pt-3 text-sm" key={i.id}>
      <div><strong>{learners.find(l=>l.id===i.student_id)?.name??i.student_id}</strong>
        <p>{options.find(o=>o.id===(i.book_id??i.route_id))?.name} · {i.due_at ?
          (Date.parse(i.due_at)<openedAt?"Overdue · ":"Due ")+new Date(i.due_at).toLocaleString() :
          [i.pickup_stop,i.dropoff_stop].filter(Boolean).join(" → ")}</p>
      </div>
      <Button disabled={busy} variant="outline" onClick={()=>{
        if (confirm(library?"Confirm this copy was returned?":"Remove this learner from the route?"))
          void save(()=>library?api.put(path+"/"+i.id+"/return",{},config):api.delete(path+"/"+i.id,config))
      }}>{library?"Return book":"Remove passenger"}</Button>
    </article>)}
  </section>
}
