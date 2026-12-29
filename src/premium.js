import { apiGet, apiPost, apiUpload, setCsrfToken } from "./api.js";
import { formatCount } from "./catalog.js";

const main = document.querySelector("#premium-main");
const navButtons = [...document.querySelectorAll(".premium-nav [data-view]")];
const signoutButton = document.querySelector("#signout-button");

const state = {
  account: null,
  catalog: null,
  status: null,
  view: "account",
  authMode: "login",
  notice: null,
  pending: false,
  conversations: [],
  conversationId: null,
  messages: [],
  payments: null,
  resources: null,
  admin: null,
  adminSearch: "",
  callbackReference: "",
};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "—"
    : new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(date);
}

function formatMoney(kobo) {
  return new Intl.NumberFormat("en-NG", {
    style: "currency",
    currency: "NGN",
    maximumFractionDigits: 0,
  }).format(kobo / 100);
}

function setAccount(account) {
  state.account = account?.authenticated ? account : null;
  setCsrfToken(state.account?.csrfToken || "");
  signoutButton.hidden = !state.account;
  document.querySelector("#admin-nav").hidden = state.account?.role !== "admin";
  document.querySelector("#admin-dedicated-link").hidden = state.account?.role !== "admin";
  document.querySelector("#sidebar-membership").textContent =
    state.account?.membership.status === "active" ? "Premium plan" : "Free plan";
  document.querySelector("#sidebar-quota").textContent = state.account
    ? `${state.account.aiUsage.remaining} of ${state.account.aiUsage.limit} AI questions left today.`
    : "Sign in to see your daily AI allowance.";
}

function noticeHtml() {
  if (!state.notice) return "";
  return `<div class="premium-alert ${escapeHtml(state.notice.kind)}" role="status">${escapeHtml(state.notice.text)}</div>`;
}

function button(label, action, style = "") {
  return `<button class="premium-button ${style}" type="button" data-action="${escapeHtml(action)}">${escapeHtml(label)}</button>`;
}

function pageHeading(eyebrow, title, description) {
  return `
    <div class="premium-page-heading">
      <div>
        <span class="eyebrow eyebrow-dark">${escapeHtml(eyebrow)}</span>
        <h1>${escapeHtml(title)}</h1>
        <p>${escapeHtml(description)}</p>
      </div>
    </div>`;
}

function metric(label, value, note = "") {
  return `
    <article class="premium-metric">
      <span>${escapeHtml(label)}</span>
      <strong>${escapeHtml(value)}</strong>
      ${note ? `<small>${escapeHtml(note)}</small>` : ""}
    </article>`;
}

function statusPill(status) {
  return `<span class="premium-status ${escapeHtml(status)}">${escapeHtml(status)}</span>`;
}

function safeSourceUrl(value) {
  if (typeof value !== "string") return "";
  try {
    const url = new URL(value, window.location.origin);
    if (url.protocol !== "https:" && url.protocol !== "http:") return "";
    return url.href;
  } catch {
    return "";
  }
}

function renderLogin() {
  const register = state.authMode === "register";
  return `
    <div class="premium-auth-wrap">
      <section class="premium-auth-card">
        <span class="eyebrow eyebrow-dark">STUDENT ACCOUNT</span>
        <h1>${register ? "Create your account" : "Welcome back"}</h1>
        <p class="premium-panel-copy">${register
          ? "Create one account to keep your subscription, AI usage, and learning conversations together."
          : "Sign in to use the AI tutor, manage your plan, and view verified payments."}</p>
        ${noticeHtml()}
        <form class="premium-form" data-form="${register ? "register" : "login"}">
          ${register ? `
            <label>Full name
              <input name="displayName" autocomplete="name" maxlength="100" required />
            </label>` : ""}
          <label>Email address
            <input name="email" type="email" autocomplete="email" maxlength="254" required />
          </label>
          <label>Password
            <input name="password" type="password" autocomplete="${register ? "new-password" : "current-password"}"
              minlength="12" maxlength="128" required />
          </label>
          ${register ? `<small class="premium-form-help">Use at least 12 characters. Passwords are stored as salted, slow hashes.</small>` : ""}
          <div class="premium-inline-actions">
            <button class="premium-button gold" type="submit" ${state.pending ? "disabled" : ""}>
              ${register ? "Create account" : "Sign in"}
            </button>
            <button class="premium-switch" type="button" data-action="switch-auth">
              ${register ? "Already registered? Sign in" : "New student? Create account"}
            </button>
          </div>
          <p class="premium-attribution">An Educational Technology Project by Prince Taidi.</p>
        </form>
      </section>
      <section class="premium-plan-card">
        <span class="eyebrow">PRIME SCHOLARS PREMIUM</span>
        <h1>Study with more support.</h1>
        <div class="premium-price"><strong>₦5,000</strong><span>/ 3 months · one-time</span></div>
        <ul class="premium-benefits">
          <li>5 AI questions/day on free plan</li>
          <li>Up to 50 questions/day on premium</li>
          <li>Advanced math and revision assistance</li>
          <li>Server-verified payments and membership</li>
        </ul>
        <p class="premium-muted">Existing course materials stay available. Membership does not erase account or learning data when it expires.</p>
      </section>
    </div>`;
}

