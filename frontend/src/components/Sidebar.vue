<script setup>
// 52px icon rail — geometry measured from qa/live-loggedin/last.png (1920x1440): rail 52px wide,
// bg #f0f0f0, 1px right border rgba(0,0,0,.05); logo 32px at top (center y=24); 8 icon buttons of
// 32px with 5px gap (first center y=73.5, pitch 37); 28px divider (y=361.5); Projects/Tasks; bottom
// cast + bell (red dot) + 28px green avatar (bottom 10px). Neutral icons; Manus's marks are not copied.
import { ref, watch, onMounted, onBeforeUnmount } from 'vue'
import { route, go } from '../router.js'
import { showSearch } from '../stores/workspace.js'
import { openSettings } from '../lib/settings.js'
import { t } from '../lib/i18n.js'
import { soon } from '../lib/soon.js'
import WorkspaceLists from './WorkspaceLists.vue'
import NotificationsMenu from './composer/NotificationsMenu.vue'
import UseAnywhereMenu from './composer/UseAnywhereMenu.vue'
import { unread } from '../stores/notify.js'
const RAIL_KIND = { library: '', web: 'websites', slides: 'slides', video: 'videos' }
const railOn = k => k in RAIL_KIND ? route.value.name === 'library' && (route.value.kind || '') === RAIL_KIND[k] : k === route.value.name
const pop = ref(''), bellEl = ref(null), castEl = ref(null)
const flyout = ref('')
watch(route, () => { flyout.value = '' })
const P = {
  new: 'M11.5 3.5l2 2-6.5 6.5H5v-2z M9.5 5.5l2 2 M4 3.5h4 M3.5 4v9.5h9.5V9',
  library: 'M3.5 3h2v10.5h-2z M6.5 3h2v10.5h-2z M9.6 3.6l1.9-.6 2.9 10-1.9.6z',
  search: 'M7 2.5a4.5 4.5 0 1 0 0 9 4.5 4.5 0 0 0 0-9z M10.4 10.4l3 3',
  plugins: 'M3 3h4v4H3z M9 3h4v4H9z M3 9h4v4H3z M9.5 9.5h4v4h-4z',
  auto: 'M3 4.5a1.5 1.5 0 1 0 3 0a1.5 1.5 0 1 0-3 0 M10 11.5a2 2 0 1 0 4 0a2 2 0 1 0-4 0 M6 4.5h2.5a1.5 1.5 0 0 1 1.5 1.5v3.5',
  browser: 'M2.5 3.5h11v7.5h-11z M6 13.5h4 M8 11v2.5',
  web: 'M2.5 3h11v10h-11z M2.5 5.5h11 M7 8.5L5.8 10l1.2 1.5 M9.5 8.5l1.2 1.5-1.2 1.5',
  slides: 'M3 6.5h10v6.5H3z M4.5 4.5h7 M6 2.5h4',
  video: 'M2.5 2.5h11v11h-11z M6.5 5.5v5l4-2.5z',
  projects: 'M2.5 4.5v8h11v-6.5H8L6.5 4.5z',
  tasks: 'M2.5 4l1 1 2-2 M2.5 9l1 1 2-2 M7.5 4.5h6 M7.5 9.5h6 M7.5 13h6',
  cast: 'M2.5 11.5v-7.5h11v4 M9 9.5h4.5v4H9z M4.5 13.5h2',
  bell: 'M4 11V7.5a4 4 0 0 1 8 0V11l1 1.5H3z M6.5 13.5a1.5 1.5 0 0 0 3 0',
}
const top = [
  { k: 'new', label: 'New task', act: () => go('/') },
  { k: 'library', label: 'Library', act: () => { flyout.value = ''; go('/library') } }, { k: 'plugins', label: 'Plugins & skills', act: () => openSettings('skills') },
  { k: 'auto', label: 'Automations', act: () => openSettings('automations') },
  { k: 'browser', label: 'My Browser', act: () => openSettings('computer') }, { k: 'web', label: 'Websites', act: () => go('/library/websites') },
  { k: 'slides', label: 'Slides', act: () => go('/library/slides') }, { k: 'video', label: 'Video', act: () => go('/library/videos') },
]
const mid = [{ k: 'projects', label: 'Projects' }, { k: 'tasks', label: 'Tasks' }]
const toggle = k => { flyout.value = flyout.value === k ? '' : k }
const close = e => { if (flyout.value && !e.target.closest('.flyout,[data-k=tasks],[data-k=projects],.workspace-dialog')) flyout.value = '' }
onMounted(() => document.addEventListener('mousedown', close))
onBeforeUnmount(() => document.removeEventListener('mousedown', close))
</script>
<template>
  <aside class="rail" data-test="rail">
    <a class="logo" href="#/" :aria-label="t('Home')" :data-tip="t('Home')">
      <svg width="22" height="22" viewBox="0 0 22 22" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"><path d="M11 2.6l8.4 8.4-8.4 8.4L2.6 11z M11 7.1l3.9 3.9-3.9 3.9-3.9-3.9z"/></svg></a>
    <nav class="stack first">
      <button v-for="it in top" :key="it.k" class="ri" :data-k="it.k" :data-tip="t(it.label)" :aria-label="t(it.label)" :class="{ on: railOn(it.k) }" @click="it.act?.()">
        <svg width="20" height="20" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.15" stroke-linecap="round" stroke-linejoin="round"><path :d="P[it.k]"/></svg></button>
    </nav>
    <hr/>
    <nav class="stack">
      <button v-for="it in mid" :key="it.k" class="ri" :data-k="it.k" :data-tip="t(it.label)" :aria-label="t(it.label)" :class="{ on: it.k === flyout }" @click="toggle(it.k)">
        <svg width="20" height="20" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.15" stroke-linecap="round" stroke-linejoin="round"><path :d="P[it.k]"/></svg></button>
    </nav>
    <div class="bot">
      <button ref="castEl" class="ri sm" :data-tip="t('Use anywhere')" :aria-label="t('Use anywhere')" :aria-expanded="pop === 'anywhere'" @click="pop = pop === 'anywhere' ? '' : 'anywhere'">
        <svg width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.15" stroke-linecap="round" stroke-linejoin="round"><path :d="P.cast"/></svg></button>
      <button ref="bellEl" class="ri sm bell" :data-tip="t('Notifications')" :aria-label="t('Notifications')" :aria-expanded="pop === 'bell'" @click="pop = pop === 'bell' ? '' : 'bell'">
        <svg width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.15" stroke-linecap="round" stroke-linejoin="round"><path :d="P.bell"/></svg><i v-if="unread" class="reddot" data-test="unread-dot"></i></button>
      <a class="avatar" href="#/settings/models" :data-tip="t('Settings')" :aria-label="t('Settings')" @click.prevent="openSettings()">Me</a>
    </div>
    <NotificationsMenu :anchor="bellEl" :open="pop === 'bell'" @close="pop = ''" />
    <UseAnywhereMenu :anchor="castEl" :open="pop === 'anywhere'" @close="pop = ''" />
    <Transition name="fly">
      <div v-if="flyout" class="flyout" :data-test="flyout + '-flyout'">
        <WorkspaceLists :section="flyout" @navigate="flyout = ''"/>
      </div>
    </Transition>
  </aside>
