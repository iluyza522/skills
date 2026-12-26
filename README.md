# Codex Skills

每个目录都是一个独立的技能。安装时选择所需的技能目录，保留其中的文件结构。

| 技能 | 用途 |
| --- | --- |
| [从愿望到交付 · `wish-to-delivery`](./wish-to-delivery/) | 从一句想法开始，澄清关键需求，编写 Spec，分阶段试用、验证和交付。支持项目看板和版本管理。 |
| [角色建模与动作参考 · `character-motion-reference`](./character-motion-reference/) | v1.9.0 · 用样图确认造型，先设计整段动势、武器惯性和收势，再按需安排姿势、机位与检测。支持局部返修、追加动作和复用图集。 |

## 使用示例

安装后，在 Codex 对话中输入以下内容即可开始。

> $wish-to-delivery 我想做一个睡前用的阅读器，关灯后也能继续听。先帮我理清需求，写一份 Spec，暂时不用开发。

[查看技能说明](./wish-to-delivery/SKILL.md)

**从新角色开始**

> $character-motion-reference 我只想到一位会操控风的信使。先问我几个问题，帮我把造型和招牌动作想清楚，暂时别画。

**看完样图再补充**

> 保留 A 的短披肩，颜色用 B 的。她平时背大剑，只有这次翻滚要把披肩收起来。

**给已有角色追加动作**

> $character-motion-reference 给图里的角色加一个双手大剑横斩，沿用她的服装和武器，只补这个动作的参考图。

**先看动作能不能接上**

> $character-motion-reference 她用长柄锤砸空了，想顺势护住同伴。先给我看一小段，重点看锤头怎么收回来。

只需描述想看到的效果。单图选最有表现力的一刻，整段会从发力推到收势或下一招。有三维采样时还能检查两拍之间的急转、急停和绕轴翻转。

[查看角色技能](./character-motion-reference/SKILL.md) · [动势与惯性](./character-motion-reference/references/continuity.md) · [长柄锤示例](./character-motion-reference/references/hammer.json)
