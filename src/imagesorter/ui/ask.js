"use strict";
// Ask on this PC: the search box's text as a question, answered by the description model
// (ask.py), with the photos and videos it found below the answer. Loaded after app.js.

let askBusy = false;

function askAvailable() {
  const btn = $("#ask-btn");
  btn.hidden = !(S.state && S.state.understand && S.state.understand.ready && S.state.library.roots);
}

function clearAnswer() {
  $("#answer").innerHTML = "";
  $("#answer").hidden = true;
}

async function askQuestion() {
  const question = $("#q").value.trim();
  if (!question) { toast("Type a question in the search box, then press Ask."); $("#q").focus(); return; }
  if (askBusy) return;
  askBusy = true;
  clearTimeout(qTimer);
  const box = $("#answer");
  box.hidden = false;
  box.innerHTML = "";
  const started = Date.now();
  const wait = h("span", { class: "sub" }, "Thinking on this PC…");
  box.append(h("div", { class: "answer-head" }, icon("spark"), h("strong", {}, question)), wait);
  const tick = setInterval(() => { wait.textContent = tr(`Thinking on this PC… ${Math.round((Date.now() - started) / 1000)} s`); }, 1000);
  let r;
  try {
    r = await api("POST", "/ask", { question });
  } catch (e) {
    clearInterval(tick);
    askBusy = false;
    box.innerHTML = "";
    box.append(h("div", { class: "answer-head" }, h("strong", {}, question)), h("p", { class: "warn" }, e.message));
    return;
  }
  clearInterval(tick);
  askBusy = false;
  showAnswer(question, r);
}

function showAnswer(question, r) {
  const box = $("#answer");
  box.innerHTML = "";
  // [1], [2]: open that item
  const text = h("p", { class: "answer-text" });
  for (const part of r.answer.split(/(\[\d+\])/)) {
    const m = /^\[(\d+)\]$/.exec(part);
    if (m && +m[1] <= r.items.length) {
      text.append(h("button", { type: "button", class: "ref", "aria-label": `Open item ${m[1]}`, onclick: () => openViewer(+m[1] - 1) }, m[1]));
    } else text.append(part);
  }
  box.append(
    h("div", { class: "answer-head" }, h("strong", {}, question),
      h("button", { type: "button", class: "x", "aria-label": "Close the answer", onclick: () => { clearAnswer(); loadMore(true); } }, icon("close"))),
    text,
    h("p", { class: "sub" }, `Answered on this PC in ${Math.round(r.took_s)} s; nothing was sent anywhere. `,
      "It can be wrong: check the photos and videos below."));
  // the items it found, in its order, numbered like in the answer
  S.reqId++;
  S.similar = null;
  S.mode = "ranked";
  S.weak = false;
  S.names = [];
  S.items = [];
  S.done = true;
  S.total = r.items.length;
  grid.innerHTML = "";
  lastMonth = null;
  lastGrid = null;
  appendItems(r.items, 0);
  S.items.push(...r.items);
  grid.querySelectorAll(".tile").forEach((t, i) => { if (i < 9) t.append(h("span", { class: "ref-num" }, String(i + 1))); });
  $("#result-line").textContent = r.items.length ? tr(`${plural(r.total, "result")} for the question`) : "";
  renderLibraryEmpty();
}

$("#ask-btn").addEventListener("click", askQuestion);
$("#q").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !$("#ask-btn").hidden) { e.preventDefault(); askQuestion(); }
});
$("#q").addEventListener("input", () => { if (!askBusy) clearAnswer(); });
