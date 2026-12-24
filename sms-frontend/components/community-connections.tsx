"use client"

import {useEffect,useRef,useState} from "react"
import {Button} from "./ui/button"
import {config,field,muted} from "./portal-controls"
import api from "@/lib/axios-setup"
import {failure} from "./school-services"
import type {Features} from "./community-tools"

const path="/api/community"
const row="flex flex-wrap items-center gap-2"
const box="min-w-0 space-y-3 rounded-2xl border bg-card p-4 text-sm"
type Member={id:string,alias:string,following:boolean,consent:boolean,mutual:boolean,blocked:boolean}
type Call={id:string,peer:string,mine:boolean,state:string,kind:string,offer?:string,answer?:string,expires:string}
type People={members:Member[],messages:{id:string,body:string,mine:boolean,reported:boolean}[],calls:Call[],relay:RTCIceServer|null,configured:boolean}
type Run=(action:string,item?:string,sdp?:string)=>Promise<boolean>

export function Devices({school}:{school:string}){
  const [message,tell]=useState("")
  async function change(remove:boolean){
    try{
      if(!("serviceWorker" in navigator)||!("PushManager" in window))throw Error("Push is unavailable in this browser.")
      const opts=config(school)
      const key=remove?null:(await api.get(path+"/devices",{...opts,params:{school}})).data.key
      if(!remove&&!key)throw Error("Your school has not configured push delivery.")
      if(!remove&&await Notification.requestPermission()!=="granted")throw Error("Device permission is required.")
      const sw=await navigator.serviceWorker.register("/study-alerts.js",{scope:"/study-alerts/"})
      if(!sw.active)await new Promise<void>((resolve,reject)=>{
        const worker=sw.installing??sw.waiting
        if(!worker)return reject(Error("Try again after the worker activates."))
        worker.addEventListener("statechange",()=>{if(worker.state==="activated")resolve();if(worker.state==="redundant")reject(Error("Registration failed."))})
      })
      let sub=await sw.pushManager.getSubscription()
      if(!sub&&!remove)sub=await sw.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:key})
      if(sub){
        await api.post(path+"/devices",{school_id:school,endpoint:sub.endpoint,remove,...sub.toJSON().keys},opts)
        if(remove)await sub.unsubscribe()
      }
      tell(remove?"Alerts disabled on this device.":"Private updates enabled. No message text appears on the lock screen.")
    }catch(e){tell(e instanceof Error?e.message:failure(e))}
  }
  return <div className={box}><b>Device alerts</b><p>Use a personal device. Alerts can appear after signing out.</p>
    <div className={row}><Button onClick={()=>change(false)}>Enable alerts</Button><Button variant="outline" onClick={()=>change(true)}>Disable alerts</Button></div>
    <p role="status">{message}</p></div>
}

async function gather(pc:RTCPeerConnection){
  if(pc.iceGatheringState!=="complete")await new Promise<void>((resolve,reject)=>{
    const timeout=setTimeout(()=>reject(Error("Relay timed out")),12000)
    pc.onicegatheringstatechange=()=>{if(pc.iceGatheringState==="complete"){clearTimeout(timeout);resolve()}}
  })
  const sdp=pc.localDescription?.sdp
  if(!sdp?.includes(" typ relay"))throw Error("School relay unavailable")
  return sdp
}

