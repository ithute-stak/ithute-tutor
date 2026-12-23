"use client"

import { Fragment, useLayoutEffect, useRef, useState, type ReactNode } from "react"
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight, Search } from "lucide-react"
import { Button } from "./ui/button"
import styles from "./record-table.module.css"

type Value = string | number | null | undefined
export type Column<T> = {
  label: string
  value?: (row:T) => Value
  render?: (row:T) => ReactNode
  filter?: boolean
}
type Props<T> = {
  name: string
  rows: T[]
  rowKey: (row:T,index:number) => string
  columns: Column<T>[]
  expanded?: (row:T) => ReactNode
  empty?: string
}

const collator = new Intl.Collator("en", {numeric:true, sensitivity:"base"})
const text = (value:Value) => String(value ?? "").trim()
const sizes = [10,25,50,100]

export function RecordTable<T>({name,rows,rowKey,columns,expanded,empty}:Props<T>) {
  const [query,search]=useState("")
  const [filters,filter]=useState<Record<string,string>>({})
  const [sort,order]=useState({key:"",desc:false})
  const [size,resize]=useState(10)
  const [page,go]=useState(0)
  const term=query.toLowerCase().trim()
  const searchable=columns.filter(c=>c.value)
  const filtered=rows.filter(row=>searchable.every(c=>!filters[c.label]||text(c.value?.(row))===filters[c.label])
    && (!term||searchable.some(c=>text(c.value?.(row)).toLowerCase().includes(term))))
  const sortBy=searchable.find(c=>c.label===sort.key)?.value
  if(sortBy) filtered.sort((a,b)=>{
    const left=sortBy(a), right=sortBy(b)
    const diff=typeof left==="number"&&typeof right==="number"?left-right:collator.compare(text(left),text(right))
    return sort.desc?-diff:diff
  })
  const pages=Math.ceil(filtered.length/size)
  const current=Math.max(0,Math.min(page,pages-1))
  const start=current*size
  const active=!!query||Object.values(filters).some(Boolean)
  function toggle(key:string){
    order({key,desc:key===sort.key&&!sort.desc})
    go(0)
  }
  const table=useRef<HTMLTableElement>(null)
  const returnToRows=useRef(false)
  function changePage(next:number){
    if(next===current)return
    returnToRows.current=true
    go(next)
  }
  useLayoutEffect(()=>{
    if(!returnToRows.current)return
    returnToRows.current=false
    const element=table.current
    if(!element)return
    const margin=parseFloat(getComputedStyle(element).scrollMarginTop)
    if(element.getBoundingClientRect().top<margin){
      element.focus({preventScroll:true})
      element.scrollIntoView({block:"start",inline:"nearest"})
    }
  },[page])
  const compactFirst=Math.max(0,Math.min(current-1,pages-3))
  const first=Math.max(0,Math.min(current-2,pages-5))
  return <div className={styles.root}>
    <div className={styles.tools}>
      <label className="flex items-center gap-2">Show
        <select aria-label={name+" rows per page"} value={size} onChange={e=>{resize(Number(e.target.value));go(0)}}>
          {sizes.map(n=><option key={n}>{n}</option>)}
        </select> entries
      </label>
      {columns.filter(c=>c.filter).map(c=>{
        const options=Array.from(new Set(rows.map(r=>text(c.value?.(r))).filter(Boolean))).sort(collator.compare)
        if(!options.length&&!filters[c.label])return null
        return <select key={c.label} aria-label={"Filter "+name+" by "+c.label} value={filters[c.label]||""}
          onChange={e=>{filter({...filters,[c.label]:e.target.value});go(0)}}>
          <option value="">{c.label} · All</option>
          {options.map(value=><option key={value}>{value}</option>)}
        </select>
      })}
      <select className={styles.mobileSort} aria-label={"Sort "+name} value={sort.key} onChange={e=>{order({key:e.target.value,desc:false});go(0)}}>
        <option value="">Sort by</option>
        {searchable.map(c=><option key={c.label}>{c.label}</option>)}
      </select>
      {sort.key&&<Button type="button" className={styles.mobileSort} variant="outline" onClick={()=>toggle(sort.key)}>{sort.desc?"Descending":"Ascending"}</Button>}
      <label className={styles.search}><Search size={16}/><input type="search" aria-label={"Search "+name} placeholder={"Search "+name.toLowerCase()} value={query} onChange={e=>{search(e.target.value);go(0)}}/></label>
      {active&&<Button type="button" variant="ghost" onClick={()=>{search("");filter({});go(0)}}>Clear</Button>}
    </div>
    <table ref={table} tabIndex={-1} className={styles.table} aria-label={name}>
      <thead><tr>{columns.map(c=>{
        const selected=sort.key===c.label
        const Icon=selected?(sort.desc?ArrowDown:ArrowUp):ArrowUpDown
        return <th key={c.label} scope="col" aria-sort={selected?(sort.desc?"descending":"ascending"):undefined}>
          {c.value?<button type="button" onClick={()=>toggle(c.label)}>{c.label}<Icon size={14} aria-hidden/></button>:c.label}
        </th>
      })}</tr></thead>
      <tbody>{filtered.slice(start,start+size).map((row,index)=>{
        const detail=expanded?.(row)
        return <Fragment key={rowKey(row,start+index)}>
          <tr>{columns.map(c=><td key={c.label} data-label={c.label}><div>{c.render?c.render(row):text(c.value?.(row))||"—"}</div></td>)}</tr>
          {detail&&<tr><td colSpan={columns.length}>{detail}</td></tr>}
        </Fragment>
      })}</tbody>
    </table>
    {!filtered.length&&<p role="status" className="p-5 text-center text-muted-foreground">{active?"No matching records.":empty||"No records yet."}</p>}
    {!!filtered.length&&<div className={styles.footer}>
      <span role="status">Showing {start+1}–{Math.min(start+size,filtered.length)} of {filtered.length}{active?" (filtered from "+rows.length+")":""}</span>
      {pages>1&&<nav aria-label={name+" pages"}>
        <button type="button" aria-label="Previous page" disabled={!current} onClick={()=>changePage(current-1)}><ChevronLeft size={16}/></button>
        {Array.from({length:Math.min(pages,5)},(_,i)=>first+i).map(n=><button type="button" key={n} className={n<compactFirst||n>=compactFirst+3?styles.extraPage:undefined} aria-current={current===n?"page":undefined} onClick={()=>changePage(n)}>{n+1}</button>)}
        <button type="button" aria-label="Next page" disabled={current===pages-1} onClick={()=>changePage(current+1)}><ChevronRight size={16}/></button>
      </nav>}
    </div>}
  </div>
}
