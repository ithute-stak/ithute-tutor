"use client"

import { useId, useLayoutEffect, useRef, useState, type RefObject } from "react"
import { createPortal, flushSync } from "react-dom"
import { AUTH_ENDPOINTS } from "@/api/auth/endpoint"
import { useAppSelector } from "@/store/hooks"
import type { SchoolMembership, SchoolWorkspace } from "@/types/school-workspace"
import styles from "./session_guard.module.css"

function permissions(workspace: SchoolWorkspace & {learner_placements?: string[] | null}) {
  return JSON.stringify([workspace.school.id, workspace.role, workspace.is_platform_admin,
    [...(workspace.capabilities ?? [])].sort(), workspace.learner_placements ?? null])
}

export type FamilyAccess = {school_id:string, active:string[], scheduled:string[], placements?:string[]}
export type TeacherRegister = {school_id:string, room:string, assignment:string, day:string}

export type BoardingAccess = {
  school_id: string
  enabled: boolean
  can_bill: boolean
  assigned_rooms: string[] | null
}

export type SchoolSwitchGuard = {
  verify: (returnTo?: HTMLElement) => Promise<boolean>
  begin: () => boolean
  failed: () => void
}

// Mounted only after the client has established a school workspace.
export function SchoolSessionGuard({ workspace, memberships, onMemberships, switchGuard, boardingAccess, teacherRegister, familyAccess }: {
  familyAccess: RefObject<FamilyAccess | null>
  teacherRegister: RefObject<TeacherRegister | null>
  boardingAccess: RefObject<BoardingAccess | null>
  switchGuard: RefObject<SchoolSwitchGuard | null>
  workspace: SchoolWorkspace
  memberships: SchoolMembership[]
  onMemberships: (memberships: SchoolMembership[]) => void
}) {
  const choices = useRef(memberships)
  useLayoutEffect(() => { choices.current = memberships }, [memberships])
  const userId = useAppSelector(state => state.auth.user?.id)
  const scope = permissions(workspace)
  const dialog = useRef<HTMLDialogElement>(null)
  const explanation = useId()
  const retryButton = useRef<HTMLButtonElement>(null)
  const retry = useRef<() => void>(() => {})
  const [failed, setFailed] = useState<"switch" | "check" | null>(null)

  // The action appears only after a switch or connection check fails, after showModal().
  useLayoutEffect(() => {
    if (failed && dialog.current?.open) retryButton.current?.focus()
  }, [failed])

  useLayoutEffect(() => {
    if (!dialog.current || !userId) return
    const cover = dialog.current
    let switching = false
    let active: AbortController | undefined
    let title: string | undefined
    let previousFocus: HTMLElement | undefined
    let focusFrame = 0
    let actionFocus: HTMLElement | undefined

    function stopFocus() {
      cancelAnimationFrame(focusFrame)
      document.removeEventListener("keydown", stopFocus, true)
      document.removeEventListener("pointerdown", stopFocus, true)
      document.removeEventListener("click", stopFocus, true)
    }

    function mask() {
      stopFocus()
      // Hide synchronously, before the page can be restored from the history cache.
      active?.abort()
      active = undefined
      if (!cover.open && document.activeElement instanceof HTMLElement) {
        previousFocus = document.activeElement
      }
      document.body.classList.add(styles.locked)
      title ??= document.title
      document.title = "Ithute Tutor"
      if (!cover.open) cover.showModal()
    }

    function reveal(restoreFocus = false) {
      // While the native modal is open the rest of the page is still inert.
      // Make the original control visible before close() tries to focus it.
      document.body.classList.remove(styles.locked)
      cover.close()
      const interruptedAction = !!actionFocus
      const target = actionFocus ?? previousFocus
      actionFocus = undefined
      if (restoreFocus && target) {
        // Closing the native cover and re-enabling a form can both move focus.
        // Repair a delayed loss on the body or the dialog itself, but never
        // override keyboard or pointer navigation during the return.
        const deadline = performance.now() + 350
        // The focus trap may select its fallback after the first frame or
        // while the original fieldset is still disabled. Only reclaim an
        // interrupted action in its own dialog and stop on user input.
        let restored = false
        function restore() {
          if (!target || cover.open || document.hidden) return stopFocus()
          const control = target.isConnected ? target : target.id ? document.getElementById(target.id) : null
          const current = document.activeElement
          const dialog = control?.closest('[role="dialog"]')
          if (control && current !== control) {
            const stranded = !current || current === document.documentElement || current === document.body ||
              current === dialog || cover.contains(current)
            const fallback = !stranded && interruptedAction && dialog?.contains(current) &&
              (!restored || current?.matches('[data-slot="dialog-close"], [role="heading"], h1, h2, h3'))
            if (!stranded && !fallback) return stopFocus()
            if (!control.matches(":disabled")) control.focus({ preventScroll: true })
          }
          restored = !!control && document.activeElement === control && !control.matches(":disabled")
          if (performance.now() < deadline) focusFrame = requestAnimationFrame(restore)
          else stopFocus()
        }
        document.addEventListener("keydown", stopFocus, true)
        document.addEventListener("pointerdown", stopFocus, true)
        document.addEventListener("click", stopFocus, true)
        if (target.isConnected && document.activeElement !== target) target.focus({ preventScroll: true })
        focusFrame = requestAnimationFrame(restore)
      }
      previousFocus = undefined
      if (title !== undefined && document.title === "Ithute Tutor") document.title = title
      title = undefined
    }

    function resetWorkspace() {
      mask()
      window.location.reload()
    }

    async function check(background = false) {
      // A visibility change must not uncover the old workspace mid-switch.
      if (switching) return
      if (background) {
        // Never replace a pending check or dismiss the offline retry dialog.
        if (document.hidden || active || cover.open) return
      } else {
        mask()
        if (document.hidden) return
        setFailed(null)
      }
      const attempt = new AbortController()
      active = attempt
      const expires = Date.now() + 10000
      const timer = window.setTimeout(() => attempt.abort(), 10000)
      // Aborting fetch cannot cancel a body already buffered for decoding.
      // Also check elapsed wall time after a suspended tab resumes.
      async function readBody<T>(response: Response): Promise<T> {
        const signal = attempt.signal
        if (signal.aborted || Date.now() >= expires) throw new Error()
        let cancel: () => void
        const stopped = new Promise<never>((_, reject) => {
          cancel = () => reject(new Error())
        })
        signal.addEventListener("abort", cancel!, {once: true})
        try {
          const value = await Promise.race([response.json(), stopped])
          if (signal.aborted || Date.now() >= expires) throw new Error()
          return value
        } finally {
          signal.removeEventListener("abort", cancel!)
        }
      }
      const options = { cache: "no-store", credentials: "include", signal: attempt.signal } as const
      try {
        // Read cookies afresh, without attaching a previous account's in-memory token.
        async function sameAccount() {
          const me = await fetch(AUTH_ENDPOINTS.ME, options)
          if (me.status === 401 || me.status === 403) return false
          if (!me.ok) throw new Error()
          return (await readBody<{id: string}>(me)).id === userId
        }
        const matches = await sameAccount()
        if (active !== attempt || document.hidden) return
        if (!matches) return resetWorkspace()

        const response = await fetch("/api/schools/workspace", options)
        if (active !== attempt || document.hidden) return
        if ([401, 403, 409].includes(response.status)) return resetWorkspace()
        if (!response.ok) throw new Error()
        const current: SchoolWorkspace = await readBody(response)
        if (active !== attempt || document.hidden) return
        // Re-bootstrap Redux and every school-specific component on a scope change.
        if (permissions(current) !== scope) return resetWorkspace()
        // An account switch can leave school, role and capabilities identical.
        // Older APIs and proxies without the header need a second identity read.
        const actor = response.headers.get("X-Tutor-User-Id")
        const verified = actor === null ? await sameAccount() : actor === userId
        if (active !== attempt || document.hidden) return
        if (!verified) return resetWorkspace()

        // A different membership may have been revoked while the current
        // school and its capabilities stayed unchanged. Preserve this draft.
        if (choices.current.length > 1) {
          const list = await fetch("/api/schools/mine", options)
          if (active !== attempt || document.hidden) return
          if (list.status === 401 || list.status === 403) return resetWorkspace()
          if (!list.ok) throw new Error()
          const available: SchoolMembership[] = await readBody(list)
          if (active !== attempt || document.hidden) return
          const owner = list.headers.get("X-Tutor-User-Id")
          const matchesOwner = owner === null ? await sameAccount() : owner === userId
          if (active !== attempt || document.hidden) return
          if (!matchesOwner || !available.some(item =>
            item.school_id === current.school.id && item.role === current.role)) return resetWorkspace()
          if (JSON.stringify(available) !== JSON.stringify(choices.current)) {
            // Replace the choices before removing the session cover.
            flushSync(() => onMemberships(available))
          }
        }

        // A parent can lose access to a different child while one learner
        // is selected. Recheck both active and reserved places before reveal.
        const family = familyAccess.current
        if (family) {
          if (!userId || family.school_id !== current.school.id) return resetWorkspace()
          const access = await fetch("/api/portal/family/access", {
            ...options, headers: {"X-School-ID":current.school.id, "X-Tutor-Expected-Actor":userId}
          })
          if (active !== attempt || document.hidden) return
          if ([401,403,404,409].includes(access.status)) return resetWorkspace()
          if (!access.ok) throw new Error()
          const allowed: FamilyAccess = await readBody(access)
          if (active !== attempt || document.hidden) return
          const shown = familyAccess.current
          if (!shown || access.headers.get("X-Tutor-User-Id") !== userId ||
              allowed.school_id !== family.school_id || allowed.school_id !== shown.school_id ||
              JSON.stringify(allowed.active) !== JSON.stringify(shown.active) ||
              JSON.stringify(allowed.placements ?? []) !== JSON.stringify(shown.placements ?? []) ||
              JSON.stringify(allowed.scheduled) !== JSON.stringify(shown.scheduled)) return resetWorkspace()
        }

        // The teacher can keep the same account, school and role while
        // losing this assignment. Verify it before uncovering a roster.
        const register = teacherRegister.current
        if (register) {
          if (!userId || register.school_id !== current.school.id) return resetWorkspace()
          const query = new URLSearchParams({day:register.day, assignment:register.assignment})
          const access = await fetch("/api/workspace/register/" + register.room + "/access?" + query, {
            ...options, headers: {"X-School-ID":current.school.id, "X-Tutor-Expected-Actor":userId}
          })
          if (active !== attempt || document.hidden) return
          if ([401,403,404,409].includes(access.status)) return resetWorkspace()
          if (!access.ok) throw new Error()
          const allowed: TeacherRegister = await readBody(access)
          if (active !== attempt || document.hidden) return
          if (teacherRegister.current !== register || access.headers.get("X-Tutor-User-Id") !== userId ||
              allowed.school_id !== register.school_id ||
              allowed.room !== register.room || allowed.assignment !== register.assignment ||
              allowed.day !== register.day) return resetWorkspace()
        }

        // A warden can lose a room while retaining the same school role.
        // Check only when there is a private register to uncover.
        if (boardingAccess.current) {
          if(!userId)return resetWorkspace()
          const access = await fetch("/api/operations/boarding/access", {
            ...options, headers: {"X-Tutor-Expected-Actor":userId}
          })
          if (active !== attempt || document.hidden) return
          if ([401, 403, 404, 409].includes(access.status)) return resetWorkspace()
          if (!access.ok) throw new Error()
          const allowed: BoardingAccess = await readBody(access)
          if (active !== attempt || document.hidden) return
          const shown = boardingAccess.current
          if (shown && (access.headers.get("X-Tutor-User-Id") !== userId ||
            allowed.school_id !== shown.school_id || allowed.enabled !== shown.enabled ||
            allowed.can_bill !== shown.can_bill ||
            JSON.stringify(allowed.assigned_rooms) !== JSON.stringify(shown.assigned_rooms))) {
            return resetWorkspace()
          }
        }
        if (!background) reveal(true)
        return true
      } catch {
        // A transient error keeps the draft mounted and concealed, without logging out.
        if (active === attempt && !document.hidden) {
          mask()
          setFailed("check")
        }
      } finally {
        window.clearTimeout(timer)
        if (active === attempt) active = undefined
      }
    }

    function restored(event: PageTransitionEvent) {
      if (event.persisted) void check()
    }

    function onVisibility() {
      void check()
    }

    // A role can change while a register is visible. Revalidate without
    // interrupting a form or moving focus while the same scope is valid.
    const poll = window.setInterval(() => void check(true), 60_000)
    switchGuard.current = {
      async verify(returnTo) {
        if (switching || document.hidden || cover.open) return false
        const result = check()
        // check() masks synchronously, before the first network read.
        if (returnTo && cover.open) actionFocus = returnTo
        const verified = (await result) === true
        // A successful preflight hands focus to the pending write. Its
        // refreshed form can contain a replacement with the same button ID.
        // A later keyboard retry still restores the original action normally.
        if (verified && returnTo) stopFocus()
        return verified
      },
      begin() {
        if (switching || cover.open) return false
        switching = true
        mask()
        // The selected menu item unmounts when the menu closes.
        previousFocus = document.querySelector<HTMLButtonElement>(
          'header button[aria-label="Switch school workspace"]'
        ) ?? previousFocus
        setFailed(null)
        return true
      },
      failed() {
        switching = false
        mask()
        setFailed("switch")
      },
    }
    // A Radix dialog underneath can listen for Escape on document capture,
    // before the native dialog receives its cancel event. Keep the draft open.
    function sessionKeys(event: KeyboardEvent) {
      if (!cover.open || event.altKey || event.ctrlKey || event.metaKey) return
      if (event.key === "Escape" || (event.key === "Tab" && retryButton.current)) {
        event.preventDefault()
        event.stopPropagation()
        // Retry is the only interactive control in the session dialog.
        if (event.key === "Tab") retryButton.current?.focus()
      }
    }
    window.addEventListener("keydown", sessionKeys, true)
    retry.current = onVisibility
    document.addEventListener("visibilitychange", onVisibility)
    window.addEventListener("pagehide", mask)
    window.addEventListener("pageshow", restored)
    if (document.hidden) mask()
    return () => {
      switchGuard.current = null
      window.removeEventListener("keydown", sessionKeys, true)
      window.clearInterval(poll)
      document.removeEventListener("visibilitychange", onVisibility)
      window.removeEventListener("pagehide", mask)
      window.removeEventListener("pageshow", restored)
      active?.abort()
      active = undefined
      stopFocus()
      reveal()
    }
  }, [scope, userId, onMemberships, switchGuard, boardingAccess, teacherRegister, familyAccess])

  return createPortal(
    <dialog ref={dialog} className={styles.cover} aria-label="School session" aria-live="polite"
      onPointerDown={event => event.stopPropagation()}
      onClick={event => event.stopPropagation()}
      onCancel={event => event.preventDefault()}>
      <p id={explanation}>{failed === "switch" ? "Could not confirm the school switch. Check the active school before continuing."
        : failed ? "Could not verify your school session. Check your connection and try again."
        : "Checking your school session…"}</p>
      {failed && <button ref={retryButton} aria-describedby={explanation} type="button" className="mt-4 rounded-lg bg-primary px-4 py-2 text-primary-foreground"
        onClick={() => retry.current()}>{failed === "switch" ? "Check active school" : "Try again"}</button>}
    </dialog>, document.body
  )
}
