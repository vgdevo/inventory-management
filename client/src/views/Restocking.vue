<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading && !recommendation" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="loadError && !recommendation" class="error">{{ loadError }}</div>
    <div v-else>
      <div class="card budget-card">
        <div class="budget-header">
          <label for="restock-budget" class="budget-label">{{ t('restocking.budget') }}</label>
          <span class="budget-value">{{ formatMoney(budget) }}</span>
        </div>
        <input
          id="restock-budget"
          v-model.number="budget"
          type="range"
          class="budget-slider"
          min="0"
          :max="sliderMax"
          step="100"
          :aria-valuetext="formatMoney(budget)"
          :style="{ '--fill': sliderFillPercent + '%' }"
        />
        <div class="budget-scale">
          <span>{{ formatMoney(0) }}</span>
          <span>{{ formatMoney(sliderMax) }}</span>
        </div>
        <p class="budget-hint">{{ t('restocking.budgetHint') }}</p>
      </div>

      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.budget') }}</div>
          <div class="stat-value">{{ formatMoney(budget) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.allocated') }}</div>
          <div class="stat-value">{{ formatMoney(totalCost, 2) }}</div>
        </div>
        <div class="stat-card warning">
          <div class="stat-label">{{ t('restocking.remaining') }}</div>
          <div class="stat-value">{{ formatMoney(remainingBudget, 2) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.itemsToRestock') }}</div>
          <div class="stat-value">{{ items.length }}</div>
        </div>
      </div>

      <div v-if="successOrder" class="banner banner-success" role="status">
        <span>
          {{ t('restocking.orderPlaced', {
            orderNumber: successOrder.order_number,
            date: formatDate(successOrder.expected_delivery),
            days: successOrder.lead_time_days
          }) }}
        </span>
        <router-link to="/orders" class="banner-link">{{ t('restocking.viewOrders') }}</router-link>
      </div>
      <div v-if="submitError" class="banner banner-error" role="alert">{{ submitError }}</div>
      <div v-if="loadError && recommendation" class="banner banner-error" role="alert">{{ loadError }}</div>

      <div class="card">
        <div class="card-header recommendations-header">
          <h3 class="card-title">{{ t('restocking.recommendations') }} ({{ items.length }})</h3>
          <button
            type="button"
            class="place-order-btn"
            :disabled="!canPlaceOrder"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placing') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="items.length === 0" class="empty-state">
          {{ budget === 0 ? t('restocking.increaseBudget') : t('restocking.noRecommendations') }}
        </div>
        <div v-else class="table-container" :class="{ updating: loading }">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.itemName') }}</th>
                <th>{{ t('restocking.table.category') }}</th>
                <th>{{ t('restocking.table.warehouse') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th class="num">{{ t('restocking.table.shortfall') }}</th>
                <th class="num">{{ t('restocking.table.quantity') }}</th>
                <th class="num">{{ t('restocking.table.unitCost') }}</th>
                <th class="num">{{ t('restocking.table.lineTotal') }}</th>
                <th class="num">{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in items" :key="item.item_sku">
                <td><strong>{{ item.item_sku }}</strong></td>
                <td>{{ translateProductName(item.item_name) }}</td>
                <td>{{ translateCategory(item.category) }}</td>
                <td>{{ translateWarehouse(item.warehouse || '') }}</td>
                <td>
                  <span :class="['badge', item.trend]">{{ t(`trends.${item.trend}`) }}</span>
                </td>
                <td class="num">{{ item.shortfall.toLocaleString('en-US') }}</td>
                <td class="num">
                  <strong>{{ item.quantity.toLocaleString('en-US') }}</strong>
                  <span v-if="item.quantity < item.shortfall" class="partial-tag">{{ t('restocking.partial') }}</span>
                </td>
                <td class="num">{{ formatMoney(item.unit_cost, 2) }}</td>
                <td class="num"><strong>{{ formatMoney(item.line_total, 2) }}</strong></td>
                <td class="num">{{ t('restocking.days', { count: item.lead_time_days }) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { api } from '../api'
import { useFilters } from '../composables/useFilters'
import { useI18n } from '../composables/useI18n'
import { formatCurrencyWithDecimals } from '../utils/currency'

const DEFAULT_BUDGET = 5000
const DEFAULT_SLIDER_MAX = 30000
const SLIDER_STEP = 100
const BUDGET_DEBOUNCE_MS = 300

export default {
  name: 'Restocking',
  setup() {
    const { t, currentLocale, currentCurrency, translateProductName, translateWarehouse } = useI18n()
    const { selectedLocation, selectedCategory, getCurrentFilters } = useFilters()

    // Budget is always held in USD; JPY is only applied when displaying amounts
    const budget = ref(DEFAULT_BUDGET)
    const recommendation = ref(null)
    const loading = ref(true)
    const loadError = ref(null)
    const submitting = ref(false)
    const submitError = ref(null)
    const successOrder = ref(null)

    const items = computed(() => recommendation.value?.items || [])
    const totalCost = computed(() => recommendation.value?.total_cost || 0)
    const remainingBudget = computed(() => recommendation.value?.remaining_budget ?? budget.value)

    // Slider upper bound = cost of covering every shortfall (rounded up to a step).
    // It comes from the API and does not depend on the chosen budget, so the
    // slider does not shrink while the user drags it.
    const sliderMax = computed(() => {
      const max = recommendation.value?.max_useful_budget
      if (!max) return DEFAULT_SLIDER_MAX
      return Math.max(SLIDER_STEP, Math.ceil(max / SLIDER_STEP) * SLIDER_STEP)
    })

    const sliderFillPercent = computed(() => {
      return sliderMax.value ? Math.min(100, (budget.value / sliderMax.value) * 100) : 0
    })

    const canPlaceOrder = computed(() => {
      return items.value.length > 0 && !loading.value && !submitting.value
    })

    // Each request gets a number; only the latest one may update the page.
    // Otherwise a slow response for an old budget could overwrite a newer one.
    let latestRequestId = 0

    const loadRecommendations = async () => {
      const requestId = ++latestRequestId
      loading.value = true
      loadError.value = null
      try {
        const filters = getCurrentFilters()
        const data = await api.getRestockRecommendations(budget.value, {
          warehouse: filters.warehouse,
          category: filters.category
        })
        if (requestId !== latestRequestId) return
        recommendation.value = data

        // When filters reduce what is useful to buy, pull the budget down to
        // the new maximum. Changing the budget triggers a fresh, correct load.
        if (budget.value > sliderMax.value) {
          budget.value = sliderMax.value
        }
      } catch (err) {
        if (requestId !== latestRequestId) return
        loadError.value = t('restocking.loadFailed')
        console.error('Failed to load restock recommendations:', err)
      } finally {
        if (requestId === latestRequestId) {
          loading.value = false
        }
      }
    }

    // Debounce slider changes: dragging fires many input events, but we only
    // call the API once the value has been still for a short moment.
    let debounceTimer = null
    watch(budget, () => {
      successOrder.value = null
      submitError.value = null
      clearTimeout(debounceTimer)
      debounceTimer = setTimeout(loadRecommendations, BUDGET_DEBOUNCE_MS)
    })

    watch([selectedLocation, selectedCategory], () => {
      clearTimeout(debounceTimer)
      loadRecommendations()
    })

    const placeOrder = async () => {
      if (!canPlaceOrder.value) return
      submitting.value = true
      submitError.value = null
      successOrder.value = null
      try {
        // Only SKUs and quantities are sent: the server re-prices every line
        const order = await api.createRestockOrder({
          budget: budget.value,
          items: items.value.map(item => ({ item_sku: item.item_sku, quantity: item.quantity }))
        })
        successOrder.value = order
        await loadRecommendations()
      } catch (err) {
        const detail = err.response?.data?.detail
        submitError.value = typeof detail === 'string' ? detail : t('restocking.orderFailed')
        console.error('Failed to place restock order:', err)
      } finally {
        submitting.value = false
      }
    }

    const formatMoney = (amount, decimals = 0) => {
      return formatCurrencyWithDecimals(amount || 0, currentCurrency.value, decimals)
    }

    const formatDate = (dateString) => {
      const date = new Date(dateString)
      if (isNaN(date.getTime())) return dateString
      const locale = currentLocale.value === 'ja' ? 'ja-JP' : 'en-US'
      return date.toLocaleDateString(locale, { year: 'numeric', month: 'short', day: 'numeric' })
    }

    const translateCategory = (category) => {
      const categoryMap = {
        'Circuit Boards': t('categories.circuitBoards'),
        'Sensors': t('categories.sensors'),
        'Actuators': t('categories.actuators'),
        'Controllers': t('categories.controllers'),
        'Power Supplies': t('categories.powerSupplies')
      }
      return categoryMap[category] || category
    }

    onMounted(loadRecommendations)
    onBeforeUnmount(() => clearTimeout(debounceTimer))

    return {
      t,
      budget,
      recommendation,
      items,
      totalCost,
      remainingBudget,
      sliderMax,
      sliderFillPercent,
      loading,
      loadError,
      submitting,
      submitError,
      successOrder,
      canPlaceOrder,
      placeOrder,
      formatMoney,
      formatDate,
      translateCategory,
      translateProductName,
      translateWarehouse
    }
  }
}
</script>

<style scoped>
.budget-card {
  margin-bottom: 1.5rem;
}

.budget-header {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 1rem;
}

.budget-label {
  font-size: 0.875rem;
  font-weight: 600;
  color: #64748b;
  text-transform: uppercase;
  letter-spacing: 0.025em;
}

.budget-value {
  font-size: 1.75rem;
  font-weight: 700;
  color: #0f172a;
}

/* Track fill is drawn with a gradient driven by the --fill CSS variable */
.budget-slider {
  width: 100%;
  height: 8px;
  border-radius: 999px;
  appearance: none;
  -webkit-appearance: none;
  background: linear-gradient(to right, #3b82f6 0%, #3b82f6 var(--fill), #e2e8f0 var(--fill), #e2e8f0 100%);
  outline: none;
  cursor: pointer;
}

.budget-slider:focus-visible {
  box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.3);
}

.budget-slider::-webkit-slider-thumb {
  -webkit-appearance: none;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: #ffffff;
  border: 3px solid #3b82f6;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.2);
}

.budget-slider::-moz-range-thumb {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #ffffff;
  border: 3px solid #3b82f6;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.2);
}

.budget-scale {
  display: flex;
  justify-content: space-between;
  margin-top: 0.5rem;
  font-size: 0.813rem;
  color: #64748b;
}

.budget-hint {
  margin: 0.75rem 0 0;
  font-size: 0.875rem;
  color: #64748b;
}

.recommendations-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 1rem;
}

.place-order-btn {
  background: #0f172a;
  color: #ffffff;
  border: none;
  border-radius: 8px;
  padding: 0.625rem 1.25rem;
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.2s;
}

.place-order-btn:hover:not(:disabled) {
  background: #1e293b;
}

.place-order-btn:focus-visible {
  outline: 3px solid rgba(59, 130, 246, 0.4);
  outline-offset: 2px;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  cursor: not-allowed;
}

.banner {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 1rem;
  padding: 0.875rem 1.25rem;
  border-radius: 10px;
  margin-bottom: 1.5rem;
  font-size: 0.875rem;
}

.banner-success {
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  color: #065f46;
}

.banner-error {
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #991b1b;
}

.banner-link {
  color: #065f46;
  font-weight: 600;
  white-space: nowrap;
}

.empty-state {
  padding: 2rem;
  text-align: center;
  color: #64748b;
}

.table-container.updating {
  opacity: 0.6;
  transition: opacity 0.2s;
}

.num {
  text-align: right;
  white-space: nowrap;
}

.partial-tag {
  display: inline-block;
  margin-left: 0.375rem;
  padding: 0.063rem 0.375rem;
  border-radius: 4px;
  background: #fef3c7;
  color: #92400e;
  font-size: 0.688rem;
  font-weight: 600;
  text-transform: uppercase;
}
</style>
