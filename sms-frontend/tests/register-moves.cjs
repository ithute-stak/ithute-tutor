// Invoked by the disposable authenticated browser suite. The separate
// reviewer session owns this move. No fixture identity is sent as authority.
const assert = require("node:assert/strict")
const {fetchFixture} = require("./isolated-browser.cjs")

module.exports = async function registerMoves(page, origin, request, sid, actor, previous, south) {
  assert.equal(origin, "https://127.0.0.1:3218")
  const errors = []
  page.on("pageerror", error => errors.push(error.message))
  await page.setViewportSize({width:390,height:820})
  await page.goto(origin + "/dashboard/students/attendance")
  const dialog = page.getByRole("dialog")
  const button = name => page.getByRole("button",{name,exact:true})
  const read = path => request(page,path,200,sid,undefined,"GET",actor)
  const register = "workspace/register"
  await page.getByText("3 learners · 25 seats").waitFor()
  const day = await page.getByLabel("Register date").inputValue()
  const [from,to] = (await read(register)).rooms
  assert.deepEqual([from.name,to.name,to.capacity],["Grade north · A","Grade north · B",2])
  const source = register + "/" + from.id
  const destination = register + "/" + to.id
  const route = source + "/move"
  const listing = source + "?day=" + day
  const target = destination + "?day=" + day
  const original = await read(listing)
  const learner = original.find(r => r.name === "Casey north")
  assert.equal(learner.status,null)
  assert.deepEqual(await read(target),[])
  const payload = {enrollment:learner.enrollment,destination:to.id,expected_day:day}
  const post = (code,body=payload,who=actor) => request(page,route,code,sid,body,"POST",who)
  await post(403,payload,previous)
  await post(404,{...payload,destination:south.roll.room})
  await request(page,route,403,south.sid,payload,"POST",actor)
  assert.match((await post(409,{...payload,expected_day:"2025-02-03"})).detail,/school date changed/)
  assert.deepEqual(await read(listing),original)
  await button("Move learners").click()
  const choose = dialog.getByLabel("Destination for Casey north")
  const move = button("Move Casey north")
  async function submit() {
    await choose.selectOption(to.id)
    page.once("dialog",prompt=>prompt.accept())
    await move.click()
  }
  async function focused(node) {
    await node.waitFor()
    await page.waitForFunction(el=>document.activeElement===el,await node.elementHandle(),{timeout:4000})
  }
  const uri = path => origin + "/api/" + path
  const seen = []
  const track = req => {
    if ([route,listing,target,"auth/refresh"].some(path=>req.url()===uri(path))) {
      seen.push([req.method(),req.url(),req.headers()["x-school-id"],req.headers()["x-tutor-expected-actor"]])
    }
  }
  page.on("request",track)
  // Nothing was committed. Only an explicit second submission may try again.
  await page.route(uri(route),r=>r.abort("internetdisconnected"),{times:1})
  await submit()
  await focused(dialog.getByText(/^The learner is still in the original class/))
  const call = path => [path===route?"POST":"GET",uri(path),sid,actor]
  assert.deepEqual(seen,[route,listing,target].map(call))
  assert.equal(await choose.inputValue(),"")
  seen.length = 0

  // Commit once, then lose the response and the first destination read.
  let accepted
  await page.route(uri(route),async r=>{
    const response = await fetchFixture(r,6500)
    accepted = [r.request().postDataJSON(),response.status(),await response.json()]
    await r.abort("failed")
  },{times:1})
  await page.route(uri(target),r=>r.abort("internetdisconnected"),{times:1})
  await submit()
  await focused(button("Check class lists"))
  assert.deepEqual(accepted,[payload,200,{moved:true}])
  assert.equal(await move.count(),0)
  await page.keyboard.press("Enter")
  await focused(dialog.getByText("Casey north is now in Grade north · B.",{exact:true}))
  page.off("request",track)
  assert.deepEqual(seen,[route,listing,target,listing,target].map(call))
  assert.equal(await choose.count(),0)
  assert.equal(await dialog.getByLabel("Destination for Avery north").count(),1)
  await post(409)
  assert.deepEqual(await read(listing),original.filter(r=>r.id!==learner.id))
  const [current] = await read(target)
  assert.equal(current.id,learner.id)
  assert.ok(current.current && current.enrollment !== learner.enrollment)
  const past = (await read(source+"?day=2025-02-03")).find(r=>r.id===learner.id)
  assert.deepEqual([past.enrollment,past.current,past.status],[learner.enrollment,false,"late"])
  await page.keyboard.press("Escape")
  await dialog.waitFor({state:"hidden"})
  await page.getByRole("combobox",{name:"Class",exact:true}).selectOption(to.id)
  await page.getByText("1 learner · 2 seats").waitFor()
  console.log("PASS class move scoped reads, two lost replies, keyboard recovery, no replay, dated history, cross-school denial")

  const select = page.getByRole("combobox",{name:"Class",exact:true})
  await select.selectOption(from.id)
  await page.getByText("2 learners · 25 seats").waitFor()
  const seats = "school-classes/" + from.link + "/capacity"
  const assignments = "academic/assignments"
  const changeSeats = (capacity,expected) => seats + "?capacity=" + capacity + "&expected_capacity=" + expected
  const patch = (status,capacity,expected,who=actor,school=sid) =>
    request(page,changeSeats(capacity,expected),status,school,undefined,"PATCH",who)
  await patch(403,24,25,previous)
  await patch(403,24,25,actor,south.sid)
  await patch(409,1,25)
  await patch(409,24,26)
  await request(page,register,403,sid,undefined,"GET",previous)
  const setup = []
  const watch = req => {
    const path = new URL(req.url()).pathname.slice("/api/".length)
    if ([seats,assignments,register,"auth/refresh"].includes(path)) {
      setup.push([req.method(),path,req.headers()["x-school-id"],req.headers()["x-tutor-expected-actor"]])
    }
  }
  let status
  const drop = async r => {
    const response = await fetchFixture(r,6500)
    status = response.status()
    await r.abort("failed")
  }
  await button("Capacity").click()
  const field = dialog.getByLabel("Seats")
  assert.equal(await field.inputValue(),"25")
  await field.fill("24")
  await page.route(uri(changeSeats(24,25)),drop,{times:1})
  await page.route(uri(register),r=>r.abort("internetdisconnected"),{times:1})
  page.on("request",watch)
  await button("Update capacity").click()
  await focused(button("Check class settings"))
  assert.equal(status,200)
  assert.equal(await field.count(),0)
  await page.keyboard.press("Enter")
  await focused(dialog.getByText("Current capacity for Grade north · A is 24.",{exact:true}))
  page.off("request",watch)
  assert.deepEqual(setup,[["PATCH",seats,sid,actor],["GET",register,sid,actor],["GET",register,sid,actor]])
  assert.equal(await field.inputValue(),"24")
  await page.keyboard.press("Escape")
  await dialog.waitFor({state:"hidden"})
  await page.getByText("2 learners · 24 seats").waitFor()
  await patch(409,25,25)
  await patch(200,24,24)

  await select.selectOption(to.id)
  await page.getByText("1 learner · 2 seats").waitFor()
  const options = await read(register)
  const teacher = options.teachers.find(t=>t.name==="Science north")
  const subject = options.subjects.find(s=>s.name==="Science north" && s.grade===to.grade)
  const course = {academic_year_id:options.year,teacher_id:teacher.id,subject_id:subject.id,class_id:to.id,term_id:null}
  const write = assignments + "?current_year_only=true"
  const assign = (code,data=course,who=actor) => request(page,write,code,sid,data,"POST",who)
  await assign(403,course,previous)
  await assign(404,{...course,class_id:south.roll.room})
  await request(page,assignments,403,sid,undefined,"GET",previous)
  const [old] = await read(assignments)
  assert.notEqual(old.academic_year_id,options.year)
  await assign(409,{...course,academic_year_id:old.academic_year_id})
  await button("Assign teacher").click()
  await dialog.getByLabel("Teacher",{exact:true}).selectOption(teacher.id)
  await dialog.getByLabel("Subject",{exact:true}).selectOption(subject.id)
  setup.length = 0
  await page.route(uri(write),drop,{times:1})
  page.on("request",watch)
  await button("Assign for current year").click()
  await focused(dialog.getByText("The full-year teaching assignment is active.",{exact:true}))
  page.off("request",watch)
  assert.equal(status,201)
  assert.deepEqual(setup,[["POST",assignments,sid,actor],["GET",register,sid,actor],["GET",assignments,sid,actor]])
  await assign(409)
  assert.deepEqual(await read(assignments+"?subject_id="+south.roll.room),[])
  const saved = await read(assignments+"?class_id="+to.id)
  assert.equal(saved.length,1)
  for (const [k,v] of Object.entries(course)) assert.equal(saved[0][k],v)
  console.log("PASS capacity and assignment, stale year, stale seats, cross-school and actor denial, read-only recovery")
  await page.keyboard.press("Escape")
  await dialog.waitFor({state:"hidden"})
  await select.selectOption(from.id)
  const when = "2025-02-03"
  await page.getByLabel("Register date").fill(when)
  await page.getByText("3 learners · 24 seats").waitFor()
  const query = "?room=" + from.id + "&month=" + when
  const report = "learner-leave/report" + query
  const sheet = "learner-leave/sheet" + query
  for (const path of [report,sheet]) {
    await request(page,path,403,sid,undefined,"GET",previous)
    await request(page,path,403,south.sid,undefined,"GET",actor)
  }
  const totals = await read(report)
  assert.equal(totals.length,3)
  assert.ok(totals.some(r=>r.name.startsWith("Casey north") && r.late===1))
  // Substitute a stale identity on a real response. No private rows may render.
  const calls = []
  const monitor = req => {
    if ([uri(sheet),uri("auth/refresh")].includes(req.url())) {
      calls.push([req.url(),req.method(),req.headers()["x-tutor-expected-actor"]])
    }
  }
  page.on("request",monitor)
  await page.route(uri(sheet),async r=>{
    const res = await fetchFixture(r,6500)
    assert.equal(res.status(),200)
    assert.equal(res.headers()["x-tutor-user-id"],actor)
    await r.fulfill({response:res,headers:{...res.headers(),"x-tutor-user-id":previous}})
  },{times:1})
  await button("Monthly report").click()
  const error = dialog.getByRole("alert")
  await error.waitFor()
  assert.match(await error.innerText(),/Could not verify/)
  assert.doesNotMatch(await dialog.innerText(),/Avery|Blake|Casey|Recorded days/)
  const retry = button("Retry report")
  assert.equal(await retry.getAttribute("aria-describedby"),await error.getAttribute("id"))
  await focused(retry)
  for (const wrong of [south.sid+"/"+from.id+"/2025-02", sid+"/"+to.id+"/2025-02", sid+"/"+from.id+"/2025-01"]) {
    await page.route(uri(sheet),async route=>{
      const res = await fetchFixture(route,6500)
      assert.equal(res.headers()["x-tutor-report-scope"],sid+"/"+from.id+"/2025-02")
      await route.fulfill({response:res,headers:{...res.headers(),"x-tutor-report-scope":wrong}})
    },{times:1})
    const previousRetry = await retry.elementHandle()
    await page.keyboard.press("Enter")
    await page.waitForFunction(el=>!el.isConnected,previousRetry,{timeout:4000})
    await focused(retry)
    assert.match(await error.innerText(),/school, class and month/)
    assert.doesNotMatch(await dialog.innerText(),/Avery|Blake|Casey|Recorded days/)
  }
  await page.keyboard.press("Enter")
  await focused(dialog.getByRole("region",{name:"Attendance report for 2025-02"}))
  await dialog.getByText("Recorded days · 2025-02").waitFor()
  assert.match(await dialog.innerText(),/Casey north/)
  page.off("request",monitor)
  assert.deepEqual(calls,Array.from({length:5},()=>[uri(sheet),"GET",actor]))
  console.log("PASS reports, previous actor denied, wrong account, school, class and month concealed, explicit read-only retry and dated totals")
  await page.keyboard.press("Escape")
  await dialog.waitFor({state:"hidden"})

  const rules = "learner-leave/rules"
  const initial = await read(rules)
  assert.equal(initial.school_id,sid)
  assert.deepEqual([initial.maximum,initial.backdate],[null,null])
  const put = (code,data,who=actor,school=sid) => request(page,rules,code,school,data,"PUT",who)
  await request(page,rules,403,sid,undefined,"GET",previous)
  await put(403,initial,previous)
  await put(403,{...initial,school_id:south.sid})
  await put(403,initial,actor,south.sid)
  await button("School attendance settings").click()
  const edit = button("Edit leave settings")
  const downloads = dialog.getByRole("checkbox",{name:/Allow school managers to download monthly attendance/})
  const maximum = dialog.getByLabel("Maximum school days per request")
  const backdate = dialog.getByLabel("Days allowed in the past")
  const saveRules = dialog.getByRole("button",{name:"Save settings",exact:true})
  const feedback = pattern => page.getByRole("status").filter({hasText:pattern})
  await edit.click()
  assert.equal(await downloads.isChecked(),false)
  await downloads.press("Space")
  assert.ok(await downloads.isChecked())
  await maximum.fill("7")
  const rival = await put(200,{...initial,backdate:3})
  assert.equal(rival.revision,initial.revision+1)
  const [stale] = await Promise.all([
    page.waitForResponse(r=>r.url()===uri(rules)&&r.request().method()==="PUT"),
    saveRules.click()
  ])
  assert.equal(stale.status(),409)
  await focused(feedback(/^Settings changed elsewhere/))
  assert.deepEqual(await read(rules),rival)

  await edit.click()
  assert.equal(await maximum.inputValue(),"")
  assert.equal(await backdate.inputValue(),"3")
  assert.equal(await downloads.isChecked(),false)
  await downloads.press("Space")
  await maximum.fill("7")
  const observed = []
  const observe = req => {
    if ([uri(rules),uri("auth/refresh")].includes(req.url())) observed.push([
      req.method(),req.url(),req.headers()["x-school-id"],req.headers()["x-tutor-expected-actor"]])
  }
  page.on("request",observe)
  const lost = async route => {
    if (route.request().method()==="PUT") return drop(route)
    return route.abort("internetdisconnected")
  }
  await page.route(uri(rules),lost,{times:2})
  await saveRules.click()
  await focused(button("Check school settings"))
  assert.equal(status,200)
  assert.equal(await edit.count(),0)
  await page.keyboard.press("Enter")
  await focused(feedback(/^Save unconfirmed/))
  page.off("request",observe)
  assert.deepEqual(observed,["PUT","GET","GET"].map(method=>[method,uri(rules),sid,actor]))
  const latest = {...rival,maximum:7,attendance_export:true,revision:rival.revision+1}
  assert.deepEqual(await read(rules),latest)
  await put(409,rival)
  await edit.click()
  assert.equal(await maximum.inputValue(),"7")
  assert.equal(await backdate.inputValue(),"3")
  assert.ok(await downloads.isChecked())
  await downloads.press("Space")
  assert.equal(await downloads.isChecked(),false)
  await maximum.fill("")
  await backdate.fill("")
  await saveRules.click()
  await focused(feedback(/^School settings saved/))
  assert.deepEqual(await read(rules),{...initial,revision:initial.revision+3})
  assert.deepEqual(errors,[])
  console.log("PASS monthly CSV keyboard policy opt-in, stale change refused, interrupted save recovered and opt-out restored")
  console.log("PASS leave settings stale edit, scoped keyboard retry, lost response, one write, no cross-account or cross-school change")
}


