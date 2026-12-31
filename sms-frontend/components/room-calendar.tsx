"use client"

import {useEffect, useId, useRef, useState, type FormEvent} from "react"
import {isAxiosError,type AxiosResponse} from "axios"
import {useAppSelector} from "@/store/hooks"
import {useSchoolWorkspace} from "@/provider/school_workspace_provider"
import api from "@/lib/axios-setup"
import {failure} from "./school-services"
import {Button} from "./ui/button"
import {Input} from "./ui/input"
import {FormDialog} from "./ui/form-dialog"
import {focusStatus} from "@/lib/focus-status"

import type {TeachingAssignment} from "@/api/academic"

type Rules={revision:number,opens:string|null,closes:string|null,closed_days:number[],confirmed_interviews:boolean,show_assessments:boolean,show_bookings:boolean}
type Exam={id:string,title:string,class_id:string,teacher:string|null,subject:string,year:string,term:string}
type Room={id:string,name:string,capacity:number|null,revision:number,facilities:string[]}
type Period={period?:string,original?:string,room:string|null,starts:string,ends:string,assignment:string|null}
type Booking=Period & {assessment?:string,name:string,id:string,purpose:string,revision:number,size:number}
type ReservationState={id:string,day:string|null,revision:number|null}
type Calendar={review_booking?:ReservationState,rules:Rules,assessments:Exam[],interviews:Period[],changes:(Period & {moved_to:string|null})[],day:string,holiday:string|null,rooms:Room[],unconfirmed:string[],lessons:Period[],bookings:Booking[]}
type PendingSlot={day:string,room:string,starts:string,ends:string}
type SettingsReview={review:"room"|"rules",day:string}
type ActionReview={review:"skip"|"restore",day:string,target:string}
type MoveReview={review:"move",day:string,target:string,requested:string,previous:string}
type EditReview={review:"reschedule"|"cancel",day:string,target:string,requested:string,revision:number}
type CalendarReview=SettingsReview|ActionReview|MoveReview|EditReview
type CalendarNotice={id:string}|{unconfirmed:true}|CalendarReview

// A fresh read establishes the current state, never who made the change.
function reviewResult(review:CalendarReview,calendar:Calendar){
  if(!("target" in review)){
    return "Could not confirm the save. Check "+(review.review==="room"?"Room directory":"Scheduling rules")+" before editing again."
  }
  if(review.review==="reschedule"){
    const row=calendar.bookings.find(b=>b.id===review.target)
    if(!row)return "This booking is no longer listed. Review the calendar before reserving again."
    return (row.revision===review.revision?"The original booking is still listed.":"The booking has changed.")+
      " Review the current reservation on "+calendar.day+" at "+row.starts.slice(0,5)+" before editing again."
  }
  if(review.review==="cancel"){
    const row=calendar.bookings.find(b=>b.id===review.target)
    if(!row)return "The booking is no longer listed on this date."
    if(row.revision===review.revision)return "The booking is still listed. Review it before cancelling again."
    return "The booking has changed. Review it on "+calendar.day+" at "+row.starts.slice(0,5)+" before cancelling again."
  }
  const change=calendar.changes.find(row=>row.period===review.target)
  if(change?.moved_to)return "The lesson moved to "+change.moved_to+". Review the new date."
  if(change)return "The lesson is currently skipped on this date."
  return calendar.lessons.some(row=>row.period===review.target)
    ?"The lesson is on the timetable for this date."
    :"The lesson is not listed. Review the timetable before making changes."
}
// Never infer a successful edit from slot occupancy. Verify the same revision
// across all dates, including a third date chosen by another editor.
function consistentReservation(view:Calendar,review:EditReview,current:ReservationState){
  const state=view.review_booking
  if(!state||state.id!==review.target||state.day!==current.day||state.revision!==current.revision)return false
  const linked=view.bookings.filter(b=>b.id===review.target)
  if(state.day===null)return state.revision===null&&linked.length===0
  if(!/^\d{4}-\d{2}-\d{2}$/.test(state.day)||state.revision===null||
    !Number.isSafeInteger(state.revision)||state.revision<review.revision)return false
  if(state.revision===review.revision&&state.day!==review.day)return false
  return view.day===state.day?linked.length===1&&linked[0].revision===state.revision:linked.length===0
}

