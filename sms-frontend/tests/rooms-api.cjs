// Real local login, workspace selection and booking routes. No remote traffic.
const assert = require("node:assert/strict")
const {chromium} = require("playwright-core")
const origin = "https://127.0.0.1:3218"
const day = "2027-01-18"

async function request(page, path, status, school, body, method = "GET") {
  const result = await page.evaluate(async args => {
    const headers = {"content-type": "application/json"}
    if (args.school) headers["X-School-ID"] = args.school
    const response = await fetch("/api/" + args.path, {
      method: args.method, headers, body: JSON.stringify(args.body)
    })
    return {status: response.status, data: await response.json()}
  }, {path, school, body, method})
  assert.equal(result.status, status, method + " " + path + " returned " + result.status)
  return result.data
}

async function exercise(browser, name, width, other) {
  // The CI certificate is valid only for this short-lived loopback server.
  const context = await browser.newContext({
    ignoreHTTPSErrors: true, serviceWorkers: "block", timezoneId: "Africa/Maseru",
    viewport: {width, height: 820}
  })
  const errors = []
  const page = await context.newPage()
  page.setDefaultTimeout(12000)
  page.on("pageerror", e => errors.push(e.message))
  page.on("response", response => {
    const path = new URL(response.url()).pathname
    if (response.status() >= 500 || (path.startsWith("/api/schools/") && !response.ok())) {
      errors.push(path + " returned " + response.status())
    }
  })
  await context.routeWebSocket("**/*", socket => socket.close())
  await context.route("**/*", async route => {
    const req = route.request()
    const url = new URL(req.url())
    if (url.origin !== origin) return route.abort()
    const path = url.pathname
    if (path === "/ready" || /^\/api\/(auth|schools|rooms)(\/|$)/.test(path)) return route.continue()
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
    const response = await route.fetch({
      url: "http://127.0.0.1:3217" + path + url.search, headers: {cookie: ""}, maxRedirects: 0
    })
    await route.fulfill({response})
  })

  try {
    await page.goto(origin + "/ready")
    const email = name + "@example.org"
    await request(page, "auth/school/login", 200, null,
      {email, password: process.env.BROWSER_PASSWORD}, "POST")
    const cookie = (await context.cookies()).find(c => c.name === "__Host-tutor-school-session")
    assert.ok(cookie?.secure && cookie.httpOnly && cookie.sameSite === "Strict")
    assert.equal((await request(page, "auth/me", 200)).email, email)
    const workspace = await request(page, "schools/workspace", 200)
    const sid = workspace.school.id
    assert.equal(workspace.role, "school_admin")
    assert.equal(workspace.school.name, "Fixture " + name)
    const schools = await request(page, "schools/", 200)
    assert.deepEqual(schools.map(s => s.id), [sid])
    const calendar = "rooms?day=" + day
    const empty = await request(page, calendar, 200, sid)
    assert.deepEqual(empty.rooms, [])
    assert.deepEqual(empty.bookings, [])
    const room = await request(page, "rooms/room", 200, sid,
      {school_id: sid, revision: 0, name: "Science lab", capacity: 12}, "PUT")
    const seed = {school_id: sid, room: room.id, purpose: name + " lesson", revision: 0,
      size: 10, day, starts: "08:00", ends: "09:00"}
    if (other) {
      assert.notEqual(sid, other.school_id)
      await request(page, calendar, 403, other.school_id)
      await request(page, "rooms/booking", 403, sid, other, "PUT")
      await request(page, "rooms/booking", 404, sid, {...seed, room: other.room}, "PUT")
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
    await submit(200)
    await dialog.waitFor({state: "hidden"})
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
    await request(page, "auth/logout", 200, null, {}, "POST")
    await request(page, calendar, 401, sid)
    assert.deepEqual(errors, [])
    console.log("PASS authenticated booking", width, name, "validation, overlap, adjacency, reload and logout")
    if (other) console.log("PASS cross-school read and write denial, independent same-name rooms")
    return seed
  } catch (e) {
    console.error({name, errors, screen: (await page.locator("body").innerText()).slice(0, 500)})
    throw e
  } finally {
    await context.close()
  }
}

async function main() {
  const browser = await chromium.launch({channel: "chrome", headless: true})
  try {
    const first = await exercise(browser, "north", 390)
    await exercise(browser, "south", 1280, first)
  } finally {
    await browser.close()
  }
}
main().catch(error => { console.error(error); process.exitCode = 1 })
