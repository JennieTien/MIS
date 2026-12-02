import { post, session } from "../api.js";
import { refreshUser, takeNext, navigate } from "../app.js";
import { esc, run, toast } from "../ui.js";

export async function render(view) {
  view.className = "view narrow";
  if (session.user) { navigate("me"); return; }

  let mode = "login";
  let email = "";
  const draw = () => {
    const registering = mode === "register";
    view.innerHTML = `
      <div class="hero"><h1>NCCU Dorm Market</h1></div>
      <div class="card stack" style="margin-top:18px">
        <h2>${registering ? "\u5efa\u7acb\u5e33\u865f" : "\u5bc6\u78bc\u767b\u5165"}</h2>
        <p class="muted small">\u50c5\u9650 @g.nccu.edu.tw \u4fe1\u7bb1\u8a3b\u518a\u3002\u672c\u7ad9\u4e0d\u5bc4\u9a57\u8b49\u4fe1\uff0c\u7121\u6cd5\u78ba\u8a8d\u4f60\u64c1\u6709\u6b64\u4fe1\u7bb1\uff0c\u8acb\u52ff\u4f7f\u7528\u4ed6\u4eba\u4fe1\u7bb1\u3002</p>
        <form id="credentials" class="stack">
          <div class="field"><label for="email">\u653f\u5927\u4fe1\u7bb1</label>
            <input id="email" class="input" type="email" inputmode="email" autocomplete="email" placeholder="name@g.nccu.edu.tw" value="${esc(email)}" required></div>
          <div class="field"><label for="password">\u5bc6\u78bc</label>
            <input id="password" class="input" type="password" minlength="8" maxlength="128" autocomplete="${registering ? "new-password" : "current-password"}" required>
            ${registering ? '<p class="tiny muted">\u5bc6\u78bc\u81f3\u5c11 8 \u500b\u5b57\u5143\u3002</p>' : '<p class="tiny muted">\u5fd8\u8a18\u5bc6\u78bc\u8acb\u806f\u7d61\u7db2\u7ad9\u7ba1\u7406\u54e1\u91cd\u8a2d\u3002</p>'}</div>
          ${registering ? `<div class="field"><label for="password-confirm">\u78ba\u8a8d\u5bc6\u78bc</label><input id="password-confirm" class="input" type="password" autocomplete="new-password" required></div>` : ""}
          <button class="btn block lg" type="submit">${registering ? "\u8a3b\u518a" : "\u767b\u5165"}</button>
        </form>
        <button class="btn ghost block" id="toggle" type="button">${registering ? "\u5df2\u6709\u5e33\u865f\uff1f\u524d\u5f80\u767b\u5165" : "\u9084\u6c92\u6709\u5e33\u865f\uff1f\u7acb\u5373\u8a3b\u518a"}</button>
      </div>`;

    view.querySelector("#toggle").addEventListener("click", () => {
      email = view.querySelector("#email").value.trim();
      mode = registering ? "login" : "register";
      draw();
    });
    view.querySelector("#password-confirm")?.addEventListener("input", (event) => {
      event.currentTarget.setCustomValidity("");
    });
    view.querySelector("#credentials").addEventListener("submit", (event) => {
      event.preventDefault();
      email = view.querySelector("#email").value.trim();
      const password = view.querySelector("#password").value;
      if (registering && password !== view.querySelector("#password-confirm").value) {
        const confirm = view.querySelector("#password-confirm");
        confirm.setCustomValidity("\u5169\u6b21\u8f38\u5165\u7684\u5bc6\u78bc\u4e0d\u4e00\u81f4\u3002");
        confirm.reportValidity();
        return;
      }
      run(event.submitter, async () => {
        const endpoint = registering ? "/api/auth/register" : "/api/auth/login";
        const result = await post(endpoint, { email, password });
        session.token = result.token;
        await refreshUser();
        toast(registering ? "\u8a3b\u518a\u5b8c\u6210" : "\u767b\u5165\u6210\u529f");
        const next = takeNext();
        const roles = result.user.roles || [];
        navigate(next || (roles.includes("admin") ? "admin" : roles.includes("staff") ? "staff" : "market"));
      });
    });
  };

  draw();
}
