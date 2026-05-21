# 智能旅行规划助手 🌍✈️

一个基于 **FastAPI + Vue + LangChain Agent** 的智能旅行规划应用。项目围绕用户提交的城市、日期、天数、交通方式、住宿偏好、旅行偏好等信息，生成结构化旅行计划，并结合地图服务、天气、酒店搜索、RAG 知识库、旅行记忆和 Markdown skills 提升规划质量。

(PS: 本项目为小段同学自主学习开发项目，仅供学习使用)

## ✨ 功能特点

- 🤖 **Agent 驱动的旅行规划**: 基于 LangChain `create_agent` 编排工具调用与结构化输出。
- 🗺️ **高德地图 MCP 接入**: 通过 AMap MCP 服务支持 POI 搜索、天气查询、路线规划、地理编码和地点详情。
- 📚 **旅行知识库 RAG**: 支持知识文件上传、列表、删除和检索，可使用 Chroma / Milvus / simple provider。
- 🧠 **旅行历史与记忆**: 支持历史行程保存、短期记忆、长期情景记忆和用户画像摘要。
- 🧩 **Knowledge Skills**: 根据旅行模式、偏好、交通方式等选择 Markdown skills，并注入规划上下文。
- 🎨 **现代化前端**: Vue 3 + TypeScript + Vite，提供旅行表单、结果页、知识库管理和记忆查看。
- 📦 **结构化结果**: 输出每日行程、景点、餐饮、住宿、天气、预算和总体建议。

## 🏗️ 技术栈

### 后端

- **API 框架**: FastAPI
- **Agent 编排**: LangChain Agent
- **数据模型**: Pydantic
- **地图服务**: AMap MCP / amap-mcp-server
- **知识库**: RAG + Chroma / Milvus / simple fallback
- **记忆存储**: SQLite + 进程内短期记忆
- **提示词与上下文**: prompt loader + context builder + skills selector

### 前端

- **框架**: Vue 3 + TypeScript
- **构建工具**: Vite
- **UI 组件库**: Ant Design Vue
- **地图展示**: 高德地图 JavaScript API
- **HTTP 客户端**: Axios

## 📁 项目结构

```text
ai-trip-planner/
├── backend/
│   ├── app/
│   │   ├── agents/
│   │   │   ├── context/                  # 规划上下文构造
│   │   │   ├── skills/                   # Markdown skills 加载、选择与组合
│   │   │   ├── langchain_trip_planner_agent.py
│   │   │   ├── middleware.py
│   │   │   └── tools.py
│   │   ├── api/
│   │   │   ├── main.py
│   │   │   └── routes/                   # trip / map / poi / knowledge / memory API
│   │   ├── memory/                       # 历史行程、短期记忆、用户画像
│   │   ├── models/                       # Pydantic schema
│   │   ├── prompts/                      # 系统提示词与模式提示词
│   │   ├── rag/                          # 知识库加载、切块、检索与摘要
│   │   ├── services/                     # AMap、图片、fallback 等服务
│   │   └── config.py
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── services/
│   │   ├── types/
│   │   └── views/
│   ├── package.json
│   └── vite.config.ts
└── README.md
```

## 🚀 快速开始

### 前提条件

- Python 3.10+
- Node.js 16+
- 高德地图 API Key
  - Web 服务 API Key
  - Web 端 JavaScript API Key
- LLM API Key
- 如使用 Chroma / Milvus，请准备对应依赖或服务

### 后端启动

推荐使用独立的 Python / Conda 环境运行后端。若本地已有专用环境，请先激活该环境；也可以根据 `requirements.txt` 自行创建虚拟环境。

```powershell
cd backend
python -m pip install -r requirements.txt
```

复制并配置环境变量：

```powershell
copy .env.example .env
```

至少需要配置：

```env
AMAP_API_KEY=your_amap_key
LLM_API_KEY=your_llm_key
LLM_BASE_URL=your_llm_base_url
LLM_MODEL_ID=your_model
```

启动后端：

```powershell
python -m uvicorn app.api.main:app --reload --host 0.0.0.0 --port 8000
```

后端文档地址：

```text
http://localhost:8000/docs
```

### 前端启动

```powershell
cd frontend
npm install
copy .env.example .env
npm run dev
```

浏览器访问：

```text
http://localhost:5173
```

## 📝 使用流程

1. 在首页填写旅行信息：
   - 目的地城市
   - 开始日期和结束日期
   - 旅行天数
   - 交通方式
   - 住宿偏好
   - 旅行偏好
   - 额外要求

