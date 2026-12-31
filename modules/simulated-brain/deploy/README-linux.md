# 真正的 Linux 上的矩阵 · 部署说明

> **目标环境**：真 Linux（systemd、可写 /opt、有独立网络栈）。
> **不是**手机 proot —— proot 里没有 systemd、没有 init，这套 unit 用不上。

## 三层，各管一件事

```
① 机箱    matrix.service            常驻，持有状态（nodes/edges/突触/状态）
         └ store.py 是唯一写入口，带校验与审计
② 屏幕    matrix-screen.service     只读 HTTP，出 界面.html / 界面.json
③ 网络    EasyTier                  虚拟内网，让别的设备直接访问屏幕
```

**三层互不依赖**：屏幕挂了机箱照跑；网络断了本机照看；机箱重启屏幕自动重连（Unit 里有 Requires）。

## 装

```bash
# 1) 代码与状态就位
sudo mkdir -p /opt/matrix
sudo rsync -a 德缪哥矩阵/ 记忆档案/ /opt/matrix/

# 2) 口令
sudo mkdir -p /etc/matrix
sudo cp deploy/screen.env.example /etc/matrix/screen.env
sudo chmod 600 /etc/matrix/screen.env
sudo vi /etc/matrix/screen.env          # 改成真口令

# 3) 装服务
sudo ./deploy/install.sh

# 4) 验
systemctl is-active matrix.service matrix-screen.service
curl -fsS http://127.0.0.1:8794/health    # → {"ok": true}
```

## 接线（EasyTier）

```
① 每台要有屏幕的设备都进同一个 EasyTier 网络
② 矩阵所在的机器固定一个虚拟 IP，例如 192.168.1.10
③ 浏览器打开  http://192.168.1.10:8794/?t=口令
```

`deploy/easytier.conf` 是模板，**网络名与密码由用户本人定**，不代拟。
`enable_exit_node = false` 是故意的：**只组网，不改本机路由**。

## 安全三条（写死在代码里，不是规矩）

```
① 屏幕只有 GET；POST/PUT/DELETE 一律 405
② 空 token 拒绝启动（exit 1）
③ 只吐 界面.json / 界面.html，不吐节点原文
```

**改必须回本机走 store.py** —— 远程能看，不能改。这条切断了「联网之后又变散」的口子。

## 与 proot 的差别（哪些要改）

| 项 | proot（现在） | 真 Linux |
|---|---|---|
| 常驻 | `setsid` + pidfile 手动保活 | systemd `Restart=always` |
| 开机 | 靠宿主 App | `WantedBy=multi-user.target` |
| 网络 | 与 Android 共用 netns | 独立 netns，EasyTier 直接可用 |
| 手机操控 | mcp__phone__* / Shizuku / sdcard | **搬不走**，需另接 |
| 音频输入 | 无麦克风 | 可接，电台「听」能常开 |
| 模型 | 云端 / 手机 ollama | 本地大模型可长跑 |

## 一个我踩过的坑

**unit 名不能带中文。** `systemd-analyze verify deploy/矩阵.service` 报
`Invalid argument`；改成 `matrix.service` 后 `rc=0` 通过。
`Description=` 里写中文没问题，文件名和单元名要用 ASCII。
