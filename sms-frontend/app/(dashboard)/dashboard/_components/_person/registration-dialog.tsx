import { useRef, type ReactNode } from "react"
import { DialogContent, DialogTitle } from "@/components/ui/dialog"

export function RegistrationDialog({title,children}:{title:string,children:ReactNode}) {
    const heading = useRef<HTMLHeadingElement>(null)
    return (
        <DialogContent
            aria-describedby={undefined}
            className="grid-rows-[auto_minmax(0,1fr)] gap-0 overflow-hidden! rounded-2xl p-0 sm:max-w-3xl"
            onOpenAutoFocus={event => {
                if (heading.current && window.matchMedia("(pointer: coarse)").matches) {
                    event.preventDefault()
                    heading.current.focus({preventScroll:true})
                }
            }}
        >
            <DialogTitle ref={heading} tabIndex={-1}
                className="border-b bg-muted/40 py-4 ps-4 pe-14 text-base font-semibold outline-none sm:text-xl">
                {title}
            </DialogTitle>
            <div className="min-h-0 overflow-y-auto overscroll-contain p-4 sm:p-6 [&_input]:min-h-11 [&_button]:min-h-11">
                {children}
            </div>
        </DialogContent>
    )
}
