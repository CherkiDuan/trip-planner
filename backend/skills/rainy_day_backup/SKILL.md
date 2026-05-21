---
name: 雨天备选路线
description: 用于雨天或天气不稳时的室内优先与回退方案。
enabled: true
priority: 4
fallback: false
primary_triggers:
  keywords_any: [雨天, 下雨, 降雨, 天气不好]
secondary_triggers:
  keywords_any: [室内, 备选]
  min_days: 1
  max_days: 6
---
- 雨天优先室内博物馆、展馆、商场或有连廊的区域，不把关键体验压在户外。
- 每半天准备至少 1 个室内替代点，保证天气回退后仍能成行。
- 缩短单段步行距离，优先选择地铁直达或出站即达的点位。
- 行程说明中应明确雨具提醒和天气变化时的切换顺序。
