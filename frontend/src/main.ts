import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import { hydrateCloudState, hydrateImportedDrawing } from './stores/cad-import'
import './styles/main.css'

async function bootstrap() {
  await hydrateImportedDrawing()
  createApp(App).use(router).mount('#app')
  void hydrateCloudState()
}

void bootstrap()
