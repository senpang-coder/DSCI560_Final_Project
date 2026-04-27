const $ = (id) => document.getElementById(id);

const authPanel = $("auth");
const workspacePanel = $("workspacePanel");
const chatPanel = $("chat");
const messagesDiv = $("messages");
const usernameInput = $("username");
const passwordInput = $("password");
const authMsg = $("authMsg");

const signupBtn = $("signupBtn");
const loginBtn = $("loginBtn");
const logoutBtn = $("logoutBtn");
const workspaceLogoutBtn = $("workspaceLogoutBtn");
const backToWorkspacesBtn = $("backToWorkspacesBtn");

const workspaceUserLabel = $("workspaceUserLabel");
const workspaceList = $("workspaceList");
const workspaceNameInput = $("workspaceNameInput");
const createWorkspaceBtn = $("createWorkspaceBtn");
const joinWorkspaceIdInput = $("joinWorkspaceIdInput");
const joinWorkspaceBtn = $("joinWorkspaceBtn");
const workspaceMsg = $("workspaceMsg");
const workspaceTitle = $("workspaceTitle");

const chatInput = $("chatInput");
const sendBtn = $("sendBtn");
const chatAttachmentInput = $("chatAttachmentInput");
const chatAttachBtn = $("chatAttachBtn");
const chatImageInput = $("chatImageInput");
const chatImageBtn = $("chatImageBtn");
const chatImagePreviewRow = $("chatImagePreviewRow");
const imageLightbox = $("imageLightbox");
const imageLightboxImg = $("imageLightboxImg");
const imageLightboxCloseBtn = $("imageLightboxCloseBtn");

const pdfInput = $("pdfInput");
const uploadBtn = $("uploadBtn");
const uploadStatus = $("uploadStatus");
const docList = $("docList");
const docFilter = $("docFilter");
const quickPromptList = $("quickPromptList");
const quickPromptRefreshBtn = $("quickPromptRefreshBtn");

const uploadConfirmModal = $("uploadConfirmModal");
const uploadConfirmTitle = $("uploadConfirmTitle");
const uploadConfirmBody = $("uploadConfirmBody");
const uploadConfirmCandidates = $("uploadConfirmCandidates");
const uploadConfirmActions = $("uploadConfirmActions");

const clearChatBtn = $("clearChatBtn");

const memberList = $("memberList");
const memberCount = $("memberCount");
const tasksUpcomingList = $("tasksUpcomingList");
const tasksOpenList = $("tasksOpenList");
const tasksCompletedList = $("tasksCompletedList");
const generateTasksBtn = $("generateTasksBtn");
const addTaskBtn = $("addTaskBtn");
const tasksStatus = $("tasksStatus");
const tasksEmptyState = $("tasksEmptyState");
const taskDraftModal = $("taskDraftModal");
const taskDraftBody = $("taskDraftBody");
const taskDraftList = $("taskDraftList");
const taskDraftCancelBtn = $("taskDraftCancelBtn");
const taskDraftConfirmBtn = $("taskDraftConfirmBtn");
const manualTaskModal = $("manualTaskModal");
const manualTaskModalTitle = $("manualTaskModalTitle");
const manualTaskModalBody = $("manualTaskModalBody");
const manualTaskTypeTaskBtn = $("manualTaskTypeTaskBtn");
const manualTaskTypeDeadlineBtn = $("manualTaskTypeDeadlineBtn");
const manualTaskTitleInput = $("manualTaskTitleInput");
const manualTaskDueLabel = $("manualTaskDueLabel");
const manualTaskDueInput = $("manualTaskDueInput");
const manualTaskAssigneeInput = $("manualTaskAssigneeInput");
const manualTaskDescriptionInput = $("manualTaskDescriptionInput");
const manualTaskError = $("manualTaskError");
const manualTaskCancelBtn = $("manualTaskCancelBtn");
const manualTaskSaveBtn = $("manualTaskSaveBtn");

const docHistoryModal = $("docHistoryModal");
const docHistoryModalTitle = $("docHistoryModalTitle");
const docHistoryModalSubtitle = $("docHistoryModalSubtitle");
const docHistoryModalBody = $("docHistoryModalBody");
const docHistoryModalCloseBtn = $("docHistoryModalCloseBtn");

const API = location.origin + "/api";
let token = sessionStorage.getItem("token") || "";
let currentUsername = sessionStorage.getItem("currentUsername") || "";
let currentWorkspaceId = sessionStorage.getItem("currentWorkspaceId") || "";
let currentWorkspaceName = sessionStorage.getItem("currentWorkspaceName") || "";
let ws = null;
let aiLoadingEl = null;
let currentDocuments = [];
let currentMessages = [];
let documentVersionsCache = {};
let loadingDocumentHistoryIds = new Set();
let expandedDocumentHistoryIds = new Set();
let currentHistoryDocId = null;
let currentDocFilter = "all";
let collapsedDocGroups = new Set();
let pendingUploadFile = null;
let pendingUploadConfirmToken = "";
let pendingUploadCategory = "";
let pendingChatImages = [];
const MAX_CHAT_IMAGES = 6;
const MAX_CHAT_IMAGE_BYTES = 10 * 1024 * 1024;
const ALLOWED_CHAT_IMAGE_TYPES = new Set([
  "image/png",
  "image/jpeg",
  "image/webp",
  "image/gif",
]);
let currentMembers = [];
let currentOnlineUserIds = new Set();
let currentTasks = [];
let pendingTaskDrafts = [];
let manualTaskMode = "task";
let manualTaskFormMode = "create";
let editingTaskId = null;
let manualTaskOriginalValues = null;
let lastQuickPromptSignature = "";
let quickPromptRotation = 0;
let lastSuggestionEvent = null;
let recentSuggestionEvents = [];
let suggestionRerenderTimer = null;
let availableWorkspaces = [];
const SUGGESTION_EVENT_TTL_MS = 5 * 60 * 1000;
const SUGGESTION_EVENT_HISTORY_LIMIT = 6;

const CATEGORY_LABELS = {
  application_doc: "Applicant Documents",
  reference_doc: "Requirement / Reference Documents",
  uncategorized: "Uncategorized",
};
const APPLICANT_GROUP_CATEGORIES = new Set(["application_doc", "uncategorized"]);
const REFERENCE_GROUP_CATEGORIES = new Set(["reference_doc"]);
const QUICK_PROMPT_ALWAYS = [
  "Summarize the discussion",
  "What are the next steps?",
];
const QUICK_PROMPT_LIMIT = 4;
const QUICK_PROMPT_SUMMARY_TITLES = [
  "What Was Discussed",
  "Decisions & Agreements",
  "Open Items",
];
const QUICK_PROMPT_NEXT_STEPS_TITLES = [
  "Action Items",
  "Blockers",
  "Key Deadlines",
];

function getWorkspaceNameById(workspaceId) {
  const match = availableWorkspaces.find(
    (workspace) => String(workspace.id) === String(workspaceId)
  );
  return match?.name || "";
}

function updateWorkspaceTitle() {
  if (!workspaceTitle) return;
  workspaceTitle.textContent = currentWorkspaceName || "Workspace";
}

function setCurrentWorkspaceName(name) {
  currentWorkspaceName = String(name || "").trim();
  if (currentWorkspaceName) {
    sessionStorage.setItem("currentWorkspaceName", currentWorkspaceName);
  } else {
    sessionStorage.removeItem("currentWorkspaceName");
  }
  updateWorkspaceTitle();
}

function clearUploadInputs() {
  if (pdfInput) pdfInput.value = "";
  if (chatAttachmentInput) chatAttachmentInput.value = "";
}

function clearChatImageInput() {
  if (chatImageInput) chatImageInput.value = "";
}

function resetPendingChatImages() {
  pendingChatImages = [];
  clearChatImageInput();
  renderPendingChatImages();
}

function renderPendingChatImages() {
  if (!chatImagePreviewRow) return;
  chatImagePreviewRow.innerHTML = "";
  if (!pendingChatImages.length) {
    chatImagePreviewRow.classList.add("hidden");
    return;
  }
  chatImagePreviewRow.classList.remove("hidden");

  pendingChatImages.forEach((file, index) => {
    const chip = document.createElement("div");
    chip.className = "composer-image-chip";

    const img = document.createElement("img");
    img.alt = file.name;
    img.src = URL.createObjectURL(file);
    img.addEventListener("load", () => URL.revokeObjectURL(img.src), { once: true });
    chip.appendChild(img);

    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.className = "composer-image-chip-remove";
    removeBtn.setAttribute("aria-label", `Remove ${file.name}`);
    removeBtn.title = "Remove";
    removeBtn.textContent = "×";
    removeBtn.addEventListener("click", () => {
      pendingChatImages.splice(index, 1);
      renderPendingChatImages();
    });
    chip.appendChild(removeBtn);

    chatImagePreviewRow.appendChild(chip);
  });
}

function addPendingChatImages(files) {
  if (!files || !files.length) return;
  const errors = [];
  for (const file of files) {
    if (pendingChatImages.length >= MAX_CHAT_IMAGES) {
      errors.push(`Up to ${MAX_CHAT_IMAGES} images per message.`);
      break;
    }
    const type = (file.type || "").toLowerCase();
    if (!ALLOWED_CHAT_IMAGE_TYPES.has(type)) {
      errors.push(`"${file.name}" is not a supported image (png/jpg/webp/gif).`);
      continue;
    }
    if (file.size > MAX_CHAT_IMAGE_BYTES) {
      errors.push(`"${file.name}" is too large (>${MAX_CHAT_IMAGE_BYTES / (1024 * 1024)}MB).`);
      continue;
    }
    pendingChatImages.push(file);
  }
  renderPendingChatImages();
  if (errors.length) alert(errors.join("\n"));
}

function showAuth() {
  authPanel.classList.remove("hidden");
  workspacePanel.classList.add("hidden");
  chatPanel.classList.add("hidden");
}

function showWorkspacePanel() {
  authPanel.classList.add("hidden");
  workspacePanel.classList.remove("hidden");
  chatPanel.classList.add("hidden");
  workspaceUserLabel.textContent = currentUsername || "unknown";
}

function showChat() {
  authPanel.classList.add("hidden");
  workspacePanel.classList.add("hidden");
  chatPanel.classList.remove("hidden");
}

function clearChatView() {
  messagesDiv.innerHTML = "";
  docList.innerHTML = "";
  currentDocuments = [];
  currentMessages = [];
  documentVersionsCache = {};
  loadingDocumentHistoryIds = new Set();
  expandedDocumentHistoryIds = new Set();
  currentHistoryDocId = null;
  if (docHistoryModal) docHistoryModal.classList.add("hidden");
  collapsedDocGroups = new Set();
  resetPendingUploadState();
  resetPendingChatImages();
  closeImageLightbox();
  if (uploadConfirmModal) uploadConfirmModal.classList.add("hidden");
  if (uploadStatus) {
    uploadStatus.textContent = "";
    uploadStatus.dataset.state = "";
  }
  removeAiLoading();
  currentMembers = [];
  currentOnlineUserIds = new Set();
  currentTasks = [];
  pendingTaskDrafts = [];
  if (memberList) {
    memberList.innerHTML = '<li class="member-list-empty">Loading members...</li>';
  }
  if (memberCount) memberCount.textContent = "0 members";
  if (tasksUpcomingList) tasksUpcomingList.innerHTML = "";
  if (tasksOpenList) tasksOpenList.innerHTML = "";
  if (tasksCompletedList) tasksCompletedList.innerHTML = "";
  if (tasksStatus) {
    tasksStatus.textContent = "";
    tasksStatus.dataset.state = "";
  }
  if (tasksEmptyState) tasksEmptyState.classList.add("hidden");
  if (taskDraftModal) taskDraftModal.classList.add("hidden");
  if (manualTaskModal) manualTaskModal.classList.add("hidden");
  lastQuickPromptSignature = "";
  quickPromptRotation = 0;
  lastSuggestionEvent = null;
  recentSuggestionEvents = [];
  if (suggestionRerenderTimer) {
    window.clearTimeout(suggestionRerenderTimer);
    suggestionRerenderTimer = null;
  }
  if (quickPromptList) quickPromptList.innerHTML = "";
}

function emitSuggestionEvent(type, entity = null) {
  if (!type) return;
  const event = { type, entity: entity || null, ts: Date.now() };
  lastSuggestionEvent = event;
  recentSuggestionEvents.unshift(event);
  if (recentSuggestionEvents.length > SUGGESTION_EVENT_HISTORY_LIMIT) {
    recentSuggestionEvents.length = SUGGESTION_EVENT_HISTORY_LIMIT;
  }
  if (suggestionRerenderTimer) return;
  suggestionRerenderTimer = window.setTimeout(() => {
    suggestionRerenderTimer = null;
    renderQuickPrompts();
  }, 120);
}

