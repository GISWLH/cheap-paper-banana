# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""
cheap-paper-banana Streamlit app
接受用户文本输入，并行处理以生成多个图表候选方案供比较。
"""

import streamlit as st
import asyncio
import base64
import json
import html
from io import BytesIO
from PIL import Image
from pathlib import Path
import sys
import os
from datetime import datetime

# 将项目根目录添加到路径
sys.path.insert(0, str(Path(__file__).parent))

print("调试：正在导入代理模块...")
try:
    from agents.planner_agent import PlannerAgent
    print("调试：已导入 PlannerAgent")
    from agents.visualizer_agent import VisualizerAgent
    from agents.stylist_agent import StylistAgent
    from agents.critic_agent import CriticAgent
    from agents.retriever_agent import RetrieverAgent
    from agents.vanilla_agent import VanillaAgent
    from agents.polish_agent import PolishAgent
    print("调试：已导入所有代理模块")
    from utils import config
    from utils.paperviz_processor import PaperVizProcessor
    print("调试：已导入工具模块")

    import yaml
    config_path = Path(__file__).parent / "configs" / "model_config.yaml"
    model_config_data = {}
    if config_path.exists():
        with open(config_path, "r", encoding="utf-8") as f:
            model_config_data = yaml.safe_load(f) or {}

    def get_config_val(section, key, env_var, default=""):
        val = os.getenv(env_var)
        if not val and section in model_config_data:
            val = model_config_data[section].get(key)
        return val or default

except ImportError as e:
    print(f"调试：导入错误：{e}")
    import traceback
    traceback.print_exc()
    raise e
except Exception as e:
    print(f"调试：导入过程中发生异常：{e}")
    import traceback
    traceback.print_exc()
    raise e

st.set_page_config(
    layout="wide",
    page_title="cheap-paper-banana · 低消耗配图工作台",
    page_icon="🍌"
)

# ─────────────────────────────────────────────────────────────────────────────
# (登录页已迁移至 server.py + index.html，由 FastAPI 统一处理)
# ─────────────────────────────────────────────────────────────────────────────



def clean_text(text):
    """清理文本，移除无效的 UTF-8 代理字符。"""
    if not text:
        return text
    if isinstance(text, str):
        # 移除导致 UnicodeEncodeError 的代理字符
        return text.encode('utf-8', errors='ignore').decode('utf-8', errors='ignore')
    return text

def base64_to_image(b64_str):
    """将 base64 字符串转换为 PIL 图像。"""
    if not b64_str:
        return None
    try:
        if "," in b64_str:
            b64_str = b64_str.split(",")[1]
        image_data = base64.b64decode(b64_str)
        return Image.open(BytesIO(image_data))
    except Exception:
        return None

def get_critic_round_indices(result, task_name="diagram"):
    """返回当前结果里实际存在图像的评审轮次。"""
    prefix = f"target_{task_name}_critic_desc"
    suffix = "_base64_jpg"
    round_indices = set()

    for key, value in result.items():
        if not value or not key.startswith(prefix) or not key.endswith(suffix):
            continue

        round_part = key[len(prefix):-len(suffix)]
        if round_part.isdigit():
            round_indices.add(int(round_part))

    return sorted(round_indices)

def create_sample_inputs(method_content, caption, diagram_type="Pipeline", aspect_ratio="16:9", image_size="1K", num_copies=10, max_critic_rounds=3):
    """创建多份输入数据副本用于并行处理。"""
    base_input = {
        "filename": "demo_input",
        "caption": caption,
        "content": method_content,
        "visual_intent": caption,
        "additional_info": {
            "rounded_ratio": aspect_ratio,
            "image_size": image_size
        },
        "max_critic_rounds": max_critic_rounds  # 添加评审轮次控制
    }

    # 创建 num_copies 份相同的输入，每份带有唯一标识符
    inputs = []
    for i in range(num_copies):
        input_copy = base_input.copy()
        input_copy["filename"] = f"demo_input_candidate_{i}"
        input_copy["candidate_id"] = i
        inputs.append(input_copy)

    return inputs

async def process_parallel_candidates(data_list, exp_mode="dev_planner_critic", retrieval_setting="auto", model_name="", image_model_name="", provider="evolink", api_key=""):
    """使用 PaperVizProcessor 并行处理多个候选方案。"""
    print(f"\n{'='*60}")
    print(f"[DEBUG] process_parallel_candidates 开始")
    print(f"[DEBUG]   provider={provider}, model={model_name}, image_model={image_model_name}")
    print(f"[DEBUG]   exp_mode={exp_mode}, retrieval={retrieval_setting}, candidates={len(data_list)}")
    print(f"[DEBUG]   api_key={'已设置 (' + api_key[:8] + '...)' if api_key else '未设置'}")
    print(f"{'='*60}")

    # 使用界面传入的 API Key 初始化 Provider
    if api_key:
        from utils import generation_utils
        if provider == "evolink":
            generation_utils.init_evolink_provider(api_key)
        elif provider == "gemini":
            generation_utils.init_gemini_client(api_key)
        elif provider == "laozhang":
            generation_utils.init_laozhang_client(api_key)
        elif provider == "getgoapi":
            generation_utils.init_getgoapi_client(api_key)
    else:
        print(f"[DEBUG] ⚠️ 未提供 API Key，Provider 可能无法正常工作")

    # 创建实验配置
    exp_config = config.ExpConfig(
        dataset_name="Demo",
        split_name="demo",
        exp_mode=exp_mode,
        retrieval_setting=retrieval_setting,
        model_name=model_name,
        image_model_name=image_model_name,
        provider=provider,
        work_dir=Path(__file__).parent,
    )
    print(f"[DEBUG] ExpConfig 已创建: provider={exp_config.provider}, model={exp_config.model_name}, image_model={exp_config.image_model_name}")

    # 初始化处理器及所有代理
    processor = PaperVizProcessor(
        exp_config=exp_config,
        vanilla_agent=VanillaAgent(exp_config=exp_config),
        planner_agent=PlannerAgent(exp_config=exp_config),
        visualizer_agent=VisualizerAgent(exp_config=exp_config),
        stylist_agent=StylistAgent(exp_config=exp_config),
        critic_agent=CriticAgent(exp_config=exp_config),
        retriever_agent=RetrieverAgent(exp_config=exp_config),
        polish_agent=PolishAgent(exp_config=exp_config),
    )

    # 并行处理所有候选方案（并发量由处理器控制）
    results = []
    concurrent_num = 10  # 10 个候选方案同时并行处理

    try:
        async for result_data in processor.process_queries_batch(
            data_list, max_concurrent=concurrent_num, do_eval=False
        ):
            results.append(result_data)
    finally:
        # 关闭共享 aiohttp session，避免跨 event loop 复用导致的异常与泄漏
        from utils import generation_utils
        for provider_inst in [
            getattr(generation_utils, "evolink_provider", None),
            getattr(generation_utils, "laozhang_evolink_provider", None),
        ]:
            if provider_inst and hasattr(provider_inst, "close"):
                await provider_inst.close()

    return results

async def refine_image_with_nanoviz(image_bytes, edit_prompt, aspect_ratio="21:9", image_size="2K", api_key="", provider="evolink"):
    """
    使用图像编辑 API 精修图像，支持 Evolink 和 Gemini 两种 Provider。

    参数：
        image_bytes: 图像字节数据
        edit_prompt: 描述所需修改的文本
        aspect_ratio: 输出宽高比 (21:9, 16:9, 3:2)
        image_size: 输出分辨率 (2K 或 4K)
        api_key: API 密钥
        provider: "evolink" 或 "gemini"

    返回：
        元组 (编辑后的图像字节数据, 成功消息)
    """
    try:
        from utils import generation_utils

        if provider == "gemini":
            # ====== Gemini 路径：多模态 API，直接传图片字节 ======
            if api_key:
                generation_utils.init_gemini_client(api_key)

            if generation_utils.gemini_client is None:
                return None, "❌ Gemini Client 未初始化，请在侧边栏填入 Google API Key。"

            from google.genai import types

            contents = [
                types.Part.from_text(text=edit_prompt),
                types.Part.from_bytes(mime_type="image/jpeg", data=image_bytes),
            ]
            config = types.GenerateContentConfig(
                temperature=1.0,
                max_output_tokens=8192,
                response_modalities=["IMAGE"],
                image_config=types.ImageConfig(
                    aspect_ratio=aspect_ratio,
                    image_size=image_size,
                ),
            )

            image_model = st.session_state.get("shared_image_model_name", "gemini-2.0-flash-preview-image-generation")
            response = await asyncio.to_thread(
                generation_utils.gemini_client.models.generate_content,
                model=image_model,
                contents=contents,
                config=config,
            )

            if response.candidates and response.candidates[0].content.parts:
                for part in response.candidates[0].content.parts:
                    if hasattr(part, "inline_data") and part.inline_data:
                        edited_image_data = part.inline_data.data
                        if isinstance(edited_image_data, bytes):
                            return edited_image_data, "✅ 图像精修成功！"
                        elif isinstance(edited_image_data, str):
                            return base64.b64decode(edited_image_data), "✅ 图像精修成功！"

            return None, "❌ Gemini 未返回图像数据"

        elif provider == "laozhang":
            # ====== 老张API 路径：OpenAI 兼容接口（/v1/chat/completions），图片以 base64 data-URL 传入 ======
            if api_key:
                generation_utils.init_laozhang_client(api_key)

            if generation_utils.laozhang_evolink_provider is None:
                return None, "❌ 老张API Provider 未初始化，请在侧边栏填入 API Key。"

            image_model = st.session_state.get("shared_image_model_name", "gemini-3.1-flash-image-preview")
            image_b64 = base64.b64encode(image_bytes).decode("utf-8")
            data_url = f"data:image/jpeg;base64,{image_b64}"

            prov = generation_utils.laozhang_evolink_provider
            url = f"{prov.base_url}/v1/chat/completions"
            payload = {
                "model": image_model,
                "stream": False,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": edit_prompt},
                            {"type": "image_url", "image_url": {"url": data_url}},
                        ],
                    }
                ],
            }

            import re as _re
            body = await prov._post_json(url, payload)
            raw_content = (body.get("choices", [{}])[0].get("message", {}).get("content") or "")
            print(f"[精修调试] 老张API 返回内容前300字: {raw_content[:300]}")

            # 优先匹配 markdown 内嵌 base64 图片 ![...](data:image/...;base64,...)
            match = _re.search(r'!\[.*?\]\(data:image/[^;]+;base64,([A-Za-z0-9+/=\n]+)\)', raw_content)
            if match:
                return base64.b64decode(match.group(1).replace("\n", "")), "✅ 图像精修成功！"

            # 次选：裸 data-URL
            match2 = _re.search(r'data:image/[^;]+;base64,([A-Za-z0-9+/=\n]+)', raw_content)
            if match2:
                return base64.b64decode(match2.group(1).replace("\n", "")), "✅ 图像精修成功！"

            return None, f"❌ 老张API 未返回图像数据（响应内容：{raw_content[:300]}）"

        elif provider == "getgoapi":
            # ====== GetGoAPI 路径：与老张API 相同格式 ======
            if api_key:
                generation_utils.init_getgoapi_client(api_key)

            if generation_utils.getgoapi_evolink_provider is None:
                return None, "❌ GetGoAPI Provider 未初始化，请在侧边栏填入 API Key。"

            image_model = st.session_state.get("shared_image_model_name", "gemini-3.1-flash-image-preview")
            image_b64 = base64.b64encode(image_bytes).decode("utf-8")
            data_url = f"data:image/jpeg;base64,{image_b64}"

            prov = generation_utils.getgoapi_evolink_provider
            url = f"{prov.base_url}/v1/chat/completions"
            payload = {
                "model": image_model,
                "stream": False,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": edit_prompt},
                            {"type": "image_url", "image_url": {"url": data_url}},
                        ],
                    }
                ],
            }

            import re as _re
            body = await prov._post_json(url, payload)
            raw_content = (body.get("choices", [{}])[0].get("message", {}).get("content") or "")
            print(f"[精修调试] GetGoAPI 返回内容前300字: {raw_content[:300]}")

            match = _re.search(r'!\[.*?\]\(data:image/[^;]+;base64,([A-Za-z0-9+/=\n]+)\)', raw_content)
            if match:
                return base64.b64decode(match.group(1).replace("\n", "")), "✅ 图像精修成功！"

            match2 = _re.search(r'data:image/[^;]+;base64,([A-Za-z0-9+/=\n]+)', raw_content)
            if match2:
                return base64.b64decode(match2.group(1).replace("\n", "")), "✅ 图像精修成功！"

            return None, f"❌ GetGoAPI 未返回图像数据（响应内容：{raw_content[:300]}）"

        else:
            # ====== Evolink 路径：上传图片获取 URL → image_urls ======
            if api_key:
                generation_utils.init_evolink_provider(api_key)

            if generation_utils.evolink_provider is None:
                return None, "❌ Evolink Provider 未初始化，请在侧边栏填入 API Key。"

            image_model = st.session_state.get("tab1_image_model_name", "nano-banana-2-lite")

            # 步骤 1：上传原始图片到 Evolink 文件服务
            image_b64 = base64.b64encode(image_bytes).decode("utf-8")
            ref_image_url = await generation_utils.upload_image_to_evolink(image_b64, media_type="image/jpeg")
            print(f"[精修] 参考图已上传: {ref_image_url[:80]}...")

            # 步骤 2：图像生成 API（传入参考图 URL）
            result = await generation_utils.evolink_provider.generate_image(
                model_name=image_model,
                prompt=edit_prompt,
                aspect_ratio=aspect_ratio,
                quality=image_size,
                image_urls=[ref_image_url],
                max_attempts=3,
                retry_delay=10,
            )

            if result and result[0] and result[0] != "Error":
                edited_image_data = base64.b64decode(result[0])
                return edited_image_data, "✅ 图像精修成功！"

            return None, "❌ 图像精修失败，未返回有效图像数据"

    except Exception as e:
        return None, f"❌ 错误：{str(e)}"


async def generate_banana_image_from_prompt(
    prompt,
    aspect_ratio="16:9",
    image_size="2K",
    api_key="",
    provider="laozhang",
    image_model_name="",
):
    """
    Banana 文生图：单条 prompt 直接生成单张图片。

    说明：
        - LaoZhang / Gemini 路径使用原生 image generation 配置，支持 1K/2K/4K 和多种宽高比。
        - Evolink 路径复用现有 provider.generate_image 接口。
    """
    try:
        from utils import generation_utils

        model_name = image_model_name or st.session_state.get("shared_image_model_name", "")
        if not model_name:
            return None, "❌ 未设置图像模型，请先在上方 API 与模型配置中填写。"

        if model_name == "gemini-2.5-flash-image" and image_size != "1K":
            return None, "❌ Nano Banana 标准模型当前按 1K 使用；如需 2K / 4K，请切换 Banana2 或 Pro。"

        if provider == "gemini":
            if api_key:
                generation_utils.init_gemini_client(api_key)

            if generation_utils.gemini_client is None:
                return None, "❌ Gemini Client 未初始化，请先填写 Google API Key。"

            from google.genai import types

            contents = [types.Part.from_text(text=prompt)]
            config = types.GenerateContentConfig(
                temperature=1.0,
                max_output_tokens=8192,
                response_modalities=["IMAGE"],
                image_config=types.ImageConfig(
                    aspect_ratio=aspect_ratio,
                    image_size=image_size,
                ),
            )

            response = await asyncio.to_thread(
                generation_utils.gemini_client.models.generate_content,
                model=model_name,
                contents=contents,
                config=config,
            )

            if response.candidates and response.candidates[0].content.parts:
                for part in response.candidates[0].content.parts:
                    if hasattr(part, "inline_data") and part.inline_data:
                        image_data = part.inline_data.data
                        if isinstance(image_data, bytes):
                            return image_data, "✅ Banana 图像生成成功！"
                        if isinstance(image_data, str):
                            return base64.b64decode(image_data), "✅ Banana 图像生成成功！"

            return None, "❌ Gemini 未返回图像数据。"

        if provider == "laozhang":
            if api_key:
                generation_utils.init_laozhang_client(api_key)

            if generation_utils.laozhang_client is None:
                return None, "❌ 老张 API Client 未初始化，请先填写 API Key。"

            from google.genai import types

            contents = [types.Part.from_text(text=prompt)]
            config = types.GenerateContentConfig(
                temperature=1.0,
                max_output_tokens=8192,
                response_modalities=["IMAGE"],
                image_config=types.ImageConfig(
                    aspect_ratio=aspect_ratio,
                    image_size=image_size,
                ),
            )

            response = await asyncio.to_thread(
                generation_utils.laozhang_client.models.generate_content,
                model=model_name,
                contents=contents,
                config=config,
            )

            if response.candidates and response.candidates[0].content.parts:
                for part in response.candidates[0].content.parts:
                    if hasattr(part, "inline_data") and part.inline_data:
                        image_data = part.inline_data.data
                        if isinstance(image_data, bytes):
                            return image_data, "✅ Banana 图像生成成功！"
                        if isinstance(image_data, str):
                            return base64.b64decode(image_data), "✅ Banana 图像生成成功！"

            return None, "❌ 老张 API 未返回图像数据。"

        if provider == "getgoapi":
            if api_key:
                generation_utils.init_getgoapi_client(api_key)

            # Nano Banana 模型在 GetGoAPI 只支持 OpenAI 兼容路径（/v1/chat/completions）
            # gemini-2.5-flash-image 支持 Google native 路径（/v1beta，可 2K/4K）
            _nano_banana_models = {"gemini-3.1-flash-image-preview", "gemini-3-pro-image-preview"}

            if model_name in _nano_banana_models:
                # ====== OpenAI 兼容路径（Nano Banana，1K 1:1）======
                if generation_utils.getgoapi_evolink_provider is None:
                    return None, "❌ GetGoAPI Provider 未初始化，请先填写 API Key。"

                prov = generation_utils.getgoapi_evolink_provider
                url = f"{prov.base_url}/v1/chat/completions"
                payload = {
                    "model": model_name,
                    "stream": False,
                    "messages": [{"role": "user", "content": prompt}],
                }

                import re as _re
                body = await prov._post_json(url, payload)
                raw_content = (body.get("choices", [{}])[0].get("message", {}).get("content") or "")

                # 提取 base64 图片
                match = _re.search(r'data:image/[^;]+;base64,([A-Za-z0-9+/=\n]+)', raw_content)
                if match:
                    return base64.b64decode(match.group(1).replace("\n", "")), "✅ Banana 图像生成成功！"

                return None, f"❌ GetGoAPI (OpenAI) 未返回图像数据。"
            else:
                # ====== Google native 路径（gemini-2.5-flash-image，支持 2K/4K）======
                if generation_utils.getgoapi_client is None:
                    return None, "❌ GetGoAPI Client 未初始化，请先填写 API Key。"

                from google.genai import types

                contents = [types.Part.from_text(text=prompt)]
                config = types.GenerateContentConfig(
                    temperature=1.0,
                    max_output_tokens=8192,
                    response_modalities=["IMAGE"],
                    image_config=types.ImageConfig(
                        aspect_ratio=aspect_ratio,
                        image_size=image_size,
                    ),
                )

                response = await asyncio.to_thread(
                    generation_utils.getgoapi_client.models.generate_content,
                    model=model_name,
                    contents=contents,
                    config=config,
                )

                if response.candidates and response.candidates[0].content.parts:
                    for part in response.candidates[0].content.parts:
                        if hasattr(part, "inline_data") and part.inline_data:
                            image_data = part.inline_data.data
                            if isinstance(image_data, bytes):
                                return image_data, "✅ Banana 图像生成成功！"
                            if isinstance(image_data, str):
                                return base64.b64decode(image_data), "✅ Banana 图像生成成功！"

                return None, "❌ GetGoAPI 未返回图像数据。"

        if api_key:
            generation_utils.init_evolink_provider(api_key)

        if generation_utils.evolink_provider is None:
            return None, "❌ Evolink Provider 未初始化，请先填写 API Key。"

        result = await generation_utils.evolink_provider.generate_image(
            model_name=model_name,
            prompt=prompt,
            aspect_ratio=aspect_ratio,
            quality=image_size,
            max_attempts=3,
            retry_delay=10,
        )

        if result and result[0] and result[0] != "Error":
            return base64.b64decode(result[0]), "✅ Banana 图像生成成功！"

        return None, "❌ Evolink 未返回有效图像数据。"

    except Exception as e:
        return None, f"❌ 错误：{str(e)}"


def get_evolution_stages(result, exp_mode):
    """从结果中提取所有演化阶段（图像和描述）。"""
    task_name = "diagram"
    stages = []

    # 阶段 1：规划器输出
    planner_img_key = f"target_{task_name}_desc0_base64_jpg"
    planner_desc_key = f"target_{task_name}_desc0"
    if planner_img_key in result and result[planner_img_key]:
        stages.append({
            "name": "📋 规划器",
            "slug": "planner",
            "image_key": planner_img_key,
            "desc_key": planner_desc_key,
            "description": "基于方法内容生成的初始图表规划"
        })

    # 阶段 2：风格化器输出（仅限 demo_full 模式）
    if exp_mode == "demo_full":
        stylist_img_key = f"target_{task_name}_stylist_desc0_base64_jpg"
        stylist_desc_key = f"target_{task_name}_stylist_desc0"
        if stylist_img_key in result and result[stylist_img_key]:
            stages.append({
                "name": "✨ 风格化器",
                "slug": "stylist",
                "image_key": stylist_img_key,
                "desc_key": stylist_desc_key,
                "description": "经过风格优化的描述"
            })

    # 阶段 3+：评审迭代
    for round_idx in get_critic_round_indices(result, task_name):
        critic_img_key = f"target_{task_name}_critic_desc{round_idx}_base64_jpg"
        critic_desc_key = f"target_{task_name}_critic_desc{round_idx}"
        critic_sugg_key = f"target_{task_name}_critic_suggestions{round_idx}"

        if critic_img_key in result and result[critic_img_key]:
            stages.append({
                "name": f"🔍 评审第 {round_idx + 1} 轮",
                "slug": f"critic_round_{round_idx + 1}",
                "image_key": critic_img_key,
                "desc_key": critic_desc_key,
                "suggestions_key": critic_sugg_key,
                "description": f"根据评审反馈进行优化（第 {round_idx + 1} 次迭代）"
            })

    return stages

def display_candidate_result(result, candidate_id, exp_mode):
    """展示单个候选方案的结果。"""
    stages = get_evolution_stages(result, exp_mode)
    pipeline_label = "完整链路" if exp_mode == "demo_full" else "标准链路"
    final_stage = stages[-1] if stages else None
    fallback_desc_keys = [
        "target_diagram_critic_desc2",
        "target_diagram_critic_desc1",
        "target_diagram_critic_desc0",
        "target_diagram_stylist_desc0",
        "target_diagram_desc0",
    ]
    fallback_desc_key = next((key for key in fallback_desc_keys if result.get(key)), None)
    error_messages = []
    for key, value in result.items():
        if key.endswith("_generation_error") and value:
            cleaned_value = clean_text(value)
            if cleaned_value not in error_messages:
                error_messages.append(cleaned_value)

    st.markdown(
        f"""
        <div class="pb-candidate-head">
          <span class="pb-candidate-index">方案 {candidate_id + 1:02d}</span>
          <span class="pb-candidate-chip">{pipeline_label}</span>
          <span class="pb-candidate-chip">{len(stages)} 阶段</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 展示最终图像
    if final_stage:
        img = base64_to_image(result[final_stage["image_key"]])
        if img:
            st.image(img, use_container_width=True, caption="最终候选图")

            # 添加下载按钮
            buffered = BytesIO()
            img.save(buffered, format="PNG")
            st.download_button(
                label="⬇️ 下载",
                data=buffered.getvalue(),
                file_name=f"candidate_{candidate_id}.png",
                mime="image/png",
                key=f"download_candidate_{candidate_id}",
                use_container_width=True
            )
        else:
            st.error(f"候选方案 {candidate_id} 的图像解码失败")
    else:
        st.warning(f"候选方案 {candidate_id} 未生成图像")
        for error_message in error_messages:
            st.error(f"生成失败原因：{error_message}")

    # 在折叠面板中展示演化时间线
    if len(stages) > 1:
        with st.expander(f"🔄 查看演化时间线（{len(stages)} 个阶段）", expanded=False):
            st.caption("查看图表在不同流水线阶段的演化过程")

            for idx, stage in enumerate(stages):
                st.markdown(f"### {stage['name']}")
                st.caption(stage['description'])

                # 展示该阶段的图像
                stage_img = base64_to_image(result.get(stage['image_key']))
                if stage_img:
                    st.image(stage_img, use_container_width=True)

                # 展示描述
                if stage['desc_key'] in result:
                    with st.expander(f"📝 描述", expanded=False):
                        cleaned_desc = clean_text(result[stage['desc_key']])
                        st.write(cleaned_desc)

                # 展示评审建议（如有）
                if 'suggestions_key' in stage and stage['suggestions_key'] in result:
                    suggestions = result[stage['suggestions_key']]
                    with st.expander(f"💡 评审建议", expanded=False):
                        cleaned_sugg = clean_text(suggestions)
                        if cleaned_sugg.strip() == "No changes needed.":
                            st.success("✅ 无需修改——迭代已停止。")
                        else:
                            st.write(cleaned_sugg)

                # 在阶段之间添加分隔线（最后一个除外）
                if idx < len(stages) - 1:
                    st.divider()
    else:
        # 如果只有一个阶段，使用更简洁的折叠面板展示描述
        with st.expander(f"📝 查看描述", expanded=False):
            desc_key_to_show = final_stage["desc_key"] if final_stage and final_stage["desc_key"] in result else fallback_desc_key
            if desc_key_to_show:
                # 清理文本，移除无效的 UTF-8 字符
                cleaned_desc = clean_text(result[desc_key_to_show])
                st.write(cleaned_desc)
            else:
                st.info("暂无描述")

