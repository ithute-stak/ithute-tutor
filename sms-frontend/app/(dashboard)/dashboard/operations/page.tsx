"use client"

import {Community} from "@/components/community"
import {OperationsControls} from "@/components/operations-controls"
import {Boarding} from "@/components/boarding"
import { TaskViews } from "@/components/task-views"
import { OperationsRegister } from "@/components/operations-register"
import { failure } from "@/components/school-services"
import * as React from "react"
import { BookOpen, Bus, CalendarDays, Loader2, Package, Plus } from "lucide-react"

import { Dialog, DialogTrigger } from "@/components/ui/dialog"
import { CustomDialogContent } from "@/components/ui/custom-dialog"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { addAsset, addCalendarEvent, addLibraryBook, addTransportRoute, getAssets, getCalendar, getLibraryBooks, getTransportRoutes, type CalendarEvent, type InventoryAsset, type LibraryBook, type TransportRoute } from "@/api/operations"
import { useSchoolWorkspace } from "@/provider/school_workspace_provider"

type Tab = "desk" | "community" | "boarding" | "calendar" | "library" | "transport" | "assets"

export default function OperationsPage() {
  const { workspace } = useSchoolWorkspace()
  if (!workspace) return <p role="status">Loading school…</p>
  return <SchoolOperations key={workspace.school.id+":"+workspace.role+":"+workspace.is_platform_admin} />
}