function getFreshLastSuggestionEvent() {
  if (!lastSuggestionEvent) return null;
  if (Date.now() - lastSuggestionEvent.ts > SUGGESTION_EVENT_TTL_MS) return null;
  return lastSuggestionEvent;
}

function closeWS() {
  if (ws) {
    const socket = ws;
    ws = null;
    socket.close();
  }
}

async function callAPI(path, method = "GET", body) {
  const headers = {};
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (token) {
    headers.Authorization = "Bearer " + token;
  }

  const res = await fetch(API + path, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  if (!res.ok) {
    let detail = "HTTP " + res.status;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch (err) {}
    throw new Error(detail);
  }

  const text = await res.text();
  try {
    return text ? JSON.parse(text) : { ok: true };
  } catch (err) {
    return { ok: true };
  }
}

function requireWorkspaceId() {
  if (!currentWorkspaceId) {
    throw new Error("No workspace selected.");
  }
  return currentWorkspaceId;
}

async function callWorkspaceAPI(path, method = "GET", body) {
  const workspaceId = requireWorkspaceId();
  return callAPI(`/workspaces/${workspaceId}${path}`, method, body);
}

function getAuthHeaders() {
  const headers = {};
  if (token) {
    headers.Authorization = "Bearer " + token;
  }
  return headers;
}

function parseDownloadFilename(contentDisposition, fallbackName) {
  if (!contentDisposition) return fallbackName;
  const utf8Match = contentDisposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match) {
    try {
      return decodeURIComponent(utf8Match[1]);
    } catch (err) {}
  }
  const basicMatch = contentDisposition.match(/filename=\"?([^\";]+)\"?/i);
  return basicMatch ? basicMatch[1] : fallbackName;
}

async function downloadWorkspaceFile(path, fallbackName) {
  const res = await fetch(API + path, {
    method: "GET",
    headers: getAuthHeaders(),
  });

  if (!res.ok) {
    let detail = "Download failed";
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch (err) {}
    throw new Error(detail);
  }

  const blob = await res.blob();
  const downloadName = parseDownloadFilename(
    res.headers.get("content-disposition"),
    fallbackName
  );
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = downloadName || "document.pdf";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

async function sendChatMessage(text, imageFiles) {
  const workspaceId = requireWorkspaceId();
  const formData = new FormData();
  formData.append("content", text || "");
  for (const file of imageFiles || []) {
    formData.append("images", file, file.name);
  }
  const res = await fetch(API + `/workspaces/${workspaceId}/messages`, {
    method: "POST",
    headers: getAuthHeaders(),
    body: formData,
  });
  if (!res.ok) {
    let detail = "Send failed";
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch (err) {}
    throw new Error(detail);
  }
  const ct = res.headers.get("content-type") || "";
  if (ct.includes("application/json")) return res.json();
  return { ok: true };
}

function openImageLightbox(url, alt) {
  if (!imageLightbox || !imageLightboxImg || !url) return;
  imageLightboxImg.src = url;
  imageLightboxImg.alt = alt || "";
  imageLightbox.classList.remove("hidden");
}

function closeImageLightbox() {
  if (!imageLightbox || !imageLightboxImg) return;
  imageLightbox.classList.add("hidden");
  imageLightboxImg.removeAttribute("src");
}

function renderMessageAttachments(message) {
  const items = Array.isArray(message?.attachments) ? message.attachments : [];
  if (!items.length) return null;

  const wrap = document.createElement("div");
  wrap.className = "message-attachments";
  let added = 0;
  for (const att of items) {
    if (!att || att.kind !== "image" || !att.url) continue;
    const tile = document.createElement("button");
    tile.className = "message-attachment-image";
    tile.type = "button";
    tile.title = att.original_filename || "image";

    const img = document.createElement("img");
    img.src = att.url;
    img.alt = att.original_filename || "image attachment";
    img.loading = "lazy";
    tile.appendChild(img);

    tile.addEventListener("click", (e) => {
      e.stopPropagation();
      openImageLightbox(att.url, att.original_filename);
    });
    wrap.appendChild(tile);
    added += 1;
  }
  if (!added) return null;
  wrap.dataset.count = String(added);
  return wrap;
}

async function uploadPDFWithOptions(file, options = {}) {
  const workspaceId = requireWorkspaceId();
  const formData = new FormData();
  formData.append("file", file);
  if (options.category) formData.append("category", options.category);
  if (options.confirm_action) formData.append("confirm_action", options.confirm_action);
  if (options.merge_into_doc_id != null) {
    formData.append("merge_into_doc_id", String(options.merge_into_doc_id));
  }
  if (options.confirm_token) {
    formData.append("confirm_token", options.confirm_token);
  }

  const res = await fetch(API + `/workspaces/${workspaceId}/upload`, {
    method: "POST",
    headers: getAuthHeaders(),
    body: formData,
  });

  if (!res.ok) {
    let detail = "Upload failed";
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch (err) {}
    throw new Error(detail);
  }

  return res.json();
}

async function clearChat() {
  return callWorkspaceAPI("/chat/clear", "POST");
}

async function deleteMessage(messageId) {
  return callWorkspaceAPI(`/messages/${messageId}`, "DELETE");
}

async function loadTasksFromAPI() {
  return callWorkspaceAPI("/tasks");
}

async function generateTaskDrafts() {
  return callWorkspaceAPI("/tasks/generate", "POST");
}

async function createTasksBulk(tasks) {
  return callWorkspaceAPI("/tasks/bulk", "POST", { tasks });
}

async function updateTask(taskId, payload) {
  return callWorkspaceAPI(`/tasks/${taskId}`, "PATCH", payload);
}

async function deleteTask(taskId) {
  return callWorkspaceAPI(`/tasks/${taskId}`, "DELETE");
}

async function loadWorkspaceList() {
  if (!token) return;
  const data = await callAPI("/workspaces");
  renderWorkspaceList(Array.isArray(data) ? data : []);
}

function renderWorkspaceList(workspaces) {
  availableWorkspaces = Array.isArray(workspaces) ? workspaces.slice() : [];
  workspaceList.innerHTML = "";

  if (!workspaces.length) {
    const empty = document.createElement("div");
    empty.className = "workspace-empty";
    empty.textContent = "No workspaces yet.";
    workspaceList.appendChild(empty);
    return;
  }

  for (const workspace of workspaces) {
    const item = document.createElement("div");
    item.className = "workspace-item";

    const info = document.createElement("div");
    info.className = "workspace-item-info";

    const name = document.createElement("div");
    name.className = "workspace-item-name";
    name.textContent = workspace.name;

    const meta = document.createElement("div");
    meta.className = "workspace-item-meta";
    meta.textContent = "ID: " + workspace.id;

    info.appendChild(name);
    info.appendChild(meta);

    const enterBtn = document.createElement("button");
    enterBtn.type = "button";
    enterBtn.className = "secondary-btn workspace-enter-btn";
    enterBtn.textContent = "Enter";
    enterBtn.addEventListener("click", async () => {
      try {
        await enterWorkspace(workspace.id, workspace.name);
      } catch (err) {
        workspaceMsg.textContent = err.message;
      }
    });

    item.appendChild(info);
    item.appendChild(enterBtn);
    workspaceList.appendChild(item);
  }
}

async function loadDocuments() {
  if (!token || !currentWorkspaceId || !docList) return;

  try {
    const data = await callWorkspaceAPI("/documents");
    currentDocuments = data.documents || [];
    const currentIds = new Set(currentDocuments.map((doc) => doc.id));
    expandedDocumentHistoryIds = new Set(
      Array.from(expandedDocumentHistoryIds).filter((id) => currentIds.has(id))
    );
    if (currentHistoryDocId && !currentIds.has(currentHistoryDocId)) {
      closeDocumentHistoryModal();
    } else if (currentHistoryDocId) {
      renderDocumentHistoryModalBody();
    }
    renderDocList(currentDocuments);
  } catch (err) {
    currentDocuments = [];
  }
}

function formatDocTimestamp(value) {
  if (!value) return "";
  return new Date(value).toLocaleString();
}

function formatVersionCount(count) {
  return `${count} version${count === 1 ? "" : "s"}`;
}

async function loadDocumentHistoryForDoc(docId) {
  const data = await callWorkspaceAPI(`/documents/${docId}/versions`);
  documentVersionsCache[docId] = data.versions || [];
}

async function refreshDocumentHistory(docId) {
  delete documentVersionsCache[docId];
  if (currentHistoryDocId !== docId) return;

  loadingDocumentHistoryIds.add(docId);
  renderDocumentHistoryModalBody();
  try {
    await loadDocumentHistoryForDoc(docId);
  } catch (err) {
    alert(err.message);
    documentVersionsCache[docId] = [];
  } finally {
    loadingDocumentHistoryIds.delete(docId);
    renderDocumentHistoryModalBody();
  }
}

async function openDocumentHistoryModal(docId) {
  if (!docHistoryModal) return;

  currentHistoryDocId = docId;
  expandedDocumentHistoryIds = new Set([docId]);

  const doc = (currentDocuments || []).find((d) => d.id === docId);
  if (docHistoryModalTitle) {
    docHistoryModalTitle.textContent = doc
      ? `Version History — ${doc.filename}`
      : "Version History";
  }
  if (docHistoryModalSubtitle) {
    if (doc) {
      const versionCount = formatVersionCount(doc.version_count || 1);
      const latestStr = doc.latest_uploader
        ? `latest by ${doc.latest_uploader}`
        : "latest uploader unknown";
      const dateStr = formatDocTimestamp(doc.latest_created_at || doc.created_at);
      docHistoryModalSubtitle.textContent = [versionCount, latestStr, dateStr]
        .filter(Boolean)
        .join(" / ");
    } else {
      docHistoryModalSubtitle.textContent = "";
    }
  }

  docHistoryModal.classList.remove("hidden");

  if (!documentVersionsCache[docId]) {
    loadingDocumentHistoryIds.add(docId);
    renderDocumentHistoryModalBody();
    try {
      await loadDocumentHistoryForDoc(docId);
    } catch (err) {
      alert(err.message);
      documentVersionsCache[docId] = [];
    } finally {
      loadingDocumentHistoryIds.delete(docId);
    }
  }

  renderDocumentHistoryModalBody();
}

function closeDocumentHistoryModal() {
  if (docHistoryModal) docHistoryModal.classList.add("hidden");
  currentHistoryDocId = null;
  expandedDocumentHistoryIds = new Set();
}

function renderDocumentHistoryModalBody() {
  if (!docHistoryModalBody) return;
  docHistoryModalBody.innerHTML = "";

  const docId = currentHistoryDocId;
  if (!docId) return;

  const doc = (currentDocuments || []).find((d) => d.id === docId);
  if (!doc) {
    const empty = document.createElement("div");
    empty.className = "doc-history-modal-empty";
    empty.textContent = "This document is no longer available.";
    docHistoryModalBody.appendChild(empty);
    return;
  }

  if (loadingDocumentHistoryIds.has(docId)) {
    const loading = document.createElement("div");
    loading.className = "doc-history-modal-empty";
    loading.textContent = "Loading history...";
    docHistoryModalBody.appendChild(loading);
    return;
  }

  const versions = documentVersionsCache[docId] || [];
  if (versions.length === 0) {
    const empty = document.createElement("div");
    empty.className = "doc-history-modal-empty";
    empty.textContent = "No history available.";
    docHistoryModalBody.appendChild(empty);
    return;
  }

  const history = document.createElement("div");
  history.className = "doc-history";

  const isOnlyRemainingVersion = versions.length === 1;
  for (const version of versions) {
    const row = document.createElement("div");
    row.className = "doc-history-item";
    row.title = "Download this version";
    row.addEventListener("click", async () => {
      try {
        await downloadDocumentVersion(doc.id, version);
      } catch (err) {
        alert(err.message);
      }
    });

    const header = document.createElement("div");
    header.className = "doc-history-header";

    const title = document.createElement("div");
    title.className = "doc-history-title";
    title.textContent = `v${version.version_number} - ${version.original_filename}`;
    if (version.is_latest) {
      const latestBadge = document.createElement("span");
      latestBadge.className = "doc-history-latest";
      latestBadge.textContent = "Current latest";
      title.appendChild(latestBadge);
    }

    const deleteBtn = document.createElement("button");
    deleteBtn.type = "button";
    deleteBtn.className = "doc-history-delete";
    deleteBtn.textContent = "Delete";
    if (isOnlyRemainingVersion) {
      deleteBtn.disabled = true;
      deleteBtn.title =
        "This is the only remaining version. Use × to delete the whole document.";
    } else {
      deleteBtn.title = "Delete this version";
      deleteBtn.addEventListener("click", (event) => {
        event.stopPropagation();
        deleteDocumentVersion(doc, version);
      });
    }

    const details = document.createElement("div");
    details.className = "doc-history-meta";
    const uploader = version.uploader || "unknown";
    details.textContent = `Uploader: ${uploader} | ${formatDocTimestamp(version.created_at)} | Hash: ${version.file_hash}`;

    if (isOnlyRemainingVersion) {
      const hint = document.createElement("div");
      hint.className = "doc-history-hint";
      hint.textContent =
        "This is the only remaining version. Use × to delete the whole document.";
      details.appendChild(document.createElement("br"));
      details.appendChild(hint);
    }

    header.appendChild(title);
    header.appendChild(deleteBtn);
    row.appendChild(header);
    row.appendChild(details);
    history.appendChild(row);
  }

  docHistoryModalBody.appendChild(history);
}

async function downloadLatestDocument(doc) {
  await downloadWorkspaceFile(
    `/workspaces/${requireWorkspaceId()}/documents/${doc.id}/download`,
    doc.latest_original_filename || doc.filename
  );
}

async function downloadDocumentVersion(docId, version) {
  await downloadWorkspaceFile(
    `/workspaces/${requireWorkspaceId()}/documents/${docId}/versions/${version.id}/download`,
    version.original_filename
  );
}

async function deleteDocumentVersion(doc, version) {
  if ((doc.version_count || 0) <= 1) {
    alert(
      "This is the only remaining version. Use the × button to delete the whole document."
    );
    return;
  }

  const confirmed = window.confirm(
    `Delete v${version.version_number} of "${doc.filename}"? Later versions will be renumbered to keep the history continuous.`
  );
  if (!confirmed) return;

  try {
    const result = await callWorkspaceAPI(
      `/documents/${doc.id}/versions/${version.id}`,
      "DELETE"
    );
    setUploadStatus(
      result.renumbered
        ? `Deleted v${result.deleted_version_number} and renumbered the remaining history.`
        : `Deleted v${result.deleted_version_number} from history.`,
      "success"
    );
    await loadDocuments();
    await refreshDocumentHistory(doc.id);
  } catch (err) {
    alert(err.message);
  }
}

function renderDocEntry(doc) {
  const entry = document.createElement("div");
  entry.className = "doc-entry";

  const item = document.createElement("div");
  item.className = "doc-item-card";

  const info = document.createElement("button");
  info.type = "button";
  info.className = "doc-item-main doc-download-target";
  info.title = "Download latest version";
  info.addEventListener("click", async () => {
    try {
      await downloadLatestDocument(doc);
    } catch (err) {
      alert(err.message);
    }
  });

  const titleRow = document.createElement("div");
  titleRow.className = "doc-title-row";

  const name = document.createElement("div");
  name.className = "doc-item-name";
  name.textContent = doc.filename;

  const versionBadge = document.createElement("span");
  versionBadge.className = "version-badge";
  versionBadge.textContent = `v${doc.latest_version_number || 1}`;
  titleRow.appendChild(name);
  titleRow.appendChild(versionBadge);

  const meta = document.createElement("div");
  meta.className = "doc-item-meta";
  const uploaderStr = doc.latest_uploader
    ? `latest by ${doc.latest_uploader}`
    : "latest uploader unknown";
  const dateStr = formatDocTimestamp(doc.latest_created_at || doc.created_at);
  const versionCount = formatVersionCount(doc.version_count || 1);
  meta.textContent = [uploaderStr, dateStr, versionCount].filter(Boolean).join(" / ");

  info.appendChild(titleRow);
  info.appendChild(meta);

  const actions = document.createElement("div");
  actions.className = "doc-item-actions-row";

  const historyBtn = document.createElement("button");
  historyBtn.className = "doc-item-history";
  historyBtn.type = "button";
  historyBtn.textContent = "History";
  historyBtn.addEventListener("click", (event) => {
    event.stopPropagation();
    openDocumentHistoryModal(doc.id);
  });

  const delBtn = document.createElement("button");
  delBtn.className = "doc-item-delete";
  delBtn.type = "button";
  delBtn.title = "Remove document";
  delBtn.textContent = "x";
  delBtn.addEventListener("click", (event) => {
    event.stopPropagation();
    deleteDoc(doc.id, doc.filename);
  });

  actions.appendChild(historyBtn);
  actions.appendChild(delBtn);
  item.appendChild(info);
  item.appendChild(actions);
  entry.appendChild(item);

  return entry;
}

function renderDocGroup(groupKey, label, docs) {
  const section = document.createElement("section");
  section.className = "doc-group";
  if (collapsedDocGroups.has(groupKey)) section.classList.add("collapsed");

  const header = document.createElement("div");
  header.className = "doc-group-header";
  header.addEventListener("click", () => {
    if (collapsedDocGroups.has(groupKey)) {
      collapsedDocGroups.delete(groupKey);
    } else {
      collapsedDocGroups.add(groupKey);
    }
    renderDocList(currentDocuments);
  });

  const headerLeft = document.createElement("div");
  headerLeft.className = "doc-group-header-left";
  const chevron = document.createElement("span");
  chevron.className = "doc-group-chevron";
  chevron.textContent = ">";
  const title = document.createElement("span");
  title.textContent = label;
  headerLeft.appendChild(chevron);
  headerLeft.appendChild(title);

  const count = document.createElement("span");
  count.className = "doc-group-count";
  count.textContent = String(docs.length);

  header.appendChild(headerLeft);
  header.appendChild(count);

  const body = document.createElement("div");
  body.className = "doc-group-body";

  if (docs.length === 0) {
    const empty = document.createElement("div");
    empty.className = "doc-group-empty";
    empty.textContent = "No documents in this group.";
    body.appendChild(empty);
  } else {
    for (const doc of docs) body.appendChild(renderDocEntry(doc));
  }

  section.appendChild(header);
  section.appendChild(body);
  return section;
}

function renderDocList(docs) {
  if (!docList) return;
  docList.innerHTML = "";

  if (!docs || docs.length === 0) {
    const empty = document.createElement("div");
    empty.className = "doc-list-empty";
    empty.textContent = "No documents uploaded yet.";
    docList.appendChild(empty);
    return;
  }

  const applicantDocs = docs.filter((d) =>
    APPLICANT_GROUP_CATEGORIES.has(d.category || "uncategorized")
  );
  const referenceDocs = docs.filter((d) =>
    REFERENCE_GROUP_CATEGORIES.has(d.category || "uncategorized")
  );

  const showApplicant =
    currentDocFilter === "all" || currentDocFilter === "application_doc";
  const showReference =
    currentDocFilter === "all" || currentDocFilter === "reference_doc";

  if (showApplicant) {
    docList.appendChild(
      renderDocGroup("application_doc", "Applicant Documents", applicantDocs)
    );
  }
  if (showReference) {
    docList.appendChild(
      renderDocGroup(
        "reference_doc",
        "Requirement / Reference Documents",
        referenceDocs
      )
    );
  }
}

async function deleteDoc(docId, filename) {
  const confirmed = window.confirm(`Remove "${filename}" from the workspace?`);
  if (!confirmed) return;

  try {
    await callWorkspaceAPI(`/documents/${docId}`, "DELETE");
    await loadDocuments();
  } catch (err) {
    alert(err.message);
  }
}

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
  meta.textContent = "AI Assistant - thinking...";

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

function makeDeleteBtn(msgId) {
  const btn = document.createElement("button");
  btn.className = "msg-delete-btn";
  btn.type = "button";
  btn.title = "Hide message";
  btn.textContent = "x";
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

function upsertCurrentMessage(message) {
  if (!message || message.id == null) return;
  const existingIndex = currentMessages.findIndex((row) => row.id === message.id);
  if (existingIndex >= 0) {
    currentMessages[existingIndex] = message;
  } else {
    currentMessages.push(message);
  }
}

function appendLinkedMessageText(container, text) {
  const normalized = String(text || "").replace(/\r\n?/g, "\n");
  const urlPattern = /https?:\/\/[^\s<>"')]+/g;
  let lastIndex = 0;
  let match;

  while ((match = urlPattern.exec(normalized))) {
    appendMessageTextFragment(container, normalized.slice(lastIndex, match.index));

    const link = document.createElement("a");
    link.href = match[0];
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = match[0];
    container.appendChild(link);

    lastIndex = match.index + match[0].length;
  }

  appendMessageTextFragment(container, normalized.slice(lastIndex));
}

function appendMessageTextFragment(container, text) {
  const pieces = String(text || "").split("\n");
  pieces.forEach((piece, index) => {
    if (index > 0) {
      container.appendChild(document.createElement("br"));
    }
    if (piece) {
      container.appendChild(document.createTextNode(piece));
    }
  });
}

function addMessage(m) {
  upsertCurrentMessage(m);
  if (m?.id != null) {
    const existing = document.querySelector(`[data-message-id="${m.id}"]`);
    if (existing) return;
  }

  if (m.is_bot) {
    removeAiLoading();
  }

  if (!m.is_bot && m.content?.startsWith("[System]")) {
    const el = document.createElement("div");
    el.className = "message system";
    if (m?.id != null) el.dataset.messageId = String(m.id);

    const body = document.createElement("div");
    body.className = "message-body";
    appendLinkedMessageText(body, m.content.slice("[System]".length).trim());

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
  const roleLabel = m.is_bot ? "AI Assistant" : m.username || "unknown";
  meta.textContent = `${roleLabel} - ${new Date(m.created_at).toLocaleString()}`;

  el.appendChild(meta);

  const hasText = !!(m.content && String(m.content).trim());
  if (hasText) {
    const body = document.createElement("div");
    body.className = "message-body";
    appendLinkedMessageText(body, m.content);
    el.appendChild(body);
  }

  const attachmentsEl = renderMessageAttachments(m);
  if (attachmentsEl) el.appendChild(attachmentsEl);

  if (m?.id != null) {
    el.appendChild(makeDeleteBtn(m.id));
  }

  messagesDiv.appendChild(el);
  messagesDiv.scrollTop = messagesDiv.scrollHeight;
}

async function loadMessages() {
  const data = await callWorkspaceAPI("/messages");
  currentMessages = [];
  messagesDiv.innerHTML = "";
  removeAiLoading();
  for (const m of data.messages || []) addMessage(m);
}

async function enterWorkspace(workspaceId, workspaceName = "") {
  currentWorkspaceId = String(workspaceId);
  sessionStorage.setItem("currentWorkspaceId", currentWorkspaceId);
  setCurrentWorkspaceName(
    workspaceName || getWorkspaceNameById(workspaceId) || currentWorkspaceName || `Workspace #${workspaceId}`
  );
  clearChatView();
  await loadMessages();
  await loadDocuments();
  await loadMembers();
  await loadTasks();
  renderQuickPrompts();
  connectWS();
  showChat();
  workspaceMsg.textContent = "";
}

async function leaveWorkspace(showList = true) {
  currentWorkspaceId = "";
  sessionStorage.removeItem("currentWorkspaceId");
  setCurrentWorkspaceName("");
  closeWS();
  clearChatView();
  if (showList) {
    await loadWorkspaceList();
    showWorkspacePanel();
  }
}

async function handleAuthSuccess(username, authResult) {
  token = authResult.token;
  currentUsername = username;
  currentWorkspaceId = "";
  currentWorkspaceName = "";

  sessionStorage.setItem("token", token);
  sessionStorage.setItem("currentUsername", currentUsername);
  sessionStorage.removeItem("currentWorkspaceId");
  sessionStorage.removeItem("currentWorkspaceName");

  await loadWorkspaceList();
  showWorkspacePanel();
  authMsg.textContent = "";
  workspaceMsg.textContent = "";
}

function logout() {
  token = "";
  currentUsername = "";
  currentWorkspaceId = "";
  currentWorkspaceName = "";
  availableWorkspaces = [];

  sessionStorage.removeItem("token");
  sessionStorage.removeItem("currentUsername");
  sessionStorage.removeItem("currentWorkspaceId");
  sessionStorage.removeItem("currentWorkspaceName");

  closeWS();
  clearChatView();
  usernameInput.value = "";
  passwordInput.value = "";
  workspaceMsg.textContent = "";
  authMsg.textContent = "";
  showAuth();
}

signupBtn.onclick = async () => {
  try {
    const username = usernameInput.value.trim();
    const out = await callAPI("/signup", "POST", {
      username,
      password: passwordInput.value,
    });
    await handleAuthSuccess(username, out);
  } catch (err) {
    authMsg.textContent = err.message;
  }
};

loginBtn.onclick = async () => {
  try {
    const username = usernameInput.value.trim();
    const out = await callAPI("/login", "POST", {
      username,
      password: passwordInput.value,
    });
    await handleAuthSuccess(username, out);
  } catch (err) {
    authMsg.textContent = err.message;
  }
};

logoutBtn.onclick = logout;
workspaceLogoutBtn.onclick = logout;

backToWorkspacesBtn?.addEventListener("click", async () => {
  try {
    await leaveWorkspace(true);
  } catch (err) {
    workspaceMsg.textContent = err.message;
  }
});

createWorkspaceBtn?.addEventListener("click", async () => {
  const name = workspaceNameInput.value.trim();
  if (!name) {
    workspaceMsg.textContent = "Please enter a workspace name.";
    return;
  }

  try {
    const created = await callAPI("/workspaces", "POST", { name });
    workspaceNameInput.value = "";
    workspaceMsg.textContent = `Created workspace ${created.name} (#${created.id}).`;
    await loadWorkspaceList();
  } catch (err) {
    workspaceMsg.textContent = err.message;
  }
});

joinWorkspaceBtn?.addEventListener("click", async () => {
  const workspaceId = joinWorkspaceIdInput.value.trim();
  if (!workspaceId) {
    workspaceMsg.textContent = "Please enter a workspace ID.";
    return;
  }

  try {
    const joined = await callAPI(`/workspaces/${workspaceId}/join`, "POST");
    joinWorkspaceIdInput.value = "";
    workspaceMsg.textContent = `Joined workspace ${joined.name} (#${joined.id}).`;
    await loadWorkspaceList();
  } catch (err) {
    workspaceMsg.textContent = err.message;
  }
});

sendBtn.onclick = async () => {
  const text = chatInput.value.trim();
  const images = pendingChatImages.slice();
  if (!text && !images.length) return;

  chatInput.value = "";
  resetPendingChatImages();

  try {
    await sendChatMessage(text, images);
    if (text.toLowerCase().startsWith("@ai")) {
      showAiLoading();
    }
  } catch (err) {
    removeAiLoading();
    alert(err.message);
  }
};

chatInput?.addEventListener("keydown", async (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    sendBtn.click();
  }
});

function closeUploadConfirmModal() {
  if (uploadConfirmModal) uploadConfirmModal.classList.add("hidden");
  if (uploadConfirmBody) uploadConfirmBody.textContent = "";
  if (uploadConfirmCandidates) uploadConfirmCandidates.innerHTML = "";
  if (uploadConfirmActions) uploadConfirmActions.innerHTML = "";
}

function resetPendingUploadState() {
  pendingUploadFile = null;
  pendingUploadConfirmToken = "";
  pendingUploadCategory = "";
  clearUploadInputs();
}

function setUploadStatus(text, state) {
  if (!uploadStatus) return;
  uploadStatus.textContent = text;
  uploadStatus.dataset.state = state || "";
}

async function submitPendingUpload(options = {}) {
  if (!pendingUploadFile) {
    throw new Error("No pending file to upload.");
  }
  if (!pendingUploadCategory) {
    throw new Error("Please choose a document category first.");
  }

  const result = await uploadPDFWithOptions(pendingUploadFile, {
    category: pendingUploadCategory,
    ...options,
  });
  await handleUploadResult(result);
}

async function retryUploadWithConfirmAction(confirmAction, mergeIntoDocId) {
  if (!pendingUploadFile) {
    setUploadStatus("No pending file to re-submit.", "error");
    return;
  }
  closeUploadConfirmModal();
  setUploadStatus("Processing document...", "");
  try {
    const options = { confirm_action: confirmAction };
    if (mergeIntoDocId != null) options.merge_into_doc_id = mergeIntoDocId;
    if (pendingUploadConfirmToken) options.confirm_token = pendingUploadConfirmToken;
    await submitPendingUpload(options);
  } catch (err) {
    setUploadStatus(err.message, "error");
  }
}

function showCategoryModal(file) {
  if (!uploadConfirmModal) return;
  closeUploadConfirmModal();

  let selectedCategory = pendingUploadCategory || "";

  uploadConfirmTitle.textContent = "Choose Document Category";
  uploadConfirmBody.textContent =
    `Select a category before uploading "${file.name}". This is required so the file appears in the correct document group.`;

  const options = [
    {
      value: "application_doc",
      label: "Applicant Document",
      description: "Resume, CV, SOP, essays, and other applicant-facing materials.",
    },
    {
      value: "reference_doc",
      label: "Requirement / Reference Document",
      description: "Program requirements, checklists, instructions, and reference PDFs.",
    },
  ];

  const continueBtn = document.createElement("button");
  continueBtn.className = "modal-btn primary";
  continueBtn.textContent = "Continue Upload";
  continueBtn.disabled = !selectedCategory;

  const renderOptions = () => {
    uploadConfirmCandidates.innerHTML = "";
    for (const option of options) {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "modal-choice-card";
      if (selectedCategory === option.value) card.classList.add("selected");
      card.addEventListener("click", () => {
        selectedCategory = option.value;
        continueBtn.disabled = false;
        renderOptions();
      });

      const label = document.createElement("div");
      label.className = "modal-choice-title";
      label.textContent = option.label;

      const description = document.createElement("div");
      description.className = "modal-choice-desc";
      description.textContent = option.description;

      card.appendChild(label);
      card.appendChild(description);
      uploadConfirmCandidates.appendChild(card);
    }
  };

  continueBtn.addEventListener("click", async () => {
    if (!selectedCategory) return;
    pendingUploadCategory = selectedCategory;
    closeUploadConfirmModal();
    setUploadStatus("Processing document...", "");
    try {
      await submitPendingUpload();
    } catch (err) {
      setUploadStatus(err.message, "error");
    }
  });

  const cancelBtn = document.createElement("button");
  cancelBtn.className = "modal-btn secondary";
  cancelBtn.textContent = "Cancel";
  cancelBtn.addEventListener("click", () => {
    closeUploadConfirmModal();
    resetPendingUploadState();
    setUploadStatus("Upload cancelled.", "");
  });

  renderOptions();
  uploadConfirmActions.appendChild(cancelBtn);
  uploadConfirmActions.appendChild(continueBtn);
  uploadConfirmModal.classList.remove("hidden");
}

function showUploadConfirmModal(result) {
  if (!uploadConfirmModal) return;
  uploadConfirmCandidates.innerHTML = "";
  uploadConfirmActions.innerHTML = "";
  pendingUploadConfirmToken = result.confirm_token || "";

  const allowed = new Set(result.allowed_actions || []);

  if (result.reason === "historical_hash_match") {
    uploadConfirmTitle.textContent = "Matches a previous version";
    uploadConfirmBody.textContent =
      `The file "${result.filename}" matches historical version v${result.matched_version_number} of ` +
      `"${result.target_filename}". The current latest is v${result.latest_version_number}. ` +
      `Restoring the historical version as latest is recommended.`;

    if (allowed.has("restore_as_latest")) {
      const restoreBtn = document.createElement("button");
      restoreBtn.className = "modal-btn primary";
      restoreBtn.textContent = "Restore as Latest";
      restoreBtn.addEventListener("click", () =>
        retryUploadWithConfirmAction("restore_as_latest")
      );
      uploadConfirmActions.appendChild(restoreBtn);
    }

    if (allowed.has("keep_as_new_version")) {
      const keepBtn = document.createElement("button");
      keepBtn.className = "modal-btn secondary";
      keepBtn.textContent = "Keep as New Version Anyway";
      keepBtn.addEventListener("click", () =>
        retryUploadWithConfirmAction("keep_as_new_version")
      );
      uploadConfirmActions.appendChild(keepBtn);
    }

    const cancelBtn = document.createElement("button");
    cancelBtn.className = "modal-btn danger";
    cancelBtn.textContent = "Cancel";
    cancelBtn.addEventListener("click", () => {
      closeUploadConfirmModal();
      resetPendingUploadState();
      setUploadStatus("Upload cancelled.", "");
    });
    uploadConfirmActions.appendChild(cancelBtn);
  } else if (result.reason === "similar_doc_candidate") {
    uploadConfirmTitle.textContent = "Possibly the same logical document";
    uploadConfirmBody.textContent =
      `"${result.filename}" looks similar to existing document(s) in this workspace. ` +
      `Choose whether to treat it as one of the existing logical documents below or keep it as a separate document.`;

    const candidates = result.candidates || [];
    for (const cand of candidates) {
      const row = document.createElement("div");
      row.className = "modal-candidate";

      const info = document.createElement("div");
      info.className = "modal-candidate-info";
      const nameEl = document.createElement("span");
      nameEl.className = "modal-candidate-name";
      nameEl.textContent = cand.filename;
      const metaEl = document.createElement("span");
      metaEl.className = "modal-candidate-meta";
      const signals = cand.signals || {};
      const metaParts = [
        `confidence ${cand.confidence_label || "Unknown"}`,
        `score ${cand.similarity}`,
        signals.text != null ? `text ${signals.text}` : "",
        signals.name != null ? `name ${signals.name}` : "",
        signals.filename_shape != null ? `shape ${signals.filename_shape}` : "",
        signals.canonical_type != null ? `alias ${signals.canonical_type}` : "",
      ].filter(Boolean);
      metaEl.textContent = metaParts.join(" | ");

      const reasonEl = document.createElement("span");
      reasonEl.className = "modal-candidate-reason";
      reasonEl.textContent =
        cand.confidence_explanation || cand.explanation || "Possible logical document match.";
      info.appendChild(nameEl);
      info.appendChild(metaEl);
      info.appendChild(reasonEl);

      const pick = document.createElement("button");
      pick.className = "modal-candidate-pick";
      pick.textContent = "Merge into This Document";
      pick.addEventListener("click", () =>
        retryUploadWithConfirmAction("merge_into_existing", cand.doc_id)
      );

      row.appendChild(info);
      row.appendChild(pick);
      uploadConfirmCandidates.appendChild(row);
    }

    if (allowed.has("create_new_document")) {
      const newBtn = document.createElement("button");
      newBtn.className = "modal-btn secondary";
      newBtn.textContent = "Create as new document";
      newBtn.addEventListener("click", () =>
        retryUploadWithConfirmAction("create_new_document")
      );
      uploadConfirmActions.appendChild(newBtn);
    }

    const cancelBtn = document.createElement("button");
    cancelBtn.className = "modal-btn danger";
    cancelBtn.textContent = "Cancel";
    cancelBtn.addEventListener("click", () => {
      closeUploadConfirmModal();
      resetPendingUploadState();
      setUploadStatus("Upload cancelled.", "");
    });
    uploadConfirmActions.appendChild(cancelBtn);
  } else {
    uploadConfirmTitle.textContent = "Confirmation required";
    uploadConfirmBody.textContent = result.detail || "The server requested confirmation.";
    const closeBtn = document.createElement("button");
    closeBtn.className = "modal-btn secondary";
    closeBtn.textContent = "Close";
    closeBtn.addEventListener("click", () => {
      closeUploadConfirmModal();
      resetPendingUploadState();
    });
    uploadConfirmActions.appendChild(closeBtn);
  }

  uploadConfirmModal.classList.remove("hidden");
}

async function handleUploadResult(result) {
  if (result.requires_confirmation) {
    showUploadConfirmModal(result);
    return;
  }

  const uploadedFilename = pendingUploadFile?.name || result.filename || "";
  const uploadedCategory = pendingUploadCategory || result.category || "";

  if (result.skipped) {
    resetPendingUploadState();
    setUploadStatus("Upload skipped.", "");
    return;
  }

  let uploadSucceeded = false;
  if (result.duplicate_of_latest) {
    resetPendingUploadState();
    setUploadStatus("No change - identical to current version.", "duplicate");
  } else if (result.restored_as_latest) {
    resetPendingUploadState();
    setUploadStatus(
      `Restored current latest to v${result.restored_to_version_number}.`,
      "success"
    );
    uploadSucceeded = true;
  } else if (result.merged_into != null) {
    resetPendingUploadState();
    setUploadStatus(
      `Added as new version of existing document (v${result.version_number}).`,
      "success"
    );
    uploadSucceeded = true;
  } else if (result.created_new_document) {
    resetPendingUploadState();
    setUploadStatus(`Uploaded as v${result.version_number}.`, "success");
    uploadSucceeded = true;
  } else {
    resetPendingUploadState();
    setUploadStatus(`New active version: v${result.version_number}.`, "success");
    uploadSucceeded = true;
  }

  await loadDocuments();

  if (uploadSucceeded) {
    emitSuggestionEvent("document_uploaded", {
      docId: result.document_id || result.merged_into || null,
      filename: uploadedFilename,
      category: uploadedCategory,
      versionNumber: result.version_number || null,
    });
  }
}

function beginWorkspaceAttachmentFlow(file, source = "sidebar") {
  if (!file) {
    setUploadStatus("Please choose a PDF first.", "error");
    return;
  }
  if (!file.name.toLowerCase().endsWith(".pdf")) {
    setUploadStatus("Only PDF files are supported.", "error");
    clearUploadInputs();
    return;
  }

  pendingUploadFile = file;
  pendingUploadCategory = "";
  pendingUploadConfirmToken = "";
  if (source === "chat") {
    setUploadStatus(
      `Selected "${file.name}" from chat. Choose a category to add it to this workspace.`,
      ""
    );
  }
  showCategoryModal(file);
}

uploadBtn?.addEventListener("click", async () => {
  beginWorkspaceAttachmentFlow(pdfInput?.files?.[0], "sidebar");
});

chatAttachBtn?.addEventListener("click", () => {
  chatAttachmentInput?.click();
});

chatAttachmentInput?.addEventListener("change", () => {
  beginWorkspaceAttachmentFlow(chatAttachmentInput?.files?.[0], "chat");
});

chatImageBtn?.addEventListener("click", () => {
  chatImageInput?.click();
});

chatImageInput?.addEventListener("change", () => {
  const files = chatImageInput?.files;
  if (files && files.length) {
    addPendingChatImages(Array.from(files));
  }
  clearChatImageInput();
});

imageLightboxCloseBtn?.addEventListener("click", () => {
  closeImageLightbox();
});

imageLightbox?.addEventListener("click", (event) => {
  if (event.target === imageLightbox) {
    closeImageLightbox();
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && imageLightbox && !imageLightbox.classList.contains("hidden")) {
    closeImageLightbox();
  }
});

docFilter?.addEventListener("change", () => {
  currentDocFilter = docFilter.value;
  renderDocList(currentDocuments);
});

clearChatBtn?.addEventListener("click", async () => {
  const confirmed = window.confirm("Clear all chat messages?");
  if (!confirmed) return;

  try {
    await clearChat();
    removeAiLoading();
    await loadMessages();
  } catch (err) {
    alert(err.message);
  }
});

generateTasksBtn?.addEventListener("click", async () => {
  try {
    generateTasksBtn.disabled = true;
    generateTasksBtn.textContent = "Generating...";
    setTasksStatus("");
    const result = await generateTaskDrafts();
    const drafts = Array.isArray(result.tasks) ? result.tasks : [];
    if (!drafts.length) {
      setTasksStatus(
        result.message || "No reliable task candidates were found in recent chat.",
        "error"
      );
      return;
    }
    showTaskDraftModal(result);
  } catch (err) {
    setTasksStatus(err.message, "error");
  } finally {
    generateTasksBtn.disabled = false;
    generateTasksBtn.textContent = "Generate";
  }
});

addTaskBtn?.addEventListener("click", () => {
  openManualTaskModal("task");
});

manualTaskTypeTaskBtn?.addEventListener("click", () => {
  setManualTaskMode("task");
});

manualTaskTypeDeadlineBtn?.addEventListener("click", () => {
  setManualTaskMode("deadline");
});

[manualTaskTitleInput, manualTaskDueInput, manualTaskAssigneeInput, manualTaskDescriptionInput].forEach((field) => {
  field?.addEventListener("input", updateManualTaskSaveState);
  field?.addEventListener("change", updateManualTaskSaveState);
});

manualTaskCancelBtn?.addEventListener("click", () => {
  closeManualTaskModal();
});

manualTaskSaveBtn?.addEventListener("click", async () => {
  try {
    setManualTaskError("");
    if (manualTaskFormMode === "edit" && !hasTaskFormChanges()) {
      updateManualTaskSaveState();
      return;
    }
    const payload = getManualTaskPayload();
    const savedMode = manualTaskMode;
    manualTaskSaveBtn.disabled = true;
    manualTaskSaveBtn.textContent = "Saving...";

    if (manualTaskFormMode === "edit" && editingTaskId != null) {
      const previousValues = manualTaskOriginalValues;
      const editedTaskId = editingTaskId;
      const result = await updateTask(editedTaskId, payload);
      closeManualTaskModal();
      await loadTasks();
      setTasksStatus(
        result?.task?.status === "done" ? "Task updated." : savedMode === "deadline" ? "Deadline updated." : "Task updated.",
        "success"
      );
      const dueChanged =
        !!previousValues && (previousValues.due_text || "") !== (payload.due_text || "");
      if (dueChanged || (savedMode === "deadline" && payload.due_text)) {
        emitSuggestionEvent("deadline_changed", {
          taskId: editedTaskId,
          title: payload.title,
          dueText: payload.due_text || null,
          dueAt: result?.task?.due_at || null,
        });
      }
      return;
    }

    const result = await createTasksBulk([payload]);
    if ((result.created || 0) > 0) {
      closeManualTaskModal();
      await loadTasks();
      setTasksStatus(
        savedMode === "deadline" ? "Deadline added." : "Task added.",
        "success"
      );
      const createdTask = Array.isArray(result.tasks) ? result.tasks[0] : null;
      emitSuggestionEvent("task_created", {
        taskId: createdTask?.id || null,
        title: payload.title,
        dueText: payload.due_text || null,
        dueAt: createdTask?.due_at || null,
      });
      return;
    }
    const skipped = Array.isArray(result.skipped) ? result.skipped : [];
    if (skipped[0]?.reason === "duplicate") {
      setManualTaskError("A similar open task already exists in this workspace.");
    } else {
      setManualTaskError("No new task was saved. Please adjust the details and try again.");
    }
  } catch (err) {
    setManualTaskError(err.message || "Could not save this item.");
  } finally {
    updateManualTaskModalCopy();
  }
});

taskDraftCancelBtn?.addEventListener("click", () => {
  closeTaskDraftModal();
});

docHistoryModalCloseBtn?.addEventListener("click", () => {
  closeDocumentHistoryModal();
});

docHistoryModal?.addEventListener("click", (event) => {
  if (event.target === docHistoryModal) {
    closeDocumentHistoryModal();
  }
});

taskDraftConfirmBtn?.addEventListener("click", async () => {
  if (!taskDraftList) return;
  const selected = [];
  taskDraftList.querySelectorAll('input[type="checkbox"]:checked').forEach((input) => {
    const index = Number(input.dataset.index);
    if (Number.isInteger(index) && pendingTaskDrafts[index]) {
      selected.push(pendingTaskDrafts[index]);
    }
  });

  if (!selected.length) {
    setTasksStatus("Select at least one draft task to save.", "error");
    return;
  }

  try {
    taskDraftConfirmBtn.disabled = true;
    taskDraftConfirmBtn.textContent = "Saving...";
    const result = await createTasksBulk(selected);
    closeTaskDraftModal();
    await loadTasks();
    if ((result.created || 0) > 0) {
      setTasksStatus(`Saved ${result.created} task(s) to this workspace.`, "success");
      emitSuggestionEvent("tasks_generated", {
        count: result.created,
      });
    } else {
      setTasksStatus("No new tasks were saved.", "error");
    }
  } catch (err) {
    setTasksStatus(err.message, "error");
  } finally {
    taskDraftConfirmBtn.disabled = false;
    refreshTaskDraftSelectionState();
  }
});

quickPromptRefreshBtn?.addEventListener("click", async () => {
  await triggerQuickPromptManualRefresh();
});

function connectWS() {
  const workspaceId = requireWorkspaceId();

  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
    const oldSocket = ws;
    ws = null;
    oldSocket.close();
  }

  const proto = location.protocol === "https:" ? "wss" : "ws";
  const encodedToken = encodeURIComponent(token);
  const socket = new WebSocket(`${proto}://${location.host}/ws/${workspaceId}?token=${encodedToken}`);
  ws = socket;

  socket.onmessage = (ev) => {
    try {
      const data = JSON.parse(ev.data);
      if (data.type === "message") {
        addMessage(data.message);
        if (data.message?.content?.startsWith("[System]")) {
          loadDocuments();
        }
        if (
          data.message?.is_bot &&
          looksLikeNextStepsPromptMessage(data.message.content)
        ) {
          emitSuggestionEvent("ai_next_steps_arrived", {
            messageId: data.message?.id || null,
          });
        }
      } else if (data.type === "presence") {
        const ids = Array.isArray(data.online_user_ids) ? data.online_user_ids : [];
        currentOnlineUserIds = new Set(ids);
        renderMembers();
      }
    } catch (err) {}
  };

  socket.onclose = () => {
    if (ws === socket) {
      ws = null;
    }
    if (ws === null && token && currentWorkspaceId) {
      setTimeout(() => {
        if (token && currentWorkspaceId && !ws) connectWS();
      }, 2000);
    }
  };
}

async function loadMembers() {
  if (!currentWorkspaceId || !memberList) return;
  try {
    const data = await callWorkspaceAPI("/members");
    const rows = Array.isArray(data) ? data : [];
    currentMembers = rows;
    currentOnlineUserIds = new Set(
      rows.filter((m) => m.online).map((m) => m.user_id)
    );
    renderMembers();
  } catch (err) {
    if (memberList) {
      memberList.innerHTML = '<li class="member-list-empty">Could not load members.</li>';
    }
    if (memberCount) memberCount.textContent = "0 members";
  }
}

function renderMembers() {
  if (!memberList) return;
  memberList.innerHTML = "";

  if (!currentMembers.length) {
    const empty = document.createElement("li");
    empty.className = "member-list-empty";
    empty.textContent = "No members yet.";
    memberList.appendChild(empty);
    if (memberCount) memberCount.textContent = "0 members";
    return;
  }

  const total = currentMembers.length;
  const onlineCount = currentMembers.filter((m) =>
    currentOnlineUserIds.has(m.user_id)
  ).length;
  if (memberCount) {
    memberCount.textContent =
      total === 1
        ? `1 member · ${onlineCount} online`
        : `${total} members · ${onlineCount} online`;
  }

  for (const m of currentMembers) {
    const li = document.createElement("li");
    li.className = "member-row";
    const isOnline = currentOnlineUserIds.has(m.user_id);
    if (isOnline) li.classList.add("online");

    const dot = document.createElement("span");
    dot.className = "member-dot";

    const name = document.createElement("span");
    name.className = "member-name";
    const displayName = m.username || "unknown";
    name.textContent =
      displayName + (displayName === currentUsername ? " (you)" : "");

    const status = document.createElement("span");
    status.className = "member-status";
    status.textContent = isOnline ? "online" : "offline";

    li.appendChild(dot);
    li.appendChild(name);
    li.appendChild(status);
    memberList.appendChild(li);
  }
}

function setTasksStatus(message = "", state = "") {
  if (!tasksStatus) return;
  tasksStatus.textContent = message || "";
  tasksStatus.dataset.state = state || "";
}

function setManualTaskError(message = "") {
  if (!manualTaskError) return;
  manualTaskError.textContent = message || "";
  manualTaskError.classList.toggle("hidden", !message);
}

function normalizePromptFilename(name) {
  return String(name || "")
    .toLowerCase()
    .replace(/[_\-./]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function looksLikeSummaryPromptMessage(content) {
  const text = String(content || "").trim();
  return QUICK_PROMPT_SUMMARY_TITLES.every((title) => text.includes(title));
}

function looksLikeNextStepsPromptMessage(content) {
  const text = String(content || "").trim();
  return QUICK_PROMPT_NEXT_STEPS_TITLES.every((title) => text.includes(title));
}

function getApplicantDocuments() {
  return currentDocuments.filter((doc) =>
    APPLICANT_GROUP_CATEGORIES.has(doc.category || "uncategorized")
  );
}

function hasRecentPlanningMessage() {
  return currentMessages
    .slice(-20)
    .some(
      (message) =>
        message?.is_bot &&
        (looksLikeSummaryPromptMessage(message.content) ||
          looksLikeNextStepsPromptMessage(message.content))
    );
}

function hasRecentHumanDiscussion() {
  return (
    currentMessages.filter(
      (message) =>
        !message?.is_bot &&
        !String(message?.content || "").startsWith("[System]") &&
        !String(message?.content || "").trim().toLowerCase().startsWith("@ai")
    ).length >= 3
  );
}

function getOpenTasksWithoutDue() {
  return currentTasks.filter(
    (task) => task.status === "open" && !taskHasDeadline(task)
  );
}

function getUpcomingTasksForPrompts() {
  return currentTasks
    .filter((task) => task.status === "open" && taskHasDeadline(task))
    .slice()
    .sort(sortTasksByDue);
}

function formatQuickPromptDue(task) {
  if (task?.due_at) {
    const parsed = new Date(task.due_at);
    if (!Number.isNaN(parsed.getTime())) {
      return parsed.toLocaleDateString(undefined, {
        month: "short",
        day: "numeric",
        year: "numeric",
      });
    }
  }

  const dueText = String(task?.due_text || "").trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(dueText)) {
    const parsed = new Date(`${dueText}T00:00:00`);
    if (!Number.isNaN(parsed.getTime())) {
      return parsed.toLocaleDateString(undefined, {
        month: "short",
        day: "numeric",
        year: "numeric",
      });
    }
  }
  return dueText || formatTaskDue(task);
}

const QUICK_PROMPT_CATEGORIES = {
  EVENT: "event",
  ALWAYS: "always",
  UNANSWERED: "unanswered",
  CHAT_TOPIC: "chat_topic",
  TASK: "task",
  DOCUMENT: "document",
  MISSING_INFO: "missing_info",
};

const QUICK_PROMPT_CATEGORY_ORDER = {
  [QUICK_PROMPT_CATEGORIES.EVENT]: 0,
  [QUICK_PROMPT_CATEGORIES.ALWAYS]: 1,
  [QUICK_PROMPT_CATEGORIES.UNANSWERED]: 2,
  [QUICK_PROMPT_CATEGORIES.CHAT_TOPIC]: 3,
  [QUICK_PROMPT_CATEGORIES.TASK]: 4,
  [QUICK_PROMPT_CATEGORIES.DOCUMENT]: 5,
  [QUICK_PROMPT_CATEGORIES.MISSING_INFO]: 6,
};

const QUICK_PROMPT_CATEGORY_CAP = 2;
const QUICK_PROMPT_EVENT_CAP = 2;

const QUICK_PROMPT_SCHOOL_TOKENS = [
  "USC", "MIT", "Stanford", "Harvard", "CMU", "UCLA", "Berkeley", "NYU",
  "Columbia", "Yale", "Princeton", "UCSD", "UCSB", "Caltech", "Cornell",
  "Northwestern", "Chicago", "Toronto", "Cambridge", "Oxford",
  "Michigan", "Duke", "UPenn", "Brown", "Dartmouth", "Johns Hopkins",
  "Georgia Tech", "UIUC", "UT Austin", "Waterloo",
];

const QUICK_PROMPT_PROGRAM_TOKENS = [
  "ADS", "MBA", "MEng", "MEM", "PhD",
  "Data Science", "Computer Science", "Electrical Engineering",
  "Machine Learning", "Applied Math", "Statistics",
];

const QUICK_PROMPT_DOC_TYPE_TOKENS = [
  "SOP", "CV", "Resume", "Transcript", "GRE", "TOEFL", "IELTS",
  "Recommendation", "Personal Statement",
];

function escapeQuickPromptRegex(str) {
  return String(str).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function pickTopQuickPromptToken(text, tokens) {
  if (!text) return null;
  let best = null;
  let bestCount = 0;
  for (const token of tokens) {
    const pattern = new RegExp(`\\b${escapeQuickPromptRegex(token)}\\b`, "gi");
    const matches = text.match(pattern);
    const count = matches ? matches.length : 0;
    if (count > bestCount) {
      bestCount = count;
      best = token;
    }
  }
  return bestCount >= 1 ? best : null;
}

function extractRecentMessageTokens() {
  const recent = currentMessages
    .slice(-20)
    .filter((message) => {
      const content = String(message?.content || "");
      if (message?.is_bot) return false;
      if (content.startsWith("[System]")) return false;
      if (content.trim().toLowerCase().startsWith("@ai")) return false;
      return true;
    });
  const text = recent.map((message) => String(message.content || "")).join(" ");
  return {
    school: pickTopQuickPromptToken(text, QUICK_PROMPT_SCHOOL_TOKENS),
    program: pickTopQuickPromptToken(text, QUICK_PROMPT_PROGRAM_TOKENS),
    docType: pickTopQuickPromptToken(text, QUICK_PROMPT_DOC_TYPE_TOKENS),
  };
}

function makeQuickPromptCandidate(
  text,
  score,
  category,
  entity = null,
  source = "",
  action = null
) {
  return {
    text: String(text || "").trim(),
    score,
    category,
    entity,
    source: String(source || ""),
    action: action || null,
  };
}

function daysUntilTaskDue(task) {
  const raw = task?.due_at;
  if (!raw) return null;
  const dt = new Date(raw);
  if (Number.isNaN(dt.getTime())) return null;
  const diffMs = dt.getTime() - Date.now();
  return Math.ceil(diffMs / (1000 * 60 * 60 * 24));
}

function urgencyBonusForDaysLeft(daysLeft) {
  if (daysLeft === null || daysLeft === undefined) return 0;
  if (daysLeft < 0) return 0;
  if (daysLeft <= 3) return 20;
  if (daysLeft <= 7) return 12;
  if (daysLeft <= 14) return 6;
  if (daysLeft <= 30) return 3;
  return 0;
}

function cleanFilenameForQuickPrompt(name) {
  const trimmed = String(name || "").trim();
  if (!trimmed) return "";
  return trimmed.replace(/\.pdf$/i, "").trim() || trimmed;
}

function generateAlwaysQuickPromptCandidates() {
  return [
    makeQuickPromptCandidate(
      "Summarize the discussion",
      100,
      QUICK_PROMPT_CATEGORIES.ALWAYS
    ),
    makeQuickPromptCandidate(
      "What are the next steps?",
      99,
      QUICK_PROMPT_CATEGORIES.ALWAYS
    ),
    makeQuickPromptCandidate(
      "What are the open questions we haven't resolved?",
      98,
      QUICK_PROMPT_CATEGORIES.ALWAYS
    ),
    makeQuickPromptCandidate(
      "Draft a short status update for the team",
      97,
      QUICK_PROMPT_CATEGORIES.ALWAYS
    ),
    makeQuickPromptCandidate(
      "What risks or blockers should we watch for?",
      96,
      QUICK_PROMPT_CATEGORIES.ALWAYS
    ),
    makeQuickPromptCandidate(
      "Suggest an agenda for our next sync",
      95,
      QUICK_PROMPT_CATEGORIES.ALWAYS
    ),
    makeQuickPromptCandidate(
      "What decisions have we made so far?",
      94,
      QUICK_PROMPT_CATEGORIES.ALWAYS
    ),
    makeQuickPromptCandidate(
      "List action items with owners",
      93,
      QUICK_PROMPT_CATEGORIES.ALWAYS
    ),
  ];
}

function generateTaskQuickPromptCandidates() {
  const out = [];
  const upcoming = getUpcomingTasksForPrompts();

  if (upcoming.length > 0) {
    const top = upcoming[0];
    const due = formatQuickPromptDue(top);
    const title = String(top.title || "").trim();
    const urgency = urgencyBonusForDaysLeft(daysUntilTaskDue(top));
    const specificity = title && due ? 3 : 0;

    if (title && due) {
      out.push(
        makeQuickPromptCandidate(
          `What should we do before ${due} for "${title}"?`,
          70 + urgency + specificity,
          QUICK_PROMPT_CATEGORIES.TASK,
          { taskId: top.id, due }
        )
      );
    } else if (due) {
      out.push(
        makeQuickPromptCandidate(
          `What should we do before ${due}?`,
          70 + urgency,
          QUICK_PROMPT_CATEGORIES.TASK,
          { taskId: top?.id, due }
        )
      );
    } else if (title) {
      out.push(
        makeQuickPromptCandidate(
          `What is still needed for "${title}"?`,
          65,
          QUICK_PROMPT_CATEGORIES.TASK,
          { taskId: top.id }
        )
      );
    }

    if (upcoming.length > 1) {
      const second = upcoming[1];
      const secondDue = formatQuickPromptDue(second);
      const secondTitle = String(second.title || "").trim();
      if (secondTitle && secondDue) {
        out.push(
          makeQuickPromptCandidate(
            `What is needed for "${secondTitle}" by ${secondDue}?`,
            64,
            QUICK_PROMPT_CATEGORIES.TASK,
            { taskId: second.id, due: secondDue }
          )
        );
      }
    }
  }

  if (getOpenTasksWithoutDue().length > 0) {
    out.push(
      makeQuickPromptCandidate(
        "Which open tasks still need a due date?",
        60,
        QUICK_PROMPT_CATEGORIES.TASK
      )
    );
  }

  if (
    !hasRecentPlanningMessage() &&
    (currentTasks.length > 0 || hasRecentHumanDiscussion())
  ) {
    out.push(
      makeQuickPromptCandidate(
        "What should the applicant prepare next?",
        55,
        QUICK_PROMPT_CATEGORIES.TASK
      )
    );
  }

  return out;
}

function generateDocumentQuickPromptCandidates() {
  const out = [];
  const applicantDocs = getApplicantDocuments();

  if (applicantDocs.length === 0) {
    out.push(
      makeQuickPromptCandidate(
        "What documents does the applicant still need to upload?",
        65,
        QUICK_PROMPT_CATEGORIES.DOCUMENT
      )
    );
    return out;
  }

  const sopDoc = applicantDocs.find((doc) =>
    /\b(sop|statement of purpose|personal statement)\b/i.test(
      normalizePromptFilename(doc.filename)
    )
  );
  const cvDoc = applicantDocs.find((doc) =>
    /\b(cv|resume)\b/i.test(normalizePromptFilename(doc.filename))
  );
  const transcriptDoc = applicantDocs.find((doc) =>
    /\btranscript\b/i.test(normalizePromptFilename(doc.filename))
  );

  if (sopDoc) {
    const name = cleanFilenameForQuickPrompt(sopDoc.filename);
    out.push(
      makeQuickPromptCandidate(
        `Summarize ${name}`,
        62,
        QUICK_PROMPT_CATEGORIES.DOCUMENT,
        { docId: sopDoc.id, filename: sopDoc.filename }
      )
    );
    out.push(
      makeQuickPromptCandidate(
        `What feedback should we give on ${name}?`,
        58,
        QUICK_PROMPT_CATEGORIES.DOCUMENT,
        { docId: sopDoc.id, filename: sopDoc.filename }
      )
    );
  }

  if (cvDoc) {
    const name = cleanFilenameForQuickPrompt(cvDoc.filename);
    out.push(
      makeQuickPromptCandidate(
        `Summarize ${name}`,
        56,
        QUICK_PROMPT_CATEGORIES.DOCUMENT,
        { docId: cvDoc.id, filename: cvDoc.filename }
      )
    );
  }

  if (transcriptDoc) {
    const name = cleanFilenameForQuickPrompt(transcriptDoc.filename);
    out.push(
      makeQuickPromptCandidate(
        `What does ${name} show about the applicant?`,
        54,
        QUICK_PROMPT_CATEGORIES.DOCUMENT,
        { docId: transcriptDoc.id, filename: transcriptDoc.filename }
      )
    );
  }

  if (!sopDoc && !cvDoc && !transcriptDoc && applicantDocs.length > 0) {
    const first = applicantDocs[0];
    const name = cleanFilenameForQuickPrompt(first.filename);
    if (name) {
      out.push(
        makeQuickPromptCandidate(
          `What feedback should we give on ${name}?`,
          50,
          QUICK_PROMPT_CATEGORIES.DOCUMENT,
          { docId: first.id, filename: first.filename }
        )
      );
    }
  }

  return out;
}

function generateChatTopicQuickPromptCandidates(tokens) {
  const out = [];
  if (tokens.school) {
    out.push(
      makeQuickPromptCandidate(
        `What is the ${tokens.school} application deadline?`,
        75,
        QUICK_PROMPT_CATEGORIES.CHAT_TOPIC,
        { school: tokens.school }
      )
    );
    out.push(
      makeQuickPromptCandidate(
        `What documents does ${tokens.school} require?`,
        68,
        QUICK_PROMPT_CATEGORIES.CHAT_TOPIC,
        { school: tokens.school }
      )
    );
  }
  if (tokens.program) {
    const label = tokens.school
      ? `${tokens.school} ${tokens.program}`
      : tokens.program;
    out.push(
      makeQuickPromptCandidate(
        `Is GRE required for ${label}?`,
        60,
        QUICK_PROMPT_CATEGORIES.CHAT_TOPIC,
        { program: tokens.program, school: tokens.school || null }
      )
    );
  }
  if (tokens.docType && !tokens.school) {
    out.push(
      makeQuickPromptCandidate(
        `What should be covered in the ${tokens.docType}?`,
        52,
        QUICK_PROMPT_CATEGORIES.CHAT_TOPIC,
        { docType: tokens.docType }
      )
    );
  }
  return out;
}

function generateMissingInfoQuickPromptCandidates() {
  const out = [];
  if (getApplicantDocuments().length > 0) {
    out.push(
      makeQuickPromptCandidate(
        "What information are we still missing for this application?",
        45,
        QUICK_PROMPT_CATEGORIES.MISSING_INFO
      )
    );
  }
  if (
    getUpcomingTasksForPrompts().length === 0 &&
    getOpenTasksWithoutDue().length > 0
  ) {
    out.push(
      makeQuickPromptCandidate(
        "What deadlines should we add to the open tasks?",
        42,
        QUICK_PROMPT_CATEGORIES.MISSING_INFO
      )
    );
  }
  return out;
}

function generateUnansweredQuestionQuickPromptCandidates() {
  const recent = currentMessages.slice(-10);
  let lastHumanQuestionIndex = -1;
  for (let i = recent.length - 1; i >= 0; i--) {
    const message = recent[i];
    if (!message || message.is_bot) continue;
    const content = String(message.content || "").trim();
    if (!content) continue;
    if (content.startsWith("[System]")) continue;
    if (content.toLowerCase().startsWith("@ai")) continue;
    if (/\?\s*$/.test(content)) {
      lastHumanQuestionIndex = i;
      break;
    }
  }
  if (lastHumanQuestionIndex === -1) return [];

  for (let j = lastHumanQuestionIndex + 1; j < recent.length; j++) {
    if (recent[j]?.is_bot) return [];
  }

  const raw = String(recent[lastHumanQuestionIndex].content || "").trim();
  const snippet = raw.length > 60 ? `${raw.slice(0, 57)}...` : raw;
  return [
    makeQuickPromptCandidate(
      `Help answer: ${snippet}`,
      78,
      QUICK_PROMPT_CATEGORIES.UNANSWERED,
      { question: raw }
    ),
  ];
}

function dedupeQuickPromptCandidates(candidates) {
  const seen = new Set();
  const out = [];
  for (const candidate of candidates) {
    const text = String(candidate?.text || "").trim();
    if (!text) continue;
    const key = text.toLowerCase().replace(/\s+/g, " ");
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({ ...candidate, text });
  }
  return out;
}

function selectTopQuickPromptCandidates(candidates, limit, rotation = 0) {
  const deduped = dedupeQuickPromptCandidates(candidates);
  deduped.sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score;
    const ao = QUICK_PROMPT_CATEGORY_ORDER[a.category] ?? 99;
    const bo = QUICK_PROMPT_CATEGORY_ORDER[b.category] ?? 99;
    if (ao !== bo) return ao - bo;
    return a.text.localeCompare(b.text);
  });

  let ordered = deduped;
  if (rotation > 0 && deduped.length > 1) {
    const offset = rotation % deduped.length;
    if (offset > 0) {
      ordered = deduped.slice(offset).concat(deduped.slice(0, offset));
    }
  }

  const selected = [];
  const perCategoryCount = {};
  for (const candidate of ordered) {
    if (selected.length >= limit) break;
    const category = candidate.category;
    const isAlways = category === QUICK_PROMPT_CATEGORIES.ALWAYS;
    const isEvent = category === QUICK_PROMPT_CATEGORIES.EVENT;
    const used = perCategoryCount[category] || 0;
    if (isEvent) {
      if (used >= QUICK_PROMPT_EVENT_CAP) continue;
    } else if (!isAlways && used >= QUICK_PROMPT_CATEGORY_CAP) {
      continue;
    }
    selected.push(candidate);
    perCategoryCount[category] = used + 1;
  }
  return selected;
}

function generateEventDrivenQuickPromptCandidates() {
  const event = getFreshLastSuggestionEvent();
  if (!event) return [];
  const out = [];
  const EVENT = QUICK_PROMPT_CATEGORIES.EVENT;

  if (event.type === "document_uploaded") {
    const rawName = event.entity?.filename || "";
    const cleanName =
      cleanFilenameForQuickPrompt(rawName) ||
      (event.entity?.category === "reference_doc"
        ? "this reference document"
        : "this document");
    const source = rawName
      ? `from your ${cleanName} upload`
      : "from your recent upload";
    const entity = {
      docId: event.entity?.docId || null,
      filename: rawName || null,
    };
    out.push(
      makeQuickPromptCandidate(
        `Summarize ${cleanName}`,
        210,
        EVENT,
        entity,
        source
      ),
      makeQuickPromptCandidate(
        `What feedback should we give on ${cleanName}?`,
        204,
        EVENT,
        entity,
        source
      ),
      makeQuickPromptCandidate(
        `What is missing from ${cleanName}?`,
        198,
        EVENT,
        entity,
        source
      )
    );
  } else if (event.type === "ai_next_steps_arrived") {
    const source = "after AI next steps";
    const entity = { messageId: event.entity?.messageId || null };
    out.push(
      makeQuickPromptCandidate(
        "Generate tasks from the latest next steps",
        214,
        EVENT,
        entity,
        source,
        "generate_tasks"
      ),
      makeQuickPromptCandidate(
        "What should the applicant prepare next?",
        206,
        EVENT,
        entity,
        source
      ),
      makeQuickPromptCandidate(
        "Which of these next steps should we prioritize?",
        200,
        EVENT,
        entity,
        source
      )
    );
  } else if (event.type === "task_created") {
    const title = String(event.entity?.title || "").trim();
    const hasDue = !!(event.entity?.dueAt || event.entity?.dueText);
    const labeled = title ? `"${title}"` : "this item";
    const source = hasDue ? "from new deadline" : "from new task";
    const entity = { taskId: event.entity?.taskId || null };
    if (hasDue) {
      out.push(
        makeQuickPromptCandidate(
          `What should we do before the deadline for ${labeled}?`,
          210,
          EVENT,
          entity,
          source
        ),
        makeQuickPromptCandidate(
          "Which tasks are still blocking this application?",
          202,
          EVENT,
          null,
          source
        )
      );
    } else {
      out.push(
        makeQuickPromptCandidate(
          `What is still needed for ${labeled}?`,
          208,
          EVENT,
          entity,
          source
        ),
        makeQuickPromptCandidate(
          `Break down ${labeled} into concrete steps`,
          200,
          EVENT,
          entity,
          source
        )
      );
    }
  } else if (event.type === "deadline_changed") {
    const title = String(event.entity?.title || "").trim();
    const labeled = title ? `"${title}"` : "this deadline";
    const source = "from updated deadline";
    const entity = { taskId: event.entity?.taskId || null };
    out.push(
      makeQuickPromptCandidate(
        `What should we do before the deadline for ${labeled}?`,
        210,
        EVENT,
        entity,
        source
      ),
      makeQuickPromptCandidate(
        "Which tasks are still blocking this application?",
        202,
        EVENT,
        null,
        source
      )
    );
  } else if (event.type === "tasks_generated") {
    const source = "from newly generated tasks";
    out.push(
      makeQuickPromptCandidate(
        "What should the applicant prepare first?",
        208,
        EVENT,
        null,
        source
      ),
      makeQuickPromptCandidate(
        "Which tasks should we prioritize this week?",
        202,
        EVENT,
        null,
        source
      )
    );
  }

  return out;
}

function computeQuickPrompts(rotation = 0) {
  const tokens = extractRecentMessageTokens();
  const pool = [
    ...generateEventDrivenQuickPromptCandidates(),
    ...generateAlwaysQuickPromptCandidates(),
    ...generateUnansweredQuestionQuickPromptCandidates(),
    ...generateChatTopicQuickPromptCandidates(tokens),
    ...generateTaskQuickPromptCandidates(),
    ...generateDocumentQuickPromptCandidates(),
    ...generateMissingInfoQuickPromptCandidates(),
  ];

  const final = selectTopQuickPromptCandidates(pool, QUICK_PROMPT_LIMIT, rotation);
  if (final.length === 0) {
    return QUICK_PROMPT_ALWAYS.map((text) => ({
      text,
      source: "",
      action: null,
    }));
  }
  return final.map((candidate) => ({
    text: candidate.text,
    source: candidate.source || "",
    action: candidate.action || null,
  }));
}

function renderQuickPrompts() {
  if (!quickPromptList) return;

  const prompts = computeQuickPrompts(quickPromptRotation);
  const signature = prompts
    .map((p) => `${p.text}|${p.source || ""}|${p.action || ""}`)
    .join("||");
  if (signature === lastQuickPromptSignature) return;
  lastQuickPromptSignature = signature;

  quickPromptList.innerHTML = "";
  for (const prompt of prompts) {
    const item = document.createElement("div");
    item.className = "quick-prompt";
    if (prompt.action) item.classList.add("quick-prompt-action");

    const textEl = document.createElement("div");
    textEl.className = "quick-prompt-text";
    textEl.textContent = prompt.text;
    item.appendChild(textEl);

    if (prompt.source) {
      const hint = document.createElement("div");
      hint.className = "quick-prompt-source";
      hint.textContent = prompt.source;
      item.appendChild(hint);
    }

    item.addEventListener("click", () => {
      if (prompt.action === "generate_tasks") {
        if (generateTasksBtn && !generateTasksBtn.disabled) {
          generateTasksBtn.click();
        }
        return;
      }
      if (chatInput) {
        chatInput.value = `@ai ${prompt.text}`;
      }
      chatInput?.focus();
    });

    quickPromptList.appendChild(item);
  }
}

async function triggerQuickPromptManualRefresh() {
  if (quickPromptRefreshBtn) {
    quickPromptRefreshBtn.disabled = true;
    quickPromptRefreshBtn.classList.remove("is-refreshing");
    void quickPromptRefreshBtn.offsetWidth;
    quickPromptRefreshBtn.classList.add("is-refreshing");
  }

  try {
    if (currentWorkspaceId) {
      await loadDocuments();
      await loadTasks();
    }
    quickPromptRotation += 1;
    lastQuickPromptSignature = "";
    renderQuickPrompts();
  } finally {
    window.setTimeout(() => {
      if (!quickPromptRefreshBtn) return;
      quickPromptRefreshBtn.classList.remove("is-refreshing");
      quickPromptRefreshBtn.disabled = false;
    }, 220);
  }
}

function normalizeManualTaskFieldValue(value) {
  const normalized = String(value ?? "").trim();
  return normalized || null;
}

function getManualTaskFormValues() {
  return {
    title: normalizeManualTaskFieldValue(manualTaskTitleInput?.value),
    due_text: normalizeManualTaskFieldValue(manualTaskDueInput?.value),
    assignee_name: normalizeManualTaskFieldValue(manualTaskAssigneeInput?.value),
    description: normalizeManualTaskFieldValue(manualTaskDescriptionInput?.value),
  };
}

function hasTaskFormChanges() {
  if (manualTaskFormMode !== "edit") return true;
  if (!manualTaskOriginalValues) return false;
  const currentValues = getManualTaskFormValues();
  return (
    currentValues.title !== manualTaskOriginalValues.title ||
    currentValues.due_text !== manualTaskOriginalValues.due_text ||
    currentValues.assignee_name !== manualTaskOriginalValues.assignee_name ||
    currentValues.description !== manualTaskOriginalValues.description
  );
}

function updateManualTaskSaveState() {
  if (!manualTaskSaveBtn) return;
  manualTaskSaveBtn.disabled =
    manualTaskFormMode === "edit" ? !hasTaskFormChanges() : false;
}

function taskHasAnyDueInfo(task) {
  if (task?.due_at) return true;
  const dueText = (task?.due_text || "").trim().toLowerCase();
  return !!dueText && !["tbd", "none", "n/a", "na", "unknown", "not specified"].includes(dueText);
}

function getTaskDateInputValue(task) {
  if (!task) return "";
  if (task.due_at) {
    const iso = String(task.due_at);
    if (iso.includes("T")) return iso.slice(0, 10);
    if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso;
  }
  const dueText = (task.due_text || "").trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(dueText)) return dueText;
  const parsed = new Date(dueText);
  if (!Number.isNaN(parsed.getTime())) {
    return parsed.toISOString().slice(0, 10);
  }
  return "";
}

function updateManualTaskModalCopy() {
  const isDeadline = manualTaskMode === "deadline";
  const isEdit = manualTaskFormMode === "edit";

  if (manualTaskModalTitle) {
    manualTaskModalTitle.textContent = isEdit
      ? isDeadline
        ? "Edit Deadline"
        : "Edit Task"
      : "Add to Tasks & Deadlines";
  }
  if (manualTaskModalBody) {
    if (isEdit) {
      manualTaskModalBody.textContent = isDeadline
        ? "Review or update this dated item. Clearing the due date will turn it back into a normal task."
        : "Review or update this task. Adding a due date will make it appear under Upcoming Deadlines.";
    } else {
      manualTaskModalBody.textContent = isDeadline
        ? "Create a dated item that should show under Upcoming Deadlines until it is completed."
        : "Create a general workspace task. Add a due date if you want it to appear under Upcoming Deadlines.";
    }
  }
  if (manualTaskSaveBtn) {
    manualTaskSaveBtn.textContent = isEdit ? "Save Changes" : "Save";
  }
  updateManualTaskSaveState();
}

function setManualTaskMode(mode) {
  manualTaskMode = mode === "deadline" ? "deadline" : "task";
  const isDeadline = manualTaskMode === "deadline";

  if (manualTaskTypeTaskBtn) {
    manualTaskTypeTaskBtn.classList.toggle("active", !isDeadline);
    manualTaskTypeTaskBtn.setAttribute("aria-pressed", String(!isDeadline));
  }
  if (manualTaskTypeDeadlineBtn) {
    manualTaskTypeDeadlineBtn.classList.toggle("active", isDeadline);
    manualTaskTypeDeadlineBtn.setAttribute("aria-pressed", String(isDeadline));
  }
  if (manualTaskDueLabel) {
    manualTaskDueLabel.textContent = isDeadline ? "Due date (required)" : "Due date (optional)";
  }
  if (manualTaskDueInput) {
    manualTaskDueInput.required = isDeadline;
  }
  updateManualTaskModalCopy();
}

function resetManualTaskForm() {
  manualTaskFormMode = "create";
  editingTaskId = null;
  manualTaskOriginalValues = null;
  setManualTaskMode("task");
  if (manualTaskTitleInput) manualTaskTitleInput.value = "";
  if (manualTaskDueInput) manualTaskDueInput.value = "";
  if (manualTaskAssigneeInput) manualTaskAssigneeInput.value = "";
  if (manualTaskDescriptionInput) manualTaskDescriptionInput.value = "";
  setManualTaskError("");
  updateManualTaskSaveState();
}

function closeManualTaskModal() {
  resetManualTaskForm();
  if (manualTaskModal) manualTaskModal.classList.add("hidden");
}

function openManualTaskModal(defaultMode = "task", task = null) {
  resetManualTaskForm();
  if (task) {
    manualTaskFormMode = "edit";
    editingTaskId = task.id;
    if (manualTaskTitleInput) manualTaskTitleInput.value = task.title || "";
    if (manualTaskDueInput) manualTaskDueInput.value = getTaskDateInputValue(task);
    if (manualTaskAssigneeInput) manualTaskAssigneeInput.value = task.assignee_name || "";
    if (manualTaskDescriptionInput) manualTaskDescriptionInput.value = task.description || "";
    setManualTaskMode(taskHasAnyDueInfo(task) ? "deadline" : defaultMode);
    manualTaskOriginalValues = getManualTaskFormValues();
  } else {
    setManualTaskMode(defaultMode);
  }
  updateManualTaskSaveState();
  if (manualTaskModal) manualTaskModal.classList.remove("hidden");
  if (manualTaskTitleInput) manualTaskTitleInput.focus();
}

function getManualTaskPayload() {
  const title = (manualTaskTitleInput?.value || "").trim();
  const dueValue = (manualTaskDueInput?.value || "").trim();
  const assigneeName = (manualTaskAssigneeInput?.value || "").trim();
  const description = (manualTaskDescriptionInput?.value || "").trim();

  if (!title) {
    throw new Error("Title is required.");
  }
  if (manualTaskMode === "deadline" && manualTaskFormMode !== "edit" && !dueValue) {
    throw new Error("Due date is required for a deadline.");
  }

  return {
    title,
    description: description || null,
    due_text: dueValue || null,
    assignee_name: assigneeName || null,
    source_type: "manual",
    source_message_id: null,
  };
}

function closeTaskDraftModal() {
  pendingTaskDrafts = [];
  if (taskDraftList) taskDraftList.innerHTML = "";
  if (taskDraftModal) taskDraftModal.classList.add("hidden");
}

function taskHasDeadline(task) {
  if (task.status !== "open") return false;
  if (task.due_at) return true;
  const dueText = (task.due_text || "").trim().toLowerCase();
  return !!dueText && !["tbd", "none", "n/a", "na", "unknown", "not specified"].includes(dueText);
}

function formatTaskDue(task) {
  if (task.due_text) return task.due_text;
  if (!task.due_at) return "";
  try {
    const dt = new Date(task.due_at);
    if (Number.isNaN(dt.getTime())) return "";
    return dt.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  } catch (err) {
    return "";
  }
}

function sortTasksByDue(a, b) {
  const aHasDate = !!a.due_at;
  const bHasDate = !!b.due_at;
  if (aHasDate && bHasDate) {
    return new Date(a.due_at) - new Date(b.due_at);
  }
  if (aHasDate) return -1;
  if (bHasDate) return 1;
  return (formatTaskDue(a) || "").localeCompare(formatTaskDue(b) || "");
}

function renderTaskGroup(container, items, done, emptyLabel) {
  if (!container) return;
  container.innerHTML = "";
  if (!items || !items.length) {
    const empty = document.createElement("div");
    empty.className = "task-empty";
    empty.textContent = emptyLabel;
    container.appendChild(empty);
    return;
  }

  for (const task of items) {
    const row = document.createElement("div");
    row.className = "task-item clickable";
    if (done) row.classList.add("done");
    row.setAttribute("role", "button");
    row.tabIndex = 0;
    row.addEventListener("click", () => {
      openManualTaskModal(taskHasAnyDueInfo(task) ? "deadline" : "task", task);
    });
    row.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openManualTaskModal(taskHasAnyDueInfo(task) ? "deadline" : "task", task);
      }
    });

    const main = document.createElement("div");
    main.className = "task-main";

    const label = document.createElement("span");
    label.className = "task-label";
    label.textContent = task.title;
    main.appendChild(label);

    const metaParts = [];
    if (task.assignee_name) metaParts.push(`owner: ${task.assignee_name}`);
    if (task.description) metaParts.push(task.description);
    if (metaParts.length) {
      const meta = document.createElement("div");
      meta.className = "task-meta";
      meta.textContent = metaParts.join(" · ");
      main.appendChild(meta);
    }

    const actions = document.createElement("div");
    actions.className = "task-actions";

    if (taskHasDeadline(task)) {
      const due = document.createElement("span");
      due.className = "task-due";
      due.textContent = formatTaskDue(task);
      actions.appendChild(due);
    }

    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "task-toggle";
    toggle.textContent = done ? "✓" : "○";
    toggle.title = done ? "Mark as open" : "Mark as done";
    toggle.addEventListener("click", async (event) => {
      event.stopPropagation();
      try {
        toggle.disabled = true;
        await updateTask(task.id, { status: done ? "open" : "done" });
        await loadTasks();
      } catch (err) {
        setTasksStatus(err.message, "error");
      } finally {
        toggle.disabled = false;
      }
    });
    actions.appendChild(toggle);

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "task-delete";
    delBtn.textContent = "x";
    delBtn.title = "Delete task";
    delBtn.addEventListener("click", async (event) => {
      event.stopPropagation();
      const confirmed = window.confirm(`Delete "${task.title}"?`);
      if (!confirmed) return;
      try {
        delBtn.disabled = true;
        await deleteTask(task.id);
        await loadTasks();
        setTasksStatus("Task deleted.", "success");
      } catch (err) {
        setTasksStatus(err.message, "error");
      } finally {
        delBtn.disabled = false;
      }
    });
    actions.appendChild(delBtn);

    row.appendChild(main);
    row.appendChild(actions);
    container.appendChild(row);
  }
}

