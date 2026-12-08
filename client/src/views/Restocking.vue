<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div v-if="confirmation" class="confirmation-banner">
        <span>{{ t('restocking.orderPlaced', { orderNumber: confirmation.order_number }) }}</span>
        <router-link to="/orders">{{ t('restocking.viewOrders') }}</router-link>
      </div>
      <div v-if="submitError" class="error">{{ submitError }}</div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.budget') }}</h3>
        </div>
        <div class="budget-control">
          <span class="budget-value">{{ currencySymbol }}{{ budget.toLocaleString() }}</span>
          <input
            v-model.number="budget"
            type="range"
            min="0"
            :max="maxBudget"
            step="50"
            class="budget-slider"
          />
        </div>
      </div>

      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.budget') }}</div>
          <div class="stat-value">{{ currencySymbol }}{{ budget.toLocaleString() }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.selectedTotal') }}</div>
          <div class="stat-value">{{ currencySymbol }}{{ selectedTotal.toLocaleString() }}</div>
        </div>
        <div class="stat-card warning">
          <div class="stat-label">{{ t('restocking.remaining') }}</div>
          <div class="stat-value">{{ currencySymbol }}{{ remaining.toLocaleString() }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.longestLeadTime') }}</div>
          <div class="stat-value">{{ t('restocking.days', { count: longestLeadTime }) }}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendations') }} ({{ recommendations.length }})</h3>
          <button
            type="button"
            class="place-order-btn"
            :disabled="selected.length === 0 || submitting"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placing') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="recommendations.length === 0" class="empty-note">
          {{ t('restocking.noRecommendations') }}
        </div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th class="col-check"></th>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th>{{ t('restocking.table.quantity') }}</th>
                <th>{{ t('restocking.table.unitCost') }}</th>
                <th>{{ t('restocking.table.lineTotal') }}</th>
                <th>{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="rec in recommendations" :key="rec.sku">
                <td class="col-check">
                  <input
                    type="checkbox"
                    :checked="!excluded.has(rec.sku)"
                    @change="toggleItem(rec.sku)"
                  />
                </td>
                <td><strong>{{ translateProductName(rec.name) }}</strong></td>
                <td>{{ rec.sku }}</td>
                <td>
                  <span :class="['badge', trendClass(rec.trend)]">{{ t(`trends.${rec.trend}`) }}</span>
                </td>
                <td>{{ rec.quantity }}</td>
                <td>{{ currencySymbol }}{{ rec.unit_cost.toLocaleString() }}</td>
                <td><strong>{{ currencySymbol }}{{ rec.lineTotal.toLocaleString() }}</strong></td>
                <td>{{ t('restocking.days', { count: rec.lead_time_days }) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, onMounted } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'

// Lower number = higher restocking priority
const TREND_PRIORITY = { increasing: 0, stable: 1, decreasing: 2 }

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, translateProductName } = useI18n()

    const currencySymbol = computed(() => (currentCurrency.value === 'JPY' ? '¥' : '$'))

    const forecasts = ref([])
    const loading = ref(true)
    const error = ref(null)
    const budget = ref(0)
    const excluded = ref(new Set())
    const submitting = ref(false)
    const submitError = ref(null)
    const confirmation = ref(null)

    // Items whose forecasted demand exceeds current demand
    const gapItems = computed(() =>
      forecasts.value
        .map(f => ({ ...f, gap: f.forecasted_demand - f.current_demand }))
        .filter(f => f.gap > 0)
    )

    // Cost to fully restock every positive-gap item, rounded UP to the nearest 50
    const maxBudget = computed(() => {
      const total = gapItems.value.reduce((sum, f) => sum + f.gap * f.unit_cost, 0)
      return Math.ceil(total / 50) * 50
    })

    const recommendations = computed(() => {
      // Ranking rule: trend priority first (increasing, stable, decreasing), then largest gap first
      const ranked = [...gapItems.value].sort((a, b) => {
        const byTrend = (TREND_PRIORITY[a.trend] ?? 3) - (TREND_PRIORITY[b.trend] ?? 3)
        return byTrend !== 0 ? byTrend : b.gap - a.gap
      })

      // Greedy fill in rank order. Partial-fill rule: if the full gap does not fit in the
      // remaining budget, order as many whole units as affordable; skip if not even one fits.
      let remainingBudget = budget.value
      const result = []
      for (const item of ranked) {
        const quantity = Math.min(item.gap, Math.floor(remainingBudget / item.unit_cost))
        if (quantity <= 0) continue
        const lineTotal = Math.round(quantity * item.unit_cost * 100) / 100
        remainingBudget -= quantity * item.unit_cost
        result.push({
          sku: item.item_sku,
          name: item.item_name,
          trend: item.trend,
          quantity,
          unit_cost: item.unit_cost,
          lead_time_days: item.lead_time_days,
          lineTotal
        })
      }
      return result
    })

    // Excluding a row deliberately does NOT re-run the fill into the freed budget,
    // so the remaining rows keep their quantities and do not shift under the user.
    const selected = computed(() => recommendations.value.filter(r => !excluded.value.has(r.sku)))

    const selectedTotal = computed(() =>
      Math.round(selected.value.reduce((sum, r) => sum + r.lineTotal, 0) * 100) / 100
    )
    const remaining = computed(() => Math.round((budget.value - selectedTotal.value) * 100) / 100)
    const longestLeadTime = computed(() =>
      selected.value.reduce((max, r) => Math.max(max, r.lead_time_days), 0)
    )

    const toggleItem = (sku) => {
      // Replace the Set so the ref triggers reactivity
      const next = new Set(excluded.value)
      if (next.has(sku)) next.delete(sku)
      else next.add(sku)
      excluded.value = next
    }

    const trendClass = (trend) => {
      const map = { increasing: 'success', stable: 'info', decreasing: 'danger' }
      return map[trend] || 'info'
    }

    const loadForecasts = async () => {
      try {
        loading.value = true
        error.value = null
        forecasts.value = await api.getDemandForecasts()
        // Start at ~50% of the max budget, snapped to the slider step of 50
        budget.value = Math.round(maxBudget.value / 2 / 50) * 50
      } catch (err) {
        error.value = 'Failed to load demand forecasts: ' + err.message
      } finally {
        loading.value = false
      }
    }

    const placeOrder = async () => {
      if (selected.value.length === 0 || submitting.value) return
      submitting.value = true
      submitError.value = null
      try {
        const payload = {
          items: selected.value.map(r => ({
            sku: r.sku,
            name: r.name,
            quantity: r.quantity,
            unit_cost: r.unit_cost,
            lead_time_days: r.lead_time_days
          })),
          budget: budget.value
        }
        confirmation.value = await api.createRestockingOrder(payload)
        excluded.value = new Set()
      } catch (err) {
        submitError.value = err.response?.data?.detail || err.message
      } finally {
        submitting.value = false
      }
    }

    onMounted(loadForecasts)

    return {
      t,
      currencySymbol,
      translateProductName,
      loading,
      error,
      budget,
      maxBudget,
      excluded,
      recommendations,
      selected,
      selectedTotal,
      remaining,
      longestLeadTime,
      submitting,
      submitError,
      confirmation,
      toggleItem,
      trendClass,
      placeOrder
    }
  }
}
</script>

<style scoped>
.budget-control {
  display: flex;
  align-items: center;
  gap: 1.5rem;
  padding: 0.5rem 0;
}

.budget-value {
  min-width: 100px;
  font-size: 1.5rem;
  font-weight: 600;
  color: #0f172a;
}

.budget-slider {
  flex: 1;
}

.confirmation-banner {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 1rem;
  padding: 0.75rem 1rem;
  background: #f0fdf4;
  border: 1px solid #bbf7d0;
  border-radius: 8px;
  color: #166534;
  font-weight: 500;
}

.confirmation-banner a {
  color: #166534;
  text-decoration: underline;
}

.place-order-btn {
  padding: 0.5rem 1rem;
  background: #0f172a;
  color: white;
  border: none;
  border-radius: 6px;
  font-weight: 500;
  cursor: pointer;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  cursor: not-allowed;
}

.col-check {
  width: 40px;
}

.empty-note {
  padding: 1.5rem;
  color: #64748b;
  font-size: 0.875rem;
}
</style>
