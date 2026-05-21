---
name: 预算型公共交通路线
description: 适合预算优先且以公共交通出行为主的旅行规划。
enabled: true
priority: 5
fallback: false
primary_triggers:
  planning_modes: [budget]
  keywords_any: [预算, 省钱, 低成本, 便宜, 控制花费, 性价比]
secondary_triggers:
  transportation_any: [公共交通, 地铁, 公交]
  keywords_any: [通勤方便, 少换乘, 低门票]
  min_days: 1
  max_days: 5
---
- 优先选择地铁或公交直达、换乘次数少的景点，并按同线路串联。
- 景点选择偏向免费或低门票项目，避免高额门票与远距离打车。
- 用餐优先交通站点附近的本地简餐，减少专程绕路找店。
- 住宿优先地铁站步行可达、去核心区域通勤稳定的片区。
