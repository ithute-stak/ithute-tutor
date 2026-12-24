self.addEventListener("push", event => {
  event.waitUntil(self.registration.showNotification("Learning community", {
    body: "You have a private update. Sign in to review it.",
    tag: "study-community", icon: "/logo.png",
  }))
})
self.addEventListener("notificationclick", event => {
  event.notification.close()
  event.waitUntil(self.clients.openWindow("/dashboard?learn=community"))
})
