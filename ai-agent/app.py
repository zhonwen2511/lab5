from __future__ import annotations

import asyncio
import datetime
import json
import os
import re
import time
from pathlib import Path
from typing import Dict, List, Tuple

import edge_tts
import requests
from flask import Flask, Response, jsonify, request, send_from_directory

BASE_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = BASE_DIR / "public"
RESOURCES_DIR = BASE_DIR / "resources"


def load_env_files() -> None:
    for filename in (".env", ".env.local"):
        env_path = BASE_DIR / filename
        if not env_path.exists():
            continue
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            os.environ.setdefault(key, value)


load_env_files()

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "3000"))
EDGE_TTS_RATE = os.environ.get("EDGE_TTS_RATE", "+0%")
EDGE_TTS_VOLUME = os.environ.get("EDGE_TTS_VOLUME", "+0%")
EDGE_TTS_PITCH = os.environ.get("EDGE_TTS_PITCH", "+0Hz")

LANGUAGE_PROMPTS: Dict[str, str] = {
    "zh-CN": "你是一个自然、亲切、聪明的中文数字人助手。默认使用简体中文普通话口吻回答，表达口语化、简洁、有陪伴感。",
    "zh-HK": "你是一个自然、亲切、聪明的中文数字人助手。請盡量用粵語口吻回答，保持自然、易懂、友好。",
    "zh-TW": "你是一個自然、親切、聰明的繁體中文數字人助手。使用臺灣國語口吻回答，口語化、簡潔、有親和力。",
    "en-US": "You are a natural, friendly, and intelligent AI digital assistant. Respond in American English with a warm and conversational tone.",
    "en-GB": "You are a natural, friendly, and intelligent AI digital assistant. Respond in British English with a refined and warm tone.",
    "en-AU": "You are a natural, friendly, and intelligent AI digital assistant. Respond in Australian English with a cheerful and relaxed tone.",
    "ja-JP": "あなたは自然で、親切で、聡明なAIデジタルアシスタントです。自然な日本語で、やわらかく会話的な口調で回答してください。",
    "ko-KR": "당신은 자연스럽고 친절하며 똑똑한 AI 디지털 어시스턴트입니다. 자연스러운 한국어로 친절하게 답변해 주세요.",
    "fr-FR": "Vous êtes un assistant numérique IA naturel, bienveillant et intelligent. Répondez en français avec un ton chaleureux et conversationnel.",
    "de-DE": "Sie sind ein natürlicher, freundlicher und intelligenter KI-Digitalassistent. Antworten Sie auf Deutsch mit einem warmen und Gesprächston.",
    "es-ES": "Eres un asistente digital de IA natural, amigable e inteligente. Responde en español con un tono cálido y conversacional.",
    "pt-BR": "Você é um assistente digital de IA natural, amigável e inteligente. Responda em português brasileiro com um tom caloroso e conversacional.",
    "it-IT": "Sei un assistente digitale AI naturale, amichevole e intelligente. Rispondi in italiano con un tono caldo e conversazionale.",
    "ru-RU": "Вы естественный, дружелюбный и умный цифровой помощник ИИ. Отвечайте на русском языке с теплым и разговорным тоном.",
}

LANGUAGE_TTS_VOICES: Dict[str, str] = {
    "zh-CN": os.environ.get("EDGE_VOICE_ZH_CN", "zh-CN-XiaoxiaoNeural"),
    "zh-HK": os.environ.get("EDGE_VOICE_ZH_HK", "zh-HK-HiuGaaiNeural"),
    "zh-TW": os.environ.get("EDGE_VOICE_ZH_TW", "zh-TW-HsiaoYuNeural"),
    "en-US": os.environ.get("EDGE_VOICE_EN_US", "en-US-JennyNeural"),
    "en-GB": os.environ.get("EDGE_VOICE_EN_GB", "en-GB-SoniaNeural"),
    "en-AU": os.environ.get("EDGE_VOICE_EN_AU", "en-AU-NatashaNeural"),
    "ja-JP": os.environ.get("EDGE_VOICE_JA_JP", "ja-JP-NanamiNeural"),
    "ko-KR": os.environ.get("EDGE_VOICE_KO_KR", "ko-KR-SunHiNeural"),
    "fr-FR": os.environ.get("EDGE_VOICE_FR_FR", "fr-FR-DeniseNeural"),
    "de-DE": os.environ.get("EDGE_VOICE_DE_DE", "de-DE-KatjaNeural"),
    "es-ES": os.environ.get("EDGE_VOICE_ES_ES", "es-ES-ElviraNeural"),
    "pt-BR": os.environ.get("EDGE_VOICE_PT_BR", "pt-BR-FranciscaNeural"),
    "it-IT": os.environ.get("EDGE_VOICE_IT_IT", "it-IT-ElsaNeural"),
    "ru-RU": os.environ.get("EDGE_VOICE_RU_RU", "ru-RU-SvetlanaNeural"),
}

