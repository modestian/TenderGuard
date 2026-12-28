import { computed, nextTick, onUnmounted, reactive, ref } from "vue";
import axios from "axios";
const api = axios.create({ baseURL: "http://127.0.0.1:8000/api" });
const smartTender = ref(null), smartBid = ref(null);
const smartBusy = ref(false), smartError = ref(""), smartJobId = ref(""), smartResult = ref(null);
const smartDrag = ref("");
const alignedScroll = ref(null);
function scrollAlignedTop() { alignedScroll.value?.scrollTo({ top: 0, behavior: "smooth" }); }
const alignedSections = computed(() => (smartResult.value?.sections || []).filter(s => s.status !== "extra"));
const sectionFilter = ref("all");
const expanded = reactive({});
const activeView = ref("home");
const smartReady = computed(() => !!smartTender.value && !!smartBid.value);
function goView(view) {
    if ((view === "compare" || view === "risks") && !smartResult.value)
        return;
    activeView.value = view;
    nextTick(() => window.scrollTo({ top: 0, behavior: "smooth" }));
}
const statusMeta = {
    critical: { label: "严重风险", type: "danger", hint: "发现可能导致废标的固定内容改动，请立即逐项核对。" },
    review_required: { label: "需人工复核", type: "warning", hint: "固定文字基本一致，但存在格式、结构或增补内容差异，请人工确认。" },
    no_configured_rule_violation: { label: "未发现违规", type: "success", hint: "未发现模板固定内容被修改。" }
};
const secStatusType = { critical: "danger", review: "warning", filled: "primary", unchanged: "success", extra: "warning", missing: "danger" };
const sevLabel = { critical: "严重", manual_review: "复核", info: "提示" };
const sevType = { critical: "danger", manual_review: "warning", info: "info" };
const statusText = { queued: "排队中", running: "检测中", completed: "已完成", failed: "失败", critical: "严重风险", review_required: "需人工复核", no_configured_rule_violation: "未发现违规", manual_review: "人工复核", info: "提示", filled: "已填写", unchanged: "未改动", extra: "模板外新增", missing: "章节缺失" };
function cnStatus(s) { return statusText[s] || s || "—"; }
const ruleLabels = { ADDED_CONTENT: "新增段落", EXTRA_BID_SECTION: "模板外章节", EXTRA_TABLE_ADDED: "新增表格", FIXED_TEXT_CHANGED: "固定文字改动", FORMAT_OR_LAYOUT_CHANGED: "排版格式差异", IMAGE_OR_SEAL_ADDED: "图片/签章增加", IMAGE_OR_SEAL_MISSING: "图片/签章缺失", PARAGRAPH_EXTRA_TEXT: "段落额外文字", SECTION_TITLE_CHANGED: "章节标题改动", SECTION_TITLE_OPTION_CHANGED: "标题选项填写", TABLE_ROW_OR_HEADER_CHANGED: "表格行/表头改动", TABLE_STRUCTURE_CHANGED: "表格结构变化", TEMPLATE_ITEM_REWRITTEN: "模板条目改写", TEMPLATE_SECTION_MISSING: "模板章节缺失", TEMPLATE_TABLE_MISSING: "模板表格缺失", TEMPLATE_TEXT_MISSING: "模板文字缺失" };
function ruleText(id) { return ruleLabels[id] || "规则核对"; }
const engineLabels = { docx: "Word 文档", word: "Word 文档", xlsx: "Excel 表格", excel: "Excel 表格" };
function engineText(v) { return engineLabels[v] || v || "—"; }
function roleText(v) { return { source: "原始模板", original: "原始模板", candidate: "我方候选文件", bid: "我方候选文件" }[v] || v || "—"; }
function pickFile(which, event) {
    const target = event.target;
    setSmartFile(which, target.files?.[0] || null);
}
function dropFile(which, event) {
    smartDrag.value = "";
    const file = event.dataTransfer?.files?.[0];
    if (file)
        setSmartFile(which, file);
}
function setSmartFile(which, file) {
    if (file && !file.name.toLowerCase().endsWith(".docx")) {
        smartError.value = "请选择 DOCX 格式的文档文件";
        return;
    }
    if (which === "tender")
        smartTender.value = file;
    else
        smartBid.value = file;
    smartError.value = "";
}
async function startSmartDetect() {
    if (!smartReady.value || smartBusy.value)
        return;
    smartBusy.value = true;
    smartError.value = "";
    smartResult.value = null;
    smartJobId.value = "";
    try {
        const fd = new FormData();
        fd.append("tender_file", smartTender.value);
        fd.append("bid_file", smartBid.value);
        const { data } = await api.post("/smart/word-detect", fd, { timeout: 600000 });
        smartResult.value = data.result;
        smartJobId.value = data.job_id;
        for (const k of Object.keys(expanded))
            delete expanded[k];
        for (const s of (data.result.sections || []))
            expanded[s.id] = s.status === "critical" || s.status === "missing";
        sectionFilter.value = "all";
        activeView.value = "compare";
        await nextTick();
        window.scrollTo({ top: 0, behavior: "smooth" });
    }
    catch (e) {
        const detail = e?.response?.data?.detail;
        smartError.value = typeof detail === "string" ? detail : (detail ? JSON.stringify(detail) : e.message || "智能检测失败");
    }
    finally {
        smartBusy.value = false;
    }
}
function resetSmart() { smartTender.value = null; smartBid.value = null; smartResult.value = null; smartJobId.value = ""; smartError.value = ""; activeView.value = "home"; }
const smartSummary = computed(() => smartResult.value?.summary || {});
const filteredSections = computed(() => {
    if (!smartResult.value)
        return [];
    const list = smartResult.value.sections || [];
    if (sectionFilter.value === "all")
        return list;
    return list.filter((s) => s.status === sectionFilter.value);
});
const filterCounts = computed(() => {
    const counts = { all: 0, critical: 0, review: 0, filled: 0, unchanged: 0, extra: 0, missing: 0 };
    for (const s of (smartResult.value?.sections || [])) {
        counts.all++;
        counts[s.status] = (counts[s.status] || 0) + 1;
    }
    return counts;
});
const filters = [{ key: "all", label: "全部" }, { key: "critical", label: "严重风险" }, { key: "review", label: "人工复核" }, { key: "filled", label: "已填写" }, { key: "unchanged", label: "未改动" }, { key: "extra", label: "模板外新增" }, { key: "missing", label: "章节缺失" }];
function toggleSection(id) { expanded[id] = !expanded[id]; }
function gotoSection(id) {
    expanded[id] = true;
    sectionFilter.value = "all";
    activeView.value = "risks";
    nextTick(() => document.getElementById("smart-" + id)?.scrollIntoView({ behavior: "smooth", block: "start" }));
}
function openSmartHtml() { if (smartJobId.value)
    window.open(`http://127.0.0.1:8000/api/smart/report/${smartJobId.value}/html`, "_blank"); }
function rowClass(r) { return `row-${r.status || r.type}`; }
function assetUrl(url) { return /^(https?:|data:)/i.test(url) ? url : `http://127.0.0.1:8000${url}`; }
const templateFile = ref(null), templateAnalysis = ref(null), templateId = ref(""), templateBusy = ref(false);
const selectedCells = ref([]), selectedParagraphs = ref([]), draftReady = ref(false);
const mixedCell = ref(""), mixedPrefix = ref(""), mixedSuffix = ref(""), mixedField = ref("company_name"), mixedMax = ref(120);
const compileBusy = ref(false), compiledIndex = ref(null), candidateForTemplate = ref(null), detectBusy = ref(false);
const wordStart = ref("授权委托书"), wordEnd = ref("七、其他资料"), wordParaIndex = ref(1), wordSlots = ref([{ text: "（姓名）", candidate_regex: ".{1,30}?" }, { text: "（投标人名称）", candidate_regex: ".{1,120}?" }, { text: "（代理人姓名）", candidate_regex: ".{1,30}?" }]), wordManifestReady = ref(false), wordCandidate = ref(null);
const wordTableRules = ref([]);
function addWordSlot() { wordSlots.value.push({ text: "", candidate_regex: ".{1,120}?" }); }
function removeWordSlot(i) { if (wordSlots.value.length > 1)
    wordSlots.value.splice(i, 1); }
function addWordTableRule() {
    const available = templateAnalysis.value?.tables || [];
    const used = wordTableRules.value.map(x => x.tableIndex);
    const table = available.find((x) => !used.includes(x.index));
    if (!table)
        return;
    wordTableRules.value.push({ tableIndex: table.index, keyColumn: 0, protectedColumns: [0, 1], editableColumns: [2] });
}
function removeWordTableRule(i) { wordTableRules.value.splice(i, 1); }
function tableRulePayload(rule) {
    const table = templateAnalysis.value.tables.find((x) => x.index === rule.tableIndex);
    const header = table?.rows?.[0]?.cells || [];
    const anchor = header.map((x) => x.trim()).join("\\s*\\|\\s*");
    return { anchor_regex: anchor, business_key_column: rule.keyColumn, protected_columns: rule.protectedColumns, editable_columns: rule.editableColumns };
}
function setTemplateFile(e) { templateFile.value = e.target.files?.[0] || null; templateAnalysis.value = null; templateId.value = ""; selectedCells.value = []; selectedParagraphs.value = []; draftReady.value = false; }
async function analyzeTemplate() {
    if (!templateFile.value)
        return;
    templateBusy.value = true;
    error.value = "";
    try {
        const fd = new FormData();
        fd.append("file", templateFile.value);
        const { data } = await api.post("/templates/analyze", fd);
        templateId.value = data.template_id;
        templateAnalysis.value = data.analysis;
    }
    catch (e) {
        error.value = e?.response?.data?.detail || e.message;
    }
    finally {
        templateBusy.value = false;
    }
}
async function generateDraft() {
    if (!templateId.value)
        return;
    templateBusy.value = true;
    try {
        const { data } = await api.post(`/templates/${templateId.value}/manifest-draft`, {
            template_id: templateId.value, editable_cells: selectedCells.value, editable_paragraph_indexes: selectedParagraphs.value
        });
        draftReady.value = true;
        window.open(`http://127.0.0.1:8000/api/templates/${templateId.value}/manifest-draft`, "_blank");
    }
    catch (e) {
        error.value = e?.response?.data?.detail || e.message;
    }
    finally {
        templateBusy.value = false;
    }
}
async function compileVisualRules() {
    if (!templateAnalysis.value || !templateId.value)
        return;
    compileBusy.value = true;
    error.value = "";
    try {
        const sheets = templateAnalysis.value.sheets.map((sh) => {
            const cells = {};
            for (const key of selectedCells.value) {
                const parts = key.split("::");
                const sheetName = parts[0], coord = parts[1];
                if (sheetName === sh.name && key !== mixedCell.value)
                    cells[coord] = { type: "text", required: true, max_length: 120 };
            }
            const mixedCoord = mixedCell.value ? mixedCell.value.split("::")[1] : "";
            const mixed = mixedCell.value.startsWith(sh.name + "::") ? { cell: mixedCoord, fields: [{ prefix: mixedPrefix.value, suffix: mixedSuffix.value, field: mixedField.value, max_length: mixedMax.value }] } : undefined;
            return { name: sh.name, cells, ...(mixed ? { mixed_text: mixed } : {}) };
        });
        const { data } = await api.post(`/templates/${templateId.value}/compile`, { confirmed: true, source_sha256: templateAnalysis.value.sha256, sheets });
        compiledIndex.value = data;
        window.open(`http://127.0.0.1:8000${data.download_url}`, "_blank");
    }
    catch (e) {
        error.value = e?.response?.data?.detail || e.message;
    }
    finally {
        compileBusy.value = false;
    }
}
async function detectCompiledTemplate() {
    if (!templateId.value || !compiledIndex.value || !candidateForTemplate.value)
        return;
    detectBusy.value = true;
    error.value = "";
    try {
        const fd = new FormData();
        fd.append("candidate", candidateForTemplate.value);
        const { data } = await api.post(`/templates/${templateId.value}/detect`, fd);
        jobId.value = data.job_id;
        jobState.value = { status: "queued", progress: 0, message: "候选文件已提交" };
        report.value = null;
        startPolling();
    }
    catch (e) {
        error.value = e?.response?.data?.detail || e.message || "检测提交失败";
    }
    finally {
        detectBusy.value = false;
    }
}
async function compileWordRules() {
    if (!templateId.value || !templateAnalysis.value)
        return;
    compileBusy.value = true;
    error.value = "";
    try {
        const payload = { confirmed: true, source_sha256: templateAnalysis.value.sha256,
            boundary: { start_regex: `^${wordStart.value.replace(/[.*+?^${}()|[\\]\\\\]/g, "\\\\$&")}$`, end_regex: `^${wordEnd.value.replace(/[.*+?^${}()|[\\]\\\\]/g, "\\\\$&")}$` },
            editable_paragraphs: [{ source_relative_index: wordParaIndex.value, slots: wordSlots.value.filter(x => x.text.trim()).map(x => ({ ...x })) }],
            tables: wordTableRules.value.map(tableRulePayload), protected_parts: { header: true, footer: true, images: true } };
        const { data } = await api.post(`/templates/${templateId.value}/compile-word`, payload);
        wordManifestReady.value = true;
        window.open(`http://127.0.0.1:8000${data.download_url}`, "_blank");
    }
    catch (e) {
        error.value = e?.response?.data?.detail || e.message;
    }
    finally {
        compileBusy.value = false;
    }
}
async function detectWordCandidate() {
    if (!templateId.value || !wordManifestReady.value || !wordCandidate.value)
        return;
    detectBusy.value = true;
    error.value = "";
    try {
        const fd = new FormData();
        fd.append("candidate", wordCandidate.value);
        const { data } = await api.post(`/templates/${templateId.value}/detect-word`, fd);
        jobId.value = data.job_id;
        jobState.value = { status: "queued", progress: 0, message: "文档候选文件已提交" };
        report.value = null;
        startPolling();
    }
    catch (e) {
        error.value = e?.response?.data?.detail || e.message;
    }
    finally {
        detectBusy.value = false;
    }
}
const pairs = reactive([{ id: 1, document_id: "quotation-01", role: "报价文件", format: "xlsx" }]);
const busy = ref(false), error = ref(""), jobId = ref(""), jobState = ref(null), report = ref(null);
let timer;
function addPair() { pairs.push({ id: Date.now(), document_id: `document-${pairs.length + 1}`, role: "", format: "docx" }); }
function removePair(id) { if (pairs.length > 1) {
    const i = pairs.findIndex(x => x.id === id);
    if (i >= 0)
        pairs.splice(i, 1);
} }
function setFile(pair, key, event) {
    const target = event.target;
    pair[key] = target.files?.[0];
}
function uniqueName(file, index, kind) { const ext = file.name.includes(".") ? file.name.slice(file.name.lastIndexOf(".")) : ""; return `doc${index + 1}_${kind}${ext.toLowerCase()}`; }
const ready = computed(() => pairs.length > 0 && pairs.every(p => p.source && p.candidate && p.manifest && p.document_id.trim()));
async function submit() {
    error.value = "";
    report.value = null;
    if (!ready.value) {
        error.value = "请为每份文件选择原始模板、候选文件和对应的规则清单。";
        return;
    }
    busy.value = true;
    try {
        const fd = new FormData(), docs = [];
        pairs.forEach((p, i) => {
            const sourceName = uniqueName(p.source, i, "source"), candidateName = uniqueName(p.candidate, i, "candidate"), manifestName = uniqueName(p.manifest, i, "rules");
            docs.push({ document_id: p.document_id, role: p.role, format: p.format, source_name: sourceName, candidate_name: candidateName, native_manifest_name: manifestName });
            fd.append("files", p.source, sourceName);
            fd.append("files", p.candidate, candidateName);
            fd.append("files", p.manifest, manifestName);
        });
        fd.append("documents", JSON.stringify(docs));
        const { data } = await api.post("/jobs", fd, { headers: { "Content-Type": "multipart/form-data" } });
        jobId.value = data.job_id;
        await refresh();
        startPolling();
    }
    catch (e) {
        error.value = e?.response?.data?.detail || e.message || "提交失败";
    }
    finally {
        busy.value = false;
    }
}
async function refresh() {
    if (!jobId.value)
        return;
    try {
        const { data } = await api.get(`/jobs/${jobId.value}`);
        jobState.value = data;
        if (data.status === "completed") {
            const r = await api.get(`/jobs/${jobId.value}/report`);
            report.value = r.data;
            stopPolling();
        }
        if (data.status === "failed")
            stopPolling();
    }
    catch (e) {
        error.value = "获取任务状态失败";
    }
}
function startPolling() { stopPolling(); timer = window.setInterval(refresh, 1800); }
function stopPolling() { if (timer)
    window.clearInterval(timer); timer = undefined; }
