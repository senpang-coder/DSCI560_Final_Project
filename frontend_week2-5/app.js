// =========================================================================
// AdmitAssist — frontend controller
// =========================================================================

const $ = (id) => document.getElementById(id);

// ---- Core DOM refs ----
const authPanel       = $("auth");
const chatPanel       = $("chat");
const messagesDiv     = $("messages");
const usernameInput   = $("username");
const passwordInput   = $("password");
const authMsg         = $("authMsg");

const signupBtn       = $("signupBtn");
const loginBtn        = $("loginBtn");
const logoutBtn       = $("logoutBtn");

const chatInput       = $("chatInput");
const sendBtn         = $("sendBtn");

const pdfInput        = $("pdfInput");
const uploadBtn       = $("uploadBtn");
const uploadStatus    = $("uploadStatus");
const docList         = $("docList");

const clearChatBtn    = $("clearChatBtn");

// ---- New refs (responsive + new features) ----
const userBadge           = $("userBadge");
const caseSelector        = $("caseSelector");
const caseSelectorMobile  = $("caseSelectorMobile");
const sidebarToggleLeft   = $("sidebarToggleLeft");
const sidebarToggleRight  = $("sidebarToggleRight");
const leftSidebar         = $("leftSidebar");
const rightSidebar        = $("rightSidebar");
const sidebarOverlay      = $("sidebarOverlay");

const quickPromptList     = $("quickPromptList");
const refreshPromptsBtn   = $("refreshPromptsBtn");

const memberList          = $("memberList");
const summaryBody         = $("summaryBody");
const nextStepsBody       = $("nextStepsBody");
const refreshSummaryBtn   = $("refreshSummaryBtn");
const refreshNextStepsBtn = $("refreshNextStepsBtn");

const toastContainer      = $("toastContainer");

// ---- State ----
const API = location.origin + "/api";
let token = sessionStorage.getItem("token") || "";
let currentUsername = sessionStorage.getItem("currentUsername") || "";
let ws = null;
let aiLoadingEl = null;

// Cache of last-seen messages so we can derive the member list without
// an extra roundtrip. Keyed by message id.
const messageCache = new Map();

// =========================================================================
// View switching
// =========================================================================

function showAuth() {
  authPanel.classList.remove("hidden");
  chatPanel.classList.add("hidden");
}

function showChat() {
  authPanel.classList.add("hidden");
  chatPanel.classList.remove("hidden");
  if (userBadge && currentUsername) {
    userBadge.textContent = `👤 ${currentUsername}`;
  }
}

// =========================================================================
// API helpers
// =========================================================================

async function callAPI(path, method = "GET", body) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers["Authorization"] = "Bearer " + token;

  const res = await fetch(API + path, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
  });

  if (!res.ok) {
    let detail = "HTTP " + res.status;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch (e) {}
    const err = new Error(detail);
    err.status = res.status;
    throw err;
  }

  const text = await res.text();
  try {
    return text ? JSON.parse(text) : { ok: true };
  } catch (e) {
    return { ok: true };
  }
}

async function uploadPDF(file) {
  const formData = new FormData();
  formData.append("file", file);

  const headers = {};
  if (token) headers["Authorization"] = "Bearer " + token;

  const res = await fetch(API + "/upload", {
    method: "POST",
    headers,
    body: formData,
  });

  if (!res.ok) {
    let detail = "Upload failed";
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch (e) {}
    throw new Error(detail);
  }

  return res.json();
}

async function clearChat() {
  return callAPI("/chat/clear", "POST");
}

async function deleteMessage(messageId) {
  return callAPI(`/messages/${messageId}`, "DELETE");
}

// =========================================================================
// Toast notifications
// =========================================================================

