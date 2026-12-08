<script setup>
// Logged-in home, matched to qa/live-loggedin/last.png (1920x1440, CSS px 1:1):
// rail 52px; model pill text at x=77 y=17 (14px/500); 3 right pills replaced by one neutral status pill;
// h1 Libre Baskerville 36/54 with its line box centred at 38% of the viewport height (glyph top 531 at 1440);
// 5 cards 144x112, 12px gap, radius 12, 1px border, 14px padding, 20px icon, 14/20 label at the bottom;
// composer 768 wide at bottom 32: head strip #fafafa 44px + white card 119px radius 22, 1px border,
// placeholder 15/22 inset 16px, + and connector chip 32px left, voice/mic/send 32px right.
import { ref } from 'vue'
import { startTask, startProjectTask } from '../stores/session.js'
import { homeComposer as hc, pickFiles, takeFiles, uploading, dropHandlers } from '../stores/composer.js'
import { speech, listen, toggleVoice } from '../lib/speech.js'
import AttachTray from '../components/composer/AttachTray.vue'
import ProjectMenu from '../components/composer/ProjectMenu.vue'
import ConnectorsMenu from '../components/composer/ConnectorsMenu.vue'
import CloudMenu from '../components/composer/CloudMenu.vue'
import { t as tr } from '../lib/i18n.js'
import { go } from '../router.js'
import { homeDraft } from '../lib/draft.js'
import ThinkingPicker from '../components/thinking/ThinkingPicker.vue'
import { computed } from 'vue'
import { prefs } from '../stores/prefs.js'
import { tierState, runModel, openPickerFor, askForKey } from '../stores/tiers.js'
import ProviderIcon from '../components/models/ProviderIcon.vue'
import { t } from '../lib/i18n.js'
import { soon } from '../lib/soon.js'
// the model that answers at the chosen depth: the one placed for the user's key, else the built-in model
const model = computed(() => runModel(prefs.thinking))
const modelText = computed(() => model.value.own ? `${tierState.provider} · ${model.value.id}` : (model.value.label || t('Local model')))
const pickModels = () => { if (tierState.modelId) openPickerFor(tierState.modelId); else askForKey() }
const text = homeDraft
const box = ref(null)
const busy = computed(() => uploading(hc))
const canSend = computed(() => !!text.value.trim() && !busy.value)
// a task with a project starts inside it; picked files travel with the first message
function send(t) {
  if (!t || busy.value) return
  const files = takeFiles(hc), project = hc.project
  text.value = ''
  if (project) startProjectTask(t, project, files); else go('/task/' + startTask(t, undefined, files))
}
const submit = () => send(text.value.trim())
const menu = ref(''), anchors = {}
const toggleMenu = (k, e) => { anchors[k] = e.currentTarget; menu.value = menu.value === k ? '' : k }
const drop = dropHandlers(hc)
const dictate = () => listen(text, { mode: 'dictate' })
const voice = () => toggleVoice(text, send)
const onKey = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit() } }
const useCard = p => { text.value = t(p); box.value?.focus() }
const cards = [
  { label: 'Build a website', tone: 'blue', prompt: 'Build a website for ',
    p: 'M2 3.5h20v17H2z M2 7.5h20', p2: 'M8.5 11.2l-2.4 2.6 2.4 2.6 M15.5 11.2l2.4 2.6-2.4 2.6 M13.2 10.2l-2.4 7.2' },
  { label: 'Create slides', tone: 'red', prompt: 'Create a slide deck about ',
    p: 'M2.5 8.5h19v12h-19z M4.5 5.5h15 M7 2.5h10' },
  { label: 'Research a topic', tone: 'green', prompt: 'Research and summarise ',
    p: 'M2 22l9.2-9.2 M21.6 2.4l-9.2 9.2 M7.6 14.4l2.6 2.6 M11.8 10.2l2.6 2.6 M14.6 5.2l4.2 4.2 M19 2.8l2.6-1 1 2.6-1 2.6' },
  { label: 'Make a video', tone: 'amber', prompt: 'Make a short video about ',
    p: 'M2.5 2.5h19v19h-19z M9 7.2l6.6 4.8-6.6 4.8z' },
  { label: 'Explore more', tone: 'grey', prompt: 'Show me what you can do with ',
    p: 'M4.2 12h.01 M12 12h.01 M19.8 12h.01', sw: 3.6 },
]
</script>
<template>
  <section class="home">
    <header class="topbar">
      <button class="model" data-test="model-pill" @click="pickModels">
        <ProviderIcon v-if="model.own" :provider="model.maker" :size="16" /><span :title="model.id">{{ modelText }}</span>
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 6.5L8 10l3.5-3.5"/></svg>
      </button>
      <span class="pill" data-test="status-pill">{{ t('Private mode') }}</span>
    </header>

    <div class="hero">
      <h1>{{ t('What can I do for you?') }}</h1>
      <div class="cards">
        <button v-for="c in cards" :key="c.label" class="card" :class="c.tone" @click="useCard(c.prompt)">
          <span class="ic">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" :stroke-width="c.sw || 1.7" stroke-linecap="round" stroke-linejoin="round"><path :d="c.p"/><path v-if="c.p2" class="accent" :d="c.p2"/></svg>
          </span>
          <span class="lbl">{{ t(c.label) }}</span>
        </button>
      </div>
    </div>

    <form class="composer" data-test="composer" @submit.prevent="submit" @dragover="drop.dragover" @drop="drop.drop" @paste="drop.paste">
      <div class="c-head">
        <button type="button" class="hi" :aria-expanded="menu === 'cloud'" data-test="cloud-btn" @click="toggleMenu('cloud', $event)">
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"><path d="M4.6 11.5a2.9 2.9 0 0 1-.2-5.8 3.7 3.7 0 0 1 7.2-.4 2.9 2.9 0 0 1 .4 5.7z"/></svg>
          <span>{{ t('Cloud') }}</span>
        </button>
        <button type="button" class="hi" :aria-expanded="menu === 'project'" data-test="project-btn" @click="toggleMenu('project', $event)">
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"><path d="M2.8 4.6h10.4v8.2H2.8z M2.8 7.2h10.4 M5.6 3.2h4.8 M6.4 9.8h3.2"/></svg>
          <span>{{ hc.project ? hc.project.name : t('Choose project') }}</span>
        </button>
      </div>
      <div class="c-card" :class="{ files: hc.files.length }">
        <AttachTray :state="hc" />
        <textarea ref="box" v-model="text" rows="1" :placeholder="t('Assign a task or type / for more')" @keydown="onKey"></textarea>
        <div class="c-row">
          <div class="c-left">
            <button type="button" class="plus" :aria-label="t('Add attachment')" data-test="attach-btn" @click="pickFiles(hc)">
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><path d="M8 3.2v9.6M3.2 8h9.6"/></svg>
            </button>
            <button type="button" class="conn" :aria-label="t('Connectors')" :aria-expanded="menu === 'conn'" data-test="connectors-btn" @click="toggleMenu('conn', $event)"><i></i></button>
            <ThinkingPicker />
          </div>
          <div class="c-right">
            <button type="button" class="ib" :class="{ live: speech.voice }" :aria-label="t('Voice chat')" :aria-pressed="speech.voice" data-test="voice-btn" @click="voice">
              <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"><path d="M8.7 14.2H5.9l-2 1.4v-2.3a5.2 5.2 0 1 1 4.8.9z"/><path d="M6.6 8.2v2.4M8.7 7v4.8M10.8 8.6v2"/></svg>
            </button>
            <button type="button" class="ib" :class="{ live: speech.listening && speech.mode === 'dictate' }" :aria-label="t('Microphone')" :aria-pressed="speech.listening && speech.mode === 'dictate'" data-test="mic-btn" @click="dictate">
              <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"><rect x="7.1" y="2.7" width="3.8" height="7.2" rx="1.9"/><path d="M4.9 8.6a4.1 4.1 0 0 0 8.2 0 M9 12.7v2.4"/></svg>
            </button>
            <button type="submit" class="send" :class="{ on: canSend }" :disabled="!canSend" :aria-label="t('Send')">
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M8 12.8V3.2M4.1 7.1L8 3.2l3.9 3.9"/></svg>
            </button>
          </div>
        </div>
      </div>
      <p v-if="speech.error" class="c-err" role="alert" data-test="speech-error">{{ tr(speech.error) }}</p>
    </form>
    <CloudMenu :anchor="anchors.cloud" :open="menu === 'cloud'" @close="menu = ''" />
    <ProjectMenu :anchor="anchors.project" :open="menu === 'project'" :state="hc" @close="menu = ''" />
    <ConnectorsMenu :anchor="anchors.conn" :open="menu === 'conn'" @close="menu = ''" />
  </section>
