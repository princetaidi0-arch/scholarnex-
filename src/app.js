import { formatCount, loadCatalog, readBookmarks, writeBookmarks } from "./catalog.js";

const app = document.querySelector("#app");
const loadingState = document.querySelector("#loading-state");
const searchInput = document.querySelector("#global-search");
const navButtons = [...document.querySelectorAll("[data-view]")];

const state = {
  catalog: null,
  view: "overview",
  query: "",
  level: "all",
  semester: "all",
  selectedCourseId: null,
  bookmarks: new Set(),
};

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

function statusLabel(status) {
  if (status === "verified") return "Verified local copy";
  if (status === "partial") return "Download incomplete";
  if (status === "failed") return "Download failed";
  return "Not verified locally";
}

function statusClass(status) {
  if (status === "verified") return "status-verified";
  if (status === "partial") return "status-partial";
  if (status === "failed") return "status-failed";
  return "status-pending";
}

function courseMatches(course, query) {
  if (!query) return true;
  const normalized = query.toLocaleLowerCase();
  return [
    course.name,
    course.level,
    course.semester,
    ...course.topicsFromSourceTitles,
    ...course.materials.map((file) => file.title),
    ...course.pastQuestions.map((file) => file.title),
  ].some((value) => value.toLocaleLowerCase().includes(normalized));
}

function sourceCard(file, courseName) {
  const saved = state.bookmarks.has(file.id);
  const typeLabel = file.type === "unknown" ? "File type not stated" : file.type.toUpperCase();
  return `
    <article class="source-row">
      <div class="file-type-mark" aria-hidden="true">${escapeHtml(typeLabel.slice(0, 4))}</div>
      <div class="source-row-copy">
        <strong>${escapeHtml(file.title)}</strong>
        <span>${escapeHtml(courseName)} · ${escapeHtml(typeLabel)}</span>
      </div>
      <span class="status-pill ${statusClass(file.status)}">${escapeHtml(statusLabel(file.status))}</span>
      <div class="source-row-actions">
        <button class="icon-button ${saved ? "is-saved" : ""}" type="button"
          data-action="bookmark" data-file-id="${escapeHtml(file.id)}"
          aria-label="${saved ? "Remove saved source" : "Save source"}" title="${saved ? "Remove saved source" : "Save source"}">
          ${saved ? "★" : "☆"}
        </button>
        <a class="text-link" href="${escapeHtml(file.sourceUrl)}" target="_blank" rel="noopener noreferrer">
          Open source <span aria-hidden="true">↗</span>
        </a>
      </div>
    </article>`;
}

function courseCard(course) {
  const coverage = course.fileCount
    ? `${formatCount(course.verifiedCount)} of ${formatCount(course.fileCount)} files verified`
    : "No files found in this course folder";
  const percent = course.fileCount
    ? Math.round((course.verifiedCount / course.fileCount) * 100)
    : 0;
  return `
    <article class="course-card">
      <div class="course-card-top">
        <span class="level-tag">${escapeHtml(course.level)}</span>
        <button class="icon-button ${state.bookmarks.has(`course:${course.id}`) ? "is-saved" : ""}"
          type="button" data-action="bookmark-course" data-course-id="${escapeHtml(course.id)}"
          aria-label="${state.bookmarks.has(`course:${course.id}`) ? "Remove saved course" : "Save course"}">
          ${state.bookmarks.has(`course:${course.id}`) ? "★" : "☆"}
        </button>
      </div>
      <h3>${escapeHtml(course.name)}</h3>
      <p class="course-semester">${escapeHtml(course.semester)}</p>
      <div class="course-counts">
        <span><strong>${formatCount(course.materialCount)}</strong> materials</span>
        <span><strong>${formatCount(course.pastQuestionCount)}</strong> question files</span>
      </div>
      <div class="course-progress">
        <div class="course-progress-label">
          <span>${escapeHtml(coverage)}</span>
          <strong>${percent}%</strong>
        </div>
        <div class="progress-track"><span style="width:${percent}%"></span></div>
      </div>
      <button class="course-open" type="button" data-action="open-course" data-course-id="${escapeHtml(course.id)}">
        View source files <span aria-hidden="true">→</span>
      </button>
    </article>`;
}

