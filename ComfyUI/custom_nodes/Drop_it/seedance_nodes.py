import os
import time
import base64
import asyncio
import hashlib
import hmac
import datetime
import mimetypes
import urllib.parse
import aiohttp
import torch
import numpy as np
import folder_paths
from PIL import Image, ImageOps
from io import BytesIO
from typing import Dict, Any, Tuple, List

# 全局默认配置
DEFAULT_API_BASE = "https://ark.cn-beijing.volces.com/api/v3"
DEFAULT_API_ENDPOINT = "/contents/generations/tasks"
DEFAULT_MODEL = "doubao-seedance-2.0-260128"
DEFAULT_TIMEOUT = 1200  # 生成超时时间（秒）
POLL_INTERVAL = 5      # 状态轮询间隔（秒）
SUPPORTED_RESOLUTIONS = ["480p", "720p", "1080p"]
SUPPORTED_DURATIONS = ["5", "10", "15", "4", "8", "12", "-1"]
SUPPORTED_FPS = ["24", "30", "60"]
SUPPORTED_ASPECT_RATIOS = ["adaptive", "1:1", "16:9", "9:16", "4:3", "3:4", "21:9"]

def _seedance_utc_amz_date(now: datetime.datetime | None = None) -> Tuple[str, str]:
    now = now or datetime.datetime.utcnow()
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    return amz_date, date_stamp


