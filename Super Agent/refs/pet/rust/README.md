# rust/ — Rust 版桌宠形态参考图

重新设计的目标形态。规格、尺寸、调色板见规范第 2 节。

## 命名

rust__<类别>__<对象>__<WxH>@<档位>.<ext>

类别：turnaround | expression | motion | sprite | palette | ui
档位：1x / 2x / 3x（sprite）、dpi100（ui）

例：rust__turnaround__front__1024x1024.png
    rust__sprite__idle__128@1x.png

## 必交

- [ ] 三视图 4 张：front / side / back / threequarter，1024×1024 透明底
- [ ] 表情表 1 张：8 格（待派、进行、验收、打回、交付、离线、连接中、静音）
- [ ] 动作分镜 6 张：idle / working / delivered / rejected / offline / connecting
- [ ] sprite 三档：128@1x、256@2x、384@3x，每动作一套
- [ ] 色卡：board-light、board-dark、character 各 1 张 + tokens.json
- [ ] UI 稿 6 张：idle / delivered / hover / menu / muted / dragging

## 状态映射

待派 / 进行 → warn，验收 / 交付 → ok，打回 → bad，离线 → muted。色值见 tokens.json。

## 不要

- 不要 JPEG、不要白底稿、不要系统拉伸的放大图。
- 不要只交一张成品图，三视图、表情、分镜、sprite 四类缺一不可。
