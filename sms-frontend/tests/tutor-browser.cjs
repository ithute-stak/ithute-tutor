// Exercise the actual Next build with synthetic responses. No school login or external API.
const assert = require("node:assert/strict")
const { chromium, webkit } = require("playwright-core")
const {touchReturn, verifyModal} = require("./mobile-dialogs.cjs")
const readerMode = process.argv[2] === "--reader"
const origin = "http://127.0.0.1:3217"
const id = n => "00000000-0000-4000-8000-" + String(n).padStart(12, "0")
const school = (n, name) => ({
  id: id(n), name, is_registered: true, is_active: true, category: "primary_school",
  timezone: "Africa/Maseru", currency: "LSL", locale: "en", settings_json: {}
})
const device = require("./device-fixture.json")
const north = school(1, device.schools[0])
const south = school(2, device.schools[1])
const year = { id: id(3), name: "2027", start: "2027-01-01", end: "2027-12-31" }
const grade = { id: id(4), name: "Grade-1" }
const register = {
  id: id(5), school_id: north.id, revision: 3, name: "First intake", active: true,
  enabled: true, year, academic_year_id: year.id, grade_ids: [grade.id],
  checklist: [...device.applicant.documents], min_age: null, max_age: null,
  questions: [{ label: "Prerequisite", kind: "choice", required: true,
    help: "", choices: ["Complete", "Pending"] }]
}

const mobileEngines = new WeakSet()
async function fixture(browser, width, api, exercise) {
  const context = await browser.newContext({
    ...(browser.browserType() === webkit || mobileEngines.has(browser) ? {isMobile: true, hasTouch: true} : {}),
    viewport: {width, height: 820}, timezoneId: "Africa/Maseru", serviceWorkers: "block"
  })
  const page = await context.newPage()
  if (readerMode) {
    await page.bringToFront()
    // Give the desktop window actual X11 focus, as well as WebDriver focus.
    await require("./isolated-browser.cjs").focusChrome()
    await page.waitForTimeout(650)
  }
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
      if (data instanceof Response) await route.fulfill({status: data.status,
        headers:Object.fromEntries(data.headers), json: await data.json()})
      else await route.fulfill({json: data ?? []})
    } catch (error) {
      errors.push(error.message)
      await route.abort()
    }
  })
  try {
    await exercise(page)
    if (readerMode) await page.waitForTimeout(800)
    assert.deepEqual(errors, [])
  } catch (error) {
    console.error({width, paths: [...paths], errors, screen: (await page.locator("body").innerText()).slice(0, 750)})
    throw error
  } finally {
    await context.close()
  }
}

// Only speech after the marker can confirm an action. Keep the temporary
// Orca trace private and report fixed scenario labels only.
function speechProbe() {
  if (!readerMode) return async () => {}
  const fs = require("node:fs")
  const path = process.env.ORCA_TRACE
  const start = fs.statSync(path).size
  return async (scenario, ...phrases) => {
    // Replacing and verifying the file emits a burst of desktop events.
    // Orca can still be announcing the checkbox after Chrome has moved on.
    // Keep the action boundary and required phrases, allow its queue to drain.
    const registrar = ["eligibility checked","approval control","admission decision"].includes(scenario)
    const counters = {focus:0,check:0,approval:0,decision:0,defunct:0,tab:0,buttonFocus:0,ignored:0}
    const observed = []
    const deadline = performance.now() + (registrar ? 10000 : 4000)
    const remaining = new Set(phrases)
    const file = fs.openSync(path, "r")
    let offset = start, partial = "", events = 0
    const types = new Set()
    const bytes = Buffer.alloc(65536)
    try {
      while (performance.now() < deadline) {
        const size = fs.readSync(file, bytes, 0, bytes.length, offset)
        if (!size) {
          await new Promise(resolve => setTimeout(resolve, 100))
          continue
        }
        offset += size
        const lines = (partial + bytes.toString("utf8", 0, size)).split("\n")
        partial = lines.pop()
        for (const line of lines) {
          if (registrar) {
            const entry = line.toLowerCase()
            if (entry.includes("object:state-changed:focused")) counters.focus++
            if (entry.includes("object:state-changed:checked")) counters.check++
            if (entry.includes("approve")) {
              counters.approval++
              if (entry.includes("focus")) counters.buttonFocus++
              if (/ignore|skip|discard|suppress/.test(entry)) counters.ignored++
            }
            if (entry.includes("application accepted")) counters.decision++
            if (entry.includes("defunct")) counters.defunct++
            if (/\btab\b/.test(entry)) counters.tab++
          }
          const speech = line.split("SPEECH OUTPUT:")[1]?.toLowerCase()
          if (!speech) continue
          events++
          if (registrar && observed.length<24) {
            const label = ["not checked","unchecked","checked","approve","application accepted","tab","space","decision",
              "button","flagged answers","dialog","focus mode","browse mode"].find(word=>speech.includes(word))
            observed.push(label||"other")
          }
          for (const type of ["button","checked","checkbox","dialog","selected","focus mode","browse mode"]) {
            if (speech.includes(type)) types.add(type)
          }
          for (const phrase of remaining) {
            if (phrase==="checked" && /not checked|unchecked/.test(speech)) continue
            if (speech.includes(phrase)) remaining.delete(phrase)
          }
        }
        if (!remaining.size) {
          console.log("ORCA_WINDOW", start, offset, scenario)
          console.log("PASS Orca feedback", scenario)
          return
        }
      }
    } finally {
      fs.closeSync(file)
      if (registrar) console.log("ORCA_EVENT",scenario,JSON.stringify({counters,observed}))
    }
    // Only fixed test phrases, never the private speech trace.
    throw new Error("Incomplete Orca feedback for " + scenario + " after " + events +
      " speech events. Missing " + [...remaining].join(", ") + ". Event labels " + [...types].join(", "))
  }
}

async function keyboardOpen(control) {
  await control.focus()
  assert.ok(await control.evaluate(node => document.activeElement === node))
  if (readerMode) await control.page().waitForTimeout(650)
  await control.press("Enter")
}

// Sample the rendered background under the text, including the image and
// gradient in Tutor's dialog headers. Screenshots stay in memory in CI.
async function checkTextContrast(target, label) {
  await target.scrollIntoViewIfNeeded()
  const metrics = await target.evaluate(el => {
    const computed = getComputedStyle(el)
    const range = document.createRange()
    range.selectNodeContents(el)
    const box = el.getBoundingClientRect()
    const lines = Array.from(range.getClientRects(), r => ({
      x: r.left - box.left, y: r.top - box.top, w: r.width, h: r.height
    })).filter(r => r.w > 2 && r.h > 2)
    const large = parseFloat(computed.fontSize) >= (Number(computed.fontWeight) >= 700 ? 18.67 : 24)
    return {color: computed.color, lines, threshold: large ? 3 : 4.5}
  })
  assert.ok(metrics.lines.length > 0)
  const image = await target.screenshot({
    scale: "css", animations: "disabled", timeout: 5000,
    style: '[role="dialog"] *, button[aria-describedby], p[role="status"] { -webkit-text-fill-color: transparent !important; text-shadow: none !important; }'
  })
  const ratio = await target.evaluate(async (_, {encoded, color, lines}) => {
    const bytes = Uint8Array.from(atob(encoded), c => c.charCodeAt(0))
    const bitmap = await createImageBitmap(new Blob([bytes], {type: "image/png"}))
    const canvas = document.createElement("canvas")
    canvas.width = bitmap.width
    canvas.height = bitmap.height
    const ctx = canvas.getContext("2d", {willReadFrequently: true})
    ctx.drawImage(bitmap, 0, 0)
    bitmap.close()
    function luminance(x, y) {
      const rgb = ctx.getImageData(x, y, 1, 1).data.slice(0, 3)
      const linear = Array.from(rgb, c => {
        const s = c / 255
        return s <= .04045 ? s / 12.92 : ((s + .055) / 1.055) ** 2.4
      })
      return .2126 * linear[0] + .7152 * linear[1] + .0722 * linear[2]
    }
    const samples = []
    for (const line of lines) {
      for (let i = 1; i < 10; i++) {
        const x = Math.floor(line.x + line.w * i / 10)
        const y = Math.floor(line.y + line.h / 2)
        if (x >= 0 && y >= 0 && x < canvas.width && y < canvas.height) samples.push([x, y, luminance(x, y)])
      }
    }
    ctx.fillStyle = color
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    return Math.min(...samples.map(([x, y, bg]) => {
      const fg = luminance(x, y)
      return (Math.max(fg, bg) + .05) / (Math.min(fg, bg) + .05)
    }))
  }, {...metrics, encoded: image.toString("base64")})
  console.log("CONTRAST", label, target.page().viewportSize().width, ratio.toFixed(2), "minimum", metrics.threshold)
  assert.ok(Number.isFinite(ratio) && ratio >= metrics.threshold, label + " insufficient text contrast")
}

// A synthetic visual viewport supplements the layout-resize test. Observe
// the real dialog listeners and scroll position without moving the input.
async function keyboardPan(page, purpose) {
  await purpose.focus()
  const state = await purpose.evaluate(async field => {
    const dialog = field.closest('[data-branded="true"]')
    const viewport = window.visualViewport
    const keys = ["height", "offsetTop", "scale"]
    const saved = keys.map(key => Object.getOwnPropertyDescriptor(viewport, key))
    const frame = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
    async function resize(top, scale, event) {
      for (const [key, value] of Object.entries({height: 344, offsetTop: top, scale})) {
        Object.defineProperty(viewport, key, {configurable: true, value})
      }
      viewport.dispatchEvent(new Event(event))
      await frame()
      const box = dialog.getBoundingClientRect()
      const rect = field.getBoundingClientRect()
      const hit = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2)
      return {
        aligned: box.top >= top - 1 && box.bottom <= top + viewport.height + 1,
        focused: field === document.activeElement && hit === field,
        adjusted: dialog.hasAttribute("data-keyboard"),
        position: dialog.style.getPropertyValue("--visible-center")
      }
    }
    const results = []
    try {
      results.push(await resize(0, 1, "resize"))
      results.push(await resize(140, 1, "scroll"))
      results.push(await resize(140, 2, "resize"))
    } finally {
      keys.forEach((key, i) => {
        if (saved[i]) Object.defineProperty(viewport, key, saved[i])
        else delete viewport[key]
      })
      viewport.dispatchEvent(new Event("resize"))
      await frame()
    }
    return {results, restored: !dialog.hasAttribute("data-keyboard") &&
      !dialog.style.getPropertyValue("--visible-height") && document.activeElement === field}
  })
  const [open, panned, zoom] = state.results
  assert.ok(open.adjusted && open.aligned && open.focused, JSON.stringify(open))
  assert.ok(panned.adjusted && panned.aligned && panned.focused, JSON.stringify(panned))
  assert.notEqual(open.position, panned.position)
  assert.ok(!zoom.adjusted && !zoom.position && state.restored)
  console.log("PASS simulated visual keyboard, pan, zoom and restore", page.viewportSize().width)
}

async function settleTheme(page) {
  // The synthetic class toggle bypasses ThemeProvider's transition handling.
  // Measure the applied palette, never an intermediate interpolation, and
  // fail if the controls cannot settle. Do not remove or override their CSS.
  await page.waitForFunction(() => {
    document.documentElement.getBoundingClientRect()
    return !document.getAnimations().some(animation =>
      animation instanceof CSSTransition && (animation.pending || animation.playState === "running"))
  }, null, {timeout: 3000})
}

async function withDarkPalette(page, check) {
  // Exercise the same rendered content with the dark theme stylesheet. Do
  // not write a preference or assume the system theme changed on a device.
  const palette = await page.evaluate(() => {
    const root = document.documentElement
    const original = root.className
    const light = getComputedStyle(root).getPropertyValue("--background")
    root.classList.remove("light")
    root.classList.add("dark")
    return {original, light, dark: getComputedStyle(root).getPropertyValue("--background")}
  })
  try {
    assert.ok(palette.dark && palette.dark !== palette.light, "Dark palette not applied")
    await settleTheme(page)
    return await check()
  } finally {
    await page.evaluate(value => { document.documentElement.className = value }, palette.original)
    await settleTheme(page)
  }
}

async function walkDialog(page, dialog, screen) {
  // Walk past both edges of the dialog. Include native date/time subfields
  // and verify the real focus target rather than inspecting tabindex alone.
  const count = await dialog.evaluate(node => {
    const controls = [...node.querySelectorAll("input,button,summary,select,textarea,a[href],[tabindex]")]
      .filter(el => !el.matches(":disabled") && el.tabIndex >= 0 && el.getClientRects().length &&
        getComputedStyle(el).visibility === "visible")
    controls[0]?.focus()
    return controls.length
  })
  assert.ok(count > (screen === "cancel-recovery" ? 0 : 1) && count < 80, screen + " control count " + count)
  for (const key of ["Shift+Tab", "Tab"]) {
    for (let i = 0; i < count + 4; i++) {
      await page.keyboard.press(key)
      const inside = await dialog.evaluate(node => {
        const target = document.activeElement
        return node.contains(target) && !target.closest('[aria-hidden="true"],[inert]') &&
          getComputedStyle(target).visibility === "visible"
      })
      assert.ok(inside, screen + " lost visible focus on " + key + " step " + (i + 1))
    }
  }
  return count
}

async function checkDialog(page, screen) {
  const dialog = page.getByRole("dialog")
  await dialog.waitFor()
  const viewport = page.viewportSize()
  // A 320 CSS pixel layout exercises reflow at the effective width of a
  // 1280 pixel desktop at 400% zoom. It is not a physical zoom gesture.
  try {
    await page.setViewportSize({width: 320, height: 600})
    await dialog.evaluate(node => new Promise(resolve =>
      requestAnimationFrame(() => requestAnimationFrame(() => resolve(node.clientWidth)))))
    const sizes = await dialog.evaluate(node => {
      const rect = node.getBoundingClientRect()
      return {left: rect.left, right: rect.right, overflow: node.scrollWidth - node.clientWidth}
    })
    assert.ok(sizes.left >= -1 && sizes.right <= 321 && sizes.overflow <= 1,
      screen + " reflow " + JSON.stringify(sizes))
  } finally {
    await page.setViewportSize(viewport)
  }

  const heading = dialog.locator('[data-slot="dialog-brand"]').getByRole("heading")
  await checkTextContrast(heading, screen + "-title")
  const feedback = {
    attendance: "1 absent · 1 unmarked · 3 on register",
    admissions: "Flagged for review",
    booking: "Weekly period already uses this room, teacher or class."
  }[screen]
  const message = dialog.getByText(feedback)
  await checkTextContrast(message, screen + "-feedback")
  await withDarkPalette(page, async () => {
    await checkTextContrast(heading, screen + "-dark-title")
    await checkTextContrast(message, screen + "-dark-feedback")
  })
  const tree = await dialog.ariaSnapshot()
  assert.ok(tree.includes(feedback), screen + " feedback absent from the accessibility tree")
  assert.ok(tree.includes("heading") && tree.includes("dialog"), screen + " missing dialog semantics")
  const count = await walkDialog(page, dialog, screen)
  // Simulate a reduced layout viewport, without scrolling the target into
  // view on the test's behalf. A real OS keyboard still needs a device pass.
  if (viewport.width === 390 && screen === "booking") {
    const purpose = dialog.getByLabel("Purpose")
    await purpose.focus()
    const before = await purpose.inputValue()
    await keyboardPan(page, purpose)
    assert.equal(await purpose.inputValue(), before)
    try {
      await page.setViewportSize({width: 390, height: 360})
      assert.ok(await purpose.evaluate(el => document.activeElement === el))
      for (const key of ["Tab", "Shift+Tab"]) {
        await page.keyboard.press(key)
        await page.waitForFunction(() => {
          const node = document.activeElement
          if (!node?.closest('[role="dialog"]')) return false
          const box = node.getBoundingClientRect()
          const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2)
          return !!hit && node.contains(hit)
        }, null, {timeout: 2500})
      }
      assert.ok(await purpose.evaluate(el => document.activeElement === el))
      assert.equal(await purpose.inputValue(), before)
      console.log("PASS compact booking focus 390x360 forward and back, value retained")
    } finally {
      await page.setViewportSize(viewport)
    }
  }
  console.log("PASS dialog", screen, viewport.width, "320px reflow and bidirectional keyboard containment", count)
}

