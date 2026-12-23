"""
browser_save.py - remembers your save in YOUR browser between visits.

Where it's kept: the browser's localStorage (a few MB each website gets on
your own computer). It never goes to the server, so nothing is stored on
our side. It stays until you load a newer save (which replaces it) or press
"Forget my save".

How it works:
  - A tiny invisible component (Streamlit's built-in st.components.v2) runs a
    few lines of JavaScript in the page.
  - When the page first opens, the JavaScript reads the stored save (if any)
    and reports it back to Python as component state "stored".
  - sync() (called by the router before every page) sees it and loads it like
    an upload, so every page has your save with no clicks.
  - When you load a new save, Python queues a "save" command. The JavaScript
    writes it to localStorage and replies with an "ack" (acknowledgement)
    carrying the same nonce (a one-off id), so Python knows it's done and stops
    sending it. "Forget" queues a "clear" command the same way.

Session keys used:
  browser_save  - the component's state: {"stored": ..., "ack": ...}
  _bs_cmd       - the command waiting to be done: {"cmd", "nonce", "payload", "meta"}
  save_meta     - what the sidebar shows: {"when", "total_level", "source"}
  _bs_forgot    - you pressed Forget: don't restore until a new save is loaded
  remember_save - the "Remember my save on this browser" tick box
"""
import base64
import uuid

import streamlit as st

STORE_KEY = "mi2planner.save.v1"            # the localStorage key (bump if the format changes)
PINS_KEY = "mi2planner.pins.v1"             # the 📌 To-do list (app/pins_ui.py)

_JS = """
const KEY = "%s";
const PINS = "%s";
export default function (component) {
  const { data, setStateValue } = component;

  // 1. Once per page load: report what's stored (or that nothing is)
  if (!window.__mi2SaveReported) {
    window.__mi2SaveReported = true;
    let stored = null;
    try { stored = JSON.parse(localStorage.getItem(KEY) || "null"); } catch (e) { stored = null; }
    setStateValue("stored", stored || { none: true });
    let pins = [];
    try { pins = JSON.parse(localStorage.getItem(PINS) || "[]"); } catch (e) { pins = []; }
    setStateValue("pins", { list: Array.isArray(pins) ? pins : [] });
  }

  // Pins: write the whole list when it changes (own nonce, own acknowledgement)
  const pc = data && data.pins;
  if (pc && pc.nonce && window.__mi2PinsDone !== pc.nonce) {
    window.__mi2PinsDone = pc.nonce;
    try {
      localStorage.setItem(PINS, JSON.stringify(pc.list || []));
      setStateValue("pins_ack", { nonce: pc.nonce, ok: true });
    } catch (e) {
      setStateValue("pins_ack", { nonce: pc.nonce, ok: false, error: String(e) });
    }
  }

  // Ctrl+K (Cmd+K on a Mac) anywhere: jump to the search box (set up once per page load)
  if (!window.__mi2CtrlK) {
    window.__mi2CtrlK = true;
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key && e.key.toLowerCase() === "k") {
        const box = document.querySelector(".st-key-home_search input") ||
                    document.querySelector(".st-key-global_search input");
        if (box) { e.preventDefault(); box.focus(); box.click(); }
      }
    });
  }

  // 2. Do a queued command once (the nonce stops it running twice)
  const c = data && data.cmd;
  if (c && c.nonce && window.__mi2SaveDone !== c.nonce) {
    window.__mi2SaveDone = c.nonce;
    try {
      if (c.cmd === "save") {
        // the time is written in the visitor's own time zone and format
        const when = new Date().toLocaleString(undefined, {
          weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
        const meta = Object.assign({}, c.meta || {}, { when: when });
        localStorage.setItem(KEY, JSON.stringify({ save: c.payload, meta: meta }));
        setStateValue("ack", { nonce: c.nonce, ok: true, meta: meta });
      } else if (c.cmd === "clear") {
        localStorage.removeItem(KEY);
        setStateValue("ack", { nonce: c.nonce, ok: true });
      }
    } catch (e) {
      // e.g. storage full or turned off (private browsing)
      setStateValue("ack", { nonce: c.nonce, ok: false, error: String(e) });
    }
  }
}
""" % (STORE_KEY, PINS_KEY)

_component = None


def _comp():
    """Register the component once per server process."""
    global _component
    if _component is None:
        import streamlit.components.v2 as v2
        _component = v2.component("mi2_browser_save", html="<span></span>", js=_JS)
    return _component


def _noop():
    pass


def queue_save(raw: bytes, total_level: int):
    """Ask the browser to keep this save (if remembering is on)."""
    st.session_state["_bs_forgot"] = False
    if not st.session_state.get("remember_save", True):
        return
    st.session_state["_bs_cmd"] = {"cmd": "save", "nonce": uuid.uuid4().hex,
                                   "payload": base64.b64encode(raw).decode("ascii"),
                                   "meta": {"total_level": total_level}}


def queue_clear():
    """Ask the browser to forget the stored save."""
    st.session_state["_bs_cmd"] = {"cmd": "clear", "nonce": uuid.uuid4().hex}
    st.session_state["save_meta"] = None


def sync():
    """Run by the router before every page:
    1. a command the browser finished -> stop sending it
    2. nothing loaded this session but the browser has a save -> load it
    3. draw the (invisible) component, sending any waiting command."""
    from common import remember_save
    state = st.session_state.get("browser_save") or {}

    # 1. acknowledged?
    cmd, ack = st.session_state.get("_bs_cmd"), state.get("ack") or {}
    if cmd and ack.get("nonce") == cmd["nonce"]:
        if not ack.get("ok"):
            st.session_state["_bs_error"] = ack.get("error") or "unknown error"
        elif cmd["cmd"] == "save":
            st.session_state["save_meta"] = {**(ack.get("meta") or {}), "source": "browser"}
            st.session_state.pop("_bs_error", None)
        st.session_state.pop("_bs_cmd", None)

    # 2. restore
    stored = state.get("stored") or {}
    if (stored.get("save") and st.session_state.get("save_raw") is None
            and not st.session_state.get("_bs_forgot")):
        try:
            remember_save(base64.b64decode(stored["save"]), store=False)
            st.session_state["save_meta"] = {**(stored.get("meta") or {}), "source": "browser"}
            st.session_state["rank_overrides"] = {}
        except Exception:                      # noqa: BLE001 - a broken copy: forget it
            queue_clear()

    # 3. pins: load once from the browser; stop sending a write once it's confirmed
    if "pins" not in st.session_state and state.get("pins") is not None:
        st.session_state["pins"] = list((state.get("pins") or {}).get("list") or [])
    pcmd, pack = st.session_state.get("_pins_cmd"), state.get("pins_ack") or {}
    if pcmd and pack.get("nonce") == pcmd["nonce"]:
        st.session_state.pop("_pins_cmd", None)

    # 4. the component itself (0 height, nothing visible)
    with st.container(key="bs_holder", height=1, border=False):
        _comp()(key="browser_save", data={"cmd": st.session_state.get("_bs_cmd"),
                                          "pins": st.session_state.get("_pins_cmd")},
                on_stored_change=_noop, on_ack_change=_noop, on_pins_change=_noop, on_pins_ack_change=_noop)


def queue_pins(pins):
    """Ask the browser to keep this pin list."""
    st.session_state["_pins_cmd"] = {"nonce": uuid.uuid4().hex, "list": list(pins)}
