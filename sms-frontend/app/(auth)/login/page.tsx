"use client"

import Image from "next/image"
import {useSearchParams} from "next/navigation"
import {ArrowLeft} from "lucide-react"
import {LoginCard} from "./_components/loginCard"
import {Campus} from "./_components/login_left"
import {SignIn} from "./_components/sign-in"
import styles from "./signin.module.css"

export default function LoginPage() {
  const link = useSearchParams().get("link_required") === "1"
  return <main className={styles.page}>
    <div className={styles.shell}>
      <aside className={styles.cover}>
        <div className={styles.brand}>
          <Image src="/logo.png" width={48} height={48} unoptimized alt="" priority/>
          <span>Ithute <b>Tutor</b></span>
        </div>
        <div className={styles.intro}>
          <p>School management</p>
          <h2>Your school.<br/><em>One workspace.</em></h2>
          <div>From the first lesson to the final report, keep your school community connected.</div>
        </div>
        <Campus/>
      </aside>
      <div className={styles.panel}>
        <a href="https://tutor.ithute.co.ls/" className={styles.back}><ArrowLeft size={16}/> Back to Ithute School</a>
        <div className={styles.content}>
          {link ? <LoginCard/> : <SignIn/>}
        </div>
      </div>
    </div>
  </main>
}
