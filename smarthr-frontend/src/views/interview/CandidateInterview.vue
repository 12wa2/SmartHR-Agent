<template>
  <div class="candidate-interview">
    <div class="candidate-header">
      <h2>智能面试</h2>
      <div v-if="interviewInfo" class="header-info">
        <span>岗位：{{ interviewInfo.jobTitle }}</span>
        <span>候选人：{{ interviewInfo.candidateName }}</span>
      </div>
    </div>

    <div v-if="loading" class="loading-state">
      <el-icon class="is-loading"><Loading /></el-icon>
      <span>正在加载面试...</span>
    </div>

    <div v-else-if="error" class="error-state">
      <el-result icon="error" :title="error" sub-title="请联系HR获取新的面试链接">
      </el-result>
    </div>

    <div v-else class="interview-container">
      <el-card class="chat-card">
        <div ref="chatContainer" class="chat-messages">
          <div
            v-for="(msg, idx) in messages"
            :key="idx"
            :class="['message', msg.role === 'interviewer' ? 'interviewer' : 'candidate']"
          >
            <div class="message-avatar">
              <el-avatar :size="36" :icon="msg.role === 'interviewer' ? 'User' : 'ChatDotRound'" />
            </div>
            <div class="message-content">
              <div class="message-text">{{ msg.content }}</div>
              <div class="message-time">{{ msg.timestamp || '' }}</div>
            </div>
          </div>

          <div v-if="sending" class="message interviewer">
            <div class="message-avatar">
              <el-avatar :size="36" icon="User" />
            </div>
            <div class="message-content">
              <div class="message-text typing">AI 正在思考...</div>
            </div>
          </div>
        </div>

        <div class="chat-input">
          <el-input
            v-model="userAnswer"
            type="textarea"
            :rows="3"
            placeholder="请输入您的回答..."
            :disabled="sending || isComplete"
            @keydown.ctrl.enter="sendAnswer"
          />
          <div class="input-actions">
            <el-button
              type="primary"
              :loading="sending"
              :disabled="!userAnswer.trim() || isComplete"
              @click="sendAnswer"
            >
              发送回答
            </el-button>
            <el-button
              v-if="!isComplete"
              type="danger"
              @click="handleEndInterview"
            >
              结束面试
            </el-button>
          </div>
        </div>
      </el-card>

      <div v-if="isComplete && interviewResult" class="result-card">
        <el-result
          icon="success"
          title="面试已完成"
          :sub-title="`综合评分：${interviewResult.overallScore} | 建议：${interviewResult.recommendation}`"
        >
          <p class="result-summary">{{ interviewResult.summary }}</p>
        </el-result>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, nextTick } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Loading } from '@element-plus/icons-vue'
import { getCandidateInterview, candidateSendMessage, candidateEndInterview } from '@/api/interview'

const route = useRoute()
const token = route.params.token

const loading = ref(true)
const sending = ref(false)
const error = ref('')
const interviewInfo = ref(null)
const messages = ref([])
const userAnswer = ref('')
const isComplete = ref(false)
const interviewResult = ref(null)
const chatContainer = ref(null)

const scrollToBottom = () => {
  nextTick(() => {
    if (chatContainer.value) {
      chatContainer.value.scrollTop = chatContainer.value.scrollHeight
    }
  })
}

const loadInterview = async () => {
  try {
    const res = await getCandidateInterview(token)
    const data = res.data?.data || res.data
    interviewInfo.value = data
    isComplete.value = data.isComplete

    if (data.messages && data.messages.length) {
      messages.value = data.messages
    }
    if (data.currentQuestion && !isComplete.value) {
      messages.value.push({
        role: 'interviewer',
        content: data.currentQuestion,
      })
    }
    if (data.status === 'COMPLETED' && data.message) {
      ElMessage.info(data.message)
    }
    scrollToBottom()
  } catch (err) {
    const msg = err.response?.data?.message || '面试链接无效或已过期'
    error.value = msg
  } finally {
    loading.value = false
  }
}

