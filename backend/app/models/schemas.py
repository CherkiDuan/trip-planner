"""数据模型定义
定义请求和响应结构，是 Agent JSON 输出的校验标准。"""

from typing import List, Optional, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator
from datetime import date


# ============ 请求模型 ============

# 在 FastAPI 中，Pydantic 模型可以直接用作请求和响应的类型定义。FastAPI 会自动进行数据验证、序列化和文档生成。

class TripRequest(BaseModel):
    """旅行规划请求。

    这是 `/api/trip/plan` 的外部输入契约，前端表单和 planner 主链路都围绕它传递用户需求。
    """
    #字段定义使用Field函数，它可以指定默认值、描述、验证规则等。
    city: str = Field(..., description="目的地城市", json_schema_extra={"example": "北京"})
    start_date: str = Field(..., description="开始日期 YYYY-MM-DD", json_schema_extra={"example": "2025-06-01"})
    end_date: str = Field(..., description="结束日期 YYYY-MM-DD", json_schema_extra={"example": "2025-06-03"})
    travel_days: int = Field(..., description="旅行天数", ge=1, le=30, json_schema_extra={"example": 3})
    transportation: str = Field(..., description="交通方式", json_schema_extra={"example": "公共交通"})
    accommodation: str = Field(..., description="住宿偏好", json_schema_extra={"example": "经济型酒店"})
    preferences: List[str] = Field(default=[], description="旅行偏好标签", json_schema_extra={"example": ["历史文化", "美食"]})
    free_text_input: Optional[str] = Field(default="", description="额外要求", json_schema_extra={"example": "希望多安排一些博物馆"})
    planning_mode: Optional[str] = Field(default=None, description="规划模式: default/budget/family/culture/food/relaxed/report")
    knowledge_enabled: bool = Field(default=True, description="是否启用旅行知识库检索")
    knowledge_vector_store: Optional[str] = Field(default=None, description="旅行知识库向量库: chroma/milvus/simple")
    memory_enabled: bool = Field(default=True, description="是否启用旅行记忆")
    memory_mode: str = Field(default="none", description="旅行记忆模式: none/avoid_repeats/revisit")
    revisit_attractions: List[str] = Field(default=[], description="希望故地重游的历史景点")
    stream: bool = Field(default=False, description="是否请求流式输出,当前接口保持非流式兼容")
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "city": "北京",
                "start_date": "2025-06-01",
                "end_date": "2025-06-03",
                "travel_days": 3,
                "transportation": "公共交通",
                "accommodation": "经济型酒店",
                "preferences": ["历史文化", "美食"],
                "free_text_input": "希望多安排一些博物馆",
                "planning_mode": "culture",
                "knowledge_enabled": True,
                "knowledge_vector_store": "chroma",
                "memory_enabled": True,
                "memory_mode": "none",
                "revisit_attractions": [],
                "stream": False,
            }
        }
    )


class POISearchRequest(BaseModel):
    """POI 搜索请求，用于地图调试接口把关键词、城市和 citylimit 传给 AMap 服务。"""
    keywords: str = Field(..., description="搜索关键词", json_schema_extra={"example": "故宫"})
    city: str = Field(..., description="城市", json_schema_extra={"example": "北京"})
    citylimit: bool = Field(default=True, description="是否限制在城市范围内")


class RouteRequest(BaseModel):
    """路线规划请求，用于地图接口描述起点、终点和路线类型。"""
    origin_address: str = Field(..., description="起点地址", json_schema_extra={"example": "北京市朝阳区阜通东大街6号"})
    destination_address: str = Field(..., description="终点地址", json_schema_extra={"example": "北京市海淀区上地十街10号"})
    origin_city: Optional[str] = Field(default=None, description="起点城市")
    destination_city: Optional[str] = Field(default=None, description="终点城市")
    route_type: str = Field(default="walking", description="路线类型: walking/driving/transit")


# ============ 响应模型 ============

