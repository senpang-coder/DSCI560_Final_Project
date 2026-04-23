const $ = (id) => document.getElementById(id);

const authPanel = $("auth");
const chatPanel = $("chat");
const messagesDiv = $("messages");
const usernameInput = $("username");
const passwordInput = $("password");
const authMsg = $("authMsg");

const signupBtn = $("signupBtn");
const loginBtn = $("loginBtn");
const logoutBtn = $("logoutBtn");

const chatInput = $("chatInput");
const sendBtn = $("sendBtn");

const pdfInput = $("pdfInput");
const uploadBtn = $("uploadBtn");
const uploadStatus = $("uploadStatus");
const docList = $("docList");

const clearChatBtn = $("clearChatBtn");

const API = location.origin + "/api";
let token = sessionStorage.getItem("token") || "";
let currentUsername = sessionStorage.getItem("currentUsername") || "";
let ws = null;
let aiLoadingEl = null;

function showAuth() {
  authPanel.classList.remove("hidden");
  chatPanel.classList.add("hidden");
}

function showChat() {
  authPanel.classList.add("hidden");
  chatPanel.classList.remove("hidden");
}

async function callAPI(path, method = "GET", body) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers["Authorization"] = "Bearer " + token;

  const res = await fetch(API + path, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined
  });

  if (!res.ok) {
    let detail = "HTTP " + res.status;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch (e) {}
    throw new Error(detail);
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
    body: formData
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

// --- Document list ---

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
  } catch (err) {
    alert(err.message);
  }
}

// --- AI loading indicator ---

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

// --- Message rendering ---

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
    } catch (err) {
      alert(err.message);
    }
  });
  return btn;
}

function addMessage(m) {
  if (m?.id != null) {
    const existing = document.querySelector(`[data-message-id="${m.id}"]`);
    if (existing) return;
  }

  if (m.is_bot) {
    removeAiLoading();
  }

  // System message: [System] prefix → render as centered notice, strip the prefix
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
    return;
  }

  const isMine = !m.is_bot && currentUsername && m.username === currentUsername;

  const el = document.createElement("div");
  el.className = "message";

  if (m.is_bot) {
    el.classList.add("bot");
  } else if (isMine) {
    el.classList.add("mine");
  } else {
    el.classList.add("other");
  }

  if (m?.id != null) {
    el.dataset.messageId = String(m.id);
  }

  const meta = document.createElement("div");
  meta.className = "meta";

  const roleLabel = m.is_bot ? "✨ AI Assistant" : `👤 ${m.username || "unknown"}`;
  meta.textContent = `${roleLabel} • ${new Date(m.created_at).toLocaleString()}`;

  const body = document.createElement("div");
  body.className = "message-body";
  body.textContent = m.content;

  el.appendChild(meta);
  el.appendChild(body);

  if (m?.id != null) {
    el.appendChild(makeDeleteBtn(m.id));
  }

  messagesDiv.appendChild(el);
  messagesDiv.scrollTop = messagesDiv.scrollHeight;
}

async function loadMessages() {
  const data = await callAPI("/messages");
  messagesDiv.innerHTML = "";
  removeAiLoading();
  for (const m of data.messages) addMessage(m);
}

// --- Auth ---

signupBtn.onclick = async () => {
  try {
    const username = usernameInput.value.trim();

    const out = await callAPI("/signup", "POST", {
      username,
      password: passwordInput.value
    });

    token = out.token;
    currentUsername = username;

    sessionStorage.setItem("token", token);
    sessionStorage.setItem("currentUsername", currentUsername);

    await loadMessages();
    await loadDocuments();
    connectWS();
    showChat();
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
      password: passwordInput.value
    });

    token = out.token;
    currentUsername = username;

    sessionStorage.setItem("token", token);
    sessionStorage.setItem("currentUsername", currentUsername);

    await loadMessages();
    await loadDocuments();
    connectWS();
    showChat();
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
  showAuth();
};

// --- Send message ---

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
    alert(e.message);
  }
};

chatInput?.addEventListener("keydown", async (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    sendBtn.click();
  }
});

// --- Upload ---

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
  } catch (e) {
    if (uploadStatus) uploadStatus.textContent = e.message;
  }
});

// --- Clear chat ---

clearChatBtn?.addEventListener("click", async () => {
  const confirmed = window.confirm("Clear all chat messages?");
  if (!confirmed) return;

  try {
    await clearChat();
    removeAiLoading();
    await loadMessages();
  } catch (e) {
    alert(e.message);
  }
});

// --- Quick prompts ---

document.querySelectorAll(".quick-prompt").forEach((item) => {
  item.addEventListener("click", () => {
    if (chatInput) {
      const text = item.textContent.trim();
      chatInput.value = `@ai ${text}`;
    }
    chatInput?.focus();
  });
});

// --- WebSocket ---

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
        // Refresh doc list when a system message about upload/removal arrives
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

// --- Init ---

if (token) {
  loadMessages()
    .then(async () => {
      await loadDocuments();
      connectWS();
      showChat();
    })
    .catch(() => showAuth());
} else {
  showAuth();
}
