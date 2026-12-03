(() => {
  "use strict";

  const LIMIT = 12000;
  const samples = "这是一段虚构的示例经历。年初我想把家里的阳台变成菜园，直到秋天才种下第一盆香葱。第一次忘记浇水，第二次把提醒贴在窗边，终于收了一小把。明年我想从两盆耐养的绿色植物开始，每周记录一次变化。";
  const sections = [
    ["E73E", "有效投入"],
    ["E823", "低效投入 · 待核实"],
    ["E734", "值得继续"],
    ["E7C1", "明年方向"]
  ];
  const drafts = new Map();
  const esc = value => window.Y.escape(String(value ?? ""));
  const icon = code => `<i class="ico" aria-hidden="true">&#x${code};</i>`;
  const arrow = '<span class="arr" aria-hidden="true">→</span>';
  const button = (id, label, type = "primary", disabled = false) =>
    `<button type="button" class="btn ${type}" data-story="${id}" ${disabled ? "disabled" : ""}>${label}</button>`;

  function draft() {
    const year = String(window.Y.year());
    if (!drafts.has(year)) {
      drafts.set(year, {
        year, mode: "file", page: "import", fileName: "", fileText: "", typed: "", sampleText: samples,
        error: "", sequence: 0, reading: false, working: false, analysis: null, source: "",
        revealed: false, plan: "", editingPlan: false, saving: false, savedPlan: null, archiveId: "",
        includeLocalBills: false, localAnalysis: true
      });
    }
    return drafts.get(year);
  }
  const textIn = d => d.mode === "file" ? d.fileText : d.mode === "sample" ? d.sampleText : d.typed;
  function refresh(d, scroll = false) {
    if (window.Y.nav() !== "story" || String(window.Y.year()) !== d.year) return;
    window.Y.redraw();
    if (scroll) window.scrollTo(0, 0);
  }
  function go(d, page) {
    d.page = page;
    d.error = "";
    refresh(d, true);
  }
  function sourceLabel(d) {
    const info = d.analysis;
    return [info.agent, info.model, info.location].filter(Boolean).map(esc).join(" · ");
  }
  function progress(d) {
    const stages = ["导入经历", "分析经历", "揭晓片名", "年度复盘"];
    const index = { import: 0, pending: 1, gate: 2, poster: 2, report: 3 }[d.page];
    const actions = ["edit", "", d.revealed ? "poster" : "gate", "report"];
    const allowed = [!d.working && !d.saving, false, !!d.analysis && !d.working && !d.saving,
      d.revealed && !d.working && !d.saving];
    return `<nav class="steps" aria-label="经历复盘进度">${stages.map((name, i) => `
      ${i ? '<span class="rule"></span>' : ""}
      <button type="button" class="step ${index === i ? "current" : i < index ? "done" : ""}"
        data-story="step-${actions[i]}" ${index === i ? 'aria-current="step"' : ""} ${allowed[i] ? "" : "disabled"}>
        <span class="num">${i < index ? "✓" : i + 1}</span>${name}</button>`).join("")}</nav>`;
  }
  function importView(d) {
    const fileMode = d.mode === "file";
    const currentText = textIn(d);
    const disabled = d.reading || !currentText.trim() || currentText.trim().length > LIMIT;
    const fileInput = `<input type="file" id="story-file" class="visually" tabindex="-1" accept=".txt,.md,.markdown,.docx">
      <button id="story-drop" class="drop" data-story="pick" type="button">
        <span class="uicon">${icon(d.fileName ? "E8A5" : "E898")}</span>
        <strong>${esc(d.reading ? "正在读取文档…" : d.fileName || "点击选择或拖入经历文档")}</strong>
        <span class="hint">${d.fileName ? "已读取 " + d.fileText.length + " 字，点击可更换" : "支持 TXT、Markdown 和 Word（DOCX）"}</span>
      </button>${d.fileText ? `<details class="source"><summary>核对提取的文字</summary><div class="raw">${esc(d.fileText)}</div></details>` : ""}`;
    const pasteInput = `<label class="visually" for="story-text">这一年的经历</label>
      <textarea class="paste" id="story-text" placeholder="哪件事是今年真做成的？哪段日子让你特别累？想起来哪件就写哪件。">${esc(currentText)}</textarea>
      <span class="hint" id="story-count">${d.mode === "sample" ? "可编辑示例 · " : ""}${currentText.length} / ${LIMIT} 字</span>`;
    return `<section class="hero"><div class="hero-copy">
        <div class="hero-kicker">${icon("E8B2")}${esc(d.year)} 年度片名</div>
        <h1>你这一年，<br>会叫什么片名？</h1><p>从你亲口讲过的经历里，挑出值得记住的一幕。</p>
      </div></section>
      <section class="box block"><div class="section-head"><h2>导入年度经历</h2>
        <div class="seg" aria-label="经历输入方式">
          <button type="button" data-story="file-mode" aria-pressed="${fileMode}" class="${fileMode ? "sel" : ""}">本地文件</button>
          <button type="button" data-story="text-mode" aria-pressed="${!fileMode}" class="${fileMode ? "" : "sel"}">粘贴文字</button>
        </div></div>${fileMode ? fileInput : pasteInput}
        <div class="hint alert" id="story-message" role="alert">${esc(d.error)}</div>
        ${window.Ledger.summary(d.year) ? `<label class="hint story-combine"><input type="checkbox" id="story-local-bills" ${d.includeLocalBills ? "checked" : ""}> 本机分析时一并参考同年账单汇总</label>` : ""}
        <div class="input-actions"><button type="button" class="link" data-story="sample">填入一段示例经历 ${arrow}</button>
          <div class="story-analysis-actions">${button("analyze", "在本机分析 " + arrow, "primary", disabled)}
            ${button("analyze-ai", "用 AI 分析", "secondary", disabled)}</div>
        </div></section>
      <p class="below">${icon("E72E")}本机按经历原句提取线索，生成片名和行动建议，免登录。选用 AI 时可先查看发送内容。</p>`;
  }
  function pending(d) {
    return `<header class="analysis-head"><div class="eyebrow">${icon("E8A5")}${esc(d.year)} 年度经历</div>
      <h1>正在读你的这一年</h1><p class="muted">分析完成后，你可以亲手揭晓片名。</p></header>
      <div class="analysis-layout" aria-busy="true"><section class="box scan"><div class="orb"><span>${d.localAnalysis ? "映年" : "AI"}</span></div></section>
      <section class="box stage-list"><div class="hit"><span class="status-unit">✓</span>已整理 ${d.source.length} 字经历</div>
      <div><span class="status-unit">…</span>${d.localAnalysis ? "在本机整理经历线索" : "等待 AI 分析结果"}</div>
      <div><span class="status-unit">3</span>揭晓年度片名</div></section></div>`;
  }
  function gate(d) {
    return `<div class="reveal waiting"><section class="hero"><div class="hero-copy">
      <div class="hero-kicker">${icon("E73E")}分析已完成</div>
      <h1>你的片名，<br>已经就位。</h1><p>先在心里给这一年起个名字，再看看揭晓的那一幕。</p>
      <div class="button-row">${button("reveal", "揭晓我的片名 " + arrow)}</div></div>
      <div class="sleeve" aria-hidden="true"><span class="sleeve-window"><span>${esc(d.year)}</span></span></div>
      </section><p class="below">${icon("E770")}本次分析 · ${sourceLabel(d)}</p></div>`;
  }
  function poster(d) {
    const r = d.analysis.result;
    return `<div class="reveal post"><section class="hero"><div class="hero-copy">
        <div class="hero-kicker">${icon("E8B2")}${esc(d.year)} 年度片名</div>
        <h1>${esc(r.title)}</h1><p>${esc(r.tagline)}</p><div class="button-row">${button("report", "看完整年度分析 " + arrow)}</div></div></section>
      <div class="reveal-grid"><article class="box"><div class="eyebrow">${icon("E8A7")}为什么叫这个片名</div>
        <blockquote class="quote">“${esc(r.quote)}”</blockquote><p class="story-text">${esc(r.reason)}</p>
        <details class="source"><summary>对照本次经历原文</summary><div class="raw">${esc(d.source)}</div></details></article>
        <article class="box ask"><div class="eyebrow">${icon("EA80")}留给你的一问</div><h2>${esc(r.question)}</h2></article></div>
        <p class="below">${icon("E770")}本次分析 · ${sourceLabel(d)}</p></div>`;
  }
  function report(d) {
    const r = d.analysis.result;
    const cards = r.insights.map((item, i) => `<article class="insight">
      <div class="label">${icon(sections[i][0])}${sections[i][1]}</div><h2>${esc(item.title)}</h2><p>${esc(item.body)}</p>
      <details><summary>查看分析依据</summary><div class="raw">${esc(item.evidence)}</div></details></article>`).join("");
    const editPlan = `<section class="box block"><h2><label for="story-plan">留给下个月的一件事</label></h2>
      <p class="hint">可以把这条建议改成自己的安排。保存后，经历原文、分析和行动都会进入本机年度档案。</p>
      <textarea class="paste" id="story-plan" maxlength="1000" ${d.saving ? "readonly" : ""}>${esc(d.plan)}</textarea>
      <div class="button-row">${button("save", d.saving ? "正在保存…" : "保存到年度档案", "primary", d.saving || !d.plan.trim())}
        ${button("close-plan", "收起", "secondary", d.saving)}</div></section>`;
    const pickPlan = `<section class="plan"><div><strong>如果下个月有一个晚上完全归你……</strong>
      <p>${esc(d.savedPlan || r.action)}</p></div>${button("plan", (d.savedPlan ? "编辑我的行动 " : "选定我的行动 ") + arrow)}</section>`;
    return `<header class="report-head"><div><div class="eyebrow">${icon("E8B2")}${esc(d.year)} · 《${esc(r.title)}》</div>
      <h1>你的年度复盘</h1><p class="muted">顺着你说过的话，看看什么有结果、什么值得调整。</p></div></header>
      <section class="insights">${cards}</section>${d.editingPlan ? editPlan : pickPlan}
      <p class="hint alert" role="alert">${esc(d.error)}</p><p class="below">${icon("E770")}本次分析 · ${sourceLabel(d)}</p>`;
  }
  const views = {import: importView, pending, gate, poster, report};
  window.Story = {
    render() { const d = draft(); return `<div class="story-page">${progress(d)}${views[d.page](d)}</div>`; },
    yearChanged() { const d = draft(); refresh(d, true); },
    busy() { const d = draft(); return d.reading || d.working || d.saving; }
  };

  function decodeText(bytes) {
    if (bytes[0] === 0xff && bytes[1] === 0xfe) return new TextDecoder("utf-16le").decode(bytes);
    if (bytes[0] === 0xfe && bytes[1] === 0xff) return new TextDecoder("utf-16be").decode(bytes);
    try { return new TextDecoder("utf-8", {fatal: true}).decode(bytes); }
    catch { return new TextDecoder("gb18030", {fatal: true}).decode(bytes); }
  }
  function asBase64(file) {
    return new Promise((resolve, reject) => {
      const r = new FileReader();
      r.onload = () => resolve(r.result.slice(r.result.indexOf(",") + 1));
      r.onerror = () => reject(Error("文件读取失败，请重新选择。"));
      r.readAsDataURL(file);
    });
  }
  async function readFile(file) {
    if (!file) return;
    const d = draft();
    const ticket = ++d.sequence;
    d.fileText = ""; d.fileName = ""; d.error = ""; d.reading = true;
    refresh(d);
    try {
      if (!/\.(txt|md|markdown|docx)$/i.test(file.name)) throw Error("请选择 TXT、Markdown 或 DOCX 文件。");
      if (file.size > 4 * 1024 * 1024) throw Error("请选择 4 MB 以内的文档，也可以直接粘贴要复盘的文字。");
      let raw;
      if (/\.docx$/i.test(file.name)) {
        const data = await asBase64(file);
        raw = (await window.Y.api("/api/document", {name: file.name, data})).text;
      } else raw = decodeText(new Uint8Array(await file.arrayBuffer()));
      const text = (raw || "").trim();
      if (!text) throw Error("文档里没有可读取的文字。");
      if (text.includes("\u0000")) throw Error("无法读取这份文字的编码，可将原文复制到「粘贴文字」。");
      if (text.length > LIMIT) throw Error("这份经历超过 12000 字。请在「粘贴文字」中选取本次要复盘的段落。");
      if (d.sequence === ticket) { d.fileText = text; d.fileName = file.name; }
    } catch (err) {
      if (d.sequence === ticket) d.error = err.message;
    } finally {
      if (d.sequence === ticket) { d.reading = false; refresh(d); }
    }
  }
  async function analyze(d, local) {
    const text = textIn(d).trim();
    if (!text || text.length > LIMIT || d.working || d.reading) return;
    const previousSource = d.source;
    d.source = text;
    d.working = true;
    d.localAnalysis = local;
    try {
      go(d, "pending");
      const payload = {year: d.year, text};
      const bills = local && d.includeLocalBills ? window.Ledger.summary(d.year) : null;
      if (bills) payload.bills = bills;
      const output = await window.Y.analyze("story", payload, {local});
      if (!output?.result?.title || output.result.insights?.length !== 4) throw Error("年度报告不完整，可以再试一次。");
      d.analysis = output;
      d.plan = output.result.action;
      d.savedPlan = null;
      d.archiveId = "";
      d.editingPlan = false;
      d.revealed = false;
      d.page = "gate";
    } catch (err) {
      d.page = "import"; d.source = previousSource;
      d.error = err.name === "AbortError" ? "" : err.message;
    } finally {
      d.working = false;
      refresh(d, true);
    }
  }
  async function save(d) {
    const plan = d.plan.trim();
    if (d.saving || !plan || !d.analysis) return;
    d.saving = true; d.error = ""; refresh(d);
    try {
      const entry = {year:d.year, title:d.analysis.result.title, plan, report:d.analysis, source:d.source};
      if (d.archiveId) entry.id = d.archiveId;
      const saved = await window.Y.archive(entry);
      d.archiveId = saved.id;
      d.savedPlan = plan;
      d.editingPlan = false;
      window.Y.notify("已保存到本机年度档案");
    } catch (err) { d.error = err.message; }
    finally { d.saving = false; refresh(d); }
  }
  document.addEventListener("click", event => {
    const b = event.target.closest("[data-story]");
    if (!b || b.disabled || window.Y.nav() !== "story") return;
    const d = draft(), op = b.dataset.story.replace(/^step-/, "");
    if (d.working || d.saving) return;
    if (op === "pick") document.querySelector("#story-file")?.click();
    if (["file-mode", "text-mode", "sample"].includes(op)) {
      d.sequence++; d.reading = false; d.error = "";
      d.mode = op === "file-mode" ? "file" : op === "sample" ? "sample" : "text";
      refresh(d);
      if (d.mode !== "file") document.querySelector("#story-text")?.focus();
    }
    if (op === "analyze" || op === "analyze-ai") analyze(d, op === "analyze");
    if (op === "reveal" && d.analysis) { d.revealed = true; go(d, "poster"); }
    if (op === "gate" && d.analysis) go(d, "gate");
    if (op === "poster" && d.revealed) go(d, "poster");
    if (op === "report" && d.revealed) go(d, "report");
    if (op === "edit") go(d, "import");
    if (op === "plan" || op === "close-plan") {
      d.error = ""; d.editingPlan = op === "plan"; refresh(d);
      if (d.editingPlan) document.querySelector("#story-plan")?.focus();
    }
    if (op === "save") save(d);
  });
  document.addEventListener("input", event => {
    const field = event.target;
    if (field.id === "story-text") {
      const d = draft();
      if (d.mode === "sample") d.sampleText = field.value; else d.typed = field.value;
      d.error = field.value.trim().length > LIMIT ? "经历超过 12000 字，请选取这次要分析的段落。" : "";
      document.querySelector("#story-count").textContent = (d.mode === "sample" ? "可编辑示例 · " : "") + field.value.length + " / " + LIMIT + " 字";
      document.querySelector("#story-message").textContent = d.error;
      document.querySelectorAll('[data-story="analyze"],[data-story="analyze-ai"]').forEach(b => b.disabled = !field.value.trim() || !!d.error);
    }
    if (field.id === "story-plan") {
      draft().plan = field.value;
      document.querySelector('[data-story="save"]').disabled = !field.value.trim();
    }
  });
  document.addEventListener("change", e => {
    if (e.target.id === "story-file") readFile(e.target.files[0]);
    if (e.target.id === "story-local-bills") draft().includeLocalBills = e.target.checked;
  });
  document.addEventListener("dragover", e => {
    const zone = e.target.closest?.("#story-drop");
    if (zone) { e.preventDefault(); zone.classList.add("over"); }
  });
  document.addEventListener("dragleave", e => e.target.closest?.("#story-drop")?.classList.remove("over"));
  document.addEventListener("drop", e => {
    const zone = e.target.closest?.("#story-drop");
    if (zone) { e.preventDefault(); zone.classList.remove("over"); readFile(e.dataTransfer.files[0]); }
  });
})();
