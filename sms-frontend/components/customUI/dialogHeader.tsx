import Image from "next/image"
import type { Ref } from "react"
import { DialogDescription, DialogTitle } from "@/components/ui/dialog"

type HeaderProps = {
    title: string
    description?: string
    heading: Ref<HTMLHeadingElement>
}

export function DialogHeroHeader({title,description,heading}:HeaderProps) {
    return (
        <header data-slot="dialog-brand" className="ithute-cover relative isolate overflow-hidden text-white">
            <div aria-hidden className="absolute inset-y-0 right-0 -z-10 hidden w-[45%] bg-[url('/admissions-campus.svg')] bg-contain bg-right-bottom bg-no-repeat opacity-80 [mask-image:linear-gradient(to_right,transparent,black_62%)] sm:block" />
            <div className="flex items-center gap-3 py-3 ps-4 pe-14 sm:gap-4 sm:py-6 sm:ps-6 sm:pe-[30%]">
                <Image src="/logo.png" width={48} height={48} unoptimized alt=""
                    className="size-9 shrink-0 rounded-xl bg-white p-0.5 shadow-sm sm:size-12" />
                <div className="min-w-0">
                    <p className="text-[10px] font-semibold uppercase tracking-[.16em] text-teal-100 sm:text-xs">Ithute Tutor</p>
                    <DialogTitle ref={heading} tabIndex={-1}
                        className="text-base leading-tight font-bold tracking-tight text-white outline-none sm:mt-1 sm:text-2xl">
                        {title}
                    </DialogTitle>
                    {description && <DialogDescription className="mt-1 text-sm text-teal-50 max-sm:sr-only">{description}</DialogDescription>}
                </div>
            </div>
        </header>
    )
}