async function scanScreen(page, screen) {
  // The separate Orca pass lets speech settle without navigating away for
  // contrast sampling. The full Chrome pass always runs the axe gates.
  if (readerMode) {
    await page.waitForTimeout(1100)
    return
  }
  if (["attendance", "admissions", "booking"].includes(screen)) await checkDialog(page, screen)
  if (["period-fields", "cancel-recovery", "parent-leave"].includes(screen)) {
    const dialog = page.getByRole("dialog")
    const focused = await page.evaluateHandle(() => document.activeElement)
    try {
      const count = await walkDialog(page, dialog, screen)
      console.log("PASS keyboard containment", screen, page.viewportSize().width, count)
    } finally {
      await focused.evaluate(el => { if (el?.isConnected) el.focus() })
      await focused.dispose()
    }
  }
  if (!await page.evaluate(() => Boolean(window.axe))) {
    await page.addScriptTag({path: require.resolve("axe-core/axe.min.js")})
  }
  const result = await auditScreen(page, screen)
  const dark = await withDarkPalette(page, () => auditScreen(page, screen + "-dark"))
  if (screen === "receipt-retry") {
    const retry = page.getByRole("button", {name:"Check receipt status",exact:true})
    const reason = page.getByText(/^Receipt status unavailable\./)
    const contrast = async theme => {
      await checkTextContrast(reason, theme+"-reason")
      await checkTextContrast(retry, theme+"-button")
      assert.ok(await retry.evaluate(el => {
        const rect = el.getBoundingClientRect()
        return document.activeElement === el &&
          el.contains(document.elementFromPoint(rect.x+rect.width/2, rect.y+rect.height/2))
      }), "Receipt retry lost focus or is obscured")
    }
    await contrast("receipt")
    await withDarkPalette(page, () => contrast("receipt-dark"))
    assert.equal(await page.getByRole("main").count(),1)
    assert.ok(![...result.issues,...dark.issues].some(rule=>rule.rule.startsWith("landmark-")))
  }
  if (screen === "occupancy") {
    if (page.viewportSize().width >= 1024) {
      const sidebar = page.getByRole("navigation", {name: "Tutor workspace", exact: true})
      assert.ok(await sidebar.isVisible())
      assert.ok(await sidebar.getByRole("link").count() > 0)
      assert.ok(![...result.issues, ...dark.issues].some(rule => rule.rule === "region"), "Desktop content needs a landmark")
      console.log("PASS sidebar landmark", page.viewportSize().width, "named navigation, no unscoped content")
    }
    assert.ok(![...result.issues, ...dark.issues].some(rule => rule.rule === "heading-order"), "Room headings must follow the report hierarchy")
  }
}

async function auditScreen(page, screen) {
  const result = await page.evaluate(async () => {
    const {passes, violations, incomplete} = await window.axe.run(document, {elementRef: true})
    return {
      checked: passes.length,
      review: incomplete.map(rule => rule.id),
      // Group manual checks by control and region without logging form values,
      // user-visible text, IDs or selectors. Repeated rows share one entry.
      manual: incomplete.filter(rule => ["aria-hidden-focus", "color-contrast"].includes(rule.id))
        .map(rule => {
          const groups = new Map()
          for (const {element} of rule.nodes) {
            const region = element?.closest('dialog,[role="dialog"],nav,aside,header,main,footer')
            const key = [
              region?.getAttribute("role") || region?.localName || "page",
              element?.localName || "unknown",
              element?.getAttribute("role") || "native",
              element?.matches(":disabled") ? "disabled" : "default"
            ].join("/")
            groups.set(key, (groups.get(key) || 0) + 1)
          }
          return {rule: rule.id, groups: Object.fromEntries(groups)}
        }),
      // Keep incomplete ARIA checks visible without exposing names or IDs.
      references: incomplete.filter(rule=>rule.id==="aria-valid-attr-value").flatMap(rule=>
        rule.nodes.map(({element})=>({
          tag:element.tagName,expanded:element.getAttribute("aria-expanded"),
          missing:["aria-controls","aria-describedby","aria-labelledby"].filter(name=>
            element.getAttribute(name)?.split(/\s+/).some(id=>id&&!document.getElementById(id)))
        }))),
      issues: violations.map(rule => ({
        impact: rule.impact, rule: rule.id, count: rule.nodes.length, targets: rule.nodes.map(node => node.target),
        contrast: rule.id === "color-contrast" ? rule.nodes.map(node => {
          const data = node.any.find(check => check.id === "color-contrast")?.data
          return {tag: node.element?.tagName, fg: data?.fgColor, bg: data?.bgColor, ratio: data?.contrastRatio}
        }) : undefined,
        containers: [...new Set(rule.nodes.map(node =>
          node.element?.closest("aside,header,main,footer,nav,[data-sidebar]")?.tagName || "unscoped"))]
      }))
    }
  })
  assert.ok(result.checked > 0, "Accessibility scan did not run")
  // Record the full screen, including the inherited shell. Incomplete results
  // require manual review. A passing workflow alone cannot certify accessibility.
  const blocked = result.issues.some(rule => ["critical", "serious"].includes(rule.impact))
  console.log("ACCESSIBILITY", screen, page.viewportSize().width, blocked ? "BLOCKED" : "REVIEW",
    JSON.stringify(result))
  assert.ok(!blocked, screen + " has a serious or critical accessibility violation")
  if (result.review.includes("aria-hidden-focus")) {
    await verifyModal(page, screen, checkTextContrast)
  }
  return result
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

async function staff(browser, width, role, api, exercise, switchable = false, failAfterActivation = false) {
  const memberships = (switchable ? [north, south] : [north]).map((s, i) => ({
    id: id(10 + i), school_id: s.id, school: s, role: i ? "registrar" : role,
    is_default: i === 0, is_platform_admin: false, capabilities: []
  }))
  let active = memberships[0]
  await fixture(browser, width, async (url, request) => {
    const path = url.pathname
    if (path === "/api/auth/me") return {
      id: id(99), name: "Staff Fixture", username: "fixture", email: "staff@example.invalid",
      role, is_active: true, school_id: north.id
    }
    if (path === "/api/schools/mine") return memberships
    if (path === "/api/schools/workspace") return active
    if (switchable && path === "/api/schools/" + south.id + "/activate") {
      assert.equal(request.method(), "POST")
      active = memberships[1]
      if (failAfterActivation) return Response.json({detail: "Lost activation response"}, {status: 503})
      return {ok: true}
    }
    if (path === "/api/workspace/dashboard") return {
      pins: [], widgets: [], theme: "light", audience: "admin",
      layout: {notifications: false, mobile: false, priority: [], pins_enabled: false}
    }
    return api(url, request, active)
  }, exercise)
}

// Keep South active while North is revoked. Finish a stale list read
// after a newer restoration has already removed the school switcher.
async function inactiveMembershipLoss(page, width) {
  const switcher = page.getByRole("button", {name: "Switch school workspace"})
  await switcher.waitFor()
  const heading = page.getByRole("heading", {name: "South Fixture · Class register"})
  const original = await heading.elementHandle()
  const path = origin + "/api/schools/mine"
  let reads = 0
  await page.route(path, route => {
    reads++
    if (reads === 1) return route.fallback()
    if (reads === 2 || reads === 3) return route.fulfill({status: 503, json: {detail: "Offline"}})
    return route.fulfill({headers: {"X-Tutor-User-Id": id(99)}, json: [
      {id: id(11), school_id: south.id, school: south, role: "registrar", is_default: false}
    ]})
  })
  await page.evaluate(url => {
    // Delay only consumption of an already delivered, synthetic response.
    const originalFetch = window.fetch
    window.fetch = async (...args) => {
      const response = await originalFetch(...args)
      if (response.url === url) {
        window.fetch = originalFetch
        const data = await response.json()
        response.json = () => new Promise(resolve => {
          window.finishOldRead = () => resolve(data)
        })
      }
      return response
    }
  }, path)
  const restore = () => page.evaluate(() => {
    window.dispatchEvent(new PageTransitionEvent("pagehide", {persisted: true}))
    window.dispatchEvent(new PageTransitionEvent("pageshow", {persisted: true}))
  })
  await restore()
  await page.waitForFunction(() => typeof window.finishOldRead === "function", null, {timeout: 5000})
  assert.equal(await heading.isVisible(), false)
  await restore()
  const cover = page.getByRole("dialog", {name: "School session"})
  const retry = cover.getByRole("button", {name: "Try again"})
  for (const status of [503, 200]) {
    await retry.waitFor()
    assert.equal(await switcher.isVisible(), false)
    await page.waitForFunction(el => document.activeElement === el, await retry.elementHandle(), {timeout: 3000})
    const [answer] = await Promise.all([page.waitForResponse(r => r.url() === path), page.keyboard.press("Enter")])
    assert.equal(answer.status(), status)
  }
  await cover.waitFor({state: "hidden"})
  await heading.waitFor()
  assert.equal(await switcher.count(), 0)
  await page.evaluate(async () => {
    window.finishOldRead()
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
  })
  assert.equal(reads, 4)
  assert.ok(await original.evaluate(el => el.isConnected))
  assert.equal(await switcher.count(), 0)
  assert.ok(await heading.isVisible())
  console.log("PASS inactive school revoked", width, "two failed checks, keyboard retry, late list ignored, active view retained")
}

async function attendance(browser, width, backgroundSwitch = false, touch = false) {
  const reports = []
  const rosters = []
  await staff(browser, width, "school_admin", async (url, request, active) => {
    const path = url.pathname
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
      assert.equal(request.headers()["x-tutor-expected-actor"],id(99))
      return Response.json({detail: true, dates: [day], rows: device.register.statuses.map((status,i) => ({
        id: id(30+i), name: "North pupil " + i, days: {[day]: status},
        present: 0, late: 0, excused: 0, absent: i === 0 ? 1 : 0
      }))}, {headers:{"X-Tutor-User-ID":id(99), "Cache-Control":"private, no-store",
        "X-Tutor-Report-Scope":[sid,room,day.slice(0,7)].join("/")}})
    }
  }, async page => {
    await page.goto(origin + "/dashboard/students/attendance")
    const report = page.getByRole("button", {name:"Monthly report",exact:true})
    await keyboardOpen(report)
    const dialog = page.getByRole("dialog")
    await dialog.getByText("1 absent · 1 unmarked · 3 on register").waitFor()
    const list = dialog.locator("ul li")
    assert.equal(await list.count(), 1)
    assert.match(await list.first().textContent(), /North pupil 0/)
    const filter = dialog.getByLabel("Show absences only")
    if (touch) {
      await filter.tap()
      assert.equal(await filter.isChecked(),false)
      assert.equal(await list.count(),3)
      await touchReturn(page,filter,"North pupil","attendance",origin)
      assert.equal(await filter.isChecked(),false)
      assert.equal(await list.count(),3)
      await filter.tap()
      assert.equal(await list.count(),1)
      assert.match(await list.first().innerText(),/North pupil 0/)
      assert.deepEqual(reports,[north.id])
      return
    }
    await filter.focus()
    // Allow the initial dialog and checkbox description to finish before
    // measuring speech generated by the first filter change.
    if (readerMode) await page.waitForTimeout(1500)
    const visibleRows = dialog.getByRole("status").filter({hasText:/^Showing /})
    assert.equal(await visibleRows.innerText(), "Showing 1 absence.")
    assert.equal(await filter.getAttribute("aria-controls"),await dialog.getByRole("list",{name:"Absent learners"}).getAttribute("id"))
    assert.equal(await filter.getAttribute("aria-describedby"),await visibleRows.getAttribute("id"))
    const filterSpeech = speechProbe()
    await page.keyboard.press("Space")
    assert.equal(await filter.isChecked(), false)
    assert.equal(await visibleRows.innerText(), "Showing all 3 learners.")
    assert.equal(await dialog.getByRole("list",{name:"Class register"}).getByRole("listitem").count(),3)
    assert.ok(await filter.evaluate(el=>el===document.activeElement))
    await filterSpeech("attendance filter", "showing all")
    assert.equal(await list.count(), 3)
    assert.match(await list.nth(1).textContent(), /Approved leave/)
    if (!backgroundSwitch) await scanScreen(page, "attendance")
    if (backgroundSwitch) {
      // Keep the report open while a second tab changes this user's active school.
      await filter.focus()
      await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide", {persisted: true})))
      assert.equal(await list.first().isVisible(), false)
      // The retry must remain accessible even with the report's focus trap active.
      const offlineSpeech = speechProbe()
      await page.route(origin + "/api/auth/me", route => route.abort("internetdisconnected"), {times: 1})
      await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pageshow", {persisted: true})))
      const guard = page.getByRole("dialog", {name: "School session"})
      const retry = guard.getByRole("button", {name: "Try again"})
      await retry.waitFor()
      assert.equal(await page.getByText(/North pupil/).first().isVisible(), false)
      assert.ok(await retry.evaluate(node => document.activeElement === node))
      const explanation = guard.getByText(/^Could not verify your school session/)
      const description = await retry.getAttribute("aria-describedby")
      assert.ok(description && description === await explanation.getAttribute("id"))
      await scanScreen(page, "session-retry")
      await offlineSpeech("attendance offline retry", "could not verify", "try again")
      await page.keyboard.press("Enter")
      await guard.waitFor({state: "hidden"})
      await dialog.getByText("1 absent · 1 unmarked · 3 on register").waitFor()
      assert.equal(await list.count(), 3)
      assert.equal(await dialog.getByLabel("Show absences only").isChecked(), false)
      await page.waitForFunction(node => document.activeElement === node, await filter.elementHandle(), {timeout: 3000})
      console.log("PASS restored focus", width, "original attendance filter after offline retry")
      console.log("PASS restored report", width, "private retry available and absence filter preserved")

      await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide", {persisted: true})))
      const peer = await page.context().newPage()
      await peer.goto(origin + "/api/auth/me")
      const status = await peer.evaluate(async sid => (await fetch("/api/schools/" + sid + "/activate",
        {method: "POST"})).status, south.id)
      assert.equal(status, 200)
      await peer.close()
      await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pageshow", {persisted: true})))
    } else {
      await page.keyboard.press("Escape")
      await dialog.waitFor({state:"hidden"})
      await page.waitForFunction(node => document.activeElement === node, await report.elementHandle(), {timeout: 3000})
      await page.getByRole("button", {name:"Switch school workspace"}).click()
      await page.getByRole("menuitem", {name:/South Fixture/}).click()
    }
    await page.getByRole("heading", {name:"South Fixture · Class register"}).waitFor()
    await page.getByRole("button", {name:"Attendance",exact:true}).waitFor()
    assert.equal(await report.count(), 0)
    assert.equal(await page.getByText(/North pupil/).count(), 0)
    assert.ok(rosters.includes(north.id) && rosters.includes(south.id))
    assert.deepEqual(reports, [north.id])
    if (backgroundSwitch && !readerMode) await inactiveMembershipLoss(page, width)
    console.log("PASS attendance", width, backgroundSwitch ? "open report cleared on restored tab after school switch" : "absence filter, school headers and registrar switch")
  }, true)
}

