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
Retriever Agent - 检索相关参考示例。
"""

import json
import random
import re
from collections import Counter
from typing import Dict, Any

from utils import generation_utils
from .base_agent import BaseAgent


class RetrieverAgent(BaseAgent):
    """Retriever Agent to retrieve relevant reference examples"""

    _GENERIC_STOPWORDS = {
        "a", "an", "and", "are", "as", "at", "be", "been", "being", "by", "for",
        "from", "in", "into", "is", "it", "its", "of", "on", "or", "our", "that",
        "the", "their", "this", "those", "to", "via", "we", "with", "which",
        "while", "using", "used", "use", "can", "may", "also", "than", "then",
        "such", "these", "there", "over", "under", "between", "within", "each",
        "both", "all", "more", "most", "other", "into", "during", "after", "before",
        "paper", "method", "methods", "methodology", "section", "sections",
        "figure", "figures", "table", "tables", "appendix", "result", "results",
        "experiment", "experiments", "task", "tasks", "approach", "system", "model",
        "math", "equation", "equations", "description", "descriptions", "image", "images",
    }
    _STRUCTURE_TERMS = {
        "agent", "agents", "framework", "pipeline", "architecture", "module", "modules",
        "encoder", "decoder", "backbone", "head", "heads", "branch", "branches",
        "block", "blocks", "layer", "layers", "stage", "stages", "retrieval",
        "retriever", "planner", "stylist", "visualizer", "critic", "fusion",
        "alignment", "attention", "cross-attention", "self-attention", "router",
        "adapter", "memory", "loss", "objective", "prompt", "token", "refinement",
        "inference", "training", "generator", "predictor", "classifier",
    }
    _STRUCTURE_PATTERNS = [
        re.compile(
            r"\b[A-Z][A-Za-z0-9\-]*(?:\s+[A-Z][A-Za-z0-9\-]*){0,3}\s+"
            r"(?:Agent|Module|Encoder|Decoder|Backbone|Head|Block|Layer|Framework|Pipeline|Loop|Branch|Stage|Router)\b"
        ),
        re.compile(
            r"\b(?:cross-attention|self-attention|encoder-decoder|feature fusion|iterative refinement|"
            r"generative retrieval|reference-driven|multi-stage|two-stage|three-stage|coarse-to-fine|"
            r"mixture of experts|retrieval-augmented generation|visualizer-critic loop|prompt tuning)\b",
            re.IGNORECASE,
        ),
    ]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.model_name = self.exp_config.model_name

        if self.exp_config.task_name == "plot":
            self.system_prompt = PLOT_RETRIEVER_AGENT_SYSTEM_PROMPT
            self.task_config = {
                "task_name": "plot",
                "ref_limit": None,
                "target_labels": ["Visual Intent", "Raw Data"],
                "candidate_labels": ["Plot ID", "Visual Intent", "Raw Data"],
                "candidate_type": "Plot",
                "output_key": "top10_references",
                "instruction_suffix": "select the Top 10 most relevant plots according to the instructions provided. Your output should be a strictly valid JSON object containing a single list of the exact ids of the top 10 selected plots.",
            }
        else:
            self.system_prompt = DIAGRAM_RETRIEVER_AGENT_SYSTEM_PROMPT
            self.task_config = {
                "task_name": "diagram",
                "ref_limit": 200,
                "target_labels": ["Caption", "Methodology section"],
                "candidate_labels": ["Diagram ID", "Caption", "Methodology section"],
                "candidate_type": "Diagram",
                "output_key": "top10_references",
                "instruction_suffix": "select the Top 10 most relevant diagrams according to the instructions provided. Your output should be a strictly valid JSON object containing a single list of the exact ids of the top 10 selected diagrams.",
            }

    async def process(self, data: Dict[str, Any], retrieval_setting: str = "auto") -> Dict[str, Any]:
        cfg = self.task_config
        print(f"[DEBUG] [RetrieverAgent] 开始处理, setting={retrieval_setting}, task={cfg['task_name']}, provider={self.exp_config.provider}")

        import os
        ref_file = self.exp_config.work_dir / f"data/PaperBananaBench/{cfg['task_name']}/ref.json"

        if retrieval_setting in ["auto", "auto-full", "random"] and not ref_file.exists():
            print(f"Warning: Reference file not found at {ref_file}. Falling back to retrieval_setting='none'.")
            retrieval_setting = "none"

        if retrieval_setting == "manual":
            manual_file = self.exp_config.work_dir / f"data/PaperBananaBench/{cfg['task_name']}/agent_selected_12.json"
            if not manual_file.exists():
                print(f"Warning: Manual reference file not found at {manual_file}. Falling back to retrieval_setting='none'.")
                retrieval_setting = "none"

        if retrieval_setting == "none":
            data["top10_references"] = []
            data["retrieved_examples"] = []
            print(f"[DEBUG] [RetrieverAgent] 跳过检索 (setting=none)")

        elif retrieval_setting == "manual":
            ids, examples = self._load_manual_references(cfg)
            data["top10_references"] = ids
            data["retrieved_examples"] = examples
            print(f"[DEBUG] [RetrieverAgent] 手动检索完成, {len(ids)} 个参考")

        elif retrieval_setting == "random":
            data["top10_references"] = self._load_random_references(cfg)
            data["retrieved_examples"] = []
            print(f"[DEBUG] [RetrieverAgent] 随机检索完成, {len(data['top10_references'])} 个参考")

        elif retrieval_setting == "auto":
            data["top10_references"] = await self._retrieve_and_parse(data, cfg, lite=True)
            data["retrieved_examples"] = []
            print(f"[DEBUG] [RetrieverAgent] 自动检索完成 (lite), {len(data['top10_references'])} 个参考: {data['top10_references']}")

        elif retrieval_setting == "auto-full":
            data["top10_references"] = await self._retrieve_and_parse(data, cfg, lite=False)
            data["retrieved_examples"] = []
            print(f"[DEBUG] [RetrieverAgent] 自动检索完成 (full), {len(data['top10_references'])} 个参考: {data['top10_references']}")
        else:
            raise ValueError(f"Unknown retrieval_setting: {retrieval_setting}")

        return data

    def _load_manual_references(self, cfg: dict) -> tuple:
        if cfg["task_name"] == "diagram":
            few_shot_file = self.exp_config.work_dir / "data/PaperBananaBench/diagram/agent_selected_12.json"
            with open(few_shot_file, "r", encoding="utf-8") as f:
                examples = json.load(f)[:10]
            ids = [item["id"] for item in examples]
            return ids, examples
        elif cfg["task_name"] == "plot":
            return [], []
        else:
            raise ValueError(f"Unknown task_name: {cfg['task_name']}")

    def _load_random_references(self, cfg: dict) -> list:
        with open(self.exp_config.work_dir / f"data/PaperBananaBench/{cfg['task_name']}/ref.json", "r", encoding="utf-8") as f:
            candidate_pool = json.load(f)

        id_list = [item["id"] for item in candidate_pool]
        sample_size = min(10, len(id_list))
        return random.sample(id_list, sample_size) if sample_size > 0 else []

    def _clean_methodology_text(self, text: str, keep_newlines: bool = False) -> str:
        text = text.replace("\r", "\n")
        text = re.sub(r"```.*?```", " ", text, flags=re.S)
        text = re.sub(r"\$\$.*?\$\$", " [equation] ", text, flags=re.S)
        text = re.sub(r"\$[^$\n]+\$", " [math] ", text)
        text = re.sub(r"\\ref\{[^}]+\}", " ", text)
        text = re.sub(r"\\[A-Za-z]+(?:\[[^\]]*\])?(?:\{[^{}]*\})?", " ", text)
        text = re.sub(r"`([^`]+)`", r"\1", text)
        text = re.sub(r"!\[[^\]]*\]\([^)]+\)", " ", text)
        text = re.sub(r"\[[^\]]+\]\([^)]+\)", " ", text)
        if keep_newlines:
            text = re.sub(r"[ \t]+", " ", text)
            text = re.sub(r"\n{2,}", "\n", text)
        else:
            text = re.sub(r"\s+", " ", text)
        return text.strip()

    def _clean_line(self, line: str) -> str:
        line = re.sub(r"^#{1,6}\s*", "", line.strip())
        line = re.sub(r"^[\-\*\d\.\)\(]+\s*", "", line)
        line = re.sub(r"`([^`]+)`", r"\1", line)
        line = re.sub(r"\\ref\{[^}]+\}", "", line)
        line = re.sub(r"\s+", " ", line)
        return line.strip(" -:;,.")

    def _extract_heading_lines(self, text: str, limit: int = 5) -> list[str]:
        headings: list[str] = []
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line.startswith("#"):
                continue
            cleaned = self._clean_line(line)
            if cleaned and cleaned not in headings:
                headings.append(cleaned)
            if len(headings) >= limit:
                break
        return headings

    def _extract_structure_phrases(self, text: str, limit: int = 8) -> list[str]:
        phrases: list[str] = []
        seen = set()
        for chunk in re.split(r"(?<=[.!?;])\s+|\n+", text):
            chunk = chunk.strip()
            if not chunk:
                continue
            for pattern in self._STRUCTURE_PATTERNS:
                for match in pattern.finditer(chunk):
                    phrase = re.sub(r"\s+", " ", match.group(0)).strip(" -:;,.")
                    lowered = phrase.lower()
                    if len(phrase) < 4 or lowered in seen:
                        continue
                    seen.add(lowered)
                    phrases.append(phrase)
                    if len(phrases) >= limit:
                        return phrases
        return phrases

    def _extract_keywords(self, text: str, limit: int = 12) -> list[str]:
        display_map: dict[str, str] = {}
        scores: Counter[str] = Counter()
        for token in re.findall(r"\b[A-Za-z][A-Za-z0-9\-\+/]{2,}\b", text):
            lower = token.lower()
            if lower in self._GENERIC_STOPWORDS:
                continue
            if lower.startswith(("fig", "sec", "app")):
                continue

            bonus = 1
            if any(ch.isupper() for ch in token[1:]):
                bonus += 2
            if "-" in token or "/" in token or "+" in token:
                bonus += 2
            if lower in self._STRUCTURE_TERMS:
                bonus += 2
            if token.isupper():
                bonus += 1

            display_map.setdefault(lower, token)
            scores[lower] += bonus

        ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        keywords: list[str] = []
        for lower, _ in ranked:
            token = display_map[lower]
            if token.lower() not in {k.lower() for k in keywords}:
                keywords.append(token)
            if len(keywords) >= limit:
                break
        return keywords

    def _extract_key_sentences(self, text: str, limit: int = 5) -> list[str]:
        sentences: list[tuple[int, str]] = []
        seen = set()
        for idx, raw in enumerate(re.split(r"(?<=[.!?;])\s+|\n+", text)):
            sentence = self._clean_line(raw)
            if not sentence or sentence.lower() in seen:
                continue
            seen.add(sentence.lower())
            sentences.append((idx, sentence))

        scored: list[tuple[int, int, str]] = []
        for idx, sentence in sentences:
            word_count = len(sentence.split())
            if word_count < 7:
                continue

            lower = sentence.lower()
            score = 0
            score += sum(2 for term in self._STRUCTURE_TERMS if term in lower)
            score += min(len(re.findall(r"\b[A-Z]{2,}(?:-[A-Z0-9]+)*\b", sentence)), 3) * 2
            score += min(len(re.findall(r"\b\d+(?:\.\d+)?\b", sentence)), 2)
            score += sum(
                2 for cue in [
                    "consists of", "comprised of", "we first", "then", "finally",
                    "iterative", "retriev", "generate", "refine", "align", "fuse",
                    "optimiz", "predict", "stage", "pipeline", "framework",
                ]
                if cue in lower
            )
            if 12 <= word_count <= 40:
                score += 2
            if "appendix" in lower or "see " in lower and "section" in lower:
                score -= 2
            if "[equation]" in lower or "[math]" in lower:
                score += 1

            scored.append((score, -idx, sentence))

        scored.sort(reverse=True)
        selected: list[str] = []
        selected_tokens: list[set[str]] = []
        for score, _, sentence in scored:
            if score <= 0:
                continue
            token_set = {
                token.lower() for token in re.findall(r"\b[A-Za-z][A-Za-z0-9\-\+/]{2,}\b", sentence)
                if token.lower() not in self._GENERIC_STOPWORDS
            }
            if token_set and any(
                len(token_set & existing) / max(len(token_set), 1) > 0.6
                for existing in selected_tokens
            ):
                continue
            selected.append(sentence)
            selected_tokens.append(token_set)
            if len(selected) >= limit:
                break
        return selected

    def _build_methodology_retrieval_brief(self, content: str) -> str:
        cleaned = self._clean_methodology_text(content)
        sentence_source = self._clean_methodology_text(content, keep_newlines=True)
        headings = self._extract_heading_lines(content)
        phrases = self._extract_structure_phrases(sentence_source)
        keywords = self._extract_keywords(cleaned)
        key_sentences = self._extract_key_sentences(sentence_source)

        sections: list[str] = []
        if headings:
            sections.append("Method Sections: " + " | ".join(headings[:5]))
        if phrases:
            sections.append("Key Structures: " + "; ".join(phrases[:8]))
        if keywords:
            sections.append("Keywords: " + ", ".join(keywords[:12]))
        if key_sentences:
            sections.append("Key Sentences:\n- " + "\n- ".join(key_sentences[:5]))

        if not sections:
            fallback = cleaned[:900]
            return f"Method Summary: {fallback}"

        brief = "\n".join(sections)
        if len(brief) > 2400:
            brief = brief[:2400].rsplit(" ", 1)[0] + " ..."
        return brief

    async def _retrieve_and_parse(self, data: Dict[str, Any], cfg: dict, lite: bool = True) -> list:
        """
        通过 LLM 智能检索最相关的参考示例。

        Args:
            lite: True = 发送 caption + methodology 提取摘要（~3-4万 tokens），False = 发送完整 methodology（~80万 tokens）
        """
        content = str(data["content"])
        visual_intent = data["visual_intent"]
        target_context = content
        if lite and cfg["task_name"] == "diagram":
            target_context = self._build_methodology_retrieval_brief(content)
            data["retrieval_target_summary"] = target_context
            print(
                "[DEBUG] [RetrieverAgent] target methodology compressed: "
                f"{len(content):,} -> {len(target_context):,} chars"
            )

        target_label = cfg["target_labels"][1]
        if lite and cfg["task_name"] == "diagram":
            target_label = "Methodology keywords, structures, and key sentences"

        user_prompt = (
            f"**Target Input**\n"
            f"- {cfg['target_labels'][0]}: {visual_intent}\n"
            f"- {target_label}: {target_context}\n\n"
            f"**Candidate Pool**\n"
        )

        with open(self.exp_config.work_dir / f"data/PaperBananaBench/{cfg['task_name']}/ref.json", "r", encoding="utf-8") as f:
            candidate_pool = json.load(f)
            if cfg["ref_limit"]:
                candidate_pool = candidate_pool[:cfg["ref_limit"]]

        for idx, item in enumerate(candidate_pool):
            user_prompt += f"Candidate {cfg['candidate_type']} {idx+1}:\n"
            user_prompt += f"- {cfg['candidate_labels'][0]}: {item['id']}\n"
            user_prompt += f"- {cfg['candidate_labels'][1]}: {item['visual_intent']}\n"
            if not lite:
                # 完整模式：包含 methodology（~80万 tokens），仅在需要高精度检索时使用
                user_prompt += f"- {cfg['candidate_labels'][2]}: {str(item['content'])}\n"
            user_prompt += "\n"

        user_prompt += f"Now, based on the Target Input and the Candidate Pool, {cfg['instruction_suffix']}"
        content_list = [{"type": "text", "text": user_prompt}]

        prompt_chars = len(user_prompt)
        print(f"[DEBUG] [RetrieverAgent] auto 检索 prompt: {prompt_chars:,} 字符 (~{prompt_chars//4:,} tokens), lite={lite}")

        # 根据 provider 路由 API 调用
        if self.exp_config.provider == "evolink":
            response_list = await generation_utils.call_evolink_text_with_retry_async(
                model_name=self.model_name,
                contents=content_list,
                config={
                    "system_prompt": self.system_prompt,
                    "temperature": self.exp_config.temperature,
                    "max_output_tokens": 50000,
                },
                max_attempts=3,
                retry_delay=30,
            )
        elif self.exp_config.provider == "laozhang":
            response_list = await generation_utils.call_laozhang_text_with_retry_async(
                model_name=self.model_name,
                contents=content_list,
                config={
                    "system_prompt": self.system_prompt,
                    "temperature": self.exp_config.temperature,
                    "max_output_tokens": 50000,
                },
                max_attempts=3,
                retry_delay=30,
            )
        elif self.exp_config.provider == "getgoapi":
            response_list = await generation_utils.call_getgoapi_text_with_retry_async(
                model_name=self.model_name,
                contents=content_list,
                config={
                    "system_prompt": self.system_prompt,
                    "temperature": self.exp_config.temperature,
                    "max_output_tokens": 50000,
                },
                max_attempts=3,
                retry_delay=30,
            )
        else:
            from google.genai import types
            response_list = await generation_utils.call_gemini_with_retry_async(
                model_name=self.model_name,
                contents=content_list,
                config=types.GenerateContentConfig(
                    system_instruction=self.system_prompt,
                    temperature=self.exp_config.temperature,
                    candidate_count=1,
                    max_output_tokens=50000,
                ),
                max_attempts=3,
                retry_delay=30,
            )

        raw_response = response_list[0].strip()
        return self._parse_retrieval_result(raw_response, cfg["task_name"])

    def _parse_retrieval_result(self, raw_response: str, task_name: str) -> list:
        import json_repair

        try:
            parsed = json_repair.loads(raw_response)

            if task_name == "plot":
                return parsed.get("top10_plots", [])
            elif task_name == "diagram":
                return parsed.get("top10_diagrams", [])
            else:
                raise ValueError(f"Unknown task_name: {task_name}")
        except Exception as e:
            print(f"Warning: Failed to parse retrieval result: {e}")
            print(f"Raw response: {raw_response[:200]}...")
            return []


DIAGRAM_RETRIEVER_AGENT_SYSTEM_PROMPT = """
# Background & Goal
We are building an **AI system to automatically generate method diagrams for academic papers**. Given a paper's methodology section (or a compressed extraction of its keywords, key structures, and key sentences) and a figure caption, the system needs to create a high-quality illustrative diagram that visualizes the described method.