function showToast(message, kind = "info", ms = 2600) {
  if (!toastContainer) return;

  const el = document.createElement("div");
  el.className = `toast ${kind}`;

  const dot = document.createElement("span");
  dot.className = "dot";

  const text = document.createElement("span");
  text.textContent = message;

  el.appendChild(dot);
  el.appendChild(text);
  toastContainer.appendChild(el);

  setTimeout(() => {
    el.classList.add("leaving");
    setTimeout(() => el.remove(), 220);
  }, ms);
}

// =========================================================================
// Quick Prompts — static pool w/ rotation
// Future: replace randomPromptSet() with a context-aware recommendation
// once backend provides recent-message summaries (teammate's summary feature).
// =========================================================================

const PROMPT_POOL = [
  // Generic application starters
  ["What documents are required?", "What is the deadline?", "Is GRE required?", "Summarize this SOP."],
  ["What is the minimum GPA?", "What are the tuition fees?", "Does the program offer funding?", "How many letters of recommendation are needed?"],
  ["Key takeaways from the requirement doc?", "Timeline for this application?", "What's missing from my SOP?", "Suggest improvements for my resume."],
  ["Compare my SOP to the program's focus.", "List the application checklist.", "Any language test waiver options?", "Draft a short self-introduction."],
  ["What's the acceptance rate?", "Who should I contact for questions?", "Required test scores summary.", "Any scholarships I can apply for?"],
];

let promptSetIndex = 0;

function renderQuickPrompts() {
  if (!quickPromptList) return;
  quickPromptList.innerHTML = "";
  const set = PROMPT_POOL[promptSetIndex % PROMPT_POOL.length];
  for (const text of set) {
    const el = document.createElement("div");
    el.className = "quick-prompt";
    el.textContent = text;
    el.addEventListener("click", () => {
      if (chatInput) {
        chatInput.value = `@ai ${text}`;
        chatInput.focus();
      }
      // On mobile, close the drawer after pick so the chat is visible
      if (leftSidebar?.classList.contains("open")) closeAllDrawers();
    });
    quickPromptList.appendChild(el);
  }
}

function rotatePromptSet() {
  promptSetIndex = (promptSetIndex + 1) % PROMPT_POOL.length;
  renderQuickPrompts();
  showToast("Quick prompts refreshed", "info", 1600);
}

refreshPromptsBtn?.addEventListener("click", rotatePromptSet);

// =========================================================================
// Document list
// =========================================================================

async function loadDocuments() {
  if (!token || !docList) return;

  try {
    const data = await callAPI("/documents");
    renderDocList(data.documents || []);
  } catch (e) {
    // Silently fail — don't break the main chat flow
  }
}

function renderDocList(docs) {
  if (!docList) return;
  docList.innerHTML = "";

  if (docs.length === 0) {
    const empty = document.createElement("div");
    empty.className = "doc-list-empty";
    empty.textContent = "No documents uploaded yet.";
    docList.appendChild(empty);
    return;
  }

  for (const doc of docs) {
    const item = document.createElement("div");
    item.className = "doc-item";

    const info = document.createElement("div");
    info.className = "doc-item-info";

    const name = document.createElement("div");
    name.className = "doc-item-name";
    name.textContent = doc.filename;

    const meta = document.createElement("div");
    meta.className = "doc-item-meta";
    const uploaderStr = doc.uploader ? `by ${doc.uploader}` : "";
    const dateStr = doc.created_at ? new Date(doc.created_at).toLocaleDateString() : "";
    meta.textContent = [uploaderStr, dateStr].filter(Boolean).join(" · ");

    info.appendChild(name);
    info.appendChild(meta);

    const delBtn = document.createElement("button");
    delBtn.className = "doc-item-delete";
    delBtn.type = "button";
    delBtn.title = "Remove document";
    delBtn.textContent = "×";
    delBtn.addEventListener("click", () => deleteDoc(doc.id, doc.filename));

    item.appendChild(info);
    item.appendChild(delBtn);
    docList.appendChild(item);
  }
}

