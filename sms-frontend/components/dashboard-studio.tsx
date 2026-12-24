"use client"

import Link from "next/link"
import {useEffect,useState} from "react"
import {ArrowDown,ArrowUp,Check} from "lucide-react"
import {Cover,management,path,useDashboard,type Layout,type Shortcut} from "./dashboard-home"
import {sections as student} from "./student-navigation"
import {sections as teacher} from "./teacher-navigation"
import {sections as family} from "./parent-navigation"
import api from "@/lib/axios-setup"
import {Button} from "./ui/button"
import {config,field,muted,panel,Load} from "./portal-controls"
import {failure} from "./school-services"

const labels={admin:"Administrators",teacher:"Teachers",student:"Learners",family:"Families",staff:"Other staff"}
type Audience=keyof typeof labels
const links:Record<Audience,readonly Shortcut[]>={admin:management,teacher:teacher.slice(1),student:student.slice(1),family:family.slice(1),staff:[]}
const widgets:Record<string,string>={metrics:"Overview totals",shortcuts:"Quick access",attendance:"Daily attendance",analysis:"Period comparison",admissions:"Application status",inbox:"Notification centre"}
const available:Record<Audience,string[]>={admin:["metrics","attendance","analysis","admissions","shortcuts","inbox"],student:["shortcuts","inbox"],teacher:["metrics","shortcuts","inbox"],family:["shortcuts","inbox"],staff:["metrics","inbox"]}
type Policy={theme:string,personal_theme:boolean,analysis:boolean,admissions:boolean,revision:number,layouts:Record<Audience,Layout>,days:number,attendance:boolean,show_logo:boolean,show_motto:boolean}

