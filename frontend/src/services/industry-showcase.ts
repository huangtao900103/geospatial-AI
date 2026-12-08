import { ContractError, isRecord, atlasCatalog } from './contracts'
import type { AtlasSummary } from '../types/api'

export interface IndustryApplication {
 id: string
 name: string
 ready: boolean
 readiness_note: string
 outputs: string[]
 scope_label: string
}
export interface IndustryApplications {
 applications: IndustryApplication[]
 businessNote: string
}
export interface IndustryScene {
 id: string
 name: string
 note: string
 data: string
 tools: string[]
}
export interface IndustryModule { id: string; name: string; description: string; items: IndustryScene[] }
export interface IndustryProduct extends AtlasSummary {
 scene_ids: string[]
 limitations: string[]
 summary_metrics: Array<{ label: string; value: number | string | null; unit: string; precision?: number }>
}
export interface IndustryProducts { products: IndustryProduct[]; productionRecordCount?: number; unavailableCount: number }
export interface IndustryTemplate { id: string; name: string; question: string; created_at?: string }

const texts = (value: unknown): string[] => Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []

/** Keep executable tool readiness separate from industry system integration. */
export function decodeIndustryApplications(value: unknown): IndustryApplications {
 if (!isRecord(value) || !Array.isArray(value.applications)) throw new ContractError('专题能力目录')
 const ids = new Set<string>()
 const applications = value.applications.map(item => {
  if (!isRecord(item) || typeof item.id !== 'string' || !item.id || ids.has(item.id) || typeof item.name !== 'string' || typeof item.ready !== 'boolean') throw new ContractError('专题能力目录')
  ids.add(item.id)
  return {
   id: item.id, name: item.name, ready: item.ready,
   readiness_note: typeof item.readiness_note === 'string' ? item.readiness_note : '',
   outputs: texts(item.outputs), scope_label: typeof item.scope_label === 'string' ? item.scope_label : ''
  }
 })
 const business = isRecord(value.business_scenarios) ? value.business_scenarios : {}
 return { applications, businessNote: typeof business.note === 'string' ? business.note : '' }
}

export function decodeIndustryProducts(value: unknown): IndustryProducts {
 const catalog = atlasCatalog(value)
 return {
  products: catalog.products.filter(item => ['ready', 'succeeded'].includes(item.status)).map(item => ({
   ...item,
   scene_ids: texts(item.scene_ids), limitations: texts(item.limitations),
   summary_metrics: Array.isArray(item.summary_metrics) ? item.summary_metrics.flatMap(metric => {
    if (!isRecord(metric) || typeof metric.label !== 'string') return []
    const value = typeof metric.value === 'number' && Number.isFinite(metric.value) || typeof metric.value === 'string' ? metric.value : null
    return [{ label: metric.label, value: value as number | string | null, unit: typeof metric.unit === 'string' ? metric.unit : '', precision: typeof metric.precision === 'number' && Number.isFinite(metric.precision) ? metric.precision : undefined }]
   }) : []
  })),
  productionRecordCount: catalog.production_record_count,
  unavailableCount: isRecord(value) && Array.isArray(value.unavailable_product_ids) ? value.unavailable_product_ids.length : 0
 }
}

export function decodeIndustryTemplates(value: unknown): IndustryTemplate[] {
 if (!Array.isArray(value)) throw new ContractError('分析模板')
 const ids = new Set<string>()
 return value.map(item => {
  if (!isRecord(item) || typeof item.id !== 'string' || !item.id || ids.has(item.id) || typeof item.name !== 'string' || typeof item.question !== 'string') throw new ContractError('分析模板')
  ids.add(item.id)
  return { id: item.id, name: item.name, question: item.question, created_at: typeof item.created_at === 'string' ? item.created_at : undefined }
 })
}

/** Only preview the exact local artifact and version returned by the atlas API. */
export function industryPreviewUrl(value: unknown, product: IndustryProduct): string | null {
 if (!isRecord(value) || value.id !== product.id || value.product_sha256 !== product.product_sha256 || !Array.isArray(value.layers)) throw new ContractError('成果预览版本')
 for (const layer of value.layers) {
  if (!isRecord(layer) || layer.kind !== 'raster' || !isRecord(layer.image) || typeof layer.image.url !== 'string') continue
  const prefix = '/api/agriculture-atlas/' + encodeURIComponent(product.id) + '/files/'
  const url = layer.image.url
  if (url.startsWith(prefix) && /^[A-Za-z0-9_.-]+\.png$/.test(url.slice(prefix.length))) return url + '?product_sha256=' + product.product_sha256
 }
 return null
}