async function deleteDoc(docId, filename) {
  const confirmed = window.confirm(`Remove "${filename}" from the workspace?`);
  if (!confirmed) return;

  try {
    await callAPI(`/documents/${docId}`, "DELETE");
    await loadDocuments();
    showToast(`Removed ${filename}`, "success");
  } catch (err) {
    showToast(err.message, "error");
  }
}

// =========================================================================
// AI loading indicator
// =========================================================================

function removeAiLoading() {
  if (aiLoadingEl && aiLoadingEl.parentNode) {
    aiLoadingEl.parentNode.removeChild(aiLoadingEl);
  }
  aiLoadingEl = null;
}

function showAiLoading() {
  removeAiLoading();

  const el = document.createElement("div");
  el.className = "message bot loading-message";

  const meta = document.createElement("div");
  meta.className = "meta";
  meta.textContent = "✨ AI Assistant • thinking...";

  const body = document.createElement("div");
  body.className = "message-body";

  const spinner = document.createElement("span");
  spinner.className = "spinner";

  const text = document.createElement("span");
  text.textContent = " Generating response...";

  body.appendChild(spinner);
  body.appendChild(text);

  el.appendChild(meta);
  el.appendChild(body);

  messagesDiv.appendChild(el);
  messagesDiv.scrollTop = messagesDiv.scrollHeight;

  aiLoadingEl = el;
}

// =========================================================================
// Message rendering
// =========================================================================

function makeDeleteBtn(msgId) {
  const btn = document.createElement("button");
  btn.className = "msg-delete-btn";
  btn.type = "button";
  btn.title = "Hide message";
  btn.textContent = "×";
  btn.addEventListener("click", async (e) => {
    e.stopPropagation();
    const confirmed = window.confirm("Hide this message from your view?");
    if (!confirmed) return;
    try {
      await deleteMessage(msgId);
      await loadMessages();
      showToast("Message hidden from your view", "success", 1800);
    } catch (err) {
      showToast(err.message, "error");
    }
  });
  return btn;
}

function addMessage(m) {
  if (m?.id != null) {
    const existing = document.querySelector(`[data-message-id="${m.id}"]`);
    if (existing) return;
    messageCache.set(m.id, m);
  }

  if (m.is_bot) {
    removeAiLoading();
  }

  // System message
  if (!m.is_bot && m.content?.startsWith("[System]")) {
    const el = document.createElement("div");
    el.className = "message system";
    if (m?.id != null) el.dataset.messageId = String(m.id);

    const body = document.createElement("div");
    body.className = "message-body";
    body.textContent = m.content.slice("[System]".length).trim();

    el.appendChild(body);
    if (m?.id != null) el.appendChild(makeDeleteBtn(m.id));
    messagesDiv.appendChild(el);
    messagesDiv.scrollTop = messagesDiv.scrollHeight;
    refreshMembers();
    return;
  }

  const isMine = !m.is_bot && currentUsername && m.username === currentUsername;

  const el = document.createElement("div");
  el.className = "message";
  if (m.is_bot)       el.classList.add("bot");
  else if (isMine)    el.classList.add("mine");
  else                el.classList.add("other");

  if (m?.id != null) el.dataset.messageId = String(m.id);

  const meta = document.createElement("div");
  meta.className = "meta";
  const roleLabel = m.is_bot ? "✨ AI Assistant" : `👤 ${m.username || "unknown"}`;
  meta.textContent = `${roleLabel} • ${new Date(m.created_at).toLocaleString()}`;

  const body = document.createElement("div");
  body.className = "message-body";
  body.textContent = m.content;

  el.appendChild(meta);
  el.appendChild(body);
  if (m?.id != null) el.appendChild(makeDeleteBtn(m.id));

  messagesDiv.appendChild(el);
  messagesDiv.scrollTop = messagesDiv.scrollHeight;
  refreshMembers();
}

async function loadMessages() {
  const data = await callAPI("/messages");
  messagesDiv.innerHTML = "";
  messageCache.clear();
  removeAiLoading();
  for (const m of data.messages) addMessage(m);
  refreshMembers();
}