async function admissionsSwitch(browser,width) {
  const root = "/api/admissions"
  const options = {school:north.name, year:null, years:[year], grades:[grade],
    checklist:["Original"], enabled:false, revision:1, registers:[register]}
  let account = id(99)
  const writes = []
  await staff(browser,width,"school_admin",async (url,req)=>{
    if (!url.pathname.startsWith(root+"/")) return
    assert.equal(req.headers()["x-school-id"],north.id)
    assert.equal(req.headers()["x-tutor-expected-actor"],account)
    const headers = {"X-Tutor-User-Id":account}
    if(req.method()==="GET"){
      if(url.pathname===root+"/intake")return Response.json(options,{headers})
      if(url.pathname===root+"/applications")return Response.json([],{headers})
      return
    }
    writes.push([req.method(),url.pathname])
    assert.equal(req.method(),"PUT")
    if(url.pathname===root+"/intake"){
      assert.deepEqual(req.postDataJSON().checklist,["Private checklist"])
      // The original operator submitted it, but the reply belongs to someone else.
      return Response.json({...options,school:"Forbidden response"},{headers:{"X-Tutor-User-Id":id(88)}})
    }
    assert.equal(url.pathname,root+"/registers")
    assert.equal(req.postDataJSON().name,"Private register")
    account=id(98)
    return Response.json({...options,school:"Forbidden response"},{headers})
  },async page=>{
    const button=name=>page.getByRole("button",{name,exact:true})
    const changed={id:id(98),name:"Other fixture",username:"other",email:"other@example.invalid",
      school_id:north.id,role:"school_admin",is_active:true}
    await page.route(origin+"/api/auth/me",r=>account===id(99)?r.fallback():r.fulfill({json:changed}))
    await page.goto(origin+"/dashboard/admissions")
    await page.getByRole("heading",{name:"Application register"}).waitFor()
    await button("Online intake").click()
    await page.getByLabel(/Required documents/).fill("Private checklist")
    await keyboardOpen(button("Save intake settings"))
    const reload=button("Reload admissions")
    await reload.waitFor()
    await page.waitForFunction(el=>document.activeElement===el,await reload.elementHandle(),{timeout:3000})
    await page.getByRole("alert").filter({hasText:"Save unconfirmed"}).waitFor()
    assert.equal(await page.getByText("Forbidden response").count(),0)
    assert.equal(await page.getByRole("dialog").count(),0)
    await Promise.all([page.waitForEvent("framenavigated", f=>f===page.mainFrame()),page.keyboard.press("Enter")])
    await page.getByRole("heading",{name:"Application register"}).waitFor()
    assert.deepEqual(writes,[["PUT",root+"/intake"]])
    await button("Admission registers").click()
    await page.getByRole("dialog").getByRole("button",{name:"Edit",exact:true}).click()
    await page.getByLabel("Register name").fill("Private register")
    await button("Preview register").click()
    const submit=button("Save register")
    await submit.waitFor()
    // Phone switches before submit. Desktop switches while awaiting the response.
    if(width===390)account=id(98)
    await Promise.all([page.waitForEvent("framenavigated",f=>f===page.mainFrame()),keyboardOpen(submit)])
    await page.getByRole("heading",{name:"Application register"}).waitFor()
    assert.equal(await page.getByRole("dialog").count(),0)
    assert.equal(await page.getByText(/Private register|Forbidden response|Register saved/).count(),0)
    assert.deepEqual(writes,width===390?[["PUT",root+"/intake"]]:[["PUT",root+"/intake"],["PUT",root+"/registers"]])
    console.log("PASS admission settings account switch",width,"wrong response hidden, no replay, private draft cleared")
  })
}

// Compare the document representation with Chromium's exposed accessibility
// nodes. Never print the tree, including in failed assertions.
async function checkRecoveryTree(page, stage) {
  const session = stage !== "calendar"
  const action = session ? "Try again" : "Check calendar"
  const reason = session ? "Could not verify your school session" : "Could not confirm the change"
  const privateReview = /Private review draft|Synthetic Learner|Review note|Approve/i
  const waiting = stage === "checking"
  const tree = await page.locator("body").ariaSnapshot()
  if (session) {
    assert.ok(tree.includes("School session"), "Session dialog missing from the document")
    assert.ok(!privateReview.test(tree), "Covered review exposed in document")
  } else {
    assert.ok(!tree.includes("Confirm cancellation"), "Stale cancellation control in document")
  }
  if (!waiting) assert.ok(tree.includes(action) && tree.includes(reason), "Missing retry or explanation")
  if (page.context().browser().browserType().name() !== "chromium") return

  const cdp = await page.context().newCDPSession(page)
  try {
    const {nodes} = await cdp.send("Accessibility.getFullAXTree")
    const shown = nodes.filter(node => !node.ignored)
    const named = (role, name) => shown.filter(node =>
      node.role?.value === role && node.name?.value === name)
    if (session) {
      assert.equal(named("dialog", "School session").length, 1)
      assert.ok(!shown.some(node => [node.name, node.value, node.description]
        .some(item => privateReview.test(item?.value ?? ""))), "Covered review exposed in Chromium")
    } else {
      assert.equal(named("button", "Confirm cancellation").length, 0)
    }
    const buttons = named("button", action)
    assert.equal(buttons.length, waiting ? 0 : 1)
    if (!waiting) {
      assert.ok(buttons[0].description?.value?.includes(reason), "Accessible description missing")
      assert.ok(buttons[0].properties?.some(p => p.name === "focused" && p.value.value === true),
        "Recovery action missing exposed focus")
    }
    console.log("PASS Chromium accessibility tree", stage, page.viewportSize().width)
  } finally {
    await cdp.detach()
  }
}

// Hold a decoded response beyond the session deadline. Simulate both a
// running timer and a suspended tab whose wall clock advanced first.
async function delayedReview(page, change, approve, note, writes) {
  const running = change === "timeout"
  await page.evaluate(endpoint => {
    const original = window.fetch
    window.fetch = async (...args) => {
      const response = await original(...args)
      if (response.url === endpoint) {
        window.fetch = original
        const data = await response.json()
        response.json = () => new Promise(resolve => {
          window.finishDelayedReview = () => resolve(data)
        })
      }
      return response
    }
  }, origin + (running ? "/api/schools/workspace" : "/api/auth/me"))
  await keyboardOpen(approve)
  await page.waitForFunction(() => !!window.finishDelayedReview, null, {timeout:4000})
  const guard = page.getByRole("dialog", {name:"School session"})
  const retry = guard.getByRole("button", {name:"Try again"})
  await checkRecoveryTree(page, "checking")
  const finish = () => page.evaluate(() => window.finishDelayedReview())
  if (running) {
    await page.clock.fastForward(10001)
    // The retry must be usable even if the stalled body never finishes.
    await retry.waitFor({timeout:3000})
  } else {
    await page.clock.setSystemTime(new Date(await page.evaluate(() => Date.now() + 10001)))
    await finish()
    await retry.waitFor({timeout:3000})
  }
  assert.ok(await retry.evaluate(el => el === document.activeElement))
  assert.equal(await page.getByLabel(/Review note/).isVisible(), false)
  assert.deepEqual(writes, [])
  for (const key of ["Shift+Tab", "Tab", "Escape"]) {
    await page.keyboard.press(key)
    assert.ok(await retry.evaluate(el => el === document.activeElement))
  }
  await checkRecoveryTree(page, "retry")
  await page.keyboard.press("Enter")
  await guard.waitFor({state:"hidden"})
  if (running) await finish()
  try {
    await page.waitForFunction(el => el === document.activeElement && !el.matches(":disabled"),
      await approve.elementHandle(), {timeout:3000, polling:25})
  } catch (error) {
    console.error("Review recovery", change, await approve.evaluate(el => ({
      disabled: el.matches(":disabled"), focused: el === document.activeElement,
      activeTag: document.activeElement?.tagName, sameDialog: el.closest('[role="dialog"]')?.contains(document.activeElement),
      coverOpen: !!document.querySelector("dialog[open]"), hidden: document.hidden
    })))
    throw error
  }
  // A transient focus before the modal and fieldset settle is insufficient.
  await page.waitForTimeout(400)
  assert.ok(await approve.evaluate(el => el === document.activeElement && !el.matches(":disabled")))
  assert.ok(await page.getByRole("checkbox", {name: /I reviewed the flagged answers/}).isChecked())
  assert.equal(await note.inputValue(), "Private review draft")
  assert.deepEqual(writes, [])
  console.log("PASS delayed approval", page.context().browser().browserType().name(), change,
    "late response ignored, retry restored draft and focus, no decision")
}

// After an interrupted approval the same browser may have a new actor or
// school. Intercept only the retry response, then observe a fresh bootstrap.
async function changedReview(page, change, writes) {
  const delayed = change === "timeout" || change === "suspended"
  if (delayed) await page.clock.install()
  const applicant = page.getByRole("button", {name: /Synthetic Learner/})
  await page.goto(origin + "/dashboard/admissions")
  await applicant.click()
  const review = page.getByRole("dialog")
  const note = review.getByLabel(/Review note/)
  await note.fill("Private review draft")
  await review.getByRole("checkbox", {name: /I reviewed the flagged answers/}).check()
  const approve = review.getByRole("button", {name: "Approve", exact: true})
  if (delayed) return delayedReview(page, change, approve, note, writes)
  const identity = origin + "/api/auth/me"
  const scope = origin + "/api/schools/workspace"
  await page.route(identity, r => r.abort("internetdisconnected"), {times: 1})
  await keyboardOpen(approve)
  const retry = page.getByRole("dialog", {name:"School session"}).getByRole("button", {name:"Try again"})
  await retry.waitFor({timeout: 4500})
  assert.equal(await page.getByLabel(/Review note/).isVisible(), false)
  assert.deepEqual(writes, [])
  const endpoint = change === "expired" ? identity : scope
  const response = change === "expired" ? {status:401, json:{detail:"Expired"}} : {
    headers: {"X-Tutor-User-Id": change === "account" ? id(98) : id(99)},
    json: {school: change === "school" ? south : north, role: change === "role" ? "teacher" : "registrar",
      is_platform_admin:false, capabilities:[]}
  }
  await page.route(endpoint, r => r.fulfill(response), {times:1})
  const [reply] = await Promise.all([
    page.waitForResponse(endpoint, {timeout:5000}),
    page.waitForEvent("framenavigated", {predicate:f=>f===page.mainFrame(), timeout:8000}),
    page.keyboard.press("Enter")
  ])
  assert.equal(reply.status(), response.status || 200)
  await applicant.waitFor()
  assert.equal(await page.getByRole("dialog").count(), 0)
  assert.equal(await page.evaluate(() => Array.from(document.querySelectorAll("input,textarea"))
    .some(el => el.value === "Private review draft")), false)
  assert.deepEqual(writes, [])
  console.log("PASS interrupted approval simulation", page.context().browser().browserType().name(), change,
    "workspace reloaded, old review discarded, no write")
}

