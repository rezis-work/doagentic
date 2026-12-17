const CACHE_NAME = 'do-agentic-shell-v3'
const SHELL_ASSETS = [
  '/',
  '/manifest.webmanifest',
  '/icons/favicon.svg',
  '/icons/icon-192.png',
  '/icons/icon-512.png',
  '/icons/apple-touch-icon.png',
]

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS)).catch(() => {}),
  )
  self.skipWaiting()
})

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))),
    ),
  )
  self.clients.claim()
})

self.addEventListener('fetch', (event) => {
  const req = event.request
  if (req.method !== 'GET') return

  const url = new URL(req.url)

  // Never cache or intercept API calls, SSE streams, or cross-origin requests
  if (url.origin !== self.location.origin || url.pathname.startsWith('/api/')) {
    return
  }

  // Network-first for HTML navigations so deploys appear immediately
  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone()
          caches.open(CACHE_NAME).then((cache) => cache.put('/', copy)).catch(() => {})
          return res
        })
        .catch(() => caches.match('/')),
    )
    return
  }

  // Stale-while-revalidate for static assets (JS/CSS/icons/fonts)
  event.respondWith(
    caches.match(req).then((cached) => {
      const networkFetch = fetch(req)
        .then((res) => {
          if (res && res.status === 200 && res.type === 'basic') {
            const copy = res.clone()
            caches.open(CACHE_NAME).then((cache) => cache.put(req, copy)).catch(() => {})
          }
          return res
        })
        .catch(() => cached)
      return cached || networkFetch
    }),
  )
})

// Native Web Push Notifications (Phone iOS/Android PWA + Desktop Browsers)
self.addEventListener('push', (event) => {
  let data = {
    title: 'do. Agent Reminder',
    body: 'You have an upcoming event on your calendar.',
    url: '/?view=calendar',
    tag: 'do-agentic',
    icon: '/icons/icon-192.png',
    badge: '/icons/icon-192.png',
  }

  try {
    if (event.data) {
      const parsed = event.data.json()
      data = { ...data, ...parsed }
    }
  } catch {
    if (event.data) {
      data.body = event.data.text()
    }
  }

  event.waitUntil(
    self.registration.showNotification(data.title, {
      body: data.body,
      icon: data.icon || '/icons/icon-192.png',
      badge: data.badge || '/icons/icon-192.png',
      tag: data.tag || 'do-agentic',
      renotify: true,
      vibrate: [140, 60, 140],
      data: { url: data.url || '/?view=calendar', event_id: data.event_id || null },
    }),
  )
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const rawUrl = (event.notification.data && event.notification.data.url) || '/?view=calendar'
  const fullUrl = new URL(rawUrl, self.location.origin).href

  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(async (clientsList) => {
      for (const client of clientsList) {
        if (client.url.startsWith(self.location.origin)) {
          try {
            if ('navigate' in client) {
              await client.navigate(fullUrl)
            }
          } catch {
            // Focus even if navigate is disallowed by iOS PWA
          }
          if ('focus' in client) {
            return client.focus()
          }
          return
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(fullUrl)
      }
    }),
  )
})
