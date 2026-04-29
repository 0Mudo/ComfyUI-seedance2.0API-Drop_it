import { app } from "../../scripts/app.js";

// Seedance 2.0 全局配置扩展
app.registerExtension({
    name: "Seedance.GlobalConfig",
    async setup() {
        // 在 ComfyUI 设置面板中添加 Seedance API Key 选项
        app.ui.settings.addSetting({
            id: "Seedance.ApiKey",
            name: "Seedance API 密钥 (Global API Key)",
            type: "text",
            defaultValue: "",
            tooltip: "在此输入您的火山引擎方舟 API Key插件中的 Seedance 节点将自动填充此密钥。",
            onChange: (value) => {
                        const nodes = app.graph.nodes.filter(n => n.type && n.type.startsWith("Seedance2_0_"));
                        nodes.forEach(node => {
                            const apiKeyWidget = node.widgets.find(w => w.name === "API密钥");
                            if (apiKeyWidget && (!apiKeyWidget.value || apiKeyWidget.value === "")) {
                                apiKeyWidget.value = value;
                            }
                        });
                    },
        });
    },
    async beforeRegisterNodeDef(nodeType, nodeData, app) {
        // 1. 拦截 Seedance 节点的定义，在节点创建时自动填充 API Key
        if (nodeData.name && nodeData.name.startsWith("Seedance2_0_")) {
            const onNodeCreated = nodeType.prototype.onNodeCreated;
            nodeType.prototype.onNodeCreated = function () {
                const r = onNodeCreated ? onNodeCreated.apply(this, arguments) : undefined;
                const apiKeyWidget = this.widgets.find((w) => w.name === "API密钥");
                if (apiKeyWidget) {
                    const savedKey = app.ui.settings.getSettingValue("Seedance.ApiKey", "");
                    if (savedKey) {
                        apiKeyWidget.value = savedKey;
                    }
                }
                return r;
            };
        }

        // 2. 为音频加载器增加上传功能
        if (nodeData.name === "Seedance_AudioLoader") {
            const onNodeCreated = nodeType.prototype.onNodeCreated;
            nodeType.prototype.onNodeCreated = function () {
                const r = onNodeCreated ? onNodeCreated.apply(this, arguments) : undefined;
                
                const audioWidget = this.widgets.find(w => w.name === "音频");
                if (audioWidget) {
                    // 创建一个隐藏的文件输入框
                    const fileInput = document.createElement("input");
                    fileInput.type = "file";
                    fileInput.accept = "audio/*";
                    fileInput.style.display = "none";
                    document.body.appendChild(fileInput);

                    fileInput.onchange = async () => {
                        if (fileInput.files.length > 0) {
                            const file = fileInput.files[0];
                            const formData = new FormData();
                            formData.append("image", file); // ComfyUI 使用 /upload/image 接口上传所有媒体
                            formData.append("overwrite", "true");
                            
                            try {
                                const resp = await fetch("/upload/image", {
                                    method: "POST",
                                    body: formData,
                                });
                                if (resp.ok) {
                                    const data = await resp.json();
                                    const path = data.name;
                                    // 更新下拉列表的值
                                    if (audioWidget.options.values.indexOf(path) === -1) {
                                        audioWidget.options.values.push(path);
                                        audioWidget.options.values.sort();
                                    }
                                    audioWidget.value = path;
                                    if (this.onGraphConfigured) this.onGraphConfigured();
                                }
                            } catch (error) {
                                console.error("音频上传失败:", error);
                                alert("音频上传失败，请检查控制台。");
                            }
                        }
                    };

                    // 添加上传按钮
                    this.addWidget("button", "上传音频文件", "upload", () => {
                        fileInput.click();
                    });
                }
                return r;
            };
        }
    },
});
