// Exercise the actual Next build with synthetic responses. No school login or external API.
const assert = require("node:assert/strict")
const { chromium } = require("playwright-core")
const origin = "http://127.0.0.1:3217"
const id = n => "00000000-0000-4000-8000-" + String(n).padStart(12, "0")
const school = (n, name) => ({
  id: id(n), name, is_registered: true, is_active: true, category: "primary_school",
  timezone: "Africa/Maseru", currency: "LSL", locale: "en", settings_json: {}
})
const north = school(1, "North Fixture")
const south = school(2, "South Fixture")
const year = { id: id(3), name: "2027", start: "2027-01-01", end: "2027-12-31" }
const grade = { id: id(4), name: "Grade-1" }
const register = {
  id: id(5), school_id: north.id, revision: 3, name: "First intake", active: true,
  enabled: true, year, academic_year_id: year.id, grade_ids: [grade.id],
  checklist: ["School record", "Transfer letter"], min_age: null, max_age: null,
  questions: [{ label: "Prerequisite", kind: "choice", required: true,
    help: "", choices: ["Complete", "Pending"] }]
}

async function fixture(browser, width, api, exercise) {
  const context = await browser.newContext({
    viewport: {width, height: 820}, timezoneId: "Africa/Maseru", serviceWorkers: "block"
  })
  const page = await context.newPage()
  page.setDefaultTimeout(15000)
  const errors = []
  const paths = new Set()
  page.on("pageerror", error => errors.push(error.message))
  await context.routeWebSocket("**/*", socket => socket.close())
  await context.route("**/*", async route => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.origin !== origin) return route.abort()
    if (!url.pathname.startsWith("/api/")) {
      if (request.method() === "GET") return route.continue()
      errors.push("Unexpected local write " + url.pathname)
      return route.abort()
    }
    paths.add(request.method() + " " + url.pathname)
    try {
      const data = await api(url, request)
      if (data === undefined && request.method() !== "GET") {
        throw Error("Unexpected API write " + url.pathname)
      }
      await route.fulfill({json: data ?? []})
    } catch (error) {
      errors.push(error.message)
      await route.abort()
    }
  })
  try {
    await exercise(page)
    assert.deepEqual(errors, [])
  } catch (error) {
    console.error({width, paths: [...paths], errors, screen: (await page.locator("body").innerText()).slice(0, 750)})
    throw error
  } finally {
    await context.close()
  }
}