#从最基础的Location，到Attraction、Meal、Hotel，再到DayPlan，最后到TripPlan，形成了一个清晰的层次结构。

class Location(BaseModel):
    """统一经纬度坐标模型。

    景点、酒店、餐厅、路线等模块都复用这个结构，避免各处经纬度字段名不一致。
    """
    longitude: float = Field(..., description="经度") #...表示这是必填的属性
    latitude: float = Field(..., description="纬度")


class Attraction(BaseModel):
    """行程中的景点信息。

    Agent 最终输出的每日 attractions 会被校验成这个模型，因此它也是前端地图展示的重要数据来源。
    """
    name: str = Field(..., description="景点名称")
    address: str = Field(..., description="地址")
    location: Location = Field(..., description="经纬度坐标")    #嵌套使用Location类
    visit_duration: int = Field(..., description="建议游览时间(分钟)")
    description: str = Field(..., description="景点描述")
    category: Optional[str] = Field(default="景点", description="景点类别")
    rating: Optional[float] = Field(default=None, description="评分")
    photos: Optional[List[str]] = Field(default_factory=list, description="景点图片URL列表")
    poi_id: Optional[str] = Field(default="", description="POI ID")
    image_url: Optional[str] = Field(default=None, description="图片URL")
    ticket_price: int = Field(default=0, description="门票价格(元)")


class Meal(BaseModel):
    """行程中的餐饮信息，用来表达早餐、午餐、晚餐或小吃安排。"""
    type: str = Field(..., description="餐饮类型: breakfast/lunch/dinner/snack")
    name: str = Field(..., description="餐饮名称")
    address: Optional[str] = Field(default=None, description="地址")
    location: Optional[Location] = Field(default=None, description="经纬度坐标")
    description: Optional[str] = Field(default=None, description="描述")
    estimated_cost: int = Field(default=0, description="预估费用(元)")


class Hotel(BaseModel):
    """行程推荐酒店信息。

    rating 保持字符串契约，是为了兼容模型和地图工具可能返回“4.7”“舒适型”等不同格式。
    """
    name: str = Field(..., description="酒店名称")
    address: str = Field(default="", description="酒店地址")
    location: Optional[Location] = Field(default=None, description="酒店位置")
    price_range: str = Field(default="", description="价格范围")
    rating: str = Field(default="", description="评分")
    distance: str = Field(default="", description="距离景点距离")
    type: str = Field(default="", description="酒店类型")
    estimated_cost: int = Field(default=0, description="预估费用(元/晚)")

    @field_validator('rating', mode='before')
    @classmethod
    def stringify_rating(cls, v):
        """兼容模型偶发输出数值评分,对外仍保持字符串契约。"""
        if isinstance(v, (int, float)):
            return str(v)
        return v


#组合上面这些基础模型，构建单日行程
class DayPlan(BaseModel):
    """一天的完整行程安排。

    TripPlan.days 由多个 DayPlan 组成，前端结果页主要按这个层级渲染每日景点、餐饮和住宿。
    """
    date: str = Field(..., description="日期 YYYY-MM-DD")
    day_index: int = Field(..., description="第几天(从0开始)")
    description: str = Field(..., description="当日行程描述")
    transportation: str = Field(..., description="交通方式")
    accommodation: str = Field(..., description="住宿")
    hotel: Optional[Hotel] = Field(default=None, description="推荐酒店")
    attractions: List[Attraction] = Field(default=[], description="景点列表")
    meals: List[Meal] = Field(default=[], description="餐饮列表")


