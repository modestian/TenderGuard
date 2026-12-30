<script setup lang="ts">
defineProps<{text?:string;parts?:{kind:string;text:string}[]}>()
</script>

<template>
 <template v-if="parts?.length"><span v-for="(part,index) in parts" :key="index" :class="'seg seg-'+part.kind">{{part.text}}</span></template>
 <template v-else>{{text}}</template>
</template>
