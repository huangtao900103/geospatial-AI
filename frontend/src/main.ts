import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import {receivePreviewMigration,migratePreviewLedgers,migrationRecovery} from './services/preview-migration'
import './styles/style.css'
import './styles/map-reading.css'
import './styles/workspace-polish.css'
import './styles/atlas-tech.css'
import './styles/agri-research.css'
import './styles/vue-workspace.css'
import './styles/agriculture-operations.css'
import './styles/import-enhancement.css'
import './styles/experience-upgrade.css'
async function startWorkspace(){
 if(location.origin==='http://127.0.0.1:8018'&&location.hash==='#/preview-migration'){receivePreviewMigration();return}
 // An already-running older preview can keep serving the rebuilt frontend.
 // Route that legacy process to the upgraded service only when its workbench API is absent.
 if(location.hostname==='127.0.0.1'&&location.port==='8017'&&document.querySelector('meta[name="geoai-preview"]')){
  try{const response=await fetch('/api/platform/bootstrap');if(response.status===404){const upgraded=new URL(location.href);upgraded.port='8018';try{await migratePreviewLedgers();location.replace(upgraded.href)}catch(e){migrationRecovery((e as Error).message,upgraded.href)}return}}catch{/* Existing connection handling remains visible below. */}
 }
 createApp(App).use(createPinia()).mount('#app')
}
void startWorkspace()