// =========================================================================
// Member panel — derived from visible messages
// When backend adds a dedicated /api/members endpoint (e.g. for multi-case
// workspaces with explicit participant lists), swap refreshMembers() to pull
// from that endpoint instead.
// =========================================================================

function refreshMembers() {
  if (!memberList) return;

  const names = new Set();
  for (const m of messageCache.values()) {
    if (!m.is_bot && m.username && !m.content?.startsWith("[System]")) {
      names.add(m.username);
    }
  }

  memberList.innerHTML = "";

  // AI assistant is always first
  const aiItem = document.createElement("div");
  aiItem.className = "member-item ai";
  const aiAvatar = document.createElement("span");
  aiAvatar.className = "avatar";
  aiAvatar.textContent = "AI";
  const aiName = document.createElement("span");
  aiName.textContent = "AI Assistant";
  aiItem.appendChild(aiAvatar);
  aiItem.appendChild(aiName);
  memberList.appendChild(aiItem);

  // Sort human members, current user first
  const sorted = Array.from(names).sort((a, b) => {
    if (a === currentUsername) return -1;
    if (b === currentUsername) return 1;
    return a.localeCompare(b);
  });

  for (const name of sorted) {
    const item = document.createElement("div");
    item.className = "member-item";
    if (name === currentUsername) item.classList.add("you");

    const avatar = document.createElement("span");
    avatar.className = "avatar";
    avatar.textContent = (name[0] || "?").toUpperCase();

    const label = document.createElement("span");
    label.textContent = name === currentUsername ? `${name} (you)` : name;

    item.appendChild(avatar);
    item.appendChild(label);
    memberList.appendChild(item);
  }

  if (sorted.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-hint";
    empty.textContent = "No other members yet.";
    memberList.appendChild(empty);
  }
}

// =========================================================================
// Teammate feature stubs
// 队友正在开发的功能对应的前端占位，后端就绪后只需把 fetchX() 改成真实调用。
// =========================================================================

/**
 * Fetch chat summary.
 * 预期接口（由队友提供）:
 *   GET /api/chat/summary?limit=N
 *   → { summary: string, generated_at: ISO, message_window: number }
 * 当前后端尚未实现，此函数抛 "not_implemented"。
 */
async function fetchSummary() {
  // TODO: 待后端 /api/chat/summary 实现后启用。
  // return callAPI("/chat/summary");
  throw new Error("not_implemented");
}

/**
 * Fetch action-oriented next steps.
 * 预期接口（由队友提供）:
 *   GET /api/chat/next-steps
 *   → { items: [{ text: string, priority?: "high"|"med"|"low" }], generated_at: ISO }
 */
async function fetchNextSteps() {
  // TODO: 待后端 /api/chat/next-steps 实现后启用。
  // return callAPI("/chat/next-steps");
  throw new Error("not_implemented");
}

/**
 * List available cases / workspaces.
 * 预期接口（由队友提供）:
 *   GET /api/cases → { cases: [{ id, name, created_at }] }
 * 后端就绪后，在 loadCases() 调用它并填充 caseSelector。
 * 切换 case 时：需要清空 messageCache、重新 loadMessages / loadDocuments，
 * 并且可能要在 callAPI 里统一带上 X-Case-Id 或作为 query string。
 */
async function fetchCases() {
  // TODO: 待后端 /api/cases 实现后启用。
  // return callAPI("/cases");
  throw new Error("not_implemented");
}

async function loadSummaryInto(el) {
  if (!el) return;
  el.innerHTML = '<div class="empty-hint">Loading…</div>';
  try {
    const data = await fetchSummary();
    if (!data?.summary) {
      el.innerHTML = '<div class="empty-hint">No summary available yet.</div>';
      return;
    }
    el.textContent = data.summary;
  } catch (e) {
    el.innerHTML = '<div class="empty-hint">Summary will appear here once enabled.</div>';
  }
}

