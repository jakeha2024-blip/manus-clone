<script setup>
import { computed, onMounted, ref } from 'vue'
import { isKo, t } from '../../lib/i18n.js'
import { api, openSettings, preferences, savePreferences, settingsApi } from '../../lib/settings.js'

const props = defineProps({ view: String, invite: String })
const scheduleApi = '/api/v1/schedules'
const busy = ref(false), error = ref(''), status = ref('')
const email = ref(''), codes = ref(''), configured = ref(false)
const referrals = ref({ invites: [], ledger: [], balance: 0 })
const copied = ref('')
const skills = ref([]), search = ref('')
const skillFile = ref(null)
const matches = computed(() => skills.value.filter(s => s.name.toLowerCase().includes(search.value.trim().toLowerCase())))
const schedules = ref([]), schedulerEnabled = ref(true)
const prompt = ref(''), firstRun = ref(''), interval = ref(0)
const intervals = [[0, 'Once'], [3600, 'Hourly'], [86400, 'Daily'], [604800, 'Weekly']]
const inviteUrl = token => `${location.origin}${location.pathname}#/invite/${token}`
const locale = computed(() => isKo.value ? 'ko-KR' : 'en')
const date = timestamp => new Date(timestamp * 1000).toLocaleString(locale.value, { dateStyle: 'medium', timeStyle: 'short' })
const number = balance => new Intl.NumberFormat(locale.value).format(balance)
const replace = (items, updated) => items.map(item => item.id === updated.id ? updated : item)
const completed = item => item.interval_seconds === 0 && !!item.last_session_id
const failure = 'Something went wrong. Try again.'

async function action(run) {
  if (busy.value) return
  busy.value = true; error.value = ''; status.value = ''
  try { await run() }
  catch { error.value = failure }
  finally { busy.value = false }
}
async function load() {
  if (props.view === 'recovery') configured.value = (await api(settingsApi + '/recovery')).configured
  if (props.view === 'referrals') referrals.value = await api(settingsApi + '/referrals')
  if (props.view === 'skills') skills.value = await api(settingsApi + '/skills')
  if (props.view === 'automations') {
    const [items, scheduler] = await Promise.all([api(scheduleApi), api(scheduleApi + '/status')])
    schedules.value = items; schedulerEnabled.value = scheduler.enabled
  }
}
onMounted(() => action(load))
const saveRecovery = () => action(async () => {
  await api(settingsApi + '/recovery', 'PUT', { email: email.value.trim(), backup_codes: codes.value.split(/\r?\n/).map(s => s.trim()).filter(Boolean) })
  email.value = ''; codes.value = ''; configured.value = true
})
const makeInvite = () => action(async () => {
  await api(settingsApi + '/referrals', 'POST')
  await load()
})
const copyInvite = token => action(async () => {
  await navigator.clipboard.writeText(inviteUrl(token))
  copied.value = token
})
const acceptInvite = () => action(async () => {
  const result = await api(settingsApi + '/referrals/' + encodeURIComponent(props.invite) + '/redeem', 'POST')
  status.value = result.credited ? 'Invitation accepted' : 'Invitation already accepted'
})
const upload = e => {
  const file = e.target.files[0]
  e.target.value = ''
  if (!file) return
  action(async () => {
    const message = 'Choose a non-empty Markdown file (up to 12,000 characters).'
    if (!/\.md$/i.test(file.name) || file.name.length > 120 || file.size > 48000) { error.value = message; return }
    const instructions = (await file.text()).trim()
    if (!instructions || Array.from(instructions).length > 12000) { error.value = message; return }
    const saved = await api(settingsApi + '/skills', 'POST', { name: file.name, instructions })
    skills.value = [saved, ...skills.value]
  })
}
const toggleSkill = skill => action(async () => {
  const updated = await api(settingsApi + '/skills/' + skill.id, 'PATCH', { enabled: !skill.enabled })
  skills.value = replace(skills.value, updated)
})
const addSchedule = () => action(async () => {
  const delay = firstRun.value ? Math.ceil((new Date(firstRun.value).getTime() - Date.now()) / 1000) : 0
  if (delay < 0) { error.value = 'Choose a future time.'; return }
  if (!prompt.value.trim()) { error.value = 'Enter task instructions.'; return }
  await api(scheduleApi, 'POST', { prompt: prompt.value.trim(), interval_seconds: interval.value, delay_seconds: delay,
    model_id: localStorage.getItem('model_id') })
  prompt.value = ''; firstRun.value = ''; interval.value = 0
  await load()
})
const toggleSchedule = item => action(async () => {
  const updated = await api(scheduleApi + '/' + item.id, 'PATCH', { enabled: !item.enabled })
  schedules.value = replace(schedules.value, updated)
})
const toggleComputer = () => action(async () => {
  await savePreferences({ computer_use: !preferences.computer_use })
})
</script>

