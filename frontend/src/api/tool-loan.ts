/** 实操工具领用判定接口：保养回执、实操器材可用单、培训方案领用单。 */
import { request } from './client'

export type LoanBoard = {
  tools: LoanTool[]
  maintenances: MaintenanceReceipt[]
  availability: AvailabilitySheet[]
  requisitions: Requisition[]
  summary: Record<string, number>
}

export type LoanTool = {
  id: number
  工具名称: string
  使用状态: string
  待复检?: boolean
  复检安排?: string
  保养回执号?: string
  备用工具ID?: number | string
  [field: string]: string | number | boolean | undefined
}

export type MaintenanceReceipt = {
  id: number
  工具ID: number
  工具名称: string
  保养回执号: string
  试用结果: string
  复检安排: string
  状态: string
  登记时间: string
  备注说明?: string
}

export type AvailabilitySheet = {
  id: number
  tool_id: number
  工具名称: string
  单号: string
  状态: string
  适用开始: string
  适用结束: string
  来源保养回执号?: string
  开出时间: string
}

export type Requisition = {
  id: number
  单号: string
  工具ID: number
  工具名称: string
  培训方案ID: number
  课程名称: string
  可用单号: string
  状态: string
  领用开始: string
  领用结束: string
  领出时间?: string
  归还时间?: string
  备用替换?: boolean
  原领用单ID?: number | string
}

type ApiResult = { ok: boolean; message: string; [field: string]: unknown }

const BASE = '/api/tool-loan'

async function post(path: string, body: Record<string, unknown> = {}): Promise<ApiResult> {
  const response = await request(`${BASE}${path}`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  const data = await response.json()
  if (!response.ok) {
    // FastAPI 业务校验失败时把原因放在 detail
    throw new Error(data.detail ?? data.message ?? '业务校验未通过')
  }
  return data
}

export async function fetchLoanBoard(): Promise<LoanBoard> {
  const response = await request(`${BASE}/board`)
  if (!response.ok) throw new Error('领用工作台数据读取失败')
  return await response.json()
}

export function registerMaintenance(payload: {
  tool_id: number
  trial_result: string
  recheck_date?: string
  receipt_no?: string
  note?: string
}) {
  return post('/maintenance', payload)
}

export function resolveRecheck(maintenanceId: number, passed: boolean, note = '') {
  return post(`/maintenance/${maintenanceId}/recheck`, { passed, note })
}

export function issueAvailability(payload: {
  tool_id: number
  valid_from: string
  valid_to: string
  maintenance_receipt_no?: string
  note?: string
}) {
  return post('/availability', payload)
}

export function voidAvailability(availabilityId: number) {
  return post(`/availability/${availabilityId}/void`)
}

export function applyRequisition(payload: {
  tool_id: number
  training_plan_id: number
  start: string
  end: string
  note?: string
}) {
  return post('/requisitions', payload)
}

export function checkoutRequisition(id: number) {
  return post(`/requisitions/${id}/checkout`)
}

export function returnRequisition(id: number) {
  return post(`/requisitions/${id}/return`)
}

export function replaceWithBackup(id: number) {
  return post(`/requisitions/${id}/replace`, {})
}

export function cancelRequisition(id: number) {
  return post(`/requisitions/${id}/cancel`)
}