async function review(browser, width, change = null) {
  const root = "/api/admissions"
  const app = {
    id: id(6), status: "under_review", applicant_first_name: device.applicant.first, applicant_last_name: device.applicant.last,
    desired_grade_id: grade.id, date_of_birth: "2020-01-02", guardian_name: "Example Guardian",
    intake: {register_name: register.name, academic_year: year.name, definition: register,
      answers: ["Pending"], review_questions: [0], source: "online"}
  }
  const files = root + "/file/" + app.id
  const record = {id: id(7), label: "School record", kind: "pdf", status: "verified"}
  const letter = {id: id(8), label: "Transfer letter", kind: "pdf", status: "rejected", reason: "Unreadable"}
  if (change) Object.assign(letter, {status:"verified", reason:""})
  const writes = []
  await staff(browser, width, "registrar", async (url, request) => {
    const path = url.pathname
    if (!path.startsWith(root + "/")) return
    assert.equal(request.headers()["x-school-id"], north.id)
    if (request.method() === "GET") {
      const owned = data => {
        assert.equal(request.headers()["x-tutor-expected-actor"], id(99))
        return Response.json(data, {headers: {"X-Tutor-User-Id":id(99)}})
      }
      if (path === root + "/intake") return owned({school: north.name, grades: [grade], registers: [register]})
      if (path === root + "/applications") return owned([app])
      if (path === root + "/placement/" + app.id) return owned({year: year.name, rooms: []})
      if (path === files) return owned([record, letter])
      return
    }
    writes.push(request.method() + " " + path)
    if (path.startsWith(files + "/")) assert.equal(request.headers()["x-tutor-expected-reviewer"], id(99))
    if (path === files + "/" + id(8)) {
      assert.equal(request.method(), "POST")
      const form = await new Response(request.postDataBuffer(), {
        headers: {"content-type": request.headers()["content-type"]}
      }).formData()
      assert.equal(form.get("document").name, "replacement.pdf")
      Object.assign(letter, {id: id(9), status: "pending", reason: ""})
      return {status: letter.status, id: letter.id}
    }
    assert.equal(request.method(), "PUT")
    if (path === files + "/" + id(9)) {
      assert.equal(letter.status, "pending")
      assert.equal(request.postDataJSON().status, "verified")
      assert.equal(request.postDataJSON().expected_status, "pending")
      letter.status = "verified"
      return {status: letter.status}
    }
    assert.equal(path, root + "/applications/" + app.id + "/decision")
    assert.equal(letter.status, "verified")
    assert.deepEqual(request.postDataJSON(), {status: "accepted", expected_reviewer: id(99), expected_status: "under_review",
      reviewed_document_ids: [id(7), id(9)], eligibility_reviewed: true, verified_guardian: false})
    app.status = "accepted"
    return app
  }, async page => {
    if (change === "touch") {
      await page.goto(origin + "/dashboard/admissions")
      await page.getByRole("button",{name:/Synthetic Learner/}).tap()
      const dialog = page.getByRole("dialog")
      const note = dialog.getByLabel(/Review note/)
      const flag = dialog.getByRole("checkbox",{name:/I reviewed the flagged answers/})
      await note.fill("Private review draft")
      await flag.tap()
      assert.ok(await flag.isChecked())
      await touchReturn(page,note,"Private review draft","admissions",origin)
      assert.equal(await note.inputValue(),"Private review draft")
      assert.ok(await flag.isChecked())
      await flag.tap()
      assert.ok(await dialog.getByRole("button",{name:"Approve",exact:true}).isDisabled())
      assert.deepEqual(writes,[])
      return
    }
    if (change) return changedReview(page, change, writes)
    const applicant = page.getByRole("button", {name: /Synthetic Learner/})
    if (!readerMode && width === 390) {
      const retry = page.getByRole("button",{name:"Reload admissions",exact:true})
      const attempts = []
      page.on("download", () => attempts.push("download"))
      const recover = async () => {
        await retry.waitFor()
        assert.equal(await retry.getAttribute("aria-describedby"), "admission-account")
        await page.waitForFunction(el=>el===document.activeElement,await retry.elementHandle(),{timeout:3000})
        assert.equal(await page.getByText(/Synthetic Learner|Example Guardian/).count(),0)
        assert.equal(await page.getByRole("dialog").count(),0)
        assert.deepEqual(writes,[])
        await Promise.all([page.waitForEvent("framenavigated",f=>f===page.mainFrame()),page.keyboard.press("Enter")])
        await applicant.waitFor()
      }
      await page.route(origin+root+"/applications", r=>r.fulfill({json:[app]}),{times:1})
      await page.goto(origin + "/dashboard/admissions")
      await recover()
      const headers = {"X-Tutor-User-Id":id(88)}
      await page.route(origin+files, r=>r.fulfill({headers,json:[record,letter]}),{times:1})
      await applicant.click()
      await recover()
      await page.route(origin+files+"/"+record.id,r=>r.fulfill({headers,body:"%PDF-1.4 synthetic"}),{times:1})
      await applicant.click()
      await page.getByRole("dialog").getByRole("button",{name:"Documents",exact:true}).click()
      await page.getByRole("button",{name:"Download",exact:true}).first().click()
      await recover()
      assert.deepEqual(attempts,[])
      console.log("PASS admissions missing identity, changed document owner and download denied, keyboard recovery")
    } else await page.goto(origin + "/dashboard/admissions")
    const search = page.getByLabel("Search applications")
    await search.fill("Synthetic")
    await page.getByLabel("Application status").selectOption("under_review")
    await keyboardOpen(applicant)
    const dialog = page.getByRole("dialog")
    await dialog.getByText("Flagged for review").waitFor()
    await page.keyboard.press("Escape")
    await dialog.waitFor({state: "hidden"})
    await page.waitForFunction(node => document.activeElement === node, await applicant.elementHandle(), {timeout: 3000})
    assert.deepEqual(writes, [])
    await page.keyboard.press("Enter")
    const button = name => dialog.getByRole("button", {name, exact: true})
    const flag = dialog.getByRole("checkbox", {name: /I reviewed the flagged answers/})
    await dialog.getByText("Flagged for review").waitFor()
    await scanScreen(page, "admissions")
    const approval = dialog.getByRole("group",{name:"Application decision",exact:true})
      .getByRole("button",{name:"Approve",exact:true})
    async function checkHint(message) {
      const hint = await approval.evaluate(el=>document.getElementById(el.getAttribute("aria-describedby"))?.innerText)
      assert.equal(hint,message)
    }
    await flag.focus()
    if (readerMode) await page.waitForTimeout(750)
    await page.keyboard.press("Space")
    assert.ok(await flag.isChecked())
    assert.ok(await approval.isDisabled())
    await checkHint("Verify all supporting documents first.")
    await button("Documents").click()
    await dialog.getByLabel("Upload replacement").setInputFiles({
      name: "replacement.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 synthetic")
    })
    await dialog.getByText("Transfer letter · pending", {exact: true}).waitFor()
    assert.equal(await dialog.getByLabel("Upload replacement").count(), 0)
    await button("Decision").click()
    assert.ok(await button("Approve").isDisabled())
    assert.equal(await flag.isChecked(), false)
    await button("Documents").click()
    await button("Verify").last().click()
    await dialog.getByText("Transfer letter · verified", {exact: true}).waitFor()
    await keyboardOpen(button("Decision"))
    assert.ok(await approval.isDisabled())
    await checkHint("Check the flagged answers and confirm eligibility first.")
    // Tab across the task controls instead of jumping over the replaced
    // document panel. The checkbox must be reachable before any save.
    for (let step=0;step<6 && !await flag.evaluate(el=>el===document.activeElement);step++) {
      await page.keyboard.press("Tab")
      if (readerMode) await page.waitForTimeout(350)
    }
    assert.ok(await flag.evaluate(el=>el===document.activeElement))
    if (readerMode) await page.waitForTimeout(750)
    const checkedSpeech = speechProbe()
    await page.keyboard.press("Space")
    assert.ok(await flag.isChecked())
    assert.ok(await approval.isEnabled())
    await checkHint("Acceptance and placement are separate steps.")
    // A checked DOM node does not establish that Orca has processed the
    // change. Do not advance until the reader confirms the new state.
    await checkedSpeech("eligibility checked","checked")
    if (readerMode) await page.waitForTimeout(500)
    assert.ok(await flag.evaluate(el=>el===document.activeElement))
    const readySpeech = speechProbe()
    // Keep the same keyboard source from the checkbox through Enter.
    // The help text deliberately contains neither required speech phrase.
    await page.keyboard.press("Tab")
    await page.waitForFunction(el=>el===document.activeElement,await approval.elementHandle(),{timeout:3000})
    // Observe the reader on the replacement panel before activating it.
    // A focus announcement must never satisfy the decision result check.
    await readySpeech("approval control","approve")
    if (readerMode) await page.waitForTimeout(650)
    // Send exactly one Enter to the focused browser control. A desktop
    // Return can be consumed by the reader before reaching the web page.
    assert.ok(await approval.evaluate(el=>el===document.activeElement && !el.disabled))
    const decisionSpeech = speechProbe()
    await page.keyboard.press("Enter")
    const result = dialog.getByRole("status",{name:"Application accepted.",exact:true})
    await result.waitFor()
    assert.equal(await result.getAttribute("aria-live"),"polite")
    await page.waitForFunction(el=>el===document.activeElement,await result.elementHandle(),{timeout:3000})
    if (readerMode) await page.waitForTimeout(1200)
    await decisionSpeech("admission decision", "application accepted")
    await button("Placement and guardian").click()
    await dialog.getByText(/Otherwise contact a school administrator/).waitFor()
    assert.equal(await button("Enrol & link guardian").count(), 0)
    await page.keyboard.press("Escape")
    await dialog.waitFor({state: "hidden"})
    await page.waitForFunction(node => document.activeElement === node, await search.elementHandle(), {timeout: 3000})
    assert.equal(await applicant.count(), 0)
    assert.equal(await search.inputValue(), "Synthetic")
    assert.equal(await page.getByLabel("Application status").inputValue(), "under_review")
    console.log("PASS admissions focus", width, "applicant after dismissal, search after filtered approval")
    assert.deepEqual(writes, ["POST " + files + "/" + id(8), "PUT " + files + "/" + id(9),
      "PUT " + root + "/applications/" + app.id + "/decision"])
    console.log("PASS admissions review", width, "replacement ID, document and eligibility gates, registrar scope")
  })
}

async function occupancy(browser, width, touch = false) {
  const today = "2027-01-15"
  const occupancy = [
    {id: id(40), campus: "", hostel: "West", room: "A, 1", beds: 3, occupied: 1, reserved: 0, available: 1, held: 1, conflicts: 0},
    {id: id(41), campus: "", hostel: "East", room: "B", beds: 1, occupied: 0, reserved: 0, available: 1, held: 0, conflicts: 0},
    {id: id(42), campus: "Annex", hostel: "West", room: "C", beds: 1, occupied: 0, reserved: 1, available: 0, held: 0, conflicts: 0}
  ]
  const rooms = occupancy.map(({id, campus, hostel, room, beds, held}) => ({
    id, campus, hostel, room, active: true, revision: 1,
    beds: beds === 3 ? ["A", "B", "C"] : ["A"], holds: held ? ["C"] : []
  }))
  let attempts = 0
  let departed = false
  let interrupt = false
  let resumeRead
  const pendingRead = new Promise(resolve => { resumeRead = resolve })
  await staff(browser, width, "hostel_master", async (url, request) => {
    if (url.pathname === "/api/operations/boarding/stays/" + id(50)) {
      assert.equal(request.method(), "POST")
      assert.equal(request.headers()["x-school-id"], north.id)
      assert.deepEqual(request.postDataJSON(), {school_id: north.id, action: "check_out", policy_revision: 3, expected_actor: id(99)})
      assert.equal(departed, false)
      if (++attempts === 1) return Response.json({detail: "Refresh the stay before checkout."}, {status: 409})
      departed = true
      interrupt = true
      Object.assign(occupancy[0], {occupied: 0, available: 2})
      return {id: id(50)}
    }
    if (url.pathname !== "/api/operations/boarding") return
    assert.equal(request.method(), "GET")
    assert.equal(request.headers()["x-school-id"], north.id)
    if (interrupt) {
      interrupt = false
      return Response.json({detail: "Register temporarily unavailable."}, {status: 503})
    }
    if (departed) await pendingRead
    assert.equal(request.headers()["x-tutor-expected-actor"],id(99))
    return Response.json({
      today, occupancy, rooms, currency: "LSL", finance: false, manage: false, operate: true, can_bill: false,
      policy: {enabled: true, revision: 3, billing: "estimate", rent: "0.00", allow_wardens: true},
      summary: {capacity: 4, occupied: departed ? 0 : 1, available: departed ? 3 : 2, held: 1, reserved: 1, conflicts: 0},
      students: [], wardens: {}, terms: [],
      stays: [0, 2].map(i => ({
        id: id(50+i), room_id: rooms[i].id, name: i ? "Private learner " + i : device.boarding.learner, term: "First",
        hostel: "West", room: rooms[i].room, bed: "A", status: i ? "reserved" : departed ? "departed" : "in_house", checked_out: !i && departed ? today : null,
        arrival: today, departure: "2027-01-22", estimate: "0.00", currency: "LSL"
      }))
    },{headers:{"X-Tutor-User-Id":id(99)}})
  }, async page => {
    await page.goto(origin + "/dashboard/operations")
    const sections = page.getByRole("group", {name:"School operations", exact:true})
    const boardingTab = sections.getByRole("button", {name:"Hostels and rent", exact:true})
    assert.equal(await boardingTab.getAttribute("aria-pressed"), "false")
    await boardingTab.click()
    await page.getByText(/Private learner 0/).waitFor()
    assert.equal(await boardingTab.getAttribute("aria-pressed"), "true")
    assert.equal(await sections.getByRole("button", {pressed:true}).count(), 1)
    const properties = await sections.getByRole("button").evaluateAll(buttons =>
      buttons.flatMap(el => getComputedStyle(el).transitionProperty.split(/,\s*/)))
    assert.ok(properties.length && !properties.some(p => /^(all|color|background|background-color)$/.test(p)))
    console.log("PASS operations contrast switch", width, "one pressed button, no interpolated text or background")
    assert.equal(await page.getByText("Boarding settings", {exact: true}).count(), 0)
    assert.equal(await page.getByText("Export rent CSV", {exact: true}).count(), 0)
    const report = page.locator("details").filter({hasText: "Occupancy by room"})
    await keyboardOpen(report.locator("summary"))
    await report.getByText("1 of 5 beds occupied · 20.00%").waitFor()
    assert.equal(await report.getByRole("heading", {level: 3}).count(), await report.locator("article").count())
    await scanScreen(page, "occupancy")
    if (readerMode) {
      await report.getByRole("combobox", {name: /^Campus/}).focus()
      await page.waitForTimeout(800)
    }
    await report.getByRole("combobox", {name: /^Campus/}).selectOption({label: "No campus assigned"})
    await report.getByText("1 of 4 beds occupied · 25.00%").waitFor()
    await report.getByRole("combobox", {name: /^Hostel/}).selectOption({label: "West"})
    await report.getByText("1 of 3 beds occupied · 33.33%").waitFor()
    assert.equal(await report.locator("article").count(), 1)
    let exportChecks = 0
    await page.route(origin + "/api/operations/boarding/access", route => {
      assert.equal(route.request().headers()["x-tutor-expected-actor"],id(99))
      exportChecks++
      return route.fulfill({headers: {"X-Tutor-User-Id": id(99)}, json: {
        school_id: north.id, enabled: true, can_bill: false, assigned_rooms: rooms.map(r => r.id).sort()
      }})
    })
    if (touch) {
      page.once("dialog", d => d.accept())
      await page.getByRole("button",{name:"Check out",exact:true}).tap()
      const problem = page.getByRole("status",{name:"Refresh the stay before checkout.",exact:true})
      await problem.waitFor()
      const refresh = page.getByRole("button",{name:"Refresh",exact:true})
      await touchReturn(page,refresh,"Private learner","checkout",origin)
      assert.equal(await refresh.getAttribute("aria-describedby"),await problem.getAttribute("id"))
      await report.getByText("1 of 3 beds occupied · 33.33%").waitFor()
      await refresh.tap()
      await problem.waitFor({state:"hidden"})
      assert.equal(attempts,1)
      assert.equal(departed,false)
      assert.ok(exportChecks>0)
      return
    }
    const [file] = await Promise.all([
      page.waitForEvent("download"),
      report.getByRole("button", {name: "Export filtered CSV without names"}).click()
    ])
    assert.equal(exportChecks, 1)
    assert.equal(file.suggestedFilename(), "room-occupancy-" + today + ".csv")
    const csv = await require("node:stream/consumers").text(await file.createReadStream())
    assert.deepEqual(csv.split(/\r?\n/), [
      '"Date","Campus","Hostel","Room","Beds","Occupied","Reserved only","Available","Maintenance","Handovers","Occupancy (%)"',
      '"2027-01-15","","West","A, 1","3","1","0","1","1","0","33.33"'
    ])
    console.log("PASS occupancy", width, "warden controls, campus and hostel filters, exact nameless CSV")

    const checkout = page.getByRole("button", {name: "Check out", exact: true})
    page.once("dialog", d => d.dismiss())
    await keyboardOpen(checkout)
    assert.equal(attempts, 0)
    const conflictSpeech = speechProbe()
    page.once("dialog", d => d.accept())
    await keyboardOpen(checkout)
    const instruction = "Refresh the stay before checkout."
    const conflict = page.getByRole("status", {name:instruction, exact:true}).filter({hasText:instruction})
    await conflict.waitFor()
    await page.waitForFunction(el => document.activeElement === el, await conflict.elementHandle(), {timeout: 3000})
    await conflictSpeech("checkout conflict", "refresh the stay")
    assert.equal(attempts, 1)
    assert.equal(departed, false)
    await report.getByText("1 of 3 beds occupied · 33.33%").waitFor()
    const refresh = page.getByRole("button", {name: "Refresh", exact: true})
    assert.equal(await refresh.getAttribute("aria-describedby"), await conflict.getAttribute("id"))
    await keyboardOpen(refresh)
    await conflict.waitFor({state:"hidden"})
    assert.equal(await refresh.getAttribute("aria-describedby"), null)
    await page.waitForFunction(el => !el.disabled, await checkout.elementHandle(), {timeout: 3000})
    page.once("dialog", d => d.accept())
    await keyboardOpen(checkout)
    const retry = page.getByRole("button", {name: "Reload", exact: true})
    await retry.waitFor()
    await page.waitForFunction(el => document.activeElement === el, await retry.elementHandle(), {timeout: 3000})
    await page.getByRole("status").filter({hasText: "Checkout saved. Could not refresh the register."}).waitFor()
    assert.equal(await checkout.count(), 0)
    if (readerMode) {
      await page.waitForTimeout(1100)
      // Locate the recovery interval without reading or publishing the speech trace.
      console.log("ORCA_RELOAD_BEGIN", require("node:fs").statSync(process.env.ORCA_TRACE).size)
    }
    const live = await page.locator("#boarding-load").elementHandle()
    let recoveredSpeech
    try {
      await page.keyboard.press("Enter")
      await page.getByRole("status").filter({hasText: "Refreshing stay register…"}).waitFor()
      assert.ok(await retry.isDisabled())
      assert.equal(await page.getByText("Checked out. Stay register updated.").count(), 0)
      assert.equal(attempts, 2)
    } finally {
      // Do not credit anything spoken before the verified register arrives.
      recoveredSpeech = speechProbe()
      resumeRead()
    }
    const result = page.getByRole("heading", {name: "Private learner 0 · Checked out"})
    await result.waitFor()
    await page.waitForFunction(el => document.activeElement === el, await result.elementHandle(), {timeout: 3000})
    assert.equal(await checkout.count(), 0)
    assert.equal(attempts, 2)
    await page.getByRole("status").filter({hasText: "Checked out. Stay register updated."}).waitFor()
    assert.ok(await live.evaluate(el => el === document.getElementById("boarding-load") && el.isConnected))
    assert.equal(await result.getAttribute("aria-describedby"), "boarding-load")
    assert.equal(await page.locator('[aria-describedby="boarding-load"]').count(), 1)
    await page.getByRole("status", {name:"Checked out. Stay register updated.",exact:true}).waitFor()
    await recoveredSpeech("checkout recovery", "checked out")
    if (readerMode) {
      await page.waitForTimeout(2200)
      console.log("ORCA_RELOAD_END", require("node:fs").statSync(process.env.ORCA_TRACE).size)
    }
    console.log("PASS checkout recovery", width, "cancel, conflict, saved once, read-only reload and focus on checked-out stay")
  })
}

