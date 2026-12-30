<script setup lang="ts">
defineProps<{
 finding:{message:string;detail:{changes:{row_index:number;labels:string[];text:string}[]}}
 hasPreview:boolean
}>()
defineEmits<{locate:[rowIndex:number];preview:[]}>()
</script>

<template>
 <details class="format-changes">
  <summary>排版复核 · {{finding.message}}</summary>
  <button v-if="hasPreview" type="button" @click="$emit('preview')">查看首处差异原页</button>
  <button v-for="change in finding.detail.changes" :key="change.row_index" type="button" @click="$emit('locate',change.row_index)">
   <b>{{change.labels.join('、')}}</b> · {{change.text}}
  </button>
 </details>
</template>
