<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { replaceRoute, route } from './router.js'
import { store, openTask } from './stores/session.js'
import Sidebar from './components/Sidebar.vue'
import HomeView from './views/HomeView.vue'
import MobileHome from './views/MobileHome.vue'
import { isPhone } from './lib/viewport.js'
import TaskView from './views/TaskView.vue'
import ShareView from './views/ShareView.vue'
import ModelSettings from './views/ModelSettings.vue'
import ModelTierDialog from './components/models/ModelTierDialog.vue'
import KeyEntryDialog from './components/models/KeyEntryDialog.vue'
import { syncActive } from './stores/tiers.js'
syncActive()
import LibraryView from './views/LibraryView.vue'
import ProjectView from './views/ProjectView.vue'
import WorkspaceDialog from './components/WorkspaceDialog.vue'
import { modal, showSearch } from './stores/workspace.js'
import SettingsDialog from './components/settings/SettingsDialog.vue'
import { loadPreferences, settingsView } from './lib/settings.js'
watch(route, () => { modal.value = null })
function shortcuts(event) {
  if (route.value.name === 'share' || event.isComposing || event.altKey) return
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
    if (modal.value || document.querySelector('dialog[open]')) return
    event.preventDefault(); showSearch()
  }
}
onMounted(() => window.addEventListener('keydown', shortcuts))
onUnmounted(() => window.removeEventListener('keydown', shortcuts))
const activeSettings = computed(() => route.value.invite ? 'redeem' : settingsView.value)
loadPreferences().catch(() => {})
function closeSettings() {
  settingsView.value = ''
  if (route.value.invite) replaceRoute('/')
}
import PublicView from './views/PublicView.vue'
const demo = new URLSearchParams(location.search).get('demo') === '1'
const account = ref({ configured: false, requires_token: false })
const ready = ref(demo)
const publicPage = computed(() =>
  (!demo && !account.value.configured && route.value.name !== 'share'))

if (!demo) fetch('/api/session').then(r => r.ok ? r.json() : null)
  .then(data => { if (data) account.value = data }).catch(() => {}).finally(() => { ready.value = true })

watch(publicPage, (isPublic, was) => { if (was && !isPublic) syncActive() })  // signed in: the model list is readable now
watch([route, publicPage], ([r, isPublic]) => {
  if (!isPublic && r.name === 'task' && store.current?.id !== r.id) openTask(r.id)
}, { immediate: true })
</script>
<template>
  <PublicView v-if="publicPage && ready" :account="account"
    @enter="account = { ...account, configured: true }"/>
  <div v-else-if="!publicPage" class="shell">
    <!-- The task screen is full-bleed: the live reference for it (the public share page) has no rail,
         and its chat/computer split is measured at 0–720 / 720–1440 of the whole viewport.
         A share link (?/#/share/<token>) is the same read-only screen with no account rail either. -->
    <Sidebar v-if="route.name !== 'task' && route.name !== 'share' && (!isPhone || route.name === 'home')"/>
    <main class="main">
      <MobileHome v-if="isPhone && ['project', 'library', 'settings'].includes(route.name)" compact/>
      <HomeView v-if="route.name==='home'"/>
      <TaskView v-else-if="route.name==='task'"/>
      <ShareView v-else-if="route.name==='share'" :token="route.token" :key="route.token"/>
      <ProjectView v-else-if="route.name==='project'" :id="route.id"/>
      <LibraryView v-else-if="route.name==='library'"/>
      <ModelSettings v-else/>
    </main>
    <ModelTierDialog/>
    <KeyEntryDialog/>
    <WorkspaceDialog/>
    <SettingsDialog v-if="activeSettings" :view="activeSettings" :invite="route.invite" @close="closeSettings"/>
  </div>
</template>
<style>
.shell{display:flex;height:100vh;height:100dvh;overflow:hidden}.main{position:relative;flex:1;min-width:0;overflow:hidden}
</style>