def _seedance_sha256_hex_from_file(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _seedance_hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _seedance_sigv4_signing_key(secret_key: str, date_stamp: str, region: str, service: str) -> bytes:
    k_date = _seedance_hmac_sha256(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = hmac.new(k_date, region.encode("utf-8"), hashlib.sha256).digest()
    k_service = hmac.new(k_region, service.encode("utf-8"), hashlib.sha256).digest()
    k_signing = hmac.new(k_service, b"aws4_request", hashlib.sha256).digest()
    return k_signing


def _seedance_uri_encode(path: str) -> str:
    return urllib.parse.quote(path, safe="/~")


def _seedance_query_encode(params: Dict[str, str]) -> str:
    items = sorted((k, params[k]) for k in params.keys())
    return "&".join(
        f"{urllib.parse.quote(str(k), safe='~')}={urllib.parse.quote(str(v), safe='~')}"
        for k, v in items
    )


def _seedance_tos_build_url(bucket: str, endpoint: str, object_key: str, virtual_hosted: bool = True, https: bool = True) -> Tuple[str, str, str]:
    scheme = "https" if https else "http"
    object_key = object_key.lstrip("/")
    if virtual_hosted:
        host = f"{bucket}.{endpoint}"
        path = "/" + object_key
    else:
        host = endpoint
        path = "/" + bucket + "/" + object_key
    return scheme, host, path


def _seedance_tos_put_object(
    access_key: str,
    secret_key: str,
    region: str,
    service: str,
    endpoint: str,
    bucket: str,
    object_key: str,
    file_path: str,
    payload_hash: str,
    content_type: str,
    virtual_hosted: bool,
    https: bool,
) -> Tuple[str, str, str]:
    amz_date, date_stamp = _seedance_utc_amz_date()
    scheme, host, path = _seedance_tos_build_url(bucket, endpoint, object_key, virtual_hosted=virtual_hosted, https=https)
    canonical_uri = _seedance_uri_encode(path)

    canonical_headers = (
        f"content-type:{content_type}\n"
        f"host:{host}\n"
        f"x-amz-content-sha256:{payload_hash}\n"
        f"x-amz-date:{amz_date}\n"
    )
    signed_headers = "content-type;host;x-amz-content-sha256;x-amz-date"
    canonical_request = (
        "PUT\n"
        f"{canonical_uri}\n"
        "\n"
        f"{canonical_headers}\n"
        f"{signed_headers}\n"
        f"{payload_hash}"
    )
    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = (
        "AWS4-HMAC-SHA256\n"
        f"{amz_date}\n"
        f"{credential_scope}\n"
        f"{hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()}"
    )
    signing_key = _seedance_sigv4_signing_key(secret_key, date_stamp, region, service)
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    authorization = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    url = f"{scheme}://{host}{canonical_uri}"
    return url, authorization, amz_date


def _seedance_tos_presign_get_url(
    access_key: str,
    secret_key: str,
    region: str,
    service: str,
    endpoint: str,
    bucket: str,
    object_key: str,
    expires: int,
    virtual_hosted: bool,
    https: bool,
) -> str:
    amz_date, date_stamp = _seedance_utc_amz_date()
    scheme, host, path = _seedance_tos_build_url(bucket, endpoint, object_key, virtual_hosted=virtual_hosted, https=https)
    canonical_uri = _seedance_uri_encode(path)
    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"

    query: Dict[str, str] = {
        "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
        "X-Amz-Credential": f"{access_key}/{credential_scope}",
        "X-Amz-Date": amz_date,
        "X-Amz-Expires": str(int(expires)),
        "X-Amz-SignedHeaders": "host",
    }
    canonical_query = _seedance_query_encode(query)
    canonical_headers = f"host:{host}\n"
    signed_headers = "host"
    canonical_request = (
        "GET\n"
        f"{canonical_uri}\n"
        f"{canonical_query}\n"
        f"{canonical_headers}\n"
        f"{signed_headers}\n"
        "UNSIGNED-PAYLOAD"
    )
    string_to_sign = (
        "AWS4-HMAC-SHA256\n"
        f"{amz_date}\n"
        f"{credential_scope}\n"
        f"{hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()}"
    )
    signing_key = _seedance_sigv4_signing_key(secret_key, date_stamp, region, service)
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    query["X-Amz-Signature"] = signature
    return f"{scheme}://{host}{canonical_uri}?{_seedance_query_encode(query)}"


def _seedance_sanitize_url(url: str) -> str:
    if not url:
        return ""
    if url.startswith("data:"):
        if ";base64," in url:
            return url.split(";base64,", 1)[0] + ";base64,(omitted)"
        return "data:(omitted)"
    return url


def _seedance_extract_fps(result_data: Dict[str, Any]) -> float:
    v = result_data.get("framespersecond")
    if v is None:
        v = result_data.get("frames_per_second")
    if v is None:
        v = result_data.get("fps")
    try:
        return float(v)
    except Exception:
        return 0.0


def _seedance_build_summary(params: Dict[str, Any], result_data: Dict[str, Any]) -> str:
    model = params.get("model", "")
    resolution = params.get("resolution", "")
    ratio = params.get("ratio", "")
    duration = params.get("duration", "")
    seed = params.get("seed", -1)
    watermark = params.get("watermark", False)
    generate_audio = params.get("generate_audio", True)
    created_at = result_data.get("created_at")
    updated_at = result_data.get("updated_at")
    fps = _seedance_extract_fps(result_data)

    prompt_text = ""
    for item in params.get("content", []) or []:
        if item.get("type") == "text":
            prompt_text = item.get("text", "")
            break

    refs: List[str] = []
    for item in params.get("content", []) or []:
        t = item.get("type")
        if t == "text":
            continue
        role = item.get("role", "")
        if t == "video_url":
            u = _seedance_sanitize_url(item.get("video_url", {}).get("url", ""))
            refs.append(f"{role}: {u}")
        elif t == "image_url":
            u = _seedance_sanitize_url(item.get("image_url", {}).get("url", ""))
            refs.append(f"{role}: {u}")
        elif t == "audio_url":
            u = _seedance_sanitize_url(item.get("audio_url", {}).get("url", ""))
            refs.append(f"{role}: {u}")

    lines: List[str] = []
    if model:
        lines.append(f"模型: {model}")
    if resolution or ratio or duration:
        lines.append(f"分辨率: {resolution} | 比例: {ratio} | 时长: {duration}")
    if fps:
        lines.append(f"帧率: {fps}")
    lines.append(f"种子: {seed}")
    lines.append(f"生成音频: {generate_audio} | 水印: {watermark}")
    if created_at is not None:
        lines.append(f"创建时间戳: {created_at}")
    if updated_at is not None:
        lines.append(f"更新时间戳: {updated_at}")
    if prompt_text:
        lines.append(f"提示词: {prompt_text}")
    if refs:
        lines.append("参考输入:")
        lines.extend(refs)
    return "\n".join(lines)


def _seedance_build_ui(filename: str, result_data: Dict[str, Any], summary: str) -> Dict[str, Any]:
    fps = _seedance_extract_fps(result_data)
    gif_item: Dict[str, Any] = {"filename": filename, "subfolder": "", "type": "output"}
    if fps:
        gif_item["frame_rate"] = fps
    return {"gifs": [gif_item], "text": [summary]}


def tensor_to_base64(tensor: torch.Tensor) -> str:
    """将ComfyUI的IMAGE张量转换为base64编码的JPG图片"""
    if tensor is None:
        return ""
    # 取批次中的第一张图片
    if tensor.ndim == 4:
        tensor = tensor[0]
    # 张量转PIL图片（ComfyUI IMAGE格式：[H,W,C]，RGB通道，0-1值域）
    array = (tensor.cpu().numpy() * 255).astype("uint8")
    img = Image.fromarray(array)
    # 转base64编码
    buffer = BytesIO()
    img.save(buffer, format="JPEG", quality=95)
    return base64.b64encode(buffer.getvalue()).decode("utf-8")


def tensors_to_base64_list(tensors: torch.Tensor) -> list:
    """将ComfyUI的IMAGE张量批次转换为base64编码列表"""
    if tensors is None:
        return []
    base64_list = []
    if tensors.ndim == 4:
        for i in range(tensors.shape[0]):
            tensor = tensors[i]
            array = (tensor.cpu().numpy() * 255).astype("uint8")
            img = Image.fromarray(array)
            buffer = BytesIO()
            img.save(buffer, format="JPEG", quality=95)
            base64_list.append(base64.b64encode(buffer.getvalue()).decode("utf-8"))
    else:
        base64_list.append(tensor_to_base64(tensors))
    return base64_list


def file_to_base64(file_path: str) -> str:
    """将本地文件转换为base64编码"""
    if not file_path or not os.path.exists(file_path):
        return ""
    with open(file_path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def process_media_input(path_or_id, role):
    """处理各种形式的媒体输入（URL, File ID, Asset ID, 本地路径）"""
    if not path_or_id:
        return None
    
    # 处理 "role:file_id" 或 "role:asset_id" 格式
    if ":" in path_or_id and not path_or_id.startswith("http") and not path_or_id.startswith("asset://") and not path_or_id.startswith("data:"):
        parts = path_or_id.split(":", 1)
        # 支持所有官方定义的角色
        if parts[0] in ["reference_video", "reference_image", "reference_audio", "first_frame", "last_frame"]:
            role = parts[0]
            path_or_id = parts[1]

    media_type = ""
    if "video" in role: media_type = "video_url"
    elif "image" in role or "frame" in role: media_type = "image_url"
    elif "audio" in role: media_type = "audio_url"
    
    if not media_type:
        return None

    if "video" in role and path_or_id.startswith("file-"):
        raise Exception("参考视频不支持直接使用 Files API 的 file_id（file-xxx）。请使用公网视频 URL（http/https）或素材库 ID（asset://xxx）。")

    if "video" in role and os.path.exists(path_or_id):
        raise Exception("参考视频暂不支持直接传入本地路径。请先将视频上传为公网可访问 URL（http/https）或使用素材库 ID（asset://xxx）。")

    if path_or_id.startswith("http") or path_or_id.startswith("asset://"):
        return {"type": media_type, media_type: {"url": path_or_id}, "role": role}
    elif path_or_id.startswith("data:"):
        return {"type": media_type, media_type: {"url": path_or_id}, "role": role}
    elif os.path.exists(path_or_id):
        # 本地路径，转 Base64
        b64 = file_to_base64(path_or_id)
        if b64:
            prefix = ""
            if "video" in role: prefix = "data:video/mp4;base64,"
            elif "image" in role: prefix = "data:image/jpeg;base64,"
            elif "audio" in role: prefix = "data:audio/mpeg;base64,"
            return {"type": media_type, media_type: {"url": f"{prefix}{b64}"}, "role": role}
    return None


class SeedanceAPIClient:
    """火山引擎方舟 Seedance 2.0 API 客户端"""
    def __init__(self, api_key: str, api_base: str):
        # 优先使用传入的 api_key，如果没有则尝试从环境变量获取
        self.api_key = (api_key or os.environ.get("ARK_API_KEY") or "").strip()
        self.api_base = api_base.rstrip("/")
        if not self.api_key:
            raise Exception("未找到 API Key。请在节点中输入、在 ComfyUI 设置中配置全局密钥，或设置环境变量 ARK_API_KEY。")
        
        self.headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }

    async def submit_task(self, params: Dict[str, Any]) -> str:
        """提交视频生成任务，返回任务ID"""
        url = f"{self.api_base}/contents/generations/tasks"
        print(f"[Seedance 2.0] 提交参数: model={params.get('model')}, content_count={len(params.get('content', []))}, ratio={params.get('ratio')}")
        
        # 检查是否包含 data: 协议的 Base64 视频，如果有，打印警告
        for item in params.get("content", []):
            if item.get("type") == "video_url":
                video_url = item.get("video_url", {}).get("url", "")
                if video_url.startswith("data:"):
                    print(f"[Seedance 2.0] 警告: 正在发送 Base64 视频数据。如果 API 报错 400 'reference_video must be provided as a web url'，请使用公网 URL（http/https）或素材库 ID（asset://xxx）。")

        async with aiohttp.ClientSession() as session:
            async with session.post(url, headers=self.headers, json=params) as resp:
                if not resp.ok:
                    error_text = await resp.text()
                    print(f"[Seedance 2.0] 提交失败详情: {error_text}")
                    if resp.status == 400 and "reference_video must be provided as a web url" in error_text:
                        raise Exception(f"提交任务失败: 参考视频仅支持公网视频 URL（http/https）或素材库 ID（asset://xxx）。错误详情: {error_text}")
                    raise Exception(f"提交任务失败: HTTP {resp.status} - {error_text}")
                data = await resp.json()
                task_id = data.get("id")
                if not task_id:
                    raise Exception(f"API 响应未包含任务ID: {data}")
                return task_id

    async def upload_file_object(
        self,
        file_path: str,
        purpose: str = "user_data",
        expire_at: int = 0,
        preprocess_video_fps: float = 0.0,
        preprocess_video_model: str = "",
    ) -> Dict[str, Any]:
        url = f"{self.api_base}/files"
        print(f"[Seedance 2.0] 正在上传文件: {file_path}, 用途: {purpose}")

        if not os.path.exists(file_path):
            raise FileNotFoundError(f"未找到要上传的文件: {file_path}")

        data = aiohttp.FormData()
        data.add_field("purpose", purpose)
        if expire_at and int(expire_at) > 0:
            data.add_field("expire_at", str(int(expire_at)))
        if preprocess_video_fps and float(preprocess_video_fps) > 0:
            data.add_field("preprocess_configs[video][fps]", str(float(preprocess_video_fps)))
        if preprocess_video_model and str(preprocess_video_model).strip():
            data.add_field("preprocess_configs[video][model]", str(preprocess_video_model).strip())

        headers = self.headers.copy()
        del headers["Content-Type"]

        async with aiohttp.ClientSession() as session:
            with open(file_path, "rb") as f:
                data.add_field("file", f, filename=os.path.basename(file_path))
                async with session.post(url, headers=headers, data=data) as resp:
                    if not resp.ok:
                        error_text = await resp.text()
                        print(f"[Seedance 2.0] 文件上传失败: {error_text}")
                        raise Exception(f"文件上传失败: HTTP {resp.status} - {error_text}")
                    return await resp.json()

    async def upload_file(
        self,
        file_path: str,
        purpose: str = "user_data",
        expire_at: int = 0,
        preprocess_video_fps: float = 0.0,
        preprocess_video_model: str = "",
    ) -> str:
        """上传本地文件到火山引擎 Files API，返回 file_id"""
        res_data = await self.upload_file_object(
            file_path=file_path,
            purpose=purpose,
            expire_at=expire_at,
            preprocess_video_fps=preprocess_video_fps,
            preprocess_video_model=preprocess_video_model,
        )
        file_id = res_data.get("id")
        if not file_id:
            raise Exception(f"上传成功但未返回 File ID: {res_data}")
        print(f"[Seedance 2.0] 文件上传成功，ID: {file_id}")
        return file_id

    async def retrieve_file(self, file_id: str) -> Dict[str, Any]:
        url = f"{self.api_base}/files/{file_id}"
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=self.headers) as resp:
                if not resp.ok:
                    error_text = await resp.text()
                    raise Exception(f"检索文件失败: HTTP {resp.status} - {error_text}")
                return await resp.json()

    async def list_files(self, after: str = "", limit: int = 100, purpose: str = "", order: str = "desc") -> Dict[str, Any]:
        url = f"{self.api_base}/files"
        params: Dict[str, Any] = {}
        if after and after.strip():
            params["after"] = after.strip()
        if limit:
            params["limit"] = int(limit)
        if purpose and purpose.strip():
            params["purpose"] = purpose.strip()
        if order and order.strip():
            params["order"] = order.strip()
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=self.headers, params=params) as resp:
                if not resp.ok:
                    error_text = await resp.text()
                    raise Exception(f"查询文件列表失败: HTTP {resp.status} - {error_text}")
                return await resp.json()

    async def delete_file(self, file_id: str) -> Dict[str, Any]:
        url = f"{self.api_base}/files/{file_id}"
        async with aiohttp.ClientSession() as session:
            async with session.delete(url, headers=self.headers) as resp:
                if not resp.ok:
                    error_text = await resp.text()
                    raise Exception(f"删除文件失败: HTTP {resp.status} - {error_text}")
                return await resp.json()

    async def get_task_status(self, task_id: str) -> Dict[str, Any]:
        """查询任务生成状态"""
        url = f"{self.api_base}/contents/generations/tasks/{task_id}"
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=self.headers) as resp:
                if not resp.ok:
                    error_text = await resp.text()
                    raise Exception(f"查询状态失败: HTTP {resp.status} - {error_text}")
                return await resp.json()

    async def wait_for_completion(self, task_id: str, timeout: int, poll_interval: int = POLL_INTERVAL) -> Dict[str, Any]:
        """轮询等待任务完成"""
        start_time = time.time()
        while time.time() - start_time < timeout:
            status_data = await self.get_task_status(task_id)
            status = status_data.get("status", "").lower()
            if status == "succeeded":
                return status_data
            elif status in ["failed", "cancelled"]:
                error_msg = status_data.get("error", {}).get("message", "未知错误")
                raise Exception(f"任务生成失败: {error_msg}")
            
            # 打印进度（如果API提供）
            progress = status_data.get("progress")
            if progress is not None:
                print(f"[Seedance 2.0] 任务进度: {progress}%")
                
            await asyncio.sleep(poll_interval)
        raise Exception(f"任务超时: {timeout} 秒内未完成生成")

    async def download_video(self, video_url: str, save_path: str) -> str:
        """下载生成的视频到本地"""
        async with aiohttp.ClientSession() as session:
            async with session.get(video_url) as resp:
                if not resp.ok:
                    raise Exception(f"下载视频失败: HTTP {resp.status}")
                with open(save_path, "wb") as f:
                    f.write(await resp.read())
                return save_path


