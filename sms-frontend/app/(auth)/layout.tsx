import type { ReactNode } from "react"

export const metadata = {
  title: "Ithute Tutor | School access",
  description: "Sign in to your Ithute Tutor school workspace.",
}

// The root layout already supplies AuthProvider.
export default function AuthLayout({children}: {children: ReactNode}) {
  return children
}
