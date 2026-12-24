"use client"

import {useEffect,useState} from "react"
import api from "@/lib/axios-setup"
import {config,field} from "./portal-controls"
import {failure} from "./school-services"
import {Button} from "./ui/button"
import type {Features} from "./community-tools"

type Context={school:string,gid:string}
const path="/api/community"
export function Upload({school,gid,flags,refresh}:Context&{flags:Features,refresh:()=>void}){
  const [busy,set]=useState(false)
  const [error,warn]=useState("")
  return <details className="rounded-xl border bg-card p-4 text-sm">
    <summary className="cursor-pointer font-semibold">Share a study file</summary>
    <form className="mt-3 space-y-3" onSubmit={async e=>{
      e.preventDefault()
      const form=e.currentTarget
      const body=new FormData(form)
      const file=body.get("file") as File
      if(file.size>flags.file_mb*1024**2){warn("This file exceeds the school limit.");return}
      body.set("gid",gid);body.set("school",school);body.set("kind",file.type==="application/pdf"?"pdf":"video")
      set(true);warn("")
      try{
        await api.post(path+"/files",body,{...config(school),timeout:65000})
        form.reset();refresh()
      }catch(e){warn(failure(e))}finally{set(false)}
    }}>
      <p>{flags.videos&&"MP4 or WebM. "}{flags.pdf&&"PDF up to 30 pages, converted to image pages. "}Maximum {flags.file_mb} MB.</p>
      <input type="file" name="file" className={field} required accept={[flags.videos?"video/mp4,video/webm":"",flags.pdf?"application/pdf":""].filter(Boolean).join(",")}/>
      <input name="caption" className={field} placeholder="Describe your resource" maxLength={3000} required/>
      <Button disabled={busy}>{busy?"Preparing…":"Post file"}</Button>
      {error&&<p role="alert">{error}</p>}
    </form>
  </details>
}

export function Attachment({school,gid,entry,kind}:Context&{entry:string,kind:string}){
  const [src,set]=useState("")
  const [error,warn]=useState("")
  const [show,open]=useState(false)
  useEffect(()=>{
    if(!show)return
    let url=""
    const controller=new AbortController()
    api.get(path+"/files/"+entry,{...config(school),params:{school,gid},responseType:"blob",signal:controller.signal}).then(r=>{
      if(!controller.signal.aborted){url=URL.createObjectURL(r.data);set(url)}
    }).catch(()=>{if(!controller.signal.aborted)warn("This resource is unavailable.")})
    return ()=>{controller.abort();if(url)URL.revokeObjectURL(url)}
  },[school,gid,entry,show])
  if(error)return <p>{error}</p>
  if(!src)return <Button variant="outline" disabled={show} onClick={()=>open(true)}>{show?"Loading…":kind==="video"?"Load video":"Load PDF"}</Button>
  return kind==="video"?<video className="max-h-96 w-full rounded-xl bg-black" src={src} controls playsInline/>:
    <a href={src} target="_blank" rel="noopener noreferrer" className="font-semibold underline">Open PDF in a new tab</a>
}

type Point=[number,number]
export type Line={stroke?:Point[],pen?:string}
export function Board({school,gid,room,lines,refresh,manage}:Context&{room:string,lines:Line[],refresh:()=>void,manage:boolean}){
  const [draft,draw]=useState<Point[]>([])
  const [pen,ink]=useState("teal")
  const [error,warn]=useState("")
  function point(e:React.PointerEvent<SVGSVGElement>):Point{
    const b=e.currentTarget.getBoundingClientRect()
    const unit=(value:number)=>Math.max(0,Math.min(1000,Math.round(value*1000)))
    return [unit((e.clientX-b.left)/b.width),unit((e.clientY-b.top)/b.height)]
  }
  return <section className="space-y-2">
    <div className="flex flex-wrap items-center justify-between gap-2"><b>Shared whiteboard</b>
      {!manage&&<select aria-label="Pen colour" className="rounded-lg border p-2" value={pen} onChange={e=>ink(e.target.value)}>
        {["teal","blue","red","black"].map(k=><option key={k}>{k}</option>)}</select>}</div>
    <svg role="img" aria-label="Study whiteboard" viewBox="0 0 1000 1000" preserveAspectRatio="none"
      className="aspect-video w-full touch-none rounded-xl border bg-white"
      onPointerDown={e=>{if(!manage&&e.isPrimary){e.currentTarget.setPointerCapture(e.pointerId);draw([point(e)])}}}
      onPointerMove={e=>{if(e.isPrimary&&draft.length&&draft.length<250)draw([...draft,point(e)])}}
      onPointerCancel={()=>draw([])}
      onPointerUp={async e=>{
        if(!draft.length||!e.isPrimary)return
        const points=[...draft,point(e)].slice(0,250)
        draw([]);warn("")
        try{await api.post(path+"/board",{school_id:school,gid,room,points,pen},config(school));refresh()}
        catch(err){warn(failure(err))}
      }}>
      {[...lines,{stroke:draft,pen}].map((line,i)=>line.stroke?.length?<polyline key={i} points={line.stroke.join(" ")}
        fill="none" stroke={line.pen} strokeWidth="5" strokeLinecap="round" strokeLinejoin="round"/>:null)}
    </svg>
    {error&&<p role="alert">{error}</p>}
  </section>
}