class Seedance_ImageLoader:
    """Seedance 图像加载器 - 支持预览、上传和手动路径输入"""
    @classmethod
    def INPUT_TYPES(s):
        input_dir = folder_paths.get_input_directory()
        files = [f for f in os.listdir(input_dir) if os.path.isfile(os.path.join(input_dir, f))]
        return {
            "required": {
                "图像": (sorted(files), {"image_upload": True}),
            },
            "optional": {
                "手动路径": ("STRING", {"default": ""}),
            }
        }

    CATEGORY = "Seedance 2.0/加载器"
    RETURN_TYPES = ("IMAGE", "MASK", "STRING")
    RETURN_NAMES = ("图像", "遮罩", "路径")
    FUNCTION = "load_image"

    def load_image(self, 图像, 手动路径=""):
        if 手动路径 and 手动路径.strip():
            image_path = 手动路径.strip()
        else:
            image_path = folder_paths.get_annotated_filepath(图像)
        
        if not os.path.exists(image_path):
            raise FileNotFoundError(f"未找到图像文件: {image_path}")

        i = Image.open(image_path)
        i = ImageOps.exif_transpose(i)
        image = i.convert("RGB")
        image = np.array(image).astype(np.float32) / 255.0
        image = torch.from_numpy(image)[None,]
        if 'A' in i.getbands():
            mask = np.array(i.getchannel('A')).astype(np.float32) / 255.0
            mask = 1. - torch.from_numpy(mask)
        else:
            mask = torch.zeros((64, 64), dtype=torch.float32, device="cpu")
        return (image, mask, image_path)


class Seedance_VideoLoader:
    """Seedance 视频加载器 - 支持从输入目录选择视频或手动输入路径"""
    @classmethod
    def INPUT_TYPES(s):
        input_dir = folder_paths.get_input_directory()
        files = [f for f in os.listdir(input_dir) if os.path.isfile(os.path.join(input_dir, f))]
        return {
            "required": {
                "视频": (sorted(files), {"video_upload": True}),
            },
            "optional": {
                "手动路径": ("STRING", {"default": ""}),
            }
        }

    CATEGORY = "Seedance 2.0/加载器"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("视频路径",)
    FUNCTION = "load_video"

    def load_video(self, 视频, 手动路径=""):
        if 手动路径 and 手动路径.strip():
            video_path = 手动路径.strip()
        else:
            video_path = folder_paths.get_annotated_filepath(视频)

        if video_path.startswith("http") or video_path.startswith("asset://"):
            return (video_path,)

        if not os.path.exists(video_path):
            raise FileNotFoundError(f"未找到视频文件: {video_path}")

        return (video_path,)