function renderAccount() {
  if (!state.account) return renderLogin();
  const membership = state.account.membership;
  const premium = membership.status === "active";
  return `
    ${pageHeading("YOUR STUDY ACCOUNT", "Account overview", "Your membership and daily AI allowance are checked by the server, not trusted from browser state.")}
    ${noticeHtml()}
    <section class="premium-card-grid">
      ${metric("Membership", premium ? "Premium" : "Free", premium ? `Expires ${formatDate(membership.expiresAt)}` : "Free access remains available")}
      ${metric("AI questions used", `${state.account.aiUsage.used} / ${state.account.aiUsage.limit}`, "Resets each calendar day in Nigeria")}
      ${metric("Questions remaining", state.account.aiUsage.remaining, state.account.aiUsage.tier === "premium" ? "Premium allowance" : "Free allowance")}
    </section>
    <section class="premium-panel">
      <h2>${premium ? "Premium is active" : "Unlock PRIME SCHOLARS PREMIUM"}</h2>
      <p>${premium
        ? `Your verified membership is active until ${formatDate(membership.expiresAt)}. Renewals made before expiry extend from that date.`
        : "Upgrade for a higher AI allowance, detailed explanations, personalized revision, and premium resources."}</p>
      <div class="premium-inline-actions">
        ${button(premium ? "Renew or extend" : "Upgrade to Premium", "go-upgrade", "gold")}
        ${button("Open AI academic assistant", "go-tutor", "secondary")}
      </div>
    </section>
    <section class="premium-panel">
      <h2>Account details</h2>
      <p><strong>${escapeHtml(state.account.displayName)}</strong> · ${escapeHtml(state.account.email)}</p>
      <p class="premium-muted">Questions and membership belong to your account, so refreshing the page or signing in on another device does not reset quotas.</p>
    </section>
    <p class="dashboard-attribution">Designed &amp; Developed by <strong>Prince Taidi</strong> · © 2026</p>`;
}

function renderAbout() {
  return `
    ${pageHeading("ABOUT THE PLATFORM", "Learning, supported by technology.", "A source-first study library and academic support workspace built to help students learn with confidence.")}
    <section class="premium-about-card">
      <span class="eyebrow eyebrow-dark">SCHOLARSYNC</span>
      <h2>About the platform</h2>
      <dl>
        <div><dt>Platform</dt><dd>SCHOLARSYNC</dd></div>
        <div><dt>Developer &amp; Creator</dt><dd>Prince Taidi</dd></div>
        <div><dt>Purpose</dt><dd>An innovative AI-powered educational platform designed to simplify learning, improve academic performance and empower students through technology.</dd></div>
      </dl>
      <p class="premium-attribution">An Educational Technology Project by Prince Taidi.</p>
    </section>`;
}

