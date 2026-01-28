<template>
  <el-dialog
    v-model="visible"
    title="PDF 处理进度"
    width="600px"
    :close-on-click-modal="false"
    :close-on-press-escape="false"
    :show-close="canClose"
  >
    <div class="progress-content">
      <!-- 文档信息 -->
      <div class="doc-info">
        <el-icon class="doc-icon"><Document /></el-icon>
        <div class="doc-details">
          <div class="doc-name">{{ documentName }}</div>
          <div class="doc-status" :class="statusClass">
            {{ statusText }}
          </div>
        </div>
      </div>

      <!-- 进度条 -->
      <div class="progress-section">
        <el-progress
          :percentage="progress"
          :status="progressStatus"
          :stroke-width="12"
          :show-text="true"
        >
          <template #default="{ percentage }">
            <span class="progress-text">{{ percentage }}%</span>
          </template>
        </el-progress>
      </div>

      <!-- 当前步骤信息 -->
      <div v-if="currentStep" class="step-info">
        <div class="step-label">当前步骤：</div>
        <div class="step-content">{{ currentStep }}</div>
      </div>

      <!-- 处理消息 -->
      <div class="message-box">
        <el-icon v-if="status === 'processing'" class="loading-icon">
          <Loading />
        </el-icon>
        <el-icon v-else-if="status === 'completed'" class="success-icon">
          <CircleCheck />
        </el-icon>
        <el-icon v-else-if="status === 'error'" class="error-icon">
          <CircleClose />
        </el-icon>
        <span class="message-text">{{ message }}</span>
      </div>

      <!-- 耗时信息 -->
      <div v-if="elapsedTime" class="time-info">
        <el-icon><Timer /></el-icon>
        <span>已用时间: {{ elapsedTime }}</span>
      </div>
    </div>

    <template #footer>
      <el-button v-if="canClose" @click="handleClose">
        {{ status === 'completed' ? '完成' : '关闭' }}
      </el-button>
      <el-button v-if="status === 'processing'" type="info" disabled>
        <el-icon class="is-loading"><Loading /></el-icon>
        处理中...
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, computed, watch, onUnmounted } from 'vue'
import { Document, Loading, CircleCheck, CircleClose, Timer } from '@element-plus/icons-vue'

const props = defineProps({
  modelValue: {
    type: Boolean,
    default: false
  },
  taskId: {
    type: String,
    required: true
  },
  documentName: {
    type: String,
    required: true
  },
  apiBaseUrl: {
    type: String,
    default: ''
  }
})

const emit = defineEmits(['update:modelValue', 'completed', 'error'])

const visible = ref(props.modelValue)
const status = ref('processing')  // processing | completed | error
const progress = ref(0)
const message = ref('正在准备处理...')
const currentStep = ref('')
const startTime = ref(null)
const elapsedTime = ref('')

let eventSource = null
let timeInterval = null

// 计算属性
const statusText = computed(() => {
  switch (status.value) {
    case 'processing':
      return '处理中...'
    case 'completed':
      return '处理完成 ✓'
    case 'error':
      return '处理失败 ✗'
    default:
      return ''
  }
})

const statusClass = computed(() => {
  return `status-${status.value}`
})

const progressStatus = computed(() => {
  if (status.value === 'error') return 'exception'
  if (status.value === 'completed') return 'success'
  return undefined
})

const canClose = computed(() => {
  return status.value === 'completed' || status.value === 'error'
})

// 监听 modelValue 变化
watch(() => props.modelValue, (newVal) => {
  visible.value = newVal
  if (newVal && props.taskId) {
    startProgressTracking()
  }
})

watch(visible, (newVal) => {
  emit('update:modelValue', newVal)
  if (!newVal) {
    stopProgressTracking()
  }
})