function SchoolOperations() {
  const { workspace } = useSchoolWorkspace()
  const role=workspace?.role
  const manager=!!workspace?.is_platform_admin || ["school_admin","principal","vice_principal","registrar"].includes(role??"")
  const community=!!workspace?.is_platform_admin || role==="school_admin"
  const boarding=!!workspace?.is_platform_admin || ["school_admin","hostel_master","hostel_matron","bursar"].includes(role??"")
  const library=manager || role==="librarian"
  const transport=manager || role==="transport_manager"
  const inventory=manager || role==="procurement_officer" || role==="store_keeper"
  const [tab, setTab] = React.useState<Tab>("calendar")
  const [events, setEvents] = React.useState<CalendarEvent[]>([])
  const [books, setBooks] = React.useState<LibraryBook[]>([])
  const [routes, setRoutes] = React.useState<TransportRoute[]>([])
  const [assets, setAssets] = React.useState<InventoryAsset[]>([])
  const [loading, setLoading] = React.useState(true)
  const [saving, setSaving] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [eventOpen, setEventOpen] = React.useState(false)
  const [eventError, setEventError] = React.useState("")
  const [eventForm, setEventForm] = React.useState({ title: "", description: "", category: "school", starts_at: "", ends_at: "", audience: "all" })
  const [bookForm, setBookForm] = React.useState({ title: "", author: "", isbn: "", category: "", copies_total: 1 })
  const [routeForm, setRouteForm] = React.useState({ name: "", driver_name: "", driver_phone: "", vehicle_registration: "" })
  const [assetForm, setAssetForm] = React.useState({ asset_code: "", name: "", category: "", quantity: 1, location: "" })

  const load = React.useCallback((signal?:AbortSignal) =>
    Promise.all([getCalendar(), getLibraryBooks(), transport?getTransportRoutes():[], inventory?getAssets():[]])
      .then(([calendar, catalogue, services, stock]) => {
        if (signal?.aborted) return
        setEvents(calendar)
        setBooks(catalogue)
        setRoutes(services)
        setAssets(stock)
      })
      .catch(err => { if (!signal?.aborted) setError(failure(err)) })
      .finally(() => { if (!signal?.aborted) setLoading(false) }),
    [transport,inventory])
  React.useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])
  const refresh = async () => {
    setLoading(true)
    setError(null)
    await load()
  }

  const run = async (action: () => Promise<unknown>) => { setSaving(true); setError(null); try { await action(); await refresh() } catch (err) { setError(err instanceof Error ? err.message : "Unable to save") } finally { setSaving(false) } }

  if (loading) return <div className="flex min-h-[55vh] items-center justify-center gap-3 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin" />Loading operations…</div>

  const tabs: Array<[Tab, string, React.ReactNode, number]> = [["calendar", "Calendar", <CalendarDays key="c" className="h-4 w-4" />, events.length], ["library", "Library", <BookOpen key="b" className="h-4 w-4" />, books.length], ["transport", "Transport", <Bus key="t" className="h-4 w-4" />, routes.length], ["assets", "Assets", <Package key="a" className="h-4 w-4" />, assets.length]]

  return <div className="space-y-6"><div className="rounded-2xl border bg-card p-6"><h1 className="text-3xl font-bold tracking-tight">School Operations</h1><p className="mt-2 text-sm text-muted-foreground">One operational workspace for calendar, library, learner transport and school assets.</p></div>{error && <div className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{error}</div>}
  {/* Interpolating foreground and background separately loses contrast
      when a selected section changes between outline and primary. */}
  <div role="group" aria-label="School operations" className="flex flex-wrap gap-2 [&>button]:transition-[box-shadow,transform,translate]">
    {tabs.filter(([k])=>k==="calendar"||k==="library"||(k==="transport"?transport:inventory)).map(([key, label, icon, count]) =>
      <Button key={key} aria-pressed={tab===key} variant={tab===key?"default":"outline"}
        onClick={()=>{setTab(key); if(tab==="desk") void refresh()}}>
        {icon}<span className="ml-2">{label} ({count})</span>
      </Button>)}
    {(library||transport||inventory)&&<Button aria-pressed={tab==="desk"} variant={tab==="desk"?"default":"outline"} onClick={()=>setTab("desk")}>Service desk</Button>}
    {boarding&&<Button aria-pressed={tab==="boarding"} variant={tab==="boarding"?"default":"outline"} onClick={()=>setTab("boarding")}>Hostels and rent</Button>}
    {community&&<Button aria-pressed={tab==="community"} variant={tab==="community"?"default":"outline"} onClick={()=>setTab("community")}>Learning community</Button>}
  </div>
  {tab==="desk"&&(library||transport||inventory)&&workspace&&<OperationsControls key={workspace.school.id+role} school={workspace.school.id}/>}
  {tab==="community"&&community&&workspace&&<Community key={workspace.school.id} school={workspace.school.id}/>}
  {tab==="boarding"&&boarding&&workspace&&<Boarding key={workspace.school.id} school={workspace.school.id}/>}

  {tab === "calendar" && <Card>
    <CardHeader className="flex flex-wrap items-center justify-between gap-3">
      <CardTitle>School calendar</CardTitle>
      {manager && <Dialog open={eventOpen} onOpenChange={open=>{
        if(saving)return
        setEventError("")
        setEventOpen(open)
      }}>
        <DialogTrigger asChild><Button type="button"><Plus/>Add event</Button></DialogTrigger>
        <CustomDialogContent title="Create School Event" className="sm:max-w-lg">
          <form className="space-y-4" onSubmit={async e=>{
            e.preventDefault()
            if(saving || !eventForm.title.trim() || !eventForm.starts_at)return
            setSaving(true)
            setEventError("")
            try {
              await addCalendarEvent({
                ...eventForm,
                starts_at: new Date(eventForm.starts_at).toISOString(),
                ends_at: eventForm.ends_at ? new Date(eventForm.ends_at).toISOString() : null,
              })
              setEventOpen(false)
              setEventForm(v=>({...v,title:"",starts_at:""}))
              await refresh()
            } catch(err) {
              setEventError(err instanceof Error ? err.message : "Unable to save")
            } finally {
              setSaving(false)
            }
          }}>
            <div className="grid gap-1.5">
              <Label htmlFor="event-title">Title</Label>
              <Input id="event-title" required disabled={saving} value={eventForm.title} onChange={e=>setEventForm({...eventForm,title:e.target.value})}/>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="event-start">Starts</Label>
              <Input id="event-start" required disabled={saving} type="datetime-local" value={eventForm.starts_at} onChange={e=>setEventForm({...eventForm,starts_at:e.target.value})}/>
            </div>
            {eventError && <p role="alert" className="text-destructive">{eventError}</p>}
            <Button className="w-full" disabled={saving || !eventForm.title.trim() || !eventForm.starts_at}>
              {saving ? "Saving…" : "Save event"}
            </Button>
          </form>
        </CustomDialogContent>
      </Dialog>}
    </CardHeader>
    <CardContent className="space-y-3">{events.map((item) => <div key={item.id} className="rounded-lg border p-3"><div className="font-medium">{item.title}</div><div className="mt-1 text-xs text-muted-foreground">{new Date(item.starts_at).toLocaleString()} · {item.audience}</div></div>)}{events.length === 0 && <div className="text-sm text-muted-foreground">No events.</div>}</CardContent>
  </Card>}

  {tab === "library" && <TaskViews label="Library catalogue tasks" tasks={[
    { label: "Library catalogue", icon: "list", content: <>
      <Card><CardHeader><CardTitle>Library catalogue</CardTitle></CardHeader><CardContent className="space-y-3">{books.map((item) => <div key={item.id} className="rounded-lg border p-3"><div className="font-medium">{item.title}</div><div className="mt-1 text-xs text-muted-foreground">{item.author || "Unknown author"} · {item.copies_available}/{item.copies_total} available</div></div>)}</CardContent></Card>
    </> },
    { label: "Loans and returns", icon: "review", available: Boolean(workspace && library), content: <>
      {workspace &&
        <OperationsRegister key={workspace.school.id+tab} school={workspace.school.id} mode={tab} refresh={refresh}
          options={books.map(b=>({id:b.id,name:b.title}))}/>}
    </> },
    { label: "Add book", icon: "add", dialog: true, feedback: error, available: Boolean(library), content: <>
      {library && <Card><CardContent className="space-y-3"><div className="grid gap-1.5"><Label>Title</Label><Input value={bookForm.title} onChange={(e) => setBookForm((v) => ({ ...v, title: e.target.value }))} /></div><div className="grid gap-1.5"><Label>Author</Label><Input value={bookForm.author} onChange={(e) => setBookForm((v) => ({ ...v, author: e.target.value }))} /></div><div className="grid gap-1.5"><Label>Copies</Label><Input type="number" min={0} value={bookForm.copies_total} onChange={(e) => setBookForm((v) => ({ ...v, copies_total: Number(e.target.value) }))} /></div><Button disabled={saving || !bookForm.title} onClick={() => void run(() => addLibraryBook(bookForm))}>Add book</Button></CardContent></Card>}
    </> },
  ]}/>}

  {tab === "transport" && <TaskViews label="Transport routes tasks" tasks={[
    { label: "Transport routes", icon: "list", content: <>
      <Card><CardHeader><CardTitle>Transport routes</CardTitle></CardHeader><CardContent className="space-y-3">{routes.map((item) => <div key={item.id} className="rounded-lg border p-3"><div className="font-medium">{item.name}</div><div className="mt-1 text-xs text-muted-foreground">{item.driver_name || "Driver not assigned"} · {item.vehicle_registration || "Vehicle not assigned"}</div></div>)}</CardContent></Card>
    </> },
    { label: "Passengers", icon: "review", available: Boolean(workspace && transport), content: <>
      {workspace &&
        <OperationsRegister key={workspace.school.id+tab} school={workspace.school.id} mode={tab} refresh={refresh}
          options={routes}/>}
    </> },
    { label: "Add route", icon: "add", dialog: true, feedback: error, content: <>
      <Card><CardContent className="space-y-3"><div className="grid gap-1.5"><Label>Route name</Label><Input value={routeForm.name} onChange={(e) => setRouteForm((v) => ({ ...v, name: e.target.value }))} /></div><div className="grid gap-1.5"><Label>Driver</Label><Input value={routeForm.driver_name} onChange={(e) => setRouteForm((v) => ({ ...v, driver_name: e.target.value }))} /></div><div className="grid gap-1.5"><Label>Vehicle</Label><Input value={routeForm.vehicle_registration} onChange={(e) => setRouteForm((v) => ({ ...v, vehicle_registration: e.target.value }))} /></div><Button disabled={saving || !routeForm.name} onClick={() => void run(() => addTransportRoute(routeForm))}>Add route</Button></CardContent></Card>
    </> },
  ]}/>}

  {tab === "assets" && <TaskViews label="Asset register tasks" tasks={[
    { label: "Asset register", icon: "list", content: <>
      <Card><CardHeader><CardTitle>Asset register</CardTitle></CardHeader><CardContent className="space-y-3">{assets.map((item) => <div key={item.id} className="rounded-lg border p-3"><div className="font-medium">{item.name}</div><div className="mt-1 text-xs text-muted-foreground">{item.asset_code} · Qty {item.quantity} · {item.location || "No location"}</div></div>)}</CardContent></Card>
    </> },
    { label: "Stock count", icon: "review", available: Boolean(workspace && inventory), content: <>
      {workspace &&
        <OperationsRegister key={workspace.school.id+tab} school={workspace.school.id} mode={tab} refresh={refresh}
          options={assets.map(a=>({...a,name:a.asset_code+" · "+a.name}))}/>}
    </> },
    { label: "Add asset", icon: "add", dialog: true, feedback: error, content: <>
      <Card><CardContent className="space-y-3"><div className="grid gap-1.5"><Label>Asset code</Label><Input value={assetForm.asset_code} onChange={(e) => setAssetForm((v) => ({ ...v, asset_code: e.target.value }))} /></div><div className="grid gap-1.5"><Label>Name</Label><Input value={assetForm.name} onChange={(e) => setAssetForm((v) => ({ ...v, name: e.target.value }))} /></div><div className="grid gap-1.5"><Label>Quantity</Label><Input type="number" min={0} value={assetForm.quantity} onChange={(e) => setAssetForm((v) => ({ ...v, quantity: Number(e.target.value) }))} /></div><Button disabled={saving || !assetForm.asset_code || !assetForm.name} onClick={() => void run(() => addAsset(assetForm))}>Add asset</Button></CardContent></Card>
    </> },
  ]}/>}
  </div>
}