_THEME_PRESETS = {
    "glass_light": {
        "app-bg": "radial-gradient(circle at 8% 0%, rgba(134, 196, 255, 0.28), transparent 28%), radial-gradient(circle at 92% 10%, rgba(189, 233, 255, 0.62), transparent 24%), linear-gradient(180deg, #f8fbff 0%, #eff4fb 48%, #e8eef8 100%)",
        "bg-grid": "linear-gradient(120deg, rgba(92, 118, 158, 0.08) 1px, transparent 1px), linear-gradient(0deg, rgba(92, 118, 158, 0.06) 1px, transparent 1px)",
        "bg-orb": "radial-gradient(circle at 50% 0%, rgba(255, 255, 255, 0.9), rgba(255,255,255,0) 62%)",
        "panel-bg": "linear-gradient(180deg, rgba(255,255,255,0.76), rgba(255,255,255,0.62))",
        "panel-bg-strong": "linear-gradient(180deg, rgba(255,255,255,0.88), rgba(246,250,255,0.72))",
        "panel-soft": "rgba(255, 255, 255, 0.56)",
        "panel-muted": "rgba(248, 251, 255, 0.64)",
        "input-bg": "rgba(255, 255, 255, 0.76)",
        "pill-bg": "rgba(255,255,255,0.58)",
        "line": "rgba(96, 122, 158, 0.18)",
        "line-strong": "rgba(96, 122, 158, 0.3)",
        "line-accent": "rgba(10, 132, 255, 0.36)",
        "text": "#0f172a",
        "text-muted": "#475569",
        "text-soft": "#74829a",
        "accent": "#0a84ff",
        "accent-strong": "#0066d8",
        "accent-soft": "rgba(10, 132, 255, 0.12)",
        "accent-ghost": "linear-gradient(135deg, rgba(10, 132, 255, 0.14), rgba(255, 255, 255, 0.44))",
        "accent-alt": "#1ec8a5",
        "success": "#10b981",
        "success-soft": "rgba(16, 185, 129, 0.14)",
        "badge-on": "#ffffff",
        "shadow-lg": "0 32px 80px rgba(112, 130, 162, 0.18)",
        "shadow-md": "0 18px 42px rgba(112, 130, 162, 0.12)",
        "focus": "0 0 0 3px rgba(10, 132, 255, 0.15)",
        "image-shadow": "0 24px 54px rgba(112, 130, 162, 0.18)",
    },
    "obsidian_dark": {
        "app-bg": "radial-gradient(circle at 8% 0%, rgba(42, 92, 173, 0.34), transparent 26%), radial-gradient(circle at 92% 10%, rgba(79, 181, 255, 0.18), transparent 24%), linear-gradient(180deg, #09101d 0%, #0b1220 48%, #060b15 100%)",
        "bg-grid": "linear-gradient(120deg, rgba(255,255,255,0.04) 1px, transparent 1px), linear-gradient(0deg, rgba(255,255,255,0.03) 1px, transparent 1px)",
        "bg-orb": "radial-gradient(circle at 50% 0%, rgba(74, 124, 212, 0.32), rgba(0,0,0,0) 62%)",
        "panel-bg": "linear-gradient(180deg, rgba(15,23,38,0.82), rgba(10,16,28,0.72))",
        "panel-bg-strong": "linear-gradient(180deg, rgba(18,28,46,0.88), rgba(10,16,28,0.8))",
        "panel-soft": "rgba(20, 30, 49, 0.64)",
        "panel-muted": "rgba(13, 21, 35, 0.64)",
        "input-bg": "rgba(15, 23, 38, 0.84)",
        "pill-bg": "rgba(15, 23, 38, 0.62)",
        "line": "rgba(255,255,255,0.1)",
        "line-strong": "rgba(255,255,255,0.18)",
        "line-accent": "rgba(110, 184, 255, 0.34)",
        "text": "#f5f7fb",
        "text-muted": "#ced7e4",
        "text-soft": "#8390a7",
        "accent": "#7dc1ff",
        "accent-strong": "#5ea9ff",
        "accent-soft": "rgba(125, 193, 255, 0.16)",
        "accent-ghost": "linear-gradient(135deg, rgba(110, 184, 255, 0.18), rgba(20, 30, 49, 0.58))",
        "accent-alt": "#51d6be",
        "success": "#34d399",
        "success-soft": "rgba(52, 211, 153, 0.14)",
        "badge-on": "#07101d",
        "shadow-lg": "0 34px 92px rgba(0, 0, 0, 0.34)",
        "shadow-md": "0 18px 42px rgba(0, 0, 0, 0.22)",
        "focus": "0 0 0 3px rgba(125, 193, 255, 0.16)",
        "image-shadow": "0 24px 54px rgba(0, 0, 0, 0.34)",
    },
}


