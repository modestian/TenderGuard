import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import axios from "axios";
const uploads = computed(() => [
    { key: "tender", title: "招标文件", hint: "招标方提供的原始模板", file: smartTender.value },
    { key: "bid", title: "我方投标文件", hint: "投标文件或多个 Word 分册", file: smartBid.value }
]);
function fileSize(bytes) {
    return bytes < 1048576 ? Math.ceil(bytes / 1024) + " KB" : (bytes / 1048576).toFixed(1) + " MB";
}
const api = axios.create({ baseURL: "http://127.0.0.1:8000/api" });
const smartTender = ref(null), smartBids = ref([]);
const smartBid = computed(() => smartBids.value[0] || null);
const multiResult = computed(() => smartResult.value?.bid_files?.length > 1);
const smartBusy = ref(false), smartError = ref(""), smartJobId = ref(""), smartResult = ref(null);
const smartDrag = ref("");
const alignedSections = computed(() => (smartResult.value?.sections || []).filter(s => s.status !== "extra"));
const activeAlignedId = ref("");
const activeAlignedIndex = computed(() => {
    const list = alignedSections.value;
    const i = list.findIndex((s) => String(s.id) === activeAlignedId.value);
    return i >= 0 ? i : 0;
});
const sectionFilter = ref("all");
const expanded = reactive({});
const activeView = ref("home");
const smartReady = computed(() => !!smartTender.value && !!smartBid.value && fileKind(smartTender.value) === fileKind(smartBid.value));
const isExcel = computed(() => smartResult.value?.kind === "excel" || (!smartResult.value && fileKind(smartTender.value || smartBid.value) === "xlsx"));
const smartFileExt = computed(() => smartTender.value?.name.toLowerCase().endsWith(".xlsx") ? "xlsx" : "docx");
const smartLoadingText = computed(() => smartFileExt.value === "xlsx" ? "正在逐个工作表比对单元格、公式、格式与图片，请稍候…" : "正在定位模板章节并核对投标文件，大文件可能需要几分钟…");
function fileKind(file) { return file && file.name.toLowerCase().endsWith(".xlsx") ? "xlsx" : "docx"; }
function goView(view) {
    if ((view === "compare" || view === "risks") && !smartResult.value)
        return;
    activeView.value = view;
    nextTick(() => {
        window.scrollTo({ top: 0, behavior: "smooth" });
        if (view === "compare")
            syncActiveAligned();
    });
}
const statusMeta = {
    critical: { label: "严重风险", type: "danger", hint: "发现可能导致废标的固定内容改动，请立即逐项核对。" },
    review_required: { label: "需人工复核", type: "warning", hint: "固定文字基本一致，但存在格式、结构或增补内容差异，请人工确认。" },
    no_configured_rule_violation: { label: "未发现规则异常", type: "success", hint: "未发现模板固定内容被修改。" }
};
const secStatusType = { critical: "danger", review: "warning", filled: "primary", unchanged: "success", extra: "warning", missing: "danger" };
const sevLabel = { critical: "严重", manual_review: "复核", info: "提示" };
const sevType = { critical: "danger", manual_review: "warning", info: "info" };
const statusText = { queued: "排队中", running: "检测中", completed: "已完成", failed: "失败", critical: "严重风险", review_required: "需人工复核", no_configured_rule_violation: "未发现规则异常", manual_review: "人工复核", info: "提示", filled: "已填写", unchanged: "未改动", extra: "模板外新增", missing: "章节缺失" };
function cnStatus(s) { return statusText[s] || s || "—"; }
const ruleLabels = { ADDED_CONTENT: "新增段落", EXTRA_BID_SECTION: "模板外章节", EXTRA_TABLE_ADDED: "新增表格", FIXED_TEXT_CHANGED: "固定文字改动", FORMAT_OR_LAYOUT_CHANGED: "排版格式差异", IMAGE_OR_SEAL_ADDED: "图片/签章增加", IMAGE_OR_SEAL_MISSING: "图片/签章缺失", PARAGRAPH_EXTRA_TEXT: "段落额外文字", SECTION_TITLE_CHANGED: "章节标题改动", SECTION_TITLE_OPTION_CHANGED: "标题选项填写", TABLE_ROW_OR_HEADER_CHANGED: "表格行/表头改动", TABLE_STRUCTURE_CHANGED: "表格结构变化", TEMPLATE_ITEM_REWRITTEN: "模板条目改写", TEMPLATE_SECTION_MISSING: "模板章节缺失", TEMPLATE_TABLE_MISSING: "模板表格缺失", TEMPLATE_TEXT_MISSING: "模板文字缺失", TABLE_LABEL_FILLED: "表格标签后填写", TABLE_FIXED_CELL_CHANGED: "表格固定单元格改动", TABLE_FIXED_CELL_CLEARED: "表格固定单元格被清空", SHEET_MISSING: "模板工作表缺失", EXTRA_SHEET: "模板外工作表", SHEET_ORDER_CHANGED: "工作表顺序变化", SHEET_STATE_CHANGED: "工作表可见状态变化", SHEET_PROTECTION_CHANGED: "工作表保护状态变化", MERGED_RANGES_CHANGED: "合并单元格变化", PRINT_AREA_CHANGED: "打印区域变化", PAGE_SETUP_CHANGED: "页面设置变化", FIXED_CELL_CHANGED: "固定单元格内容改动", FIXED_CELL_CLEARED: "固定单元格内容被清空", MIXED_TEXT_FILLED: "混合文本填写", FORMULA_CHANGED: "公式改动", CELL_STYLE_CHANGED: "单元格格式改动", FILLED_CELL_STYLE_CHANGED: "填写单元格格式变化", ROW_VISIBILITY_CHANGED: "行隐藏状态变化", COLUMN_VISIBILITY_CHANGED: "列隐藏状态变化", ROW_HEIGHT_CHANGED: "行高变化", COLUMN_WIDTH_CHANGED: "列宽变化", ORIGINAL_IMAGE_REMOVED: "原有图片/签章缺失", IMAGE_ADDED: "新增图片/签章", EXTRA_CELL_CONTENT: "模板外新增内容", EXTERNAL_LINK_TARGET_CHANGED: "外部链接目标变化", EXTERNAL_LINK_PATH_REWRITTEN: "外部链接路径重写", OOXML_FEATURE_INVENTORY_CHANGED: "工作簿对象数量变化", OOXML_FEATURE_PARTS_REVIEW: "工作簿对象部件变化" };
function ruleText(id) { return ruleLabels[id] || "规则核对"; }
function pickFile(which, event, append = false) {
    const target = event.target;
    if (target.files?.length)
        setFiles(which, Array.from(target.files), append);
    target.value = "";
}
function dropFile(which, event) {
    smartDrag.value = "";
    if (event.dataTransfer?.files.length)
        setFiles(which, Array.from(event.dataTransfer.files));
}
function clearReport() {
    smartResult.value = null;
    smartJobId.value = "";
    smartError.value = "";
}
function setFiles(which, files, append = false) {
    if (smartBusy.value)
        return;
    const next = append ? [...smartBids.value, ...files] : files;
    let error = "";
    if (next.some(f => !f.size || f.size > 300 * 1024 * 1024))
        error = "文件不能为空，单个文件不能超过 300 MB";
    else if (next.some(f => !/[.](docx|xlsx)$/i.test(f.name) || f.name.startsWith("~$")))
        error = "请选择 DOCX 或 XLSX 正式文件，排除 Office 临时文件";
    else if (which === "tender" && next.length > 1)
        error = "请选择一份招标模板";
    else if (next.length > 1 && next.some(f => fileKind(f) !== "docx"))
        error = "分册检测仅支持多份 DOCX，Excel 请上传一份工作簿";
    else if (new Set(next.map(f => f.name)).size !== next.length)
        error = "分册文件名重复，请检查所选文件";
    if (error) {
        smartError.value = error;
        return;
    }
    clearReport();
    if (which === "tender")
        smartTender.value = next[0];
    else
        smartBids.value = next;
}
function removeVolume(index) {
    if (smartBusy.value)
        return;
    smartBids.value.splice(index, 1);
    clearReport();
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
        for (const file of smartBids.value)
            fd.append("bid_file", file);
        const endpoint = fileKind(smartTender.value) === "xlsx" ? "/smart/excel-detect" : "/smart/word-detect";
        const { data } = await api.post(endpoint, fd, { timeout: 600000 });
        smartResult.value = data.result;
        smartJobId.value = data.job_id;
        for (const k of Object.keys(expanded))
            delete expanded[k];
        for (const s of (data.result.sections || []))
            expanded[s.id] = s.status === "critical" || s.status === "missing";
        sectionFilter.value = "all";
        activeAlignedId.value = "";
        activeView.value = "compare";
        await nextTick();
        window.scrollTo({ top: 0, behavior: "smooth" });
        syncActiveAligned();
    }
    catch (e) {
        const detail = e?.response?.data?.detail;
        smartError.value = typeof detail === "string" ? detail : (detail ? JSON.stringify(detail) : e.message || "智能检测失败");
    }
    finally {
        smartBusy.value = false;
    }
}
function resetSmart() { smartTender.value = null; smartBids.value = []; smartResult.value = null; smartJobId.value = ""; smartError.value = ""; activeAlignedId.value = ""; activeView.value = "home"; }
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
let jumpLockUntil = 0, scrollRaf = 0;
function syncActiveAligned() {
    if (activeView.value !== "compare" || Date.now() < jumpLockUntil)
        return;
    const list = alignedSections.value;
    if (!list.length)
        return;
    const nav = document.querySelector(".topbar");
    const header = document.querySelector(".aligned-header");
    const stickyHeader = header && getComputedStyle(header).position === "sticky" ? header.offsetHeight : 0;
    const threshold = (nav?.offsetHeight || 0) + stickyHeader + 28;
    let current = list[0];
    for (const sec of list) {
        const el = document.getElementById("aligned-" + sec.id);
        if (el && el.getBoundingClientRect().top <= threshold)
            current = sec;
        else
            break;
    }
    activeAlignedId.value = String(current.id);
}
function onAlignedScroll() {
    if (scrollRaf)
        return;
    scrollRaf = requestAnimationFrame(() => { scrollRaf = 0; syncActiveAligned(); });
}
function jumpToAligned(id) {
    const el = document.getElementById("aligned-" + id);
    if (!el)
        return;
    activeAlignedId.value = String(id);
    jumpLockUntil = Date.now() + 700;
    const header = document.querySelector(".aligned-header");
    const nav = document.querySelector(".topbar");
    const stickyHeader = header && getComputedStyle(header).position === "sticky" ? header.offsetHeight : 0;
    const offset = (nav?.offsetHeight || 0) + stickyHeader + 12;
    window.scrollTo({ top: Math.max(0, el.getBoundingClientRect().top + window.scrollY - offset), behavior: "smooth" });
}
function stepAligned(delta) {
    const list = alignedSections.value;
    if (!list.length)
        return;
    const next = Math.min(list.length - 1, Math.max(0, activeAlignedIndex.value + delta));
    jumpToAligned(list[next].id);
}
watch(activeAlignedId, () => {
    nextTick(() => {
        const list = document.querySelector(".outline-list");
        const item = list?.querySelector('[data-outline="' + activeAlignedId.value + '"]');
        if (!list || !item)
            return;
        const ir = item.getBoundingClientRect(), lr = list.getBoundingClientRect();
        if (ir.top < lr.top)
            list.scrollTop -= lr.top - ir.top + 8;
        else if (ir.bottom > lr.bottom)
            list.scrollTop += ir.bottom - lr.bottom + 8;
    });
});
onMounted(() => window.addEventListener("scroll", onAlignedScroll, { passive: true }));
onUnmounted(() => { window.removeEventListener("scroll", onAlignedScroll); if (scrollRaf)
    cancelAnimationFrame(scrollRaf); });
