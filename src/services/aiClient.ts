import OpenAI from 'openai';
import { config } from '../config';

export type ChatMessage = { role: 'system' | 'user' | 'assistant'; content: string };

let client: OpenAI | null = null;

/** 懒加载客户端：没有 Key 时抛出明确错误，而不是启动就崩 */
function getClient(): OpenAI {
  if (!config.ai.apiKey) {
    throw new Error('AI 未配置：请在 .env 中设置 AI_API_KEY（或 MODELSCOPE_API_KEY）');
  }
  if (!client) {
    client = new OpenAI({
      baseURL: config.ai.baseURL,
      apiKey: config.ai.apiKey,
      timeout: config.ai.timeoutMs,
      maxRetries: 1,
    });
  }
  return client;
}

/** 配置变化后（例如热改 .env 后重启）重置客户端 */
export function resetAIClient() {
  client = null;
}

export function describeAI() {
  return {
    baseURL: config.ai.baseURL,
    model: config.ai.model,
    summaryModel: config.ai.summaryModel || config.ai.model,
    configured: Boolean(config.ai.apiKey),
  };
}

/** 流式对话：直接返回 OpenAI 的 stream，由 controller 负责转发给前端 */
export async function createChatStream(messages: ChatMessage[], model?: string) {
  const params: Record<string, unknown> = {
    model: model || config.ai.model,
    messages,
    stream: true,
    temperature: config.ai.temperature,
  };
  if (config.ai.maxTokens) params.max_tokens = config.ai.maxTokens;
  return getClient().chat.completions.create(params as never);
}

/** 非流式摘要生成 */
export async function generateSummary(content: string): Promise<string> {
  const params: Record<string, unknown> = {
    model: config.ai.summaryModel || config.ai.model,
    messages: [
      { role: 'system', content: config.ai.summaryPrompt },
      { role: 'user', content: content.substring(0, 1500) },
    ],
    temperature: 0.7,
  };
  if (config.ai.summaryMaxTokens) params.max_tokens = config.ai.summaryMaxTokens;
  const completion = await getClient().chat.completions.create(params as never);
  return completion.choices[0]?.message?.content?.trim() || '';
}

/** 健康检查：真正打一次模型，返回模型回复，用于验证 key / 模型名是否有效 */
export async function aiHealthCheck(model?: string) {
  const started = Date.now();
  const params: Record<string, unknown> = {
    model: model || config.ai.model,
    messages: [{ role: 'user', content: '回复两个字：正常' }],
    max_tokens: 16,
    temperature: 0,
  };
  const completion = await getClient().chat.completions.create(params as never);
  return {
    ok: true,
    model: params.model,
    latencyMs: Date.now() - started,
    reply: completion.choices[0]?.message?.content?.trim() || '',
  };
}