const sendAnswer = async () => {
  const answer = userAnswer.value.trim()
  if (!answer || sending.value || isComplete.value) return

  messages.value.push({ role: 'candidate', content: answer })
  userAnswer.value = ''
  sending.value = true
  scrollToBottom()

  try {
    const res = await candidateSendMessage(token, { message: answer })
    const data = res.data?.data || res.data

    if (data.currentQuestion) {
      messages.value.push({ role: 'interviewer', content: data.currentQuestion })
    }
    if (data.isComplete) {
      isComplete.value = true
      if (data.status === 'COMPLETED' && !data.currentQuestion) {
        ElMessage.success('面试已结束')
      }
    }
    scrollToBottom()
  } catch (err) {
    const msg = err.response?.data?.message || '发送失败，请重试'
    ElMessage.error(msg)
    messages.value.pop()
    userAnswer.value = answer
  } finally {
    sending.value = false
  }
}

const handleEndInterview = async () => {
  try {
    await ElMessageBox.confirm('确定要结束面试吗？结束后将生成面试报告。', '提示', {
      type: 'warning',
      confirmButtonText: '确定结束',
      cancelButtonText: '继续面试',
    })
  } catch {
    return
  }

  sending.value = true
  try {
    const res = await candidateEndInterview(token)
    const data = res.data?.data || res.data
    isComplete.value = true
    interviewResult.value = data
    ElMessage.success(res.data?.message || '面试已结束')
  } catch (err) {
    const msg = err.response?.data?.message || '结束面试失败'
    ElMessage.error(msg)
  } finally {
    sending.value = false
  }
}

onMounted(() => {
  loadInterview()
})
</script>

<style scoped>
.candidate-interview {
  max-width: 900px;
  margin: 0 auto;
  padding: 20px;
  min-height: 100vh;
  background: #f5f7fa;
}

.candidate-header {
  text-align: center;
  margin-bottom: 20px;
}

.candidate-header h2 {
  margin-bottom: 8px;
}

.header-info {
  display: flex;
  justify-content: center;
  gap: 24px;
  color: #606266;
  font-size: 14px;
}

.loading-state,
.error-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 80px 0;
  color: #909399;
}

.loading-state .is-loading {
  font-size: 32px;
  margin-bottom: 12px;
}

.chat-card {
  margin-bottom: 20px;
}

.chat-messages {
  height: 450px;
  overflow-y: auto;
  padding: 10px;
}

.message {
  display: flex;
  margin-bottom: 16px;
  gap: 10px;
}

.message.interviewer {
  flex-direction: row;
}

.message.candidate {
  flex-direction: row-reverse;
}

.message-avatar {
  flex-shrink: 0;
}

.message-content {
  max-width: 70%;
}

.message.interviewer .message-content {
  text-align: left;
}

.message.candidate .message-content {
  text-align: right;
}

.message-text {
  display: inline-block;
  padding: 10px 14px;
  border-radius: 8px;
  line-height: 1.6;
  text-align: left;
  white-space: pre-wrap;
  word-break: break-word;
}

.message.interviewer .message-text {
  background: #f0f2f5;
  color: #303133;
}

.message.candidate .message-text {
  background: #409eff;
  color: #fff;
}

.message-time {
  font-size: 12px;
  color: #c0c4cc;
  margin-top: 4px;
}

.typing {
  color: #909399;
  font-style: italic;
}

.chat-input {
  border-top: 1px solid #ebeef5;
  padding-top: 12px;
}

.input-actions {
  display: flex;
  gap: 10px;
  margin-top: 10px;
  justify-content: flex-end;
}

.result-card {
  margin-top: 20px;
}

.result-summary {
  color: #606266;
  line-height: 1.8;
  text-align: left;
  padding: 0 20px;
}
</style>
