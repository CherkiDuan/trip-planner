<!-- 模板部分使用 Ant Design Vue 的组件 -->
<template>
  <div class="home-container">
    <!-- 背景装饰 -->
    <div class="bg-decoration">
      <div class="circle circle-1"></div>
      <div class="circle circle-2"></div>
      <div class="circle circle-3"></div>
    </div>

    <!-- 页面标题 -->
    <div class="page-header">
      <div class="icon-wrapper">
        <span class="icon">✈️</span>
      </div>
      <h1 class="page-title">智能旅行助手</h1>
      <p class="page-subtitle">基于AI的个性化旅行规划,让每一次出行都完美无忧</p>
    </div>

    <a-card class="knowledge-card" :bordered="false">
      <div class="knowledge-header">
        <div>
          <div class="section-header knowledge-title-row">
            <span class="section-icon">📚</span>
            <span class="section-title">旅行知识库</span>
          </div>
          <p class="knowledge-desc">
            上传 .txt 或 .md 文件,系统会进行 MD5 去重并写入 {{ knowledgeProviderLabel }} 知识库。
          </p>
          <p class="knowledge-provider">当前向量库: {{ knowledgeProviderLabel }}</p>
        </div>
        <a-button :loading="knowledgeLoading" @click="loadKnowledgeFiles">刷新列表</a-button>
      </div>

      <div class="knowledge-upload">
        <a-select
          v-model:value="knowledgeProvider"
          class="knowledge-provider-select"
          @change="handleKnowledgeProviderChange"
        >
          <a-select-option value="chroma">Chroma</a-select-option>
          <a-select-option value="milvus">Milvus</a-select-option>
        </a-select>
        <input
          class="knowledge-file-input"
          type="file"
          accept=".txt,.md"
          @change="handleKnowledgeFileChange"
        />
        <a-button
          type="primary"
          :loading="uploadLoading"
          :disabled="!selectedKnowledgeFile"
          @click="handleUploadKnowledgeFile"
        >
          上传并入库
        </a-button>
      </div>

      <a-alert
        v-if="knowledgeStatus"
        class="knowledge-status"
        :message="knowledgeStatus"
        :type="knowledgeStatusType"
        show-icon
      />

      <div class="knowledge-list">
        <div v-if="knowledgeFiles.length === 0" class="knowledge-empty">
          暂无已入库文件
        </div>
        <div v-for="file in knowledgeFiles" :key="file.file_id" class="knowledge-item">
          <div class="knowledge-file-main">
            <strong>{{ file.filename }}</strong>
            <span>{{ file.chunk_count }} 个文本块 · {{ formatFileSize(file.file_size) }}</span>
            <small>MD5: {{ file.file_md5 }}</small>
          </div>
          <a-button danger size="small" @click="handleDeleteKnowledgeFile(file.file_id)">
            删除
          </a-button>
        </div>
      </div>
    </a-card>

    <a-card class="history-card" :bordered="false">
      <div class="knowledge-header">
        <div>
          <div class="section-header knowledge-title-row">
            <span class="section-icon">🧭</span>
            <span class="section-title">历史行程</span>
          </div>
          <p class="knowledge-desc">查看已经生成过的旅行计划,系统会从历史行程中形成本地旅行记忆。</p>
        </div>
        <a-button :loading="historyLoading" @click="loadTripHistory">刷新历史</a-button>
      </div>

      <div class="knowledge-list">
        <div v-if="tripHistory.length === 0" class="knowledge-empty">
          暂无历史行程
        </div>
        <div v-for="item in tripHistory" :key="item.id" class="knowledge-item">
          <div class="knowledge-file-main">
            <strong>{{ item.city }}旅行计划</strong>
            <span>{{ item.start_date }} 至 {{ item.end_date }} · {{ item.created_at }}</span>
            <small>RAG: {{ item.knowledge_vector_store || '默认' }} · 模式: {{ item.planning_mode || 'default' }}</small>
          </div>
          <a-space>
            <a-button size="small" @click="openTripHistory(item.id)">查看结果</a-button>
            <a-button danger size="small" @click="handleDeleteTripHistory(item.id)">删除</a-button>
          </a-space>
        </div>
      </div>
    </a-card>

    <a-card class="form-card" :bordered="false">
      <a-form
        :model="formData"
        layout="vertical"
        @finish="handleSubmit"
      >
        <!-- 第一步:目的地和日期 -->
        <div class="form-section">
          <div class="section-header">
            <span class="section-icon">📍</span>
            <span class="section-title">目的地与日期</span>
          </div>

          <a-row :gutter="24">
            <a-col :span="8">
              <a-form-item name="city" :rules="[{ required: true, message: '请输入目的地城市' }]">
                <template #label>
                  <span class="form-label">目的地城市</span>
                </template>
                <!-- v-model:value指令，它实现了双向数据绑定。
                 当用户在输入框中输入内容时，formData.city会自动更新。当formData.city的值改变时，输入框的内容也会自动更新。 -->
                <a-input
                  v-model:value="formData.city"
                  placeholder="例如: 北京"
                  size="large"
                  class="custom-input"
                >
                  <template #prefix>
                    <span style="color: #1890ff;">🏙️</span>
                  </template>
                </a-input>
              </a-form-item>
            </a-col>
            <a-col :span="6">
              <a-form-item name="start_date" :rules="[{ required: true, message: '请选择开始日期' }]">
                <template #label>
                  <span class="form-label">开始日期</span>
                </template>
                <a-date-picker
                  v-model:value="formData.start_date"
                  style="width: 100%"
                  size="large"
                  class="custom-input"
                  placeholder="选择日期"
                />
              </a-form-item>
            </a-col>
            <a-col :span="6">
              <a-form-item name="end_date" :rules="[{ required: true, message: '请选择结束日期' }]">
                <template #label>
                  <span class="form-label">结束日期</span>
                </template>
                <a-date-picker
                  v-model:value="formData.end_date"
                  style="width: 100%"
                  size="large"
                  class="custom-input"
                  placeholder="选择日期"
                />
              </a-form-item>
            </a-col>
            <a-col :span="4">
              <a-form-item>
                <template #label>
                  <span class="form-label">旅行天数</span>
                </template>
                <div class="days-display-compact">
                  <span class="days-value">{{ formData.travel_days }}</span>
                  <span class="days-unit">天</span>
                </div>
              </a-form-item>
            </a-col>
          </a-row>
        </div>

        <!-- 第二步:偏好设置 -->
        <div class="form-section">
          <div class="section-header">
            <span class="section-icon">⚙️</span>
            <span class="section-title">偏好设置</span>
          </div>

          <a-row :gutter="24">
            <a-col :span="8">
              <a-form-item name="transportation">
                <template #label>
                  <span class="form-label">交通方式</span>
                </template>
                <a-select v-model:value="formData.transportation" size="large" class="custom-select">
                  <a-select-option value="公共交通">🚇 公共交通</a-select-option>
                  <a-select-option value="自驾">🚗 自驾</a-select-option>
                  <a-select-option value="步行">🚶 步行</a-select-option>
                  <a-select-option value="混合">🔀 混合</a-select-option>
                </a-select>
              </a-form-item>
            </a-col>
            <a-col :span="8">
              <a-form-item name="accommodation">
                <template #label>
                  <span class="form-label">住宿偏好</span>
                </template>
                <a-select v-model:value="formData.accommodation" size="large" class="custom-select">
                  <a-select-option value="经济型酒店">💰 经济型酒店</a-select-option>
                  <a-select-option value="舒适型酒店">🏨 舒适型酒店</a-select-option>
                  <a-select-option value="豪华酒店">⭐ 豪华酒店</a-select-option>
                  <a-select-option value="民宿">🏡 民宿</a-select-option>
                </a-select>
              </a-form-item>
            </a-col>
            <a-col :span="8">
              <a-form-item name="preferences">
                <template #label>
                  <span class="form-label">旅行偏好</span>
                </template>
                <div class="preference-tags">
                  <a-checkbox-group v-model:value="formData.preferences" class="custom-checkbox-group">
                    <a-checkbox value="历史文化" class="preference-tag">🏛️ 历史文化</a-checkbox>
                    <a-checkbox value="自然风光" class="preference-tag">🏞️ 自然风光</a-checkbox>
                    <a-checkbox value="美食" class="preference-tag">🍜 美食</a-checkbox>
                    <a-checkbox value="购物" class="preference-tag">🛍️ 购物</a-checkbox>
                    <a-checkbox value="艺术" class="preference-tag">🎨 艺术</a-checkbox>
                    <a-checkbox value="休闲" class="preference-tag">☕ 休闲</a-checkbox>
                  </a-checkbox-group>
                </div>
              </a-form-item>
            </a-col>
          </a-row>
        </div>

        <!-- 第三步:旅行记忆 -->
        <div class="form-section">
          <div class="section-header">
            <span class="section-icon">🧠</span>
            <span class="section-title">旅行记忆</span>
          </div>

          <a-row :gutter="24">
            <a-col :span="8">
              <a-form-item name="memory_mode">
                <template #label>
                  <span class="form-label">记忆模式</span>
                </template>
                <a-select v-model:value="memoryMode" size="large" class="custom-select">
                  <a-select-option value="none">不使用历史记忆</a-select-option>
                  <a-select-option value="avoid_repeats">避免重复景点</a-select-option>
                  <a-select-option value="revisit">故地重游</a-select-option>
                </a-select>
              </a-form-item>
            </a-col>
            <a-col :span="16">
              <a-form-item>
                <template #label>
                  <span class="form-label">城市历史景点</span>
                </template>
                <div class="memory-panel">
                  <div v-if="memoryLoading" class="memory-empty">
                    正在读取历史旅行记忆...
                  </div>
                  <div v-else-if="memoryAttractions.length === 0" class="memory-empty">
                    输入城市后可读取历史去过的景点
                  </div>
                  <a-checkbox-group
                    v-else
                    v-model:value="revisitAttractions"
                    :disabled="memoryMode !== 'revisit'"
                    class="memory-checkbox-group"
                  >
                    <a-checkbox
                      v-for="item in memoryAttractions"
                      :key="item.name"
                      :value="item.name"
                      class="memory-tag"
                    >
                      {{ item.name }}
                    </a-checkbox>
                  </a-checkbox-group>
                </div>
              </a-form-item>
            </a-col>
          </a-row>
          <a-alert
            v-if="memorySummary"
            class="knowledge-status"
            :message="memorySummary"
            type="info"
            show-icon
          />
        </div>

        <!-- 第四步:额外要求 -->
        <div class="form-section">
          <div class="section-header">
            <span class="section-icon">💬</span>
            <span class="section-title">额外要求</span>
          </div>

          <a-form-item name="free_text_input">
            <a-textarea
              v-model:value="formData.free_text_input"
              placeholder="请输入您的额外要求,例如:想去看升旗、需要无障碍设施、对海鲜过敏等..."
              :rows="3"
              size="large"
              class="custom-textarea"
            />
          </a-form-item>
        </div>

        <!-- 提交按钮 -->
        <a-form-item>
          <a-button
            type="primary"
            html-type="submit"
            :loading="loading"
            size="large"
            block
            class="submit-button"
          >
            <template v-if="!loading">
              <span class="button-icon">🚀</span>
              <span>开始规划我的旅行</span>
            </template>
            <template v-else>
              <span>正在生成中...</span>
            </template>
          </a-button>
        </a-form-item>

        <!-- 加载进度条 -->
        <a-form-item v-if="loading">
          <div class="loading-container">
            <a-progress
              :percent="loadingProgress"
              status="active"
              :stroke-color="{
                '0%': '#667eea',
                '100%': '#764ba2',
              }"
              :stroke-width="10"
            />
            <p class="loading-status">
              {{ loadingStatus }}
            </p>
          </div>
        </a-form-item>
      </a-form>
    </a-card>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, watch, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import {
  deleteKnowledgeFile,
  deleteTripHistory,
  generateTripPlan,
  getTripHistory,
  getTripMemory,
  listKnowledgeFiles,
  listTripHistory,
  uploadKnowledgeFile
} from '@/services/api'
import type { KnowledgeFileInfo, TripFormData, TripHistoryItem, TripMemoryResponse } from '@/types'
import type { Dayjs } from 'dayjs'


