const state = {
  workspaces: [],
  activeWorkspace: null,
  activeDocument: null,
  documents: [],
  requirements: [],
  solutions: [],
  compliance: [],
  bom: [],
  proposal: null,
  logs: [],
  chatRuns: [],
  currentRunId: null,
  agentActivity: {
    running: false,
    startedAt: null,
    instruction: "",
    steps: [],
    lastSummary: "",
    status: "idle",
    planner: null,
  },
};

const workspaceForm = document.getElementById("workspace-form");
const documentForm = document.getElementById("document-form");
const chatForm = document.getElementById("chat-form");
const workspaceList = document.getElementById("workspace-list");
const workspaceTitle = document.getElementById("workspace-title");
const workspaceMeta = document.getElementById("workspace-meta");
const documentsPanel = document.getElementById("documents-panel");
const documentPreview = document.getElementById("document-preview");
const requirementsTable = document.getElementById("requirements-table");
const solutionsPanel = document.getElementById("solutions-panel");
const complianceTable = document.getElementById("compliance-table");
const bomTable = document.getElementById("bom-table");
const proposalPanel = document.getElementById("proposal-panel");
const logsTable = document.getElementById("logs-table");
const chatHistory = document.getElementById("chat-history");
const chatStatus = document.getElementById("chat-status");
const agentActivity = document.getElementById("agent-activity");
const deleteWorkspaceButton = document.getElementById("delete-workspace");
const documentFileInput = document.getElementById("document-file");
const chatInput = document.getElementById("chat-input");
const runDefaultFlowButton = document.getElementById("run-default-flow");
const stopAgentButton = document.getElementById("stop-agent");
const chatSubmitButton = chatForm.querySelector('button[type="submit"]');
let activityTimer = null;
let runPollTimer = null;

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (!(options.body instanceof FormData) && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  const response = await fetch(path, {
    ...options,
    headers,
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `Request failed with ${response.status}`);
  }

  if (response.status === 204) {
    return null;
  }

  const contentType = response.headers.get("content-type") || "";
  return contentType.includes("application/json") ? response.json() : response.text();
}

function setStatus(message, isError = false) {
  chatStatus.textContent = message;
  chatStatus.classList.remove("hidden", "error");
  if (isError) {
    chatStatus.classList.add("error");
  } else {
    chatStatus.classList.remove("error");
  }
}

function clearStatus() {
  chatStatus.classList.add("hidden");
}

function inferAgentSteps(instruction) {
  const lowered = instruction.toLowerCase();
  const steps = [];
  const isPackage = ["bid package", "presales package", "response package", "full package"].some((phrase) => lowered.includes(phrase));

  if (["search", "find", "latest", "current", "vendor", "product", "internet", "web"].some((term) => lowered.includes(term))) {
    steps.push("Search web");
  }
  if (["vendor", "product", "catalog", "sku", "alcatel", "lucent", "enterprise"].some((term) => lowered.includes(term))) {
    steps.push("Search product catalog");
  }
  if (isPackage || ["requirement", "extract", "summary", "summarize", "intake", "analyze"].some((term) => lowered.includes(term))) {
    steps.push("Extract requirements");
  }
  if (isPackage || ["solution", "option", "architecture", "design"].some((term) => lowered.includes(term))) {
    steps.push("Generate solution options");
  }
  if (isPackage || ["compliance", "comply", "matrix"].some((term) => lowered.includes(term))) {
    steps.push("Build compliance matrix");
  }
  if (isPackage || ["bom", "bill of materials", "bill-of-materials"].some((term) => lowered.includes(term))) {
    steps.push("Generate BOM");
  }
  if (isPackage || ["proposal", "executive summary", "draft", "response section"].some((term) => lowered.includes(term))) {
    steps.push("Draft proposal section");
  }

  return steps.length ? steps : ["Interpret task", "Evaluate workspace state", "Choose next action"];
}

function setBusy(isBusy) {
  chatInput.disabled = isBusy;
  chatSubmitButton.disabled = isBusy;
  runDefaultFlowButton.disabled = isBusy;
  stopAgentButton.disabled = !isBusy || !state.currentRunId;
  chatForm.classList.toggle("is-busy", isBusy);
}

