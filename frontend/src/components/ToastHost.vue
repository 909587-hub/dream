<script setup lang="ts">
import { useUiStore } from '../stores/ui'

const ui = useUiStore()
</script>

<template>
  <div v-if="ui.toast" :class="['toast', { err: ui.toast.isErr }]" data-testid="toast" role="status">
    {{ ui.toast.message }}
  </div>
</template>