function renderTasks() {
  const upcoming = currentTasks
    .filter((task) => task.status === "open" && taskHasDeadline(task))
    .sort(sortTasksByDue);
  const open = currentTasks
    .filter((task) => task.status === "open" && !taskHasDeadline(task))
    .sort((a, b) => (b.updated_at || b.created_at || "").localeCompare(a.updated_at || a.created_at || ""));
  const completed = currentTasks
    .filter((task) => task.status === "done")
    .sort((a, b) => (b.updated_at || b.created_at || "").localeCompare(a.updated_at || a.created_at || ""));

  renderTaskGroup(tasksUpcomingList, upcoming, false, "No upcoming deadlines.");
  renderTaskGroup(tasksOpenList, open, false, "No open tasks.");
  renderTaskGroup(tasksCompletedList, completed, true, "Nothing completed yet.");

  if (tasksEmptyState) {
    tasksEmptyState.classList.toggle("hidden", currentTasks.length > 0);
  }
}

async function loadTasks() {
  if (!currentWorkspaceId) return;
  try {
    const data = await loadTasksFromAPI();
    currentTasks = Array.isArray(data.tasks) ? data.tasks : [];
    renderTasks();
  } catch (err) {
    currentTasks = [];
    renderTasks();
    setTasksStatus("Could not load tasks.", "error");
  }
}