class Seedance2_0_TOSUploadVideoURL:
    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {
                "AccessKey": ("STRING", {"multiline": False, "default": ""}),
                "SecretKey": ("STRING", {"multiline": False, "default": "", "password": True}),
                "Region": ("STRING", {"default": "cn-beijing"}),
                "Endpoint": ("STRING", {"default": "tos-cn-beijing.volces.com"}),
                "Bucket": ("STRING", {"default": ""}),
                "文件路径": ("STRING", {"forceInput": True}),
            },
            "optional": {
                "对象前缀": ("STRING", {"default": "seedance/"}),
                "URL有效期秒": ("INT", {"default": 86400, "min": 60, "max": 2592000}),
                "Service": ("STRING", {"default": "tos"}),
                "虚拟主机风格": ("BOOLEAN", {"default": True}),
                "使用HTTPS": ("BOOLEAN", {"default": True}),
            }
        }

    RETURN_TYPES = ("STRING", "STRING", "DICT")
    RETURN_NAMES = ("视频URL", "对象Key", "信息")
    FUNCTION = "upload"
    CATEGORY = "Seedance 2.0/TOS"

    async def upload(
        self,
        AccessKey: str,
        SecretKey: str,
        Region: str,
        Endpoint: str,
        Bucket: str,
        文件路径: str,
        对象前缀: str = "seedance/",
        URL有效期秒: int = 86400,
        Service: str = "tos",
        虚拟主机风格: bool = True,
        使用HTTPS: bool = True,
    ):
        access_key = (AccessKey or "").strip()
        secret_key = (SecretKey or "").strip()
        region = (Region or "").strip()
        endpoint = (Endpoint or "").strip()
        bucket = (Bucket or "").strip()
        file_path = (文件路径 or "").strip()
        prefix = (对象前缀 or "").strip()
        service = (Service or "tos").strip()

        if not access_key or not secret_key or not region or not endpoint or not bucket:
            raise Exception("TOS 参数不完整：AccessKey/SecretKey/Region/Endpoint/Bucket 均为必填。")
        if not file_path or not os.path.exists(file_path):
            raise FileNotFoundError(f"未找到要上传的文件: {file_path}")

        if prefix and not prefix.endswith("/"):
            prefix = prefix + "/"
        basename = os.path.basename(file_path)
        ts = int(time.time())
        nonce = os.urandom(4).hex()
        safe_name = basename.replace(" ", "_")
        object_key = f"{prefix}{ts}_{nonce}_{safe_name}".lstrip("/")

        content_type = mimetypes.guess_type(file_path)[0] or "application/octet-stream"
        payload_hash = _seedance_sha256_hex_from_file(file_path)
        put_url, authorization, amz_date = _seedance_tos_put_object(
            access_key=access_key,
            secret_key=secret_key,
            region=region,
            service=service,
            endpoint=endpoint,
            bucket=bucket,
            object_key=object_key,
            file_path=file_path,
            payload_hash=payload_hash,
            content_type=content_type,
            virtual_hosted=虚拟主机风格,
            https=使用HTTPS,
        )

        headers = {
            "Authorization": authorization,
            "x-amz-date": amz_date,
            "x-amz-content-sha256": payload_hash,
            "Content-Type": content_type,
        }

        async with aiohttp.ClientSession() as session:
            with open(file_path, "rb") as f:
                async with session.put(put_url, data=f, headers=headers) as resp:
                    if not resp.ok:
                        error_text = await resp.text()
                        raise Exception(f"TOS 上传失败: HTTP {resp.status} - {error_text}")

        url = _seedance_tos_presign_get_url(
            access_key=access_key,
            secret_key=secret_key,
            region=region,
            service=service,
            endpoint=endpoint,
            bucket=bucket,
            object_key=object_key,
            expires=int(URL有效期秒),
            virtual_hosted=虚拟主机风格,
            https=使用HTTPS,
        )

        info = {
            "bucket": bucket,
            "endpoint": endpoint,
            "region": region,
            "service": service,
            "object_key": object_key,
            "content_type": content_type,
            "local_file": file_path,
            "url_expires": int(URL有效期秒),
            "video_url": url,
        }
        return (url, object_key, info)


class Seedance_AudioLoader:
    """Seedance 音频加载器 - 支持上传、选择、开始时间/时长控制及预览"""
    @classmethod
    def INPUT_TYPES(s):
        input_dir = folder_paths.get_input_directory()
        # 扩展主流音频格式
        audio_extensions = [
            '.mp3', '.wav', '.ogg', '.m4a', '.flac', '.aac', '.wma', '.opus', 
            '.aiff', '.amr', '.m4r', '.mp2', '.weba', '.mka', '.ape', '.3gp', 
            '.ac3', '.pcm', '.mid', '.midi'
        ]
        
        # 递归搜索输入目录中的所有音频文件
        files = []
        for root, _, filenames in os.walk(input_dir):
            for filename in filenames:
                if any(filename.lower().endswith(ext) for ext in audio_extensions):
                    # 获取相对于输入目录的路径
                    rel_path = os.relpath(os.path.join(root, filename), input_dir)
                    # 统一使用正斜杠
                    files.append(rel_path.replace("\\", "/"))
        
        return {
            "required": {
                "音频": (sorted(files), {"audio_upload": True}),
                "开始时间": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 10000.0, "step": 0.1}),
                "持续时间": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 10000.0, "step": 0.1}),
            },
            "optional": {
                "手动路径": ("STRING", {"default": ""}),
            }
        }

    CATEGORY = "Seedance 2.0/加载器"
    RETURN_TYPES = ("STRING", "FLOAT")
    RETURN_NAMES = ("音频路径", "时长")
    FUNCTION = "load_audio"

    def load_audio(self, 音频, 开始时间, 持续时间, 手动路径=""):
        if 手动路径 and 手动路径.strip():
            audio_path = 手动路径.strip()
        else:
            audio_path = folder_paths.get_annotated_filepath(音频)
            
        if not os.path.exists(audio_path):
            raise FileNotFoundError(f"未找到音频文件: {audio_path}")
            
        # 这里返回用户设置的持续时间，如果为0则表示取全长（API逻辑处理）
        return (audio_path, 持续时间)


class Seedance2_0_AssetCreate:
    """Seedance 2.0 资产上传节点 - 将本地文件上传到火山引擎获取 file_id"""
    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {
                "API密钥": ("STRING", {"multiline": False, "default": "", "password": True}),
                "文件路径": ("STRING", {"forceInput": True}),
                "资产角色": (["reference_video", "reference_image", "reference_audio", "first_frame", "last_frame"], {"default": "reference_video"}),
                "用途": (["user_data", "content_generation"], {"default": "user_data"}),
            },
            "optional": {
                "API基础地址": ("STRING", {"multiline": False, "default": DEFAULT_API_BASE}),
                "过期时间戳": ("INT", {"default": 0, "min": 0, "max": 9999999999}),
                "视频抽帧FPS": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 5.0, "step": 0.1}),
                "视频抽帧模型": ("STRING", {"default": ""}),
            }
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("资产ID",)
    FUNCTION = "upload"
    CATEGORY = "Seedance 2.0/资产管理"

    async def upload(
        self,
        API密钥,
        文件路径,
        资产角色,
        用途,
        API基础地址=DEFAULT_API_BASE,
        过期时间戳: int = 0,
        视频抽帧FPS: float = 0.0,
        视频抽帧模型: str = "",
    ):
        if not 文件路径:
            return ("",)
        
        client = SeedanceAPIClient(api_key=API密钥, api_base=API基础地址)
        file_id = await client.upload_file(
            文件路径,
            purpose=用途,
            expire_at=过期时间戳,
            preprocess_video_fps=视频抽帧FPS,
            preprocess_video_model=视频抽帧模型,
        )
        # 返回格式： role:file_id
        return (f"{资产角色}:{file_id}",)


class Seedance2_0_AssetIDsMerge:
    """Seedance 2.0 资产合并节点 - 将多个资产ID合并为列表"""
    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {},
            "optional": {
                "资产ID1": ("STRING", {"forceInput": True}),
                "资产ID2": ("STRING", {"forceInput": True}),
                "资产ID3": ("STRING", {"forceInput": True}),
                "资产ID4": ("STRING", {"forceInput": True}),
            }
        }

    RETURN_TYPES = ("LIST", "STRING")
    RETURN_NAMES = ("资产列表", "合并字符串")
    FUNCTION = "merge"
    CATEGORY = "Seedance 2.0/资产管理"

    def merge(self, **kwargs):
        asset_ids = []
        for i in range(1, 5):
            val = kwargs.get(f"资产ID{i}")
            if val and val.strip():
                asset_ids.append(val.strip())
        
        return (asset_ids, ",".join(asset_ids))