function renderUpgrade() {
  const active = state.account?.membership.status === "active";
  const paymentConfigured = state.status?.paystackConfigured === true;
  return `
    ${pageHeading("ONE-TIME SUBSCRIPTION", "Upgrade your study plan", "Payment is handled by Paystack hosted checkout. ScholarSync activates premium only after server-side transaction verification.")}
    ${noticeHtml()}
    <section class="premium-plan-card">
      <span class="eyebrow">PRIME SCHOLARS PREMIUM</span>
      <h1>${active ? "Extend your membership" : "More room to study."}</h1>
      <div class="premium-price"><strong>₦5,000</strong><span>/ 3 months</span></div>
      <p class="premium-muted">One-time payment · NGN · no recurring charges</p>
      <ul class="premium-benefits">
        <li>Advanced AI tutor</li>
        <li>Up to 50 AI questions each day</li>
        <li>Detailed mathematical solutions</li>
        <li>Personalized learning and revision</li>
        <li>Premium academic resources</li>
        <li>Advanced revision assistance</li>
      </ul>
      ${paymentConfigured
        ? `<button class="premium-button gold" type="button" data-action="upgrade" ${state.pending || !state.account ? "disabled" : ""}>${state.pending ? "Starting secure checkout…" : "UPGRADE TO PREMIUM"}</button>`
        : `<div class="premium-alert">Paystack checkout is not enabled yet. The server needs an eligible merchant account and a development <code>sk_test_</code> secret key.</div>`}
      <p class="premium-muted">A successful redirect alone does not grant access. The payment reference, NGN currency, ₦5,000 amount, account ownership, and Paystack status are verified server-side.</p>
    </section>
    ${!state.account ? `<section class="premium-panel"><h2>Sign in first</h2><p>Your verified payment must be attached to a student account.</p>${button("Sign in or register", "go-account", "secondary")}</section>` : ""}`;
}

function renderTutor() {
  if (!state.account) return renderLogin();
  const usage = state.account.aiUsage;
  const messages = state.messages.map((message) => {
    const user = message.role === "user";
    const sources = Array.isArray(message.sources) ? message.sources : [];
    return `
      <article class="premium-message ${user ? "user" : ""}">
        <span class="premium-message-label">${user ? "YOU" : "SCHOLARSYNC AI"}</span>
        ${escapeHtml(message.content)}
        ${sources.length ? `<div class="premium-citations"><strong>Retrieved source files</strong>${sources.map((source) => {
          const sourceUrl = safeSourceUrl(source.url);
          return `<a href="${escapeHtml(sourceUrl || "#")}" ${sourceUrl ? 'target="_blank" rel="noopener noreferrer"' : ""}>${escapeHtml(source.title)}${source.course ? ` · ${escapeHtml(source.course)}` : ""}</a>`;
        }).join("")}</div>` : ""}
      </article>`;
  }).join("");
  return `
    ${pageHeading("ACADEMIC ASSISTANT", "Ask a study question", "Get step-by-step help and follow-ups. When indexed notes match, the assistant receives excerpts and cites their source titles.")}
    ${noticeHtml()}
    <div class="premium-chat">
      <section class="premium-chat-main premium-panel">
        <div class="premium-results-line">
          <span>${escapeHtml(usage.tier.toUpperCase())} PLAN · ${usage.remaining} of ${usage.limit} questions left today</span>
          ${button("New conversation", "new-chat", "secondary")}
        </div>
        <div class="premium-chat-transcript" id="chat-transcript">
          ${messages || `<p class="premium-muted">Ask a question to start. Tell the assistant what topic or step you want help with.</p>`}
        </div>
        <form class="premium-form" data-form="question">
          <label for="ai-question">Your academic question
            <textarea id="ai-question" name="question" maxlength="6000" required
              placeholder="Ask a course question, request a worked explanation, or follow up…"></textarea>
          </label>
          <div class="premium-inline-actions">
            <button class="premium-button gold" type="submit"
              ${state.pending || usage.remaining < 1 || !state.status?.aiConfigured ? "disabled" : ""}>
              ${state.pending ? "Thinking…" : "Ask assistant"}
            </button>
            ${!state.status?.aiConfigured ? `<span class="premium-muted">AI_API_KEY is not configured on the server.</span>` : ""}
            ${usage.remaining < 1 ? `<span class="premium-muted">Daily limit reached. It resets tomorrow (Nigeria time).</span>` : ""}
          </div>
        </form>
      </section>
      <aside class="premium-chat-side">
        <section class="premium-conversation">
          <strong>Recent conversations</strong>
          ${state.conversations.length
            ? state.conversations.map((conversation) => `<button type="button" data-action="load-conversation" data-conversation-id="${escapeHtml(conversation.id)}">${escapeHtml(conversation.title)}</button>`).join("")
            : `<span class="premium-muted">No saved conversations yet.</span>`}
        </section>
        <section class="premium-conversation">
          <strong>Source-grounded answers</strong>
          <span class="premium-muted">The assistant can only cite material that an administrator has indexed. If no source matches, it must label its explanation as general.</span>
        </section>
      </aside>
    </div>`;
}

