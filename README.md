# Clerka — Hausa/English WhatsApp Bookkeeping Bot

Voice-first WhatsApp bookkeeping assistant for Nigerian market traders.

## Phase 1: Test the AI Brain Locally
```powershell
.\.venv\Scripts\python.exe test_brain.py --demo
.\.venv\Scripts\python.exe test_brain.py
```

## Phase 2: Run the WhatsApp Cloud API Webhook Server

1. **Fill in your Meta WhatsApp credentials in `.env`** (see `.env.example`):
   - `WHATSAPP_VERIFY_TOKEN` (any secret string you choose, e.g. `clerka_verify_2026`)
   - `WHATSAPP_ACCESS_TOKEN` (from Meta Developers → WhatsApp → API Setup)
   - `WHATSAPP_PHONE_NUMBER_ID` (from Meta Developers → WhatsApp → API Setup)

2. **Start the local FastAPI server:**
   ```powershell
   .\.venv\Scripts\uvicorn.exe app:app --reload --port 8000
   ```

3. **Expose port `8000` to Meta with a free HTTPS tunnel** (in a second terminal):
   - Using ngrok: `ngrok http 8000`
   - Or Cloudflare Quick Tunnel (no account needed): `cloudflared tunnel --url http://localhost:8000`

4. **Paste the HTTPS URL in Meta Developer Dashboard → WhatsApp → Configuration:**
   - **Callback URL:** `https://<your-tunnel-url>/webhook`
   - **Verify Token:** the exact value of `WHATSAPP_VERIFY_TOKEN` in `.env`
   - Click **Verify and Save**, then subscribe to the **`messages`** webhook field.

5. **Send a Hausa/English voice note from your phone** to Meta's free test WhatsApp number and watch Clerka reply in ~3–4 seconds!