function extractPlannerData(logs) {
  const plannerLog = [...logs].reverse().find((row) => row.tool_name === "task_planner");
  if (!plannerLog || !plannerLog.tool_output_json) {
    return null;
  }
  try {
    const parsed = JSON.parse(plannerLog.tool_output_json);
    return {
      intent: parsed.intent || "",
      desiredOutputs: Array.isArray(parsed.desired_outputs) ? parsed.desired_outputs : [],
      orderedActions: Array.isArray(parsed.ordered_actions) ? parsed.ordered_actions : [],
      notes: Array.isArray(parsed.notes) ? parsed.notes : [],
      mode: Array.isArray(parsed.notes)
        ? (parsed.notes.find((note) => String(note).startsWith("planner-mode:")) || "").replace("planner-mode:", "").trim()
        : "",
    };
  } catch {
    return null;
  }
}

function renderAgentActivity() {
  const activity = state.agentActivity;
  if (!activity.running && !activity.lastSummary) {
    agentActivity.className = "agent-activity empty-state";
    agentActivity.textContent = "Agent idle. Submit a task to start orchestration.";
    return;
  }

  const elapsedSeconds = activity.running && activity.startedAt
    ? Math.max(0, Math.floor((Date.now() - activity.startedAt) / 1000))
    : null;
  const completedSteps = activity.running ? Math.max(0, state.logs.length - 2) : activity.steps.length;
  const stepsMarkup = activity.steps.map((step, index) => {
    let stateClass = "";
    if (activity.running && index === Math.min(completedSteps, activity.steps.length - 1)) {
      stateClass = "active";
    } else if (index < completedSteps || (!activity.running && activity.lastSummary)) {
      stateClass = "done";
    }
    return `<div class="agent-step ${stateClass}"><span class="agent-step-dot"></span><span>${step}</span></div>`;
  }).join("");

  const title = activity.running ? "Agent is working" : "Latest run";
  const meta = activity.running
    ? `Elapsed: ${elapsedSeconds}s`
    : activity.lastSummary;
  const spinner = activity.running ? '<span class="agent-spinner"></span>' : "";
  const badgeClass = activity.running
    ? "running"
    : (activity.status === "failed" ? "failed" : (activity.status === "cancelled" ? "cancelled" : "completed"));
  const badgeLabel = activity.running
    ? "Running"
    : (activity.status === "failed" ? "Failed" : (activity.status === "cancelled" ? "Cancelled" : "Completed"));
  const planner = activity.planner;
  const plannerMarkup = planner
    ? `
      <div class="planner-mode">
        <span class="agent-status-badge ${planner.mode === "openai" ? "running" : "completed"}">Planner: ${planner.mode || "unknown"}</span>
      </div>
      <div class="agent-task-copy">
        <strong>Planner intent:</strong> ${planner.intent || "Not captured"}
      </div>
      <div class="agent-plan-grid">
        <div>
          <div class="agent-plan-label">Desired outputs</div>
          <div class="agent-plan-list">${planner.desiredOutputs.length ? planner.desiredOutputs.join(", ") : "Not available"}</div>
        </div>
        <div>
          <div class="agent-plan-label">Ordered actions</div>
          <div class="agent-plan-list">${planner.orderedActions.length ? planner.orderedActions.join(" -> ") : "Planner is preparing actions"}</div>
        </div>
      </div>
    `
    : `
      <div class="agent-task-copy">
        <strong>Planner activity:</strong> ${activity.running ? "Analyzing instruction and workspace state." : "Planner details not available yet."}
      </div>
    `;
  agentActivity.className = activity.running
    ? "agent-activity running"
    : (activity.status === "cancelled" ? "agent-activity cancelled" : "agent-activity");
  agentActivity.innerHTML = `
    <div class="agent-activity-head">
      <div class="agent-activity-title">${spinner}<span>${title}</span></div>
      <span class="agent-status-badge ${badgeClass}">${badgeLabel}</span>
    </div>
    <div class="agent-meta">${state.activeWorkspace ? state.activeWorkspace.name : "No workspace selected"}</div>
    <div class="agent-meta">${meta}</div>
    <div class="agent-task-copy"><strong>Current task:</strong> ${activity.instruction || "No active instruction."}</div>
    ${plannerMarkup}
    <div class="agent-activity-steps">${stepsMarkup}</div>
  `;
}

