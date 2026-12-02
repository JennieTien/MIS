import { get, post } from "../api.js";
import { esc, fmtDateTime, icon } from "../ui.js";

export async function render(view) {
  view.className = "view narrow";
  const list = await get("/api/notifications");
  view.innerHTML = `
    <a class="back" href="#/me">${icon("chevL")} 我的</a>
    <h1 class="page-title">Notifications<span class="en">通知</span></h1>
    ${list.length ? list.map((n) => `<div class="card" style="${n.read || n.broadcast ? "" : "border-left:3px solid var(--primary)"}">
      <div class="row between"><strong>${esc(n.title)}</strong>${n.broadcast ? '<span class="badge info">系統公告</span>' : ""}</div>
      <p class="small" style="margin:4px 0">${esc(n.body)}</p><div class="tiny muted">${fmtDateTime(n.created_at)}</div></div>`).join("")
      : `<div class="empty">${icon("bell")}<p>目前沒有通知</p></div>`}`;
  post("/api/notifications/read").catch(() => {});
}
