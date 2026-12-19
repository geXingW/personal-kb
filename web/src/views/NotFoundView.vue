<script setup>
import { useRouter } from 'vue-router'
import Icon from '../components/Icon.vue'

const router = useRouter()
</script>

<template>
  <div class="view">
    <div class="card empty" style="margin-top: 10vh">
      <div class="em-ico"><Icon name="search" :size="30" /></div>
      <h5>页面不存在</h5>
      <p>你访问的页面可能已被移除，或地址有误</p>
      <button class="btn primary" @click="router.push('/search')">回到智能检索</button>
    </div>
  </div>
</template>
