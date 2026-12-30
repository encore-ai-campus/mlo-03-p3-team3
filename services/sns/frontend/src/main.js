import { createApp } from 'vue'
import './assets/button-feedback.css'

const handle = new URLSearchParams(location.search).get('demo-ad')
if (handle) {
  import('./views/showcase/ShowcaseView.vue').then(({ default: Page }) => createApp(Page, { handle }).mount('#app'))
} else {
  import('./App.vue').then(({ default: App }) => createApp(App).mount('#app'))
}
