# Clerka — Phase 4 Production Deployment Guide (~10 Minutes, ₦0 to Start)

Follow these 4 steps to move Clerka off your laptop onto **24/7 cloud servers (~2.5–3.5s reply speed)** with a **never-expiring Meta token** and **Supabase PostgreSQL**.

---

## Step 1: Create a Permanent (Never-Expiring) Meta Access Token (2 mins)

1. Open **Meta Business Settings** → [business.facebook.com/settings](https://business.facebook.com/settings) and select your **`Clerka`** Business portfolio.
2. In the left sidebar, click **Users → System users → Add**:
   - Name: `clerka-bot`
   - Role: **Admin** → Create system user.
3. Click **`clerka-bot` → Assign assets**:
   - Under **Apps**, select **`Clerka`** and toggle **Full control (Manage app)** → Save.
   - Under **WhatsApp accounts**, select your test/business WhatsApp account and toggle **Full control** → Save.
4. Click **Generate token**:
   - Select App: **`Clerka`**
   - Expiration: **Never**
   - Permissions: check **`whatsapp_business_messaging`** and **`whatsapp_business_management`**.
   - Click **Generate token** and save it safely — this token **never expires**!

---

## Step 2: Create a Free Supabase PostgreSQL Database (2 mins)

1. Go to [supabase.com](https://supabase.com) → **Start your project** (free tier).
2. Create a new project named **`clerka`** (choose **EU West / Frankfurt** region — lowest latency to Nigeria & Render Frankfurt!).
3. Click **Connect** (top bar) → **ORM / SQLAlchemy / URI** → copy the **Session Pooler** URI (port `5432` or `6543`):
   ```
   postgresql://postgres.<ref>:<your-password>@aws-0-eu-central-1.pooler.supabase.com:5432/postgres
   ```
   *(Clerka automatically creates the `users`, `transactions`, and `debts` tables on startup — no manual SQL needed!)*

---

## Step 3: Deploy Clerka 24/7 on Render (Free Tier) or Railway (3 mins)

1. Create a **private GitHub repository** (e.g., `clerka`) and push this folder:
   ```powershell
   git remote add origin https://github.com/<your-username>/clerka.git
   git branch -M main
   git push -u origin main
   ```
2. Go to [render.com](https://render.com) → **New → Blueprint** (or **New → Web Service**) → select your `clerka` GitHub repo (Render reads `render.yaml` + `Dockerfile` automatically!).
3. Enter your Environment Variables in Render:
   - `GEMINI_API_KEY` — your Gemini key
   - `WHATSAPP_ACCESS_TOKEN` — your **Permanent System User token** from Step 1
   - `WHATSAPP_PHONE_NUMBER_ID` — `1491734200693878` (or your production phone number ID)
   - `WHATSAPP_VERIFY_TOKEN` — `clerka_verify_2026`
   - `DATABASE_URL` — your Supabase URI from Step 2
   - `PUBLIC_BASE_URL` — `https://<your-service>.onrender.com`
   - `ADMIN_API_KEY` — any secret string (e.g. `clerka_admin_2026`)
4. Click **Deploy**! Once live, verify:
   `https://<your-service>.onrender.com/health` → should show `"database_backend": "postgresql"`!

*(Tip: Render’s free tier sleeps after 15 mins of inactivity. Set up a free 5-minute ping on [uptimerobot.com](https://uptimerobot.com) hitting `https://<your-service>.onrender.com/health` so Clerka stays 100% awake & fast all day!)*

---

## Step 4: Point Meta Webhook to Render & Onboard 3–5 Pilot Shops (2 mins)

1. In Meta Developers → **Clerka → WhatsApp → Configuration**:
   - Update **Callback URL** to: `https://<your-service>.onrender.com/webhook`
   - Verify token: `clerka_verify_2026` → **Verify and save**.
2. Add your **first 3–5 pilot shop owners' WhatsApp numbers**:
   - While using Meta's free test number, whitelist up to **5 recipient phone numbers** (Step 1 → Manage phone number list).
   - Have each trader send **"Hi"** or **"Sannu"** first so Clerka sends them the Hausa/English Welcome Guide!
3. Check your live pilot metrics anytime:
   ```powershell
   Invoke-RestMethod -Uri "https://<your-service>.onrender.com/admin/stats" -Headers @{"X-Admin-Key"="<your-admin-key>"}
   ```
