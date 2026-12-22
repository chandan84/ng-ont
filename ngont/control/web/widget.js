/* ng-ont chat. Put this on any page:
   <script src="https://YOUR-APP/widget.js" data-site="1" data-token-url="/ngont-token" defer></script>
   data-token-url: an address on YOUR server that returns {"token": "..."} for the signed-in user. See docs/playbook.md. */
(() => {
  const s = document.currentScript, base = new URL(s.src).origin, site = s.dataset.site || "0", tokenUrl = s.dataset.tokenUrl;
  const style = (e, css) => { e.style.cssText = css; return e; };
  const frame = style(document.createElement("iframe"), "position:fixed;right:20px;bottom:84px;width:min(410px,calc(100vw - 24px));height:min(640px,calc(100vh - 110px));border:1px solid #c8ccd2;border-radius:16px;background:#fff;box-shadow:0 18px 50px #11121333;z-index:2147483000");
  frame.title = "Rules chat"; frame.hidden = true; frame.style.display = "none";
  const b = style(document.createElement("button"), "position:fixed;right:20px;bottom:20px;padding:13px 20px;border:0;border-radius:99px;background:#111213;color:#fff;font:600 15px 'Public Sans',system-ui,sans-serif;cursor:pointer;z-index:2147483000");
  b.type = "button"; b.textContent = s.dataset.label || "Ask about a rule"; b.setAttribute("aria-expanded", "false");
  b.onclick = () => { const open = frame.style.display === "none"; if (open && !frame.src) frame.src = `${base}/widget?site=${encodeURIComponent(site)}`; frame.hidden = !open; frame.style.display = open ? "block" : "none"; b.setAttribute("aria-expanded", open); };
  addEventListener("message", async (e) => {
    if (e.origin !== base || e.source !== frame.contentWindow || e.data?.type !== "ngont:need-token" || !tokenUrl) return;
    const r = await fetch(tokenUrl, { method: "POST", credentials: "same-origin" }); if (r.ok) frame.contentWindow.postMessage({ type: "ngont:token", token: (await r.json()).token }, base);
  });
  document.body.append(frame, b);
})();
