"use strict";

for (const button of document.querySelectorAll("#plugin-choices .guide-link[aria-haspopup=dialog]")) {
  const guide = document.getElementById(button.getAttribute("aria-controls"));
  button.onclick = () => {
    const example = guide.querySelector("a[download]:not([href])");
    if (example) {
      const file = new Blob([guide.querySelector("pre").textContent], {type: "application/json"});
      example.href = URL.createObjectURL(file);
    }
    guide.showModal();
    guide.scrollTop = 0;
    const ids = guide.querySelector("#guide-attack-types");
    if (ids) {
      ids.textContent = "loading…";
      api("attack-types").then(types => {
        ids.textContent = Object.keys(types).join(", ") || "unavailable";
      }).catch(() => { ids.textContent = "unavailable. Reopen this guide to retry"; });
    }
  };
  guide.querySelector("button").onclick = () => guide.close();
  for (const link of guide.querySelectorAll("a[download][href]")) {
    link.onclick = async event => {
      event.preventDefault();
      const status = guide.querySelector("[role=status]");
      status.textContent = "";
      try {
        const response = await fetch(link.href);
        if (!response.ok) throw new Error();
        const download = document.createElement("a");
        download.download = link.download;
        download.href = URL.createObjectURL(await response.blob());
        download.click();
        setTimeout(() => URL.revokeObjectURL(download.href), 1000);
      } catch {
        status.textContent = link.download + " is unavailable. Check the bundled files and your session, then retry.";
      }
    };
  }
}
