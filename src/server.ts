import app from './app';
import { config } from './config';

const PORT = config.port;

app.listen(PORT, () => {
  console.log(`✨ Server is dancing elegantly on http://localhost:${PORT}`);
  console.log(`👉 Test API: http://localhost:${PORT}/api/ping`);
  console.log(`🤖 AI: ${config.ai.baseURL} | model=${config.ai.model} | key=${config.ai.apiKey ? '已配置' : '未配置'}`);
  if (!config.adminToken) {
    console.warn('⚠️  未配置 ADMIN_TOKEN：写操作接口将返回 503，管理后台无法保存内容');
  }
  if (!config.ai.apiKey) {
    console.warn('⚠️  未配置 AI_API_KEY / MODELSCOPE_API_KEY：AI 对话与摘要不可用');
  }
  if (!config.trustProxy) {
    console.warn('ℹ️  未开启 TRUST_PROXY：如果部署在反向代理后，评论限流会按代理 IP 统计');
  }
});