def build_app_css(theme_mode="glass_light"):
    palette = _THEME_PRESETS.get(theme_mode, _THEME_PRESETS["glass_light"])
    theme_vars = "\n".join(f"    --{key}: {value};" for key, value in palette.items())
    return f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=Instrument+Sans:wght@400;500;600;700&family=Instrument+Serif:ital@0;1&family=Noto+Sans+SC:wght@400;500;600&display=swap');

:root {{
{theme_vars}
}}

section[data-testid="stSidebar"],
button[data-testid="stSidebarCollapsedControl"],
[data-testid="stSidebarCollapsedControl"],
div[data-testid="collapsedControl"] {{
    display: none !important;
}}

.stApp {{
    position: relative;
    background: var(--app-bg) !important;
    color: var(--text) !important;
    overflow-x: hidden;
}}

.stApp::before {{
    content: "";
    position: fixed;
    inset: 0;
    pointer-events: none;
    background-image: var(--bg-grid);
    background-size: 42px 42px;
    mask-image: linear-gradient(to bottom, rgba(0,0,0,0.85), transparent 82%);
    opacity: 0.86;
    z-index: 0;
}}

.stApp::after {{
    content: "";
    position: fixed;
    inset: 0;
    pointer-events: none;
    background: var(--bg-orb);
    filter: blur(110px);
    opacity: 0.95;
    z-index: 0;
}}

.stApp > * {{
    position: relative;
    z-index: 1;
}}

[data-testid="stAppViewContainer"],
[data-testid="stHeader"] {{
    background: transparent !important;
}}

.block-container {{
    max-width: 1320px !important;
    margin: 0 auto !important;
    padding: 0 1.45rem 4rem !important;
}}

@keyframes pb-rise {{
    from {{ opacity: 0; transform: translateY(12px); }}
    to   {{ opacity: 1; transform: translateY(0); }}
}}

@keyframes pb-pulse {{
    0%, 100% {{ box-shadow: 0 0 0 0 var(--success-soft); }}
    50% {{ box-shadow: 0 0 0 7px rgba(16,185,129,0); }}
}}

.pb-reveal {{
    animation: pb-rise 0.55s ease both;
}}

.pb-reveal-delay {{
    animation-delay: 0.08s;
}}

.pb-topbar {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
    margin: 0.18rem 0 1rem;
    padding: 0.92rem 1.08rem;
    min-height: 76px;
    border-radius: 22px;
    border: 1px solid var(--line);
    background: var(--panel-bg);
    backdrop-filter: blur(24px);
    box-shadow: var(--shadow-md);
}}

.pb-brand {{
    display: flex;
    align-items: center;
    gap: 0.9rem;
    min-width: 0;
}}

.pb-brand-mark {{
    width: 2.72rem;
    height: 2.72rem;
    border-radius: 18px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    background: linear-gradient(135deg, var(--accent), var(--accent-alt));
    color: var(--badge-on);
    font-family: "IBM Plex Mono", monospace;
    font-size: 0.78rem;
    letter-spacing: 0.2em;
    text-transform: uppercase;
    box-shadow: 0 14px 30px rgba(10,132,255,0.2);
}}

.pb-brand-copy {{
    display: grid;
    gap: 0.08rem;
}}

.pb-brand-title {{
    font-family: "Instrument Sans", sans-serif;
    font-size: 1.04rem;
    font-weight: 600;
    color: var(--text);
    line-height: 1.05;
}}

.pb-brand-subtitle {{
    font-family: "IBM Plex Mono", monospace;
    font-size: 0.64rem;
    letter-spacing: 0.18em;
    text-transform: uppercase;
    color: var(--text-soft);
}}