class Seedance2_0_AssetCreate_Image:
    """Seedance 2.0 图像资产上传节点 - 将 ComfyUI 图像上传到火山引擎获取 file_id"""
    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {
                "API密钥": ("STRING", {"multiline": False, "default": "", "password": True}),
                "图像": ("IMAGE",),
                "资产角色": (["reference_image", "first_frame", "last_frame"], {"default": "reference_image"}),
                "用途": (["user_data", "content_generation"], {"default": "user_data"}),
            },
            "optional": {
                "API基础地址": ("STRING", {"multiline": False, "default": DEFAULT_API_BASE}),
                "过期时间戳": ("INT", {"default": 0, "min": 0, "max": 9999999999}),
            }
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("资产ID",)
    FUNCTION = "upload"
    CATEGORY = "Seedance 2.0/资产管理"

    async def upload(self, API密钥, 图像, 资产角色, 用途, API基础地址=DEFAULT_API_BASE, 过期时间戳: int = 0):
        if 图像 is None:
            return ("",)
        
        # 1. 将 Tensor 转换为临时文件
        import tempfile
        temp_dir = tempfile.gettempdir()
        temp_path = os.path.join(temp_dir, f"seedance_upload_{int(time.time())}.jpg")
        
        # 取批次中的第一张
        tensor = 图像[0] if 图像.ndim == 4 else 图像
        array = (tensor.cpu().numpy() * 255).astype("uint8")
        img = Image.fromarray(array)
        img.save(temp_path, format="JPEG", quality=95)
        
        try:
            # 2. 上传文件
            client = SeedanceAPIClient(api_key=API密钥, api_base=API基础地址)
            file_id = await client.upload_file(temp_path, purpose=用途, expire_at=过期时间戳)
            return (f"{资产角色}:{file_id}",)
        finally:
            # 3. 清理临时文件
            if os.path.exists(temp_path):
                os.remove(temp_path)


class Seedance2_0_FilesUpload:
    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {
                "API密钥": ("STRING", {"multiline": False, "default": "", "password": True}),
                "文件路径": ("STRING", {"forceInput": True}),
                "用途": (["user_data"], {"default": "user_data"}),
            },
            "optional": {
                "API基础地址": ("STRING", {"multiline": False, "default": DEFAULT_API_BASE}),
                "过期时间戳": ("INT", {"default": 0, "min": 0, "max": 9999999999}),
                "视频抽帧FPS": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 5.0, "step": 0.1}),
                "视频抽帧模型": ("STRING", {"default": ""}),
            }
        }

    RETURN_TYPES = ("STRING", "DICT")
    RETURN_NAMES = ("文件ID", "文件信息")
    FUNCTION = "upload"
    CATEGORY = "Seedance 2.0/Files"

    async def upload(
        self,
        API密钥: str,
        文件路径: str,
        用途: str,
        API基础地址: str = DEFAULT_API_BASE,
        过期时间戳: int = 0,
        视频抽帧FPS: float = 0.0,
        视频抽帧模型: str = "",
    ):
        client = SeedanceAPIClient(api_key=API密钥, api_base=API基础地址)
        res = await client.upload_file_object(
            file_path=文件路径,
            purpose=用途,
            expire_at=过期时间戳,
            preprocess_video_fps=视频抽帧FPS,
            preprocess_video_model=视频抽帧模型,
        )
        return (res.get("id", ""), res)


class Seedance2_0_FilesRetrieve:
    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {
                "API密钥": ("STRING", {"multiline": False, "default": "", "password": True}),
                "文件ID": ("STRING", {"forceInput": True}),
            },
            "optional": {
                "API基础地址": ("STRING", {"multiline": False, "default": DEFAULT_API_BASE}),
            }
        }

    RETURN_TYPES = ("DICT",)
    RETURN_NAMES = ("文件信息",)
    FUNCTION = "retrieve"
    CATEGORY = "Seedance 2.0/Files"

    async def retrieve(self, API密钥: str, 文件ID: str, API基础地址: str = DEFAULT_API_BASE):
        client = SeedanceAPIClient(api_key=API密钥, api_base=API基础地址)
        return (await client.retrieve_file(文件ID.strip()),)


class Seedance2_0_FilesList:
    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {
                "API密钥": ("STRING", {"multiline": False, "default": "", "password": True}),
            },
            "optional": {
                "API基础地址": ("STRING", {"multiline": False, "default": DEFAULT_API_BASE}),
                "after": ("STRING", {"default": ""}),
                "limit": ("INT", {"default": 100, "min": 1, "max": 100}),
                "purpose": ("STRING", {"default": ""}),
                "order": (["asc", "desc"], {"default": "desc"}),
            }
        }

    RETURN_TYPES = ("DICT",)
    RETURN_NAMES = ("文件列表",)
    FUNCTION = "list_files"
    CATEGORY = "Seedance 2.0/Files"

    async def list_files(
        self,
        API密钥: str,
        API基础地址: str = DEFAULT_API_BASE,
        after: str = "",
        limit: int = 100,
        purpose: str = "",
        order: str = "desc",
    ):
        client = SeedanceAPIClient(api_key=API密钥, api_base=API基础地址)
        return (await client.list_files(after=after, limit=limit, purpose=purpose, order=order),)


class Seedance2_0_FilesDelete:
    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {
                "API密钥": ("STRING", {"multiline": False, "default": "", "password": True}),
                "文件ID": ("STRING", {"forceInput": True}),
            },
            "optional": {
                "API基础地址": ("STRING", {"multiline": False, "default": DEFAULT_API_BASE}),
            }
        }

    RETURN_TYPES = ("DICT",)
    RETURN_NAMES = ("删除结果",)
    FUNCTION = "delete"
    CATEGORY = "Seedance 2.0/Files"

    async def delete(self, API密钥: str, 文件ID: str, API基础地址: str = DEFAULT_API_BASE):
        client = SeedanceAPIClient(api_key=API密钥, api_base=API基础地址)
        return (await client.delete_file(文件ID.strip()),)


