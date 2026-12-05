import { post, session } from "../api.js";
import { refreshUser, takeNext, navigate } from "../app.js";
import { esc, icon, run, toast } from "../ui.js";

export async function render(view) {
  view.className = "view narrow";
  if (session.user) { navigate("me"); return; }
  let email = "";
  const step1 = () => {
    view.innerHTML = `
      <div class="hero"><h1>NCCU Dorm Market</h1></div>
      <div class="card stack" style="margin-top:18px">
        <h2>政大信箱登入</h2>
        <p class="muted small">僅限 @g.nccu.edu.tw 信箱。我們會寄送 6 位數驗證碼到您的信箱。</p>
        <form id="f1" class="stack">
          <div class="field"><label for="em">政大信箱</label>
            <input id="em" class="input" type="email" inputmode="email" autocomplete="email" placeholder="學號@g.nccu.edu.tw" value="${esc(email)}" required></div>
          <button class="btn block lg" type="submit">寄送驗證碼</button>
        </form>
      </div>
      <p class="center tiny muted" style="margin-top:14px">商品審核人員請由 <a href="#/review/login">審核後台登入</a></p>`;
    view.querySelector("#f1").addEventListener("submit", (e) => {
      e.preventDefault();
      email = view.querySelector("#em").value.trim();
      run(e.submitter, async () => {
        const r = await post("/api/auth/request-code", { email });
        step2(r.dev_code);
      });
    });
  };
  const step2 = (devCode) => {
    view.innerHTML = `
      <button class="back" id="bk">${icon("chevL")} 更換信箱</button>
      <div class="card stack">
        <h2>輸入驗證碼</h2>
        <p class="muted small">驗證碼已寄至 <strong>${esc(email)}</strong>，10 分鐘內有效。</p>
        ${devCode ? `<div class="notice demo"><strong>Dev 模式</strong>：尚未設定寄信服務，驗證碼為 <code style="font-size:16px">${esc(devCode)}</code>（正式環境不會顯示）。</div>` : ""}
        <form id="f2" class="stack">
          <input id="cd" class="input" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="6 位數驗證碼" style="font-size:22px;letter-spacing:.3em;text-align:center" required>
          <button class="btn block lg" type="submit">登入</button>
        </form>
        <button class="btn ghost block" id="rs">重新寄送</button>
      </div>`;
    view.querySelector("#bk").addEventListener("click", step1);
    view.querySelector("#cd").focus();
    view.querySelector("#rs").addEventListener("click", (e) => run(e.currentTarget, async () => {
      const r = await post("/api/auth/request-code", { email });
      toast("已重新寄送");
      step2(r.dev_code);
    }));
    view.querySelector("#f2").addEventListener("submit", (e) => {
      e.preventDefault();
      run(e.submitter, async () => {
        const r = await post("/api/auth/verify", { email, code: view.querySelector("#cd").value.trim() });
        session.token = r.token;
        await refreshUser();
        toast(`歡迎，${r.user.name}`);
        const roles = r.user.roles;
        const next = takeNext();
        navigate(next || (roles.includes("admin") ? "admin" : roles.includes("staff") ? "staff" : ""));
      });
    });
  };
  step1();
}
