# Codex Skills

每个目录都是一个独立的技能。安装时选择所需的技能目录，保留其中的文件结构。

| 技能 | 用途 |
| --- | --- |
| [从愿望到交付 · `wish-to-delivery`](./wish-to-delivery/) | 从一句想法开始，澄清关键需求，编写 Spec，分阶段试用、验证和交付。支持项目看板和版本管理。 |
| [角色建模与动作参考 · `character-motion-reference`](./character-motion-reference/) | v1.11.0 · 新角色先确认概念图。复杂动作先做连续三维模拟，检查关节与握持，从中提取关键帧，配合人物概念图和逐格提示词生成动作图。支持预演、返修和续做。 |

## 使用示例

安装后，在 Codex 对话中输入以下内容即可开始。

> $wish-to-delivery 我想做一个睡前用的阅读器，关灯后也能继续听。先帮我理清需求，写一份 Spec，暂时不用开发。

[查看技能说明](./wish-to-delivery/SKILL.md)

**从新角色开始**

> $character-motion-reference 设计一位会操控风的信使，做一套后撤步拔刀斩分解图，看看效果。

第一轮只展示人物概念图 M01，等你确认这一版。已有定稿可以直接沿用。接下来按人物和佩刀比例做三维预演，核对肩肘腕、脚底支撑、握柄手与控鞘手。再从预演中提取对应机位的关键帧，和人物原图一起交给生图工具。成图逐格对照这两份参考。只想看预演时可以说“先给我看三维动作，暂时不画成品”。

[三维模拟与关键帧](./character-motion-reference/references/previs.md) · [腰佩刀示例](./character-motion-reference/references/waist-draw.json)

**看完样图再补充**

> 保留 A 的短披肩，颜色用 B 的。她平时背大剑，只有这次翻滚要把披肩收起来。

**给已有角色追加动作**

> $character-motion-reference 给图里的角色加一个双手大剑横斩，沿用她的服装和武器，只补这个动作的参考图。

**先看动作能不能接上**

> $character-motion-reference 她用长柄锤砸空了，想顺势护住同伴。先给我看一小段，重点看锤头怎么收回来。

只需描述想看到的效果。只讨论或只要文字时不会自动出图。整段会从发力推到收势或下一招，有三维采样时还能检查两拍之间的急转、急停和绕轴翻转。

[查看角色技能](./character-motion-reference/SKILL.md) · [动势与惯性](./character-motion-reference/references/continuity.md) · [长柄锤示例](./character-motion-reference/references/hammer.json)