class Seedance2_0_AdvancedVideo:
    """Seedance 2.0 高级创作节点 - 支持多路视频、图片、音频混合输入"""
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "API密钥": ("STRING", {"multiline": False, "default": "", "password": True}),
                "提示词": ("STRING", {"multiline": True, "default": "参考@视频1的人物动作，生成@图像1的画面"}),
                "模型名称": ("STRING", {"default": DEFAULT_MODEL}),
                "分辨率": (SUPPORTED_RESOLUTIONS, {"default": "720p"}),
                "视频比例": (SUPPORTED_ASPECT_RATIOS, {"default": "adaptive"}),
                "时长": (SUPPORTED_DURATIONS, {"default": "5"}),
                "镜头固定": ("BOOLEAN", {"default": False}),
            },
            "optional": {
                "图像角色": (["first_frame", "reference_image", "last_frame"], {"default": "reference_image"}),
                "参考视频1": ("STRING", {"forceInput": True}),
                "参考视频2": ("STRING", {"forceInput": True}),
                "参考视频3": ("STRING", {"forceInput": True}),
                "参考视频4": ("STRING", {"forceInput": True}),
                "图像参考1": ("IMAGE",),
                "图像参考2": ("IMAGE",),
                "图像参考3": ("IMAGE",),
                "图像参考4": ("IMAGE",),
                "图像参考5": ("IMAGE",),
                "图像参考6": ("IMAGE",),
                "图像参考7": ("IMAGE",),
                "图像参考8": ("IMAGE",),
                "图像参考9": ("IMAGE",),
                "参考音频1": ("STRING", {"forceInput": True}),
                "参考音频2": ("STRING", {"forceInput": True}),
                "参考音频3": ("STRING", {"forceInput": True}),
                "参考音频4": ("STRING", {"forceInput": True}),
                "资产列表": ("LIST", {"forceInput": True}),
                "额外参数": ("STRING", {"multiline": True, "default": "{}"}),
                "API基础地址": ("STRING", {"multiline": False, "default": DEFAULT_API_BASE}),
                "种子": ("INT", {"default": -1, "min": -1, "max": 4294967295}),
                "最大等待": ("INT", {"default": DEFAULT_TIMEOUT, "min": 10, "max": 2592000}),
                "查询间隔": ("INT", {"default": POLL_INTERVAL, "min": 1, "max": 60}),
                "生成音频": ("BOOLEAN", {"default": True}),
                "包含水印": ("BOOLEAN", {"default": False}),
                "返回尾帧": ("BOOLEAN", {"default": False}),
                "服务等级": (["default", "flex"], {"default": "default"}),
                "超时秒数": ("INT", {"default": 172800, "min": 3600, "max": 2592000}),
                "联网搜索": ("BOOLEAN", {"default": False}),
                "回调地址": ("STRING", {"default": ""}),
                "安全标识": ("STRING", {"default": ""}),
            }
        }

    RETURN_TYPES = ("STRING", "STRING", "DICT")
    RETURN_NAMES = ("视频", "视频URI", "响应信息")
    FUNCTION = "generate"
    CATEGORY = "Seedance 2.0"
    OUTPUT_NODE = True

    async def generate(self, API密钥: str, 提示词: str, 模型名称: str, 分辨率: str, 视频比例: str, 时长: str, 镜头固定: bool, 图像角色: str,
                      参考视频1: str = None, 参考视频2: str = None, 参考视频3: str = None, 参考视频4: str = None,
                      图像参考1: torch.Tensor = None, 图像参考2: torch.Tensor = None, 图像参考3: torch.Tensor = None, 图像参考4: torch.Tensor = None,
                      图像参考5: torch.Tensor = None, 图像参考6: torch.Tensor = None, 图像参考7: torch.Tensor = None, 图像参考8: torch.Tensor = None,
                      图像参考9: torch.Tensor = None,
                      参考音频1: str = None, 参考音频2: str = None, 参考音频3: str = None, 参考音频4: str = None,
                      资产列表: list = None, 额外参数: str = "{}", API基础地址: str = DEFAULT_API_BASE, 种子: int = -1, 
                      最大等待: int = DEFAULT_TIMEOUT, 查询间隔: int = POLL_INTERVAL, 
                      生成音频: bool = True, 包含水印: bool = False, 返回尾帧: bool = False,
                      服务等级: str = "default", 超时秒数: int = 172800, 联网搜索: bool = False,
                      回调地址: str = "", 安全标识: str = "") -> Tuple[str, str, Dict[str, Any]]:
        
        client = SeedanceAPIClient(api_key=API密钥, api_base=API基础地址)

        # 构建 content 列表 (遵循官方最新示例)
        content_list = []
        
        # 1. 文本提示词
        if 提示词.strip():
            content_list.append({"type": "text", "text": 提示词.strip()})
            
        # 2. 视频参考
        for vid in [参考视频1, 参考视频2, 参考视频3, 参考视频4]:
            item = process_media_input(vid, "reference_video")
            if item: content_list.append(item)

        # 3. 图像参考 (从 Tensor 转 Base64)
        images = [图像参考1, 图像参考2, 图像参考3, 图像参考4, 图像参考5, 图像参考6, 图像参考7, 图像参考8, 图像参考9]
        for img_tensor in images:
            if img_tensor is not None:
                img_b64 = tensor_to_base64(img_tensor)
                content_list.append({
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"},
                    "role": 图像角色
                })

        # 4. 音频参考
        for aud in [参考音频1, 参考音频2, 参考音频3, 参考音频4]:
            item = process_media_input(aud, "reference_audio")
            if item: content_list.append(item)

        # 5. 处理资产列表
        if 资产列表:
            for asset in 资产列表:
                item = process_media_input(asset, "reference_video") # 默认角色，process_media_input 会解析实际角色
                if item: content_list.append(item)

        # 构建请求参数
        params = {
            "model": 模型名称.strip() or DEFAULT_MODEL,
            "content": content_list,
            "ratio": 视频比例,
            "duration": int(时长),
            "resolution": 分辨率,
            "generate_audio": 生成音频, 
            "watermark": 包含水印,
            "return_last_frame": 返回尾帧,
            "execution_expires_after": min(int(超时秒数), 259200)
        }
        
        if 服务等级 and 服务等级 != "default":
            params["service_tier"] = 服务等级
        
        if 联网搜索:
            params["tools"] = [{"type": "web_search"}]
        
        # 额外控制参数
        if 镜头固定:
            params["camera_fixed"] = True

        if 种子 != -1:
            params["seed"] = 种子

        if 回调地址 and 回调地址.strip():
            params["callback_url"] = 回调地址.strip()

        if 安全标识 and 安全标识.strip():
            params["safety_identifier"] = 安全标识.strip()

        # 解析额外参数 JSON
        try:
            if 额外参数 and 额外参数.strip():
                import json
                extra = json.loads(额外参数)
                params.update(extra)
        except Exception as e:
            print(f"[Seedance 2.0] 警告: 额外参数解析失败: {e}")

        # 提交并等待
        print(f"[Seedance 2.0] 正在提交高级创作任务...")
        task_id = await client.submit_task(params=params)
        result_data = await client.wait_for_completion(task_id=task_id, timeout=最大等待, poll_interval=查询间隔)

        # 结果提取与下载
        content_res = result_data.get("content", {})
        video_url = content_res.get("video_url") or result_data.get("video_url") or result_data.get("url")
        
        if not video_url:
            raise Exception(f"生成成功但未找到视频链接: {result_data}")

        # 下载视频到输出目录
        output_dir = folder_paths.get_output_directory()
        filename = f"seedance_{int(time.time())}_{task_id[:8]}.mp4"
        save_path = os.path.join(output_dir, filename)
        
        print(f"[Seedance 2.0] 正在下载视频到: {save_path}")
        local_path = await client.download_video(video_url, save_path)

        summary = _seedance_build_summary(params=params, result_data=result_data)
        metadata = {
            "task_id": task_id,
            "model": params.get("model"),
            "params": params,
            "result": result_data,
            "video_url": video_url,
            "filename": filename,
            "summary": summary
        }
        return {"ui": _seedance_build_ui(filename, result_data, summary), "result": (filename, video_url, metadata)}