async function loadPayments() {
  const result = await apiGet("/api/payments/history");
  state.payments = result.payments;
}

function renderPayments() {
  if (!state.account) return renderLogin();
  const rows = state.payments || [];
  return `
    ${pageHeading("ACCOUNT BILLING", "Payment history", "Each payment is tied to your account. Status changes only after server-side verification or a recorded checkout expiry.")}
    ${noticeHtml()}
    <section class="premium-panel">
      <div class="premium-inline-actions">
        <h2>Paystack payment transactions</h2>
        ${button("Refresh history", "refresh-payments", "secondary")}
      </div>
      <div class="premium-alert">
        “Successful” means Paystack verified collection of the payment. It does not confirm that funds have settled to the administrator’s Moniepoint account. Settlement is handled and confirmed separately in the Paystack merchant dashboard.
      </div>
      ${rows.length ? `
        <div class="premium-table-wrap">
          <table class="premium-table">
            <thead><tr><th>Reference</th><th>Amount</th><th>Status</th><th>Started</th><th>Membership expiry</th></tr></thead>
            <tbody>${rows.map((row) => `
              <tr>
                <td class="mono">${escapeHtml(row.reference)}</td>
                <td>${formatMoney(row.amountKobo)}</td>
                <td>${statusPill(row.status)}</td>
                <td>${formatDate(row.createdAt)}</td>
                <td>${formatDate(row.subscriptionExpiresAt)}</td>
              </tr>`).join("")}</tbody>
          </table>
        </div>` : `<p class="premium-muted">No payment attempts are recorded on this account.</p>`}
    </section>`;
}

async function loadResources() {
  const result = await apiGet("/api/premium/resources");
  state.resources = result.resources;
}

function renderResources() {
  if (!state.account) return renderLogin();
  if (state.account.membership.status !== "active") {
    return `
      ${pageHeading("PREMIUM LIBRARY", "Premium resources", "These resources are only served to accounts with an active, server-verified membership.")}
      ${noticeHtml()}
      <section class="premium-panel">
        <h2>Active membership required</h2>
        <p>Your free study library stays available. Upgrade to view materials marked premium.</p>
        ${button("View premium plan", "go-upgrade", "gold")}
      </section>`;
  }
  const resources = state.resources || [];
  return `
    ${pageHeading("PREMIUM LIBRARY", "Premium resources", "Access is checked on every server request; expired memberships return to free access without deleting progress.")}
    ${noticeHtml()}
    ${resources.length
      ? resources.map((resource) => `
        <article class="premium-resource-card">
          <h3>${escapeHtml(resource.title)}</h3>
          <span class="premium-resource-meta">${escapeHtml(resource.course || "General study resource")} · added ${formatDate(resource.createdAt)}</span>
          <p>${escapeHtml(resource.content)}</p>
        </article>`).join("")
      : `<section class="premium-panel"><h2>No premium resources have been added yet</h2><p>An administrator can add rights-cleared content from the administration workspace.</p></section>`}`;
}