function renderWorkspaceList() {
  workspaceList.innerHTML = "";
  if (!state.workspaces.length) {
    workspaceList.innerHTML = '<div class="empty-state">No workspaces yet.</div>';
    return;
  }

  const template = document.getElementById("workspace-item-template");
  state.workspaces.forEach((workspace) => {
    const node = template.content.firstElementChild.cloneNode(true);
    node.querySelector(".workspace-name").textContent = workspace.name;
    node.querySelector(".workspace-sub").textContent = `${workspace.customer_name} • ${workspace.status}`;
    if (state.activeWorkspace && state.activeWorkspace.id === workspace.id) {
      node.classList.add("active");
    }
    node.addEventListener("click", () => selectWorkspace(workspace.id));
    workspaceList.appendChild(node);
  });
}

function renderWorkspaceMeta() {
  if (!state.activeWorkspace) {
    workspaceTitle.textContent = "Select or create a workspace";
    workspaceMeta.textContent = "The dashboard will populate once a workspace is active.";
    deleteWorkspaceButton.disabled = true;
    return;
  }

  const w = state.activeWorkspace;
  workspaceTitle.textContent = w.name;
  workspaceMeta.textContent = `${w.customer_name} • ${w.opportunity_id} • ${w.region || "Region pending"} • Due ${w.due_date || "TBD"}`;
  deleteWorkspaceButton.disabled = false;
}

function renderDocuments() {
  documentsPanel.innerHTML = "";
  if (!state.documents.length) {
    documentsPanel.innerHTML = '<div class="empty-state">No documents added yet.</div>';
    renderDocumentPreview();
    return;
  }

  state.documents.forEach((item) => {
    const card = document.createElement("div");
    card.className = "panel-item";
    if (state.activeDocument && state.activeDocument.id === item.id) {
      card.classList.add("active-document");
    }

    let metadata = {};
    try {
      metadata = item.metadata_json ? JSON.parse(item.metadata_json) : {};
    } catch {
      metadata = {};
    }

    const warnings = Array.isArray(metadata.warnings) && metadata.warnings.length
      ? `<p class="panel-warning">${metadata.warnings.join(" ")}</p>`
      : "";
    const isActivePreview = state.activeDocument && state.activeDocument.id === item.id;
    const previewLabel = isActivePreview ? "Hide Preview" : "Preview";

    card.innerHTML = `
      <span class="panel-title">${item.filename}</span>
      <span class="panel-sub">${item.document_type} • ${item.source}</span>
      <span class="panel-sub">Mode: ${metadata.intake_mode || "unknown"} • Confidence: ${metadata.confidence ?? "-"}</span>
      ${warnings}
      <div class="inline-actions">
        <button type="button" class="ghost doc-view">${previewLabel}</button>
        <button type="button" class="ghost doc-extract">Extract</button>
        <button type="button" class="ghost danger doc-delete">Delete</button>
      </div>
    `;

    card.querySelector(".doc-view").addEventListener("click", () => {
      state.activeDocument = isActivePreview ? null : item;
      renderDocuments();
      renderDocumentPreview();
    });
    card.querySelector(".doc-extract").addEventListener("click", () => extractRequirementsForDocument(item.id).catch((error) => setStatus(error.message, true)));
    card.querySelector(".doc-delete").addEventListener("click", () => deleteDocument(item.id).catch((error) => setStatus(error.message, true)));
    documentsPanel.appendChild(card);
  });
  renderDocumentPreview();
}

function renderDocumentPreview() {
  if (!state.activeDocument) {
    documentPreview.className = "proposal-panel empty-state";
    documentPreview.textContent = "Select a document to preview its extracted text.";
    return;
  }

  documentPreview.className = "proposal-panel";
  documentPreview.textContent = state.activeDocument.parsed_text || "No extracted text available for this document.";
}

