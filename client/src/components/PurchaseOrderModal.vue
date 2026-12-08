<template>
  <Teleport to="body">
    <Transition name="modal">
      <div v-if="isOpen && backlogItem" class="modal-overlay" @click="close">
        <div class="modal-container" @click.stop>
          <div class="modal-header">
            <h3 class="modal-title">
              {{ mode === 'view' ? t('purchaseOrder.viewTitle') : t('purchaseOrder.createTitle') }}
            </h3>
            <button class="close-button" @click="close">
              <svg width="20" height="20" viewBox="0 0 20 20" fill="none">
                <path d="M15 5L5 15M5 5L15 15" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>
              </svg>
            </button>
          </div>

          <div class="modal-body">
            <!-- Item context -->
            <div class="item-header">
              <div class="item-name">{{ translateProductName(backlogItem.item_name) }}</div>
              <div class="item-meta">
                <span class="item-sku">SKU: {{ backlogItem.item_sku }}</span>
                <span class="item-shortage">{{ t('purchaseOrder.shortage') }}: {{ shortage }} {{ t('purchaseOrder.units') }}</span>
              </div>
            </div>

            <!-- View mode -->
            <template v-if="mode === 'view'">
              <div v-if="loadingPO" class="state-message">{{ t('purchaseOrder.loading') }}</div>
              <div v-else-if="loadError" class="error-message">{{ loadError }}</div>
              <div v-else-if="purchaseOrder" class="info-grid">
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.fields.poNumber') }}</div>
                  <div class="info-value mono">{{ purchaseOrder.id }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.fields.status') }}</div>
                  <div class="info-value">
                    <span class="badge" :class="statusClass(purchaseOrder.status)">{{ statusLabel(purchaseOrder.status) }}</span>
                  </div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.fields.supplier') }}</div>
                  <div class="info-value">{{ purchaseOrder.supplier_name }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.fields.quantity') }}</div>
                  <div class="info-value">{{ purchaseOrder.quantity }} {{ t('purchaseOrder.units') }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.fields.unitCostView') }}</div>
                  <div class="info-value">{{ money(purchaseOrder.unit_cost) }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.fields.total') }}</div>
                  <div class="info-value strong">{{ money(purchaseOrder.quantity * purchaseOrder.unit_cost) }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.fields.expectedDelivery') }}</div>
                  <div class="info-value">{{ formatDate(purchaseOrder.expected_delivery_date) }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.fields.createdDate') }}</div>
                  <div class="info-value">{{ formatDate(purchaseOrder.created_date) }}</div>
                </div>
                <div class="info-item full-width">
                  <div class="info-label">{{ t('purchaseOrder.fields.notes') }}</div>
                  <div class="info-value notes">{{ purchaseOrder.notes || t('purchaseOrder.noNotes') }}</div>
                </div>
              </div>
            </template>

            <!-- Create mode -->
            <form v-else id="po-form" class="po-form" @submit.prevent="submit">
              <div class="form-field">
                <label for="po-supplier">{{ t('purchaseOrder.fields.supplier') }}</label>
                <input
                  id="po-supplier"
                  v-model="form.supplier_name"
                  type="text"
                  :placeholder="t('purchaseOrder.placeholders.supplier')"
                  :disabled="submitting"
                />
              </div>

              <div class="form-row">
                <div class="form-field">
                  <label for="po-quantity">{{ t('purchaseOrder.fields.quantity') }}</label>
                  <input id="po-quantity" v-model.number="form.quantity" type="number" min="1" step="1" :disabled="submitting" />
                </div>
                <div class="form-field">
                  <label for="po-unit-cost">{{ t('purchaseOrder.fields.unitCost') }}</label>
                  <input id="po-unit-cost" v-model.number="form.unit_cost" type="number" min="0" step="0.01" :disabled="submitting" />
                </div>
              </div>

              <div class="form-field">
                <label for="po-date">{{ t('purchaseOrder.fields.expectedDelivery') }}</label>
                <input id="po-date" v-model="form.expected_delivery_date" type="date" :disabled="submitting" />
              </div>

              <div class="form-field">
                <label for="po-notes">{{ t('purchaseOrder.fields.notes') }}</label>
                <textarea
                  id="po-notes"
                  v-model="form.notes"
                  rows="3"
                  :placeholder="t('purchaseOrder.placeholders.notes')"
                  :disabled="submitting"
                ></textarea>
              </div>

              <div class="total-row">
                <span class="info-label">{{ t('purchaseOrder.fields.total') }}</span>
                <span class="total-value">{{ money(total) }}</span>
              </div>

              <ul v-if="validationErrors.length && touched" class="validation-list">
                <li v-for="msg in validationErrors" :key="msg">{{ msg }}</li>
              </ul>
              <div v-if="submitError" class="error-message">{{ submitError }}</div>
            </form>
          </div>

          <div class="modal-footer">
            <button class="btn-secondary" type="button" @click="close">
              {{ mode === 'view' ? t('purchaseOrder.buttons.close') : t('purchaseOrder.buttons.cancel') }}
            </button>
            <button
              v-if="mode !== 'view'"
              class="btn-primary"
              type="submit"
              form="po-form"
              :disabled="!isValid || submitting"
            >
              {{ submitting ? t('purchaseOrder.buttons.creating') : t('purchaseOrder.buttons.create') }}
            </button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { ref, reactive, computed, watch } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrencyWithDecimals } from '../utils/currency'

const { t, currentCurrency, currentLocale, translateProductName } = useI18n()

const props = defineProps({
  isOpen: { type: Boolean, default: false },
  backlogItem: { type: Object, default: null },
  mode: { type: String, default: 'create' }
})

const emit = defineEmits(['close', 'po-created'])

const form = reactive({
  supplier_name: '',
  quantity: null,
  unit_cost: null,
  expected_delivery_date: '',
  notes: ''
})
const submitting = ref(false)
const submitError = ref(null)
const touched = ref(false)

const purchaseOrder = ref(null)
const loadingPO = ref(false)
const loadError = ref(null)

const shortage = computed(() => {
  if (!props.backlogItem) return 0
  return Math.max(0, props.backlogItem.quantity_needed - props.backlogItem.quantity_available)
})

// Format a Date as a local YYYY-MM-DD string (toISOString would shift to UTC and can be off by a day)
const toLocalDateString = (date) => {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

// Parse YYYY-MM-DD (or a full ISO timestamp) as local time; bare dates via new Date() would be UTC midnight
const parseLocalDate = (value) => {
  if (!value) return null
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value)
  const date = match
    ? new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]))
    : new Date(value)
  return isNaN(date.getTime()) ? null : date
}

const formatDate = (value) => {
  const date = parseLocalDate(value)
  if (!date) return 'N/A'
  return date.toLocaleDateString(currentLocale.value === 'ja' ? 'ja-JP' : 'en-US', {
    year: 'numeric',
    month: 'long',
    day: 'numeric'
  })
}

// Amounts are stored in USD; formatCurrencyWithDecimals converts for JPY
const money = (amount) => formatCurrencyWithDecimals(Number(amount) || 0, currentCurrency.value, 2)

const total = computed(() => (Number(form.quantity) || 0) * (Number(form.unit_cost) || 0))

const validationErrors = computed(() => {
  const errs = []
  if (!form.supplier_name.trim()) errs.push(t('purchaseOrder.validation.supplierRequired'))
  if (!Number.isInteger(form.quantity) || form.quantity <= 0) errs.push(t('purchaseOrder.validation.quantityInvalid'))
  if (!(Number(form.unit_cost) > 0)) errs.push(t('purchaseOrder.validation.unitCostInvalid'))
  if (!form.expected_delivery_date) errs.push(t('purchaseOrder.validation.dateRequired'))
  return errs
})
const isValid = computed(() => validationErrors.value.length === 0)

// Pre-fill unit cost: demand forecast first, then inventory, else leave blank
const lookupUnitCost = async (sku) => {
  const pick = (list) => {
    const match = Array.isArray(list) ? list.find(r => r.item_sku === sku || r.sku === sku) : null
    return match && Number(match.unit_cost) > 0 ? Number(match.unit_cost) : null
  }
  try {
    const cost = pick(await api.getDemandForecasts())
    if (cost) return cost
  } catch (err) {
    console.error('Failed to load demand forecasts for unit cost', err)
  }
  try {
    return pick(await api.getInventory())
  } catch (err) {
    console.error('Failed to load inventory for unit cost', err)
    return null
  }
}

const resetForm = async () => {
  const item = props.backlogItem
  form.supplier_name = ''
  form.quantity = shortage.value > 0 ? shortage.value : null
  form.unit_cost = null
  const due = new Date()
  due.setDate(due.getDate() + 14)
  form.expected_delivery_date = toLocalDateString(due)
  form.notes = ''
  submitError.value = null
  submitting.value = false
  touched.value = false

  const cost = await lookupUnitCost(item.item_sku)
  // Only apply if the modal is still on the same item and the user has not typed a cost meanwhile
  if (cost && props.isOpen && props.backlogItem === item && form.unit_cost === null) {
    form.unit_cost = cost
  }
}

const loadPO = async () => {
  const item = props.backlogItem
  purchaseOrder.value = null
  loadError.value = null
  loadingPO.value = true
  try {
    const po = await api.getPurchaseOrderByBacklogItem(item.id)
    if (props.backlogItem === item) purchaseOrder.value = po
  } catch (err) {
    if (props.backlogItem !== item) return
    loadError.value = err.response?.status === 404
      ? t('purchaseOrder.errors.notFound')
      : (formatDetail(err.response?.data?.detail) || t('purchaseOrder.errors.loadFailed'))
  } finally {
    if (props.backlogItem === item) loadingPO.value = false
  }
}

// FastAPI returns detail as a string (400/404) or an array of validation errors (422)
const formatDetail = (detail) => {
  if (!detail) return null
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map(d => {
        const field = Array.isArray(d.loc) ? d.loc.filter(p => p !== 'body').join('.') : ''
        return field ? `${field}: ${d.msg}` : d.msg
      })
      .join('; ')
  }
  return JSON.stringify(detail)
}

const submit = async () => {
  touched.value = true
  if (!isValid.value || submitting.value) return
  submitting.value = true
  submitError.value = null
  try {
    const po = await api.createPurchaseOrder({
      backlog_item_id: props.backlogItem.id,
      supplier_name: form.supplier_name.trim(),
      quantity: form.quantity,
      unit_cost: Number(form.unit_cost),
      expected_delivery_date: form.expected_delivery_date,
      notes: form.notes.trim() || null
    })
    emit('po-created', po)
  } catch (err) {
    submitError.value = formatDetail(err.response?.data?.detail) || t('purchaseOrder.errors.createFailed')
  } finally {
    submitting.value = false
  }
}

const statusLabel = (status) => {
  const key = `purchaseOrder.statuses.${status}`
  const label = t(key)
  return label === key ? status : label
}

const statusClass = (status) => {
  const map = { Pending: 'warning', Approved: 'info', Ordered: 'info', Shipped: 'info', Received: 'success', Cancelled: 'danger' }
  return map[status] || 'info'
}

// Re-initialise every time the modal opens (or switches item/mode while open)
watch(
  () => [props.isOpen, props.backlogItem, props.mode],
  ([open, item, mode]) => {
    if (!open || !item) return
    if (mode === 'view') loadPO()
    else resetForm()
  },
  { immediate: true }
)

const close = () => {
  emit('close')
}
</script>

<style scoped>
.modal-overlay {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 2000;
  padding: 1rem;
}

.modal-container {
  background: white;
  border-radius: 12px;
  box-shadow: 0 20px 50px rgba(0, 0, 0, 0.15);
  max-width: 600px;
  width: 100%;
  max-height: 90vh;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 1.5rem;
  border-bottom: 1px solid #e2e8f0;
}

.modal-title {
  font-size: 1.25rem;
  font-weight: 700;
  color: #0f172a;
  letter-spacing: -0.025em;
}

.close-button {
  background: none;
  border: none;
  color: #64748b;
  cursor: pointer;
  padding: 0.5rem;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 6px;
  transition: all 0.15s ease;
}

.close-button:hover {
  background: #f1f5f9;
  color: #0f172a;
}

.modal-body {
  flex: 1;
  overflow-y: auto;
  padding: 2rem;
}

.item-header {
  padding-bottom: 1.25rem;
  border-bottom: 1px solid #e2e8f0;
  margin-bottom: 1.5rem;
}

.item-name {
  font-size: 1.125rem;
  font-weight: 700;
  color: #0f172a;
  margin-bottom: 0.375rem;
}

.item-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 1rem;
  font-size: 0.875rem;
  color: #64748b;
}

