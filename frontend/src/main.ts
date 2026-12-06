import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import { hydrateImportedDrawing } from './stores/cad-import'
import './styles/main.css'

async function bootstrap() {
  await hydrateImportedDrawing()
  createApp(App).use(router).mount('#app')
}

void bootstrap()
