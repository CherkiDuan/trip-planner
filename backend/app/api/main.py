"""
FastAPI主应用
这个文件是 FastAPI 项目的主入口文件，作用相当于：
创建并配置整个 Web 应用，把各个路由模块挂载进来，并定义应用启动、关闭、健康检查等基础行为。
作用很像 Spring Boot 里的 Application 启动类。

它主要做了这几件事：
读取项目配置
创建 FastAPI 应用对象
配置跨域 CORS
注册各个业务路由
定义应用启动和关闭时要执行的逻辑
提供根路径和健康检查接口
在直接运行该文件时，通过 uvicorn 启动服务
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from ..config import get_settings, validate_config, print_config
from ..services.amap_service import close_amap_service
from .routes import trip, poi, map as map_routes, knowledge, memory

# 获取配置
settings = get_settings()

# 创建了一个 FastAPI 应用对象 app
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="基于HelloAgents框架的智能旅行规划助手API",
    docs_url="/docs",   #api文档地址
    redoc_url="/redoc"  #redoc API文档地址
)

# 配置CORS中间件（给FastAPI应用加一个中间件）
# 可以把中间件理解成：在请求进入路由函数之前，和响应返回客户端之前，额外做的一层统一处理逻辑。
# CORS 中间件，它的作用是处理 跨域请求。因为前端和后端可能不在同一个域名或端口上，所以需要允许跨域访问。
app.add_middleware(
    CORSMiddleware, #CORS 中间件，它的作用是处理 跨域请求。
    allow_origins=settings.get_cors_origins_list(), #允许哪些前端来源访问当前 API。只有这些来源允许跨域请求。
    allow_credentials=True,
    allow_methods=["*"],    #允许所有 HTTP 方法跨域访问，如POST、GET、PUT等。
    allow_headers=["*"],
)

# 注册路由。这三行的作用是：把不同模块里的路由统一挂载到主应用上。
app.include_router(trip.router, prefix="/api")  #加上这里的prefix="/api"后，完整路径变成：/api/trip/plan，/api/trip/health等
app.include_router(poi.router, prefix="/api")
app.include_router(map_routes.router, prefix="/api")
app.include_router(knowledge.router, prefix="/api")
app.include_router(memory.router, prefix="/api")

#启动事件 startup_event：当FastAPI应用启动时会执行这个函数，主要是打印一些配置信息，并验证配置是否正确。
@app.on_event("startup")
async def startup_event():
    """应用启动事件"""
    print("\n" + "="*60)
    print(f"🚀 {settings.app_name} v{settings.app_version}")
    print("="*60)
    
    # 打印配置信息
    print_config()
    
    # 验证配置
    try:
        validate_config()
        print("\n✅ 配置验证通过")
    except ValueError as e:
        print(f"\n❌ 配置验证失败:\n{e}")
        print("\n请检查.env文件并确保所有必要的配置项都已设置")
        raise
    
    print("\n" + "="*60)
    print("📚 API文档: http://localhost:8000/docs")
    print("📖 ReDoc文档: http://localhost:8000/redoc")
    print("="*60 + "\n")

#关闭事件 shutdown_event：当FastAPI应用关闭时会执行这个函数，主要是打印一些提示信息。
@app.on_event("shutdown")
async def shutdown_event():
    """应用关闭事件"""
    close_amap_service()
    print("\n" + "="*60)
    print("👋 应用正在关闭...")
    print("="*60 + "\n")

#这是一个 GET 接口，对应根路径：/。当访问这个路径时，会返回一个包含应用名称、版本、状态和文档链接的 JSON 响应。
@app.get("/")
async def root():
    """根路径"""
    return {
        "name": settings.app_name,
        "version": settings.app_version,
        "status": "running",
        "docs": "/docs",
        "redoc": "/redoc"
    }

#另一个 GET 接口，用于健康检查。当访问这个路径时，会返回一个包含应用状态、名称和版本的 JSON 响应，表示应用当前是健康的。
@app.get("/health")
async def health():
    """健康检查"""
    return {
        "status": "healthy",
        "service": settings.app_name,
        "version": settings.app_version
    }


if __name__ == "__main__":
    import uvicorn
    
    #uvicorn 是一个 ASGI 服务器，用于运行 FastAPI 应用。当直接运行这个文件时，就会启动一个 Uvicorn 服务器来运行这个 FastAPI 应用。
    uvicorn.run(  
        "app.api.main:app", #去 app/api/main.py 这个模块里，找到名为 app 的 FastAPI 实例并运行它。
        host=settings.host, #设置监听地址
        port=settings.port, #设置监听端口
        reload=True
    )
