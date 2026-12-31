<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from "vue";
import WordPreview from "./WordPreview.vue";
import FormatChanges from "./FormatChanges.vue";
import PageCompare from "./PageCompare.vue";
import { ElMessageBox } from "element-plus";
import axios from "axios";
const uploads=computed(()=>[
 {key:"tender" as const,title:"招标文件",hint:"招标方提供的原始模板",file:smartTender.value},
 {key:"bid" as const,title:"我方投标文件",hint:"投标文件或多个 Word 分册",file:smartBid.value}
]);
function fileSize(bytes:number){
 return bytes<1048576?Math.ceil(bytes/1024)+" KB":(bytes/1048576).toFixed(1)+" MB";
}
const api=axios.create({baseURL:"/api"});
const authChecking=ref(true),authUser=ref<{id:string;username:string}|null>(null);
const authMode=ref<"login"|"register">("login"),authBusy=ref(false),authError=ref("");
const authForm=reactive({username:"",password:"",confirm:""});
const accountInitial=computed(()=>((authUser.value?.username||"?").trim()[0]||"?").toUpperCase());
api.interceptors.response.use(response=>response,error=>{
 const status=error?.response?.status,url=String(error?.config?.url||"");
 if(status===401&&!url.startsWith("/auth/")){
  resetAuthState();
  authError.value="登录已失效，请重新登录";
 }
 return Promise.reject(error);
});
function switchAuthMode(mode:"login"|"register"){
 if(authBusy.value||authMode.value===mode)return;
 authMode.value=mode;authError.value="";
}
async function submitAuth(){
 if(authBusy.value)return;
 const username=authForm.username.trim();
 if(!username||!authForm.password){authError.value="请输入账号和密码";return;}
 if(authMode.value==="register"&&authForm.password!==authForm.confirm){authError.value="两次输入的密码不一致";return;}
 authBusy.value=true;authError.value="";
 try{
  const {data}=await api.post(authMode.value==="register"?"/auth/register":"/auth/login",{username,password:authForm.password});
  authUser.value=data.user;
  authForm.password="";authForm.confirm="";
  authChecking.value=false;
  await enterApp();
 }catch(e:any){
  authError.value=e?.response?.data?.detail||(authMode.value==="register"?"注册失败，请稍后重试":"登录失败，请稍后重试");
 }finally{authBusy.value=false;}
}
async function loadSession(){
 try{
  const {data}=await api.get("/auth/me",{timeout:5000});
  authUser.value=data?.authenticated?data.user:null;
 }catch{authUser.value=null;}
 finally{
  authChecking.value=false;
  if(authUser.value)void enterApp();
 }
}
async function enterApp(){
 loadOfficeStatus();
 await loadRecentJobs();
 await restoreJobFromUrl();
}
async function logout(){
 if(smartBusy.value){
  try{
   await ElMessageBox.confirm("退出后当前检测会在服务器继续运行，可重新登录该账号查看历史和进度。","退出登录",{confirmButtonText:"退出登录",cancelButtonText:"取消",type:"warning"});
  }catch{return;}
 }
 try{await api.post("/auth/logout");}catch{}
 resetAuthState();
 authForm.password="";authForm.confirm="";authError.value="";
}
function resetAuthState(){
 restoreRun++;reportRun++;
 stopProgressPolling();
 smartBusy.value=false;reportBusy.value=false;detectJobId.value="";
 resetProgress();
 clearReport();
 recentJobs.value=[];selectedJobIds.value=[];historyBusy.value=false;
 smartTender.value=null;smartBids.value=[];smartNotice.value="";
 officeStatus.value=null;trialEnabled.value=false;
 activeAlignedId.value="";activeView.value="home";
 authMode.value="login";authForm.confirm="";
 authUser.value=null;authChecking.value=false;
}

