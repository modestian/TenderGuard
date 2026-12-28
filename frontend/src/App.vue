<script setup lang="ts">
import { computed, nextTick, onUnmounted, reactive, ref } from "vue";
import axios from "axios";
type Pair={id:number;document_id:string;role:string;format:"docx"|"xlsx";source?:File;candidate?:File;manifest?:File};
const api=axios.create({baseURL:"http://127.0.0.1:8000/api"});

const smartTender=ref<File|null>(null),smartBid=ref<File|null>(null);
const smartBusy=ref(false),smartError=ref(""),smartJobId=ref(""),smartResult=ref<any>(null);
const smartDrag=ref<"tender"|"bid"|"">("");
const alignedScroll=ref<HTMLDivElement|null>(null);
function scrollAlignedTop(){alignedScroll.value?.scrollTo({top:0,behavior:"smooth"});}
const alignedSections=computed(()=>((smartResult.value?.sections||[]) as any[]).filter(s=>s.status!=="extra"));
const sectionFilter=ref("all");
const expanded=reactive<Record<string,boolean>>({});
const activeView=ref<"home"|"compare"|"risks"|"manual">("home");
const smartReady=computed(()=>!!smartTender.value&&!!smartBid.value);
function goView(view:"home"|"compare"|"risks"|"manual"){
 if((view==="compare"||view==="risks")&&!smartResult.value)return;
 activeView.value=view;
 nextTick(()=>window.scrollTo({top:0,behavior:"smooth"}));
}
const statusMeta:Record<string,{label:string;type:any;hint:string}>={
 critical:{label:"严重风险",type:"danger",hint:"发现可能导致废标的固定内容改动，请立即逐项核对。"},
 review_required:{label:"需人工复核",type:"warning",hint:"固定文字基本一致，但存在格式、结构或增补内容差异，请人工确认。"},
 no_configured_rule_violation:{label:"未发现违规",type:"success",hint:"未发现模板固定内容被修改。"}
};
const secStatusType:Record<string,any>={critical:"danger",review:"warning",filled:"primary",unchanged:"success",extra:"warning",missing:"danger"};
const sevLabel:Record<string,string>={critical:"严重",manual_review:"复核",info:"提示"};
const sevType:Record<string,any>={critical:"danger",manual_review:"warning",info:"info"};
const statusText:Record<string,string>={queued:"排队中",running:"检测中",completed:"已完成",failed:"失败",critical:"严重风险",review_required:"需人工复核",no_configured_rule_violation:"未发现违规",manual_review:"人工复核",info:"提示",filled:"已填写",unchanged:"未改动",extra:"模板外新增",missing:"章节缺失"};
function cnStatus(s:string){return statusText[s]||s||"—";}
const ruleLabels:Record<string,string>={ADDED_CONTENT:"新增段落",EXTRA_BID_SECTION:"模板外章节",EXTRA_TABLE_ADDED:"新增表格",FIXED_TEXT_CHANGED:"固定文字改动",FORMAT_OR_LAYOUT_CHANGED:"排版格式差异",IMAGE_OR_SEAL_ADDED:"图片/签章增加",IMAGE_OR_SEAL_MISSING:"图片/签章缺失",PARAGRAPH_EXTRA_TEXT:"段落额外文字",SECTION_TITLE_CHANGED:"章节标题改动",SECTION_TITLE_OPTION_CHANGED:"标题选项填写",TABLE_ROW_OR_HEADER_CHANGED:"表格行/表头改动",TABLE_STRUCTURE_CHANGED:"表格结构变化",TEMPLATE_ITEM_REWRITTEN:"模板条目改写",TEMPLATE_SECTION_MISSING:"模板章节缺失",TEMPLATE_TABLE_MISSING:"模板表格缺失",TEMPLATE_TEXT_MISSING:"模板文字缺失"};
function ruleText(id:string){return ruleLabels[id]||"规则核对";}
const engineLabels:Record<string,string>={docx:"Word 文档",word:"Word 文档",xlsx:"Excel 表格",excel:"Excel 表格"};
function engineText(v:string){return engineLabels[v]||v||"—";}
function roleText(v:string){return ({source:"原始模板",original:"原始模板",candidate:"我方候选文件",bid:"我方候选文件"} as Record<string,string>)[v]||v||"—";}
function pickFile(which:"tender"|"bid",event:Event){
 const target=event.target as HTMLInputElement; setSmartFile(which,target.files?.[0]||null);
}
function dropFile(which:"tender"|"bid",event:DragEvent){
 smartDrag.value=""; const file=event.dataTransfer?.files?.[0]; if(file)setSmartFile(which,file);
}
function setSmartFile(which:"tender"|"bid",file:File|null){
 if(file&&!file.name.toLowerCase().endsWith(".docx")){smartError.value="请选择 DOCX 格式的文档文件";return;}
 if(which==="tender")smartTender.value=file;else smartBid.value=file;
 smartError.value="";
}
async function startSmartDetect(){
 if(!smartReady.value||smartBusy.value)return;
 smartBusy.value=true;smartError.value="";smartResult.value=null;smartJobId.value="";
 try{
  const fd=new FormData();
  fd.append("tender_file",smartTender.value!);
  fd.append("bid_file",smartBid.value!);
  const {data}=await api.post("/smart/word-detect",fd,{timeout:600000});
  smartResult.value=data.result;smartJobId.value=data.job_id;
  for(const k of Object.keys(expanded))delete expanded[k];
  for(const s of (data.result.sections||[]))expanded[s.id]=s.status==="critical"||s.status==="missing";
  sectionFilter.value="all";
  activeView.value="compare";
  await nextTick();
  window.scrollTo({top:0,behavior:"smooth"});
 }catch(e:any){
  const detail=e?.response?.data?.detail;
  smartError.value=typeof detail==="string"?detail:(detail?JSON.stringify(detail):e.message||"智能检测失败");
 }finally{smartBusy.value=false;}
}
function resetSmart(){smartTender.value=null;smartBid.value=null;smartResult.value=null;smartJobId.value="";smartError.value="";activeView.value="home";}
const smartSummary=computed(()=>smartResult.value?.summary||{});
const filteredSections=computed(()=>{
 if(!smartResult.value)return [];
 const list=smartResult.value.sections||[];
 if(sectionFilter.value==="all")return list;
 return list.filter((s:any)=>s.status===sectionFilter.value);
});
const filterCounts=computed(()=>{
 const counts:Record<string,number>={all:0,critical:0,review:0,filled:0,unchanged:0,extra:0,missing:0};
 for(const s of (smartResult.value?.sections||[])){counts.all++;counts[s.status]=(counts[s.status]||0)+1;}
 return counts;
});
const filters=[{key:"all",label:"全部"},{key:"critical",label:"严重风险"},{key:"review",label:"人工复核"},{key:"filled",label:"已填写"},{key:"unchanged",label:"未改动"},{key:"extra",label:"模板外新增"},{key:"missing",label:"章节缺失"}];
function toggleSection(id:string){expanded[id]=!expanded[id];}
function gotoSection(id:string){
 expanded[id]=true;sectionFilter.value="all";
 activeView.value="risks";
 nextTick(()=>document.getElementById("smart-"+id)?.scrollIntoView({behavior:"smooth",block:"start"}));
}
function openSmartHtml(){if(smartJobId.value)window.open(`http://127.0.0.1:8000/api/smart/report/${smartJobId.value}/html`,"_blank");}
function rowClass(r:any){return `row-${r.status||r.type}`;}
function assetUrl(url:string){return /^(https?:|data:)/i.test(url)?url:`http://127.0.0.1:8000${url}`;}

