"use client"

import Link from "next/link"
import {useState} from "react"
import {usePathname} from "next/navigation"
import {ChevronDown, Search} from "lucide-react"
import type {NavGroup} from "./sidebar_data"
import {SidebarGroup, SidebarMenu, SidebarMenuItem, SidebarMenuButton, SidebarMenuSub, SidebarMenuSubItem, useSidebar} from "./ui/sidebar"

export function NavMain({items}: {items: NavGroup[]}) {
  const path=usePathname()
  const {setOpenMobile}=useSidebar()
  const [query,search]=useState("")
  const [expanded,expand]=useState<{path:string;title:string|null}>()
  const activeGroup=items.find(item=>item.items?.some(link=>link.url===path))
  const open=expanded?.path===path?expanded.title:activeGroup?.title
  const term=query.trim().toLowerCase()
  const links: NavGroup[]=items.flatMap(item=>item.items??(item.url?[{...item,url:item.url}]:[]))
    .filter(item=>(item.title+" "+item.url?.split("/").pop()).toLowerCase().includes(term))
  function close(){
    setOpenMobile(false)
    search("")
    expand(undefined)
  }
  return <SidebarGroup className="px-3">
    <label className="mb-4 flex items-center gap-2 rounded-lg border border-sidebar-border bg-white/5 px-3 text-sidebar-foreground/75 focus-within:ring-2 focus-within:ring-sidebar-ring">
      <Search size={16}/>
      <input type="search" aria-label="Search navigation" placeholder="Find a page" value={query}
        onChange={e=>search(e.target.value)} className="h-10 min-w-0 flex-1 text-sm text-white outline-none placeholder:text-sidebar-foreground/65"/>
    </label>
    <p className="mb-2 px-2 text-[11px] font-semibold tracking-[.16em] text-sidebar-foreground/65 uppercase">{term?"Search results":"Workspace"}</p>
    {term&&!links.length&&<p role="status" className="p-2 text-sm">No matching pages</p>}
    <SidebarMenu>
      {(term?links:items).map(item=>{
        const shown=!term&&item.title===open
        return <SidebarMenuItem key={item.title}>
          {!term&&item.items?<><SidebarMenuButton aria-expanded={shown} isActive={activeGroup===item}
            onClick={()=>expand({path,title:shown?null:item.title})} className="h-11 gap-3">
            {item.icon}<span>{item.title}</span><ChevronDown className={shown?"ml-auto rotate-180":"ml-auto"}/>
          </SidebarMenuButton>
          {shown&&<SidebarMenuSub className="mr-0 gap-1 pr-0">
            {item.items.map(sub=><SidebarMenuSubItem key={sub.title}>
              <Link href={sub.url} onClick={close} aria-current={sub.url===path?"page":undefined}
                className="flex min-h-10 items-center rounded-lg px-3 py-2 text-sm text-sidebar-foreground/80 hover:bg-sidebar-accent hover:text-white aria-[current=page]:bg-sidebar-accent aria-[current=page]:font-semibold aria-[current=page]:text-sidebar-primary">
                {sub.title}
              </Link>
            </SidebarMenuSubItem>)}
          </SidebarMenuSub>}</>:<SidebarMenuButton asChild isActive={item.url===path} className="h-11 gap-3">
            <Link href={item.url!} onClick={close} aria-current={item.url===path?"page":undefined}>{item.icon}<span>{item.title}</span></Link>
          </SidebarMenuButton>}
        </SidebarMenuItem>
      })}
    </SidebarMenu>
  </SidebarGroup>
}
