"""
LLM 服务 - 多 LLM 提供商的统一接口
支持: DeepSeek, OpenAI, Anthropic
"""

import os
import json
import asyncio
from typing import Optional, Dict, Any, List, Callable
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from src.config import settings


class LLMService:
    """统一 LLM 服务，支持多提供商"""

    def __init__(self):
        self.provider = settings.llm_provider
        self._client = None

    def _get_client(self):
        """根据提供商获取或创建 LLM 客户端"""
        if self._client is not None:
            return self._client

        if self.provider == "deepseek":
            self._client = ChatOpenAI(
                api_key=settings.deepseek_api_key,
                base_url=settings.deepseek_base_url,
                model=settings.deepseek_model,
                temperature=0.7,
                request_timeout=120,
                max_retries=2
            )
        elif self.provider == "openai":
            self._client = ChatOpenAI(
                api_key=settings.openai_api_key,
                base_url=settings.openai_base_url,
                model=settings.openai_model,
                temperature=0.7,
                request_timeout=120,
                max_retries=2
            )
        elif self.provider == "anthropic":
            try:
                from anthropic import Anthropic
                self._client = Anthropic(
                    api_key=settings.anthropic_api_key,
                )
            except ImportError:
                raise ImportError("请安装 anthropic 包: pip install anthropic")
        else:
            self._client = ChatOpenAI(
                api_key=settings.deepseek_api_key,
                base_url=settings.deepseek_base_url,
                model=settings.deepseek_model,
                temperature=0.7,
                request_timeout=120,
                max_retries=2
            )
        return self._client

    def chat(self, messages: list, temperature: float = 0.7) -> str:
        """向 LLM 发送聊天请求（同步）"""
        client = self._get_client()

        if self.provider == "anthropic":
            # Anthropic 使用不同的消息格式
            system_content = ""
            human_messages = []
            for msg in messages:
                if isinstance(msg, dict):
                    if msg.get("role") == "system":
                        system_content = msg.get("content", "")
                    else:
                        human_messages.append({
                            "role": msg.get("role", "user"),
                            "content": msg.get("content", "")
                        })
                else:
                    human_messages.append({"role": "user", "content": str(msg)})

            response = client.messages.create(
                model=settings.anthropic_model,
                max_tokens=4096,
                temperature=temperature,
                system=system_content if system_content else None,
                messages=human_messages
            )
            return response.content[0].text

        # LangChain ChatOpenAI 路径
        langchain_messages = []
        for msg in messages:
            if isinstance(msg, dict):
                if msg.get("role") == "system":
                    langchain_messages.append(SystemMessage(content=msg["content"]))
                else:
                    langchain_messages.append(HumanMessage(content=str(msg)))
            else:
                langchain_messages.append(HumanMessage(content=str(msg)))

        response = client.invoke(langchain_messages)
        return response.content

    def generate(self, prompt: str, system_prompt: Optional[str] = None) -> str:
        """简单的生成方法（同步）"""
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        return self.chat(messages)

    def generate_with_tools(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_executor: Optional[Callable[[str, Dict[str, Any]], Any]] = None,
    ) -> Dict[str, Any]:
        """Support tool-calling generation (sync). LLM autonomously decides
        whether to call tools; results are fed back before final reply.
        Does not affect existing generate / chat. Returns dict."""
        client = self._get_client()

        if self.provider == "anthropic" or not tools:
            return {"content": self.generate(prompt, system_prompt), "tool_calls": []}

        messages = []
        if system_prompt:
            messages.append(SystemMessage(content=system_prompt))
        messages.append(HumanMessage(content=prompt))

        bound_client = client.bind_tools(tools)
        all_tool_calls: List[Dict[str, Any]] = []

        for _ in range(2):
            response = bound_client.invoke(messages)

            if not response.tool_calls:
                return {"content": response.content, "tool_calls": all_tool_calls}

            messages.append(response)
            for tool_call in response.tool_calls:
                tool_name = tool_call["name"]
                tool_args = tool_call.get("args", {})
                all_tool_calls.append({"name": tool_name, "args": tool_args})

                tool_result = ""
                if tool_executor:
                    try:
                        result = tool_executor(tool_name, tool_args)
                        tool_result = (
                            json.dumps(result, ensure_ascii=False, default=str)
                            if not isinstance(result, str)
                            else result
                        )
                    except Exception as exc:
                        tool_result = f"tool error: {exc}"

                messages.append(ToolMessage(
                    content=str(tool_result),
                    tool_call_id=tool_call["id"],
                ))

        return {"content": response.content if response else "", "tool_calls": all_tool_calls}

    # ------------------------------------------------------------------
    # 异步方法 - 使用 ainvoke 释放线程池，支持高并发
    # ------------------------------------------------------------------

    async def achat(self, messages: list, temperature: float = 0.7) -> str:
        """向 LLM 发送异步聊天请求。"""
        client = self._get_client()

        if self.provider == "anthropic":
            return await asyncio.to_thread(self.chat, messages, temperature)

        langchain_messages = []
        for msg in messages:
            if isinstance(msg, dict):
                if msg.get("role") == "system":
                    langchain_messages.append(SystemMessage(content=msg["content"]))
                else:
                    langchain_messages.append(HumanMessage(content=str(msg)))
            else:
                langchain_messages.append(HumanMessage(content=str(msg)))

        response = await client.ainvoke(langchain_messages)
        return response.content

    async def agenerate(self, prompt: str, system_prompt: Optional[str] = None) -> str:
        """异步生成方法。"""
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        return await self.achat(messages)

    async def agenerate_with_tools(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_executor: Optional[Callable[[str, Dict[str, Any]], Any]] = None,
    ) -> Dict[str, Any]:
        """异步 tool-calling 生成。"""
        client = self._get_client()

        if self.provider == "anthropic" or not tools:
            content = await self.agenerate(prompt, system_prompt)
            return {"content": content, "tool_calls": []}

        messages = []
        if system_prompt:
            messages.append(SystemMessage(content=system_prompt))
        messages.append(HumanMessage(content=prompt))

        bound_client = client.bind_tools(tools)
        all_tool_calls: List[Dict[str, Any]] = []
        response = None

        for _ in range(2):
            response = await bound_client.ainvoke(messages)

            if not response.tool_calls:
                return {"content": response.content, "tool_calls": all_tool_calls}

            messages.append(response)
            for tool_call in response.tool_calls:
                tool_name = tool_call["name"]
                tool_args = tool_call.get("args", {})
                all_tool_calls.append({"name": tool_name, "args": tool_args})

                tool_result = ""
                if tool_executor:
                    try:
                        result = tool_executor(tool_name, tool_args)
                        tool_result = (
                            json.dumps(result, ensure_ascii=False, default=str)
                            if not isinstance(result, str)
                            else result
                        )
                    except Exception as exc:
                        tool_result = f"tool error: {exc}"

                messages.append(ToolMessage(
                    content=str(tool_result),
                    tool_call_id=tool_call["id"],
                ))

        return {"content": response.content if response else "", "tool_calls": all_tool_calls}


# 全局实例
llm_service = LLMService()