function Session({call,turn,run}:{call:Call,turn:RTCIceServer,run:Run}){
  const local=useRef<HTMLVideoElement>(null)
  const remote=useRef<HTMLVideoElement>(null)
  const pc=useRef<RTCPeerConnection|null>(null)
  const stream=useRef<MediaStream|null>(null)
  const [status,set]=useState("Ready")
  const [mutedAudio,mute]=useState(false)
  const [active,start]=useState(false)
  function stop(){
    stream.current?.getTracks().forEach(t=>t.stop())
    pc.current?.close()
    pc.current=null
  }
  useEffect(()=>{
    const timer=setTimeout(stop,Math.max(0,Date.parse(call.expires)-Date.now()))
    return ()=>{clearTimeout(timer);stop()}
  },[call.expires])
  useEffect(()=>{
    const peer=pc.current
    if(call.mine&&call.answer&&peer&&peer.signalingState==="have-local-offer")
      peer.setRemoteDescription({type:"answer",sdp:call.answer}).catch(()=>{stop();set("Call could not connect")})
  },[call.answer,call.mine])
  async function connect(){
    try{
      start(true);set("Connecting…")
      const peer=new RTCPeerConnection({iceServers:[turn],iceTransportPolicy:"relay"})
      pc.current=peer
      peer.ontrack=e=>{if(remote.current)remote.current.srcObject=e.streams[0]}
      peer.onconnectionstatechange=()=>{
        if(peer.connectionState==="failed"){stop();set("Connection failed")}
        if(peer.connectionState==="connected")set("Connected")
      }
      const media=await navigator.mediaDevices.getUserMedia({audio:true,video:call.kind==="video"})
      if(pc.current!==peer){media.getTracks().forEach(t=>t.stop());return}
      stream.current=media
      if(local.current)local.current.srcObject=media
      media.getTracks().forEach(t=>peer.addTrack(t,media))
      if(!call.mine)await peer.setRemoteDescription({type:"offer",sdp:call.offer!})
      await peer.setLocalDescription(call.mine?await peer.createOffer():await peer.createAnswer())
      if(!await run(call.mine?"offer":"answer",call.id,await gather(peer)))throw Error()
    }catch{stop();set("Could not connect. Check device permission and the school relay.")}
  }
  return <div className="space-y-2">
    <p>{call.kind==="video"?"Video":"Voice"} call · {status}</p>
    <div className={call.kind==="video"?"grid grid-cols-2 gap-2":"hidden"}>
      <video ref={remote} autoPlay playsInline className="w-full rounded-lg bg-black"/>
      <video ref={local} autoPlay muted playsInline className="w-full rounded-lg bg-black"/>
    </div>
    <div className={row}>
      {!active&&<Button disabled={!call.mine&&!call.offer} onClick={connect}>{call.mine||call.offer?"Join with "+(call.kind==="video"?"camera and mic":"microphone"):"Waiting for caller"}</Button>}
      {active&&<Button variant="outline" onClick={()=>{stream.current?.getAudioTracks().forEach(t=>t.enabled=mutedAudio);mute(!mutedAudio)}}>{mutedAudio?"Unmute":"Mute"}</Button>}
      <Button variant="destructive" onClick={()=>{stop();run("end",call.id)}}>Hang up</Button>
    </div>
  </div>
}

