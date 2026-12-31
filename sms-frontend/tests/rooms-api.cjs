// Real local login, workspace selection and school routes. No remote traffic.
const assert = require("node:assert/strict")
const {fetchFixture} = require("./isolated-browser.cjs")
const {chromium, webkit} = require("playwright-core")
const origin = "https://127.0.0.1:3218"
const day = "2027-01-18"

async function request(page, path, status, school, body, method = "GET", reviewer) {
  const result = await page.evaluate(async args => {
    const headers = {"content-type": "application/json"}
    if (args.school) headers["X-School-ID"] = args.school
    if (args.reviewer) {
      const key = args.path.startsWith("admissions/") ? "X-Tutor-Expected-Reviewer" : "X-Tutor-Expected-Actor"
      headers[key] = args.reviewer
    }
    const response = await fetch("/api/" + args.path, {
      method: args.method, headers, body: JSON.stringify(args.body)
    })
    return {status: response.status, data: await response.json()}
  }, {path, school, body, method, reviewer})
  assert.equal(result.status, status, method + " " + path + " returned " + result.status)
  return result.data
}

async function attendance(browser, page, name, width, sid, other, expectOutage) {
  const date = "2025-02-03"
  const register = "workspace/register"
  const options = await request(page, register, 200, sid)
  assert.equal(options.rooms.length, 1)
  const room = options.rooms[0].id
  const path = "learner-leave/sheet?room=" + room + "&month=" + date
  const reportScope = [sid,room,date.slice(0,7)].join("/")
  const rules = await request(page, "learner-leave/rules", 200, sid)
  assert.equal(rules.attendance_detail, false)
  const button = label => page.getByRole("button", {name: label, exact: true})
  const dialog = page.getByRole("dialog")
  async function close() {
    await page.keyboard.press("Escape")
    await dialog.waitFor({state: "hidden"})
  }
  async function report() {
    const [response] = await Promise.all([
      page.waitForResponse(r => r.url() === origin + "/api/" + path),
      button("Monthly report").click()
    ])
    assert.equal(response.status(), 200)
    assert.equal(response.request().headers()["x-school-id"], sid)
    assert.equal(response.headers()["cache-control"], "private, no-store")
    assert.equal(response.headers()["x-tutor-user-id"],actor)
    assert.equal(response.request().headers()["x-tutor-expected-actor"],actor)
    assert.equal(response.headers()["x-tutor-report-scope"],reportScope)
    await dialog.getByText("Recorded days · 2025-02").waitFor()
    const data = await response.json()
    assert.equal(data.rows.length, 3)
    assert.ok(data.rows.every(row => row.name.includes(" " + name + " · ")))
    assert.ok(!JSON.stringify(data).includes("Private note"))
    return data
  }
  await page.goto(origin + "/dashboard/students/attendance")
  await page.getByLabel("Register date").fill(date)
  await page.getByText("3 learners · 25 seats").waitFor()
  await button("Attendance").click()
  const roster = register + "/" + room
  const listing = roster + "?day=" + date
  const post = roster + "/attendance"
  const endpoint = origin + "/api/" + post
  const readUrl = origin + "/api/" + listing
  const actor = (await request(page, "auth/me", 200)).id
  const initial = await request(page, listing, 200, sid, undefined, "GET", actor)
  assert.ok(initial.length === 3 && initial.every(row => !row.status))
  await request(page, listing, 403, sid, undefined, "GET", room)
  await request(page, post, 403, sid, {day:date, marks:{[initial[0].id]:"present"}}, "POST", room)
  const mark = async () => {
    for (const first of ["Avery", "Blake", "Casey"]) {
      await dialog.getByLabel("Attendance for " + first + " " + name).selectOption(first === "Casey" ? "late" : "absent")
    }
  }
  await mark()
  const attempts = []
  const observe = req => {
    if (req.url() === endpoint || req.url() === readUrl || req.url().includes("/auth/refresh")) {
      attempts.push([req.method(), req.headers()["x-tutor-expected-actor"]])
    }
  }
  page.on("request", observe)
  let committed
  await page.route(endpoint, async route => {
    if (name === "north") {
      const res = await fetchFixture(route,6500)
      committed = [res.status(), (await res.json()).recorded]
    }
    await route.abort("failed")
  }, {times:1})
  if (name === "north") await page.route(readUrl, route => route.abort("internetdisconnected"), {times:1})
  const save = button("Save attendance")
  const recovered = page.waitForResponse(r => r.url() === readUrl && r.ok())
  await save.click()
  if (name === "north") {
    const retry = button("Check register")
    await retry.waitFor()
    assert.deepEqual(committed, [200, 3])
    assert.equal(await save.count(), 0)
    await page.waitForFunction(el => document.activeElement === el, await retry.elementHandle(), {timeout:3500})
    await page.keyboard.press("Enter")
  }
  const read = await recovered
  assert.equal(read.headers()["x-tutor-user-id"], actor)
  assert.equal(read.headers()["cache-control"], "private, no-store")
  const notice = dialog.getByText(/Register reloaded. Review the current marks/)
  await notice.waitFor()
  await page.waitForFunction(el => document.activeElement === el, await notice.elementHandle(), {timeout:3500})
  const expected = [["POST",actor], ["GET",actor]]
  if (name === "north") expected.push(["GET",actor])
  assert.deepEqual(attempts, expected)
  if (name === "south") {
    assert.deepEqual(await read.json(), initial)
    assert.ok(await save.isDisabled())
    await mark()
    const [saved] = await Promise.all([page.waitForResponse(r => r.url() === endpoint), save.click()])
    assert.equal(saved.status(), 200)
    assert.equal((await saved.json()).recorded, 3)
    expected.push(["POST",actor], ["GET",actor])
  }
  await dialog.getByText("late", {exact: true}).waitFor()
  assert.deepEqual(attempts, expected)
  page.off("request", observe)
  console.log("PASS interrupted attendance", name, "actor guard, scoped read, focus and no automatic replay")
  await close()
  const totals = await report()
  assert.equal(totals.detail, false)
  assert.deepEqual(totals.dates, [])
  assert.ok(totals.rows.every(row => !("days" in row)))
  assert.equal(await dialog.getByLabel("Show absences only").count(), 0)
  await close()
  const csv = button("Download monthly CSV")
  const exportPath = "learner-leave/sheet/export"
  const exportUrl = origin+"/api/"+exportPath
  const payload = {school_id:sid,room,month:date,revision:rules.revision}
  const downloads = []
  const trackDownload = file => downloads.push(file)
  page.on("download",trackDownload)
  async function downloadSheet(view){
    const [reply,file] = await Promise.all([
      page.waitForResponse(exportUrl),page.waitForEvent("download"),csv.press("Enter")
    ])
    assert.equal(reply.status(),200)
    assert.equal(reply.headers()["cache-control"],"private, no-store")
    assert.equal(reply.headers()["x-tutor-user-id"],actor)
    assert.equal(reply.request().headers()["x-tutor-expected-actor"],actor)
    assert.deepEqual(reply.request().postDataJSON(),{...payload,revision:view.export_revision})
    assert.equal(reply.headers()["x-tutor-report-scope"],reportScope)
    // Chromium can strip the UTF-8 BOM from the text response exposed to
    // Playwright. Check the exact bytes delivered to the user instead.
    const bytes = await require("node:stream/consumers").buffer(await file.createReadStream())
    assert.deepEqual([...bytes.subarray(0,3)],[0xef,0xbb,0xbf])
    assert.equal(require("node:crypto").createHash("sha256").update(bytes).digest("hex"),view.export_checksum)
    assert.equal(file.suggestedFilename(),"attendance-2025-02.csv")
    const contents = bytes.toString("utf8")
    const lines = contents.replace(/^\uFEFF/,"").trimEnd().split("\r\n")
    const quote = items => items.map(item=>'"'+item+'"').join(",")
    assert.equal(lines.length,4)
    assert.equal(lines[0],quote(["Learner","Present","Late","Absent","Excused",...view.dates]))
    for(const [i,row] of view.rows.entries()){
      const start = quote([row.name,row.present,row.late,row.absent,row.excused])
      if(!view.detail)assert.equal(lines[i+1],start)
      else {
        assert.ok(lines[i+1].startsWith(start+","))
        const marks=lines[i+1].split(",").slice(5)
        assert.equal(marks.length,28)
        const status = {leave_excused:"Approved leave (excused)",absent:"Absent",late:"Late"}
        assert.equal(marks[2],quote([status[row.days[date]]]))
        assert.equal(marks[3],'"Unmarked"')
      }
    }
    assert.ok(!contents.includes("Private note")&&!contents.includes("Trip")&&!contents.includes(sid))
    await dialog.getByRole("status").filter({hasText:"Monthly attendance download started."}).waitFor()
  }
  assert.equal(rules.attendance_export,false)
  assert.equal(totals.export_revision,undefined)
  assert.equal(totals.export_checksum,undefined)
  await request(page,exportPath,403,sid,payload,"POST",actor)
  const exportRules = await request(page,"learner-leave/rules",200,sid,{...rules,attendance_export:true},"PUT")
  payload.revision = exportRules.revision
  await request(page,exportPath,422,sid,payload,"POST")
  await request(page,exportPath,403,sid,payload,"POST",room)
  if(other){
    await request(page,exportPath,403,sid,{...payload,school_id:other.sid},"POST",actor)
    await request(page,exportPath,404,sid,{...payload,room:new URL(origin+"/"+other.path).searchParams.get("room")},"POST",actor)
  }
  const summary=await report()
  assert.equal(summary.detail,false)
  assert.equal(summary.export_revision,exportRules.revision)
  await downloadSheet(summary)
  await close()
  // An older settings form omits the new policy. It cannot undo an opt-in.
  const {attendance_export,...legacyRules}=exportRules
  const enabled = await request(page, "learner-leave/rules", 200, sid,
    {...legacyRules, attendance_detail: true, learners: true, categories: ["Trip"]}, "PUT")
  assert.equal(enabled.attendance_export,true)
  await request(page,exportPath,409,sid,payload,"POST",actor)
  const original = await report()
  assert.ok(original.detail)
  await dialog.getByText("2 absent · 0 unmarked · 3 on register").waitFor()
  await close()
  if (other) {
    await request(page, other.path, 403, other.sid)
    await request(page, other.path, 404, sid)
    await request(page, "learner-leave/rules", 403, sid, {...enabled, school_id: other.sid}, "PUT")
  }

  // The manager checks the queue before a learner submits from a separate session.
  // Reopening it later must fetch the new request without reloading the page.
  async function openQueue() {
    const [response] = await Promise.all([
      page.waitForResponse(r => r.url() === origin + "/api/learner-leave/review"),
      button("Leave requests").click()
    ])
    assert.equal(response.status(), 200)
    assert.equal(response.headers()["cache-control"], "private, no-store")
    assert.equal(response.headers()["x-tutor-user-id"], actor)
    assert.equal(response.request().headers()["x-tutor-expected-actor"], actor)
    return response.json()
  }
  await request(page, "learner-leave/review", 403, sid, undefined, "GET", room)
  assert.deepEqual(await openQueue(), [])
  await dialog.getByText("No requests yet.").waitFor()
  await close()
  let learnerLoginAt
  const learner = await browser.newContext({ignoreHTTPSErrors: true, serviceWorkers: "block"})
  try {
    await learner.route("**/*", route => new URL(route.request().url()).origin === origin
      ? route.continue() : route.abort())
    const child = await learner.newPage()
    await child.goto(origin + "/ready")
    await request(child, "auth/school/login", 200, null,
      {email: "learner-" + name + "@example.org", password: process.env.BROWSER_PASSWORD}, "POST")
    learnerLoginAt = performance.now()
    const me = await request(child, "auth/me", 200)
    await request(child, path, 403, sid)
    await request(child,exportPath,403,sid,{...payload,revision:enabled.revision},"POST",me.id)
    await request(child, "operations/boarding", 403, sid)
    await request(child, "learner-leave/review", 403, sid)
    await require("./register-moves.cjs").family(child,origin,request,sid,me.id,actor,date,name)
    await request(child, "auth/logout", 200, null, {}, "POST")
  } finally {
    await learner.close()
  }

  async function decide(action, status) {
    const queue = await openQueue()
    assert.equal(queue.length, 1)
    assert.equal(queue[0].status, action === "Approve" ? "pending" : "approved")
    const row = dialog.locator("article").filter({hasText: "Blake " + name})
    await row.getByText("Private note").waitFor()
    const path = "learner-leave/" + action.toLowerCase()
    const body = {id:queue[0].id, school_id:sid}
    await request(page, path, 403, sid, body, "POST", room)
    const target = origin + "/api/" + path
    const drop = (name === "north") === (action === "Approve")
    let accepted
    if (drop) await page.route(target, async route => {
      const res = await fetchFixture(route,6500)
      accepted = [res.status(), (await res.json()).id]
      await route.abort("failed")
    }, {times:1})
    const seen = []
    const track = req => {
      if (req.url() === target || req.url() === origin + "/api/learner-leave/review" || req.url().includes("/auth/refresh")) {
        seen.push([req.method(), req.headers()["x-tutor-expected-actor"]])
      }
    }
    const reviewUrl = origin + "/api/learner-leave/review"
    // Lose both the successful write reply and the first status read. The
    // recovery button may only recheck access and fetch the queue.
    if (drop) await page.route(reviewUrl, route => {
      const req = route.request()
      assert.equal(req.method(), "GET")
      assert.equal(req.headers()["x-tutor-expected-actor"], actor)
      expectOutage(req)
      return route.fulfill({status:503, json:{detail:"Synthetic interruption"}})
    }, {times:1})
    page.on("request", track)
    page.once("dialog", prompt => prompt.accept())
    let [response] = await Promise.all([
      page.waitForResponse(reviewUrl),
      row.getByRole("button", {name: action, exact: true}).click()
    ])
    if (drop) {
      assert.equal(response.status(),503)
      const retry = button("Check leave decisions")
      await retry.waitFor()
      await page.waitForFunction(el=>document.activeElement===el,await retry.elementHandle(),{timeout:3500})
      const warning = dialog.getByRole("alert").filter({hasText:/Decision unconfirmed/})
      assert.equal(await retry.getAttribute("aria-describedby"),await warning.getAttribute("id"))
      assert.equal(await row.count(),0)
      assert.equal(await button(action).count(),0)
      const [fresh,verified] = await Promise.all([
        page.waitForResponse(reviewUrl),
        page.waitForResponse(origin+"/api/schools/workspace"),
        page.keyboard.press("Enter")
      ])
      assert.equal(verified.headers()["x-tutor-user-id"],actor)
      response = fresh
    }
    assert.equal(response.status(), 200)
    assert.equal(response.headers()["x-tutor-user-id"], actor)
    if (drop) assert.deepEqual(accepted, [200, body.id])
    await row.getByText(status, {exact: true}).waitFor()
    const feedback = dialog.getByText(drop ? /^Decision unconfirmed/ : /^Decision saved/)
    await feedback.waitFor()
    await page.waitForFunction(el => document.activeElement === el, await feedback.elementHandle(), {timeout:3500})
    page.off("request", track)
    assert.deepEqual(seen, drop ? [["POST",actor],["GET",actor],["GET",actor]] : [["POST",actor],["GET",actor]])
    if(drop) console.log("PASS lost leave decision and status reply",name,action,"focused keyboard recovery, verified actor, no replay")
    await request(page, path, 409, sid, body, "POST", actor)
    console.log("PASS leave decision", name, action, drop ? "lost reply" : "acknowledged", "actor, focus, single write, stale retry denied")
    await close()
  }
  await decide("Approve", "approved")
  const approved = await report()
  await downloadSheet(approved)
  const blake = approved.rows.find(row => row.name.startsWith("Blake "))
  assert.equal(blake.days[date], "leave_excused")
  assert.deepEqual([blake.absent, blake.excused], [0, 1])
  await dialog.getByText("1 absent · 0 unmarked · 3 on register").waitFor()
  const list = dialog.locator("ul li")
  assert.equal(await list.count(), 1)
  assert.match(await list.first().innerText(), /Avery/)
  await dialog.getByLabel("Show absences only").uncheck()
  await list.filter({hasText: "Blake"}).getByText("Approved leave · Excused").waitFor()
  const history = dialog.locator("details").filter({hasText: "Blake " + name})
  await history.locator("summary").click()
  await history.getByText("Present 0 · Late 0 · Absent 0 · Excused 1").waitFor()
  await history.locator("dl div").filter({hasText: date}).getByText("Approved leave · Excused").waitFor()
  await dialog.getByRole("combobox", {name: /^Register date/}).selectOption("2025-02-04")
  await dialog.getByText("0 absent · 3 unmarked · 3 on register").waitFor()
  assert.equal(await list.getByText("Unmarked", {exact: true}).count(), 3)
  await dialog.getByLabel("Show absences only").check()
  await dialog.getByRole("status").filter({hasText:"No absences recorded for this date."}).waitFor()
  assert.equal(await list.count(),0)
  await close()
  await decide("Cancel", "cancelled")
  assert.equal(approved.export_revision,original.export_revision)
  assert.notEqual(approved.export_checksum,original.export_checksum)
  // Replay a real previous report, either on opening the dialog or on
  // revalidation. The CSV comes from the actual post-cancellation records.
  const sheetUrl = origin+"/api/"+path
  const stale = () => page.route(sheetUrl,r=>r.fulfill({json:approved,headers:{
    "x-tutor-user-id":actor,"x-tutor-report-scope":reportScope,"cache-control":"private, no-store"
  }}),{times:1})
  if (name==="north") await stale()
  assert.deepEqual(await report(),name==="north"?approved:original)
  if (name==="south") await stale()
  const previousButton = await csv.elementHandle()
  const [candidate] = await Promise.all([page.waitForResponse(exportUrl),csv.click()])
  assert.equal(candidate.status(),200)
  await page.waitForFunction(el=>!el.isConnected,previousButton,{timeout:4000})
  await dialog.getByRole("status").filter({hasText:"Download stopped."}).waitFor()
  await dialog.getByText("2 absent · 0 unmarked · 3 on register").waitFor()
  assert.equal(downloads.length,2)
  console.log("PASS stale CSV withheld",name,"changed leave result with same export policy")
  await close()
  assert.deepEqual(await report(), original)
  // Withdraw permission after the API has generated the file, before the
  // browser can act on it. The original detailed page must be replaced too.
  const oldButton = await csv.elementHandle()
  await page.route(sheetUrl,async route=>{
    await request(page,"learner-leave/rules",200,sid,{...rules,revision:enabled.revision},"PUT")
    await route.continue()
  },{times:1})
  const [generated,checked] = await Promise.all([
    page.waitForResponse(exportUrl),page.waitForResponse(sheetUrl),csv.click()
  ])
  assert.equal(generated.status(),200)
  assert.deepEqual(await checked.json(),totals)
  // A session check temporarily hides role locators. Require a real unmount.
  await page.waitForFunction(el=>!el.isConnected,oldButton,{timeout:4000})
  const stopped=dialog.getByRole("status").filter({hasText:"Download stopped."})
  await stopped.waitFor()
  const region=dialog.getByRole("region",{name:"Attendance report for 2025-02"})
  assert.equal(await region.getAttribute("aria-describedby"),await stopped.getAttribute("id"))
  await page.waitForFunction(el=>document.activeElement===el,await region.elementHandle(),{timeout:4000})
  await dialog.getByText("Recorded days · 2025-02").waitFor()
  assert.equal(await dialog.getByLabel("Show absences only").count(),0)
  await close()
  assert.deepEqual(await report(), totals)
  assert.equal(await csv.count(),0)
  assert.equal(downloads.length,2)
  page.off("download",trackDownload)
  console.log("PASS monthly CSV",name,"totals, daily marks, leave, learner denial, stale policy, late file withheld")
  await close()
  const legacy = await page.evaluate(async ({path, sid}) => {
    const res = await fetch("/api/" + path.replace("/sheet?", "/report?"), {headers: {"X-School-ID": sid}})
    return {cache: res.headers.get("cache-control"), rows: await res.json()}
  }, {path, sid})
  assert.equal(legacy.cache, "private, no-store")
  assert.deepEqual(legacy.rows, totals.rows)
  console.log("PASS leave queue", width, name, "fresh submission, manager access and private totals")
  console.log("PASS authenticated attendance", width, name, "opt-in, absences, leave, unmarked, cancellation and opt-out")
  if (other) console.log("PASS attendance school isolation, foreign class and settings denial")
  const changes = await correctionChecks(page, name, sid, actor, room, initial, date, other)
  assert.deepEqual(await report(), totals)
  await close()
  return {path, sid, learnerLoginAt, ...changes}
}

