# Drop\_it · ComfyUI Seedance 2.0（火山方舟 Ark）视频生成节点

[中文](#中文) | [English](#english)

***

## 中文

面向 ComfyUI 的 Seedance 视频生成工作流节点集，基于火山方舟数据面 API v3 的「视频生成任务」接口进行异步提交与轮询，并将结果视频下载到 ComfyUI 输出目录。

### 项目介绍

Drop\_it 是我做的第一个 AI 编程插件 🎉\
它把「Seedance 2.0 视频生成」能力做成 ComfyUI 的一组节点，让你用工作流的方式把想法变成视频：写提示词、接入参考图/参考视频/参考音频、提交任务、等待完成、自动下载成品 🎬

为什么叫 Drop\_it：<https://www.bilibili.com/video/BV1wbwze5EwH/?spm_id_from=333.337.search-card.all.click&vd_source=8981918ef8a4428ca8bd6c94a8dd8f59>

\
天下苦即梦几万个排队还天天被插队久矣 😤

### 功能概览

- 文生视频、图生视频、多模态参考生视频（图/视频/音频混合）
- 支持图片 Base64 / 公网 URL / 预置素材（asset://）输入
- 支持音频 Base64 / 公网 URL / 预置素材（asset://）输入
- 参考视频支持公网 URL / 预置素材（asset://）输入
- 内置 TOS 上传节点：把本地视频上传到 TOS 并生成可访问 URL（用于 reference\_video）
- 提供 Files API 的上传/检索/列表/删除节点（便于文件管理）
- 全局 API Key 配置：在设置面板填一次，所有 Seedance 节点自动填充

### 鉴权与 Base URL（官方约定）

本插件默认使用火山方舟「数据面 API」：

- Base URL：`https://ark.cn-beijing.volces.com/api/v3`
- 鉴权：HTTP Header

```text
Authorization: Bearer $ARK_API_KEY
```

插件侧会优先使用节点输入的 `API密钥`，否则尝试读取环境变量 `ARK_API_KEY`。

### 安装

#### 手动安装

1. 将本目录复制到 `ComfyUI/custom_nodes/Drop_it/`
2. 重启 ComfyUI（首次启动会按 `requirements.txt` 安装依赖）
3. 在节点列表中可看到 `Seedance 2.0` 分类下的节点

#### ComfyUI Manager 安装

1. 打开 ComfyUI Manager → Install via Git URL
2. 粘贴仓库地址并安装
3. 重启 ComfyUI

### 快速开始（推荐工作流）

在部署好的comfyui中导入仓库中的Seedance-2-0-多模态工作流-2026_4_30.json即可快速开始！

#### 1）文生视频

使用节点：`Seedance 2.0 文生视频`

- 填 `API密钥`（或使用全局设置/环境变量）
- 填 `提示词`、`分辨率`、`视频比例`、`时长`
- 生成完成后，视频会保存到 ComfyUI 的输出目录，并在节点输出中提供 `视频URI`

#### 2）图生视频（首帧 / 首尾帧 / 参考图）

使用节点：`Seedance 2.0 图生视频`

- `参考图像`：直接连接 ComfyUI 的 IMAGE
- `图像角色`：
  - `first_frame`：首帧生视频
  - `last_frame`：尾帧（通常用于首尾帧场景）
  - `reference_image`：参考图生视频
- 插件会将图片按 `data:image/jpeg;base64,...` 形式内联到请求中

#### 3）多模态（图/视频/音频混合参考）

使用节点：`Seedance 2.0 多模态创作` 或 `Seedance 2.0 高级创作 (多路参考)`

- 参考图：IMAGE（会自动 Base64 内联）
- 参考音频：可传本地路径（会自动 Base64 内联），或传公网 URL / `asset://...`
- 参考视频：仅支持公网 URL / `asset://...`
  - 如果你只有本地视频：先用 `Seedance TOS 上传视频并生成URL` 得到 URL，再作为 `参考视频路径`/`参考视频N` 输入

### 节点说明

#### 生成节点（Seedance 2.0）

- Seedance 2.0 文生视频（Text → Video）
- Seedance 2.0 图生视频（Image → Video）
- Seedance 2.0 多模态创作（Text/Image/Video/Audio → Video）
- Seedance 2.0 高级创作 (多路参考)（最多 4 路视频、9 张图、4 段音频 + 资产列表）

通用参数要点（与官方接口字段一致）：

- `模型名称`：对应请求体 `model`（可填 Model ID 或 Endpoint ID）
- `分辨率`：`480p` / `720p` / `1080p`（不同模型支持范围不同，不支持时会报错或被忽略）
- `视频比例`：`adaptive` / `16:9` / `9:16` / `1:1` / `4:3` / `3:4` / `21:9`
- `时长`：整数秒，或 `-1`（让模型在允许范围内智能决定）
- `生成音频`：对应 `generate_audio`
- `包含水印`：对应 `watermark`
- `返回尾帧`：对应 `return_last_frame`
- `服务等级`：对应 `service_tier`（注意：官方文档说明 seedance 2.0 系列不支持离线推理）
- `联网搜索`：对应 `tools: [{ type: "web_search" }]`
- `回调地址`：对应 `callback_url`
- `安全标识`：对应 `safety_identifier`

#### 加载器

- Seedance 图像加载：从 ComfyUI input 目录选择/上传图片，并输出 IMAGE
- Seedance 视频加载：从 input 目录选择/上传视频（输出路径字符串）
- Seedance 音频加载：从 input 目录递归选择/上传音频（输出路径字符串）

#### TOS

- Seedance TOS 上传视频并生成URL：将本地视频 PUT 到 TOS，然后生成带有效期的可访问 URL，适合用于 `reference_video`

#### Files（官方 Files API）

用于文件管理（上传/检索/列表/删除），接口 Base URL 与鉴权同上。

- Seedance Files 上传：`POST /files`
- Seedance Files 检索：`GET /files/{file_id}`
- Seedance Files 列表：`GET /files`
- Seedance Files 删除：`DELETE /files/{file_id}`

说明：

- 官方「视频生成任务」的 `content.*.url` 目前支持：公网 URL、Base64、`asset://...`；不支持直接传 `file_id` 作为视频输入
- 对于大文件，尽量使用公网 URL / TOS / 素材库，避免 Base64 让请求体超过限制

### 官方接口速查（与本插件一致）

#### 视频生成任务 API

- 创建任务：`POST /contents/generations/tasks`
- 查询任务：`GET /contents/generations/tasks/{id}`
- 查询任务列表：`GET /contents/generations/tasks?page_num=...&page_size=...&filter.status=...&filter.task_ids=...&filter.model=...`
- 取消/删除任务：`DELETE /contents/generations/tasks/{id}`

注意点（来自官方说明）：

- 任务查询仅支持最近 7 天数据
- `DELETE` 仅能取消排队中（queued）的任务；成功/失败/超时的任务可删除记录
- 生成的视频 `video_url` 有有效期（通常 24 小时），建议及时转存

### 常见问题

#### 1）提示 API Key 错误

- 确认已获取火山方舟 API Key，并且模型已开通
- 检查 `API基础地址` 是否为 `https://ark.cn-beijing.volces.com/api/v3`

#### 2）参考视频报错 “must be provided as a web url”

- 参考视频不支持 Base64、本地路径、Files 的 `file_id`
- 使用公网 URL，或使用 `asset://...`，或先用 TOS 节点上传再生成 URL

#### 3）生成成功但视频打不开

- 官方生成链接存在有效期，建议及时下载/转存
- 插件会自动把视频下载到 ComfyUI 输出目录，可直接使用本地文件

### 安全提示

- 不要在公开工作流中明文保存/分享 API Key
- 请遵守平台与法律法规要求，禁止生成违规内容

***

## English

A ComfyUI node pack for Seedance video generation, built on Volcengine Ark (Data Plane API v3). It submits asynchronous “video generation tasks”, polls task status, and downloads the resulting video into ComfyUI’s output directory.

### About

Drop\_it is my very first AI-coding plugin 🎉\
It turns Seedance 2.0 video generation into a set of ComfyUI nodes so you can create videos with workflows: write a prompt, plug in reference images/videos/audio, submit a task, wait for completion, and automatically download the result 🎬

Why the name “Drop\_it”: I watched this video and got hooked by the “Drop it” vibe, so I used it as the plugin name 👉 <https://www.bilibili.com/video/BV1wbwze5EwH/?spm_id_from=333.337.search-card.all.click&vd_source=8981918ef8a4428ca8bd6c94a8dd8f59>

I want it to be useful in practice (how to send inputs, query tasks, and fetch results), and also a solid starting point for anyone building their first plugin ✨\
If you’ve suffered long queues and being cut in line… same here 😤

### Highlights

- Text-to-video, image-to-video, and multimodal reference (image/video/audio mixed)
- Image inputs via Base64 / public URL / preset assets (`asset://`)
- Audio inputs via Base64 / public URL / preset assets (`asset://`)
- Reference videos via public URL / preset assets (`asset://`)
- Built-in TOS uploader node: upload local videos to TOS and generate a usable URL (for `reference_video`)
- Files API nodes: upload/retrieve/list/delete (for file management)
- Global API Key setting: set once in Settings, auto-filled for all Seedance nodes

### Auth & Base URL (Official)

This plugin uses Ark Data Plane API by default:

- Base URL: `https://ark.cn-beijing.volces.com/api/v3`
- Auth: HTTP Header

```text
Authorization: Bearer $ARK_API_KEY
```

The plugin uses the node input `API密钥` first, otherwise it tries the `ARK_API_KEY` environment variable.

### Installation

#### Manual

1. Copy this directory into `ComfyUI/custom_nodes/Drop_it/`
2. Restart ComfyUI (dependencies are installed via `requirements.txt` on first run)
3. Find nodes under the `Seedance 2.0` category

#### ComfyUI Manager

1. Open ComfyUI Manager → Install via Git URL
2. Paste the repo URL and install
3. Restart ComfyUI

### Quick Start (Recommended)

#### 1) Text to Video

Node: `Seedance 2.0 文生视频`

- Fill `API密钥` (or use global settings / env var)
- Set `提示词`, `分辨率`, `视频比例`, `时长`
- The output video is saved to ComfyUI output directory, and `视频URI` is returned

#### 2) Image to Video (First/Last Frame or Reference Image)

Node: `Seedance 2.0 图生视频`

- `参考图像`: connect a ComfyUI IMAGE
- `图像角色`:
  - `first_frame`: first-frame generation
  - `last_frame`: last-frame (typically paired with first-frame)
  - `reference_image`: reference-image mode
- Images are embedded as `data:image/jpeg;base64,...`

#### 3) Multimodal References (Image/Video/Audio)

Node: `Seedance 2.0 多模态创作` or `Seedance 2.0 高级创作 (多路参考)`

- Images: IMAGE (auto Base64 embedded)
- Audio: local path (auto Base64 embedded), or public URL / `asset://...`
- Videos: only public URL / `asset://...`
  - If you only have a local video, upload it with `Seedance TOS 上传视频并生成URL` and use the returned URL

### Nodes

#### Generation Nodes (Seedance 2.0)

- Seedance 2.0 文生视频 (Text → Video)
- Seedance 2.0 图生视频 (Image → Video)
- Seedance 2.0 多模态创作 (Text/Image/Video/Audio → Video)
- Seedance 2.0 高级创作 (多路参考) (up to 4 videos, 9 images, 4 audios + asset list)

Common parameters (aligned with official request fields):

- `模型名称`: request body `model` (Model ID or Endpoint ID)
- `分辨率`: `480p` / `720p` / `1080p` (varies by model)
- `视频比例`: `adaptive` / `16:9` / `9:16` / `1:1` / `4:3` / `3:4` / `21:9`
- `时长`: integer seconds, or `-1` (model decides within allowed range)
- `生成音频`: `generate_audio`
- `包含水印`: `watermark`
- `返回尾帧`: `return_last_frame`
- `服务等级`: `service_tier` (official notes: Seedance 2.0 does not support offline tier)
- `联网搜索`: `tools: [{ type: "web_search" }]`
- `回调地址`: `callback_url`
- `安全标识`: `safety_identifier`

#### Loaders

- Seedance 图像加载: pick/upload an image from ComfyUI input dir and output IMAGE
- Seedance 视频加载: pick/upload a video from input dir (outputs a path string)
- Seedance 音频加载: recursively pick/upload audio from input dir (outputs a path string)

#### TOS

- Seedance TOS 上传视频并生成URL: PUT a local video to TOS and generate a time-limited accessible URL for `reference_video`

#### Files (Official Files API)

For file management (same Base URL and auth):

- Seedance Files 上传: `POST /files`
- Seedance Files 检索: `GET /files/{file_id}`
- Seedance Files 列表: `GET /files`
- Seedance Files 删除: `DELETE /files/{file_id}`

Notes:

- For video generation tasks, `content.*.url` supports public URL, Base64, and `asset://...` (video input does not accept `file_id`)
- For large files, prefer public URLs / TOS / asset library instead of Base64 to avoid request-size limits

### API Cheatsheet (Aligned with This Plugin)

#### Video Generation Task API

- Create: `POST /contents/generations/tasks`
- Retrieve: `GET /contents/generations/tasks/{id}`
- List: `GET /contents/generations/tasks?page_num=...&page_size=...&filter.status=...&filter.task_ids=...&filter.model=...`
- Cancel/Delete: `DELETE /contents/generations/tasks/{id}`

Important:

- Task query supports only the last 7 days
- `DELETE` can cancel only queued tasks; completed/failed/expired tasks can be deleted from history
- Output `video_url` is time-limited (often 24 hours); download or archive in time

### FAQ

#### 1) “Invalid API Key”

- Make sure you have a valid Ark API Key and the model is enabled for your account
- Ensure `API基础地址` is `https://ark.cn-beijing.volces.com/api/v3`

#### 2) “reference\_video must be provided as a web url”

- Reference videos do not support Base64/local path/Files `file_id`
- Use a public URL, `asset://...`, or upload via the TOS node and use the returned URL

#### 3) Video link expires / cannot be opened

- Official links may expire; download/archive in time
- This plugin automatically downloads videos into ComfyUI output directory

### Security

- Do not share your API Key in public workflows
- Follow platform policies and local laws; do not generate prohibited content

