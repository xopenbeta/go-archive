# go-archive

自动重打包并发布 Go 官方预编译工具链，覆盖多个 Go 1.x 分支以及 macOS、Linux、Windows 平台。

每个产物都是独立绿色包：解压后直接使用包内的 `go` / `gofmt`，不需要安装 Go，也不依赖系统 Go。
本仓库不从源码编译 Go，而是从 [go.dev](https://go.dev/dl/) 下载官方发行包，校验 SHA256 后按统一目录结构重新打包。

## 触发构建

推送 `v*` tag 会构建并向 GitHub Releases 发布全部支持版本与平台：

```bash
git tag v202612152000
git push origin v202612152000
```

也可以在 Actions 页面手动触发 `workflow_dispatch`，通过 `versions` 输入只构建部分版本（例如 `1.27,1.26.12`）。
手动触发只上传构建产物，不创建 Release。

## 支持版本

当前版本由 [`versions.json`](versions.json) 维护：

| 分支 | 最新补丁 |
|------|---------|
| 1.27 | 1.27.5 |
| 1.26 | 1.26.12 |
| 1.25 | 1.25.14 |
| 1.24 | 1.24.13 |
| 1.23 | 1.23.12 |

Go 官方当前支持的分支较少；这里会同时保留较旧分支，便于构建历史项目。
每个版本固定到最新补丁，并固定每个平台上游文件的 SHA256，构建时重新校验。

## 支持平台

| 平台 | 上游目标 | Runner | 说明 |
|------|----------|--------|------|
| `linux-x86_64` | `linux/amd64` | `ubuntu-22.04` | 原生打包与测试 |
| `linux-arm64` | `linux/arm64` | `ubuntu-22.04-arm` | 原生打包与测试 |
| `macos-x86_64` | `darwin/amd64` | `macos-15-intel` | 原生打包与测试 |
| `macos-arm64` | `darwin/arm64` | `macos-15-intel` | 交叉打包与结构校验 |
| `windows-x86_64` | `windows/amd64` | `windows-2022` | 原生打包与测试 |

平台由 [`scripts/platforms.json`](scripts/platforms.json) 定义。

> GitHub 的 macOS arm64 托管 runner 存在容量限制，排队约 15 分钟后会被取消
> （见 [GitHub 社区讨论](https://github.com/orgs/community/discussions/214411)）。
> 因为 Go 工具链本身已经是官方预编译产物，本仓库在 `macos-15-intel` 上重打包
> `darwin/arm64` 包，CI 中校验目录结构、关键文件、校验和以及 `go` / `gofmt`
> 的 Mach-O arm64 架构，但不在 CI 中执行该工具链。在 Apple Silicon 机器上本地
> 运行 smoke test 时仍会执行完整的原生测试。

## 产物命名

```text
go-{version}-{os}-{arch}.tar.gz   # macOS / Linux
go-{version}-{os}-{arch}.zip      # Windows
```

示例：

```text
go-1.27.5-linux-x86_64.tar.gz
go-1.27.5-linux-arm64.tar.gz
go-1.27.5-macos-x86_64.tar.gz
go-1.27.5-macos-arm64.tar.gz
go-1.27.5-windows-x86_64.zip
```

命名使用 `macos` / `x86_64`，对应上游的 `darwin` / `amd64`。
每个归档附带一个 `.sha256` 文件，Release 中另有汇总的 `SHA256SUMS`。

## 使用方法

### macOS / Linux

```bash
tar xzf go-1.27.5-linux-x86_64.tar.gz
cd go-1.27.5-linux-x86_64

export PATH="$PWD/bin:$PATH"
go version
```

### Windows（PowerShell）

```powershell
Expand-Archive go-1.27.5-windows-x86_64.zip -DestinationPath .
cd go-1.27.5-windows-x86_64

$env:Path = "$PWD\bin;" + $env:Path
go version
```

包内目录结构：

```text
go-1.27.5-linux-x86_64/
├── bin/go
├── bin/gofmt
├── lib/
├── pkg/
├── src/
├── VERSION            # 上游自带
├── LICENSE / PATENTS  # 上游自带
├── README.md          # 上游自带
├── README.txt         # 归档使用说明
└── VERSION.txt        # 版本、平台、上游 URL/SHA256
```

`go` 会根据可执行文件位置自动定位 GOROOT，不需要手动设置 `GOROOT`。
如需禁止 Go 自动下载其他工具链，可以设置 `GOTOOLCHAIN=local`。

## 校验

```bash
# Linux
sha256sum -c go-1.27.5-linux-x86_64.tar.gz.sha256

# macOS
shasum -a 256 -c go-1.27.5-macos-arm64.tar.gz.sha256

# Windows PowerShell
Get-FileHash go-1.27.5-windows-x86_64.zip -Algorithm SHA256
```

## 更新版本

```bash
# 更新 versions.json（版本号 + 各平台上游 SHA256）
./scripts/check-versions.sh

# 只检查是否有新版本，不写文件
./scripts/check-versions.sh --check
```

脚本会从 `https://go.dev/dl/?mode=json&include=all` 选择每个已跟踪分支的最新稳定补丁，
并提示尚未跟踪的更新分支。

## 本地构建与测试

```bash
# 打包当前平台（示例：macOS x86_64）
make package VERSION=1.27.5 PLATFORM=macos-x86_64

# 打包并执行 smoke test（只能在匹配的宿主平台上运行）
make smoke VERSION=1.27.5 PLATFORM=macos-x86_64

# 清理
make clean
```

也可以直接调用脚本：

```bash
python3 scripts/package-go.py --version 1.27.5 --platform linux-x86_64 --output-dir dist
python3 scripts/smoke-test.py --archive dist/go-1.27.5-linux-x86_64.tar.gz \
  --platform-id linux-x86_64 --version 1.27.5
```

## 构建流程

1. 读取 `versions.json` 和 `scripts/platforms.json`，生成版本 × 平台的构建矩阵。
2. 从 `dl.google.com` 下载对应的 Go 官方发行包。
3. 按 `versions.json` 中记录的 SHA256 校验下载文件。
4. 解包官方发行包，把顶层 `go/` 改成 `go-{version}-{os}-{arch}/`，补充说明文件后重新打包。
5. 对产物解压到临时目录后执行冒烟测试：校验版本、GOROOT、离线 `go build`、`gofmt`；
   `macos-arm64` 在 Intel 宿主上执行结构校验（Mach-O 架构、关键文件、可执行权限）。
6. 上传 artifact；tag 触发时汇总并校验全部校验和，发布 GitHub Release。

## 目录结构

```text
.github/workflows/build.yml     # 构建、冒烟测试与发布
scripts/
  check-versions.sh             # 刷新版本与上游 SHA256
  package-go.py                 # 下载、校验、重打包
  smoke-test.py                 # 解压后原生冒烟测试
  prepare-matrix.py             # CI 矩阵
  release-notes.py              # Release 说明生成
  platforms.json                # 平台定义
versions.json                   # 版本与 SHA256
Makefile
```

## 说明与限制

- 归档内容为 Go 官方预编译工具链，本仓库不编译 Go；对应版本的系统要求以上游为准。
- 仅构建 `scripts/platforms.json` 中列出的平台；未列出的平台不会出现在 Release 中。
- 归档会重新压缩并添加少量说明文件，因此产物 SHA256 与上游原始文件不同；
  每个包的 `VERSION.txt` 记录了上游 URL 和 SHA256。
- 目前只提供 SHA256 校验，不做额外代码签名或公证。
- `versions.json` 使用上游公布的 SHA256 作为完整性基准。
- `macos-arm64` 的 CI 包在 Intel runner 上打包并做结构校验，不在 CI 中执行；这是为了
  规避 GitHub 托管 macOS arm64 runner 的容量限制。工具链本身是官方原样产物。

## 许可证

本仓库脚本使用 [MIT License](LICENSE)。
归档内的 Go 工具链遵循 Go 项目许可证，`LICENSE` 和 `PATENTS` 随工具链一并保留。