const templateFile=ref<File|null>(null),templateAnalysis=ref<any>(null),templateId=ref(""),templateBusy=ref(false);
const selectedCells=ref<string[]>([]),selectedParagraphs=ref<number[]>([]),draftReady=ref(false);
const mixedCell=ref(""),mixedPrefix=ref(""),mixedSuffix=ref(""),mixedField=ref("company_name"),mixedMax=ref(120);
const compileBusy=ref(false),compiledIndex=ref<any>(null),candidateForTemplate=ref<File|null>(null),detectBusy=ref(false);
const wordStart=ref("授权委托书"),wordEnd=ref("七、其他资料"),wordParaIndex=ref(1),wordSlots=ref([{text:"（姓名）",candidate_regex:".{1,30}?"},{text:"（投标人名称）",candidate_regex:".{1,120}?"},{text:"（代理人姓名）",candidate_regex:".{1,30}?"}]),wordManifestReady=ref(false),wordCandidate=ref<File|null>(null);
const wordTableRules=ref<any[]>([]);
function addWordSlot(){wordSlots.value.push({text:"",candidate_regex:".{1,120}?"});}
function removeWordSlot(i:number){if(wordSlots.value.length>1)wordSlots.value.splice(i,1);}
function addWordTableRule(){
 const available=templateAnalysis.value?.tables||[];
 const used=wordTableRules.value.map(x=>x.tableIndex);
 const table=available.find((x:any)=>!used.includes(x.index));
 if(!table)return;
 wordTableRules.value.push({tableIndex:table.index,keyColumn:0,protectedColumns:[0,1],editableColumns:[2]});
}
function removeWordTableRule(i:number){wordTableRules.value.splice(i,1);}
function tableRulePayload(rule:any){
 const table=templateAnalysis.value.tables.find((x:any)=>x.index===rule.tableIndex);
 const header=table?.rows?.[0]?.cells||[];
 const anchor=header.map((x:string)=>x.trim()).join("\\s*\\|\\s*");
 return {anchor_regex:anchor,business_key_column:rule.keyColumn,protected_columns:rule.protectedColumns,editable_columns:rule.editableColumns};
}
function setTemplateFile(e:Event){templateFile.value=(e.target as HTMLInputElement).files?.[0]||null;templateAnalysis.value=null;templateId.value="";selectedCells.value=[];selectedParagraphs.value=[];draftReady.value=false;}
async function analyzeTemplate(){
 if(!templateFile.value)return;templateBusy.value=true;error.value="";
 try{const fd=new FormData();fd.append("file",templateFile.value);const {data}=await api.post("/templates/analyze",fd);
 templateId.value=data.template_id;templateAnalysis.value=data.analysis;
 }catch(e:any){error.value=e?.response?.data?.detail||e.message;}finally{templateBusy.value=false;}
}
async function generateDraft(){
 if(!templateId.value)return;templateBusy.value=true;
 try{const {data}=await api.post(`/templates/${templateId.value}/manifest-draft`,{
 template_id:templateId.value,editable_cells:selectedCells.value,editable_paragraph_indexes:selectedParagraphs.value});
 draftReady.value=true;window.open(`http://127.0.0.1:8000/api/templates/${templateId.value}/manifest-draft`,"_blank");
 }catch(e:any){error.value=e?.response?.data?.detail||e.message;}finally{templateBusy.value=false;}
}
async function compileVisualRules(){
 if(!templateAnalysis.value||!templateId.value)return;
 compileBusy.value=true;error.value="";
 try{
  const sheets=templateAnalysis.value.sheets.map((sh:any)=>{
   const cells:any={};
   for(const key of selectedCells.value){
    const parts=key.split("::");const sheetName=parts[0],coord=parts[1];
    if(sheetName===sh.name && key!==mixedCell.value) cells[coord]={type:"text",required:true,max_length:120};
   }
   const mixedCoord=mixedCell.value?mixedCell.value.split("::")[1]:"";
   const mixed=mixedCell.value.startsWith(sh.name+"::")?{cell:mixedCoord,fields:[{prefix:mixedPrefix.value,suffix:mixedSuffix.value,field:mixedField.value,max_length:mixedMax.value}]}:undefined;
   return {name:sh.name,cells,...(mixed?{mixed_text:mixed}:{})};
  });
  const {data}=await api.post(`/templates/${templateId.value}/compile`,{confirmed:true,source_sha256:templateAnalysis.value.sha256,sheets});
  compiledIndex.value=data;window.open(`http://127.0.0.1:8000${data.download_url}`,"_blank");
 }catch(e:any){error.value=e?.response?.data?.detail||e.message;}finally{compileBusy.value=false;}
}
async function detectCompiledTemplate(){
 if(!templateId.value||!compiledIndex.value||!candidateForTemplate.value)return;
 detectBusy.value=true;error.value="";
 try{
  const fd=new FormData();fd.append("candidate",candidateForTemplate.value);
  const {data}=await api.post(`/templates/${templateId.value}/detect`,fd);
  jobId.value=data.job_id;jobState.value={status:"queued",progress:0,message:"候选文件已提交"};report.value=null;startPolling();
 }catch(e:any){error.value=e?.response?.data?.detail||e.message||"检测提交失败";}
 finally{detectBusy.value=false;}
}
async function compileWordRules(){
 if(!templateId.value||!templateAnalysis.value)return;
 compileBusy.value=true;error.value="";
 try{
  const payload={confirmed:true,source_sha256:templateAnalysis.value.sha256,
   boundary:{start_regex:`^${wordStart.value.replace(/[.*+?^${}()|[\\]\\\\]/g,"\\\\$&")}$`,end_regex:`^${wordEnd.value.replace(/[.*+?^${}()|[\\]\\\\]/g,"\\\\$&")}$`},
   editable_paragraphs:[{source_relative_index:wordParaIndex.value,slots:wordSlots.value.filter(x=>x.text.trim()).map(x=>({...x}))}],
   tables:wordTableRules.value.map(tableRulePayload),protected_parts:{header:true,footer:true,images:true}};
  const {data}=await api.post(`/templates/${templateId.value}/compile-word`,payload);
  wordManifestReady.value=true;window.open(`http://127.0.0.1:8000${data.download_url}`,"_blank");
 }catch(e:any){error.value=e?.response?.data?.detail||e.message;}finally{compileBusy.value=false;}
}
async function detectWordCandidate(){
 if(!templateId.value||!wordManifestReady.value||!wordCandidate.value)return;
 detectBusy.value=true;error.value="";
 try{
  const fd=new FormData();fd.append("candidate",wordCandidate.value);
  const {data}=await api.post(`/templates/${templateId.value}/detect-word`,fd);
  jobId.value=data.job_id;jobState.value={status:"queued",progress:0,message:"文档候选文件已提交"};report.value=null;startPolling();
 }catch(e:any){error.value=e?.response?.data?.detail||e.message;}finally{detectBusy.value=false;}
}
const pairs=reactive<Pair[]>([{id:1,document_id:"quotation-01",role:"报价文件",format:"xlsx"}]);
const busy=ref(false),error=ref(""),jobId=ref(""),jobState=ref<any>(null),report=ref<any>(null);
let timer:number|undefined;
function addPair(){pairs.push({id:Date.now(),document_id:`document-${pairs.length+1}`,role:"",format:"docx"});}
function removePair(id:number){if(pairs.length>1){const i=pairs.findIndex(x=>x.id===id);if(i>=0)pairs.splice(i,1);}}
function setFile(pair:Pair,key:"source"|"candidate"|"manifest",event:Event){
 const target=event.target as HTMLInputElement;pair[key]=target.files?.[0];
}
function uniqueName(file:File,index:number,kind:string){const ext=file.name.includes(".")?file.name.slice(file.name.lastIndexOf(".")):"";return `doc${index+1}_${kind}${ext.toLowerCase()}`;}
const ready=computed(()=>pairs.length>0&&pairs.every(p=>p.source&&p.candidate&&p.manifest&&p.document_id.trim()));
async function submit(){
 error.value="";report.value=null;
 if(!ready.value){error.value="请为每份文件选择原始模板、候选文件和对应的规则清单。";return;}
 busy.value=true;
 try{
  const fd=new FormData(),docs:any[]=[];
  pairs.forEach((p,i)=>{
   const sourceName=uniqueName(p.source!,i,"source"),candidateName=uniqueName(p.candidate!,i,"candidate"),manifestName=uniqueName(p.manifest!,i,"rules");
   docs.push({document_id:p.document_id,role:p.role,format:p.format,source_name:sourceName,candidate_name:candidateName,native_manifest_name:manifestName});
   fd.append("files",p.source!,sourceName);fd.append("files",p.candidate!,candidateName);fd.append("files",p.manifest!,manifestName);
  });
  fd.append("documents",JSON.stringify(docs));
  const {data}=await api.post("/jobs",fd,{headers:{"Content-Type":"multipart/form-data"}});
  jobId.value=data.job_id;await refresh();startPolling();
 }catch(e:any){error.value=e?.response?.data?.detail||e.message||"提交失败";}
 finally{busy.value=false;}
}
async function refresh(){
 if(!jobId.value)return;
 try{const {data}=await api.get(`/jobs/${jobId.value}`);jobState.value=data;
  if(data.status==="completed"){const r=await api.get(`/jobs/${jobId.value}/report`);report.value=r.data;stopPolling();}
  if(data.status==="failed")stopPolling();
 }catch(e:any){error.value="获取任务状态失败";}
}
function startPolling(){stopPolling();timer=window.setInterval(refresh,1800);}
function stopPolling(){if(timer)window.clearInterval(timer);timer=undefined;}
async function openHtml(){if(jobId.value)window.open(`http://127.0.0.1:8000/api/jobs/${jobId.value}/report.html`,"_blank");}
onUnmounted(stopPolling);
</script>