function rowClass(r) { return `row-${r.status || r.type}`; }
function sheetGridStyle(r) {
    const weights = Array.isArray(r.col_weights) && r.col_weights.length ? r.col_weights : Array.from({ length: Number(r.cols) || 1 }, () => 1);
    return { gridTemplateColumns: weights.map((w) => `${w}fr`).join(" ") };
}
function cellStyle(c) {
    const span = Number(c.span) || 1;
    if (c.col)
        return { gridColumn: `${c.col} / span ${span}` };
    return span > 1 ? { gridColumn: `span ${span}` } : undefined;
}
function assetUrl(url) { return /^(https?:|data:)/i.test(url) ? url : `http://127.0.0.1:8000${url}`; }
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
__VLS_asFunctionalElement(__VLS_intrinsicElements.svg, __VLS_intrinsicElements.svg)({
    width: "32",
    height: "34",
    viewBox: "0 0 32 34",
    fill: "none",
    'aria-hidden': "true",
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.path)({
    d: "M1 6 16 0l15 6v9c0 9-7 15-15 19C8 30 1 24 1 15Z",
    fill: "#2056c7",
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.path)({
    d: "M1 6 16 0l15 6-15 6Z",
    fill: "#528cf4",
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.path)({
    d: "m8 16 6 6 10-11",
    stroke: "white",
    'stroke-width': "3.2",
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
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
(__VLS_ctx.isExcel ? "工作表对照" : "章节对照");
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
__VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
    ...{ class: "local" },
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.svg, __VLS_intrinsicElements.svg)({
    viewBox: "0 0 24 24",
    'aria-hidden': "true",
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.rect)({
    x: "2",
    y: "4",
    width: "20",
    height: "14",
    rx: "2",
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.path)({
    d: "M8 21h8M12 18v3",
});
__VLS_asFunctionalElement(__VLS_intrinsicElements.main, __VLS_intrinsicElements.main)({});
if (__VLS_ctx.activeView === 'home') {
    __VLS_asFunctionalElement(__VLS_intrinsicElements.section, __VLS_intrinsicElements.section)({
        ...{ class: "upload-home" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "smart-head" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.h1, __VLS_intrinsicElements.h1)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "upload-panel" },
        'aria-busy': (__VLS_ctx.smartBusy),
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "smart-uploads" },
    });
    for (const [item, i] of __VLS_getVForSourceType((__VLS_ctx.uploads))) {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            key: (item.key),
            ...{ class: "upload-field" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.h2, __VLS_intrinsicElements.h2)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
        (i + 1);
        (item.title);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.label, __VLS_intrinsicElements.label)({
            ...{ onDragover: (...[$event]) => {
                    if (!(__VLS_ctx.activeView === 'home'))
                        return;
                    __VLS_ctx.smartDrag = item.key;
                } },
            ...{ onDragleave: (...[$event]) => {
                    if (!(__VLS_ctx.activeView === 'home'))
                        return;
                    __VLS_ctx.smartDrag = '';
                } },
            ...{ onDrop: (...[$event]) => {
                    if (!(__VLS_ctx.activeView === 'home'))
                        return;
                    __VLS_ctx.dropFile(item.key, $event);
                } },
            ...{ class: "smart-drop" },
            ...{ class: ([item.key, { active: __VLS_ctx.smartDrag === item.key, filled: item.file }]) },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.input)({
            ...{ onChange: (...[$event]) => {
                    if (!(__VLS_ctx.activeView === 'home'))
                        return;
                    __VLS_ctx.pickFile(item.key, $event);
                } },
            type: "file",
            multiple: (item.key === 'bid'),
            accept: ".docx,.xlsx",
            'aria-label': ('选择' + item.title),
            disabled: (__VLS_ctx.smartBusy),
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.svg, __VLS_intrinsicElements.svg)({
            ...{ class: "file-art" },
            viewBox: "0 0 88 76",
            'aria-hidden': "true",
            fill: "none",
            stroke: "currentColor",
            'stroke-linejoin': "round",
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.rect)({
            x: "20",
            y: "10",
            width: "40",
            height: "52",
            rx: "3",
            transform: "rotate(-12 40 36)",
            fill: "currentColor",
            opacity: ".14",
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.path)({
            d: "M28 5h31l12 12v44H28z",
            fill: "white",
            'stroke-width': "1.8",
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.path)({
            d: "M59 5v12h12",
            fill: "currentColor",
            'fill-opacity': ".18",
            'stroke-width': "1.8",
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.path)({
            d: "M36 19h14M36 28h26M36 35h26M36 42h18",
            'stroke-width': "2.5",
            opacity: ".6",
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.circle)({
            cx: "64",
            cy: "55",
            r: "14",
            fill: "currentColor",
            stroke: "white",
            'stroke-width': "3",
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.path)({
            d: (item.file ? 'm58 55 4 4 8-9' : i ? 'm59 59 1-4 8-8 3 3-8 8z' : 'M58 52h12M58 57h8'),
            stroke: "white",
            'stroke-width': "2",
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({
            title: (item.file?.name),
        });
        (i && __VLS_ctx.smartBids.length > 1 ? "已选 " + __VLS_ctx.smartBids.length + " 份分册" : item.file?.name || item.hint);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        (item.file ? __VLS_ctx.fileKind(item.file).toUpperCase() + " · " + __VLS_ctx.fileSize(i ? __VLS_ctx.smartBids.reduce((n, f) => n + f.size, 0) : item.file.size) : "将文件拖到此处，或点击选择");
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
            ...{ class: "drop-action" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.svg, __VLS_intrinsicElements.svg)({
            viewBox: "0 0 24 24",
            'aria-hidden': "true",
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.path)({
            d: "M12 16V3m-5 5 5-5 5 5M4 14v6h16v-6",
        });
        (item.file ? (i && __VLS_ctx.smartBids.length > 1 ? "重新选择" : "更换文件") : "选择文件");
    }
    if (__VLS_ctx.smartBid && __VLS_ctx.fileKind(__VLS_ctx.smartBid) === 'docx') {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.section, __VLS_intrinsicElements.section)({
            ...{ class: "volumes" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
        (__VLS_ctx.smartBids.length);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.label, __VLS_intrinsicElements.label)({
            ...{ class: "append-volume" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.input)({
            ...{ onChange: (...[$event]) => {
                    if (!(__VLS_ctx.activeView === 'home'))
                        return;
                    if (!(__VLS_ctx.smartBid && __VLS_ctx.fileKind(__VLS_ctx.smartBid) === 'docx'))
                        return;
                    __VLS_ctx.pickFile('bid', $event, true);
                } },
            type: "file",
            accept: ".docx",
            multiple: true,
            disabled: (__VLS_ctx.smartBusy),
        });
        for (const [file, index] of __VLS_getVForSourceType((__VLS_ctx.smartBids))) {
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                key: (file.name),
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
            (file.name);
            __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
            (__VLS_ctx.fileSize(file.size));
            __VLS_asFunctionalElement(__VLS_intrinsicElements.button, __VLS_intrinsicElements.button)({
                ...{ onClick: (...[$event]) => {
                        if (!(__VLS_ctx.activeView === 'home'))
                            return;
                        if (!(__VLS_ctx.smartBid && __VLS_ctx.fileKind(__VLS_ctx.smartBid) === 'docx'))
                            return;
                        __VLS_ctx.removeVolume(index);
                    } },
                type: "button",
                disabled: (__VLS_ctx.smartBusy),
                'aria-label': ('移除' + file.name),
            });
        }
    }
    if (__VLS_ctx.smartTender && __VLS_ctx.smartBid && !__VLS_ctx.smartReady) {
        const __VLS_0 = {}.ElAlert;
        /** @type {[typeof __VLS_components.ElAlert, typeof __VLS_components.elAlert, ]} */ ;
        // @ts-ignore
        const __VLS_1 = __VLS_asFunctionalComponent(__VLS_0, new __VLS_0({
            title: "招标模板和投标文件格式不一致，请统一使用 DOCX 或 XLSX",
            type: "warning",
            showIcon: true,
            closable: (false),
        }));
        const __VLS_2 = __VLS_1({
            title: "招标模板和投标文件格式不一致，请统一使用 DOCX 或 XLSX",
            type: "warning",
            showIcon: true,
            closable: (false),
        }, ...__VLS_functionalComponentArgsRest(__VLS_1));
    }
    if (__VLS_ctx.smartError) {
        const __VLS_4 = {}.ElAlert;
        /** @type {[typeof __VLS_components.ElAlert, typeof __VLS_components.elAlert, ]} */ ;
        // @ts-ignore
        const __VLS_5 = __VLS_asFunctionalComponent(__VLS_4, new __VLS_4({
            ...{ 'onClose': {} },
            title: (__VLS_ctx.smartError),
            type: "error",
            showIcon: true,
        }));
        const __VLS_6 = __VLS_5({
            ...{ 'onClose': {} },
            title: (__VLS_ctx.smartError),
            type: "error",
            showIcon: true,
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
        ...{ class: "smart-actions" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "hint" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "smart-buttons" },
    });
    if (__VLS_ctx.smartTender || __VLS_ctx.smartBid) {
        const __VLS_12 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_13 = __VLS_asFunctionalComponent(__VLS_12, new __VLS_12({
            ...{ 'onClick': {} },
            disabled: (__VLS_ctx.smartBusy),
        }));
        const __VLS_14 = __VLS_13({
            ...{ 'onClick': {} },
            disabled: (__VLS_ctx.smartBusy),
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
    (__VLS_ctx.smartBusy ? "正在比对…" : "开始检测");
    if (!__VLS_ctx.smartBusy) {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.svg, __VLS_intrinsicElements.svg)({
            viewBox: "0 0 24 24",
            'aria-hidden': "true",
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.path)({
            d: "M3 12h17m-7-7 7 7-7 7",
        });
    }
    var __VLS_23;
    if (__VLS_ctx.smartBusy) {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "smart-loading" },
            role: "status",
        });
        (__VLS_ctx.smartLoadingText);
    }
    __VLS_asFunctionalElement(__VLS_intrinsicElements.section, __VLS_intrinsicElements.section)({
        ...{ class: "scope" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.h2, __VLS_intrinsicElements.h2)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
        ...{ class: "formats" },
    });
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
    __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
}
else if (__VLS_ctx.activeView === 'compare') {
    if (__VLS_ctx.smartResult) {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.section, __VLS_intrinsicElements.section)({
            id: "smart-result",
            ...{ class: "smart-result" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "compare-layout" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.section, __VLS_intrinsicElements.section)({
            ...{ class: "preview-panel compare-frame" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "preview-head" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.h3, __VLS_intrinsicElements.h3)({});
        (__VLS_ctx.isExcel ? "工作表对照" : "章节对照");
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "preview-tools" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
            ...{ class: "seg-legend" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.i, __VLS_intrinsicElements.i)({
            ...{ class: "seg-swatch fill" },
        });
        (__VLS_ctx.isExcel ? "填写/新增单元格" : "【】内可填写/填写值");
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
            ...{ class: "seg-legend" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.i, __VLS_intrinsicElements.i)({
            ...{ class: "seg-swatch bad" },
        });
        (__VLS_ctx.isExcel ? "固定内容或格式异常" : "固定文字异常");
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "aligned-scroll" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "aligned-header" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
        (__VLS_ctx.isExcel ? "招标模板工作表（原文）" : "招标文件格式章节（原文）");
        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
        (__VLS_ctx.isExcel ? "我方投标工作簿（对应内容）" : "我方投标文件（对应内容）");
        for (const [sec] of __VLS_getVForSourceType((__VLS_ctx.alignedSections))) {
            ('al-' + sec.id);
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                id: ('aligned-' + sec.id),
                ...{ class: "aligned-sec-title" },
                ...{ class: (sec.status) },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
            (String(sec.index).padStart(2, "0"));
            (sec.title);
            if (__VLS_ctx.multiResult && sec.source_file) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({
                    ...{ class: "source-file" },
                });
                (sec.source_file);
            }
            const __VLS_28 = {}.ElTag;
            /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
            // @ts-ignore
            const __VLS_29 = __VLS_asFunctionalComponent(__VLS_28, new __VLS_28({
                size: "small",
                type: (__VLS_ctx.secStatusType[sec.status]),
            }));
            const __VLS_30 = __VLS_29({
                size: "small",
                type: (__VLS_ctx.secStatusType[sec.status]),
            }, ...__VLS_functionalComponentArgsRest(__VLS_29));
            __VLS_31.slots.default;
            (sec.status_label);
            var __VLS_31;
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
                else if (r.type === 'sheet_row') {
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-row sheet-row" },
                        ...{ class: (__VLS_ctx.rowClass(r)) },
                    });
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-cell t" },
                        'data-row': (r.row),
                    });
                    if (r.t_cells?.length) {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                            ...{ class: "sheet-cells" },
                            ...{ style: (__VLS_ctx.sheetGridStyle(r)) },
                        });
                        for (const [c] of __VLS_getVForSourceType((r.t_cells))) {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                key: ('t-' + c.coord),
                                ...{ class: "xcell" },
                                ...{ class: ('x-' + c.kind) },
                                ...{ style: (__VLS_ctx.cellStyle(c)) },
                                title: (c.coord),
                            });
                            (c.value);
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
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-cell b" },
                        'data-row': (r.row),
                    });
                    if (r.b_cells?.length) {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                            ...{ class: "sheet-cells" },
                            ...{ style: (__VLS_ctx.sheetGridStyle(r)) },
                        });
                        for (const [c] of __VLS_getVForSourceType((r.b_cells))) {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                key: ('b-' + c.coord),
                                ...{ class: "xcell" },
                                ...{ class: ('x-' + c.kind) },
                                ...{ style: (__VLS_ctx.cellStyle(c)) },
                                title: (c.coord),
                            });
                            (c.value);
                        }
                    }
                    else {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                            ...{ class: "empty" },
                        });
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
                else if (r.type === 'table_row') {
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-row sheet-row" },
                        ...{ class: (__VLS_ctx.rowClass(r)) },
                    });
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-cell t" },
                        'data-row': (r.row),
                    });
                    if (r.t_cells?.length) {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                            ...{ class: "sheet-cells" },
                            ...{ style: (__VLS_ctx.sheetGridStyle(r)) },
                        });
                        for (const [c, ci] of __VLS_getVForSourceType((r.t_cells))) {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                key: ('wt-' + ci),
                                ...{ class: "xcell" },
                                ...{ class: (['x-' + (c.kind || 'fixed'), { 'x-blank': !c.value }]) },
                                ...{ style: (__VLS_ctx.cellStyle(c)) },
                                title: (c.coord),
                            });
                            (c.value);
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
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                        ...{ class: "aligned-cell b" },
                        'data-row': (r.row),
                    });
                    if (r.b_cells?.length) {
                        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                            ...{ class: "sheet-cells" },
                            ...{ style: (__VLS_ctx.sheetGridStyle(r)) },
                        });
                        for (const [c, ci] of __VLS_getVForSourceType((r.b_cells))) {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                key: ('wb-' + ci),
                                ...{ class: "xcell" },
                                ...{ class: (['x-' + (c.kind || 'fixed'), { 'x-blank': !c.value }]) },
                                ...{ style: (__VLS_ctx.cellStyle(c)) },
                                title: (c.coord),
                            });
                            (c.value);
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
        if (__VLS_ctx.alignedSections.length) {
            __VLS_asFunctionalElement(__VLS_intrinsicElements.aside, __VLS_intrinsicElements.aside)({
                ...{ class: "compare-nav" },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "nav-head" },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
            (__VLS_ctx.isExcel ? "工作表导航" : "章节导航");
            __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
            (__VLS_ctx.activeAlignedIndex + 1);
            (__VLS_ctx.alignedSections.length);
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "nav-steps" },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.button, __VLS_intrinsicElements.button)({
                ...{ onClick: (...[$event]) => {
                        if (!!(__VLS_ctx.activeView === 'home'))
                            return;
                        if (!(__VLS_ctx.activeView === 'compare'))
                            return;
                        if (!(__VLS_ctx.smartResult))
                            return;
                        if (!(__VLS_ctx.alignedSections.length))
                            return;
                        __VLS_ctx.stepAligned(-1);
                    } },
                type: "button",
                disabled: (__VLS_ctx.activeAlignedIndex <= 0),
            });
            (__VLS_ctx.isExcel ? "← 上一表" : "← 上一节");
            __VLS_asFunctionalElement(__VLS_intrinsicElements.button, __VLS_intrinsicElements.button)({
                ...{ onClick: (...[$event]) => {
                        if (!!(__VLS_ctx.activeView === 'home'))
                            return;
                        if (!(__VLS_ctx.activeView === 'compare'))
                            return;
                        if (!(__VLS_ctx.smartResult))
                            return;
                        if (!(__VLS_ctx.alignedSections.length))
                            return;
                        __VLS_ctx.stepAligned(1);
                    } },
                type: "button",
                disabled: (__VLS_ctx.activeAlignedIndex >= __VLS_ctx.alignedSections.length - 1),
            });
            (__VLS_ctx.isExcel ? "下一表 →" : "下一节 →");
            if (__VLS_ctx.alignedSections[__VLS_ctx.activeAlignedIndex]) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                    ...{ class: "nav-current" },
                });
                __VLS_asFunctionalElement(__VLS_intrinsicElements.em, __VLS_intrinsicElements.em)({});
                (String(__VLS_ctx.alignedSections[__VLS_ctx.activeAlignedIndex].index).padStart(2, "0"));
                __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
                (__VLS_ctx.alignedSections[__VLS_ctx.activeAlignedIndex].title);
            }
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "outline-list" },
            });
            for (const [sec] of __VLS_getVForSourceType((__VLS_ctx.alignedSections))) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.button, __VLS_intrinsicElements.button)({
                    ...{ onClick: (...[$event]) => {
                            if (!!(__VLS_ctx.activeView === 'home'))
                                return;
                            if (!(__VLS_ctx.activeView === 'compare'))
                                return;
                            if (!(__VLS_ctx.smartResult))
                                return;
                            if (!(__VLS_ctx.alignedSections.length))
                                return;
                            __VLS_ctx.jumpToAligned(sec.id);
                        } },
                    key: ('outline-' + sec.id),
                    type: "button",
                    ...{ class: "outline-item" },
                    ...{ class: ([sec.status, { active: String(sec.id) === __VLS_ctx.activeAlignedId }]) },
                    'data-outline': (String(sec.id)),
                });
                __VLS_asFunctionalElement(__VLS_intrinsicElements.em, __VLS_intrinsicElements.em)({});
                (String(sec.index).padStart(2, "0"));
                __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
                (sec.title);
                __VLS_asFunctionalElement(__VLS_intrinsicElements.i, __VLS_intrinsicElements.i)({});
            }
        }
    }
    else {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "empty-view" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
        const __VLS_32 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_33 = __VLS_asFunctionalComponent(__VLS_32, new __VLS_32({
            ...{ 'onClick': {} },
            type: "primary",
        }));
        const __VLS_34 = __VLS_33({
            ...{ 'onClick': {} },
            type: "primary",
        }, ...__VLS_functionalComponentArgsRest(__VLS_33));
        let __VLS_36;
        let __VLS_37;
        let __VLS_38;
        const __VLS_39 = {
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
        __VLS_35.slots.default;
        var __VLS_35;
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
        __VLS_asFunctionalElement(__VLS_intrinsicElements.h2, __VLS_intrinsicElements.h2)({});
        (__VLS_ctx.isExcel ? "风险清单与工作表明细" : "风险清单与章节明细");
        __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
        (__VLS_ctx.isExcel ? "工作表" : "章节");
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "smart-buttons" },
        });
        const __VLS_40 = {}.ElTag;
        /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
        // @ts-ignore
        const __VLS_41 = __VLS_asFunctionalComponent(__VLS_40, new __VLS_40({
            type: (__VLS_ctx.statusMeta[__VLS_ctx.smartResult.status]?.type),
            size: "large",
            effect: "dark",
        }));
        const __VLS_42 = __VLS_41({
            type: (__VLS_ctx.statusMeta[__VLS_ctx.smartResult.status]?.type),
            size: "large",
            effect: "dark",
        }, ...__VLS_functionalComponentArgsRest(__VLS_41));
        __VLS_43.slots.default;
        (__VLS_ctx.statusMeta[__VLS_ctx.smartResult.status]?.label || __VLS_ctx.cnStatus(__VLS_ctx.smartResult.status));
        var __VLS_43;
        const __VLS_44 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_45 = __VLS_asFunctionalComponent(__VLS_44, new __VLS_44({
            ...{ 'onClick': {} },
            plain: true,
        }));
        const __VLS_46 = __VLS_45({
            ...{ 'onClick': {} },
            plain: true,
        }, ...__VLS_functionalComponentArgsRest(__VLS_45));
        let __VLS_48;
        let __VLS_49;
        let __VLS_50;
        const __VLS_51 = {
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
        __VLS_47.slots.default;
        (__VLS_ctx.isExcel ? "工作表" : "章节");
        var __VLS_47;
        const __VLS_52 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_53 = __VLS_asFunctionalComponent(__VLS_52, new __VLS_52({
            ...{ 'onClick': {} },
            type: "primary",
            plain: true,
        }));
        const __VLS_54 = __VLS_53({
            ...{ 'onClick': {} },
            type: "primary",
            plain: true,
        }, ...__VLS_functionalComponentArgsRest(__VLS_53));
        let __VLS_56;
        let __VLS_57;
        let __VLS_58;
        const __VLS_59 = {
            onClick: (__VLS_ctx.openSmartHtml)
        };
        __VLS_55.slots.default;
        var __VLS_55;
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "smart-cards risk-summary" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.strong, __VLS_intrinsicElements.strong)({});
        (__VLS_ctx.smartSummary.template_sections);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        (__VLS_ctx.isExcel ? "工作表" : "模板章节");
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({});
        __VLS_asFunctionalElement(__VLS_intrinsicElements.strong, __VLS_intrinsicElements.strong)({});
        (__VLS_ctx.smartSummary.matched_sections);
        __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
        (__VLS_ctx.isExcel ? "已匹配工作表" : "已匹配章节");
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
        (__VLS_ctx.isExcel ? "模板外工作表" : "模板外章节");
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "auto-info" },
        });
        if (__VLS_ctx.isExcel) {
            __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
            (__VLS_ctx.smartResult.format_chapter?.heading);
            (__VLS_ctx.smartResult.format_chapter?.section_count);
        }
        else {
            __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
            (__VLS_ctx.smartResult.format_chapter?.heading);
            ((__VLS_ctx.smartResult.format_chapter?.paragraph_start ?? 0) + 1);
            (__VLS_ctx.smartResult.format_chapter?.section_count);
        }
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
                ...{ onKeydown: (...[$event]) => {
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
                ...{ onKeydown: (...[$event]) => {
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
                role: "button",
                tabindex: "0",
                key: (j),
                ...{ class: "risk-item" },
                ...{ class: (f.severity) },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "risk-top" },
            });
            const __VLS_60 = {}.ElTag;
            /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
            // @ts-ignore
            const __VLS_61 = __VLS_asFunctionalComponent(__VLS_60, new __VLS_60({
                size: "small",
                type: (__VLS_ctx.sevType[f.severity]),
            }));
            const __VLS_62 = __VLS_61({
                size: "small",
                type: (__VLS_ctx.sevType[f.severity]),
            }, ...__VLS_functionalComponentArgsRest(__VLS_61));
            __VLS_63.slots.default;
            (__VLS_ctx.sevLabel[f.severity] || __VLS_ctx.cnStatus(f.severity));
            var __VLS_63;
            __VLS_asFunctionalElement(__VLS_intrinsicElements.b, __VLS_intrinsicElements.b)({});
            (f.section_title);
            __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
            (f.message);
            if (__VLS_ctx.multiResult && f.source_file) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({
                    ...{ class: "source-file" },
                });
                (f.source_file);
            }
            __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
            (f.section_index);
            (__VLS_ctx.isExcel ? "张表" : "节");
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
            (ft.key === "missing" && __VLS_ctx.isExcel ? "工作表缺失" : ft.key === "extra" && __VLS_ctx.isExcel ? "模板外工作表" : ft.label);
            __VLS_asFunctionalElement(__VLS_intrinsicElements.em, __VLS_intrinsicElements.em)({});
            (__VLS_ctx.filterCounts[ft.key] || 0);
        }
        if (!__VLS_ctx.filteredSections.length) {
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ class: "empty-filter" },
            });
            (__VLS_ctx.isExcel ? "工作表" : "章节");
        }
        for (const [sec] of __VLS_getVForSourceType((__VLS_ctx.filteredSections))) {
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                key: (sec.id),
                id: ('smart-' + sec.id),
                ...{ class: "sec-card" },
                ...{ class: ([sec.status, { open: __VLS_ctx.expanded[sec.id] }]) },
            });
            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                ...{ onKeydown: (...[$event]) => {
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
                ...{ onKeydown: (...[$event]) => {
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
                role: "button",
                tabindex: "0",
                'aria-expanded': (!!__VLS_ctx.expanded[sec.id]),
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
            if (__VLS_ctx.multiResult && sec.source_file) {
                __VLS_asFunctionalElement(__VLS_intrinsicElements.small, __VLS_intrinsicElements.small)({});
                (sec.source_file);
            }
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
            (__VLS_ctx.isExcel ? "格" : "段");
            (sec.bid_blocks);
            (__VLS_ctx.isExcel ? "格" : "段");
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
            const __VLS_64 = {}.ElTag;
            /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
            // @ts-ignore
            const __VLS_65 = __VLS_asFunctionalComponent(__VLS_64, new __VLS_64({
                type: (__VLS_ctx.secStatusType[sec.status]),
                size: "small",
            }));
            const __VLS_66 = __VLS_65({
                type: (__VLS_ctx.secStatusType[sec.status]),
                size: "small",
            }, ...__VLS_functionalComponentArgsRest(__VLS_65));
            __VLS_67.slots.default;
            (sec.status_label);
            var __VLS_67;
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
                    const __VLS_68 = {}.ElTag;
                    /** @type {[typeof __VLS_components.ElTag, typeof __VLS_components.elTag, typeof __VLS_components.ElTag, typeof __VLS_components.elTag, ]} */ ;
                    // @ts-ignore
                    const __VLS_69 = __VLS_asFunctionalComponent(__VLS_68, new __VLS_68({
                        size: "small",
                        type: (__VLS_ctx.sevType[f.severity]),
                    }));
                    const __VLS_70 = __VLS_69({
                        size: "small",
                        type: (__VLS_ctx.sevType[f.severity]),
                    }, ...__VLS_functionalComponentArgsRest(__VLS_69));
                    __VLS_71.slots.default;
                    (__VLS_ctx.sevLabel[f.severity] || __VLS_ctx.cnStatus(f.severity));
                    var __VLS_71;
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
                    (__VLS_ctx.isExcel ? "招标模板工作表（原文）" : "招标模板原文 / 规定格式");
                    __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({});
                    (__VLS_ctx.isExcel ? "我方投标工作簿（对应内容）" : "我方投标文件");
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
                        else if (r.type === 'sheet_row') {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "diff-row sheet-row" },
                                ...{ class: (__VLS_ctx.rowClass(r)) },
                            });
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "cell t" },
                                'data-row': (r.row),
                            });
                            if (r.t_cells?.length) {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                    ...{ class: "sheet-cells" },
                                    ...{ style: (__VLS_ctx.sheetGridStyle(r)) },
                                });
                                for (const [c] of __VLS_getVForSourceType((r.t_cells))) {
                                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                        key: ('rt-' + c.coord),
                                        ...{ class: "xcell" },
                                        ...{ class: ('x-' + c.kind) },
                                        ...{ style: (__VLS_ctx.cellStyle(c)) },
                                        title: (c.coord),
                                    });
                                    (c.value);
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
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "cell b" },
                                'data-row': (r.row),
                            });
                            if (r.b_cells?.length) {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                    ...{ class: "sheet-cells" },
                                    ...{ style: (__VLS_ctx.sheetGridStyle(r)) },
                                });
                                for (const [c] of __VLS_getVForSourceType((r.b_cells))) {
                                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                        key: ('rb-' + c.coord),
                                        ...{ class: "xcell" },
                                        ...{ class: ('x-' + c.kind) },
                                        ...{ style: (__VLS_ctx.cellStyle(c)) },
                                        title: (c.coord),
                                    });
                                    (c.value);
                                }
                            }
                            else {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.span, __VLS_intrinsicElements.span)({
                                    ...{ class: "empty" },
                                });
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
                        else if (r.type === 'table_row') {
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "diff-row sheet-row" },
                                ...{ class: (__VLS_ctx.rowClass(r)) },
                            });
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "cell t" },
                                'data-row': (r.row),
                            });
                            if (r.t_cells?.length) {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                    ...{ class: "sheet-cells" },
                                    ...{ style: (__VLS_ctx.sheetGridStyle(r)) },
                                });
                                for (const [c, ci] of __VLS_getVForSourceType((r.t_cells))) {
                                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                        key: ('rwt-' + ci),
                                        ...{ class: "xcell" },
                                        ...{ class: (['x-' + (c.kind || 'fixed'), { 'x-blank': !c.value }]) },
                                        ...{ style: (__VLS_ctx.cellStyle(c)) },
                                        title: (c.coord),
                                    });
                                    (c.value);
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
                            __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                ...{ class: "cell b" },
                                'data-row': (r.row),
                            });
                            if (r.b_cells?.length) {
                                __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                    ...{ class: "sheet-cells" },
                                    ...{ style: (__VLS_ctx.sheetGridStyle(r)) },
                                });
                                for (const [c, ci] of __VLS_getVForSourceType((r.b_cells))) {
                                    __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
                                        key: ('rwb-' + ci),
                                        ...{ class: "xcell" },
                                        ...{ class: (['x-' + (c.kind || 'fixed'), { 'x-blank': !c.value }]) },
                                        ...{ style: (__VLS_ctx.cellStyle(c)) },
                                        title: (c.coord),
                                    });
                                    (c.value);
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
                    (__VLS_ctx.isExcel ? "工作表" : "章节");
                }
            }
        }
    }
    else {
        __VLS_asFunctionalElement(__VLS_intrinsicElements.div, __VLS_intrinsicElements.div)({
            ...{ class: "empty-view" },
        });
        __VLS_asFunctionalElement(__VLS_intrinsicElements.p, __VLS_intrinsicElements.p)({});
        const __VLS_72 = {}.ElButton;
        /** @type {[typeof __VLS_components.ElButton, typeof __VLS_components.elButton, typeof __VLS_components.ElButton, typeof __VLS_components.elButton, ]} */ ;
        // @ts-ignore
        const __VLS_73 = __VLS_asFunctionalComponent(__VLS_72, new __VLS_72({
            ...{ 'onClick': {} },
            type: "primary",
        }));
        const __VLS_74 = __VLS_73({
            ...{ 'onClick': {} },
            type: "primary",
        }, ...__VLS_functionalComponentArgsRest(__VLS_73));
        let __VLS_76;
        let __VLS_77;
        let __VLS_78;
        const __VLS_79 = {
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
        __VLS_75.slots.default;
        var __VLS_75;
    }
}
__VLS_asFunctionalElement(__VLS_intrinsicElements.footer, __VLS_intrinsicElements.footer)({});
/** @type {__VLS_StyleScopedClasses['shell']} */ ;
/** @type {__VLS_StyleScopedClasses['topbar']} */ ;
/** @type {__VLS_StyleScopedClasses['topbar-inner']} */ ;
/** @type {__VLS_StyleScopedClasses['brand']} */ ;
/** @type {__VLS_StyleScopedClasses['main-nav']} */ ;
/** @type {__VLS_StyleScopedClasses['nav-item']} */ ;
/** @type {__VLS_StyleScopedClasses['active']} */ ;
/** @type {__VLS_StyleScopedClasses['nav-item']} */ ;
/** @type {__VLS_StyleScopedClasses['active']} */ ;
/** @type {__VLS_StyleScopedClasses['nav-item']} */ ;
/** @type {__VLS_StyleScopedClasses['active']} */ ;
/** @type {__VLS_StyleScopedClasses['crit']} */ ;
/** @type {__VLS_StyleScopedClasses['warn']} */ ;
/** @type {__VLS_StyleScopedClasses['local']} */ ;
/** @type {__VLS_StyleScopedClasses['upload-home']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-head']} */ ;
/** @type {__VLS_StyleScopedClasses['upload-panel']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-uploads']} */ ;
/** @type {__VLS_StyleScopedClasses['upload-field']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-drop']} */ ;
/** @type {__VLS_StyleScopedClasses['active']} */ ;
/** @type {__VLS_StyleScopedClasses['filled']} */ ;
/** @type {__VLS_StyleScopedClasses['file-art']} */ ;
/** @type {__VLS_StyleScopedClasses['drop-action']} */ ;
/** @type {__VLS_StyleScopedClasses['volumes']} */ ;
/** @type {__VLS_StyleScopedClasses['append-volume']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-actions']} */ ;
/** @type {__VLS_StyleScopedClasses['hint']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-buttons']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-loading']} */ ;
/** @type {__VLS_StyleScopedClasses['scope']} */ ;
/** @type {__VLS_StyleScopedClasses['formats']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-result']} */ ;
/** @type {__VLS_StyleScopedClasses['compare-layout']} */ ;
/** @type {__VLS_StyleScopedClasses['preview-panel']} */ ;
/** @type {__VLS_StyleScopedClasses['compare-frame']} */ ;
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
/** @type {__VLS_StyleScopedClasses['source-file']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-row']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['t']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-imgs']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['b']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-imgs']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-row']} */ ;
/** @type {__VLS_StyleScopedClasses['sheet-row']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['t']} */ ;
/** @type {__VLS_StyleScopedClasses['sheet-cells']} */ ;
/** @type {__VLS_StyleScopedClasses['xcell']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['b']} */ ;
/** @type {__VLS_StyleScopedClasses['sheet-cells']} */ ;
/** @type {__VLS_StyleScopedClasses['xcell']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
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
/** @type {__VLS_StyleScopedClasses['sheet-row']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['t']} */ ;
/** @type {__VLS_StyleScopedClasses['sheet-cells']} */ ;
/** @type {__VLS_StyleScopedClasses['xcell']} */ ;
/** @type {__VLS_StyleScopedClasses['x-blank']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['aligned-cell']} */ ;
/** @type {__VLS_StyleScopedClasses['b']} */ ;
/** @type {__VLS_StyleScopedClasses['sheet-cells']} */ ;
/** @type {__VLS_StyleScopedClasses['xcell']} */ ;
/** @type {__VLS_StyleScopedClasses['x-blank']} */ ;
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
/** @type {__VLS_StyleScopedClasses['compare-nav']} */ ;
/** @type {__VLS_StyleScopedClasses['nav-head']} */ ;
/** @type {__VLS_StyleScopedClasses['nav-steps']} */ ;
/** @type {__VLS_StyleScopedClasses['nav-current']} */ ;
/** @type {__VLS_StyleScopedClasses['outline-list']} */ ;
/** @type {__VLS_StyleScopedClasses['outline-item']} */ ;
/** @type {__VLS_StyleScopedClasses['active']} */ ;
/** @type {__VLS_StyleScopedClasses['empty-view']} */ ;
/** @type {__VLS_StyleScopedClasses['view-page']} */ ;
/** @type {__VLS_StyleScopedClasses['view-head']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-buttons']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-cards']} */ ;
/** @type {__VLS_StyleScopedClasses['risk-summary']} */ ;
/** @type {__VLS_StyleScopedClasses['crit']} */ ;
/** @type {__VLS_StyleScopedClasses['warn']} */ ;
/** @type {__VLS_StyleScopedClasses['auto-info']} */ ;
/** @type {__VLS_StyleScopedClasses['smart-grid']} */ ;
/** @type {__VLS_StyleScopedClasses['risk-side']} */ ;
/** @type {__VLS_StyleScopedClasses['clean']} */ ;
/** @type {__VLS_StyleScopedClasses['risk-item']} */ ;
/** @type {__VLS_StyleScopedClasses['risk-top']} */ ;
/** @type {__VLS_StyleScopedClasses['source-file']} */ ;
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
/** @type {__VLS_StyleScopedClasses['sheet-row']} */ ;
/** @type {__VLS_StyleScopedClasses['cell']} */ ;
/** @type {__VLS_StyleScopedClasses['t']} */ ;
/** @type {__VLS_StyleScopedClasses['sheet-cells']} */ ;
/** @type {__VLS_StyleScopedClasses['xcell']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['cell']} */ ;
/** @type {__VLS_StyleScopedClasses['b']} */ ;
/** @type {__VLS_StyleScopedClasses['sheet-cells']} */ ;
/** @type {__VLS_StyleScopedClasses['xcell']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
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
/** @type {__VLS_StyleScopedClasses['sheet-row']} */ ;
/** @type {__VLS_StyleScopedClasses['cell']} */ ;
/** @type {__VLS_StyleScopedClasses['t']} */ ;
/** @type {__VLS_StyleScopedClasses['sheet-cells']} */ ;
/** @type {__VLS_StyleScopedClasses['xcell']} */ ;
/** @type {__VLS_StyleScopedClasses['x-blank']} */ ;
/** @type {__VLS_StyleScopedClasses['empty']} */ ;
/** @type {__VLS_StyleScopedClasses['cell']} */ ;
/** @type {__VLS_StyleScopedClasses['b']} */ ;
/** @type {__VLS_StyleScopedClasses['sheet-cells']} */ ;
/** @type {__VLS_StyleScopedClasses['xcell']} */ ;
/** @type {__VLS_StyleScopedClasses['x-blank']} */ ;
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
var __VLS_dollars;
const __VLS_self = (await import('vue')).defineComponent({
    setup() {
        return {
            uploads: uploads,
            fileSize: fileSize,
            smartTender: smartTender,
            smartBids: smartBids,
            smartBid: smartBid,
            multiResult: multiResult,
            smartBusy: smartBusy,
            smartError: smartError,
            smartResult: smartResult,
            smartDrag: smartDrag,
            alignedSections: alignedSections,
            activeAlignedId: activeAlignedId,
            activeAlignedIndex: activeAlignedIndex,
            sectionFilter: sectionFilter,
            expanded: expanded,
            activeView: activeView,
            smartReady: smartReady,
            isExcel: isExcel,
            smartLoadingText: smartLoadingText,
            fileKind: fileKind,
            goView: goView,
            statusMeta: statusMeta,
            secStatusType: secStatusType,
            sevLabel: sevLabel,
            sevType: sevType,
            cnStatus: cnStatus,
            ruleText: ruleText,
            pickFile: pickFile,
            dropFile: dropFile,
            removeVolume: removeVolume,
            startSmartDetect: startSmartDetect,
            resetSmart: resetSmart,
            smartSummary: smartSummary,
            filteredSections: filteredSections,
            filterCounts: filterCounts,
            filters: filters,
            toggleSection: toggleSection,
            gotoSection: gotoSection,
            openSmartHtml: openSmartHtml,
            jumpToAligned: jumpToAligned,
            stepAligned: stepAligned,
            rowClass: rowClass,
            sheetGridStyle: sheetGridStyle,
            cellStyle: cellStyle,
            assetUrl: assetUrl,
        };
    },
});
export default (await import('vue')).defineComponent({
    setup() {
        return {};
    },
});
; /* PartiallyEnd: #4569/main.vue */