function renderAdmin(data) {
  if (!state.account || state.account.role !== "admin") return renderAccount();
  if (!data) {
    return `${pageHeading("ADMINISTRATION", "Subscription dashboard", "Loading verified student and payment records…")}${noticeHtml()}`;
  }
  const summary = data.summary;
  const subscriptions = data.subscriptions;
  const payments = data.payments;
  const events = data.events;
  const audit = data.audit;
  const knowledgeSources = data.knowledge;
  const premiumResources = data.premiumResources;
  const verifiedSources = (state.catalog?.courses || []).flatMap((course) => [
    ...course.materials,
    ...course.pastQuestions,
  ]).filter((source) => source.status === "verified");
  return `
    ${pageHeading("ROLE-PROTECTED ADMINISTRATION", "Subscription management", "Verified Paystack transactions activate automatically. This dashboard is limited to administrator accounts.")}
    ${noticeHtml()}
    <section class="premium-card-grid">
      ${metric("Free students", formatCount(summary.totalFreeStudents))}
      ${metric("Premium students", formatCount(summary.totalPremiumStudents))}
      ${metric("Active subscriptions", formatCount(summary.activeSubscriptions))}
      ${metric("Expired subscriptions", formatCount(summary.expiredSubscriptions))}
      ${metric("Successful payments", formatCount(summary.successfulTransactions))}
      ${metric("Failed payments", formatCount(summary.failedTransactions))}
      ${metric("Verified revenue", formatMoney(summary.verifiedRevenueKobo), "Successful Paystack transactions only")}
    </section>
    <section class="premium-panel">
      <h2>Student subscriptions</h2>
      <form class="premium-admin-search" data-form="admin-search">
        <input name="query" value="${escapeHtml(state.adminSearch)}" placeholder="Search by name or email" />
        <button class="premium-button secondary" type="submit">Search</button>
      </form>
      <div class="premium-table-wrap"><table class="premium-table">
        <thead><tr><th>Student</th><th>Status</th><th>Started</th><th>Expires</th><th>Last reference</th><th>Admin action</th></tr></thead>
        <tbody>${subscriptions.map((row) => `
          <tr>
            <td>${escapeHtml(row.displayName)}<br /><span class="premium-muted">${escapeHtml(row.email)}</span></td>
            <td>${row.suspended ? statusPill("suspended") : statusPill(row.status)}</td>
            <td>${formatDate(row.activatedAt)}</td>
            <td>${formatDate(row.expiresAt)}</td>
            <td class="mono">${escapeHtml(row.lastPaymentReference || "—")}</td>
            <td><button class="premium-button ${row.suspended ? "secondary" : "danger"}" type="button"
              data-action="suspend-user" data-user-id="${escapeHtml(row.userId)}"
              data-next-suspended="${row.suspended ? "false" : "true"}">
              ${row.suspended ? "Restore" : "Suspend"}
            </button></td>
          </tr>`).join("") || `<tr><td colspan="6">No matching student accounts.</td></tr>`}</tbody>
      </table></div>
    </section>
    <section class="premium-panel">
      <h2>Payment records</h2>
      <div class="premium-alert">
        Verified payment revenue is not a settlement confirmation. Set the payout destination to the administrator’s verified Moniepoint MFB account in Paystack’s merchant dashboard; ScholarSync does not initiate transfers or select payout accounts.
      </div>
      <div class="premium-table-wrap"><table class="premium-table">
        <thead><tr><th>Student</th><th>Reference</th><th>Amount</th><th>Status</th><th>Started</th><th>Activated / expiry</th></tr></thead>
        <tbody>${payments.map((row) => `
          <tr>
            <td>${escapeHtml(row.email)}</td><td class="mono">${escapeHtml(row.reference)}</td>
            <td>${formatMoney(row.amountKobo)}</td><td>${statusPill(row.status)}</td>
            <td>${formatDate(row.createdAt)}</td><td>${formatDate(row.activatedAt)} / ${formatDate(row.subscriptionExpiresAt)}</td>
          </tr>`).join("") || `<tr><td colspan="6">No payment records.</td></tr>`}</tbody>
      </table></div>
    </section>
    <section class="premium-panel">
      <h2>Paystack system events</h2>
      <div class="premium-table-wrap"><table class="premium-table">
        <thead><tr><th>Event</th><th>Reference</th><th>Processing</th><th>Result</th><th>Received</th></tr></thead>
        <tbody>${events.map((event) => `
          <tr><td>${escapeHtml(event.type)}</td><td class="mono">${escapeHtml(event.reference || "—")}</td>
          <td>${statusPill(event.status)}</td><td>${escapeHtml(event.result || "—")}</td>
          <td>${formatDate(event.receivedAt)}</td></tr>`).join("") || `<tr><td colspan="5">No webhook events recorded.</td></tr>`}</tbody>
      </table></div>
    </section>
    <section class="premium-panel">
      <h2>Knowledge index</h2>
      <p>Only source files marked verified in the saved catalog can be linked to free notes or past questions. Uploaded text is stored in the local database and sent to the configured AI provider only when used for a question.</p>
      <form class="premium-form" data-form="knowledge-upload">
        <label>Verified course source
          <select name="sourceId" required>
            <option value="">Choose a source file</option>
            ${verifiedSources.map((source) => `<option value="${escapeHtml(source.id)}">${escapeHtml(source.title)}</option>`).join("")}
          </select>
        </label>
        <label>Upload PDF, DOCX, PPTX, HTML, TXT, MD, or CSV
          <input name="file" type="file" accept=".pdf,.docx,.pptx,.html,.htm,.txt,.md,.csv" required />
        </label>
        <small class="premium-form-help">Uploads are extracted in memory and indexed by text chunks; original binaries are not copied into the database. OCR and legacy .ppt extraction are unsupported.</small>
        <button class="premium-button secondary" type="submit" ${state.pending ? "disabled" : ""}>Index verified source</button>
      </form>
      <div class="premium-table-wrap"><table class="premium-table">
        <thead><tr><th>Source</th><th>Course</th><th>Access</th><th>Chunks</th><th>Indexed</th></tr></thead>
        <tbody>${knowledgeSources.map((source) => `
          <tr><td>${escapeHtml(source.title)}</td><td>${escapeHtml(source.course || "—")}</td>
          <td>${escapeHtml(source.accessTier)}</td><td>${formatCount(source.chunks)}</td>
          <td>${formatDate(source.indexedAt)}</td></tr>`).join("") || `<tr><td colspan="5">No lecture notes or questions have been indexed.</td></tr>`}</tbody>
      </table></div>
    </section>
    <section class="premium-panel">
      <h2>Add premium academic resource</h2>
      <p>Only rights-cleared material supplied by an administrator should be added here. The content is withheld from free accounts and from free-tier RAG retrieval.</p>
      <form class="premium-form" data-form="premium-resource">
        <label>Resource title<input name="title" maxlength="180" required /></label>
        <label>Course or subject<input name="course" maxlength="120" /></label>
        <label>Resource text<textarea name="content" minlength="50" maxlength="180000" required></textarea></label>
        <button class="premium-button gold" type="submit" ${state.pending ? "disabled" : ""}>Save premium resource</button>
      </form>
      <p class="premium-muted">${premiumResources.length
        ? `${premiumResources.length} premium resource(s) are stored.`
        : "No premium resources are currently stored."}</p>
    </section>
    <section class="premium-panel">
      <h2>Recent audit log</h2>
      <div class="premium-table-wrap"><table class="premium-table">
        <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Record</th></tr></thead>
        <tbody>${audit.map((entry) => `
          <tr><td>${formatDate(entry.createdAt)}</td><td>${escapeHtml(entry.actorEmail || "System")}</td>
          <td>${escapeHtml(entry.action)}</td><td>${escapeHtml(entry.entityType)} · ${escapeHtml(entry.entityId || "—")}</td></tr>`).join("") || `<tr><td colspan="4">No audit entries.</td></tr>`}</tbody>
      </table></div>
    </section>`;
}