<template>
<div class="shell">
 <header class="topbar">
  <div class="topbar-inner">
   <div class="brand"><div class="mark">核</div><div><b>投标文件完整性检测</b><small>招投标部门 · 本地核对工具</small></div></div>
   <nav class="main-nav">
    <button class="nav-item" :class="{active:activeView==='home'}" @click="goView('home')">智能检测</button>
    <button class="nav-item" :class="{active:activeView==='compare'}" :disabled="!smartResult" @click="goView('compare')">章节对照</button>
    <button class="nav-item" :class="{active:activeView==='risks'}" :disabled="!smartResult" @click="goView('risks')">风险清单<em v-if="smartResult?.summary?.critical" class="crit">{{smartResult.summary.critical}}</em><em v-else-if="smartResult" class="warn">{{smartResult.findings?.length||0}}</em></button>
    <button class="nav-item" :class="{active:activeView==='manual'}" @click="goView('manual')">高级规则</button>
   </nav>
   <div class="engine-tag"><i></i>本机离线处理</div>
  </div>
 </header>
 <main>
  <template v-if="activeView==='home'">
  <section class="hero">
   <div class="hero-copy">
    <div class="eyebrow">招投标文件核对</div>
    <h1>上传两份文件，查清格式章节的每一处改动。</h1>
    <p>自动定位招标文件中的“响应文件格式”章节，逐章比对我方投标文件，核对固定文字、表格、排版与图片签章。</p>
   </div>
   <div class="hero-notes">
    <div><b>自动定位</b><small>识别格式章节与条目</small></div>
    <div><b>逐项核对</b><small>文字、表格、图片签章</small></div>
    <div><b>本机处理</b><small>文件不上传外部服务器</small></div>
   </div>
  </section>

  <section class="smart-panel">
   <div class="smart-head"><div><h2>一键智能检测</h2><p>上传招标文件与我方投标文件（DOCX），系统自动完成解析、拆分、匹配与风险定位。</p></div><el-tag type="primary" effect="plain">自动核对</el-tag></div>
   <el-alert v-if="smartError" :title="smartError" type="error" show-icon :closable="true" @close="smartError=''"/>
   <div class="smart-uploads">
    <label class="smart-drop" :class="{active:smartDrag==='tender',filled:!!smartTender}" @dragover.prevent="smartDrag='tender'" @dragleave.prevent="smartDrag=''" @drop.prevent="dropFile('tender',$event)">
     <span class="drop-badge">01</span>
     <b>招标文件</b>
     <small>{{smartTender?smartTender.name:"含“投标/响应文件格式”章节的 DOCX 文件"}}</small>
     <span class="drop-action">{{smartTender?"点击更换文件":"选择或拖拽文件到此处"}}</span>
     <input type="file" accept=".docx" @change="pickFile('tender',$event)"/>
    </label>
    <div class="smart-vs">对照</div>
    <label class="smart-drop" :class="{active:smartDrag==='bid',filled:!!smartBid}" @dragover.prevent="smartDrag='bid'" @dragleave.prevent="smartDrag=''" @drop.prevent="dropFile('bid',$event)">
     <span class="drop-badge">02</span>
     <b>我方投标文件</b>
     <small>{{smartBid?smartBid.name:"已填写完成的 DOCX 投标文件"}}</small>
     <span class="drop-action">{{smartBid?"点击更换文件":"选择或拖拽文件到此处"}}</span>
     <input type="file" accept=".docx" @change="pickFile('bid',$event)"/>
    </label>
   </div>
   <div class="smart-actions">
    <div class="hint">文件仅在本机处理，不会上传到外部服务器。单个文件最大 100 MB。</div>
    <div class="smart-buttons">
     <el-button v-if="smartTender||smartBid||smartResult" plain @click="resetSmart">清空</el-button>
     <el-button type="primary" size="large" :loading="smartBusy" :disabled="!smartReady" @click="startSmartDetect">{{smartBusy?"正在智能比对…":"开始智能检测"}}</el-button>
    </div>
   </div>
   <div v-if="smartBusy" class="smart-loading"><div class="scan-bar"><i></i></div><span>正在自动定位格式章节、拆分章节结构并逐段比对我方文件，请稍候（大文件约需 5–15 秒）…</span></div>
  </section>
  <div v-if="smartResult" class="result-shortcut" :class="smartResult.status">
   <div><small>最近一次智能检测</small><b>{{statusMeta[smartResult.status]?.label||cnStatus(smartResult.status)}}</b><span>严重风险 {{smartSummary.critical}} · 人工复核 {{smartSummary.manual_review}} · 模板外章节 {{smartSummary.extra_sections}}</span></div>
   <div class="smart-buttons"><el-button @click="goView('compare')">查看章节对照</el-button><el-button type="primary" @click="goView('risks')">查看风险清单</el-button></div>
  </div>
  </template>

  <template v-else-if="activeView==='compare'">
  <section v-if="smartResult" id="smart-result" class="smart-result">
   <div class="result-banner" :class="smartResult.status">
    <div>
     <div class="eyebrow">检测结论</div>
     <h2>{{statusMeta[smartResult.status]?.label||cnStatus(smartResult.status)}}</h2>
     <p>{{statusMeta[smartResult.status]?.hint}}</p>
     <div class="file-line">招标：{{smartResult.tender_file}} ｜ 我方：{{smartResult.bid_file}}</div>
    </div>
    <div class="smart-buttons">
     <el-button type="primary" plain @click="openSmartHtml">打开完整报告 ↗</el-button>
    </div>
   </div>
   <div class="smart-cards">
    <div><strong>{{smartSummary.template_sections}}</strong><small>模板章节</small></div>
    <div><strong>{{smartSummary.matched_sections}}</strong><small>已匹配章节</small></div>
    <div><strong>{{smartSummary.fill_count}}</strong><small>识别填写位置</small></div>
    <div class="crit"><strong>{{smartSummary.critical}}</strong><small>严重风险</small></div>
    <div class="warn"><strong>{{smartSummary.manual_review}}</strong><small>人工复核</small></div>
    <div><strong>{{smartSummary.extra_sections}}</strong><small>模板外章节</small></div>
   </div>
   <div class="auto-info">自动定位格式章节：<b>{{smartResult.format_chapter?.heading}}</b>（从第 {{smartResult.format_chapter?.paragraph_start}} 段开始，共 {{smartResult.format_chapter?.section_count}} 个模板条目）</div>

   <section class="preview-panel">
    <div class="preview-head">
     <div><h3>格式章节同步对照</h3><p>仅显示需要比对的格式章节。左右两侧按对应关系逐行对齐：我方填写内容换行变长时，左侧自动留出等高空白，对应文字始终处于同一高度；模板外章节仅在下方风险清单中汇报。</p></div>
     <div class="preview-tools">
      <span class="seg-legend"><i class="seg-swatch fill"></i>【】内可填写/填写值</span>
      <span class="seg-legend"><i class="seg-swatch bad"></i>固定文字异常</span>
      <el-button plain size="small" @click="scrollAlignedTop">回到顶部</el-button>
     </div>
    </div>
    <div ref="alignedScroll" class="aligned-scroll">
     <div class="aligned-header"><span>招标文件格式章节（原文）</span><span>我方投标文件（对应内容）</span></div>
     <template v-for="sec in alignedSections" :key="'al-'+sec.id">
      <div class="aligned-sec-title" :class="sec.status">
       <span>{{String(sec.index).padStart(2,"0")}} · {{sec.title}}</span>
       <el-tag size="small" :type="secStatusType[sec.status]">{{sec.status_label}}</el-tag>
      </div>
      <template v-for="(r,ri) in sec.rows" :key="sec.id+'-'+ri">
       <div v-if="r.type==='pair'" class="aligned-row" :class="rowClass(r)">
        <div class="aligned-cell t">
         <template v-if="r.t_parts"><span v-for="(p,pi) in r.t_parts" :key="pi" :class="'seg seg-'+p.kind">{{p.text}}</span></template>
         <template v-else>{{r.t}}</template>
         <div v-if="r.t_images?.length" class="aligned-imgs"><img v-for="(u,ii) in r.t_images" :key="ii" :src="assetUrl(u)" loading="lazy"/></div>
         <small v-if="r.note">{{r.note}}</small>
        </div>
        <div class="aligned-cell b">
         <template v-if="r.b_parts"><span v-for="(p,pi) in r.b_parts" :key="pi" :class="'seg seg-'+p.kind">{{p.text}}</span></template>
         <template v-else>{{r.b}}</template>
         <div v-if="r.b_images?.length" class="aligned-imgs"><img v-for="(u,ii) in r.b_images" :key="ii" :src="assetUrl(u)" loading="lazy"/></div>
         <small v-if="r.note">{{r.note}}</small>
        </div>
       </div>
       <div v-else-if="r.type==='added'" class="aligned-row row-added">
        <div class="aligned-cell t empty">（模板无）</div>
        <div class="aligned-cell b">{{r.b}}</div>
       </div>
       <div v-else-if="r.type==='missing'" class="aligned-row row-missing">
        <div class="aligned-cell t">{{r.t}}<small v-if="r.note">{{r.note}}</small></div>
        <div class="aligned-cell b empty">（我方无）</div>
       </div>
       <div v-else-if="r.type==='image_pair'||r.type==='image_added'||r.type==='image_missing'" class="aligned-row" :class="rowClass(r)">
        <div class="aligned-cell t">
         <div v-if="r.t_images?.length" class="aligned-imgs"><img v-for="(u,ii) in r.t_images" :key="ii" :src="assetUrl(u)" loading="lazy"/></div>
         <span v-else class="empty">（模板无）</span>
        </div>
        <div class="aligned-cell b">
         <div v-if="r.b_images?.length" class="aligned-imgs"><img v-for="(u,ii) in r.b_images" :key="ii" :src="assetUrl(u)" loading="lazy"/></div>
         <span v-else class="empty">（我方无）</span>
         <small v-if="r.note">{{r.note}}</small>
        </div>
       </div>
       <div v-else-if="r.type.startsWith('table_')" class="aligned-row" :class="rowClass(r)">
        <div class="aligned-cell t">
         <table v-if="r.type!=='table_added'" class="mini-tbl"><tr v-for="(row,x) in r.t" :key="x"><td v-for="(c,y) in row" :key="y">{{c}}</td></tr></table>
         <span v-else class="empty">（模板无）</span>
        </div>
        <div class="aligned-cell b">
         <table v-if="r.type!=='table_missing'" class="mini-tbl"><tr v-for="(row,x) in r.b" :key="x"><td v-for="(c,y) in row" :key="y">{{c}}</td></tr></table>
         <span v-else class="empty">（我方无）</span>
        </div>
       </div>
      </template>
     </template>
    </div>
   </section>
  </section>
  <div v-else class="empty-view"><p>还没有智能检测结果。</p><el-button type="primary" @click="goView('home')">去上传文件</el-button></div>
  </template>

  <template v-else-if="activeView==='risks'">
  <template v-if="smartResult">
   <section class="view-page">
    <div class="view-head">
     <div><div class="eyebrow">核对结果</div><h2>风险清单与章节明细</h2><p>点击风险项可定位到对应章节；所有严重风险和人工复核项均需人工确认。</p></div>
     <div class="smart-buttons">
      <el-tag :type="statusMeta[smartResult.status]?.type" size="large" effect="dark">{{statusMeta[smartResult.status]?.label||cnStatus(smartResult.status)}}</el-tag>
      <el-button plain @click="goView('compare')">回到章节对照</el-button>
      <el-button type="primary" plain @click="openSmartHtml">打开完整报告 ↗</el-button>
     </div>
    </div>
   <div class="smart-grid">
    <aside class="risk-side">
     <h3>风险清单 <span>{{smartResult.findings.length}}</span></h3>
     <div v-if="!smartResult.findings.length" class="clean">未发现需要提示的差异。</div>
     <div v-for="(f,j) in smartResult.findings" :key="j" class="risk-item" :class="f.severity" @click="gotoSection(f.section_id)">
      <div class="risk-top"><el-tag size="small" :type="sevType[f.severity]">{{sevLabel[f.severity]||cnStatus(f.severity)}}</el-tag><b>{{f.section_title}}</b></div>
      <p>{{f.message}}</p>
      <small>第 {{f.section_index}} 节 · {{ruleText(f.rule_id)}}</small>
     </div>
    </aside>
    <div class="diff-main">
     <div class="filter-bar">
      <button v-for="ft in filters" :key="ft.key" :class="{active:sectionFilter===ft.key}" @click="sectionFilter=ft.key">{{ft.label}} <em>{{filterCounts[ft.key]||0}}</em></button>
     </div>
     <div v-if="!filteredSections.length" class="empty-filter">该分类下没有章节</div>
     <div v-for="sec in filteredSections" :key="sec.id" :id="'smart-'+sec.id" class="sec-card" :class="[sec.status,{open:expanded[sec.id]}]">
      <div class="sec-head" @click="toggleSection(sec.id)">
       <div class="sec-title"><span class="sec-index">{{String(sec.index).padStart(2,"0")}}</span><div><b>{{sec.title}}</b><small v-if="sec.bid_title&&sec.bid_title!==sec.template_title">我方标题：{{sec.bid_title}}</small></div></div>
       <div class="sec-meta">
        <span class="mini">模板 {{sec.template_blocks}} 段 / 我方 {{sec.bid_blocks}} 段</span>
        <span class="mini">填写 {{sec.fill_count}} 处</span>
        <span class="mini" v-if="sec.images.bid!==sec.images.template">图片 {{sec.images.template}}→{{sec.images.bid}}</span>
        <el-tag :type="secStatusType[sec.status]" size="small">{{sec.status_label}}</el-tag>
        <span class="chev">{{expanded[sec.id]?"▾":"▸"}}</span>
       </div>
      </div>
      <div v-if="expanded[sec.id]" class="sec-body">
       <div v-for="(f,j) in sec.findings" :key="j" class="sec-finding" :class="f.severity">
        <el-tag size="small" :type="sevType[f.severity]">{{sevLabel[f.severity]||cnStatus(f.severity)}}</el-tag>
        <span>{{f.message}}</span>
        <code>{{ruleText(f.rule_id)}}</code>
       </div>
       <div v-if="sec.rows.length" class="diff-table">
        <div class="diff-head"><span>招标模板原文 / 规定格式</span><span>我方投标文件</span></div>
        <template v-for="(r,ri) in sec.rows" :key="ri">
         <div v-if="r.type==='pair'" class="diff-row" :class="rowClass(r)">
          <div class="cell t">{{r.t}}<div v-if="r.t_images?.length" class="aligned-imgs"><img v-for="(u,ii) in r.t_images" :key="ii" :src="assetUrl(u)" loading="lazy"/></div><small v-if="r.note">{{r.note}}</small></div>
          <div class="cell b">{{r.b}}<div v-if="r.b_images?.length" class="aligned-imgs"><img v-for="(u,ii) in r.b_images" :key="ii" :src="assetUrl(u)" loading="lazy"/></div><small v-if="r.note">{{r.note}}</small></div>
         </div>
         <div v-else-if="r.type==='added'" class="diff-row row-added">
          <div class="cell t empty">（模板无）</div>
          <div class="cell b">{{r.b}}</div>
         </div>
         <div v-else-if="r.type==='missing'" class="diff-row row-missing">
          <div class="cell t">{{r.t}}<small v-if="r.note">{{r.note}}</small></div>
          <div class="cell b empty">（我方无）</div>
         </div>
         <div v-else-if="r.type==='image_pair'||r.type==='image_added'||r.type==='image_missing'" class="diff-row" :class="rowClass(r)">
          <div class="cell t">
           <div v-if="r.t_images?.length" class="aligned-imgs"><img v-for="(u,ii) in r.t_images" :key="ii" :src="assetUrl(u)" loading="lazy"/></div>
           <span v-else class="empty">（模板无）</span>
          </div>
          <div class="cell b">
           <div v-if="r.b_images?.length" class="aligned-imgs"><img v-for="(u,ii) in r.b_images" :key="ii" :src="assetUrl(u)" loading="lazy"/></div>
           <span v-else class="empty">（我方无）</span>
          </div>
         </div>
         <div v-else-if="r.type.startsWith('table_')" class="diff-row" :class="rowClass(r)">
          <div class="cell t">
           <table v-if="r.type!=='table_added'" class="mini-tbl"><tr v-for="(row,x) in r.t" :key="x"><td v-for="(c,y) in row" :key="y">{{c}}</td></tr></table>
           <span v-else class="empty">（模板无）</span>
          </div>
          <div class="cell b">
           <table v-if="r.type!=='table_missing'" class="mini-tbl"><tr v-for="(row,x) in r.b" :key="x"><td v-for="(c,y) in row" :key="y">{{c}}</td></tr></table>
           <span v-else class="empty">（我方无）</span>
          </div>
         </div>
        </template>
       </div>
       <div v-else class="clean">该章节未提取到可比对内容。</div>
      </div>
     </div>
    </div>
   </div>
   </section>
  </template>
  <div v-else class="empty-view"><p>还没有智能检测结果。</p><el-button type="primary" @click="goView('home')">去上传文件</el-button></div>
  </template>

  <section v-else-if="activeView==='manual'" class="manual-view">
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="true" @close="error=''"/>
    <section class="panel">
     <div class="section-head"><div><span class="step">00</span><div><h2>原始模板分析与授权配置</h2><p>先分析原始模板，再人工勾选允许修改的对象。</p></div></div><el-tag type="warning">授权草案</el-tag></div>
     <div class="template-tools"><input type="file" accept=".docx,.xlsx" @change="setTemplateFile"/><el-button type="primary" :loading="templateBusy" :disabled="!templateFile" @click="analyzeTemplate">分析原始模板</el-button></div>
     <template v-if="templateAnalysis">
      <el-alert title="系统只提供结构分析与授权建议。请逐项确认，未勾选对象默认保护；公式单元格不可授权。" type="warning" :closable="false" show-icon/>
      <div v-if="templateAnalysis.format==='xlsx'">
       <h3>工作表及单元格</h3>
       <div v-for="sheet in templateAnalysis.sheets" :key="sheet.name" class="analysis-block"><b>{{sheet.name}}</b><span class="hint"> · {{sheet.max_row}} 行 × {{sheet.max_column}} 列 · {{sheet.images_count}} 张图片</span>
        <el-checkbox-group v-model="selectedCells">
         <div v-for="cell in sheet.cells" :key="sheet.name+cell.coordinate" class="object-row">
          <el-checkbox :value="`${sheet.name}::${cell.coordinate}`" :disabled="cell.is_formula"/>
          <code>{{cell.coordinate}}</code><span>{{cell.value}}</span><el-tag size="small" :type="cell.is_formula?'danger':'info'">{{cell.is_formula?'公式保护':'普通单元格'}}</el-tag>
         </div>
        </el-checkbox-group>
       </div>
       <div class="mixed-editor">
        <h3>混合文本字段授权（可选）</h3>
        <p class="hint">例如“委托人：____（盖章）”，只授权冒号后的名称。</p>
        <el-select v-model="mixedCell" clearable placeholder="选择一个已勾选的混合文本单元格">
         <el-option v-for="key in selectedCells" :key="key" :label="key" :value="key"/>
        </el-select>
        <div class="mixed-fields">
         <el-input v-model="mixedPrefix" placeholder="固定前缀，例如 委托人：" />
         <el-input v-model="mixedField" placeholder="字段标识，例如 company_name"/>
         <el-input v-model="mixedSuffix" placeholder="固定后缀，例如 （盖章）"/>
         <el-input-number v-model="mixedMax" :min="1" :max="1000"/>
        </div>
       </div>
      </div>
      <div v-else>
       <h3>文档段落</h3>
       <el-checkbox-group v-model="selectedParagraphs">
        <div v-for="para in templateAnalysis.paragraphs" :key="para.index" class="object-row">
         <el-checkbox :value="para.index"/><code>#{{para.index}}</code><span>{{para.text}}</span>
        </div>
       </el-checkbox-group>
       <h3>表格结构</h3><div v-for="table in templateAnalysis.tables" :key="table.index" class="analysis-block">表格 {{table.index+1}} · {{table.row_count}} 行 × {{table.column_count}} 列</div>
       <div class="mixed-editor">
        <h3>文档原生规则配置</h3>
        <p class="hint">先设置唯一章节边界，再指定段落相对索引和原始占位符。固定文字默认全部保护。</p>
        <div class="mixed-fields">
         <el-input v-model="wordStart" placeholder="起始锚点，例如 授权委托书"/>
         <el-input v-model="wordEnd" placeholder="结束锚点，例如 七、其他资料"/>
         <el-input-number v-model="wordParaIndex" :min="0" :max="5000"/>
         <div class="slot-list">
          <div v-for="(slot,i) in wordSlots" :key="i" class="slot-row">
           <el-input v-model="slot.text" placeholder="原始占位符，例如 （姓名）"/>
           <el-input v-model="slot.candidate_regex" placeholder="允许填写的正则，例如 .{1,30}?"/>
           <el-button text type="danger" @click="removeWordSlot(i)">删除</el-button>
          </div>
          <el-button plain @click="addWordSlot">＋ 添加占位符</el-button>
         </div>
        </div>
        <div class="table-auth-editor" v-if="templateAnalysis.tables?.length">
         <div class="row-between"><h3>多表格列级授权</h3><el-button plain @click="addWordTableRule" :disabled="wordTableRules.length>=templateAnalysis.tables.length">＋ 添加表格</el-button></div>
         <p class="hint">每张表格独立配置。未列入允许填写列的内容默认保护；业务主键列必须保护。</p>
         <div v-for="(rule,ri) in wordTableRules" :key="rule.tableIndex" class="table-rule-card">
          <div class="row-between"><b>表格 {{rule.tableIndex+1}}</b><el-button text type="danger" @click="removeWordTableRule(ri)">移除</el-button></div>
          <el-select v-model="rule.tableIndex" disabled><el-option v-for="t in templateAnalysis.tables" :key="t.index" :label="`表格 ${t.index+1}`" :value="t.index"/></el-select>
          <div class="table-header-preview">
           <div v-for="(cell,col) in templateAnalysis.tables.find((t:any)=>t.index===rule.tableIndex)?.rows?.[0]?.cells||[]" :key="col">
            <b>{{col}} · {{cell||"（空表头）"}}</b>
            <el-tag size="small" :type="rule.editableColumns.includes(col)?'success':'info'">{{rule.editableColumns.includes(col)?'允许填写':'保护'}}</el-tag>
           </div>
          </div>
          <div class="mixed-fields">
           <el-form-item label="业务主键列"><el-input-number v-model="rule.keyColumn" :min="0" :max="Math.max(0,(templateAnalysis.tables.find((t:any)=>t.index===rule.tableIndex)?.column_count||1)-1)"/></el-form-item>
           <el-form-item label="保护列"><el-select v-model="rule.protectedColumns" multiple><el-option v-for="n in templateAnalysis.tables.find((t:any)=>t.index===rule.tableIndex)?.column_count||0" :key="n-1" :label="`${n-1} · ${templateAnalysis.tables.find((t:any)=>t.index===rule.tableIndex)?.rows?.[0]?.cells?.[n-1]||''}`" :value="n-1"/></el-select></el-form-item>
           <el-form-item label="允许填写列"><el-select v-model="rule.editableColumns" multiple><el-option v-for="n in templateAnalysis.tables.find((t:any)=>t.index===rule.tableIndex)?.column_count||0" :key="n-1" :label="`${n-1} · ${templateAnalysis.tables.find((t:any)=>t.index===rule.tableIndex)?.rows?.[0]?.cells?.[n-1]||''}`" :value="n-1"/></el-select></el-form-item>
          </div>
         </div>
        </div>
        <el-button type="primary" :loading="compileBusy" @click="compileWordRules">生成文档规则清单</el-button>
        <el-alert v-if="wordManifestReady" title="规则清单已生成，仍需人工核对占位符和章节边界。" type="warning" :closable="false"/>
        <div v-if="wordManifestReady" class="candidate-check">
         <h3>检测已填写的文档</h3>
         <input type="file" accept=".docx" @change="wordCandidate=($event.target as HTMLInputElement).files?.[0]||null"/>
         <el-button type="primary" :disabled="!wordCandidate" :loading="detectBusy" @click="detectWordCandidate">开始文档检测</el-button>
        </div>
       </div>
      </div>
      <div class="submit-row"><span class="hint">当前选择 {{selectedCells.length+selectedParagraphs.length}} 个可编辑对象</span><el-button plain :loading="templateBusy" @click="generateDraft">生成通用草案</el-button><el-button type="primary" :loading="compileBusy" :disabled="templateAnalysis.format!=='xlsx'" @click="compileVisualRules">生成表格规则清单</el-button></div><el-alert v-if="compiledIndex" title="规则清单已生成，但仍需复核每个工作表后才能用于正式检测。" type="warning" :closable="false"/>
      <div v-if="compiledIndex" class="candidate-check">
        <h3>使用已生成规则检测候选文件</h3>
        <p class="hint">上传我方已填写的 XLSX。系统会按工作表逐一核对，生成统一风险报告。</p>
        <input type="file" accept=".xlsx" @change="candidateForTemplate=($event.target as HTMLInputElement).files?.[0]||null"/>
        <el-button type="primary" :disabled="!candidateForTemplate" :loading="detectBusy" @click="detectCompiledTemplate">开始候选文件检测</el-button>
      </div>
      <el-alert v-if="draftReady" title="授权草案已生成并下载。它仍需人工复核，不能直接作为生产检测规则。" type="success" :closable="false"/>
     </template>
    </section>
    <section class="panel">
     <div class="section-head"><div><span class="step">01</span><div><h2>创建检测任务</h2><p>每份候选文件都必须绑定对应原始模板和规则清单。</p></div></div><el-button plain @click="addPair">＋ 添加文件</el-button></div>
     <div v-for="(p,i) in pairs" :key="p.id" class="doc-card">
      <div class="doc-head"><b>文件 {{String(i+1).padStart(2,"0")}}</b><el-button v-if="pairs.length>1" text type="danger" @click="removePair(p.id)">移除</el-button></div>
      <div class="fields">
       <el-form-item label="文件标识"><el-input v-model="p.document_id" placeholder="例如 商务文件-01"/></el-form-item>
       <el-form-item label="文件角色"><el-input v-model="p.role" placeholder="商务文件 / 技术文件 / 报价文件"/></el-form-item>
       <el-form-item label="文件格式"><el-select v-model="p.format"><el-option label="Word 文档（DOCX）" value="docx"/><el-option label="Excel 表格（XLSX）" value="xlsx"/></el-select></el-form-item>
      </div>
      <div class="upload-grid">
       <label class="upload-box"><span class="upload-icon">↑</span><b>原始招标模板</b><small>{{p.source?.name||"选择原始 DOCX / XLSX"}}</small><input type="file" :accept="p.format==='docx'?'.docx':'.xlsx'" @change="setFile(p,'source',$event)"/></label>
       <label class="upload-box"><span class="upload-icon">↑</span><b>我方候选文件</b><small>{{p.candidate?.name||"选择已填写的 DOCX / XLSX"}}</small><input type="file" :accept="p.format==='docx'?'.docx':'.xlsx'" @change="setFile(p,'candidate',$event)"/></label>
       <label class="upload-box rules"><span class="upload-icon">≡</span><b>规则清单（JSON）</b><small>{{p.manifest?.name||"选择对应格式的授权规则文件"}}</small><input type="file" accept=".json,application/json" @change="setFile(p,'manifest',$event)"/></label>
      </div>
     </div>
     <div class="submit-row"><div class="hint">仅检测，不自动修改候选文件；单个文件最大 100 MB。</div><el-button type="primary" size="large" :loading="busy" :disabled="!ready" @click="submit">开始完整性检测　→</el-button></div>
    </section>
    <section v-if="jobState" class="panel">
     <div class="section-head"><div><span class="step">02</span><div><h2>检测任务</h2><p>任务编号：{{jobId}}</p></div></div><el-tag :type="jobState.status==='completed'?'success':jobState.status==='failed'?'danger':'warning'">{{cnStatus(jobState.status)}}</el-tag></div>
     <el-progress :percentage="jobState.progress||0" :status="jobState.status==='failed'?'exception':jobState.status==='completed'?'success':undefined"/>
     <p class="hint">{{jobState.message}}</p><el-alert v-if="jobState.error" :title="jobState.error" type="error" show-icon/>
    </section>
    <section v-if="report" class="panel">
     <div class="section-head"><div><span class="step">03</span><div><h2>检测结论</h2><p>投标包级风险汇总</p></div></div><el-tag :type="report.overall_status==='critical'?'danger':report.overall_status==='review_required'?'warning':'success'">{{cnStatus(report.overall_status)}}</el-tag></div>
     <div class="summary"><div><strong>{{report.summary.documents}}</strong><small>检测文件</small></div><div class="danger"><strong>{{report.summary.critical}}</strong><small>严重风险</small></div><div class="warn"><strong>{{report.summary.manual_review}}</strong><small>人工复核</small></div></div>
     <el-table :data="report.documents" stripe><el-table-column prop="document_id" label="文件标识" min-width="150"/><el-table-column label="文件角色" min-width="120"><template #default="s">{{roleText(s.row.role)}}</template></el-table-column><el-table-column label="格式" width="90"><template #default="s">{{engineText(s.row.engine)}}</template></el-table-column><el-table-column label="状态" min-width="160"><template #default="s">{{cnStatus(s.row.status)}}</template></el-table-column><el-table-column label="风险数" width="100"><template #default="s">{{s.row.counts.critical}} / {{s.row.counts.manual_review}}</template></el-table-column></el-table>
     <div v-for="d in report.documents" :key="d.document_id" class="finding-group"><h3>{{d.document_id}} <el-tag size="small">{{cnStatus(d.status)}}</el-tag></h3><div v-if="!d.findings.length" class="clean">未发现已配置规则违规</div><div v-for="(f,j) in d.findings" :key="j" class="finding"><el-tag size="small" :type="f.severity==='critical'?'danger':'warning'">{{sevLabel[f.severity]||cnStatus(f.severity)}}</el-tag><b>{{ruleText(f.rule_id)}}</b><span>{{f.location||"文件级"}}</span><p>{{f.message||"请查看详细差异信息。"}}</p></div></div>
     <div class="submit-row"><span class="hint">人工复核和严重风险均不能自动放行。</span><el-button type="primary" plain @click="openHtml">打开完整报告 ↗</el-button></div>
    </section>
  </section>
  <footer>投标文件完整性检测工作台 · 原始模板只读 · 结果仅覆盖已配置检测规则</footer>
 </main>
</div>
</template>
