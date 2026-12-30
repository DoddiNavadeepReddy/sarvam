/* Shared UI helpers for Sarvam Voiceover Studio */
(() => {
  "use strict";

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[ch]));
  }

  function safeMediaUrl(value) {
    const raw = String(value || "").trim();
    if (!raw || raw.includes("\\")) return "";
    try {
      const url = new URL(raw, window.location.origin);
      if (url.origin !== window.location.origin) return "";
      if (!url.pathname.startsWith("/media/") || url.pathname.length <= "/media/".length) return "";
      if (/(?:^|\/)(?:\.\.|%2e%2e|%2e\.|\.%2e)(?:\/|$)/i.test(url.pathname)) return "";
      return escapeHtml(url.pathname + url.search);
    } catch (_) {
      return "";
    }
  }

  function initMotionToggle() {
    const toggle = document.getElementById("motionToggle");
    if (!toggle) return;
    toggle.addEventListener("click", () => {
      const paused = document.body.classList.toggle("motion-paused");
      toggle.textContent = paused ? "Resume motion" : "Pause motion";
    });
  }

  function initDialogLightDismiss() {
    if ("closedBy" in HTMLDialogElement.prototype) return;
    const isBackdropOutside = (e, dialog) => {
      if (e.target !== dialog) return false;
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    for (const dialog of document.querySelectorAll('dialog[closedby="any"]')) {
      let pressedOutside = false;
      dialog.addEventListener("pointerdown", (e) => {
        pressedOutside = isBackdropOutside(e, dialog);
      });
      dialog.addEventListener("pointercancel", () => {
        pressedOutside = false;
      });
      dialog.addEventListener("close", () => {
        pressedOutside = false;
      });
      dialog.addEventListener("pointerup", (e) => {
        const shouldClose = pressedOutside && isBackdropOutside(e, dialog);
        pressedOutside = false;
        if (shouldClose) dialog.close();
      });
    }
  }

  function initAccessibleValidation() {
    const supportsUserInvalid = CSS.supports("selector(:user-invalid)");
    const dirtyState = new WeakMap();
    const flagged = new WeakSet();
    const announced = new WeakSet();
    const announcers = new WeakMap();
    let announceTimer = null;
    let announcedField = null;
    let activeAnnouncer = null;

    const getAnnouncer = (el) => {
      const dialogRoot = el.closest?.("dialog[open]");
      const host = dialogRoot || document.body;
      let region = announcers.get(host);
      if (!region || !region.isConnected || region.parentElement !== host) {
        region = document.createElement("div");
        region.setAttribute("aria-live", "polite");
        region.className = "visually-hidden";
        host.append(region);
        announcers.set(host, region);
      }
      return region;
    };

    getAnnouncer(document.body);
    document.querySelectorAll("dialog").forEach((dialog) => {
      const region = document.createElement("div");
      region.setAttribute("aria-live", "polite");
      region.className = "visually-hidden";
      dialog.append(region);
      announcers.set(dialog, region);
    });

    const linkError = (el, shown) => {
      const errorId = el.dataset.error;
      if (!errorId) return;
      const ids = (el.getAttribute("aria-describedby") || "")
        .split(/\s+/)
        .filter((id) => id && id !== errorId);
      if (shown) ids.push(errorId);
      if (ids.length) el.setAttribute("aria-describedby", ids.join(" "));
      else el.removeAttribute("aria-describedby");
    };

    const spokenText = (node) => {
      const copy = node.cloneNode(true);
      copy.querySelectorAll('[aria-hidden="true"]').forEach((n) => n.remove());
      copy.querySelectorAll('[role="img"][aria-label]').forEach((n) => {
        n.replaceWith(`${n.getAttribute("aria-label")}: `);
      });
      return copy.textContent.replace(/\s+/g, " ").trim();
    };

    const announceError = (el) => {
      const error = document.getElementById(el.dataset.error);
      if (!error) return;
      const label = el.labels?.[0] ? `${spokenText(el.labels[0])}: ` : "";
      const region = getAnnouncer(el);
      clearTimeout(announceTimer);
      if (activeAnnouncer && activeAnnouncer !== region) activeAnnouncer.textContent = "";
      region.textContent = "";
      activeAnnouncer = region;
      announcedField = el;
      announceTimer = setTimeout(() => {
        announced.add(el);
        region.textContent = label + spokenText(error);
      }, 500);
    };

    const isFieldInvalid = (el) => {
      if (supportsUserInvalid) return el.matches(":user-invalid");
      return el.classList.contains("user-invalid-fallback");
    };

    const syncAria = (el, announce = false) => {
      if (!el.matches?.("input, select, textarea")) return;
      const invalid = isFieldInvalid(el);
      if (invalid) {
        if (announce && !announced.has(el)) {
          announceError(el);
        }
        el.setAttribute("aria-invalid", "true");
        linkError(el, true);
        flagged.add(el);
      } else if (flagged.has(el) || el.getAttribute("aria-invalid") !== "true") {
        el.setAttribute("aria-invalid", "false");
        linkError(el, false);
        flagged.delete(el);
        announced.delete(el);
        if (announcedField === el) {
          clearTimeout(announceTimer);
          if (activeAnnouncer) activeAnnouncer.textContent = "";
        }
      }
    };

    const updateFallback = (el) => {
      if (supportsUserInvalid || !el.checkValidity) return;
      const isValid = el.validity.valid;
      el.classList.toggle("user-invalid-fallback", !isValid);
      el.classList.toggle("user-valid-fallback", isValid);
    };

    document.querySelectorAll("input, select, textarea").forEach((el) => syncAria(el));

    document.addEventListener("blur", (e) => {
      const target = e.target;
      if (!supportsUserInvalid && target.matches?.("input, select, textarea")) {
        const state = dirtyState.get(target) || { hasInteracted: false, hasBlurred: false };
        state.hasBlurred = true;
        dirtyState.set(target, state);
        if (state.hasInteracted) updateFallback(target);
      }
      syncAria(target, true);
    }, true);

    document.addEventListener("input", (e) => {
      const target = e.target;
      if (!supportsUserInvalid && target.matches?.("input, select, textarea")) {
        const state = dirtyState.get(target) || { hasInteracted: false, hasBlurred: false };
        state.hasInteracted = true;
        dirtyState.set(target, state);
        if (state.hasBlurred) updateFallback(target);
      }
      if (target.matches?.("input, select, textarea")) syncAria(target);
    });

    document.addEventListener("change", (e) => {
      const target = e.target;
      if (!supportsUserInvalid && target.matches?.("input, select, textarea")) {
        const state = dirtyState.get(target) || { hasInteracted: false, hasBlurred: false };
        state.hasInteracted = true;
        dirtyState.set(target, state);
        if (state.hasBlurred) updateFallback(target);
      }
      syncAria(target, true);
    }, true);

    document.addEventListener("invalid", (e) => {
      const target = e.target;
      if (!supportsUserInvalid) {
        dirtyState.set(target, { hasInteracted: true, hasBlurred: true });
        updateFallback(target);
      }
      announced.add(target);
      syncAria(target);
    }, true);

    document.addEventListener("reset", (e) => {
      setTimeout(() => {
        const controls = e.target.elements || [];
        for (const el of controls) {
          dirtyState.delete(el);
          el.classList.remove("user-invalid-fallback", "user-valid-fallback");
          syncAria(el);
        }
      });
    }, true);
  }

  function requestError(status, detail) {
    let message = "";
    if (Array.isArray(detail)) {
      message = detail
        .map((item) => (item && typeof item === "object" ? item.msg || JSON.stringify(item) : String(item || "")))
        .filter(Boolean)
        .join("; ");
    } else if (detail && typeof detail === "object") {
      message = detail.msg || JSON.stringify(detail);
    } else {
      message = String(detail || "");
    }
    let err;
    if (status === 401 || /Sarvam returned HTTP 401\b/.test(message)) {
      err = new Error(message || "Please sign in to continue (401).");
    } else if (status === 402 || /Sarvam returned HTTP 402\b/.test(message)) {
      err = new Error("No credits are available for this request (402).");
    } else if (/Sarvam returned HTTP 403\b/.test(message)) {
      err = new Error("The API key was rejected (403). Check your key and try again.");
    } else if (status === 403) {
      err = new Error(message || "Access denied (403).");
    } else if (status === 429 || /Sarvam returned HTTP 429\b/.test(message)) {
      err = new Error("Too many requests. Please wait and try again (429).");
    } else {
      err = new Error(message || ("Request failed (HTTP " + status + ")."));
    }
    err.status = status;
    return err;
  }

  window.StudioUI = {
    escapeHtml,
    safeMediaUrl,
    requestError,
  };

  initMotionToggle();
  initDialogLightDismiss();
  initAccessibleValidation();
})();