function refreshTaskDraftSelectionState() {
  if (!taskDraftConfirmBtn || !taskDraftList) return;
  const checked = taskDraftList.querySelectorAll('input[type="checkbox"]:checked').length;
  taskDraftConfirmBtn.disabled = checked === 0;
  taskDraftConfirmBtn.textContent =
    checked > 0 ? `Create Selected Tasks (${checked})` : "Create Selected Tasks";
}

function showTaskDraftModal(result) {
  pendingTaskDrafts = Array.isArray(result.tasks) ? result.tasks.slice() : [];
  if (!taskDraftModal || !taskDraftList || !taskDraftBody) return;

  taskDraftBody.textContent = result.message || "Review the draft tasks before saving them.";
  taskDraftList.innerHTML = "";

  for (const [index, draft] of pendingTaskDrafts.entries()) {
    const row = document.createElement("label");
    row.className = "task-draft-row";

    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.className = "task-draft-check";
    checkbox.checked = true;
    checkbox.dataset.index = String(index);
    checkbox.addEventListener("change", refreshTaskDraftSelectionState);

    const info = document.createElement("div");
    info.className = "task-draft-info";

    const name = document.createElement("div");
    name.className = "task-draft-name";
    name.textContent = draft.title;
    info.appendChild(name);

    const metaParts = [];
    if (draft.assignee_name) metaParts.push(`owner: ${draft.assignee_name}`);
    if (draft.due_text) metaParts.push(`due: ${draft.due_text}`);
    metaParts.push(
      draft.source_type === "next_steps_message"
        ? "source: latest AI next-steps summary"
        : "source: recent chat"
    );
    const meta = document.createElement("div");
    meta.className = "task-draft-meta";
    meta.textContent = metaParts.join(" · ");
    info.appendChild(meta);

    if (draft.description) {
      const desc = document.createElement("div");
      desc.className = "task-draft-desc";
      desc.textContent = draft.description;
      info.appendChild(desc);
    }

    row.appendChild(checkbox);
    row.appendChild(info);
    taskDraftList.appendChild(row);
  }

  taskDraftModal.classList.remove("hidden");
  refreshTaskDraftSelectionState();
}

