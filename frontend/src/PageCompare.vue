<script setup lang="ts">
import {computed, nextTick, ref} from "vue"

type Page = {file:string; page:number; width:number; height:number; url:string}
type Pair = {id:number; left:Page|null; right:Page|null; score:number|null; count:number}
type Rect = [number,number,number,number]
type Finding = {
 id:number; section_id:number; severity:string; label:string; message:string;
 left:Rect[]; right:Rect[]
}
type Report = {
 summary:{template_pages:number;bid_pages:number;paired:number;manual_review:number;info:number}
 sections:Pair[]; findings:Finding[]
}
const props=defineProps<{report:Report;job:string}>()
const sides=["left","right"] as const
const summary=props.report.summary
const pairs=props.report.sections
const index=ref(Math.max(0,pairs.findIndex(p=>p.score!==null&&p.score>=40)))
const current=computed(()=>pairs[index.value])
const selected=ref(0),zoom=ref(100),show=ref(true),filter=ref("all")
const stage=ref<HTMLElement>(),list=ref<HTMLElement>()
const failed=ref(new Set<string>())
const filtered=computed(()=>filter.value==="all"?props.report.findings:props.report.findings.filter(f=>f.severity===filter.value))
const items=computed(()=>filtered.value.filter(f=>f.section_id===current.value.id))
const selectedIndex=computed(()=>filtered.value.findIndex(f=>f.id===selected.value))
function step(direction:number){
 const all=filtered.value
 if(!all.length)return
 let i=selectedIndex.value
 if(i<0){
  i=all.findIndex(f=>f.section_id>=current.value.id)
  if(i<0)i=all.length
  if(direction>0)i--
 }
 const target=all[(i+direction+all.length)%all.length]
 if(target.section_id!==current.value.id){
  index.value=target.section_id-1
  stage.value?.scrollTo(0,0)
 }
 locate(target)
}
function pageName(p:Page|null){return p?p.file+" · 第 "+p.page+" 页":"无配对页面"}
function position([x,y,w,h]:Rect){return {left:x+"%",top:y+"%",width:w+"%",height:h+"%"}}
function move(i:number){
 index.value=i
 selected.value=0
 filter.value="all"
 stage.value?.scrollTo(0,0)
 list.value?.scrollTo(0,0)
}
async function locate(f:Finding,fromPage=false){
 selected.value=f.id
 show.value=true
 if(fromPage)filter.value="all"
 await nextTick()
 const entry=list.value?.querySelector<HTMLElement>(".chosen")
 if(entry&&list.value)list.value.scrollTop=entry.offsetTop-list.value.clientHeight/2
 if(!fromPage)stage.value?.querySelector(".chosen")?.scrollIntoView({block:"center",inline:"center",behavior:"smooth"})
}
</script>

<template>
<section class="visual">
 <div class="heading">
  <h2>LibreOffice 页面对照</h2>
  <span>模板 {{summary.template_pages}} 页 · 投标 {{summary.bid_pages}} 页 · 已配对 {{summary.paired}} 组</span>
  <b>复核 {{summary.manual_review}} · 提示 {{summary.info}}</b>
  <a :href="'/api/smart/report/'+job+'/html?trial=true'" target="_blank" rel="noopener">完整页面报告 ↗</a>
 </div>
 <p>按可见内容匹配整份文件，包含封面、说明及正常填写。页面差异请人工复核，固定条款和公式请查看「风险清单」。</p>
 <div class="tools">
  <button :disabled="index===0" @click="move(index-1)">上一组</button>
  <select aria-label="选择对照页" :value="index" @change="move(Number(($event.target as HTMLSelectElement).value))">
   <option v-for="(p,i) in pairs" :key="p.id" :value="i">
    {{i+1}}. {{p.left?'模板 '+p.left.page+' 页':'—'}} ↔ {{pageName(p.right)}}（{{p.count}} 条）
   </option>
  </select>
  <button :disabled="index>=pairs.length-1" @click="move(index+1)">下一组</button>
  <span v-if="current.score!==null">匹配度 {{current.score}}%</span>
  <button :disabled="zoom<=75" aria-label="缩小" @click="zoom-=25">−</button>
  <button title="恢复适宽" @click="zoom=100">{{zoom}}%</button>
  <button :disabled="zoom>=250" aria-label="放大" @click="zoom+=25">＋</button>
  <label><input v-model="show" type="checkbox">显示标注</label>
 </div>
 <div class="workspace">
  <div ref="stage" class="stage">
   <div class="spread" :style="{width:zoom+'%'}">
    <div v-for="side in sides" :key="side" class="column">
     <div class="caption" :title="pageName(current[side])">{{side==='left'?'模板':'投标'}} · {{pageName(current[side])}}</div>
     <template v-if="current[side]">
      <div v-if="failed.has(current[side].url)" class="empty">页面加载失败，请检查后端及任务文件。</div>
      <div v-else class="paper" :style="{aspectRatio:current[side].width+'/'+current[side].height}">
       <img :key="current[side].url" :src="current[side].url" :alt="pageName(current[side])" @error="failed.add(current[side]!.url)">
       <template v-if="show">
        <template v-for="f in items" :key="f.id">
         <button v-for="(rect,n) in f[side]" :key="n" class="mark" :class="[f.severity,{chosen:selected===f.id}]"
          :title="f.label+' · '+f.message" :style="position(rect)" @click="locate(f,true)"></button>
        </template>
       </template>
      </div>
     </template>
     <div v-else class="empty">未找到对应页</div>
    </div>
   </div>
  </div>
  <aside>
   <div class="legend">
    <b>本组差异 · {{items.length}}</b>
    <select v-model="filter" aria-label="筛选页面差异" @change="selected=0">
     <option value="all">全部</option><option value="manual_review">仅复核</option><option value="info">仅提示</option>
    </select>
   </div>
   <div class="steps">
    <button :disabled="!filtered.length" @click="step(-1)">上一条</button>
    <span>{{selectedIndex>=0?selectedIndex+1+' / ':'共 '}}{{filtered.length}} 条</span>
    <button :disabled="!filtered.length" @click="step(1)">下一条</button>
   </div>
   <div ref="list" class="entries">
    <div v-if="!items.length" class="empty">当前范围未检出页面差异</div>
    <button v-for="f in items" :key="f.id" class="entry" :class="[f.severity,{chosen:selected===f.id}]" @click="locate(f)">
     <b>{{f.severity==='info'?'提示':'复核'}} · {{f.label}}</b>
     <span>{{f.message}}</span>
    </button>
   </div>
  </aside>
 </div>
