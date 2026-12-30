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
const stacked=ref<boolean|null>(null)
const vertical=computed(()=>stacked.value??sides.some(side=>{
 const page=current.value[side]
 return page&&page.width>page.height
}))
const panes=()=>Array.from(stage.value?.querySelectorAll<HTMLElement>(".viewport")||[])
function resetPosition(){for(const pane of panes())pane.scrollTo(0,0)}
function sync(event:Event){
 const source=event.currentTarget as HTMLElement
 for(const pane of panes()){
  if(pane===source)continue
  const x=source.scrollLeft/Math.max(1,source.scrollWidth-source.clientWidth)*(pane.scrollWidth-pane.clientWidth)
  const y=source.scrollTop/Math.max(1,source.scrollHeight-source.clientHeight)*(pane.scrollHeight-pane.clientHeight)
  if(Math.abs(pane.scrollLeft-x)>1)pane.scrollLeft=x
  if(Math.abs(pane.scrollTop-y)>1)pane.scrollTop=y
 }
}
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
  resetPosition()
 }
 locate(target)
}
function pageName(p:Page|null){return p?p.file+" · 第 "+p.page+" 页":"无配对页面"}
function position([x,y,w,h]:Rect){return {left:x+"%",top:y+"%",width:w+"%",height:h+"%"}}
function move(i:number){
 index.value=i
 selected.value=0
 resetPosition()
 list.value?.scrollTo(0,0)
}
async function locate(f:Finding,fromPage=false){
 selected.value=f.id
 show.value=true
 await nextTick()
 const entry=list.value?.querySelector<HTMLElement>(".chosen")
 if(entry&&list.value)list.value.scrollTop=entry.offsetTop-list.value.clientHeight/2
 if(!fromPage){
  const mark=stage.value?.querySelector<HTMLElement>(".chosen")
  const pane=mark?.closest<HTMLElement>(".viewport")
  if(mark&&pane){
   pane.scrollTo({left:mark.offsetLeft+(mark.offsetWidth-pane.clientWidth)/2,
                  top:mark.offsetTop+(mark.offsetHeight-pane.clientHeight)/2})
  }
 }
}
</script>

<template>
<section class="visual">
 <div class="tools">
  <div v-if="pairs.length>1" class="group pager">
   <button :disabled="index===0" aria-label="上一组" @click="move(index-1)">‹</button>
   <select aria-label="选择对照页" :value="index" @change="move(Number(($event.target as HTMLSelectElement).value))">
    <option v-for="(p,i) in pairs" :key="p.id" :value="i">
     {{i+1}} / {{pairs.length}} 组 · {{p.left?.page??"—"}} ↔ {{p.right?.page??"—"}} 页 · {{p.count}} 条
    </option>
   </select>
   <button :disabled="index>=pairs.length-1" aria-label="下一组" @click="move(index+1)">›</button>
  </div>
  <span class="score" :class="{weak:(current.score??0)<40}" :title="'模板 '+summary.template_pages+' 页，投标 '+summary.bid_pages+' 页，配对 '+summary.paired+' 组'">
   {{current.score===null?'未配对':'匹配度 '+current.score+'%'}}
  </span>
  <div class="group layout">
   <button :aria-pressed="!vertical" @click="stacked=false">左右</button>
   <button :aria-pressed="vertical" @click="stacked=true">上下</button>
  </div>
  <div class="group">
   <button :disabled="zoom<=75" aria-label="缩小" @click="zoom-=25">−</button>
   <button title="恢复适宽" @click="zoom=100">{{zoom}}%</button>
   <button :disabled="zoom>=250" aria-label="放大" @click="zoom+=25">＋</button>
  </div>
  <label><input v-model="show" type="checkbox"> 标注</label>
  <a :href="'/api/smart/report/'+job+'/html?trial=true'" target="_blank" rel="noopener">页面报告 ↗</a>
 </div>
 <div class="workspace">
  <div ref="stage" class="stage" :class="{stacked:vertical}">
    <div v-for="side in sides" :key="side" class="column">
     <div class="caption">
      <b>{{side==='left'?'模板':'投标'}}</b>
      <span :title="pageName(current[side])">{{current[side]?.file||'未配对'}}</span>
      <small v-if="current[side]">第 {{current[side].page}} 页</small>
     </div>
     <div class="viewport" @scroll="sync">
     <template v-if="current[side]">
      <div v-if="failed.has(current[side].url)" class="empty">页面加载失败，请检查后端及任务文件。</div>
      <div v-else class="paper" :style="{width:zoom+'%',aspectRatio:current[side].width+'/'+current[side].height}">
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
    <b>页面差异</b>
    <select v-model="filter" aria-label="筛选页面差异" @change="selected=0">
     <option value="all">全部 {{report.findings.length}}</option><option value="manual_review">复核 {{summary.manual_review}}</option><option value="info">提示 {{summary.info}}</option>
    </select>
   </div>
   <div class="steps">
    <span>本组 {{items.length}} 条</span>
    <button :disabled="!filtered.length" aria-label="上一条差异" title="上一条差异" @click="step(-1)">↑</button>
    <span>{{selectedIndex>=0?selectedIndex+1:'–'}} / {{filtered.length}}</span>
    <button :disabled="!filtered.length" aria-label="下一条差异" title="下一条差异" @click="step(1)">↓</button>
   </div>
   <div ref="list" class="entries">
    <div v-if="!items.length" class="empty">当前范围未检出页面差异</div>
    <button v-for="f in items" :key="f.id" class="entry" :class="[f.severity,{chosen:selected===f.id}]" @click="locate(f)">
     <b><small>{{f.severity==='info'?'提示':'复核'}}</small>{{f.label}}</b>
     <span>{{f.message}}</span>
    </button>
   </div>
   <div class="note">含正常填写和分页变化。固定内容与公式请查「风险清单」。</div>
  </aside>
 </div>
