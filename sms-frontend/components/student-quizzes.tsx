"use client"

import {FormDialog} from "./ui/form-dialog"
import {TaskViews} from "./task-views"
import {useEffect,useRef,useState,type FormEvent} from "react"
import type {AvailableQuiz,QuizAttempt,QuizDefinition} from "@/api/quiz"
import api from "@/lib/axios-setup"
import {Button} from "./ui/button"
import {failure} from "./school-services"
import {config,field,muted,panel,useList,Load} from "./portal-controls"

type Session={attempt:QuizAttempt,paper:QuizDefinition,until:number|null}
function Sitting({school,session,finish}:{school:string,session:Session,finish:()=>void}){
  const {attempt,paper,until}=session
  const path="/api/quiz/attempts/"+attempt.id
  const [answers,set]=useState<Record<string,string>>(attempt.draft??{})
  const [notice,report]=useState("")
  const [busy,wait]=useState(false)
  const [error,fail]=useState("")
  const [seconds,tick]=useState<number|null>(()=>until===null?null:Math.max(0,Math.ceil((until-performance.now())/1000)))
  const version=useRef(attempt.draft_version)
  const queue=useRef(Promise.resolve())
  const pending=useRef(0)
  const closing=useRef(false)

  function answer(key:string,value:string){
    const responses={...answers,[key]:value}
    set(responses)
    const serial=++pending.current
    report("Saving…")
    queue.current=queue.current.then(async()=>{
      if(serial!==pending.current||closing.current)return
      try{
        const {data}=await api.put(path+"/draft",{version:version.current,responses},{...config(school),timeout:8000})
        version.current=data.version
        if(serial===pending.current)report("Saved")
      }catch(e){
        if(serial===pending.current)report("Not saved. "+failure(e))
      }
    })
  }

  useEffect(()=>{
    if(until===null)return
    const timer=setInterval(()=>{
      const left=Math.max(0,Math.ceil((until-performance.now())/1000))
      tick(left)
      if(left||closing.current)return
      closing.current=true
      api.post(path+"/submit",{expired_only:true},config(school)).then(finish).catch(()=>{
        fail("Time is up. The server submits saved answers automatically. Refresh to check your result.")
      })
    },300)
    return ()=>clearInterval(timer)
  },[until,school,path,finish])

  async function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    if(closing.current||busy)return
    if(paper.questions.some(q=>!answers[q.id]?.trim())){fail("Answer each question before submitting.");return}
    closing.current=true
    fail("");wait(true)
    try{
      await queue.current
      await api.post(path+"/submit",{responses:answers,version:version.current},config(school))
      finish()
    }catch(e){closing.current=false;fail(failure(e));wait(false)}
  }

  return <FormDialog title={paper.assessment.title} trigger="Resume quiz" defaultOpen feedback={error}>
    <form onSubmit={submit}>
      <div className="sticky top-0 z-10 mb-3 rounded-lg border bg-card p-3 text-sm">
        {seconds!==null&&<strong role="timer" className="block tabular-nums">{Math.floor(seconds/60)}:{String(seconds%60).padStart(2,"0")} remaining</strong>}
        <span role="status">{seconds===0?"Time is up. Submitting saved answers…":notice||"Answers save online as you work."}</span>
        {notice.startsWith("Not saved")&&seconds!==0&&<Button type="button" variant="outline" onClick={()=>{
          const key=Object.keys(answers)[0];if(key)answer(key,answers[key])
        }}>Retry save</Button>}
        {seconds===0&&<Button type="button" variant="outline" onClick={finish}>Refresh</Button>}
      </div>
      <fieldset className="space-y-5" disabled={busy||seconds===0}>
        {paper.questions.map((q,i)=>{
          const options=q.question_type==="true_false"?["True","False"]:q.question_type==="multiple_choice"?q.choices:null
          return <fieldset key={q.id} className="min-w-0 space-y-2">
            <legend className="mb-2 font-medium">{i+1}. {q.prompt} ({q.points})</legend>
            {options?.length?options.map(choice=><label key={choice} className="flex items-center gap-3 rounded-lg border p-3">
              <input type="radio" name={q.id} value={choice} checked={answers[q.id]===choice} onChange={()=>answer(q.id,choice)} required/>{choice}</label>):
              <textarea className={field} aria-label={"Answer "+(i+1)} rows={q.question_type==="long_answer"?6:2} required name={q.id}
                value={answers[q.id]??""} onChange={e=>answer(q.id,e.target.value)}/>}
          </fieldset>
        })}
        <label className="flex items-center gap-2"><input type="checkbox" required/>I’ve checked my answers and am ready to submit.</label>
        <Button>Submit quiz</Button>
      </fieldset>
    </form>
  </FormDialog>
}

