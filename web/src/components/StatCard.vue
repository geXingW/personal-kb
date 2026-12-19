<script setup>
/* 统计卡：图标色块 + 数值 + 标签 + 可选趋势（正 up / 负 down） */
import { computed } from 'vue'
import Icon from './Icon.vue'

const props = defineProps({
  icon: { type: String, required: true },
  color: { type: String, default: 'c1' }, // c1-c4，对应 base.css .stat-ico.c1~c4
  value: { type: [Number, String], default: 0 },
  label: { type: String, required: true },
  trend: { type: Number, default: null }, // null / 0 不显示趋势
  trendLabel: { type: String, default: '' } // 趋势后缀，如 '%'、' 篇'
})

const showTrend = computed(() => props.trend != null && Number(props.trend) !== 0)
const trendDir = computed(() => (Number(props.trend) > 0 ? 'up' : 'down'))
const trendText = computed(() => Math.abs(Number(props.trend)) + props.trendLabel)
</script>

<template>
  <div class="card stat-card">
    <div class="stat-ico" :class="color"><Icon :name="icon" :size="20" /></div>
    <div>
      <div class="stat-num">{{ value }}</div>
      <div class="stat-label">
        {{ label
        }}<span v-if="showTrend" class="stat-trend" :class="trendDir">
          <Icon :name="trendDir === 'up' ? 'arrow-up' : 'arrow-dn'" :size="10" />{{ trendText }}</span>
      </div>
    </div>
  </div>
</template>