class WeatherInfo(BaseModel):
    """天气信息。

    既接收高德天气工具返回，也接收模型生成的补充天气字段，因此温度字段允许 int 或 str。
    """
    date: str = Field(..., description="日期 YYYY-MM-DD")
    day_weather: str = Field(default="", description="白天天气")
    night_weather: str = Field(default="", description="夜间天气")
    day_temp: Union[int, str] = Field(default=0, description="白天温度")
    night_temp: Union[int, str] = Field(default=0, description="夜间温度")
    wind_direction: str = Field(default="", description="风向")
    wind_power: str = Field(default="", description="风力")

    @field_validator('day_temp', 'night_temp', mode='before')
    @classmethod
    #天气信息需要特殊处理，因为高德地图返回的温度格式不规范。
    def parse_temperature(cls, v):
        """解析温度,移除°C等单位"""
        if isinstance(v, str):
            # 移除°C, ℃等单位符号
            v = v.replace('°C', '').replace('℃', '').replace('°', '').strip()
            try:
                return int(v)
            except ValueError:
                return 0
        return v


class Budget(BaseModel):
    """预算汇总信息，用于展示门票、酒店、餐饮、交通和总费用估算。"""
    total_attractions: int = Field(default=0, description="景点门票总费用")
    total_hotels: int = Field(default=0, description="酒店总费用")
    total_meals: int = Field(default=0, description="餐饮总费用")
    total_transportation: int = Field(default=0, description="交通总费用")
    total: int = Field(default=0, description="总费用")


#最后，我们定义完整的旅行计划。这是最顶层的模型，包含了所有的信息。
class TripPlan(BaseModel):
    """旅行计划主输出模型。

    这是 planner 最终必须产出的结构，也是 `/api/trip/plan` 成功响应里的 data。
    """
    city: str = Field(..., description="目的地城市")
    start_date: str = Field(..., description="开始日期")
    end_date: str = Field(..., description="结束日期")
    days: List[DayPlan] = Field(..., description="每日行程")
    weather_info: List[WeatherInfo] = Field(default=[], description="天气信息")
    overall_suggestions: str = Field(..., description="总体建议")
    budget: Optional[Budget] = Field(default=None, description="预算信息")


class TripPlanResponse(BaseModel):
    """旅行计划 API 响应外壳，保持 success/message/data 的统一返回格式。"""
    success: bool = Field(..., description="是否成功")
    message: str = Field(default="", description="消息")
    data: Optional[TripPlan] = Field(default=None, description="旅行计划数据")


class POIInfo(BaseModel):
    """地图 POI 信息。

    AMap 搜索结果会被 service 层整理成这个结构，再由工具或地图 API 返回给上层。
    """
    id: str = Field(..., description="POI ID")
    name: str = Field(..., description="名称")
    type: str = Field(..., description="类型")
    address: str = Field(..., description="地址")
    location: Location = Field(..., description="经纬度坐标")
    tel: Optional[str] = Field(default=None, description="电话")


class POISearchResponse(BaseModel):
    """POI 搜索 API 响应，data 中包含若干 POIInfo。"""
    success: bool = Field(..., description="是否成功")
    message: str = Field(default="", description="消息")
    data: List[POIInfo] = Field(default=[], description="POI列表")


class RouteInfo(BaseModel):
    """路线规划结果，抽象出距离、耗时、交通方式和步骤描述。"""
    distance: float = Field(..., description="距离(米)")
    duration: int = Field(..., description="时间(秒)")
    route_type: str = Field(..., description="路线类型")
    description: str = Field(..., description="路线描述")


class RouteResponse(BaseModel):
    """路线规划 API 响应外壳。"""
    success: bool = Field(..., description="是否成功")
    message: str = Field(default="", description="消息")
    data: Optional[RouteInfo] = Field(default=None, description="路线信息")


class WeatherResponse(BaseModel):
    """天气查询 API 响应外壳。"""
    success: bool = Field(..., description="是否成功")
    message: str = Field(default="", description="消息")
    data: List[WeatherInfo] = Field(default=[], description="天气信息")


# ============ 错误响应 ============

class ErrorResponse(BaseModel):
    """通用错误响应模型，给 API 文档和未来统一错误处理预留结构。"""
    success: bool = Field(default=False, description="是否成功")
    message: str = Field(..., description="错误消息")
    error_code: Optional[str] = Field(default=None, description="错误代码")
