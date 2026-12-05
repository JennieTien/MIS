// API 呼叫封裝：自動帶入登入 token，錯誤統一丟出 ApiError
const TOKEN_KEY = "dx_token";

export class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

export const session = {
  get token() { try { return localStorage.getItem(TOKEN_KEY); } catch { return null; } },
  set token(v) { try { v ? localStorage.setItem(TOKEN_KEY, v) : localStorage.removeItem(TOKEN_KEY); } catch {} },
  user: null,
};

export async function api(path, { method = "GET", body, form } = {}) {
  // X-Requested-With：審核後台等使用 Cookie Session 的 API 用來擋跨站請求（CSRF）
  const headers = { "X-Requested-With": "XMLHttpRequest" };
  if (session.token) headers.Authorization = `Bearer ${session.token}`;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  let res;
  try {
    res = await fetch(path, { method, headers, body: payload });
  } catch {
    throw new ApiError(0, "無法連線到伺服器");
  }
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    let msg = (data && data.detail) || `發生錯誤（${res.status}）`;
    if (Array.isArray(msg)) msg = msg.map((d) => d.msg).join("；");
    // 審核後台使用獨立的 Cookie Session：它的 401 不代表一般使用者的登入失效
    if (res.status === 401 && session.token && !path.startsWith("/api/reviewer")) { session.token = null; session.user = null; }
    throw new ApiError(res.status, msg);
  }
  return data;
}

export const get = (p) => api(p);
export const post = (p, body = {}) => api(p, { method: "POST", body });
export const patch = (p, body) => api(p, { method: "PATCH", body });
export const put = (p, body) => api(p, { method: "PUT", body });
export const del = (p) => api(p, { method: "DELETE" });
