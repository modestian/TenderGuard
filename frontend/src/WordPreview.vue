<script setup lang="ts">
import {computed, ref, watch} from "vue"

type Target = {document:number; page:number|null; basis:string}
type Link = {section_id:string; finding_index:number|null; title:string; message:string;
 left:Target|null; right:Target|null}
const props=defineProps<{report:{documents:{file:string; pages:number; url:string}[]; sections:Link[]}}>()
defineEmits(["back"])
const docs=props.report.documents
const links=props.report.sections
const index=ref(Math.max(0,links.findIndex(l=>l.message)))
const current=computed(()=>links[index.value])
const sides=["left","right"] as const
const zoom=ref(100)
const panes=ref(sides.map(()=>({doc:0,page:0,hint:"",failed:false})))
function reset(){
 panes.value=sides.map((side,i)=>{
  const target=current.value?.[side]
  return {doc:target?.document??i,page:target?.page??(current.value?0:1),
   hint:target?.basis??(current.value?"无对应章节":"手动浏览"),failed:false}
 })
}
watch(index,reset,{immediate:true})
function open(id:string,j:number){
 const n=links.findIndex(l=>l.section_id===id&&l.finding_index===j)
 if(n>=0){index.value=n;reset()}
}
defineExpose({open})
function turn(i:number,n:number){
 const p=panes.value[i]
 p.page=Math.max(1,Math.min(docs[p.doc].pages,Math.floor(n)||1))
 p.hint="手动浏览"
 p.failed=false
}
</script>

<template>
 <section class="word-preview">
  <header>
   <button class="back" @click="$emit('back')">← 返回对照</button>
   <div v-if="current" class="pager">
    <button :disabled="index===0" @click="index--">上一项</button>
    <select v-model="index" aria-label="章节与风险">
     <option v-for="(l,n) in links" :key="n" :value="n">{{n+1}} · {{l.title}} {{l.message}}</option>
    </select>
    <button :disabled="index===links.length-1" @click="index++">下一项</button>
    <button @click="reset">重新定位</button>
   </div>
   <label>缩放 <input v-model.number="zoom" type="range" min="70" max="220" step="10"> {{zoom}}%</label>
  </header>
  <p v-if="current"><strong>{{current.title}}</strong> {{current.message}}</p>
  <div class="spread">
   <article v-for="(p,i) in panes" :key="i">
    <header>
     <b>{{i?'投标':'模板'}}</b>
     <select v-if="i&&docs.length>2" v-model="p.doc" aria-label="投标分册" @change="turn(i,1)">
      <option v-for="(d,n) in docs.slice(1)" :key="n" :value="n+1">{{d.file}}</option>
     </select>
     <span v-else>{{docs[p.doc].file}}</span>
     <small>{{p.hint}}</small>
    </header>
    <header v-if="p.page">
     <button :disabled="p.page<=1" @click="turn(i,p.page-1)">上一页</button>
     <input type="number" min="1" :max="docs[p.doc].pages" :value="p.page" :aria-label="i?'投标页码':'模板页码'"
      @change="turn(i,($event.target as HTMLInputElement).valueAsNumber); ($event.target as HTMLInputElement).value=String(p.page)">
     / {{docs[p.doc].pages}} 页
     <button :disabled="p.page>=docs[p.doc].pages" @click="turn(i,p.page+1)">下一页</button>
    </header>
    <div v-if="p.page&&!p.failed" :key="[index,p.doc,p.page].join('-')" class="paper">
     <img :src="docs[p.doc].url+'/'+p.page+'.png'" :style="{width:zoom+'%'}" :alt="docs[p.doc].file+' 第 '+p.page+' 页'" @error="p.failed=true">
    </div>
    <div v-else class="empty-page">
     {{p.failed?'页面加载失败':p.hint}}
     <button @click="turn(i,p.page||1)">{{p.failed?'重试':'从首页浏览'}}</button>
    </div>
   </article>
  </div>
 </section>
</template>

<style scoped>
.word-preview{height:100%;min-height:0;display:flex;flex-direction:column;overflow:hidden;padding:12px;font-size:13px;color:var(--text)}
header{position:relative;display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:6px}
button,select,input{font:inherit;color:inherit;background:white;border:1px solid var(--border);border-radius:5px;padding:5px;cursor:pointer}
button:disabled{opacity:.45;cursor:default}
button:hover:enabled{color:var(--blue);border-color:currentColor}
button.back{padding:7px 14px;font-weight:600;background:var(--blue);border-color:var(--blue);color:#fff;box-shadow:0 1px 3px rgba(32,86,199,.28)}
button.back:hover:enabled{background:#1847ad;border-color:#1847ad;color:#fff}
select,span{min-width:0;flex:1 1 140px;overflow-wrap:anywhere;max-width:100%}
small{color:var(--blue)}
input[type=number]{width:68px}
input[type=range]{vertical-align:middle}
.pager{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);display:flex;align-items:center;gap:8px}
.pager select{flex:0 1 300px;width:300px;max-width:38vw}
header>label{margin-left:auto}
p{margin:8px 6px 20px;overflow-wrap:anywhere;line-height:1.6}
@media(max-width:900px){
 .pager{position:static;transform:none}
 .pager select{width:auto;flex:1 1 140px}
}
.spread{flex:1;min-height:0;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
article{display:flex;flex-direction:column;min-height:0;background:white;border:1px solid var(--border);border-radius:8px;padding:4px;min-width:0}
.paper{flex:1;min-height:0;height:auto;overflow:auto;overscroll-behavior:contain;background:#e8ecf1}
img{display:block;max-width:none;margin:auto}
.empty-page{flex:1;min-height:0;padding:16vh 0;text-align:center;background:var(--bg)}
@media(max-width:760px){.word-preview{height:auto;overflow:visible}.spread{flex:none;grid-template-columns:minmax(0,1fr)}.paper{flex:none;height:55vh}}
</style>