function renderTable(host, columns, rows) {
  if (!rows.length) {
    host.className = "table-shell empty-state";
    host.textContent = "No data yet.";
    return;
  }

  host.className = "table-shell";
  const head = columns.map((column) => `<th>${column.label}</th>`).join("");
  const body = rows
    .map((row) => {
      const cells = columns
        .map((column) => `<td>${column.render(row)}</td>`)
        .join("");
      return `<tr>${cells}</tr>`;
    })
    .join("");
  host.innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

function renderRequirements() {
  renderTable(
    requirementsTable,
    [
      { label: "ID", render: (row) => row.id.slice(0, 8) },
      { label: "Category", render: (row) => row.category },
      { label: "Requirement", render: (row) => row.text },
      { label: "Mandatory", render: (row) => row.mandatory_flag ? '<span class="badge">Mandatory</span>' : "Optional" },
    ],
    state.requirements,
  );
}

function renderSolutions() {
  solutionsPanel.innerHTML = "";
  if (!state.solutions.length) {
    solutionsPanel.className = "panel-list empty-state";
    solutionsPanel.textContent = "No solution options yet.";
    return;
  }
  solutionsPanel.className = "panel-list";
  state.solutions.forEach((item) => {
    const card = document.createElement("div");
    card.className = "panel-item";
    card.innerHTML = `
      <span class="panel-title">${item.name}</span>
      <span class="panel-sub">${item.summary}</span>
      <p>${item.architecture_text}</p>
    `;
    solutionsPanel.appendChild(card);
  });
}

function renderCompliance() {
  renderTable(
    complianceTable,
    [
      { label: "Requirement", render: (row) => row.requirement_id.slice(0, 8) },
      { label: "Status", render: (row) => `<span class="badge">${row.compliance_status}</span>` },
      { label: "Response", render: (row) => row.response_text },
      { label: "Assumptions", render: (row) => row.assumptions_text || "" },
    ],
    state.compliance,
  );
}

function renderBom() {
  renderTable(
    bomTable,
    [
      { label: "SKU", render: (row) => row.sku },
      { label: "Description", render: (row) => row.description },
      { label: "Qty", render: (row) => row.quantity },
      { label: "Category", render: (row) => row.category },
    ],
    state.bom,
  );
}

function renderProposal() {
  if (!state.proposal) {
    proposalPanel.className = "proposal-panel empty-state";
    proposalPanel.textContent = "No proposal draft yet.";
    return;
  }
  proposalPanel.className = "proposal-panel";
  proposalPanel.textContent = state.proposal.content;
}

function renderLogs() {
  renderTable(
    logsTable,
    [
      { label: "Step", render: (row) => row.step_number },
      { label: "Action", render: (row) => `<span class="log-action">${row.agent_action}</span>` },
      { label: "Tool", render: (row) => row.tool_name || "Planner" },
      {
        label: "Details",
        render: (row) => {
          try {
            const parsed = row.tool_output_json ? JSON.parse(row.tool_output_json) : {};
            const provider = parsed.provider ? `Provider: ${parsed.provider}` : "Provider: n/a";
            const warnings = Array.isArray(parsed.warnings) && parsed.warnings.length ? `Warnings: ${parsed.warnings.join(" | ")}` : "";
            return [provider, warnings].filter(Boolean).join("<br>");
          } catch {
            return "";
          }
        },
      },
      { label: "Status", render: (row) => row.status },
    ],
    state.logs,
  );
}

function renderChatRuns() {
  chatHistory.innerHTML = "";
  if (!state.chatRuns.length) {
    if (!state.agentActivity.running) {
      chatHistory.innerHTML = '<div class="empty-state">No chat runs yet.</div>';
      return;
    }
  }

  const runsToRender = state.chatRuns.slice().reverse();
  if (state.agentActivity.running) {
    runsToRender.unshift({
      status: "running",
      provider: "open",
      run_id: state.currentRunId || "live-run",
      summary: state.agentActivity.lastSummary || "The agent is currently executing the requested workflow.",
      warnings: [],
      instruction: state.agentActivity.instruction,
      planner: state.agentActivity.planner,
    });
  }

  runsToRender.forEach((run) => {
    const card = document.createElement("div");
    card.className = run.status === "running" ? "chat-card running" : "chat-card";
    const warningMarkup = Array.isArray(run.warnings) && run.warnings.length
      ? `<p class="panel-warning">${run.warnings.join(" ")}</p>`
      : "";
    const instructionMarkup = run.instruction
      ? `<div class="agent-task-copy"><strong>Task:</strong> ${run.instruction}</div>`
      : "";
    const plannerMarkup = run.planner
      ? `
        <div class="planner-mode">
          <span class="agent-status-badge ${run.planner.mode === "openai" ? "running" : "completed"}">Planner: ${run.planner.mode || "unknown"}</span>
        </div>
        <div class="agent-task-copy">
          <strong>Planner:</strong> ${run.planner.intent || "Task plan captured"}
        </div>
        <div class="agent-meta">Outputs: ${run.planner.desiredOutputs.join(", ") || "n/a"}</div>
        <div class="agent-meta">Actions: ${run.planner.orderedActions.join(" -> ") || "n/a"}</div>
      `
      : "";
    card.innerHTML = `
      <div class="section-head">
        <h2>${run.status}</h2>
          <span class="agent-status-badge ${run.status === "running" ? "running" : (run.status === "cancelled" ? "cancelled" : "completed")}">${run.status}</span>
      </div>
      <p><strong>Run:</strong> ${String(run.run_id).slice(0, 8)}</p>
      <p>${run.summary}</p>
      ${instructionMarkup}
      ${plannerMarkup}
      ${warningMarkup}
    `;
    chatHistory.appendChild(card);
  });
}

function renderAll() {
  renderWorkspaceList();
  renderWorkspaceMeta();
  renderDocuments();
  renderRequirements();
  renderSolutions();
  renderCompliance();
  renderBom();
  renderProposal();
  renderLogs();
  renderChatRuns();
  renderAgentActivity();
}

async function loadWorkspaces() {
  state.workspaces = await api("/api/workspaces");
  if (state.activeWorkspace && !state.workspaces.find((workspace) => workspace.id === state.activeWorkspace.id)) {
    state.activeWorkspace = null;
  }
  if (!state.activeWorkspace && state.workspaces.length) {
    await selectWorkspace(state.workspaces[0].id);
    return;
  }
  if (!state.activeWorkspace) {
    state.documents = [];
    state.activeDocument = null;
    state.requirements = [];
    state.logs = [];
    state.solutions = [];
    state.compliance = [];
    state.bom = [];
    state.proposal = null;
    state.chatRuns = [];
  }
  renderAll();
}

async function selectWorkspace(workspaceId) {
  state.activeWorkspace = await api(`/api/workspaces/${workspaceId}`);
  const [documents, requirements, logs] = await Promise.all([
    api(`/api/documents/workspace/${workspaceId}`),
    api(`/api/requirements/workspace/${workspaceId}`),
    api(`/api/agent/logs/${workspaceId}`),
  ]);
  state.documents = documents;
  state.activeDocument = null;
  state.requirements = requirements;
  state.logs = logs;
  state.solutions = [];
  state.compliance = [];
  state.bom = [];
  state.proposal = null;
  state.currentRunId = null;
  state.agentActivity.planner = extractPlannerData(logs);
  renderAll();
}

async function handleWorkspaceSubmit(event) {
  event.preventDefault();
  const formData = new FormData(workspaceForm);
  const payload = Object.fromEntries(formData.entries());
  const workspace = await api("/api/workspaces", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  workspaceForm.reset();
  await loadWorkspaces();
  await selectWorkspace(workspace.id);
}

async function handleDocumentSubmit(event) {
  event.preventDefault();
  if (!state.activeWorkspace) {
    setStatus("Create or select a workspace first.", true);
    return;
  }

  const rawForm = new FormData(documentForm);
  const selectedFile = documentFileInput.files[0];
  let documentItem;

  if (selectedFile) {
    rawForm.append("workspace_id", state.activeWorkspace.id);
    documentItem = await api("/api/documents/upload", {
      method: "POST",
      body: rawForm,
      headers: {},
    });
  } else {
    const payload = Object.fromEntries(rawForm.entries());
    if (!payload.parsed_text || !payload.parsed_text.trim()) {
      setStatus("Upload a file or provide manual text.", true);
      return;
    }
    documentItem = await api("/api/documents", {
      method: "POST",
      body: JSON.stringify({
        workspace_id: state.activeWorkspace.id,
        filename: `manual-${Date.now()}.txt`,
        document_type: payload.document_type,
        parsed_text: payload.parsed_text,
      }),
    });
  }

  documentForm.reset();
  state.documents.unshift(documentItem);
  state.activeDocument = null;
  renderDocuments();
  setStatus(`Document ingested: ${documentItem.filename}`);
}

async function deleteActiveWorkspace() {
  if (!state.activeWorkspace) {
    setStatus("Select a workspace first.", true);
    return;
  }

  const confirmed = window.confirm(`Delete workspace "${state.activeWorkspace.name}"? This will remove its documents, outputs, and logs.`);
  if (!confirmed) {
    return;
  }

  await api(`/api/workspaces/${state.activeWorkspace.id}`, { method: "DELETE" });
  await loadWorkspaces();
  setStatus("Workspace deleted.");
}

async function deleteDocument(documentId) {
  await api(`/api/documents/${documentId}`, { method: "DELETE" });
  state.documents = state.documents.filter((document) => document.id !== documentId);
  if (state.activeDocument && state.activeDocument.id === documentId) {
    state.activeDocument = null;
  }
  renderDocuments();
  setStatus("Document deleted.");
}

async function extractRequirementsForDocument(documentId) {
  if (!state.activeWorkspace) {
    return;
  }
  const requirements = await api("/api/requirements/extract", {
    method: "POST",
    body: JSON.stringify({
      workspace_id: state.activeWorkspace.id,
      document_id: documentId,
    }),
  });
  state.requirements = [...requirements, ...state.requirements];
  renderRequirements();
  setStatus(`Extracted ${requirements.length} requirement(s) from the selected document.`);
}

function normalizeAgentOutputs(outputs) {
  if (outputs.requirements) {
    state.requirements = outputs.requirements;
  }
  if (outputs.solutions) {
    state.solutions = outputs.solutions;
  }
  if (outputs.compliance) {
    state.compliance = outputs.compliance;
  }
  if (outputs.bom) {
    state.bom = outputs.bom;
  }
  if (outputs.proposal_artifact) {
    state.proposal = outputs.proposal_artifact;
  }
}

async function runAgentInstruction(instruction) {
  if (!state.activeWorkspace) {
    setStatus("Create or select a workspace first.", true);
    return;
  }

    state.agentActivity = {
      running: true,
      startedAt: Date.now(),
      instruction,
      steps: inferAgentSteps(instruction),
      lastSummary: "",
      status: "running",
      planner: {
        intent: "Planner is analyzing the task",
        desiredOutputs: [],
        orderedActions: [],
        notes: [],
      },
    };
  setBusy(true);
  renderAgentActivity();
  setStatus("Running agent workflow...");
  if (activityTimer) {
    clearInterval(activityTimer);
  }
  activityTimer = setInterval(() => renderAgentActivity(), 1000);
  if (runPollTimer) {
    clearInterval(runPollTimer);
  }

  try {
    const accepted = await api("/api/agent/start", {
      method: "POST",
      body: JSON.stringify({
        workspace_id: state.activeWorkspace.id,
        instruction,
      }),
    });
    state.currentRunId = accepted.run_id;
    state.agentActivity.lastSummary = "Task accepted. Planner and executor are starting.";
    stopAgentButton.disabled = false;
    renderAll();
    setStatus("Agent run started.");

    await pollAgentRunUntilComplete(accepted.run_id, instruction);
  } catch (error) {
    state.agentActivity = {
      running: false,
      startedAt: null,
      instruction,
      steps: inferAgentSteps(instruction),
      lastSummary: "Run failed before completion.",
      status: "failed",
      planner: state.agentActivity.planner,
    };
    renderAgentActivity();
    throw error;
  } finally {
    if (activityTimer) {
      clearInterval(activityTimer);
      activityTimer = null;
    }
    stopAgentButton.disabled = true;
    setBusy(false);
    renderAgentActivity();
  }
}

async function stopAgentRun() {
  if (!state.currentRunId) {
    setStatus("No active run to stop.", true);
    return;
  }

  const response = await api(`/api/agent/runs/${state.currentRunId}/cancel`, {
    method: "POST",
  });
  state.agentActivity.lastSummary = response.summary || "Cancellation requested.";
  state.agentActivity.status = response.status || "cancel_requested";
  stopAgentButton.disabled = true;
  renderAgentActivity();
  setStatus(response.summary || "Cancellation requested.");
}

async function pollAgentRunUntilComplete(runId, instruction) {
  return new Promise((resolve, reject) => {
    const poll = async () => {
      try {
        const [run, logs] = await Promise.all([
          api(`/api/agent/runs/${runId}`),
          api(`/api/agent/logs/${state.activeWorkspace.id}`),
        ]);
        state.logs = logs;
        const planner = extractPlannerData(logs);
        state.agentActivity.planner = planner;
        state.agentActivity.lastSummary = run.summary || state.agentActivity.lastSummary;
        state.agentActivity.status = run.status;
        state.agentActivity.instruction = instruction;
        if (run.current_action) {
          state.agentActivity.lastSummary = `${run.current_action}. ${run.summary || ""}`.trim();
        }

        if (["completed", "blocked", "failed", "cancelled"].includes(run.status)) {
          if (runPollTimer) {
            clearInterval(runPollTimer);
            runPollTimer = null;
          }
          state.agentActivity = {
            running: false,
            startedAt: null,
            instruction,
            steps: inferAgentSteps(instruction),
            lastSummary: run.summary,
            status: run.status,
            planner,
          };
          state.currentRunId = run.run_id;
          state.chatRuns.push({
            ...run,
            run_id: run.run_id,
            planner,
          });
          normalizeAgentOutputs(run.outputs || {});
          renderAll();
          setStatus(`Run ${run.status}: ${run.summary}`, run.status === "failed");
          resolve(run);
          return;
        }

        renderAll();
      } catch (error) {
        if (runPollTimer) {
          clearInterval(runPollTimer);
          runPollTimer = null;
        }
        reject(error);
      }
    };

    runPollTimer = setInterval(poll, 1200);
    poll().catch(reject);
  });
}

async function refreshRequirements() {
  if (!state.activeWorkspace) {
    return;
  }
  state.requirements = await api(`/api/requirements/workspace/${state.activeWorkspace.id}`);
  renderRequirements();
}

async function refreshLogs() {
  if (!state.activeWorkspace) {
    return;
  }
  state.logs = await api(`/api/agent/logs/${state.activeWorkspace.id}`);
  renderLogs();
}

workspaceForm.addEventListener("submit", (event) => handleWorkspaceSubmit(event).catch((error) => setStatus(error.message, true)));
documentForm.addEventListener("submit", (event) => handleDocumentSubmit(event).catch((error) => setStatus(error.message, true)));
chatForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const instruction = document.getElementById("chat-input").value.trim();
  if (!instruction) {
    return;
  }
  runAgentInstruction(instruction).catch((error) => setStatus(error.message, true));
});

document.getElementById("refresh-workspaces").addEventListener("click", () => loadWorkspaces().catch((error) => setStatus(error.message, true)));
document.getElementById("refresh-requirements").addEventListener("click", () => refreshRequirements().catch((error) => setStatus(error.message, true)));
document.getElementById("refresh-logs").addEventListener("click", () => refreshLogs().catch((error) => setStatus(error.message, true)));
deleteWorkspaceButton.addEventListener("click", () => deleteActiveWorkspace().catch((error) => setStatus(error.message, true)));
stopAgentButton.addEventListener("click", () => stopAgentRun().catch((error) => setStatus(error.message, true)));
document.getElementById("run-default-flow").addEventListener("click", () => {
  const instruction = "Summarize the tender, extract mandatory requirements, generate two solution options, build a compliance matrix, generate a BOM draft, and draft the executive summary.";
  document.getElementById("chat-input").value = instruction;
  runAgentInstruction(instruction).catch((error) => setStatus(error.message, true));
});

loadWorkspaces()
  .then(renderAll)
  .catch((error) => setStatus(error.message, true));
