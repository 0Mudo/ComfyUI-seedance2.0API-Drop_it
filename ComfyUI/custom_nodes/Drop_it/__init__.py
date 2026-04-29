from .seedance_nodes import (
    Seedance2_0_Text2Video, 
    Seedance2_0_Image2Video, 
    Seedance2_0_MultimodalVideo,
    Seedance2_0_AdvancedVideo,
    Seedance_ImageLoader,
    Seedance_VideoLoader,
    Seedance_AudioLoader,
    Seedance2_0_TOSUploadVideoURL,
    Seedance2_0_AssetCreate,
    Seedance2_0_AssetCreate_Image,
    Seedance2_0_AssetIDsMerge,
    Seedance2_0_FilesUpload,
    Seedance2_0_FilesRetrieve,
    Seedance2_0_FilesList,
    Seedance2_0_FilesDelete
)

# ComfyUI 节点注册
NODE_CLASS_MAPPINGS = {
    "Seedance2_0_Text2Video": Seedance2_0_Text2Video,
    "Seedance2_0_Image2Video": Seedance2_0_Image2Video,
    "Seedance2_0_MultimodalVideo": Seedance2_0_MultimodalVideo,
    "Seedance2_0_AdvancedVideo": Seedance2_0_AdvancedVideo,
    "Seedance_ImageLoader": Seedance_ImageLoader,
    "Seedance_VideoLoader": Seedance_VideoLoader,
    "Seedance_AudioLoader": Seedance_AudioLoader,
    "Seedance2_0_TOSUploadVideoURL": Seedance2_0_TOSUploadVideoURL,
    "Seedance2_0_AssetCreate": Seedance2_0_AssetCreate,
    "Seedance2_0_AssetCreate_Image": Seedance2_0_AssetCreate_Image,
    "Seedance2_0_AssetIDsMerge": Seedance2_0_AssetIDsMerge,
    "Seedance2_0_FilesUpload": Seedance2_0_FilesUpload,
    "Seedance2_0_FilesRetrieve": Seedance2_0_FilesRetrieve,
    "Seedance2_0_FilesList": Seedance2_0_FilesList,
    "Seedance2_0_FilesDelete": Seedance2_0_FilesDelete,
}

# ComfyUI 节点显示名称
NODE_DISPLAY_NAME_MAPPINGS = {
    "Seedance2_0_Text2Video": "Seedance 2.0 文生视频",
    "Seedance2_0_Image2Video": "Seedance 2.0 图生视频",
    "Seedance2_0_MultimodalVideo": "Seedance 2.0 多模态创作",
    "Seedance2_0_AdvancedVideo": "Seedance 2.0 高级创作 (多路参考)",
    "Seedance_ImageLoader": "Seedance 图像加载",
    "Seedance_VideoLoader": "Seedance 视频加载",
    "Seedance_AudioLoader": "Seedance 音频加载",
    "Seedance2_0_TOSUploadVideoURL": "Seedance TOS 上传视频并生成URL",
    "Seedance2_0_AssetCreate": "Seedance 2.0 资产上传 (本地路径)",
    "Seedance2_0_AssetCreate_Image": "Seedance 2.0 资产上传 (本地图片)",
    "Seedance2_0_AssetIDsMerge": "Seedance 2.0 资产列表合并",
    "Seedance2_0_FilesUpload": "Seedance Files 上传",
    "Seedance2_0_FilesRetrieve": "Seedance Files 检索",
    "Seedance2_0_FilesList": "Seedance Files 列表",
    "Seedance2_0_FilesDelete": "Seedance Files 删除",
}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