export function DashboardStudio({school}:{school:string}){
  const dashboard=useDashboard()
  const [policy,set]=useState<Policy>()
  const [role,choose]=useState<Audience>("admin")
  const [busy,start]=useState(false)
  const [tick,bump]=useState(0)
  const [error,fail]=useState("")
  const [saved,confirm]=useState(false)
  useEffect(()=>{
    const c=new AbortController()
    api.get<Policy>(path+"/settings",{...config(school),signal:c.signal}).then(r=>{
      if(!c.signal.aborted){set(r.data);fail("")}
    }).catch(e=>{if(!c.signal.aborted)fail(failure(e))})
    return ()=>c.abort()
  },[school,tick])
  function reload(){set(undefined);fail("");confirm(false);bump(n=>n+1)}
  if(!policy)return <Load reload={reload} error={error}/>
  const layout=policy.layouts[role]
  const active=layout.widgets??available[role]
  function shift(key:string,step:number){
    const next=[...active],i=next.indexOf(key)
    next.splice(i+step,0,...next.splice(i,1))
    edit({widgets:next})
  }
  const keys=[...new Set([...layout.priority,...links[role].map(([key])=>key)])]
  function update(changes:Partial<Policy>){
    set(old=>old&&({...old,...changes}));confirm(false)
  }
  function edit(changes:Partial<Layout>){
    if(policy)update({layouts:{...policy.layouts,[role]:{...layout,...changes}}})
  }
  function move(index:number,step:number){
    const priority=[...keys]
    priority.splice(index+step,0,...priority.splice(index,1))
    edit({priority})
  }
  async function save(){
    if(!policy||busy)return
    start(true);fail("");confirm(false)
    try{
      const res=await api.put<Policy>(path+"/settings",{...policy,school_id:school},config(school))
      set(res.data);confirm(true);dashboard.refresh()
    }catch(e){fail(failure(e))}finally{start(false)}
  }
  return <form className="min-w-0 space-y-5" onSubmit={e=>{e.preventDefault();void save()}}>
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div><h2 className="text-xl font-bold">Dashboard studio</h2><p className={muted}>Changes apply to this school. Access permissions stay the same.</p></div>
      <div className="flex flex-wrap items-center gap-2">
        {saved&&<span role="status" className="flex gap-1 text-sm text-primary"><Check size={18}/>Saved</span>}
        <Button type="button" variant="outline" disabled={busy} onClick={reload}>Reload</Button>
        <Button disabled={busy}>Save dashboards</Button>
      </div>
    </div>
    {error&&<p role="alert" className="text-destructive">{error}</p>}
    <fieldset disabled={busy} className="min-w-0 space-y-4">
      <div className="flex flex-wrap gap-2">{(Object.keys(labels) as Audience[]).map(k=>
        <Button type="button" key={k} variant={role===k?"default":"outline"} aria-pressed={role===k} onClick={()=>choose(k)}>{labels[k]}</Button>)}</div>
      <Cover title={labels[role]+" · Preview"} preview={{layout,show_logo:policy.show_logo,show_motto:policy.show_motto}}/>
      <div className="grid min-w-0 gap-4 lg:grid-cols-2">
        <section className={panel}>
          <h3 className="font-semibold">{labels[role]}</h3>
          <label className="block text-sm">Welcome message
            <textarea className={field} rows={3} maxLength={180} value={layout.message} onChange={e=>edit({message:e.target.value})}/></label>
          <label className="block text-sm"><input type="checkbox" checked={layout.compact} onChange={e=>edit({compact:e.target.checked})}/> Compact header and shortcuts</label>
          {!!keys.length&&<label className="block text-sm"><input type="checkbox" checked={layout.pins_enabled} onChange={e=>edit({pins_enabled:e.target.checked})}/> Allow personal pins</label>}
          <label className="block text-sm"><input type="checkbox" checked={layout.mobile} onChange={e=>edit({mobile:e.target.checked})}/> Mobile bottom navigation</label>
          <label className="block text-sm"><input type="checkbox" checked={layout.notifications} onChange={e=>edit({notifications:e.target.checked})}/> Enable notification centre</label>
          <div className="space-y-3 border-t pt-4 text-sm">
            <h3 className="font-semibold">Dashboard widgets</h3>
            <p className={muted}>Choose and order cards. Only enabled services appear.</p>
            {[...new Set([...active,...available[role]])].map(key=>{
              const i=active.indexOf(key)
              return <div key={key} className="flex min-h-10 items-center gap-2">
                <label className="mr-auto"><input type="checkbox" checked={i>=0} onChange={e=>edit({widgets:e.target.checked?[...active,key]:active.filter(k=>k!==key)})}/> {widgets[key]}</label>
                {i>=0&&[-1,1].map(step=><Button type="button" variant="ghost" size="icon" key={step}
                  aria-label={"Move "+widgets[key]+(step>0?" down":" up")} disabled={i+step<0||i+step>=active.length}
                  onClick={()=>shift(key,step)}>{step>0?<ArrowDown/>:<ArrowUp/>}</Button>)}
              </div>
            })}
          </div>
          <div className="space-y-3 border-t pt-4 text-sm">
            <h3 className="font-semibold">School branding · all portals</h3>
            <label className="block">Default appearance<select className={field} value={policy.theme} onChange={e=>update({theme:e.target.value})}>
              <option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option>
            </select></label>
            <label className="block"><input type="checkbox" checked={policy.personal_theme} onChange={e=>update({personal_theme:e.target.checked})}/> Allow individual appearance preferences</label>
            <Link href="/dashboard/school-profile" className="block text-primary underline">Edit school colours, logo and motto</Link>
            <label className="block"><input type="checkbox" checked={policy.show_logo} onChange={e=>update({show_logo:e.target.checked})}/> Display school logo</label>
            <label className="block"><input type="checkbox" checked={policy.show_motto} onChange={e=>update({show_motto:e.target.checked})}/> Display motto</label>
          </div>
          {role==="admin"&&<div className="space-y-3 border-t pt-4 text-sm">
            <label className="block"><input type="checkbox" checked={policy.attendance} onChange={e=>update({attendance:e.target.checked})}/> Show daily attendance chart to administrators</label>
            <label className="block"><input type="checkbox" checked={policy.analysis} onChange={e=>update({analysis:e.target.checked})}/> Compare consecutive attendance periods</label>
            <label className="block"><input type="checkbox" checked={policy.admissions} onChange={e=>update({admissions:e.target.checked})}/> Show application status breakdown</label>
            {(policy.attendance||policy.analysis)&&<label className="block">Calendar days to show<input className={field} type="number" required min={1} max={90} value={policy.days||""} onChange={e=>update({days:Number(e.target.value)})}/></label>}
          </div>}
        </section>
        {!!keys.length&&<section className={panel}>
          <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">Shortcut order</h3>
            <Button type="button" variant="ghost" onClick={()=>edit({priority:[]})}>Reset order</Button></div>
          <p className={muted}>Only available services appear. Personal pins come first when enabled.</p>
          <ol>{keys.map((key,i)=>{
            const item=links[role].find(([k])=>k===key)
            if(!item)return null
            const [,name,Icon]=item
            return <li key={key} className="flex items-center gap-2 border-t py-1 text-sm">
              <Icon size={17} className="shrink-0 text-primary"/><span className="mr-auto">{name}</span>
              {[-1,1].map(step=><Button key={step} type="button" size="icon" variant="ghost"
                disabled={busy||i+step<0||i+step>=keys.length} aria-label={"Move "+name+(step<0?" up":" down")}
                onClick={()=>move(i,step)}>{step<0?<ArrowUp/>:<ArrowDown/>}</Button>)}
            </li>
          })}</ol>
        </section>}
      </div>
    </fieldset>
  </form>
}
