"use client"

import {Attachment,Upload,Board,type Line} from "./community-media"
import {Connections,Devices,Safety} from "./community-connections"
import {Controls,readFeatures,Extras,details,ContentBody,channelLabels,prompts,type Format,type Content,type Features} from "./community-tools"
import {useEffect,useState} from "react"
import {Atom, BookOpen, Bookmark, Compass, Flag, Globe2, Home, LockKeyhole, MessageCircle,
  Plus, RefreshCw, Search, Send, Share2, ThumbsUp, Users, WholeWord, X} from "lucide-react"
import api from "@/lib/axios-setup"
import {Button} from "./ui/button"
import {config,field,muted} from "./portal-controls"
import {failure} from "./school-services"

type Policy={features:Features,enabled:boolean,exchange:boolean,creation:boolean,sharing:boolean}
type Group={features:Features,unread?:number,id:string,alias:string,title:string,topic:string,public:boolean,state:string|null,owner:boolean,members:number,shareable:boolean}
type Entry={details?:Line,id:string,alias:string,profile:string,created:string,body:string,mine:boolean,reported:boolean}
type Post=Omit<Entry,"details"> & Content & {gid:string,source:string|null,original:string,credit:string,likes:number,liked:boolean,
  saved:boolean,shares:number,comments:Entry[]}
type Data={policy:Policy,manage:boolean,groups:Group[],posts:Post[],more:boolean,requests:{gid:string,id:string,alias:string}[]}
type SendAction=(action:string,gid?:string,target?:string,extra?:object)=>Promise<boolean>
const path="/api/community"
const card="min-w-0 rounded-2xl border bg-card p-4 shadow-sm"
const row="flex flex-wrap items-center gap-2"
const actionStyle="flex min-w-0 flex-1 cursor-pointer items-center justify-center gap-1 rounded-lg py-2 text-xs font-semibold hover:bg-secondary sm:text-sm"
const colors=["from-teal-800 to-emerald-600","from-indigo-900 to-blue-500","from-rose-900 to-orange-500","from-sky-900 to-cyan-600"]