async function initApp() {
  if (!token) {
    showAuth();
    return;
  }

  try {
    await loadWorkspaceList();
    if (currentWorkspaceId) {
      try {
        await enterWorkspace(currentWorkspaceId, getWorkspaceNameById(currentWorkspaceId) || currentWorkspaceName);
        return;
      } catch (err) {
        currentWorkspaceId = "";
        sessionStorage.removeItem("currentWorkspaceId");
        setCurrentWorkspaceName("");
      }
    }
    showWorkspacePanel();
  } catch (err) {
    logout();
  }
}

updateWorkspaceTitle();
initApp();

// =========================================================================
// Responsive drawer + toast system (added on top of teammate's layout)
// =========================================================================

const leftSidebar       = $("leftSidebar");
const rightSidebar      = $("rightSidebar");
const sidebarToggleLeft = $("sidebarToggleLeft");
const sidebarToggleRight= $("sidebarToggleRight");
const sidebarOverlay    = $("sidebarOverlay");
const toastContainer    = $("toastContainer");

// ----- Toast -----
function showToast(message, kind = "info", ms = 2600) {
  if (!toastContainer) return;
  const el = document.createElement("div");
  el.className = `toast toast-${kind}`;
  el.textContent = message;
  toastContainer.appendChild(el);
  setTimeout(() => {
    el.classList.add("leaving");
    el.addEventListener("animationend", () => el.remove(), { once: true });
  }, ms);
}
// Expose so future code (or teammate's flow) can call it without re-declaring.
window.showToast = showToast;