</section>
</template>

<style scoped>
.visual{padding:16px;border:1px solid var(--border);border-radius:7px;background:white;color:#233957}
.heading,.tools,.legend{display:flex;align-items:center;flex-wrap:wrap;gap:10px;font-size:13px}
.heading h2{font-size:18px;margin:0 10px 0 0}
.heading b{color:#94500c}
.heading a{margin-left:auto;color:#2056c7}
p{margin:8px 0 14px;font-size:13px;color:#586b84;line-height:1.6}
.tools{gap:6px;margin-bottom:12px}
.tools span{margin:0 auto 0 4px}
button,select{font:inherit;cursor:pointer;color:inherit}
.tools button,select{min-height:31px;background:#fff;border:1px solid #cdd8e6;border-radius:4px;padding:3px 9px}
.tools select{width:min(31vw,440px);min-width:0}
.tools button:hover:enabled{color:#2056c7;border-color:#2056c7}
.tools button:disabled{cursor:default;opacity:.45}
.tools label{white-space:nowrap}
.workspace{display:grid;grid-template-columns:minmax(0,1fr) 268px;gap:12px;height:clamp(440px,calc(100vh - 245px),1200px)}
.stage{background:#e6ecf4;overflow:auto;border-radius:4px}
.spread{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;padding:0 14px 16px}
.caption{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:10px 0;font-size:13px;font-weight:600;position:sticky;top:0;z-index:3;background:#e6ecf4}
.paper{position:relative;box-shadow:0 2px 6px #23395728;background:white}
.paper img{display:block;width:100%;height:100%}
.mark{position:absolute;background:#f59b1833;outline:1px solid #d47508;border:0;padding:0;min-height:3px;min-width:3px}
.mark.info{background:#2385ea24;outline-color:#3186cd}
.mark.chosen,.mark:hover{z-index:2;background:#f249473d;outline:2px solid #d42b2b}
aside{display:flex;flex-direction:column;border:1px solid var(--border);border-radius:4px;min-height:0;overflow:hidden}
.legend{justify-content:space-between;padding:8px;background:#f2f6fb}
.steps{display:flex;align-items:center;justify-content:space-between;padding:6px 9px;font-size:12px}
.steps button{padding:4px;border:0;background:none;color:#2056c7}
.steps button:disabled{color:#718295;cursor:default}
.entries{overflow:auto;position:relative}
.entry{display:grid;gap:4px;text-align:left;width:100%;padding:11px;font-size:13px;line-height:1.5;border:0;border-top:1px solid var(--border);background:white;overflow-wrap:anywhere}
.entry:hover,.entry.chosen{background:#edf4ff;box-shadow:inset 3px 0 #2056c7}
.entry b{color:#a25600}
.entry.info b{color:#2267af}
.empty{padding:24px 10px;color:#647998;text-align:center}
@media(max-width:1000px){
 .workspace{grid-template-columns:minmax(0,1fr);height:auto}
 .stage{max-height:62vh}
 aside{max-height:36vh}
 .visual{padding:10px}
}
@media(max-width:700px){
 .spread{grid-template-columns:minmax(0,1fr);padding:0 8px 8px}
 .tools select{flex:1 1 40%}
 .tools span{width:100%}
 .heading a{margin-left:0}
}
</style>
