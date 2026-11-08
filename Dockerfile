# 使用 Node.js 18 轻量级镜像
FROM node:18-alpine

WORKDIR /app

# 设置上海时区
RUN apk add --no-cache tzdata && \
    cp /usr/share/zoneinfo/Asia/Shanghai /etc/localtime && \
    echo "Asia/Shanghai" > /etc/timezone

# 安装依赖
COPY package*.json ./
RUN npm config set registry https://registry.npmmirror.com/ && npm install

# 全局安装 ts-node 用于直接运行 ts 源码
RUN npm install -g tsx typescript

# 拷贝后端所有源码和前端的 dist 文件夹（属主给 node 用户）
COPY --chown=node:node . .

# 生成 Prisma 客户端
RUN npx prisma generate

# 创建挂载点目录，并确保 node 用户可写
RUN mkdir -p data public/uploads public/music public/covers && chown -R node:node /app

# 以非 root 用户运行，降低被攻破后的影响
USER node

EXPOSE 3000

# 启动：先同步数据库表，再直接启动 ts 源码
CMD ["sh", "-c", "npx prisma db push && tsx src/server.ts"]