.pb-topbar-meta {{
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: 0.55rem;
}}

.pb-meta-pill {{
    display: inline-flex;
    align-items: center;
    gap: 0.48rem;
    padding: 0.48rem 0.72rem;
    border-radius: 999px;
    border: 1px solid var(--line);
    background: var(--pill-bg);
    color: var(--text-soft);
    font-family: "IBM Plex Mono", monospace;
    font-size: 0.66rem;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    backdrop-filter: blur(20px);
}}

.pb-meta-pill strong {{
    color: var(--text);
    font-weight: 500;
}}

.pb-meta-pill.live {{
    border-color: var(--line-accent);
}}

.pb-meta-dot {{
    width: 0.48rem;
    height: 0.48rem;
    border-radius: 50%;
    background: var(--success);
    animation: pb-pulse 2.4s ease-in-out infinite;
}}

[data-testid="stRadio"] {{
    margin: 0.18rem 0 1rem !important;
}}

[data-testid="stRadio"] > div {{
    display: flex !important;
    justify-content: stretch !important;
}}

[data-testid="stRadio"] [role="radiogroup"] {{
    width: 100%;
    min-height: 76px;
    display: flex !important;
    align-items: center;
    justify-content: center;
    gap: 0.38rem;
    padding: 0.34rem;
    border-radius: 22px;
    border: 1px solid var(--line);
    background: var(--panel-bg);
    box-shadow: var(--shadow-md);
    backdrop-filter: blur(24px);
}}

[data-testid="stRadio"] label[data-baseweb="radio"] {{
    flex: 1 1 0;
    justify-content: center;
    margin: 0 !important;
    padding: 0.58rem 0.52rem !important;
    border-radius: 999px;
    border: 1px solid transparent;
    background: transparent;
    transition: background 0.18s ease, border-color 0.18s ease, box-shadow 0.18s ease, transform 0.18s ease;
}}

[data-testid="stRadio"] label[data-baseweb="radio"]:hover {{
    border-color: var(--line);
    background: var(--pill-bg);
}}

[data-testid="stRadio"] label[data-baseweb="radio"]:has(input:checked) {{
    border-color: transparent;
    background: linear-gradient(135deg, var(--accent), var(--accent-alt));
    box-shadow: 0 12px 28px rgba(10,132,255,0.22);
}}

[data-testid="stRadio"] label[data-baseweb="radio"] > div:first-of-type {{
    display: none !important;
}}

[data-testid="stRadio"] label[data-baseweb="radio"] > div:last-of-type {{
    margin-left: 0 !important;
}}

[data-testid="stRadio"] label[data-baseweb="radio"] [data-testid="stMarkdownContainer"] p {{
    margin: 0 !important;
    text-align: center;
    font-family: "IBM Plex Mono", monospace !important;
    font-size: 0.66rem !important;
    letter-spacing: 0.11em !important;
    text-transform: uppercase !important;
    color: var(--text-soft) !important;
}}

[data-testid="stRadio"] label[data-baseweb="radio"]:has(input:checked) [data-testid="stMarkdownContainer"] p {{
    color: var(--badge-on) !important;
}}

.pb-kicker {{
    margin: 0;
    font-family: "IBM Plex Mono", monospace !important;
    text-transform: uppercase;
    letter-spacing: 0.24em;
    font-size: 0.67rem !important;
    color: var(--accent) !important;
}}

.pb-hero-shell {{
    margin: 0.12rem 0 1.1rem;
    padding: 0.7rem;
    border-radius: 30px;
    border: 1px solid var(--line);
    background: var(--panel-bg);
    box-shadow: var(--shadow-lg);
    position: relative;
    overflow: hidden;
}}

.pb-hero-shell::before {{
    content: "";
    position: absolute;
    inset: -18% -6% auto;
    height: 58%;
    background: linear-gradient(120deg, var(--accent-soft), transparent 42%);
    pointer-events: none;
}}

.pb-hero-shell::after {{
    content: "";
    position: absolute;
    right: -6%;
    bottom: -20%;
    width: 46%;
    height: 54%;
    background: radial-gradient(circle, rgba(255,255,255,0.34), rgba(255,255,255,0) 72%);
    pointer-events: none;
}}

.pb-hero-grid {{
    display: grid;
    grid-template-columns: minmax(0, 1.56fr) minmax(320px, 0.94fr);
    gap: 1rem;
    position: relative;
    z-index: 1;
}}

.pb-hero-copy,
.pb-hero-side {{
    border-radius: 24px;
    border: 1px solid var(--line);
    background: var(--panel-bg-strong);
    backdrop-filter: blur(26px);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.12);
}}

.pb-hero-copy {{
    padding: 1.34rem 1.38rem 1.2rem;
}}

.pb-hero-copy h1 {{
    margin: 0.35rem 0 0.64rem;
    font-family: "Instrument Sans", sans-serif !important;
    font-size: clamp(2.15rem, 3.8vw, 3.7rem) !important;
    letter-spacing: -0.055em !important;
    color: var(--text) !important;
    font-weight: 700 !important;
    line-height: 0.97 !important;
    max-width: 11.2em;
}}

.pb-hero-copy h1 .serif {{
    font-family: "Instrument Serif", serif;
    font-style: italic;
    font-weight: 400;
}}

.pb-command-copy {{
    margin: 0 0 1rem;
    max-width: 54rem;
    color: var(--text-muted) !important;
    font-family: "Noto Sans SC", sans-serif !important;
    line-height: 1.75 !important;
    font-size: 0.98rem !important;
}}

.pb-hero-pills {{
    display: flex;
    flex-wrap: wrap;
    gap: 0.52rem;
    margin: 0 0 1rem;
}}

.pb-hero-pill {{
    display: inline-flex;
    align-items: center;
    padding: 0.42rem 0.72rem;
    border-radius: 999px;
    border: 1px solid var(--line);
    background: var(--pill-bg);
    font-family: "IBM Plex Mono", monospace;
    font-size: 0.66rem;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    color: var(--text-soft);
}}

.pb-workspace-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
    gap: 0.82rem;
}}

.pb-workspace-card {{
    border-radius: 20px;
    border: 1px solid var(--line);
    background: var(--panel-muted);
    padding: 1rem 1rem 0.95rem;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.08);
}}

.pb-workspace-label {{
    display: inline-flex;
    align-items: center;
    padding: 0.3rem 0.56rem;
    border-radius: 999px;
    border: 1px solid var(--line);
    background: var(--pill-bg);
    font-family: "IBM Plex Mono", monospace;
    font-size: 0.6rem;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: var(--accent);
}}

.pb-workspace-title {{
    display: block;
    margin: 0.76rem 0 0.2rem;
    font-family: "Instrument Sans", sans-serif;
    font-size: 1.2rem;
    font-weight: 600;
    color: var(--text);
}}

.pb-workspace-copy {{
    margin: 0;
    color: var(--text-muted) !important;
    font-family: "Noto Sans SC", sans-serif !important;
    font-size: 0.92rem !important;
    line-height: 1.72 !important;
}}

.pb-workspace-meta {{
    margin-top: 0.78rem;
    display: flex;
    flex-wrap: wrap;
    gap: 0.42rem;
}}

.pb-workspace-tag {{
    display: inline-flex;
    align-items: center;
    border-radius: 999px;
    padding: 0.26rem 0.54rem;
    background: var(--accent-soft);
    color: var(--accent-strong);
    font-family: "IBM Plex Mono", monospace;
    font-size: 0.62rem;
    letter-spacing: 0.08em;
    text-transform: uppercase;
}}

.pb-hero-side {{
    padding: 1.18rem;
}}

.pb-side-kicker {{
    display: inline-block;
    font-family: "IBM Plex Mono", monospace;
    font-size: 0.62rem;
    letter-spacing: 0.16em;
    text-transform: uppercase;
    color: var(--text-soft);
}}

.pb-side-title {{
    margin: 0.48rem 0 0.9rem;
    font-family: "Instrument Sans", sans-serif !important;
    font-size: 1.3rem !important;
    letter-spacing: -0.03em !important;
}}

.pb-status-list {{
    display: grid;
    gap: 0.68rem;
    margin: 0 0 0.95rem;
}}

.pb-status-row {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 0.9rem;
    padding: 0.78rem 0.84rem;
    border-radius: 18px;
    border: 1px solid var(--line);
    background: var(--panel-muted);
}}

.pb-status-row span {{
    display: block;
    font-family: "IBM Plex Mono", monospace;
    font-size: 0.6rem;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--text-soft);
}}

.pb-status-row strong {{
    display: block;
    margin-top: 0.24rem;
    font-family: "Instrument Sans", sans-serif;
    font-size: 0.96rem;
    font-weight: 600;
    color: var(--text);
}}

.pb-status-chip {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    padding: 0.3rem 0.58rem;
    border-radius: 999px;
    border: 1px solid var(--line);
    background: var(--pill-bg);
    font-family: "IBM Plex Mono", monospace;
    font-size: 0.58rem;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    color: var(--text-soft);
    white-space: nowrap;
}}

.pb-status-chip.live {{
    color: var(--success);
    border-color: rgba(16,185,129,0.28);
    background: var(--success-soft);
}}

.pb-status-chip.pending {{
    color: var(--accent-strong);
    border-color: var(--line-accent);
    background: var(--accent-soft);
}}

.pb-ops-ribbon {{
    margin: 0.24rem 0 1.25rem;
    padding: 0.52rem;
    border-radius: 20px;
    border: 1px solid var(--line);
    background: var(--panel-bg);
    box-shadow: var(--shadow-md);
}}

.pb-ops-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 0.52rem;
}}

.pb-ops-card {{
    border-radius: 16px;
    border: 1px solid var(--line);
    background: var(--panel-muted);
    padding: 0.72rem 0.78rem;
    min-height: 84px;
}}

.pb-ops-card span {{
    display: block;
    font-family: "IBM Plex Mono", monospace;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    font-size: 0.56rem;
    color: var(--text-soft);
}}

.pb-ops-card strong {{
    display: block;
    margin-top: 0.4rem;
    font-family: "Instrument Sans", sans-serif;
    font-weight: 600;
    font-size: 0.9rem;
    color: var(--text);
    word-break: break-word;
}}

.pb-ops-card.accent {{
    background: var(--accent-ghost);
    border-color: var(--line-accent);
}}

.pb-section-label {{
    font-family: "IBM Plex Mono", monospace;
    font-size: 0.68rem;
    letter-spacing: 0.26em;
    text-transform: uppercase;
    color: var(--accent) !important;
    margin: 2rem 0 0.75rem;
    display: flex;
    align-items: center;
    gap: 0.78rem;
    font-weight: 500;
}}

.pb-section-label::after {{
    content: "";
    flex: 1;
    height: 1px;
    background: linear-gradient(to right, var(--line-strong), transparent);
}}

[data-testid="stExpander"] {{
    background: var(--panel-bg) !important;
    border: 1px solid var(--line) !important;
    border-radius: 18px !important;
    margin-bottom: 1.05rem !important;
    box-shadow: var(--shadow-md) !important;
    overflow: hidden !important;
}}

[data-testid="stExpander"] summary,
[data-testid="stExpander"] > div:first-child {{
    font-family: "IBM Plex Mono", monospace !important;
    font-size: 0.76rem !important;
    letter-spacing: 0.08em !important;
    color: var(--text-muted) !important;
    background: transparent !important;
}}

[data-testid="stExpander"] > div:last-child {{
    border-top: 1px solid var(--line) !important;
    background: transparent !important;
}}

