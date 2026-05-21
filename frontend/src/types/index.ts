// 类型定义
// 我们在后端使用 Pydantic 定义了数据模型，比如Location、Attraction、DayPlan、TripPlan等。
// 在前端，我们需要定义对应的 TypeScript 类型,与后端 schemas.py 对齐。
// 给前端定义一套“数据结构说明书”，让前端代码知道后端返回的数据长什么样、该怎么用。

// 最基础的Location类型，表示经纬度坐标
export interface Location {
  longitude: number
  latitude: number
}

// 景点信息
export interface Attraction {
  name: string
  address: string
  location: Location  //这里使用了Location类型作为字段类型，这就是嵌套类型。
  visit_duration: number
  description: string
  category?: string // 问号?表示可选字段，对应后端 Pydantic 模型中的Optional.
  rating?: number
  image_url?: string
  ticket_price?: number
}

export interface Meal {
  type: 'breakfast' | 'lunch' | 'dinner' | 'snack'
  name: string
  address?: string
  location?: Location
  description?: string
  estimated_cost?: number
}

export interface Hotel {
  name: string
  address: string
  location?: Location
  price_range: string
  rating: string
  distance: string
  type: string
  estimated_cost?: number
}

export interface Budget {
  total_attractions: number
  total_hotels: number
  total_meals: number
  total_transportation: number
  total: number
}

export interface DayPlan {
  date: string
  day_index: number
  description: string
  transportation: string
  accommodation: string
  hotel?: Hotel
  attractions: Attraction[]
  meals: Meal[]
}

export interface WeatherInfo {
  date: string
  day_weather: string
  night_weather: string
  day_temp: number
  night_temp: number
  wind_direction: string
  wind_power: string
}

// 最后是顶层的TripPlan类型.
export interface TripPlan {
  city: string
  start_date: string
  end_date: string
  days: DayPlan[]
  weather_info: WeatherInfo[]
  overall_suggestions: string
  budget?: Budget
}

//这个类型表示：前端发送给后端的请求数据结构，包含了用户输入的旅行信息。也就是说，这是“用户输入”的类型，而不是“后端返回结果”的类型。
export interface TripFormData {
  city: string
  start_date: string
  end_date: string
  travel_days: number
  transportation: string
  accommodation: string
  preferences: string[]
  free_text_input: string
  knowledge_vector_store?: 'chroma' | 'milvus'
  memory_enabled?: boolean
  memory_mode?: 'none' | 'avoid_repeats' | 'revisit'
  revisit_attractions?: string[]
}

// 对应后端的响应模型TripPlanResponse.
export interface TripPlanResponse {
  success: boolean
  message: string
  data?: TripPlan
}

export interface KnowledgeFileInfo {
  file_id: string
  filename: string
  stored_filename: string
  source_path: string
  file_md5: string
  file_size: number
  chunk_count: number
  chunk_ids: string[]
  vector_store_provider?: string
  created_at: string
}

export interface KnowledgeUploadResponse {
  success: boolean
  duplicated: boolean
  message: string
  file?: KnowledgeFileInfo
}

export interface KnowledgeListResponse {
  success: boolean
  files: KnowledgeFileInfo[]
  vector_store_provider: string
  vector_store_available: boolean
  vector_store_error: string
  chroma_available: boolean
  chroma_error: string
}

export interface TripHistoryItem {
  id: number
  city: string
  start_date: string
  end_date: string
  planning_mode?: string
  knowledge_vector_store?: string
  created_at: string
}

export interface TripHistoryListResponse {
  success: boolean
  items: TripHistoryItem[]
}

export interface TripHistoryDetailResponse {
  success: boolean
  item: {
    id: number
    city: string
    start_date: string
    end_date: string
    plan: TripPlan
    request: TripFormData
    created_at: string
  }
}

export interface TripMemoryResponse {
  success: boolean
  city: string
  attractions: Array<{
    city: string
    name: string
    poi_id?: string
    address?: string
    visit_count: number
    last_visit_date?: string
    last_seen_at?: string
  }>
  summary: string
}


/*
这些类型定义有什么用呢？
首先，当我们调用 API 时，TypeScript 会检查我们传递的数据是否符合TripFormData类型。
其次，当我们接收 API 响应时，TypeScript 会检查响应数据是否符合TripPlan类型。如果后端返回的数据结构发生变化，前端会立即发现。
*/