export function Connections({school,gid,flags}:{school:string,gid:string,flags:Features}){
  const [data,set]=useState<People>()
  const [peer,pick]=useState("")
  const [message,write]=useState("")
  const [error,warn]=useState("")
  const [rev,refresh]=useState(0)
  const [reported,mark]=useState("")
  useEffect(()=>{
    let stale=false
    let timer:ReturnType<typeof setTimeout>
    const read=async()=>{
      try{
        const r=await api.get<People>(path+"/contacts",{...config(school),params:{school,gid,peer:peer||undefined},timeout:6000})
        if(!stale){set(r.data)}
      }catch(e){if(!stale){set(undefined);warn(failure(e))}}
      finally{if(!stale)timer=setTimeout(read,peer?2500:8000)}
    }
    void read()
    return ()=>{stale=true;clearTimeout(timer)}
  },[school,gid,peer,rev])
  const m=data?.members.find(x=>x.id===peer)
  const call=data?.calls.find(c=>c.peer===peer)
  const run:Run=async(action,item,sdp)=>{
    try{
      await api.post(path+"/contacts",{school_id:school,gid,peer,action,item,sdp,body:action==="message"?message:""},config(school))
      warn("");refresh(v=>v+1)
      if(action==="message")write("")
      if(action==="report"&&item)mark(item)
      return true
    }catch(e){warn(failure(e));return false}
  }
  return <section className={box}>
    <h3 className="font-semibold">Study partners</h3>
    <p className={muted}>Private groups only. Both learners must follow and allow contact. Reported messages are shared with your school administrator.</p>
    <select aria-label="Study partner" className={field} value={peer} onChange={e=>{pick(e.target.value);set(undefined);write("");warn("")}}>
      <option value="">Select a learner</option>
      {data?.members.map(person=><option key={person.id} value={person.id}>{person.alias}{person.following?" · Following":""}{data.calls.some(c=>c.peer===person.id&&!c.mine)?" · Incoming call":""}</option>)}
    </select>
    {error&&<p role="alert">{error}</p>}
    {m&&data&&<>
      <div className={row}>
        {!m.blocked&&<Button onClick={()=>run(m.following?"unfollow":"follow")}>{m.following?"Unfollow":"Follow"}</Button>}
        {flags.private&&m.following&&<Button variant="outline" onClick={()=>run(m.consent?"revoke":"consent")}>{m.consent?"Revoke contact":"Allow private contact"}</Button>}
        <Button variant="destructive" onClick={()=>run(m.blocked?"unblock":"block")}>{m.blocked?"Unblock":"Block"}</Button>
      </div>
      {m.mutual&&flags.private&&<>
        <div className="max-h-72 space-y-2 overflow-y-auto">
          {data.messages.map(msg=><div key={msg.id} className={"w-fit max-w-[90%] rounded-xl px-3 py-2 "+(msg.mine?"ml-auto bg-primary text-primary-foreground":"bg-secondary")}>
            <p>{msg.body}</p>{!msg.mine&&<button className="text-xs underline" disabled={msg.reported} onClick={()=>run("report",msg.id)}>{msg.reported?"Reported":"Report message"}</button>}
          </div>)}
        </div>
        <form className={row} onSubmit={e=>{e.preventDefault();run("message")}}>
          <input className={field+" flex-1"} placeholder="Private message" required maxLength={1500} value={message} onChange={e=>write(e.target.value)}/>
          <Button disabled={!message.trim()}>Send</Button>
        </form>
        {(flags.voice||flags.video_calls)&&!data.configured&&<p>Calls need a configured school relay.</p>}
        {data.configured&&!call&&<div className={row}>
          {flags.voice&&<Button variant="outline" onClick={()=>run("voice")}>Voice call</Button>}
          {flags.video_calls&&<Button variant="outline" onClick={()=>run("video")}>Video call</Button>}
        </div>}
        {call&&!call.mine&&<Button variant="outline" disabled={reported===call.id} onClick={()=>run("report",call.id)}>{reported===call.id?"Call reported":"Report call"}</Button>}
        {call?.state==="invited"&&<div className={row}>
          <p>{call.mine?"Calling…":"Incoming "+call.kind+" call"}</p>
          {!call.mine&&<Button onClick={()=>run("accept",call.id)}>Accept</Button>}
          <Button variant="outline" onClick={()=>run("end",call.id)}>{call.mine?"Cancel":"Decline"}</Button>
        </div>}
        {call?.state==="accepted"&&data.relay&&<Session key={call.id} call={call} turn={data.relay} run={run}/>}
      </>}
    </>}
  </section>
}

export function Safety({school}:{school:string}){
  const [rows,set]=useState<{id:string,kind:string,alias:string,title:string,body:string}[]>()
  const [error,warn]=useState("")
  useEffect(()=>{api.get(path+"/safety",{...config(school),params:{school}}).then(r=>set(r.data)).catch(e=>warn(failure(e)))},[school])
  return <section className={box}><b>Reported private contact</b>{error&&<p>{error}</p>}
    {rows?.map(r=><div key={r.id} className="rounded-lg bg-muted p-3"><b>{r.title} · {r.alias}</b><p>{r.body||r.kind}</p></div>)}
    {rows?.length===0&&<p>No private reports.</p>}</section>
}