type Dialog={kind:"rules"}|{kind:"skip"|"restore",lesson:Period}|{kind:"room",room?:Room,name?:string}|{kind:"booking",lesson?:Period,exam?:Exam,item?:Booking}|{kind:"cancel",item:Booking}
const card="space-y-3 rounded-xl border bg-card p-4 text-sm min-w-0 [overflow-wrap:anywhere]"
const field="block w-full min-w-0 rounded-lg border bg-background px-2 py-3"
const root="/api/rooms"
const roomHeaders=(school:string,actor:string)=>({"X-School-ID":school,"X-Tutor-Expected-Actor":actor})
const denied=(e:unknown)=>isAxiosError(e)&&[401,403].includes(e.response?.status??0)
const wallTime=(time:string)=>time.length===5?time+":00":time

type CalendarProps={school:string,assignments:TeachingAssignment[],label:(id:string)=>string}

function matchesCalendar(reply:AxiosResponse<Calendar>,school:string,actor:string,day:string){
  return reply.headers["x-tutor-user-id"]===actor&&reply.headers["x-tutor-school-id"]===school&&
    (!day||reply.data.day===day)
}

export function RoomCalendar(props:CalendarProps){
  const actor=useAppSelector(state=>state.auth.user?.id)
  return actor?<CalendarBody key={actor+":"+props.school} {...props} actor={actor}/>:null
}

