<p align="center">
  <img src="docs/images/cat-chase-light-v2-graphite-rounded-512.png" alt="猫咪追光图标" width="160">
</p>

<h1 align="center">猫咪追光 Cat Chase Light</h1>

<p align="center"><b>猫抓到猎物，小米喂食器真的出粮。</b></p>

<p align="center">
  <a href="https://cat-chase-light.pages.dev/"><img alt="在线玩" src="https://img.shields.io/badge/%E2%96%B6_%E5%9C%A8%E7%BA%BF%E7%8E%A9-cat--chase--light.pages.dev-EFA0B9?style=flat-square"></a>
  <a href="https://hub.docker.com/r/while0ll1/cat-reward"><img alt="Docker Hub" src="https://img.shields.io/badge/Docker-while0ll1%2Fcat--reward-252B33?style=flat-square"></a>
  <a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/License-MIT-blue?style=flat-square"></a>
</p>

给猫玩的追光小游戏。把屏幕交给猫咪，让 TA 自己打猎。

别的猫咪玩具大多只是在屏幕上逗猫。猫咪追光不一样：猎物抓到了，家里的喂食器会真的掉一份粮下来。追逐、捕获、进食，一次玩完。

```
🐾 猫拍中猎物  →  🎲 按概率触发  →  🍚 喂食器出粮 1 份
```

| 首页 | 捕猎中 | 投喂奖励 | 捕猎轨迹 |
| --- | --- | --- | --- |
| <img src="docs/images/screenshot-home.png" width="200"> | <img src="docs/images/screenshot-hunt.png" width="200"> | <img src="docs/images/screenshot-feeder.png" width="200"> | <img src="docs/images/screenshot-trail.png" width="200"> |

## 为什么猫爱玩

- **抓到有粮吃**：拍中猎物后按概率触发小米喂食器出粮 1 份。概率 10%、20%、30%、50% 可选，默认 20%。两次出粮至少间隔 5 分钟，每小时最多 6 次，不怕猫吃多。
- **按猫的眼睛设计**：猎物是黄、黄绿、天蓝的高对比发光小动物，贴合猫的色觉。运动停停走走，探头、冻结、突然窜逃，像真猎物。
- **逗猫棒铃声**：扑空是多声叮铃铃，捕猎中还会不定时轻响，配合猎物抖动，把猫的注意力拉回来。声音可以关。
- **画面极简**：近黑底，只有猎物，没有猫会误触的按钮。捕猎时屏幕常亮，主人长按右上角圆圈退出。
- **玩法可调**：猎物小鼠、飞虫、小鸟或混合随机出现。数量 1–4 只，频率、速度、节奏、时长都能调，也有轻松、标准、挑战三档一键选择。
- **捕猎轨迹**：玩完能看到捕获数、命中率和猫爪落点轨迹，实心粉爪是命中，空心粉爪是未命中。可以保存成分享海报。

## 直接玩，不用安装

手机或平板打开 https://cat-chase-light.pages.dev/ ，点开始游戏，把屏幕交给猫。

亮度调低，设备放在稳固的平面上。一次玩 3–10 分钟就够了。猫压耳、甩尾、烦躁，就停下休息。

没有喂食器也能玩，游戏本身完整可用，只是抓到猎物没有粮。

## 开启出粮

需要家里有一台**小米喂食器 2**，再用 NAS 或任意一台能跑 Docker 的设备装一个小服务。游戏页面和出粮服务装在一起，装好后在家里打开就能玩，iPhone 也能出粮。

### 第一步：装服务

飞牛 fnOS 打开 Docker 应用，用 compose 新建项目，粘贴下面这段启动。其他 Docker 环境同样适用，镜像在 [Docker Hub](https://hub.docker.com/r/while0ll1/cat-reward)。

```yaml
services:
  cat-reward:
    image: while0ll1/cat-reward:latest
    container_name: cat-reward
    restart: unless-stopped
    network_mode: host
    volumes:
      - ./data:/data
```

启动后记下 NAS 的局域网 IP，下面要用。不知道 IP 的话，在 NAS 的网络设置或路由器后台里看。

### 第二步：配喂食器

1. 浏览器打开 `http://<NAS 的局域网 IP>:8765/admin`。
2. 登录小米账号，点选你的喂食器。出现验证码就输入提交，出现二次验证就按页面提示在手机上确认后重新登录。密码只用来找你的喂食器，不会被保存。
3. 点保存，再点测试出粮，确认喂食器真的出粮 1 份。

建议在路由器里给喂食器和 NAS 固定 IP，免得地址变了以后连不上。

### 第三步：在游戏里开启

1. 打开 `http://<NAS 的局域网 IP>:8765/` 进入游戏。
2. 点首页的投喂奖励，地址默认是自动发现的 `cat-reward.local`，找不到就填 NAS 的局域网 IP。
3. 先点测试连接，成功后再打开自动出粮，选好触发概率。

配好以后，猫拍中猎物就有机会触发出粮，游戏里会显示出粮动画，结算页会写清这局出了几份。

### 在线版也能出粮

安卓和桌面 Chrome 打开在线版，在投喂奖励里填 NAS 的局域网 IP，同样能出粮。iPhone 和 iPad 请用 NAS 地址打开游戏，在线版连不上家里的喂食器。

| 设备 | 玩游戏 | 出粮 |
| --- | --- | --- |
| 安卓、桌面 Chrome | ✅ | ✅ 在线版和 NAS 版都可以 |
| iPhone、iPad | ✅ | 用 NAS 地址打开游戏 |

## 常见问题

**抓到了为什么没出粮？**
出粮是按概率触发的，不是每次都出。两次出粮至少间隔 5 分钟，每小时最多 6 次，冷却期间抓到也不会出。想多出一点就把概率调高。

**测试连接失败？**
先确认手机、NAS、喂食器在同一个局域网。再检查地址填的是不是 NAS 的局域网 IP，服务有没有在运行。自动发现的 `cat-reward.local` 在有些路由器上不好用，改填 IP 即可。

**喂食器配好后过段时间连不上了？**
多半是喂食器或 NAS 的 IP 变了。在路由器里给两者固定 IP，再到配置页重新保存一次。

**出粮走云端吗？**
不出家门。配置时登录小米账号只是为了找到你的喂食器，之后出粮都在家里局域网里完成。

## 注意事项

- 出粮服务只在家里局域网用，不要做端口转发，不要把它暴露到公网。
- 每次固定出粮 1 份，约 10 克。游戏出粮不替代正餐，投喂量结合猫的体重安排。
- 个人开源作品，与小米公司无关。

## 许可证

MIT，见 [LICENSE](LICENSE)。功能图标来自 [Lucide](https://lucide.dev)，分享图标来自 [Phosphor Icons](https://phosphoricons.com)。
