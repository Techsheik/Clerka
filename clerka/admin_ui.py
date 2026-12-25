"""Self-contained Founder Admin Panel HTML for Clerka (served at GET /admin)."""

ADMIN_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Clerka — Owner Admin Panel</title>
  <style>
    :root {
      --bg: #0b1116;
      --card: #121b23;
      --border: #1f2e3b;
      --text: #edf3f8;
      --muted: #8ea4b8;
      --accent: #10b981;
      --accent-hover: #059669;
      --warn: #f59e0b;
      --danger: #ef4444;
      --blue: #3b82f6;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
      padding: 20px;
    }
    .container { max-width: 1180px; margin: 0 auto; }
    header {
      display: flex; justify-content: space-between; align-items: center;
      flex-wrap: wrap; gap: 12px; margin-bottom: 24px;
      padding-bottom: 16px; border-bottom: 1px solid var(--border);
    }
    .brand { display: flex; align-items: center; gap: 10px; }
    .brand h1 { font-size: 1.4rem; font-weight: 700; }
    .pill {
      font-size: 0.75rem; padding: 3px 10px; border-radius: 999px;
      background: rgba(16,185,129,0.15); color: var(--accent); font-weight: 600;
    }
    .card {
      background: var(--card); border: 1px solid var(--border);
      border-radius: 12px; padding: 18px; margin-bottom: 20px;
    }
    .login-box { max-width: 420px; margin: 80px auto; text-align: center; }
    .login-box h2 { margin-bottom: 8px; }
    .login-box p { color: var(--muted); font-size: 0.9rem; margin-bottom: 18px; }
    input, select {
      background: #0d151c; color: var(--text); border: 1px solid var(--border);
      border-radius: 8px; padding: 10px 12px; font-size: 0.9rem; width: 100%;
    }
    input:focus, select:focus { outline: none; border-color: var(--accent); }
    button {
      background: var(--accent); color: #04130d; border: none; border-radius: 8px;
      padding: 9px 14px; font-weight: 600; font-size: 0.85rem; cursor: pointer;
      transition: background 0.15s;
    }
    button:hover { background: var(--accent-hover); }
    button.secondary { background: #1e2d3b; color: var(--text); }
    button.secondary:hover { background: #293c4d; }
    button.danger { background: rgba(239,68,68,0.18); color: #fca5a5; }
    button.danger:hover { background: rgba(239,68,68,0.32); }
    button.sm { padding: 5px 9px; font-size: 0.76rem; }
    .kpis {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 14px; margin-bottom: 20px;
    }
    .kpi-label { color: var(--muted); font-size: 0.8rem; margin-bottom: 4px; }
    .kpi-value { font-size: 1.55rem; font-weight: 700; }
    .form-grid {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
      gap: 10px; align-items: end;
    }
    label { display: block; font-size: 0.78rem; color: var(--muted); margin-bottom: 4px; }
    table { width: 100%; border-collapse: collapse; font-size: 0.86rem; }
    th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border); vertical-align: top; }
    th { color: var(--muted); font-weight: 600; font-size: 0.76rem; text-transform: uppercase; letter-spacing: 0.04em; }
    .table-wrap { overflow-x: auto; }
    .badge {
      display: inline-block; padding: 2px 8px; border-radius: 999px;
      font-size: 0.72rem; font-weight: 600; text-transform: uppercase;
    }
    .b-active { background: rgba(16,185,129,0.18); color: #34d399; }
    .b-trial { background: rgba(59,130,246,0.18); color: #60a5fa; }
    .b-expired { background: rgba(245,158,11,0.18); color: #fbbf24; }
    .b-blocked { background: rgba(239,68,68,0.18); color: #f87171; }
    .actions { display: flex; flex-wrap: wrap; gap: 5px; }
    .muted { color: var(--muted); font-size: 0.8rem; }
    .hidden { display: none; }
    .error-msg { color: #fca5a5; font-size: 0.85rem; margin-top: 10px; }
    .section-title { font-size: 1rem; font-weight: 700; margin-bottom: 12px; display: flex; justify-content: space-between; align-items: center; }
  </style>
</head>
<body>
  <div class="container">
    <!-- Login Screen -->
    <div id="loginView" class="card login-box">
      <h2>🔐 Clerka Admin</h2>
      <p>Enter your <code>ADMIN_API_KEY</code> to manage shops, plans, and live transactions.</p>
      <input id="adminKeyInput" type="password" placeholder="Enter ADMIN_API_KEY" />
      <div style="margin-top:12px;">
        <button onclick="login()" style="width:100%;">Sign In</button>
      </div>
      <div id="loginError" class="error-msg"></div>
    </div>

    <!-- Dashboard Screen -->
    <div id="dashView" class="hidden">
      <header>
        <div class="brand">
          <h1>📒 Clerka Admin Panel</h1>
          <span id="modeBadge" class="pill">Open Trial Mode</span>
        </div>
        <div style="display:flex; gap:8px;">
          <button class="secondary" onclick="loadStats()">↻ Refresh</button>
          <button class="danger" onclick="logout()">Sign Out</button>
        </div>
      </header>

      <div class="kpis">
        <div class="card">
          <div class="kpi-label">Registered Shops</div>
          <div id="kpiShops" class="kpi-value">0</div>
        </div>
        <div class="card">
          <div class="kpi-label">Logs This Month</div>
          <div id="kpiLogs" class="kpi-value">0</div>
        </div>
        <div class="card">
          <div class="kpi-label">Total Sales Tracked</div>
          <div id="kpiSales" class="kpi-value">₦0</div>
        </div>
        <div class="card">
          <div class="kpi-label">Open Bashi (Credit)</div>
          <div id="kpiBashi" class="kpi-value">₦0</div>
        </div>
      </div>

      <!-- Add / Pre-Authorize Shop -->
      <div class="card">
        <div class="section-title">➕ Add or Pre-Approve a Shop</div>
        <div class="form-grid">
          <div>
            <label>WhatsApp Phone (with 234)</label>
            <input id="newPhone" placeholder="2348012345678" />
          </div>
          <div>
            <label>Shop Name</label>
            <input id="newShop" placeholder="Malam Musa Provisions" />
          </div>
          <div>
            <label>Owner Name (optional)</label>
            <input id="newOwner" placeholder="Malam Musa" />
          </div>
          <div>
            <label>Plan</label>
            <select id="newPlan">
              <option value="pilot">Pilot (30d · 1,000 logs)</option>
              <option value="trial">Free Trial (14d · 150 logs)</option>
              <option value="starter">Starter ₦5k (30d · 150 logs)</option>
              <option value="pro">Shop Pro ₦12k (30d · 500 logs)</option>
            </select>
          </div>
          <div>
            <button onclick="addShop()" style="width:100%;">Save Shop</button>
          </div>
        </div>
        <div id="addMsg" class="muted" style="margin-top:8px;"></div>
      </div>

      <!-- Registered Shops Table -->
      <div class="card">
        <div class="section-title">🏪 Registered Shops</div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Shop &amp; Owner</th>
                <th>Phone</th>
                <th>Status / Plan</th>
                <th>Monthly Usage</th>
                <th>Expires</th>
                <th>Sales / Bashi</th>
                <th>Quick Actions</th>
              </tr>
            </thead>
            <tbody id="shopsBody"></tbody>
          </table>
        </div>
      </div>

      <!-- Live Recent Transactions -->
      <div class="card">
        <div class="section-title">🎙️ Recent Voice &amp; Text Logs (Last 25)</div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Time (WAT)</th>
                <th>Shop</th>
                <th>Type</th>
                <th>Details</th>
                <th>Amount</th>
                <th>Transcript</th>
              </tr>
            </thead>
            <tbody id="txBody"></tbody>
          </table>
        </div>
      </div>
    </div>
  </div>

  <script>
    const fmt = (n) => "₦" + Number(n || 0).toLocaleString();
    const esc = (s) => String(s ?? "").replace(/[&<>"']/g, m => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[m]));

    function getKey() { return sessionStorage.getItem("clerka_admin_key") || ""; }

    async function login() {
      const key = document.getElementById("adminKeyInput").value.trim();
      if (!key) return;
      sessionStorage.setItem("clerka_admin_key", key);
      const ok = await loadStats();
      if (!ok) {
        sessionStorage.removeItem("clerka_admin_key");
        document.getElementById("loginError").textContent = "Invalid ADMIN_API_KEY.";
      }
    }

    function logout() {
      sessionStorage.removeItem("clerka_admin_key");
      document.getElementById("dashView").classList.add("hidden");
      document.getElementById("loginView").classList.remove("hidden");
    }

    async function loadStats() {
      const key = getKey();
      if (!key) return false;
      try {
        const res = await fetch("/admin/stats", { headers: { "X-Admin-Key": key } });
        if (!res.ok) return false;
        const data = await res.json();
        document.getElementById("loginView").classList.add("hidden");
        document.getElementById("dashView").classList.remove("hidden");
        document.getElementById("modeBadge").textContent = data.invite_only ? "🔒 Invite-Only Mode" : "✅ 14-Day Free Trial Open";
        document.getElementById("kpiShops").textContent = data.total_shops;
        document.getElementById("kpiLogs").textContent = data.logs_this_month;
        document.getElementById("kpiSales").textContent = fmt(data.total_sales_tracked_naira);
        document.getElementById("kpiBashi").textContent = fmt(data.total_open_bashi_naira);

        const shopsBody = document.getElementById("shopsBody");
        shopsBody.innerHTML = data.shops.length ? data.shops.map(s => `
          <tr>
            <td><strong>${esc(s.shop_name)}</strong><div class="muted">${esc(s.owner_name)} · lang: ${esc(s.language)}</div></td>
            <td><code>${esc(s.phone)}</code></td>
            <td><span class="badge b-${esc(s.status)}">${esc(s.status)}</span> <span class="muted">${esc(s.plan)}</span></td>
            <td><strong>${s.logs_this_month}</strong> / ${s.monthly_limit}</td>
            <td>${esc(s.plan_expires_at)}</td>
            <td>${fmt(s.total_sales_naira)}<div class="muted">Bashi: ${fmt(s.open_bashi_naira)}</div></td>
            <td>
              <div class="actions">
                <button class="sm" style="background:#3b82f6;color:#fff;" onclick="inviteShop('${esc(s.phone)}')">📩 Invite</button>
                <button class="sm secondary" onclick="setPlan('${esc(s.phone)}','pilot','active')">Pilot</button>
                <button class="sm secondary" onclick="setPlan('${esc(s.phone)}','starter','active')">Starter</button>
                <button class="sm" onclick="setPlan('${esc(s.phone)}','pro','active')">Pro</button>
                ${s.status === 'blocked'
                  ? `<button class="sm secondary" onclick="setPlan('${esc(s.phone)}','${esc(s.plan)}','active')">Unblock</button>`
                  : `<button class="sm danger" onclick="setPlan('${esc(s.phone)}','${esc(s.plan)}','blocked')">Block</button>`
                }
              </div>
            </td>
          </tr>
        `).join("") : '<tr><td colspan="7" class="muted">No shops registered yet.</td></tr>';

        const txBody = document.getElementById("txBody");
        txBody.innerHTML = data.recent_transactions.length ? data.recent_transactions.map(t => `
          <tr>
            <td class="muted">${esc(t.time)}</td>
            <td><strong>${esc(t.shop)}</strong><div class="muted">${esc(t.phone)}</div></td>
            <td><span class="badge b-trial">${esc(t.intent)}</span></td>
            <td>${esc(t.item)}<div class="muted">Customer: ${esc(t.customer_name)}</div></td>
            <td><strong>${fmt(t.total_amount)}</strong>${t.balance_owed > 0 ? `<div class="muted">Bashi: ${fmt(t.balance_owed)}</div>` : ''}</td>
            <td class="muted" style="max-width:300px;">${esc(t.transcript)}</td>
          </tr>
        `).join("") : '<tr><td colspan="6" class="muted">No transactions logged yet.</td></tr>';
        return true;
      } catch (e) {
        return false;
      }
    }

    async function setPlan(phone, plan, status) {
      await fetch("/admin/shops", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Admin-Key": getKey() },
        body: JSON.stringify({ phone, plan, status }),
      });
      await loadStats();
    }

    async function inviteShop(phone) {
      const msgEl = document.getElementById("addMsg");
      msgEl.textContent = "⏳ Sending WhatsApp starter invite to " + phone + "...";
      try {
        const res = await fetch("/admin/shops/invite", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Admin-Key": getKey() },
          body: JSON.stringify({ phone }),
        });
        const data = await res.json();
        if (res.ok) {
          msgEl.textContent = "✅ Starter WhatsApp invite sent to " + phone + "! Tell them to reply Sannu or Hi.";
        } else {
          msgEl.textContent = "⚠️ Invite failed: " + (data.detail || "Check that the number is verified in Meta and token is valid.");
        }
      } catch (e) {
        msgEl.textContent = "⚠️ Network error sending invite.";
      }
    }

    async function addShop() {
      const phone = document.getElementById("newPhone").value.trim();
      const shop_name = document.getElementById("newShop").value.trim();
      const owner_name = document.getElementById("newOwner").value.trim();
      const plan = document.getElementById("newPlan").value;
      if (!phone) { document.getElementById("addMsg").textContent = "Enter a WhatsApp phone number."; return; }
      const res = await fetch("/admin/shops", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Admin-Key": getKey() },
        body: JSON.stringify({ phone, shop_name: shop_name || null, owner_name: owner_name || null, plan }),
      });
      if (res.ok) {
        document.getElementById("newPhone").value = "";
        document.getElementById("newShop").value = "";
        document.getElementById("newOwner").value = "";
        document.getElementById("addMsg").textContent = "✅ Shop saved!";
        await loadStats();
      } else {
        document.getElementById("addMsg").textContent = "⚠️ Could not save shop.";
      }
    }

    document.getElementById("adminKeyInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter") login();
    });
    if (getKey()) loadStats();
  </script>
</body>
</html>
"""
