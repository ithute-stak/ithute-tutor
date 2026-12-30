// Invoked by the disposable authenticated browser suite. The separate
// reviewer session owns this move. No fixture identity is sent as authority.
const assert = require("node:assert/strict")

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
    const response = await r.fetch({timeout:6500,maxRetries:0,maxRedirects:0})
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
  assert.deepEqual(errors,[])
  console.log("PASS class move scoped reads, two lost replies, keyboard recovery, no replay, dated history, cross-school denial")
}