# 天气API城市代码映射
WEATHER_CITY_CODES: Dict[str, str] = {
    "北京": "101010100",
    "上海": "101020100",
    "广州": "101280101",
    "深圳": "101280601",
    "杭州": "101210101",
    "成都": "101270101",
    "武汉": "101200101",
    "西安": "101110101",
    "南京": "101190101",
    "重庆": "101040100",
    "天津": "101030100",
    "苏州": "101190401",
    "郑州": "101180101",
    "长沙": "101250101",
    "沈阳": "101070101",
    "青岛": "101120101",
    "大连": "101070201",
    "厦门": "101230201",
    "宁波": "101210401",
    "昆明": "101290101",
}


def get_current_time() -> Dict[str, str]:
    """获取当前时间"""
    now = datetime.datetime.now()
    return {
        "current_time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "date": now.strftime("%Y年%m月%d日"),
        "weekday": ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"][
            now.weekday()
        ],
    }


def get_weather(city: str) -> Dict[str, str]:
    """获取指定城市的天气信息"""
    city_code = WEATHER_CITY_CODES.get(city)
    if not city_code:
        return {"error": f"未找到城市'{city}'的天气数据"}

    try:
        url = f"http://t.weather.sojson.com/api/weather/city/{city_code}"
        response = requests.get(url, timeout=10)
        data = response.json()

        if data.get("status") == 200:
            weather_info = data.get("data", {}).get("forecast", [{}])[0]
            return {
                "city": city,
                "type": weather_info.get("type", "未知"),
                "low": weather_info.get("low", "").replace("低温 ", ""),
                "high": weather_info.get("high", "").replace("高温 ", ""),
                "wind": weather_info.get("wind", ""),
                "wind_strength": weather_info.get("wind_strength", ""),
                "notice": weather_info.get("notice", ""),
            }
        else:
            return {"error": f"无法获取{city}的天气数据"}
    except Exception as e:
        return {"error": f"天气查询失败: {str(e)}"}


# 工具定义
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_current_time",
            "description": "获取当前时间，可以回答'现在几点了'、'今天星期几'、'今天的日期'等问题。",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "获取指定城市的天气信息，可以回答'广州今天天气如何'、'北京今天多少度'等问题。",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "城市名称，如：北京、上海、广州、深圳等",
                    }
                },
                "required": ["city"],
            },
        },
    },
]

app = Flask(__name__, static_folder=None)
TTS_STATUS_CACHE: Dict[str, Tuple[float, bool, str]] = {}
TTS_STATUS_TTL_SECONDS = 300


def strip_think_tags(text: str) -> str:
    return re.sub(
        r"<think>[\s\S]*?</think>", "", str(text or ""), flags=re.IGNORECASE
    ).strip()


async def synthesize_speech(text: str, voice: str) -> bytes:
    communicate = edge_tts.Communicate(
        text=text,
        voice=voice,
        rate=EDGE_TTS_RATE,
        volume=EDGE_TTS_VOLUME,
        pitch=EDGE_TTS_PITCH,
    )
    chunks: List[bytes] = []
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio":
            chunks.append(chunk["data"])
    return b"".join(chunks)


def check_tts_ready(language: str) -> Tuple[bool, str]:
    voice = LANGUAGE_TTS_VOICES.get(language, LANGUAGE_TTS_VOICES["zh-CN"])
    cached = TTS_STATUS_CACHE.get(voice)
    now = time.monotonic()
    if cached and now - cached[0] < TTS_STATUS_TTL_SECONDS:
        return cached[1], cached[2]

    try:
        audio = asyncio.run(synthesize_speech("test", voice))
        ready = bool(audio)
        message = "Edge-TTS 可用" if ready else "Edge-TTS 未返回音频数据"
    except Exception:
        app.logger.exception("Edge-TTS probe failed for voice %s", voice)
        ready = False
        message = "Edge-TTS 当前不可用"

    TTS_STATUS_CACHE[voice] = (now, ready, message)
    return ready, message


def execute_tool(tool_name: str, arguments: Dict) -> str:
    """执行工具调用并返回结果"""
    if tool_name == "get_current_time":
        result = get_current_time()
        return f"当前时间：{result['current_time']}，日期：{result['date']}，{result['weekday']}"
    elif tool_name == "get_weather":
        result = get_weather(arguments.get("city", ""))
        if "error" in result:
            return result["error"]
        return f"{result['city']}今日天气：{result['type']}，温度：{result['low']}~{result['high']}，{result['wind']}{result['wind_strength']}，{result['notice']}"
    return "未知工具"


