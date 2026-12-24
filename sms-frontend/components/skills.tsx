"use client"

import {useEffect,useState} from "react"
import api from "@/lib/axios-setup"
import {failure} from "./school-services"
import {config,field,Load,muted,panel} from "./portal-controls"
import type {Portfolio} from "./quiz-policy"

type Evidence={date:string,quiz:string,earned:string,total:string}
type Skill={subject:string,skill:string,percent:string,achieved:boolean|null,attempts:number,evidence:Evidence[]}
type Summary={enabled:boolean,policy:Portfolio,learners:{name:string,number?:string,skills:Skill[]}[]}
type Option={id:string,name:string}

export function SchoolSkills({school,rooms,subjects}:{school:string,rooms:Option[],subjects:Option[]}){
  const [room,setRoom]=useState("")
  const [subject,setSubject]=useState("")
  return <section className="space-y-4">
    <div className="grid gap-3 sm:grid-cols-2">
      <label>Class<select className={field} value={room} onChange={e=>setRoom(e.target.value)}>
        <option value="">Select class</option>{rooms.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}
      </select></label>
      <label>Subject<select className={field} value={subject} onChange={e=>setSubject(e.target.value)}>
        <option value="">Select subject</option>{subjects.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}
      </select></label>
    </div>
    {room&&subject&&<Skills key={room+subject} school={school} room={room} subject={subject}/>}
  </section>
}

export function Skills({school,room,subject}:{school:string,room?:string,subject?:string}){
  const [data,set]=useState<Summary>()
  const [error,fail]=useState("")
  const [revision,reload]=useState(0)
  const [index,select]=useState(0)
  useEffect(()=>{
    const c=new AbortController()
    api.get<Summary>("/api/quiz/skills",{...config(school),signal:c.signal,params:{room,subject}}).then(res=>{
      if(!c.signal.aborted){set(res.data);fail("")}
    }).catch(e=>{if(!c.signal.aborted)fail(failure(e))})
    return ()=>c.abort()
  },[school,room,subject,revision])
  if(!data)return <Load error={error} reload={()=>reload(r=>r+1)}/>
  if(!data.enabled)return <p>Skills portfolios are disabled for this school.</p>
  const person=data.learners[index],rules=data.policy
  return <div className="min-w-0 space-y-4 [overflow-wrap:anywhere]">
    {room&&<label className="block">Learner<select className={field} value={index} onChange={e=>select(Number(e.target.value))}>
      {data.learners.map((l,i)=><option key={i} value={i}>{l.name} · {l.number}</option>)}
    </select></label>}
    <p className={muted}>Published quizzes · {rules.basis==="all"?"All points":rules.basis==="latest"?"Latest attempt":"Best attempt"}
      {rules.threshold!==null&&" · Target "+rules.threshold+"% across at least "+rules.minimum+" attempt(s)"}</p>
    {!person?<p>No enrolled learners.</p>:!person.skills.length?<p>No published skill evidence yet.</p>:
      person.skills.map((s,i)=><article key={i} className={panel}>
        <p className={muted}>{s.subject} · {s.attempts} attempt(s)</p>
        <h3 className="text-lg font-semibold">{s.skill} · {s.percent}%</h3>
        <progress className="w-full accent-primary" aria-label={s.skill} max={100} value={Number(s.percent)}/>
        {s.achieved!==null&&<p>{s.achieved?"Mastered":s.attempts<rules.minimum?"More evidence needed":"Developing"}</p>}
        <details key={index}><summary className="cursor-pointer">View evidence</summary>
          {s.evidence.map((e,j)=><p className="border-b py-3" key={j}>{e.quiz} · {new Date(e.date).toLocaleDateString()} · {e.earned} / {e.total}</p>)}
        </details>
      </article>)}
  </div>
}
