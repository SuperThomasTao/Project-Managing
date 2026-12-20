# current/ — 当前桌宠形态参考图

复刻 `hub/pet-win.ps1`（浮窗）与 `hub/pet.ps1`（托盘）的现状。拍之前先读规范第 1 节。

## 命名

current__<状态>__<类型>__<WxH>@<缩放>.<ext>

状态：idle | connecting | offline | delivered | rejected
类型：still | frame | window | tray
缩放：1x / 2x 指倍图；dpi100 / dpi125 / dpi150 指 Windows 显示缩放

例：current__idle__window__180x180@dpi100.png

## 必交（约 26 个文件）

- [ ] GIF 首帧 480×480 与 128×128 各一张
- [ ] GIF 全 15 帧，480×480，frame-01..15
- [ ] 浮窗整窗 180×180：默认、交付气泡、打回气泡、Hub 离线、连接中
- [ ] 浮窗默认态 125% 与 150% 缩放各一张
- [ ] 托盘图标 32×32，交付气球通知截屏一张

## 现状备忘

- 浮窗 180×180，角色图元 128×128，上边距 14、下边距 25。
- cat.gif 是 480×480、15 帧、70/70/60 ms、无 alpha，背景是实心方块。
- 浮窗只显示 交付 / 进行 / 打回 三个计数；托盘多一个 待派；验收 两边都不显示。

## 不要

- 不要拷贝 cat.gif 进本目录，引用 ../../hub/assets/cat.gif。
- 不要 JPEG、不要桌面壁纸入镜、不要重压缩的 GIF。
