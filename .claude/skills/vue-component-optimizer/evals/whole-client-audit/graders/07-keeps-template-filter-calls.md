---
type: llm
focus: trace
weight: 1
---

The five items include the template calls that re-filter a list on every render (for example getForecastsByTrend called 12 times in Demand.vue, or getOrdersByStatus in Orders.vue) rather than dismissing all template method calls as cheap formatters