2. 点击生成旅行计划。

3. 后端执行规划链路：
   - 解析本次 planning mode。
   - 根据请求选择并注入合适的 skills。
   - 构造包含任务、状态、Evidence、Memory、Skills、输出要求的上下文。
   - 调用 LangChain 旅行规划 Agent。
   - Agent 根据需要调用地图、天气、路线、酒店和 RAG 工具。
   - 对模型输出做 JSON 提取、normalize 和 schema 校验。

4. 前端展示结果：
   - 每日详细行程
   - 景点与地图标记
   - 酒店与餐饮建议
   - 天气信息
   - 预算与总体建议

## 🔧 核心实现

### 旅行规划 Agent

后端主规划入口是：

```text
POST /api/trip/plan
```

主链路由 `LangChainTripPlanner` 负责：

```python
from langchain.agents import create_agent
from app.model.factory import get_chat_model
from app.agents.tools import get_trip_planning_tools
from app.agents.middleware import get_agent_middleware
from app.utils.prompt_loader import load_trip_planner_prompt

agent = create_agent(
    model=get_chat_model(),
    tools=get_trip_planning_tools(),
    system_prompt=load_trip_planner_prompt("default"),
    middleware=get_agent_middleware(),
)
```

实际请求中，系统会在 `agent.invoke()` 前完成：

```text
TripRequest
  ↓
planning_mode 解析
  ↓
skills 选择与组合
  ↓
memory context 构造
  ↓
PlanningContextBuilder 渲染上下文
  ↓
LangChain Agent invoke
```

### 高德 MCP 接入

项目通过服务层间接使用高德 MCP：

```text
LangChain tools / FastAPI routes
  ↓
AmapService
  ↓
PersistentMCPCaller
  ↓
MCPClient
  ↓
amap-mcp-server
  ↓
高德地图服务
```

Agent 看到的是普通 LangChain tools，例如：

- `search_attractions`
- `search_hotels`
- `get_city_weather`
- `plan_route_between_addresses`
- `get_poi_detail`

这些工具内部会调用 `AmapService`，再由 `AmapService` 调用 MCP 工具：

- `maps_text_search`
- `maps_weather`
- `maps_direction_walking_by_address`
- `maps_direction_driving_by_address`
- `maps_direction_transit_integrated_by_address`
- `maps_geo`
- `maps_search_detail`

### RAG 知识库

知识库支持：

- 上传 `.txt` / `.md` / `.pdf` / `.csv`
- 文件级 MD5 去重
- 文档加载与切块
- Chroma / Milvus / simple provider
- dense / MQE / HyDE 检索策略
- 检索结果摘要后作为工具返回值进入 Agent 消息历史

### Memory 与 Skills

Memory 支持：

- `none`
- `avoid_repeats`
- `revisit`

记忆来源包括：

- 进程内短期记忆
- SQLite 历史行程
- 城市历史景点记忆
- 用户画像摘要

Skills 流程：

```text
SkillRegistry
  ↓
SkillLoader
  ↓
SkillSelector
  ↓
SkillComposer
  ↓
PlanningContextBuilder Skills section
```

## 📄 API 端点

主要接口：

- `POST /api/trip/plan` - 生成旅行计划
- `GET /api/trip/history` - 查看历史行程
- `GET /api/trip/memory` - 查看城市旅行记忆
- `GET /api/map/poi` - 搜索 POI
- `GET /api/map/weather` - 查询天气
- `POST /api/map/route` - 规划路线
- `POST /api/knowledge/upload` - 上传知识文件
- `GET /api/knowledge/list` - 查看知识库文件
- `DELETE /api/knowledge/delete/{file_id}` - 删除知识文件
- `GET /api/knowledge/search` - 调试知识库检索

完整 API 文档见：

```text
http://localhost:8000/docs
```

## 📜 开源协议

CC BY-NC-SA 4.0

## 🙏 致谢

- 本项目的早期智能体应用思路参考了 [HelloAgents / Datawhale Hello-Agents 教程](https://github.com/datawhalechina/Hello-Agents)。
- [高德地图开放平台](https://lbs.amap.com/) - 地图服务
- [amap-mcp-server](https://github.com/sugarforever/amap-mcp-server) - 高德地图 MCP 服务器

---

**智能旅行规划助手** - 让旅行计划更结构化、更可解释、更好落地 🌈