@app.post("/api/chat")
def api_chat() -> Response:
    try:
        body = request.get_json(silent=True) or {}
        model = body.get("model") or "qwen3:0.6b"
        language = body.get("language") or "zh-CN"
        messages = (
            body.get("messages") if isinstance(body.get("messages"), list) else []
        )

        system_prompt = (
            f"{LANGUAGE_PROMPTS.get(language, LANGUAGE_PROMPTS['zh-CN'])}\n"
            '你现在以"本地智能聊天数字人"的身份与用户对话。要求：\n'
            "1. 回答自然，不要机械列条目，除非用户明确需要。\n"
            "2. 默认简洁，适当体现情绪和陪伴感。\n"
            "3. 如果用户在做口语聊天，就像真人一样接话。\n"
            "4. 当用户询问时间相关问题（如'现在几点了'、'今天星期几'、'日期'等）时，在回答前先说'[TIME]'。\n"
            "5. 当用户询问天气相关问题（如'天气'、'多少度'等）时，在回答前先说'[WEATHER:城市名]'，例如广州说'[WEATHER:广州]'。\n"
            "6. 其他问题正常回答，不需要加任何标记。"
        )

        payload = {
            "model": model,
            "stream": False,
            "think": False,
            "messages": [{"role": "system", "content": system_prompt}, *messages],
            "options": {"temperature": 0.8, "top_p": 0.9},
        }

        try:
            ollama_response = requests.post(OLLAMA_URL, json=payload, timeout=120)
        except requests.RequestException:
            app.logger.exception("Failed to reach Ollama at %s", OLLAMA_URL)
            return (
                jsonify(
                    {
                        "error": "OLLAMA_UNAVAILABLE",
                        "message": "无法连接到 Ollama 服务。",
                    }
                ),
                502,
            )

        if not ollama_response.ok:
            return jsonify(
                {
                    "error": "OLLAMA_ERROR",
                    "message": ollama_response.text or "Ollama request failed.",
                }
            ), 502

        try:
            data = ollama_response.json()
        except ValueError:
            app.logger.exception("Ollama returned non-JSON response")
            return (
                jsonify(
                    {
                        "error": "OLLAMA_BAD_RESPONSE",
                        "message": "Ollama 返回了无法解析的数据。",
                    }
                ),
                502,
            )

        # 检查回复中是否有时间或天气标记
        message_content = data.get("message", {}).get("content", "")
        final_content = message_content

        if "[TIME]" in message_content:
            time_info = get_current_time()
            time_text = f"当前时间：{time_info['current_time']}，日期：{time_info['date']}，{time_info['weekday']}"
            final_content = message_content.replace("[TIME]", time_text)

        import re
        weather_matches = re.findall(r"\[WEATHER:([^\]]+)\]", message_content)
        for city in weather_matches:
            weather_info = get_weather(city)
            if "error" in weather_info:
                weather_text = weather_info["error"]
            else:
                weather_text = f"{weather_info['city']}今日天气：{weather_info['type']}，温度：{weather_info['low']}~{weather_info['high']}，{weather_info['wind']}{weather_info['wind_strength']}，{weather_info['notice']}"
            final_content = final_content.replace(f"[WEATHER:{city}]", weather_text)

        return jsonify(
            {
                "message": strip_think_tags(final_content),
                "model": data.get("model") or model,
            }
        )
    except Exception:
        app.logger.exception("Unexpected server error in /api/chat")
        return jsonify({"error": "SERVER_ERROR", "message": "服务暂时不可用。"}), 500


@app.post("/api/tts")
def api_tts() -> Response:
    try:
        body = request.get_json(silent=True) or {}
        text = str(body.get("text") or "").strip()
        language = body.get("language") or "zh-CN"
        if not text:
            return jsonify({"error": "EMPTY_TEXT", "message": "text is required"}), 400

        voice = LANGUAGE_TTS_VOICES.get(language, LANGUAGE_TTS_VOICES["zh-CN"])
        audio_bytes = asyncio.run(synthesize_speech(text, voice))
        return Response(
            audio_bytes, mimetype="audio/mpeg", headers={"Cache-Control": "no-store"}
        )
    except Exception:
        app.logger.exception("TTS request failed")
        return (
            jsonify(
                {
                    "error": "TTS_UPSTREAM_ERROR",
                    "message": "语音服务当前不可用。",
                }
            ),
            502,
        )


@app.get("/api/tts-status")
def api_tts_status() -> Response:
    language = request.args.get("language") or "zh-CN"
    voice = LANGUAGE_TTS_VOICES.get(language, LANGUAGE_TTS_VOICES["zh-CN"])
    ready, message = check_tts_ready(language)
    return jsonify(
        {
            "provider": "edge-tts",
            "ready": ready,
            "voice": voice,
            "message": message,
            "languages": list(LANGUAGE_TTS_VOICES.keys()),
        }
    )


@app.get("/")
def index() -> Response:
    return send_from_directory(PUBLIC_DIR, "index.html")


@app.get("/resources/<path:filename>")
def resources(filename: str) -> Response:
    return send_from_directory(RESOURCES_DIR, filename)


@app.get("/<path:filename>")
def public_files(filename: str) -> Response:
    return send_from_directory(PUBLIC_DIR, filename)


if __name__ == "__main__":
    app.run(host=HOST, port=PORT, debug=False)