class Seedance2_0_MultimodalVideo:
    """Seedance 2.0 多模态创作节点 - 支持文本、图片、视频、音频混合参考"""
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "API密钥": ("STRING", {"multiline": False, "default": "", "password": True}),
                "提示词": ("STRING", {"multiline": True, "default": "参考视频中的动作，生成这张图片的风格"}),
                "模型名称": ("STRING", {"default": DEFAULT_MODEL}),
                "分辨率": (SUPPORTED_RESOLUTIONS, {"default": "720p"}),
                "视频比例": (SUPPORTED_ASPECT_RATIOS, {"default": "adaptive"}),
                "时长": (SUPPORTED_DURATIONS, {"default": "5"}),
            },
            "optional": {
                "图像角色": (["first_frame", "reference_image"], {"default": "first_frame"}),
                "参考图像": ("IMAGE",),
                "参考视频路径": ("STRING", {"default": ""}),
                "参考音频路径": ("STRING", {"default": ""}),
                "资产列表": ("LIST", {"forceInput": True}),
                "API基础地址": ("STRING", {"multiline": False, "default": DEFAULT_API_BASE}),
                "最大等待": ("INT", {"default": DEFAULT_TIMEOUT, "min": 10, "max": 2592000}),
                "查询间隔": ("INT", {"default": POLL_INTERVAL, "min": 1, "max": 60}),
                "生成音频": ("BOOLEAN", {"default": True}),
                "包含水印": ("BOOLEAN", {"default": False}),
                "种子": ("INT", {"default": -1, "min": -1, "max": 4294967295}),
                "返回尾帧": ("BOOLEAN", {"default": False}),
                "服务等级": (["default", "flex"], {"default": "default"}),
                "超时秒数": ("INT", {"default": 172800, "min": 3600, "max": 2592000}),
                "联网搜索": ("BOOLEAN", {"default": False}),
                "回调地址": ("STRING", {"default": ""}),
                "安全标识": ("STRING", {"default": ""}),
            }
        }

    RETURN_TYPES = ("STRING", "STRING", "DICT")
    RETURN_NAMES = ("视频", "视频URI", "响应信息")
    FUNCTION = "generate"
    CATEGORY = "Seedance 2.0"
    OUTPUT_NODE = True

    async def generate(self, API密钥: str, 提示词: str, 模型名称: str, 分辨率: str, 视频比例: str, 时长: str, 图像角色: str,
                      参考图像: torch.Tensor = None, 参考视频路径: str = None, 参考音频路径: str = None, 
                      资产列表: list = None, API基础地址: str = DEFAULT_API_BASE, 最大等待: int = DEFAULT_TIMEOUT, 
                      查询间隔: int = POLL_INTERVAL, 生成音频: bool = True, 包含水印: bool = False,
                      种子: int = -1, 返回尾帧: bool = False, 服务等级: str = "default", 
                      超时秒数: int = 172800, 联网搜索: bool = False,
                      回调地址: str = "", 安全标识: str = "") -> Tuple[str, str, Dict[str, Any]]:
        
        client = SeedanceAPIClient(api_key=API密钥, api_base=API基础地址)

        # 构建 content 列表 (遵循官方最新示例)
        content_list = []
        
        # 1. 添加文本提示
        if 提示词.strip():
            content_list.append({
                "type": "text",
                "text": 提示词.strip()
            })

        # 2. 添加图片参考 (role: reference_image)
        if 参考图像 is not None:
            if 参考图像.shape[0] > 1:
                images_base64 = tensors_to_base64_list(参考图像)
                for img_b64 in images_base64:
                    content_list.append({
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"},
                        "role": 图像角色
                    })
            else:
                img_b64 = tensor_to_base64(参考图像)
                content_list.append({
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"},
                    "role": 图像角色
                })

        # 3. 添加视频参考 (role: reference_video)
        item = process_media_input(参考视频路径, "reference_video")
        if item: content_list.append(item)

        # 4. 添加音频参考 (role: reference_audio)
        item = process_media_input(参考音频路径, "reference_audio")
        if item: content_list.append(item)

        # 5. 处理资产列表
        if 资产列表:
            for asset in 资产列表:
                item = process_media_input(asset, "reference_video") # 默认角色
                if item: content_list.append(item)

        if not content_list:
            raise Exception("未提供任何有效输入（提示词、图片、视频或音频）")

        # 构建请求参数
        params = {
            "model": 模型名称.strip() or DEFAULT_MODEL,
            "content": content_list,
            "resolution": 分辨率,
            "ratio": 视频比例,
            "duration": int(时长),
            "generate_audio": 生成音频,
            "watermark": 包含水印,
            "return_last_frame": 返回尾帧,
            "execution_expires_after": min(int(超时秒数), 259200)
        }

        if 服务等级 and 服务等级 != "default":
            params["service_tier"] = 服务等级

        if 联网搜索:
            params["tools"] = [{"type": "web_search"}]

        if 种子 != -1:
            params["seed"] = 种子

        if 回调地址 and 回调地址.strip():
            params["callback_url"] = 回调地址.strip()

        if 安全标识 and 安全标识.strip():
            params["safety_identifier"] = 安全标识.strip()

        # 提交任务
        print(f"[Seedance 2.0] 正在提交多模态创作任务...")
        task_id = await client.submit_task(params=params)
        print(f"[Seedance 2.0] 任务提交成功 | 任务ID: {task_id}")

        # 等待完成
        result_data = await client.wait_for_completion(task_id=task_id, timeout=最大等待, poll_interval=查询间隔)
        print(f"[Seedance 2.0] 任务生成成功 | 任务ID: {task_id}")

        # 提取结果 URL
        content_res = result_data.get("content", {})
        video_url = content_res.get("video_url") or result_data.get("video_url") or result_data.get("url")
            
        if not video_url:
            raise Exception(f"API 响应中未找到视频链接: {result_data}")

        # 下载视频到输出目录
        output_dir = folder_paths.get_output_directory()
        filename = f"seedance_multi_{int(time.time())}_{task_id[:8]}.mp4"
        save_path = os.path.join(output_dir, filename)
        
        print(f"[Seedance 2.0] 正在下载视频到: {save_path}")
        await client.download_video(video_url, save_path)

        # 构建返回元数据
        metadata = {
            "task_id": task_id,
            "model": params["model"],
            "params": params,
            "result": result_data
        }
        summary = _seedance_build_summary(params=params, result_data=result_data)
        metadata["video_url"] = video_url
        metadata["filename"] = filename
        metadata["summary"] = summary
        return {"ui": _seedance_build_ui(filename, result_data, summary), "result": (filename, video_url, metadata)}


class Seedance2_0_Text2Video:
    """Seedance 2.0 文生视频节点"""
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "API密钥": ("STRING", {"multiline": False, "default": "", "password": True}),
                "提示词": ("STRING", {"multiline": True, "default": "女孩抱着狐狸，女孩睁开眼，温柔地看向镜头，狐狸友善地抱着，镜头缓缓拉出，女孩的头发被风吹动"}),
                "分辨率": (SUPPORTED_RESOLUTIONS, {"default": "720p"}),
                "视频比例": (SUPPORTED_ASPECT_RATIOS, {"default": "adaptive"}),
                "时长": (SUPPORTED_DURATIONS, {"default": "5"}),
            },
            "optional": {
                "图像角色": (["first_frame", "reference_image"], {"default": "first_frame"}),
                "模型名称": ("STRING", {"default": DEFAULT_MODEL}),
                "资产列表": ("LIST", {"forceInput": True}),
                "API基础地址": ("STRING", {"multiline": False, "default": DEFAULT_API_BASE}),
                "最大等待": ("INT", {"default": DEFAULT_TIMEOUT, "min": 10, "max": 2592000}),
                "查询间隔": ("INT", {"default": POLL_INTERVAL, "min": 1, "max": 60}),
                "生成音频": ("BOOLEAN", {"default": True}),
                "包含水印": ("BOOLEAN", {"default": False}),
                "种子": ("INT", {"default": -1, "min": -1, "max": 4294967295}),
                "返回尾帧": ("BOOLEAN", {"default": False}),
                "服务等级": (["default", "flex"], {"default": "default"}),
                "超时秒数": ("INT", {"default": 172800, "min": 3600, "max": 2592000}),
                "联网搜索": ("BOOLEAN", {"default": False}),
                "回调地址": ("STRING", {"default": ""}),
                "安全标识": ("STRING", {"default": ""}),
            }
        }

    RETURN_TYPES = ("STRING", "STRING", "DICT")
    RETURN_NAMES = ("视频", "视频URI", "响应信息")
    FUNCTION = "generate"
    CATEGORY = "Seedance 2.0"
    OUTPUT_NODE = True

    async def generate(self, API密钥: str, 提示词: str, 分辨率: str, 视频比例: str, 时长: str, 图像角色: str,
                      模型名称: str = DEFAULT_MODEL, 资产列表: list = None, API基础地址: str = DEFAULT_API_BASE, 
                      最大等待: int = DEFAULT_TIMEOUT, 查询间隔: int = POLL_INTERVAL, 
                      生成音频: bool = True, 包含水印: bool = False, 种子: int = -1,
                      返回尾帧: bool = False, 服务等级: str = "default", 超时秒数: int = 172800,
                      联网搜索: bool = False, 回调地址: str = "", 安全标识: str = "") -> Tuple[str, str, Dict[str, Any]]:
        
        client = SeedanceAPIClient(api_key=API密钥, api_base=API基础地址)

        # 构建 content 列表 (V3 格式)
        content_list = []
        
        if 提示词.strip():
            content_list.append({"type": "text", "text": 提示词.strip()})

        if 资产列表:
            # 虽然文生视频通常只有文字，但支持资产列表可以提供参考
            for asset in 资产列表:
                item = process_media_input(asset, 图像角色) # 使用用户指定的角色
                if item: content_list.append(item)

        # 构建请求参数
        params = {
            "model": 模型名称.strip() or DEFAULT_MODEL,
            "content": content_list,
            "resolution": 分辨率,
            "duration": int(时长),
            "ratio": 视频比例,
            "generate_audio": 生成音频,
            "watermark": 包含水印,
            "return_last_frame": 返回尾帧,
            "execution_expires_after": min(int(超时秒数), 259200)
        }

        if 服务等级 and 服务等级 != "default":
            params["service_tier"] = 服务等级

        if 联网搜索:
            params["tools"] = [{"type": "web_search"}]

        if 种子 != -1:
            params["seed"] = 种子

        if 回调地址 and 回调地址.strip():
            params["callback_url"] = 回调地址.strip()

        if 安全标识 and 安全标识.strip():
            params["safety_identifier"] = 安全标识.strip()

        # 提交任务
        task_id = await client.submit_task(params=params)
        print(f"[Seedance 2.0] 文生视频任务已提交 | 任务ID: {task_id}")

        # 等待任务完成
        result_data = await client.wait_for_completion(task_id=task_id, timeout=最大等待, poll_interval=查询间隔)
        print(f"[Seedance 2.0] 任务已完成 | 任务ID: {task_id}")

        # 提取视频URL
        content_res = result_data.get("content", {})
        video_url = content_res.get("video_url") or result_data.get("video_url") or result_data.get("url")
        
        if not video_url:
            raise Exception(f"API响应未包含视频URL: {result_data}")

        # 下载视频到输出目录
        output_dir = folder_paths.get_output_directory()
        filename = f"seedance_t2v_{int(time.time())}_{task_id[:8]}.mp4"
        save_path = os.path.join(output_dir, filename)
        
        print(f"[Seedance 2.0] 正在下载视频到: {save_path}")
        await client.download_video(video_url, save_path)

        # 构建返回元数据
        metadata = {
            "task_id": task_id,
            "model": params["model"],
            "params": params,
            "result": result_data
        }
        summary = _seedance_build_summary(params=params, result_data=result_data)
        metadata["video_url"] = video_url
        metadata["filename"] = filename
        metadata["summary"] = summary
        return {"ui": _seedance_build_ui(filename, result_data, summary), "result": (filename, video_url, metadata)}


