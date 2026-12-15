# Changelog

## v1.0 (2026-12-15) - 初始版本

### 新增

- 支持 Go 1.23、1.24、1.25、1.26、1.27 五条分支的最新补丁版本
- 支持平台：
  - Linux x86_64 / arm64
  - macOS x86_64 / arm64
  - Windows x86_64
- 从 `dl.google.com` 下载 Go 官方预编译工具链，按 `versions.json` 中的上游 SHA256 校验
- 统一目录与产物命名，补充 `VERSION.txt` / `README.txt`
- 每个产物生成 `.sha256`，Release 汇总生成 `SHA256SUMS`
- 构建时执行原生冒烟测试：版本、GOROOT、离线 `go build`、`gofmt`
- `macos-arm64` 在 `macos-15-intel` 上重打包并执行结构校验（Mach-O arm64 架构、关键文件、权限），规避 GitHub arm64 macOS runner 容量限制
- 推送 `v*` tag 自动构建并发布 GitHub Release
- 支持 `workflow_dispatch` 按版本过滤构建（仅上传 artifact）
- 提供 `check-versions.sh` 刷新版本和各平台 SHA256
