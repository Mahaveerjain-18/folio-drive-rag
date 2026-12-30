const $ = (id) => document.getElementById(id);
const icon = (name) =>
  '<svg class="icon" aria-hidden="true"><use href="/static/icons.svg#' +
  name +
  '"/></svg>';
document
  .querySelectorAll("[data-icon]")
  .forEach((el) => (el.innerHTML = icon(el.dataset.icon)));
const mobile = () => matchMedia("(max-width:760px)").matches;
const sidebar = (show) => document.body.classList.toggle("hidden", !show);
sidebar(!mobile());
$("hide").onclick = $("scrim").onclick = () => sidebar(false);
$("show").onclick = () => sidebar(true);
const el = (tag, text, cls) => {
  const n = document.createElement(tag);
  if (text) n.textContent = text;
  if (cls) n.className = cls;
  return n;
};
let docs = [],
  selected = new Set(),
  config = {},
  timer,
  busy = false,
  chat = 0;
function toast(msg, hold = false) {
  clearTimeout(timer);
  $("toast").textContent = msg;
  $("toast").hidden = false;
  if (!hold) timer = setTimeout(() => ($("toast").hidden = true), 4500);
}
async function api(url, method = "GET", body) {
  const opts = { method };
  if (body instanceof FormData) opts.body = body;
  else if (body) {
    opts.headers = { "Content-Type": "application/json" };
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(url, opts),
    data = await res.json();
  if (!res.ok)
    throw Error(
      typeof data.detail === "string"
        ? data.detail
        : "Check the request and try again.",
    );
  return data;
}
function modal(title, body, label, action) {
  const box = $("content");
  box.replaceChildren(el("h2", title));
  if (body) box.append(el("p", body));
  if (label) {
    const btn = el("button", label, "primary");
    btn.onclick = () => {
      dialog.close();
      action?.();
    };
    box.append(btn);
  }
  dialog.showModal();
  return box;
}
const dialog = document.querySelector("dialog");
$("close").onclick = () => dialog.close();
function fileRow(doc) {
  const line = el("label", null, "file"),
    mark = el("i");
  mark.innerHTML = icon("file-text");
  const name = el("span", doc.file_name.replace(/\.(txt|pdf)$/i, ""));
  const type =
    doc.mime === "text/plain"
      ? "TXT"
      : doc.mime === "application/pdf"
        ? "PDF"
        : "Doc";
  name.append(
    el(
      "small",
      type +
        " · " +
        { sample: "Sample", gdrive: "Google Drive", upload: "Upload" }[
          doc.source
        ],
    ),
  );
  const check = el("input");
  check.type = "checkbox";
  check.checked = selected.has(doc.doc_id);
  check.onchange = () => {
    if (check.checked) selected.add(doc.doc_id);
    else selected.delete(doc.doc_id);
    render();
  };
  line.append(mark, name, check);
  line.title = doc.file_name;
  return line;
}
const prompts = [
  ["Refund Policy.txt", "receipt-text", "What is our refund policy?", "orange"],
  [
    "Employee Handbook.txt",
    "calendar-days",
    "How many vacation days do I get?",
    "",
  ],
  [
    "Security Guidelines.txt",
    "shield-check",
    "How do I report a security incident?",
    "green",
  ],
  ["Travel Expenses.txt", "plane", "What is the daily meal allowance?", ""],
];
function render() {
  $("files").replaceChildren(...docs.map(fileRow));
  $("count").textContent = docs.length;
  $("all").hidden = !docs.length;
  $("all").style.display = docs.length ? "" : "none";
  $("all").textContent =
    selected.size === docs.length ? "Deselect all" : "Select all";
  $("scopeText").textContent =
    selected.size + " source" + (selected.size === 1 ? "" : "s");
  $("examples").replaceChildren();
  $("hint").textContent = docs.length
    ? "Get answers with citations from your selected sources."
    : "Add documents, sync Google Drive or try the sample library.";
  const examples = prompts
    .filter(([name]) => selected.has("sample:" + name))
    .slice(0, 3);
  if (!docs.length)
    examples.push(["", "book-open", "Try sample documents", ""]);
  else if (!examples.length && selected.size)
    examples.push([
      "",
      "book-open",
      "What are the main points in these documents?",
      "",
    ]);
  for (const [, symbol, text, color] of examples) {
    const btn = el("button", null, color),
      left = el("i"),
      right = el("i");
    left.innerHTML = icon(symbol);
    right.innerHTML = icon("arrow-up-right");
    btn.append(left, text, right);
    btn.onclick = () => {
      if (!docs.length) return samples();
      $("question").value = text;
      document.querySelector("form").requestSubmit();
    };
    $("examples").append(btn);
  }
}
async function refresh() {
  const old = new Set(docs.map((d) => d.doc_id));
  docs = await api("/documents");
  selected = new Set(
    docs.map((d) => d.doc_id).filter((id) => selected.has(id) || !old.has(id)),
  );
  render();
}
$("all").onclick = () => {
  selected = new Set(
    selected.size === docs.length ? [] : docs.map((d) => d.doc_id),
  );
  render();
};
$("scope").onclick = () => {
  const box = modal(
    "Choose sources",
    "Select the documents Folio can use for your next answer.",
  );
  for (const doc of docs) {
    const row = el("div", null, "row"),
      del = el("button");
    del.title = "Remove from local index";
    del.innerHTML = icon("trash-2");
    del.onclick = () =>
      modal(
        "Remove document?",
        doc.file_name + " will be removed from this local index only.",
        "Remove",
        async () => {
          try {
            await api(
              "/documents?doc_id=" + encodeURIComponent(doc.doc_id),
              "DELETE",
            );
            await refresh();
          } catch (e) {
            toast(e.message);
          }
        },
      );
    row.append(fileRow(doc), del);
    box.append(row);
  }
  const ok = el("button", docs.length ? "Done" : "Add documents", "primary");
  ok.onclick = () => {
    dialog.close();
    if (!docs.length) $("file").click();
  };
  box.append(ok);
};
async function ingest(url, body) {
  toast(
    url === "/sync-drive" ? "Syncing Google Drive…" : "Indexing documents…",
    true,
  );
  try {
    const report = await api(url, "POST", body);
    await refresh();
    toast(
      report.indexed +
        " indexed · " +
        report.unchanged +
        " unchanged · " +
        report.removed +
        " removed" +
        (report.skipped.length
          ? " · Skipped " + report.skipped.join(", ")
          : ""),
    );
  } catch (e) {
    toast(e.message);
  }
}
const samples = () => ingest("/samples");
$("add").onclick = () => $("file").click();
$("file").onchange = async (e) => {
  const files = Array.from(e.target.files);
  e.target.value = "";
  for (const file of files) {
    const body = new FormData();
    body.append("file", file);
    await ingest("/upload", body);
  }
};
$("drive").onclick = () => {
  if (config.drive_configured) return ingest("/sync-drive");
  modal(
    "Connect Google Drive",
    "Enable the Google Drive API and share a folder with your service account as a Viewer.\n\nIn the project’s .env file, set GOOGLE_APPLICATION_CREDENTIALS to the key file path and DRIVE_FOLDER_ID to the folder ID. Restart Folio, then click Google Drive to sync.\n\nSee the README for setup instructions.",
    "Got it",
  );
};
$("model").onclick = $("help").onclick = () => {
  const box = modal(
    "Folio settings",
    "Chat model · " +
      config.chat_model +
      "\nEmbedding model · " +
      config.embedding_model +
      "\n\nEach question uses the selected sources independently. Click an answer’s citation to see the supporting passage. Manage your files using the sources button below the question.\n\nUpload text-based PDFs or UTF-8 TXT files up to 15 MB each.",
    "Load sample documents",
    samples,
  );
  const link = el("a", "API documentation");
  link.href = "/docs";
  link.target = "_blank";
  box.insertBefore(link, box.lastChild);
};
$("new").onclick = () => {
  chat++;
  $("thread").replaceChildren();
  $("question").value = "";
  document.body.classList.remove("chat");
  $("title").textContent = "New chat";
  if (mobile()) sidebar(false);
  $("question").focus();
};
document.onkeydown = (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    dialog.close();
    $("new").click();
  }
};
$("question").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    document.querySelector("form").requestSubmit();
  }
};
const scrollEnd = () =>
  (document.querySelector("main").scrollTop =
    document.querySelector("main").scrollHeight);