function Quiz({id,item,refresh}:{id:string,item:AvailableQuiz,refresh:()=>void}){
  const [session,show]=useState<Session>()
  const [busy,setBusy]=useState(false)
  const [error,fail]=useState("")
  const {attempt,policy}=item
  async function start(){
    fail("");setBusy(true)
    const path="/api/quiz/assessments/"+item.id
    try{
      const resume=attempt?.status==="in_progress"?attempt.id:undefined
      const {data:current}=await api.post<QuizAttempt>(path+"/attempts",{},{...config(id),params:{resume_id:resume}})
      const {data:paper}=await api.get<QuizDefinition>(path,config(id))
      const until=current.deadline?performance.now()+Date.parse(current.deadline)-Date.parse(paper.server_time):null
      show({paper,attempt:current,until})
    }catch(e){fail(failure(e))}
    finally{setBusy(false)}
  }
  return <article className={panel}>
    <div><h3 className="text-lg font-semibold">{item.title}</h3>
      <p className={muted}>{item.assessment_date} · {item.question_count} questions · {item.max_score} marks</p></div>
    <p>{policy.minutes?policy.minutes+" min per attempt":"Untimed"} · {item.used} of {policy.attempts??"unlimited"} attempts used</p>
    <p className={muted}>Grade book uses {policy.basis==="average"?"the average":policy.basis+" attempt"}
      {policy.passing!==null&&" · Pass at "+policy.passing+"%"}{policy.until_pass&&" · Stops after passing"}</p>
    {policy.minutes&&<p className={muted}>The timer keeps running if you leave. At expiry only answers saved on the server count.</p>}
    {attempt&&attempt.status!=="in_progress"&&<p role="status">
      {attempt.timed_out&&"Time expired · "}{attempt.status==="graded"?"Last score "+attempt.score+" / "+attempt.max_score:"Submitted for review"}
      {attempt.grade_score!=null&&" · Grade book "+attempt.grade_score+" / "+attempt.max_score}
      {attempt.passed!=null&&(attempt.passed?" · Passed":" · Below passing mark")}
    </p>}
    {session?<Sitting school={id} session={session} finish={()=>{show(undefined);refresh()}}/>:
      (item.can_start||attempt?.status==="in_progress")&&<Button disabled={busy} onClick={start}>
        {attempt?.status==="in_progress"?"Resume quiz":attempt?"Retake quiz":"Start quiz"}</Button>}
    {error&&<div role="alert">{error} <Button variant="outline" onClick={refresh}>Refresh</Button></div>}
  </article>
}

export function StudentQuizzes({id,refresh}:{id:string,refresh:()=>void}){
  const list=useList<AvailableQuiz>(id,"/api/quiz/available")
  if(!list.rows)return <Load {...list}/>
  return list.rows.length?<TaskViews label="Choose quiz" tasks={list.rows.map((item,index)=>({
      key:item.id, label:(index+1)+". "+item.title, icon:"review",
      content:<Quiz key={item.id} id={id} item={item} refresh={()=>{list.reload();refresh()}}/>
    }))}/>:<p className={panel}>No online quizzes are open for your class.</p>
}
