import { createApp, defineAsyncComponent } from 'vue'
import './assets/button-feedback.css'

const admin = /^\/admin(?:\/|$)/.test(location.pathname)
const App = defineAsyncComponent(admin
  ? () => import('./views/admin/AdminEntry.vue')
  : () => import('./App.vue'))
if (admin) document.title = 'TMI · 관리자'

createApp(App).mount('#app')
