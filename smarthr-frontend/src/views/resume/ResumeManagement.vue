<template>
  <AppLayout>
    <div class="page-content">
      <div class="page-header">
        <h2>简历管理</h2>
        <el-button type="primary" @click="showUploadDialog = true">
          <el-icon><Upload /></el-icon> 上传简历
        </el-button>
      </div>

      <el-card style="width: 100%">
        <el-table :data="resumes" v-loading="loading" style="width: 100%" table-layout="auto">
          <el-table-column type="index" label="#" width="60" />
          <el-table-column prop="candidateName" label="候选人" min-width="120" />
          <el-table-column prop="jobId" label="应聘岗位" min-width="120">
            <template #default="{ row }">
              <span v-if="getJobTitle(row.jobId)">{{ getJobTitle(row.jobId) }}</span>
              <span v-else-if="row.jobId">岗位 #{{ row.jobId }}</span>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column prop="matchScore" label="匹配度" min-width="120">
            <template #default="{ row }">
              <el-tag v-if="row.matchScore" :type="getMatchType(row.matchScore)">{{ row.matchScore }}%</el-tag>
              <el-tag v-else type="info">-</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="status" label="状态" min-width="100">
            <template #default="{ row }">
              <el-tag :type="getStatusType(row.status)" size="small">{{ row.status || '未解析' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="createdAt" label="上传时间" min-width="150" :formatter="formatDate" />
          <el-table-column label="操作" width="300" fixed="right">
            <template #default="{ row }">
              <div class="action-buttons">
                <el-button size="small" @click="viewMatch(row)">匹配</el-button>
                <el-button size="small" type="primary" @click="startInterview(row)">面试</el-button>
                <el-button size="small" type="success" plain @click="generateInvitation(row)">面试链接</el-button>
                <el-button size="small" type="warning" plain @click="viewProfile(row)">画像</el-button>
                <el-button size="small" type="danger" plain @click="removeResume(row)">删除</el-button>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </el-card>

      <el-dialog v-model="showUploadDialog" title="上传简历" width="500px">
        <el-form ref="uploadFormRef" :model="uploadForm" label-width="100px">
          <el-form-item label="候选人姓名" prop="candidateName">
            <el-input v-model="uploadForm.candidateName" placeholder="请输入候选人姓名" />
          </el-form-item>
          <el-form-item label="应聘岗位" prop="jobId">
            <el-select v-model="uploadForm.jobId" placeholder="选择应聘岗位" style="width: 100%">
              <el-option label="暂不选择" :value="null" />
              <el-option v-for="job in jobOptions" :key="job.id" :label="job.title" :value="job.id" />
            </el-select>
          </el-form-item>
          <el-form-item label="简历文件">
            <el-upload
              ref="uploadRef"
              drag
              :auto-upload="false"
              :limit="1"
              accept=".pdf,.doc,.docx"
              :on-change="handleFileChange"
            >
              <el-icon><UploadFilled /></el-icon>
              <div>将文件拖到此处，或<em>点击上传</em></div>
              <template #tip>
                <div class="el-upload__tip">支持 PDF、Word 格式，最大 5MB</div>
              </template>
            </el-upload>
          </el-form-item>
        </el-form>
        <template #footer>
          <el-button @click="showUploadDialog = false">取消</el-button>
          <el-button type="primary" @click="uploadResume" :loading="uploading">上传</el-button>
        </template>
      </el-dialog>

      <el-dialog v-model="showMatchDialog" title="匹配详情" width="760px">
        <div v-if="matchResult">
          <el-progress :percentage="Math.round(matchResult.matchScore || 0)" :color="getMatchColor(matchResult.matchScore)" />
          <p v-if="matchResult.summary" class="match-summary">{{ matchResult.summary }}</p>
          <el-divider />
          <h4>技能命中</h4>
          <div v-if="matchResult.matchedSkills && matchResult.matchedSkills.length" class="tag-list">
            <el-tag v-for="skill in matchResult.matchedSkills" :key="skill" type="success" effect="plain">
              {{ skill }}
            </el-tag>
          </div>
          <p v-else>暂无技能命中</p>
          <h4>技能缺口</h4>
          <div v-if="matchResult.missingSkills && matchResult.missingSkills.length" class="tag-list">
            <el-tag v-for="skill in matchResult.missingSkills" :key="skill" type="warning" effect="plain">
              {{ skill }}
            </el-tag>
          </div>
          <p v-else>暂无明显技能缺口</p>
          <h4>匹配要点</h4>
          <ul v-if="matchResult.matchingPoints && matchResult.matchingPoints.length">
            <li v-for="(point, idx) in matchResult.matchingPoints" :key="idx">
              <b>{{ point['技能'] || point.skill }}</b>
              <el-tag size="small" :type="getLevelType(point['等级'] || point.level)">{{ point['等级'] || point.level }}</el-tag>
              — {{ point['详情'] || point.details }}
            </li>
          </ul>
          <p v-else>暂无匹配要点</p>
          <h4>风险要点</h4>
          <ul v-if="matchResult.riskPoints && matchResult.riskPoints.length">
            <li v-for="(risk, idx) in matchResult.riskPoints" :key="idx">
              <b>{{ risk['技能'] || risk.skill }}</b>
              <el-tag size="small" :type="getLevelType(risk['等级'] || risk.level)">{{ risk['等级'] || risk.level }}</el-tag>
              — {{ risk['详情'] || risk.details }}
            </li>
          </ul>
          <p v-else>暂无风险要点</p>
          <h4>证据来源</h4>
          <div v-if="matchResult.evidence && matchResult.evidence.length" class="evidence-list">
            <div v-for="item in matchResult.evidence" :key="item.chunkId" class="evidence-item">
              <div class="evidence-head">
                <el-tag size="small">{{ sourceTypeText(item.sourceType) }}</el-tag>
                <strong>{{ item.title || item.sourceId || '未命名来源' }}</strong>
                <span>{{ Math.round((item.score || 0) * 100) }}%</span>
              </div>
              <p>{{ item.highlight || item.text }}</p>
            </div>
          </div>
          <p v-else>暂无证据来源</p>
        </div>
      </el-dialog>
    <el-dialog v-model="showInvitationDialog" title="面试邀请链接" width="550px">
      <p style="margin-bottom: 12px;">已为 <strong>{{ invitationCandidate }}</strong> 生成面试链接，请将以下链接发送给候选人：</p>
      <el-input v-model="invitationUrl" readonly>
        <template #append>
          <el-button @click="copyInvitationUrl">复制链接</el-button>
        </template>
      </el-input>
      <p style="margin-top: 12px; color: #909399; font-size: 13px;">
        候选人打开链接即可独立完成 AI 面试，面试结束后您可在面试报告中查看结果。
      </p>
    </el-dialog>

    <el-dialog v-model="showProfileDialog" :title="profileCandidateName + ' - 历史画像'" width="820px">
      <div v-loading="profileLoading">
        <template v-if="profileData && profileData.totalInterviews > 0">
          <el-row :gutter="16" style="margin-bottom: 20px;">
            <el-col :span="6">
              <el-card shadow="hover" class="stat-card">
                <div class="stat-value">{{ profileData.totalInterviews }}</div>
                <div class="stat-label">面试次数</div>
              </el-card>
            </el-col>
            <el-col :span="6">
              <el-card shadow="hover" class="stat-card">
                <div class="stat-value">{{ profileData.avgOverallScore }}</div>
                <div class="stat-label">平均综合评分</div>
              </el-card>
            </el-col>
            <el-col :span="6">
              <el-card shadow="hover" class="stat-card">
                <div class="stat-value">{{ profileData.avgSkillScore }}</div>
                <div class="stat-label">平均技能评分</div>
              </el-card>
            </el-col>
            <el-col :span="6">
              <el-card shadow="hover" class="stat-card">
                <div class="stat-value">
                  <el-tag :type="trendTagType(profileData.scoreTrend)" size="default">
                    {{ trendText(profileData.scoreTrend) }}
                  </el-tag>
                </div>
                <div class="stat-label">评分趋势</div>
                <div class="stat-sub">{{ profileData.firstScore }} → {{ profileData.latestScore }}</div>
              </el-card>
            </el-col>
          </el-row>

          <div v-if="profileData.recurringStrengths && profileData.recurringStrengths.length" style="margin-bottom: 16px;">
            <h4>反复体现的优势</h4>
            <div class="tag-list">
              <el-tag v-for="s in profileData.recurringStrengths" :key="s" type="success" effect="plain">{{ s }}</el-tag>
            </div>
          </div>

          <div v-if="profileData.recurringConcerns && profileData.recurringConcerns.length" style="margin-bottom: 16px;">
            <h4>反复暴露的不足</h4>
            <div class="tag-list">
              <el-tag v-for="c in profileData.recurringConcerns" :key="c" type="danger" effect="plain">{{ c }}</el-tag>
            </div>
          </div>

          <div v-if="profileData.skillWeaknesses && profileData.skillWeaknesses.length" style="margin-bottom: 16px;">
            <h4>薄弱技能维度（历次均分 &lt; 70）</h4>
            <div v-for="w in profileData.skillWeaknesses" :key="w.skill" class="weakness-item">
              <span class="weakness-label">{{ w.skill }}</span>
              <el-progress :percentage="w.avgScore" color="#f56c6c" :stroke-width="14" style="flex: 1; margin-left: 12px;" />
            </div>
          </div>

          <h4>历史面试记录</h4>
          <el-table :data="profileData.interviews" style="width: 100%" size="small">
            <el-table-column type="index" label="#" width="50" />
            <el-table-column prop="job_title" label="岗位" min-width="120" />
            <el-table-column prop="overall_score" label="综合" width="70">
              <template #default="{ row }">
                <el-tag :type="scoreTagType(row.overall_score)" size="small">{{ row.overall_score }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="skill_score" label="技能" width="65" />
            <el-table-column prop="behavior_score" label="行为" width="65" />
            <el-table-column prop="recommendation" label="建议" width="100">
              <template #default="{ row }">
                <el-tag :type="recommendationType(row.recommendation)" size="small">{{ recommendationText(row.recommendation) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="summary" label="摘要" min-width="200" show-overflow-tooltip />
          </el-table>
        </template>
        <el-empty v-else-if="!profileLoading" description="该候选人暂无历史面试记录" />
      </div>
    </el-dialog>
    </div>
  </AppLayout>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import AppLayout from '@/components/common/AppLayout.vue'
import { getResumes, uploadResume as apiUploadResume, matchResume, deleteResume as apiDeleteResume } from '@/api/resume'
import { getJobs } from '@/api/job'
import { createInvitation, getCandidateProfile } from '@/api/interview'
import { useAuthStore } from '@/stores/auth'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Upload, UploadFilled } from '@element-plus/icons-vue'
import dayjs from 'dayjs'

const authStore = useAuthStore()

const router = useRouter()
const loading = ref(false)
const resumes = ref([])
const jobOptions = ref([])
const jobMap = ref({})
const showUploadDialog = ref(false)
const showMatchDialog = ref(false)
const uploading = ref(false)
const uploadRef = ref()
const uploadFormRef = ref()
const selectedFile = ref(null)
const matchResult = ref(null)

const uploadForm = reactive({
  candidateName: '',
  jobId: null
})

const formatDate = (row) => row.createdAt ? dayjs(row.createdAt).format('YYYY-MM-DD') : '-'

const getMatchType = (score) => {
  if (!score) return 'info'
  if (score >= 80) return 'success'
  if (score >= 60) return 'warning'
  return 'danger'
}

const getMatchColor = (score) => {
  if (score >= 80) return '#67c23a'
  if (score >= 60) return '#e6a23c'
  return '#f56c6c'
}

const getLevelType = (level) => {
  if (!level) return 'info'
  const l = String(level).toLowerCase()
  if (l === '高' || l === 'high') return 'danger'
  if (l === '中' || l === 'medium') return 'warning'
  return 'info'
}

const sourceTypeText = (type) => {
  const map = {
    job: '岗位',
    resume: '简历',
    knowledge: '知识库',
    interview: '面试'
  }
  return map[type] || type || '来源'
}

const getStatusType = (status) => {
  if (status === 'PARSED') return 'success'
  if (status === 'MATCHED') return 'warning'
  return 'info'
}

const handleFileChange = (file) => {
  selectedFile.value = file.raw
}

const uploadResume = async () => {
  if (!selectedFile.value) {
    ElMessage.warning('请选择文件')
    return
  }
  uploading.value = true
  try {
    const userCompanyId = authStore.user?.companyId || 1
    await apiUploadResume(selectedFile.value, uploadForm.jobId, uploadForm.candidateName, userCompanyId)
    ElMessage.success('简历上传成功')
    showUploadDialog.value = false
    uploadForm.candidateName = ''
    uploadForm.jobId = null
    selectedFile.value = null
    fetchResumes()
  } catch (error) {
    ElMessage.error('上传失败')
  } finally {
    uploading.value = false
  }
}

const viewMatch = async (row) => {
  if (!row.jobId) {
    ElMessage.warning('该简历未关联岗位，无法进行匹配')
    return
  }
  try {
    const res = await matchResume(row.id, row.jobId)
    matchResult.value = res
    row.matchScore = Math.round(res.matchScore || 0)
    row.status = 'MATCHED'
    showMatchDialog.value = true
  } catch (error) {
    ElMessage.error('匹配失败')
  }
}

const formatPoint = (point) => {
  if (typeof point === 'string') return point
  if (point && typeof point === 'object') {
    return point.description || point.point || point.text || JSON.stringify(point)
  }
  return ''
}

const showInvitationDialog = ref(false)
const invitationUrl = ref('')
const invitationCandidate = ref('')

const showProfileDialog = ref(false)
const profileData = ref(null)
const profileLoading = ref(false)
const profileCandidateName = ref('')

const generateInvitation = async (row) => {
  if (!row.jobId) {
    ElMessage.warning('该简历未关联岗位，请先选择岗位')
    return
  }
  try {
    ElMessage.info('正在生成面试链接...')
    const res = await createInvitation({ jobId: row.jobId, resumeId: row.id })
    const data = res.data?.data || res.data
    const baseUrl = window.location.origin
    invitationUrl.value = `${baseUrl}/candidate/${data.token}`
    invitationCandidate.value = data.candidateName || row.candidateName || '候选人'
    showInvitationDialog.value = true
  } catch (error) {
    const msg = error.response?.data?.message || '生成面试链接失败'
    ElMessage.error(msg)
  }
}

const copyInvitationUrl = () => {
  navigator.clipboard.writeText(invitationUrl.value).then(() => {
    ElMessage.success('链接已复制到剪贴板')
  }).catch(() => {
    ElMessage.warning('复制失败，请手动复制')
  })
}

const viewProfile = async (row) => {
  showProfileDialog.value = true
  profileLoading.value = true
  profileData.value = null
  profileCandidateName.value = row.candidateName || '候选人'
  try {
    const res = await getCandidateProfile(row.id)
    profileData.value = res.data?.data || res.data
  } catch (error) {
    ElMessage.error('获取画像失败')
  } finally {
    profileLoading.value = false
  }
}

const trendText = (trend) => {
  if (trend === 'improving') return '上升'
  if (trend === 'declining') return '下降'
  return '稳定'
}

const trendTagType = (trend) => {
  if (trend === 'improving') return 'success'
  if (trend === 'declining') return 'danger'
  return 'info'
}

const scoreTagType = (score) => {
  if (score >= 80) return 'success'
  if (score >= 60) return 'warning'
  return 'danger'
}

const recommendationType = (rec) => {
  if (rec === 'STRONG_HIRE') return 'success'
  if (rec === 'HIRE') return ''
  if (rec === 'WEAK_NO_HIRE') return 'warning'
  if (rec === 'NO_HIRE') return 'danger'
  return 'info'
}

const recommendationText = (rec) => {
  const map = { STRONG_HIRE: '强烈推荐', HIRE: '推荐', WEAK_NO_HIRE: '不太推荐', NO_HIRE: '不推荐' }
  return map[rec] || rec || '-'
}

const startInterview = (row) => {
  if (!row.jobId) {
    ElMessage.warning('该简历未关联岗位，请先选择岗位后再开始面试')
    return
  }
  router.push(`/interview?resumeId=${row.id}&jobId=${row.jobId}`)
}

const removeResume = async (row) => {
  try {
    await ElMessageBox.confirm(`删除此简历？`, '确认删除', { type: 'warning' })
    await apiDeleteResume(row.id)
    ElMessage.success('简历已删除')
    fetchResumes()
  } catch (error) {
    if (error !== 'cancel') ElMessage.error('删除失败')
  }
}

const fetchResumes = async () => {
  loading.value = true
  try {
    const res = await getResumes({ page: 0, size: 20 })
    resumes.value = res?.content || res || []
  } catch (error) {
    console.error(error)
  } finally {
    loading.value = false
  }
}

const fetchJobs = async () => {
  try {
    const res = await getJobs({ page: 0, size: 100 })
    jobOptions.value = res?.content || res || []
    // Build jobMap for quick lookup
    jobOptions.value.forEach(job => {
      jobMap.value[job.id] = job.title
    })
  } catch (error) {
    console.error(error)
  }
}

const getJobTitle = (jobId) => {
  return jobMap.value[jobId] || null
}

onMounted(() => {
  fetchResumes()
  fetchJobs()
})
</script>

<style scoped>
.page-content {
  width: 100%;
  box-sizing: border-box;
}

.page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
}

.action-buttons {
  display: flex;
  gap: 6px;
  flex-wrap: nowrap;
}

.match-summary {
  margin: 12px 0 0;
  color: #606266;
  line-height: 1.6;
}

.tag-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.evidence-list {
  display: grid;
  gap: 10px;
}

.evidence-item {
  padding: 10px 12px;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  background: #fafafa;
}

.evidence-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
  font-size: 13px;
}

.evidence-head strong {
  flex: 1;
  min-width: 0;
  color: #303133;
}

.evidence-head span {
  color: #909399;
}

.evidence-item p {
  margin: 0;
  color: #606266;
  font-size: 13px;
  line-height: 1.6;
  word-break: break-word;
}

.stat-card {
  text-align: center;
  padding: 8px 0;
}
.stat-value {
  font-size: 26px;
  font-weight: bold;
  color: #303133;
}
.stat-label {
  font-size: 13px;
  color: #909399;
  margin-top: 4px;
}
.stat-sub {
  font-size: 12px;
  color: #c0c4cc;
  margin-top: 2px;
}
.weakness-item {
  display: flex;
  align-items: center;
  margin-bottom: 8px;
}
.weakness-label {
  min-width: 100px;
  font-size: 13px;
  color: #606266;
}
</style>