</template>
<style scoped>
.ib.live{color:var(--accent);background:var(--ac06)}
.c-err{position:absolute;left:0;right:0;bottom:-26px;margin:0;font-size:12px;line-height:18px;color:var(--err,#d33);text-align:center}
.home{position:relative;height:100%;min-height:0;background:var(--bg);overflow:hidden}
/* top bar */
.topbar{position:absolute;top:0;left:0;right:0;height:52px;display:flex;align-items:flex-start;justify-content:space-between;padding:8px 24px 0 25px;z-index:2}
.model{height:32px;display:inline-flex;align-items:center;gap:5px;padding:0 2px;margin-left:-2px;border:0;background:none;border-radius:8px;font-size:14px;line-height:20px;font-weight:500;color:var(--text)}
.model:hover{background:var(--a04)}
.model svg{color:var(--text-3);margin-top:1px}
.pill{height:32px;display:inline-flex;align-items:center;padding:0 12px;border:1px solid var(--a12);border-radius:10px;background:var(--surface);font-size:14px;line-height:20px;color:var(--text-2)}
/* hero */
.hero{position:absolute;left:0;right:0;top:calc(38% - 27px);display:flex;flex-direction:column;align-items:center}
h1{font-family:var(--font-serif);font-size:36.5px;line-height:54px;font-weight:400;letter-spacing:-.2px;color:var(--text);text-align:center;margin:0 0 33px}
.cards{display:grid;grid-template-columns:repeat(5,144px);gap:12px}
.card{width:144px;height:112px;display:flex;flex-direction:column;align-items:flex-start;justify-content:space-between;padding:14px 12px 16px;background:var(--surface);border:1px solid var(--a06);border-radius:12px;text-align:left}
.card:hover{border-color:var(--a10);box-shadow:0 2px 8px rgba(0,0,0,.04)}
.card .ic{position:relative;width:24px;height:24px;display:flex;align-items:center;justify-content:center}
.card .ic .accent{color:#6cb2f4}
.card.blue .ic{color:var(--accent)}.card.red .ic{color:#e0605c}.card.green .ic{color:#2eae56}.card.amber .ic{color:#e8a52f}.card.grey .ic{color:#8c8c8c}
.card .lbl{font-size:15px;line-height:20px;color:var(--text);white-space:nowrap;margin-left:-1px}
/* composer */
.composer{position:absolute;left:50%;bottom:33px;transform:translateX(-50%);width:768px;max-width:calc(100% - 40px)}
.c-head{height:44px;display:flex;align-items:center;gap:20px;padding:0 16px;background:var(--card-gray);border:1px solid var(--a04);border-bottom:0;border-radius:22px 22px 0 0}
.hi{display:inline-flex;align-items:center;gap:5px;height:24px;padding:0;border:0;background:none;font-size:14px;line-height:20px;color:var(--text-2)}
.hi:hover{color:var(--text)}
.c-card{display:flex;flex-direction:column;height:119px;background:var(--surface);border:1px solid var(--a14);border-radius:22px;padding:0 0 11px}
.c-card textarea{flex:1;min-height:0;border:0;outline:0;resize:none;font:inherit;font-size:16px;line-height:24px;letter-spacing:.2px;color:var(--text);background:none;padding:11px 16px 0}
.c-card textarea::placeholder{color:var(--text-disable)}
.c-card.files{height:auto}
.c-card.files textarea{flex:none;height:64px}
.c-row{height:32px;display:flex;align-items:center;justify-content:space-between;padding:0 11px}
.c-left{display:flex;align-items:center;gap:9px}
.plus{width:32px;height:32px;border-radius:50%;border:1px solid var(--a06);background:var(--surface);color:var(--icon-2);display:inline-flex;align-items:center;justify-content:center}
.plus:hover{background:var(--a03)}
.conn{width:32px;height:32px;border-radius:50%;border:1px solid var(--a06);background:var(--surface);display:inline-flex;align-items:center;justify-content:center}
.conn i{width:16px;height:16px;border-radius:3px;background:#2f4ff0;display:block}
.c-right{display:flex;align-items:center;gap:0}
.ib{width:32px;height:32px;border:0;background:none;color:var(--icon-2);display:inline-flex;align-items:center;justify-content:center}
.ib:hover{color:var(--text)}
.send{width:32px;height:32px;margin-left:8px;border:0;border-radius:50%;background:var(--t08);color:var(--text-4);display:inline-flex;align-items:center;justify-content:center;cursor:default}
.send.on{background:var(--btn-black);color:var(--on-black);cursor:pointer}
/* narrow screens: flow layout, no absolute positioning */
@media (max-width:720px){
  .home{overflow:auto;display:flex;flex-direction:column}
  .topbar{position:static;height:48px;padding:8px 12px;flex:none}
  .pill{display:none}
  .hero{position:static;flex:1;justify-content:center;padding:8px 16px 0}
  h1{font-size:34px;line-height:44px;margin:0 0 22px;max-width:290px}
  .cards{display:flex;flex-wrap:wrap;justify-content:center;gap:10px;width:100%;max-width:420px}
  .card{width:calc(50% - 5px);height:104px;padding:12px}
  .composer{position:static;transform:none;width:auto;max-width:none;margin:12px 12px 12px;flex:none}
  .c-head{gap:16px;padding:0 12px;height:40px}
  .c-card{height:104px;border-radius:20px}
  .c-head{border-radius:20px 20px 0 0}
  .c-card textarea{font-size:15px;padding:10px 14px 0}
}
@media (max-width:390px){
  .card{height:100px}
  .card .lbl{font-size:13px}
}
</style>