.item-sku {
  font-family: 'Monaco', 'Courier New', monospace;
}

.item-shortage {
  color: #dc2626;
  font-weight: 600;
}

.state-message {
  padding: 2rem 0;
  text-align: center;
  color: #64748b;
}

.error-message {
  padding: 0.75rem 1rem;
  background: #fef2f2;
  border: 1px solid #fecaca;
  border-radius: 8px;
  color: #991b1b;
  font-size: 0.875rem;
}

.validation-list {
  margin: 0;
  padding-left: 1.25rem;
  color: #991b1b;
  font-size: 0.813rem;
}

.po-form {
  display: flex;
  flex-direction: column;
  gap: 1.25rem;
}

.form-row {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 1rem;
}

.form-field {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}

.form-field label {
  font-size: 0.813rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: #64748b;
}

.form-field input,
.form-field textarea {
  padding: 0.625rem 0.75rem;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  font-size: 0.938rem;
  font-family: inherit;
  color: #0f172a;
  background: white;
  resize: vertical;
}

.form-field input:focus,
.form-field textarea:focus {
  outline: none;
  border-color: #2563eb;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.15);
}

.form-field input:disabled,
.form-field textarea:disabled {
  background: #f8fafc;
  color: #94a3b8;
}

.total-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 1rem 1.25rem;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
}

