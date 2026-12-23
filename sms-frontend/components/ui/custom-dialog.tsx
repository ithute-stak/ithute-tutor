"use client"

import { useRef, type ReactNode } from "react"
import { DialogHeroHeader } from "@/components/customUI/dialogHeader"
import { DialogContent } from "@/components/ui/dialog"
import { cn } from "@/lib/utils"

type Props = {
    title: string
    description?: string
    children: ReactNode
    className?: string
    bodyClassName?: string
    preventOutsideDismiss?: boolean
}

// Keep the caller's Dialog root, trigger and form state, including nested dialogs.
export function CustomDialogContent({title,description,children,className,bodyClassName,preventOutsideDismiss}:Props) {
    const heading = useRef<HTMLHeadingElement>(null)
    return (
        <DialogContent
            data-branded="true"
            {...(!description && {"aria-describedby":undefined})}
            className={cn("grid-rows-[auto_minmax(0,1fr)] gap-0 overflow-hidden! rounded-[1.5rem] border border-white/15 bg-card p-0 text-card-foreground shadow-2xl sm:max-w-3xl",className)}
            onInteractOutside={event => {
                if (preventOutsideDismiss) event.preventDefault()
            }}
            onOpenAutoFocus={event => {
                if (heading.current && window.matchMedia("(pointer: coarse)").matches) {
                    event.preventDefault()
                    heading.current.focus({preventScroll:true})
                }
            }}
        >
            <DialogHeroHeader title={title} description={description} heading={heading} />
            <div data-slot="dialog-body" className={cn("min-h-0 min-w-0 overflow-y-auto overscroll-contain p-4 sm:p-6 [&_input]:min-h-11 [&_button:not([role=switch])]:min-h-11",bodyClassName)}>
                {children}
            </div>
        </DialogContent>
    )
}
