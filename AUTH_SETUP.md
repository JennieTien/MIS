# Email＋密碼登入設定

網站不再寄送驗證信。使用者以 `@g.nccu.edu.tw` 信箱和至少 8 個字元的密碼註冊、登入。密碼會以加鹽 PBKDF2 雜湊保存；連續輸入錯誤密碼會暫時限制登入。

由於不再驗證信箱，系統無法確認使用者真的擁有輸入的信箱，請勿使用他人的信箱註冊。忘記密碼時也不會寄送重設信，需由管理員在伺服器上重設。

## 啟動網站

將 `.env.example` 複製為 `.env`，再執行：

```sh
docker compose up -d --build
```

允許註冊的信箱網域由 `DX_EMAIL_DOMAIN` 設定，預設為 `g.nccu.edu.tw`。

## 建立第一個管理員

管理員信箱不能自行註冊。容器啟動後，在伺服器終端機執行：

```sh
docker compose exec -it dorm-exchange python -m backend.manage_account --email admin@g.nccu.edu.tw --admin
```

指令會安全地提示輸入密碼，輸入內容不會顯示。若不是使用 Docker，請在專案資料夾執行 `python -m backend.manage_account --email admin@g.nccu.edu.tw --admin`。

同一指令也可為既有帳號設定或重設密碼；一般帳號不需要加上 `--admin`。這次修改前建立的帳號沒有密碼，需由管理員各自設定一次。

## 示範帳號

僅供本機示範時，啟動前設定 `DX_SEED_DEMO=1`。示範帳號的密碼由 `DX_DEMO_PASSWORD` 設定；程式預設為 `NCCU-demo-2026`。公開部署時請關閉示範資料。
