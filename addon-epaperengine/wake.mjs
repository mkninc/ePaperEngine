/**
 * Wake-on-LAN for the display, shared by push.mjs and probe.mjs.
 */

/** How long the display gets before the first connection attempt. */
const SETTLE_MS = 1000;

/**
 * Send the magic packet twice: as a broadcast and addressed to the display.
 *
 * The library's default target is 255.255.255.255. A limited broadcast does
 * not leave its subnet, so a display in another network would never be woken.
 * A packet addressed to the display itself is routed like any other traffic.
 * The broadcast is kept for networks where the router no longer has an ARP
 * entry for a display that has been asleep for a long time.
 *
 * A wake packet that cannot be sent is not an error here: the `connect()` that
 * follows determines whether the display is reachable and reports the actual
 * reason.
 */
export async function wake(device, host) {
  for (const target of [{}, { host }]) {
    try {
      await device.wakeup(target);
    } catch {
      // Ignored on purpose, see above.
    }
  }
  await new Promise(resolve => setTimeout(resolve, SETTLE_MS));
}