async function loadNextStepsInto(el) {
  if (!el) return;
  el.innerHTML = '<div class="empty-hint">Loading…</div>';
  try {
    const data = await fetchNextSteps();
    const items = data?.items || [];
    if (items.length === 0) {
      el.innerHTML = '<div class="empty-hint">No action items yet.</div>';
      return;
    }
    const ul = document.createElement("ul");
    ul.className = "nextsteps-list";
    for (const it of items) {
      const li = document.createElement("li");
      li.textContent = it.text;
      ul.appendChild(li);
    }
    el.innerHTML = "";
    el.appendChild(ul);
  } catch (e) {
    el.innerHTML = '<div class="empty-hint">Action items will appear here once enabled.</div>';
  }
}

async function loadCases() {
  const selectors = [caseSelector, caseSelectorMobile].filter(Boolean);
  if (selectors.length === 0) return;
  try {
    const data = await fetchCases();
    const cases = data?.cases || [];
    if (cases.length === 0) return;

    for (const sel of selectors) {
      sel.innerHTML = "";
      for (const c of cases) {
        const opt = document.createElement("option");
        opt.value = c.id;
        opt.textContent = c.name;
        sel.appendChild(opt);
      }
      sel.disabled = false;
    }

    // Keep both selectors in sync when either one changes.
    // TODO: 当 onchange 触发时，需要：
    //   1. 切换当前 case id（存入某个全局变量，并在 API 请求头/参数里带上）
    //   2. 清空 messageCache、messagesDiv
    //   3. 重新 loadMessages() / loadDocuments()
    const onCaseChange = (e) => {
      const v = e.target.value;
      for (const sel of selectors) {
        if (sel !== e.target) sel.value = v;
      }
    };
    for (const sel of selectors) sel.addEventListener("change", onCaseChange);
  } catch (e) {
    // Endpoint not yet available — keep the selectors disabled.
  }
}

refreshSummaryBtn?.addEventListener("click", () => loadSummaryInto(summaryBody));
refreshNextStepsBtn?.addEventListener("click", () => loadNextStepsInto(nextStepsBody));

// =========================================================================
// Auth
// =========================================================================

signupBtn.onclick = async () => {
  try {
    const username = usernameInput.value.trim();

    const out = await callAPI("/signup", "POST", {
      username,
      password: passwordInput.value,
    });

    token = out.token;
    currentUsername = username;

    sessionStorage.setItem("token", token);
    sessionStorage.setItem("currentUsername", currentUsername);

    await bootstrapLoggedInView();
    authMsg.textContent = "";
  } catch (e) {
    authMsg.textContent = e.message;
  }
};

loginBtn.onclick = async () => {
  try {
    const username = usernameInput.value.trim();

    const out = await callAPI("/login", "POST", {
      username,
      password: passwordInput.value,
    });

    token = out.token;
    currentUsername = username;

    sessionStorage.setItem("token", token);
    sessionStorage.setItem("currentUsername", currentUsername);

    await bootstrapLoggedInView();
    authMsg.textContent = "";
  } catch (e) {
    authMsg.textContent = e.message;
  }
};

logoutBtn.onclick = () => {
  token = "";
  currentUsername = "";

  sessionStorage.removeItem("token");
  sessionStorage.removeItem("currentUsername");

  if (ws) {
    ws.close();
    ws = null;
  }

  removeAiLoading();
  messageCache.clear();
  closeAllDrawers();
  showAuth();
};

async function bootstrapLoggedInView() {
  await loadMessages();
  await loadDocuments();
  renderQuickPrompts();
  await loadCases(); // no-op until backend exposes /api/cases
  connectWS();
  showChat();
}

// =========================================================================
// Send message
// Note: AI mode (document-grounded vs general) is decided server-side.
// Backend is migrating toward: if no active doc → fall back to general chat.
// Frontend doesn't need changes for that switch; it already shows whatever
// the server returns. If a mode indicator in the UI is later desired, expose
// a mode field in the bot message payload and read it here.
// =========================================================================