module.exports.withdraw = async function withdraw(page, origin, request, fixture, scope, actor, reviewer) {
  const {sid,roll,lessons,correction} = scope
  const {room,assignment} = roll
  const {day,student} = correction
  const base = "workspace/register/" + room
  const access = base + "/access?day=" + day + "&assignment=" + assignment
  const roster = base + "?day=" + day
  const get = (path,status=200,user=actor) => request(page,path,status,sid,undefined,"GET",user)
  assert.deepEqual(await get(access),{room,school_id:sid,assignment,day})
  await get(access,403,reviewer)
  await get(access.replace(assignment,room),403)
  const before = await get(roster)
  const lesson = await get(lessons)
  assert.equal(before.length,3)
  assert.equal(lesson.length,1)
  assert.equal(lesson[0].assignment,assignment)
  const name = page.getByRole("dialog").getByText("Avery north",{exact:true})
  await name.waitFor()
  fixture("--withdraw-course")
  try {
    await get(roster,403)
    assert.deepEqual(await get(lessons),[])
    await request(page,base+"/attendance",403,sid,{day,marks:{[student]:"present"}},"POST",actor)
    const denied = await request(page,"lesson-register",409,sid,{
      ...roll,marks:{[student]:{status:"present",revision:1}}
    },"POST",actor)
    assert.match(denied.detail,/Lesson changed or unavailable/)
    const [result, portal] = await Promise.all([
      page.waitForResponse(r=>r.url()===origin+"/api/"+access),
      page.waitForResponse(r=>r.url()===origin+"/api/portal/me"),
      page.evaluate(()=>{
        window.dispatchEvent(new PageTransitionEvent("pagehide",{persisted:true}))
        window.dispatchEvent(new PageTransitionEvent("pageshow",{persisted:true}))
      })
    ])
    assert.equal(result.status(),403)
    assert.equal(portal.status(),200)
    assert.deepEqual((await portal.json()).teaching_assignments,[])
    assert.equal(await name.count(),0)
    assert.equal((await get("schools/workspace")).role,"teacher")
    assert.equal((await get("auth/me")).id,actor)
  } finally {
    fixture("--restore-course")
  }
  assert.deepEqual(await get(roster),before)
  assert.deepEqual(await get(lessons),lesson)
  console.log("PASS teacher assignment withdrawal, restored page cleared, same role, daily and lesson writes refused, original records intact")
}