// 这里我们使用ref来创建响应式变量。
const router = useRouter()
// loading表示是否正在加载，loadingProgress表示加载进度，loadingStatus表示加载状态文本。
const loading = ref(false)
const loadingProgress = ref(0)
const loadingStatus = ref('')
const knowledgeLoading = ref(false)
const uploadLoading = ref(false)
const selectedKnowledgeFile = ref<File | null>(null)
const knowledgeFiles = ref<KnowledgeFileInfo[]>([])
const knowledgeStatus = ref('')
const knowledgeStatusType = ref<'success' | 'info' | 'warning' | 'error'>('info')
const knowledgeProvider = ref<'chroma' | 'milvus' | ''>('')
const knowledgeProviderLabel = ref('Chroma')
const historyLoading = ref(false)
const tripHistory = ref<TripHistoryItem[]>([])
const memoryLoading = ref(false)
const memoryMode = ref<'none' | 'avoid_repeats' | 'revisit'>('none')
const memoryAttractions = ref<TripMemoryResponse['attractions']>([])
const memorySummary = ref('')
const revisitAttractions = ref<string[]>([])

// dck-3-25-报错注释
// const formData = reactive<TripFormData & { start_date: Dayjs | null; end_date: Dayjs | null }>({
//   city: '',
//   start_date: null,
//   end_date: null,
//   travel_days: 1,
//   transportation: '公共交通',
//   accommodation: '经济型酒店',
//   preferences: [],
//   free_text_input: ''
// })