sendBtn.onclick = async () => {
  const text = chatInput.value.trim();
  if (!text) return;

  chatInput.value = "";

  try {
    await callAPI("/messages", "POST", { content: text });

    if (text.trim().toLowerCase().startsWith("@ai")) {
      showAiLoading();
    }
  } catch (e) {
    removeAiLoading();
    showToast(e.message, "error");
  }
};

chatInput?.addEventListener("keydown", async (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    sendBtn.click();
  }
});

// =========================================================================
// Upload
// =========================================================================

uploadBtn?.addEventListener("click", async () => {
  if (!pdfInput || !pdfInput.files || pdfInput.files.length === 0) {
    if (uploadStatus) uploadStatus.textContent = "Please choose a PDF first.";
    return;
  }

  const file = pdfInput.files[0];

  if (!file.name.toLowerCase().endsWith(".pdf")) {
    if (uploadStatus) uploadStatus.textContent = "Only PDF files are supported.";
    return;
  }

  try {
    if (uploadStatus) uploadStatus.textContent = "Processing document...";
    await uploadPDF(file);
    pdfInput.value = "";
    if (uploadStatus) uploadStatus.textContent = "Upload complete.";
    await loadDocuments();
    showToast(`Uploaded ${file.name}`, "success");
  } catch (e) {
    if (uploadStatus) uploadStatus.textContent = e.message;
    showToast(e.message, "error");
  }
});

// =========================================================================
// Clear chat
// =========================================================================

clearChatBtn?.addEventListener("click", async () => {
  const confirmed = window.confirm("Clear all chat messages from your view?");
  if (!confirmed) return;

  try {
    await clearChat();
    removeAiLoading();
    await loadMessages();
    showToast("Chat cleared from your view", "success");
  } catch (e) {
    showToast(e.message, "error");
  }
});

// =========================================================================
// WebSocket
// =========================================================================

function connectWS() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
    ws.close();
  }

  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws`);

  ws.onmessage = (ev) => {
    try {
      const data = JSON.parse(ev.data);
      if (data.type === "message") {
        addMessage(data.message);
        if (data.message?.content?.startsWith("[System]")) {
          loadDocuments();
        }
      }
    } catch (e) {}
  };

  ws.onclose = () => {
    ws = null;
    if (token) {
      setTimeout(() => {
        if (token && !ws) connectWS();
      }, 2000);
    }
  };
}

// =========================================================================
// Mobile / tablet drawers
// =========================================================================

function openLeftSidebar() {
  leftSidebar?.classList.add("open");
  rightSidebar?.classList.remove("open");
  sidebarOverlay?.classList.add("visible");
}

function openRightSidebar() {
  rightSidebar?.classList.add("open");
  leftSidebar?.classList.remove("open");
  sidebarOverlay?.classList.add("visible");
}

function closeAllDrawers() {
  leftSidebar?.classList.remove("open");
  rightSidebar?.classList.remove("open");
  sidebarOverlay?.classList.remove("visible");
}

sidebarToggleLeft?.addEventListener("click", () => {
  if (leftSidebar?.classList.contains("open")) {
    closeAllDrawers();
  } else {
    openLeftSidebar();
  }
});

sidebarToggleRight?.addEventListener("click", () => {
  if (rightSidebar?.classList.contains("open")) {
    closeAllDrawers();
  } else {
    openRightSidebar();
  }
});

sidebarOverlay?.addEventListener("click", closeAllDrawers);

// Close drawer on escape key
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeAllDrawers();
});

// Close drawers when window crosses back into desktop range
window.addEventListener("resize", () => {
  if (window.matchMedia("(min-width: 1181px)").matches) {
    closeAllDrawers();
  }
});

// =========================================================================
// Init
// =========================================================================

renderQuickPrompts();

if (token) {
  bootstrapLoggedInView().catch(() => showAuth());
} else {
  showAuth();
}
