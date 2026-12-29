import { apiGet, apiPost, setCsrfToken } from "./api.js";

const main = document.querySelector("#admin-main");
const navButtons = [...document.querySelectorAll(".admin-navigation [data-section]")];
const logoutButton = document.querySelector("#admin-logout");

const state = {
  section: "overview",
  account: null,
  summary: null,
  students: [],
  payments: [],
  events: [],
  knowledge: [],
  premiumResources: [],
  audit: [],
  search: "",
  error: "",
  pending: false,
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
    : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
}

function formatMoney(kobo) {
  return new Intl.NumberFormat("en-NG", {
    style: "currency",
    currency: "NGN",
    maximumFractionDigits: 0,
  }).format(kobo / 100);
}

function formatCount(value) {
  return new Intl.NumberFormat().format(value);
}

function heading(title, description) {
  return `
    <div class="admin-heading">
      <div>
        <span class="eyebrow eyebrow-dark">ROLE-PROTECTED ADMINISTRATION</span>
        <h1>${escapeHtml(title)}</h1>
        <p>${escapeHtml(description)}</p>
      </div>
    </div>`;
}

function metric(label, value, note = "") {
  return `
    <article class="admin-metric">
      <span>${escapeHtml(label)}</span>
      <strong>${escapeHtml(value)}</strong>
      ${note ? `<small>${escapeHtml(note)}</small>` : ""}
    </article>`;
}

function statusPill(status) {
  return `<span class="premium-status ${escapeHtml(status)}">${escapeHtml(status)}</span>`;
}

function table(headers, rows) {
  return `
    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead><tr>${headers.map((header) => `<th>${escapeHtml(header)}</th>`).join("")}</tr></thead>
        <tbody>${rows || ""}</tbody>
      </table>
    </div>`;
}

function errorHtml() {
  return state.error ? `<div class="admin-error" role="alert">${escapeHtml(state.error)}</div>` : "";
}

function overviewSection() {
  const summary = state.summary;
  return `
    ${heading("Dashboard overview", "Live account, membership, payment, and subscription data from the same backend used by the student application.")}
    ${errorHtml()}
    <section class="admin-metrics">
      ${metric("Free students", formatCount(summary.totalFreeStudents), "Accounts outside active premium")}
      ${metric("Premium students", formatCount(summary.totalPremiumStudents), "Active subscriptions")}
      ${metric("Active subscriptions", formatCount(summary.activeSubscriptions))}
      ${metric("Expired subscriptions", formatCount(summary.expiredSubscriptions))}
      ${metric("Successful payments", formatCount(summary.successfulTransactions))}
      ${metric("Failed payments", formatCount(summary.failedTransactions))}
      ${metric("Verified revenue", formatMoney(summary.verifiedRevenueKobo), "Collection, not settlement confirmation")}
      ${metric("Pending system events", formatCount(state.events.filter((event) => event.status === "received").length))}
    </section>
    <div class="admin-grid">
      <section class="admin-panel">
        <div class="admin-panel-head"><h2>Recent payment activity</h2></div>
        ${table(["Reference", "Student", "Amount", "Status"], state.payments.slice(0, 8).map((row) => `
          <tr>
            <td class="reference">${escapeHtml(row.reference)}</td>
            <td>${escapeHtml(row.email)}</td>
            <td>${formatMoney(row.amountKobo)}</td>
            <td>${statusPill(row.status)}</td>
          </tr>`).join(""))}
      </section>
      <section class="admin-panel">
        <div class="admin-panel-head"><h2>Recent system events</h2></div>
        ${table(["Event", "Reference", "Status"], state.events.slice(0, 8).map((row) => `
          <tr>
            <td>${escapeHtml(row.type)}</td>
            <td class="reference">${escapeHtml(row.reference || "—")}</td>
            <td>${statusPill(row.status)}</td>
          </tr>`).join(""))}
      </section>
    </div>`;
}