async function application(browser, width) {
  const endpoint = "/api/admissions/public/" + north.id
  let submitted = 0
  await fixture(browser, width, async (url, request) => {
    if (url.pathname.endsWith("/options")) return {portal: false}
    if (url.pathname !== endpoint) return
    if (request.method() === "GET") return {
      school: north.name, grades: [grade], year: null, enabled: false, registers: [register]
    }
    assert.equal(request.method(), "POST")
    const body = await new Response(request.postDataBuffer(), {
      headers: {"content-type": request.headers()["content-type"]}
    }).formData()
    const details = JSON.parse(body.get("details"))
    assert.equal(details.register_id, register.id)
    assert.equal(details.revision, register.revision)
    assert.equal(details.academic_year_id, year.id)
    assert.deepEqual(details.answers, ["Pending"])
    assert.equal(details.consent, true)
    assert.deepEqual(body.getAll("documents").map(file => file.name), ["record.pdf", "letter.pdf"])
    submitted++
    return {reference: id(6), status: "submitted"}
  }, async page => {
    await page.goto(origin + "/apply?school=" + north.id + "&register=" + register.id)
    const input = name => page.locator('[name="' + name + '"]')
    const button = name => page.getByRole("button", {name, exact: true})
    await input("applicant_first_name").fill("Synthetic")
    await input("applicant_last_name").fill("Learner")
    await input("date_of_birth").fill("2020-01-02")
    await input("gender").selectOption("female")
    await input("nationality").fill("Mosotho")
    await input("desired_grade_id").selectOption(grade.id)
    await button("Continue").click()
    await input("guardian_name").fill("Example Guardian")
    await input("guardian_email").fill("guardian@example.invalid")
    await input("guardian_phone").fill("50000000")
    await button("Continue").click()
    assert.equal(await input("extra0").evaluate(el => el.validity.valueMissing), true)
    await input("extra0").selectOption("Pending")
    await button("Continue").click()
    const file = name => ({name, mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 synthetic")})
    await input("documents").first().setInputFiles(file("record.pdf"))
    await button("Review application").click()
    assert.ok(await button("Review application").isVisible())
    assert.equal(submitted, 0)
    await input("documents").last().setInputFiles(file("letter.pdf"))
    await button("Review application").click()
    await button("Submit application").click()
    assert.equal(submitted, 0)
    await input("consent").check()
    await button("Submit application").click()
    await page.getByRole("heading", {name:"Application received"}).waitFor()
    assert.equal(submitted, 1)
    console.log("PASS applicant", width, "required answer, both files, consent and submission")
  })
}

async function attendance(browser, width) {
  const memberships = [north, south].map((s, i) => ({
    id: id(10 + i), school_id: s.id, school: s, role: i ? "registrar" : "school_admin",
    is_default: i === 0, is_platform_admin: false, capabilities: []
  }))
  let active = memberships[0]
  const reports = []
  const rosters = []
  await fixture(browser, width, async (url, request) => {
    const path = url.pathname
    if (path === "/api/auth/me") return {
      id: id(99), name: "Staff Fixture", username: "fixture", email: "staff@example.invalid",
      role: "school_admin", is_active: true, school_id: north.id
    }
    if (path === "/api/schools/mine") return memberships
    if (path === "/api/schools/workspace") return active
    if (path === "/api/schools/" + south.id + "/activate") {
      assert.equal(request.method(), "POST")
      active = memberships[1]
      return {ok: true}
    }
    if (path === "/api/workspace/dashboard") return {
      pins: [], widgets: [], theme: "light", audience: "admin",
      layout: {notifications: false, mobile: false, priority: [], pins_enabled: false}
    }
    const sid = active.school_id
    const room = sid === north.id ? id(20) : id(21)
    if (path.startsWith("/api/workspace/register") || path.startsWith("/api/learner-leave/")) {
      assert.equal(request.headers()["x-school-id"], sid)
      assert.equal(request.method(), "GET")
      if (path === "/api/workspace/register") {
        rosters.push(sid)
        return {year: year.id, rooms: [{id: room, name: active.school.name + " Class", capacity: 20}],
          teachers: [], subjects: [], lessons: false}
      }
      if (path === "/api/workspace/register/" + room) return []
      assert.equal(path, "/api/learner-leave/sheet")
      assert.equal(sid, north.id)
      assert.equal(url.searchParams.get("room"), room)
      reports.push(sid)
      const day = url.searchParams.get("month")
      assert.match(day, /^\d{4}-\d{2}-\d{2}$/)
      return {detail: true, dates: [day], rows: ["absent", "leave", "unmarked"].map((status,i) => ({
        id: id(30+i), name: "North pupil " + i, days: {[day]: status},
        present: 0, late: 0, excused: 0, absent: i === 0 ? 1 : 0
      }))}
    }
  }, async page => {
    await page.goto(origin + "/dashboard/students/attendance")
    const report = page.getByRole("button", {name:"Monthly report",exact:true})
    await report.click()
    const dialog = page.getByRole("dialog")
    await dialog.getByText("1 absent · 1 unmarked · 3 on register").waitFor()
    const list = dialog.locator("ul li")
    assert.equal(await list.count(), 1)
    assert.match(await list.first().textContent(), /North pupil 0/)
    await dialog.getByLabel("Show absences only").uncheck()
    assert.equal(await list.count(), 3)
    assert.match(await list.nth(1).textContent(), /Approved leave/)
    await page.keyboard.press("Escape")
    await dialog.waitFor({state:"hidden"})
    await page.getByRole("button", {name:"Switch school workspace"}).click()
    await page.getByRole("menuitem", {name:/South Fixture/}).click()
    await page.getByRole("heading", {name:"South Fixture · Class register"}).waitFor()
    await page.getByRole("button", {name:"Attendance",exact:true}).waitFor()
    assert.equal(await report.count(), 0)
    assert.equal(await page.getByText(/North pupil/).count(), 0)
    assert.ok(rosters.includes(north.id) && rosters.includes(south.id))
    assert.deepEqual(reports, [north.id])
    console.log("PASS attendance", width, "absence filter, school headers and registrar switch")
  })
}

async function main() {
  const browser = await chromium.launch({channel: "chrome", headless: true})
  try {
    for (const width of [390, 1280]) {
      await application(browser, width)
      await attendance(browser, width)
    }
  } finally {
    await browser.close()
  }
}
main().catch(error => { console.error(error); process.exitCode = 1 })
