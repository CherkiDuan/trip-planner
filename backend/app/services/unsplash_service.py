"""Unsplash景点图片搜索服务，为景点补充展示图片。"""

import requests
from typing import List, Optional
from ..config import get_settings

class UnsplashService:
    """Unsplash 图片服务类。

    这个服务只负责按关键词找展示图，不参与旅行规划推理，也不影响 TripPlan schema。
    """
    #注意我们没有把 Unsplash 封装成 Tool 或 MCP 工具，而是直接在 API 路由中调用。
    #这是因为图片搜索不需要 Agent 的智能决策，只是一个简单的数据增强步骤。
    
    def __init__(self):
        """初始化 Unsplash API 配置。"""
        # access_key 来自 settings；未配置时请求会失败并被 search_photos 捕获为空列表。
        settings = get_settings()
        self.access_key = settings.unsplash_access_key
        self.base_url = "https://api.unsplash.com"
    
    def search_photos(self, query: str, per_page: int = 5) -> List[dict]:
        """
        搜索图片。

        调用 Unsplash search/photos，并把原始响应压缩成前端真正需要的少数字段。
        
        Args:
            query: 搜索关键词
            per_page: 每页数量
            
        Returns:
            图片列表
        """
        try:
            # 这里是普通 HTTP 请求，不走 MCP 或 LangChain tool。
            url = f"{self.base_url}/search/photos"
            params = {
                "query": query,
                "per_page": per_page,
                "client_id": self.access_key
            }
            
            response = requests.get(url, params=params, timeout=10)
            response.raise_for_status()
            
            data = response.json()
            results = data.get("results", [])
            
            # 提取图片 URL 和署名信息，避免前端直接依赖 Unsplash 原始响应结构。
            photos = []
            for photo in results:
                photos.append({
                    "id": photo.get("id"),
                    "url": photo.get("urls", {}).get("regular"),
                    "thumb": photo.get("urls", {}).get("thumb"),
                    "description": photo.get("description") or photo.get("alt_description"),
                    "photographer": photo.get("user", {}).get("name")
                })
            
            return photos
            
        except Exception as e:
            print(f"❌ Unsplash搜索失败: {str(e)}")
            return []
    
    def get_photo_url(self, query: str) -> Optional[str]:
        """
        获取单张图片 URL。

        这是给 POI 图片接口使用的便捷方法，只返回第一张 regular 图。

        Args:
            query: 搜索关键词

        Returns:
            图片URL
        """
        photos = self.search_photos(query, per_page=1)
        if photos:
            return photos[0].get("url")
        return None


# 全局服务实例
_unsplash_service = None


def get_unsplash_service() -> UnsplashService:
    """获取 Unsplash 服务单例。

    路由层通过这个函数复用同一个服务对象，避免每次请求重复读取配置。
    """
    global _unsplash_service
    
    if _unsplash_service is None:
        _unsplash_service = UnsplashService()
    
    return _unsplash_service