</template>
<style scoped>
.rail{position:relative;width:52px;flex:none;display:flex;flex-direction:column;align-items:center;background:var(--nav);border-right:1px solid var(--a05);padding:8px 0 10px;z-index:20}
.logo{width:32px;height:32px;display:flex;align-items:center;justify-content:center;color:var(--text);border-radius:8px}
.stack{display:flex;flex-direction:column;align-items:center;gap:5px}
.first{margin-top:17.5px}
.bot{margin-top:auto;display:flex;flex-direction:column;align-items:center}
.bot .ri:first-child{transform:translateY(2px)}
.ri{position:relative;width:32px;height:32px;border:0;background:none;border-radius:8px;color:var(--text-2);display:flex;align-items:center;justify-content:center;padding:0}
.ri.sm{width:32px;height:32px}
.ri:hover,.ri.on{background:var(--a05);color:var(--text)}
hr{width:28px;border:0;border-top:1px solid var(--a08);margin:12.5px 0}
.reddot{position:absolute;top:6px;right:7px;width:6px;height:6px;border-radius:50%;background:var(--err);box-shadow:0 0 0 1.5px var(--nav)}
.avatar{margin-top:12px;width:28px;height:28px;border-radius:50%;background:var(--ok);color:#fff;font-size:11px;line-height:28px;text-align:center;text-decoration:none;font-weight:500}
[data-tip]:hover::after{content:attr(data-tip);position:absolute;left:calc(100% + 8px);top:50%;transform:translateY(-50%);white-space:nowrap;background:#1a1a1a;color:#fff;font-size:12px;line-height:16px;padding:6px 8px;border-radius:6px;pointer-events:none;z-index:50;box-shadow:0 4px 12px rgba(0,0,0,.12)}
.logo,.avatar{position:relative}
.flyout{position:fixed;left:58px;top:8px;bottom:8px;width:300px;max-width:calc(100vw - 66px);background:var(--surface);border:1px solid var(--a06);border-radius:12px;box-shadow:0 8px 32px rgba(0,0,0,.12);overflow:auto;z-index:40}
.fly-enter-active,.fly-leave-active{transition:opacity 150ms cubic-bezier(.4,0,.2,1),transform 150ms cubic-bezier(.4,0,.2,1)}
.fly-enter-from,.fly-leave-to{opacity:0;transform:translateX(-6px)}
@media (max-width:720px){.rail{width:48px}}
</style>