// Exercise an account change after /auth/me, before /schools/workspace.
// Both synthetic accounts have identical permissions in the same school.
async function sameRoleReturn(page, width, withActor) {
  const button = name => page.getByRole("button", {name, exact: true})
  await button("Book room").click()
  const draft = page.getByRole("dialog").getByLabel("Purpose")
  await draft.fill("First account draft")
  // A transition can still be in progress when the browser freezes the page.
  // Check synchronously, without letting a Playwright round trip hide a flash.
  const masked = await draft.evaluate(field => {
    const save = [...document.querySelectorAll("button")].find(el => el.textContent.trim() === "Save booking")
    if (!save) throw new Error("Missing save control")
    const fields = [field, save]
    for (const el of fields) el.style.transition = "all 4s"
    const states = () => fields.map(el => getComputedStyle(el).visibility)
    const before = states()
    window.dispatchEvent(new PageTransitionEvent("pagehide", {persisted: true}))
    return [before, states()]
  })
  assert.deepEqual(masked, [["visible", "visible"], ["hidden", "hidden"]])
  console.log("PASS synchronous session lock", width, "transitioning draft and save control")
  assert.equal(await draft.isVisible(), false)
  let switched = false
  let oldReads = 0
  let freshReads = 0
  await page.route(origin + "/api/auth/me", async route => {
    if (!switched) {
      oldReads++
      return route.fallback()
    }
    freshReads++
    await route.fulfill({json: {id: id(98), name: "Second staff fixture", username: "second",
      email: "second@example.invalid", is_active: true, role: "school_admin", school_id: north.id}})
  })
  await page.route(origin + "/api/schools/workspace", async route => {
    switched = true
    await route.fulfill({
      headers: withActor ? {"X-Tutor-User-Id": id(98)} : {},
      json: {id: id(11), school: north, school_id: north.id, role: "school_admin",
        is_default: true, is_platform_admin: false, capabilities: []}
    })
  })
  await Promise.all([
    page.waitForEvent("framenavigated", frame => frame === page.mainFrame()),
    page.evaluate(() => {
      function sample() {
        const leaked = [...document.querySelectorAll("input,textarea")].some(el =>
          el.value === "First account draft" && el.getClientRects().length &&
          getComputedStyle(el).visibility === "visible")
        if (leaked) sessionStorage.setItem("oldDraft", "visible")
        requestAnimationFrame(sample)
      }
      sample()
      window.dispatchEvent(new PageTransitionEvent("pageshow", {persisted: true}))
    })
  ])
  await button("Rooms and bookings").waitFor()
  assert.ok(oldReads > 0 && switched && freshReads > 0)
  assert.equal(await page.evaluate(() => sessionStorage.getItem("oldDraft")), null)
  assert.equal(await page.evaluate(() => [...document.querySelectorAll("input,textarea")]
    .some(el => el.value === "First account draft")), false)
  assert.equal(await button("Save booking").count(), 0)
  console.log("PASS same-role account switch", width, withActor ? "workspace actor" : "legacy recheck",
    "old draft remained masked and was removed")
}

// Keep the tab visible throughout. The second account has the same role,
// capabilities and school, so only the verified actor distinguishes it.
async function visibleBookingSwitch(browser, width) {
  const writes = []
  const room = {id:id(60), name:"Science lab", capacity:12, facilities:[], revision:1}
  const calendar = {day:"2027-01-18", rooms:[room], bookings:[], interviews:[], assessments:[],
    changes:[], rules:{closed_days:[]}, holiday:null, unconfirmed:[], lessons:[]}
  const identity = {"X-Tutor-User-Id":id(99),"X-Tutor-School-Id":north.id}
  let headers = width===390 ? {"X-Tutor-School-Id":north.id} : {...identity,"X-Tutor-School-Id":south.id}
  await staff(browser, width, "school_admin", async (url, request) => {
    if (url.pathname !== "/api/rooms") return
    assert.equal(request.headers()["x-tutor-expected-actor"], id(99))
    return Response.json(calendar, {headers})
  }, async page => {
    const button = name => page.getByRole("button", {name, exact:true})
    await page.goto(origin + "/dashboard/timetable")
    await button("Rooms and bookings").click()
    const blocked=page.getByRole("status").filter({hasText:"Could not verify this calendar"})
    await blocked.waitFor()
    assert.equal(await button("Book room").count(),0)
    headers = identity
    const retryCalendar=blocked.getByRole("button",{name:"Retry",exact:true})
    await retryCalendar.press("Enter")
    const date=page.getByLabel("School date")
    await date.waitFor()
    // The stub returns Jan 18 even for a Jan 19 request. Both IDs match.
    await date.fill("2027-01-19")
    await blocked.waitFor()
    assert.equal(await button("Book room").count(),0)
    calendar.day = "2027-01-19"
    await retryCalendar.press("Enter")
    await button("Book room").click()
    console.log("PASS calendar identity required",width,browser.browserType().name(),"unverified identity and wrong day withheld, scoped retry")
    const dialog = page.getByRole("dialog")
    await dialog.locator('select[name="room"]').selectOption(room.id)
    await dialog.getByLabel("Purpose").fill("Unsaved account draft")
    await dialog.getByLabel("People attending").fill("4")
    await dialog.getByLabel("Start time").fill("10:00")
    await dialog.getByLabel("End time").fill("11:00")
    assert.equal(await page.evaluate(() => document.hidden), false)
    page.on("request", r => {
      if (r.method() !== "GET" && r.url().startsWith(origin + "/api/")) writes.push(new URL(r.url()).pathname)
    })
    // No automatic submit after recovering the original session.
    const me = origin + "/api/auth/me"
    await page.route(me, route => route.abort("internetdisconnected"), {times:1})
    const save = button("Save booking")
    await keyboardOpen(save)
    const retry = button("Try again")
    await retry.waitFor()
    assert.equal(await page.locator('input[name="purpose"]').isVisible(), false)
    await page.waitForFunction(el => document.activeElement === el, await retry.elementHandle(), {timeout:3000})
    await page.keyboard.press("Enter")
    await save.waitFor()
    await page.waitForFunction(el => document.activeElement === el, await save.elementHandle(), {timeout:3000})
    assert.equal(await dialog.getByLabel("Purpose").inputValue(), "Unsaved account draft")
    assert.deepEqual(writes, [])

    // The phone switches before verification, the desktop during it.
    let switched = width === 390
    let changedReads = 0
    await page.route(me, route => {
      if (!switched) return route.fallback()
      changedReads++
      return route.fulfill({json:{id:id(98), username:"second", email:"second@example.invalid",
        name:"Second fixture", role:"school_admin", school_id:north.id, is_active:true}})
    })
    await page.route(origin + "/api/schools/workspace", route => {
      switched = true
      return route.fulfill({headers:{"X-Tutor-User-Id":id(98)}, json:{id:id(11), school_id:north.id,
        school:north, role:"school_admin", is_default:true, is_platform_admin:false, capabilities:[]}})
    })
    await Promise.all([page.waitForEvent("framenavigated", f => f === page.mainFrame()), page.keyboard.press("Enter")])
    await button("Rooms and bookings").waitFor()
    assert.ok(changedReads > 0)
    assert.equal(await save.count(), 0)
    assert.equal(await page.locator("input").evaluateAll(fields => fields.some(el => el.value === "Unsaved account draft")), false)
    assert.deepEqual(writes, [])
    console.log("PASS visible booking switch", browser.browserType().name(), width,
      "offline retry retained values and focus, same-role account change discarded form, no writes")
  })
}

async function booking(browser, width, touch = false) {
  const day = device.room.day
  const room = {id: id(60), name: device.room.name, capacity: device.room.capacity, facilities: [], revision: 1}
  const bookings = []
  const conflict = "Weekly period already uses this room, teacher or class."
  const attempts = []
  const movedDay = device.room.movedDay
  const checks = []
  let cancellations = 0
  await staff(browser, width, "school_admin", async (url, request) => {
    if (!url.pathname.startsWith("/api/rooms")) return
    assert.equal(request.headers()["x-school-id"], north.id)
    if (url.pathname === "/api/rooms") {
      assert.equal(request.method(), "GET")
      const date = url.searchParams.get("day") || day
      const review = url.searchParams.get("review_booking")
      let state
      if (review) {
        assert.equal(review,id(63))
        assert.equal(request.headers()["x-tutor-expected-actor"],id(99))
        assert.equal(request.headers()["cache-control"],"no-cache")
        checks.push(date)
        // The first reply lacks review metadata. Do not present the empty old
        // date as a confirmed cancellation. The next read locates the edit.
        if (checks.length>1) state = {id:review,day:bookings[0]?.day??null,revision:bookings[0]?.revision??null}
      } else if (bookings.length) assert.equal(date, day)
      return Response.json({day:date, rooms:[room], bookings:bookings.filter(row=>row.day===date),
        review_booking:state, interviews:[], assessments:[], changes:[],
        rules: {closed_days: []}, holiday: null, unconfirmed: [],
        lessons: date===day?[{period: id(61), assignment: id(62), room: room.name, starts: "08:00:00", ends: "09:00:00"}]:[]},
        {headers:{"X-Tutor-User-Id":id(99),"X-Tutor-School-Id":north.id}})
    }
    if (url.pathname === "/api/rooms/cancel") {
      assert.equal(request.method(),"POST")
      assert.equal(request.headers()["x-tutor-expected-actor"],id(99))
      cancellations++
      assert.deepEqual(request.postDataJSON(),{school_id:north.id,id:id(63),revision:cancellations})
      if (cancellations===1) {
        bookings[0]={...bookings[0],day:movedDay,revision:2}
        return Response.json({detail:"Reservation changed. Refresh and try again."},{status:409})
      }
      bookings.length = 0
      return Response.json({detail:"Synthetic lost acknowledgement"}, {status:503})
    }
    assert.equal(url.pathname, "/api/rooms/booking")
    assert.equal(request.headers()["x-tutor-expected-actor"], id(99))
    assert.equal(request.method(), "PUT")
    const body = request.postDataJSON()
    assert.deepEqual(body, {school_id: north.id, room: room.id, size: "12", assignment: null,
      purpose: "Lab practical", day, starts: attempts.length ? "09:00" : "08:59", ends: "10:00", revision: 0})
    attempts.push(body.starts)
    if (body.starts === "08:59") return Response.json({detail: conflict}, {status: 409})
    bookings.push({...body, id: id(63), name: room.name, size: 12, revision: 1})
    return {id: id(63)}
  }, async page => {
    const button = name => page.getByRole("button", {name, exact: true})
    await page.goto(origin + "/dashboard/timetable")
    await button("Rooms and bookings").click()
    await page.getByText("Weekly period", {exact: true}).waitFor()
    if (!readerMode && !touch) {
      async function verifyLabel(scope, name) {
        const field = scope.getByLabel(name,{exact:true})
        await scope.locator("label").filter({hasText:new RegExp("^"+name+"$")}).click()
        assert.ok(await field.evaluate(el=>el===document.activeElement),name+" label did not focus control")
      }
      await verifyLabel(page,"Term")
      const trigger = button("Add period")
      await trigger.waitFor()
      const handle = await trigger.elementHandle()
      assert.equal(await trigger.getAttribute("aria-expanded"),"false")
      assert.equal(await trigger.getAttribute("aria-controls"),null)
      await keyboardOpen(trigger)
      const editor = page.getByRole("dialog")
      await editor.waitFor()
      // The dialog hides the opener from the accessibility tree while open.
      // Keep its handle to verify the live relationship in the DOM.
      const targetId = await editor.getAttribute("id")
      assert.ok(targetId)
      assert.equal(await handle.getAttribute("aria-expanded"),"true")
      assert.equal(await handle.getAttribute("aria-controls"),targetId)
      for (const name of ["Teaching assignment","Day","Start","End","Room"]) await verifyLabel(editor,name)
      await scanScreen(page,"period-fields")
      await page.keyboard.press("Escape")
      await editor.waitFor({state:"hidden"})
      await page.waitForFunction(el=>document.activeElement===el,handle,{timeout:3000})
      assert.equal(await trigger.getAttribute("aria-expanded"),"false")
      assert.equal(await trigger.getAttribute("aria-controls"),null)
      assert.equal(await page.evaluate(id=>!!document.getElementById(id),targetId),false)
      console.log("PASS timetable labels",width,"term and five period fields, live dialog link and focus return")
    }
    const book = button("Book room")
    if (touch) await book.tap()
    else await keyboardOpen(book)
    const dialog = page.getByRole("dialog")
    await dialog.waitFor()
    if (!touch) {
      await page.keyboard.press("Escape")
      await dialog.waitFor({state: "hidden"})
      await page.waitForFunction(node => document.activeElement === node, await book.elementHandle(), {timeout: 3000})
      assert.deepEqual(attempts, [])
      await page.keyboard.press("Enter")
    }
    await dialog.locator('select[name="room"]').selectOption(room.id)
    await dialog.getByLabel("Purpose").fill("Lab practical")
    await dialog.getByLabel("People attending").fill("12")
    await dialog.getByLabel("Start time").fill("08:59")
    await dialog.getByLabel("End time").fill("10:00")
    const bookingSpeech = speechProbe()
    if (touch) await button("Save booking").tap()
    else await keyboardOpen(button("Save booking"))
    const rejected = dialog.getByRole("status", {name:conflict, exact:true})
    await rejected.waitFor()
    await page.waitForFunction(el => document.activeElement === el, await rejected.elementHandle(), {timeout:3000})
    assert.equal(await dialog.getByLabel("Start time").inputValue(), "08:59")
    assert.equal(await dialog.getByLabel("Purpose").inputValue(), "Lab practical")
    if (touch) {
      const purpose = dialog.getByLabel("Purpose")
      await touchReturn(page,purpose,"Lab practical","room conflict",origin)
      assert.equal(await purpose.inputValue(),"Lab practical")
      assert.equal(await dialog.getByLabel("Start time").inputValue(),"08:59")
      assert.ok(await rejected.isVisible())
      assert.deepEqual(attempts,["08:59"])
      await dialog.getByLabel("Start time").fill("09:00")
      await button("Save booking").tap()
      await page.getByText("Lab practical · 12 attending").waitFor()
      assert.deepEqual(attempts,["08:59","09:00"])
      return
    }
    await scanScreen(page, "booking")
    await bookingSpeech("booking conflict", "weekly period already uses")
    await dialog.getByLabel("Start time").fill("09:00")
    await button("Save booking").click()
    await page.getByText("Lab practical · 12 attending").waitFor()
    assert.deepEqual(attempts, ["08:59", "09:00"])
    assert.equal(await button("Reschedule").count(), 1)
    await page.waitForFunction(node => document.activeElement === node, await book.elementHandle(), {timeout: 3000})
    assert.ok(await book.isVisible())
    console.log("PASS booking focus", width, "Escape and successful save returned focus, conflict exposed as status")
    console.log("PASS room booking", width, "weekly conflict feedback, retry, adjacent booking and reload")

    await keyboardOpen(button("Cancel booking"))
    const confirm = button("Confirm cancellation")
    await confirm.waitFor()
    await keyboardOpen(confirm)
    const check = button("Check calendar")
    await check.waitFor()
    await page.waitForFunction(node=>document.activeElement===node,await check.elementHandle(),{timeout:3500})
    await page.keyboard.press("Enter")
    const retry = button("Retry")
    await retry.waitFor()
    await page.waitForFunction(node=>document.activeElement===node,await retry.elementHandle(),{timeout:3500})
    assert.deepEqual(checks,[day])
    assert.equal(await button("Cancel booking").count(),0)
    const movedSpeech = speechProbe()
    await keyboardOpen(retry)
    const moved = page.getByRole("status").filter({hasText:"The booking has changed."})
    await moved.waitFor()
    await page.waitForFunction(node=>document.activeElement===node,await moved.elementHandle(),{timeout:3500})
    assert.ok((await moved.innerText()).includes(movedDay))
    assert.equal(await page.getByLabel("School date").inputValue(),movedDay)
    assert.deepEqual(checks,[day,day,movedDay])
    assert.equal(cancellations,1)
    await scanScreen(page,"booking-revision")
    await movedSpeech("booking revision","booking has changed","before cancelling again")
    console.log("PASS cancellation revision",width,"unverified calendar refused, moved booking focused without another write")

    await keyboardOpen(button("Cancel booking"))
    await confirm.waitFor()
    const warningSpeech = speechProbe()
    await keyboardOpen(confirm)
    await check.waitFor()
    await page.waitForFunction(node=>document.activeElement===node,await check.elementHandle(),{timeout:3500})
    assert.match(await check.evaluate(node=>document.getElementById(node.getAttribute("aria-describedby")).textContent),
      /Could not confirm the change/)
    assert.equal(await confirm.count(),0)
    await checkRecoveryTree(page, "calendar")
    await scanScreen(page,"cancel-recovery")
    await warningSpeech("cancellation recovery","could not confirm the change","check calendar")
    const currentSpeech = speechProbe()
    await page.keyboard.press("Enter")
    const current = page.getByRole("status",{name:"The booking is no longer listed on this date.",exact:true})
    await current.waitFor()
    await page.waitForFunction(node=>document.activeElement===node,await current.elementHandle(),{timeout:3500})
    await currentSpeech("cancellation result","no longer listed")
    assert.equal(await button("Cancel booking").count(),0)
    assert.deepEqual(checks,[day,day,movedDay,movedDay])
    assert.equal(cancellations,2)
    console.log("PASS keyboard cancellation",width,"described retry, current state focused, one request per explicit confirmation")
    if (!readerMode) {
      await sameRoleReturn(page, width, width === 390)
      assert.deepEqual(attempts, ["08:59", "09:00"])
    }
  })
}