// dck-3-25-修改后
// formData是表单数据，类型是TripFormData。
const formData = reactive<Omit<TripFormData, 'start_date' | 'end_date'> & {
  start_date: Dayjs | null
  end_date: Dayjs | null
}>({
  city: '',
  start_date: null,
  end_date: null,
  travel_days: 1,
  transportation: '公共交通',
  accommodation: '经济型酒店',
  preferences: [],
  free_text_input: ''
})

// 监听日期变化,自动计算旅行天数
watch([() => formData.start_date, () => formData.end_date], ([start, end]) => {
  if (start && end) {
    const days = end.diff(start, 'day') + 1
    if (days > 0 && days <= 30) {
      formData.travel_days = days
    } else if (days > 30) {
      message.warning('旅行天数不能超过30天')
      formData.end_date = null
    } else {
      message.warning('结束日期不能早于开始日期')
      formData.end_date = null
    }
  }
})

onMounted(() => {
  loadKnowledgeFiles()
  loadTripHistory()
})

watch(() => formData.city, async (city) => {
  revisitAttractions.value = []
  if (!city || !city.trim()) {
    memoryAttractions.value = []
    memorySummary.value = ''
    return
  }
  await loadTripMemory(city.trim())
})

const formatFileSize = (size: number) => {
  if (size < 1024) {
    return `${size} B`
  }
  if (size < 1024 * 1024) {
    return `${(size / 1024).toFixed(1)} KB`
  }
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

const loadKnowledgeFiles = async () => {
  knowledgeLoading.value = true
  try {
    const response = await listKnowledgeFiles(knowledgeProvider.value || undefined)
    knowledgeFiles.value = response.files
    knowledgeProvider.value = (response.vector_store_provider === 'milvus' ? 'milvus' : 'chroma')
    knowledgeProviderLabel.value = formatVectorStoreProvider(knowledgeProvider.value)
    const available = response.vector_store_available ?? response.chroma_available
    const error = response.vector_store_error || response.chroma_error
    if (!available && error) {
      knowledgeStatus.value = `${knowledgeProviderLabel.value} 暂不可用: ${error}`
      knowledgeStatusType.value = 'warning'
    }
  } catch (error: any) {
    knowledgeStatus.value = error.message || '获取知识库列表失败'
    knowledgeStatusType.value = 'error'
  } finally {
    knowledgeLoading.value = false
  }
}

const handleKnowledgeProviderChange = async () => {
  knowledgeStatus.value = ''
  await loadKnowledgeFiles()
}

const formatVectorStoreProvider = (provider: string) => {
  const normalized = (provider || '').toLowerCase()
  if (normalized === 'milvus') {
    return 'Milvus'
  }
  if (normalized === 'simple') {
    return 'Simple fallback'
  }
  return 'Chroma'
}

const handleKnowledgeFileChange = (event: Event) => {
  const input = event.target as HTMLInputElement
  selectedKnowledgeFile.value = input.files?.[0] || null
}

const handleUploadKnowledgeFile = async () => {
  if (!selectedKnowledgeFile.value) {
    message.warning('请选择知识文件')
    return
  }

  uploadLoading.value = true
  try {
    const response = await uploadKnowledgeFile(selectedKnowledgeFile.value, knowledgeProvider.value || undefined)
    knowledgeStatus.value = response.message
    knowledgeStatusType.value = response.duplicated ? 'info' : 'success'
    message.success(response.message)
    selectedKnowledgeFile.value = null
    await loadKnowledgeFiles()
  } catch (error: any) {
    knowledgeStatus.value = error.message || '上传知识文件失败'
    knowledgeStatusType.value = 'error'
    message.error(knowledgeStatus.value)
  } finally {
    uploadLoading.value = false
  }
}

const handleDeleteKnowledgeFile = async (fileId: string) => {
  try {
    await deleteKnowledgeFile(fileId, knowledgeProvider.value || undefined)
    message.success('知识文件已删除')
    await loadKnowledgeFiles()
  } catch (error: any) {
    message.error(error.message || '删除知识文件失败')
  }
}

const loadTripHistory = async () => {
  historyLoading.value = true
  try {
    const response = await listTripHistory()
    tripHistory.value = response.items
  } catch (error: any) {
    message.error(error.message || '获取历史行程失败')
  } finally {
    historyLoading.value = false
  }
}

const openTripHistory = async (historyId: number) => {
  try {
    const response = await getTripHistory(historyId)
    sessionStorage.setItem('tripPlan', JSON.stringify(response.item.plan))
    router.push('/result')
  } catch (error: any) {
    message.error(error.message || '打开历史行程失败')
  }
}

const handleDeleteTripHistory = async (historyId: number) => {
  try {
    await deleteTripHistory(historyId)
    message.success('历史行程已删除')
    await loadTripHistory()
    if (formData.city) {
      await loadTripMemory(formData.city)
    }
  } catch (error: any) {
    message.error(error.message || '删除历史行程失败')
  }
}

const loadTripMemory = async (city: string) => {
  memoryLoading.value = true
  try {
    const response = await getTripMemory(city)
    memoryAttractions.value = response.attractions
    memorySummary.value = response.summary === '暂无历史旅行记忆' ? '' : response.summary
  } catch (error: any) {
    memoryAttractions.value = []
    memorySummary.value = error.message || '获取旅行记忆失败'
  } finally {
    memoryLoading.value = false
  }
}

// 处理表单提交的函数
/* 
这段代码做了几件事。
首先，设置loading为 true，显示加载状态。
然后，启动一个定时器，每 500 毫秒更新一次进度条和状态文本。
这是一个模拟的进度，因为我们无法准确知道后端的处理进度。但这样可以让用户知道系统正在工作，而不是卡住了。

接着，调用generateTripPlan函数发送 API 请求。
这是一个异步操作，我们使用await等待响应。如果请求成功，清除定时器，设置进度为 100%，然后跳转到结果页面，并把旅行计划数据传递过去。
如果请求失败，显示错误消息。
最后，无论成功还是失败，都设置loading为 false，隐藏加载状态。
*/
const handleSubmit = async () => {
  if (!formData.start_date || !formData.end_date) {
    message.error('请选择日期')
    return
  }

  loading.value = true
  loadingProgress.value = 0
  loadingStatus.value = '正在初始化...'

  // 模拟进度更新
  const progressInterval = setInterval(() => {
    if (loadingProgress.value < 90) {
      loadingProgress.value += 10

      // 更新状态文本
      if (loadingProgress.value <= 30) {
        loadingStatus.value = '🔍 正在搜索景点...'
      } else if (loadingProgress.value <= 50) {
        loadingStatus.value = '🌤️ 正在查询天气...'
      } else if (loadingProgress.value <= 70) {
        loadingStatus.value = '🏨 正在推荐酒店...'
      } else {
        loadingStatus.value = '📋 正在生成行程计划...'
      }
    }
  }, 500)

  try {
    const requestData: TripFormData = {
      city: formData.city,
      start_date: formData.start_date.format('YYYY-MM-DD'),
      end_date: formData.end_date.format('YYYY-MM-DD'),
      travel_days: formData.travel_days,
      transportation: formData.transportation,
      accommodation: formData.accommodation,
      preferences: formData.preferences,
      free_text_input: formData.free_text_input,
      knowledge_vector_store: knowledgeProvider.value || undefined,
      memory_enabled: memoryMode.value !== 'none',
      memory_mode: memoryMode.value,
      revisit_attractions: memoryMode.value === 'revisit' ? revisitAttractions.value : []
    }

    const response = await generateTripPlan(requestData)

    clearInterval(progressInterval)
    loadingProgress.value = 100
    loadingStatus.value = '✅ 完成!'

    if (response.success && response.data) {
      // 保存到sessionStorage
      sessionStorage.setItem('tripPlan', JSON.stringify(response.data))

      message.success('旅行计划生成成功!')
      await loadTripHistory()
      if (formData.city) {
        await loadTripMemory(formData.city)
      }

      // 短暂延迟后跳转
      setTimeout(() => {
        router.push('/result')
      }, 500)
    } else {
      message.error(response.message || '生成失败')
    }
  } catch (error: any) {
    clearInterval(progressInterval)
    loadingProgress.value = 100
    loadingStatus.value = '生成失败,请检查后端Agent配置'
    message.error(`旅行规划失败: ${error.message || '请检查后端Agent配置'}`)
  } finally {
    setTimeout(() => {
      loading.value = false
      loadingProgress.value = 0
      loadingStatus.value = ''
    }, 1000)
  }
}
</script>

<style scoped>
.home-container {
  min-height: 100vh;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  padding: 60px 20px;
  position: relative;
  overflow: hidden;
}

/* 背景装饰 */
.bg-decoration {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
  overflow: hidden;
}

.circle {
  position: absolute;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.1);
  animation: float 20s infinite ease-in-out;
}

