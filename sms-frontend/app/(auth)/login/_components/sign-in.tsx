"use client"

import {useEffect, useState, type FormEvent} from "react"
import {ArrowRight, Eye, EyeOff, Fingerprint, KeyRound, Mail, LockKeyhole} from "lucide-react"
import styles from "../signin.module.css"

const authorize = "https://auth.ithute.co.ls/oauth/authorize"
const research = "/api/market-research/admin/"
const fields = ["client_id","response_type","redirect_uri","state","nonce","scope","code_challenge","code_challenge_method"]

export function SignIn() {
  const [mode,setMode] = useState<"school"|"research"|"change">("school")
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState("")
  const [reveal,setReveal] = useState(false)
  const [passkey,setPasskey] = useState(false)
  const school = mode==="school"
  const change = mode==="change"

  useEffect(()=>{
    function restore(){setBusy(false);setReveal(false)}
    window.addEventListener("pageshow",restore)
    return ()=>window.removeEventListener("pageshow",restore)
  },[])

  function switchMode(value:typeof mode) {
    setMode(value)
    setReveal(false)
    setError("")
    setPasskey(false)
  }

  async function submit(event:FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const form=event.currentTarget
    setBusy(true)
    setError("")
    try {
      if (school) {
        // Submit credentials directly to the fixed Identity origin. The verifier stays in an HttpOnly cookie.
        const response=await fetch("/api/auth/oidc/prepare",{method:"POST",cache:"no-store",redirect:"error"})
        if (!response.ok) throw new Error()
        const params=await response.json()
        if (fields.some(key=>typeof params[key]!=="string"||!params[key])) throw new Error()
        form.querySelectorAll('input[type="hidden"]').forEach(input=>input.remove())
        for (const key of fields) {
          const input=document.createElement("input")
          input.type="hidden"
          input.name=key
          input.value=params[key]
          form.append(input)
        }
        form.submit()
        return
      }
      const data=new FormData(form)
      const response=await fetch(research+(change?"password":"login"),{
        method:"POST", redirect:"error", headers:{"Content-Type":"application/json"},
        body:JSON.stringify(Object.fromEntries(data)),
      })
      if (!response.ok) {
        setError(response.status===429?"Too many attempts. Wait a minute before trying again.":
          response.status===401?"Check your research administrator credentials.":
          response.status===422?"Check your entries. Use a different password of 12 to 72 bytes when changing it.":
          "Could not sign in. Please try again.")
        setBusy(false)
        return
      }
      const result=await response.json()
      form.reset()
      if(result.must_change_password) {
        switchMode("change")
        setBusy(false)
      } else window.location.replace("/research/?view=admin")
    } catch {
      setBusy(false)
      setError("Sign-in is temporarily unavailable. Please try again.")
    }
  }

  return <>
    <h1>{change?"Set a new password":"Welcome back"}</h1>
    <p className={styles.subtitle}>{change?"Change your temporary password to open the research dashboard.":"Sign in to Ithute Tutor."}</p>
    {!change && <div className={styles.tabs} role="group" aria-label="Account type">
      <button type="button" aria-pressed={school} disabled={busy} onClick={()=>switchMode("school")}>School</button>
      <button type="button" aria-pressed={!school} disabled={busy} onClick={()=>switchMode("research")}>Research admin</button>
    </div>}
    <form key={mode} onSubmit={submit} method="post" action={school?authorize:research+(change?"password":"login")}>
      {!change && <label>Email address
        <span className={styles.field}><Mail/><input type="email" name={school?"identifier":"email"} autoComplete="username" maxLength={254} required placeholder="name@example.com"/></span>
      </label>}
      <div>
        <div className={styles.row}><label htmlFor="password">{change?"Current password":"Password"}</label>
          {school && <a href="https://auth.ithute.co.ls/forgot-password">Forgot password?</a>}
        </div>
        <div className={styles.field}><LockKeyhole/>
          <input id="password" type={reveal?"text":"password"} name={change?"current_password":"password"} required autoComplete="current-password" placeholder="Enter your password"/>
          <button type="button" aria-label={reveal?"Hide password":"Show password"} onClick={()=>setReveal(!reveal)}>{reveal?<EyeOff/>:<Eye/>}</button>
        </div>
      </div>
      {change && <label>New password<span className={styles.field}><KeyRound/><input name="new_password" type="password" autoComplete="new-password" required minLength={12} maxLength={72} placeholder="At least 12 characters"/></span></label>}
      {school && <details><summary>Use an authenticator or recovery code</summary>
        <span className={styles.field}><KeyRound/><input aria-label="Authenticator or recovery code" name="mfa_code" autoComplete="one-time-code" placeholder="Code for two-step sign-in"/></span>
      </details>}
      {error && <p role="alert">{error}</p>}
      <button type="submit" disabled={busy} className={styles.primary}>{busy?"Please wait…":change?"Update password":school?"Sign in":"Sign in to research"}<ArrowRight size={18}/></button>
    </form>
    {school && <>
      <div className={styles.rule}>or</div>
      <a className={styles.secondary} href="/api/auth/oidc/login">Continue with Ithute <ArrowRight size={17}/></a>
      <a className={styles.passkey} target="_blank" rel="noopener noreferrer" onClick={()=>setPasskey(true)} href="https://auth.ithute.co.ls/account/passkey-login"><Fingerprint size={17}/>Platform administrator passkey</a>
      {passkey && <p role="status">Use your passkey in the new tab, then return here and choose Continue with Ithute.</p>}
    </>}
    {!school && <p className={styles.note}>For existing research and admissions administrators.</p>}
  </>
}