// Interrupt a focused school menu with a workspace change in a peer tab.
// Simulate a denial before a change and an unavailable response after a change.
// The user must be able to check the session without replaying either POST.
async function uncertainSwitch(browser, width) {
  await staff(browser, width, "school_admin", async (url, request, active) => {
    if (url.pathname === "/api/workspace/register") {
      assert.equal(request.headers()["x-school-id"], active.school_id)
      return {year: year.id, rooms: [], teachers: [], subjects: [], lessons: false}
    }
  }, async page => {
    const path = origin + "/api/schools/" + south.id + "/activate"
    const attempts = []
    page.on("request", request => {
      if (request.url() === path) attempts.push(request.method())
    })
    const primary = page.getByRole("heading", {name: "North Fixture · Class register"})
    const secondary = page.getByRole("heading", {name: "South Fixture · Class register"})
    const cover = page.getByRole("dialog", {name: "School session"})
    async function select() {
      await keyboardOpen(page.getByRole("button", {name: "Switch school workspace"}))
      await page.getByRole("menuitem", {name: /South Fixture/}).press("Enter")
    }
    async function confirm(label) {
      const button = cover.getByRole("button", {name: label})
      await button.waitFor({timeout: 5000})
      await page.waitForFunction(el => document.activeElement === el, await button.elementHandle(), {timeout: 3000})
      assert.equal(await primary.isVisible(), false)
      assert.equal(await secondary.isVisible(), false)
      await page.keyboard.press("Enter")
    }

    await page.goto(origin + "/dashboard/students/attendance")
    await primary.waitFor()
    const original = await primary.elementHandle()
    let capture
    const denied = new Promise((resolve, reject) => {
      capture = resolve
      AbortSignal.timeout(5000).addEventListener("abort", () => reject(Error("Missing activation request")))
    })
    await page.route(path, route => { capture(route) }, {times: 1})
    const [held] = await Promise.all([denied, select()])
    await cover.waitFor({timeout: 5000})
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")))
    assert.equal(await primary.isVisible(), false)
    assert.ok(await cover.isVisible())
    await held.fulfill({status: 403, json: {detail: "Change denied"}})
    await page.route(origin + "/api/auth/me", route => route.abort("internetdisconnected"), {times: 1})
    await confirm("Check active school")
    await confirm("Try again")
    await primary.waitFor()
    assert.ok(await original.evaluate(el => el.isConnected))
    assert.ok(await page.getByRole("button", {name: "Switch school workspace"})
      .evaluate(el => document.activeElement === el))
    assert.deepEqual(attempts, ["POST"])

    // This time the fixture changes its active membership before returning 503.
    const [response] = await Promise.all([page.waitForResponse(r => r.url() === path), select()])
    assert.equal(response.status(), 503)
    await confirm("Check active school")
    await secondary.waitFor()
    assert.equal(await primary.count(), 0)
    assert.deepEqual(attempts, ["POST", "POST"])
    console.log("PASS uncertain switch", width, "403, offline retry, retained view, committed 503, no replay")
  }, true, true)
}

async function openSchoolMenu(browser, width) {
  await staff(browser, width, "school_admin", async (url, request, active) => {
    if (url.pathname === "/api/workspace/register") {
      assert.equal(request.headers()["x-school-id"], active.school_id)
      return {year: year.id, rooms: [], teachers: [], subjects: [], lessons: false}
    }
  }, async page => {
    const switcher = page.getByRole("button", {name: "Switch school workspace"})
    // Leave a save in flight while the user opens the school switcher.
    const preferences = origin + "/api/workspace/dashboard"
    const saves = []
    await page.route(url => url.origin + url.pathname === preferences, route => route.fulfill({json: {
      pins: [], widgets: [], theme: "light", personal_theme: true, revision: 7, audience: "admin",
      layout: {notifications: false, mobile: false, priority: [], pins_enabled: false}
    }}), {times: 1})
    await page.route(preferences + "/theme", route => { saves.push(route) })
    const activations = []
    page.on("request", request => {
      if (request.url().endsWith("/activate")) activations.push(request.method())
    })
    await page.goto(origin + "/dashboard/students/attendance")
    await page.getByRole("heading", {name: "North Fixture · Class register"}).waitFor()
    const appearance = page.getByRole("button", {name: "Appearance", exact: true})
    await keyboardOpen(appearance)
    await page.getByRole("menuitem", {name: /^Dark/}).press("Enter")
    await page.waitForSelector('header button[aria-label="Appearance"]:disabled', {timeout: 4000})
    await page.getByRole("menu").waitFor({state: "hidden"})
    await keyboardOpen(switcher)
    const target = page.getByRole("menuitem", {name: /South Fixture/})
    await target.focus()
    await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide", {persisted: true})))
    assert.equal(await target.isVisible(), false)
    const peer = await page.context().newPage()
    try {
      peer.setDefaultTimeout(8000)
      await peer.goto(origin + "/api/auth/me")
      const code = await peer.evaluate(async value => (await fetch("/api/schools/" + value + "/activate",
        {method: "POST"})).status, south.id)
      assert.equal(code, 200)
    } finally {
      await peer.close()
    }
    await page.route(origin + "/api/auth/me", route => route.abort("internetdisconnected"), {times: 1})
    await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pageshow", {persisted: true})))
    const retry = page.getByRole("dialog", {name:"School session"}).getByRole("button", {name:"Try again"})
    await retry.waitFor({timeout: 5000})
    await page.waitForFunction(el => document.activeElement === el, await retry.elementHandle(), {timeout: 3000})
    assert.equal(await target.isVisible(), false)
    assert.equal(saves.length, 1)
    const pending = saves[0].request()
    assert.equal(pending.method(), "PUT")
    assert.equal(pending.headers()["x-school-id"], north.id)
    assert.deepEqual(pending.postDataJSON(), {school_id: north.id, revision: 7, theme: "dark"})
    await saves[0].fulfill({status: 409, json: {detail: "North settings changed"}})
    const stale = page.locator('header [role="alert"]').filter({hasText: "North settings changed"})
    await stale.waitFor({state: "attached", timeout: 5000})
    assert.equal(await stale.isVisible(), false)
    assert.ok(await retry.evaluate(el => el === document.activeElement))
    await page.keyboard.press("Enter")
    await page.getByRole("heading", {name: "South Fixture · Class register"}).waitFor()
    assert.equal(await page.getByRole("menu").count(), 0)
    assert.deepEqual(activations, [])
    assert.equal(await stale.count(), 0)
    assert.equal(await appearance.count(), 0)
    assert.equal(saves.length, 1)
    console.log("PASS delayed appearance", width, "old policy error concealed, no save replay after switch")
    await keyboardOpen(switcher)
    await page.getByRole("menuitem", {name: /North Fixture/}).waitFor()
    await page.keyboard.press("Escape")
    await page.waitForFunction(el => document.activeElement === el, await switcher.elementHandle(), {timeout: 3000})
    console.log("PASS open school menu", width, "peer switch, offline retry, no stale activation, focus restored")
  }, true)
}

// The warden keeps the same account, role and school throughout this exercise.
async function wardenAccess(browser, width) {
  const base = "/api/operations/boarding"
  const room = {id: id(50), campus: "Hill", hostel: "West", room: "Suite", active: true,
    beds: ["A"], holds: [], revision: 1}
  let assigned = true
  let reads = 0
  await staff(browser, width, "hostel_master", async (url, req) => {
    if (url.pathname !== base) return
    assert.equal(req.headers()["x-school-id"], north.id)
    assert.equal(req.method(), "GET")
    assert.equal(req.headers()["x-tutor-expected-actor"],id(99))
    return Response.json({
      today: "2027-01-15", currency: "LSL", manage: false, operate: true, finance: false,
      can_bill: false, policy: {enabled: true, billing: "estimate", allow_wardens: true},
      rooms: assigned ? [room] : [], occupancy: assigned ? [{...room, beds: 1, held: 0,
        available: 0, occupied: 1, reserved: 0, conflicts: 0}] : [],
      summary: {capacity: +assigned, occupied: +assigned, available: 0, reserved: 0, held: 0, conflicts: 0},
      terms: [], students: [], wardens: {},
      stays: assigned ? [{id: id(51), room_id: room.id, name: "Warden fixture", term: "First",
        room: "Suite", hostel: "West", bed: "A", status: "in_house", checked_in: "2027-01-10",
        departure: "2027-01-18", currency: "LSL", estimate: "0.00"}] : []
    },{headers:{"X-Tutor-User-Id":id(99)}})
  }, async page => {
    if (width === 1280) await page.clock.install()
    const url = origin + base + "/access"
    await page.route(url, route => {
      assert.equal(route.request().headers()["x-tutor-expected-actor"],id(99))
      reads++
      if (width === 390 && reads === 1) return route.abort("internetdisconnected")
      return route.fulfill({headers: {"X-Tutor-User-Id": id(99), "Cache-Control": "private, no-store"},
        json: {school_id: north.id, enabled: true, can_bill: false, assigned_rooms: assigned ? [room.id] : []}})
    })
    const open = page.getByRole("button", {name: "Hostels and rent", exact: true})
    const record = page.getByRole("heading", {name: "Warden fixture · Checked in"})
    const restore = () => page.evaluate(() => {
      window.dispatchEvent(new PageTransitionEvent("pagehide", {persisted: true}))
      window.dispatchEvent(new PageTransitionEvent("pageshow", {persisted: true}))
    })
    await page.goto(origin + "/dashboard/operations")
    // Withhold the response identity once, then send a different identity.
    // Neither response may populate the register or enable exports.
    const reload = page.locator('button[aria-describedby="boarding-load"]').filter({hasText:"Reload"})
    for(const headers of [{},{"X-Tutor-User-Id":id(88)}]) {
      await page.route(origin+base,route=>route.fulfill({headers,json:{
        policy:{enabled:false,billing:"estimate"},manage:true,operate:true,can_bill:false
      }}),{times:1})
      const refreshed=page.waitForResponse(origin+base)
      if(!Object.keys(headers).length) await open.click()
      else await reload.press("Enter")
      await refreshed
      await reload.waitFor()
      await page.waitForFunction(el=>!el.disabled,await reload.elementHandle(),{timeout:3000})
      await page.getByText(/Could not verify the boarding account/).waitFor()
      assert.equal(await page.getByText("Boarding settings",{exact:true}).count(),0)
      assert.equal(await page.getByRole("button",{name:/Export bed list/}).count(),0)
    }
    await reload.press("Enter")
    await record.waitFor()
    console.log("PASS boarding identity missing and mismatched, verified retry",width)
    const old = await record.elementHandle()
    await record.focus()
    const cover = page.getByRole("dialog", {name: "School session"})
    if (width === 390) {
      await restore()
      const retry = cover.getByRole("button", {name: "Try again"})
      await retry.waitFor({timeout: 5000})
      assert.equal(await record.isVisible(), false)
      await page.waitForFunction(el => document.activeElement === el, await retry.elementHandle(), {timeout: 3000})
      await page.keyboard.press("Enter")
    } else {
      await restore()
    }
    await record.waitFor()
    assert.ok(await old.evaluate(el => el.isConnected && document.activeElement === el))
    assert.equal(reads, width === 390 ? 2 : 1)
    const downloads = []
    page.on("download", file => downloads.push(file.suggestedFilename()))
    const exportNames = page.getByRole("button", {name: "Export bed list with names"})
    // An interrupted permission read must not download a previously visible list,
    // even when a subsequent keyboard retry succeeds.
    await page.route(url, route => route.abort("internetdisconnected"), {times: 1})
    await exportNames.click()
    const again = cover.getByRole("button", {name: "Try again"})
    await again.waitFor({timeout: 5000})
    assert.equal(await record.isVisible(), false)
    await again.press("Enter")
    await record.waitFor()
    assert.deepEqual(downloads, [])
    assigned = false
    // Cover periodic revalidation, history restoration and a click after revocation.
    await Promise.all([
      page.waitForEvent("framenavigated", {predicate: frame => frame === page.mainFrame(), timeout: 8000}),
      width === 1280 ? page.clock.fastForward(60001) :
        browser.browserType() === webkit ? exportNames.click() : restore()
    ])
    await open.click()
    await page.getByText("No rooms available to this account.").waitFor()
    assert.equal(await record.count(), 0)
    assert.equal(await page.getByRole("button", {name: "Check out", exact: true}).count(), 0)
    assert.equal(await page.getByRole("button", {name: "Export bed list with names"}).count(), 0)
    assert.equal(await page.getByText("Export filtered CSV without names").count(), 0)
    assert.ok(!(await page.locator("body").innerText()).includes("Warden fixture"))
    assert.deepEqual(downloads, [])
    console.log("PASS warden access", width, "unchanged identity, focus restored, revoked room and actions cleared")
  })
}

