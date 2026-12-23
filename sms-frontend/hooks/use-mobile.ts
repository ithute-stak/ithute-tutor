import * as React from "react"

// A phone rotated sideways still needs the drawer, even above the md breakpoint.
const MOBILE_QUERY = "(width < 768px), (pointer: coarse) and (orientation: landscape) and (max-height: 540px)"

export function useIsMobile() {
  const [isMobile, setIsMobile] = React.useState<boolean | undefined>(undefined)

  React.useEffect(() => {
    const mql = window.matchMedia(MOBILE_QUERY)
    const onChange = () => {
      setIsMobile(mql.matches)
    }
    mql.addEventListener("change", onChange)
    onChange()
    return () => mql.removeEventListener("change", onChange)
  }, [])

  return !!isMobile
}
