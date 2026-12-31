const assert = require("node:assert/strict")

// A simulated app switch with the form already open. Keep the original
// control handle so a remount cannot hide a lost draft or focus change.
async function touchReturn(page, field, privateText, screen, origin) {
  const engine = page.context().browser().browserType().name()
  // Desktop WebKit can report zero hardware touch points in mobile mode.
  // Keep a separate touch-capable Chrome gate and measure actual input below.
  const points = await page.evaluate(() => navigator.maxTouchPoints)
  if (engine === "chromium") assert.ok(points > 0)
  const handle = await field.elementHandle()
  await field.focus()
  const portrait = page.viewportSize()
  const writes = []
  const track = request => {
    if (!["GET", "HEAD", "OPTIONS"].includes(request.method())) writes.push(request.method())
  }
  await page.route(origin + "/api/auth/me", route => route.abort("internetdisconnected"), {times:1})
  page.on("request", track)
  try {
    const hidden = await handle.evaluate(el => {
      if (document.activeElement !== el) return false
      window.dispatchEvent(new PageTransitionEvent("pagehide", {persisted:true}))
      return document.title === "Ithute Tutor" && getComputedStyle(el).visibility === "hidden"
    })
    assert.ok(hidden, screen + " was not masked synchronously")
    await page.setViewportSize({width:740,height:390})
    await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pageshow",{persisted:true})))
    const guard = page.getByRole("dialog",{name:"School session"})
    const retry = guard.getByRole("button",{name:"Try again"})
    await retry.waitFor({timeout:4000})
    for (const rotate of [false,true]) {
      if (rotate) await page.setViewportSize(portrait)
      await page.waitForFunction(node => {
        const box = node.getBoundingClientRect()
        const hit = document.elementFromPoint(box.x + box.width/2,box.y + box.height/2)
        return document.activeElement === node && node.contains(hit) &&
          box.left >= 0 && box.top >= 0 && box.right <= innerWidth && box.bottom <= innerHeight
      }, await retry.elementHandle(), {timeout:3000})
      assert.ok(await handle.evaluate(el => el.isConnected && getComputedStyle(el).visibility === "hidden"))
      const tree = await page.locator("body").ariaSnapshot()
      assert.ok(tree.includes("Try again") && !tree.includes(privateText),screen + " private state exposed")
    }
    const input = await retry.evaluateHandle(button => {
      const state = {touch:false, click:false}
      button.addEventListener("touchstart", e => { state.touch = e.isTrusted }, {once:true,passive:true})
      button.addEventListener("click", e => { state.click = e.isTrusted }, {once:true})
      return state
    })
    await retry.tap()
    await guard.waitFor({state:"hidden", timeout:4000})
    const observed = await input.jsonValue()
    await input.dispose()
    assert.ok(observed.click)
    if (engine === "chromium" || points > 0) assert.ok(observed.touch)
    await page.waitForFunction(node => node.isConnected && document.activeElement === node &&
      getComputedStyle(node).visibility === "visible",handle,{timeout:3000})
    assert.deepEqual(writes,[])
    console.log("PASS mobile recovery",engine,screen,"touch points",points,"touchstart",observed.touch,
      "masked during rotation, focused retry, no write")
  } finally {
    page.off("request",track)
    await handle.dispose()
  }
}

// axe cannot decide whether off-dialog focus guards are operable. Check
// Chromium's exposed controls without saving names, selectors or tree data.
function modalControls(nodes) {
  const shown = nodes.filter(node => !node.ignored)
  const dialogs = shown.filter(node => node.role?.value === "dialog")
  assert.equal(dialogs.length, 1, "Expected one exposed dialog")
  const byId = new Map(nodes.map(node => [node.nodeId,node]))
  const interactive = new Set(["button","checkbox","radio","link","combobox","textbox",
    "searchbox","listbox","menuitem","tab","slider","switch","spinbutton","DisclosureTriangle"])
  let count = 0
  for (const node of shown) {
    if (!interactive.has(node.role?.value)) continue
    let current = node
    const visited = new Set()
    while (current && current !== dialogs[0]) {
      assert.ok(!visited.has(current.nodeId), "Invalid accessibility tree")
      visited.add(current.nodeId)
      current = byId.get(current.parentId)
    }
    assert.ok(current, "Operable background control exposed during modal")
    count++
  }
  assert.ok(count > 0, "No exposed modal controls")
  return count
}

async function verifyModal(page, screen, checkTextContrast) {
  const cdp = await page.context().newCDPSession(page)
  try {
    const {nodes} = await cdp.send("Accessibility.getFullAXTree")
    console.log("PASS exposed modal controls", screen, page.viewportSize().width, modalControls(nodes))
  } finally {
    await cdp.detach()
  }
  const header = page.getByRole("dialog").locator('[data-slot="dialog-brand"]')
  await checkTextContrast(header.locator("p").first(), screen + "-brand")
  if (!/^(attendance|admissions|booking)(-dark)?$/.test(screen)) {
    await checkTextContrast(header.getByRole("heading"),screen + "-title")
  }
}

module.exports = {touchReturn, verifyModal}
