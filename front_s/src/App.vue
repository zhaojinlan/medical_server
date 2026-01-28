<template>
  <div class="knowledge-system">
    <!-- 顶部导航栏 -->
    <div class="top-nav">
      <div class="nav-title">
        <el-icon><Connection /></el-icon>
        医疗知识图谱管理系统
      </div>
      <div class="nav-info">
        <el-tag type="success">MCP服务端</el-tag>
      </div>
    </div>

    <!-- 知识图谱构建视图 -->
    <div class="main-view">
      <KnowledgeConstruction />
    </div>
  </div>
</template>

<script setup>
import { Connection } from '@element-plus/icons-vue'
import KnowledgeConstruction from './components/KnowledgeConstruction.vue'
</script>

<style scoped>
.knowledge-system {
  height: 100vh;
  display: flex;
  flex-direction: column;
  background: #f5f7fa;
}

.top-nav {
  height: 60px;
  background: white;
  border-bottom: 1px solid #e4e7ed;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px;
  box-shadow: 0 2px 4px rgba(0, 0, 0, 0.05);
}

.nav-title {
  font-size: 20px;
  font-weight: 600;
  color: #303133;
  display: flex;
  align-items: center;
  gap: 10px;
}

.nav-info {
  display: flex;
  gap: 10px;
}

.main-view {
  flex: 1;
  overflow: hidden;
}
</style>

<style>
* {
  margin: 0;
  padding: 0;
  box-sizing: border-box;
}

body {
  font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
}

#app {
  height: 100vh;
}
</style>