function render() {
  navButtons.forEach((nav) => nav.classList.toggle(
    "is-active",
    nav.dataset.view === state.view && !nav.hidden,
  ));
  if (!state.account && state.view !== "account" && state.view !== "about") state.view = "account";
  if (state.view === "account") main.innerHTML = renderAccount();
  else if (state.view === "about") main.innerHTML = renderAbout();
  else if (state.view === "upgrade") main.innerHTML = renderUpgrade();
  else if (state.view === "tutor") main.innerHTML = renderTutor();
  else if (state.view === "payments") main.innerHTML = renderPayments();
  else if (state.view === "resources") main.innerHTML = renderResources();
  else if (state.view === "admin") main.innerHTML = renderAdmin(state.admin);
  else main.innerHTML = renderAccount();
}

async function loadAdmin() {
  const query = encodeURIComponent(state.adminSearch);
  const [summary, subscriptions, payments, events, knowledgeIndex, audit, premiumResources] =
    await Promise.all([
      apiGet("/api/admin/summary"),
      apiGet(`/api/admin/subscriptions?q=${query}`),
      apiGet("/api/admin/payments"),
      apiGet("/api/admin/events"),
      apiGet("/api/admin/knowledge"),
      apiGet("/api/admin/audit"),
      apiGet("/api/admin/premium-resources"),
    ]);
  state.admin = {
    summary,
    subscriptions: subscriptions.subscriptions,
    payments: payments.payments,
    events: events.events,
    knowledge: knowledgeIndex.sources,
    audit: audit.auditLogs,
    premiumResources: premiumResources.resources,
  };
}