// Use the real signed-in learner from each school's attendance workflow.
// Keep the original single submission and its later approval and cancellation.
module.exports.family = async function family(page,origin,request,sid,student,previous,day,name) {
  const mine = "learner-leave/mine?student=" + student
  const path = "learner-leave/request"
  const read = () => request(page,mine,200,sid,undefined,"GET",student)
  const send = (status,body,who=student) => request(page,path,status,sid,body,"POST",who)
  await request(page,mine,403,sid,undefined,"GET",previous)
  await request(page,"learner-leave/mine?student="+previous,403,sid,undefined,"GET",student)
  const [response,policy] = await Promise.all([
    page.waitForResponse(r=>r.url()===origin+"/api/"+mine,{timeout:6000}), read()
  ])
  assert.equal(response.headers()["cache-control"],"private, no-store")
  assert.equal(response.headers()["x-tutor-user-id"],student)
  assert.ok(policy.enabled && policy.revision>0 && policy.categories.includes("Trip"))
  assert.deepEqual(policy.requests,[])
  const body = {school_id:sid,student,category:"Trip",reason:"Private note",starts:day,ends:day}
  await send(403,body,previous)
  const stale = await send(409,{...body,policy_revision:policy.revision-1})
  assert.match(stale.detail,/Leave settings changed/)
  assert.deepEqual(await read(),policy)
  // Retain coverage of older clients that do not send the revision or actor.
  const result = name==="north"
    ? await send(200,{...body,policy_revision:policy.revision})
    : await request(page,path,200,sid,body,"POST")
  const current = await read()
  assert.equal(current.requests.length,1)
  const [row] = current.requests
  assert.deepEqual([row.id,row.student,row.status],[result.id,student,"pending"])
  await request(page,"learner-leave/withdraw",403,sid,{school_id:sid,id:row.id},"POST",previous)
  await send(409,{...body,policy_revision:policy.revision})
  assert.deepEqual(await read(),current)
  console.log("PASS learner leave policy", name, "private history, wrong actor and stale policy refused, one pending request")
}