[data-testid="stTabs"] [role="tablist"] {{
    margin-top: 0.36rem;
    padding: 0.28rem;
    border-radius: 18px;
    background: var(--panel-bg);
    border: 1px solid var(--line);
    gap: 0.42rem !important;
    box-shadow: var(--shadow-md);
}}

[data-testid="stTabs"] [role="tab"] {{
    border-radius: 14px !important;
    border: 1px solid transparent !important;
    padding: 0.72rem 1.18rem !important;
    font-family: "IBM Plex Mono", monospace !important;
    font-size: 0.72rem !important;
    letter-spacing: 0.14em !important;
    text-transform: uppercase !important;
    color: var(--text-soft) !important;
    background: transparent !important;
    transition: all 0.2s ease !important;
}}

[data-testid="stTabs"] [role="tab"]:hover {{
    color: var(--text-muted) !important;
    border-color: var(--line) !important;
}}

[data-testid="stTabs"] [role="tab"][aria-selected="true"] {{
    color: var(--badge-on) !important;
    border-color: transparent !important;
    background: linear-gradient(135deg, var(--accent), var(--accent-alt)) !important;
    box-shadow: 0 12px 28px rgba(10,132,255,0.24) !important;
}}

[data-testid="stTabContent"] {{
    padding-top: 1.22rem !important;
}}

[data-testid="stTextArea"] textarea,
[data-testid="stTextInput"] > div > div > input,
[data-testid="stNumberInput"] input {{
    background: var(--input-bg) !important;
    border: 1px solid var(--line) !important;
    border-radius: 14px !important;
    color: var(--text) !important;
    font-family: "Noto Sans SC", sans-serif !important;
    font-size: 0.95rem !important;
    line-height: 1.72 !important;
    caret-color: var(--accent) !important;
    transition: border-color 0.2s, box-shadow 0.2s, background 0.2s !important;
}}

[data-testid="stTextArea"] textarea:focus,
[data-testid="stTextInput"] > div > div > input:focus,
[data-testid="stNumberInput"] input:focus {{
    border-color: var(--accent) !important;
    box-shadow: var(--focus) !important;
}}

[data-testid="stTextArea"] textarea::placeholder,
[data-testid="stTextInput"] input::placeholder {{
    color: var(--text-soft) !important;
}}

[data-testid="stSelectbox"] > div > div,
[data-baseweb="select"] > div {{
    background: var(--input-bg) !important;
    border: 1px solid var(--line) !important;
    border-radius: 14px !important;
    color: var(--text) !important;
    font-family: "IBM Plex Mono", monospace !important;
}}

[data-testid="stTextArea"] label,
[data-testid="stTextInput"] label,
[data-testid="stSelectbox"] label,
[data-testid="stNumberInput"] label,
[data-testid="stSlider"] label,
[data-testid="stFileUploader"] label {{
    font-family: "IBM Plex Mono", monospace !important;
    font-size: 0.66rem !important;
    letter-spacing: 0.12em !important;
    text-transform: uppercase !important;
    color: var(--text-soft) !important;
    font-weight: 500 !important;
}}

[data-testid="stButton"] > button[kind="primary"],
[data-testid="stFormSubmitButton"] > button {{
    border: none !important;
    border-radius: 14px !important;
    padding: 0.7rem 1.12rem !important;
    font-family: "IBM Plex Mono", monospace !important;
    font-size: 0.74rem !important;
    letter-spacing: 0.14em !important;
    text-transform: uppercase !important;
    color: var(--badge-on) !important;
    background: linear-gradient(135deg, var(--accent), var(--accent-alt)) !important;
    box-shadow: 0 16px 34px rgba(10,132,255,0.22), inset 0 1px 0 rgba(255,255,255,0.18) !important;
    transition: transform 0.16s ease, box-shadow 0.16s ease !important;
}}

[data-testid="stButton"] > button[kind="primary"]:hover,
[data-testid="stFormSubmitButton"] > button:hover {{
    transform: translateY(-1px) !important;
    box-shadow: 0 20px 38px rgba(10,132,255,0.28) !important;
}}

[data-testid="stButton"] > button[kind="secondary"],
[data-testid="stButton"] > button:not([kind]) {{
    border-radius: 14px !important;
    border: 1px solid var(--line) !important;
    background: var(--panel-soft) !important;
    color: var(--text-muted) !important;
    font-family: "IBM Plex Mono", monospace !important;
    font-size: 0.73rem !important;
    letter-spacing: 0.08em !important;
}}

[data-testid="stButton"] > button[kind="secondary"]:hover,
[data-testid="stButton"] > button:not([kind]):hover {{
    border-color: var(--line-accent) !important;
    color: var(--accent-strong) !important;
}}

[data-testid="stButton"] > button:disabled {{
    opacity: 0.5 !important;
    cursor: not-allowed !important;
}}

[data-testid="stFileUploader"] {{
    border: 1px dashed var(--line-strong) !important;
    border-radius: 16px !important;
    background: var(--panel-muted) !important;
}}

[data-testid="stFileUploader"]:hover {{
    border-color: var(--line-accent) !important;
}}

h1, h2, h3 {{
    font-family: "Instrument Sans", sans-serif !important;
    color: var(--text) !important;
    letter-spacing: -0.03em !important;
}}

h1 {{ font-size: 2.28rem !important; font-weight: 700 !important; }}
h2 {{ font-size: 1.72rem !important; font-weight: 700 !important; }}
h3 {{ font-size: 1.26rem !important; font-weight: 600 !important; }}

p, li, [data-testid="stMarkdown"] {{
    color: var(--text-muted) !important;
    font-family: "Noto Sans SC", sans-serif !important;
    font-size: 0.95rem !important;
    line-height: 1.72 !important;
}}

[data-testid="stAlert"] {{
    border-radius: 16px !important;
    border: 1px solid var(--line) !important;
    background: var(--panel-bg) !important;
}}

hr {{
    border: none !important;
    border-top: 1px solid var(--line) !important;
    margin: 1.35rem 0 !important;
}}

[data-testid="stImage"] img {{
    border-radius: 18px !important;
    border: 1px solid var(--line) !important;
    box-shadow: var(--image-shadow) !important;
}}

.pb-candidate-head {{
    margin: 0.4rem 0 0.6rem;
    display: flex;
    flex-wrap: wrap;
    gap: 0.38rem;
}}

.pb-candidate-index,
.pb-candidate-chip {{
    display: inline-flex;
    align-items: center;
    border-radius: 999px;
    border: 1px solid var(--line);
    padding: 0.24rem 0.58rem;
    font-family: "IBM Plex Mono", monospace;
    font-size: 0.6rem;
    letter-spacing: 0.08em;
    text-transform: uppercase;
}}

.pb-candidate-index {{
    background: var(--accent-soft);
    color: var(--accent-strong);
}}

.pb-candidate-chip {{
    background: var(--pill-bg);
    color: var(--text-muted);
}}

.pb-results-head {{
    margin: 0.25rem 0 0.72rem;
    padding: 0.92rem 1rem;
    border-radius: 18px;
    border: 1px solid var(--line);
    background: var(--panel-bg);
    box-shadow: var(--shadow-md);
}}

.pb-results-head h2 {{
    margin: 0;
    font-size: 1.42rem !important;
}}

.pb-results-head p {{
    margin: 0.34rem 0 0;
    color: var(--text-muted) !important;
    font-family: "IBM Plex Mono", monospace !important;
    font-size: 0.78rem !important;
    letter-spacing: 0.06em !important;
}}

::-webkit-scrollbar {{
    width: 8px;
    background: transparent;
}}

::-webkit-scrollbar-thumb {{
    border-radius: 999px;
    background: rgba(120, 138, 168, 0.35);
}}

::-webkit-scrollbar-thumb:hover {{
    background: rgba(10,132,255,0.48);
}}

@media (max-width: 1120px) {{
    .block-container {{
        padding: 0 1rem 3.2rem !important;
    }}

    .pb-hero-grid {{
        grid-template-columns: 1fr;
    }}

    .pb-placeholder-grid {{
        grid-template-columns: 1fr;
    }}
}}