function studentsSection() {
  const rows = state.students.map((row) => `
    <tr>
      <td>${escapeHtml(row.displayName)}<br /><span class="secondary-text">${escapeHtml(row.email)}</span></td>
      <td>${row.suspended ? statusPill("suspended") : statusPill(row.status)}</td>
      <td>${formatDate(row.createdAt)}</td>
      <td>${formatDate(row.activatedAt)}</td>
      <td>${formatDate(row.expiresAt)}</td>
      <td class="reference">${escapeHtml(row.lastPaymentReference || "—")}</td>
      <td>
        <button class="admin-action ${row.suspended ? "restore" : ""}" type="button"
          data-action="toggle-suspension" data-user-id="${escapeHtml(row.userId)}"
          data-suspended="${row.suspended ? "false" : "true"}">
          ${row.suspended ? "Restore" : "Suspend"}
        </button>
      </td>
    </tr>`).join("");
  return `
    ${heading("Students and subscriptions", "Search accounts, review membership dates, and suspend or restore student access.")}
    ${errorHtml()}
    <section class="admin-panel">
      <form class="admin-search" data-form="search-students">
        <input name="query" value="${escapeHtml(state.search)}" maxlength="100" placeholder="Search by student name or email" />
        <button class="premium-button secondary" type="submit">Search</button>
      </form>
      ${table(["Student", "Membership", "Registered", "Started", "Expires", "Last reference", "Access"], rows)}
    </section>`;
}

function paymentsSection() {
  const rows = state.payments.map((row) => `
    <tr>
      <td>${escapeHtml(row.email)}</td>
      <td class="reference">${escapeHtml(row.reference)}</td>
      <td>${formatMoney(row.amountKobo)}</td>
      <td>${statusPill(row.status)}</td>
      <td>${formatDate(row.createdAt)}</td>
      <td>${formatDate(row.activatedAt)}</td>
      <td>${formatDate(row.subscriptionExpiresAt)}</td>
      <td>${escapeHtml(row.failureReason || "—")}</td>
    </tr>`).join("");
  return `
    ${heading("Payments", "Verified Paystack payments and their server-recorded subscription activation dates.")}
    ${errorHtml()}
    <section class="admin-panel">
      <div class="admin-panel-head">
        <h2>Payment records</h2>
        <span class="premium-muted">Collection status only; settlement destination must be confirmed in Paystack.</span>
      </div>
      ${table(["Student", "Reference", "Amount", "Status", "Started", "Activated", "Expiry", "Reason"], rows)}
    </section>`;
}

function contentSection() {
  const knowledgeRows = state.knowledge.map((row) => `
    <tr>
      <td>${escapeHtml(row.title)}</td>
      <td>${escapeHtml(row.course || "—")}</td>
      <td>${escapeHtml(row.accessTier)}</td>
      <td>${formatCount(row.chunks)}</td>
      <td>${formatDate(row.indexedAt)}</td>
    </tr>`).join("");
  const resourceRows = state.premiumResources.map((row) => `
    <tr><td>${escapeHtml(row.title)}</td><td>${escapeHtml(row.course || "—")}</td><td>${formatDate(row.createdAt)}</td></tr>`).join("");
  return `
    ${heading("Learning content", "Review indexed academic sources and premium learning resources used by the student application.")}
    ${errorHtml()}
    <div class="admin-grid">
      <section class="admin-panel">
        <div class="admin-panel-head"><h2>Indexed academic sources</h2></div>
        ${table(["Source", "Course", "Access", "Chunks", "Indexed"], knowledgeRows)}
      </section>
      <section class="admin-panel">
        <div class="admin-panel-head"><h2>Premium resources</h2></div>
        ${table(["Title", "Course", "Created"], resourceRows)}
      </section>
    </div>
    <section class="admin-panel">
      <h2>Add premium academic resource</h2>
      <p class="premium-muted">Only add rights-cleared material. It will be available to active premium accounts and excluded from free RAG retrieval.</p>
      <form class="premium-form" data-form="premium-resource">
        <label>Resource title<input name="title" maxlength="180" required /></label>
        <label>Course or subject<input name="course" maxlength="120" /></label>
        <label>Resource text<textarea name="content" minlength="50" maxlength="180000" required></textarea></label>
        <button class="premium-button gold" type="submit" ${state.pending ? "disabled" : ""}>Save resource</button>
      </form>
    </section>`;
}

