# 猫咪追光 · 出粮中转服务

猫抓到猎物，小米喂食器真的出粮。每次 1 份，约 10 克，5 分钟冷却。
游戏页面集成在本服务里，局域网打开就能玩，iPhone 也能出粮。

## 安装

在 Docker 应用里用 compose 创建项目：

```yaml
services:
  cat-reward:
    image: while0ll1/cat-reward:latest
    container_name: cat-reward
    restart: unless-stopped
    network_mode: host
    environment:
      PORT: "8765"
      COOLDOWN_SEC: "300"
      HOURLY_MAX: "6"
    volumes:
      - ./data:/data
```

支持 linux/amd64 与 linux/arm64。

## 配置

1. 打开 `http://<NAS IP>:8765/admin`
2. 登录小米账号，点选喂食器，保存。密码只用来获取 token，不保存。
3. 点「测试出粮 1 份」验证。
4. 游戏：`http://<NAS IP>:8765/`，或用在线版 https://cat-chase-light.pages.dev/ ，出粮地址填 NAS IP 或 `cat-reward.local`。

## 安全说明

- 本服务使用 host 网络以便 mDNS 发现和局域网 UDP 控制喂食器；容器可访问局域网设备。
- **仅在可信局域网运行，不要端口映射、不要公网暴露。** 配置页仅限局域网访问，但局域网内设备均可打开，请勿放在访客网络。
- 喂食器 token 存在数据卷 `data/config.json` 里，不要分享。
- 出粮接口有 5 分钟冷却和每小时上限。

## 接口

- `GET /` 游戏页，`GET /admin` 配置页
- `GET /api/v1/ping`、`GET /api/v1/status`
- `POST /api/v1/feed` `{"grams":10,"source":"cat-game","event_id":"唯一ID"}`
