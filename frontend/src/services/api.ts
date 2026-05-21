/*
这份代码文件是一个 前端 API 请求封装文件，作用是：统一管理前端和后端接口的通信方式,使用 Axios 来发送 HTTP 请求，连接前端和后端。
它主要做了 4 件事：
1. 创建一个 Axios 请求客户端
2. 配置基础地址、超时时间、请求头
3. 添加请求/响应拦截器
4. 封装具体接口函数，比如“生成旅行计划”和“健康检查”

你可以把它理解成前端项目里的一个“调用后端接口的工具模块”。
*/

import axios from 'axios' //Axios 是前端里很常见的 HTTP 请求库，用来发送 GET、POST 等请求，并处理响应数据。
import type {
  KnowledgeListResponse,
  KnowledgeUploadResponse,
  TripFormData,
  TripHistoryDetailResponse,
  TripHistoryListResponse,
  TripMemoryResponse,
  TripPlanResponse
} from '@/types'

// API 基础地址:先从环境变量里读取后端地址，如果没有配置，就默认用 http://localhost:8000。
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'

// 创建 Axios 实例(配置好默认参数的“请求工具对象”)
const apiClient = axios.create({
  baseURL: API_BASE_URL,  //以后这个客户端发请求时，都会自动以这个地址作为前缀。例如：http://localhost:8000/api/trip/plan
  timeout: 600000, // 10分钟超时
  headers: {
    'Content-Type': 'application/json'
  } //请求头里告诉后端:我们发送的是 JSON 数据.这对 POST 请求尤其重要，例如提交旅行表单时，后端就会按 JSON 来解析请求体。
})

function getErrorMessage(error: any, fallback: string): string {
  const detail = error.response?.data?.detail
  if (typeof detail === 'string' && detail.trim()) {
    return detail
  }

  if (detail && typeof detail === 'object') {
    try {
      return JSON.stringify(detail)
    } catch {
      return fallback
    }
  }

  return error.message || fallback
}

// 请求拦截器(拦截器的意思是：在请求发送出去之前，或者响应到达之前，先执行一些自定义的逻辑。这里我们用它来打印日志，方便调试。)
apiClient.interceptors.request.use(
  (config) => {
    console.log('发送请求:', config.method?.toUpperCase(), config.url)
    return config
  },
  (error) => {
    console.error('请求错误:', error)
    return Promise.reject(error)
  }
)

// 响应拦截器（请求回来后，不会直接交给业务代码，而是先经过这个响应拦截器。）
apiClient.interceptors.response.use(
  (response) => {
    console.log('收到响应:', response.status, response.config.url)
    return response
  },
  (error) => {
    console.error('响应错误:', error.response?.status, error.message)
    return Promise.reject(error)
  }
)

/**
 * 生成旅行计划
 * 这是封装好的一个业务函数，作用是：前端调用它，就能向后端请求生成旅行计划。(这是前端调用后端的唯一入口)
 * 它传入一个 TripFormData 类型的参数（旅行表单数据），返回一个 TripPlanResponse 类型的数据（包含生成的旅行计划）。
 */
export async function generateTripPlan(formData: TripFormData): Promise<TripPlanResponse> {
  try {
    // 发请求：用 apiClient 发一个 POST 请求，地址是 /api/trip/plan，数据是 formData，预期响应数据类型是 TripPlanResponse。
    const response = await apiClient.post<TripPlanResponse>('/api/trip/plan', formData)
    return response.data
  } catch (error: any) {
    console.error('生成旅行计划失败:', error)
    throw new Error(getErrorMessage(error, '生成旅行计划失败'))
  }
}

/**
 * 健康检查
 * 这个函数的作用是：调用后端的健康检查接口，看看服务是否正常。
 */
export async function healthCheck(): Promise<any> {
  try {
    const response = await apiClient.get('/health')
    return response.data
  } catch (error: any) {
    console.error('健康检查失败:', error)
    throw new Error(error.message || '健康检查失败')
  }
}

/**
 * 获取景点图片。
 */
export async function getAttractionPhoto(name: string): Promise<string | null> {
  try {
    const response = await apiClient.get('/api/poi/photo', {
      params: { name }
    })
    return response.data?.data?.photo_url || null
  } catch (error: any) {
    console.error('获取景点图片失败:', error)
    return null
  }
}

/**
 * 上传旅行知识文件。
 */
export async function uploadKnowledgeFile(file: File, provider?: string): Promise<KnowledgeUploadResponse> {
  try {
    const formData = new FormData()
    formData.append('file', file)
    const response = await apiClient.post<KnowledgeUploadResponse>('/api/knowledge/upload', formData, {
      params: provider ? { provider } : undefined,
      headers: {
        'Content-Type': 'multipart/form-data'
      }
    })
    return response.data
  } catch (error: any) {
    console.error('上传知识文件失败:', error)
    throw new Error(getErrorMessage(error, '上传知识文件失败'))
  }
}

/**
 * 获取已入库的旅行知识文件。
 */
export async function listKnowledgeFiles(provider?: string): Promise<KnowledgeListResponse> {
  try {
    const response = await apiClient.get<KnowledgeListResponse>('/api/knowledge/list', {
      params: provider ? { provider } : undefined
    })
    return response.data
  } catch (error: any) {
    console.error('获取知识文件列表失败:', error)
    throw new Error(getErrorMessage(error, '获取知识文件列表失败'))
  }
}

/**
 * 删除已入库的旅行知识文件。
 */
export async function deleteKnowledgeFile(fileId: string, provider?: string): Promise<void> {
  try {
    await apiClient.delete(`/api/knowledge/delete/${fileId}`, {
      params: provider ? { provider } : undefined
    })
  } catch (error: any) {
    console.error('删除知识文件失败:', error)
    throw new Error(getErrorMessage(error, '删除知识文件失败'))
  }
}

/**
 * 获取历史行程列表。
 */
export async function listTripHistory(): Promise<TripHistoryListResponse> {
  try {
    const response = await apiClient.get<TripHistoryListResponse>('/api/trip/history')
    return response.data
  } catch (error: any) {
    console.error('获取历史行程失败:', error)
    throw new Error(getErrorMessage(error, '获取历史行程失败'))
  }
}

/**
 * 获取历史行程详情。
 */
export async function getTripHistory(historyId: number): Promise<TripHistoryDetailResponse> {
  try {
    const response = await apiClient.get<TripHistoryDetailResponse>(`/api/trip/history/${historyId}`)
    return response.data
  } catch (error: any) {
    console.error('获取历史行程详情失败:', error)
    throw new Error(getErrorMessage(error, '获取历史行程详情失败'))
  }
}

/**
 * 删除历史行程。
 */
export async function deleteTripHistory(historyId: number): Promise<void> {
  try {
    await apiClient.delete(`/api/trip/history/${historyId}`)
  } catch (error: any) {
    console.error('删除历史行程失败:', error)
    throw new Error(getErrorMessage(error, '删除历史行程失败'))
  }
}

/**
 * 获取指定城市的旅行记忆。
 */
export async function getTripMemory(city: string): Promise<TripMemoryResponse> {
  try {
    const response = await apiClient.get<TripMemoryResponse>('/api/trip/memory', {
      params: city ? { city } : undefined
    })
    return response.data
  } catch (error: any) {
    console.error('获取旅行记忆失败:', error)
    throw new Error(getErrorMessage(error, '获取旅行记忆失败'))
  }
}

export default apiClient  // 这个 Axios 实例作为默认导出。
