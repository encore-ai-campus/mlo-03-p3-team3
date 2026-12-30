import { createApp } from 'vue'
import './assets/button-feedback.css'

const handle = new URLSearchParams(location.search).get('demo-ad')
if (handle) {
  const query = new URLSearchParams(location.search)
  import('./views/showcase/ShowcaseView.vue').then(({ default: Page }) => createApp(Page, {
    handle,
    title: query.get('demo-title') || '',
    body: query.get('demo-body') || '',
  }).mount('#app'))
} else {
  import('./App.vue').then(({ default: App }) => createApp(App).mount('#app'))
}
