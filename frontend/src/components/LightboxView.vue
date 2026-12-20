<script setup lang="ts">
import { useUiStore } from '../stores/ui'

const ui = useUiStore()
</script>

<template>
  <div v-if="ui.lightboxSrc" class="lightbox" data-testid="lightbox" @click="ui.closeLightbox()">
    <img :src="ui.lightboxSrc" alt="" />
  </div>
</template>