function Avatar({name}:{name:string}){
  const code=name.split(" ").at(-1)??name
  return <span aria-hidden className={"grid size-10 shrink-0 place-items-center rounded-full bg-gradient-to-br font-semibold text-white "+colors[code.charCodeAt(0)%4]}>{code.slice(0,2)}</span>
}
function Audience({group}:{group:Group}){
  return <span className="inline-flex items-center gap-1 text-xs">{group.public?<><Globe2 size={13}/>Public · across schools</>:<><LockKeyhole size={13}/>Private · school only</>}</span>
}
function Discussion({school,refresh,post:p,group:g,manage,send}:{school:string,refresh:()=>void,post:Post,group:Group,manage:boolean,send:SendAction}){
  const [expand,show]=useState(false)
  const [reply,write]=useState("")
  const [share,quote]=useState(false)
  const [caption,edit]=useState("")
  const run=(action:string,e:Omit<Entry,"details">=p)=>send(action,g.id,e.id)
  function options(e:Omit<Entry,"details">){
    return <div className={row+" text-xs text-muted-foreground"}>
      {e.reported&&<span className="text-destructive">Reported</span>}
      {manage&&e.reported&&<button onClick={()=>run("dismiss",e)}>Dismiss report</button>}
      {!manage&&!e.mine&&!e.reported&&<button className="flex items-center gap-1" onClick={()=>run("report",e)}><Flag size={13}/>Report</button>}
      {(manage||g.owner||e.mine)&&<button onClick={()=>confirm("Remove this from the group?")&&run("remove",e)}>Remove</button>}
      {(manage||g.owner)&&!e.mine&&<button onClick={()=>confirm("Block this member from the group?")&&send("block",g.id,e.profile)}>Block member</button>}
    </div>
  }
  const open=expand||manage||p.channel==="live"
  const thread=["post","rich","live"].includes(p.channel)
  const regular=p.channel==="post"||p.channel==="rich"
  return <article className={card+" space-y-3"}>
    <header className="flex items-start gap-3">
      <Avatar name={p.alias}/>
      <div className="min-w-0 flex-1"><h3 className="font-semibold">{p.alias}{p.mine&&" · You"}</h3>
        <div className={muted}>{g.title} · <time dateTime={p.created}>{new Date(p.created).toLocaleString(undefined,{dateStyle:"medium",timeStyle:"short"})}</time></div>
        <Audience group={g}/></div>
      {!manage&&regular&&<button aria-label="Save post" aria-pressed={p.saved} onClick={()=>run("save")}><Bookmark className={p.saved?"fill-primary text-primary":""} size={20}/></button>}
    </header>
    <ContentBody post={p} flags={g.features} manage={manage} choose={(action,choice)=>send(action,g.id,p.id,{choice})}/>
    {p.details.attachment&&<Attachment school={school} gid={g.id} entry={p.id} kind={p.details.attachment}/>}
    {p.channel==="live"&&(g.features.boards||manage)&&<Board school={school} room={p.id} gid={g.id} manage={manage}
      lines={p.comments.flatMap(c=>c.details?.stroke?[c.details]:[])} refresh={refresh}/>}
    {p.channel==="live"&&g.owner&&<Button variant="outline" onClick={()=>run("end")}>End room</Button>}
    {p.source&&<blockquote className="rounded-xl border bg-muted/40 p-4"><b className="text-sm">{p.credit}</b><p className="mt-2 whitespace-pre-wrap">{p.original}</p></blockquote>}
    <div className={row+" justify-between text-xs text-muted-foreground"}>
      <span className="flex items-center gap-1"><span className="rounded-full bg-blue-600 p-1 text-white"><ThumbsUp size={12}/></span>{p.likes}</span>
      {thread&&<button onClick={()=>show(!expand)}>{p.comments.length} {p.comments.length===1?"comment":"comments"} · {p.shares} {p.shares===1?"share":"shares"}</button>}
    </div>
    {!manage&&<div className="flex border-y py-1 text-muted-foreground">
      <button className={actionStyle+(p.liked?" text-blue-600":"")} aria-pressed={p.liked} onClick={()=>run("like")}><ThumbsUp size={16} fill={p.liked?"currentColor":"none"}/>Like</button>
      {thread&&<button className={actionStyle} onClick={()=>show(!expand)}><MessageCircle size={16}/>Comment</button>}
      {p.channel==="post"&&!p.source&&g.shareable&&<button className={actionStyle} onClick={()=>quote(!share)}><Share2 size={16}/>Share</button>}
    </div>}
    {options(p)}
    {share&&<form className="space-y-2 rounded-xl bg-muted p-3" onSubmit={async event=>{
      event.preventDefault()
      if(await send("share",g.id,p.id,{body:caption})){quote(false);edit("")}
    }}>
      <p className="text-sm">Share with {g.title} only</p>
      <textarea className={field} aria-label="Add a thought" value={caption} maxLength={3000} onChange={e=>edit(e.target.value)}/>
      <Button>Share to group</Button>
    </form>}
    {open&&p.comments.map(c=><div key={c.id} className="flex gap-2"><Avatar name={c.alias}/>
      <div className="min-w-0 space-y-1"><div className="rounded-2xl bg-secondary px-4 py-2 text-sm"><b>{c.alias}{c.mine&&" · You"}</b>
        <p className="whitespace-pre-wrap">{c.body}</p></div>{options(c)}</div></div>)}
    {thread&&open&&!manage&&<form className="flex gap-2" onSubmit={async e=>{
      e.preventDefault()
      if(await send("comment",g.id,p.id,{body:reply}))write("")
    }}><input className={field+" rounded-full bg-secondary"} placeholder="Write a comment…" aria-label="Comment" value={reply} required maxLength={3000} onChange={e=>write(e.target.value)}/>
      <Button size="icon" aria-label="Send comment" disabled={!reply.trim()}><Send/></Button></form>}
  </article>
}