function CalendarBody({school,assignments,label,actor}:CalendarProps&{actor:string}){
  const {verifySchoolSession}=useSchoolWorkspace()
  const [day,select]=useState(""),[data,load]=useState<Calendar>(),[version,refresh]=useState(0)
  const [error,fail]=useState(""),[dialog,open]=useState<Dialog>(),[busy,wait]=useState(false)
  const [pending,setPending]=useState<PendingSlot|CalendarReview>()
  const [notice,setNotice]=useState<CalendarNotice>()
  const reviewNotice=useRef<HTMLParagraphElement>(null)
  const dateCheck=useRef<MoveReview|EditReview|null>(null)
  useEffect(()=>{
    // The loading panel and its focused retry button have just unmounted.
    // Publish the updated description before sending focus to the result.
    if(data&&notice&&"review" in notice&&reviewNotice.current)return focusStatus(reviewNotice.current)
  },[data,notice])
  const recoveryId=useId()
  const retryCalendar=useRef<HTMLButtonElement>(null)
  const checkSlot=useRef<HTMLButtonElement>(null)
  const submitting=useRef(false)
  const bookingError=useRef<HTMLDivElement>(null)
  useEffect(()=>{
    if(!data&&error)retryCalendar.current?.focus()
    if((dialog?.kind!=="booking"&&!pending)||busy||!error)return
    // The form disables the submit control after session verification.
    // FocusScope can return focus to the dialog one paint after it is
    // re-enabled. Repair only stranded focus, never a user's next choice.
    const target=pending?checkSlot.current:bookingError.current
    if(!target)return
    const container=target.closest('[role="dialog"]')
    const deadline=performance.now()+350
    let frame=0,initial=true
    function stop(){
      cancelAnimationFrame(frame)
      document.removeEventListener("keydown",stop,true)
      document.removeEventListener("pointerdown",stop,true)
    }
    function restore(){
      if(!target?.isConnected||document.hidden||document.querySelector("dialog[open]"))return stop()
      const active=document.activeElement
      if(initial||active===document.body||active===container){
        initial=false
        if(active!==target)target.focus()
      }else if(active!==target)return stop()
      if(performance.now()<deadline)frame=requestAnimationFrame(restore)
      else stop()
    }
    document.addEventListener("keydown",stop,true)
    document.addEventListener("pointerdown",stop,true)
    frame=requestAnimationFrame(restore)
    return stop
  },[pending,busy,data,error,dialog])
  const bookButton=useRef<HTMLButtonElement>(null)
  const dateField=useRef<HTMLInputElement>(null)
  const restoreBookingFocus=useRef(false)
  // Saving refreshes the calendar and replaces the button that opened the form.
  useEffect(()=>{
    if(dialog||!data||!restoreBookingFocus.current)return
    const frame=requestAnimationFrame(()=>{
      restoreBookingFocus.current=false
      if(document.activeElement!==document.body)return
      const button=bookButton.current
      if(button&&!button.disabled)button.focus()
      else dateField.current?.focus()
    })
    return ()=>cancelAnimationFrame(frame)
  },[dialog,data])
  useEffect(()=>{
    if(!actor)return
    const ctl=new AbortController()
    const review=dateCheck.current
    const bookingId=review&&"revision" in review?review.target:undefined
    async function read(date:string){
      const reply=await api.get<Calendar>(root,{
        headers:{...roomHeaders(school,actor),"Cache-Control":"no-cache"},params:{day:date||undefined,review_booking:bookingId},
        signal:ctl.signal,skipAuthRefresh:!!review
      })
      if(!matchesCalendar(reply,school,actor,date))return null
      return reply.data
    }
    async function refreshDay(){
      const source=await read(day)
      if(!source||!review||ctl.signal.aborted)return source
      if("revision" in review){
        const current=source.review_booking
        if(!current||!consistentReservation(source,review,current))return null
        const dates=new Set([review.requested])
        if(current.day)dates.add(current.day)
        dates.delete(day)
        let result=source
        for(const date of dates){
          const view=await read(date)
          if(!view||ctl.signal.aborted||!consistentReservation(view,review,current))return null
          if(date===current.day)result=view
        }
        return result
      }
      const move=review
      // A competing edit can put the occurrence on a third date. Require
      // agreement between the original exception and its linked reservation.
      const actual=source.changes.find(row=>row.period===move.target)?.moved_to
      const dates=new Set([day,move.previous,move.requested])
      if(actual)dates.add(actual)
      for(const date of dates){
        const view=date===day?source:await read(date)
        if(!view||ctl.signal.aborted)return null
        const linked=view.bookings.filter(row=>row.period===move.target&&row.original===day)
        if(linked.length!==(actual===date?1:0))return null
      }
      return source
    }
    refreshDay().then(view=>{
      if(ctl.signal.aborted)return
      if(!view){fail("Could not verify this calendar. Retry to check the school and account.");return}
      load(view)
    }).catch(e=>{
      if(ctl.signal.aborted)return
      if(review&&denied(e)){window.location.reload();return}
      fail(failure(e))
    })
    return ()=>ctl.abort()
  },[school,day,version,actor])
  function change(date:string,result?:CalendarNotice){
    dateCheck.current=result&&"review" in result&&"requested" in result?result:null
    setNotice(result)
    load(undefined);select(date);fail("");refresh(v=>v+1)
  }
  if(!data)return <div role="status" aria-atomic="true">
    <span id={recoveryId}>
      {notice&&("review" in notice?("target" in notice?"Checking schedule. ":"Save status unknown. "):"id" in notice?"Booking saved. ":"Booking status unknown. ")}
      {error?(notice?"Could not refresh the calendar.":error):"Loading school calendar…"}
    </span>
    {error&&<Button ref={retryCalendar} aria-describedby={recoveryId} onClick={()=>change(day,notice)}>Retry</Button>}
  </div>
  const room=dialog?.kind==="room"?dialog.room:undefined
  const item=dialog&&"item" in dialog?dialog.item:undefined
  const lesson=dialog&&"lesson" in dialog?dialog.lesson:undefined
  const exam=dialog?.kind==="booking"?dialog.exam:undefined
  const cfg=data.rules
  const title=dialog?.kind==="rules"?"Scheduling rules":dialog?.kind==="skip"?"Skip lesson":dialog?.kind==="restore"?"Restore lesson":
    dialog?.kind==="room"?room?"Edit room":"Add room":dialog?.kind==="cancel"?"Cancel booking":
    item?"Reschedule":exam?"Reserve assessment":lesson?"Move lesson":"Book room"
  function dismiss(){
    if(busy)return
    if(pending)change(pending.day,"review" in pending?pending:{unconfirmed:true})
    setPending(undefined);open(undefined);fail("")
  }
  const save=async(e:FormEvent<HTMLFormElement>)=>{
    e.preventDefault()
    if(submitting.current)return
    submitting.current=true
    try{await submitOnce(e.currentTarget)}finally{submitting.current=false}
  }
  const submitOnce=async(target:HTMLFormElement)=>{
    // Keep the original form across the async check. A retry of that check
    // must not submit the draft, even for another admin in this school.
    if(!dialog||busy||!actor||!(await verifySchoolSession(checkSlot.current??undefined))||
      !target.isConnected||document.hidden)return
    const headers=roomHeaders(school,actor)
    if(pending){
      if("review" in pending){
        // Discard the old revision. The next request can only read the calendar.
        dismiss()
        return
      }
      // A lost acknowledgement cannot prove who reserved a time slot.
      // Read this school and day before allowing another submission.
      wait(true)
      try{
        const reply=await api.get<Calendar>(root,{
          headers:{...headers,"Cache-Control":"no-cache"},params:{day:pending.day},skipAuthRefresh:true
        })
        if(!matchesCalendar(reply,school,actor,pending.day)){
          fail("Could not verify this calendar. Check again before saving.")
          return
        }
        const calendar=reply.data
        const occupied=calendar.bookings.some(b=>b.room===pending.room&&
          wallTime(b.starts)<pending.ends&&wallTime(b.ends)>pending.starts&&
          (b.id!==item?.id||b.revision!==item?.revision))
        setPending(undefined)
        if(occupied){
          open(undefined)
          change(pending.day,{unconfirmed:true})
        }else fail("No new reservation found for this slot. Review the details before saving again.")
      }catch(e){
        if(denied(e)){window.location.reload();return}
        fail("Could not check the calendar. Check again before saving.")
      }finally{wait(false)}
      return
    }
    const form=new FormData(target)
    const values=Object.fromEntries(form)
    const payload=dialog.kind==="room"?{...values,capacity:values.capacity||null,
      facilities:String(values.facilities).split(",").map(x=>x.trim()).filter(Boolean)}:
      dialog.kind==="booking"?{...values,assignment:lesson?.assignment||values.assignment||null,
        period:lesson?.period||item?.period,original:lesson?data.day:item?.original,assessment:exam?.id||item?.assessment}:{}
    wait(true);fail("");setNotice(undefined)
    try{
      const response=await api.request({url:root+"/"+dialog.kind,method:["cancel","skip","restore"].includes(dialog.kind)?"post":"put",
        headers,skipAuthRefresh:true,data:dialog.kind==="rules"?{
          school_id:school,revision:cfg.revision,opens:values.opens||null,closes:values.closes||null,
          closed_days:form.getAll("closed").map(Number),confirmed_interviews:form.has("confirmed"),
          show_assessments:form.has("assessments"),show_bookings:form.has("bookings")}:
          dialog.kind==="skip"||dialog.kind==="restore"?{school_id:school,period:dialog.lesson.period,original:data.day}:
          {...payload,school_id:school,id:room?.id??item?.id,revision:room?.revision??item?.revision??0}})
      open(undefined)
      change(String(values.day||data.day),dialog.kind==="booking"?{id:response.data.id}:undefined)
    }catch(e){
      if(denied(e)){window.location.reload();return}
      const status=isAxiosError(e)?e.response?.status:undefined
      const unknown=isAxiosError(e)&&(!status||status===408||status>=500)
      if((dialog.kind==="cancel"||dialog.kind==="skip"||dialog.kind==="restore")&&(unknown||status===409)){
        const identity=dialog.kind==="cancel"?dialog.item.id:dialog.lesson.period
        if(!identity){window.location.reload();return}
        setPending(dialog.kind==="cancel"
          ?{review:"cancel",day:data.day,target:identity,revision:dialog.item.revision,requested:data.day}
          :{review:dialog.kind,day:data.day,target:identity})
        fail((unknown?"Could not confirm the change.":failure(e))+" Check calendar to review the current schedule before trying again.")
      }else if((dialog.kind==="rules"||dialog.kind==="room")&&unknown){
        setPending({review:dialog.kind,day:data.day})
        fail("Could not confirm the save. Check calendar to discard this draft and review current settings before editing again.")
      }else if(dialog.kind==="booking"&&(lesson?.period||item?.period)&&(unknown||status===409)){
        setPending({review:"move",target:(lesson?.period??item?.period)!,day:item?.original??data.day,
          requested:String(values.day),previous:data.day})
        fail((unknown?"Could not confirm the move.":failure(e))+" Check calendar to compare the dates before editing again.")
      }else if(dialog.kind==="booking"&&item&&(unknown||
        (status===409&&isAxiosError(e)&&e.response?.headers["x-tutor-booking-conflict"]==="revision"))){
        setPending({review:"reschedule",target:item.id,revision:item.revision,day:data.day,requested:String(values.day)})
        fail((unknown?"Could not confirm the change.":"Reservation changed.")+" Check calendar to review the latest booking before editing again.")
      }else if(dialog.kind==="booking"&&unknown){
        setPending({day:String(values.day),room:String(values.room),
          starts:wallTime(String(values.starts)),ends:wallTime(String(values.ends))})
        fail("Could not confirm the booking. Check the calendar before saving again.")
      }else fail(failure(e))
    }finally{wait(false)}
  }
  const events=[...data.lessons,...data.bookings,...data.interviews].sort((a,b)=>a.starts.localeCompare(b.starts))
  return <section className={card}>
    <div className="flex flex-wrap items-end gap-3">
      <label className="min-w-0">School date<Input ref={dateField} type="date" value={data.day} onChange={e=>change(e.target.value)}/></label>
      <Button variant="outline" onClick={()=>open({kind:"rules"})}>Scheduling rules</Button>
      <Button onClick={()=>open({kind:"room"})}>Add room</Button>
      <Button ref={bookButton} variant="outline" disabled={!data.rooms.length||!!data.holiday} onClick={()=>{
        restoreBookingFocus.current=true
        open({kind:"booking"})
      }}>Book room</Button>
    </div>
    {notice&&!dialog&&<p role="status" aria-atomic="true" tabIndex={-1} ref={reviewNotice}
      className="rounded-md focus-visible:ring-2 focus-visible:ring-ring"
      aria-label={"review" in notice?reviewResult(notice,data):undefined}>
      {"review" in notice?reviewResult(notice,data):
        "id" in notice?data.bookings.some(b=>b.id===notice.id)
        ?"Booking saved. Calendar updated.":"Booking saved but no longer listed on this date. Review the calendar."
        :"Could not confirm the save. Review the calendar before reserving again."}
    </p>}
    {data.holiday&&<p role="status">{data.holiday} · Holiday. Review any existing bookings.</p>}
    {!data.rooms.length&&<p>Add a room or confirm a timetable name before booking.</p>}
    {data.unconfirmed.length>0&&<details><summary className="cursor-pointer py-2">Unconfirmed room names ({data.unconfirmed.length})</summary>
      <div className="flex flex-wrap gap-2">{data.unconfirmed.map(name=><Button key={name} className="h-auto whitespace-normal" variant="outline"
        onClick={()=>open({kind:"room",name})}>Confirm {name}</Button>)}</div></details>}
    <details><summary className="cursor-pointer py-2">Room directory ({data.rooms.length})</summary>
      {data.rooms.map(r=><div key={r.id} className="flex flex-wrap items-center justify-between gap-2 border-t py-3">
        <p>{r.name} · {r.capacity? r.capacity+" seats":"No seat limit"} · {r.facilities.join(", ")}</p>
        <Button variant="outline" onClick={()=>open({kind:"room",room:r})}>Edit room</Button>
      </div>)}
    </details>
    {data.assessments.length>0&&<details><summary className="cursor-pointer py-2">Assessments on this date</summary>
      {data.assessments.map(a=><div key={a.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
        <span>{a.title}</span>{data.bookings.some(b=>b.assessment===a.id)?"Reserved":
          <Button disabled={!!data.holiday||!data.rooms.length} onClick={()=>open({kind:"booking",exam:a})}>Reserve assessment</Button>}
      </div>)}
    </details>}
    <h2 className="font-semibold">Daily schedule</h2>
    {data.changes.map(c=><p key={c.period} className="flex flex-wrap items-center gap-3">
      {c.starts.slice(0,5)} · {label(c.assignment!)} · {c.moved_to?"Moved to "+c.moved_to:"Skipped"}
      {c.moved_to?<Button variant="outline" onClick={()=>change(c.moved_to!)}>View moved lesson</Button>:
        <Button variant="outline" onClick={()=>open({kind:"restore",lesson:c})}>Restore lesson</Button>}
    </p>)}
    {!events.length&&<p>No periods or reservations on this date.</p>}
    {events.map((x,i)=>{
      const b="purpose" in x?x as Booking:null
      return <article key={b?.id??i} className="flex flex-wrap items-center justify-between gap-3 border-t py-3">
        <div><strong>{x.starts.slice(0,5)} – {x.ends.slice(0,5)} · {b?.name??x.room??"Room unassigned"}</strong>
          <p>{b?b.purpose+" · "+b.size+" attending":x.period?"Weekly period":"Interview · reserved"}</p>{x.assignment&&<p>{label(x.assignment)}</p>}</div>
        {!b&&x.period&&<div className="flex flex-wrap gap-2">
          <Button variant="outline" disabled={!data.rooms.length} onClick={()=>open({kind:"booking",lesson:x})}>Move lesson</Button>
          <Button variant="ghost" onClick={()=>open({kind:"skip",lesson:x})}>Skip lesson</Button>
        </div>}
        {b&&<div className="flex flex-wrap gap-2"><Button variant="outline" onClick={()=>open({kind:"booking",item:b})}>Reschedule</Button>
          <Button variant="ghost" onClick={()=>open({kind:"cancel",item:b})}>Cancel booking</Button></div>}
      </article>
    })}
    {dialog&&<FormDialog title={title}
      onDismiss={dismiss} busy={busy} feedback={pending?<span id={recoveryId}>{error}</span>:error} feedbackRef={dialog.kind==="booking"&&!pending?bookingError:undefined}>
      <form onSubmit={save} className="grid min-w-0 gap-4">
        {dialog.kind==="rules"?<fieldset disabled={!!pending} className="grid min-w-0 gap-4">
          <p>Applies to new or changed periods, bookings and interviews. Leave times blank for no limits.</p>
          <label>Earliest start<Input name="opens" type="time" defaultValue={cfg.opens??""}/></label>
          <label>Latest end<Input name="closes" type="time" defaultValue={cfg.closes??""}/></label>
          <fieldset><legend>Closed weekdays</legend><div className="grid grid-cols-2">
            {["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"].map((d,i)=>
              <label className="flex min-h-11 items-center gap-2" key={d}><input type="checkbox" name="closed" value={i+1} defaultChecked={cfg.closed_days.includes(i+1)}/>{d}</label>)}
          </div></fieldset>
          <label><input type="checkbox" name="confirmed" defaultChecked={cfg.confirmed_interviews}/> Require confirmed rooms for admissions interviews</label>
          <label><input type="checkbox" name="assessments" defaultChecked={cfg.show_assessments}/> Show assessment times on class portals</label>
          <label><input type="checkbox" name="bookings" defaultChecked={cfg.show_bookings}/> Show assigned class bookings on portals</label>
          <p>Only times, rooms, subjects and activity types are shared. Schedule interviews in Admissions.</p>
        </fieldset>:dialog.kind==="skip"||dialog.kind==="restore"?<p>{title} for {label(dialog.lesson.assignment!)} on {data.day} at {dialog.lesson.starts.slice(0,5)} only?</p>:
        dialog.kind==="room"?<fieldset disabled={!!pending} className="grid min-w-0 gap-4">
          <label>Room name<Input name="name" required maxLength={120} readOnly={!!room||!!dialog.name} defaultValue={room?.name??dialog.name}/></label>
          <p>Use the same unique name on weekly periods. Names stay fixed once confirmed.</p>
          <label>Capacity (optional)<Input name="capacity" type="number" min={1} defaultValue={room?.capacity??""}/></label>
          <label>Facilities, separated by commas<Input name="facilities" defaultValue={room?.facilities.join(", ")}/></label>
        </fieldset>:dialog.kind==="booking"?<fieldset disabled={!!pending} className="grid min-w-0 gap-4">
          <label>Room<select className={field} name="room" required defaultValue={item?.room??""}>
            <option value="">Select room</option>{data.rooms.map(r=><option key={r.id} value={r.id}>{r.name} {r.capacity?"· "+r.capacity+" seats":""}</option>)}</select></label>
          <label>Purpose<Input name="purpose" required maxLength={150} readOnly={!!(lesson||exam||item?.period||item?.assessment)}
            defaultValue={item?.purpose??(lesson?"Rescheduled lesson":exam?.title.slice(0,150))}/></label>
          <label>People attending<Input name="size" type="number" required min={1} defaultValue={item?.size}/></label>
          {lesson||item?.period?<><p>{label((lesson?.assignment??item?.assignment)!)}</p>
            <input type="hidden" name="assignment" value={lesson?.assignment??item?.assignment??""}/></>:
          <label>Teaching assignment<select required={!!(exam||item?.assessment)} className={field} name="assignment" defaultValue={item?.assignment??""}>
            <option value="">Room only</option>{assignments.filter(a=>!exam||(a.subject_id===exam.subject&&a.class_id===exam.class_id&&a.academic_year_id===exam.year&&
              (!exam.teacher||exam.teacher===a.teacher_id)&&(!a.term_id||a.term_id===exam.term))).map(a=><option key={a.id} value={a.id}>{label(a.id)}</option>)}</select></label>}
          <label>Booking date<Input type="date" required readOnly={!!(exam||item?.assessment)} name="day" defaultValue={data.day}/></label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label>Start time<Input type="time" required name="starts" defaultValue={item?.starts??lesson?.starts}/></label>
            <label>End time<Input type="time" required name="ends" defaultValue={item?.ends??lesson?.ends}/></label>
          </div>
        </fieldset>:<p>Cancel {item?.purpose} in {item?.name} on {data.day} at {item?.starts.slice(0,5)}? {item?.period&&"The original lesson remains skipped until restored."}</p>}
        <Button ref={checkSlot} aria-describedby={pending?recoveryId:undefined}>{pending?"Check calendar":dialog.kind==="rules"?"Save rules":dialog.kind==="skip"||dialog.kind==="restore"?"Confirm change":dialog.kind==="cancel"?"Confirm cancellation":dialog.kind==="room"?"Save room":"Save booking"}</Button>
      </form>
    </FormDialog>}
  </section>
}