document.querySelector("form").onsubmit = async (e) => {
  e.preventDefault();
  const query = $("question").value.trim(),
    current = chat;
  if (busy || !query) return;
  if (!selected.size) {
    $("scope").click();
    return;
  }
  $("question").value = "";
  busy = $("send").disabled = true;
  if (!document.body.classList.contains("chat")) $("title").textContent = query;
  document.body.classList.add("chat");
  const answer = el("article"),
    p = el("p", "Reading your sources…"),
    brand = el("strong");
  brand.innerHTML = '<img src="/static/folio.svg" width="24" alt="">Folio';
  answer.append(brand, p);
  $("thread").append(el("div", query, "bubble"), answer);
  scrollEnd();
  try {
    const result = await api("/ask", "POST", { query, doc_ids: [...selected] });
    if (chat !== current) return;
    p.textContent = result.answer;
    for (const c of result.citations) {
      const name = c.file_name + (c.page ? " · p. " + c.page : "");
      const btn = el("button");
      btn.innerHTML = icon("file-text");
      btn.append(name);
      btn.onclick = () => {
        const box = modal(name, c.chunk_text);
        if (c.source === "gdrive") {
          const a = el("a", "Open in Drive");
          a.target = "_blank";
          a.rel = "noopener";
          a.href =
            "https://drive.google.com/open?id=" + encodeURIComponent(c.doc_id);
          box.append(a);
        }
      };
      answer.append(btn);
    }
  } catch (err) {
    p.textContent = err.message;
  } finally {
    busy = $("send").disabled = false;
    scrollEnd();
  }
};
async function init() {
  config = await api("/health");
  $("modelName").textContent = config.chat_model.replace(
    "llama3.2:3b",
    "Llama 3.2",
  );
  $("connection").textContent = config.drive_configured
    ? "Sync folder"
    : "Set up sync";
  await refresh();
}
init().catch((e) => toast(e.message));