async function guardianDocuments(browser,width) {
  const first=id(80), second=id(81), invoice=id(82)
  const profile=(student_id,name)=>({
    student_id,name,year:"2027",currency:"LSL",attendance_days:[],assignments:[],schedule:[],reports:[],
    statement:{balance:"0",payments:[],invoices:[{number:"Synthetic copy",year:"2027",pdf_id:invoice,
      status:"paid",due:"2027-01-04",billed:"0",paid:"0",balance:"0"}]}
  })
  let children=[profile(first,"First Learner"),profile(second,"Second Learner")]
  const headers={"X-Tutor-User-Id":id(99),"Cache-Control":"private, no-store"}
  const events=[]
  await staff(browser,width,"parent",async (url,req)=>{
    if(url.pathname==="/api/portal/me")return Response.json({portal:"parent",children,scheduled:[]},{headers})
    if(url.pathname==="/api/portal/family/access"){
      events.push("verify")
      return Response.json({school_id:north.id,active:children.map(c=>c.student_id),scheduled:[]},{headers})
    }
  },async page=>{
    const downloads=[]
    page.on("download",d=>downloads.push(d.suggestedFilename()))
    const statement=page.getByRole("button",{name:"Download statement (PDF)"})
    const bill=page.getByRole("button",{name:"Invoice PDF"})
    const choose=page.getByLabel("Choose learner")
    const base=origin+"/api/portal/family/"
    const valid=async (route,action,owner=id(99))=>{
      const req=route.request()
      assert.equal(req.method(),"GET")
      assert.equal(req.headers()["x-school-id"],north.id)
      assert.equal(req.headers()["x-tutor-expected-actor"],id(99))
      events.push(action)
      await route.fulfill({headers:{...headers,"X-Tutor-User-Id":owner},contentType:"application/pdf",body:"%PDF-1.4 synthetic"})
    }
    await page.goto(origin+"/dashboard?family=fees")
    await statement.waitFor()
    await page.route(base+first+"/statement.pdf",r=>valid(r,"wrong",id(66)),{times:1})
    await keyboardOpen(statement)
    await page.getByText("This document is unavailable. Check your access and try again.",{exact:true}).first().waitFor()
    const focused=async target=>page.waitForFunction(el=>document.activeElement===el&&
      el.getAttribute("aria-busy")!=="true",await target.elementHandle(),{timeout:3000})
    await focused(statement)
    assert.deepEqual(events,["verify","wrong"])
    const delayed=base+first+"/statement.pdf"
    let release
    const held=new Promise(resolve=>{release=resolve})
    await page.route(delayed,async r=>{
      const timer=setTimeout(release,7500)
      await held
      clearTimeout(timer)
      await valid(r,"delayed")
    },{times:1})
    await Promise.all([page.waitForRequest(delayed),keyboardOpen(statement)])
    const response=page.waitForResponse(delayed)
    try {
      await page.waitForFunction(el=>el.getAttribute("aria-busy")==="true"&&
        el.getAttribute("aria-disabled")==="true"&&document.activeElement===el,
        await statement.elementHandle(),{timeout:3000})
      await page.keyboard.press("Enter")
      assert.deepEqual(events,["verify","wrong","verify"])
      await choose.selectOption(second)
      await page.getByRole("heading",{name:"Second Learner"}).waitFor()
    } finally {release()}
    await (await response).finished()
    await page.route(base+second+"/invoices/"+invoice+".pdf",r=>valid(r,"invoice"),{times:1})
    const [saved]=await Promise.all([page.waitForEvent("download",{timeout:7000}),keyboardOpen(bill)])
    await focused(bill)
    assert.equal(saved.suggestedFilename(),"fee-invoice-"+invoice+".pdf")
    await saved.delete()
    assert.deepEqual(events,["verify","wrong","verify","delayed","verify","invoice","verify"])
    await page.route(base+second+"/statement.pdf",async r=>{
      children=children.slice(0,1)
      await valid(r,"revoked")
    },{times:1})
    await Promise.all([page.waitForResponse(origin+"/api/portal/me",{timeout:8000}),statement.click()])
    await page.getByRole("heading",{name:"First Learner"}).waitFor()
    assert.deepEqual(events.slice(-3),["verify","revoked","verify"])
    assert.deepEqual(downloads,["fee-invoice-"+invoice+".pdf"])
    assert.equal(await choose.count(),0)
    console.log("PASS guardian documents simulation",width,"keyboard focus, repeated Enter ignored, wrong actor, late sibling and revoked downloads refused, authorized blob saved")
  })
}

async function guardianReceipt(browser,width,recovery=false,switchAccount=false) {
  const child = id(83), term = id(84), stamp = "2027-01-12T14:05:06.123456+02:00"
  const profile = {student_id:child,name:"Sample Learner",year:"2027",admission_number:"R1",
    grade:"Grade-6",classroom:"A",start:"2027-01-01",attendance:{},attendance_days:[],
    statement:{balance:"0"},assignments:[],schedule:[],results:[],currency:"LSL",
    reports:[{id:term,name:"First",start:"2027-01-01",average:null,subjects:[],publication:stamp}]}
  const base = "/api/academic/report-cards/"+child
  const headers = {"X-Tutor-User-Id":id(99),"Cache-Control":"private, no-store"}
  const events = []
  let linked = true
  function scoped(req) {
    assert.equal(req.headers()["x-school-id"],north.id)
    assert.equal(req.headers()["x-tutor-expected-actor"],id(99))
  }
  await staff(browser,width,"parent",async (url,req)=>{
    if(url.pathname==="/api/portal/me"){
      scoped(req)
      return Response.json({portal:"parent",children:linked?[profile]:[],scheduled:[]},{headers})
    }
    if(url.pathname==="/api/portal/family/access"){
      scoped(req)
      events.push("verify")
      return Response.json({school_id:north.id,active:linked?[child]:[],scheduled:[]},{headers})
    }
    if(url.pathname===base+"/"+term+"/receipt"){
      scoped(req)
      assert.equal(req.method(),"GET")
      assert.equal(url.searchParams.get("publication"),stamp)
      events.push("read")
      const reads = events.filter(e=>e==="read").length
      const row = {confirmed:true,school_id:north.id,student:child,term,publication:stamp}
      if(reads===1) return Response.json({detail:"Disconnected"},{status:503})
      if(reads===2) return Response.json(row,{headers:{...headers,"X-Tutor-User-Id":id(77)}})
      if(reads===3) return Response.json({...row,publication:"2027-01-12T14:05:06.123457+02:00"},{headers})
      return Response.json({...row,confirmed:width===390},{headers})
    }
    if(url.pathname===base+"/"+term+"/confirm"){
      scoped(req)
      assert.equal(req.method(),"POST")
      assert.deepEqual(req.postDataJSON(),{publication:stamp})
      events.push("confirm")
      return Response.json({confirmed:true},{headers})
    }
  },async page=>{
    await page.goto(origin+"/dashboard?family=results")
    const button = name=>page.getByRole("button",{name,exact:true})
    const dialog = page.getByRole("dialog",{name:"Confirm receipt"})
    if(recovery&&!switchAccount) {
      await page.route(origin+base+"/"+term+"/confirm",async route=>{
        const req=route.request()
        scoped(req)
        assert.equal(req.method(),"POST")
        assert.deepEqual(req.postDataJSON(),{publication:stamp})
        events.push("lost")
        await route.abort("failed")
      },{times:1})
    } else if(width===390&&!switchAccount) {
      // Check inline and attachment parameters using an inert failed read,
      // then an isolated blob. Never render or open an external document.
      await page.route(origin+base+"/pdf?*",async route=>{
        const req=route.request()
        const query=new URL(req.url()).searchParams
        scoped(req)
        assert.equal(req.method(),"GET")
        assert.equal(query.get("publication"),stamp)
        assert.equal(query.get("term_id"),term)
        if(query.get("inline")==="true"){
          events.push("open")
          return route.fulfill({status:409,json:{detail:"Replaced"}})
        }
        events.push("download")
        return route.fulfill({headers,contentType:"application/pdf",body:"%PDF-1.4 synthetic"})
      })
      await button("Open report").click()
      await page.getByRole("alert").filter({hasText:"Report unavailable."}).waitFor()
      assert.equal(await page.locator("iframe").count(),0)
      const [download] = await Promise.all([
        page.waitForEvent("download",{timeout:7500}),button("Download First · 2027 report").click()
      ])
      assert.equal(download.suggestedFilename(),"report-"+term+".pdf")
      await download.delete()
      assert.deepEqual(events,["verify","open","verify","download","verify"])
      events.length=0
    }
    await keyboardOpen(button("Confirm receipt"))
    const confirm=dialog.getByRole("button",{name:"Confirm receipt",exact:true})
    await confirm.waitFor()
    if(switchAccount) {
      // The initial request was accepted for guardian A. Guardian B takes
      // over the shared session before A's valid response is delivered.
      let switched=false
      await page.route(origin+"/api/auth/me",route=>switched?route.fulfill({json:{
        id:id(98),name:"Second guardian",username:"second",email:"second@example.invalid",
        is_active:true,role:"parent",school_id:north.id
      }}):route.fallback())
      await page.route(origin+"/api/portal/me",route=>{
        assert.equal(route.request().headers()["x-tutor-expected-actor"],id(98))
        events.push("new family")
        return route.fulfill({headers:{...headers,"X-Tutor-User-Id":id(98)},
          json:{portal:"parent",children:[profile],scheduled:[]}})
      })
      const endpoint=origin+base+"/"+term
      await page.route(endpoint+"/confirm",route=>{
        scoped(route.request())
        assert.equal(route.request().method(),"POST")
        assert.deepEqual(route.request().postDataJSON(),{publication:stamp})
        events.push("confirm")
        if(recovery)return route.abort("failed")
        switched=true
        return route.fulfill({headers,json:{confirmed:true}})
      })
      if(recovery)await page.route(endpoint+"/receipt?*",route=>{
        scoped(route.request())
        assert.equal(route.request().method(),"GET")
        assert.equal(new URL(route.request().url()).searchParams.get("publication"),stamp)
        events.push("read")
        switched=true
        return route.fulfill({headers,json:{school_id:north.id,student:child,term,publication:stamp,confirmed:true}})
      })
      await page.evaluate(()=>{
        const check=()=>{
          if([...document.querySelectorAll('[role="status"]')].some(node=>node.textContent==="Receipt confirmed")){
            sessionStorage.setItem("oldReceipt","seen")
          }
        }
        new MutationObserver(check).observe(document.body,{childList:true,subtree:true,characterData:true})
      })
      await Promise.all([page.waitForEvent("framenavigated",{
        predicate:frame=>frame===page.mainFrame(),timeout:8000
      }),keyboardOpen(confirm)])
      await button("Confirm receipt").waitFor()
      assert.equal(await page.evaluate(()=>sessionStorage.getItem("oldReceipt")),null)
      assert.equal(await page.getByText("Receipt confirmed",{exact:true}).count(),0)
      assert.deepEqual(events,["verify","confirm",...(recovery?["read"]:[]),"new family"])
      console.log("PASS guardian switch simulation",width,recovery?"late status":"late confirmation","new guardian unconfirmed")
      return
    }
    if(recovery) {
      const expected=["verify","lost","read"]
      const retry=button("Check receipt status")
      const focused=async locator=>{
        await locator.waitFor()
        await page.waitForFunction(el=>document.activeElement===el,await locator.elementHandle(),{timeout:4000})
      }
      const retrySpeech=speechProbe()
      let resultSpeech
      await keyboardOpen(confirm)
      for(let i=0;i<3;i++){
        await page.waitForFunction(()=>document.activeElement?.textContent==="Check receipt status" &&
          document.activeElement.getAttribute("aria-disabled")!=="true",null,{timeout:4000}).catch(async e=>{
          console.log("Receipt retry focus",i,events,await retry.evaluate(node=>({
            active:document.activeElement?.tagName,visible:getComputedStyle(node).visibility,
            disabled:node.getAttribute("aria-disabled"),modal:Boolean(document.querySelector("dialog[open]"))
          })))
          throw e
        })
        assert.ok(await retry.evaluate(el=>document.activeElement===el))
        assert.deepEqual(events,expected)
        assert.equal(await button("Confirm receipt").count(),0)
        assert.equal(await page.getByText("Receipt confirmed",{exact:true}).count(),0)
        assert.match(await retry.evaluate(el=>document.getElementById(el.getAttribute("aria-describedby")).textContent),
          /without resending/)
        if(i===0) {
          if(browser.browserType()===chromium) await scanScreen(page,"receipt-retry")
          await retrySpeech("guardian receipt retry","check receipt status")
        }
        // Let speech for the preceding failed check settle before the next
        // keypress. Only new events after the final probe can satisfy it.
        if(readerMode) await page.waitForTimeout(650)
        if(i===2) resultSpeech=speechProbe()
        expected.push("verify","read")
        await Promise.all([page.waitForResponse(r=>r.url().startsWith(origin+base+"/"+term+"/receipt?")),
          retry.press("Enter")])
      }
      expected.push("verify")
      if(width===390) {
        await focused(page.getByText("Receipt confirmed",{exact:true}))
        await page.getByRole("status",{name:"Receipt confirmed",exact:true}).waitFor()
        await resultSpeech("guardian receipt recovered","receipt confirmed")
      }
      else {
        await focused(page.getByText(/^No receipt is recorded/))
        assert.ok(await button("Confirm receipt").isEnabled())
      }
      assert.deepEqual(events,expected)
      console.log("PASS receipt recovery",width,browser.browserType().name(),"one POST, failed read, wrong actor and publication concealed, focused outcome")
      if(width===1280) {
        // Only a new, explicit confirmation may submit after an authoritative
        // negative status. Reopening the dialog alone must not write.
        await keyboardOpen(button("Confirm receipt"))
        await confirm.waitFor()
        assert.deepEqual(events,expected)
        await keyboardOpen(confirm)
        await focused(page.getByText("Receipt confirmed",{exact:true}))
        assert.deepEqual(events,[...expected,"verify","confirm","verify"])
        console.log("PASS unrecorded receipt, explicit keyboard confirmation, one new POST, focused result")
      }
      return
    }
    if(width===1280) {
      linked=false
      await keyboardOpen(confirm)
      await page.getByText(/^No learners linked to this school account/).waitFor()
      assert.equal(await dialog.count(),0)
      assert.deepEqual(events,["verify"])
    } else {
      await keyboardOpen(confirm)
      const done=page.getByText("Receipt confirmed",{exact:true})
      await done.waitFor()
      await page.waitForFunction(el=>document.activeElement===el,await done.elementHandle(),{timeout:3500})
      assert.deepEqual(events,["verify","confirm","verify"])
    }
    console.log("PASS guardian report simulation",width,linked?"versioned PDF reads and focused receipt":"revoked before confirmation")
  })
}