function statCard(label, value, note, symbol) {
  return `
    <article class="stat-card">
      <span class="stat-symbol" aria-hidden="true">${symbol}</span>
      <span class="stat-label">${escapeHtml(label)}</span>
      <strong>${escapeHtml(value)}</strong>
      <small>${escapeHtml(note)}</small>
    </article>`;
}

function renderOverview() {
  const summary = state.catalog.summary;
  const coursesWithFiles = state.catalog.courses.filter((course) => course.fileCount > 0).length;
  const questionCourses = state.catalog.courses.filter((course) => course.pastQuestionCount > 0).length;
  const featured = [...state.catalog.courses]
    .filter((course) => course.verifiedCount > 0)
    .sort((a, b) => b.verifiedCount - a.verifiedCount)
    .slice(0, 3);
  const pendingCount = summary.notVerifiedFileCount + summary.failedFileCount + summary.partialFileCount;

  return `
    <section class="welcome-panel">
      <div class="welcome-copy">
        <span class="eyebrow"><span class="eyebrow-dot"></span> SOURCE-FIRST STUDY SPACE</span>
        <h1>Study with your<br /><em>course materials.</em></h1>
        <p>Browse the FUTMINNA Drive collection by level and semester. Every item links back to its original source; availability is shown clearly.</p>
        <button class="button button-gold" type="button" data-action="navigate" data-view="library">
          Explore course library <span aria-hidden="true">→</span>
        </button>
      </div>
      <div class="welcome-art" aria-hidden="true">
        <div class="orbit orbit-one"></div>
        <div class="orbit orbit-two"></div>
        <div class="art-book">
          <div class="art-book-page"></div>
          <div class="art-book-spine"></div>
          <span class="art-star">✦</span>
        </div>
        <span class="art-caption">LEARN · PRACTISE · GROW</span>
      </div>
    </section>

    <section class="stats-grid" aria-label="Source inventory summary">
      ${statCard("Indexed source files", formatCount(summary.fileCount), "From the shared Drive folders", "▤")}
      ${statCard("Verified local copies", formatCount(summary.verifiedFileCount), "File signatures checked", "✓")}
      ${statCard("Course folders", formatCount(coursesWithFiles), "With at least one source file", "◫")}
      ${statCard("Past-question files", formatCount(summary.pastQuestionFileCount), `Across ${formatCount(questionCourses)} courses`, "▧")}
    </section>

    <div class="section-heading">
      <div>
        <span class="eyebrow eyebrow-dark">AVAILABLE TO START</span>
        <h2>Courses with verified sources</h2>
      </div>
      <button class="text-button" type="button" data-action="navigate" data-view="library">Browse all courses <span aria-hidden="true">→</span></button>
    </div>
    <section class="course-grid course-grid-featured">
      ${featured.length
        ? featured.map(courseCard).join("")
        : `<p class="empty-state">No verified course sources are available yet.</p>`}
    </section>

    <section class="coverage-notice">
      <span class="notice-symbol" aria-hidden="true">i</span>
      <div>
        <strong>Source coverage is still in progress</strong>
        <p>${formatCount(pendingCount)} listed files do not currently have a verified local copy. They remain visible in the catalog with their status; lesson text and question wording are not fabricated.</p>
      </div>
      <button class="text-button" type="button" data-action="navigate" data-view="library">Review coverage <span aria-hidden="true">→</span></button>
    </section>

    <div class="source-footer-line">
      <span>Federal University of Technology Minna</span>
      <span>Materials are attributed to their original Drive file.</span>
    </div>`;
}

