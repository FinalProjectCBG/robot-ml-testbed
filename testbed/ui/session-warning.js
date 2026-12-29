"use strict";

// Only explicit interaction can extend a visit. Passive status checks never do.
(() => {
  const banner = document.getElementById("session-warning");
  const message = document.getElementById("session-deadline");
  const stay = document.getElementById("stay-signed-in");
  let token, timer, sequence = 0, lastActive = 0;

  async function check(active = false) {
    if (!token) return;
    const request = ++sequence;
    const options = {headers: {"X-CSRF-Token": token}};
    if (active) {
      options.method = "POST";
      options.headers["Content-Type"] = "application/json";
      options.body = "{}";
    }
    try {
      const response = await fetch("/api/session-time", options);
      const data = await response.json();
      if (request !== sequence) return;
      if (!response.ok) return location.replace("/");
      banner.hidden = data.remaining > 300;
      if (banner.hidden) return;
      const minutes = Math.ceil(data.remaining / 60);
      const duration = minutes === 1 ? "1 minute" : minutes + " minutes";
      stay.hidden = data.limit === "maximum";
      const reason = stay.hidden ? "Your eight-hour session ends" : "You’ll be signed out for inactivity";
      const text = `${reason} in ${duration}. Temporary work will be cleared.`;
      if (message.textContent !== text) message.textContent = text;
    } catch {
      if (request === sequence) location.replace("/");
    }
  }

  window.watchSession = csrf => {
    token = csrf;
    sequence++;
    clearInterval(timer);
    banner.hidden = true;
    if (!token) return;
    lastActive = Date.now();
    check();
    timer = setInterval(check, 4000);
  };
  stay.onclick = () => check(true);
  function activity(event) {
    if (event.target === stay || Date.now() - lastActive < 15000) return;
    lastActive = Date.now();
    check(true);
  }
  for (const event of ["pointerdown", "keydown", "input"]) document.addEventListener(event, activity);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) check(); });
  window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
})();