// Mocked guardian responses in a real Next build. A reserved place
// can be lost without a change to the selected learner or school role.
async function parentRestoration(browser, width) {
  const profile = (n,name) => ({student_id:id(n),placement:"place-"+n,name,year:"2027",admission_number:"P"+n,
    grade:"Grade-6",classroom:"A",start:"2027-01-01",attendance:{},attendance_days:[],
    statement:{balance:"0"},reports:[],assignments:[],schedule:[],currency:"LSL"})
  const children = [profile(81,"Avery Example"),profile(80,"Blake Example")]
  let scheduled = [profile(82,"Casey Example")]
  let offline = false
  const headers = {"X-Tutor-User-Id":id(99),"Cache-Control":"private, no-store"}
  await staff(browser,width,"guardian",async (url,req)=>{
    if(!["/api/portal/me","/api/portal/family/access","/api/learner-leave/mine"].includes(url.pathname)) return
    assert.equal(req.method(),"GET")
    assert.equal(req.headers()["x-school-id"],north.id)
    assert.equal(req.headers()["x-tutor-expected-actor"],id(99))
    if(url.pathname.endsWith("/me")) return Response.json({portal:"parent",children,scheduled},{headers})
    if(url.pathname.endsWith("/access")) {
      if(offline) return Response.json({detail:"Unavailable"},{status:503})
      return Response.json({school_id:north.id,active:[id(80),id(81)],scheduled:scheduled.map(s=>s.student_id),
        placements:[...children,...scheduled].map(child=>child.placement).sort()},{headers})
    }
    return Response.json({enabled:true,revision:1,requests:[],categories:["Trip"],maximum:null,reason_required:false},{headers})
  },async page=>{
    // Hold the first response across a simulated suspension. No family
    // snapshot is mounted yet, so the original read itself must be retired.
    if(width===1280) {
      await page.clock.install()
      const url = origin+"/api/portal/me"
      let release
      const resume = new Promise(resolve=>{ release=resolve })
      const requested = page.waitForRequest(url)
      await page.route(url,async route=>{
        const timer = setTimeout(release,8000)
        await resume
        clearTimeout(timer)
        await route.fulfill({headers,json:{portal:"parent",children:[profile(88,"Old link")],scheduled:[]}})
      },{times:1})
      try {
        await page.goto(origin+"/dashboard?family=attendance",{waitUntil:"domcontentloaded"})
        await requested
        const fresh = page.waitForResponse(url,{timeout:6000})
        await page.evaluate(()=>{
          window.dispatchEvent(new PageTransitionEvent("pagehide",{persisted:true}))
          window.dispatchEvent(new PageTransitionEvent("pageshow",{persisted:true}))
        })
        assert.equal((await (await fresh).json()).children.length,2)
      } finally { release() }
    } else await page.goto(origin+"/dashboard?family=attendance")
    const choose = page.getByLabel("Choose learner")
    await choose.waitFor()
    assert.equal(await choose.locator("option").count(),3)
    assert.equal(await page.getByText("Old link").count(),0)
    const open = page.getByRole("button",{name:"Request leave",exact:true})
    await open.click()
    const reason = page.getByRole("dialog",{name:"Request leave"}).getByLabel(/^Reason/)
    await reason.fill("Private draft")
    if(browser.browserType()===chromium) {
      await scanScreen(page,"parent-leave")
      await reason.focus()
    }
    const restore = ()=>page.evaluate(()=>{
      window.dispatchEvent(new PageTransitionEvent("pagehide",{persisted:true}))
      window.dispatchEvent(new PageTransitionEvent("pageshow",{persisted:true}))
    })
    const guard = page.getByRole("dialog",{name:"School session"})
    offline = true
    await restore()
    const retry = guard.getByRole("button",{name:"Try again"})
    await retry.waitFor()
    assert.ok(!await reason.isVisible())
    offline = false
    await retry.press("Enter")
    await guard.waitFor({state:"hidden"})
    assert.equal(await reason.inputValue(),"Private draft")
    const submitting = browser.browserType()===webkit
    const form = page.getByRole("dialog",{name:"Request leave"})
    if(submitting) {
      await form.getByLabel("Category").selectOption("Trip")
      await form.getByLabel("From").fill("2027-01-18")
      await form.getByLabel("Through").fill("2027-01-18")
    }
    // The selected learner remains authorized, but the other cached
    // profile is no longer available. Even a valid submit must stop.
    scheduled = []
    await Promise.all([
      page.waitForResponse(r=>r.url()===origin+"/api/portal/me",{timeout:9000}),
      width===1280 ? page.clock.fastForward(60001) :
        submitting ? form.getByRole("button",{name:"Submit request"}).click() : restore()
    ])
    await open.waitFor()
    assert.equal(await choose.locator("option").count(),2)
    assert.equal(await page.getByText(/Casey Example/).count(),0)
    assert.equal(await reason.count(),0)
    await open.click()
    await reason.fill("Prior class")
    children[0].placement = "new-place"
    children[0].classroom = "B"
    await Promise.all([page.waitForResponse(origin+"/api/portal/me",{timeout:9000}),restore()])
    await open.waitFor()
    assert.equal(await choose.locator("option").count(),2)
    assert.equal(await reason.count(),0)
    console.log("PASS guardian class change with unchanged links",width)
    console.log("PASS guardian offline recovery and reserved learner removal",width,
      width===1280?"visible poll":submitting?"submit preflight":"history restore")
  })
}

// Keep identity and permissions constant while changing only the learner's place.
async function learnerRestoration(browser,width) {
  const headers = {"X-Tutor-User-Id":id(99),"Cache-Control":"private, no-store"}
  let places = ["reserved"]
  let offline = false
  let reads = 0
  await staff(browser,width,"student",async (url,req)=>{
    if(url.pathname!=="/api/portal/me") return
    assert.equal(req.method(),"GET")
    reads++
    if(!places.length) return Response.json({detail:"No current placement"},{status:404,headers})
    if(places[0]==="reserved") return Response.json({portal:"student",status:"scheduled",
      student_id:id(99),name:"Sample Student",year:"2027",admission_number:"S1",
      grade:"Grade-6",classroom:"A",start:"2027-01-01"},{headers})
    const original = places[0]==="original"
    return Response.json({portal:"student",student_id:id(99),name:"Sample Student",year:"2027",
      admission_number:"S1",grade:"Grade-6",classroom:original?"A":"B",start:"2027-01-01",
      currency:"LSL",attendance:{},attendance_days:[],assignments:[],submissions:[],lessons:[],
      subjects:{},study_plans:[],learning:false,schedule:[],results:[],reports:original?[{
        id:id(87),name:"Original",start:"2027-01-01",average:null,subjects:[],
        publication:"2027-01-12T14:05:06.123456+02:00"
      }]:[]},{headers})
  },async page=>{
    await page.route(origin+"/api/schools/workspace",route=>offline ?
      route.fulfill({status:503,json:{detail:"Offline"}}) :
      route.fulfill({headers,json:{id:id(10),school:north,school_id:north.id,role:"student",
        is_default:true,is_platform_admin:false,capabilities:[],learner_placements:places}}))
    await page.goto(origin+"/dashboard?learn=results")
    const report = page.getByRole("button",{name:/^Download Original .* report$/})
    const reserved = page.getByText("Place reserved",{exact:true})
    await reserved.waitFor()
    assert.equal(await report.count(),0)
    const guard = page.getByRole("dialog",{name:"School session"})
    const retry = guard.getByRole("button",{name:"Try again"})
    async function suspend() {
      offline = true
      await page.evaluate(()=>{
        window.dispatchEvent(new PageTransitionEvent("pagehide",{persisted:true}))
        window.dispatchEvent(new PageTransitionEvent("pageshow",{persisted:true}))
      })
      await retry.waitFor()
      assert.ok(!await report.isVisible())
      offline = false
    }
    const previewReads = reads
    await suspend()
    await retry.press("Enter")
    await guard.waitFor({state:"hidden"})
    await reserved.waitFor()
    assert.equal(reads,previewReads)
    assert.equal(await report.count(),0)
    await suspend()
    places = ["original"]
    await Promise.all([page.waitForResponse(origin+"/api/portal/me",{timeout:9000}),retry.press("Enter")])
    await report.waitFor()
    assert.equal(await reserved.count(),0)
    console.log("PASS learner reserved preview, unchanged retry and activation",width)
    const initial = reads
    await suspend()
    await retry.press("Enter")
    await guard.waitFor({state:"hidden"})
    await report.waitFor()
    assert.equal(reads,initial)
    await suspend()
    places = width===390 ? [] : ["moved"]
    await Promise.all([page.waitForResponse(origin+"/api/portal/me",{timeout:9000}),retry.press("Enter")])
    if(places.length) await page.getByText("No report cards yet.").waitFor()
    else await page.getByRole("alert").filter({hasText:"contact your school office"}).waitFor()
    assert.equal(await page.getByText(/Original · 2027/).count(),0)
    assert.equal(await report.count(),0)
    console.log("PASS learner offline retry and placement",width,places.length?"move":"removal")
  })
}

// Exercise the teacher entry point separately from the authenticated
// administrator flow. These are controlled responses in a real Next build.
async function teacherCorrection(browser, width) {
  const day = "2027-02-02"
  const room = id(21)
  const course = {id:id(22),subject_id:id(23),class_id:room,academic_year_id:year.id,
    year:year.name,subject:"Science",classroom:"Fixture",grade:grade.name,current:true,
    terms:[{id:id(24),name:"First",start:year.start,end:year.end,current:true}]}
  const row = {id:id(25),name:"Taylor Fixture",number:"T1",current:true,correctable:true,
    status:"absent",on_leave:false,revision:1}
  let assigned = true
  await staff(browser, width, "teacher", async url => {
    if (url.pathname === "/api/portal/me") return {
      portal:"teacher",today:day,lessons:true,learning:false,teaching_assignments:assigned?[course]:[],
      pending_marking:[],schedule:[],notices:[]
    }
  }, async page => {
    const base = origin + "/api/workspace/register/" + room
    const scoped = {"x-tutor-user-id":id(99),"cache-control":"private, no-store"}
    const calls = []
    let posted, checks = 0, outage = false
    await page.route(base + "**", route => {
      const req = route.request()
      if (req.url().startsWith(base+"/access?")) {
        assert.equal(req.method(),"GET")
        assert.equal(req.headers()["x-school-id"],north.id)
        assert.equal(req.headers()["x-tutor-expected-actor"],id(99))
        assert.deepEqual(Object.fromEntries(new URL(req.url()).searchParams),{day,assignment:course.id})
        checks++
        if (outage) return route.abort("internetdisconnected")
        if (!assigned) return route.fulfill({status:403,json:{detail:"Assignment withdrawn"}})
        return route.fulfill({headers:scoped,json:{school_id:north.id,room,assignment:course.id,day}})
      }
      calls.push([req.method(),req.url(),req.headers()["x-school-id"],req.headers()["x-tutor-expected-actor"]])
      if (req.method() === "POST") {
        posted = req.postDataJSON()
        return route.abort("failed")
      }
      if (calls.length === 3) return route.abort("internetdisconnected")
      return route.fulfill({headers:scoped,json:[{...row,status:posted?"late":"absent"}]})
    })
    const dialog = page.getByRole("dialog")
    const button = name => page.getByRole("button",{name,exact:true})
    await page.goto(origin + "/dashboard?teach=attendance")
    await button("Record attendance").click()
    const mark = dialog.getByRole("combobox",{name:"Daily correction for Taylor Fixture"})
    await mark.selectOption("late")
    const correct = button("Correct attendance for Taylor Fixture")
    await correct.click()
    const retry = button("Check register")
    await retry.waitFor()
    assert.equal(await correct.count(),0)
    await page.waitForFunction(el => document.activeElement===el,await retry.elementHandle(),{timeout:3500})
    await page.keyboard.press("Enter")
    const current = dialog.getByText("Review the current register before making another change.")
    await current.waitFor()
    await page.waitForFunction(el => document.activeElement===el,await current.elementHandle(),{timeout:3500})
    assert.equal(await mark.inputValue(),"late")
    assert.ok(await correct.isDisabled())
    assert.deepEqual(posted,{school_id:north.id,student:row.id,day,previous:"absent",status:"late"})
    const get = ["GET",base+"?day="+day,north.id,id(99)]
    assert.deepEqual(calls,[get,["POST",base+"/correct",north.id,id(99)],get,get])
    console.log("PASS teacher correction simulation", browser.browserType().name(), width, "lost reply and retry, one write, focus restored")
    assert.ok(checks >= 2)
    await mark.selectOption("present")
    const restore = () => page.evaluate(()=>{
      window.dispatchEvent(new PageTransitionEvent("pagehide",{persisted:true}))
      window.dispatchEvent(new PageTransitionEvent("pageshow",{persisted:true}))
    })
    outage = true
    await restore()
    const cover = page.getByRole("dialog",{name:"School session"})
    const again = cover.getByRole("button",{name:"Try again"})
    await again.waitFor()
    assert.ok(!await mark.isVisible())
    outage = false
    await again.press("Enter")
    await cover.waitFor({state:"hidden"})
    assert.equal(await mark.inputValue(),"present")
    assigned = false
    const changed = page.waitForEvent("framenavigated",{predicate:f=>f===page.mainFrame(),timeout:8000})
    const fresh = page.waitForResponse(r=>r.url()===origin+"/api/portal/me")
    await Promise.all([changed,fresh,width===1280?correct.click():restore()])
    assert.equal(await page.getByText("Taylor Fixture").count(),0)
    assert.equal(await correct.count(),0)
    assert.equal(calls.filter(([method])=>method==="POST").length,1)
    console.log("PASS teacher assignment simulation",browser.browserType().name(),width,"offline cover, draft recovered, revoked assignment cleared")
  })
}

async function mobileRecovery(engine) {
  mobileEngines.add(engine)
  try {
    await attendance(engine,390,false,true)
    await review(engine,390,"touch")
    await booking(engine,390,true)
    await occupancy(engine,390,true)
    console.log("PASS mobile workflows",engine.browserType().name(),"both conflicts, restored drafts and no unintended saves")
  } finally {
    mobileEngines.delete(engine)
  }
}

async function main() {
  if (readerMode) {
    const start = () => chromium.launch({channel: "chrome", headless: false, slowMo: 90,
      args: ["--force-renderer-accessibility=complete", "--disable-background-networking", "--ozone-platform=x11"]})
    // Keep the registrar in a separate accessibility tree. In particular,
    // a window closing on a school switch must not own the approval cursor.
    const registrar = await start()
    try {
      await review(registrar, 1280)
    } finally {
      await registrar.close()
    }
    const browser = await start()
    try {
      await attendance(browser, 1280, true)
      await occupancy(browser, 1280)
      await booking(browser, 1280)
      await guardianReceipt(browser,390,true)
    } finally {
      await browser.close()
    }
    return
  }
  if (process.argv[2] === "--webkit") {
    const engine = await webkit.launch({headless: true})
    try {
      await attendance(engine, 390, true)
      await review(engine, 390, "account")
      await review(engine, 390, "expired")
      await review(engine, 390, "suspended")
      await review(engine, 390, "timeout")
      await openSchoolMenu(engine, 390)
      await uncertainSwitch(engine, 390)
      await wardenAccess(engine, 390)
      await visibleBookingSwitch(engine, 390)
      await teacherCorrection(engine, 390)
      await parentRestoration(engine, 390)
      await learnerRestoration(engine, 390)
      await guardianReceipt(engine,390,true)
      await mobileRecovery(engine)
      console.log("PASS WebKit", engine.version(), "mobile emulation, synthetic history return and school switch")
    } finally {
      await engine.close()
    }
    return
  }
  const browser = await chromium.launch({channel: "chrome", headless: true})
  try {
    for (const width of [390, 1280]) {
      await application(browser, width)
      await attendance(browser, width)
      await attendance(browser, width, true)
      await openSchoolMenu(browser, width)
      await uncertainSwitch(browser, width)
      await wardenAccess(browser, width)
      await admissionsSwitch(browser, width)
      for (const change of (width === 390 ? ["account","expired","suspended"] : ["role","school","timeout"])) {
        await review(browser, width, change)
      }
      await review(browser, width)
      await occupancy(browser, width)
      await booking(browser, width)
      await visibleBookingSwitch(browser, width)
      await teacherCorrection(browser, width)
      await parentRestoration(browser, width)
      await learnerRestoration(browser, width)
      await guardianReceipt(browser,width)
      await guardianReceipt(browser,width,true)
      await guardianReceipt(browser,width,width===1280,true)
      await guardianDocuments(browser,width)
    }
    await mobileRecovery(browser)
  } finally {
    await browser.close()
  }
}
main().catch(error => { console.error(error); process.exitCode = 1 })
