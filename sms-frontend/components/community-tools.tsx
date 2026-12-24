"use client"

import Image from "next/image"
import {Button} from "./ui/button"
import {field,muted} from "./portal-controls"

export const tools={
  photos:"Profile photos (requires profiles)",following:"Following in private groups",
  private:"Private contact (requires following)",voice:"Voice calls (requires private contact)",
  video_calls:"Video calls (requires private contact)",videos:"Video posts (requires rich posts)",
  pdf:"PDF posts (requires rich posts)",boards:"Whiteboards (requires live rooms)",
  push:"Device alerts for private contact",recommendations:"Recommended posts",
  profile:"Study profiles",rich:"Rich posts and polls",story:"Stories",reactions:"Reactions",
  chat:"Group chat",live:"Live study rooms",notifications:"Activity alerts",discovery:"Knowledge discovery",
}
export type Features=Record<keyof typeof tools,boolean>&{file_mb:number,call_minutes:number,story_hours:number,live_minutes:number,labels:string[]}
export type Format="profile"|"rich"|"story"|"chat"|"live"|"post"
export type Content={
  channel:Format,expires?:string,details:{attachment?:string,heading?:string,image?:string,code?:string,options?:string[],accent?:string},
  reactions:Record<string,number>,votes:Record<string,number>,reaction?:string,vote?:string
}
export function Controls({flags}:{flags:Features}){
  return <div className="grid gap-3 rounded-xl border p-4 text-sm sm:grid-cols-2">
    {Object.entries(tools).map(([key,label])=><label key={key} className="flex gap-2">
      <input name={key} type="checkbox" defaultChecked={flags[key as keyof typeof tools]}/>{label}</label>)}
    <label>File limit in MB<input type="number" name="file_mb" min="1" max="20" required defaultValue={flags.file_mb} className={field}/></label>
    <label>Call limit in minutes<input type="number" name="call_minutes" min="1" max="60" required defaultValue={flags.call_minutes} className={field}/></label>
    <label>Story lifetime in hours<input type="number" name="story_hours" min="1" max="168" required defaultValue={flags.story_hours} className={field}/></label>
    <label>Room length in minutes<input type="number" name="live_minutes" min="5" max="240" required defaultValue={flags.live_minutes} className={field}/></label>
    <label className="sm:col-span-2">Reaction names · up to 8, separated by commas
      <input name="labels" className={field} defaultValue={flags.labels.join(", ")} required/></label>
    <p className={muted+" sm:col-span-2"}>Cross-school groups use features and reaction names enabled by both schools. The shorter time limit applies when publishing.</p>
  </div>
}
export function readFeatures(f:FormData){
  return {...Object.fromEntries(Object.keys(tools).map(key=>[key,f.has(key)])),file_mb:Number(f.get("file_mb")),call_minutes:Number(f.get("call_minutes")),story_hours:Number(f.get("story_hours")),
    live_minutes:Number(f.get("live_minutes")),labels:String(f.get("labels")).split(",").map(s=>s.trim()).filter(Boolean)}
}

export const channelLabels={profile:"Update profile",story:"Add story",chat:"Send message",live:"Start room",rich:"Publish",post:"Post"}
export const prompts={profile:"Introduce your learning goals. Leave out contact details.",story:"Share a study highlight…",
  chat:"Message the whole group…",live:"What will the group work on together?",rich:"Explain your idea or ask a question…",post:"Ask a question or share what you learned…"}