@media (max-width: 760px) {{
    .block-container {{
        padding: 0 0.68rem 2.6rem !important;
    }}

    .pb-topbar {{
        align-items: flex-start;
        flex-direction: column;
    }}

    .pb-topbar-meta {{
        justify-content: flex-start;
    }}

    .pb-hero-shell {{
        padding: 0.5rem;
        border-radius: 22px;
    }}

    .pb-hero-copy,
    .pb-hero-side {{
        padding: 1rem;
        border-radius: 18px;
    }}

    .pb-hero-copy h1 {{
        font-size: 1.95rem !important;
    }}

    .pb-workspace-grid {{
        grid-template-columns: 1fr;
    }}

    [data-testid="stTabs"] [role="tablist"] {{
        gap: 0.22rem !important;
        padding: 0.2rem;
    }}

    [data-testid="stTabs"] [role="tab"] {{
        letter-spacing: 0.08em !important;
        padding: 0.54rem 0.72rem !important;
        font-size: 0.66rem !important;
    }}
}}
</style>
"""


def main():
    # ── Provider 默认配置 ──────────────────────────────────────────────────────
    _provider_defaults = {
        "evolink": {
            "api_key_label": "Evolink API Key",
            "api_key_default": get_config_val("evolink", "api_key", "EVOLINK_API_KEY", ""),
            "model_name": "gemini-2.5-flash",
            "image_model_name": "nano-banana-2-lite",
        },
        "gemini": {
            "api_key_label": "Google API Key",
            "api_key_default": get_config_val("api_keys", "google_api_key", "GOOGLE_API_KEY", ""),
            "model_name": "gemini-2.5-flash-preview-05-20",
            "image_model_name": "gemini-2.0-flash-preview-image-generation",
        },
        "laozhang": {
            "api_key_label": "老张 API Key",
            "api_key_default": get_config_val("laozhang", "api_key", "LAOZHANG_API_KEY", ""),
            "model_name": "gemini-2.5-flash",
            "image_model_name": "gemini-3.1-flash-image-preview",
        },
        "getgoapi": {
            "api_key_label": "GetGoAPI Key",
            "api_key_default": get_config_val("getgoapi", "api_key", "GETGOAPI_API_KEY", ""),
            "model_name": "gemini-2.5-flash",
            "image_model_name": "gemini-2.5-flash-image",
        },
    }

    # 老张 API 图像模型选项
    _LAOZHANG_IMG_MODELS = [
        "gemini-3.1-flash-image-preview",
        "gemini-3-pro-image-preview",
        "gemini-2.5-flash-image",
    ]
    _LAOZHANG_IMG_LABELS = {
        "gemini-3.1-flash-image-preview": "Nano Banana2 · $0.045/张 · 1K/2K/4K（推荐）",
        "gemini-3-pro-image-preview":     "Nano Banana Pro · $0.05/张 · 1K/2K/4K",
        "gemini-2.5-flash-image":         "Nano Banana · $0.025/张 · 1K（固定）",
    }

    # GetGoAPI 图像模型选项
    _GETGOAPI_IMG_MODELS = [
        "gemini-2.5-flash-image",
        "gemini-3.1-flash-image-preview",
        "gemini-3-pro-image-preview",
    ]
    _GETGOAPI_IMG_LABELS = {
        "gemini-2.5-flash-image":         "Gemini 2.5 Flash Image · 1K/2K/4K（推荐）",
        "gemini-3.1-flash-image-preview": "Nano Banana2 · 1K",
        "gemini-3-pro-image-preview":     "Nano Banana Pro · 1K",
    }

    if "ui_theme_mode" not in st.session_state:
        st.session_state["ui_theme_mode"] = "glass_light"

    # 初始化 session state 默认值
    for _k, _v in [
        ("shared_provider", "evolink"),
        ("shared_api_key", _provider_defaults["evolink"]["api_key_default"]),
        ("shared_model_name", _provider_defaults["evolink"]["model_name"]),
        ("shared_image_model_name", _provider_defaults["evolink"]["image_model_name"]),
    ]:
        if _k not in st.session_state:
            st.session_state[_k] = _v

    # ── provider 切换检测：必须在 widget 实例化之前修改 session_state ──────
    _cur_prov = st.session_state.get("shared_provider", "evolink")
    if st.session_state.get("_prev_provider") != _cur_prov:
        _pd = _provider_defaults[_cur_prov]
        st.session_state["_prev_provider"] = _cur_prov
        st.session_state["shared_model_name"] = _pd["model_name"]
        st.session_state["shared_image_model_name"] = _pd["image_model_name"]
        # 仅在 api_key 为空时才重置，避免覆盖用户已填的 key
        if not st.session_state.get("shared_api_key"):
            st.session_state["shared_api_key"] = _pd["api_key_default"]

    def _compact_name(name, max_len=24):
        return name if len(name) <= max_len else f"{name[:max_len - 1]}…"

    theme_mode = st.session_state.get("ui_theme_mode", "glass_light")
    theme_label_map = {
        "glass_light": "白色玻璃",
        "obsidian_dark": "暗黑风格",
    }

    # ── 主应用 ──────────────────────────────────────────────────────────────
    st.markdown(build_app_css(theme_mode), unsafe_allow_html=True)

    user = st.query_params.get("user", "研究员")
    safe_user = clean_text(html.escape(str(user)))

    provider = st.session_state.get("shared_provider", "evolink")
    api_key = st.session_state.get("shared_api_key", "")
    model_name = st.session_state.get("shared_model_name", "")
    image_model_name = st.session_state.get("shared_image_model_name", "")

    provider_label = {
        "evolink": "Evolink",
        "gemini": "Gemini",
        "laozhang": "老张 API",
        "getgoapi": "GetGoAPI",
    }.get(provider, provider)
    safe_provider_label = clean_text(html.escape(provider_label))
    safe_model_name = clean_text(html.escape(_compact_name(model_name or "未设置", 30)))
    safe_image_model_name = clean_text(html.escape(_compact_name(image_model_name or "未设置", 30)))

    _results_snapshot = st.session_state.get("results", [])
    result_count = len(_results_snapshot) if isinstance(_results_snapshot, list) else 0
    raw_candidate_hint = st.session_state.get("tab1_num_candidates", 5)
    try:
        candidate_hint = int(raw_candidate_hint)
    except (TypeError, ValueError):
        candidate_hint = 5
    candidate_hint = max(1, min(20, candidate_hint))
    refine_state = "已生成" if "refined_image" in st.session_state else "未生成"
    api_snapshot = bool(api_key)
    api_state = "在线" if api_snapshot else "待连接"
    api_status = "已配置" if api_snapshot else "未配置"
    raw_last_run = st.session_state.get("timestamp", "尚未运行")
    safe_last_run = clean_text(html.escape(str(raw_last_run)))
    api_chip_class = "live" if api_snapshot else "pending"
    api_chip_text = "就绪" if api_snapshot else "待配置"

    top_left, top_right = st.columns([6.1, 1.9], gap="small")
    with top_left:
        st.markdown(
            f"""
            <div class="pb-topbar pb-reveal">
              <div class="pb-brand">
                <span class="pb-brand-mark">🍌</span>
                <div class="pb-brand-copy">
                  <span class="pb-brand-title">cheap-paper-banana</span>
                  <span class="pb-brand-subtitle">低消耗配图工作台</span>
                </div>
              </div>
              <div class="pb-topbar-meta">
                <span class="pb-meta-pill live"><i class="pb-meta-dot"></i><strong>{api_state}</strong></span>
                <span class="pb-meta-pill">用户 <strong>{safe_user}</strong></span>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with top_right:
        st.radio(
            "主题",
            ["glass_light", "obsidian_dark"],
            format_func=lambda x: theme_label_map.get(x, x),
            key="ui_theme_mode",
            horizontal=True,
            label_visibility="collapsed",
        )

    st.markdown(
        f"""
        <section class="pb-hero-shell pb-reveal pb-reveal-delay">
          <div class="pb-hero-grid">
            <div class="pb-hero-copy">
              <p class="pb-kicker">🍌 cheap-paper-banana</p>
              <h1>cheap-paper-banana</h1>
              <p class="pb-command-copy">更少无效消耗，更直接的论文配图工作流。</p>
              <div class="pb-hero-pills">
                <span class="pb-hero-pill">发表级图示</span>
                <span class="pb-hero-pill">多候选并行</span>
                <span class="pb-hero-pill">批量下载</span>
                <span class="pb-hero-pill">高分辨率精修</span>
              </div>
              <div class="pb-workspace-grid">
                <article class="pb-workspace-card">
                  <span class="pb-workspace-label">cheap-paper-banana</span>
                  <strong class="pb-workspace-title">cheap-paper-banana</strong>
                  <p class="pb-workspace-copy">从方法章节和图注生成投稿级候选图，支持多方案并行、演化回看、JSON 保存与批量导出。</p>
                  <div class="pb-workspace-meta">
                    <span class="pb-workspace-tag">Method → Figure</span>
                    <span class="pb-workspace-tag">{candidate_hint} 候选</span>
                    <span class="pb-workspace-tag">投稿级输出</span>
                  </div>
                </article>
                <article class="pb-workspace-card">
                  <span class="pb-workspace-label">Banana</span>
                  <strong class="pb-workspace-title">Banana</strong>
                  <p class="pb-workspace-copy">输入 prompt 直接生成科研插图、信息图与封面视觉，支持宽高比控制、分辨率选择与单张下载。</p>
                  <div class="pb-workspace-meta">
                    <span class="pb-workspace-tag">Prompt → Image</span>
                    <span class="pb-workspace-tag">1K / 2K / 4K</span>
                    <span class="pb-workspace-tag">单张下载</span>
                  </div>
                </article>
                <article class="pb-workspace-card">
                  <span class="pb-workspace-label">Image Polish</span>
                  <strong class="pb-workspace-title">图像精修</strong>
                  <p class="pb-workspace-copy">对已有图像进行高分辨率放大、细节修正与视觉润色，适合论文提交前的最后整理。</p>
                  <div class="pb-workspace-meta">
                    <span class="pb-workspace-tag">2K / 4K</span>
                    <span class="pb-workspace-tag">细节修正</span>
                    <span class="pb-workspace-tag">高分辨率输出</span>
                  </div>
                </article>
              </div>
            </div>
            <aside class="pb-hero-side">
              <span class="pb-side-kicker">平台状态</span>
              <h3 class="pb-side-title">当前环境与能力</h3>
              <div class="pb-status-list">
                <div class="pb-status-row">
                  <div><span>当前用户</span><strong>{safe_user}</strong></div>
                  <em class="pb-status-chip live">在线</em>
                </div>
                <div class="pb-status-row">
                  <div><span>API 状态</span><strong>{api_status}</strong></div>
                  <em class="pb-status-chip {api_chip_class}">{api_chip_text}</em>
                </div>
                <div class="pb-status-row">
                  <div><span>已生成候选</span><strong>{result_count} 组</strong></div>
                  <em class="pb-status-chip pending">{candidate_hint} 路并行</em>
                </div>
                <div class="pb-status-row">
                  <div><span>图像精修</span><strong>{refine_state}</strong></div>
                  <em class="pb-status-chip pending">2K / 4K</em>
                </div>
                <div class="pb-status-row">
                  <div><span>最近运行</span><strong>{safe_last_run}</strong></div>
                  <em class="pb-status-chip pending">{safe_provider_label}</em>
                </div>
              </div>
            </aside>
          </div>
        </section>
        """,
        unsafe_allow_html=True,
    )

    # ── API / 模型配置（折叠面板，共享给所有 Tab）────────────────────────────
    _api_ok = bool(st.session_state.get("shared_api_key", ""))
    _exp_label = "⚙️  API 与模型配置" + ("　✓ 已配置" if _api_ok else "　— 请先填写 API Key")
    with st.expander(_exp_label, expanded=not _api_ok):
        ac1, ac2, ac3, ac4 = st.columns([1.15, 2, 2, 2])
        with ac1:
            st.selectbox(
                "服务商",
                ["evolink", "gemini", "laozhang", "getgoapi"],
                format_func=lambda x: {
                    "evolink": "🇨🇳 Evolink（推荐）",
                    "gemini": "🌐 Gemini（需翻墙）",
                    "laozhang": "🇨🇳 老张 API",
                    "getgoapi": "🇨🇳 GetGoAPI",
                }[x],
                key="shared_provider",
                help="Evolink / 老张 / GetGoAPI 无需翻墙；Gemini 需科学上网",
            )
        with ac2:
            st.text_input(
                _provider_defaults[_cur_prov]["api_key_label"],
                type="password",
                key="shared_api_key",
                placeholder="输入 API Key…",
            )
        with ac3:
            st.text_input("文本模型", key="shared_model_name", help="规划 / 评审所用文本模型")
        with ac4:
            if _cur_prov == "laozhang":
                # 若当前值不在选项内（如刚从其他 provider 切换过来），回退到默认
                _cur_img = st.session_state.get("shared_image_model_name", "")
                if _cur_img not in _LAOZHANG_IMG_MODELS:
                    st.session_state["shared_image_model_name"] = _LAOZHANG_IMG_MODELS[0]
                st.selectbox(
                    "图像模型",
                    _LAOZHANG_IMG_MODELS,
                    format_func=lambda x: _LAOZHANG_IMG_LABELS.get(x, x),
                    key="shared_image_model_name",
                    help="Nano Banana Pro（最强）/ Nano Banana2（推荐）/ Nano Banana（经济）",
                )
            elif _cur_prov == "getgoapi":
                _cur_img = st.session_state.get("shared_image_model_name", "")
                if _cur_img not in _GETGOAPI_IMG_MODELS:
                    st.session_state["shared_image_model_name"] = _GETGOAPI_IMG_MODELS[0]
                st.selectbox(
                    "图像模型",
                    _GETGOAPI_IMG_MODELS,
                    format_func=lambda x: _GETGOAPI_IMG_LABELS.get(x, x),
                    key="shared_image_model_name",
                    help="Gemini 2.5 Flash Image（推荐）/ Nano Banana2 / Nano Banana Pro",
                )
            else:
                st.text_input("图像模型", key="shared_image_model_name", help="图像生成所用模型")

    # 读取共享配置（在 expander 外部始终可用）
    provider = st.session_state.get("shared_provider", "evolink")
    api_key = st.session_state.get("shared_api_key", "")
    model_name = st.session_state.get("shared_model_name", "")
    image_model_name = st.session_state.get("shared_image_model_name", "")
    candidate_hint = st.session_state.get("tab1_num_candidates", 5)
    provider_label = {
        "evolink": "Evolink",
        "gemini": "Gemini",
        "laozhang": "老张 API",
        "getgoapi": "GetGoAPI",
    }.get(provider, provider)
    safe_provider_label = clean_text(html.escape(provider_label))
    safe_model_name = clean_text(html.escape(_compact_name(model_name or "未设置", 30)))
    safe_image_model_name = clean_text(html.escape(_compact_name(image_model_name or "未设置", 30)))

    api_status = "已配置" if api_key else "未配置"
    run_readiness = "可立即生成" if api_key else "请先填写 Key"

    st.markdown(
        f"""
        <section class="pb-ops-ribbon pb-reveal">
          <div class="pb-ops-grid">
            <article class="pb-ops-card accent">
              <span>平台定位</span>
              <strong>发表级科研绘图</strong>
            </article>
            <article class="pb-ops-card">
              <span>Provider</span>
              <strong>{safe_provider_label}</strong>
            </article>
            <article class="pb-ops-card">
              <span>Text Model</span>
              <strong>{safe_model_name}</strong>
            </article>
            <article class="pb-ops-card">
              <span>Image Model</span>
              <strong>{safe_image_model_name}</strong>
            </article>
            <article class="pb-ops-card">
              <span>API 状态</span>
              <strong>{api_status}</strong>
            </article>
            <article class="pb-ops-card">
              <span>生成规模</span>
              <strong>{candidate_hint} 候选并行</strong>
            </article>
          </div>
        </section>
        """,
        unsafe_allow_html=True,
    )

    # 创建选项卡
    tab1, tab2, tab3 = st.tabs(["🧠  cheap-paper-banana", "🍌  Banana", "✨  图像精修"])

    # ==================== Tab 1：生成配图 ====================
    with tab1:
        st.caption("cheap-paper-banana 工作区：输入论文方法章节和图注，生成多组候选学术图，并支持查看各阶段演化与批量导出。")

        # 输入内容区
        st.markdown('<p class="pb-section-label">内容输入</p>', unsafe_allow_html=True)

        # 示例内容
        example_method = r"""## Methodology: The cheap-paper-banana Pipeline

        In this section, we present the architecture of cheap-paper-banana, a reference-driven agentic framework for automated academic illustration. As illustrated in Figure \ref{fig:methodology_diagram}, cheap-paper-banana orchestrates a collaborative team of five specialized agents—Retriever, Planner, Stylist, Visualizer, and Critic—to transform raw scientific content into publication-quality diagrams and plots. (See Appendix \ref{app_sec:agent_prompts} for prompts)

### Retriever Agent

Given the source context $S$ and the communicative intent $C$, the Retriever Agent identifies $N$ most relevant examples $\mathcal{E} = \{E_n\}_{n=1}^{N} \subset \mathcal{R}$ from the fixed reference set $\mathcal{R}$ to guide the downstream agents. As defined in Section \ref{sec:task_formulation}, each example $E_i \in \mathcal{R}$ is a triplet $(S_i, C_i, I_i)$.
To leverage the reasoning capabilities of VLMs, we adopt a generative retrieval approach where the VLM performs selection over candidate metadata:
$$
\mathcal{E} = \text{VLM}_{\text{Ret}} \left( S, C, \{ (S_i, C_i) \}_{E_i \in \mathcal{R}} \right)
$$
Specifically, the VLM is instructed to rank candidates by matching both research domain (e.g., Agent & Reasoning) and diagram type (e.g., pipeline, architecture), with visual structure being prioritized over topic similarity. By explicitly reasoned selection of reference illustrations $I_i$ whose corresponding contexts $(S_i, C_i)$ best match the current requirements, the Retriever provides a concrete foundation for both structural logic and visual style.

### Planner Agent

The Planner Agent serves as the cognitive core of the system. It takes the source context $S$, communicative intent $C$, and retrieved examples $\mathcal{E}$ as inputs. By performing in-context learning from the demonstrations in $\mathcal{E}$, the Planner translates the unstructured or structured data in $S$ into a comprehensive and detailed textual description $P$ of the target illustration:
$$
P = \text{VLM}_{\text{plan}}(S, C, \{ (S_i, C_i, I_i) \}_{E_i \in \mathcal{E}})
$$

### Stylist Agent

To ensure the output adheres to the aesthetic standards of modern academic manuscripts, the Stylist Agent acts as a design consultant.
A primary challenge lies in defining a comprehensive "academic style," as manual definitions are often incomplete.
To address this, the Stylist traverses the entire reference collection $\mathcal{R}$ to automatically synthesize an *Aesthetic Guideline* $\mathcal{G}$ covering key dimensions such as color palette, shapes and containers, lines and arrows, layout and composition, and typography and icons (see Appendix \ref{app_sec:auto_summarized_style_guide} for the summarized guideline and implementation details). Armed with this guideline, the Stylist refines each initial description $P$ into a stylistically optimized version $P^*$:
$$
P^* = \text{VLM}_{\text{style}}(P, \mathcal{G})
$$
This ensures that the final illustration is not only accurate but also visually professional.

### Visualizer Agent

After receiving the stylistically optimized description $P^*$, the Visualizer Agent collaborates with the Critic Agent to render academic illustrations and iteratively refine their quality. The Visualizer Agent leverages an image generation model to transform textual descriptions into visual output. In each iteration $t$, given a description $P_t$, the Visualizer generates:
$$
I_t = \text{Image-Gen}(P_t)
$$
where the initial description $P_0$ is set to $P^*$.

### Critic Agent

The Critic Agent forms a closed-loop refinement mechanism with the Visualizer by closely examining the generated image $I_t$ and providing refined description $P_{t+1}$ to the Visualizer. Upon receiving the generated image $I_t$ at iteration $t$, the Critic inspects it against the original source context $(S, C)$ to identify factual misalignments, visual glitches, or areas for improvement. It then provides targeted feedback and produces a refined description $P_{t+1}$ that addresses the identified issues:
$$
P_{t+1} = \text{VLM}_{\text{critic}}(I_t, S, C, P_t)
$$
This revised description is then fed back to the Visualizer for regeneration. The Visualizer-Critic loop iterates for $T=3$ rounds, with the final output being $I = I_T$. This iterative refinement process ensures that the final illustration meets the high standards required for academic dissemination.

### Extension to Statistical Plots

The framework extends to statistical plots by adjusting the Visualizer and Critic agents. For numerical precision, the Visualizer converts the description $P_t$ into executable Python Matplotlib code: $I_t = \text{VLM}_{\text{code}}(P_t)$. The Critic evaluates the rendered plot and generates a refined description $P_{t+1}$ addressing inaccuracies or imperfections: $P_{t+1} = \text{VLM}_{\text{critic}}(I_t, S, C, P_t)$. The same $T=3$ round iterative refinement process applies. While we prioritize this code-based approach for accuracy, we also explore direct image generation in Section \ref{sec:discussion}. See Appendix \ref{app_sec:plot_agent_prompt} for adjusted prompts."""

        example_caption = "Figure 1: Overview of our cheap-paper-banana pipeline. Given the source context and communicative intent, we first apply a Linear Planning Phase to retrieve relevant reference examples and synthesize a stylistically optimized description. We then use an Iterative Refinement Loop (consisting of Visualizer and Critic agents) to transform the description into visual output and conduct multi-round refinements to produce the final academic illustration."

        # 示例加载器（两列）
        ex_c1, ex_c2 = st.columns(2)
        with ex_c1:
            method_example = st.selectbox(
                "加载示例 · 方法章节",
                ["无", "cheap-paper-banana 流水线"],
                key="method_example_selector"
            )
        with ex_c2:
            caption_example = st.selectbox(
                "加载示例 · 图注",
                ["无", "cheap-paper-banana 流水线"],
                key="caption_example_selector"
            )

        method_value = example_method if method_example == "cheap-paper-banana 流水线" else st.session_state.get("method_content", "")
        caption_value = example_caption if caption_example == "cheap-paper-banana 流水线" else st.session_state.get("caption", "")

        method_content = st.text_area(
            "方法章节内容（支持 Markdown）",
            value=method_value,
            height=300,
            placeholder="粘贴论文方法章节内容，支持 Markdown 格式…",
            help="论文中描述方法的章节内容。"
        )

        caption = st.text_area(
            "图注",
            value=caption_value,
            height=110,
            placeholder="输入目标图表的图注描述…",
            help="要生成的图表的标题或描述。"
        )

        # ── 生成参数（水平参数行）────────────────────────────────────────────
        st.markdown('<p class="pb-section-label">生成参数</p>', unsafe_allow_html=True)

        sc1, sc2, sc3, sc4, sc5, sc6 = st.columns(6)
        with sc1:
            exp_mode = st.selectbox(
                "流水线模式",
                ["demo_planner_critic", "demo_full"],
                format_func=lambda x: {"demo_planner_critic": "标准模式", "demo_full": "完整模式"}[x],
                key="tab1_exp_mode",
                help="标准：规划→可视化→评审 | 完整：+检索+风格化"
            )
        with sc2:
            retrieval_setting = st.selectbox(
                "参考检索",
                ["auto", "random", "none", "auto-full"],
                format_func=lambda x: {
                    "auto": "智能提取（~3-4万t）",
                    "random": "随机（免费）",
                    "none": "跳过（免费）",
                    "auto-full": "全文 ⚠️",
                }[x],
                key="tab1_retrieval_setting",
                help="auto：图注 + methodology 提取摘要 | auto-full：发送全文（费用很高）"
            )
        with sc3:
            num_candidates = st.number_input(
                "候选数量", min_value=1, max_value=20, value=5,
                key="tab1_num_candidates", help="并行生成的候选方案数"
            )
        with sc4:
            aspect_ratio = st.selectbox(
                "宽高比", ["16:9", "21:9", "3:2"],
                key="tab1_aspect_ratio"
            )
        with sc5:
            image_size = st.selectbox(
                "分辨率", ["1K", "2K", "4K"],
                key="tab1_image_size",
                help="1K：Nano Banana 标准 | 2K/4K：Pro/Banana2/Evolink 支持"
            )
        with sc6:
            max_critic_rounds = st.number_input(
                "评审轮次", min_value=1, max_value=5, value=3,
                key="tab1_max_critic_rounds", help="评审-优化的最大迭代次数"
            )

        mode_info = {
            "demo_planner_critic": "规划器 → 可视化器 → 评审器 → 可视化器",
            "demo_full": "检索器 → 规划器 → 风格化器 → 可视化器 → 评审器 → 可视化器",
        }
        _retrieval_hint = {
            "auto":      "💡 发送图注 + methodology 提取的关键词 / 结构 / 关键句，约 **3-4 万** tokens / 候选，性价比最高",
            "auto-full": "⚠️ 发送完整论文全文，约 **80 万** tokens / 候选",
            "random":    "✅ 随机选 10 个参考，不消耗检索 tokens",
            "none":      "✅ 跳过检索，不消耗检索 tokens",
        }
        st.caption(_retrieval_hint.get(retrieval_setting, ""))
        st.markdown("<br>", unsafe_allow_html=True)

        # ── 生成按钮 ─────────────────────────────────────────────────────────
        if st.button("🚀  开始生成配图", type="primary", use_container_width=True):
            if not method_content or not caption:
                st.error("请同时提供方法内容和图注！")
            else:
                # 保存到会话状态
                st.session_state["method_content"] = method_content
                st.session_state["caption"] = caption

                with st.spinner(f"正在并行生成 {num_candidates} 个候选方案... 这可能需要几分钟。"):
                    # 创建输入数据列表
                    input_data_list = create_sample_inputs(
                        method_content=method_content,
                        caption=caption,
                        aspect_ratio=aspect_ratio,
                        image_size=image_size,
                        num_copies=num_candidates,
                        max_critic_rounds=max_critic_rounds
                    )

                    # 并行处理
                    try:
                        results = asyncio.run(process_parallel_candidates(
                            input_data_list,
                            exp_mode=exp_mode,
                            retrieval_setting=retrieval_setting,
                            model_name=model_name,
                            image_model_name=image_model_name,
                            provider=provider,
                            api_key=api_key
                        ))
                        st.session_state["results"] = results
                        st.session_state["exp_mode"] = exp_mode
                        timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        st.session_state["timestamp"] = timestamp_str

                        # 将结果保存为 JSON 文件
                        try:
                            # 如果结果目录不存在则创建
                            results_dir = Path(__file__).parent / "results" / "demo"
                            results_dir.mkdir(parents=True, exist_ok=True)

                            # 生成带时间戳的文件名
                            json_filename = results_dir / f"demo_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"

                            # 保存为 JSON 并正确处理编码（与 main.py 一致）
                            with open(json_filename, "w", encoding="utf-8", errors="surrogateescape") as f:
                                json_string = json.dumps(results, ensure_ascii=False, indent=4)
                                # 清理无效的 UTF-8 字符
                                json_string = json_string.encode("utf-8", "ignore").decode("utf-8")
                                f.write(json_string)

                            st.session_state["json_file"] = str(json_filename)
                            st.success(f"✅ 成功生成 {len(results)} 个候选方案！")
                            st.info(f"💾 结果已保存至：`{json_filename.name}`")
                        except Exception as e:
                            st.warning(f"⚠️ 已生成 {len(results)} 个候选方案，但 JSON 保存失败：{e}")
                    except Exception as e:
                        st.error(f"处理过程中出错：{e}")
                        import traceback
                        st.code(traceback.format_exc())

        # 展示结果
        if "results" in st.session_state and st.session_state["results"]:
            results = st.session_state["results"]
            current_mode = st.session_state.get("exp_mode", exp_mode)
            timestamp = st.session_state.get("timestamp", "N/A")

            st.divider()
            st.markdown(
                f"""
                <div class="pb-results-head pb-reveal">
                  <h2>🎨 已生成 {len(results)} 个候选方案</h2>
                  <p>生成时间：{timestamp} ｜ 流水线：{mode_info.get(current_mode, current_mode)}</p>
                </div>
                """,
                unsafe_allow_html=True,
            )

            # 如果有 JSON 文件则显示下载按钮
            if "json_file" in st.session_state:
                json_file_path = Path(st.session_state["json_file"])
                if json_file_path.exists():
                    col1, col2 = st.columns([3, 1])
                    with col1:
                        st.info(f"📄 结果已保存至：`{json_file_path.relative_to(Path.cwd())}`")
                    with col2:
                        with open(json_file_path, "r", encoding="utf-8") as f:
                            json_data = f.read()
                        st.download_button(
                            label="⬇️ 下载 JSON",
                            data=json_data,
                            file_name=json_file_path.name,
                            mime="application/json",
                            use_container_width=True
                        )

            # 以网格形式展示结果（3 列）
            num_cols = 3
            num_results = len(results)

            for row_start in range(0, num_results, num_cols):
                cols = st.columns(num_cols)
                for col_idx in range(num_cols):
                    result_idx = row_start + col_idx
                    if result_idx < num_results:
                        with cols[col_idx]:
                            display_candidate_result(results[result_idx], result_idx, current_mode)

            # 添加 ZIP 下载按钮
            st.divider()
            st.markdown("### 💾 批量下载")

            try:
                import zipfile

                zip_buffer = BytesIO()
                exported_image_count = 0
                with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
                    for candidate_id, result in enumerate(results):
                        stages = get_evolution_stages(result, current_mode)
                        for stage_idx, stage in enumerate(stages):
                            img = base64_to_image(result.get(stage["image_key"]))
                            if img:
                                img_buffer = BytesIO()
                                img.save(img_buffer, format="PNG")
                                zip_file.writestr(
                                    f"candidate_{candidate_id + 1:02d}/{stage_idx:02d}_{stage['slug']}.png",
                                    img_buffer.getvalue()
                                )
                                exported_image_count += 1

                zip_buffer.seek(0)
                st.download_button(
                    label="⬇️ 下载 ZIP 压缩包",
                    data=zip_buffer.getvalue(),
                    file_name=f"cheap-paper-banana_candidates_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip",
                    mime="application/zip",
                    use_container_width=True
                )
                if exported_image_count:
                    st.success(f"ZIP 压缩包已准备好，可以下载！共打包 {exported_image_count} 张图片。")
                else:
                    st.warning("ZIP 压缩包已生成，但没有可导出的图片。")
            except Exception as e:
                st.error(f"创建 ZIP 压缩包失败：{e}")

    # ==================== Tab 2：Banana ====================
    with tab2:
        st.caption("Banana 工作区：输入 prompt 直接生成单张科研图像，支持宽高比、分辨率和 4K 输出。")

        st.markdown('<p class="pb-section-label">Prompt</p>', unsafe_allow_html=True)
        banana_prompt = st.text_area(
            "图像描述",
            key="banana_prompt",
            height=220,
            placeholder="例如：一张面向顶会论文的科研信息图，白色玻璃质感卡片，结构清晰，留白克制，苹果式陈列风格，细腻高光，适合论文首页或方法概览。",
            help="直接输入想要生成的画面描述。"
        )

        st.markdown('<p class="pb-section-label">生成参数</p>', unsafe_allow_html=True)
        bc1, bc2 = st.columns(2)
        with bc1:
            banana_aspect_ratio = st.selectbox(
                "宽高比",
                ["16:9", "21:9", "3:2", "4:3", "1:1", "9:16", "4:5"],
                key="banana_aspect_ratio"
            )
        with bc2:
            banana_image_size = st.selectbox(
                "分辨率",
                ["1K", "2K", "4K"],
                index=1,
                key="banana_image_size",
                help="Banana2 / Pro 支持 2K / 4K；标准 Banana 按 1K 使用。"
            )

        st.caption(f"当前共享图像模型：{image_model_name or '未设置'}")

        if st.button("🍌 生成图片", type="primary", use_container_width=True, key="banana_generate_button"):
            if not banana_prompt.strip():
                st.error("请输入 prompt。")
            else:
                with st.spinner(f"正在生成 {banana_image_size} · {banana_aspect_ratio} 图像..."):
                    image_bytes, message = asyncio.run(
                        generate_banana_image_from_prompt(
                            prompt=banana_prompt.strip(),
                            aspect_ratio=banana_aspect_ratio,
                            image_size=banana_image_size,
                            api_key=api_key,
                            provider=provider,
                            image_model_name=image_model_name,
                        )
                    )
                    if image_bytes:
                        timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        st.session_state["banana_image"] = image_bytes
                        st.session_state["banana_timestamp"] = timestamp_str
                        st.session_state["banana_result_aspect_ratio"] = banana_aspect_ratio
                        st.session_state["banana_result_image_size"] = banana_image_size
                        st.session_state["banana_result_prompt"] = banana_prompt.strip()
                        st.success(message)
                    else:
                        st.error(message)

        if "banana_image" in st.session_state:
            banana_result_size = st.session_state.get("banana_result_image_size", banana_image_size)
            banana_result_ratio = st.session_state.get("banana_result_aspect_ratio", banana_aspect_ratio)
            banana_result_time = st.session_state.get("banana_timestamp", "N/A")
            st.divider()
            st.markdown("## 🍌 Banana 结果")
            st.caption(f"生成时间：{banana_result_time} | 分辨率：{banana_result_size} | 比例：{banana_result_ratio}")

            st.image(
                Image.open(BytesIO(st.session_state["banana_image"])),
                use_container_width=True,
            )
            st.download_button(
                label=f"⬇️ 下载 {banana_result_size} 图像",
                data=st.session_state["banana_image"],
                file_name=f"banana_{banana_result_size}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png",
                mime="image/png",
                use_container_width=True,
                key="banana_download_button",
            )

    # ==================== Tab 3：精修图像 ====================
    with tab3:

        # 精修参数（内联）
        st.markdown('<p class="pb-section-label">精修参数</p>', unsafe_allow_html=True)
        rc1, rc2 = st.columns(2)
        with rc1:
            refine_resolution = st.selectbox(
                "目标分辨率", ["2K", "4K"],
                key="refine_resolution",
                help="更高分辨率需要更长时间"
            )
        with rc2:
            refine_aspect_ratio = st.selectbox(
                "宽高比", ["21:9", "16:9", "3:2"],
                key="refine_aspect_ratio"
            )

        st.markdown('<p class="pb-section-label">上传图像</p>', unsafe_allow_html=True)
        uploaded_file = st.file_uploader(
            "将图像拖拽到此处，或点击选择文件（PNG / JPG）",
            type=["png", "jpg", "jpeg"],
        )

        if uploaded_file is not None:
            # 展示上传的图像
            uploaded_image = Image.open(uploaded_file)
            col1, col2 = st.columns(2)

            with col1:
                st.markdown("### 原始图像")
                st.image(uploaded_image, use_container_width=True)

            with col2:
                st.markdown("### 编辑指令")
                edit_prompt = st.text_area(
                    "描述您想要的修改",
                    height=200,
                    placeholder="例如：'将配色方案改为学术论文风格' 或 '将文字放大加粗' 或 '保持内容不变但输出更高分辨率'",
                    help="描述您想要的修改，或使用'保持内容不变'仅进行放大",
                    key="edit_prompt"
                )

                if st.button("✨ 精修图像", type="primary", use_container_width=True):
                    if not edit_prompt:
                        st.error("请提供编辑指令！")
                    else:
                        with st.spinner(f"正在将图像精修至 {refine_resolution} 分辨率... 这可能需要一分钟。"):
                            try:
                                # 将 PIL 图像转换为字节
                                img_byte_arr = BytesIO()
                                uploaded_image.save(img_byte_arr, format='JPEG')
                                image_bytes = img_byte_arr.getvalue()

                                # 调用精修 API
                                refined_bytes, message = asyncio.run(
                                    refine_image_with_nanoviz(
                                        image_bytes=image_bytes,
                                        edit_prompt=edit_prompt,
                                        aspect_ratio=refine_aspect_ratio,
                                        image_size=refine_resolution,
                                        api_key=api_key,
                                        provider=provider,
                                    )
                                )

                                if refined_bytes:
                                    st.session_state["refined_image"] = refined_bytes
                                    st.session_state["refine_timestamp"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                                    st.success(message)
                                    st.rerun()
                                else:
                                    st.error(message)
                            except Exception as e:
                                st.error(f"精修过程中出错：{e}")
                                import traceback
                                st.code(traceback.format_exc())

            # 展示精修结果（如有）
            if "refined_image" in st.session_state:
                st.divider()
                st.markdown("## 🎨 精修结果")
                st.caption(f"生成时间：{st.session_state.get('refine_timestamp', 'N/A')} | 分辨率：{refine_resolution}")

                col1, col2 = st.columns(2)

                with col1:
                    st.markdown("### 精修前")
                    st.image(uploaded_image, use_container_width=True)

                with col2:
                    st.markdown(f"### 精修后（{refine_resolution}）")
                    refined_image = Image.open(BytesIO(st.session_state["refined_image"]))
                    st.image(refined_image, use_container_width=True)

                    # 下载按钮
                    st.download_button(
                        label=f"⬇️ 下载 {refine_resolution} 图像",
                        data=st.session_state["refined_image"],
                        file_name=f"refined_{refine_resolution}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png",
                        mime="image/png",
                        use_container_width=True
                    )

if __name__ == "__main__":
    main()