module.exports.parent = async function parent(admin,origin,request,isolateRoutes,fixture,sid,reviewer,south) {
  assert.equal(origin,"https://127.0.0.1:3218")
  // Respect the same login limit as the preceding reviewer and teacher.
  const remaining = 61000 - (performance.now()-south.learnerLoginAt)
  if (remaining>0) await admin.waitForTimeout(remaining)
  const rules = "learner-leave/rules"
  const before = await request(admin,rules,200,sid,undefined,"GET",reviewer)
  const configure = body=>request(admin,rules,200,sid,body,"PUT",reviewer)
  const ctx = await admin.context().browser().newContext({ignoreHTTPSErrors:true,serviceWorkers:"block",
    viewport:{width:390,height:820},timezoneId:"Africa/Maseru"})
  const errors = []
  let policy
  try {
    await isolateRoutes(ctx,errors)
    const tab = await ctx.newPage()
    tab.on("pageerror",e=>errors.push(e.message))
    tab.setDefaultTimeout(10000)
    await tab.goto(origin+"/ready")
    await request(tab,"auth/school/login",200,null,
      {email:"parent-north@example.org",password:process.env.BROWSER_PASSWORD},"POST")
    const actor = (await request(tab,"auth/me",200)).id
    const get = (path,status=200,school=sid,who=actor)=>request(tab,path,status,school,undefined,"GET",who)
    const access = "portal/family/access"
    const portal = "portal/me"
    await request(admin,access,403,sid,undefined,"GET",reviewer)
    for (const path of [access,portal]) {
      await get(path,403,sid,reviewer)
      await get(path,403,south.sid)
    }
    assert.equal((await get("schools/workspace")).role,"parent")
    const family = await get(portal)
    assert.equal(family.children.length,2)
    const [avery,blake] = ["Avery","Blake"].map(first=>family.children.find(c=>c.name.includes(first)).student_id)
    const [reply,scope] = await Promise.all([
      tab.waitForResponse(r=>r.url()===origin+"/api/"+access),get(access)
    ])
    assert.equal(reply.headers()["cache-control"],"private, no-store")
    assert.equal(reply.headers()["x-tutor-user-id"],actor)
    const placements = family.children.map(c=>c.placement).sort()
    assert.equal(new Set(placements).size,2)
    for(const key of placements) assert.match(key,/^[a-f0-9]{64}$/)
    assert.deepEqual(scope,{school_id:sid,active:[avery,blake].sort(),scheduled:[],placements})
    const mine = "learner-leave/mine?student="+avery
    assert.equal((await get(mine)).enabled,false)
    policy = await configure({...before,guardians:true,categories:["Trip"]})
    const button = name=>tab.getByRole("button",{name,exact:true})
    const focused = async locator=>{
      await locator.waitFor()
      await tab.waitForFunction(el=>document.activeElement===el,await locator.elementHandle(),{timeout:3500})
    }
    const open = button("Request leave")
    const choose = tab.getByLabel("Choose learner")
    const dialog = tab.getByRole("dialog",{name:"Request leave"})
    await tab.goto(origin+"/dashboard?family=attendance")
    await choose.selectOption(avery)
    await open.click()
    await dialog.getByLabel("Category").selectOption("Trip")
    await dialog.getByLabel("From").fill("2025-02-04")
    await dialog.getByLabel("Through").fill("2025-02-04")
    await dialog.getByLabel(/^Reason/).fill("Private family test")
    const path = "learner-leave/request"
    const target = origin+"/api/"+path
    const attempts = []
    tab.on("request",r=>{if(r.url()===target) attempts.push(r.postDataJSON())})
    let status
    await tab.route(target,async route=>{
      const response = await fetchFixture(route,6500)
      status = response.status()
      await route.abort("failed")
    },{times:1})
    await tab.route(origin+"/api/"+mine,route=>route.abort("internetdisconnected"),{times:1})
    await button("Submit request").click()
    const retry = button("Check my requests")
    await focused(retry)
    assert.equal(status,200)
    await retry.press("Enter")
    await focused(tab.getByText("Change unconfirmed. Review your leave requests before trying again.",{exact:true}))
    assert.equal(attempts.length,1)
    assert.equal(attempts[0].student,avery)
    await button("Withdraw").waitFor()
    await choose.selectOption(blake)
    await tab.getByText("No requests yet.",{exact:true}).waitFor()
    assert.equal(await tab.getByText("Private family test").count(),0)
    await choose.selectOption(avery)
    tab.once("dialog",d=>d.accept())
    await button("Withdraw").click()
    await focused(tab.getByText("Leave request withdrawn.",{exact:true}))
    assert.equal((await get(mine)).requests[0].status,"withdrawn")
    await open.click()
    await dialog.getByLabel(/^Reason/).fill("Another private draft")
    fixture("--unlink-avery")
    const [updated] = await Promise.all([
      tab.waitForResponse(r=>r.url()===origin+"/api/"+portal),
      tab.evaluate(()=>{
        window.dispatchEvent(new PageTransitionEvent("pagehide",{persisted:true}))
        window.dispatchEvent(new PageTransitionEvent("pageshow",{persisted:true}))
      })
    ])
    assert.deepEqual((await updated.json()).children.map(c=>c.student_id),[blake])
    await open.waitFor()
    assert.equal(await choose.count(),0)
    assert.equal(await dialog.count(),0)
    assert.equal(await tab.getByText(/Avery|Private family test/).count(),0)
    assert.deepEqual(await get(access),{school_id:sid,active:[blake],scheduled:[],
      placements:[family.children.find(c=>c.student_id===blake).placement]})
    assert.equal((await get("schools/workspace")).role,"parent")
    assert.equal((await get("auth/me")).id,actor)
    await get(mine,403)
    assert.equal(attempts.length,1)
    await request(tab,path,403,sid,attempts[0],"POST",actor)
    await request(tab,"auth/logout",200,null,{},"POST")
    assert.deepEqual(errors,[])
    console.log("PASS parent leave, dropped reply and failed refresh, keyboard retry without replay, sibling privacy and same-role unlink")
  } finally {
    await ctx.close()
    if(policy) await configure({...before,revision:policy.revision})
  }
}