async function setView(view) {
  if (!state.account && view !== "account" && view !== "about") {
    state.view = "account";
    state.authMode = "login";
    state.notice = { kind: "error", text: "Sign in or create an account to continue." };
    render();
    return;
  }
  if (view === "admin" && state.account.role !== "admin") {
    state.notice = { kind: "error", text: "Administrator access is required." };
    state.view = "account";
    render();
    return;
  }
  state.view = view;
  state.notice = null;
  render();
  try {
    if (view === "tutor") {
      const result = await apiGet("/api/ai/conversations");
      state.conversations = result.conversations;
      if (state.conversationId) {
        const selected = state.conversations.find((item) => item.id === state.conversationId);
        if (selected) state.messages = selected.messages;
      }
    } else if (view === "payments") {
      await loadPayments();
    } else if (view === "resources") {
      await loadResources();
    } else if (view === "admin") {
      await loadAdmin();
    }
    render();
  } catch (error) {
    state.notice = { kind: "error", text: error.message };
    render();
  }
}

async function finishAuthentication(result) {
  setAccount(result);
  state.notice = { kind: "success", text: "You are signed in." };
  state.view = "account";
  render();
  if (state.callbackReference) await verifyCallbackPayment();
}

async function verifyCallbackPayment() {
  if (!state.account || !state.callbackReference) return;
  const reference = state.callbackReference;
  state.notice = { kind: "success", text: "Checking the payment directly with Paystack…" };
  render();
  try {
    const result = await apiPost("/api/payments/verify", { reference });
    const account = await apiGet("/api/me");
    setAccount(account);
    state.notice = result.status === "successful"
      ? { kind: "success", text: "Paystack verified the payment. Premium membership is active." }
      : { kind: "error", text: "The payment is not confirmed yet. Your account remains unchanged." };
    state.view = "payments";
    state.callbackReference = "";
    history.replaceState(null, "", window.location.pathname);
    await loadPayments();
    render();
  } catch (error) {
    state.notice = { kind: "error", text: error.message };
    state.view = "payments";
    render();
  }
}

async function startCheckout() {
  if (!state.account) {
    await setView("account");
    return;
  }
  state.pending = true;
  state.notice = null;
  render();
  try {
    const result = await apiPost("/api/payments/initialize", {});
    if (!result.authorizationUrl || !result.authorizationUrl.startsWith("https://checkout.paystack.com/")) {
      throw new Error("The server did not return a valid Paystack checkout link.");
    }
    window.location.assign(result.authorizationUrl);
  } catch (error) {
    state.pending = false;
    state.notice = { kind: "error", text: error.message };
    render();
  }
}

async function submitQuestion(form) {
  const question = new FormData(form).get("question");
  state.pending = true;
  state.notice = null;
  render();
  try {
    const result = await apiPost("/api/ai/ask", {
      question,
      conversationId: state.conversationId,
    });
    state.conversationId = result.conversationId;
    state.messages = [
      ...state.messages,
      { role: "user", content: String(question).trim() },
      { role: "assistant", content: result.answer, sources: result.sources },
    ];
    state.account.aiUsage = result.usage;
    const conversations = await apiGet("/api/ai/conversations");
    state.conversations = conversations.conversations;
    state.pending = false;
    render();
    document.querySelector("#chat-transcript")?.scrollTo({ top: 999999, behavior: "smooth" });
  } catch (error) {
    state.pending = false;
    state.notice = { kind: "error", text: error.message };
    render();
  }
}

async function handleSubmit(event) {
  const form = event.target.closest("form[data-form]");
  if (!form) return;
  event.preventDefault();
  if (form.dataset.form === "login" || form.dataset.form === "register") {
    state.pending = true;
    state.notice = null;
    render();
    const values = new FormData(form);
    try {
      const endpoint = form.dataset.form === "register" ? "/api/auth/register" : "/api/auth/login";
      const result = await apiPost(endpoint, Object.fromEntries(values.entries()));
      state.pending = false;
      await finishAuthentication(result);
    } catch (error) {
      state.pending = false;
      state.notice = { kind: "error", text: error.message };
      render();
    }
  } else if (form.dataset.form === "question") {
    await submitQuestion(form);
  } else if (form.dataset.form === "admin-search") {
    state.adminSearch = String(new FormData(form).get("query") || "").trim();
    state.admin = null;
    render();
    try {
      await loadAdmin();
      render();
    } catch (error) {
      state.notice = { kind: "error", text: error.message };
      render();
    }
  } else if (form.dataset.form === "knowledge-upload") {
    const values = new FormData(form);
    const file = values.get("file");
    if (!(file instanceof File) || !file.size) {
      state.notice = { kind: "error", text: "Choose a source file to index." };
      render();
      return;
    }
    state.pending = true;
    state.notice = null;
    render();
    try {
      const payload = new FormData();
      payload.set("sourceId", values.get("sourceId"));
      payload.set("file", file);
      const result = await apiUpload("/api/admin/knowledge/upload", payload);
      state.notice = { kind: "success", text: `Indexed ${result.chunkCount} source chunks from ${result.filename}.` };
      await loadAdmin();
    } catch (error) {
      state.notice = { kind: "error", text: error.message };
    }
    state.pending = false;
    render();
  } else if (form.dataset.form === "premium-resource") {
    state.pending = true;
    state.notice = null;
    render();
    const values = new FormData(form);
    try {
      const result = await apiPost("/api/admin/premium-resources", Object.fromEntries(values.entries()));
      state.notice = { kind: "success", text: `Premium resource saved with ${result.chunkCount} searchable text chunks.` };
      await loadAdmin();
    } catch (error) {
      state.notice = { kind: "error", text: error.message };
    }
    state.pending = false;
    render();
  }
}

