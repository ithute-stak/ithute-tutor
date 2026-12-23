"use client"

import {useRef, useState, type FormEvent} from "react"
import {Download, Search, X} from "lucide-react"
import {isAxiosError} from "axios"
import api from "@/lib/axios-setup"

type Update = {school:string, status:string, label:string, detail:string, letter_available:boolean, deadline?:string, offer?:boolean}

export function ApplicationTracker({school,reference="",open=false,email=""}:{school:string,reference?:string,open?:boolean,email?:string}){
  const dialog=useRef<HTMLDialogElement>(null)
  const [result,setResult]=useState<Update>()
  const [error,setError]=useState("")
  const [busy,setBusy]=useState(false)
  const request=useRef<AbortController|null>(null)

  const [choice,choose]=useState<"accept"|"decline">()
  const [code,setCode]=useState("")
  const [sent,setSent]=useState(false)
  const [responding,setResponding]=useState(false)

  async function respond(sendCode:boolean){
    const form=dialog.current?.querySelector("form")
    if(!form||busy||responding||!choice||!result?.offer)return
    const data=new FormData(form)
    const controller=new AbortController()
    request.current=controller
    setResponding(true)
    setError("")
    try{
      const {data:answer}=await api.post("/api/admissions/public/"+school+"/offer"+(sendCode?"/code":""),{
        reference:String(data.get("reference")).trim(),email:String(data.get("email")).trim(),
        ...(sendCode?{}:{decision:choice,code:code.trim()})
      },{signal:controller.signal})
      if(controller.signal.aborted)return
      if(sendCode){setSent(true);setCode("");return}
      const enrolled=answer.status==="enrolled"
      const declined=answer.status==="declined"
      setResult({...result,offer:false,status:answer.status,letter_available:enrolled,
        label:enrolled?"Offer accepted":declined?"Offer declined":"Waiting list",
        detail:enrolled?answer.room+" · Starts "+answer.start+". "+(answer.activation?
          "Check your email for a guardian activation link valid for 24 hours.":"Sign in with your existing guardian account."):
          declined?"You declined this offer. Contact the school if this was a mistake.":
          "Classes filled up before confirmation. The school has added you to its waiting list."})
      choose(undefined)
      setCode("")
    }catch(err){
      if(controller.signal.aborted)return
      const status=isAxiosError(err)?err.response?.status:undefined
      setError(status===400?"Check your code or request another one.":status===429?"Please wait a minute before trying again.":
        status===409?"Placement needs attention. Contact the school with your reference.":
        "Refresh your status to check whether this offer is still available.")
    }finally{
      if(!controller.signal.aborted)setResponding(false)
    }
  }

  function clear(){
    choose(undefined)
    setCode("")
    setSent(false)
    setResponding(false)
    request.current?.abort()
    setResult(undefined)
    setError("")
    setBusy(false)
  }

  async function check(event:FormEvent<HTMLFormElement>){
    event.preventDefault()
    if(busy||responding)return
    clear()
    const data=new FormData(event.currentTarget)
    const controller=new AbortController()
    request.current=controller
    setBusy(true)
    try{
      const response=await api.post<Update>("/api/admissions/public/"+school+"/track",{
        reference:String(data.get("reference")).trim(),email:String(data.get("email")).trim()
      },{signal:controller.signal,timeout:15000})
      if(!controller.signal.aborted)setResult(response.data)
    }catch(err){
      if(controller.signal.aborted)return
      const status=isAxiosError(err)?err.response?.status:undefined
      setError(status===429?"Too many checks. Please wait a minute and try again.":
        status===404||status===422?"Check your reference, guardian email and school link.":
        "Unable to check right now. Please try again.")
    }finally{
      if(!controller.signal.aborted)setBusy(false)
    }
  }

  async function download(form:HTMLFormElement|null){
    if(!form||busy)return
    const data=new FormData(form)
    const reference=String(data.get("reference")).trim()
    const controller=new AbortController()
    request.current=controller
    setBusy(true)
    setError("")
    try{
      const response=await api.post<Blob>("/api/admissions/public/"+school+"/letter",
        {reference,email:String(data.get("email")).trim()},
        {signal:controller.signal,responseType:"blob"})
      if(controller.signal.aborted)return
      if(response.data.type!=="application/pdf")throw new Error()
      const url=URL.createObjectURL(response.data)
      const anchor=document.createElement("a")
      anchor.href=url
      anchor.download="admission-"+reference+".pdf"
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      window.setTimeout(()=>URL.revokeObjectURL(url),60000)
    }catch(err){
      if(controller.signal.aborted)return
      if(isAxiosError(err)&&err.response?.status===404)setResult(undefined)
      setError("Unable to download the letter. Check your status again or contact the school.")
    }finally{
      if(!controller.signal.aborted)setBusy(false)
    }
  }

  return <>
    <button type="button" onClick={()=>dialog.current?.showModal()}
      className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl bg-secondary px-3 text-sm font-semibold text-secondary-foreground hover:underline">
      <Search size={16} aria-hidden/>Track application
    </button>
    <dialog ref={element=>{
      dialog.current=element
      if(open&&element&&!element.open&&!element.dataset.shown){
        element.dataset.shown="true"
        element.showModal()
      }
    }} onClose={event=>{clear();event.currentTarget.querySelector("form")?.reset()}}
      aria-label="Track application" className="m-auto w-[calc(100%-1.5rem)] max-w-md rounded-3xl border bg-card p-6 text-left text-card-foreground shadow-xl backdrop:bg-black/55">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-xl font-bold">Track application</h2>
        <button type="button" className="rounded-full p-2 hover:bg-muted" aria-label="Close" onClick={()=>dialog.current?.close()}><X size={20}/></button>
      </div>
      <p className="mb-5 text-sm text-muted-foreground">Use the reference from your confirmation and the guardian email used to apply.</p>
      <form onSubmit={check} onInput={event=>{if((event.target as HTMLInputElement).name!=="offerCode")clear()}} className="space-y-4">
        <label className="block text-sm font-semibold">Application reference
          <input name="reference" required defaultValue={reference} autoComplete="off" spellCheck={false} maxLength={48}
            className="mt-2 block w-full rounded-lg border bg-background p-3 font-mono text-sm font-normal"/>
        </label>
        <label className="block text-sm font-semibold">Guardian email
          <input name="email" defaultValue={email} type="email" required autoComplete="email" maxLength={255}
            className="mt-2 block w-full rounded-lg border bg-background p-3 text-base font-normal"/>
        </label>
        <button disabled={busy||responding} className="w-full rounded-xl bg-primary p-3 font-semibold text-primary-foreground disabled:opacity-60">
          {busy&&result?"Downloading…":busy?"Checking…":result?"Refresh status":"Check status"}
        </button>

        {result&&<div role="status" className="space-y-1 rounded-xl bg-secondary p-4 text-sm text-secondary-foreground">
          <p>{result.school}</p><p className="text-xl font-bold">{result.label}</p><p>{result.detail}</p>
          {result.offer&&result.deadline&&<p>Respond before {new Date(result.deadline).toLocaleString()} (your time).</p>}
          {result.letter_available&&<button type="button" disabled={busy||responding}
            onClick={event=>download(event.currentTarget.form)}
            className="mt-3 flex min-h-11 w-full items-center justify-center gap-2 rounded-xl bg-primary px-3 py-2 font-semibold text-primary-foreground disabled:opacity-60">
            <Download size={18} aria-hidden/>Download admission letter (PDF)
          </button>}
        </div>}
        {result?.offer&&<fieldset disabled={busy||responding} className="space-y-3 text-sm">
          <legend className="mb-2 font-semibold">Your decision</legend>
          <div className="grid grid-cols-2 gap-2">
            {(["accept","decline"] as const).map(action=><button key={action} type="button"
              aria-pressed={choice===action} onClick={()=>{choose(action);setError("")}}
              className="min-h-11 rounded-xl border font-semibold aria-pressed:bg-primary aria-pressed:text-primary-foreground">
              {action==="accept"?"Accept offer":"Decline offer"}
            </button>)}
          </div>
          {choice&&<>
            <p>{choice==="accept"?"We’ll allocate an available class. If all classes are full, you’ll join the waiting list.":"Declining releases this offer. Only the school can reopen it."}</p>
            <button type="button" className="font-semibold text-primary underline" onClick={()=>respond(true)}>
              {sent?"Resend code":"Email me a verification code"}
            </button>
            {sent&&<p role="status">Check your guardian inbox. Codes expire in 15 minutes. Please wait two minutes before requesting another.</p>}
            <label className="block font-semibold">Email code
              <input name="offerCode" autoComplete="one-time-code" value={code} onChange={e=>setCode(e.target.value)}
                maxLength={24} className="mt-1 w-full rounded-lg border bg-background p-3 text-base"/>
            </label>
            <button type="button" disabled={!code.trim()} onClick={()=>respond(false)}
              className="w-full rounded-xl bg-primary p-3 font-semibold text-primary-foreground disabled:opacity-50">
              {responding?"Please wait…":choice==="accept"?"Confirm acceptance":"Confirm decline"}
            </button>
          </>}
        </fieldset>}
        {error&&<p role="alert" className="text-sm text-destructive">{error}</p>}
      </form>
    </dialog>
  </>
}
