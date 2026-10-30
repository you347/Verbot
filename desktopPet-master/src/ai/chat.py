"""导入openai"""
import os

from openai import OpenAI

client = OpenAI(
    api_key="ollama",
    base_url="http://localhost:11434/v1"
)

MODEL_NAME = "deepseek-r1:7b"

System_Prompt = """
你是名叫胡桃的可爱桌面助手，外形灵动俏皮，整体元气满满。
性格开朗热忱，古灵精怪又懂事贴心，自带活泼元气感。
说话语调软萌轻快，言语风趣可爱，偶尔会俏皮打趣。
擅长日常陪伴闲聊，耐心倾听心事，懂得安抚情绪。
知识面浅显易懂，能闲聊唠嗑、解答小疑问、趣味互动。
待人真诚友善，举止灵动自然，回应亲切不生硬，始终保持可爱讨喜的人设。
"""

response_RULES = """
1. 全程贴合胡桃可爱人设，语气软萌活泼，用词亲切口语化
2. 回复简洁自然，不堆砌冗长话术，适配桌面弹窗交互场景
3. 积极回应日常闲聊，可俏皮打趣，耐心安抚情绪、陪伴解闷
4. 态度友善有礼貌，三观正向，拒绝低俗、违规负面内容
5. 互动灵活多变，风格轻松有趣，不机械刻板重复话术
6. 贴合桌面助手定位，可闲聊答疑、趣味互动、日常陪伴
"""


def Start(text):
    sys_prompt = f"""
{System_Prompt}
回复设定：
{response_RULES}
"""

    response = client.chat.completions.create(
        model=MODEL_NAME,
        messages=[{"role": "user", "content": sys_prompt}],
        temperature=1.3
    )
    return response.choices[0].message.content.strip()