.circle-1 {
  width: 300px;
  height: 300px;
  top: -100px;
  left: -100px;
  animation-delay: 0s;
}

.circle-2 {
  width: 200px;
  height: 200px;
  top: 50%;
  right: -50px;
  animation-delay: 5s;
}

.circle-3 {
  width: 150px;
  height: 150px;
  bottom: -50px;
  left: 30%;
  animation-delay: 10s;
}

@keyframes float {
  0%, 100% {
    transform: translateY(0) rotate(0deg);
  }
  50% {
    transform: translateY(-30px) rotate(180deg);
  }
}

/* 页面标题 */
.page-header {
  text-align: center;
  margin-bottom: 50px;
  animation: fadeInDown 0.8s ease-out;
  position: relative;
  z-index: 1;
}

.icon-wrapper {
  margin-bottom: 20px;
}

.icon {
  font-size: 80px;
  display: inline-block;
  animation: bounce 2s infinite;
}

@keyframes bounce {
  0%, 100% {
    transform: translateY(0);
  }
  50% {
    transform: translateY(-20px);
  }
}

.page-title {
  font-size: 56px;
  font-weight: 800;
  color: #ffffff;
  margin-bottom: 16px;
  text-shadow: 3px 3px 6px rgba(0, 0, 0, 0.3);
  letter-spacing: 2px;
}

