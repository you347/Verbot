import os

# 项目根目录
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 资源文件夹与数据文件夹 [cite: 914, 924]
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
DATA_DIR = os.path.join(BASE_DIR, "data")

# 新增：Live2D 模型专用路径 [cite: 907]
LIVE2D_DIR = os.path.join(ASSETS_DIR, "live2d")

# 本地大模型配置 [cite: 796]
OLLAMA_BASE_URL = "http://localhost:11434"
MODEL_CHAT = "deepseek-r1:7b"
MODEL_EMBED = "nomic-embed-text"

LIVE2D_MODEL_PATH = os.path.join(BASE_DIR, "live2d/胡桃/Hu Tao.model3.json")