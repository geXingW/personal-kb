<script setup>
/* 勋章卡：稀有度四档（bronze/silver/purple/gold）+ 分类 emoji + 解锁态 */
import { computed } from 'vue'

const props = defineProps({
  medal: {
    type: Object,
    required: true
    // { name, rarity: 'bronze'|'silver'|'purple'|'gold', category, condition, unlocked }
  }
})

/* rarity -> 卡片渐变类 / 稀有度角标类 / 中文标签 */
const RARITY = {
  bronze: { card: 'm-common', tag: 'common', label: '铜' },
  silver: { card: 'm-rare', tag: 'rare', label: '银' },
  purple: { card: 'm-epic', tag: 'epic', label: '紫' },
  gold: { card: 'm-gold', tag: 'gold', label: '金' }
}
const meta = computed(() => RARITY[props.medal?.rarity] || RARITY.bronze)
const unlocked = computed(() => !!props.medal?.unlocked)

/* 分类 -> emoji（中英文关键词均匹配，兜底 🏅） */
const CAT_EMOJI = [
  [/隐藏|彩蛋|hidden|secret|easter/i, '🎁'],
  [/沉淀|入库|sediment|deposit|writing/i, '🌱'],
  [/共享|贡献|分享|share|contribut/i, '🤝'],
  [/影响|人气|impact|influence|like/i, '🔥'],
  [/协作|极客|合作|项目|collab|geek|project/i, '🚩'],
  [/勤奋|连续|打卡|diligent|streak|active/i, '📅']
]
const emoji = computed(() => {
  const cat = String(props.medal?.category ?? '')
  for (const [re, e] of CAT_EMOJI) if (re.test(cat)) return e
  return '🏅'
})
</script>

<template>
  <div class="card medal" :class="[meta.card, { locked: !unlocked }]">
    <div class="md-face">{{ emoji }}</div>
    <div style="min-width:0">
      <div class="md-name">
        <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ medal.name }}</span>
        <span class="rar-tag" :class="meta.tag">{{ meta.label }}</span>
      </div>
      <div class="md-cond">{{ medal.condition }}</div>
    </div>
  </div>
</template>