</section>
</template>

<style scoped>
.visual{height:100%;min-height:0;display:flex;flex-direction:column;border:1px solid var(--border);border-radius:8px;background:#fff;color:#243954;overflow:hidden}
.tools,.group,.caption,.legend,.steps,.entry b{display:flex;align-items:center}
.tools{position:relative;flex:0 0 auto;gap:12px;flex-wrap:wrap;padding:12px 16px;border-bottom:1px solid var(--border);font-size:13px}
.tools>.pager{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%)}
.legend b{font-size:15px}
.score{margin-right:auto;color:#64758c}
.score.weak{color:#a45310}
.group{border:1px solid #d9e1ec;border-radius:5px;overflow:hidden}
button,select{font:inherit;color:inherit;cursor:pointer;background:white;border:0}
.group button,.group select{min-height:30px;min-width:31px;padding:0 10px}
.group button+button{border-left:1px solid #e2e8f1}
button:disabled{color:#adb8c9;cursor:default}
.group button:enabled:hover,.group button[aria-pressed=true],.steps button:enabled:hover{background:#ebf2ff;color:#2056c7}
.tools input{vertical-align:middle;accent-color:#2056c7}
.tools a{color:#2056c7;text-decoration:none}
.workspace{flex:1;min-height:0;display:grid;grid-template-columns:minmax(0,1fr) 282px;margin-top:10px}
.stage{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));grid-template-rows:minmax(0,1fr);gap:1px;background:#d6dfeb;min-height:0}
.stage.stacked{grid-template-columns:minmax(0,1fr);grid-template-rows:repeat(2,minmax(0,1fr))}
.column{display:flex;flex-direction:column;min-height:0;background:#e8edf4}
.caption{background:#f6f8fb;gap:10px;font-size:13px;padding:8px 14px;color:#586b84}
.caption b,.caption small{white-space:nowrap;font-size:12px}
.caption b{color:#23456f}
.caption span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.caption small{margin-left:auto}
.viewport{overflow:auto;flex:1;min-height:0;scrollbar-width:thin;overscroll-behavior:contain;padding:10px;scrollbar-gutter:stable}
.paper{position:relative;box-shadow:0 1px 5px #20375b22;background:white;margin:auto}
.paper img{display:block;width:100%;height:100%}
.mark{position:absolute;background:#f59b1824;outline:1px solid #ce7508;padding:0;min-height:4px;min-width:4px}
.mark.info{background:#2385ea18;outline-color:#3186cd}
.mark.chosen,.mark:hover{z-index:2;background:#f2494726;outline:2px solid #cc3030}
aside{display:flex;flex-direction:column;border-left:1px solid var(--border);min-height:0;overflow:hidden}
.legend,.steps{padding:10px 14px;gap:10px;justify-content:space-between}
.legend select{font-size:13px;border:1px solid var(--border);padding:4px 6px;border-radius:5px}
.steps{padding-block:5px;font-size:12px;background:#f5f8fc;color:#536583;border-block:1px solid var(--border)}
.steps span:first-child{margin-right:auto}
.steps button{border-radius:4px;font-size:16px;background:transparent}
.entries{overflow:auto;overscroll-behavior:contain;position:relative;flex:1;scrollbar-width:thin}
.entry{display:grid;gap:6px;text-align:left;width:100%;padding:12px 14px;font-size:13px;line-height:1.55;border-bottom:1px solid #edf1f6;overflow-wrap:anywhere}
.entry span{color:#526680}
.entry:hover,.entry.chosen{background:#f0f5ff}
.entry.chosen{box-shadow:inset 3px 0 #2056c7}
.entry small{background:#fff3dc;color:#96510a;padding:1px 5px;border-radius:3px;margin-right:8px;font-weight:500;font-size:11px}
.entry.info small{background:#e7f2ff;color:#225dae}
.empty,.note{padding:14px;color:#60748c;font-size:12px;line-height:1.6}
.note{border-top:1px solid var(--border)}
@media(max-width:1000px){
 .visual{height:auto;overflow:visible}
 .workspace{flex:none;grid-template-columns:minmax(0,1fr)}
 .stage{height:62dvh}
 aside{height:38dvh;border-left:0}
 .note{display:none}
 .tools{gap:6px;padding:8px}
 .tools>.pager{position:static;transform:none}
}
@media(max-width:680px){
 .stage{grid-template-columns:minmax(0,1fr);grid-template-rows:repeat(2,minmax(0,1fr))}
 .layout{display:none}
 .tools{font-size:12px}
 .group button,.group select{padding:0 6px}
 .viewport{padding:4px}
 .caption{padding:5px 8px}
}
</style>
