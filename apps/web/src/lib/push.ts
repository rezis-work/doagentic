import { api, type PushStatus } from '../api/client'

export type PushSupportState =
  | 'supported'
  | 'ios_needs_install'
  | 'denied'
  | 'unsupported'

function urlBase64ToUint8Array(base64String: string): Uint8Array<ArrayBuffer> {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4)
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/')
  const rawData = window.atob(base64)
  const buffer = new ArrayBuffer(rawData.length)
  const outputArray = new Uint8Array(buffer)
  for (let i = 0; i < rawData.length; i++) {
    outputArray[i] = rawData.charCodeAt(i)
  }
  return outputArray
}

function arrayBufferToBase64Url(buf: ArrayBuffer | null): string {
  if (!buf) return ''
  const bytes = new Uint8Array(buf)
  let binary = ''
  for (let i = 0; i < bytes.byteLength; i++) {
    binary += String.fromCharCode(bytes[i])
  }
  return window.btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

async function ensureServiceWorkerReady(): Promise<ServiceWorkerRegistration> {
  if (!('serviceWorker' in navigator)) {
    throw new Error('Service Worker is not supported in this browser.')
  }
  let reg = await navigator.serviceWorker.getRegistration('/')
  if (!reg) {
    reg = await navigator.serviceWorker.register('/sw.js', { scope: '/' })
  }
  const ready = await Promise.race<ServiceWorkerRegistration>([
    navigator.serviceWorker.ready,
    new Promise<ServiceWorkerRegistration>((_, reject) =>
      setTimeout(() => reject(new Error('Service Worker timed out — reload the app and try again.')), 10000),
    ),
  ])
  return ready
}

export function detectPushSupport(): PushSupportState {
  if (typeof window === 'undefined') return 'unsupported'
  const ua = window.navigator.userAgent || ''
  const isIos = /iPad|iPhone|iPod/.test(ua) && !(window as unknown as { MSStream?: unknown }).MSStream
  const isStandalone =
    window.matchMedia('(display-mode: standalone)').matches ||
    (window.navigator as unknown as { standalone?: boolean }).standalone === true

  if (isIos && !isStandalone) {
    return 'ios_needs_install'
  }
  if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
    return 'unsupported'
  }
  if (Notification.permission === 'denied') {
    return 'denied'
  }
  return 'supported'
}

export async function getCurrentBrowserSubscription(): Promise<PushSubscription | null> {
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) return null
  try {
    const reg = await navigator.serviceWorker.getRegistration('/')
    if (!reg) return null
    return await reg.pushManager.getSubscription()
  } catch {
    return null
  }
}

export async function enableDevicePush(vapidPublicKey: string): Promise<PushStatus> {
  if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
    throw new Error('Web Push is not supported in this browser.')
  }
  if (!vapidPublicKey || vapidPublicKey.length < 40) {
    throw new Error('Push server key not ready yet — please retry in a moment.')
  }

  const perm =
    Notification.permission === 'granted' ? 'granted' : await Notification.requestPermission()
  if (perm !== 'granted') {
    throw new Error('Notification permission was not granted.')
  }

  const reg = await ensureServiceWorkerReady()
  const appServerKey = urlBase64ToUint8Array(vapidPublicKey)

  let sub = await reg.pushManager.getSubscription()
  if (sub) {
    // Verify existing subscription matches our current VAPID public key
    const existingKey = arrayBufferToBase64Url(sub.options?.applicationServerKey ?? null)
    if (existingKey && existingKey !== vapidPublicKey) {
      try {
        await sub.unsubscribe()
      } catch {
        // ignore
      }
      sub = null
    }
  }

  if (!sub) {
    try {
      sub = await reg.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: appServerKey,
      })
    } catch (err) {
      // Recover automatically from stale subscription InvalidStateError
      const stale = await reg.pushManager.getSubscription()
      if (stale) {
        try {
          await stale.unsubscribe()
        } catch {
          // ignore
        }
        sub = await reg.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: appServerKey,
        })
      } else {
        throw err
      }
    }
  }

  const p256dh = arrayBufferToBase64Url(sub.getKey('p256dh'))
  const auth = arrayBufferToBase64Url(sub.getKey('auth'))
  if (!p256dh || !auth) {
    throw new Error('Could not read push encryption keys from browser.')
  }

  return api.subscribePush({
    endpoint: sub.endpoint,
    p256dh,
    auth,
    user_agent: navigator.userAgent,
  })
}

export async function disableDevicePush(): Promise<PushStatus | null> {
  const sub = await getCurrentBrowserSubscription()
  if (!sub) return null
  const endpoint = sub.endpoint
  try {
    await sub.unsubscribe()
  } catch {
    // ignore
  }
  return api.unsubscribePush(endpoint)
}