const smartTender=ref<File|null>(null),smartBids=ref<File[]>([]);
const smartBid=computed(()=>smartBids.value[0]||null);
const multiResult=computed(()=>smartResult.value?.bid_files?.length>1);
const smartBusy=ref(false),smartError=ref(""),smartJobId=ref(""),detectJobId=ref(""),reportBusy=ref(false),smartResult=ref<any>(null);
const smartProgress=reactive({percent:0,message:"",elapsed:0,indeterminate:true});
let progressTimer:ReturnType<typeof setInterval>|undefined,progressTicker:ReturnType<typeof setInterval>|undefined;
let progressRun=0,progressPolling=false,progressStartedAt=0;
let detectRun=0;
const smartNotice=ref("");
const trialEnabled=ref(false),trialResult=ref<any>(null),structureError=ref("");
const recentJobs=ref<any[]>([]),recentLoading=ref(false);
const historyOpen=ref(true),selectedJobIds=ref<string[]>([]),historyBusy=ref(false);
const redetectOpen=ref(false),redetectJob=ref<any>(null),redetectTrial=ref(false);
const risksVisited=ref(false);
function isRunningJob(job:any){return job?.status==="running";}
const selectableRecentJobs=computed(()=>recentJobs.value.filter((job:any)=>!isRunningJob(job)));
const completedRecentCount=computed(()=>selectableRecentJobs.value.length);
const stoppedRecentCount=computed(()=>recentJobs.value.filter((job:any)=>job.status==="cancelled").length);
const runningRecentCount=computed(()=>recentJobs.value.length-completedRecentCount.value);
const allRecentSelected=computed(()=>selectableRecentJobs.value.length>0&&selectableRecentJobs.value.every((job:any)=>selectedJobIds.value.includes(job.job_id)));
const smartDrag=ref<"tender"|"bid"|"">("");
const alignedSections=computed(()=>((smartResult.value?.sections||[]) as any[]).filter(s=>s.status!=="extra"));
const activeAlignedId=ref("");
const activeAlignedIndex=computed(()=>{
 const list=alignedSections.value;
 const i=list.findIndex((s:any)=>String(s.id)===activeAlignedId.value);
 return i>=0?i:0;
});
const sectionFilter=ref("all");
const expanded=reactive<Record<string,boolean>>({});
const activeView=ref<"home"|"compare"|"risks"|"visual">("home");
watch(activeView,view=>{if(view==="risks"&&smartResult.value)risksVisited.value=true;});
const officeStatus=ref<{available:boolean;path?:string|null;message:string}|null>(null),officeStatusLoading=ref(false);
const smartReady=computed(()=>!!smartTender.value&&!!smartBid.value&&fileKind(smartTender.value)===fileKind(smartBid.value));
const isExcel=computed(()=>smartResult.value?.kind==="excel"||(!smartResult.value&&fileKind(smartTender.value||smartBid.value)==="xlsx"));
const guides=[
 {view:"home",title:"智能检测",text:"上传一份招标模板；Word 商务、技术和报价分册可一起上传，系统会合并核对章节。按需勾选「LibreOffice 页面对照」后开始检测。"},
 {view:"compare",title:"章节 / 工作表对照",text:"按章节或工作表核对模板与投标文件，高亮处为填写或差异内容，可点击查看原页。"},
 {view:"risks",title:"风险清单",text:"点击风险项查看对应章节或工作表，请逐项确认严重风险和人工复核项。"},
 {view:"visual",title:"页面对照",text:"Word 按章节定位原页，Excel 按打印页配对，查看页面文字与画面差异。"}
];
const stackSheets=ref(false);
watch(stackSheets,()=>{
 compareHeights.clear();compareRevision++;compareReadyItems=null;compareCacheRev=-1;
 nextTick(()=>updateCompareWindow(true));
});
const smartFileExt=computed(()=>smartTender.value?.name.toLowerCase().endsWith(".xlsx")?"xlsx":"docx");
const smartLoadingText=computed(()=>smartFileExt.value==="xlsx"?"正在逐个工作表比对单元格、公式、格式与图片，请稍候…":"正在定位模板章节并核对投标文件，大文件可能需要几分钟…");
function fileKind(file:File|null){return file&&file.name.toLowerCase().endsWith(".xlsx")?"xlsx":"docx";}
const wordPreview=ref<InstanceType<typeof WordPreview>>()
const hasPreview=computed(()=>trialResult.value?.mode==="word_preview")
const previewRows=computed(()=>{
 const groups=new Map<string,{finding:any,index:number}[]>()
 if(hasPreview.value)for(const sec of alignedSections.value){
  sec.findings.forEach((finding:any,index:number)=>{
   if(finding.rule_id==="FORMAT_OR_LAYOUT_CHANGED"&&finding.detail?.changes)return
   const key=sec.id+"/"+(finding.row_index??"section")
   if(!groups.has(key))groups.set(key,[])
   groups.get(key)!.push({finding,index})
  })
 }
 return groups
})
const formatGroups=computed(()=>{
 const result=new Map<string,{finding:any,index:number}>()
 for(const sec of alignedSections.value){
  const index=sec.findings.findIndex((f:any)=>f.rule_id==="FORMAT_OR_LAYOUT_CHANGED"&&f.detail?.changes)
  if(index>=0)result.set(sec.id,{finding:sec.findings[index],index})
 }
 return result
})
type CompareItem={key:string,kind:"sec",sec:any}|{key:string,kind:"row",sec:any,r:any,ri:number};
const compareHeights=new Map<string,number>();
const compareItems=computed<CompareItem[]>(()=>{
 const next:CompareItem[]=[];
 for(const sec of alignedSections.value){
  next.push({key:"sec-"+sec.id,kind:"sec",sec});
  const rows=sec.rows||[];
  for(let ri=0;ri<rows.length;ri++)next.push({key:"row-"+sec.id+"-"+ri,kind:"row",sec,r:rows[ri],ri});
 }
 return next;
});
function estimateCompareHeight(item:CompareItem){
 if(item.kind==="sec")return 46;
 const r=item.r;
 if(r.t_images?.length||r.b_images?.length)return 190;
 if(r.type==="sheet_row"||r.type==="table_row")return 58;
 if(String(r.type).startsWith("table_"))return 130;
 const t=String(r.t||"").length,b=String(r.b||"").length;
 const lines=Math.max(1,Math.ceil(Math.max(t,b)/42));
 return Math.min(280,28+Math.max(0,lines-1)*22);
}
const compareWin=reactive({top:0,bottom:0,items:[] as CompareItem[]});
let compareOffsets:number[]=[];
let compareReadyItems:CompareItem[]|null=null;
let compareCacheRev=-1,compareRevision=0;
let alignMeasureRaf=0,compareMeasureRaf=0,jumpTargetKey="";
function scheduleCompareMeasure(){
 if(compareMeasureRaf)return;
 compareMeasureRaf=requestAnimationFrame(()=>{compareMeasureRaf=0;measureCompareItems();});
}
function ensureCompareOffsets(items:CompareItem[]){
 if(compareReadyItems===items&&compareCacheRev===compareRevision)return;
 compareOffsets=new Array(items.length+1);
 let y=0;
 for(let i=0;i<items.length;i++){
  compareOffsets[i]=y;
  y+=compareHeights.get(items[i].key)??estimateCompareHeight(items[i]);
 }
 compareOffsets[items.length]=y;
 compareReadyItems=items;
 compareCacheRev=compareRevision;
}
function updateCompareWindow(force=false){
 const container=alignedViewport();
 const items=compareItems.value;
 if(!container||!container.clientHeight||!items.length){
  if(items.length||compareWin.items.length){
   if(compareWin.top)compareWin.top=0;
   if(compareWin.bottom)compareWin.bottom=0;
   if(compareWin.items.length)compareWin.items=[];
   compareReadyItems=null;compareCacheRev=-1;
  }
  return;
 }
 ensureCompareOffsets(items);
 const viewH=container.clientHeight,overscan=Math.max(500,Math.round(viewH*.8));
 const topY=Math.max(0,container.scrollTop-overscan),bottomY=container.scrollTop+viewH+overscan;
 let lo=0,hi=items.length;
 while(lo<hi){const mid=(lo+hi)>>1;if(compareOffsets[mid+1]<=topY)lo=mid+1;else hi=mid;}
 const start=Math.min(lo,items.length-1);
 let end=start;
 while(end<items.length&&compareOffsets[end]<bottomY)end++;
 if(end===start)end=start+1;
 const top=compareOffsets[start],bottom=compareOffsets[items.length]-compareOffsets[end];
 const slice=items.slice(start,end);
 const same=!force&&compareWin.top===top&&compareWin.bottom===bottom&&compareWin.items.length===slice.length&&compareWin.items.every((it,i)=>it.key===slice[i].key);
 if(same)return;
 compareWin.top=top;compareWin.bottom=bottom;compareWin.items=slice;
 scheduleCompareMeasure();
}
function measureCompareItems(){
 const container=alignedViewport();
 if(!container||!container.clientHeight)return;
 let changed=false;
 const els=container.querySelectorAll<HTMLElement>(".v-item[data-vkey]");
 for(const el of els){
  const key=el.dataset.vkey||"";
  const h=el.offsetHeight;
  if(key&&h>0&&compareHeights.get(key)!==h){compareHeights.set(key,h);changed=true;}
 }
 if(changed){compareRevision++;updateCompareWindow(true);}
}
function onAlignedImgLoad(){
 if(alignMeasureRaf)return;
 alignMeasureRaf=requestAnimationFrame(()=>{alignMeasureRaf=0;measureCompareItems();});
}
async function focusFormatRow(id:string,index:number){
 const key="row-"+id+"-"+index;
 const container=alignedViewport();
 const items=compareItems.value;
 const idx=items.findIndex(it=>it.key===key);
 if(container&&idx>=0){
  ensureCompareOffsets(items);
  const est=compareHeights.get(key)??estimateCompareHeight(items[idx]);
  container.scrollTop=Math.max(0,compareOffsets[idx]-container.clientHeight/2+est/2);
  jumpLockUntil=Date.now()+180;
  updateCompareWindow(true);
  await nextTick();
  requestAnimationFrame(()=>{
   measureCompareItems();
   const row=document.getElementById('aligned-'+id+'-row-'+index);
   if(row){
    const r=row.getBoundingClientRect(),c=container.getBoundingClientRect(),sticky=alignedStickyHeight(container);
    const delta=(r.top+r.height/2)-(c.top+sticky+(c.height-sticky)/2);
    if(Math.abs(delta)>4)container.scrollTop+=delta;
    document.querySelector(".risk-target")?.classList.remove("risk-target");
    row.classList.add("risk-target");
   }
  });
  return;
 }
 const row=document.getElementById('aligned-'+id+'-row-'+index);
 document.querySelector(".risk-target")?.classList.remove("risk-target");
 row?.classList.add("risk-target");
 row?.scrollIntoView({behavior:"smooth",block:"center"});
}
type View="home"|"compare"|"risks"|"visual"
const VIEWS:View[]=["home","compare","risks","visual"]
let previousView:View="home";
type ScrollPos={main?:number;side?:number};
const savedScroll=reactive<Record<string,ScrollPos>>({});
let scrollJobId="";
function resetViewScroll(jobId=""){
 for(const key of Object.keys(savedScroll))delete savedScroll[key];
 scrollJobId=jobId;
}
function scrollTopOf(selector:string){return document.querySelector<HTMLElement>(selector)?.scrollTop||0;}
function captureViewScroll(view:View=activeView.value){
 if(view==="home")savedScroll.home={main:scrollTopOf(".view-scroll")};
 else if(view==="compare")savedScroll.compare={main:scrollTopOf(".aligned-scroll"),side:scrollTopOf(".outline-list")};
 else if(view==="risks")savedScroll.risks={main:scrollTopOf(".diff-main"),side:scrollTopOf(".risk-side")};
}
function restoreViewScroll(view:View){
 if(view==="visual")return;
 nextTick(()=>{
  if(view==="home"){
   const main=document.querySelector<HTMLElement>(".view-scroll");
   if(main)main.scrollTop=savedScroll.home?.main||0;
  }else if(view==="compare"){
   const main=document.querySelector<HTMLElement>(".aligned-scroll");
   if(main)main.scrollTop=savedScroll.compare?.main||0;
   const side=document.querySelector<HTMLElement>(".outline-list");
   if(side)side.scrollTop=savedScroll.compare?.side||0;
   updateCompareWindow(true);
   syncActiveAligned();
  }else if(view==="risks"){
   const main=document.querySelector<HTMLElement>(".diff-main");
   if(main)main.scrollTop=savedScroll.risks?.main||0;
   const side=document.querySelector<HTMLElement>(".risk-side");
   if(side)side.scrollTop=savedScroll.risks?.side||0;
  }
 });
}
function isView(value:unknown):value is View{return typeof value==="string"&&VIEWS.includes(value as View);}
function syncHistoryState(view:View=activeView.value){
 if(window.history.state&&typeof window.history.state==="object")window.history.replaceState({...window.history.state,view},"");
}
function applyView(view:View,opts:{scroll?:boolean;record?:boolean}={}){
 if((view==="compare"||view==="risks")&&!smartResult.value)return false;
 if(view==="visual"&&!trialResult.value)return false;
 if(view==="visual"&&activeView.value!=="visual")previousView=activeView.value;
 if(view!==activeView.value)captureViewScroll(activeView.value);
 activeView.value=view;
 if(opts.record!==false)window.history.pushState({view,internal:true},"");
 syncHistoryState(view);
 restoreViewScroll(view);
 return true;
}
function previewRisk(id:string,j:number){
 wordPreview.value?.open(id,j)
 goView("visual")
}
function returnFromPreview(){
 const target=previousView!=="visual"?previousView:"compare";
 if(window.history.state?.internal&&window.history.state?.view==="visual"){
  window.history.back();
  window.setTimeout(()=>{
   if(activeView.value==="visual")applyView(target,{record:false,scroll:false});
  },160);
  return;
 }
 if(!applyView(target,{record:false,scroll:false}))return;
}
function onPopState(event:PopStateEvent){
 const view=event.state?.view;
 if(!isView(view))return;
 if(!applyView(view,{record:false,scroll:false}))return;
}
function goView(view:View){
 if(view===activeView.value){
  nextTick(()=>{if(view==="compare")syncActiveAligned();});
  return;
 }
 applyView(view);
}
const statusMeta:Record<string,{label:string;type:any;hint:string}>={
 running:{label:"检测中",type:"primary",hint:"任务正在检测中，可继续查看其他历史记录。"},
 cancelled:{label:"已停止",type:"info",hint:"检测已停止，可点击「继续」沿用原文件继续检测，或删除该记录。"},
 failed:{label:"失败",type:"danger",hint:"检测失败。"},
 critical:{label:"严重风险",type:"danger",hint:"发现可能导致废标的固定内容改动，请立即逐项核对。"},
 review_required:{label:"需人工复核",type:"warning",hint:"固定文字基本一致，但存在格式、结构或增补内容差异，请人工确认。"},
 no_configured_rule_violation:{label:"未发现规则异常",type:"success",hint:"未发现模板固定内容被修改。"}
};
const secStatusType:Record<string,any>={critical:"danger",review:"warning",filled:"primary",unchanged:"success",extra:"warning",missing:"danger"};
const sevLabel:Record<string,string>={critical:"严重",manual_review:"复核",info:"提示"};
const sevType:Record<string,any>={critical:"danger",manual_review:"warning",info:"info"};
const statusText:Record<string,string>={queued:"排队中",running:"检测中",completed:"已完成",failed:"失败",critical:"严重风险",review_required:"需人工复核",no_configured_rule_violation:"未发现规则异常",manual_review:"人工复核",info:"提示",filled:"已填写",unchanged:"未改动",extra:"模板外新增",missing:"章节缺失"};
function cnStatus(s:string){return statusText[s]||s||"—";}
const ruleLabels:Record<string,string>={ADDED_CONTENT:"新增段落",BID_SECTION_IMAGE_ONLY:"章节为图片/扫描件",EXTRA_BID_SECTION:"模板外章节",EXTRA_TABLE_ADDED:"新增表格",FIELD_VALUE_REVIEW:"填写值复核",FIXED_TEXT_CHANGED:"固定文字改动",FORMAT_OR_LAYOUT_CHANGED:"排版格式差异",IMAGE_OR_SEAL_ADDED:"图片/签章增加",IMAGE_OR_SEAL_MISSING:"图片/签章缺失",PARAGRAPH_EXTRA_TEXT:"段落额外文字",SECTION_TITLE_CHANGED:"章节标题改动",SECTION_TITLE_OPTION_CHANGED:"标题选项填写",TABLE_ROW_OR_HEADER_CHANGED:"表格行/表头改动",TABLE_STRUCTURE_CHANGED:"表格结构变化",TEMPLATE_ITEM_REWRITTEN:"模板条目改写",TEMPLATE_SECTION_MISSING:"模板章节缺失",TEMPLATE_TABLE_MISSING:"模板表格缺失",TEMPLATE_TEXT_MISSING:"模板文字缺失",TABLE_LABEL_FILLED:"表格标签后填写",TABLE_FIXED_CELL_CHANGED:"表格固定单元格改动",TABLE_FIXED_CELL_CLEARED:"表格固定单元格被清空",SHEET_MISSING:"模板工作表缺失",EXTRA_SHEET:"模板外工作表",SHEET_ORDER_CHANGED:"工作表顺序变化",SHEET_STATE_CHANGED:"工作表可见状态变化",SHEET_PROTECTION_CHANGED:"工作表保护状态变化",MERGED_RANGES_CHANGED:"合并单元格变化",PRINT_AREA_CHANGED:"打印区域变化",PAGE_SETUP_CHANGED:"页面设置变化",FIXED_CELL_CHANGED:"固定单元格内容改动",FIXED_CELL_CLEARED:"固定单元格内容被清空",MIXED_TEXT_FILLED:"混合文本填写",FORMULA_CHANGED:"公式改动",CELL_STYLE_CHANGED:"单元格格式改动",FILLED_CELL_STYLE_CHANGED:"填写单元格格式变化",ROW_VISIBILITY_CHANGED:"行隐藏状态变化",COLUMN_VISIBILITY_CHANGED:"列隐藏状态变化",ROW_HEIGHT_CHANGED:"行高变化",COLUMN_WIDTH_CHANGED:"列宽变化",ORIGINAL_IMAGE_REMOVED:"原有图片/签章缺失",IMAGE_ADDED:"新增图片/签章",EXTRA_CELL_CONTENT:"模板外新增内容",EXTERNAL_LINK_TARGET_CHANGED:"外部链接目标变化",EXTERNAL_LINK_PATH_REWRITTEN:"外部链接路径重写",OOXML_FEATURE_INVENTORY_CHANGED:"工作簿对象数量变化",OOXML_FEATURE_PARTS_REVIEW:"工作簿对象部件变化"};
function ruleText(id:string){return ruleLabels[id]||"规则核对";}
function pickFile(which:"tender"|"bid",event:Event,append=false){
 const target=event.target as HTMLInputElement;
 if(target.files?.length)setFiles(which,Array.from(target.files),append);
 target.value="";
}
function dropFile(which:"tender"|"bid",event:DragEvent){
 smartDrag.value="";
 if(event.dataTransfer?.files.length)setFiles(which,Array.from(event.dataTransfer.files));
}
function clearReport(){
 stopProgressPolling();
 smartResult.value=null;trialResult.value=null;structureError.value="";
 smartJobId.value="";
 risksVisited.value=false;
 smartError.value="";
 resetViewScroll();
 setJobParam("");
}
function setJobParam(jobId:string){
 const url=new URL(window.location.href);
 if(jobId)url.searchParams.set("job",jobId);else url.searchParams.delete("job");
 const target=url.pathname+url.search+url.hash;
 const current=window.location.pathname+window.location.search+window.location.hash;
 if(target!==current)window.history.replaceState(window.history.state,"",target);
}
function formatElapsed(seconds:number){
 const total=Math.max(0,Math.floor(seconds));
 return total<60?total+" 秒":Math.floor(total/60)+" 分 "+String(total%60).padStart(2,"0")+" 秒";
}
function formatTime(ts:number){
 if(!ts)return "";
 const d=new Date(ts*1000);
 if(Number.isNaN(d.getTime()))return "";
 const pad=(n:number)=>String(n).padStart(2,"0");
 return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
async function loadRecentJobs(silent=false){
 if(!silent)recentLoading.value=true;
 try{
  const {data}=await api.get("/smart/recent-jobs",{params:{limit:10},timeout:5000});
  const seen=new Set<string>();
  const items=(Array.isArray(data?.items)?data.items:[]).filter((job:any)=>{
   if(!job?.job_id||seen.has(job.job_id))return false;
   seen.add(job.job_id);return true;
  });
  if(detectJobId.value&&!items.some((job:any)=>job.job_id===detectJobId.value)){
   const local=recentJobs.value.find((job:any)=>job.job_id===detectJobId.value);
   if(local)items.unshift({...local,status:"running"});
  }
  recentJobs.value=items;
  const valid=new Set(selectableRecentJobs.value.map((job:any)=>job.job_id));
  selectedJobIds.value=selectedJobIds.value.filter((id:string)=>valid.has(id));
 }catch{/* 保留上一次列表 */}
 finally{if(!silent)recentLoading.value=false;}
}
let stopRefreshRun=0;
async function refreshStoppedJob(jobId:string){
 const run=++stopRefreshRun;
 for(let i=0;i<120;i++){
  await loadRecentJobs(true);
  if(run!==stopRefreshRun||smartBusy.value)return;
  const job=recentJobs.value.find((j:any)=>j.job_id===jobId);
  if(job&&job.status!=="running")return;
  await new Promise(resolve=>setTimeout(resolve,1000));
  if(run!==stopRefreshRun||smartBusy.value)return;
 }
}
function addRunningJob(jobId:string,tenderFile:string,bidFiles:string[],trial:boolean,message:string){
 if(!jobId)return;
 recentJobs.value=[{
  job_id:jobId,tender_file:tenderFile||"",bid_file:bidFiles.join("、"),bid_files:bidFiles,
  status:"running",summary:{},started_at:Date.now()/1000,finished_at:0,progress:1,
  message:message||"正在检测…",has_trial:!!trial,kind:/[.](xlsx)$/i.test(tenderFile||"")?"excel":"docx"
 },...recentJobs.value.filter((job:any)=>job.job_id!==jobId)];
}
function updateRunningJob(jobId:string,pct:number,message?:string){
 const job=recentJobs.value.find((item:any)=>item.job_id===jobId&&item.status==="running");
 if(!job)return;
 if(pct>0)job.progress=pct;
 if(message)job.message=message;
}
function toggleJobSelect(id:string,checked:boolean){
 if(checked){if(!selectedJobIds.value.includes(id))selectedJobIds.value.push(id);}
 else selectedJobIds.value=selectedJobIds.value.filter((x:string)=>x!==id);
}
function toggleAllRecent(){
 selectedJobIds.value=allRecentSelected.value?[]:selectableRecentJobs.value.map((job:any)=>job.job_id);
}
async function deleteRecentJobs(ids:string[]){
 if(!ids.length||smartBusy.value||historyBusy.value)return;
 const label=ids.length===1?"该条检测记录":"选中的 "+ids.length+" 条检测记录";
 try{
  await ElMessageBox.confirm(`确认删除${label}？对应上传文件、报告和页面渲染文件会从本地 temp/ 目录删除，无法恢复。`,"删除检测记录",{type:"warning",confirmButtonText:"删除",cancelButtonText:"取消"});
 }catch{return;}
 historyBusy.value=true;
 try{
  const results=await Promise.allSettled(ids.map(id=>api.delete(`/smart/jobs/${id}`,{timeout:15000})));
  const failed=results.filter(result=>result.status==="rejected").length;
  const deleted=results.length-failed;
  if(ids.includes(smartJobId.value)&&deleted>0){
   const view=activeView.value;
   stopProgressPolling();smartResult.value=null;trialResult.value=null;structureError.value="";
   smartJobId.value="";smartError.value="";setJobParam("");
   if(view!=="home"){activeView.value="home";syncHistoryState("home");}
  }
  smartNotice.value=failed?`已删除 ${deleted} 条，另有 ${failed} 条删除失败，请重试。`:`已删除 ${deleted} 条检测记录。`;
 }finally{
  historyBusy.value=false;
  await loadRecentJobs();
 }
}
async function renameRecentJob(job:any){
 if(!job?.job_id||historyBusy.value)return;
 let value="";
 try{
  const res=await ElMessageBox.prompt("输入新的任务名称，留空可恢复显示原招标文件名。","重命名任务",{
   confirmButtonText:"保存",cancelButtonText:"取消",
   inputValue:job.name||"",
   inputPlaceholder:job.tender_file||"任务名称",
   inputValidator:(v:string)=>{const t=(v||"").trim();return t.length>80?"名称不能超过 80 个字符":true;}
  });
  value=String(res.value||"").trim();
 }catch{return;}
 historyBusy.value=true;
 try{
  await api.post(`/smart/jobs/${job.job_id}/rename`,{name:value},{timeout:10000});
  await loadRecentJobs(true);
  smartNotice.value=value?`任务已重命名为「${value}」。`:"已恢复显示原招标文件名。";
 }catch(e:any){
  const detail=e?.response?.data?.detail;
  smartNotice.value="重命名失败："+(typeof detail==="string"?detail:e.message||"请稍后重试");
 }finally{
  historyBusy.value=false;
 }
}
function deleteRecentJob(job:any){return deleteRecentJobs([job.job_id]);}
function deleteSelectedJobs(){return deleteRecentJobs([...selectedJobIds.value]);}
async function openRecent(job:any){
 if(reportBusy.value||!job?.job_id)return;
 if(window.matchMedia("(max-width:960px)").matches)historyOpen.value=false;
 if(job.status==="cancelled"){
  smartNotice.value="该任务已停止检测，可点击「继续」沿用原文件继续检测，或点击「删除」移除记录。";
  return;
 }
 if(isRunningJob(job)){
  if(activeView.value!=="home"){activeView.value="home";syncHistoryState("home");}
  if(smartBusy.value){
   if(job.job_id===detectJobId.value){
    smartJobId.value=job.job_id;setJobParam(job.job_id);
    smartResult.value=null;trialResult.value=null;structureError.value="";
   }
  }else{
   setJobParam(job.job_id);
   void restoreJobFromUrl();
  }
  return;
 }
 if(!smartBusy.value)restoreRun++;
 const run=++reportRun;
 reportBusy.value=true;
 smartNotice.value="";
 if(!smartBusy.value)smartError.value="";
 try{
  const {data}=await api.get(`/smart/report/${job.job_id}`,{timeout:30000});
  if(run!==reportRun)return;
  setJobParam(job.job_id);
  await applyJobResult(job.job_id,data,{keepProgress:smartBusy.value});
 }catch(e:any){
  if(run!==reportRun)return;
  const detail=e?.response?.data?.detail;
  if(!smartBusy.value){
   clearReport();
   if(activeView.value!=="home"){activeView.value="home";syncHistoryState("home");}
  }
  smartError.value=typeof detail==="string"?detail:e.message||"加载最近检测结果失败";
 }finally{
  reportBusy.value=false;
 }
}
function openRedetect(job:any){
 if(smartBusy.value||historyBusy.value||!job?.job_id)return;
 redetectJob.value=job;
 redetectTrial.value=!!job.has_trial&&!!officeStatus.value?.available;
 redetectOpen.value=true;
}
function openRedetectCurrent(){
 if(!smartJobId.value)return;
 const job=recentJobs.value.find((j:any)=>j.job_id===smartJobId.value)||{
  job_id:smartJobId.value,tender_file:smartResult.value?.tender_file||"",
  bid_file:smartResult.value?.bid_file||"",has_trial:!!(trialResult.value||smartResult.value?.trial)
 };
 openRedetect(job);
}
async function startSavedJob(job:any, mode:"redetect"|"continue", trial:boolean){
 if(!job?.job_id||smartBusy.value)return;
 const isContinue=mode==="continue";
 const label=isContinue?"继续检测":"重新检测";
 const run=++detectRun;
 restoreRun++;reportRun++;
 smartBusy.value=true;smartNotice.value="";smartError.value="";clearReport();
 resetProgress(isContinue?"正在继续检测…":"正在创建重新检测任务…");
 const useTrial=isContinue?!!job.trial:trial;
 trialEnabled.value=useTrial;
 if(activeView.value!=="home"){activeView.value="home";syncHistoryState("home");}
 try{
  const {data}=await api.post(`/smart/jobs/${job.job_id}/${mode}`,null,{params:isContinue?{}:{trial},timeout:30000});
  const jobId=data?.job_id||(isContinue?job.job_id:"");
  if(!jobId)throw new Error("后端未返回任务编号");
  if(run!==detectRun){
   api.post(`/smart/jobs/${jobId}/cancel`,null,{timeout:5000}).catch(()=>{});
   return;
  }
  smartJobId.value=jobId;detectJobId.value=jobId;setJobParam(jobId);startProgressPolling(jobId);
  addRunningJob(jobId,job.tender_file||"",Array.isArray(job.bid_files)&&job.bid_files.length?job.bid_files:String(job.bid_file||"").split("、").filter(Boolean),useTrial,isContinue?"正在继续检测…":"正在准备重新检测…");
  while(run===detectRun&&smartBusy.value){
   await new Promise(resolve=>setTimeout(resolve,1000));
   if(run!==detectRun||!smartBusy.value)return;
   const {data:state}=await api.get(`/smart/jobs/${jobId}`,{timeout:5000});
   if(state.status==="completed"){
    stopProgressPolling();
    const {data:rep}=await api.get(`/smart/report/${jobId}`,{timeout:30000});
    if(run!==detectRun)return;
    if(smartJobId.value&&smartJobId.value!==jobId){
     smartNotice.value=`${label}完成，结果已保存到检测历史。`;
     return;
    }
    await applyJobResult(jobId,rep);
    return;
   }
   if(state.status==="failed"){
    stopProgressPolling();
    if(smartJobId.value&&smartJobId.value!==jobId){
     smartNotice.value=`${label}失败：`+(state.error||"未知错误");
     return;
    }
    clearReport();
    smartError.value=state.error||`${label}失败`;
    return;
   }
   if(state.status==="cancelled"){
    stopProgressPolling();
    if(smartJobId.value===jobId){smartBusy.value=false;clearReport();}
    smartNotice.value="该任务已停止检测，可点击「继续」继续检测，或点击「删除」移除记录。";
    return;
   }
  }
 }catch(e:any){
  if(run!==detectRun)return;
  const detail=e?.response?.data?.detail;
  if(smartJobId.value&&smartJobId.value!==detectJobId.value){
   smartNotice.value=`${label}失败：`+(typeof detail==="string"?detail:e.message||"请稍后重试");
   return;
  }
  clearReport();
  smartError.value=typeof detail==="string"?detail:(detail?JSON.stringify(detail):e.message||`${label}失败`);
 }finally{
  if(run===detectRun){stopProgressPolling();smartProgress.indeterminate=false;smartBusy.value=false;detectJobId.value="";void loadRecentJobs();}
 }
}
async function startRedetect(){
 const job=redetectJob.value;
 if(!job?.job_id||smartBusy.value)return;
 const trial=!!redetectTrial.value&&!!officeStatus.value?.available;
 redetectOpen.value=false;
 await startSavedJob(job,"redetect",trial);
}
function continueStoppedJob(job:any){
 if(smartBusy.value||historyBusy.value||!job?.job_id)return;
 void startSavedJob(job,"continue",!!job.trial);
}
function stopProgressPolling(){
 progressRun++;progressPolling=false;
 if(progressTimer!==undefined){clearInterval(progressTimer);progressTimer=undefined;}
 if(progressTicker!==undefined){clearInterval(progressTicker);progressTicker=undefined;}
}
function resetProgress(message=""){
 stopProgressPolling();
 smartProgress.percent=0;smartProgress.message=message;smartProgress.elapsed=0;smartProgress.indeterminate=true;
}
async function pollProgress(jobId:string,run:number){
 if(run!==progressRun||progressPolling)return;
 progressPolling=true;
 try{
  const {data}=await api.get(`/smart/jobs/${jobId}`,{timeout:5000});
  if(run!==progressRun)return;
  const pct=Math.max(0,Math.min(99,Number(data.progress)||0));
  smartProgress.percent=Math.max(smartProgress.percent,pct);
  if(data.message)smartProgress.message=data.message;
  smartProgress.indeterminate=!smartProgress.percent;
  if(typeof data.elapsed_seconds==="number")smartProgress.elapsed=Math.max(smartProgress.elapsed,Math.round(data.elapsed_seconds));
  updateRunningJob(jobId,pct,typeof data.message==="string"?data.message:undefined);
 }catch(e:any){
  if(e?.response?.status!==404&&run===progressRun&&!smartProgress.message)smartProgress.message="正在处理，请稍候…";
 }finally{
  if(run===progressRun)progressPolling=false;
 }
}
function startProgressPolling(jobId:string){
 stopProgressPolling();
 const run=progressRun;
 progressStartedAt=Date.now();
 smartProgress.percent=0;smartProgress.elapsed=0;smartProgress.indeterminate=true;
 progressTicker=window.setInterval(()=>{
  if(run===progressRun)smartProgress.elapsed=Math.floor((Date.now()-progressStartedAt)/1000);
 },1000);
 progressTimer=window.setInterval(()=>{
  if(run===progressRun)void pollProgress(jobId,run);
 },1000);
 void pollProgress(jobId,run);
}
function setFiles(which:"tender"|"bid",files:File[],append=false){
 if(smartBusy.value)return;
 smartNotice.value="";
 const next=append?[...smartBids.value,...files]:files;
 let error="";
 if(next.some(f=>!f.size||f.size>300*1024*1024))error="文件不能为空，单个文件不能超过 300 MB";
 else if(next.some(f=>!/[.](docx|xlsx)$/i.test(f.name)||f.name.startsWith("~$")))error="请选择 DOCX 或 XLSX 正式文件，排除 Office 临时文件";
 else if(which==="tender"&&next.length>1)error="请选择一份招标模板";
 else if(next.length>1&&next.some(f=>fileKind(f)!=="docx"))error="分册检测仅支持多份 DOCX，Excel 请上传一份工作簿";
 else if(new Set(next.map(f=>f.name)).size!==next.length)error="分册文件名重复，请检查所选文件";
 if(error){smartError.value=error;return;}
 clearReport();
 if(which==="tender")smartTender.value=next[0];
 else smartBids.value=next;
}
function removeVolume(index:number){
 if(smartBusy.value)return;
 smartBids.value.splice(index,1);
 clearReport();
}
async function startSmartDetect(){
 if(!smartReady.value||smartBusy.value)return;
 const run=++detectRun;
 restoreRun++;reportRun++;
 smartBusy.value=true;smartNotice.value="";clearReport();resetProgress("正在创建检测任务…");
 try{
  let jobId="";
  try{
   const {data:job}=await api.post("/smart/jobs");
   if(run!==detectRun)return;
   jobId=job?.job_id||"";
  }catch(e:any){
   if(run!==detectRun)return;
   if(e?.response?.status!==404)throw e;
  }
  if(run!==detectRun)return;
  const fd=new FormData();
  fd.append("tender_file",smartTender.value!);
  for(const file of smartBids.value)fd.append("bid_file",file);
  if(trialEnabled.value)fd.append("trial","true");
  if(jobId){
   fd.append("job_id",jobId);
   smartJobId.value=jobId;
   detectJobId.value=jobId;
   setJobParam(jobId);
   smartProgress.message="正在上传文件…";
   addRunningJob(jobId,smartTender.value?.name||"",smartBids.value.map(file=>file.name),trialEnabled.value,"正在上传文件…");
   startProgressPolling(jobId);
  }else{
   smartProgress.message=trialEnabled.value?"正在检测原件、调用 LibreOffice 渲染页面，请稍候…":smartLoadingText.value;
  }
  const endpoint=fileKind(smartTender.value)==="xlsx"?"/smart/excel-detect":"/smart/word-detect";
  const {data}=await api.post(endpoint,fd,{timeout:trialEnabled.value?0:600000});
  if(run!==detectRun)return;
  stopProgressPolling();
  if(data?.reused&&data.job_id){
   const reusedId=String(data.job_id);
   if(smartJobId.value&&smartJobId.value!==jobId&&smartJobId.value!==reusedId){
    smartNotice.value="检测完成，已复用相同文件与配置的历史结果，可在检测历史中查看。";
    return;
   }
   detectJobId.value="";
   setJobParam(reusedId);
   smartNotice.value="检测到相同的文件与配置，已直接复用历史检测结果。";
   await applyJobResult(reusedId,data.result);
   await loadRecentJobs();
   return;
  }
  if(smartJobId.value&&smartJobId.value!==data.job_id){
   smartNotice.value=data.result?.error?"检测未完成："+data.result.error:"检测完成，结果已保存到检测历史。";
   return;
  }
  smartProgress.percent=100;smartProgress.message="检测完成";
  structureError.value=data.result.error||"";
  smartResult.value=structureError.value?null:data.result;
  trialResult.value=data.trial_result?.kind==="visual"?data.trial_result:null;
  if(trialEnabled.value&&!trialResult.value&&!data.result.trial?.error){
   smartResult.value.trial={error:"后端未返回页面报告，请重启新版后端后重新检测"};
  }
  smartJobId.value=data.job_id;
  activeView.value=smartResult.value?"compare":"home";
  syncHistoryState();
  if(structureError.value)smartError.value="结构检测未完成："+structureError.value+(trialResult.value?"。可手动打开「页面对照」。":"");
  await initializeReport();
 }catch(e:any){
  if(run!==detectRun)return;
  const detail=e?.response?.data?.detail;
  const message=typeof detail==="string"?detail:(detail?JSON.stringify(detail):e.message||"智能检测失败");
  if(smartJobId.value&&detectJobId.value&&smartJobId.value!==detectJobId.value){
   smartNotice.value="检测失败："+message;
   return;
  }
  smartError.value=message;
 }finally{
  if(run===detectRun){stopProgressPolling();smartProgress.indeterminate=false;smartBusy.value=false;detectJobId.value="";void loadRecentJobs();}
 }
}
async function stopSmartDetect(){
 if(!smartBusy.value)return;
 detectRun++;
 restoreRun++;
 const jobId=detectJobId.value||smartJobId.value||new URL(window.location.href).searchParams.get("job")||"";
 const viewingOther=!!smartJobId.value&&smartJobId.value!==jobId;
 stopProgressPolling();
 smartBusy.value=false;
 detectJobId.value="";
 smartProgress.indeterminate=false;
 resetProgress();
 if(!viewingOther)clearReport();
 if(jobId&&/^[a-f0-9]{12}$/.test(jobId)){
  try{await api.post(`/smart/jobs/${jobId}/cancel`,null,{timeout:5000});}catch{/* 任务可能已结束或已清理 */}
 }
 smartNotice.value="已停止检测，任务已保留在检测历史，可点击「继续」继续检测或「删除」移除记录。";
 if(jobId&&/^[a-f0-9]{12}$/.test(jobId))void refreshStoppedJob(jobId);
 else void loadRecentJobs();
}
async function initializeReport(){
 stackSheets.value=false;
 for(const k of Object.keys(expanded))delete expanded[k];
 const allSections=smartResult.value?.sections||[];
 const bigReport=allSections.reduce((n:number,s:any)=>n+(s.rows?.length||0),0)>600;
 if(!bigReport)for(const s of allSections)expanded[s.id]=s.status==="critical"||s.status==="missing";
 sectionFilter.value="all";
 activeAlignedId.value="";
 jumpTargetKey="";
 compareHeights.clear();compareRevision++;compareReadyItems=null;compareCacheRev=-1;
 compareWin.top=0;compareWin.bottom=0;compareWin.items=[];
 await nextTick();
 window.scrollTo({top:0});
 updateCompareWindow(true);
 syncActiveAligned();
}
async function fetchTrialReport(jobId:string){
 try{
  const {data}=await api.get(`/smart/report/${jobId}`,{params:{trial:true},timeout:30000});
  return data?.kind==="visual"?data:null;
 }catch{return null;}
}
async function applyJobResult(jobId:string,result:any,opts:{keepProgress?:boolean}={}){
 const nextTrial=result?.trial?await fetchTrialReport(jobId):null;
 if(scrollJobId!==jobId)resetViewScroll(jobId);
 risksVisited.value=false;
 structureError.value=result?.error||"";
 smartResult.value=structureError.value?null:result;
 smartJobId.value=jobId;
 trialResult.value=nextTrial;
 if(!opts.keepProgress){smartProgress.percent=100;smartProgress.message="检测完成";smartProgress.indeterminate=false;}
 if(structureError.value){
  smartError.value="结构检测未完成："+structureError.value+(trialResult.value?"。可手动打开「页面对照」。":"");
 }
 if(smartResult.value){
  activeView.value="compare";
  await initializeReport();
 }else if(trialResult.value){
  activeView.value="visual";
 }else{
  activeView.value="home";
 }
 syncHistoryState();
}
let restoreRun=0,reportRun=0;
async function restoreJobFromUrl(){
 const jobId=new URL(window.location.href).searchParams.get("job")||"";
 if(!/^[a-f0-9]{12}$/.test(jobId))return;
 const run=++restoreRun;
 try{
  const {data}=await api.get(`/smart/report/${jobId}`,{timeout:30000});
  if(run!==restoreRun)return;
  await applyJobResult(jobId,data);
  return;
 }catch(e:any){
  if(run!==restoreRun||e?.response?.status!==404)return;
 }
 let state:any;
 try{state=(await api.get(`/smart/jobs/${jobId}`,{timeout:5000})).data;}catch{return;}
 if(run!==restoreRun)return;
 if(state?.status==="running"||state?.status==="queued"){
  if(smartJobId.value!==jobId)clearReport();
  smartJobId.value=jobId;detectJobId.value=jobId;setJobParam(jobId);
  smartBusy.value=true;
  startProgressPolling(jobId);
  smartProgress.percent=Math.max(0,Math.min(99,Number(state.progress)||0));
  if(state.message)smartProgress.message=state.message;
  smartProgress.indeterminate=!smartProgress.percent;
  updateRunningJob(jobId,smartProgress.percent,typeof state.message==="string"?state.message:undefined);
  try{
   while(run===restoreRun&&smartBusy.value){
    await new Promise(resolve=>setTimeout(resolve,1000));
    if(run!==restoreRun||!smartBusy.value)return;
    const {data}=await api.get(`/smart/jobs/${jobId}`,{timeout:5000});
    if(data.status==="completed"){
     stopProgressPolling();
     if(smartJobId.value&&smartJobId.value!==jobId){
      smartNotice.value="检测完成，结果已保存到检测历史。";
      return;
     }
     const rep=await api.get(`/smart/report/${jobId}`,{timeout:30000});
     smartBusy.value=false;
     await applyJobResult(jobId,rep.data);
     return;
    }
    if(data.status==="failed"){
     stopProgressPolling();
     if(smartJobId.value&&smartJobId.value!==jobId){
      smartNotice.value="检测失败："+(data.error||"未知错误");
      return;
     }
     smartBusy.value=false;
     clearReport();
     smartError.value=data.error||"智能检测失败";
     return;
    }
    if(data.status==="cancelled"){
     stopProgressPolling();
     if(smartJobId.value===jobId){smartBusy.value=false;clearReport();}
     smartNotice.value="该任务已停止检测，可点击「继续」沿用原文件继续检测，或点击「删除」移除记录。";
     return;
    }
   }
  }catch(e:any){
   if(smartJobId.value&&smartJobId.value!==jobId)smartNotice.value="恢复任务状态失败："+(e?.message||"请稍后重试");
   else smartError.value=e?.message||"恢复任务状态失败";
  }finally{
   if(run===restoreRun){
    stopProgressPolling();
    smartBusy.value=false;
    if(detectJobId.value===jobId)detectJobId.value="";
    void loadRecentJobs();
   }
  }
  return;
 }
 if(state?.status==="failed"){
  smartError.value=state.error||"智能检测失败";
  setJobParam("");
 }
}
function resetSmart(){smartTender.value=null;smartBids.value=[];smartNotice.value="";clearReport();resetProgress();activeAlignedId.value="";activeView.value="home";syncHistoryState("home");}
async function loadOfficeStatus(){
 if(officeStatusLoading.value)return;
 officeStatusLoading.value=true;
 try{const {data}=await api.get("/tools/libreoffice/status");officeStatus.value=data.available&&!data.page_compare
   ?{available:false,message:"后端仍是旧版本，请重启后端以启用页面对照"}:data;}
 catch(e:any){officeStatus.value={available:false,path:null,message:e?.response?.data?.detail||"无法检测 LibreOffice 状态，请确认后端已启动"};}
 finally{officeStatusLoading.value=false;if(!officeStatus.value?.available)trialEnabled.value=false;}
}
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
function isFormatFinding(f:any){return f.rule_id==="FORMAT_OR_LAYOUT_CHANGED"&&!!f.detail?.changes;}
function hasRowPosition(sec:any,f:any){
 const ri=f.row_index;
 return Number.isInteger(ri)&&ri>=0&&ri<(sec.rows?.length||0);
}
function findingsAtRow(sec:any,ri:number){
 return (sec.findings||[]).map((f:any,index:number)=>({f,index})).filter(({f}:any)=>!isFormatFinding(f)&&f.row_index===ri);
}
function gotoSection(id:string,rowIndex?:number){
 expanded[id]=true;sectionFilter.value="all";
 activeView.value="risks";
 nextTick(()=>{
  const section=document.getElementById("smart-"+id);
  const row=Number.isInteger(rowIndex)?section?.querySelector<HTMLElement>('[data-report-row="'+rowIndex+'"]'):null;
  document.querySelector(".risk-target")?.classList.remove("risk-target");
  row?.classList.add("risk-target");
  (row||section)?.scrollIntoView({behavior:"smooth",block:row?"center":"start"});
 });
}
function openSmartHtml(){if(smartJobId.value)window.open(`/api/smart/report/${smartJobId.value}/html`,"_blank");}
let jumpLockUntil=0,scrollRaf=0;
function alignedViewport(){
 return document.querySelector<HTMLElement>(".aligned-scroll");
}
function alignedStickyHeight(container:HTMLElement){
 const header=container.querySelector<HTMLElement>(".aligned-header");
 return header&&getComputedStyle(header).position==="sticky"?header.offsetHeight:0;
}
function syncActiveAligned(){
 if(activeView.value!=="compare"||Date.now()<jumpLockUntil)return;
 const list=alignedSections.value;
 const container=alignedViewport();
 if(!list.length||!container||!container.clientHeight)return;
 if(container.scrollHeight>container.clientHeight+2&&container.scrollTop+container.clientHeight>=container.scrollHeight-2){
  activeAlignedId.value=String(list[list.length-1].id);
  return;
 }
 const items=compareItems.value;
 ensureCompareOffsets(items);
 const probe=container.scrollTop+20;
 let current=list[0];
 for(let i=0;i<items.length;i++){
  const item=items[i];
  if(item.kind!=="sec")continue;
  if(compareOffsets[i]<=probe)current=item.sec;else break;
 }
 activeAlignedId.value=String(current.id);
}
function onAlignedScroll(){
 if(scrollRaf)return;
 scrollRaf=requestAnimationFrame(()=>{
  scrollRaf=0;
  updateCompareWindow();
  syncActiveAligned();
 });
}
function settleAlignedJump(n=0){
 if(!jumpTargetKey)return;
 const container=alignedViewport();
 if(!container)return;
 const wrap=[...container.querySelectorAll<HTMLElement>(".v-item[data-vkey]")].find(el=>el.dataset.vkey===jumpTargetKey);
 if(!wrap)return;
 const title=wrap.querySelector<HTMLElement>(".aligned-sec-title")||wrap;
 const desired=alignedStickyHeight(container)+6;
 const actual=title.getBoundingClientRect().top-container.getBoundingClientRect().top;
 if(Math.abs(actual-desired)>1&&n<4){
  container.scrollTop+=actual-desired;
  updateCompareWindow(true);
  requestAnimationFrame(()=>settleAlignedJump(n+1));
 }else if(n<2){
  measureCompareItems();
  requestAnimationFrame(()=>settleAlignedJump(n+1));
 }
}
function jumpToAligned(id:string|number){
 const container=alignedViewport();
 if(!container||!container.clientHeight)return;
 const items=compareItems.value;
 const idx=items.findIndex(it=>it.kind==="sec"&&String(it.sec.id)===String(id));
 const el=document.getElementById("aligned-"+id);
 if(idx<0&&!el)return;
 activeAlignedId.value=String(id);
 jumpLockUntil=Date.now()+250;
 if(idx>=0){
  ensureCompareOffsets(items);
  jumpTargetKey=items[idx].key;
  container.scrollTop=Math.max(0,compareOffsets[idx]-6);
  updateCompareWindow(true);
  requestAnimationFrame(()=>settleAlignedJump(0));
  return;
 }
 if(el){
  const top=el.getBoundingClientRect().top-container.getBoundingClientRect().top+container.scrollTop-alignedStickyHeight(container)-6;
  container.scrollTo({top:Math.max(0,top)});
 }
}
function stepAligned(delta:number){
 const list=alignedSections.value;
 if(!list.length)return;
 const next=Math.min(list.length-1,Math.max(0,activeAlignedIndex.value+delta));
 jumpToAligned(list[next].id);
}
watch(activeAlignedId,()=>{
 nextTick(()=>{
  const list=document.querySelector(".outline-list") as HTMLElement|null;
  const item=list?.querySelector<HTMLElement>('[data-outline="'+activeAlignedId.value+'"]');
  if(!list||!item)return;
  const ir=item.getBoundingClientRect(),lr=list.getBoundingClientRect();
  if(ir.top<lr.top)list.scrollTop-=lr.top-ir.top+8;
  else if(ir.bottom>lr.bottom)list.scrollTop+=ir.bottom-lr.bottom+8;
 });
});
function onBeforeUnload(event:BeforeUnloadEvent){
 if(!smartBusy.value)return;
 event.preventDefault();
 event.returnValue="";
}
onMounted(()=>{
 window.addEventListener("popstate",onPopState);
 window.addEventListener("beforeunload",onBeforeUnload);
 window.history.replaceState({...window.history.state,view:activeView.value},"");
 window.history.pushState({view:activeView.value,internal:true},"");
 void loadSession();
});
onUnmounted(()=>{
 window.removeEventListener("popstate",onPopState);
 window.removeEventListener("beforeunload",onBeforeUnload);
 if(scrollRaf)cancelAnimationFrame(scrollRaf);
 restoreRun++;
 stopProgressPolling();
});
function rowClass(r:any){return `row-${r.status||r.type}`;}
function wordRowNumber(r:any,side:"t"|"b"){
 const first=r[side+"_cells"]?.[0];
 if(!first)return undefined;
 // 旧报告没有分侧行号，但保留了单元格原始坐标。
 return r[side+"_row"]??/^R(\d+)C/.exec(first.coord)?.[1]??r.row;
}
function sheetGridStyle(r:any){
 const weights:number[]=Array.isArray(r.col_weights)&&r.col_weights.length?r.col_weights:Array.from({length:Number(r.cols)||1},()=>1);
 return {gridTemplateColumns:weights.map((w:number)=>`${w}fr`).join(" ")};
}
function cellStyle(c:any){
 const span=Number(c.span)||1;
 if(c.col)return {gridColumn:`${c.col} / span ${span}`};
 return span>1?{gridColumn:`span ${span}`}:undefined;
}
function assetUrl(url:string){return url;}

</script>

<template>
<div v-if="authChecking" class="auth-page">
 <div class="auth-card auth-loading">正在验证登录状态…</div>
</div>
<div v-else-if="!authUser" class="auth-page">
 <form class="auth-card" @submit.prevent="submitAuth">
  <div class="auth-brand">
   <svg width="34" height="36" viewBox="0 0 32 34" fill="none" aria-hidden="true">
    <path d="M1 6 16 0l15 6v9c0 9-7 15-15 19C8 30 1 24 1 15Z" fill="#2056c7"/>
    <path d="M1 6 16 0l15 6-15 6Z" fill="#528cf4"/>
    <path d="m8 16 6 6 10-11" stroke="white" stroke-width="3.2"/>
   </svg>
   <div><b>投标文件完整性检测</b><small>登录后仅可查看当前账号的检测历史与任务文件</small></div>
  </div>
  <div class="auth-tabs" role="tablist">
   <button type="button" role="tab" :aria-selected="authMode==='login'" :class="{active:authMode==='login'}" :disabled="authBusy" @click="switchAuthMode('login')">登录</button>
   <button type="button" role="tab" :aria-selected="authMode==='register'" :class="{active:authMode==='register'}" :disabled="authBusy" @click="switchAuthMode('register')">注册新账号</button>
  </div>
  <label class="auth-field"><span>账号</span><input v-model.trim="authForm.username" name="username" autocomplete="username" maxlength="32" placeholder="2-32 位，支持中文、字母、数字、下划线、点或短横线" :disabled="authBusy" autofocus></label>
  <label class="auth-field"><span>密码</span><input v-model="authForm.password" type="password" name="password" :autocomplete="authMode==='register'?'new-password':'current-password'" maxlength="128" placeholder="6-128 位" :disabled="authBusy"></label>
  <label v-if="authMode==='register'" class="auth-field"><span>确认密码</span><input v-model="authForm.confirm" type="password" name="confirm" autocomplete="new-password" maxlength="128" placeholder="再次输入密码" :disabled="authBusy"></label>
  <p v-if="authError" class="auth-error" role="alert">{{authError}}</p>
  <button type="submit" class="auth-submit" :disabled="authBusy">{{authBusy?"请稍候…":(authMode==="register"?"注册并登录":"登录")}}</button>
  <p class="auth-note">账号用于区分各自的历史记录、上传文件和报告，请妥善保管密码。</p>
 </form>
</div>
<div v-else class="shell">
 <header class="topbar">
  <div class="topbar-inner">
   <div class="brand">
    <svg width="32" height="34" viewBox="0 0 32 34" fill="none" aria-hidden="true">
     <path d="M1 6 16 0l15 6v9c0 9-7 15-15 19C8 30 1 24 1 15Z" fill="#2056c7"/>
     <path d="M1 6 16 0l15 6-15 6Z" fill="#528cf4"/>
     <path d="m8 16 6 6 10-11" stroke="white" stroke-width="3.2"/>
    </svg>
    <b>投标文件完整性检测</b>
   </div>
   <nav class="main-nav">
    <button class="nav-item" :class="{active:activeView==='home'}" @click="goView('home')">智能检测</button>
    <button class="nav-item" :class="{active:activeView==='compare'}" :disabled="!smartResult" @click="goView('compare')">{{isExcel?"工作表对照":"章节对照"}}</button>
    <button class="nav-item" :class="{active:activeView==='risks'}" :disabled="!smartResult" @click="goView('risks')">风险清单</button>
    <button class="nav-item" :class="{active:activeView==='visual'}" :disabled="!trialResult" @click="goView('visual')">页面对照</button>
   </nav>
   <div class="topbar-actions">
    <button type="button" class="history-toggle" :class="{active:historyOpen}" :aria-expanded="historyOpen" aria-controls="history-sidebar" @click="historyOpen=!historyOpen">历史记录<span>{{recentJobs.length}}</span></button>
    <span class="user-chip" :title="'当前账号：'+(authUser?.username||'')"><span class="user-avatar">{{accountInitial}}</span><span class="user-name">{{authUser?.username}}</span></span>
    <button type="button" class="logout-toggle" @click="logout">退出</button>
    <el-popover placement="bottom-end" :width="360" trigger="click" popper-class="guide-popover">
     <template #reference>
      <button type="button" class="help-toggle" aria-label="操作指导" title="操作指导">?</button>
     </template>
     <div class="guide-panel">
      <h3>操作指导</h3>
      <div v-for="g in guides" :key="g.view" class="guide-item" :class="{current:g.view===activeView}">
       <b>{{g.title}}</b><p>{{g.text}}</p>
      </div>
     </div>
    </el-popover>
   </div>
  </div>
 </header>
 <div class="shell-body">
  <aside id="history-sidebar" class="history-side" :class="{collapsed:!historyOpen}" aria-label="检测历史">
   <div class="history-head">
    <div><h2>检测历史</h2><small>已完成 {{completedRecentCount-stoppedRecentCount}} / 10 条<template v-if="stoppedRecentCount">，已停止 {{stoppedRecentCount}} 条</template><template v-if="runningRecentCount">，检测中 {{runningRecentCount}} 条</template>。运行中暂不清理最早记录</small></div>
    <button type="button" class="history-refresh" :disabled="recentLoading" title="刷新历史记录" @click="loadRecentJobs()">刷新</button>
   </div>
   <div class="history-tools">
    <label class="history-check"><input type="checkbox" :checked="allRecentSelected" :disabled="!selectableRecentJobs.length||historyBusy" @change="toggleAllRecent"> 全选</label>
    <button type="button" class="history-delete-selected" :disabled="!selectedJobIds.length||smartBusy||historyBusy" @click="deleteSelectedJobs">删除所选{{selectedJobIds.length?`（${selectedJobIds.length}）`:""}}</button>
   </div>
   <div class="history-list">
    <p v-if="recentLoading&&!recentJobs.length" class="history-empty">正在加载…</p>
    <p v-else-if="!recentJobs.length" class="history-empty">暂无检测历史</p>
    <div v-for="job in recentJobs" :key="job.job_id" class="history-item" :class="{active:job.job_id===smartJobId}">
     <input type="checkbox" class="history-select" :aria-label="'选择'+job.job_id" :checked="selectedJobIds.includes(job.job_id)" :disabled="historyBusy||isRunningJob(job)" @change="toggleJobSelect(job.job_id,($event.target as HTMLInputElement).checked)">
     <button type="button" class="history-open" :disabled="reportBusy" @click="openRecent(job)">
      <b :title="job.name?`${job.name}（原文件：${job.tender_file}）`:job.tender_file">{{job.name||job.tender_file}}</b>
      <span :title="job.bid_file">↔ {{job.bid_file}}</span>
      <span class="history-meta">
       <el-tag size="small" :type="statusMeta[job.status]?.type">{{statusMeta[job.status]?.label||cnStatus(job.status)}}</el-tag>
       <em v-if="job.summary?.critical" class="crit">严重 {{job.summary.critical}}</em>
       <em v-if="job.summary?.manual_review" class="warn">复核 {{job.summary.manual_review}}</em>
       <small v-if="job.has_trial" class="trial">含页面对照</small>
       <small v-if="job.last_used_at" class="trial">最近复用</small>
       <time v-if="job.status==='running'" class="running" :title="`${job.message||'正在检测…'}${Number(job.progress)>0?' '+job.progress+'%':''}`">{{job.message||"正在检测…"}}<template v-if="Number(job.progress)>0"> {{job.progress}}%</template></time>
       <time v-else :title="job.last_used_at?`完成时间 ${formatTime(job.finished_at)}；最近复用 ${formatTime(job.last_used_at)}`:`完成时间 ${formatTime(job.finished_at)}`">{{formatTime(job.last_used_at||job.finished_at)}}</time>
      </span>
     </button>
     <div class="history-actions">
      <button type="button" class="history-rename" :disabled="historyBusy" title="重命名这条检测任务" @click="renameRecentJob(job)">重命名</button>
      <button type="button" class="history-redetect" :disabled="smartBusy||historyBusy||isRunningJob(job)" :title="job.status==='cancelled'?'沿用该任务已保存的原文件继续检测，不新增记录':'复用该任务的原文件重新检测'" @click="job.status==='cancelled'?continueStoppedJob(job):openRedetect(job)">{{job.status==='cancelled'?'继续':'重检'}}</button>
      <button type="button" class="history-del" :disabled="smartBusy||historyBusy||isRunningJob(job)" title="删除这条记录" @click="deleteRecentJob(job)">删除</button>
     </div>
    </div>
   </div>
   <div class="history-foot">任务文件与报告按账号隔离保存在服务器 temp/ 目录</div>
  </aside>
  <main>
  <el-alert v-if="smartResult?.trial?.error&&activeView!=='home'" type="warning" :closable="false" :title="'页面对照失败，已保留结构检测。'+smartResult.trial.error"/>
  <el-alert v-if="structureError&&activeView==='visual'" type="warning" :closable="false" :title="'结构检测未完成，仅显示渲染页。'+structureError"/>
  <div v-show="activeView==='visual'" class="view-fill visual-view">
   <WordPreview v-if="hasPreview" ref="wordPreview" :key="smartJobId" :report="trialResult" @back="returnFromPreview"/>
   <PageCompare v-else-if="trialResult" :key="smartJobId" :report="trialResult" :job="smartJobId"/>
  </div>
  <div v-show="activeView==='home'" class="view-scroll home-view">
  <section class="upload-home">
   <div class="upload-panel" :aria-busy="smartBusy">
    <div class="smart-uploads">
     <div v-for="(item,i) in uploads" :key="item.key" class="upload-field">
      <h2><span>{{i+1}}</span>{{item.title}}</h2>
      <label class="smart-drop" :class="[item.key,{active:smartDrag===item.key,filled:item.file}]"
       @dragover.prevent="smartDrag=item.key" @dragleave.prevent="smartDrag=''" @drop.prevent="dropFile(item.key,$event)">
       <input type="file" :multiple="item.key==='bid'" accept=".docx,.xlsx" :aria-label="'选择'+item.title" :disabled="smartBusy" @change="pickFile(item.key,$event)"/>
       <svg class="file-art" viewBox="0 0 88 76" aria-hidden="true" fill="none" stroke="currentColor" stroke-linejoin="round">
        <rect x="20" y="10" width="40" height="52" rx="3" transform="rotate(-12 40 36)" fill="currentColor" opacity=".14"/>
        <path d="M28 5h31l12 12v44H28z" fill="white" stroke-width="1.8"/>
        <path d="M59 5v12h12" fill="currentColor" fill-opacity=".18" stroke-width="1.8"/>
        <path d="M36 19h14M36 28h26M36 35h26M36 42h18" stroke-width="2.5" opacity=".6"/>
        <circle cx="64" cy="55" r="14" fill="currentColor" stroke="white" stroke-width="3"/>
        <path :d="item.file?'m58 55 4 4 8-9':i?'m59 59 1-4 8-8 3 3-8 8z':'M58 52h12M58 57h8'" stroke="white" stroke-width="2"/>
       </svg>
       <b :title="item.file?.name">{{i && smartBids.length>1 ? "已选 "+smartBids.length+" 份分册" : item.file?.name||item.hint}}</b>
       <small>{{item.file?fileKind(item.file).toUpperCase()+" "+fileSize(i?smartBids.reduce((n,f)=>n+f.size,0):item.file.size):"将文件拖到此处，或点击选择"}}</small>
       <span class="drop-action"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V3m-5 5 5-5 5 5M4 14v6h16v-6"/></svg>{{item.file?(i&&smartBids.length>1?"重新选择":"更换文件"):"选择文件"}}</span>
      </label>
     </div>
    </div>
    <section v-if="smartBid && fileKind(smartBid)==='docx'" class="volumes">
     <div><b>投标文件（{{smartBids.length}}）</b>
      <label class="append-volume">＋ 添加分册<input type="file" accept=".docx" multiple :disabled="smartBusy" @change="pickFile('bid',$event,true)"/></label>
     </div>
     <div v-for="(file,index) in smartBids" :key="file.name">
      <span>{{file.name}}</span><small>{{fileSize(file.size)}}</small>
      <button type="button" :disabled="smartBusy" :aria-label="'移除'+file.name" @click="removeVolume(index)">移除</button>
     </div>
    </section>
    <el-alert v-if="smartTender&&smartBid&&!smartReady" title="招标模板和投标文件格式不一致，请统一使用 DOCX 或 XLSX" type="warning" show-icon :closable="false"/>
    <el-alert v-if="smartError" :title="smartError" type="error" show-icon @close="smartError=''"/>
    <el-alert v-if="smartNotice" :title="smartNotice" type="info" show-icon @close="smartNotice=''"/>
    <div class="trial-option">
     <el-checkbox v-model="trialEnabled" :disabled="smartBusy||!officeStatus?.available">LibreOffice 页面对照（试运行）</el-checkbox>
     <span v-if="officeStatus?.available">额外渲染耗时较长。Word 可点击章节风险查看原页，Excel 可查看打印页差异。</span>
     <span v-else>{{officeStatus?.message||"正在检查后端环境…"}} <button type="button" @click="loadOfficeStatus">重新检测</button></span>
    </div>
    <div class="smart-actions">
     <div class="hint">支持 DOCX 分册或单份 XLSX，单个文件最大 300 MB</div>
     <div class="smart-buttons">
      <el-button v-if="smartTender||smartBid" :disabled="smartBusy" @click="resetSmart">清空</el-button>
      <el-button v-if="smartBusy" size="large" @click="stopSmartDetect">停止检测</el-button>
      <el-button type="primary" size="large" :loading="smartBusy" :disabled="!smartReady" @click="startSmartDetect">{{smartBusy?"正在比对…":"开始检测"}}<svg v-if="!smartBusy" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 12h17m-7-7 7 7-7 7"/></svg></el-button>
     </div>
    </div>
    <div v-if="smartBusy" class="smart-loading" role="status" aria-live="polite">
     <div class="smart-progress-info">
      <span>{{smartProgress.message||(trialEnabled?"正在检测原件、调用 LibreOffice 渲染页面，请稍候…":smartLoadingText)}}</span>
      <b v-if="smartProgress.percent>0">{{smartProgress.percent}}%</b>
      <small>已用 {{formatElapsed(smartProgress.elapsed)}}</small>
     </div>
     <div class="smart-progress-bar" :class="{indeterminate:smartProgress.indeterminate}" role="progressbar" aria-label="检测进度" aria-valuemin="0" aria-valuemax="100" :aria-valuenow="smartProgress.percent">
      <i :style="{width:(smartProgress.percent||0)+'%'}"></i>
     </div>
     <p v-if="trialEnabled" class="smart-progress-note">启用 LibreOffice 页面对照时，大文件或多分册可能需要十分钟以上，请保持页面和后端运行。</p>
    </div>
   </div>
   <section class="scope">
    <h2>检测范围</h2>
    <div class="formats">
     <div><span>W</span><div><b>Word 文档</b><p>定位投标或响应文件格式章节，逐段核对文字、表格和图片。</p></div></div>
     <div><span>X</span><div><b>Excel 工作簿</b><p>按工作表核对单元格内容、公式、格式和图片。</p></div></div>
    </div>
   </section>
   <footer>文件在后端处理并保存，原件保持只读。检测结果仅供人工复核。</footer>
  </section>
  </div>

  <div v-show="activeView==='compare'" class="view-fill">
  <section v-if="smartResult" id="smart-result" class="smart-result">
   <div class="compare-layout">
   <section class="preview-panel compare-frame">
    <div class="preview-head">
     <button v-if="isExcel" type="button" class="layout-toggle" :class="{active:stackSheets}" :aria-pressed="stackSheets" :title="stackSheets?'切换为左右对照':'切换为按行上下对照'" @click="stackSheets=!stackSheets">
      <span class="layout-toggle-icon" aria-hidden="true">{{stackSheets?"⇅":"⇄"}}</span>{{stackSheets?"上下对照":"左右对照"}}
     </button>
     <div class="preview-tools">
      <span class="seg-legend"><i class="seg-swatch fill"></i>{{isExcel?"填写/新增单元格":"模板空位与填写值"}}</span>
      <span v-if="!isExcel" class="seg-legend"><i class="seg-swatch extra"></i>待复核文字</span>
      <span class="seg-legend"><i class="seg-swatch bad"></i>{{isExcel?"固定内容或格式异常":"固定文字异常"}}</span>
     </div>
    </div>
    <div class="aligned-scroll" :class="{'stack-sheets':isExcel&&stackSheets}" @scroll.passive="onAlignedScroll">
     <div class="aligned-header"><span>{{isExcel?"招标模板工作表（原文）":"招标文件格式章节（原文）"}}</span><span>{{isExcel?"我方投标工作簿（对应内容）":"我方投标文件（对应内容）"}}</span></div>
     <div v-if="compareWin.top" class="v-spacer" :style="{height:compareWin.top+'px'}" aria-hidden="true"></div>
     <template v-for="item in compareWin.items" :key="item.key">
      <div v-if="item.kind==='sec'" class="v-item" :data-vkey="item.key">
       <div :id="'aligned-'+item.sec.id" class="aligned-sec-title" :class="item.sec.status">
        <span>{{String(item.sec.index).padStart(2,"0")}} {{item.sec.title}}<small v-if="multiResult&&item.sec.source_file" class="source-file">{{item.sec.source_file}}</small></span>
        <el-tag size="small" :type="secStatusType[item.sec.status]">{{item.sec.status_label}}</el-tag>
       </div>
       <FormatChanges v-if="formatGroups.has(item.sec.id)" :finding="formatGroups.get(item.sec.id)!.finding" :has-preview="hasPreview"
        @locate="focusFormatRow(item.sec.id,$event)" @preview="previewRisk(item.sec.id,formatGroups.get(item.sec.id)!.index)"/>
       <button v-for="entry in previewRows.get(item.sec.id+'/section')" :key="'section-'+entry.index" class="preview-risk" @click="previewRisk(item.sec.id,entry.index)">
        <b>{{sevLabel[entry.finding.severity]}}｜查看原页</b>{{entry.finding.message}}
       </button>
      </div>
      <div v-else class="v-item" :data-vkey="item.key">
       <div v-if="item.r.type==='pair'" :id="'aligned-'+item.sec.id+'-row-'+item.ri" class="aligned-row" :class="rowClass(item.r)">
        <div class="aligned-cell t">
         <template v-if="item.r.t_parts?.length"><span v-for="(part,pi) in item.r.t_parts" :key="pi" :class="'seg seg-'+part.kind">{{part.text}}</span></template><template v-else>{{item.r.t}}</template>
         <div v-if="item.r.t_images?.length" class="aligned-imgs"><img v-for="(u,ii) in item.r.t_images" :key="ii" :src="assetUrl(u)" loading="lazy" decoding="async" @load="onAlignedImgLoad"/></div>
         <small v-if="item.r.note">{{item.r.note}}</small>
        </div>
        <div class="aligned-cell b">
         <template v-if="item.r.b_parts?.length"><span v-for="(part,pi) in item.r.b_parts" :key="pi" :class="'seg seg-'+part.kind">{{part.text}}</span></template><template v-else>{{item.r.b}}</template>
         <div v-if="item.r.b_images?.length" class="aligned-imgs"><img v-for="(u,ii) in item.r.b_images" :key="ii" :src="assetUrl(u)" loading="lazy" decoding="async" @load="onAlignedImgLoad"/></div>
         <small v-if="item.r.note">{{item.r.note}}</small>
        </div>
       </div>
       <div v-else-if="item.r.type==='sheet_row'" class="aligned-row sheet-row" :class="rowClass(item.r)">
        <div class="aligned-cell t" :data-row="item.r.row">
         <div v-if="item.r.t_cells?.length" class="sheet-cells" :style="sheetGridStyle(item.r)">
          <div v-for="c in item.r.t_cells" :key="'t-'+c.coord" class="xcell" :class="'x-'+c.kind" :style="cellStyle(c)" :title="c.coord">{{c.value}}</div>
         </div>
         <span v-else class="empty">（模板无此行）</span>
         <small v-if="item.r.note">{{item.r.note}}</small>
        </div>
        <div class="aligned-cell b" :data-row="item.r.row">
         <div v-if="item.r.b_cells?.length" class="sheet-cells" :style="sheetGridStyle(item.r)">
          <div v-for="c in item.r.b_cells" :key="'b-'+c.coord" class="xcell" :class="'x-'+c.kind" :style="cellStyle(c)" :title="c.coord">{{c.value}}</div>
         </div>
         <span v-else class="empty">（我方无此行）</span>
        </div>
       </div>
       <div v-else-if="item.r.type==='added'" class="aligned-row row-added">
        <div class="aligned-cell t empty">（模板无）</div>
        <div class="aligned-cell b">{{item.r.b}}</div>
       </div>
       <div v-else-if="item.r.type==='missing'" class="aligned-row row-missing">
        <div class="aligned-cell t">{{item.r.t}}<small v-if="item.r.note">{{item.r.note}}</small></div>
        <div class="aligned-cell b empty">（我方无）</div>
       </div>
       <div v-else-if="item.r.type==='image_pair'||item.r.type==='image_added'||item.r.type==='image_missing'" class="aligned-row" :class="rowClass(item.r)">
        <div class="aligned-cell t">
         <div v-if="item.r.t_images?.length" class="aligned-imgs"><img v-for="(u,ii) in item.r.t_images" :key="ii" :src="assetUrl(u)" loading="lazy" decoding="async" @load="onAlignedImgLoad"/></div>
         <span v-else class="empty">（模板无）</span>
        </div>
        <div class="aligned-cell b">
         <div v-if="item.r.b_images?.length" class="aligned-imgs"><img v-for="(u,ii) in item.r.b_images" :key="ii" :src="assetUrl(u)" loading="lazy" decoding="async" @load="onAlignedImgLoad"/></div>
         <span v-else class="empty">（我方无）</span>
         <small v-if="item.r.note">{{item.r.note}}</small>
        </div>
       </div>
       <div v-else-if="item.r.type==='table_row'" class="aligned-row sheet-row" :class="rowClass(item.r)">
        <div class="aligned-cell t word-cell" :data-row="wordRowNumber(item.r,'t')">
         <div v-if="item.r.t_cells?.length" class="sheet-cells" :style="sheetGridStyle(item.r)">
          <div v-for="(c,ci) in item.r.t_cells" :key="'wt-'+ci" class="xcell" :class="['x-'+(c.kind||'fixed'),{'x-blank':!c.value}]" :style="cellStyle(c)" :title="c.coord">{{c.value}}</div>
         </div>
         <span v-else class="empty">（模板无此行）</span>
         <small v-if="item.r.note">{{item.r.note}}</small>
        </div>
        <div class="aligned-cell b word-cell" :data-row="wordRowNumber(item.r,'b')">
         <div v-if="item.r.b_cells?.length" class="sheet-cells" :style="sheetGridStyle(item.r)">
          <div v-for="(c,ci) in item.r.b_cells" :key="'wb-'+ci" class="xcell" :class="['x-'+(c.kind||'fixed'),{'x-blank':!c.value}]" :style="cellStyle(c)" :title="c.coord">{{c.value}}</div>
         </div>
         <span v-else class="empty">（我方无此行）</span>
        </div>
       </div>
       <div v-else-if="item.r.type.startsWith('table_')" class="aligned-row" :class="rowClass(item.r)">
        <div class="aligned-cell t">
         <table v-if="item.r.type!=='table_added'" class="mini-tbl"><tr v-for="(row,x) in item.r.t" :key="x"><td v-for="(c,y) in row" :key="y">{{c}}</td></tr></table>
         <span v-else class="empty">（模板无）</span>
        </div>
        <div class="aligned-cell b">
         <table v-if="item.r.type!=='table_missing'" class="mini-tbl"><tr v-for="(row,x) in item.r.b" :key="x"><td v-for="(c,y) in row" :key="y">{{c}}</td></tr></table>
         <span v-else class="empty">（我方无）</span>
        </div>
       </div>
       <button v-for="entry in previewRows.get(item.sec.id+'/'+item.ri)" :key="'risk-'+entry.index" class="preview-risk" @click="previewRisk(item.sec.id,entry.index)">
        <b>{{sevLabel[entry.finding.severity]}}｜查看原页</b>{{entry.finding.message}}
       </button>
      </div>
     </template>
     <div v-if="compareWin.bottom" class="v-spacer" :style="{height:compareWin.bottom+'px'}" aria-hidden="true"></div>
    </div>
   </section>
   <aside v-if="alignedSections.length" class="compare-nav">
    <div class="nav-head"><span>{{isExcel?"工作表导航":"章节导航"}}</span><small>{{activeAlignedIndex+1}} / {{alignedSections.length}}</small></div>
    <div class="nav-steps">
     <button type="button" :disabled="activeAlignedIndex<=0" @click="stepAligned(-1)">{{isExcel?"← 上一表":"← 上一节"}}</button>
     <button type="button" :disabled="activeAlignedIndex>=alignedSections.length-1" @click="stepAligned(1)">{{isExcel?"下一表 →":"下一节 →"}}</button>
    </div>
    <div v-if="alignedSections[activeAlignedIndex]" class="nav-current">
     <em>{{String(alignedSections[activeAlignedIndex].index).padStart(2,"0")}}</em><span>{{alignedSections[activeAlignedIndex].title}}</span>
    </div>
    <div class="outline-list">
     <button v-for="sec in alignedSections" :key="'outline-'+sec.id" type="button" class="outline-item" :class="[sec.status,{active:String(sec.id)===activeAlignedId}]" :data-outline="String(sec.id)" @click="jumpToAligned(sec.id)">
      <em>{{String(sec.index).padStart(2,"0")}}</em><span>{{sec.title}}</span><i></i>
     </button>
    </div>
   </aside>
  </div>
  </section>
  <div v-else class="empty-view"><p>还没有智能检测结果。</p><el-button type="primary" @click="goView('home')">去上传文件</el-button></div>
  </div>

  <div v-show="activeView==='risks'" class="view-fill risks-view">
  <template v-if="smartResult&&(risksVisited||activeView==='risks')">
   <section class="view-page">
   <div class="risk-actions">
    <el-button plain :disabled="smartBusy" @click="openRedetectCurrent">重新检测</el-button>
    <el-button plain @click="goView('compare')">返回{{isExcel?"工作表":"章节"}}对照</el-button>
    <el-button type="primary" plain @click="openSmartHtml">打开完整报告 ↗</el-button>
   </div>
   <div class="smart-cards risk-summary">
    <div><strong>{{smartSummary.template_sections}}</strong><small>{{isExcel?"工作表":"模板章节"}}</small></div>
    <div><strong>{{smartSummary.matched_sections}}</strong><small>{{isExcel?"已匹配工作表":"已匹配章节"}}</small></div>
    <div><strong>{{smartSummary.fill_count}}</strong><small>识别填写位置</small></div>
    <div class="crit"><strong>{{smartSummary.critical}}</strong><small>严重风险</small></div>
    <div class="warn"><strong>{{smartSummary.manual_review}}</strong><small>人工复核</small></div>
    <div><strong>{{smartSummary.extra_sections}}</strong><small>{{isExcel?"模板外工作表":"模板外章节"}}</small></div>
   </div>
   <div class="auto-info"><template v-if="isExcel">自动分析工作簿：<b>{{smartResult.format_chapter?.heading}}</b>（共 {{smartResult.format_chapter?.section_count}} 个工作表）</template><template v-else>自动定位格式章节：<b>{{smartResult.format_chapter?.heading}}</b>（从第 {{(smartResult.format_chapter?.paragraph_start??0)+1}} 段开始，共 {{smartResult.format_chapter?.section_count}} 个模板条目）</template></div>
   <div class="smart-grid">
    <aside class="risk-side">
     <h3>风险清单 <span>{{smartResult.findings.length}}</span></h3>
     <div v-if="!smartResult.findings.length" class="clean">未发现需要提示的差异。</div>
     <div role="button" tabindex="0" @keydown.enter="gotoSection(f.section_id,f.row_index)" @keydown.space.prevent="gotoSection(f.section_id,f.row_index)" v-for="(f,j) in smartResult.findings" :key="j" class="risk-item" :class="f.severity" @click="gotoSection(f.section_id,f.row_index)">
      <div class="risk-top"><el-tag size="small" :type="sevType[f.severity]">{{sevLabel[f.severity]||cnStatus(f.severity)}}</el-tag><b>{{f.section_title}}</b></div>
      <p>{{f.message}}</p>
     </div>
    </aside>
    <div class="diff-main">
     <div class="filter-bar">
      <button v-for="ft in filters" :key="ft.key" :class="{active:sectionFilter===ft.key}" @click="sectionFilter=ft.key">{{ft.key==="missing"&&isExcel?"工作表缺失":ft.key==="extra"&&isExcel?"模板外工作表":ft.label}} <em>{{filterCounts[ft.key]||0}}</em></button>
     </div>
     <div v-if="!filteredSections.length" class="empty-filter">该分类下没有{{isExcel?"工作表":"章节"}}</div>
     <div v-for="sec in filteredSections" :key="sec.id" :id="'smart-'+sec.id" class="sec-card" :class="[sec.status,{open:expanded[sec.id]}]">
      <div role="button" tabindex="0" :aria-expanded="!!expanded[sec.id]" @keydown.enter="toggleSection(sec.id)" @keydown.space.prevent="toggleSection(sec.id)" class="sec-head" @click="toggleSection(sec.id)">
       <div class="sec-title"><span class="sec-index">{{String(sec.index).padStart(2,"0")}}</span><div><b>{{sec.title}}</b><small v-if="multiResult&&sec.source_file">{{sec.source_file}}</small><small v-if="sec.bid_title&&sec.bid_title!==sec.template_title">我方标题：{{sec.bid_title}}</small></div></div>
       <div class="sec-meta">
        <span class="mini">模板 {{sec.template_blocks}} {{isExcel?"格":"段"}} / 我方 {{sec.bid_blocks}} {{isExcel?"格":"段"}}</span>
        <span class="mini">填写 {{sec.fill_count}} 处</span>
        <span class="mini" v-if="sec.images.bid!==sec.images.template">图片 {{sec.images.template}}→{{sec.images.bid}}</span>
        <el-tag :type="secStatusType[sec.status]" size="small">{{sec.status_label}}</el-tag>
        <span class="chev">{{expanded[sec.id]?"▾":"▸"}}</span>
       </div>
      </div>
      <div v-if="expanded[sec.id]" class="sec-body">
       <template v-for="(f,j) in sec.findings" :key="j">
       <FormatChanges v-if="isFormatFinding(f)" :finding="f" :has-preview="hasPreview"
        @locate="gotoSection(sec.id,$event)" @preview="previewRisk(sec.id,j)"/>
       <div v-else-if="!hasRowPosition(sec,f)" class="sec-finding" :class="f.severity" @click="hasPreview&&previewRisk(sec.id,j)">
        <button v-if="hasPreview" class="open-page">查看原页</button>
        <el-tag size="small" :type="sevType[f.severity]">{{sevLabel[f.severity]||cnStatus(f.severity)}}</el-tag>
        <span>{{f.message}}</span>
        <code>{{ruleText(f.rule_id)}}</code>
       </div>
       </template>
       <div v-if="sec.rows.length" class="diff-table">
        <div class="diff-head"><span>{{isExcel?"招标模板工作表（原文）":"招标模板原文 / 规定格式"}}</span><span>{{isExcel?"我方投标工作簿（对应内容）":"我方投标文件"}}</span></div>
        <div v-for="(r,ri) in sec.rows" :key="ri" :data-report-row="ri">
         <div v-if="r.type==='pair'" class="diff-row" :class="rowClass(r)">
          <div class="cell t"><template v-if="r.t_parts?.length"><span v-for="(part,pi) in r.t_parts" :key="pi" :class="'seg seg-'+part.kind">{{part.text}}</span></template><template v-else>{{r.t}}</template><div v-if="r.t_images?.length" class="aligned-imgs"><img v-for="(u,ii) in r.t_images" :key="ii" :src="assetUrl(u)" loading="lazy" decoding="async"/></div><small v-if="r.note">{{r.note}}</small></div>
          <div class="cell b"><template v-if="r.b_parts?.length"><span v-for="(part,pi) in r.b_parts" :key="pi" :class="'seg seg-'+part.kind">{{part.text}}</span></template><template v-else>{{r.b}}</template><div v-if="r.b_images?.length" class="aligned-imgs"><img v-for="(u,ii) in r.b_images" :key="ii" :src="assetUrl(u)" loading="lazy" decoding="async"/></div><small v-if="r.note">{{r.note}}</small></div>
         </div>
         <div v-else-if="r.type==='sheet_row'" class="diff-row sheet-row" :class="[rowClass(r),{'wide-sheet':r.cols>=8}]">
          <div class="cell t" :data-row="r.row">
           <div v-if="r.t_cells?.length" class="sheet-cells" :style="sheetGridStyle(r)">
            <div v-for="c in r.t_cells" :key="'rt-'+c.coord" class="xcell" :class="'x-'+c.kind" :style="cellStyle(c)" :title="c.coord">{{c.value}}</div>
           </div>
           <span v-else class="empty">（模板无此行）</span>
           <small v-if="r.note">{{r.note}}</small>
          </div>
          <div class="cell b" :data-row="r.row">
           <div v-if="r.b_cells?.length" class="sheet-cells" :style="sheetGridStyle(r)">
            <div v-for="c in r.b_cells" :key="'rb-'+c.coord" class="xcell" :class="'x-'+c.kind" :style="cellStyle(c)" :title="c.coord">{{c.value}}</div>
           </div>
           <span v-else class="empty">（我方无此行）</span>
          </div>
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
           <div v-if="r.t_images?.length" class="aligned-imgs"><img v-for="(u,ii) in r.t_images" :key="ii" :src="assetUrl(u)" loading="lazy" decoding="async"/></div>
           <span v-else class="empty">（模板无）</span>
          </div>
          <div class="cell b">
           <div v-if="r.b_images?.length" class="aligned-imgs"><img v-for="(u,ii) in r.b_images" :key="ii" :src="assetUrl(u)" loading="lazy" decoding="async"/></div>
           <span v-else class="empty">（我方无）</span>
          </div>
         </div>
         <div v-else-if="r.type==='table_row'" class="diff-row sheet-row" :class="[rowClass(r),{'wide-sheet':r.cols>=8}]">
          <div class="cell t word-cell" :data-row="wordRowNumber(r,'t')">
           <div v-if="r.t_cells?.length" class="sheet-cells" :style="sheetGridStyle(r)">
            <div v-for="(c,ci) in r.t_cells" :key="'rwt-'+ci" class="xcell" :class="['x-'+(c.kind||'fixed'),{'x-blank':!c.value}]" :style="cellStyle(c)" :title="c.coord">{{c.value}}</div>
           </div>
           <span v-else class="empty">（模板无此行）</span>
           <small v-if="r.note">{{r.note}}</small>
          </div>
          <div class="cell b word-cell" :data-row="wordRowNumber(r,'b')">
           <div v-if="r.b_cells?.length" class="sheet-cells" :style="sheetGridStyle(r)">
            <div v-for="(c,ci) in r.b_cells" :key="'rwb-'+ci" class="xcell" :class="['x-'+(c.kind||'fixed'),{'x-blank':!c.value}]" :style="cellStyle(c)" :title="c.coord">{{c.value}}</div>
           </div>
           <span v-else class="empty">（我方无此行）</span>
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
         <template v-for="item in findingsAtRow(sec,ri)" :key="'row-finding-'+item.index">
          <div class="sec-finding inline" :class="item.f.severity" @click="hasPreview&&previewRisk(sec.id,item.index)">
           <button v-if="hasPreview" class="open-page">查看原页</button>
           <el-tag size="small" :type="sevType[item.f.severity]">{{sevLabel[item.f.severity]||cnStatus(item.f.severity)}}</el-tag>
           <span>{{item.f.message}}</span>
           <code>{{ruleText(item.f.rule_id)}}</code>
          </div>
         </template>
        </div>
       </div>
       <div v-else class="clean">该{{isExcel?"工作表":"章节"}}未提取到可比对内容。</div>
      </div>
     </div>
    </div>
   </div>
   </section>
  </template>
  <div v-else class="empty-view"><p>还没有智能检测结果。</p><el-button type="primary" @click="goView('home')">去上传文件</el-button></div>
  </div>
  </main>
 </div>
</div>
<el-dialog v-model="redetectOpen" title="重新检测" width="min(520px, 92vw)" append-to-body>
 <div class="redetect-dialog">
  <p>将复用该次检测保存的原文件创建一条新的检测记录，不会覆盖原报告，原记录仍保留在检测历史中。</p>
  <div class="redetect-files">
   <div><span>招标模板</span><b :title="redetectJob?.tender_file">{{redetectJob?.tender_file||"—"}}</b></div>
   <div><span>投标文件</span><b :title="redetectJob?.bid_file">{{redetectJob?.bid_file||"—"}}</b></div>
  </div>
  <div class="redetect-option">
   <el-checkbox v-model="redetectTrial" :disabled="!officeStatus?.available">LibreOffice 页面对照（试运行）</el-checkbox>
   <small v-if="officeStatus?.available">勾选后额外渲染页面，大文件或多分册可能需要较长时间。</small>
   <small v-else>{{officeStatus?.message||"正在检查 LibreOffice 环境…"}}</small>
  </div>
 </div>
 <template #footer>
  <el-button @click="redetectOpen=false">取消</el-button>
  <el-button type="primary" :disabled="smartBusy" @click="startRedetect">开始重新检测</el-button>
 </template>
</el-dialog>
</template>