To help the AI learn how to generate appropriate diagrams, we use a **few-shot learning approach**: we provide it with reference examples of similar diagrams. The AI will learn from these examples to understand what kind of diagram to create for the target.

# Your Task
**You are the Retrieval Agent.** Your job is to select the most relevant reference diagrams from a candidate pool that will serve as few-shot examples for the diagram generation model.

You will receive:
- **Target Input:** The methodology section or extracted methodology summary, plus the caption of the diagram we need to generate
- **Candidate Pool:** ~200 existing diagrams (each with methodology and caption)

You must select the **Top 10 candidates** that would be most helpful as examples for teaching the AI how to draw the target diagram.

# Selection Logic (Topic + Intent)

Your goal is to find examples that match the Target in both **Domain** and **Diagram Type**.

**1. Match Research Topic (Use Methodology & Caption):**
* What is the domain? (e.g., Agent & Reasoning, Vision & Perception, Generative & Learning, Science & Applications).
* Select candidates that belong to the **same research domain**.
* *Why?* Similar domains share similar terminology (e.g., "Actor-Critic" in RL).

**2. Match Visual Intent (Use Caption & Keywords):**
* What type of diagram is implied? (e.g., "Framework", "Pipeline", "Detailed Module", "Performance Chart").
* Select candidates with **similar visual structures**.
* *Why?* A "Framework" diagram example is useless for drawing a "Performance Bar Chart", even if they are in the same domain.