function filterControls() {
  const levels = [...new Set(state.catalog.courses.map((course) => course.level))];
  const semesters = [...new Set(state.catalog.courses.map((course) => course.semester))];
  return `
    <div class="filter-controls">
      <label>
        <span class="visually-hidden">Filter by level</span>
        <select id="level-filter">
          <option value="all">All levels</option>
          ${levels.map((level) => `<option value="${escapeHtml(level)}" ${state.level === level ? "selected" : ""}>${escapeHtml(level)}</option>`).join("")}
        </select>
      </label>
      <label>
        <span class="visually-hidden">Filter by semester</span>
        <select id="semester-filter">
          <option value="all">All semesters</option>
          ${semesters.map((semester) => `<option value="${escapeHtml(semester)}" ${state.semester === semester ? "selected" : ""}>${escapeHtml(semester)}</option>`).join("")}
        </select>
      </label>
    </div>`;
}

function renderLibrary(questionsOnly = false) {
  const courses = state.catalog.courses.filter((course) => (
    (state.level === "all" || course.level === state.level)
    && (state.semester === "all" || course.semester === state.semester)
    && (!questionsOnly || course.pastQuestionCount > 0)
    && courseMatches(course, state.query)
  ));
  const heading = questionsOnly ? "Past-question sources" : "Course library";
  const subheading = questionsOnly
    ? "Original question files grouped by their source course. Question text is not recreated here."
    : "Browse the courses present in Drive. Course names, source files and availability come from the inventory.";

  return `
    <section class="page-heading">
      <div>
        <span class="eyebrow eyebrow-dark">FUTMINNA SOURCE LIBRARY</span>
        <h1>${heading}</h1>
        <p>${subheading}</p>
      </div>
      ${filterControls()}
    </section>
    <div class="results-line">
      <span><strong>${formatCount(courses.length)}</strong> course folders</span>
      <span class="results-hint">${state.query ? `Matching “${escapeHtml(state.query)}”` : "Search by course, source title or course code"}</span>
    </div>
    <section class="course-grid">
      ${courses.length
        ? courses.map(courseCard).join("")
        : `<div class="empty-state"><strong>No matching source folders</strong><span>Try a different search or filter.</span></div>`}
    </section>`;
}

function renderCourse(course) {
  const resources = [...course.materials, ...course.pastQuestions, ...course.images];
  const statusText = course.verifiedCount
    ? `${formatCount(course.verifiedCount)} of ${formatCount(course.fileCount)} files have verified local copies.`
    : "No files in this course currently have a verified local copy.";
  const topicLabels = course.topicsFromSourceTitles.slice(0, 8);

  return `
    <section class="course-detail-heading">
      <button class="back-button" type="button" data-action="back">← Back to courses</button>
      <div class="detail-title-row">
        <div>
          <span class="eyebrow eyebrow-dark">${escapeHtml(course.level)} · ${escapeHtml(course.semester)}</span>
          <h1>${escapeHtml(course.name)}</h1>
          <p>${escapeHtml(statusText)} The list below reflects source-file names and folder placement only.</p>
        </div>
        <a class="button button-outline" href="${escapeHtml(course.folderUrl)}" target="_blank" rel="noopener noreferrer">Open course folder ↗</a>
      </div>
    </section>
    <section class="detail-stats">
      ${statCard("Source files", formatCount(course.fileCount), "Listed in this Drive folder", "▤")}
      ${statCard("Verified locally", formatCount(course.verifiedCount), "Local copies checked", "✓")}
      ${statCard("Question files", formatCount(course.pastQuestionCount), "Original source files", "▧")}
    </section>
    ${topicLabels.length ? `
      <section class="topic-strip">
        <div class="topic-strip-heading">
          <span class="eyebrow eyebrow-dark">TITLES FROM STUDY MATERIALS</span>
          <p>These are original file titles, not generated lesson topics.</p>
        </div>
        <div class="topic-chips">${topicLabels.map((title) => `<span>${escapeHtml(title)}</span>`).join("")}</div>
      </section>` : ""}
    <section class="resource-section">
      <div class="section-heading section-heading-compact">
        <div><h2>Lecture materials</h2><p>Original notes and study files</p></div>
        <span class="section-count">${formatCount(course.materialCount)}</span>
      </div>
      ${course.materials.length
        ? `<div class="source-list">${course.materials.map((file) => sourceCard(file, course.name)).join("")}</div>`
        : `<div class="empty-inline">No lecture material files were listed in this course folder.</div>`}
    </section>
    <section class="resource-section">
      <div class="section-heading section-heading-compact">
        <div><h2>Past-question files</h2><p>Grouped only where the Drive folder identifies them as past questions</p></div>
        <span class="section-count">${formatCount(course.pastQuestionCount)}</span>
      </div>
      ${course.pastQuestions.length
        ? `<div class="source-list">${course.pastQuestions.map((file) => sourceCard(file, course.name)).join("")}</div>`
        : `<div class="empty-inline">No past-question folder or files were identified for this course.</div>`}
    </section>
    ${course.images.length ? `
      <section class="resource-section">
        <div class="section-heading section-heading-compact">
          <div><h2>Image materials</h2><p>Original image files; OCR has not been run</p></div>
          <span class="section-count">${formatCount(course.images.length)}</span>
        </div>
        <div class="source-list">${course.images.map((file) => sourceCard(file, course.name)).join("")}</div>
      </section>` : ""}
    <div class="coverage-notice">
      <span class="notice-symbol" aria-hidden="true">i</span>
      <div><strong>Original source content is not reproduced here</strong><p>Open the linked Drive file to read its full notes or questions. Unverified downloads are marked and are not presented as completed lesson content.</p></div>
    </div>`;
}