class Seedance2_0_Image2Video:
    """Seedance 2.0 图生视频节点"""
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "API密钥": ("STRING", {"multiline": False, "default": "", "password": True}),
                "参考图像": ("IMAGE",),
                "提示词": ("STRING", {"multiline": True, "default": "让画面中的人物转过头来，露出微笑，背景中的树叶轻轻摇曳"}),
                "分辨率": (SUPPORTED_RESOLUTIONS, {"default": "720p"}),
                "视频比例": (SUPPORTED_ASPECT_RATIOS, {"default": "adaptive"}),
                "时长": (SUPPORTED_DURATIONS, {"default": "5"}),
            },
            "optional": {
                "图像角色": (["first_frame", "reference_image", "last_frame"], {"default": "reference_image"}),
                "模型名称": ("STRING", {"default": DEFAULT_MODEL}),
                "资产列表": ("LIST", {"forceInput": True}),
                "API基础地址": ("STRING", {"multiline": False, "default": DEFAULT_API_BASE}),
                "最大等待": ("INT", {"default": DEFAULT_TIMEOUT, "min": 10, "max": 2592000}),
                "查询间隔": ("INT", {"default": POLL_INTERVAL, "min": 1, "max": 60}),
                "生成音频": ("BOOLEAN", {"default": True}),
                "包含水印": ("BOOLEAN", {"default": False}),
                "种子": ("INT", {"default": -1, "min": -1, "max": 4294967295}),
                "返回尾帧": ("BOOLEAN", {"default": False}),
                "服务等级": (["default", "flex"], {"default": "default"}),
                "超时秒数": ("INT", {"default": 172800, "min": 3600, "max": 2592000}),
                "联网搜索": ("BOOLEAN", {"default": False}),
                "回调地址": ("STRING", {"default": ""}),
                "安全标识": ("STRING", {"default": ""}),
            }
        }

    RETURN_TYPES = ("STRING", "STRING", "DICT")
    RETURN_NAMES = ("视频", "视频URI", "响应信息")
    FUNCTION = "generate"
    CATEGORY = "Seedance 2.0"
    OUTPUT_NODE = True

    async def generate(self, API密钥: str, 参考图像: torch.Tensor, 提示词: str, 分辨率: str, 视频比例: str, 时长: str, 图像角色: str,
                      模型名称: str = DEFAULT_MODEL, 资产列表: list = None, API基础地址: str = DEFAULT_API_BASE, 
                      最大等待: int = DEFAULT_TIMEOUT, 查询间隔: int = POLL_INTERVAL, 
                      生成音频: bool = True, 包含水印: bool = False, 种子: int = -1,
                      返回尾帧: bool = False, 服务等级: str = "default", 超时秒数: int = 172800,
                      联网搜索: bool = False, 回调地址: str = "", 安全标识: str = "") -> Tuple[str, str, Dict[str, Any]]:
        
        client = SeedanceAPIClient(api_key=API密钥, api_base=API基础地址)

        # 构建 content 列表
        content_list = []
        
        # 1. 添加提示词
        if 提示词.strip():
            content_list.append({"type": "text", "text": 提示词.strip()})
        
        # 2. 处理图片 (使用用户指定的角色)
        if 参考图像 is not None:
            image_base64 = tensor_to_base64(参考图像)
            content_list.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"},
                "role": 图像角色
            })

        # 3. 处理资产列表
        if 资产列表:
            # 允许额外传入参考图/视频/音频
            for asset in 资产列表:
                item = process_media_input(asset, "reference_image") # 默认角色，process_media_input 会解析实际角色
                if item: content_list.append(item)

        # 构建请求参数
        params = {
            "model": 模型名称.strip() or DEFAULT_MODEL,
            "content": content_list,
            "resolution": 分辨率,
            "duration": int(时长),
            "ratio": 视频比例,
            "generate_audio": 生成音频,
            "watermark": 包含水印,
            "return_last_frame": 返回尾帧,
            "execution_expires_after": min(int(超时秒数), 259200)
        }

        if 服务等级 and 服务等级 != "default":
            params["service_tier"] = 服务等级

        if 联网搜索:
            params["tools"] = [{"type": "web_search"}]

        if 种子 != -1:
            params["seed"] = 种子

        if 回调地址 and 回调地址.strip():
            params["callback_url"] = 回调地址.strip()

        if 安全标识 and 安全标识.strip():
            params["safety_identifier"] = 安全标识.strip()

        # 提交任务
        task_id = await client.submit_task(params=params)
        print(f"[Seedance 2.0] 图生视频任务已提交 | 任务ID: {task_id}")

        # 等待任务完成
        result_data = await client.wait_for_completion(task_id=task_id, timeout=最大等待, poll_interval=查询间隔)
        print(f"[Seedance 2.0] 任务已完成 | 任务ID: {task_id}")

        # 提取视频URL
        content_res = result_data.get("content", {})
        video_url = content_res.get("video_url") or result_data.get("video_url") or result_data.get("url")
        
        if not video_url:
            raise Exception(f"API响应未包含视频URL: {result_data}")

        # 下载视频到输出目录
        output_dir = folder_paths.get_output_directory()
        filename = f"seedance_i2v_{int(time.time())}_{task_id[:8]}.mp4"
        save_path = os.path.join(output_dir, filename)
        
        print(f"[Seedance 2.0] 正在下载视频到: {save_path}")
        await client.download_video(video_url, save_path)

        # 构建返回元数据
        metadata = {
            "task_id": task_id,
            "model": params["model"],
            "params": params,
            "result": result_data
        }
        summary = _seedance_build_summary(params=params, result_data=result_data)
        metadata["video_url"] = video_url
        metadata["filename"] = filename
        metadata["summary"] = summary
        return {"ui": _seedance_build_ui(filename, result_data, summary), "result": (filename, video_url, metadata)}
