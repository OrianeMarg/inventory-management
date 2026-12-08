<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div class="card budget-card">
        <div class="budget-row">
          <label for="budget-slider" class="budget-label">{{ t('restocking.budget') }}</label>
          <span class="budget-value">{{ money(budget) }}</span>
        </div>
        <input
          id="budget-slider"
          class="budget-slider"
          type="range"
          min="0"
          :max="maxBudget"
          step="100"
          v-model.number="budget"
          :disabled="maxBudget === 0"
          :aria-label="t('restocking.budgetSlider')"
        />
        <div class="slider-scale">
          <span>{{ money(0) }}</span>
          <span>{{ money(maxBudget) }}</span>
        </div>
        <p class="hint">{{ t('restocking.resetHint') }}</p>
      </div>

      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.budget') }}</div>
          <div class="stat-value">{{ money(budget) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.selectedTotal') }}</div>
          <div class="stat-value">{{ money(selectedTotal) }}</div>
        </div>
        <div :class="['stat-card', remaining < 0 ? 'danger' : 'warning']">
          <div class="stat-label">{{ t('restocking.remaining') }}</div>
          <div class="stat-value">{{ money(remaining) }}</div>
        </div>
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.maxLeadTime') }}</div>
          <div class="stat-value">{{ maxLeadTime > 0 ? t('restocking.days', { days: maxLeadTime }) : '-' }}</div>
        </div>
      </div>

      <div v-if="submitSuccess" class="message success-message" role="status">
        {{ t('restocking.orderSuccess', { id: submitSuccess }) }}
        <router-link to="/orders">{{ t('restocking.viewOrders') }}</router-link>
      </div>
      <div v-if="submitError" class="message error-message" role="alert">{{ submitError }}</div>
      <div v-if="isOverBudget" class="message error-message" role="alert">{{ t('restocking.overBudget') }}</div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendedItems') }}</h3>
          <button
            type="button"
            class="btn-primary"
            :disabled="!canSubmit"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.submitting') : t('restocking.placeOrder') }}
          </button>
        </div>
        <div v-if="rows.length === 0" class="empty">{{ t('restocking.noShortfalls') }}</div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.select') }}</th>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.itemName') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th>{{ t('restocking.table.shortfall') }}</th>
                <th>{{ t('restocking.table.unitCost') }}</th>
                <th>{{ t('restocking.table.quantity') }}</th>
                <th>{{ t('restocking.table.lineCost') }}</th>
                <th>{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in effectiveRows" :key="row.item_sku" :class="{ unselected: !row.selected }">
                <td>
                  <input
                    type="checkbox"
                    :checked="row.selected"
                    :aria-label="t('restocking.table.select') + ' ' + row.item_sku"
                    @change="setSelected(row, $event.target.checked)"
                  />
                </td>
                <td><strong>{{ row.item_sku }}</strong></td>
                <td>{{ translateProductName(row.item_name) }}</td>
                <td><span :class="['badge', row.trend]">{{ t('trends.' + row.trend) }}</span></td>
                <td>{{ row.shortfall.toLocaleString() }}</td>
                <td>{{ moneyPrecise(row.unit_cost) }}</td>
                <td>
                  <!-- @change snaps empty/invalid input back to the last valid quantity -->
                  <input
                    class="qty-input"
                    type="number"
                    min="1"
                    step="1"
                    :value="row.quantity"
                    :aria-label="t('restocking.table.quantity') + ' ' + row.item_sku"
                    @input="setQuantity(row, $event.target.value)"
                    @change="$event.target.value = row.quantity"
                  />
                </td>
                <td>{{ row.selected ? money(row.lineCost) : '-' }}</td>
                <td>{{ t('restocking.days', { days: row.lead_time_days }) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrency, formatCurrencyWithDecimals } from '../utils/currency'

// Lower rank = higher restock priority
const TREND_RANK = { increasing: 0, stable: 1, decreasing: 2 }

// Round to cents. The server rounds the order total with round(sum, 2) before
// comparing to the budget, so the client must do the same or float drift
// (e.g. 1e-13) could flag over budget or reject an item that exactly fits.
const cents = x => Math.round(x * 100) / 100

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, translateProductName } = useI18n()

    const loading = ref(true)
    const error = ref(null)
    const forecasts = ref([])
    const budget = ref(0) // always USD; only display is converted to JPY
    // Manual edits per SKU: { [sku]: { selected?: boolean, quantity?: number } }
    const overrides = ref({})
    const submitting = ref(false)
    const submitSuccess = ref(null)
    const submitError = ref(null)
    // True after a successful order until the user changes the budget or edits a row,
    // so the same selection cannot be submitted twice by accident
    const justSubmitted = ref(false)

    // Amounts are USD internally; money() converts for display only
    // formatCurrency puts the sign after the symbol ("$-3,819"), so format the
    // absolute value and prepend the sign. Skip the sign if it displays as zero.
    const money = (amount) => {
      const text = formatCurrency(Math.abs(amount), currentCurrency.value)
      return amount < 0 && /[1-9]/.test(text) ? '-' + text : text
    }
    // Unit costs need cents in USD (42.50, 6.40); JPY stays whole yen
    const moneyPrecise = (amount) => formatCurrencyWithDecimals(amount, currentCurrency.value, 2)

    // Items with a positive shortfall, in priority order. Independent of budget.
    const shortfallItems = computed(() => {
      return forecasts.value
        .map(f => ({ ...f, shortfall: Math.max(f.forecasted_demand - f.current_demand, 0) }))
        .filter(f => f.shortfall > 0)
        .sort((a, b) => {
          const byTrend = (TREND_RANK[a.trend] ?? 3) - (TREND_RANK[b.trend] ?? 3) // unknown trends sort last
          if (byTrend !== 0) return byTrend
          // Relative shortfall; guard against zero current demand
          const ra = a.shortfall / Math.max(a.current_demand, 1)
          const rb = b.shortfall / Math.max(b.current_demand, 1)
          return rb - ra
        })
    })

    // Slider max: total cost of covering every shortfall, rounded up to the next 100
    const maxBudget = computed(() => {
      const total = shortfallItems.value.reduce((sum, i) => sum + i.shortfall * i.unit_cost, 0)
      return Math.ceil(total / 100) * 100
    })

    // Greedy fill in priority order. An item that does not fully fit is partially
    // filled with whatever whole units remain; later (cheaper) items may still fit.
    const rows = computed(() => {
      let remainingBudget = budget.value
      return shortfallItems.value.map(item => {
        let recommended = 0
        if (item.unit_cost > 0) {
          const fullCost = cents(item.shortfall * item.unit_cost)
          if (fullCost <= remainingBudget) {
            recommended = item.shortfall
          } else {
            // Tiny epsilon so an exact division like 0.3 / 0.1 (2.9999...) still yields 3 units
            recommended = Math.max(Math.floor(remainingBudget / item.unit_cost + 1e-9), 0)
          }
        }
        remainingBudget = cents(remainingBudget - cents(recommended * item.unit_cost))
        return { ...item, recommended }
      })
    })

    // Recommendation merged with manual overrides. Unselected rows with no
    // recommendation show a quantity of 1 so checking them gives a valid order line.
    const effectiveRows = computed(() => {
      return rows.value.map(row => {
        const o = overrides.value[row.item_sku] || {}
        const selected = o.selected !== undefined ? o.selected : row.recommended > 0
        const quantity = o.quantity !== undefined ? o.quantity : (row.recommended > 0 ? row.recommended : 1)
        return { ...row, selected, quantity, lineCost: cents(quantity * row.unit_cost) }
      })
    })

    const selectedRows = computed(() => effectiveRows.value.filter(r => r.selected))
    const selectedTotal = computed(() => cents(selectedRows.value.reduce((s, r) => s + r.lineCost, 0)))
    const remaining = computed(() => cents(budget.value - selectedTotal.value))
    const isOverBudget = computed(() => selectedTotal.value > cents(budget.value))
    const maxLeadTime = computed(() => Math.max(0, ...selectedRows.value.map(r => r.lead_time_days)))
    const canSubmit = computed(() => selectedRows.value.length > 0 && !submitting.value && !isOverBudget.value && !justSubmitted.value)

    const updateOverride = (sku, patch) => {
      overrides.value = { ...overrides.value, [sku]: { ...overrides.value[sku], ...patch } }
    }

    const setSelected = (row, checked) => {
      justSubmitted.value = false
      // Pin the displayed quantity too, so the line does not change if the budget logic shifts
      updateOverride(row.item_sku, { selected: checked, quantity: row.quantity })
    }

    const setQuantity = (row, raw) => {
      const qty = parseInt(raw, 10)
      // Ignore empty/invalid/<1 input while typing; the change handler restores the last valid value
      if (!Number.isInteger(qty) || qty < 1) return
      justSubmitted.value = false
      updateOverride(row.item_sku, { quantity: qty })
    }

    // Moving the slider discards manual edits so the table snaps back to the recommendation
    watch(budget, () => {
      justSubmitted.value = false
      overrides.value = {}
    })

    const placeOrder = async () => {
      if (!canSubmit.value) return
      submitting.value = true
      submitError.value = null
      submitSuccess.value = null
      try {
        const order = await api.createRestockOrder({
          budget: budget.value,
          items: selectedRows.value.map(r => ({
            item_sku: r.item_sku,
            item_name: r.item_name,
            quantity: r.quantity,
            unit_cost: r.unit_cost,
            lead_time_days: r.lead_time_days
          }))
        })
        submitSuccess.value = order.id
        justSubmitted.value = true
        overrides.value = {}
      } catch (err) {
        console.error('Failed to place restock order:', err)
        submitError.value = err.response?.data?.detail || t('restocking.orderFailed')
      } finally {
        submitting.value = false
      }
    }

    const loadForecasts = async () => {
      try {
        loading.value = true
        error.value = null
        forecasts.value = await api.getDemandForecasts()
        // Default to ~50% of max, snapped to the slider step of 100
        budget.value = Math.round(maxBudget.value * 0.5 / 100) * 100
      } catch (err) {
        console.error('Failed to load demand forecasts:', err)
        error.value = t('restocking.loadFailed') + ': ' + err.message
      } finally {
        loading.value = false
      }
    }

    onMounted(loadForecasts)

    return {
      t,
      translateProductName,
      loading,
      error,
      budget,
      maxBudget,
      rows,
      effectiveRows,
      selectedTotal,
      remaining,
      isOverBudget,
      maxLeadTime,
      canSubmit,
      submitting,
      submitSuccess,
      submitError,
      money,
      moneyPrecise,
      setSelected,
      setQuantity,
      placeOrder
    }
  }
}
</script>