.total-value {
  font-size: 1.5rem;
  font-weight: 700;
  color: #0f172a;
}

.info-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 1.5rem;
}

.info-item {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  min-width: 0;
}

.info-item.full-width {
  grid-column: 1 / -1;
}

.info-label {
  font-size: 0.813rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: #64748b;
}

.info-value {
  font-size: 0.938rem;
  color: #0f172a;
  font-weight: 500;
  overflow-wrap: anywhere;
}

.info-value.mono {
  font-family: 'Monaco', 'Courier New', monospace;
  color: #2563eb;
}

.info-value.strong {
  font-weight: 700;
}

.info-value.notes {
  white-space: pre-wrap;
}

.badge {
  display: inline-block;
  padding: 0.25rem 0.75rem;
  border-radius: 6px;
  font-size: 0.813rem;
  font-weight: 600;
}

.badge.warning {
  background: #fef3c7;
  color: #92400e;
}

.badge.info {
  background: #dbeafe;
  color: #1e40af;
}

.badge.success {
  background: #dcfce7;
  color: #166534;
}

.badge.danger {
  background: #fecaca;
  color: #991b1b;
}

.modal-footer {
  padding: 1.5rem;
  border-top: 1px solid #e2e8f0;
  display: flex;
  justify-content: flex-end;
  gap: 0.75rem;
}

.btn-secondary,
.btn-primary {
  padding: 0.625rem 1.25rem;
  border-radius: 8px;
  font-weight: 500;
  font-size: 0.875rem;
  cursor: pointer;
  transition: all 0.15s ease;
  font-family: inherit;
}

.btn-secondary {
  background: #f1f5f9;
  border: 1px solid #e2e8f0;
  color: #334155;
}

.btn-secondary:hover {
  background: #e2e8f0;
  border-color: #cbd5e1;
}

.btn-primary {
  background: #0f172a;
  border: 1px solid #0f172a;
  color: white;
}

.btn-primary:hover:not(:disabled) {
  background: #1e293b;
}

.btn-primary:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* Modal transition animations */
.modal-enter-active,
.modal-leave-active {
  transition: opacity 0.2s ease;
}

.modal-enter-from,
.modal-leave-to {
  opacity: 0;
}

.modal-enter-active .modal-container,
.modal-leave-active .modal-container {
  transition: transform 0.2s ease;
}

.modal-enter-from .modal-container,
.modal-leave-to .modal-container {
  transform: scale(0.95);
}

@media (max-width: 520px) {
  .form-row,
  .info-grid {
    grid-template-columns: 1fr;
  }
}
</style>