// ----- Drawer handling -----
function openLeftDrawer() {
  if (!leftSidebar) return;
  rightSidebar?.classList.remove("drawer-open");
  leftSidebar.classList.add("drawer-open");
  sidebarOverlay?.classList.add("active");
}
function openRightDrawer() {
  if (!rightSidebar) return;
  leftSidebar?.classList.remove("drawer-open");
  rightSidebar.classList.add("drawer-open");
  sidebarOverlay?.classList.add("active");
}
function closeAllDrawers() {
  leftSidebar?.classList.remove("drawer-open");
  rightSidebar?.classList.remove("drawer-open");
  sidebarOverlay?.classList.remove("active");
}

sidebarToggleLeft?.addEventListener("click", () => {
  if (leftSidebar?.classList.contains("drawer-open")) closeAllDrawers();
  else openLeftDrawer();
});
sidebarToggleRight?.addEventListener("click", () => {
  if (rightSidebar?.classList.contains("drawer-open")) closeAllDrawers();
  else openRightDrawer();
});
sidebarOverlay?.addEventListener("click", closeAllDrawers);

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeAllDrawers();
});

// When viewport grows past the drawer breakpoint, force drawers closed so
// that resuming desktop layout doesn't leave a stale ".drawer-open" class
// with no overlay over it.
let lastIsDrawerMode = window.matchMedia("(max-width: 1180px)").matches;
window.addEventListener("resize", () => {
  const nowDrawer = window.matchMedia("(max-width: 1180px)").matches;
  if (lastIsDrawerMode && !nowDrawer) closeAllDrawers();
  lastIsDrawerMode = nowDrawer;
});