async function correctionChecks(page, name, sid, actor, room, initial, date, other) {
  const student = initial.find(r => r.name === "Avery " + name).id
  const roster = "workspace/register/" + room
  const daily = roster + "?day=" + date
  const correct = roster + "/correct"
  const lessonDay = "2025-02-11"
  const lessons = "lesson-register?room=" + room + "&day=" + lessonDay
  const uri = path => origin + "/api/" + path
  const read = path => request(page, path, 200, sid, undefined, "GET", actor)
  const rules = await read("learner-leave/rules")
  assert.equal(rules.lessons, false)
  assert.equal(await read(lessons), null)
  const correction = {school_id:sid, student, day:date, previous:"absent", status:"present"}
  await request(page, correct, 409, sid, correction, "POST", actor)
  const through = new Date(Date.now() + 86400000).toISOString().slice(0,10)
  const enabled = await request(page, "learner-leave/rules", 200, sid, {
    ...rules, lessons:true, locked_through:date,
    exceptions:[{room,day:date,scope:"daily",through,reason:"Synthetic correction",teachers:false}]
  }, "PUT")
  await request(page, correct, 403, sid, correction, "POST", room)
  const [item] = await read(lessons)
  assert.equal(item.rows.length, 3)
  assert.ok(item.rows.every(r => r.status === null && r.revision === 0))
  const roll = {school_id:sid,room,day:lessonDay,assignment:item.assignment,period:item.period,
    original:item.original,marks:{[student]:{status:"late",revision:0}}}
  await request(page, lessons, 403, sid, undefined, "GET", room)
  await request(page, "lesson-register", 403, sid, roll, "POST", room)
  if (other) {
    await request(page, other.lessons, 403, other.sid, undefined, "GET", actor)
    assert.deepEqual(await read(other.lessons), [])
    await request(page, "lesson-register", 403, sid, other.roll, "POST", actor)
    await request(page, other.correct, 403, sid, other.correction, "POST", actor)
  }

  const dialog = page.getByRole("dialog")
  const button = label => page.getByRole("button", {name:label, exact:true})
  const correctionSelect = dialog.getByRole("combobox", {name:"Daily correction for Avery " + name})
  const submit = button("Correct attendance for Avery " + name)
  async function openDaily() {
    await page.goto(origin + "/dashboard/students/attendance")
    await page.getByLabel("Register date").fill(date)
    await page.getByText("3 learners · 25 seats").waitFor()
    await button("Attendance").click()
    await correctionSelect.selectOption("present")
  }
  await openDaily()
  if (name === "north") {
    const writes = []
    const watch = req => {if (req.url() === uri(correct)) writes.push(req.method())}
    page.on("request",watch)
    northFixture("--restrict-north")
    try {
      const [workspace] = await Promise.all([
        page.waitForEvent("framenavigated", frame => frame === page.mainFrame())
          .then(() => page.waitForResponse(r => r.url() === uri("schools/workspace") && r.ok())),
        submit.click()
      ])
      assert.equal((await workspace.json()).role,"registrar")
      assert.deepEqual(writes, [])
    } finally {
      page.off("request",watch)
      northFixture("--restore-north")
    }
    assert.equal((await read(daily)).find(r=>r.id===student).status,"absent")
    await openDaily()
    console.log("PASS pending correction discarded after role change, no POST")
  }

  async function focused(control) {
    await control.waitFor()
    await page.waitForFunction(el => document.activeElement === el, await control.elementHandle(), {timeout:3500})
  }
  async function lostReply(target, listing, trigger, retry, feedback, expectedBody, expectedResult) {
    const seen = []
    const track = req => {
      if ([uri(target),uri(listing),uri("auth/refresh")].includes(req.url())) {
        seen.push([req.method(), req.headers()["x-school-id"], req.headers()["x-tutor-expected-actor"]])
      }
    }
    let accepted
    await page.route(uri(target), async route => {
      const res = await fetchFixture(route,6500)
      accepted = [route.request().postDataJSON(), res.status(), await res.json()]
      await route.abort("failed")
    }, {times:1})
    const disconnect = (target === correct) === (name === "north")
    if (disconnect) await page.route(uri(listing), route => route.abort("internetdisconnected"), {times:1})
    page.on("request", track)
    const response = page.waitForResponse(r => r.url() === uri(listing) && r.ok())
    await trigger.click()
    if (disconnect) {
      await focused(button(retry))
      assert.equal(await trigger.count(), 0)
      await page.keyboard.press("Enter")
    }
    const result = await response
    assert.equal(result.headers()["cache-control"], "private, no-store")
    assert.equal(result.headers()["x-tutor-user-id"], actor)
    await focused(dialog.getByText(feedback))
    page.off("request", track)
    assert.deepEqual(accepted, [expectedBody, 200, expectedResult])
    const methods = disconnect ? ["POST","GET","GET"] : ["POST","GET"]
    assert.deepEqual(seen, methods.map(method => [method,sid,actor]))
    await request(page, target, 409, sid, expectedBody, "POST", actor)
  }
  await lostReply(correct,daily,submit,"Check register",/^Register reloaded. Review the current marks/,
    correction,{status:"present"})
  assert.equal(await correctionSelect.inputValue(),"present")
  assert.ok(await submit.isDisabled())
  await correctionSelect.selectOption("absent")
  const [restored] = await Promise.all([
    page.waitForResponse(r => r.url() === uri(daily) && r.ok()), submit.click()
  ])
  assert.equal((await restored.json()).find(r=>r.id===student).status,"absent")
  await correctionSelect.waitFor()
  assert.equal(await correctionSelect.inputValue(),"absent")
  await page.keyboard.press("Escape")
  await dialog.waitFor({state:"hidden"})
  console.log("PASS daily correction recovery", name, "single write, focused reload, stale replay denied, original mark restored")

  await page.getByLabel("Register date").fill(lessonDay)
  await button("Lesson attendance").click()
  const mark = dialog.getByLabel("Lesson mark for Avery " + name)
  await mark.selectOption("late")
  const save = button("Save lesson marks")
  await lostReply("lesson-register",lessons,save,"Check lesson register",/^Register reloaded. Review the current lesson marks/,
    roll,{recorded:1})
  assert.equal(await mark.inputValue(),"late")
  assert.ok(await save.isDisabled())
  const [after] = await read(lessons)
  assert.deepEqual(after.rows.filter(row=>row.status).map(row=>[row.id,row.status,row.revision]),[[student,"late",1]])
  await page.keyboard.press("Escape")
  await dialog.waitFor({state:"hidden"})
  await request(page, "learner-leave/rules", 200, sid, {...rules,revision:enabled.revision}, "PUT")
  assert.equal(await read(lessons), null)
  await request(page, "lesson-register", 409, sid, roll, "POST", actor)
  await request(page, correct, 409, sid, correction, "POST", actor)
  await page.getByLabel("Register date").fill(date)
  await page.getByText("3 learners · 25 seats").waitFor()
  console.log("PASS lesson recovery", name, "single write, focused reload, revision checked, opt-out honored")
  return {correct,correction,lessons,roll}
}