export function Community({school}:{school:string}){
  const [data,set]=useState<Data>()
  const [error,warn]=useState("")
  const [busy,working]=useState(false)
  const [rev,reload]=useState(0)
  const [format,style]=useState<Format>("post")
  const [query,lookup]=useState("")
  const [view,tab]=useState("Feed")
  const [gid,select]=useState("")
  const [page,turn]=useState(0)
  const [search,find]=useState("")
  const [creating,create]=useState(false)
  const [draft,write]=useState("")
  const [dest,choose]=useState("")
  const [audience,lock]=useState("")
  const channel=({Stories:"story",Profiles:"profile",Chat:"chat",Live:"live",Discover:"discover",Recommended:"recommended"} as Record<string,string>)[view]||"feed"
  const refreshRate=channel==="chat"||channel==="live"?4000:channel==="story"||data?.policy.features.notifications?20000:0
  useEffect(()=>{
    if(!refreshRate)return
    const timer=setInterval(()=>{if(!document.hidden)reload(v=>v+1)},refreshRate)
    return ()=>clearInterval(timer)
  },[refreshRate])
  useEffect(()=>{
    const controller=new AbortController()
    api.get<Data>(path,{...config(school),signal:controller.signal,params:{school,view:channel,search:query,gid:gid||undefined,
      saved:view==="Saved",reports:view==="Reports",offset:page*20}}).then(r=>{
        if(!controller.signal.aborted){set(r.data);warn("")}
      }).catch(e=>{if(!controller.signal.aborted){set(undefined);warn(failure(e))}})
    return ()=>controller.abort()
  },[school,rev,view,gid,page,channel,query])
  function navigate(next:string,id=""){
    tab(next);select(id);lookup("");style("post");turn(0);find("");create(false);write("");lock("");choose("");set(undefined)
  }
  const send:SendAction=async(action,group,target,extra)=>{
    working(true);warn("")
    try{
      const body={school_id:school,...extra}
      if(action==="settings")await api.put(path+"/settings",body,config(school))
      else{
        const res=await api.post(path,{...body,action,gid:group,target},config(school))
        if(action==="create"||action==="join")navigate("Groups",res.data.gid)
        if(action==="close"||action==="leave")navigate("Groups")
        if(action==="post"){write("");lock("");turn(0);style("post")}
      }
      reload(v=>v+1)
      return true
    }catch(e){warn(failure(e));return false}
    finally{working(false)}
  }
  if(!data)return <div role="status">{error||"Loading community…"} {error&&<Button onClick={()=>reload(v=>v+1)}>Retry</Button>}</div>
  const {policy,groups,manage}=data
  if(!manage&&!policy.enabled)return <p className={card}>Your school has not enabled the learning community.</p>
  const joined=groups.filter(g=>g.state==="joined")
  const active=groups.find(g=>g.id===gid)
  const destination=joined.find(g=>g.id===(audience||gid||dest))??(!audience&&!gid&&!dest?joined[0]:undefined)
  const directory=view==="Groups"&&!gid
  const filtered=groups.filter(g=>(g.title+" "+g.topic).toLowerCase().includes(search.toLowerCase()))
  const flags=active?.features??policy.features
  const channels=[["Profiles","profile"],["Stories","story"],["Chat","chat"],["Live","live"],["Discover","discovery"],["Recommended","recommendations"]] as const
  const mode:Format=channel==="feed"?format:["discover","recommended"].includes(channel)?"post":channel as Format
  const alerts=groups.reduce((n,g)=>n+(g.unread??0),0)
  const canCompose=destination&&(mode==="post"||destination.features[mode])&&(mode!=="live"||destination.owner)
  const tabs=[["Feed",Home],["Groups",Users],manage?["Reports",Flag] as const:["Saved",Bookmark] as const] as const
  const settings=[["enabled","Enable the learning community"],["exchange","Allow public groups across participating schools"],
    ["creation","Let learners create groups"],["sharing","Allow sharing within groups"]] as const
  return <fieldset disabled={busy} className="min-w-0 space-y-4 rounded-2xl bg-secondary/60 p-2 wrap-anywhere sm:p-4">
    {manage&&<form className={card+" space-y-3"} onSubmit={e=>{
      e.preventDefault()
      const values=new FormData(e.currentTarget)
      send("settings",undefined,undefined,{features:readFeatures(values),...Object.fromEntries(settings.map(([k])=>[k,values.has(k)]))})
    }}>
      <h3 className="font-bold">Community settings</h3>
      {settings.map(([k,label])=><label key={k} className="flex gap-2 text-sm"><input type="checkbox" name={k} defaultChecked={policy[k]}/>{label}</label>)}
      <Controls flags={policy.features}/>
      <Button>Save settings</Button>
    </form>}
    <nav aria-label="Community" className={row+" rounded-xl border bg-card p-2"}>
      {tabs.map(([key,Icon])=><button key={key} className={actionStyle+(key===view?" bg-secondary text-primary":" text-muted-foreground")} onClick={()=>navigate(key)}><Icon size={17}/>{key}</button>)}
      <button aria-label="Refresh discussions" onClick={()=>reload(v=>v+1)}><RefreshCw size={16}/></button>
    </nav>
    <div className={row}>
      {channels.filter(([,key])=>flags[key]||manage).map(([label])=>
        <Button key={label} variant={view===label?"default":"outline"} onClick={()=>navigate(label,gid)}>{label}</Button>)}
      {gid&&view!=="Groups"&&<Button variant="outline" onClick={()=>navigate("Groups",gid)}>Group feed</Button>}
    </div>
    {!manage&&alerts>0&&<details className={card}><summary className="cursor-pointer font-semibold" aria-live="polite">{alerts} new group updates</summary>
      {groups.filter(g=>g.unread).map(g=><div key={g.id} className={row+" mt-2"}>
        <Button variant="link" onClick={()=>navigate("Groups",g.id)}>{g.title} ({g.unread})</Button>
        <Button variant="outline" onClick={()=>send("seen",g.id)}>Mark read</Button></div>)}</details>}
    {manage&&view==="Reports"&&<Safety school={school}/>}
    {view==="Recommended"&&<p className={muted}>From groups you joined, ranked by study partners you follow and groups where you like or save posts.</p>}
    {view==="Discover"&&<form className="flex gap-2" onSubmit={e=>{e.preventDefault();lookup(search);turn(0)}}>
      <input className={field} value={search} onChange={e=>find(e.target.value)} placeholder="Search popular posts and study notes" maxLength={100}/>
      <Button>Search</Button></form>}
    {error&&<p role="alert" className="rounded-xl bg-card p-3 text-destructive">{error}</p>}
    <div className="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1fr)_15rem]">
      <div className="min-w-0 space-y-4">
        {!gid&&(directory||view==="Feed")&&<div className={row+" justify-between"}>
          <h3 className="flex items-center gap-2 font-semibold"><Compass size={18}/>{directory?"Discover groups":"Study groups"}</h3>
          {!manage&&policy.creation&&<Button onClick={()=>create(!creating)}>{creating?<X/>:<Plus/>}{creating?"Cancel":"Create group"}</Button>}
        </div>}
        {creating&&<form className={card+" space-y-3"} onSubmit={e=>{
          e.preventDefault()
          const f=new FormData(e.currentTarget)
          send("create",undefined,undefined,{title:f.get("title"),topic:f.get("topic"),public:f.get("visibility")==="public"})
        }}>
          <input className={field} name="title" placeholder="Group name" aria-label="Group name" required maxLength={72}/>
          <input className={field} name="topic" placeholder="Subject or topic" aria-label="Subject or topic" required maxLength={50}/>
          <select className={field} name="visibility" aria-label="Visibility"><option value="private">Private · school only, approval required</option>
            {policy.exchange&&<option value="public">Public · learners from participating schools</option>}</select>
          <p className={muted}>Group names and topics are discoverable. Keep personal information out of them. Visibility is fixed when you create the group.</p>
          <Button>Create study group</Button>
        </form>}
        {directory&&<label className="flex items-center gap-2 rounded-full border bg-card px-4"><Search size={17}/>
          <input placeholder="Search groups and subjects" aria-label="Search groups" className="min-w-0 flex-1 py-3 text-sm" value={search} onChange={e=>find(e.target.value)}/></label>}
        {!gid&&(directory||view==="Feed")&&<div className={directory?"grid gap-3 sm:grid-cols-2":"flex gap-3 overflow-x-auto pb-2"}>
          {(directory?filtered:joined.length&&!manage?joined:groups).map((g,i)=>{
            const Icon=[Atom,BookOpen,WholeWord,Users][i%4]
            return <button key={g.id} onClick={()=>navigate("Groups",g.id)} className={"relative flex min-h-36 flex-col justify-end overflow-hidden rounded-2xl bg-gradient-to-br p-4 text-left text-white "+colors[i%4]+(directory?"":" w-44 shrink-0")}>
              <Icon className="absolute -top-3 -right-3 rotate-12 opacity-20" size={105}/>
              <span className="mb-auto text-xs font-medium">{g.topic}</span><b className="mt-4">{g.title}</b>
              <Audience group={g}/><span className="mt-1 text-xs">{g.members} members {g.state==="joined"?"· Joined":""}</span>
            </button>
          })}
          {directory&&!filtered.length&&<p>No groups found.</p>}
        </div>}
        {gid&&!active&&<p>Group unavailable.</p>}
        {active&&<section className={card+" space-y-3"}>
          <div className={row+" justify-between"}><h3 className="text-xl font-bold">{active.title}</h3><Button variant="ghost" onClick={()=>navigate("Groups")}>All groups</Button></div>
          <p>{active.topic} · {active.members} members</p><Audience group={active}/>
          <div className={row}>
            {!manage&&(!active.state||active.state==="left")&&<Button onClick={()=>send("join",gid)}>{active.public?"Join group":"Request to join"}</Button>}
            {active.state==="pending"&&<span>Awaiting approval</span>}
            {active.state==="blocked"&&<span>Access restricted</span>}
            {!active.owner&&["pending","joined"].includes(active.state??"")&&<Button variant="outline" onClick={()=>send("leave",gid)}>{active.state==="pending"?"Withdraw request":"Leave group"}</Button>}
            {(manage||active.owner)&&<Button variant="destructive" onClick={()=>confirm("Close this group for all members?")&&send("close",gid)}>Close group</Button>}
          </div>
          {active.owner&&data.requests.map(r=><div className={row} key={r.id}>{r.alias}<Button onClick={()=>send("approve",gid,r.id)}>Approve</Button><Button variant="outline" onClick={()=>send("block",gid,r.id)}>Decline and block</Button></div>)}
        </section>}
        {audience&&!destination&&<p role="alert">Your selected group is unavailable. This draft cannot be posted.</p>}
        {active&&!active.public&&active.state==="joined"&&!manage&&flags.following&&<Connections key={gid} school={school} gid={gid} flags={flags}/>}
        {active&&active.state==="joined"&&!manage&&channel==="feed"&&flags.rich&&(flags.pdf||flags.videos)&&
          <Upload key={gid} school={school} gid={gid} flags={flags} refresh={()=>{turn(0);reload(v=>v+1)}}/>}
        {!gid&&!manage&&channel!=="feed"&&channel!=="recommended"&&channel!=="discover"&&<select aria-label="Open group" className={field} value={gid} onChange={e=>navigate(view,e.target.value)}>
          <option value="">All joined groups · choose one to contribute</option>
          {joined.filter(g=>g.features[mode as Exclude<Format,"post">]).map(g=><option key={g.id} value={g.id}>{g.title}</option>)}
        </select>}
        {!directory&&view!=="Saved"&&channel!=="discover"&&(gid||channel==="feed")&&!manage&&destination&&canCompose&&<form key={destination.id+mode} className={card+" space-y-3"} onSubmit={async e=>{
          e.preventDefault()
          const form=e.currentTarget
          try{
            const content=await details(new FormData(form))
            if(await send("post",destination.id,undefined,{body:draft,channel:mode,details:content}))form.reset()
          }catch(err){warn(err instanceof Error?err.message:"Unable to prepare post")}
        }}>
          {channel==="feed"&&destination.features.rich&&<Button type="button" variant="outline" onClick={()=>style(mode==="rich"?"post":"rich")}>{mode==="rich"?"Plain post":"Add image, code or poll"}</Button>}
          <Extras channel={mode} flags={destination.features}/>

          <div className="flex items-start gap-2"><Avatar name={destination.alias}/><textarea className={field+" min-w-0 flex-1 resize-none rounded-2xl bg-secondary"} value={draft} onChange={e=>{write(e.target.value);lock(e.target.value?destination.id:"")}} placeholder={prompts[mode]} aria-label="New post" required maxLength={mode==="profile"?300:3000}/></div>
          <div className={row+" justify-between border-t pt-3"}>
            <select aria-label="Post to group" className="min-w-0 max-w-full flex-1 truncate text-sm" value={destination.id} disabled={!!gid||!!draft||mode==="rich"} onChange={e=>choose(e.target.value)}>{joined.map(g=><option key={g.id} value={g.id}>{g.title}</option>)}</select>
            <Button disabled={!draft.trim()}><Send/>{channelLabels[mode]}</Button>
          </div><div className={row+" text-xs text-muted-foreground"}>{destination.alias} · <Audience group={destination}/></div>
        </form>}
        {!directory&&data.posts.map(p=><Discussion school={school} refresh={()=>reload(v=>v+1)} key={p.id} post={p} group={groups.find(g=>g.id===p.gid)!} manage={manage} send={send}/>)}
        {!directory&&!data.posts.length&&<div className={card}>{view==="Saved"?"No saved posts yet.":view==="Reports"?"No reported discussions.":channel!=="feed"?"No activity here yet.":!manage&&!destination?"Join a group to see its discussions.":"No discussions yet."}
          {!gid&&view==="Feed"&&<Button variant="link" onClick={()=>navigate("Groups")}>Explore groups</Button>}</div>}
        {!directory&&<div className={row}>{page>0&&<Button onClick={()=>turn(page-1)}>Newer</Button>}{data.more&&<Button onClick={()=>turn(page+1)}>Older</Button>}</div>}
      </div>
      <aside className="min-w-0 space-y-4">
        {!manage&&policy.features.push&&<Devices school={school}/>}
        <section className={card+" space-y-3"}><h3 className="font-bold">{manage?"Hosted groups":"My groups"}</h3>
          {(manage?groups:joined).map(g=><button key={g.id} className="block w-full rounded-lg p-2 text-left text-sm hover:bg-secondary" onClick={()=>navigate("Groups",g.id)}>
            <b>{g.title}</b><br/>{g.members} members {data.requests.some(r=>r.gid===g.id)&&"· Requests"}</button>)}
          <Button variant="outline" onClick={()=>navigate("Groups")}>Browse groups</Button>
        </section>
        <section className={card+" space-y-2 text-sm"}><h3 className="font-bold">Study safely</h3>
          <p>Use your group alias. Keep phone numbers, addresses and school records private. Report anything unsafe to the host school.</p>
          <p className={muted}>Group owners and host school administrators can moderate discussions.</p>
        </section>
      </aside>
    </div>
  </fieldset>
}