function renderBookmarks() {
  const saved = state.catalog.courses.flatMap((course) => [
    ...course.materials,
    ...course.pastQuestions,
    ...course.images,
  ].filter((file) => state.bookmarks.has(file.id)).map((file) => ({ file, course })));
  const savedCourses = state.catalog.courses.filter((course) => state.bookmarks.has(`course:${course.id}`));

  return `
    <section class="page-heading">
      <div>
        <span class="eyebrow eyebrow-dark">YOUR BROWSER</span>
        <h1>Saved sources</h1>
        <p>Bookmarks are stored in this browser only; they are not student-account progress.</p>
      </div>
    </section>
    ${savedCourses.length ? `
      <div class="saved-course-list">
        ${savedCourses.map((course) => `<button class="saved-course" type="button" data-action="open-course" data-course-id="${escapeHtml(course.id)}"><span>${escapeHtml(course.name)}</span><small>${escapeHtml(course.level)} · ${escapeHtml(course.semester)}</small></button>`).join("")}
      </div>` : ""}
    ${saved.length
      ? `<div class="source-list">${saved.map(({ file, course }) => sourceCard(file, course.name)).join("")}</div>`
      : `<div class="empty-state"><strong>No saved sources yet</strong><span>Use the star beside a course or source file to save it here.</span></div>`}`;
}

function renderImageAssets() {
  const images = state.catalog.imageAssets.filter((file) => (
    !state.query
    || [file.title, file.sourceTitle, file.path]
      .some((value) => value.toLocaleLowerCase().includes(state.query.toLocaleLowerCase()))
  ));

  return `
    <section class="page-heading">
      <div>
        <span class="eyebrow eyebrow-dark">DRIVE IMAGE FOLDER</span>
        <h1>Image materials</h1>
        <p>Original image files from the inventoried Drive image folder. OCR has not been run, so no image text is presented as course content.</p>
      </div>
    </section>
    <div class="results-line">
      <span><strong>${formatCount(images.length)}</strong> image files</span>
      <span class="results-hint">${state.query ? `Matching “${escapeHtml(state.query)}”` : "Original Drive source files"}</span>
    </div>
    ${images.length
      ? `<div class="source-list">${images.map((file) => sourceCard(file, "Drive image collection")).join("")}</div>`
      : `<div class="empty-state"><strong>No matching image files</strong><span>Try a different search.</span></div>`}`;
}

