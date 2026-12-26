// Radix gives the focus back to a dialog's Trigger when it closes. Our dialogs are opened from the page's own state and
// have no Trigger, so the focus was lost and the keyboard started again at the top of the page. This remembers the opener.
import { useState } from "react"

let opener: HTMLElement | null = null
let inner: HTMLElement | null = null        // in a dialog, and it opened another one: on top of it (New address), or in its place

function remember() {
  const at = document.activeElement
  if (!(at instanceof HTMLElement) || at === document.body) return
  const menu = at.closest('[role="menu"]')
  if (menu) opener = document.getElementById(menu.getAttribute("aria-labelledby") ?? "")    // the item goes away with its menu
  else if (at.closest('[role="dialog"]')) inner = at               // one dialog after another: the first one's opener stays
  else opener = at
}

/** Put this inside a dialog's content: it's first drawn when the dialog opens, before the focus moves into it. */
export function RememberOpener() {
  useState(remember)
  return null
}

export function returnFocus(e: Event) {
  e.preventDefault()
  const to = inner?.isConnected ? inner : opener       // gone = its dialog was replaced by this one
  inner = null
  if (to?.isConnected) to.focus()
}
