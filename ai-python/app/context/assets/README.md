# Qwen tokenizer assets

- `qwen.tiktoken`：Qwen BPE 合并词表（151,643 mergeable ranks），
  来源为 DashScope Python SDK 2.0.4 自带的
  `dashscope/legacy_1x/tokenizers/qwen.tiktoken`（Apache-2.0，Qwen 系列 tokenizer）。
- 运行时由 `app/context/tokenizer.py` 配合 `tiktoken` 在本地离线加载
  （PAT_STR / special tokens 与 Qwen tokenizer 一致），不联网、不依赖新版
  `dashscope` 是否仍随包分发 `legacy_1x` 目录。