async function fillApplication(page, grade, first, last, email, answer) {
  const button = label => page.getByRole("button", {name: label, exact: true})
  const input = key => page.locator('[name="' + key + '"]')
  await input("applicant_first_name").fill(first)
  await input("applicant_last_name").fill(last)
  await input("date_of_birth").fill("2020-01-02")
  await input("gender").selectOption("female")
  await input("nationality").fill("Mosotho")
  await input("desired_grade_id").selectOption(grade.id)
  await button("Continue").click()
  await input("guardian_name").fill("Example Guardian")
  await input("guardian_email").fill(email)
  await input("guardian_phone").fill("50000000")
  await button("Continue").click()
  assert.equal(await input("extra0").evaluate(el => el.validity.valueMissing), true)
  await input("extra0").selectOption(answer)
  await button("Continue").click()
  await button("Review application").waitFor()
  const file = name => ({name, mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 " + name)})
  await input("documents").first().setInputFiles(file("record.pdf"))
  await input("documents").last().setInputFiles(file("letter.pdf"))
  await button("Review application").click()
  await input("consent").check()
}

async function onlineApplication(page, name, width, {sid, grade, register}, other) {
  const endpoint = "admissions/public/" + sid
  const email = "applicant-" + name + "@example.org"
  const url = origin + "/apply?school=" + sid + "&register=" + register
  async function submit(answer, status) {
    await page.goto(url)
    await fillApplication(page, grade, "Online", "Learner", email, answer)
    const [response] = await Promise.all([
      page.waitForResponse(r => r.url() === origin + "/api/" + endpoint && r.request().method() === "POST"),
      page.getByRole("button", {name: "Submit application", exact: true}).click()
    ])
    assert.equal(response.status(), status)
    assert.equal(response.request().headers()["x-school-id"], undefined)
    return response.json()
  }
  const blocked = await submit("Missing", 422)
  assert.match(blocked.detail, /does not meet the admission requirement for Prerequisite/)
  const receipt = await submit("Pending", 201)
  await page.getByRole("heading", {name: "Application received"}).waitFor()
  assert.equal(receipt.status, "submitted")
  const key = {reference: receipt.reference, email}
  const tracked = await request(page, endpoint + "/track", 200, null, key, "POST")
  assert.equal(tracked.status, "submitted")
  assert.equal(tracked.school, "Fixture " + name)
  assert.equal(tracked.letter_available, false)
  await request(page, endpoint + "/track", 404, null, {...key, email: "unrelated@example.org"}, "POST")
  if (other) await request(page, "admissions/public/" + other.sid + "/track", 404, null, key, "POST")
  await request(page, "admissions/file/" + key.reference, 401, sid)
  console.log("PASS online admissions", width, name, "blocked answer, two documents, consent and scoped tracking after session end")
}

// A failed session check must never resume the interrupted approval. The
// user must get back to the same draft and deliberately submit again.
async function offlineApproval(page, approve, eligibility, calls, width) {
  const cover = page.getByRole("dialog", {name: "School session"})
  const retry = cover.getByRole("button", {name: "Try again"})
  const control = await approve.elementHandle()
  const offline = width === 390 ? "/api/auth/me" : "/api/schools/workspace"
  await page.route(origin + offline, route => route.abort("internetdisconnected"), {times: 1})
  if (width === 390) await approve.click()
  else await approve.press("Enter")
  await retry.waitFor({timeout: 4000})
  for (const key of ["Tab", "Shift+Tab", "Escape"]) {
    await page.keyboard.press(key)
    assert.ok(await retry.evaluate(el => el === document.activeElement &&
      !el.closest('[aria-hidden="true"],[inert]') && el.closest("dialog").open))
    assert.ok(await control.evaluate(el => el.isConnected && getComputedStyle(el).visibility === "hidden"))
    assert.deepEqual(calls, [])
  }
  const [session] = await Promise.all([
    page.waitForResponse(origin + "/api/schools/workspace", {timeout: 5000}),
    page.keyboard.press("Enter")
  ])
  assert.equal(session.status(), 200)
  await cover.waitFor({state: "hidden"})
  await page.waitForFunction(el => el === document.activeElement && !el.matches(":disabled"),
    control, {timeout: 3000})
  await control.dispose()
  assert.ok(await eligibility.isChecked())
  assert.deepEqual(calls, [])
  console.log("PASS offline approval", width, "keyboard containment, eligibility and focus restored, no write replay")
}

// Keep the real identity request pending during a second pointer click.
// Resolve the button before the session dialog hides the whole workspace.
async function repeatApproval(page, approve, calls) {
  const identity = origin + "/api/auth/me"
  let resume
  const gate = new Promise(resolve => { resume = resolve })
  let reads = 0
  const hold = async route => {
    reads++
    await gate
    await route.fallback()
  }
  await approve.scrollIntoViewIfNeeded()
  const control = await approve.elementHandle()
  const box = await control.boundingBox()
  assert.ok(box)
  await page.route(identity, hold)
  try {
    await Promise.all([
      page.waitForRequest(identity, {timeout: 4500}),
      approve.click({timeout: 4000})
    ])
    await page.waitForFunction(el => el.isConnected && el.matches(":disabled") &&
      document.querySelector('dialog[aria-label="School session"][open]'), control, {timeout: 2000})
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2)
    assert.ok(await control.evaluate(el => el.isConnected && el.matches(":disabled")))
    assert.equal(reads, 1, "Unexpected number of pending identity requests")
    assert.deepEqual(calls, [], "Decision sent before identity confirmation")
  } finally {
    resume()
    await page.unroute(identity, hold)
    await control.dispose()
  }
}

async function admissions(page, name, width, sid, other) {
  const path = "admissions/"
  const read = part => request(page, path + part, 200, sid)
  const write = (part, body, status = 200) => request(page, path + part, status, sid, body, "PUT")
  const intake = await read("intake")
  const grade = intake.grades.find(g => g.name === "Grade " + name)
  const year = intake.years.find(y => y.name === "Admissions fixture")
  const config = {
    school_id: sid, revision: 0, academic_year_id: year.id, grade_ids: [grade.id],
    name: "First intake", enabled: true, checklist: ["Record", "Transfer letter"],
    questions: [{label: "Prerequisite", kind: "choice", required: true,
      choices: ["Complete", "Pending", "Missing"], eligibility: {Pending: "review", Missing: "block"}}]
  }
  await write("registers", config)
  const options = await read("public/" + sid)
  assert.equal(options.registers.length, 1)
  assert.ok(!("eligibility" in options.registers[0].questions[0]))
  if (other) {
    await request(page, path + other.files, 403, other.sid)
    await request(page, path + other.files, 404, sid)
    await request(page, path + other.placement, 404, sid)
    await request(page, path + other.placement + "/renew", 404, sid, {}, "POST")
    await write(other.decision, {status: "accepted", eligibility_reviewed: true}, 404)
  }
  const button = label => page.getByRole("button", {name: label, exact: true})
  const dialog = page.getByRole("dialog")
  const onResponse = (part, method) => page.waitForResponse(response =>
    response.url() === origin + "/api/" + path + part && response.request().method() === method)
  const [apps] = await Promise.all([onResponse("applications", "GET"), page.goto(origin + "/dashboard/admissions")])
  assert.equal(apps.headers()["cache-control"], "private, no-store")
  assert.deepEqual(await apps.json(), [])
  await button("New application").click()
  await fillApplication(page, grade, "Synthetic", "Applicant", "guardian-" + name + "@example.org", "Pending")
  const [created] = await Promise.all([onResponse("assisted/" + sid, "POST"), button("Submit application").click()])
  assert.equal(created.status(), 201)
  const operator = apps.headers()["x-tutor-user-id"]
  assert.ok(operator)
  assert.equal(created.request().headers()["x-tutor-expected-actor"],operator)
  assert.equal(created.headers()["x-tutor-user-id"],operator)
  assert.equal(created.headers()["cache-control"],"private, no-store")
  const aid = (await created.json()).reference
  const files = "file/" + aid
  const decision = "applications/" + aid + "/decision"
  const accept = {status: "accepted", eligibility_reviewed: true}
  await dialog.getByText("Flagged for review").waitFor()
  assert.ok(await button("Approve").isDisabled())
  const original = await read(files)
  assert.equal(original.length, 2)
  await write(decision, accept, 409)
  for (const item of original) await write(files + "/" + item.id, {status: "verified"})
  await write(decision, {status: "accepted"}, 409)

  await page.reload()
  const [evidence] = await Promise.all([
    onResponse(files, "GET"), page.getByRole("button", {name: /Synthetic Applicant/}).click()
  ])
  assert.equal(evidence.headers()["cache-control"], "private, no-store")
  const eligibility = dialog.getByRole("checkbox", {name: /I reviewed the flagged answers/})
  await eligibility.check()
  await dialog.getByRole("checkbox", {name: /I verified the learner/}).waitFor()

  // A second review replaces and verifies the letter while the original tab stays open.
  const old = files + "/" + original[1].id
  await write(old, {status: "rejected", reason: "Illegible"})
  const reviewer = (await request(page, "auth/me", 200)).id
  const wrongReviewer = await page.evaluate(async ({url, sid, wrong}) => {
    const headers = {"X-School-ID":sid,"X-Tutor-Expected-Reviewer":wrong}
    const form = new FormData()
    form.append("document", new File(["%PDF-1.4 synthetic"], "wrong.pdf", {type:"application/pdf"}))
    const list = await fetch(url.slice(0,url.lastIndexOf("/")), {headers})
    const download = await fetch(url, {headers})
    const review = await fetch(url, {method:"PUT",headers:{...headers,"Content-Type":"application/json"},
      body:JSON.stringify({status:"verified",expected_status:"rejected"})})
    const upload = await fetch(url, {method:"POST",headers,body:form})
    return [list.status, download.status, review.status, upload.status]
  }, {url:"/api/" + path + old, sid, wrong:grade.id})
  assert.deepEqual(wrongReviewer, [403,403,403,403])
  await write(old, {status:"verified", expected_status:"pending"}, 409)
  assert.equal((await read(files))[1].status,"rejected")
  const replacementTab = await page.context().newPage()
  replacementTab.setDefaultTimeout(12000)
  let replaced
  const errors = [], mutations = []
  replacementTab.on("pageerror", e => errors.push(e.message))
  const uploadUrl = origin + "/api/" + path + old
  const listingUrl = origin + "/api/" + path + files
  const actionButton = label => replacementTab.getByRole("button",{name:label,exact:true})
  try {
    await replacementTab.goto(origin + "/dashboard/admissions")
    await replacementTab.getByRole("button",{name:/Synthetic Applicant/}).click()
    await actionButton("Documents").click()
    const input = replacementTab.getByLabel("Upload replacement")
    await input.waitFor()
    replacementTab.on("request", r => {
      if (r.method() !== "GET" && r.url().startsWith(listingUrl)) {
        mutations.push([r.method(),r.url(),r.headers()["x-tutor-expected-reviewer"]])
      }
    })
    await replacementTab.route(uploadUrl, async route => {
      const response = await fetchFixture(route,7000)
      replaced = {status:response.status(),body:await response.json()}
      await route.abort("failed")
    }, {times:1})
    await input.setInputFiles({name:"new.pdf", mimeType:"application/pdf", buffer:Buffer.from("%PDF-1.4 new letter")})
    await replacementTab.getByRole("alert").filter({hasText:/Document change unconfirmed/}).waitFor()
    const reload = actionButton("Reload documents")
    await replacementTab.waitForFunction(el => document.activeElement === el, await reload.elementHandle(), {timeout:3500})
    assert.equal(await input.count(), 0)
    const [loaded] = await Promise.all([
      replacementTab.waitForResponse(r => r.url() === listingUrl && r.ok()),
      replacementTab.keyboard.press("Enter")
    ])
    assert.equal(loaded.request().headers()["x-tutor-expected-reviewer"], reviewer)
    assert.equal((await loaded.json())[1].id, replaced.body.id)
    await replacementTab.getByText("Transfer letter · pending",{exact:true}).waitFor()
    assert.equal(await input.count(), 0)
    const [reply,download] = await Promise.all([
      replacementTab.waitForResponse(r => r.url() === listingUrl+"/"+replaced.body.id),
      replacementTab.waitForEvent("download"),
      actionButton("Download").last().click()
    ])
    assert.equal(reply.status(),200)
    assert.equal(reply.headers()["cache-control"],"private, no-store")
    assert.equal(reply.headers()["x-tutor-user-id"],reviewer)
    assert.equal(reply.request().headers()["x-tutor-expected-actor"],reviewer)
    assert.equal(reply.request().headers()["x-tutor-expected-reviewer"],reviewer)
    assert.equal(download.suggestedFilename(),"document-"+replaced.body.id+".pdf")
    assert.equal(await require("node:stream/consumers").text(await download.createReadStream()),"%PDF-1.4 new letter")
    console.log("PASS admission download",name,"reviewer, no-store and exact replacement bytes")
    assert.deepEqual(mutations, [["POST",uploadUrl,reviewer]])
    assert.deepEqual(errors, [])
    console.log("PASS interrupted document replacement", name, "four changed-account denials, stale review blocked, one upload and keyboard read")
  } finally {
    await replacementTab.close()
    await page.bringToFront()
  }
  assert.equal(replaced.status, 200)
  assert.notEqual(replaced.body.id, original[1].id)
  assert.equal(replaced.body.status, "pending")
  await write(old, {status: "verified"}, 404)
  await write(decision, accept, 409)
  await write(files + "/" + replaced.body.id, {status: "verified"})
  const [stale] = await Promise.all([onResponse(decision, "PUT"), button("Approve").click()])
  assert.equal(stale.status(), 409)
  assert.deepEqual(stale.request().postDataJSON().reviewed_document_ids, original.map(d => d.id))
  const warning = dialog.getByRole("alert").filter({hasText: /Supporting documents changed/})
  await warning.waitFor()
  const retry = button("Reload documents")
  await page.waitForFunction(node => document.activeElement === node, await retry.elementHandle(), {timeout: 3000})
  assert.ok(await retry.evaluate(node =>
    document.getElementById(node.getAttribute("aria-describedby"))?.textContent.includes("Supporting documents changed")))
  assert.ok(await button("Approve").isDisabled())
  assert.equal(await eligibility.isChecked(), false)
  if (name === "north") {
    const source = origin + "/api/" + path + files
    await page.route(source, route => route.abort("internetdisconnected"), {times: 1})
    await Promise.all([
      page.waitForEvent("requestfailed", req => req.url() === source && req.method() === "GET"),
      page.keyboard.press("Enter")
    ])
    await warning.waitFor({state: "hidden"})
    await page.waitForFunction(node => document.activeElement === node, await retry.elementHandle(), {timeout: 3000})
    assert.ok(await button("Approve").isDisabled())
    assert.equal(await eligibility.isChecked(), false)
    console.log("PASS interrupted document reload", width, "retry focused and approval still blocked")
  }
  const [fresh] = await Promise.all([onResponse(files, "GET"), page.keyboard.press("Enter")])
  const reloaded = dialog.getByRole("status").filter({hasText: "Documents reloaded."})
  await reloaded.waitFor()
  await page.waitForFunction(node => document.activeElement === node, await reloaded.elementHandle(), {timeout: 3000})
  assert.equal(await warning.count(), 0)
  assert.ok(await button("Approve").isDisabled())
  assert.equal(await eligibility.isChecked(), false)
  console.log("PASS keyboard reload", width, "stale alert described, Enter reloaded, acknowledgement reset")
  const current = await fresh.json()
  assert.equal(current[1].id, replaced.body.id)
  await button("Documents").click()
  await dialog.getByText("Transfer letter · verified", {exact: true}).waitFor()
  await button("Decision").click()
  assert.ok(await button("Approve").isDisabled())
  await eligibility.check()
  const previous = await read("applications/" + aid)
  const expected = {...accept, expected_reviewer:reviewer, expected_status:previous.status,
    reviewed_document_ids:current.map(d => d.id), verified_guardian:false}
  await write(decision, {...expected, expected_reviewer:grade.id}, 403)
  await write(decision, {...expected, expected_status:"withdrawn"}, 412)
  assert.equal((await read("applications/" + aid)).status, previous.status)
  const decisionUrl = origin + "/api/" + path + decision
  const recordUrl = origin + "/api/" + path + "applications/" + aid
  const calls = []
  const track = req => {
    if (req.url() === decisionUrl || req.url() === recordUrl || req.url().includes("/auth/refresh")) {
      calls.push([req.method(), req.url()])
      if (req.url() === decisionUrl) assert.deepEqual(req.postDataJSON(), expected)
    }
  }
  page.on("request", track)
  await offlineApproval(page, button("Approve"), eligibility, calls, width)
  if (name === "north") {
    let committed
    await page.route(decisionUrl, async route => {
      const res = await fetchFixture(route,6000)
      committed = [res.status(), (await res.json()).status]
      await route.abort("failed")
    }, {times: 1})
    await page.route(recordUrl, route => route.abort("internetdisconnected"), {times: 1})
    await repeatApproval(page, button("Approve"), calls)
    const reloadApp = button("Reload application")
    await reloadApp.waitFor()
    assert.deepEqual(committed, [200, "accepted"])
    assert.equal(await button("Approve").count(), 0)
    await page.waitForFunction(el => el === document.activeElement, await reloadApp.elementHandle(), {timeout: 3500})
    const [recovery] = await Promise.all([onResponse("applications/" + aid, "GET"), page.keyboard.press("Enter")])
    assert.equal(recovery.status(), 200)
    assert.equal(recovery.headers()["cache-control"], "private, no-store")
    assert.equal(recovery.headers()["x-tutor-user-id"], reviewer)
    await dialog.getByText(/The register shows this application as accepted/).waitFor()
    assert.deepEqual(calls, [["PUT",decisionUrl],["GET",recordUrl],["GET",recordUrl]])
    console.log("PASS repeated approval during identity check, lost admission decision reply", "failed first read, keyboard retry and no duplicate PUT")
  } else {
    const [accepted] = await Promise.all([onResponse(decision, "PUT"), button("Approve").click()])
    assert.equal(accepted.status(), 200)
    assert.equal((await accepted.json()).status, "accepted")
    assert.deepEqual(calls, [["PUT",decisionUrl]])
  }
  const outcome = dialog.getByRole("status",{name:name==="north" ?
    /The register shows this application as accepted/ : "Application accepted."})
  await page.waitForFunction(el=>el===document.activeElement,await outcome.elementHandle(),{timeout:3500})
  await button("Placement and guardian").waitFor()
  page.off("request", track)
  await write(decision, expected, 412)
  assert.equal((await read("applications/" + aid)).status, "accepted")
  console.log("PASS guarded admission decision", name, "wrong reviewer, stale status and repeated approval rejected")
  console.log("PASS authenticated admissions", width, name, "two uploads, eligibility, stale approval denial and recovery")
  if (other) console.log("PASS admissions cross-school denial")
  const placement = "placement/" + aid
  const endpoint = path + placement
  const placementUrl = origin + "/api/" + endpoint
  await button("Placement and guardian").click()
  const [room] = (await read(placement)).rooms
  assert.equal(room.free, 25)
  const body = {school_id:sid, verified_guardian:true, class_id:room.id}
  const enrol = button("Enrol & link guardian")
  assert.ok(await enrol.isDisabled())
  await dialog.getByLabel("Class allocation").selectOption(room.id)
  await dialog.getByRole("checkbox", {name:/I verified this learner/}).check()
  await request(page, endpoint, 403, sid, undefined, "GET", grade.id)
  await request(page, endpoint, 403, sid, body, "POST", grade.id)
  if (name === "north") {
    // Keep the original browser and selected class while the second admin changes access.
    northFixture("--restrict-north")
    try {
      await request(page, endpoint, 403, sid, body, "POST", reviewer)
      assert.equal((await read(placement)).rooms[0].free, 25)
      assert.equal((await read("applications/" + aid)).status, "accepted")
    } finally {
      northFixture("--restore-north")
    }
    console.log("PASS placement permission change", "stale administrator denied, no seat consumed")
  }

  const attempts = []
  const watchPlacement = req => {
    if (req.url() === placementUrl && req.method() === "POST") {
      attempts.push([req.headers()["x-tutor-expected-reviewer"], req.postDataJSON()])
    } else if (req.url() === recordUrl || req.url().includes("/auth/refresh") || req.url() === placementUrl + "/renew") {
      attempts.push([req.method(), req.url()])
    }
  }
  page.on("request", watchPlacement)
  const privateLink = dialog.getByLabel(/Private guardian setup link/)
  if (name === "north") {
    let saved
    await page.route(placementUrl, async route => {
      const response = await fetchFixture(route,7000)
      const result = await response.json()
      saved = [response.status(), result.status, result.scheduled, Boolean(result.setup)]
      await route.abort("failed")
    }, {times:1})
    await page.route(recordUrl, route => route.abort("internetdisconnected"), {times:1})
    await enrol.click()
    await dialog.getByText(/Placement unconfirmed/).waitFor()
    assert.deepEqual(saved, [200, "enrolled", true, true])
    assert.equal(await enrol.count(), 0)
    const retry = button("Reload application")
    await page.waitForFunction(el => el === document.activeElement, await retry.elementHandle(), {timeout:3500})
    await page.keyboard.press("Enter")
    await dialog.getByText(/The register shows this learner as enrolled/).waitFor()
    assert.deepEqual(attempts, [[reviewer, body], ["GET", recordUrl], ["GET", recordUrl]])
    assert.equal(await privateLink.count(), 0)
    console.log("PASS lost placement reply", "failed first read, focused keyboard retry, no write replay or link disclosure")
  } else {
    const [placed] = await Promise.all([onResponse(placement, "POST"), enrol.click()])
    assert.equal(placed.status(), 200)
    assert.equal(placed.headers()["cache-control"], "no-store")
    await privateLink.waitFor()
    assert.ok((await privateLink.inputValue()).includes("#invite="))
    assert.deepEqual(attempts, [[reviewer, body]])
  }
  await button("Placement and guardian").click()
  const receipt = await read(placement)
  assert.ok(receipt.number && receipt.scheduled && receipt.room === "A" && receipt.start === year.start)
  assert.ok(receipt.invite_expires && !("setup" in receipt) && !("invite_digest" in receipt))
  await dialog.getByText(receipt.number + " · A · Starts " + receipt.start, {exact:true}).waitFor()
  assert.equal(await enrol.count(), 0)
  page.off("request", watchPlacement)
  await request(page, endpoint, 409, sid, body, "POST", reviewer)
  await request(page, endpoint + "/renew", 403, sid, {}, "POST", grade.id)
  assert.deepEqual(await read(placement), receipt)
  if (name === "north") {
    await checkGuardianRenewal(page, placementUrl, reviewer, receipt.invite_expires)
  }
  console.log("PASS scheduled placement", name, "one seat, confirmed start, duplicate and wrong reviewer rejected")
  return {sid, files, decision, grade, placement, register: options.registers[0].id}
}

// Two views of the same pending invitation. A stale view must not rotate the
// current link, including when the first view never received its response.
async function checkGuardianRenewal(page, url, reviewer, originalExpiry) {
  const renew = url + "/renew"
  const control = tab => tab.getByRole("button", {name:"Renew pending guardian link", exact:true})
  const reloaded = tab => tab.waitForResponse(r => r.url() === url && r.request().method() === "GET" && r.ok())
  const privateLink = tab => tab.getByLabel(/Private guardian setup link/)
  const second = await page.context().newPage()
  second.setDefaultTimeout(12000)
  const attempts = [], errors = []
  const track = r => {
    if (r.url() === renew) attempts.push([r.headers()["x-tutor-expected-reviewer"], r.headers()["x-tutor-invite-expires"]])
  }
  page.on("request", track)
  second.on("request", track)
  second.on("pageerror", e => errors.push(e.message))
  try {
    await second.goto(origin + "/dashboard/admissions")
    await second.getByRole("button", {name:/Synthetic Applicant/}).click()
    await second.getByRole("button", {name:"Placement and guardian", exact:true}).click()
    await control(second).waitFor()
    await page.bringToFront()
    let committed
    await page.route(renew, async route => {
      const result = await fetchFixture(route,7000)
      committed = [result.status(), result.headers()["cache-control"]]
      await route.abort("failed")
    }, {times:1})
    const [refresh] = await Promise.all([reloaded(page), control(page).click()])
    assert.deepEqual(committed, [200, "no-store"])
    const latest = (await refresh.json()).invite_expires
    assert.ok(latest && latest !== originalExpiry)
    const warning = page.getByText(/Link renewal unconfirmed/)
    await warning.waitFor()
    await page.getByRole("status", {name:/Link renewal unconfirmed/}).waitFor()
    await page.waitForFunction(el => document.activeElement === el, await warning.elementHandle(), {timeout:3500})
    assert.equal(await privateLink(page).count(), 0)
    assert.deepEqual(attempts, [[reviewer, originalExpiry]])

    await second.bringToFront()
    const [denied, current] = await Promise.all([
      second.waitForResponse(r => r.url() === renew), reloaded(second), control(second).click()
    ])
    assert.equal(denied.status(), 412)
    assert.equal((await current.json()).invite_expires, latest)
    const changed = second.getByRole("status", {name:/The invitation changed/})
    await changed.waitFor()
    await second.waitForFunction(el => document.activeElement === el, await changed.elementHandle(), {timeout:3500})
    assert.equal(await privateLink(second).count(), 0)
    assert.deepEqual(attempts, [[reviewer, originalExpiry], [reviewer, originalExpiry]])

    // Only an explicit action on the refreshed version can issue another link.
    await page.bringToFront()
    await control(page).focus()
    const [issued] = await Promise.all([page.waitForResponse(r => r.url() === renew), page.keyboard.press("Enter")])
    assert.equal(issued.status(), 200)
    await privateLink(page).waitFor()
    assert.ok((await privateLink(page).inputValue()).includes("#invite="))
    assert.equal(await control(page).count(), 0)
    assert.deepEqual(attempts, [[reviewer, originalExpiry], [reviewer, originalExpiry], [reviewer, latest]])
    assert.deepEqual(errors, [])
    console.log("PASS guardian renewal", "lost response, stale tab rejected, explicit keyboard reissue, no replay")
  } finally {
    page.off("request", track)
    await second.close()
    await page.bringToFront()
  }
}

async function boarding(page, name, width, sid, other) {
  const path = "operations/boarding"
  const read = () => request(page, path, 200, sid)
  const button = label => page.getByRole("button", {name: label, exact: true})
  const initial = await read()
  assert.equal(initial.policy.enabled, false)
  assert.deepEqual(await request(page, path + "/access", 200, sid), {
    school_id: sid, enabled: false, can_bill: false, assigned_rooms: null
  })
  if (other) await request(page, path + "/access", 403, other.sid)
  assert.equal(initial.rooms, undefined)
  const room = {school_id: sid, campus: "Hill", hostel: "West", room: "Suite", beds: ["A", "B", "C"], holds: ["C"]}
  const saveRoom = (data, status = 200) => request(page, path + "/rooms", status, sid, data, "PUT")
  await saveRoom(room, 403)
  if (other) await request(page, path, 403, other.sid)
  await page.goto(origin + "/dashboard/operations")
  await button("Hostels and rent").click()
  await page.getByText("Boarding is disabled for this school.").waitFor()
  await page.getByLabel("Enable boarding for this school").check()
  await page.getByLabel(/Default term rent/).fill("225")
  assert.equal(await page.getByLabel("Rent billing").inputValue(), "estimate")
  async function submit(label, endpoint, method = "POST") {
    const [res] = await Promise.all([
      page.waitForResponse(r => r.url() === origin + "/api/" + path + endpoint && r.request().method() === method),
      button(label).click()
    ])
    assert.equal(res.request().headers()["x-school-id"], sid)
    assert.equal(res.status(), 200, label)
    return res.json()
  }
  const actor = (await request(page, "auth/me", 200)).id
  const [policy, checked, settings] = await Promise.all([
    submit("Save settings", "/policy", "PUT"),
    page.waitForResponse(r => r.url() === origin + "/api/" + path + "/access"),
    page.waitForRequest(r => r.url() === origin + "/api/" + path + "/policy" && r.method() === "PUT")
  ])
  assert.equal(checked.headers()["x-tutor-user-id"], actor)
  assert.equal(settings.postDataJSON().expected_actor, actor)
  assert.equal(Object.hasOwn(policy, "expected_actor"), false)
  assert.equal(policy.billing, "estimate")
  assert.equal(policy.enabled, true)
  await page.getByText("No rooms available to this account.").waitFor()
  const suite = await saveRoom(room)
  // Simulate a lost reply to an administrator creating a room. Recovery
  // must fetch the register, never create a second room under a new session.
  await page.getByText("Add room", {exact:true}).click()
  const editor = page.locator("form").filter({has:button("Save room")})
  await editor.getByLabel("Campus", {exact:true}).fill("Hill")
  await editor.getByLabel("Hostel", {exact:true}).fill("East")
  await editor.getByLabel("Room name or number").fill("Suite")
  await editor.getByLabel("Bed labels, one per line").fill("D")
  const roomPath = origin + "/api/" + path + "/rooms"
  const roomRequests = []
  const watchRooms = req => {
    if (req.url() === roomPath || req.url().includes("/auth/refresh")) roomRequests.push(req)
  }
  page.on("request", watchRooms)
  let roomStatus
  await page.route(roomPath, async route => {
    const response = await fetchFixture(route,6000)
    roomStatus = response.status()
    await route.abort("failed")
  }, {times:1})
  const [fresh] = await Promise.all([
    page.waitForResponse(r => r.url() === origin + "/api/" + path && r.ok()),
    button("Save room").click()
  ])
  await page.getByRole("status").filter({hasText:"Save unconfirmed. Review the refreshed register"}).waitFor()
  await focused(page.locator("#boarding-load"))
  page.off("request", watchRooms)
  assert.equal(roomStatus, 200)
  assert.equal(roomRequests.length, 1)
  assert.equal(roomRequests[0].method(), "PUT")
  assert.equal(roomRequests[0].postDataJSON().expected_actor, actor)
  const east = (await fresh.json()).rooms.filter(r => r.hostel === "East")
  assert.equal(east.length, 1)
  assert.deepEqual(east[0].beds, ["D"])
  assert.equal(Object.hasOwn(east[0],"expected_actor"), false)
  console.log("PASS interrupted room creation", name, "single PUT, register refreshed, actor excluded from configuration")
  await saveRoom({...room, campus: "Valley", room: "Annex", beds: ["E"], holds: []})
  await button("Refresh").click()
  await page.getByText("Reserve a bed", {exact: true}).waitFor()
  const data = await read()
  assert.equal(data.stays.length, 0)
  const term = data.terms.find(t => t.name === "Boarding term")
  const student = first => data.students.find(s => s.name === first + " " + name && s.year === term.year)
  const drew = student("Drew"), ellis = student("Ellis")
  const form = page.locator("form").filter({has: button("Reserve bed")})
  const departure = new Date(Date.parse(data.today) + 2 * 86400000).toISOString().slice(0, 10)
  async function fillReservation() {
    await form.getByLabel("Term").selectOption(term.id)
    await form.getByLabel("Learner").selectOption(drew.id)
    await form.getByLabel("Room").selectOption(suite.id)
    assert.deepEqual(await form.locator('select[name="bed"] option').allTextContents(), ["Choose bed", "A", "B"])
    await form.getByLabel("Bed").selectOption("A")
    await form.getByLabel("Departure").fill(departure)
  }
  const register = origin + "/api/" + path
  const endpointReserve = register + "/stays"
  const reserveButton = button("Reserve bed")
  const writes = [], reads = []
  const watch = req => {
    if (req.url() === endpointReserve || req.url().includes("/auth/refresh")) writes.push(req)
    if (req.url().startsWith(register + "?")) reads.push(req)
  }
  page.on("request", watch)
  function reference(index) {
    const req = writes[index]
    assert.equal(req.url(), endpointReserve)
    assert.equal(req.headers()["x-school-id"], sid)
    const posted = req.postDataJSON()
    assert.equal(posted.expected_actor, actor)
    assert.match(posted.reservation_ref, /^[0-9a-f-]{36}$/)
    return posted.reservation_ref
  }
  await fillReservation()
  await page.route(endpointReserve, route => name === "north" ? route.abort("internetdisconnected")
    : route.fulfill({status: 401, json: {detail: "Session changed"}}), {times: 1})
  const [miss] = await Promise.all([
    page.waitForResponse(r => r.url().startsWith(register + "?")), reserveButton.click()
  ])
  assert.equal(miss.status(), 200)
  assert.equal(miss.headers()["x-tutor-user-id"], actor)
  assert.equal(miss.headers()["cache-control"], "private, no-store")
  assert.equal(miss.url(), register + "?reservation_ref=" + reference(0))
  const untouched = await miss.json()
  assert.equal(untouched.confirmed_stay, null)
  assert.equal(untouched.summary.reserved, 0)
  await page.getByRole("status").filter({hasText: "Reservation unconfirmed. Check the register"}).waitFor()
  await focused(page.locator("#boarding-load"))
  assert.equal(writes.length, 1)
  assert.equal(reads.length, 1)
  if (name === "north") {
    assert.equal(await form.getByLabel("Learner").inputValue(), drew.id)
    assert.equal(await form.getByLabel("Bed").inputValue(), "A")
  } else await fillReservation()
  let stay
  if (name === "north") {
    // Commit once through the actual API, lose the response and fail the
    // first confirmation read. Keyboard recovery must only retry the GET.
    await page.route(endpointReserve, async route => {
      const response = await fetchFixture(route,6000)
      stay = await response.json()
      await route.abort("failed")
    }, {times: 1})
    await page.route(url => url.href.startsWith(register + "?reservation_ref="),
      route => route.abort("internetdisconnected"), {times: 1})
    await reserveButton.click()
    await focused(button("Reload"))
    await page.getByRole("status").filter({hasText:"Reservation unconfirmed. Could not refresh the register."}).waitFor()
    assert.equal(await reserveButton.count(), 0)
    const [confirmed] = await Promise.all([
      page.waitForResponse(r => r.url().startsWith(register + "?")), page.keyboard.press("Enter")
    ])
    assert.equal((await confirmed.json()).confirmed_stay, stay.id)
    await page.getByRole("status").filter({hasText:"Reservation confirmed in the register."}).waitFor()
    assert.deepEqual(reads.slice(1).map(req => [req.method(),req.url(),req.headers()["cache-control"]]),
      Array(2).fill(["GET",register + "?reservation_ref=" + reference(1),"no-cache"]))
  } else {
    stay = await submit("Reserve bed", "/stays")
    await page.getByRole("status").filter({hasText:"Bed reserved. Estimated rent " + data.currency + " 225.00."}).waitFor()
    assert.equal(reads.length, 1)
  }
  await focused(page.getByRole("heading", {name: drew.name + " · Reserved"}))
  assert.equal(stay.estimate, "225.00")
  assert.notEqual(reference(0), reference(1))
  assert.equal(writes.length, 2)
  page.off("request", watch)
  console.log("PASS interrupted bed reservation", name, "distinct explicit attempts, read-only recovery, one reservation")
  const booking = {school_id: sid, room: suite.id, bed: "A", student: ellis.id, term: term.id,
    arrival: data.today, departure, room_revision: suite.revision, policy_revision: policy.revision,
    currency: data.currency}
  const reserve = (changes, status) => request(page, path + "/stays", status, sid, {...booking, ...changes}, "POST")
  await reserve({}, 409)
  await reserve({bed: "B", student: drew.id}, 409)
  await reserve({bed: "C"}, 409)
  await saveRoom({...suite, holds: ["A", "C"]}, 409)
  if (other) {
    await reserve({school_id: other.sid}, 403)
    await reserve({room: other.room}, 404)
    await reserve({student: other.student, bed: "B"}, 422)
    await request(page, path + "/stays/" + other.id, 404, sid, {school_id: sid, action: "check_in"}, "POST")
  }
  const reserved = await read()
  assert.deepEqual(reserved.stays.map(s => s.id), [stay.id])
  assert.equal(reserved.summary.reserved, 1)
  const registerUrl = origin + "/api/" + path
  const status = text => page.getByRole("status").filter({hasText: text})
  async function focused(target) {
    await target.waitFor()
    try {
      await page.waitForFunction(el => document.activeElement === el, await target.elementHandle(), {timeout: 4000})
    } catch (error) {
      console.error("Boarding focus mismatch", await target.evaluate(el => ({
        wanted: el.tagName, active: document.activeElement?.tagName,
        action: document.activeElement?.id.split("-").at(-1), visible: el.checkVisibility()
      })))
      throw error
    }
  }
  async function transition(id, learner, action, label, result, message) {
    const url = registerUrl + "/stays/" + id
    const scope = registerUrl + "/access"
    const control = button(label)
    const observed = []
    const track = req => {
      if ([url, registerUrl, scope].includes(req.url()) || req.url().includes("/auth/refresh")) {
        observed.push([req.method(), req.url(), req.headers()["x-school-id"]])
      }
    }
    const check = ["GET", scope, undefined]
    const expected = [check, ["POST", url, sid], ["GET", registerUrl, sid]]
    const click = async () => {
      if (action === "cancel") page.once("dialog", d => d.accept())
      await control.click()
    }
    page.on("request", track)
    if (name === "north") {
      // Retry after an interrupted permission check must not replay the action.
      await control.evaluate(button => {
        window.focusTrace = []
        const trace = e => window.focusTrace.push([e.type, e.target === button, e.target.tagName, e.target.id])
        window.stopFocusTrace = () => {
          for (const type of ["focusin", "focusout"]) document.removeEventListener(type, trace)
        }
        for (const type of ["focusin", "focusout"]) document.addEventListener(type, trace)
      })
      await page.route(scope, route => route.abort("internetdisconnected"), {times: 1})
      await click()
      const retry = button("Try again")
      await focused(retry)
      assert.deepEqual(observed, [check])
      await page.keyboard.press("Enter")
      await page.getByRole("dialog", {name: "School session"}).waitFor({state: "hidden"})
      try {
        await focused(control)
      } catch (error) {
        console.error("Stay retry focus", action, await control.evaluate(el => ({
          focused: document.activeElement?.tagName, trace: window.focusTrace.slice(-12),
          disabled: el.disabled, visibility: getComputedStyle(el).visibility
        })))
        throw error
      } finally {
        await page.evaluate(() => window.stopFocusTrace())
      }
      assert.deepEqual(observed, [check, check])
      observed.length = 0

      let committed
      await page.route(url, async route => {
        const response = await fetchFixture(route,6000)
        committed = [response.status(), (await response.json()).id, route.request().postDataJSON()]
        await route.abort("failed")
      }, {times: 1})
      await click()
      await status("The register shows this stay is " + result.toLowerCase() + ".").waitFor()
      assert.deepEqual(committed, [200, id, {school_id: sid, action, policy_revision: policy.revision, expected_actor: actor}])
    } else {
      // Permission changed between preflight and write. A scoped read must
      // precede any fresh user decision, with no automatic token refresh.
      await page.route(url, route => route.fulfill({status: action === "cancel" ? 404 : 401,
        json: {detail: "Stay unavailable."}}), {times: 1})
      await click()
      await status("The register still shows a reservation.").waitFor()
      await focused(page.getByRole("heading", {name: learner + " · Reserved"}))
      assert.deepEqual(observed, expected)
      observed.length = 0
      await click()
      await status(message + " Stay register updated.").waitFor()
    }
    await focused(page.getByRole("heading", {name: learner + " · " + result}))
    assert.deepEqual(observed, expected)
    page.off("request", track)
    assert.equal(await control.count(), 0)
    console.log("PASS guarded stay", action, name, "permission check, one explicit write, register read and focus")
  }
  await transition(stay.id, drew.name, "check_in", "Check in", "Checked in", "Checked in.")
  const report = page.locator("details").filter({hasText: "Occupancy by room"})
  await report.locator("summary").click()
  await report.getByText("1 of 5 beds occupied · 20.00%").waitFor()
  await report.getByRole("combobox", {name: /^Campus/}).selectOption({label: "Hill"})
  await report.getByText("1 of 4 beds occupied · 25.00%").waitFor()
  await report.getByRole("combobox", {name: /^Hostel/}).selectOption({label: "West"})
  await report.getByText("1 of 3 beds occupied · 33.33%").waitFor()
  const [file, permission] = await Promise.all([
    page.waitForEvent("download"),
    page.waitForResponse(r => r.url() === origin + "/api/" + path + "/access"),
    button("Export filtered CSV without names").click()
  ])
  assert.equal(permission.status(), 200)
  assert.equal(permission.headers()["cache-control"], "private, no-store")
  assert.equal((await permission.json()).school_id, sid)
  console.log("PASS boarding export permission", name, "current school access checked")
  assert.equal(file.suggestedFilename(), "room-occupancy-" + data.today + ".csv")
  const csv = await require("node:stream/consumers").text(await file.createReadStream())
  assert.deepEqual(csv.split(/\r?\n/), [
    '"Date","Campus","Hostel","Room","Beds","Occupied","Reserved only","Available","Maintenance","Handovers","Occupancy (%)"',
    '"' + data.today + '","Hill","West","Suite","3","1","0","1","1","0","33.33"'
  ])
  const endpoint = registerUrl + "/stays/" + stay.id
  const stale = await request(page, path + "/stays/" + stay.id, 409, sid,
    {school_id: sid, action: "check_out", policy_revision: policy.revision - 1}, "POST")
  assert.match(stale.detail, /Boarding settings changed/)
  assert.equal((await read()).summary.occupied, 1)
  console.log("PASS stale checkout policy", name, "rejected, bed retained")
  const checkout = button("Check out")
  const traffic = []
  const capture = req => {
    if (req.url() === endpoint || req.url() === registerUrl || req.url().includes("/auth/refresh")) {
      traffic.push([req.method(), req.url(), req.headers()["x-school-id"]])
    }
  }
  const write = ["POST", endpoint, sid], get = ["GET", registerUrl, sid]
  async function filteredOccupancy(total) {
    if (!await report.evaluate(node => node.open)) {
      await report.locator("summary").click()
      await report.getByRole("combobox", {name: /^Campus/}).selectOption({label: "Hill"})
      await report.getByRole("combobox", {name: /^Hostel/}).selectOption({label: "West"})
    }
    await report.getByText(total + " of 3 beds occupied · " + (total ? "33.33%" : "0.00%")).waitFor()
  }
  page.on("request", capture)
  // Neither interruption reaches the database. A 401 must not cause Axios
  // to resend a previously confirmed action under a different session.
  await page.route(endpoint, route => name === "north" ? route.abort("internetdisconnected")
    : route.fulfill({status: 401, json: {detail: "Session changed"}}), {times: 1})
  page.once("dialog", d => d.accept())
  const [unchanged] = await Promise.all([
    page.waitForResponse(r => r.url() === registerUrl && r.ok()), checkout.click()
  ])
  assert.equal(unchanged.request().headers()["cache-control"], "no-cache")
  assert.equal((await unchanged.json()).stays.find(s => s.id === stay.id).status, "in_house")
  await status("The register still shows this stay is checked in.").waitFor()
  await focused(page.getByRole("heading", {name: drew.name + " · Checked in"}))
  await filteredOccupancy(1)
  assert.deepEqual(traffic, [write, get])
  traffic.length = 0
  console.log("PASS interrupted checkout before commit", name, "one register read, no replay, bed retained")

  page.once("dialog", d => d.accept())
  if (name === "north") {
    // Lose only the acknowledgement after a real estimate-only departure.
    let committed
    await page.route(endpoint, async route => {
      const result = await fetchFixture(route,6000)
      committed = [result.status(), (await result.json()).id]
      await route.abort("failed")
    }, {times: 1})
    await page.route(registerUrl, route => route.abort("internetdisconnected"), {times: 2})
    await checkout.click()
    const reload = button("Reload")
    await focused(reload)
    assert.deepEqual(committed, [200, stay.id])
    await status("Checkout unconfirmed. Could not refresh the register.").waitFor()
    assert.equal(await checkout.count(), 0)
    assert.equal(await status("Checkout saved.").count(), 0)
    assert.equal(await page.getByText(drew.name + " · Checked in").count(), 0)
    await Promise.all([
      page.waitForEvent("requestfailed", req => req.url() === registerUrl),
      page.keyboard.press("Enter")
    ])
    await focused(reload)
    await status("Checkout unconfirmed. Could not refresh the register.").waitFor()
    assert.deepEqual(traffic, [write, get, get])
    await page.keyboard.press("Enter")
    await status("The register shows this stay is checked out.").waitFor()
    assert.deepEqual(traffic, [write, get, get, get])
    console.log("PASS interrupted checkout after commit", name, "two failed reads, keyboard recovery, no second POST")
  } else {
    await submit("Check out", "/stays/" + stay.id)
    await status("Checked out. Stay register updated.").waitFor()
    assert.deepEqual(traffic, [write, get])
  }
  page.off("request", capture)
  await focused(page.getByRole("heading", {name: drew.name + " · Checked out"}))
  assert.equal(await checkout.count(), 0)
  await filteredOccupancy(0)
  console.log("PASS saved checkout focus", name, width)
  const replay = await reserve({reservation_ref:reference(1),expected_actor:actor},409)
  assert.match(replay.detail, /already processed/)
  const reused = await reserve({}, 200)
  await button("Refresh").click()
  await page.getByText(ellis.name + " · Reserved").waitFor()
  await transition(reused.id, ellis.name, "cancel", "Cancel reservation", "Cancelled", "Reservation cancelled.")
  const final = await read()
  assert.deepEqual(final.stays.map(s => s.status).sort(), ["cancelled", "departed"])
  assert.deepEqual(final.summary, {capacity: 4, held: 1, available: 4, occupied: 0, reserved: 0, conflicts: 0})
  console.log("PASS authenticated boarding", width, name, "opt-in, conflicts, maintenance, filtered CSV, checkout and reuse")
  return {sid, id: stay.id, room: suite.id, student: drew.id}
}

// Exercise real POSTs and interrupt only their acknowledgements. Fresh reads
// must describe the current date without attributing the change to this tab.
async function scheduleRecovery(page, sid, actor, date, period, focused, createTemporary) {
  const button = name => page.getByRole("button", {name, exact:true})
  const calendar = origin + "/api/rooms?day=" + date
  const dialog = page.getByRole("dialog")
  const check = button("Check calendar")
  const writes = []
  const track = req => {
    if (req.method() !== "GET" && req.url().startsWith(origin + "/api/rooms/")) {
      writes.push([req.method(), new URL(req.url()).pathname, req.headers()["x-school-id"],
        req.headers()["x-tutor-expected-actor"]])
    }
  }
  async function action(kind, label, outcome, message, booking) {
    const url = booking ? calendar + "&review_booking=" + booking.id : calendar
    await button(label).click()
    const confirm = button(kind === "cancel" ? "Confirm cancellation" : "Confirm change")
    const path = "/api/rooms/" + kind
    let committed = false
    if (outcome !== "conflict") {
      await page.route(origin + path, async route => {
        if (outcome === "committed") {
          const response = await fetchFixture(route, 6000)
          committed = response.status() === 200
        }
        await route.abort("failed")
      }, {times:1})
    }
    writes.length = 0
    page.on("request", track)
    try {
      if (outcome === "conflict") {
        const [response] = await Promise.all([page.waitForResponse(origin + path), confirm.click()])
        assert.equal(response.status(), 409)
        await dialog.getByText(/Room, teacher or class already reserved/).waitFor()
      } else {
        await confirm.click()
        await dialog.getByText(/Could not confirm the change/).waitFor()
      }
      assert.equal(committed, outcome === "committed")
      await check.waitFor()
      await focused(check)
      assert.equal(await confirm.count(), 0)
      // A second outage must leave only read recovery, never another POST.
      if (outcome === "committed") {
        await page.route(url, route => route.abort("failed"), {times:1})
        await page.keyboard.press("Enter")
        const retry = page.getByRole("status").filter({hasText:"Could not refresh the calendar."})
          .getByRole("button", {name:"Retry"})
        await retry.waitFor()
        await focused(retry)
        assert.equal(await confirm.count(), 0)
      }
      const [fresh] = await Promise.all([page.waitForResponse(url), page.keyboard.press("Enter")])
      assert.equal(fresh.request().method(), "GET")
      assert.equal(fresh.request().headers()["cache-control"], "no-cache")
      assert.equal(fresh.headers()["x-tutor-user-id"], actor)
      assert.equal(fresh.headers()["x-tutor-school-id"], sid)
      const state = await fresh.json()
      assert.equal(state.day, date)
      if (booking) assert.deepEqual(state.review_booking, outcome === "committed"
        ? {id:booking.id,day:null,revision:null} : {id:booking.id,day:date,revision:booking.revision})
      const notice = page.getByRole("status").filter({hasText:message})
      await notice.waitFor()
      await focused(notice)
      assert.deepEqual(writes, [["POST", path, sid, actor]])
      return state
    } finally {
      page.off("request", track)
    }
  }
  const scheduled = "The lesson is on the timetable for this date."
  const skipped = "The lesson is currently skipped on this date."
  const original = await action("skip","Skip lesson","disconnected",scheduled)
  assert.deepEqual(original.lessons.map(row => row.period), [period])
  const changed = await action("skip","Skip lesson","committed",skipped)
  assert.deepEqual(changed.lessons, [])
  assert.deepEqual(changed.changes.map(row => [row.period,row.moved_to]), [[period,null]])
  const temporary = await createTemporary()
  const conflict = await action("restore","Restore lesson","conflict",skipped)
  assert.deepEqual(conflict.bookings.map(row => row.id), [temporary.id])
  const untouched = await action("cancel","Cancel booking","disconnected","The booking is still listed.",temporary)
  assert.deepEqual(untouched.bookings, conflict.bookings)
  const cleared = await action("cancel","Cancel booking","committed","The booking is no longer listed on this date.",temporary)
  assert.deepEqual(cleared.bookings, [])
  assert.deepEqual(cleared.changes, changed.changes)
  const restored = await action("restore","Restore lesson","committed",scheduled)
  assert.deepEqual(restored.changes, [])
  assert.deepEqual(restored.lessons, original.lessons)
  console.log("PASS schedule recovery", page.viewportSize().width, "skip, conflict, cancellation and restoration, no replay")
}

async function reviewReschedule(page, seed, actor, focused, other) {
  const sid = seed.school_id
  const button = name => page.getByRole("button", {name, exact:true})
  const dialog = page.getByRole("dialog")
  const save = button("Save booking")
  const check = button("Check calendar")
  const root = origin + "/api/rooms"
  const source = "2027-01-20", requested = "2027-01-21", third = "2027-01-22"
  const read = date => request(page,"rooms?day="+date,200,sid,undefined,"GET",actor)
  const writes = [], reads = []
  const capture = req => {
    if (req.url() === root + "/booking") writes.push([req.method(),req.postDataJSON().revision])
    if (req.url().startsWith(root+"?") && req.url().includes("review_booking=")) {
      const h = req.headers()
      reads.push([req.url(),req.method(),h["x-school-id"],h["x-tutor-expected-actor"],h["cache-control"]])
    }
  }
  const expected = (id, ...dates) => dates.map(d=>[root+"?day="+d+"&review_booking="+id,"GET",sid,actor,"no-cache"])
  const edit = async (purpose, date) => {
    const item = page.getByRole("article").filter({hasText:purpose})
    await item.getByRole("button",{name:"Reschedule"}).click()
    await dialog.getByLabel("Booking date").fill(date)
  }
  const review = async text => {
    await focused(check)
    assert.ok(await dialog.getByLabel("Booking date").isDisabled())
    await page.keyboard.press("Enter")
    const notice = page.getByRole("status").filter({hasText:text})
    await notice.waitFor()
    await focused(notice)
    assert.equal(await save.count(),0)
  }
  const retained = (await read(day)).bookings[1]
  assert.equal(retained.purpose,"Lab practical")
  if (other) {
    const foreign = await request(page,"rooms?day="+day+"&review_booking="+other,200,sid,undefined,"GET",actor)
    assert.deepEqual(foreign.review_booking,{id:other,day:null,revision:null})
    assert.ok(foreign.bookings.every(row=>row.id!==other))
    await edit(retained.purpose,requested)
    await page.route(root+"/booking",route=>route.abort("failed"),{times:1})
    page.on("request",capture)
    await save.click()
    await check.waitFor()
    await review("The original booking is still listed.")
    page.off("request",capture)
    assert.deepEqual(writes,[["PUT",1]])
    assert.deepEqual(reads,expected(retained.id,day,requested))
    assert.deepEqual((await read(day)).bookings[1],retained)
    assert.deepEqual((await read(requested)).bookings,[])
    console.log("PASS reschedule recovery", "foreign ID indistinguishable from missing, unchanged booking, no repeat write")
    return retained.id
  }

  const purpose = "Editor fixture"
  const {id} = await request(page,"rooms/booking",200,sid,
    {...seed,day:source,purpose,starts:"13:00",ends:"14:00"},"PUT",actor)
  await page.getByLabel("School date").fill(source)
  await edit(purpose,requested)
  let stored
  await page.route(root+"/booking",async route=>{
    stored = (await fetchFixture(route,6000)).status()
    await route.abort("failed")
  },{times:1})
  page.on("request",capture)
  await save.click()
  await check.waitFor()
  await focused(check)
  assert.equal(stored,200)
  const destination = root+"?day="+requested+"&review_booking="+id
  // An independent reviewer commits after the first GET and before the second.
  await page.route(destination,async route=>{
    northFixture("--move-booking")
    await route.continue()
  },{times:1})
  await page.keyboard.press("Enter")
  const retry = button("Retry")
  await retry.waitFor()
  await focused(retry)
  assert.equal(await button("Reschedule").count(),0)
  assert.deepEqual(reads,expected(id,source,requested))
  await page.keyboard.press("Enter")
  const current = page.getByRole("status").filter({hasText:"The booking has changed."})
  await current.waitFor()
  await focused(current)
  assert.equal(await page.getByLabel("School date").inputValue(),third)
  await page.getByText(purpose+" · 7 attending",{exact:true}).waitFor()
  assert.deepEqual(reads,expected(id,source,requested,source,requested,third))
  assert.deepEqual(writes,[["PUT",1]])
  assert.deepEqual((await read(source)).bookings,[])
  assert.deepEqual((await read(requested)).bookings,[])
  assert.deepEqual((await read(third)).bookings.map(b=>[b.id,b.revision,b.size]),[[id,3,7]])

  await edit(purpose,source)
  northFixture("--cancel-booking")
  const [conflict] = await Promise.all([page.waitForResponse(root+"/booking"),save.click()])
  assert.equal(conflict.status(),409)
  assert.equal(conflict.headers()["x-tutor-booking-conflict"],"revision")
  await check.waitFor()
  await review("This booking is no longer listed.")
  assert.deepEqual(reads.slice(5),expected(id,third,source))
  assert.deepEqual(writes,[["PUT",1],["PUT",3]])
  for (const date of [source,requested,third]) assert.deepEqual((await read(date)).bookings,[])
  console.log("PASS reschedule recovery", "lost response, competing reviewer, inconsistent snapshot refused, three dates verified, cancellation and stale edit")

  // Change access after the first school-scoped read. The second must be
  // denied and no stale editor or partial calendar may be presented.
  await page.getByLabel("School date").fill(day)
  await edit(retained.purpose,requested)
  await page.route(root+"/booking",route=>route.abort("failed"),{times:1})
  await save.click()
  await check.waitFor()
  await focused(check)
  const second = root+"?day="+requested+"&review_booking="+retained.id
  await page.route(second,async route=>{
    northFixture("--restrict-north")
    await route.continue()
  },{times:1})
  try {
    const [denied,workspace] = await Promise.all([
      page.waitForResponse(second),
      page.waitForEvent("framenavigated",frame=>frame===page.mainFrame())
        .then(()=>page.waitForResponse(r=>r.url()===origin+"/api/schools/workspace"&&r.ok())),
      page.keyboard.press("Enter")
    ])
    assert.equal(denied.status(),403)
    assert.equal((await workspace.json()).role,"registrar")
    assert.equal(await button("Reschedule").count(),0)
    assert.equal(await page.getByText("Lab practical · 12 attending").count(),0)
    assert.deepEqual(reads.slice(7),expected(retained.id,day,requested))
    assert.deepEqual(writes,[["PUT",1],["PUT",3],["PUT",1]])
  } finally {
    page.off("request",capture)
    northFixture("--restore-north")
  }
  assert.deepEqual((await read(day)).bookings[1],retained)
  assert.deepEqual((await read(requested)).bookings,[])
  console.log("PASS reschedule recovery", "permission revoked between reads, no stale editor or replay")
  return retained.id
}

// Move another occurrence into the skipped slot. Interrupt the accepted
// write and then let a competing revision win before a second move.
async function moveOccurrence(page, sid, actor, original, destination, period, room, focused) {
  const button = name => page.getByRole("button", {name, exact:true})
  const dialog = page.getByRole("dialog")
  const url = origin + "/api/rooms/booking"
  const calendar = date => origin + "/api/rooms?day=" + date
  const read = date => request(page,"rooms?day="+date,200,sid,undefined,"GET",actor)
  const source = await read(original)
  assert.deepEqual(source.lessons.map(row=>row.period),[period])
  const competingDate = "2025-02-12"
  const check = button("Check calendar")
  const save = button("Save booking")
  const notice = page.getByRole("status").filter({hasText:"The lesson moved to "+destination})
  const writes = []
  const capture = r => { if (r.url()===url) writes.push(r.method()) }
  await page.getByLabel("School date").fill(original)
  await button("Move lesson").click()
  await dialog.locator('select[name="room"]').selectOption(room)
  await dialog.getByLabel("People attending").fill("8")
  await dialog.getByLabel("Booking date").fill(destination)
  let committed, payload
  await page.route(url,async route=>{
    payload = route.request().postDataJSON()
    const response = await fetchFixture(route,6000)
    committed = response.status()
    await route.abort("failed")
  },{times:1})
  page.on("request",capture)
  await save.click()
  await check.waitFor()
  await focused(check)
  assert.equal(committed,200)
  assert.equal(payload.original,original)
  assert.equal(payload.period,period)
  // A stale destination has the right date and identity but lacks the link.
  await page.route(calendar(destination),route=>route.fulfill({
    headers:{"X-Tutor-User-Id":actor,"X-Tutor-School-Id":sid},
    json:{day:destination,bookings:[]}
  }),{times:1})
  await page.keyboard.press("Enter")
  const retry = button("Retry")
  await retry.waitFor()
  await focused(retry)
  assert.equal(await save.count(),0)
  assert.equal(await button("Move lesson").count(),0)
  await page.keyboard.press("Enter")
  await notice.waitFor()
  await focused(notice)
  assert.deepEqual(writes,["PUT"])
  page.off("request",capture)
  const [moved] = (await read(destination)).bookings
  assert.deepEqual([moved.period,moved.original,moved.revision],[period,original,1])
  await button("View moved lesson").click()
  await button("Reschedule").click()
  await dialog.getByLabel("Booking date").fill(competingDate)
  // Independent editor changes the same reservation after this form opened.
  await request(page,"rooms/booking",200,sid,{...payload,id:moved.id,revision:1,size:9},"PUT",actor)
  page.on("request",capture)
  const [conflict] = await Promise.all([page.waitForResponse(url),save.click()])
  assert.equal(conflict.status(),409)
  await check.waitFor()
  await focused(check)
  const reads = []
  const trace = req => {
    if(req.url().startsWith(origin+"/api/rooms?")) {
      reads.push([req.url(),req.method(),req.headers()["x-tutor-expected-actor"]])
    }
  }
  page.on("request",trace)
  await page.keyboard.press("Enter")
  await notice.waitFor()
  await focused(notice)
  page.off("request",trace)
  page.off("request",capture)
  assert.deepEqual(reads,[original,destination,competingDate].map(date=>[calendar(date),"GET",actor]))
  assert.deepEqual(writes,["PUT","PUT"])
  assert.deepEqual((await read(competingDate)).bookings,[])
  await button("View moved lesson").click()
  await page.getByText("Rescheduled lesson · 9 attending",{exact:true}).waitFor()
  const [current] = (await read(destination)).bookings
  assert.deepEqual([current.id,current.revision,current.size],[moved.id,2,9])
  console.log("PASS linked move recovery",page.viewportSize().width,"stale destination refused, three dates checked, competing edit retained")
  return current
}

async function linkedBookings(page, seed, other, actor, focused) {
  const sid = seed.school_id
  const date = "2025-02-11"
  const read = () => request(page, "rooms?day=" + date, 200, sid)
  const plan = await read()
  assert.equal(plan.lessons.length, 1)
  assert.equal(plan.assessments.length, 1)
  assert.deepEqual(plan.unconfirmed, [])
  const assignment = plan.lessons[0].assignment
  const assessment = plan.assessments[0].id
  const hall = await request(page, "rooms/room", 200, sid,
    {school_id: sid, revision: 0, name: "Study hall", capacity: 12}, "PUT")
  const slot = {...seed, day: date, starts: "12:00", ends: "13:00", purpose: "Science practical"}
  const save = (status, changes) => request(page, "rooms/booking", status, sid, {...slot, ...changes}, "PUT")

  // The timetable uses a differently cased and spaced spelling of the lab.
  const overlap = {starts: "11:59", ends: "12:30"}
  assert.match((await save(409, overlap)).detail, /Weekly period/)
  assert.match((await save(409, {...overlap, room: hall.id, assignment, assessment})).detail, /Weekly period/)
  await save(422, {assessment})
  if (other) {
    await save(422, {assignment, assessment: other.assessment})
    await save(422, {assignment: other.assignment, assessment})
  }
  assert.deepEqual((await read()).bookings, [])
  // Use the actual assessment dialog for the conflicting attempt and the retry.
  await page.getByLabel("School date").fill(date)
  await page.getByText("Weekly period", {exact: true}).waitFor()
  const originalDay = "2025-02-18"
  const period = plan.lessons[0].period
  await scheduleRecovery(page, sid, actor, date, period, focused,
    () => moveOccurrence(page,sid,actor,originalDay,date,period,seed.room,focused))
  const source = () => request(page,"rooms?day="+originalDay,200,sid,undefined,"GET",actor)
  assert.deepEqual((await source()).changes.map(row=>[row.period,row.moved_to]),[[period,null]])
  await request(page,"rooms/restore",200,sid,{school_id:sid,original:originalDay,period},"POST",actor)
  assert.deepEqual((await source()).lessons,plan.lessons)
  assert.deepEqual((await read()).bookings, [])
  const exams = page.locator("details").filter({hasText: "Assessments on this date"})
  await exams.locator("summary").click()
  await exams.getByRole("button", {name: "Reserve assessment", exact: true}).click()
  const dialog = page.getByRole("dialog")
  await dialog.locator('select[name="room"]').selectOption(seed.room)
  await dialog.getByLabel("Teaching assignment").selectOption(assignment)
  assert.equal(await dialog.getByLabel("Purpose").inputValue(), "Science practical")
  assert.equal(await dialog.getByLabel("Booking date").inputValue(), date)
  await dialog.getByLabel("People attending").fill("10")
  await dialog.getByLabel("End time").fill("13:00")
  async function submit(start, status) {
    await dialog.getByLabel("Start time").fill(start)
    const [response] = await Promise.all([
      page.waitForResponse(r => r.url() === origin + "/api/rooms/booking" && r.request().method() === "PUT"),
      dialog.getByRole("button", {name: "Save booking", exact: true}).click()
    ])
    assert.equal(response.status(), status)
    assert.equal(response.request().headers()["x-school-id"], sid)
    return response.json()
  }
  await submit("11:59", 409)
  await dialog.getByText("Weekly period already uses this room, teacher or class.").waitFor()
  const exam = await submit("12:00", 200)
  await dialog.waitFor({state: "hidden"})
  await page.getByText("Science practical · 10 attending", {exact: true}).waitFor()
  const after = {starts: "13:00", ends: "14:00"}
  assert.match((await save(409, {...after, assignment, assessment})).detail, /Assessment already reserved/)
  assert.match((await save(409, {starts: "12:59", ends: "13:30"})).detail, /already reserved/)
  assert.match((await save(409, {assignment, room: hall.id})).detail, /already reserved/)
  await save(409, {id: exam.id, revision: 1, ...after})
  const next = await save(200, {...after, purpose: "After assessment"})
  const saved = await read()
  assert.deepEqual(saved.bookings.map(b => [b.id, b.assessment, b.revision]),
    [[exam.id, assessment, 1], [next.id, null, 1]])
  assert.equal(saved.bookings[0].starts, plan.lessons[0].ends)
  assert.equal(saved.bookings[0].ends, saved.bookings[1].starts)
  console.log("PASS linked bookings", seed.purpose,
    "weekly class, linked assessment, shared assignment and both boundaries")
  return {assignment, assessment}
}

async function requireSignIn(page, next) {
  await page.waitForURL(url => url.origin === origin && url.pathname === "/login" &&
    url.searchParams.get("next") === next)
  await page.getByRole("button", {name: "Sign in", exact: true}).waitFor()
  assert.equal(await page.getByRole("button", {name: "School", exact: true}).getAttribute("aria-pressed"), "true")
}

async function schoolSignIn(page, email) {
  await page.goto(origin + "/dashboard/admissions")
  await requireSignIn(page, "/dashboard/admissions")
  await page.getByLabel("Email address").fill(email)
  const password = page.locator('input[name="password"]')
  assert.equal(await password.getAttribute("type"), "password")
  await password.fill(process.env.BROWSER_PASSWORD)
  const [login, workspace] = await Promise.all([
    page.waitForResponse(r => r.url() === origin + "/api/auth/school/login" && r.request().method() === "POST"),
    page.waitForResponse(r => r.url() === origin + "/api/schools/workspace" && r.ok()),
    page.getByRole("button", {name: "Sign in", exact: true}).click()
  ])
  assert.equal(login.status(), 200)
  assert.equal(login.headers()["cache-control"], "no-store")
  // A full-page sign-in navigation discards the prior document’s response body.
  // Check the new page’s authenticated workspace and cookie instead.
  await page.waitForURL(origin + "/dashboard")
  return (await workspace.json()).school.id
}

// Headless Chrome does not consistently background a tab. Drive the same
// document events explicitly, keeping the API, shared cookies and database real.
async function visibility(page, hidden) {
  await page.evaluate(value => {
    Object.defineProperty(document, "hidden", {configurable: true, value})
    document.dispatchEvent(new Event("visibilitychange"))
  }, hidden)
}

async function offlineReturn(page, name) {
  const panel = page.locator("details").filter({hasText: "Boarding settings"})
  await panel.locator("summary").click()
  const rent = panel.getByLabel(/Default term rent/)
  await rent.fill("226")
  const checkedOut = page.getByText("Drew " + name + " · Checked out")
  await visibility(page, true)
  assert.equal(await checkedOut.isVisible(), false)
  assert.equal(await page.title(), "Ithute Tutor")
  await page.route(origin + "/api/schools/workspace", route => route.abort("internetdisconnected"), {times: 1})
  await visibility(page, false)
  const cover = page.getByRole("dialog", {name: "School session"})
  const retry = cover.getByRole("button", {name: "Try again"})
  await retry.waitFor()
  await page.keyboard.press("Escape")
  assert.ok(await cover.isVisible())
  assert.equal(await rent.isVisible(), false)
  const [identity, workspace] = await Promise.all([
    page.waitForResponse(r => r.url() === origin + "/api/auth/me"),
    page.waitForResponse(r => r.url() === origin + "/api/schools/workspace"),
    retry.click()
  ])
  assert.equal(identity.status(), 200)
  assert.equal(workspace.status(), 200)
  await checkedOut.waitFor()
  assert.equal(await rent.inputValue(), "226")
  await panel.locator("summary").click()
  console.log("PASS disconnected return", name, "concealed records, working retry and unsaved input retained")
}

function northFixture(command) {
  require("node:child_process").execFileSync("python", ["tests/browser_rooms.py", command], {
    cwd: "../sms_back_end", timeout: 12000, env: {...process.env, PYTHONPATH: "."}
  })
}

// Exercise the real guard and register against a temporary room assignment.
// The existing administrator changes assignment, not the signed-in warden's role.
async function revokeWardenRoom(page, stay) {
  const path = "operations/boarding"
  const access = origin + "/api/" + path + "/access"
  const open = page.getByRole("button", {name: "Hostels and rent", exact: true})
  const exportNames = page.getByRole("button", {name: "Export bed list with names", exact: true})
  const files = []
  const track = item => files.push(item.suggestedFilename())
  page.on("download", track)
  northFixture("--assign-north-warden")
  let revoked = false
  try {
    await page.reload()
    await open.click()
    await page.getByText("Drew north · Checked out").waitFor()
    const workspace = await request(page, "schools/workspace", 200)
    assert.equal(workspace.role, "hostel_master")
    assert.equal(workspace.school.id, stay.sid)
    assert.deepEqual(await request(page, path + "/access", 200, stay.sid), {
      school_id: stay.sid, enabled: true, can_bill: false, assigned_rooms: [stay.room]
    })
    const before = await request(page, path, 200, stay.sid)
    assert.deepEqual(before.rooms.map(room => room.id), [stay.room])
    assert.equal(before.finance, false)
    assert.equal(before.stays.length, 2)
    await exportNames.waitFor()
    northFixture("--revoke-north-room")
    revoked = true
    // Check an already rendered, now stale export button before the timer polls.
    // Capture the actual response before the guard replaces the old document.
    // Chromium can evict the previous document's network body on navigation.
    let snapshot
    await page.route(access, async route => {
      const response = await fetchFixture(route,6000)
      snapshot = [response.status(), response.headers()["cache-control"], await response.json()]
      await route.fulfill({response})
    }, {times: 1})
    await Promise.all([
      page.waitForEvent("framenavigated", {predicate: frame => frame === page.mainFrame(), timeout: 9000}),
      exportNames.click()
    ])
    await page.waitForLoadState("load")
    assert.deepEqual(snapshot, [200, "private, no-store", {
      school_id: stay.sid, enabled: true, can_bill: false, assigned_rooms: []
    }])
    await open.click()
    await page.getByText("No rooms available to this account.").waitFor()
    assert.equal(await exportNames.count(), 0)
    assert.equal(await page.getByText("Drew north · Checked out").count(), 0)
    const after = await request(page, path, 200, stay.sid)
    for (const key of ["rooms", "stays", "students", "occupancy"]) assert.deepEqual(after[key], [])
    assert.equal((await request(page, "schools/workspace", 200)).role, workspace.role)
    await request(page, path + "/stays/" + stay.id, 404, stay.sid,
      {school_id: stay.sid, action: "check_out"}, "POST")
    assert.deepEqual(files, [])
    console.log("PASS authenticated warden revocation", "same role, export blocked, private records cleared, stale action denied")
  } finally {
    page.off("download", track)
    if (!revoked) northFixture("--revoke-north-room")
    northFixture("--restore-north-admin")
  }
}

async function visiblePermissionChange(page, seed, application) {
  // Only the browser timer is accelerated. The membership, cookie and requests are real.
  await page.clock.install()
  async function openBoarding() {
    await page.reload()
    await page.getByRole("button", {name: "Hostels and rent", exact: true}).click()
    await page.getByText("Drew north · Checked out").waitFor()
  }
  await openBoarding()
  const panel = page.locator("details").filter({hasText: "Boarding settings"})
  await panel.locator("summary").click()
  const rent = panel.getByLabel(/Default term rent/)
  await rent.fill("227")
  const workspace = r => r.url() === origin + "/api/schools/workspace" && r.ok()
  const [unchanged, access] = await Promise.all([
    page.waitForResponse(workspace),
    page.waitForResponse(r => r.url() === origin + "/api/operations/boarding/access"),
    page.clock.fastForward(60001)
  ])
  assert.equal((await unchanged.json()).role, "school_admin")
  assert.equal(access.status(), 200)
  assert.equal(access.headers()["cache-control"], "private, no-store")
  assert.equal(access.headers()["x-tutor-user-id"], unchanged.headers()["x-tutor-user-id"])
  assert.ok(access.headers()["x-tutor-user-id"])
  assert.deepEqual(await access.json(), {
    school_id: seed.school_id, enabled: true, can_bill: false, assigned_rooms: null
  })
  console.log("PASS boarding access snapshot", "same actor, no private stay details, no-store")
  assert.equal(await rent.inputValue(), "227")
  assert.ok(await rent.evaluate(input => document.activeElement === input))
  assert.equal(await page.evaluate(() => document.hidden), false)

  northFixture("--restrict-north")
  try {
    // Even before the next UI check, a previously authorized request must fail.
    await request(page, "rooms/booking", 403, seed.school_id,
      {...seed, purpose: "Stale admin", starts: "14:00", ends: "15:00"}, "PUT")
    await request(page, "operations/boarding", 403, seed.school_id)
    await request(page, "operations/boarding/access", 403, seed.school_id)
    await request(page, "admissions/" + application.placement + "/renew", 403, seed.school_id, {}, "POST")
    const summary = await request(page, "admissions/" + application.placement, 200, seed.school_id)
    assert.ok(!("invite_expires" in summary) && !("setup" in summary))
    assert.ok(await rent.isVisible())
    const [reloaded] = await Promise.all([
      page.waitForEvent("framenavigated", frame => frame === page.mainFrame())
        .then(() => page.waitForResponse(workspace)),
      page.clock.fastForward(60001)
    ])
    assert.equal((await reloaded.json()).role, "registrar")
    assert.equal(await page.getByText("Stay register", {exact: true}).count(), 0)
    assert.equal(await rent.count(), 0)
    assert.ok(!(await page.locator("body").innerText()).includes("Drew north"))
    await request(page, "operations/boarding", 403, seed.school_id)
  } finally {
    northFixture("--restore-north")
  }
  await openBoarding()
  const saved = await request(page, "rooms?day=" + day, 200, seed.school_id)
  assert.equal(saved.bookings.length, 3)
  assert.ok(saved.bookings.every(b => b.purpose !== "Stale admin"))
  console.log("PASS visible permission change", "draft and focus preserved until role changed, stale save denied, register cleared")
}

async function backgroundRegister(page, name, errors) {
  const tab = await page.context().newPage()
  tab.setDefaultTimeout(12000)
  tab.on("pageerror", e => errors.push(e.message))
  await tab.goto(origin + "/dashboard/operations")
  await tab.getByRole("button", {name: "Hostels and rent", exact: true}).click()
  const person = tab.getByText("Drew " + name + " · Checked out")
  await person.waitFor()
  await visibility(tab, true)
  assert.equal(await person.isVisible(), false)
  return tab
}

// Use the same cookie jar as the sign-in tab. No cookies are injected and
// no visibility events are simulated in this Back/Forward test.
async function leaveBookingDraft(context, seed, errors) {
  const tab = await context.newPage()
  tab.setDefaultTimeout(12000)
  tab.on("pageerror", error => errors.push(error.message))
  await tab.setViewportSize({width: 390, height: 820})
  await tab.addInitScript(() => {
    window.addEventListener("pageshow", event => {
      if (!event.isTrusted || sessionStorage.getItem("returnProbe") !== "armed") return
      if (location.pathname !== "/dashboard/timetable") return
      if (!sessionStorage.getItem("firstReturn")) {
        sessionStorage.setItem("firstReturn", event.persisted ? "cache" : "navigation")
      }
      function inspect() {
        const stale = [...document.querySelectorAll("input,textarea")].some(field =>
          field.value === "Unsaved south task" && field.getClientRects().length &&
          getComputedStyle(field).visibility === "visible")
        const content = document.body?.innerText || ""
        const exposed = stale ? "input" : /south lesson|Lab practical/.test(content) ? "booking" :
          content.includes("Save booking") ? "save control" : null
        if (exposed && !sessionStorage.getItem("staleDraft")) {
          const locked = !!document.querySelector('dialog[aria-label="School session"][open]')
          sessionStorage.setItem("staleDraft", [exposed, locked ? "locked" : "unlocked",
            sessionStorage.getItem("sampledDraft") ? "frame" : "pageshow"].join(" "))
        }
      }
      inspect()
      function sample() {
        sessionStorage.setItem("sampledDraft", "yes")
        inspect()
        requestAnimationFrame(sample)
      }
      requestAnimationFrame(sample)
    })
  })
  await tab.goto(origin + "/dashboard/timetable")
  const button = name => tab.getByRole("button", {name, exact: true})
  await button("Rooms and bookings").click()
  await tab.getByLabel("School date").fill(seed.day)
  await tab.getByText("south lesson · 10 attending").waitFor()
  await button("Book room").click()
  const form = tab.getByRole("dialog")
  await form.locator('select[name="room"]').selectOption(seed.room)
  const draft = {...seed, purpose: "Unsaved south task", starts: "14:00", ends: "15:00"}
  await form.getByLabel("People attending").fill(String(draft.size))
  await form.getByLabel("Start time").fill(draft.starts)
  await form.getByLabel("End time").fill(draft.ends)
  await form.getByLabel("Purpose").fill(draft.purpose)
  assert.ok(await button("Save booking").isEnabled())
  await tab.goto(origin + "/ready")
  return {tab, draft}
}

async function verifyChangedAccountHistory({tab, draft}, current, interrupt = false) {
  let offline = interrupt
  let interruptions = 0
  if (interrupt) {
    await tab.route(origin + "/api/auth/me", route => {
      if (!offline) return route.fallback()
      interruptions++
      return route.abort("internetdisconnected")
    })
  }
  await tab.evaluate(() => sessionStorage.setItem("returnProbe", "armed"))
  await tab.bringToFront()
  await tab.goBack({waitUntil: "commit"})
  if (interrupt) {
    const retry = tab.getByRole("button", {name: "Try again", exact: true})
    await retry.waitFor()
    assert.ok(interruptions > 0)
    assert.equal(await tab.getByRole("button", {name: "Save booking"}).isVisible(), false)
    const cached = await tab.evaluate(() => sessionStorage.getItem("firstReturn") === "cache")
    if (cached) {
      await tab.getByRole("dialog", {name: "School session"}).waitFor()
      await tab.waitForFunction(node => document.activeElement === node, await retry.elementHandle(), {timeout: 3000})
    } else {
      await retry.focus()
    }
    offline = false
    const [response] = await Promise.all([
      tab.waitForResponse(r => r.url() === origin + "/api/schools/workspace" && r.ok()),
      tab.keyboard.press("Enter")
    ])
    assert.equal((await response.json()).school.id, current.school.id)
    await tab.getByRole("button", {name: "Rooms and bookings", exact: true}).waitFor()
  } else {
    await tab.getByRole("heading", {name: "Blake north", exact: true}).waitFor()
  }
  const probe = await tab.evaluate(() => ({
    source: sessionStorage.getItem("firstReturn"), sampled: sessionStorage.getItem("sampledDraft"),
    stale: sessionStorage.getItem("staleDraft"),
    input: [...document.querySelectorAll("input,textarea")].some(el => el.value === "Unsaved south task")
  }))
  assert.ok(["navigation", "cache"].includes(probe.source))
  assert.equal(probe.sampled, "yes")
  assert.equal(probe.stale, null)
  assert.equal(probe.input, false)
  assert.equal(await tab.getByRole("button", {name: "Save booking"}).count(), 0)
  const me = await request(tab, "schools/workspace", 200)
  assert.equal(me.school.id, current.school.id)
  assert.equal(me.role, interrupt ? "school_admin" : "student")
  // Replay the exact old draft with its original school scope. Database
  // verification also checks the saved bookings and audit counts afterwards.
  await request(tab, "rooms/booking", 403, draft.school_id, draft, "PUT")
  await request(tab, "rooms/booking", 403, current.school.id, draft, "PUT")
  console.log("PASS shared-cookie Back", probe.source, interrupt ? "admin offline and keyboard retry" : "learner",
    "old form concealed, stale PUTs denied")
  await tab.close()
}

async function verifyOtherAppearance(page, current) {
  const url = origin + "/api/workspace/dashboard?summary=false"
  const pass = route => route.continue()
  await page.route(url, pass)
  try {
    const view = await request(page, "workspace/dashboard?summary=false", 200, current.school.id)
    assert.equal(view.audience, current.role === "student" ? "student" : "admin")
    assert.equal(view.theme, "light")
    assert.equal(view.personal_theme, true)
    assert.equal(view.override, null)
    console.log("PASS private appearance", current.role, "no preference inherited from first admin")
  } finally {
    await page.unroute(url, pass)
  }
}

async function leaveReservationDraft(page, errors, stay) {
  const tab = await page.context().newPage()
  tab.setDefaultTimeout(12000)
  tab.on("pageerror", e => errors.push(e.message))
  await tab.goto(origin + "/dashboard/operations")
  await tab.getByRole("button", {name: "Hostels and rent", exact: true}).click()
  const submit = tab.getByRole("button", {name: "Reserve bed", exact: true})
  const form = tab.locator("form").filter({has: submit})
  const data = await request(tab, "operations/boarding", 200, stay.sid)
  await form.getByLabel("Term").selectOption(data.terms.find(t => t.name === "Boarding term").id)
  await form.getByLabel("Learner").selectOption(stay.student)
  await form.getByLabel("Room").selectOption(stay.room)
  await form.getByLabel("Bed").selectOption("B")
  assert.ok(await form.evaluate(el => el.checkValidity()))
  const writes = []
  tab.on("request", req => {
    if (req.url().includes("/api/operations/boarding") && req.method() !== "GET") writes.push(req.method())
  })
  return async () => {
    // The shared cookie now belongs to a different person. Do not dispatch
    // even a rejected POST containing the earlier school's learner details.
    await Promise.all([
      tab.waitForEvent("framenavigated", {predicate: f => f === tab.mainFrame(), timeout: 10000}),
      submit.click()
    ])
    await tab.getByRole("heading", {name: "Blake north", exact: true}).waitFor()
    assert.equal(await submit.count(), 0)
    assert.ok(!(await tab.locator("body").innerText()).includes("Drew south"))
    assert.deepEqual(writes, [])
    await tab.close()
    console.log("PASS changed account before reservation", "stale school draft removed, no boarding write")
  }
}

async function changedAccount(page, tab, oldSchool, history, checkReservation) {
  // A fifth synthetic sign-in uses an existing learner from the other school.
  await request(page, "auth/school/login", 200, null,
    {email: "learner-north@example.org", password: process.env.BROWSER_PASSWORD}, "POST")
  await checkReservation()
  const [workspace, portal] = await Promise.all([
    tab.waitForResponse(r => r.url() === origin + "/api/schools/workspace" && r.ok()),
    tab.waitForResponse(r => r.url() === origin + "/api/portal/me"),
    visibility(tab, false)
  ])
  const current = await workspace.json()
  assert.notEqual(current.school.id, oldSchool)
  assert.equal(current.school.name, "Fixture north")
  assert.equal(current.role, "student")
  assert.equal(portal.status(), 200)
  assert.equal(portal.headers()["cache-control"], "private, no-store")
  assert.equal((await portal.json()).name, "Blake north")
  await tab.getByRole("heading", {name: "Blake north", exact: true}).waitFor()
  assert.equal(await tab.getByText("Stay register", {exact: true}).count(), 0)
  assert.ok(!(await tab.locator("body").innerText()).includes("Drew south"))
  await request(tab, "operations/boarding", 403, current.school.id)
  await verifyOtherAppearance(page, current)
  await verifyChangedAccountHistory(history, current)
  await request(page, "auth/logout", 200, null, {}, "POST")
  await tab.close()
  console.log("PASS changed account", "south admin register discarded, north learner denied boarding access")
}

async function teacherWindow(admin, north, reviewer) {
  // Keep the per-IP limit intact for this seventh sign-in as well.
  const {learnerLoginAt,sid,correct,correction,roll} = north.reportScope
  const remaining = 61000 - (performance.now() - learnerLoginAt)
  if (remaining > 0) await admin.waitForTimeout(remaining)
  const ctx = await admin.context().browser().newContext({ignoreHTTPSErrors:true,serviceWorkers:"block",
    viewport:{width:390,height:820},timezoneId:"Africa/Maseru"})
  const errors = []
  try {
    await isolateRoutes(ctx,errors)
    const tab = await ctx.newPage()
    tab.on("pageerror", e=>errors.push(e.message))
    tab.setDefaultTimeout(12000)
    await tab.goto(origin + "/ready")
    await request(tab,"auth/school/login",200,null,
      {email:"science-north@example.org",password:process.env.BROWSER_PASSWORD},"POST")
    const actor = (await request(tab,"auth/me",200)).id
    assert.equal((await request(tab,"schools/workspace",200)).role,"teacher")
    const rules = await request(admin,"learner-leave/rules",200,sid)
    const {day} = correction
    const window = {day,room:roll.room,scope:"daily",teachers:true,reason:"Synthetic teacher window",
      through:new Date(Date.now()+86400000).toISOString().slice(0,10)}
    const configure = data => request(admin,"learner-leave/rules",200,sid,data,"PUT")
    const enabled = await configure({...rules,locked_through:day,exceptions:[window]})
    await tab.goto(origin + "/dashboard?teach=attendance")
    await tab.getByLabel("School date").fill(day)
    await tab.getByRole("button",{name:"Record attendance",exact:true}).click()
    const dialog = tab.getByRole("dialog")
    const mark = dialog.getByRole("combobox",{name:"Daily correction for Avery north"})
    const button = dialog.getByRole("button",{name:"Correct attendance for Avery north"})
    const url = origin + "/api/" + correct
    const seen = []
    tab.on("request",req=>{if(req.url()===url)seen.push([req.method(),req.headers()["x-tutor-expected-actor"]])})
    await mark.selectOption("late")
    await tab.route(url,async route=>{
      const res = await fetchFixture(route,6500)
      assert.equal(res.status(),200)
      await route.abort("failed")
    },{times:1})
    await button.click()
    const message = dialog.getByText("Review the current register before making another change.")
    await message.waitFor()
    await tab.waitForFunction(el=>document.activeElement===el,await message.elementHandle(),{timeout:3500})
    assert.equal(await mark.inputValue(),"late")
    assert.deepEqual(seen,[["POST",actor]])
    await mark.selectOption("present")
    const revoked = await configure({...enabled,exceptions:[{...window,teachers:false}]})
    const [denied] = await Promise.all([tab.waitForResponse(r=>r.url()===url),button.click()])
    assert.equal(denied.status(),409)
    assert.match((await denied.json()).detail,/daily exception/)
    await dialog.locator("div.border-t").filter({hasText:"Avery north"}).getByText("late",{exact:true}).waitFor()
    assert.equal(await button.count(),0)
    assert.deepEqual(seen,[["POST",actor],["POST",actor]])
    await request(admin,correct,200,sid,{...correction,previous:"late",status:"absent"},"POST",reviewer)
    const enabledLessons = await configure({...rules,lessons:true,revision:revoked.revision})
    try {
      await require("./register-moves.cjs").withdraw(tab,origin,request,northFixture,north.reportScope,actor,reviewer)
    } finally {
      await configure({...rules,revision:enabledLessons.revision})
    }
    await request(tab,"auth/logout",200,null,{},"POST")
    assert.deepEqual(errors,[])
    console.log("PASS authenticated teacher correction, lost reply, revoked exception rejected, administrator restored original")
  } finally {
    await ctx.close()
  }
}

async function changedAdministrator(page, history, firstLogin, north, south) {
  // This is the sixth sign-in from loopback. Wait for the first login to
  // leave the five-per-minute window without changing the application's limit.
  const remaining = 61000 - (performance.now() - firstLogin)
  if (remaining > 0) await page.waitForTimeout(remaining)
  await request(page, "auth/school/login", 200, null,
    {email: "north-reviewer@example.org", password: process.env.BROWSER_PASSWORD}, "POST")
  try {
    const current = await request(page, "schools/workspace", 200)
    assert.equal(current.school.name, "Fixture north")
    assert.equal(current.role, "school_admin")
    assert.notEqual(current.school.id, history.draft.school_id)
    // Real cookie, different administrator, same school and same capabilities.
    const sid = north.seed.school_id
    const actor = (await request(page, "auth/me", 200)).id
    assert.equal(current.school.id, sid)
    assert.notEqual(north.actor, actor)
    const path = "rooms?day=" + north.seed.day
    const currentDay = () => request(page, path, 200, sid, undefined, "GET", actor)
    const before = await currentDay()
    await request(page, path, 403, sid, undefined, "GET", north.actor)
    await request(page, "rooms/booking", 403, sid,
      {...north.seed, purpose:"Previous administrator draft", starts:"15:00", ends:"16:00"}, "PUT", north.actor)
    await request(page, "rooms/room", 403, sid,
      {school_id:sid, name:"Stale lab", capacity:8, revision:0}, "PUT", north.actor)
    await request(page, "rooms/rules", 403, sid, {...before.rules, opens:"07:00"}, "PUT", north.actor)
    assert.deepEqual(await currentDay(), before)
    const {lessons,roll,correct,correction} = north.reportScope
    await request(page, lessons, 403, sid, undefined, "GET", north.actor)
    await request(page, "lesson-register", 403, sid, roll, "POST", north.actor)
    await request(page, correct, 403, sid, correction, "POST", north.actor)
    console.log("PASS same-school attendance actor", "previous administrator rejected on lesson and correction")
    console.log("PASS same-school booking actor", "second administrator denied stale booking, room and rules, unchanged calendar")
    await verifyOtherAppearance(page, current)
    await verifyChangedAccountHistory(history, current, true)
    await teacherWindow(page, north, actor)
    northFixture("--move-class")
    const transfer = await page.context().newPage()
    try {
      transfer.setDefaultTimeout(12000)
      await require("./register-moves.cjs")(transfer, origin, request, sid, actor, north.actor, south)
      await require("./register-moves.cjs").parent(transfer,origin,request,isolateRoutes,northFixture,sid,actor,south)
    } finally {
      await transfer.close()
    }
  } finally {
    await request(page, "auth/logout", 200, null, {}, "POST")
  }
}

async function endSchoolSession(page, name, width, seed) {
  const sid = seed.school_id
  const localCookie = async () => (await page.context().cookies()).some(c => c.name === "__Host-tutor-school-session")
  if (name === "north") {
    northFixture("--expire-north")
    assert.ok(await localCookie())
  } else {
    await request(page, "auth/logout", 200, null, {}, "POST")
    assert.equal(await localCookie(), false)
  }
  // The open boarding screen still has data until it learns that access ended.
  const [lost, refresh] = await Promise.all([
    page.waitForResponse(r => r.url() === origin + "/api/operations/boarding"),
    page.waitForResponse(r => r.url() === origin + "/api/auth/refresh"),
    page.getByRole("button", {name: "Refresh", exact: true}).click()
  ])
  assert.equal(lost.status(), 401)
  assert.equal(refresh.status(), 401)
  await requireSignIn(page, "/dashboard/operations")
  assert.equal(await page.getByText("Stay register", {exact: true}).count(), 0)
  assert.ok(!(await page.locator("body").innerText()).includes("Drew " + name))
  await request(page, "admissions/applications", 401, sid)
  await request(page, "rooms/booking", 401, sid,
    {...seed, purpose: "Expired session", starts: "14:00", ends: "15:00"}, "PUT")
  await page.reload()
  await requireSignIn(page, "/dashboard/operations")
  console.log("PASS school sign-in", width, name, name === "north" ? "server expiry" : "logout",
    "boarding cleared, admissions read and booking write denied")
}

async function isolateRoutes(context, errors) {
  await context.routeWebSocket("**/*", socket => socket.close())
  await context.route("**/*", async route => {
    const req = route.request()
    const url = new URL(req.url())
    if (url.origin !== origin) return route.abort()
    const path = url.pathname
    if (path === "/api/academic/assignments" && req.method() === "POST") return route.continue()
    if (/^\/api\/school-classes\/[0-9a-f-]+\/capacity$/.test(path) && req.method() === "PATCH") return route.continue()
    if (["/api/academic/assignments", "/api/portal/me", "/api/portal/family/access"].includes(path) && req.method() === "GET") return route.continue()
    if (path === "/ready" || /^\/api\/(auth|schools|admissions|rooms|workspace\/register|learner-leave|lesson-register|operations\/boarding)(\/|$)/.test(path)) return route.continue()
    if (req.method() !== "GET") {
      errors.push("Unexpected write " + path)
      return route.abort()
    }
    // The timetable also mounts unrelated dashboard and academic collections.
    if (path === "/api/workspace/dashboard") return route.fulfill({json: {
      pins: [], widgets: [], theme: "light", audience: "admin",
      layout: {notifications: false, mobile: false, priority: [], pins_enabled: false}
    }})
    if (path.startsWith("/api/")) return route.fulfill({json: []})
    // Serve the production Next build at the API's origin, without forwarding cookies.
    const response = await require("./isolated-browser.cjs").localPage(route)
    await route.fulfill({response})
  })
}

// Run separately from expiry so a valid return must keep the unsaved form.
// This is desktop Chrome with a mobile viewport and a real history navigation.
async function historyWithDraft(context, errors) {
  const tab = await context.newPage()
  tab.setDefaultTimeout(12000)
  tab.on("pageerror", e => errors.push(e.message))
  try {
    await tab.addInitScript(() => {
      if (location.pathname !== "/dashboard/operations") return
      addEventListener("pageshow", event => {
        if (!event.isTrusted || !sessionStorage.getItem("returnMode")) return
        if (sessionStorage.getItem("returnType") === null) {
          sessionStorage.setItem("returnType", event.persisted ? "cache" : "navigation")
        }
        if (sessionStorage.getItem("returnMode") !== "restricted") return
        function sample() {
          if (/Stay register|Drew north/.test(document.body?.innerText || "")) {
            sessionStorage.setItem("leaked", "yes")
          }
          requestAnimationFrame(sample)
        }
        sample()
      })
    })
    const open = tab.getByRole("button", {name: "Hostels and rent", exact: true})
    const settings = tab.locator("details").filter({hasText: "Boarding settings"})
    const draft = settings.getByLabel(/Default term rent/)
    const checked = tab.getByText("Drew north · Checked out")
    async function edit() {
      await open.click()
      await checked.waitFor()
      await settings.locator("summary").click()
      await draft.fill("228")
      assert.ok(await draft.evaluate(node => node === document.activeElement))
      await tab.goto(origin + "/ready")
    }
    async function back(mode) {
      await tab.evaluate(value => {
        sessionStorage.removeItem("returnType")
        sessionStorage.setItem("returnMode", value)
      }, mode)
      await tab.goBack({waitUntil: "commit"})
      if (mode === "restricted") {
        // A restored document can reload immediately to discard the old role.
        await tab.waitForFunction(() => {
          const nav = performance.getEntriesByType("navigation")[0]
          const restored = sessionStorage.getItem("returnType")
          return restored === "navigation" || (restored === "cache" && nav?.type === "reload")
        })
      } else {
        await tab.waitForFunction(() => sessionStorage.getItem("returnType") !== null)
      }
      return tab.evaluate(() => sessionStorage.getItem("returnType"))
    }
    await tab.goto(origin + "/dashboard/operations")
    await edit()
    const unchanged = await back("unchanged")
    if (unchanged === "cache") {
      await checked.waitFor()
      assert.equal(await draft.inputValue(), "228")
      await tab.waitForFunction(node => node === document.activeElement, await draft.elementHandle(), {timeout: 3000})
      console.log("PASS Chrome retained draft and focus after native cache return")
      await tab.goto(origin + "/ready")
    } else {
      console.log("INCONCLUSIVE Chrome did not cache the unchanged form")
      await edit()
    }
    northFixture("--restrict-north")
    try {
      const restricted = await back("restricted")
      await tab.getByRole("heading", {name: "School Operations", exact: true}).waitFor()
      await tab.waitForFunction(() => !document.querySelector("dialog[open]"))
      assert.equal(await open.count(), 0)
      assert.equal(await draft.count(), 0)
      assert.equal(await checked.count(), 0)
      const workspace = await request(tab, "schools/workspace", 200)
      assert.equal(workspace.role, "registrar")
      await request(tab, "operations/boarding", 403, workspace.school.id)
      assert.equal(await tab.evaluate(() => sessionStorage.getItem("leaked")), null)
      console.log("PASS Chrome restricted history", restricted, "registrar denied, admin draft discarded")
    } finally {
      northFixture("--restore-north")
    }
  } finally {
    await tab.close()
  }
}

async function historyAfterSession(page, name, errors, endSession, chrome = false) {
  // Reuse only the disposable local cookie, in memory, so the second browser
  // observes server-side expiry or revocation even with its old cookie intact.
  // Keep Chrome's native history cache enabled. Measure actual pageshow events
  // separately from the synthetic restoration tests in tutor-browser.cjs.
  const engine = chrome
    ? await chromium.launch({channel: "chrome", headless: true, ignoreDefaultArgs: ["--disable-back-forward-cache"]})
    : await webkit.launch({headless: true})
  try {
    const context = await engine.newContext({
      ignoreHTTPSErrors: true, serviceWorkers: "block", timezoneId: "Africa/Maseru",
      viewport: {width: 390, height: 820}, isMobile: true, hasTouch: true
    })
    const cookies = (await page.context().cookies(origin)).filter(c => c.name === "__Host-tutor-school-session")
    assert.equal(cookies.length, 1)
    assert.ok(cookies[0].secure && cookies[0].httpOnly)
    await context.addCookies(cookies)
    await isolateRoutes(context, errors)
    if (chrome && name === "north") await historyWithDraft(context, errors)
    const tab = await context.newPage()
    tab.setDefaultTimeout(12000)
    tab.on("pageerror", e => errors.push(e.message))
    await tab.addInitScript(() => {
      if (location.pathname !== "/dashboard/operations") return
      // A revalidation reload can fire another pageshow before sign-in. Never
      // overwrite the first return or mistake a reload for a restored document.
      function trace(kind, event) {
        const events = JSON.parse(sessionStorage.getItem("lifecycle") || "[]")
        const nav = performance.getEntriesByType("navigation")[0]
        const reasons = nav?.notRestoredReasons?.reasons?.map(item => item.reason) || []
        events.push({kind, persisted: event.persisted, navigation: nav?.type, reasons})
        sessionStorage.setItem("lifecycle", JSON.stringify(events))
      }
      window.addEventListener("pagehide", event => trace("hide", event))
      window.addEventListener("pageshow", event => {
        if (!event.isTrusted || sessionStorage.getItem("probe") !== "armed") return
        trace("show", event)
        function checkPrivateText() {
          const content = document.body?.innerText || ""
          if (/Drew (north|south)|Stay register/.test(content)) sessionStorage.setItem("stale", "yes")
        }
        checkPrivateText()
        function sample() {
          sessionStorage.setItem("sampled", "yes")
          checkPrivateText()
          if (location.pathname === "/dashboard/operations") requestAnimationFrame(sample)
        }
        requestAnimationFrame(sample)
      })
    })
    await tab.goto(origin + "/dashboard/operations")
    await tab.getByRole("button", {name: "Hostels and rent", exact: true}).click()
    await tab.getByText("Drew " + name + " · Checked out").waitFor()
    await tab.goto(origin + "/ready")
    await tab.evaluate(() => sessionStorage.setItem("probe", "armed"))
    await endSession()
    await tab.goBack({waitUntil: "commit"})
    await requireSignIn(tab, "/dashboard/operations")
    const result = await tab.evaluate(() => ({
      events: JSON.parse(sessionStorage.getItem("lifecycle") || "[]"),
      stale: sessionStorage.getItem("stale"), sampled: sessionStorage.getItem("sampled")
    }))
    const firstShow = result.events.find(event => event.kind === "show")
    assert.ok(firstShow, "Expected a native pageshow on Back")
    assert.equal(result.sampled, "yes")
    assert.equal(result.stale, null)
    assert.ok(!/Drew (north|south)|Stay register/.test(await tab.locator("body").innerText()))
    await request(tab, "operations/boarding", 401)
    console.log(chrome ? "PASS Chrome history" : "PASS WebKit history", name, firstShow.persisted ? "cache" : "navigation", JSON.stringify(result.events),
      "Back required sign-in, old register absent")
  } finally {
    await engine.close()
  }
}

// Scope real dashboard traffic to this isolated tab, keeping the other
// workflow fixtures independent. The tab shares the local sign-in cookie.
async function appearance(context, name, sid, other, errors) {
  const tab = await context.newPage()
  tab.setDefaultTimeout(12000)
  tab.on("pageerror", error => errors.push(error.message))
  const path = "workspace/dashboard"
  const api = origin + "/api/" + path
  const school = name === "north" ? "light" : "dark"
  const personal = school === "light" ? "dark" : "light"
  try {
    await tab.route(url => url.origin === origin &&
      [api, api + "/theme", api + "/settings"].includes(url.origin + url.pathname), route => route.continue())
    await tab.goto(origin + "/ready")
    const initial = await request(tab, path + "/settings", 200, sid)
    assert.equal(initial.revision, 0)
    assert.equal(initial.school_id, sid)
    const layouts = Object.fromEntries(Object.keys(initial.layouts).map(role =>
      [role, {...initial.layouts[role], mobile: false, notifications: false}]))
    const configure = (policy, enabled) => request(tab, path + "/settings", 200, sid,
      {...policy, layouts, theme: school, personal_theme: enabled}, "PUT")
    const enabled = await configure(initial, true)
    const control = tab.getByRole("button", {name: "Appearance", exact: true})
    const option = tab.getByRole("menuitem", {name: personal === "dark" ? /^Dark/ : /^Light/})
    const palette = colour => tab.waitForFunction(value => {
      const root = document.documentElement
      return root.classList.contains(value) && root.style.colorScheme === value
    }, colour, {timeout: 5000})
    const read = () => tab.waitForResponse(r => new URL(r.url()).pathname === "/api/" + path && r.ok())
    async function verify(response, expected, allowed) {
      assert.equal(response.headers()["cache-control"], "private, no-store")
      assert.equal(response.request().headers()["x-school-id"], sid)
      const data = await response.json()
      assert.equal(data.theme, school)
      assert.equal(data.personal_theme, allowed)
      assert.equal(data.override, expected)
      await palette(expected ?? school)
      if (allowed) await tab.locator('header button[aria-label="Appearance"]:enabled').waitFor()
      else assert.equal(await control.count(), 0)
    }
    async function reload(expected, allowed = true) {
      const [result] = await Promise.all([read(), tab.reload()])
      await verify(result, expected, allowed)
    }
    async function save(expected) {
      await control.press("Enter")
      const item = expected ? option : tab.getByRole("menuitem", {name: /^School default/})
      const [saved, refreshed] = await Promise.all([
        tab.waitForResponse(r => r.url() === api + "/theme"), read(), item.press("Enter")
      ])
      assert.equal(saved.status(), 200)
      assert.deepEqual(saved.request().postDataJSON(), {school_id: sid, revision: enabled.revision, theme: expected})
      await verify(refreshed, expected, true)
    }
    const retryRead = tab.getByRole("button", {name: "Retry loading settings"})
    const closeNotice = tab.getByRole("button", {name: "Dismiss", exact: true})
    async function recoverSave(interruption) {
      const readOutage = interruption === "read outage"
      const beforeSend = interruption === "before send"
      const before = await tab.evaluate(() => performance.timeOrigin)
      const traffic = []
      const count = req => {
        if (req.url() === api + "/theme" || new URL(req.url()).pathname === "/api/" + path) {
          traffic.push(req.method())
        }
      }
      await control.press("Enter")
      const item = readOutage ? option : tab.getByRole("menuitem", {name: /^School default/})
      let committed
      if (beforeSend) {
        await tab.route(api + "/theme", route => route.abort("internetdisconnected"), {times: 1})
      } else if (!readOutage) {
        // Send exactly one write to the isolated API, then lose its confirmation.
        await tab.route(api + "/theme", async route => {
          const res = await fetchFixture(route,6000)
          committed = res.status()
          if (name === "north") return route.abort("failed")
          return route.fulfill({status: 503, json: {detail: "Confirmation unavailable"}})
        }, {times: 1})
      } else {
        await tab.route(url => url.origin + url.pathname === api,
          route => route.fulfill({status: 503, json: {detail: "Read interrupted"}}), {times: 1})
      }
      tab.on("request", count)
      const [write, result] = await Promise.all([
        tab.waitForRequest(r => r.url() === api + "/theme"),
        tab.waitForResponse(r => new URL(r.url()).pathname === "/api/" + path),
        item.press("Enter")
      ])
      assert.equal(write.headers()["x-school-id"], sid)
      assert.deepEqual(write.postDataJSON(), {
        school_id: sid, revision: enabled.revision, theme: readOutage ? personal : null
      })
      const notice = tab.getByRole("alert").filter({hasText: readOutage ? /Appearance saved/ : /Could not confirm the save/})
      await notice.waitFor()
      if (!readOutage) {
        if (beforeSend) assert.equal(await write.response(), null)
        else assert.equal(committed, 200)
        assert.equal(result.status(), 200)
        await verify(result, beforeSend ? personal : null, true)
        assert.equal(await retryRead.count(), 0)
        await closeNotice.press("Enter")
      } else {
        assert.equal((await write.response()).status(), 200)
        assert.equal(result.status(), 503)
        assert.match(await notice.innerText(), /Dashboard preferences unavailable/)
        assert.equal(await control.count(), 0)
        const [recovered] = await Promise.all([read(), retryRead.press("Enter")])
        await verify(recovered, personal, true)
        await retryRead.waitFor({state: "hidden"})
        assert.ok(await closeNotice.evaluate(el => document.activeElement === el))
        await tab.keyboard.press("Enter")
      }
      await notice.waitFor({state: "hidden"})
      assert.ok(await control.evaluate(el => document.activeElement === el))
      assert.equal(await tab.evaluate(() => performance.timeOrigin), before)
      tab.off("request", count)
      assert.deepEqual(traffic, readOutage ? ["PUT", "GET", "GET"] : ["PUT", "GET"])
      console.log("PASS preference recovery", name, interruption, "no replay, server state and keyboard focus verified")
    }
    const [first] = await Promise.all([read(), tab.goto(origin + "/dashboard/timetable")])
    await verify(first, null, true)
    await recoverSave("read outage")
    await reload(personal)
    await recoverSave("before send")
    await recoverSave("lost acknowledgement")
    await reload(null)
    await save(personal)
    if (other) {
      await request(tab, path + "/theme", 403, sid,
        {school_id: other.seed.school_id, revision: enabled.revision, theme: null}, "PUT")
    }
    // Apply a new school policy while the preference menu is already open.
    await control.press("Enter")
    const reset = tab.getByRole("menuitem", {name: /^School default/})
    await reset.waitFor()
    const disabled = await configure(enabled, false)
    const attempts = []
    const count = req => { if (req.url() === api + "/theme") attempts.push(req.method()) }
    tab.on("request", count)
    const mobile = tab.viewportSize().width < 600
    const started = await tab.evaluate(() => performance.timeOrigin)
    if (mobile) {
      // Only the first policy read fails. The rejected save and retry use FastAPI.
      await tab.route(url => url.origin + url.pathname === api,
        route => route.fulfill({status: 503, json: {detail: "Settings temporarily unavailable"}}), {times: 1})
    }
    const [stale, updated] = await Promise.all([
      tab.waitForResponse(r => r.url() === api + "/theme"),
      tab.waitForResponse(r => new URL(r.url()).pathname === "/api/" + path), reset.press("Enter")
    ])
    assert.equal(stale.status(), 409)
    const message = tab.getByRole("alert").filter({hasText: /Dashboard settings changed/})
    await message.waitFor()
    const dismiss = tab.getByRole("button", {name: "Dismiss", exact: true})
    if (mobile) {
      assert.equal(updated.status(), 503)
      const retry = tab.getByRole("button", {name: "Retry loading settings"})
      await retry.waitFor()
      assert.equal(await control.count(), 0)
      assert.match(await message.innerText(), /Dashboard preferences unavailable/)
      const [restored] = await Promise.all([read(), retry.press("Enter")])
      await verify(restored, null, false)
      await retry.waitFor({state: "hidden"})
      assert.ok(await dismiss.evaluate(node => document.activeElement === node))
      await tab.keyboard.press("Enter")
      console.log("PASS appearance retry after simulated 503, keyboard focus retained")
    } else {
      assert.equal(updated.status(), 200)
      await verify(updated, null, false)
      await dismiss.press("Enter")
    }
    assert.equal(await tab.evaluate(() => performance.timeOrigin), started)
    await message.waitFor({state: "hidden"})
    assert.ok(await tab.evaluate(() => document.activeElement?.matches("header button:enabled")))
    assert.deepEqual(attempts, ["PUT"])
    tab.off("request", count)
    console.log("PASS rejected appearance", name, "policy refreshed without a reload or duplicate save")
    await reload(null, false)
    await request(tab, path + "/theme", 403, sid,
      {school_id: sid, revision: disabled.revision, theme: null}, "PUT")
    await configure(disabled, true)
    await reload(personal)
    console.log("PASS authenticated appearance", name, school, personal, "reload, reset, stale 409, restricted 403, restored")
  } finally {
    await tab.close()
  }
}

async function exercise(browser, name, width, other) {
  // The CI certificate is valid only for this short-lived loopback server.
  const context = await browser.newContext({
    ignoreHTTPSErrors: true, serviceWorkers: "block", timezoneId: "Africa/Maseru",
    viewport: {width, height: 820}
  })
  const errors = []
  let injectedRead
  let observedOutages = 0
  const page = await context.newPage()
  page.setDefaultTimeout(12000)
  page.on("pageerror", e => errors.push(e.message))
  page.on("response", response => {
    const path = new URL(response.url()).pathname
    if (path.startsWith("/api/admissions/applicant/") && path.endsWith("/options") && !response.ok()) {
      errors.push("Applicant options returned " + response.status())
    }
    // Allow a 503 only for the exact GET intercepted by each outage scenario.
    if (response.request() === injectedRead && response.status() === 503) {
      observedOutages++
      return
    }
    if (response.status() >= 500 || (path.startsWith("/api/schools/") && !response.ok())) {
      errors.push(path + " returned " + response.status())
    }
  })
  await isolateRoutes(context, errors)

  try {
    const email = name + "@example.org"
    const signedInSchool = await schoolSignIn(page, email)
    const firstLogin = other?.firstLogin ?? performance.now()
    const cookie = (await context.cookies()).find(c => c.name === "__Host-tutor-school-session")
    assert.ok(cookie?.secure && cookie.httpOnly && cookie.sameSite === "Strict")
    const signedIn = await request(page, "auth/me", 200)
    assert.equal(signedIn.email, email)
    const workspace = await request(page, "schools/workspace", 200)
    const sid = workspace.school.id
    assert.equal(sid, signedInSchool)
    assert.equal(workspace.role, "school_admin")
    assert.equal(workspace.school.name, "Fixture " + name)
    const schools = await request(page, "schools/", 200)
    assert.deepEqual(schools.map(s => s.id), [sid])
    await appearance(context, name, sid, other, errors)
    const calendar = "rooms?day=" + day
    const empty = await request(page, calendar, 200, sid)
    assert.deepEqual(empty.rooms, [])
    assert.deepEqual(empty.bookings, [])
    const room = await request(page, "rooms/room", 200, sid,
      {school_id: sid, revision: 0, name: "Science lab", capacity: 12}, "PUT")
    const seed = {school_id: sid, room: room.id, purpose: name + " lesson", revision: 0,
      size: 10, day, starts: "08:00", ends: "09:00"}
    if (other) {
      assert.notEqual(sid, other.seed.school_id)
      await request(page, calendar, 403, other.seed.school_id)
      await request(page, "rooms/booking", 403, sid, other.seed, "PUT")
      await request(page, "rooms/booking", 404, sid, {...seed, room: other.seed.room}, "PUT")
    }
    await request(page, "rooms/booking", 200, sid, seed, "PUT")
    const button = label => page.getByRole("button", {name: label, exact: true})
    async function openDay() {
      await page.goto(origin + "/dashboard/timetable")
      await button("Rooms and bookings").click()
      await page.getByLabel("School date").fill(day)
      await page.getByText(name + " lesson · 10 attending").waitFor()
    }
    await openDay()
    await button("Book room").click()
    const dialog = page.getByRole("dialog")
    const input = label => dialog.getByLabel(label)
    await dialog.locator('select[name="room"]').selectOption(room.id)
    await input("Purpose").fill("Lab practical")
    await input("People attending").fill("13")
    await input("Start time").fill("10:00")
    await input("End time").fill("10:00")
    async function submit(status, feedback) {
      const [response] = await Promise.all([
        page.waitForResponse(r => r.url() === origin + "/api/rooms/booking" && r.request().method() === "PUT"),
        button("Save booking").click()
      ])
      assert.equal(response.request().headers()["x-school-id"], sid)
      assert.equal(response.request().headers()["x-tutor-expected-actor"], signedIn.id)
      assert.equal(response.status(), status)
      if (feedback) await dialog.getByText(feedback).waitFor()
    }
    await submit(422, "Choose a later end time using local school time.")
    await input("Start time").fill("08:59")
    await submit(422, "Attendance exceeds room capacity.")
    await input("People attending").fill("12")
    await submit(409, "Room, teacher or class already reserved.")
    assert.equal((await request(page, calendar, 200, sid)).bookings.length, 1)
    await input("Start time").fill("09:00")
    const bookingUrl = origin + "/api/rooms/booking"
    const check = button("Check calendar")
    const commits = []
    const capture = req => { if (req.url() === bookingUrl) commits.push(req.method()) }
    const interrupted = () => page.route(origin + "/api/" + calendar, route => {
      injectedRead = route.request()
      assert.equal(injectedRead.method(), "GET")
      assert.equal(injectedRead.headers()["x-school-id"], sid)
      return route.fulfill({status: 503, json: {detail: "Calendar temporarily unavailable"}})
    }, {times: 1})
    async function focused(target) {
      try {
        await page.waitForFunction(node => document.activeElement === node, await target.elementHandle(), {timeout: 4000})
      } catch (error) {
        console.error("Calendar focus mismatch", await target.evaluate(node => ({
          active: document.activeElement?.tagName, role:document.activeElement?.getAttribute("role"),
          disabled:node.matches(":disabled"), hidden:document.hidden, covered:!!document.querySelector("dialog[open]")
        })))
        throw error
      }
    }
    async function checkDay() {
      await focused(check)
      const [checked] = await Promise.all([
        page.waitForResponse(response => response.url() === origin + "/api/" + calendar),
        page.keyboard.press("Enter")
      ])
      assert.equal(checked.request().headers()["x-school-id"], sid)
      assert.equal(checked.request().headers()["cache-control"], "no-cache")
      assert.equal(checked.request().method(), "GET")
      return checked
    }
    async function rejectUnverifiedDay(headers) {
      await page.route(origin + "/api/" + calendar, route => route.fulfill({
        headers, json: {day, bookings: []}
      }), {times: 1})
      assert.equal((await checkDay()).status(), 200)
      await dialog.getByRole("status").filter({hasText: "Could not verify this calendar"}).waitFor()
      assert.ok(await input("Purpose").isDisabled())
      assert.equal(await button("Save booking").count(), 0)
      assert.deepEqual(commits, ["PUT"])
      console.log("PASS unverified calendar recovery", name, "draft locked, no second write")
    }
    page.on("request", capture)
    if (name === "north") {
      // No write reached the service. A GET must preserve the recoverable draft.
      await page.route(bookingUrl, route => route.abort("internetdisconnected"), {times: 1})
      await button("Save booking").click()
      await check.waitFor()
      assert.ok(await input("Purpose").isDisabled())
      await rejectUnverifiedDay({"X-Tutor-School-Id": sid})
      assert.equal((await (await checkDay()).json()).bookings.length, 1)
      await dialog.getByRole("status").filter({hasText: "No new reservation found"}).waitFor()
      assert.equal(await input("Purpose").inputValue(), "Lab practical")
      assert.equal(await input("Start time").inputValue(), "09:00")
      assert.ok(await input("Purpose").isEnabled())
      assert.deepEqual(commits, ["PUT"])
      commits.length = 0

      // A confirmed save followed by a read outage needs only a read retry.
      await interrupted()
      await submit(200)
      const problem = page.getByRole("status").filter({hasText: "Booking saved. Could not refresh the calendar."})
      await problem.waitFor()
      await focused(problem.getByRole("button", {name: "Retry"}))
      await page.keyboard.press("Enter")
      await page.getByRole("status").filter({hasText: "Booking saved. Calendar updated."}).waitFor()
    } else {
      // FastAPI accepts the PUT but the browser never receives its result.
      let accepted
      await page.route(bookingUrl, async route => {
        const res = await fetchFixture(route,6000)
        accepted = res.status()
        await route.abort("failed")
      }, {times: 1})
      // Reproduce the late focus fallback observed in Chrome. The real
      // booking component must restore the retry action, without a test click.
      await dialog.evaluate(container => {
        const observer = new MutationObserver(() => {
          if (![...container.querySelectorAll("button")].some(el => el.textContent === "Check calendar")) return
          observer.disconnect()
          requestAnimationFrame(() => requestAnimationFrame(() => {
            container.focus()
            container.dataset.fallback = String(document.activeElement === container)
          }))
        })
        observer.observe(container, {subtree:true, childList:true, characterData:true})
      })
      await button("Save booking").click()
      await check.waitFor()
      await page.waitForFunction(node => node.dataset.fallback === "true", await dialog.elementHandle(), {timeout:3000})
      assert.equal(accepted, 200)
      await interrupted()
      assert.equal((await checkDay()).status(), 503)
      console.log("PASS booking focus recovered after late dialog fallback")
      await dialog.getByRole("status").filter({hasText: "Could not check the calendar"}).waitFor()
      assert.ok(await input("Purpose").isDisabled())
      assert.equal(await button("Save booking").count(), 0)
      await rejectUnverifiedDay({"X-Tutor-User-Id": signedIn.id, "X-Tutor-School-Id": other.seed.school_id})
      assert.equal((await (await checkDay()).json()).bookings.length, 2)
      await page.getByRole("status").filter({hasText: "Could not confirm the save. Review the calendar"}).waitFor()
    }
    await dialog.waitFor({state: "hidden"})
    await page.getByText("Lab practical · 12 attending").waitFor()
    await focused(button("Book room"))
    assert.deepEqual(commits, ["PUT"])
    assert.equal(observedOutages, 1)
    injectedRead = undefined
    page.off("request", capture)
    console.log("PASS booking recovery", name, "calendar checks, focus restored, one submitted write without replay")

    // The server commits one settings change, but the reply and the first
    // follow-up read are lost. Neither keyboard recovery may repeat the PUT.
    const editRoom = name === "north"
    const settingsURL = origin + "/api/rooms/" + (editRoom ? "room" : "rules")
    const settingsWrites = []
    const observeSettings = req => {
      if (req.url() === settingsURL) settingsWrites.push(req.method())
    }
    page.on("request", observeSettings)
    if (editRoom) await page.getByText("Room directory (1)", {exact:true}).click()
    await button(editRoom ? "Edit room" : "Scheduling rules").click()
    const setting = input(editRoom ? "Facilities, separated by commas" : "Earliest start")
    await setting.fill(editRoom ? "Projector" : "00:00")
    let storedStatus
    await page.route(settingsURL, async route => {
      const result = await fetchFixture(route, 6000)
      storedStatus = result.status()
      await route.abort("failed")
    }, {times:1})
    const saveSettings = button(editRoom ? "Save room" : "Save rules")
    await saveSettings.click()
    await check.waitFor()
    await focused(check)
    assert.equal(storedStatus, 200)
    assert.ok(await setting.isDisabled())
    assert.equal(await saveSettings.count(), 0)
    await page.route(origin + "/api/" + calendar, route => route.abort("failed"), {times:1})
    await page.keyboard.press("Enter")
    const retrySettings = page.getByRole("status").filter({hasText:"Save status unknown."}).getByRole("button", {name:"Retry"})
    await retrySettings.waitFor()
    await focused(retrySettings)
    const [refreshed] = await Promise.all([
      page.waitForResponse(r => r.url() === origin + "/api/" + calendar),
      page.keyboard.press("Enter")
    ])
    assert.equal(refreshed.request().method(), "GET")
    assert.equal(refreshed.headers()["x-tutor-school-id"], sid)
    assert.equal(refreshed.headers()["x-tutor-user-id"], signedIn.id)
    const currentCalendar = await refreshed.json()
    if (editRoom) {
      assert.equal(currentCalendar.rooms[0].revision, 2)
      assert.deepEqual(currentCalendar.rooms[0].facilities, ["Projector"])
    } else {
      assert.equal(currentCalendar.rules.revision, 1)
      assert.equal(currentCalendar.rules.opens, "00:00:00")
    }
    const review = page.getByRole("status").filter({hasText:editRoom ? "Check Room directory" : "Check Scheduling rules"})
    await review.waitFor()
    await focused(review)
    page.off("request", observeSettings)
    assert.deepEqual(settingsWrites, ["PUT"])
    console.log("PASS scheduling recovery", name, "lost reply, failed refresh, focused review, one write")
    await openDay()
    await page.getByText("Lab practical · 12 attending").waitFor()
    const saved = await request(page, calendar, 200, sid)
    assert.deepEqual(saved.bookings.map(b => [b.purpose, b.room, b.size, b.revision]),
      [[seed.purpose, room.id, 10, 1], ["Lab practical", room.id, 12, 1]])
    // Two simultaneous submissions share the same session and free time slot.
    // Either can win. The other must see a conflict and leave no extra row.
    const attempts = await page.evaluate(async seed => {
      return Promise.all(["Race A", "Race B"].map(async purpose => {
        const response = await fetch("/api/rooms/booking", {
          method: "PUT", headers: {"content-type": "application/json", "X-School-ID": seed.school_id},
          body: JSON.stringify({...seed, purpose, starts: "10:00", ends: "11:00"})
        })
        return {purpose, status: response.status, data: await response.json()}
      }))
    }, seed)
    assert.deepEqual(attempts.map(a => a.status).sort(), [200, 409])
    const winner = attempts.find(a => a.status === 200)
    const after = await request(page, calendar, 200, sid)
    assert.equal(after.bookings.length, 3)
    assert.equal(after.bookings[2].id, winner.data.id)
    assert.equal(after.bookings[2].purpose, winner.purpose)
    console.log("PASS concurrent requests", width, name, "one 200, one 409, one saved reservation")
    const retainedId = await reviewReschedule(page, seed, signedIn.id, focused, other?.retainedId)
    if (name === "north") {
      await openDay()
      await button("Book room").click()
      await dialog.locator('select[name="room"]').selectOption(room.id)
      await input("Purpose").fill("Visible admin draft")
      await input("People attending").fill("10")
      await input("Start time").fill("15:00")
      await input("End time").fill("16:00")
      assert.equal(await page.evaluate(() => document.hidden), false)
      const writes = []
      const observe = req => { if (req.url() === bookingUrl) writes.push(req.method()) }
      page.on("request", observe)
      northFixture("--restrict-north")
      try {
        const [workspace] = await Promise.all([
          page.waitForEvent("framenavigated", frame => frame === page.mainFrame())
            .then(() => page.waitForResponse(r => r.url() === origin + "/api/schools/workspace" && r.ok())),
          button("Save booking").click()
        ])
        assert.equal((await workspace.json()).role, "registrar")
        assert.equal(await button("Save booking").count(), 0)
        assert.equal(await page.locator("input").evaluateAll(fields =>
          fields.some(field => field.value === "Visible admin draft")), false)
        assert.deepEqual(writes, [])
      } finally {
        page.off("request", observe)
        northFixture("--restore-north")
      }
      assert.deepEqual((await request(page, calendar, 200, sid)).bookings, after.bookings)
      // The permission change replaced the entire workspace. Re-enter the
      // calendar as the restored administrator before the assessment flow.
      await openDay()
      await page.getByText("Lab practical · 12 attending").waitFor()
      console.log("PASS visible booking permission change", "registrar recovered, no draft sent, same bookings")
    }
    const linked = await linkedBookings(page, seed, other?.linked, signedIn.id, focused)
    const reportScope = await attendance(browser, page, name, width, sid, other?.reportScope, req => {
      assert.equal(injectedRead, undefined)
      injectedRead = req
    })
    assert.equal(observedOutages, 2) // Calendar and leave status, one each.
    injectedRead = undefined
    const application = await admissions(page, name, width, sid, other?.application)
    const stay = await boarding(page, name, width, sid, other?.stay)
    if (name === "north") {
      await revokeWardenRoom(page, stay)
      await visiblePermissionChange(page, seed, application)
    }
    await offlineReturn(page, name)
    const background = await backgroundRegister(page, name, errors)
    const draftHistory = other ? await leaveBookingDraft(context, seed, errors) : null
    const adminHistory = other ? await leaveBookingDraft(context, seed, errors) : null
    const switched = other ? await backgroundRegister(page, name, errors) : null
    const checkReservation = other ? await leaveReservationDraft(page, errors, stay) : null
    await page.bringToFront()
    // Both browsers leave the private view before the same single expiry/logout.
    await historyAfterSession(page, name, errors, () =>
      historyAfterSession(page, name, errors, () => endSchoolSession(page, name, width, seed), true))
    await visibility(background, false)
    await requireSignIn(background, "/dashboard/operations")
    assert.equal(await background.getByText("Stay register", {exact: true}).count(), 0)
    await background.close()
    console.log("PASS background return", name, "sign-in required without pressing Refresh")
    if (switched) {
      await changedAccount(page, switched, sid, draftHistory, checkReservation)
      await changedAdministrator(page, adminHistory, firstLogin, other, reportScope)
    }
    await request(page, calendar, 401, sid)
    await onlineApplication(page, name, width, application, other?.application)
    assert.deepEqual(errors, [])
    console.log("PASS authenticated booking", width, name, "validation, overlap, adjacency, reload and session end")
    if (other) console.log("PASS cross-school read and write denial, independent same-name rooms")
    return {seed, actor:signedIn.id, reportScope, application, stay, linked, firstLogin, retainedId}
  } catch (e) {
    console.error({name, errors, cause: e.message, screen: (await page.locator("body").innerText()).slice(0, 500)})
    await context.unrouteAll({behavior: "wait"})
    throw e
  } finally {
    await context.close()
  }
}

async function main() {
  await require("./isolated-browser.cjs").verifyIsolation()
  const browser = await chromium.launch({channel: "chrome", headless: true,
    ignoreDefaultArgs: ["--disable-back-forward-cache"]})
  try {
    const first = await exercise(browser, "north", 390)
    await exercise(browser, "south", 1280, first)
  } finally {
    await browser.close()
  }
}
main().catch(error => { console.error(error); process.exitCode = 1 })