<template>
  <div class="settings-feature" :data-test="'feature-' + view">
    <template v-if="view === 'upgrade'">
      <span class="settings-pill" data-test="plan-status" role="status">{{ t('Personal instance · no billing') }}</span>
      <p>{{ t('Every feature is available. Add your own model key to use more models.') }}</p>
      <button class="settings-btn" @click="openSettings('models')">{{ t('Connect model') }}</button>
    </template>
    <template v-else-if="view === 'recovery'">
      <p>{{ t('Register a recovery email and backup codes. They are stored encrypted on this instance.') }}</p>
      <p v-if="configured" role="status">{{ t('Recovery details registered') }}</p>
      <form @submit.prevent="saveRecovery">
        <label>{{ t('Recovery email') }}<input v-model="email" type="email" maxlength="254" autocomplete="off" required></label>
        <label>{{ t('Backup codes') }}<textarea v-model="codes" rows="4" :placeholder="t('One code per line')" maxlength="2580" autocomplete="off" spellcheck="false" required/></label>
        <button class="settings-btn settings-btn--primary" :disabled="busy">{{ t('Save') }}</button>
      </form>
    </template>
    <template v-else-if="view === 'referrals'">
      <h2>{{ t('Invite friends') }}</h2>
      <p>{{ t('Each invite link can be used once.') }}</p>
      <button class="settings-btn settings-btn--primary" :disabled="busy" @click="makeInvite">{{ t('Create invite link') }}</button>
      <div v-for="inviteItem in referrals.invites" :key="inviteItem.token" class="settings-row">
        <input :value="inviteUrl(inviteItem.token)" :aria-label="t('Invite link')" readonly @focus="$event.target.select()">
        <button class="settings-btn" :disabled="busy" @click="copyInvite(inviteItem.token)">{{ t(copied === inviteItem.token ? 'Copied' : 'Copy') }}</button>
      </div>
    </template>
    <template v-else-if="view === 'redeem'">
      <p>{{ t('Each invite link can be used once.') }}</p>
      <button class="settings-btn settings-btn--primary" :disabled="busy || !!status" @click="acceptInvite">{{ t('Accept invitation') }}</button>
    </template>
    <template v-else-if="view === 'skills'">
      <p>{{ t('Upload a Markdown skill you trust, then enable it to use it in new tasks.') }}</p>
      <div class="settings-actions">
        <input v-model="search" type="search" :aria-label="t('Search skills')" :placeholder="t('Search skills')">
        <button type="button" class="settings-btn" :disabled="busy" @click="skillFile.click()">{{ t('Upload skill') }}</button>
        <input ref="skillFile" type="file" accept=".md,text/markdown" hidden @change="upload">
      </div>
      <p v-if="!busy && !matches.length">{{ t('No skills yet') }}</p>
      <div v-for="skill in matches" :key="skill.id" class="settings-row">{{ skill.name }}
        <button type="button" class="settings-switch" role="switch" :aria-label="skill.name" :aria-checked="!!skill.enabled" :disabled="busy" @click="toggleSkill(skill)"></button>
      </div>
    </template>
    <template v-else-if="view === 'automations'">
      <p v-if="!schedulerEnabled">{{ t('The scheduler is disabled on this server. Tasks will not run here.') }}</p>
      <form @submit.prevent="addSchedule">
        <label>{{ t('Task instructions') }}<textarea v-model="prompt" required rows="3" maxlength="4000"/></label>
        <label>{{ t('First run') }}<input v-model="firstRun" type="datetime-local" required></label>
        <label>{{ t('Repeat') }}
          <select v-model="interval"><option v-for="[seconds, label] in intervals" :key="seconds" :value="seconds">{{ t(label) }}</option></select>
        </label>
        <button class="settings-btn settings-btn--primary" :disabled="busy">{{ t('Create scheduled task') }}</button>
      </form>
      <p v-if="!busy && !schedules.length">{{ t('No scheduled tasks yet') }}</p>
      <div v-for="item in schedules" :key="item.id" class="settings-row"><div>{{ item.prompt }}
        <p v-if="item.enabled">{{ t('Next run') }}: {{ date(item.next_run) }}</p>
        <p v-else>{{ t(completed(item) ? 'Completed' : 'Disabled') }}</p>
        <a v-if="item.last_session_id" :href="`#/task/${item.last_session_id}`" @click="openSettings('')">{{ t('Last run') }}</a></div>
        <button type="button" class="settings-switch" role="switch" :aria-label="item.prompt" :aria-checked="!!item.enabled" :disabled="busy || completed(item)" @click="toggleSchedule(item)"></button>
      </div>
    </template>
    <template v-else-if="view === 'computer'">
      <img class="settings-computer-art" src="/tips/computer-use.webp" alt="">
      <h2>{{ t('Use the browser or desktop of a running task.') }}</h2>
      <p>{{ t('Open the task’s computer panel and select Take control. This does not grant access to your personal device.') }}</p>
      <div class="settings-row"><div>{{ t('Computer Use') }}<p>{{ t(preferences.computer_use ? 'Enabled' : 'Disabled') }}</p></div>
        <button type="button" class="settings-switch" role="switch" :aria-label="t('Computer Use')" :aria-checked="preferences.computer_use" :disabled="busy" @click="toggleComputer"></button>
      </div>
    </template>
    <p v-if="error" role="alert">{{ t(error) }}</p>
    <p v-else-if="status" role="status">{{ t(status) }}</p>
    <p v-else-if="busy" role="status">{{ t('Loading…') }}</p>
  </div>
</template>
