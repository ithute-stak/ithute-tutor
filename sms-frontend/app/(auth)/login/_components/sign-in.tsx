"use client"

import {useEffect, useState, type FormEvent} from "react"
import {useSearchParams} from "next/navigation"
import {ArrowRight, Eye, EyeOff, KeyRound, Mail, LockKeyhole} from "lucide-react"
import styles from "../signin.module.css"

const research = "/api/market-research/admin/"

export function SignIn() {
  const platformEntry = useSearchParams().get("account") === "platform"
  const [mode,setMode] = useState<"school"|"platform"|"research"|"change">(platformEntry ? "platform" : "school")
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState("")
  const [reveal,setReveal] = useState(false)
  const [invite,setInvite] = useState("")
  const [activated,setActivated] = useState(false)
  const school = mode==="school"
  const platform = mode==="platform"
  const change = mode==="change"

  const endpoint = school || platform
    ? "/api/auth/"+mode+(invite?"/activate":"/login")
    : research+(change?"password":"login")

  useEffect(()=>{
    const code = new URLSearchParams(location.hash.slice(1)).get("invite")
    if (code) {
      history.replaceState(history.state,"",location.pathname+location.search)
      queueMicrotask(() => setInvite(code))
    }
    function restore(){setBusy(false);setReveal(false)}
    window.addEventListener("pageshow",restore)
    return ()=>window.removeEventListener("pageshow",restore)
  },[])

  function switchMode(value:typeof mode) {
    setActivated(false)
    setMode(value)
    setReveal(false)
    setError("")
  }

  async function submit(event:FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const form=event.currentTarget
    setBusy(true)
    setError("")
    try {
      const data=new FormData(form)
      if(invite) {
        if(data.get("password")!==data.get("confirm")) {
          setError("The passwords do not match.")
          setBusy(false)
          return
        }
        data.delete("confirm")
        data.set("invite",invite)
      }
      const response=await fetch(endpoint,{
        method:"POST", redirect:"error", headers:{"Content-Type":"application/json"},
        body:JSON.stringify(Object.fromEntries(data)),
      })
      if (!response.ok) {
        setError(response.status===429?"Too many attempts. Wait a minute before trying again.":
          invite && response.status===422?"Use a valid email and a password of at least 15 characters and at most 72 bytes.":
          invite?"Check your invited email. The link may have expired or already been used.":
          response.status===401?"Check your email, password and account type.":
          school?"Could not sign in to your school. Please try again.":
          response.status===422?"Check your entries. Use a different password of 12 to 72 bytes when changing it.":
          "Could not sign in. Please try again.")
        setBusy(false)
        return
      }
      const result=await response.json()
      form.reset()
      if(invite) {
        setInvite("")
        setActivated(true)
        setReveal(false)
        setBusy(false)
      } else if(platform) window.location.replace("/platform")
      else if(school) window.location.replace("/dashboard")
      else if(result.must_change_password) {
        switchMode("change")
        setBusy(false)
      } else window.location.replace("/research/?view=admin")
    } catch {
      setBusy(false)
      setError("Sign-in is temporarily unavailable. Please try again.")
    }
  }

  return <>
    <h1>{invite?(platform?"Set your platform password":"Set your Tutor password"):platform?"Platform administration":change?"Set a new password":"Welcome back"}</h1>
    <p className={styles.subtitle}>{invite?"Enter the invited email and choose a new password.":activated?"Password saved. Sign in with your new Tutor password.":change?"Change your temporary password to open the research dashboard.":"Sign in to Ithute Tutor."}</p>
    {!invite && !change && <div className={styles.tabs} role="group" aria-label="Account type">
      <button type="button" aria-pressed={school} disabled={busy} onClick={()=>switchMode("school")}>School</button>
      <button type="button" aria-pressed={mode==="research"} disabled={busy} onClick={()=>switchMode("research")}>Research admin</button>
      <button type="button" aria-pressed={platform} disabled={busy} onClick={()=>switchMode("platform")}>Platform admin</button>
    </div>}
    <form key={invite?"setup":mode} onSubmit={submit} method="post" action={endpoint}>
      {!change && <label>Email address
        <span className={styles.field}><Mail/><input type="email" name="email" autoComplete="username" maxLength={254} required placeholder="name@example.com"/></span>
      </label>}
      <div>
        <div className={styles.row}><label htmlFor="password">{invite?"New password":change?"Current password":"Password"}</label>
        </div>
        <div className={styles.field}><LockKeyhole/>
          <input id="password" type={reveal?"text":"password"} name={change?"current_password":"password"} required minLength={invite?15:1} autoComplete={invite?"new-password":"current-password"} placeholder="Enter your password"/>
          <button type="button" aria-label={reveal?"Hide password":"Show password"} onClick={()=>setReveal(!reveal)}>{reveal?<EyeOff/>:<Eye/>}</button>
        </div>
      </div>
      {invite && <label>Confirm password<span className={styles.field}><KeyRound/><input name="confirm" type="password" autoComplete="new-password" required minLength={15} placeholder="Repeat your new password"/></span></label>}
      {change && <label>New password<span className={styles.field}><KeyRound/><input name="new_password" type="password" autoComplete="new-password" required minLength={12} maxLength={72} placeholder="At least 12 characters"/></span></label>}
      {error && <p role="alert">{error}</p>}
      <button type="submit" disabled={busy} className={styles.primary}>{busy?"Please wait…":invite?"Save password":change?"Update password":mode==="research"?"Sign in to research":"Sign in"}<ArrowRight size={18}/></button>
    </form>
    {(school || platform) && <p className={styles.note}>{invite?"Use at least 15 characters. Choose a password you haven’t used elsewhere.":platform?"For invited Tutor platform administrators only. Sessions last one hour.":"Use the email and password you set up for your school in Tutor."}</p>}
    {!school && !platform && <p className={styles.note}>For existing research and admissions administrators.</p>}
  </>
}