async function openHtml() { if (jobId.value)
    window.open(`http://127.0.0.1:8000/api/jobs/${jobId.value}/report.html`, "_blank"); }
onUnmounted(stopPolling);
debugger; /* PartiallyEnd: #3632/scriptSetup.vue */
const __VLS_ctx = {};
let __VLS_components;
let __VLS_directives;
__VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
    ...{ class: "shell" },
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.header, __VLS_intrinsicElements.header)({
    ...{ class: "topbar" },
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
    ...{ class: "topbar-inner" },
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
    ...{ class: "brand" },
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
    ...{ class: "mark" },
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
__VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
__VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
__VLS_asFunctionalElement(__VLS_intrinsicElements.nav, __VLS_intrinsicElements.nav)({
    ...{ class: "main-nav" },
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.button, __VLS_intrinsicElements.button)({
    ...{ onClick: (...[$event]) => {
            __VLS_ctx.goView('home');
        } },
    ...{ class: "nav-item" },
    ...{ class: ({ active: __VLS_ctx.activeView === 'home' }) },
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.button, __VLS_intrinsicElements.button)({
    ...{ onClick: (...[$event]) => {
            __VLS_ctx.goView('compare');
        } },
    ...{ class: "nav-item" },
    ...{ class: ({ active: __VLS_ctx.activeView === 'compare' }) },
    disabled: (!__VLS_ctx.smartResult),
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.button, __VLS_intrinsicElements.button)({
    ...{ onClick: (...[$event]) => {
            __VLS_ctx.goView('risks');
        } },
    ...{ class: "nav-item" },
    ...{ class: ({ active: __VLS_ctx.activeView === 'risks' }) },
    disabled: (!__VLS_ctx.smartResult),
});
if (__VLS_ctx.smartResult?.summary?.critical) {
    __VLS_asFunctionalElement(__VLS_intrinsicElements.em, __VLS_intrinsicElements.em)({
        ...{ class: "crit" },
    });
    (__VLS_ctx.smartResult.summary.critical);
}
else if (__VLS_ctx.smartResult) {
    __VLS_asFunctionalElement(__VLS_intrinsicElements.em, __VLS_intrinsicElements.em)({
        ...{ class: "warn" },
    });
    (__VLS_ctx.smartResult.findings?.length || 0);
}
__VLS_asFunctionalElement(__VLS_intrinsicElements.button, __VLS_intrinsicElements.button)({
    ...{ onClick: (...[$event]) => {
            __VLS_ctx.goView('manual');
        } },
    ...{ class: "nav-item" },
    ...{ class: ({ active: __VLS_ctx.activeView === 'manual' }) },
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
    ...{ class: "engine-tag" },
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.i, __VLS_intrinsicElements.i)({});
__VLS_asFunctionalElement(__VLS_intrinsicElements.main, __VLS_intrinsicElements.main)({});
if (__VLS_ctx.activeView === 'home') {
    __VLS_asFunctionalElement(__VLS_intrinsicElements.section, __VLS_intrinsicElements.section)({
        ...{ class: "hero" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "hero-copy" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "eyebrow" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.h1, __VLS_intrinsicElements.h1)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "hero-notes" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.section, __VLS_intrinsicElements.section)({
        ...{ class: "smart-panel" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "smart-head" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.h2, __VLS_intrinsicElements.h2)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
    const __VLS_0 = {}.ElTag;
    /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
    // @ts-ignore
    const __VLS_1 = __VLS_asFunctionalComponent(__VLS_0, new __VLS_0({
        type: "primary",
        effect: "plain",
    }));
    const __VLS_2 = __VLS_1({
        type: "primary",
        effect: "plain",
    }, ...__VLS_functionalComponentArgsRest(__VLS_1));
    __VLS_3.slots.default;
    var __VLS_3;
    if (__VLS_ctx.smartError) {
        const __VLS_4 = {}.ElAlert;
        /** @type {[typeof __VLS_components.ElAlert, typeof __VLS_components.elAlert, ]} */ ;
        // @ts-ignore
        const __VLS_5 = __VLS_asFunctionalComponent(__VLS_4, new __VLS_4({
            ...{ 'onClose': {} },
            title: (__VLS_ctx.smartError),
            type: "error",
            showIcon: true,
            closable: (true),
        }));
        const __VLS_6 = __VLS_5({
            ...{ 'onClose': {} },
            title: (__VLS_ctx.smartError),
            type: "error",
            showIcon: true,
            closable: (true),
        }, ...__VLS_functionalComponentArgsRest(__VLS_5));
        let __VLS_8;
        let __VLS_9;
        let __VLS_10;
        const __VLS_11 = {
            onClose: (...[$event]) => {
                if (!(__VLS_ctx.activeView === 'home'))
                    return;
                if (!(__VLS_ctx.smartError))
                    return;
                __VLS_ctx.smartError = '';
            }
        };
        var __VLS_7;
    }
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "smart-uploads" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.label, __VLS_intrinsicElements.label)({
        ...{ onDragover: (...[$event]) => {
                if (!(__VLS_ctx.activeView === 'home'))
                    return;
                __VLS_ctx.smartDrag = 'tender';
            } },
        ...{ onDragleave: (...[$event]) => {
                if (!(__VLS_ctx.activeView === 'home'))
                    return;
                __VLS_ctx.smartDrag = '';
            } },
        ...{ onDrop: (...[$event]) => {
                if (!(__VLS_ctx.activeView === 'home'))
                    return;
                __VLS_ctx.dropFile('tender', $event);
            } },
        ...{ class: "smart-drop" },
        ...{ class: ({ active: __VLS_ctx.smartDrag === 'tender', filled: !!__VLS_ctx.smartTender }) },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
        ...{ class: "drop-badge" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
    (__VLS_ctx.smartTender ? __VLS_ctx.smartTender.name : "含“投标/响应文件格式”章节的 DOCX 文件");
    __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
        ...{ class: "drop-action" },
    });
    (__VLS_ctx.smartTender ? "点击更换文件" : "选择或拖拽文件到此处");
    __VLS_asFunctionalElement(__VLS_intrinsicElements.input)({
        ...{ onChange: (...[$event]) => {
                if (!(__VLS_ctx.activeView === 'home'))
                    return;
                __VLS_ctx.pickFile('tender', $event);
            } },
        type: "file",
        accept: ".docx",
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "smart-vs" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.label, __VLS_intrinsicElements.label)({
        ...{ onDragover: (...[$event]) => {
                if (!(__VLS_ctx.activeView === 'home'))
                    return;
                __VLS_ctx.smartDrag = 'bid';
            } },
        ...{ onDragleave: (...[$event]) => {
                if (!(__VLS_ctx.activeView === 'home'))
                    return;
                __VLS_ctx.smartDrag = '';
            } },
        ...{ onDrop: (...[$event]) => {
                if (!(__VLS_ctx.activeView === 'home'))
                    return;
                __VLS_ctx.dropFile('bid', $event);
            } },
        ...{ class: "smart-drop" },
        ...{ class: ({ active: __VLS_ctx.smartDrag === 'bid', filled: !!__VLS_ctx.smartBid }) },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
        ...{ class: "drop-badge" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
    (__VLS_ctx.smartBid ? __VLS_ctx.smartBid.name : "已填写完成的 DOCX 投标文件");
    __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
        ...{ class: "drop-action" },
    });
    (__VLS_ctx.smartBid ? "点击更换文件" : "选择或拖拽文件到此处");
    __VLS_asFunctionalElement(__VLS_intrinsicElements.input)({
        ...{ onChange: (...[$event]) => {
                if (!(__VLS_ctx.activeView === 'home'))
                    return;
                __VLS_ctx.pickFile('bid', $event);
            } },
        type: "file",
        accept: ".docx",
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "smart-actions" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "hint" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "smart-buttons" },
    });
    if (__VLS_ctx.smartTender || __VLS_ctx.smartBid || __VLS_ctx.smartResult) {
        const __VLS_12 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_13 = __VLS_asFunctionalComponent(__VLS_12, new __VLS_12({
            ...{ 'onClick': {} },
            plain: true,
        }));
        const __VLS_14 = __VLS_13({
            ...{ 'onClick': {} },
            plain: true,
        }, ...__VLS_functionalComponentArgsRest(__VLS_13));
        let __VLS_16;
        let __VLS_17;
        let __VLS_18;
        const __VLS_19 = {
            onClick: (__VLS_ctx.resetSmart)
        };
        __VLS_15.slots.default;
        var __VLS_15;
    }
    const __VLS_20 = {}.ElButton;
    /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
    // @ts-ignore
    const __VLS_21 = __VLS_asFunctionalComponent(__VLS_20, new __VLS_20({
        ...{ 'onClick': {} },
        type: "primary",
        size: "large",
        loading: (__VLS_ctx.smartBusy),
        disabled: (!__VLS_ctx.smartReady),
    }));
    const __VLS_22 = __VLS_21({
        ...{ 'onClick': {} },
        type: "primary",
        size: "large",
        loading: (__VLS_ctx.smartBusy),
        disabled: (!__VLS_ctx.smartReady),
    }, ...__VLS_functionalComponentArgsRest(__VLS_21));
    let __VLS_24;
    let __VLS_25;
    let __VLS_26;
    const __VLS_27 = {
        onClick: (__VLS_ctx.startSmartDetect)
    };
    __VLS_23.slots.default;
    (__VLS_ctx.smartBusy ? "正在智能比对…" : "开始智能检测");
    var __VLS_23;
    if (__VLS_ctx.smartBusy) {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "smart-loading" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "scan-bar" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.i, __VLS_intrinsicElements.i)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
    }
    if (__VLS_ctx.smartResult) {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "result-shortcut" },
            ...{ class: (__VLS_ctx.smartResult.status) },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
        (__VLS_ctx.statusMeta[__VLS_ctx.smartResult.status]?.label || __VLS_ctx.cnStatus(__VLS_ctx.smartResult.status));
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
        (__VLS_ctx.smartSummary.critical);
        (__VLS_ctx.smartSummary.manual_review);
        (__VLS_ctx.smartSummary.extra_sections);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "smart-buttons" },
        });
        const __VLS_28 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_29 = __VLS_asFunctionalComponent(__VLS_28, new __VLS_28({
            ...{ 'onClick': {} },
        }));
        const __VLS_30 = __VLS_29({
            ...{ 'onClick': {} },
        }, ...__VLS_functionalComponentArgsRest(__VLS_29));
        let __VLS_32;
        let __VLS_33;
        let __VLS_34;
        const __VLS_35 = {
            onClick: (...[$event]) => {
                if (!(__VLS_ctx.activeView === 'home'))
                    return;
                if (!(__VLS_ctx.smartResult))
                    return;
                __VLS_ctx.goView('compare');
            }
        };
        __VLS_31.slots.default;
        var __VLS_31;
        const __VLS_36 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_37 = __VLS_asFunctionalComponent(__VLS_36, new __VLS_36({
            ...{ 'onClick': {} },
            type: "primary",
        }));
        const __VLS_38 = __VLS_37({
            ...{ 'onClick': {} },
            type: "primary",
        }, ...__VLS_functionalComponentArgsRest(__VLS_37));
        let __VLS_40;
        let __VLS_41;
        let __VLS_42;
        const __VLS_43 = {
            onClick: (...[$event]) => {
                if (!(__VLS_ctx.activeView === 'home'))
                    return;
                if (!(__VLS_ctx.smartResult))
                    return;
                __VLS_ctx.goView('risks');
            }
        };
        __VLS_39.slots.default;
        var __VLS_39;
    }
}
else if (__VLS_ctx.activeView === 'compare') {
    if (__VLS_ctx.smartResult) {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.section, __VLS_intrinsicElements.section)({
            id: "smart-result",
            ...{ class: "smart-result" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "result-banner" },
            ...{ class: (__VLS_ctx.smartResult.status) },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "eyebrow" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.h2, __VLS_intrinsicElements.h2)({});
        (__VLS_ctx.statusMeta[__VLS_ctx.smartResult.status]?.label || __VLS_ctx.cnStatus(__VLS_ctx.smartResult.status));
        __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
        (__VLS_ctx.statusMeta[__VLS_ctx.smartResult.status]?.hint);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "file-line" },
        });
        (__VLS_ctx.smartResult.tender_file);
        (__VLS_ctx.smartResult.bid_file);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "smart-buttons" },
        });
        const __VLS_44 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_45 = __VLS_asFunctionalComponent(__VLS_44, new __VLS_44({
            ...{ 'onClick': {} },
            type: "primary",
            plain: true,
        }));
        const __VLS_46 = __VLS_45({
            ...{ 'onClick': {} },
            type: "primary",
            plain: true,
        }, ...__VLS_functionalComponentArgsRest(__VLS_45));
        let __VLS_48;
        let __VLS_49;
        let __VLS_50;
        const __VLS_51 = {
            onClick: (__VLS_ctx.openSmartHtml)
        };
        __VLS_47.slots.default;
        var __VLS_47;
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "smart-cards" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.strong, __VLS_intrinsicElements.strong)({});
        (__VLS_ctx.smartSummary.template_sections);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.strong, __VLS_intrinsicElements.strong)({});
        (__VLS_ctx.smartSummary.matched_sections);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.strong, __VLS_intrinsicElements.strong)({});
        (__VLS_ctx.smartSummary.fill_count);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "crit" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.strong, __VLS_intrinsicElements.strong)({});
        (__VLS_ctx.smartSummary.critical);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "warn" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.strong, __VLS_intrinsicElements.strong)({});
        (__VLS_ctx.smartSummary.manual_review);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.strong, __VLS_intrinsicElements.strong)({});
        (__VLS_ctx.smartSummary.extra_sections);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "auto-info" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
        (__VLS_ctx.smartResult.format_chapter?.heading);
        (__VLS_ctx.smartResult.format_chapter?.paragraph_start);
        (__VLS_ctx.smartResult.format_chapter?.section_count);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.section, __VLS_intrinsicElements.section)({
            ...{ class: "preview-panel" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "preview-head" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.h3, __VLS_intrinsicElements.h3)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "preview-tools" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
            ...{ class: "seg-legend" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.i, __VLS_intrinsicElements.i)({
            ...{ class: "seg-swatch fill" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
            ...{ class: "seg-legend" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.i, __VLS_intrinsicElements.i)({
            ...{ class: "seg-swatch bad" },
        });
        const __VLS_52 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_53 = __VLS_asFunctionalComponent(__VLS_52, new __VLS_52({
            ...{ 'onClick': {} },
            plain: true,
            size: "small",
        }));
        const __VLS_54 = __VLS_53({
            ...{ 'onClick': {} },
            plain: true,
            size: "small",
        }, ...__VLS_functionalComponentArgsRest(__VLS_53));
        let __VLS_56;
        let __VLS_57;
        let __VLS_58;
        const __VLS_59 = {
            onClick: (__VLS_ctx.scrollAlignedTop)
        };
        __VLS_55.slots.default;
        var __VLS_55;
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ref: "alignedScroll",
            ...{ class: "aligned-scroll" },
        });
        /** @type {typeof __VLS_ctx.alignedScroll} */ ;
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "aligned-header" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
        for (const [sec] of __VLS_getVForSourceType((__VLS_ctx.alignedSections))) {
            ('al-' + sec.id);
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "aligned-sec-title" },
                ...{ class: (sec.status) },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
            (String(sec.index).padStart(2, "0"));
            (sec.title);
            const __VLS_60 = {}.ElTag;
            /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
            // @ts-ignore
            const __VLS_61 = __VLS_asFunctionalComponent(__VLS_60, new __VLS_60({
                size: "small",
                type: (__VLS_ctx.secStatusType[sec.status]),
            }));
            const __VLS_62 = __VLS_61({
                size: "small",
                type: (__VLS_ctx.secStatusType[sec.status]),
            }, ...__VLS_functionalComponentArgsRest(__VLS_61));
            __VLS_63.slots.default;
            (sec.status_label);
            var __VLS_63;
            for (const [r, ri] of __VLS_getVForSourceType((sec.rows))) {
                (sec.id + '-' + ri);
                if (r.type === 'pair') {
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-row" },
                        ...{ class: (__VLS_ctx.rowClass(r)) },
                    });
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-cell t" },
                    });
                    if (r.t_parts) {
                        for (const [p, pi] of __VLS_getVForSourceType((r.t_parts))) {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                                key: (pi),
                                ...{ class: ('seg seg-' + p.kind) },
                            });
                            (p.text);
                        }
                    }
                    else {
                        (r.t);
                    }
                    if (r.t_images?.length) {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                            ...{ class: "aligned-imgs" },
                        });
                        for (const [u, ii] of __VLS_getVForSourceType((r.t_images))) {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.img)({
                                key: (ii),
                                src: (__VLS_ctx.assetUrl(u)),
                                loading: "lazy",
                            });
                        }
                    }
                    if (r.note) {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
                        (r.note);
                    }
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-cell b" },
                    });
                    if (r.b_parts) {
                        for (const [p, pi] of __VLS_getVForSourceType((r.b_parts))) {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                                key: (pi),
                                ...{ class: ('seg seg-' + p.kind) },
                            });
                            (p.text);
                        }
                    }
                    else {
                        (r.b);
                    }
                    if (r.b_images?.length) {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                            ...{ class: "aligned-imgs" },
                        });
                        for (const [u, ii] of __VLS_getVForSourceType((r.b_images))) {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.img)({
                                key: (ii),
                                src: (__VLS_ctx.assetUrl(u)),
                                loading: "lazy",
                            });
                        }
                    }
                    if (r.note) {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
                        (r.note);
                    }
                }
                else if (r.type === 'added') {
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-row row-added" },
                    });
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-cell t empty" },
                    });
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-cell b" },
                    });
                    (r.b);
                }
                else if (r.type === 'missing') {
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-row row-missing" },
                    });
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-cell t" },
                    });
                    (r.t);
                    if (r.note) {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
                        (r.note);
                    }
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-cell b empty" },
                    });
                }
                else if (r.type === 'image_pair' || r.type === 'image_added' || r.type === 'image_missing') {
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-row" },
                        ...{ class: (__VLS_ctx.rowClass(r)) },
                    });
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-cell t" },
                    });
                    if (r.t_images?.length) {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                            ...{ class: "aligned-imgs" },
                        });
                        for (const [u, ii] of __VLS_getVForSourceType((r.t_images))) {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.img)({
                                key: (ii),
                                src: (__VLS_ctx.assetUrl(u)),
                                loading: "lazy",
                            });
                        }
                    }
                    else {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                            ...{ class: "empty" },
                        });
                    }
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-cell b" },
                    });
                    if (r.b_images?.length) {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                            ...{ class: "aligned-imgs" },
                        });
                        for (const [u, ii] of __VLS_getVForSourceType((r.b_images))) {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.img)({
                                key: (ii),
                                src: (__VLS_ctx.assetUrl(u)),
                                loading: "lazy",
                            });
                        }
                    }
                    else {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                            ...{ class: "empty" },
                        });
                    }
                    if (r.note) {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
                        (r.note);
                    }
                }
                else if (r.type.startsWith('table_')) {
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-row" },
                        ...{ class: (__VLS_ctx.rowClass(r)) },
                    });
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-cell t" },
                    });
                    if (r.type !== 'table_added') {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.table, __VLS_intrinsicElements.table)({
                            ...{ class: "mini-tbl" },
                        });
                        for (const [row, x] of __VLS_getVForSourceType((r.t))) {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.tr, __VLS_intrinsicElements.tr)({
                                key: (x),
                            });
                            for (const [c, y] of __VLS_getVForSourceType((row))) {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.td, __VLS_intrinsicElements.td)({
                                    key: (y),
                                });
                                (c);
                            }
                        }
                    }
                    else {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                            ...{ class: "empty" },
                        });
                    }
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-cell b" },
                    });
                    if (r.type !== 'table_missing') {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.table, __VLS_intrinsicElements.table)({
                            ...{ class: "mini-tbl" },
                        });
                        for (const [row, x] of __VLS_getVForSourceType((r.b))) {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.tr, __VLS_intrinsicElements.tr)({
                                key: (x),
                            });
                            for (const [c, y] of __VLS_getVForSourceType((row))) {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.td, __VLS_intrinsicElements.td)({
                                    key: (y),
                                });
                                (c);
                            }
                        }
                    }
                    else {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                            ...{ class: "empty" },
                        });
                    }
                }
            }
        }
    }
    else {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "empty-view" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
        const __VLS_64 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_65 = __VLS_asFunctionalComponent(__VLS_64, new __VLS_64({
            ...{ 'onClick': {} },
            type: "primary",
        }));
        const __VLS_66 = __VLS_65({
            ...{ 'onClick': {} },
            type: "primary",
        }, ...__VLS_functionalComponentArgsRest(__VLS_65));
        let __VLS_68;
        let __VLS_69;
        let __VLS_70;
        const __VLS_71 = {
            onClick: (...[$event]) => {
                if (!!(__VLS_ctx.activeView === 'home'))
                    return;
                if (!(__VLS_ctx.activeView === 'compare'))
                    return;
                if (!!(__VLS_ctx.smartResult))
                    return;
                __VLS_ctx.goView('home');
            }
        };
        __VLS_67.slots.default;
        var __VLS_67;
    }
}
else if (__VLS_ctx.activeView === 'risks') {
    if (__VLS_ctx.smartResult) {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.section, __VLS_intrinsicElements.section)({
            ...{ class: "view-page" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "view-head" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "eyebrow" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.h2, __VLS_intrinsicElements.h2)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "smart-buttons" },
        });
        const __VLS_72 = {}.ElTag;
        /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
        // @ts-ignore
        const __VLS_73 = __VLS_asFunctionalComponent(__VLS_72, new __VLS_72({
            type: (__VLS_ctx.statusMeta[__VLS_ctx.smartResult.status]?.type),
            size: "large",
            effect: "dark",
        }));
        const __VLS_74 = __VLS_73({
            type: (__VLS_ctx.statusMeta[__VLS_ctx.smartResult.status]?.type),
            size: "large",
            effect: "dark",
        }, ...__VLS_functionalComponentArgsRest(__VLS_73));
        __VLS_75.slots.default;
        (__VLS_ctx.statusMeta[__VLS_ctx.smartResult.status]?.label || __VLS_ctx.cnStatus(__VLS_ctx.smartResult.status));
        var __VLS_75;
        const __VLS_76 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_77 = __VLS_asFunctionalComponent(__VLS_76, new __VLS_76({
            ...{ 'onClick': {} },
            plain: true,
        }));
        const __VLS_78 = __VLS_77({
            ...{ 'onClick': {} },
            plain: true,
        }, ...__VLS_functionalComponentArgsRest(__VLS_77));
        let __VLS_80;
        let __VLS_81;
        let __VLS_82;
        const __VLS_83 = {
            onClick: (...[$event]) => {
                if (!!(__VLS_ctx.activeView === 'home'))
                    return;
                if (!!(__VLS_ctx.activeView === 'compare'))
                    return;
                if (!(__VLS_ctx.activeView === 'risks'))
                    return;
                if (!(__VLS_ctx.smartResult))
                    return;
                __VLS_ctx.goView('compare');
            }
        };
        __VLS_79.slots.default;
        var __VLS_79;
        const __VLS_84 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_85 = __VLS_asFunctionalComponent(__VLS_84, new __VLS_84({
            ...{ 'onClick': {} },
            type: "primary",
            plain: true,
        }));
        const __VLS_86 = __VLS_85({
            ...{ 'onClick': {} },
            type: "primary",
            plain: true,
        }, ...__VLS_functionalComponentArgsRest(__VLS_85));
        let __VLS_88;
        let __VLS_89;
        let __VLS_90;
        const __VLS_91 = {
            onClick: (__VLS_ctx.openSmartHtml)
        };
        __VLS_87.slots.default;
        var __VLS_87;
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "smart-grid" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.aside, __VLS_intrinsicElements.aside)({
            ...{ class: "risk-side" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.h3, __VLS_intrinsicElements.h3)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
        (__VLS_ctx.smartResult.findings.length);
        if (!__VLS_ctx.smartResult.findings.length) {
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "clean" },
            });
        }
        for (const [f, j] of __VLS_getVForSourceType((__VLS_ctx.smartResult.findings))) {
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ onClick: (...[$event]) => {
                        if (!!(__VLS_ctx.activeView === 'home'))
                            return;
                        if (!!(__VLS_ctx.activeView === 'compare'))
                            return;
                        if (!(__VLS_ctx.activeView === 'risks'))
                            return;
                        if (!(__VLS_ctx.smartResult))
                            return;
                        __VLS_ctx.gotoSection(f.section_id);
                    } },
                key: (j),
                ...{ class: "risk-item" },
                ...{ class: (f.severity) },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "risk-top" },
            });
            const __VLS_92 = {}.ElTag;
            /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
            // @ts-ignore
            const __VLS_93 = __VLS_asFunctionalComponent(__VLS_92, new __VLS_92({
                size: "small",
                type: (__VLS_ctx.sevType[f.severity]),
            }));
            const __VLS_94 = __VLS_93({
                size: "small",
                type: (__VLS_ctx.sevType[f.severity]),
            }, ...__VLS_functionalComponentArgsRest(__VLS_93));
            __VLS_95.slots.default;
            (__VLS_ctx.sevLabel[f.severity] || __VLS_ctx.cnStatus(f.severity));
            var __VLS_95;
            __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
            (f.section_title);
            __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
            (f.message);
            __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
            (f.section_index);
            (__VLS_ctx.ruleText(f.rule_id));
        }
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "diff-main" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "filter-bar" },
        });
        for (const [ft] of __VLS_getVForSourceType((__VLS_ctx.filters))) {
            __VLS_asFunctionalElement(__VLS_intrinsicElements.button, __VLS_intrinsicElements.button)({
                ...{ onClick: (...[$event]) => {
                        if (!!(__VLS_ctx.activeView === 'home'))
                            return;
                        if (!!(__VLS_ctx.activeView === 'compare'))
                            return;
                        if (!(__VLS_ctx.activeView === 'risks'))
                            return;
                        if (!(__VLS_ctx.smartResult))
                            return;
                        __VLS_ctx.sectionFilter = ft.key;
                    } },
                key: (ft.key),
                ...{ class: ({ active: __VLS_ctx.sectionFilter === ft.key }) },
            });
            (ft.label);
            __VLS_asFunctionalElement(__VLS_intrinsicElements.em, __VLS_intrinsicElements.em)({});
            (__VLS_ctx.filterCounts[ft.key] || 0);
        }
        if (!__VLS_ctx.filteredSections.length) {
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "empty-filter" },
            });
        }
        for (const [sec] of __VLS_getVForSourceType((__VLS_ctx.filteredSections))) {
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                key: (sec.id),
                id: ('smart-' + sec.id),
                ...{ class: "sec-card" },
                ...{ class: ([sec.status, { open: __VLS_ctx.expanded[sec.id] }]) },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ onClick: (...[$event]) => {
                        if (!!(__VLS_ctx.activeView === 'home'))
                            return;
                        if (!!(__VLS_ctx.activeView === 'compare'))
                            return;
                        if (!(__VLS_ctx.activeView === 'risks'))
                            return;
                        if (!(__VLS_ctx.smartResult))
                            return;
                        __VLS_ctx.toggleSection(sec.id);
                    } },
                ...{ class: "sec-head" },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "sec-title" },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                ...{ class: "sec-index" },
            });
            (String(sec.index).padStart(2, "0"));
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
            __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
            (sec.title);
            if (sec.bid_title && sec.bid_title !== sec.template_title) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
                (sec.bid_title);
            }
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "sec-meta" },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                ...{ class: "mini" },
            });
            (sec.template_blocks);
            (sec.bid_blocks);
            __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                ...{ class: "mini" },
            });
            (sec.fill_count);
            if (sec.images.bid !== sec.images.template) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                    ...{ class: "mini" },
                });
                (sec.images.template);
                (sec.images.bid);
            }
            const __VLS_96 = {}.ElTag;
            /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
            // @ts-ignore
            const __VLS_97 = __VLS_asFunctionalComponent(__VLS_96, new __VLS_96({
                type: (__VLS_ctx.secStatusType[sec.status]),
                size: "small",
            }));
            const __VLS_98 = __VLS_97({
                type: (__VLS_ctx.secStatusType[sec.status]),
                size: "small",
            }, ...__VLS_functionalComponentArgsRest(__VLS_97));
            __VLS_99.slots.default;
            (sec.status_label);
            var __VLS_99;
            __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                ...{ class: "chev" },
            });
            (__VLS_ctx.expanded[sec.id] ? "▾" : "▸");
            if (__VLS_ctx.expanded[sec.id]) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                    ...{ class: "sec-body" },
                });
                for (const [f, j] of __VLS_getVForSourceType((sec.findings))) {
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        key: (j),
                        ...{ class: "sec-finding" },
                        ...{ class: (f.severity) },
                    });
                    const __VLS_100 = {}.ElTag;
                    /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
                    // @ts-ignore
                    const __VLS_101 = __VLS_asFunctionalComponent(__VLS_100, new __VLS_100({
                        size: "small",
                        type: (__VLS_ctx.sevType[f.severity]),
                    }));
                    const __VLS_102 = __VLS_101({
                        size: "small",
                        type: (__VLS_ctx.sevType[f.severity]),
                    }, ...__VLS_functionalComponentArgsRest(__VLS_101));
                    __VLS_103.slots.default;
                    (__VLS_ctx.sevLabel[f.severity] || __VLS_ctx.cnStatus(f.severity));
                    var __VLS_103;
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
                    (f.message);
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.code, __VLS_intrinsicElements.code)({});
                    (__VLS_ctx.ruleText(f.rule_id));
                }
                if (sec.rows.length) {
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "diff-table" },
                    });
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "diff-head" },
                    });
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
                    for (const [r, ri] of __VLS_getVForSourceType((sec.rows))) {
                        (ri);
                        if (r.type === 'pair') {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "diff-row" },
                                ...{ class: (__VLS_ctx.rowClass(r)) },
                            });
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "cell t" },
                            });
                            (r.t);
                            if (r.t_images?.length) {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                    ...{ class: "aligned-imgs" },
                                });
                                for (const [u, ii] of __VLS_getVForSourceType((r.t_images))) {
                                    __VLS_asFunctionalElement(__VLS_intrinsicElements.img)({
                                        key: (ii),
                                        src: (__VLS_ctx.assetUrl(u)),
                                        loading: "lazy",
                                    });
                                }
                            }
                            if (r.note) {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
                                (r.note);
                            }
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "cell b" },
                            });
                            (r.b);
                            if (r.b_images?.length) {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                    ...{ class: "aligned-imgs" },
                                });
                                for (const [u, ii] of __VLS_getVForSourceType((r.b_images))) {
                                    __VLS_asFunctionalElement(__VLS_intrinsicElements.img)({
                                        key: (ii),
                                        src: (__VLS_ctx.assetUrl(u)),
                                        loading: "lazy",
                                    });
                                }
                            }
                            if (r.note) {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
                                (r.note);
                            }
                        }
                        else if (r.type === 'added') {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "diff-row row-added" },
                            });
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "cell t empty" },
                            });
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "cell b" },
                            });
                            (r.b);
                        }
                        else if (r.type === 'missing') {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "diff-row row-missing" },
                            });
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "cell t" },
                            });
                            (r.t);
                            if (r.note) {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
                                (r.note);
                            }
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "cell b empty" },
                            });
                        }
                        else if (r.type === 'image_pair' || r.type === 'image_added' || r.type === 'image_missing') {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "diff-row" },
                                ...{ class: (__VLS_ctx.rowClass(r)) },
                            });
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "cell t" },
                            });
                            if (r.t_images?.length) {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                    ...{ class: "aligned-imgs" },
                                });
                                for (const [u, ii] of __VLS_getVForSourceType((r.t_images))) {
                                    __VLS_asFunctionalElement(__VLS_intrinsicElements.img)({
                                        key: (ii),
                                        src: (__VLS_ctx.assetUrl(u)),
                                        loading: "lazy",
                                    });
                                }
                            }
                            else {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                                    ...{ class: "empty" },
                                });
                            }
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "cell b" },
                            });
                            if (r.b_images?.length) {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                    ...{ class: "aligned-imgs" },
                                });
                                for (const [u, ii] of __VLS_getVForSourceType((r.b_images))) {
                                    __VLS_asFunctionalElement(__VLS_intrinsicElements.img)({
                                        key: (ii),
                                        src: (__VLS_ctx.assetUrl(u)),
                                        loading: "lazy",
                                    });
                                }
                            }
                            else {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                                    ...{ class: "empty" },
                                });
                            }
                        }
                        else if (r.type.startsWith('table_')) {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "diff-row" },
                                ...{ class: (__VLS_ctx.rowClass(r)) },
                            });
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "cell t" },
                            });
                            if (r.type !== 'table_added') {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.table, __VLS_intrinsicElements.table)({
                                    ...{ class: "mini-tbl" },
                                });
                                for (const [row, x] of __VLS_getVForSourceType((r.t))) {
                                    __VLS_asFunctionalElement(__VLS_intrinsicElements.tr, __VLS_intrinsicElements.tr)({
                                        key: (x),
                                    });
                                    for (const [c, y] of __VLS_getVForSourceType((row))) {
                                        __VLS_asFunctionalElement(__VLS_intrinsicElements.td, __VLS_intrinsicElements.td)({
                                            key: (y),
                                        });
                                        (c);
                                    }
                                }
                            }
                            else {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                                    ...{ class: "empty" },
                                });
                            }
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "cell b" },
                            });
                            if (r.type !== 'table_missing') {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.table, __VLS_intrinsicElements.table)({
                                    ...{ class: "mini-tbl" },
                                });
                                for (const [row, x] of __VLS_getVForSourceType((r.b))) {
                                    __VLS_asFunctionalElement(__VLS_intrinsicElements.tr, __VLS_intrinsicElements.tr)({
                                        key: (x),
                                    });
                                    for (const [c, y] of __VLS_getVForSourceType((row))) {
                                        __VLS_asFunctionalElement(__VLS_intrinsicElements.td, __VLS_intrinsicElements.td)({
                                            key: (y),
                                        });
                                        (c);
                                    }
                                }
                            }
                            else {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                                    ...{ class: "empty" },
                                });
                            }
                        }
                    }
                }
                else {
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "clean" },
                    });
                }
            }
        }
    }
    else {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "empty-view" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
        const __VLS_104 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_105 = __VLS_asFunctionalComponent(__VLS_104, new __VLS_104({
            ...{ 'onClick': {} },
            type: "primary",
        }));
        const __VLS_106 = __VLS_105({
            ...{ 'onClick': {} },
            type: "primary",
        }, ...__VLS_functionalComponentArgsRest(__VLS_105));
        let __VLS_108;
        let __VLS_109;
        let __VLS_110;
        const __VLS_111 = {
            onClick: (...[$event]) => {
                if (!!(__VLS_ctx.activeView === 'home'))
                    return;
                if (!!(__VLS_ctx.activeView === 'compare'))
                    return;
                if (!(__VLS_ctx.activeView === 'risks'))
                    return;
                if (!!(__VLS_ctx.smartResult))
                    return;
                __VLS_ctx.goView('home');
            }
        };
        __VLS_107.slots.default;
        var __VLS_107;
    }
}
else if (__VLS_ctx.activeView === 'manual') {
    __VLS_asFunctionalElement(__VLS_intrinsicElements.section, __VLS_intrinsicElements.section)({
        ...{ class: "manual-view" },
    });
    if (__VLS_ctx.error) {
        const __VLS_112 = {}.ElAlert;
        /** @type {[typeof __VLS_components.ElAlert, typeof __VLS_components.elAlert, ]} */ ;
        // @ts-ignore
        const __VLS_113 = __VLS_asFunctionalComponent(__VLS_112, new __VLS_112({
            ...{ 'onClose': {} },
            title: (__VLS_ctx.error),
            type: "error",
            showIcon: true,
            closable: (true),
        }));
        const __VLS_114 = __VLS_113({
            ...{ 'onClose': {} },
            title: (__VLS_ctx.error),
            type: "error",
            showIcon: true,
            closable: (true),
        }, ...__VLS_functionalComponentArgsRest(__VLS_113));
        let __VLS_116;
        let __VLS_117;
        let __VLS_118;
        const __VLS_119 = {
            onClose: (...[$event]) => {
                if (!!(__VLS_ctx.activeView === 'home'))
                    return;
                if (!!(__VLS_ctx.activeView === 'compare'))
                    return;
                if (!!(__VLS_ctx.activeView === 'risks'))
                    return;
                if (!(__VLS_ctx.activeView === 'manual'))
                    return;
                if (!(__VLS_ctx.error))
                    return;
                __VLS_ctx.error = '';
            }
        };
        var __VLS_115;
    }
    __VLS_asFunctionalElement(__VLS_intrinsicElements.section, __VLS_intrinsicElements.section)({
        ...{ class: "panel" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "section-head" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
        ...{ class: "step" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.h2, __VLS_intrinsicElements.h2)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
    const __VLS_120 = {}.ElTag;
    /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
    // @ts-ignore
    const __VLS_121 = __VLS_asFunctionalComponent(__VLS_120, new __VLS_120({
        type: "warning",
    }));
    const __VLS_122 = __VLS_121({
        type: "warning",
    }, ...__VLS_functionalComponentArgsRest(__VLS_121));
    __VLS_123.slots.default;
    var __VLS_123;
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "template-tools" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.input)({
        ...{ onChange: (__VLS_ctx.setTemplateFile) },
        type: "file",
        accept: ".docx,.xlsx",
    });
    const __VLS_124 = {}.ElButton;
    /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
    // @ts-ignore
    const __VLS_125 = __VLS_asFunctionalComponent(__VLS_124, new __VLS_124({
        ...{ 'onClick': {} },
        type: "primary",
        loading: (__VLS_ctx.templateBusy),
        disabled: (!__VLS_ctx.templateFile),
    }));
    const __VLS_126 = __VLS_125({
        ...{ 'onClick': {} },
        type: "primary",
        loading: (__VLS_ctx.templateBusy),
        disabled: (!__VLS_ctx.templateFile),
    }, ...__VLS_functionalComponentArgsRest(__VLS_125));
    let __VLS_128;
    let __VLS_129;
    let __VLS_130;
    const __VLS_131 = {
        onClick: (__VLS_ctx.analyzeTemplate)
    };
    __VLS_127.slots.default;
    var __VLS_127;
    if (__VLS_ctx.templateAnalysis) {
        const __VLS_132 = {}.ElAlert;
        /** @type {[typeof __VLS_components.ElAlert, typeof __VLS_components.elAlert, ]} */ ;
        // @ts-ignore
        const __VLS_133 = __VLS_asFunctionalComponent(__VLS_132, new __VLS_132({
            title: "系统只提供结构分析与授权建议。请逐项确认，未勾选对象默认保护；公式单元格不可授权。",
            type: "warning",
            closable: (false),
            showIcon: true,
        }));
        const __VLS_134 = __VLS_133({
            title: "系统只提供结构分析与授权建议。请逐项确认，未勾选对象默认保护；公式单元格不可授权。",
            type: "warning",
            closable: (false),
            showIcon: true,
        }, ...__VLS_functionalComponentArgsRest(__VLS_133));
        if (__VLS_ctx.templateAnalysis.format === 'xlsx') {
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
            __VLS_asFunctionalElement(__VLS_intrinsicElements.h3, __VLS_intrinsicElements.h3)({});
            for (const [sheet] of __VLS_getVForSourceType((__VLS_ctx.templateAnalysis.sheets))) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                    key: (sheet.name),
                    ...{ class: "analysis-block" },
                });
                __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
                (sheet.name);
                __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                    ...{ class: "hint" },
                });
                (sheet.max_row);
                (sheet.max_column);
                (sheet.images_count);
                const __VLS_136 = {}.ElCheckboxGroup;
                /** @type {[typeof __VLS_components.ElCheckboxGroup, typeof __VLS_components.elCheckboxGroup, typeof __VLS_components.ElCheckboxGroup, typeof __VLS_components.elCheckboxGroup, ]} */ ;
                // @ts-ignore
                const __VLS_137 = __VLS_asFunctionalComponent(__VLS_136, new __VLS_136({
                    modelValue: (__VLS_ctx.selectedCells),
                }));
                const __VLS_138 = __VLS_137({
                    modelValue: (__VLS_ctx.selectedCells),
                }, ...__VLS_functionalComponentArgsRest(__VLS_137));
                __VLS_139.slots.default;
                for (const [cell] of __VLS_getVForSourceType((sheet.cells))) {
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        key: (sheet.name + cell.coordinate),
                        ...{ class: "object-row" },
                    });
                    const __VLS_140 = {}.ElCheckbox;
                    /** @type {[typeof __VLS_components.ElCheckbox, typeof __VLS_components.elCheckbox, ]} */ ;
                    // @ts-ignore
                    const __VLS_141 = __VLS_asFunctionalComponent(__VLS_140, new __VLS_140({
                        value: (`${sheet.name}::${cell.coordinate}`),
                        disabled: (cell.is_formula),
                    }));
                    const __VLS_142 = __VLS_141({
                        value: (`${sheet.name}::${cell.coordinate}`),
                        disabled: (cell.is_formula),
                    }, ...__VLS_functionalComponentArgsRest(__VLS_141));
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.code, __VLS_intrinsicElements.code)({});
                    (cell.coordinate);
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
                    (cell.value);
                    const __VLS_144 = {}.ElTag;
                    /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
                    // @ts-ignore
                    const __VLS_145 = __VLS_asFunctionalComponent(__VLS_144, new __VLS_144({
                        size: "small",
                        type: (cell.is_formula ? 'danger' : 'info'),
                    }));
                    const __VLS_146 = __VLS_145({
                        size: "small",
                        type: (cell.is_formula ? 'danger' : 'info'),
                    }, ...__VLS_functionalComponentArgsRest(__VLS_145));
                    __VLS_147.slots.default;
                    (cell.is_formula ? '公式保护' : '普通单元格');
                    var __VLS_147;
                }
                var __VLS_139;
            }
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "mixed-editor" },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.h3, __VLS_intrinsicElements.h3)({});
            __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({
                ...{ class: "hint" },
            });
            const __VLS_148 = {}.ElSelect;
            /** @type {[typeof __VLS_components.ElSelect, typeof __VLS_components.elSelect, typeof __VLS_components.ElSelect, typeof __VLS_components.elSelect, ]} */ ;
            // @ts-ignore
            const __VLS_149 = __VLS_asFunctionalComponent(__VLS_148, new __VLS_148({
                modelValue: (__VLS_ctx.mixedCell),
                clearable: true,
                placeholder: "选择一个已勾选的混合文本单元格",
            }));
            const __VLS_150 = __VLS_149({
                modelValue: (__VLS_ctx.mixedCell),
                clearable: true,
                placeholder: "选择一个已勾选的混合文本单元格",
            }, ...__VLS_functionalComponentArgsRest(__VLS_149));
            __VLS_151.slots.default;
            for (const [key] of __VLS_getVForSourceType((__VLS_ctx.selectedCells))) {
                const __VLS_152 = {}.ElOption;
                /** @type {[typeof __VLS_components.ElOption, typeof __VLS_components.elOption, ]} */ ;
                // @ts-ignore
                const __VLS_153 = __VLS_asFunctionalComponent(__VLS_152, new __VLS_152({
                    key: (key),
                    label: (key),
                    value: (key),
                }));
                const __VLS_154 = __VLS_153({
                    key: (key),
                    label: (key),
                    value: (key),
                }, ...__VLS_functionalComponentArgsRest(__VLS_153));
            }
            var __VLS_151;
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "mixed-fields" },
            });
            const __VLS_156 = {}.ElInput;
            /** @type {[typeof __VLS_components.ElInput, typeof __VLS_components.elInput, ]} */ ;
            // @ts-ignore
            const __VLS_157 = __VLS_asFunctionalComponent(__VLS_156, new __VLS_156({
                modelValue: (__VLS_ctx.mixedPrefix),
                placeholder: "固定前缀，例如 委托人：",
            }));
            const __VLS_158 = __VLS_157({
                modelValue: (__VLS_ctx.mixedPrefix),
                placeholder: "固定前缀，例如 委托人：",
            }, ...__VLS_functionalComponentArgsRest(__VLS_157));
            const __VLS_160 = {}.ElInput;
            /** @type {[typeof __VLS_components.ElInput, typeof __VLS_components.elInput, ]} */ ;
            // @ts-ignore
            const __VLS_161 = __VLS_asFunctionalComponent(__VLS_160, new __VLS_160({
                modelValue: (__VLS_ctx.mixedField),
                placeholder: "字段标识，例如 company_name",
            }));
            const __VLS_162 = __VLS_161({
                modelValue: (__VLS_ctx.mixedField),
                placeholder: "字段标识，例如 company_name",
            }, ...__VLS_functionalComponentArgsRest(__VLS_161));
            const __VLS_164 = {}.ElInput;
            /** @type {[typeof __VLS_components.ElInput, typeof __VLS_components.elInput, ]} */ ;
            // @ts-ignore
            const __VLS_165 = __VLS_asFunctionalComponent(__VLS_164, new __VLS_164({
                modelValue: (__VLS_ctx.mixedSuffix),
                placeholder: "固定后缀，例如 （盖章）",
            }));
            const __VLS_166 = __VLS_165({
                modelValue: (__VLS_ctx.mixedSuffix),
                placeholder: "固定后缀，例如 （盖章）",
            }, ...__VLS_functionalComponentArgsRest(__VLS_165));
            const __VLS_168 = {}.ElInputNumber;
            /** @type {[typeof __VLS_components.ElInputNumber, typeof __VLS_components.elInputNumber, ]} */ ;
            // @ts-ignore
            const __VLS_169 = __VLS_asFunctionalComponent(__VLS_168, new __VLS_168({
                modelValue: (__VLS_ctx.mixedMax),
                min: (1),
                max: (1000),
            }));
            const __VLS_170 = __VLS_169({
                modelValue: (__VLS_ctx.mixedMax),
                min: (1),
                max: (1000),
            }, ...__VLS_functionalComponentArgsRest(__VLS_169));
        }
        else {
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
            __VLS_asFunctionalElement(__VLS_intrinsicElements.h3, __VLS_intrinsicElements.h3)({});
            const __VLS_172 = {}.ElCheckboxGroup;
            /** @type {[typeof __VLS_components.ElCheckboxGroup, typeof __VLS_components.elCheckboxGroup, typeof __VLS_components.ElCheckboxGroup, typeof __VLS_components.elCheckboxGroup, ]} */ ;
            // @ts-ignore
            const __VLS_173 = __VLS_asFunctionalComponent(__VLS_172, new __VLS_172({
                modelValue: (__VLS_ctx.selectedParagraphs),
            }));
            const __VLS_174 = __VLS_173({
                modelValue: (__VLS_ctx.selectedParagraphs),
            }, ...__VLS_functionalComponentArgsRest(__VLS_173));
            __VLS_175.slots.default;
            for (const [para] of __VLS_getVForSourceType((__VLS_ctx.templateAnalysis.paragraphs))) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                    key: (para.index),
                    ...{ class: "object-row" },
                });
                const __VLS_176 = {}.ElCheckbox;
                /** @type {[typeof __VLS_components.ElCheckbox, typeof __VLS_components.elCheckbox, ]} */ ;
                // @ts-ignore
                const __VLS_177 = __VLS_asFunctionalComponent(__VLS_176, new __VLS_176({
                    value: (para.index),
                }));
                const __VLS_178 = __VLS_177({
                    value: (para.index),
                }, ...__VLS_functionalComponentArgsRest(__VLS_177));
                __VLS_asFunctionalElement(__VLS_intrinsicElements.code, __VLS_intrinsicElements.code)({});
                (para.index);
                __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
                (para.text);
            }
            var __VLS_175;
            __VLS_asFunctionalElement(__VLS_intrinsicElements.h3, __VLS_intrinsicElements.h3)({});
            for (const [table] of __VLS_getVForSourceType((__VLS_ctx.templateAnalysis.tables))) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                    key: (table.index),
                    ...{ class: "analysis-block" },
                });
                (table.index + 1);
                (table.row_count);
                (table.column_count);
            }
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "mixed-editor" },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.h3, __VLS_intrinsicElements.h3)({});
            __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({
                ...{ class: "hint" },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "mixed-fields" },
            });
            const __VLS_180 = {}.ElInput;
            /** @type {[typeof __VLS_components.ElInput, typeof __VLS_components.elInput, ]} */ ;
            // @ts-ignore
            const __VLS_181 = __VLS_asFunctionalComponent(__VLS_180, new __VLS_180({
                modelValue: (__VLS_ctx.wordStart),
                placeholder: "起始锚点，例如 授权委托书",
            }));
            const __VLS_182 = __VLS_181({
                modelValue: (__VLS_ctx.wordStart),
                placeholder: "起始锚点，例如 授权委托书",
            }, ...__VLS_functionalComponentArgsRest(__VLS_181));
            const __VLS_184 = {}.ElInput;
            /** @type {[typeof __VLS_components.ElInput, typeof __VLS_components.elInput, ]} */ ;
            // @ts-ignore
            const __VLS_185 = __VLS_asFunctionalComponent(__VLS_184, new __VLS_184({
                modelValue: (__VLS_ctx.wordEnd),
                placeholder: "结束锚点，例如 七、其他资料",
            }));
            const __VLS_186 = __VLS_185({
                modelValue: (__VLS_ctx.wordEnd),
                placeholder: "结束锚点，例如 七、其他资料",
            }, ...__VLS_functionalComponentArgsRest(__VLS_185));
            const __VLS_188 = {}.ElInputNumber;
            /** @type {[typeof __VLS_components.ElInputNumber, typeof __VLS_components.elInputNumber, ]} */ ;
            // @ts-ignore
            const __VLS_189 = __VLS_asFunctionalComponent(__VLS_188, new __VLS_188({
                modelValue: (__VLS_ctx.wordParaIndex),
                min: (0),
                max: (5000),
            }));
            const __VLS_190 = __VLS_189({
                modelValue: (__VLS_ctx.wordParaIndex),
                min: (0),
                max: (5000),
            }, ...__VLS_functionalComponentArgsRest(__VLS_189));
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "slot-list" },
            });
            for (const [slot, i] of __VLS_getVForSourceType((__VLS_ctx.wordSlots))) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                    key: (i),
                    ...{ class: "slot-row" },
                });
                const __VLS_192 = {}.ElInput;
                /** @type {[typeof __VLS_components.ElInput, typeof __VLS_components.elInput, ]} */ ;
                // @ts-ignore
                const __VLS_193 = __VLS_asFunctionalComponent(__VLS_192, new __VLS_192({
                    modelValue: (slot.text),
                    placeholder: "原始占位符，例如 （姓名）",
                }));
                const __VLS_194 = __VLS_193({
                    modelValue: (slot.text),
                    placeholder: "原始占位符，例如 （姓名）",
                }, ...__VLS_functionalComponentArgsRest(__VLS_193));
                const __VLS_196 = {}.ElInput;
                /** @type {[typeof __VLS_components.ElInput, typeof __VLS_components.elInput, ]} */ ;
                // @ts-ignore
                const __VLS_197 = __VLS_asFunctionalComponent(__VLS_196, new __VLS_196({
                    modelValue: (slot.candidate_regex),
                    placeholder: "允许填写的正则，例如 .{1,30}?",
                }));
                const __VLS_198 = __VLS_197({
                    modelValue: (slot.candidate_regex),
                    placeholder: "允许填写的正则，例如 .{1,30}?",
                }, ...__VLS_functionalComponentArgsRest(__VLS_197));
                const __VLS_200 = {}.ElButton;
                /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
                // @ts-ignore
                const __VLS_201 = __VLS_asFunctionalComponent(__VLS_200, new __VLS_200({
                    ...{ 'onClick': {} },
                    text: true,
                    type: "danger",
                }));
                const __VLS_202 = __VLS_201({
                    ...{ 'onClick': {} },
                    text: true,
                    type: "danger",
                }, ...__VLS_functionalComponentArgsRest(__VLS_201));
                let __VLS_204;
                let __VLS_205;
                let __VLS_206;
                const __VLS_207 = {
                    onClick: (...[$event]) => {
                        if (!!(__VLS_ctx.activeView === 'home'))
                            return;
                        if (!!(__VLS_ctx.activeView === 'compare'))
                            return;
                        if (!!(__VLS_ctx.activeView === 'risks'))
                            return;
                        if (!(__VLS_ctx.activeView === 'manual'))
                            return;
                        if (!(__VLS_ctx.templateAnalysis))
                            return;
                        if (!!(__VLS_ctx.templateAnalysis.format === 'xlsx'))
                            return;
                        __VLS_ctx.removeWordSlot(i);
                    }
                };
                __VLS_203.slots.default;
                var __VLS_203;
            }
            const __VLS_208 = {}.ElButton;
            /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
            // @ts-ignore
            const __VLS_209 = __VLS_asFunctionalComponent(__VLS_208, new __VLS_208({
                ...{ 'onClick': {} },
                plain: true,
            }));
            const __VLS_210 = __VLS_209({
                ...{ 'onClick': {} },
                plain: true,
            }, ...__VLS_functionalComponentArgsRest(__VLS_209));
            let __VLS_212;
            let __VLS_213;
            let __VLS_214;
            const __VLS_215 = {
                onClick: (__VLS_ctx.addWordSlot)
            };
            __VLS_211.slots.default;
            var __VLS_211;
            if (__VLS_ctx.templateAnalysis.tables?.length) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                    ...{ class: "table-auth-editor" },
                });
                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                    ...{ class: "row-between" },
                });
                __VLS_asFunctionalElement(__VLS_intrinsicElements.h3, __VLS_intrinsicElements.h3)({});
                const __VLS_216 = {}.ElButton;
                /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
                // @ts-ignore
                const __VLS_217 = __VLS_asFunctionalComponent(__VLS_216, new __VLS_216({
                    ...{ 'onClick': {} },
                    plain: true,
                    disabled: (__VLS_ctx.wordTableRules.length >= __VLS_ctx.templateAnalysis.tables.length),
                }));
                const __VLS_218 = __VLS_217({
                    ...{ 'onClick': {} },
                    plain: true,
                    disabled: (__VLS_ctx.wordTableRules.length >= __VLS_ctx.templateAnalysis.tables.length),
                }, ...__VLS_functionalComponentArgsRest(__VLS_217));
                let __VLS_220;
                let __VLS_221;
                let __VLS_222;
                const __VLS_223 = {
                    onClick: (__VLS_ctx.addWordTableRule)
                };
                __VLS_219.slots.default;
                var __VLS_219;
                __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({
                    ...{ class: "hint" },
                });
                for (const [rule, ri] of __VLS_getVForSourceType((__VLS_ctx.wordTableRules))) {
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        key: (rule.tableIndex),
                        ...{ class: "table-rule-card" },
                    });
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "row-between" },
                    });
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
                    (rule.tableIndex + 1);
                    const __VLS_224 = {}.ElButton;
                    /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
                    // @ts-ignore
                    const __VLS_225 = __VLS_asFunctionalComponent(__VLS_224, new __VLS_224({
                        ...{ 'onClick': {} },
                        text: true,
                        type: "danger",
                    }));
                    const __VLS_226 = __VLS_225({
                        ...{ 'onClick': {} },
                        text: true,
                        type: "danger",
                    }, ...__VLS_functionalComponentArgsRest(__VLS_225));
                    let __VLS_228;
                    let __VLS_229;
                    let __VLS_230;
                    const __VLS_231 = {
                        onClick: (...[$event]) => {
                            if (!!(__VLS_ctx.activeView === 'home'))
                                return;
                            if (!!(__VLS_ctx.activeView === 'compare'))
                                return;
                            if (!!(__VLS_ctx.activeView === 'risks'))
                                return;
                            if (!(__VLS_ctx.activeView === 'manual'))
                                return;
                            if (!(__VLS_ctx.templateAnalysis))
                                return;
                            if (!!(__VLS_ctx.templateAnalysis.format === 'xlsx'))
                                return;
                            if (!(__VLS_ctx.templateAnalysis.tables?.length))
                                return;
                            __VLS_ctx.removeWordTableRule(ri);
                        }
                    };
                    __VLS_227.slots.default;
                    var __VLS_227;
                    const __VLS_232 = {}.ElSelect;
                    /** @type {[typeof __VLS_components.ElSelect, typeof __VLS_components.elSelect, typeof __VLS_components.ElSelect, typeof __VLS_components.elSelect, ]} */ ;
                    // @ts-ignore
                    const __VLS_233 = __VLS_asFunctionalComponent(__VLS_232, new __VLS_232({
                        modelValue: (rule.tableIndex),
                        disabled: true,
                    }));
                    const __VLS_234 = __VLS_233({
                        modelValue: (rule.tableIndex),
                        disabled: true,
                    }, ...__VLS_functionalComponentArgsRest(__VLS_233));
                    __VLS_235.slots.default;
                    for (const [t] of __VLS_getVForSourceType((__VLS_ctx.templateAnalysis.tables))) {
                        const __VLS_236 = {}.ElOption;
                        /** @type {[typeof __VLS_components.ElOption, typeof __VLS_components.elOption, ]} */ ;
                        // @ts-ignore
                        const __VLS_237 = __VLS_asFunctionalComponent(__VLS_236, new __VLS_236({
                            key: (t.index),
                            label: (`表格 ${t.index + 1}`),
                            value: (t.index),
                        }));
                        const __VLS_238 = __VLS_237({
                            key: (t.index),
                            label: (`表格 ${t.index + 1}`),
                            value: (t.index),
                        }, ...__VLS_functionalComponentArgsRest(__VLS_237));
                    }
                    var __VLS_235;
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "table-header-preview" },
                    });
                    for (const [cell, col] of __VLS_getVForSourceType((__VLS_ctx.templateAnalysis.tables.find((t) => t.index === rule.tableIndex)?.rows?.[0]?.cells || []))) {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                            key: (col),
                        });
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
                        (col);
                        (cell || "（空表头）");
                        const __VLS_240 = {}.ElTag;
                        /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
                        // @ts-ignore
                        const __VLS_241 = __VLS_asFunctionalComponent(__VLS_240, new __VLS_240({
                            size: "small",
                            type: (rule.editableColumns.includes(col) ? 'success' : 'info'),
                        }));
                        const __VLS_242 = __VLS_241({
                            size: "small",
                            type: (rule.editableColumns.includes(col) ? 'success' : 'info'),
                        }, ...__VLS_functionalComponentArgsRest(__VLS_241));
                        __VLS_243.slots.default;
                        (rule.editableColumns.includes(col) ? '允许填写' : '保护');
                        var __VLS_243;
                    }
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "mixed-fields" },
                    });
                    const __VLS_244 = {}.ElFormItem;
                    /** @type {[typeof __VLS_components.ElFormItem, typeof __VLS_components.elFormItem, typeof __VLS_components.ElFormItem, typeof __VLS_components.elFormItem, ]} */ ;
                    // @ts-ignore
                    const __VLS_245 = __VLS_asFunctionalComponent(__VLS_244, new __VLS_244({
                        label: "业务主键列",
                    }));
                    const __VLS_246 = __VLS_245({
                        label: "业务主键列",
                    }, ...__VLS_functionalComponentArgsRest(__VLS_245));
                    __VLS_247.slots.default;
                    const __VLS_248 = {}.ElInputNumber;
                    /** @type {[typeof __VLS_components.ElInputNumber, typeof __VLS_components.elInputNumber, ]} */ ;
                    // @ts-ignore
                    const __VLS_249 = __VLS_asFunctionalComponent(__VLS_248, new __VLS_248({
                        modelValue: (rule.keyColumn),
                        min: (0),
                        max: (Math.max(0, (__VLS_ctx.templateAnalysis.tables.find((t) => t.index === rule.tableIndex)?.column_count || 1) - 1)),
                    }));
                    const __VLS_250 = __VLS_249({
                        modelValue: (rule.keyColumn),
                        min: (0),
                        max: (Math.max(0, (__VLS_ctx.templateAnalysis.tables.find((t) => t.index === rule.tableIndex)?.column_count || 1) - 1)),
                    }, ...__VLS_functionalComponentArgsRest(__VLS_249));
                    var __VLS_247;
                    const __VLS_252 = {}.ElFormItem;
                    /** @type {[typeof __VLS_components.ElFormItem, typeof __VLS_components.elFormItem, typeof __VLS_components.ElFormItem, typeof __VLS_components.elFormItem, ]} */ ;
                    // @ts-ignore
                    const __VLS_253 = __VLS_asFunctionalComponent(__VLS_252, new __VLS_252({
                        label: "保护列",
                    }));
                    const __VLS_254 = __VLS_253({
                        label: "保护列",
                    }, ...__VLS_functionalComponentArgsRest(__VLS_253));
                    __VLS_255.slots.default;
                    const __VLS_256 = {}.ElSelect;
                    /** @type {[typeof __VLS_components.ElSelect, typeof __VLS_components.elSelect, typeof __VLS_components.ElSelect, typeof __VLS_components.elSelect, ]} */ ;
                    // @ts-ignore
                    const __VLS_257 = __VLS_asFunctionalComponent(__VLS_256, new __VLS_256({
                        modelValue: (rule.protectedColumns),
                        multiple: true,
                    }));
                    const __VLS_258 = __VLS_257({
                        modelValue: (rule.protectedColumns),
                        multiple: true,
                    }, ...__VLS_functionalComponentArgsRest(__VLS_257));
                    __VLS_259.slots.default;
                    for (const [n] of __VLS_getVForSourceType((__VLS_ctx.templateAnalysis.tables.find((t) => t.index === rule.tableIndex)?.column_count || 0))) {
                        const __VLS_260 = {}.ElOption;
                        /** @type {[typeof __VLS_components.ElOption, typeof __VLS_components.elOption, ]} */ ;
                        // @ts-ignore
                        const __VLS_261 = __VLS_asFunctionalComponent(__VLS_260, new __VLS_260({
                            key: (n - 1),
                            label: (`${n - 1} · ${__VLS_ctx.templateAnalysis.tables.find((t) => t.index === rule.tableIndex)?.rows?.[0]?.cells?.[n - 1] || ''}`),
                            value: (n - 1),
                        }));
                        const __VLS_262 = __VLS_261({
                            key: (n - 1),
                            label: (`${n - 1} · ${__VLS_ctx.templateAnalysis.tables.find((t) => t.index === rule.tableIndex)?.rows?.[0]?.cells?.[n - 1] || ''}`),
                            value: (n - 1),
                        }, ...__VLS_functionalComponentArgsRest(__VLS_261));
                    }
                    var __VLS_259;
                    var __VLS_255;
                    const __VLS_264 = {}.ElFormItem;
                    /** @type {[typeof __VLS_components.ElFormItem, typeof __VLS_components.elFormItem, typeof __VLS_components.ElFormItem, typeof __VLS_components.elFormItem, ]} */ ;
                    // @ts-ignore
                    const __VLS_265 = __VLS_asFunctionalComponent(__VLS_264, new __VLS_264({
                        label: "允许填写列",
                    }));
                    const __VLS_266 = __VLS_265({
                        label: "允许填写列",
                    }, ...__VLS_functionalComponentArgsRest(__VLS_265));
                    __VLS_267.slots.default;
                    const __VLS_268 = {}.ElSelect;
                    /** @type {[typeof __VLS_components.ElSelect, typeof __VLS_components.elSelect, typeof __VLS_components.ElSelect, typeof __VLS_components.elSelect, ]} */ ;
                    // @ts-ignore
                    const __VLS_269 = __VLS_asFunctionalComponent(__VLS_268, new __VLS_268({
                        modelValue: (rule.editableColumns),
                        multiple: true,
                    }));
                    const __VLS_270 = __VLS_269({
                        modelValue: (rule.editableColumns),
                        multiple: true,
                    }, ...__VLS_functionalComponentArgsRest(__VLS_269));
                    __VLS_271.slots.default;
                    for (const [n] of __VLS_getVForSourceType((__VLS_ctx.templateAnalysis.tables.find((t) => t.index === rule.tableIndex)?.column_count || 0))) {
                        const __VLS_272 = {}.ElOption;
                        /** @type {[typeof __VLS_components.ElOption, typeof __VLS_components.elOption, ]} */ ;
                        // @ts-ignore
                        const __VLS_273 = __VLS_asFunctionalComponent(__VLS_272, new __VLS_272({
                            key: (n - 1),
                            label: (`${n - 1} · ${__VLS_ctx.templateAnalysis.tables.find((t) => t.index === rule.tableIndex)?.rows?.[0]?.cells?.[n - 1] || ''}`),
                            value: (n - 1),
                        }));
                        const __VLS_274 = __VLS_273({
                            key: (n - 1),
                            label: (`${n - 1} · ${__VLS_ctx.templateAnalysis.tables.find((t) => t.index === rule.tableIndex)?.rows?.[0]?.cells?.[n - 1] || ''}`),
                            value: (n - 1),
                        }, ...__VLS_functionalComponentArgsRest(__VLS_273));
                    }
                    var __VLS_271;
                    var __VLS_267;
                }
            }
            const __VLS_276 = {}.ElButton;
            /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
            // @ts-ignore
            const __VLS_277 = __VLS_asFunctionalComponent(__VLS_276, new __VLS_276({
                ...{ 'onClick': {} },
                type: "primary",
                loading: (__VLS_ctx.compileBusy),
            }));
            const __VLS_278 = __VLS_277({
                ...{ 'onClick': {} },
                type: "primary",
                loading: (__VLS_ctx.compileBusy),
            }, ...__VLS_functionalComponentArgsRest(__VLS_277));
            let __VLS_280;
            let __VLS_281;
            let __VLS_282;
            const __VLS_283 = {
                onClick: (__VLS_ctx.compileWordRules)
            };
            __VLS_279.slots.default;
            var __VLS_279;
            if (__VLS_ctx.wordManifestReady) {
                const __VLS_284 = {}.ElAlert;
                /** @type {[typeof __VLS_components.ElAlert, typeof __VLS_components.elAlert, ]} */ ;
                // @ts-ignore
                const __VLS_285 = __VLS_asFunctionalComponent(__VLS_284, new __VLS_284({
                    title: "规则清单已生成，仍需人工核对占位符和章节边界。",
                    type: "warning",
                    closable: (false),
                }));
                const __VLS_286 = __VLS_285({
                    title: "规则清单已生成，仍需人工核对占位符和章节边界。",
                    type: "warning",
                    closable: (false),
                }, ...__VLS_functionalComponentArgsRest(__VLS_285));
            }
            if (__VLS_ctx.wordManifestReady) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                    ...{ class: "candidate-check" },
                });
                __VLS_asFunctionalElement(__VLS_intrinsicElements.h3, __VLS_intrinsicElements.h3)({});
                __VLS_asFunctionalElement(__VLS_intrinsicElements.input)({
                    ...{ onChange: (...[$event]) => {
                            if (!!(__VLS_ctx.activeView === 'home'))
                                return;
                            if (!!(__VLS_ctx.activeView === 'compare'))
                                return;
                            if (!!(__VLS_ctx.activeView === 'risks'))
                                return;
                            if (!(__VLS_ctx.activeView === 'manual'))
                                return;
                            if (!(__VLS_ctx.templateAnalysis))
                                return;
                            if (!!(__VLS_ctx.templateAnalysis.format === 'xlsx'))
                                return;
                            if (!(__VLS_ctx.wordManifestReady))
                                return;
                            __VLS_ctx.wordCandidate = $event.target.files?.[0] || null;
                        } },
                    type: "file",
                    accept: ".docx",
                });
                const __VLS_288 = {}.ElButton;
                /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
                // @ts-ignore
                const __VLS_289 = __VLS_asFunctionalComponent(__VLS_288, new __VLS_288({
                    ...{ 'onClick': {} },
                    type: "primary",
                    disabled: (!__VLS_ctx.wordCandidate),
                    loading: (__VLS_ctx.detectBusy),
                }));
                const __VLS_290 = __VLS_289({
                    ...{ 'onClick': {} },
                    type: "primary",
                    disabled: (!__VLS_ctx.wordCandidate),
                    loading: (__VLS_ctx.detectBusy),
                }, ...__VLS_functionalComponentArgsRest(__VLS_289));
                let __VLS_292;
                let __VLS_293;
                let __VLS_294;
                const __VLS_295 = {
                    onClick: (__VLS_ctx.detectWordCandidate)
                };
                __VLS_291.slots.default;
                var __VLS_291;
            }
        }
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "submit-row" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
            ...{ class: "hint" },
        });
        (__VLS_ctx.selectedCells.length + __VLS_ctx.selectedParagraphs.length);
        const __VLS_296 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_297 = __VLS_asFunctionalComponent(__VLS_296, new __VLS_296({
            ...{ 'onClick': {} },
            plain: true,
            loading: (__VLS_ctx.templateBusy),
        }));
        const __VLS_298 = __VLS_297({
            ...{ 'onClick': {} },
            plain: true,
            loading: (__VLS_ctx.templateBusy),
        }, ...__VLS_functionalComponentArgsRest(__VLS_297));
        let __VLS_300;
        let __VLS_301;
        let __VLS_302;
        const __VLS_303 = {
            onClick: (__VLS_ctx.generateDraft)
        };
        __VLS_299.slots.default;
        var __VLS_299;
        const __VLS_304 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_305 = __VLS_asFunctionalComponent(__VLS_304, new __VLS_304({
            ...{ 'onClick': {} },
            type: "primary",
            loading: (__VLS_ctx.compileBusy),
            disabled: (__VLS_ctx.templateAnalysis.format !== 'xlsx'),
        }));
        const __VLS_306 = __VLS_305({
            ...{ 'onClick': {} },
            type: "primary",
            loading: (__VLS_ctx.compileBusy),
            disabled: (__VLS_ctx.templateAnalysis.format !== 'xlsx'),
        }, ...__VLS_functionalComponentArgsRest(__VLS_305));
        let __VLS_308;
        let __VLS_309;
        let __VLS_310;
        const __VLS_311 = {
            onClick: (__VLS_ctx.compileVisualRules)
        };
        __VLS_307.slots.default;
        var __VLS_307;
        if (__VLS_ctx.compiledIndex) {
            const __VLS_312 = {}.ElAlert;
            /** @type {[typeof __VLS_components.ElAlert, typeof __VLS_components.elAlert, ]} */ ;
            // @ts-ignore
            const __VLS_313 = __VLS_asFunctionalComponent(__VLS_312, new __VLS_312({
                title: "规则清单已生成，但仍需复核每个工作表后才能用于正式检测。",
                type: "warning",
                closable: (false),
            }));
            const __VLS_314 = __VLS_313({
                title: "规则清单已生成，但仍需复核每个工作表后才能用于正式检测。",
                type: "warning",
                closable: (false),
            }, ...__VLS_functionalComponentArgsRest(__VLS_313));
        }
        if (__VLS_ctx.compiledIndex) {
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "candidate-check" },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.h3, __VLS_intrinsicElements.h3)({});
            __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({
                ...{ class: "hint" },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.input)({
                ...{ onChange: (...[$event]) => {
                        if (!!(__VLS_ctx.activeView === 'home'))
                            return;
                        if (!!(__VLS_ctx.activeView === 'compare'))
                            return;
                        if (!!(__VLS_ctx.activeView === 'risks'))
                            return;
                        if (!(__VLS_ctx.activeView === 'manual'))
                            return;
                        if (!(__VLS_ctx.templateAnalysis))
                            return;
                        if (!(__VLS_ctx.compiledIndex))
                            return;
                        __VLS_ctx.candidateForTemplate = $event.target.files?.[0] || null;
                    } },
                type: "file",
                accept: ".xlsx",
            });
            const __VLS_316 = {}.ElButton;
            /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
            // @ts-ignore
            const __VLS_317 = __VLS_asFunctionalComponent(__VLS_316, new __VLS_316({
                ...{ 'onClick': {} },
                type: "primary",
                disabled: (!__VLS_ctx.candidateForTemplate),
                loading: (__VLS_ctx.detectBusy),
            }));
            const __VLS_318 = __VLS_317({
                ...{ 'onClick': {} },
                type: "primary",
                disabled: (!__VLS_ctx.candidateForTemplate),
                loading: (__VLS_ctx.detectBusy),
            }, ...__VLS_functionalComponentArgsRest(__VLS_317));
            let __VLS_320;
            let __VLS_321;
            let __VLS_322;
            const __VLS_323 = {
                onClick: (__VLS_ctx.detectCompiledTemplate)
            };
            __VLS_319.slots.default;
            var __VLS_319;
        }
        if (__VLS_ctx.draftReady) {
            const __VLS_324 = {}.ElAlert;
            /** @type {[typeof __VLS_components.ElAlert, typeof __VLS_components.elAlert, ]} */ ;
            // @ts-ignore
            const __VLS_325 = __VLS_asFunctionalComponent(__VLS_324, new __VLS_324({
                title: "授权草案已生成并下载。它仍需人工复核，不能直接作为生产检测规则。",
                type: "success",
                closable: (false),
            }));
            const __VLS_326 = __VLS_325({
                title: "授权草案已生成并下载。它仍需人工复核，不能直接作为生产检测规则。",
                type: "success",
                closable: (false),
            }, ...__VLS_functionalComponentArgsRest(__VLS_325));
        }
    }
    __VLS_asFunctionalElement(__VLS_intrinsicElements.section, __VLS_intrinsicElements.section)({
        ...{ class: "panel" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "section-head" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
        ...{ class: "step" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.h2, __VLS_intrinsicElements.h2)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
    const __VLS_328 = {}.ElButton;
    /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
    // @ts-ignore
    const __VLS_329 = __VLS_asFunctionalComponent(__VLS_328, new __VLS_328({
        ...{ 'onClick': {} },
        plain: true,
    }));
    const __VLS_330 = __VLS_329({
        ...{ 'onClick': {} },
        plain: true,
    }, ...__VLS_functionalComponentArgsRest(__VLS_329));
    let __VLS_332;
    let __VLS_333;
    let __VLS_334;
    const __VLS_335 = {
        onClick: (__VLS_ctx.addPair)
    };
    __VLS_331.slots.default;
    var __VLS_331;
    for (const [p, i] of __VLS_getVForSourceType((__VLS_ctx.pairs))) {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            key: (p.id),
            ...{ class: "doc-card" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "doc-head" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
        (String(i + 1).padStart(2, "0"));
        if (__VLS_ctx.pairs.length > 1) {
            const __VLS_336 = {}.ElButton;
            /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
            // @ts-ignore
            const __VLS_337 = __VLS_asFunctionalComponent(__VLS_336, new __VLS_336({
                ...{ 'onClick': {} },
                text: true,
                type: "danger",
            }));
            const __VLS_338 = __VLS_337({
                ...{ 'onClick': {} },
                text: true,
                type: "danger",
            }, ...__VLS_functionalComponentArgsRest(__VLS_337));
            let __VLS_340;
            let __VLS_341;
            let __VLS_342;
            const __VLS_343 = {
                onClick: (...[$event]) => {
                    if (!!(__VLS_ctx.activeView === 'home'))
                        return;
                    if (!!(__VLS_ctx.activeView === 'compare'))
                        return;
                    if (!!(__VLS_ctx.activeView === 'risks'))
                        return;
                    if (!(__VLS_ctx.activeView === 'manual'))
                        return;
                    if (!(__VLS_ctx.pairs.length > 1))
                        return;
                    __VLS_ctx.removePair(p.id);
                }
            };
            __VLS_339.slots.default;
            var __VLS_339;
        }
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "fields" },
        });
        const __VLS_344 = {}.ElFormItem;
        /** @type {[typeof __VLS_components.ElFormItem, typeof __VLS_components.elFormItem, typeof __VLS_components.ElFormItem, typeof __VLS_components.elFormItem, ]} */ ;
        // @ts-ignore
        const __VLS_345 = __VLS_asFunctionalComponent(__VLS_344, new __VLS_344({
            label: "文件标识",
        }));
        const __VLS_346 = __VLS_345({
            label: "文件标识",
        }, ...__VLS_functionalComponentArgsRest(__VLS_345));
        __VLS_347.slots.default;
        const __VLS_348 = {}.ElInput;
        /** @type {[typeof __VLS_components.ElInput, typeof __VLS_components.elInput, ]} */ ;
        // @ts-ignore
        const __VLS_349 = __VLS_asFunctionalComponent(__VLS_348, new __VLS_348({
            modelValue: (p.document_id),
            placeholder: "例如 商务文件-01",
        }));
        const __VLS_350 = __VLS_349({
            modelValue: (p.document_id),
            placeholder: "例如 商务文件-01",
        }, ...__VLS_functionalComponentArgsRest(__VLS_349));
        var __VLS_347;
        const __VLS_352 = {}.ElFormItem;
        /** @type {[typeof __VLS_components.ElFormItem, typeof __VLS_components.elFormItem, typeof __VLS_components.ElFormItem, typeof __VLS_components.elFormItem, ]} */ ;
        // @ts-ignore
        const __VLS_353 = __VLS_asFunctionalComponent(__VLS_352, new __VLS_352({
            label: "文件角色",
        }));
        const __VLS_354 = __VLS_353({
            label: "文件角色",
        }, ...__VLS_functionalComponentArgsRest(__VLS_353));
        __VLS_355.slots.default;
        const __VLS_356 = {}.ElInput;
        /** @type {[typeof __VLS_components.ElInput, typeof __VLS_components.elInput, ]} */ ;
        // @ts-ignore
        const __VLS_357 = __VLS_asFunctionalComponent(__VLS_356, new __VLS_356({
            modelValue: (p.role),
            placeholder: "商务文件 / 技术文件 / 报价文件",
        }));
        const __VLS_358 = __VLS_357({
            modelValue: (p.role),
            placeholder: "商务文件 / 技术文件 / 报价文件",
        }, ...__VLS_functionalComponentArgsRest(__VLS_357));
        var __VLS_355;
        const __VLS_360 = {}.ElFormItem;
        /** @type {[typeof __VLS_components.ElFormItem, typeof __VLS_components.elFormItem, typeof __VLS_components.ElFormItem, typeof __VLS_components.elFormItem, ]} */ ;
        // @ts-ignore
        const __VLS_361 = __VLS_asFunctionalComponent(__VLS_360, new __VLS_360({
            label: "文件格式",
        }));
        const __VLS_362 = __VLS_361({
            label: "文件格式",
        }, ...__VLS_functionalComponentArgsRest(__VLS_361));
        __VLS_363.slots.default;
        const __VLS_364 = {}.ElSelect;
        /** @type {[typeof __VLS_components.ElSelect, typeof __VLS_components.elSelect, typeof __VLS_components.ElSelect, typeof __VLS_components.elSelect, ]} */ ;
        // @ts-ignore
        const __VLS_365 = __VLS_asFunctionalComponent(__VLS_364, new __VLS_364({
            modelValue: (p.format),
        }));
        const __VLS_366 = __VLS_365({
            modelValue: (p.format),
        }, ...__VLS_functionalComponentArgsRest(__VLS_365));
        __VLS_367.slots.default;
        const __VLS_368 = {}.ElOption;
        /** @type {[typeof __VLS_components.ElOption, typeof __VLS_components.elOption, ]} */ ;
        // @ts-ignore
        const __VLS_369 = __VLS_asFunctionalComponent(__VLS_368, new __VLS_368({
            label: "Word 文档（DOCX）",
            value: "docx",
        }));
        const __VLS_370 = __VLS_369({
            label: "Word 文档（DOCX）",
            value: "docx",
        }, ...__VLS_functionalComponentArgsRest(__VLS_369));
        const __VLS_372 = {}.ElOption;
        /** @type {[typeof __VLS_components.ElOption, typeof __VLS_components.elOption, ]} */ ;
        // @ts-ignore
        const __VLS_373 = __VLS_asFunctionalComponent(__VLS_372, new __VLS_372({
            label: "Excel 表格（XLSX）",
            value: "xlsx",
        }));
        const __VLS_374 = __VLS_373({
            label: "Excel 表格（XLSX）",
            value: "xlsx",
        }, ...__VLS_functionalComponentArgsRest(__VLS_373));
        var __VLS_367;
        var __VLS_363;
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "upload-grid" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.label, __VLS_intrinsicElements.label)({
            ...{ class: "upload-box" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
            ...{ class: "upload-icon" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        (p.source?.name || "选择原始 DOCX / XLSX");
        __VLS_asFunctionalElement(__VLS_intrinsicElements.input)({
            ...{ onChange: (...[$event]) => {
                    if (!!(__VLS_ctx.activeView === 'home'))
                        return;
                    if (!!(__VLS_ctx.activeView === 'compare'))
                        return;
                    if (!!(__VLS_ctx.activeView === 'risks'))
                        return;
                    if (!(__VLS_ctx.activeView === 'manual'))
                        return;
                    __VLS_ctx.setFile(p, 'source', $event);
                } },
            type: "file",
            accept: (p.format === 'docx' ? '.docx' : '.xlsx'),
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.label, __VLS_intrinsicElements.label)({
            ...{ class: "upload-box" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
            ...{ class: "upload-icon" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        (p.candidate?.name || "选择已填写的 DOCX / XLSX");
        __VLS_asFunctionalElement(__VLS_intrinsicElements.input)({
            ...{ onChange: (...[$event]) => {
                    if (!!(__VLS_ctx.activeView === 'home'))
                        return;
                    if (!!(__VLS_ctx.activeView === 'compare'))
                        return;
                    if (!!(__VLS_ctx.activeView === 'risks'))
                        return;
                    if (!(__VLS_ctx.activeView === 'manual'))
                        return;
                    __VLS_ctx.setFile(p, 'candidate', $event);
                } },
            type: "file",
            accept: (p.format === 'docx' ? '.docx' : '.xlsx'),
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.label, __VLS_intrinsicElements.label)({
            ...{ class: "upload-box rules" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
            ...{ class: "upload-icon" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        (p.manifest?.name || "选择对应格式的授权规则文件");
        __VLS_asFunctionalElement(__VLS_intrinsicElements.input)({
            ...{ onChange: (...[$event]) => {
                    if (!!(__VLS_ctx.activeView === 'home'))
                        return;
                    if (!!(__VLS_ctx.activeView === 'compare'))
                        return;
                    if (!!(__VLS_ctx.activeView === 'risks'))
                        return;
                    if (!(__VLS_ctx.activeView === 'manual'))
                        return;
                    __VLS_ctx.setFile(p, 'manifest', $event);
                } },
            type: "file",
            accept: ".json,application/json",
        });
    }
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "submit-row" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "hint" },
    });
    const __VLS_376 = {}.ElButton;
    /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
    // @ts-ignore
    const __VLS_377 = __VLS_asFunctionalComponent(__VLS_376, new __VLS_376({
        ...{ 'onClick': {} },
        type: "primary",
        size: "large",
        loading: (__VLS_ctx.busy),
        disabled: (!__VLS_ctx.ready),
    }));
    const __VLS_378 = __VLS_377({
        ...{ 'onClick': {} },
        type: "primary",
        size: "large",
        loading: (__VLS_ctx.busy),
        disabled: (!__VLS_ctx.ready),
    }, ...__VLS_functionalComponentArgsRest(__VLS_377));
    let __VLS_380;
    let __VLS_381;
    let __VLS_382;
    const __VLS_383 = {
        onClick: (__VLS_ctx.submit)
    };
    __VLS_379.slots.default;
    var __VLS_379;
    if (__VLS_ctx.jobState) {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.section, __VLS_intrinsicElements.section)({
            ...{ class: "panel" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "section-head" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
            ...{ class: "step" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.h2, __VLS_intrinsicElements.h2)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
        (__VLS_ctx.jobId);
        const __VLS_384 = {}.ElTag;
        /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
        // @ts-ignore
        const __VLS_385 = __VLS_asFunctionalComponent(__VLS_384, new __VLS_384({
            type: (__VLS_ctx.jobState.status === 'completed' ? 'success' : __VLS_ctx.jobState.status === 'failed' ? 'danger' : 'warning'),
        }));
        const __VLS_386 = __VLS_385({
            type: (__VLS_ctx.jobState.status === 'completed' ? 'success' : __VLS_ctx.jobState.status === 'failed' ? 'danger' : 'warning'),
        }, ...__VLS_functionalComponentArgsRest(__VLS_385));
        __VLS_387.slots.default;
        (__VLS_ctx.cnStatus(__VLS_ctx.jobState.status));
        var __VLS_387;
        const __VLS_388 = {}.ElProgress;
        /** @type {[typeof __VLS_components.ElProgress, typeof __VLS_components.elProgress, ]} */ ;
        // @ts-ignore
        const __VLS_389 = __VLS_asFunctionalComponent(__VLS_388, new __VLS_388({
            percentage: (__VLS_ctx.jobState.progress || 0),
            status: (__VLS_ctx.jobState.status === 'failed' ? 'exception' : __VLS_ctx.jobState.status === 'completed' ? 'success' : undefined),
        }));
        const __VLS_390 = __VLS_389({
            percentage: (__VLS_ctx.jobState.progress || 0),
            status: (__VLS_ctx.jobState.status === 'failed' ? 'exception' : __VLS_ctx.jobState.status === 'completed' ? 'success' : undefined),
        }, ...__VLS_functionalComponentArgsRest(__VLS_389));
        __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({
            ...{ class: "hint" },
        });
        (__VLS_ctx.jobState.message);
        if (__VLS_ctx.jobState.error) {
            const __VLS_392 = {}.ElAlert;
            /** @type {[typeof __VLS_components.ElAlert, typeof __VLS_components.elAlert, ]} */ ;
            // @ts-ignore
            const __VLS_393 = __VLS_asFunctionalComponent(__VLS_392, new __VLS_392({
                title: (__VLS_ctx.jobState.error),
                type: "error",
                showIcon: true,
            }));
            const __VLS_394 = __VLS_393({
                title: (__VLS_ctx.jobState.error),
                type: "error",
                showIcon: true,
            }, ...__VLS_functionalComponentArgsRest(__VLS_393));
        }
    }
    if (__VLS_ctx.report) {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.section, __VLS_intrinsicElements.section)({
            ...{ class: "panel" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "section-head" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
            ...{ class: "step" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.h2, __VLS_intrinsicElements.h2)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
        const __VLS_396 = {}.ElTag;
        /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
        // @ts-ignore
        const __VLS_397 = __VLS_asFunctionalComponent(__VLS_396, new __VLS_396({
            type: (__VLS_ctx.report.overall_status === 'critical' ? 'danger' : __VLS_ctx.report.overall_status === 'review_required' ? 'warning' : 'success'),
        }));
        const __VLS_398 = __VLS_397({
            type: (__VLS_ctx.report.overall_status === 'critical' ? 'danger' : __VLS_ctx.report.overall_status === 'review_required' ? 'warning' : 'success'),
        }, ...__VLS_functionalComponentArgsRest(__VLS_397));
        __VLS_399.slots.default;
        (__VLS_ctx.cnStatus(__VLS_ctx.report.overall_status));
        var __VLS_399;
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "summary" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.strong, __VLS_intrinsicElements.strong)({});
        (__VLS_ctx.report.summary.documents);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "danger" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.strong, __VLS_intrinsicElements.strong)({});
        (__VLS_ctx.report.summary.critical);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "warn" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.strong, __VLS_intrinsicElements.strong)({});
        (__VLS_ctx.report.summary.manual_review);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        const __VLS_400 = {}.ElTable;
        /** @type {[typeof __VLS_components.ElTable, typeof __VLS_components.elTable, typeof __VLS_components.ElTable, typeof __VLS_components.elTable, ]} */ ;
        // @ts-ignore
        const __VLS_401 = __VLS_asFunctionalComponent(__VLS_400, new __VLS_400({
            data: (__VLS_ctx.report.documents),
            stripe: true,
        }));
        const __VLS_402 = __VLS_401({
            data: (__VLS_ctx.report.documents),
            stripe: true,
        }, ...__VLS_functionalComponentArgsRest(__VLS_401));
        __VLS_403.slots.default;
        const __VLS_404 = {}.ElTableColumn;
        /** @type {[typeof __VLS_components.ElTableColumn, typeof __VLS_components.elTableColumn, ]} */ ;
        // @ts-ignore
        const __VLS_405 = __VLS_asFunctionalComponent(__VLS_404, new __VLS_404({
            prop: "document_id",
            label: "文件标识",
            minWidth: "150",
        }));
        const __VLS_406 = __VLS_405({
            prop: "document_id",
            label: "文件标识",
            minWidth: "150",
        }, ...__VLS_functionalComponentArgsRest(__VLS_405));
        const __VLS_408 = {}.ElTableColumn;
        /** @type {[typeof __VLS_components.ElTableColumn, typeof __VLS_components.elTableColumn, typeof __VLS_components.ElTableColumn, typeof __VLS_components.elTableColumn, ]} */ ;
        // @ts-ignore
        const __VLS_409 = __VLS_asFunctionalComponent(__VLS_408, new __VLS_408({
            label: "文件角色",
            minWidth: "120",
        }));
        const __VLS_410 = __VLS_409({
            label: "文件角色",
            minWidth: "120",
        }, ...__VLS_functionalComponentArgsRest(__VLS_409));
        __VLS_411.slots.default;
        {
            const { default: __VLS_thisSlot } = __VLS_411.slots;
            const [s] = __VLS_getSlotParams(__VLS_thisSlot);
            (__VLS_ctx.roleText(s.row.role));
        }
        var __VLS_411;
        const __VLS_412 = {}.ElTableColumn;
        /** @type {[typeof __VLS_components.ElTableColumn, typeof __VLS_components.elTableColumn, typeof __VLS_components.ElTableColumn, typeof __VLS_components.elTableColumn, ]} */ ;
        // @ts-ignore
        const __VLS_413 = __VLS_asFunctionalComponent(__VLS_412, new __VLS_412({
            label: "格式",
            width: "90",
        }));
        const __VLS_414 = __VLS_413({
            label: "格式",
            width: "90",
        }, ...__VLS_functionalComponentArgsRest(__VLS_413));
        __VLS_415.slots.default;
        {
            const { default: __VLS_thisSlot } = __VLS_415.slots;
            const [s] = __VLS_getSlotParams(__VLS_thisSlot);
            (__VLS_ctx.engineText(s.row.engine));
        }
        var __VLS_415;
        const __VLS_416 = {}.ElTableColumn;
        /** @type {[typeof __VLS_components.ElTableColumn, typeof __VLS_components.elTableColumn, typeof __VLS_components.ElTableColumn, typeof __VLS_components.elTableColumn, ]} */ ;
        // @ts-ignore
        const __VLS_417 = __VLS_asFunctionalComponent(__VLS_416, new __VLS_416({
            label: "状态",
            minWidth: "160",
        }));
        const __VLS_418 = __VLS_417({
            label: "状态",
            minWidth: "160",
        }, ...__VLS_functionalComponentArgsRest(__VLS_417));
        __VLS_419.slots.default;
        {
            const { default: __VLS_thisSlot } = __VLS_419.slots;
            const [s] = __VLS_getSlotParams(__VLS_thisSlot);
            (__VLS_ctx.cnStatus(s.row.status));
        }
        var __VLS_419;
        const __VLS_420 = {}.ElTableColumn;
        /** @type {[typeof __VLS_components.ElTableColumn, typeof __VLS_components.elTableColumn, typeof __VLS_components.ElTableColumn, typeof __VLS_components.elTableColumn, ]} */ ;
        // @ts-ignore
        const __VLS_421 = __VLS_asFunctionalComponent(__VLS_420, new __VLS_420({
            label: "风险数",
            width: "100",
        }));
        const __VLS_422 = __VLS_421({
            label: "风险数",
            width: "100",
        }, ...__VLS_functionalComponentArgsRest(__VLS_421));
        __VLS_423.slots.default;
        {
            const { default: __VLS_thisSlot } = __VLS_423.slots;
            const [s] = __VLS_getSlotParams(__VLS_thisSlot);
            (s.row.counts.critical);
            (s.row.counts.manual_review);
        }
        var __VLS_423;
        var __VLS_403;
        for (const [d] of __VLS_getVForSourceType((__VLS_ctx.report.documents))) {
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                key: (d.document_id),
                ...{ class: "finding-group" },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.h3, __VLS_intrinsicElements.h3)({});
            (d.document_id);
            const __VLS_424 = {}.ElTag;
            /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
            // @ts-ignore
            const __VLS_425 = __VLS_asFunctionalComponent(__VLS_424, new __VLS_424({
                size: "small",
            }));
            const __VLS_426 = __VLS_425({
                size: "small",
            }, ...__VLS_functionalComponentArgsRest(__VLS_425));
            __VLS_427.slots.default;
            (__VLS_ctx.cnStatus(d.status));
            var __VLS_427;
            if (!d.findings.length) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                    ...{ class: "clean" },
                });
            }
            for (const [f, j] of __VLS_getVForSourceType((d.findings))) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                    key: (j),
                    ...{ class: "finding" },
                });
                const __VLS_428 = {}.ElTag;
                /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
                // @ts-ignore
                const __VLS_429 = __VLS_asFunctionalComponent(__VLS_428, new __VLS_428({
                    size: "small",
                    type: (f.severity === 'critical' ? 'danger' : 'warning'),
                }));
                const __VLS_430 = __VLS_429({
                    size: "small",
                    type: (f.severity === 'critical' ? 'danger' : 'warning'),
                }, ...__VLS_functionalComponentArgsRest(__VLS_429));
                __VLS_431.slots.default;
                (__VLS_ctx.sevLabel[f.severity] || __VLS_ctx.cnStatus(f.severity));
                var __VLS_431;
                __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
                (__VLS_ctx.ruleText(f.rule_id));
                __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
                (f.location || "文件级");
                __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
                (f.message || "请查看详细差异信息。");
            }
        }
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "submit-row" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
            ...{ class: "hint" },
        });
        const __VLS_432 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_433 = __VLS_asFunctionalComponent(__VLS_432, new __VLS_432({
            ...{ 'onClick': {} },
            type: "primary",
            plain: true,
        }));
        const __VLS_434 = __VLS_433({
            ...{ 'onClick': {} },
            type: "primary",
            plain: true,
        }, ...__VLS_functionalComponentArgsRest(__VLS_433));
        let __VLS_436;
        let __VLS_437;
        let __VLS_438;
        const __VLS_439 = {
            onClick: (__VLS_ctx.openHtml)
        };
        __VLS_435.slots.default;
        var __VLS_435;
    }
}
__VLS_asFunctionalElement(__VLS_intrinsicElements.footer, __VLS_intrinsicElements.footer)({});
/** @type {__VLS_StyleScopedClasses['shell']} */ ;
/** @type {__VLS_StyleScopedClasses['topbar']} */ ;
/** @type {__VLS_StyleScopedClasses['topbar-inner']} */ ;
/** @type {__VLS_StyleScopedClasses['brand']} */ ;
/** @type {__VLS_StyleScopedClasses['mark']} */ ;
/** @type {__VLS_StyleScopedClasses['main-nav']} */ ;
/** @type {__VLS_StyleScopedClasses['nav-item']} */ ;
/** @type {__VLS_StyleScopedClasses['active']} */ ;
/** @type {__VLS_StyleScopedClasses['nav-item']} */ ;
/** @type {__VLS_StyleScopedClasses['active']} */ ;
/** @type {__VLS_StyleScopedClasses['nav-item']} */ ;
/** @type {__VLS_StyleScopedClasses['active']} */ ;
/** @type {__VLS_StyleScopedClasses['crit']} */ ;
/** @type {__VLS_StyleScopedClasses['warn']} */ ;
/** @type {__VLS_StyleScopedClasses['nav-item']} */ ;
/** @type {__VLS_StyleScopedClasses['active']} */ ;
/** @type {__VLS_StyleScopedClasses['engine-tag']} */ ;
/** @type {__VLS_StyleScopedClasses['hero']} */ ;
/** @type {__VLS_StyleScopedClasses['hero-copy']} */ ;
/** @type {__VLS_StyleScopedClasses['eyebrow']} */ ;
/** @type {__VLS_StyleScopedClasses['hero-notes']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-panel']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-head']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-uploads']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-drop']} */ ;
/** @type {__VLS_StyleScopedClasses['active']} */ ;
/** @type {__VLS_StyleScopedClasses['filled']} */ ;
/** @type {__VLS_StyleScopedClasses['drop-badge']} */ ;
/** @type {__VLS_StyleScopedClasses['drop-action']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-vs']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-drop']} */ ;
/** @type {__VLS_StyleScopedClasses['active']} */ ;
/** @type {__VLS_StyleScopedClasses['filled']} */ ;
/** @type {__VLS_StyleScopedClasses['drop-badge']} */ ;
/** @type {__VLS_StyleScopedClasses['drop-action']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-actions']} */ ;
/** @type {__VLS_StyleScopedClasses['hint']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-buttons']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-loading']} */ ;
/** @type {__VLS_StyleScopedClasses['scan-bar']} */ ;
/** @type {__VLS_StyleScopedClasses['result-shortcut']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-buttons']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-result']} */ ;
/** @type {__VLS_StyleScopedClasses['result-banner']} */ ;
/** @type {__VLS_StyleScopedClasses['eyebrow']} */ ;
/** @type {__VLS_StyleScopedClasses['file-line']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-buttons']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-cards']} */ ;
/** @type {__VLS_StyleScopedClasses['crit']} */ ;
/** @type {__VLS_StyleScopedClasses['warn']} */ ;
/** @type {__VLS_StyleScopedClasses['auto-info']} */ ;
/** @type {__VLS_StyleScopedClasses['preview-panel']} */ ;
/** @type {__VLS_StyleScopedClasses['preview-head']} */ ;
/** @type {__VLS_StyleScopedClasses['preview-tools']} */ ;
/** @type {__VLS_StyleScopedClasses['seg-legend']} */ ;
/** @type {__VLS_StyleScopedClasses['seg-swatch']} */ ;
/** @type {__VLS_StyleScopedClasses['fill']} */ ;
/** @type {__VLS_StyleScopedClasses['seg-legend']} */ ;
/** @type {__VLS_StyleScopedClasses['seg-swatch']} */ ;
/** @type {__VLS_StyleScopedClasses['bad']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-scroll']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-header']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-sec-title']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-row']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['t']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-imgs']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['b']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-imgs']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-row']} */ ;
/** @type {__VLS_StyleScopedClasses['row-added']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['t']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['b']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-row']} */ ;
/** @type {__VLS_StyleScopedClasses['row-missing']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['t']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['b']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-row']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['t']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-imgs']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['b']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-imgs']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-row']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['t']} */ ;
/** @type {__VLS_StyleScopedClasses['mini-tbl']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['b']} */ ;
/** @type {__VLS_StyleScopedClasses['mini-tbl']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['empty-view']} */ ;
/** @type {__VLS_StyleScopedClasses['view-page']} */ ;
/** @type {__VLS_StyleScopedClasses['view-head']} */ ;
/** @type {__VLS_StyleScopedClasses['eyebrow']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-buttons']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-grid']} */ ;
/** @type {__VLS_StyleScopedClasses['risk-side']} */ ;
/** @type {__VLS_StyleScopedClasses['clean']} */ ;
/** @type {__VLS_StyleScopedClasses['risk-item']} */ ;
/** @type {__VLS_StyleScopedClasses['risk-top']} */ ;
/** @type {__VLS_StyleScopedClasses['diff-main']} */ ;
/** @type {__VLS_StyleScopedClasses['filter-bar']} */ ;
/** @type {__VLS_StyleScopedClasses['active']} */ ;
/** @type {__VLS_StyleScopedClasses['empty-filter']} */ ;
/** @type {__VLS_StyleScopedClasses['sec-card']} */ ;
/** @type {__VLS_StyleScopedClasses['open']} */ ;
/** @type {__VLS_StyleScopedClasses['sec-head']} */ ;
/** @type {__VLS_StyleScopedClasses['sec-title']} */ ;
/** @type {__VLS_StyleScopedClasses['sec-index']} */ ;
/** @type {__VLS_StyleScopedClasses['sec-meta']} */ ;
/** @type {__VLS_StyleScopedClasses['mini']} */ ;
/** @type {__VLS_StyleScopedClasses['mini']} */ ;
/** @type {__VLS_StyleScopedClasses['mini']} */ ;
/** @type {__VLS_StyleScopedClasses['chev']} */ ;
/** @type {__VLS_StyleScopedClasses['sec-body']} */ ;
/** @type {__VLS_StyleScopedClasses['sec-finding']} */ ;
/** @type {__VLS_StyleScopedClasses['diff-table']} */ ;
/** @type {__VLS_StyleScopedClasses['diff-head']} */ ;
/** @type {__VLS_StyleScopedClasses['diff-row']} */ ;
/** @type {__VLS_StyleScopedClasses['cell']} */ ;
/** @type {__VLS_StyleScopedClasses['t']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-imgs']} */ ;
/** @type {__VLS_StyleScopedClasses['cell']} */ ;
/** @type {__VLS_StyleScopedClasses['b']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-imgs']} */ ;
/** @type {__VLS_StyleScopedClasses['diff-row']} */ ;
/** @type {__VLS_StyleScopedClasses['row-added']} */ ;
/** @type {__VLS_StyleScopedClasses['cell']} */ ;
/** @type {__VLS_StyleScopedClasses['t']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['cell']} */ ;
/** @type {__VLS_StyleScopedClasses['b']} */ ;
/** @type {__VLS_StyleScopedClasses['diff-row']} */ ;
/** @type {__VLS_StyleScopedClasses['row-missing']} */ ;
/** @type {__VLS_StyleScopedClasses['cell']} */ ;
/** @type {__VLS_StyleScopedClasses['t']} */ ;
/** @type {__VLS_StyleScopedClasses['cell']} */ ;
/** @type {__VLS_StyleScopedClasses['b']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['diff-row']} */ ;
/** @type {__VLS_StyleScopedClasses['cell']} */ ;
/** @type {__VLS_StyleScopedClasses['t']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-imgs']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['cell']} */ ;
/** @type {__VLS_StyleScopedClasses['b']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-imgs']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['diff-row']} */ ;
/** @type {__VLS_StyleScopedClasses['cell']} */ ;
/** @type {__VLS_StyleScopedClasses['t']} */ ;
/** @type {__VLS_StyleScopedClasses['mini-tbl']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['cell']} */ ;
/** @type {__VLS_StyleScopedClasses['b']} */ ;
/** @type {__VLS_StyleScopedClasses['mini-tbl']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['clean']} */ ;
/** @type {__VLS_StyleScopedClasses['empty-view']} */ ;
/** @type {__VLS_StyleScopedClasses['manual-view']} */ ;
/** @type {__VLS_StyleScopedClasses['panel']} */ ;
/** @type {__VLS_StyleScopedClasses['section-head']} */ ;
/** @type {__VLS_StyleScopedClasses['step']} */ ;
/** @type {__VLS_StyleScopedClasses['template-tools']} */ ;
/** @type {__VLS_StyleScopedClasses['analysis-block']} */ ;
/** @type {__VLS_StyleScopedClasses['hint']} */ ;
/** @type {__VLS_StyleScopedClasses['object-row']} */ ;
/** @type {__VLS_StyleScopedClasses['mixed-editor']} */ ;
/** @type {__VLS_StyleScopedClasses['hint']} */ ;
/** @type {__VLS_StyleScopedClasses['mixed-fields']} */ ;
/** @type {__VLS_StyleScopedClasses['object-row']} */ ;
/** @type {__VLS_StyleScopedClasses['analysis-block']} */ ;
/** @type {__VLS_StyleScopedClasses['mixed-editor']} */ ;
/** @type {__VLS_StyleScopedClasses['hint']} */ ;
/** @type {__VLS_StyleScopedClasses['mixed-fields']} */ ;
/** @type {__VLS_StyleScopedClasses['slot-list']} */ ;
/** @type {__VLS_StyleScopedClasses['slot-row']} */ ;
/** @type {__VLS_StyleScopedClasses['table-auth-editor']} */ ;
/** @type {__VLS_StyleScopedClasses['row-between']} */ ;
/** @type {__VLS_StyleScopedClasses['hint']} */ ;
/** @type {__VLS_StyleScopedClasses['table-rule-card']} */ ;
/** @type {__VLS_StyleScopedClasses['row-between']} */ ;
/** @type {__VLS_StyleScopedClasses['table-header-preview']} */ ;
/** @type {__VLS_StyleScopedClasses['mixed-fields']} */ ;
/** @type {__VLS_StyleScopedClasses['candidate-check']} */ ;
/** @type {__VLS_StyleScopedClasses['submit-row']} */ ;
/** @type {__VLS_StyleScopedClasses['hint']} */ ;
/** @type {__VLS_StyleScopedClasses['candidate-check']} */ ;
/** @type {__VLS_StyleScopedClasses['hint']} */ ;
/** @type {__VLS_StyleScopedClasses['panel']} */ ;
/** @type {__VLS_StyleScopedClasses['section-head']} */ ;
/** @type {__VLS_StyleScopedClasses['step']} */ ;
/** @type {__VLS_StyleScopedClasses['doc-card']} */ ;
/** @type {__VLS_StyleScopedClasses['doc-head']} */ ;
/** @type {__VLS_StyleScopedClasses['fields']} */ ;
/** @type {__VLS_StyleScopedClasses['upload-grid']} */ ;
/** @type {__VLS_StyleScopedClasses['upload-box']} */ ;
/** @type {__VLS_StyleScopedClasses['upload-icon']} */ ;
/** @type {__VLS_StyleScopedClasses['upload-box']} */ ;
/** @type {__VLS_StyleScopedClasses['upload-icon']} */ ;
/** @type {__VLS_StyleScopedClasses['upload-box']} */ ;
/** @type {__VLS_StyleScopedClasses['rules']} */ ;
/** @type {__VLS_StyleScopedClasses['upload-icon']} */ ;
/** @type {__VLS_StyleScopedClasses['submit-row']} */ ;
/** @type {__VLS_StyleScopedClasses['hint']} */ ;
/** @type {__VLS_StyleScopedClasses['panel']} */ ;
/** @type {__VLS_StyleScopedClasses['section-head']} */ ;
/** @type {__VLS_StyleScopedClasses['step']} */ ;
/** @type {__VLS_StyleScopedClasses['hint']} */ ;
/** @type {__VLS_StyleScopedClasses['panel']} */ ;
/** @type {__VLS_StyleScopedClasses['section-head']} */ ;
/** @type {__VLS_StyleScopedClasses['step']} */ ;
/** @type {__VLS_StyleScopedClasses['summary']} */ ;
/** @type {__VLS_StyleScopedClasses['danger']} */ ;
/** @type {__VLS_StyleScopedClasses['warn']} */ ;
/** @type {__VLS_StyleScopedClasses['finding-group']} */ ;
/** @type {__VLS_StyleScopedClasses['clean']} */ ;
/** @type {__VLS_StyleScopedClasses['finding']} */ ;
/** @type {__VLS_StyleScopedClasses['submit-row']} */ ;
/** @type {__VLS_StyleScopedClasses['hint']} */ ;
var __VLS_dollars;
const __VLS_self = (await import('vue')).defineComponent({
    setup() {
        return {
            smartTender: smartTender,
            smartBid: smartBid,
            smartBusy: smartBusy,
            smartError: smartError,
            smartResult: smartResult,
            smartDrag: smartDrag,
            alignedScroll: alignedScroll,
            scrollAlignedTop: scrollAlignedTop,
            alignedSections: alignedSections,
            sectionFilter: sectionFilter,
            expanded: expanded,
            activeView: activeView,
            smartReady: smartReady,
            goView: goView,
            statusMeta: statusMeta,
            secStatusType: secStatusType,
            sevLabel: sevLabel,
            sevType: sevType,
            cnStatus: cnStatus,
            ruleText: ruleText,
            engineText: engineText,
            roleText: roleText,
            pickFile: pickFile,
            dropFile: dropFile,
            startSmartDetect: startSmartDetect,
            resetSmart: resetSmart,
            smartSummary: smartSummary,
            filteredSections: filteredSections,
            filterCounts: filterCounts,
            filters: filters,
            toggleSection: toggleSection,
            gotoSection: gotoSection,
            openSmartHtml: openSmartHtml,
            rowClass: rowClass,
            assetUrl: assetUrl,
            templateFile: templateFile,
            templateAnalysis: templateAnalysis,
            templateBusy: templateBusy,
            selectedCells: selectedCells,
            selectedParagraphs: selectedParagraphs,
            draftReady: draftReady,
            mixedCell: mixedCell,
            mixedPrefix: mixedPrefix,
            mixedSuffix: mixedSuffix,
            mixedField: mixedField,
            mixedMax: mixedMax,
            compileBusy: compileBusy,
            compiledIndex: compiledIndex,
            candidateForTemplate: candidateForTemplate,
            detectBusy: detectBusy,
            wordStart: wordStart,
            wordEnd: wordEnd,
            wordParaIndex: wordParaIndex,
            wordSlots: wordSlots,
            wordManifestReady: wordManifestReady,
            wordCandidate: wordCandidate,
            wordTableRules: wordTableRules,
            addWordSlot: addWordSlot,
            removeWordSlot: removeWordSlot,
            addWordTableRule: addWordTableRule,
            removeWordTableRule: removeWordTableRule,
            setTemplateFile: setTemplateFile,
            analyzeTemplate: analyzeTemplate,
            generateDraft: generateDraft,
            compileVisualRules: compileVisualRules,
            detectCompiledTemplate: detectCompiledTemplate,
            compileWordRules: compileWordRules,
            detectWordCandidate: detectWordCandidate,
            pairs: pairs,
            busy: busy,
            error: error,
            jobId: jobId,
            jobState: jobState,
            report: report,
            addPair: addPair,
            removePair: removePair,
            setFile: setFile,
            ready: ready,
            submit: submit,
            openHtml: openHtml,
        };
    },
});
export default (await import('vue')).defineComponent({
    setup() {
        return {};
    },
});
; /* PartiallyEnd: #4569/main.vue */