<style scoped>
.budget-card {
  padding: 1.25rem 1.5rem;
  margin-bottom: 1.5rem;
}

.budget-row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 0.75rem;
}

.budget-label {
  font-size: 0.875rem;
  font-weight: 600;
  color: #64748b;
  text-transform: uppercase;
  letter-spacing: 0.025em;
}

.budget-value {
  font-size: 1.5rem;
  font-weight: 700;
  color: #0f172a;
}

.budget-slider {
  width: 100%;
  height: 6px;
  appearance: none;
  background: #e2e8f0;
  border-radius: 3px;
  outline: none;
  cursor: pointer;
}

.budget-slider::-webkit-slider-thumb {
  appearance: none;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #0f172a;
  border: 2px solid white;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.4);
}

.budget-slider::-moz-range-thumb {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #0f172a;
  border: 2px solid white;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.4);
}

.budget-slider:focus-visible {
  outline: 2px solid #64748b;
  outline-offset: 4px;
}

.budget-slider:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.slider-scale {
  display: flex;
  justify-content: space-between;
  margin-top: 0.5rem;
  font-size: 0.75rem;
  color: #64748b;
}

.hint {
  margin: 0.75rem 0 0;
  font-size: 0.813rem;
  color: #64748b;
}

.message {
  padding: 0.75rem 1rem;
  border-radius: 8px;
  margin-bottom: 1rem;
  font-size: 0.875rem;
}

.success-message {
  background: #f0fdf4;
  border: 1px solid #bbf7d0;
  color: #166534;
}

.success-message a {
  margin-left: 0.5rem;
  font-weight: 600;
  color: #166534;
}

.error-message {
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #991b1b;
}

.btn-primary {
  background: #0f172a;
  color: white;
  border: none;
  border-radius: 6px;
  padding: 0.5rem 1.25rem;
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
  transition: background-color 0.15s ease;
}

.btn-primary:hover:not(:disabled) {
  background: #1e293b;
}

.btn-primary:disabled {
  background: #cbd5e1;
  color: #64748b;
  cursor: not-allowed;
}

.qty-input {
  width: 90px;
  padding: 0.375rem 0.5rem;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  font-size: 0.875rem;
  color: #0f172a;
}

.qty-input:focus {
  outline: 2px solid #64748b;
  outline-offset: 1px;
}

tr.unselected td {
  color: #64748b;
}

.empty {
  padding: 1.5rem;
  color: #64748b;
  text-align: center;
}
</style>
