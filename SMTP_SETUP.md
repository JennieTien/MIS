# 政大信箱驗證設定

登入不需要密碼：使用者輸入 `@g.nccu.edu.tw` 信箱，系統寄出 6 位數驗證碼，輸入正確即登入。第一次驗證成功的信箱會自動建立 Buyer + Seller 帳號；`DX_ADMIN_EMAILS` 中的信箱第一次登入時會成為 Admin。

- 驗證碼 10 分鐘內有效、只能使用一次，資料庫只存雜湊值
- 同一信箱 30 秒內不能重複寄送；輸錯 5 次後需重新寄送
- 寄送新驗證碼時，舊的驗證碼會失效

## 本機開發（Dev 模式）

`DX_DEV_MODE=1`（直接執行 uvicorn 時的預設）且沒有設定 `SMTP_HOST` 時，不會真的寄信：驗證碼會印在後端 log，登入頁也會以「Dev 模式」標示顯示驗證碼。正式環境不會顯示。

## 正式寄信（Docker Compose）

1. 將 `.env.example` 複製為 `.env`。
2. 填入寄件信箱的 SMTP 設定。Gmail 請使用「應用程式密碼」，不要用帳號本身的密碼；學校管理的帳號可能需要使用學校核可的 SMTP 主機。
3. 啟動或重新啟動：

   ```sh
   docker compose up -d --build
   ```

範例使用 port 587 + STARTTLS。若服務商要求 SSL（通常是 port 465），設定 `SMTP_SECURITY=ssl`。允許的信箱網域由 `DX_EMAIL_DOMAIN` 設定，預設 `g.nccu.edu.tw`。

Docker 映像檔與 compose 都固定 `DX_DEV_MODE=0`：沒有設定 SMTP 時，寄送驗證碼會回傳錯誤（HTTP 503），而不是把驗證碼印在 log。

## 其他主機

在主機的環境變數或 secrets 設定中加入 `.env.example` 的變數，並保持 `DX_DEV_MODE=0`。不要提交 `.env`，也不要把 SMTP 密碼寫進程式碼。

## 確認寄送成功

在登入頁輸入信箱並寄送驗證碼，到收件匣和垃圾郵件匣確認。寄送成功時 API 回應 `channel: smtp`；失敗時回傳 HTTP 503，並刪除該驗證碼，使用者可重新寄送。後端 log 會記錄 SMTP 連線錯誤，但不會印出正式環境的驗證碼或 SMTP 密碼。

## Render 免費方案（Brevo API）

Render 免費方案擋住 SMTP 連接埠（25、465、587），寄信會逾時。請改設定 `BREVO_API_KEY` 與 `BREVO_SENDER`（Brevo 已驗證的寄件信箱），程式會改走 HTTPS API，並忽略 SMTP 設定。步驟見 README「部署到 Render」。
