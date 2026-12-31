// Invoke in an effect after the status text and enabled state have committed.
// Give the live region its own event turn before moving the reader's focus.
// Stop if the user navigates, the school session is covered or the view closes.
export function focusStatus(target: HTMLElement, onlyIfStranded = false) {
  let frame = 0
  let first = true
  const deadline = performance.now() + 650
  function stop() {
    window.clearTimeout(timer)
    cancelAnimationFrame(frame)
    document.removeEventListener("keydown", stop, true)
    document.removeEventListener("pointerdown", stop, true)
  }
  function restore() {
    if (!target.isConnected || document.hidden || document.querySelector("dialog[open]") ||
        target.closest('[inert],[aria-hidden="true"]')) return stop()
    const current = document.activeElement
    // A closing dialog can strand focus again after a successful frame.
    if (current !== target) {
      if ((!first || onlyIfStranded) && current !== document.body &&
          current !== target.closest('[role="dialog"]')) return stop()
      target.focus()
    }
    first = false
    if (performance.now() < deadline) frame = requestAnimationFrame(restore)
    else stop()
  }
  const timer = window.setTimeout(restore, 200)
  document.addEventListener("keydown", stop, true)
  document.addEventListener("pointerdown", stop, true)
  return stop
}