// 开始进度跟踪
const startProgressTracking = () => {
  console.log('开始跟踪进度:', props.taskId)
  
  startTime.value = Date.now()
  updateElapsedTime()
  
  // 启动定时器更新耗时
  timeInterval = setInterval(updateElapsedTime, 1000)
  
  // 创建 EventSource 连接
  const url = `${props.apiBaseUrl}/api/knowledge/progress/${props.taskId}`
  eventSource = new EventSource(url)
  
  eventSource.addEventListener('progress', (event) => {
    try {
      const data = JSON.parse(event.data)
      console.log('收到进度更新:', data)
      
      status.value = data.status || 'processing'
      progress.value = data.progress || 0
      message.value = data.message || ''
      currentStep.value = data.current_step || ''
      
      // 如果完成
      if (data.status === 'completed') {
        handleCompleted()
      } else if (data.status === 'error') {
        handleError(data.message)
      }
    } catch (error) {
      console.error('解析进度数据失败:', error)
    }
  })
  
  eventSource.addEventListener('error', (event) => {
    console.error('SSE 连接错误:', event)
    try {
      const data = JSON.parse(event.data || '{}')
      if (data.error) {
        handleError(data.error)
      }
    } catch (e) {
      // 如果不是 JSON 错误，可能是网络错误
      if (status.value !== 'completed' && status.value !== 'error') {
        handleError('连接中断，请检查网络')
      }
    }
  })
  
  eventSource.onerror = (error) => {
    console.error('EventSource 错误:', error)
    if (status.value !== 'completed' && status.value !== 'error') {
      stopProgressTracking()
    }
  }
}

// 停止进度跟踪
const stopProgressTracking = () => {
  if (eventSource) {
    eventSource.close()
    eventSource = null
  }
  if (timeInterval) {
    clearInterval(timeInterval)
    timeInterval = null
  }
}

// 更新耗时
const updateElapsedTime = () => {
  if (startTime.value) {
    const elapsed = Date.now() - startTime.value
    const seconds = Math.floor(elapsed / 1000)
    const minutes = Math.floor(seconds / 60)
    const remainingSeconds = seconds % 60
    
    if (minutes > 0) {
      elapsedTime.value = `${minutes} 分 ${remainingSeconds} 秒`
    } else {
      elapsedTime.value = `${seconds} 秒`
    }
  }
}

// 处理完成
const handleCompleted = () => {
  stopProgressTracking()
  emit('completed')
}

// 处理错误
const handleError = (errorMessage) => {
  status.value = 'error'
  message.value = errorMessage || '处理失败'
  stopProgressTracking()
  emit('error', errorMessage)
}

// 关闭对话框
const handleClose = () => {
  visible.value = false
  stopProgressTracking()
}

// 组件卸载时清理
onUnmounted(() => {
  stopProgressTracking()
})

// 暴露方法供父组件调用
defineExpose({
  startProgressTracking,
  stopProgressTracking
})
</script>

<style scoped>
.progress-content {
  padding: 20px 0;
}

.doc-info {
  display: flex;
  align-items: center;
  gap: 15px;
  padding: 20px;
  background: linear-gradient(135deg, #f5f7fa 0%, #e6f7ff 100%);
  border-radius: 12px;
  margin-bottom: 30px;
}

.doc-icon {
  font-size: 48px;
  color: #409eff;
}

.doc-details {
  flex: 1;
}

.doc-name {
  font-size: 18px;
  font-weight: 600;
  color: #303133;
  margin-bottom: 8px;
}

.doc-status {
  font-size: 14px;
  font-weight: 500;
}

.status-processing {
  color: #409eff;
}

.status-completed {
  color: #67c23a;
}

.status-error {
  color: #f56c6c;
}

.progress-section {
  margin: 30px 0;
}

.progress-text {
  font-size: 14px;
  font-weight: 600;
}

.step-info {
  padding: 15px;
  background: #f5f7fa;
  border-radius: 8px;
  margin: 20px 0;
  border-left: 4px solid #409eff;
}

.step-label {
  font-size: 12px;
  color: #909399;
  margin-bottom: 5px;
}

.step-content {
  font-size: 14px;
  color: #606266;
  font-weight: 500;
}

.message-box {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 15px;
  background: white;
  border-radius: 8px;
  border: 1px solid #e4e7ed;
  margin: 20px 0;
}

.loading-icon {
  font-size: 20px;
  color: #409eff;
  animation: rotate 1.5s linear infinite;
}

@keyframes rotate {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

.success-icon {
  font-size: 20px;
  color: #67c23a;
}

.error-icon {
  font-size: 20px;
  color: #f56c6c;
}

.message-text {
  flex: 1;
  font-size: 14px;
  color: #606266;
}

.time-info {
  display: flex;
  align-items: center;
  gap: 8px;
  justify-content: center;
  font-size: 13px;
  color: #909399;
  padding-top: 15px;
  border-top: 1px solid #e4e7ed;
}

.time-info .el-icon {
  font-size: 16px;
}

/* 对话框底部按钮 */
:deep(.el-dialog__footer) {
  padding: 20px;
  border-top: 1px solid #e4e7ed;
}

:deep(.is-loading) {
  animation: rotate 1.5s linear infinite;
}
</style>