.page-subtitle {
  font-size: 20px;
  color: rgba(255, 255, 255, 0.95);
  margin: 0;
  font-weight: 300;
}

/* 表单卡片 */
.form-card {
  max-width: 1400px;
  margin: 0 auto;
  border-radius: 24px;
  box-shadow: 0 30px 80px rgba(0, 0, 0, 0.4);
  animation: fadeInUp 0.8s ease-out;
  position: relative;
  z-index: 1;
  backdrop-filter: blur(10px);
  background: rgba(255, 255, 255, 0.98) !important;
}

.knowledge-card,
.history-card {
  max-width: 1400px;
  margin: 0 auto 24px;
  border-radius: 16px;
  box-shadow: 0 18px 48px rgba(0, 0, 0, 0.24);
  position: relative;
  z-index: 1;
  background: rgba(255, 255, 255, 0.98) !important;
}

.knowledge-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.knowledge-title-row {
  margin-bottom: 8px;
}

.knowledge-desc {
  margin: 0;
  color: #666;
}

.knowledge-provider {
  margin: 8px 0 0;
  color: #4f5f8f;
  font-weight: 600;
}

.knowledge-upload {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 20px;
  flex-wrap: wrap;
}

.knowledge-file-input {
  min-width: 280px;
  padding: 8px;
  border: 1px dashed #667eea;
  border-radius: 8px;
  background: #f7f8ff;
}