export function Extras({channel,flags}:{channel:Format,flags:Features}){
  if(channel==="chat")return <p className={muted}>Everyone in this group and host school moderators can read these messages.</p>
  if(channel==="live")return <p className={muted}>Open a {flags.live_minutes}-minute room. Use the discussion for live questions and answers.</p>
  return <>
    {channel==="story"&&<p className={muted}>Visible to members for {flags.story_hours} hours.</p>}
    {(channel==="profile"||channel==="story")&&<select aria-label="Card colour" name="accent" className={field}>
      <option value="mint">Mint</option><option value="indigo">Indigo</option><option value="amber">Amber</option><option value="rose">Rose</option>
    </select>}
    {(channel==="profile"||channel==="rich")&&<input className={field} name="heading" maxLength={90} placeholder={channel==="profile"?"Subjects and interests":"Post title"}/>}
    {channel==="profile"&&flags.photos&&<label className="block text-sm">Profile photo · visible to this group, up to 470 KB
      <input type="file" name="image" className={field} accept="image/jpeg,image/png,image/webp"/></label>}
    {channel==="rich"&&<>
      <textarea className={field+" font-mono"} name="code" placeholder="Optional code or formula" maxLength={1800}/>
      <textarea className={field} name="options" placeholder="Poll choices, one per line (2–6)"/>
      <label className="block text-sm">Illustration · JPEG, PNG or WebP up to 470 KB
        <input className={field} type="file" name="image" accept="image/jpeg,image/png,image/webp"/></label>
    </>}
  </>
}
export async function details(form:FormData){
  const image=form.get("image")
  let encoded=""
  if(image instanceof File&&image.size){
    if(image.size>470000)throw Error("Choose an image under 470 KB.")
    encoded=await new Promise<string>((resolve,reject)=>{
      const reader=new FileReader()
      reader.onload=()=>resolve(String(reader.result).split(",")[1])
      reader.onerror=()=>reject(Error("Could not read the image."))
      reader.readAsDataURL(image)
    })
  }
  return {heading:form.get("heading")||"",accent:form.get("accent")||"mint",code:form.get("code")||"",image:encoded,
    options:String(form.get("options")||"").split("\n").map(s=>s.trim()).filter(Boolean)}
}

const tones:Record<string,string>={mint:"from-teal-900 to-emerald-600",indigo:"from-indigo-950 to-blue-600",
  amber:"from-orange-950 to-amber-600",rose:"from-fuchsia-950 to-rose-600"}
export function ContentBody({post:p,flags,manage,choose}:{post:Content&{body:string},flags:Features,manage:boolean,choose:(action:string,choice:string)=>void}){
  const d=p.details
  const decorated=p.channel==="profile"||p.channel==="story"
  return <>
    <section className={decorated?"space-y-3 rounded-2xl bg-gradient-to-br p-6 text-white "+tones[d.accent||"mint"]:"space-y-2"}>
      {d.heading&&<h4 className="text-lg font-bold">{d.heading}</h4>}
      {p.body&&<p className="whitespace-pre-wrap leading-relaxed">{p.body}</p>}
      {d.image&&<Image unoptimized width={900} height={600} className={p.channel==="profile"?"size-24 rounded-full border-4 border-white object-cover":"h-auto max-h-96 w-full rounded-xl object-contain"} alt={p.body} src={"data:image/jpeg;base64,"+d.image}/>}
      {d.code&&<pre className="overflow-auto rounded-xl bg-slate-950 p-4 text-sm text-emerald-100"><code>{d.code}</code></pre>}
      {d.options?.map(o=><button key={o} disabled={manage} aria-pressed={p.vote===o} onClick={()=>choose("vote",o)}
        className="flex w-full justify-between rounded-lg border p-3 text-left aria-pressed:bg-secondary"><span>{o}</span><b>{p.votes[o]??0}</b></button>)}
      {p.expires&&<p className="text-xs">Ends {new Date(p.expires).toLocaleString()}</p>}
    </section>
    {flags.reactions&&<div className="flex flex-wrap gap-1">{flags.labels.map(label=>
      <Button key={label} disabled={manage} size="sm" variant={p.reaction===label?"default":"outline"} aria-pressed={p.reaction===label}
        onClick={()=>choose("react",label)}>{label} {p.reactions[label]||""}</Button>)}</div>}
  </>
}
