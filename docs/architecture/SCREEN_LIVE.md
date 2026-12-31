# 实时屏幕画面

第十一步在截图查看之外增加按需实时画面。视频由手机上的 scrcpy 服务端
编码，代理透传 H.264 数据，控制面只转发，浏览器用原生 WebCodecs 解码；
项目不自行实现 H.264 编码器或解码器。

## 1. 启用条件

代理主机或镜像需要提供官方 `scrcpy-server` 及对应版本：

- 默认查找 `/usr/share/scrcpy/scrcpy-server`、
  `/usr/local/share/scrcpy/scrcpy-server`、`deploy/agent/scrcpy-server`；
- 可通过 `scrcpy_server_path` 指定文件；
- 版本优先使用 `scrcpy_version`，未配置时读取 `scrcpy --version`；
- 代理镜像通过系统包安装 scrcpy，只启用视频，关闭音频和输入控制。

找不到 server 或版本不匹配时，控制面返回 `scrcpy_unavailable` /
`scrcpy_version_unknown`，网页退回截图模式，不影响任务执行。

## 2. 代理协议

控制面通过已有代理连接发起请求：

- `screen_start`：`device_id`、`address`、`max_size`、`max_fps`、`bitrate`；
  代理核对设备在线和稳定身份后，每台设备只启动一个编码源，返回
  `screen_started`，包含 `codec`、`width`、`height`、`fps`；
- `screen_frame`：代理主动通知，包含 `device_id`、`keyframe`、`pts` 和
  base64 H.264 数据；关键帧前面附带最近一次 codec config；
- `screen_end`：编码源结束或出错时通知控制面；
- `screen_stop`：控制面请求停止；代理停止视频源、关闭 scrcpy 进程和 adb
  forward。

代理使用 `adb push` 部署 scrcpy-server，通过 `adb forward` 连接本地视频
端口，运行：
`com.genymobile.scrcpy.Server`，`audio=false video=true control=false`，
`tunnel_forward=true`，并限制 `max_size`、`max_fps`、`video_bit_rate`。
视频帧不写入磁盘、不录制、不写入日志，也不提供点击或滑动控制。

视频数据量比普通控制消息大，协议单条消息上限为 4 MiB。

## 3. 控制面会话

`coinpilot/control/screen_hub.py` 的 `ScreenHub` 管理每个设备一个编码会话：

- 第一观看者打开时启动代理会话；同一设备的其他观看者加入同一个会话，
  只编码一次；
- 新观看者先收到最近关键帧，之后才收到增量帧，避免解码器缺少参考帧；
- 每个观看者有独立有界队列，写满时丢弃最旧帧，慢观看者不会拖慢其他
  观看者；
- 最后一个观看者离开时立即调用 `screen_stop` 并清理会话；观看者长时间
  不读取（`idle_timeout`）也会结束会话；
- 代理连接断开或 `screen_end` 时通知所有观看者并清理；
- 控制面不解析或转码视频，只转发编码数据；会话状态只在内存中。

浏览器通过 `GET /api/devices/{id}/screen/stream` 订阅，需登录。响应为
`application/x-ndjson` 长流，每行一条 JSON：

- `{"type":"meta","codec":"avc1....","width":...,"height":...}`；
- `{"type":"frame","keyframe":true,"pts":...,"data":"<base64>"}`；
- `{"type":"ping"}`；
- `{"type":"end","error":"..."}`。

连接断开时 HTTP 处理退出并自动取消订阅，触发会话清理。

## 4. 网页播放和降级

- 检测浏览器是否提供 `VideoDecoder` 和 `EncodedVideoChunk`；不支持时禁用
  实时按钮并继续截图模式；
- 支持时点击“开启实时画面”，配置 `VideoDecoder`，把关键帧和增量帧送入
  解码器，输出帧绘制到 canvas；
- 解码队列积压时跳过非关键帧，优先保持低延迟；
- 流启动失败、解码失败、代理离线或设备身份不符时，停止实时流、显示原因
  并自动恢复截图刷新；
- 页面隐藏时主动断开实时流；返回页面后恢复截图模式，用户可再次开启；
- 全屏作用于包含实时 canvas 或截图的容器；
- 实时模式期间暂停截图轮询，并避免整页重绘破坏 canvas；停止后恢复截图。

## 5. 资源隔离和限制

- 只允许视频、关闭音频和输入控制；实时帧不落盘、不写日志；
- 帧率、最大分辨率和码率由网页/控制面请求，并由代理配置上限再次限制；
- 编码进程独立于任务进程，查看画面不改变作业状态；
- 代理负载过高或发送失败时停止会话，不让画面服务影响任务执行。

## 6. 测试和当前边界

自动化测试覆盖：

- 多观看者共用一个编码会话、关键帧重放和最后一人离开后的清理；
- 空闲超时、代理结束通知、启动失败返回明确错误；
- 代理屏源幂等启动、参数上限裁剪、帧通知和结束清理；
- H.264 SPS 解析分辨率、profile/level codec 字符串；
- 真实回环连接下 Hub → AgentServer → AgentClient → ScreenManager 的
  启动、帧转发和停止；
- 浏览器媒体流 NDJSON 的 meta/frame/end、未登录 401 和 503 降级。

已在两台真机（Android 12 / Android 10）和代理容器内使用 scrcpy-server 3.1
完成真机联调，确认并修正了以下协议细节：

- 官方 `scrcpy-server` 发行包是包含 `classes.dex` 的 zip，推送前需提取为
  裸 dex，否则 ART 报 `ClassNotFoundException`；
- 服务端抽象 socket 名为 `scrcpy_%08x`（8 位十六进制补齐）；
- 视频流前缀为 1 字节哑字节 + 64 字节设备名 + 12 字节编码信息
  （`h264`/宽/高，大端），之后是带 PTS/flags 和大小的视频包；
- `tunnel_forward=true` 时 adb forward 在服务端未就绪前会立即断开连接，
  必须等到服务端首字节后才接受视频连接。

两台真机均可返回 H.264 meta 与关键帧/增量帧；两个观看者共享一个编码
会话，最后一人离开后设备端 scrcpy 进程和 adb forward 均被清理。已用
Edge（Playwright 无头，1280px 桌面与 360px 移动视口）验证 WebCodecs
播放、双观看者解码、无 WebCodecs/流失败/缓存截图三种降级提示，以及
分辨率/帧率/码率上限裁剪；真实 Android/iOS 手机浏览器人工冒烟尚未进行，
失败时页面会退回截图。