function systemSection() {
  const eventRows = state.events.map((row) => `
    <tr>
      <td>${formatDate(row.receivedAt)}</td>
      <td>${escapeHtml(row.type)}</td>
      <td class="reference">${escapeHtml(row.reference || "—")}</td>
      <td>${statusPill(row.status)}</td>
      <td>${escapeHtml(row.result || "—")}</td>
    </tr>`).join("");
  const auditRows = state.audit.map((row) => `
    <tr>
      <td>${formatDate(row.createdAt)}</td>
      <td>${escapeHtml(row.actorEmail || "System")}</td>
      <td>${escapeHtml(row.action)}</td>
      <td>${escapeHtml(row.entityType)} · ${escapeHtml(row.entityId || "—")}</td>
    </tr>`).join("");
  return `
    ${heading("System logs", "Paystack processing events and administrator audit records.")}
    ${errorHtml()}
    <section class="admin-panel">
      <div class="admin-panel-head"><h2>Paystack system events</h2></div>
      ${table(["Received", "Event", "Reference", "Status", "Result"], eventRows)}
    </section>
    <section class="admin-panel">
      <div class="admin-panel-head"><h2>Audit log</h2></div>
      ${table(["Time", "Actor", "Action", "Entity"], auditRows)}
    </section>`;
}

function render() {
  navButtons.forEach((button) => button.classList.toggle("is-active", button.dataset.section === state.section));
  if (state.section === "overview") main.innerHTML = overviewSection();
  else if (state.section === "students") main.innerHTML = studentsSection();
  else if (state.section === "payments") main.innerHTML = paymentsSection();
  else if (state.section === "content") main.innerHTML = contentSection();
  else main.innerHTML = systemSection();
}

async function loadAdminData() {
  const query = encodeURIComponent(state.search);
  const [summary, students, payments, events, knowledge, premiumResources, audit] = await Promise.all([
    apiGet("/api/admin/summary"),
    apiGet(`/api/admin/subscriptions?q=${query}`),
    apiGet("/api/admin/payments"),
    apiGet("/api/admin/events"),
    apiGet("/api/admin/knowledge"),
    apiGet("/api/admin/premium-resources"),
    apiGet("/api/admin/audit"),
  ]);
  state.summary = summary;
  state.students = students.subscriptions;
  state.payments = payments.payments;
  state.events = events.events;
  state.knowledge = knowledge.sources;
  state.premiumResources = premiumResources.resources;
  state.audit = audit.auditLogs;
}

async function start() {
  try {
    const account = await apiGet("/api/me");
    if (!account.authenticated) {
      window.location.assign("/premium.html");
      return;
    }
    if (account.role !== "admin") {
      window.location.assign("/premium.html");
      return;
    }
    state.account = account;
    setCsrfToken(account.csrfToken);
    document.querySelector("#admin-account-name").textContent = account.displayName;
    document.querySelector("#admin-account-email").textContent = account.email;
    await loadAdminData();
    render();
  } catch (error) {
    main.innerHTML = `<div class="admin-error">${escapeHtml(error.message)}</div>
      <section class="admin-panel"><h2>Administrator sign-in required</h2>
      <p>Use the <a href="/premium.html">student workspace</a> to sign in with an administrator account.</p></section>`;
  }
}

navButtons.forEach((button) => button.addEventListener("click", () => {
  state.section = button.dataset.section;
  state.error = "";
  render();
}));

logoutButton.addEventListener("click", async () => {
  try {
    await apiPost("/api/auth/logout", {});
  } finally {
    window.location.assign("/premium.html");
  }
});

main.addEventListener("submit", async (event) => {
  const form = event.target.closest("form[data-form]");
  if (!form) return;
  event.preventDefault();
  if (form.dataset.form === "search-students") {
    state.search = String(new FormData(form).get("query") || "").trim();
    state.pending = true;
    state.error = "";
    try {
      await loadAdminData();
      render();
    } catch (error) {
      state.error = error.message;
      render();
    } finally {
      state.pending = false;
    }
  } else if (form.dataset.form === "premium-resource") {
    state.pending = true;
    state.error = "";
    try {
      const values = new FormData(form);
      const result = await apiPost("/api/admin/premium-resources", {
        title: values.get("title"),
        course: values.get("course"),
        content: values.get("content"),
      });
      await loadAdminData();
      state.error = "";
      main.innerHTML = `<div class="admin-success" role="status">Resource saved successfully (${formatCount(result.chunkCount)} chunks).</div>${contentSection()}`;
    } catch (error) {
      state.error = error.message;
      render();
    } finally {
      state.pending = false;
    }
  }
});

main.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-action='toggle-suspension']");
  if (!button) return;
  state.pending = true;
  state.error = "";
  try {
    await apiPost(`/api/admin/users/${encodeURIComponent(button.dataset.userId)}/suspend`, {
      suspended: button.dataset.suspended === "true",
    });
    await loadAdminData();
    render();
  } catch (error) {
    state.error = error.message;
    render();
  } finally {
    state.pending = false;
  }
});

start();
