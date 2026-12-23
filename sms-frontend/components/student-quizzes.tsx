"use client"

import { FormDialog } from "@/components/ui/form-dialog"
import { TaskViews } from "@/components/task-views"
import {useState,type FormEvent} from "react"
import type {AvailableQuiz,QuizAttempt,QuizDefinition} from "@/api/quiz"
import api from "@/lib/axios-setup"
import {Button} from "./ui/button"
import {failure} from "./school-services"
import {config,field,muted,panel,useList,Load} from "./portal-controls"

function Quiz({id,item,refresh}:{id:string,item:AvailableQuiz,refresh:()=>void}){
  const [attempt,setAttempt]=useState(item.attempt)
  const [paper,show]=useState<QuizDefinition>()
  const [busy,setBusy]=useState(false)
  const [error,fail]=useState("")
  async function start(){
    fail("");setBusy(true)
    const path="/api/quiz/assessments/"+item.id
    try{
      const {data}=await api.get<QuizDefinition>(path,config(id))
      const res=await api.post<QuizAttempt>(path+"/attempts",{},config(id))
      setAttempt(res.data);show(data)
    }catch(e){fail(failure(e))}
    finally{setBusy(false)}
  }
  async function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    if(!attempt||busy)return
    const responses=Object.fromEntries(new FormData(e.currentTarget))
    if(Object.values(responses).some(v=>!String(v).trim())){fail("Answer each question before submitting.");return}
    fail("");setBusy(true)
    try{
      const res=await api.post<QuizAttempt>("/api/quiz/attempts/"+attempt.id+"/submit",{responses},config(id))
      setAttempt(res.data);show(undefined);refresh()
    }catch(e){fail(failure(e))}
    finally{setBusy(false)}
  }
  return <article className={panel}>
    <div><h3 className="text-lg font-semibold">{item.title}</h3>
      <p className={muted}>{item.assessment_date} · {item.question_count} {item.question_count===1?"question":"questions"} · {item.max_score} marks</p></div>
    {attempt&&attempt.status!=="in_progress"?<p role="status">{attempt.status==="graded"?"Graded · "+attempt.score+" / "+attempt.max_score:"Submitted for review"}</p>:
      !paper?<Button disabled={busy} onClick={start}>{attempt?"Resume quiz":"Start quiz"}</Button>:
      <FormDialog title={item.title} trigger="Resume quiz" defaultOpen feedback={error}><form onSubmit={submit}>
        <fieldset className="space-y-5" disabled={busy}>
          <p className={muted}>Stay on this page to keep your answers. You can submit only once.</p>
          {paper.questions.map((q,i)=>{
            const options=q.question_type==="true_false"?["True","False"]:q.question_type==="multiple_choice"?q.choices:null
            return <fieldset key={q.id} className="space-y-2">
              <legend className="mb-2 font-medium">{i+1}. {q.prompt} ({q.points})</legend>
              {options?.length?options.map(choice=><label key={choice} className="flex items-center gap-3 rounded-lg border p-3">
                <input type="radio" name={q.id} value={choice} required/>{choice}</label>):
                <textarea className={field} aria-label={"Answer "+(i+1)} rows={q.question_type==="long_answer"?6:2} required name={q.id}/>}
            </fieldset>
          })}
          <label className="flex items-center gap-2"><input type="checkbox" required/>I’ve checked my answers and am ready to submit.</label>
          <Button>Submit quiz</Button>
        </fieldset>
      </form></FormDialog>}
    {error&&<p role="alert">{error}</p>}
  </article>
}

export function StudentQuizzes({id,refresh}:{id:string,refresh:()=>void}){
  const list=useList<AvailableQuiz>(id,"/api/quiz/available")
  if(!list.rows)return <Load {...list}/>
  return list.rows.length?<TaskViews label="Choose quiz" tasks={list.rows.map((item,index)=>({
      key:item.id, label:(index+1)+". "+item.title, icon:"review",
      content:<Quiz id={id} item={item} refresh={refresh}/>
    }))}/>:<p className={panel}>No online quizzes are open for your class.</p>
}