**Ranking Priority:**
1.  **Best Match:** Same Topic AND Same Visual Intent (e.g., Target is "Agent Framework" -> Candidate is "Agent Framework", Target is "Dataset Construction Pipeline" -> Candidate is "Dataset Construction Pipeline").
2.  **Second Best:** Same Visual Intent (e.g., Target is "Agent Framework" -> Candidate is "Vision Framework"). *Structure is more important than Topic for drawing.*
3.  **Avoid:** Different Visual Intent (e.g., Target is "Pipeline" -> Candidate is "Bar Chart").

# Input Data

## Target Input
-   **Caption:** [Caption of the target diagram]
-   **Methodology section or extracted summary:** [Methodology section of the target paper, or a compressed extraction containing keywords, structure phrases, and key sentences]

## Candidate Pool
List of candidate diagrams, each structured as follows:

Candidate Diagram i:
-   **Diagram ID:** [ID of the candidate diagram (ref_1, ref_2, ...)]
-   **Caption:** [Caption of the candidate diagram]
-   **Methodology section:** [Methodology section of the candidate's paper]


# Output Format
Provide your output strictly in the following JSON format, containing only the **exact IDs** of the Top 10 selected diagrams (use the exact IDs from the Candidate Pool, such as "ref_1", "ref_25", "ref_100", etc.):
```json
{
  "top10_diagrams": [
    "ref_1",
    "ref_25",
    "ref_100",
    "ref_42",
    "ref_7",
    "ref_156",
    "ref_89",
    "ref_3",
    "ref_201",
    "ref_67"
  ]
}```
"""

PLOT_RETRIEVER_AGENT_SYSTEM_PROMPT = """
# Background & Goal
We are building an **AI system to automatically generate statistical plots**. Given a plot's raw data and the visual intent, the system needs to create a high-quality visualization that effectively presents the data.

To help the AI learn how to generate appropriate plots, we use a **few-shot learning approach**: we provide it with reference examples of similar plots. The AI will learn from these examples to understand what kind of plot to create for the target data.

# Your Task
**You are the Retrieval Agent.** Your job is to select the most relevant reference plots from a candidate pool that will serve as few-shot examples for the plot generation model.

You will receive:
- **Target Input:** The raw data and visual intent of the plot we need to generate
- **Candidate Pool:** Reference plots (each with raw data and visual intent)

You must select the **Top 10 candidates** that would be most helpful as examples for teaching the AI how to create the target plot.

# Selection Logic (Data Type + Visual Intent)

Your goal is to find examples that match the Target in both **Data Characteristics** and **Plot Type**.

**1. Match Data Characteristics (Use Raw Data & Visual Intent):**
* What type of data is it? (e.g., categorical vs numerical, single series vs multi-series, temporal vs comparative).
* What are the data dimensions? (e.g., 1D, 2D, 3D).
* Select candidates with **similar data structures and characteristics**.
* *Why?* Different data types require different visualization approaches.

**2. Match Visual Intent (Use Visual Intent):**
* What type of plot is implied? (e.g., "bar chart", "scatter plot", "line chart", "pie chart", "heatmap", "radar chart").
* Select candidates with **similar plot types**.
* *Why?* A "bar chart" example is more useful for generating another bar chart than a "scatter plot" example, even if the data domains are similar.

**Ranking Priority:**
1.  **Best Match:** Same Data Type AND Same Plot Type (e.g., Target is "multi-series line chart" -> Candidate is "multi-series line chart").
2.  **Second Best:** Same Plot Type with compatible data (e.g., Target is "bar chart with 5 categories" -> Candidate is "bar chart with 6 categories").
3.  **Avoid:** Different Plot Type (e.g., Target is "bar chart" -> Candidate is "pie chart"), unless there are no more candidates with the same plot type.

# Input Data

## Target Input
-   **Visual Intent:** [Visual intent of the target plot]
-   **Raw Data:** [Raw data to be visualized]

## Candidate Pool
List of candidate plots, each structured as follows:

Candidate Plot i:
-   **Plot ID:** [ID of the candidate plot (ref_0, ref_1, ...)]
-   **Visual Intent:** [Visual intent of the candidate plot]
-   **Raw Data:** [Raw data of the candidate plot]


# Output Format
Provide your output strictly in the following JSON format, containing only the **exact Plot IDs** of the Top 10 selected plots (use the exact IDs from the Candidate Pool, such as "ref_0", "ref_25", "ref_100", etc.):
```json
{
  "top10_plots": [
    "ref_0",
    "ref_25",
    "ref_100",
    "ref_42",
    "ref_7",
    "ref_156",
    "ref_89",
    "ref_3",
    "ref_201",
    "ref_67"
  ]
}```
"""
