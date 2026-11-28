<template>
  <section class="loan-panel" data-testid="tool-loan-panel">
    <header class="panel-head">
      <h3>实操工具领用判定</h3>
      <button class="link" type="button" data-testid="loan-refresh" @click="load">刷新</button>
    </header>

    <div v-if="errorMessage" class="error-text" data-testid="loan-error">{{ errorMessage }}</div>
    <div v-if="infoMessage" class="cross-ref-info" data-testid="loan-info">{{ infoMessage }}</div>

    <div class="stat-row">
      <article class="stat-card" v-for="(value, label) in board.summary" :key="label">
        <span class="stat-label">{{ label }}</span>
        <strong class="stat-value">{{ value }}</strong>
      </article>
    </div>

    <!-- 保养端：登记保养回执 / 复检结论 -->
    <div v-if="mode === 'tooling'" class="loan-section" data-testid="maintenance-section">
      <h4>保养回执与复检登记</h4>
      <form class="analysis-form" @submit.prevent="submitMaintenance">
        <label class="filter-item">
          <span>工具</span>
          <select v-model="maintenanceForm.tool_id" data-testid="maint-tool" required>
            <option value="" disabled>选择工具</option>
            <option v-for="tool in board.tools" :key="tool.id" :value="tool.id">
              {{ tool.工具名称 }}{{ tool.待复检 ? '（待复检）' : '' }}
            </option>
          </select>
        </label>
        <label class="filter-item">
          <span>试用结果</span>
          <select v-model="maintenanceForm.trial_result" data-testid="maint-result">
            <option value="通过">通过</option>
            <option value="不通过">不通过</option>
          </select>
        </label>
        <label class="filter-item">
          <span>复检安排（不通过时填写）</span>
          <input v-model="maintenanceForm.recheck_date" data-testid="maint-recheck" placeholder="如 2026-12-01" />
        </label>
        <label class="filter-item">
          <span>回执号</span>
          <input v-model="maintenanceForm.receipt_no" data-testid="maint-receipt" placeholder="留空自动编号" />
        </label>
        <button class="btn primary" type="submit" data-testid="maint-submit">登记保养回执</button>
      </form>

      <table class="data-table" v-if="board.maintenances.length">
        <thead>
          <tr><th>回执号</th><th>工具</th><th>试用结果</th><th>复检安排</th><th>状态</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="receipt in board.maintenances" :key="receipt.id" :data-testid="`maint-row-${receipt.id}`">
            <td>{{ receipt.保养回执号 }}</td>
            <td>{{ receipt.工具名称 }}</td>
            <td>{{ receipt.试用结果 }}</td>
            <td>{{ receipt.复检安排 || '—' }}</td>
            <td>{{ receipt.状态 }}</td>
            <td class="row-actions">
              <button
                v-if="receipt.状态 === '待复检' || receipt.状态 === '复检不通过'"
                class="link" type="button"
                :data-testid="`recheck-pass-${receipt.id}`"
                @click="submitRecheck(receipt.id, true)"
              >复检通过</button>
              <button
                v-if="receipt.状态 === '待复检' || receipt.状态 === '复检不通过'"
                class="link" type="button"
                :data-testid="`recheck-fail-${receipt.id}`"
                @click="submitRecheck(receipt.id, false)"
              >复检不通过</button>
              <span v-else>已结</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 保养端：开出实操器材可用单 -->
    <div v-if="mode === 'tooling'" class="loan-section" data-testid="availability-section">
      <h4>实操器材可用单</h4>
      <form class="analysis-form" @submit.prevent="submitAvailability">
        <label class="filter-item">
          <span>工具</span>
          <select v-model="availabilityForm.tool_id" data-testid="avail-tool" required>
            <option value="" disabled>选择工具</option>
            <option v-for="tool in board.tools" :key="tool.id" :value="tool.id">
              {{ tool.工具名称 }}{{ tool.待复检 ? '（待复检，不可开单）' : '' }}
            </option>
          </select>
        </label>
        <label class="filter-item">
          <span>适用开始</span>
          <input v-model="availabilityForm.valid_from" data-testid="avail-from" placeholder="2026-12-03 00:00" required />
        </label>
        <label class="filter-item">
          <span>适用结束</span>
          <input v-model="availabilityForm.valid_to" data-testid="avail-to" placeholder="2026-12-31 23:59" required />
        </label>
        <button class="btn primary" type="submit" data-testid="avail-submit">开出可用单</button>
      </form>
      <table class="data-table" v-if="board.availability.length">
        <thead>
          <tr><th>单号</th><th>工具</th><th>适用时段</th><th>状态</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="sheet in board.availability" :key="sheet.id" :data-testid="`avail-row-${sheet.id}`">
            <td>{{ sheet.单号 }}</td>
            <td>{{ sheet.工具名称 }}</td>
            <td>{{ sheet.适用开始 }} ~ {{ sheet.适用结束 }}</td>
            <td>{{ sheet.状态 }}</td>
            <td class="row-actions">
              <button
                v-if="sheet.状态 === '有效'"
                class="link" type="button"
                :data-testid="`avail-void-${sheet.id}`"
                @click="submitVoidAvailability(sheet.id)"
              >作废</button>
              <span v-else>—</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 培训方案端：领用待办与领用申请 -->
    <div v-if="mode === 'training'" class="loan-section" data-testid="requisition-section">
      <h4>领用待办（依据实操器材可用单办理）</h4>
      <table class="data-table" v-if="openRequisitions.length">
        <thead>
          <tr><th>单号</th><th>课程</th><th>工具</th><th>领用时段</th><th>状态</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="req in openRequisitions" :key="req.id" :data-testid="`req-row-${req.id}`">
            <td>{{ req.单号 }}<span v-if="req.备用替换" class="legend-item">（备用替换）</span></td>
            <td>{{ req.课程名称 }}</td>
            <td>{{ req.工具名称 }}</td>
            <td>{{ req.领用开始 }} ~ {{ req.领用结束 }}</td>
            <td>{{ req.状态 }}</td>
            <td class="row-actions">
              <button v-if="req.状态 === '待办'" class="link" type="button"
                      :data-testid="`req-checkout-${req.id}`" @click="submitCheckout(req.id)">实际领出</button>
              <button v-if="req.状态 === '已领出'" class="link" type="button"
                      :data-testid="`req-return-${req.id}`" @click="submitReturn(req.id)">按单归还</button>
              <button class="link" type="button"
                      :data-testid="`req-replace-${req.id}`" @click="submitReplace(req.id)">替换备用</button>
              <button v-if="req.状态 === '待办'" class="link" type="button"
                      :data-testid="`req-cancel-${req.id}`" @click="submitCancel(req.id)">撤消</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else class="empty-state">当前没有待处理的领用单</p>

      <h4>提交实操领用请求</h4>
      <form class="analysis-form" @submit.prevent="submitRequisition">
        <label class="filter-item">
          <span>工具</span>
          <select v-model="requisitionForm.tool_id" data-testid="req-tool" required>
            <option value="" disabled>选择工具</option>
            <option v-for="tool in board.tools" :key="tool.id" :value="tool.id">
              {{ tool.工具名称 }}{{ tool.待复检 ? '（待复检）' : '' }}
            </option>
          </select>
        </label>
        <label class="filter-item">
          <span>培训方案</span>
          <select v-model="requisitionForm.training_plan_id" data-testid="req-plan" required>
            <option value="" disabled>选择课程</option>
            <option v-for="plan in plans" :key="plan.id" :value="plan.id">{{ plan.课程名称 }}</option>
          </select>
        </label>
        <label class="filter-item">
          <span>领用开始</span>
          <input v-model="requisitionForm.start" data-testid="req-start" placeholder="2026-12-02 09:00" required />
        </label>
        <label class="filter-item">
          <span>领用结束</span>
          <input v-model="requisitionForm.end" data-testid="req-end" placeholder="2026-12-02 11:00" required />
        </label>
        <button class="btn primary" type="submit" data-testid="req-submit">提交领用请求</button>
      </form>
    </div>

    <!-- 两端共用：领用单全量台账 -->
    <div class="loan-section">
      <h4>领用台账</h4>
      <table class="data-table" v-if="board.requisitions.length">
        <thead>
          <tr><th>单号</th><th>课程</th><th>工具</th><th>时段</th><th>状态</th><th>领出</th><th>归还</th></tr>
        </thead>
        <tbody>
          <tr v-for="req in board.requisitions" :key="req.id">
            <td>{{ req.单号 }}</td>
            <td>{{ req.课程名称 }}</td>
            <td>{{ req.工具名称 }}</td>
            <td>{{ req.领用开始 }} ~ {{ req.领用结束 }}</td>
            <td>{{ req.状态 }}</td>
            <td>{{ req.领出时间 || '—' }}</td>
            <td>{{ req.归还时间 || '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { fetchJson } from '@/api/client'
import {
  applyRequisition,
  cancelRequisition,
  checkoutRequisition,
  fetchLoanBoard,
  issueAvailability,
  registerMaintenance,
  replaceWithBackup,
  resolveRecheck,
  returnRequisition,
  voidAvailability,
  type LoanBoard,
  type Requisition,
} from '@/api/tool-loan'

const props = defineProps<{ mode: 'tooling' | 'training' }>()

const board = ref<LoanBoard>({
  tools: [],
  maintenances: [],
  availability: [],
  requisitions: [],
  summary: {},
})
const plans = ref<{ id: number; 课程名称: string }[]>([])
const errorMessage = ref('')
const infoMessage = ref('')

const maintenanceForm = ref({ tool_id: '', trial_result: '不通过', recheck_date: '', receipt_no: '' })
const availabilityForm = ref({ tool_id: '', valid_from: '', valid_to: '' })
const requisitionForm = ref({ tool_id: '', training_plan_id: '', start: '', end: '' })

const openRequisitions = computed<Requisition[]>(() =>
  board.value.requisitions.filter((r) => r.状态 === '待办' || r.状态 === '已领出'),
)

async function load() {
  errorMessage.value = ''
  try {
    board.value = await fetchLoanBoard()
    if (props.mode === 'training') {
      const data = await fetchJson<{ items: { id: number; 课程名称: string }[] }>('/api/training_plan?size=200')
      plans.value = data.items
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '领用工作台读取失败'
  }
}

async function run(action: () => Promise<{ message: string }>, successHint: string) {
  errorMessage.value = ''
  infoMessage.value = ''
  try {
    const result = await action()
    infoMessage.value = result.message || successHint
    await load()
  } catch (error) {
    infoMessage.value = ''
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

function submitMaintenance() {
  if (!maintenanceForm.value.tool_id) return
  void run(
    () =>
      registerMaintenance({
        tool_id: Number(maintenanceForm.value.tool_id),
        trial_result: maintenanceForm.value.trial_result,
        recheck_date: maintenanceForm.value.recheck_date,
        receipt_no: maintenanceForm.value.receipt_no,
      }),
    '保养回执已登记',
  )
}

function submitRecheck(id: number, passed: boolean) {
  void run(() => resolveRecheck(id, passed), '复检结论已登记')
}

function submitAvailability() {
  if (!availabilityForm.value.tool_id) return
  void run(
    () =>
      issueAvailability({
        tool_id: Number(availabilityForm.value.tool_id),
        valid_from: availabilityForm.value.valid_from,
        valid_to: availabilityForm.value.valid_to,
      }),
    '可用单已开出',
  )
}

function submitVoidAvailability(id: number) {
  void run(() => voidAvailability(id), '可用单已作废')
}

function submitRequisition() {
  const form = requisitionForm.value
  if (!form.tool_id || !form.training_plan_id) return
  void run(
    () =>
      applyRequisition({
        tool_id: Number(form.tool_id),
        training_plan_id: Number(form.training_plan_id),
        start: form.start,
        end: form.end,
      }),
    '领用请求已提交',
  )
}

function submitCheckout(id: number) {
  void run(() => checkoutRequisition(id), '已实际领出')
}

function submitReturn(id: number) {
  void run(() => returnRequisition(id), '已按单归还')
}

function submitReplace(id: number) {
  void run(() => replaceWithBackup(id), '已改办备用工具')
}

function submitCancel(id: number) {
  void run(() => cancelRequisition(id), '领用单已撤消')
}

onMounted(load)
</script>

<style scoped>
.loan-panel {
  margin-top: 24px;
  padding: 16px;
  border: 1px solid var(--border-color, #d9d9d9);
  border-radius: 8px;
  background: var(--panel-bg, #fafafa);
}
.loan-section {
  margin-top: 20px;
}
.loan-section h4 {
  margin: 0 0 10px;
}
.analysis-form {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: flex-end;
  margin-bottom: 12px;
}
.analysis-form .filter-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.analysis-form select,
.analysis-form input {
  min-width: 160px;
  padding: 6px 8px;
}
</style>