.knowledge-provider-select {
  width: 180px;
}

.memory-panel {
  min-height: 48px;
  padding: 10px 12px;
  border: 1px solid #e5e8f8;
  border-radius: 8px;
  background: #fafbff;
}

.memory-empty {
  color: #888;
}

.memory-checkbox-group {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 12px;
}

.memory-tag {
  margin-inline-start: 0 !important;
}

.knowledge-status {
  margin-top: 16px;
}

.knowledge-list {
  margin-top: 18px;
  display: grid;
  gap: 10px;
}

.knowledge-empty {
  color: #888;
  padding: 12px 0;
}

.knowledge-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px;
  border: 1px solid #edf0f7;
  border-radius: 8px;
  background: #fafbff;
}

.knowledge-file-main {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.knowledge-file-main strong,
.knowledge-file-main span,
.knowledge-file-main small {
  word-break: break-all;
}

.knowledge-file-main span {
  color: #666;
}

.knowledge-file-main small {
  color: #999;
}

/* 表单分区 */
.form-section {
  margin-bottom: 32px;
  padding: 24px;
  background: linear-gradient(135deg, #f5f7fa 0%, #ffffff 100%);
  border-radius: 16px;
  border: 1px solid #e8e8e8;
  transition: all 0.3s ease;
}

.form-section:hover {
  box-shadow: 0 8px 24px rgba(102, 126, 234, 0.15);
  transform: translateY(-2px);
}

.section-header {
  display: flex;
  align-items: center;
  margin-bottom: 20px;
  padding-bottom: 12px;
  border-bottom: 2px solid #667eea;
}

.section-icon {
  font-size: 24px;
  margin-right: 12px;
}

.section-title {
  font-size: 18px;
  font-weight: 600;
  color: #333;
}

/* 表单标签 */
.form-label {
  font-size: 15px;
  font-weight: 500;
  color: #555;
}

/* 自定义输入框 */
.custom-input :deep(.ant-input),
.custom-input :deep(.ant-picker) {
  border-radius: 12px;
  border: 2px solid #e8e8e8;
  transition: all 0.3s ease;
}

.custom-input :deep(.ant-input:hover),
.custom-input :deep(.ant-picker:hover) {
  border-color: #667eea;
}

.custom-input :deep(.ant-input:focus),
.custom-input :deep(.ant-picker-focused) {
  border-color: #667eea;
  box-shadow: 0 0 0 3px rgba(102, 126, 234, 0.1);
}

/* 自定义选择框 */
.custom-select :deep(.ant-select-selector) {
  border-radius: 12px !important;
  border: 2px solid #e8e8e8 !important;
  transition: all 0.3s ease;
}

.custom-select:hover :deep(.ant-select-selector) {
  border-color: #667eea !important;
}

.custom-select :deep(.ant-select-focused .ant-select-selector) {
  border-color: #667eea !important;
  box-shadow: 0 0 0 3px rgba(102, 126, 234, 0.1) !important;
}

/* 天数显示 - 紧凑版 */
.days-display-compact {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 40px;
  padding: 8px 16px;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  border-radius: 12px;
  color: white;
}

.days-display-compact .days-value {
  font-size: 24px;
  font-weight: 700;
  margin-right: 4px;
}

.days-display-compact .days-unit {
  font-size: 14px;
}

/* 偏好标签 */
.preference-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.custom-checkbox-group {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  width: 100%;
}

.preference-tag :deep(.ant-checkbox-wrapper) {
  margin: 0 !important;
  padding: 8px 16px;
  border: 2px solid #e8e8e8;
  border-radius: 20px;
  transition: all 0.3s ease;
  background: white;
  font-size: 14px;
}

.preference-tag :deep(.ant-checkbox-wrapper:hover) {
  border-color: #667eea;
  background: #f5f7ff;
}

.preference-tag :deep(.ant-checkbox-wrapper-checked) {
  border-color: #667eea;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  color: white;
}

/* 自定义文本域 */
.custom-textarea :deep(.ant-input) {
  border-radius: 12px;
  border: 2px solid #e8e8e8;
  transition: all 0.3s ease;
}

.custom-textarea :deep(.ant-input:hover) {
  border-color: #667eea;
}

.custom-textarea :deep(.ant-input:focus) {
  border-color: #667eea;
  box-shadow: 0 0 0 3px rgba(102, 126, 234, 0.1);
}

/* 提交按钮 */
.submit-button {
  height: 56px;
  border-radius: 28px;
  font-size: 18px;
  font-weight: 600;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  border: none;
  box-shadow: 0 8px 24px rgba(102, 126, 234, 0.4);
  transition: all 0.3s ease;
}

.submit-button:hover {
  transform: translateY(-2px);
  box-shadow: 0 12px 32px rgba(102, 126, 234, 0.5);
}

.submit-button:active {
  transform: translateY(0);
}

.button-icon {
  margin-right: 8px;
  font-size: 20px;
}

/* 加载容器 */
.loading-container {
  text-align: center;
  padding: 24px;
  background: linear-gradient(135deg, #f5f7fa 0%, #ffffff 100%);
  border-radius: 16px;
  border: 2px dashed #667eea;
}

.loading-status {
  margin-top: 16px;
  color: #667eea;
  font-size: 18px;
  font-weight: 500;
}

/* 动画 */
@keyframes fadeInDown {
  from {
    opacity: 0;
    transform: translateY(-30px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@keyframes fadeInUp {
  from {
    opacity: 0;
    transform: translateY(30px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}
</style>
