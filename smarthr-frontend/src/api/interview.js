import api from './index'

export function getInterviewSessions(params) {
  return api.get('/interview/sessions', { params })
}

export function createInterviewSession(data) {
  return api.post('/interview/sessions', data)
}

export function getInterviewSession(id) {
  return api.get(`/interview/sessions/${id}`)
}

export function sendInterviewMessage(sessionId, data) {
  return api.post(`/interview/sessions/${sessionId}/message`, data)
}

export function endInterview(sessionId) {
  return api.post(`/interview/sessions/${sessionId}/end`)
}

export function getInterviewReport(sessionId) {
  return api.get(`/interview/sessions/${sessionId}/report`)
}

export function getInterviewResume(sessionId) {
  return api.post(`/interview/sessions/${sessionId}/resume`)
}

export function getReportsCount() {
  return api.get('/interview/reports/stats/count')
}

// ---- 候选人面试入口 ----

export function createInvitation(data) {
  return api.post('/interview/invitations', data)
}

export function listInvitations() {
  return api.get('/interview/invitations')
}

export function getCandidateInterview(token) {
  return api.get(`/candidate/${token}`)
}

export function candidateSendMessage(token, data) {
  return api.post(`/candidate/${token}/message`, data)
}

export function candidateEndInterview(token) {
  return api.post(`/candidate/${token}/end`)
}

export function getCandidateProfile(resumeId) {
  return api.get(`/interview/candidates/${resumeId}/profile`)
}