function renderMain() {
  if (!state.catalog) return;
  const currentCourse = state.catalog.courses.find((course) => course.id === state.selectedCourseId);
  if (currentCourse) {
    app.innerHTML = renderCourse(currentCourse);
  } else if (state.view === "overview") {
    app.innerHTML = renderOverview();
  } else if (state.view === "library") {
    app.innerHTML = renderLibrary(false);
  } else if (state.view === "questions") {
    app.innerHTML = renderLibrary(true);
  } else if (state.view === "images") {
    app.innerHTML = renderImageAssets();
  } else {
    app.innerHTML = renderBookmarks();
  }

  document.querySelectorAll(".nav-item").forEach((button) => {
    button.classList.toggle("is-active", button.dataset.view === state.view);
  });
  document.querySelector("#bookmark-count").textContent = String(
    [...state.bookmarks].filter((id) => !id.startsWith("course:")).length
      + [...state.bookmarks].filter((id) => id.startsWith("course:")).length,
  );
  document.querySelector("#image-count").textContent = formatCount(state.catalog.imageAssets.length);
  const filterBar = app.querySelector("#level-filter");
  if (filterBar) filterBar.addEventListener("change", (event) => {
    state.level = event.target.value;
    renderMain();
  });
  const semesterBar = app.querySelector("#semester-filter");
  if (semesterBar) semesterBar.addEventListener("change", (event) => {
    state.semester = event.target.value;
    renderMain();
  });
}

function updateCoverage() {
  const { verifiedFileCount, fileCount } = state.catalog.summary;
  document.querySelector("#sidebar-verified").textContent = formatCount(verifiedFileCount);
  document.querySelector("#sidebar-total").textContent = `of ${formatCount(fileCount)} indexed files`;
  document.querySelector("#coverage-bar").style.width = `${Math.round((verifiedFileCount / fileCount) * 100)}%`;
}

function toggleBookmark(id) {
  if (state.bookmarks.has(id)) state.bookmarks.delete(id);
  else state.bookmarks.add(id);
  writeBookmarks([...state.bookmarks]);
  renderMain();
}

async function start() {
  try {
    state.catalog = await loadCatalog();
    state.bookmarks = new Set(readBookmarks());
    loadingState.hidden = true;
    updateCoverage();
    renderMain();
  } catch (error) {
    loadingState.hidden = true;
    app.innerHTML = `
      <section class="fatal-state">
        <span class="eyebrow eyebrow-dark">SOURCE CATALOG UNAVAILABLE</span>
        <h1>Could not load the course inventory.</h1>
        <p>${escapeHtml(error.message)}</p>
        <button class="button button-dark" type="button" data-action="retry">Try again</button>
      </section>`;
  }
}

navButtons.forEach((button) => {
  button.addEventListener("click", () => {
    state.view = button.dataset.view;
    state.selectedCourseId = null;
    state.level = "all";
    state.semester = "all";
    renderMain();
  });
});

searchInput.addEventListener("input", (event) => {
  state.query = event.target.value.trim();
  if (state.view === "overview") state.view = "library";
  state.selectedCourseId = null;
  renderMain();
});

document.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    searchInput.focus();
  }
  if (event.key === "Escape" && state.selectedCourseId) {
    state.selectedCourseId = null;
    renderMain();
  }
});

app.addEventListener("click", (event) => {
  const button = event.target.closest("[data-action]");
  if (!button) return;
  const action = button.dataset.action;

  if (action === "navigate") {
    state.view = button.dataset.view;
    state.selectedCourseId = null;
    state.level = "all";
    state.semester = "all";
    renderMain();
  } else if (action === "open-course") {
    state.selectedCourseId = button.dataset.courseId;
    renderMain();
    document.querySelector("#main-content").scrollTo({ top: 0, behavior: "smooth" });
  } else if (action === "back") {
    state.selectedCourseId = null;
    state.view = "library";
    renderMain();
  } else if (action === "bookmark") {
    toggleBookmark(button.dataset.fileId);
  } else if (action === "bookmark-course") {
    toggleBookmark(`course:${button.dataset.courseId}`);
  } else if (action === "retry") {
    loadingState.hidden = false;
    app.replaceChildren();
    start();
  }
});

start();