async function handleClick(event) {
  const nav = event.target.closest(".premium-nav [data-view]");
  if (nav) {
    await setView(nav.dataset.view);
    return;
  }
  const actionButton = event.target.closest("[data-action]");
  if (!actionButton) return;
  const action = actionButton.dataset.action;
  if (action === "switch-auth") {
    state.authMode = state.authMode === "register" ? "login" : "register";
    state.notice = null;
    render();
  } else if (action === "logout") {
    try {
      await apiPost("/api/auth/logout", {});
    } catch (error) {
      state.notice = { kind: "error", text: error.message };
    }
    setAccount(null);
    state.view = "account";
    state.notice = { kind: "success", text: "You have signed out." };
    render();
  } else if (action === "go-upgrade") {
    await setView("upgrade");
  } else if (action === "go-tutor") {
    await setView("tutor");
  } else if (action === "go-account") {
    await setView("account");
  } else if (action === "upgrade") {
    await startCheckout();
  } else if (action === "new-chat") {
    state.conversationId = null;
    state.messages = [];
    render();
  } else if (action === "load-conversation") {
    const conversation = state.conversations.find(
      (item) => item.id === actionButton.dataset.conversationId,
    );
    if (conversation) {
      state.conversationId = conversation.id;
      state.messages = conversation.messages;
      render();
    }
  } else if (action === "refresh-payments") {
    state.notice = null;
    try {
      await loadPayments();
      render();
    } catch (error) {
      state.notice = { kind: "error", text: error.message };
      render();
    }
  } else if (action === "suspend-user") {
    const userId = actionButton.dataset.userId;
    const suspended = actionButton.dataset.nextSuspended === "true";
    try {
      await apiPost(`/api/admin/users/${encodeURIComponent(userId)}/suspend`, { suspended });
      state.notice = { kind: "success", text: suspended ? "Student account suspended." : "Student account restored." };
      await loadAdmin();
      render();
    } catch (error) {
      state.notice = { kind: "error", text: error.message };
      render();
    }
  }
}

async function start() {
  main.innerHTML = `<div class="premium-loading" role="status">Loading your secure account workspace…</div>`;
  try {
    [state.status, state.catalog] = await Promise.all([
      apiGet("/api/status"),
      apiGet("/public/data/catalog.json"),
    ]);
    setAccount(await apiGet("/api/me"));
    const params = new URLSearchParams(window.location.search);
    state.callbackReference = params.get("reference") || params.get("trxref") || "";
    if (state.callbackReference) {
      if (state.account) await verifyCallbackPayment();
      else {
        state.notice = { kind: "error", text: "Sign in to verify this payment. Premium will not activate from the redirect alone." };
        state.view = "account";
        render();
      }
      return;
    }
    if (params.get("view") === "about") state.view = "about";
    render();
  } catch (error) {
    main.innerHTML = `
      <section class="premium-panel">
        <span class="eyebrow eyebrow-dark">BACKEND UNAVAILABLE</span>
        <h2>Secure student services could not start.</h2>
        <p>${escapeHtml(error.message)} Start ScholarSync with <code>python server.py</code>; the static preview server does not provide authentication, payment, or AI APIs.</p>
      </section>`;
  }
}

main.addEventListener("click", (event) => {
  handleClick(event);
});
main.addEventListener("submit", (event) => {
  handleSubmit(event);
});
document.querySelector(".premium-nav").addEventListener("click", (event) => {
  handleClick(event);
});
signoutButton.addEventListener("click", handleClick);
start();
